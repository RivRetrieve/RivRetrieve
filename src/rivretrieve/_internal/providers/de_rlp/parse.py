"""Decode one LfU RLP REST v01 observation payload into rows and rolling-window outcomes.

``DeRlpRequestPlanner`` wires ``parse()`` directly as ``interpret_payload`` for
per-station ``GET /{resolution}/{parameter}/{station}`` JSON responses, and the
driver calls ``parse(payload, config)`` directly when replaying cached payloads.

Each record must conform strictly to LfU RLP's 5-field JSON wire contract
(``id``, ``Station``, ``Timestamp``, ``Parameter``, ``Value``); any structural
violation maps to a bounded ``OutcomeStatus.FAILED`` with issue code
``source.unsupported_structure``. Explicit JSON ``"Value": null`` slots and
negative stage readings below Pegelnullpunkt are preserved verbatim, and
``RowsSchema.time_zone`` is populated with ``"unknown"`` (``ZoneValue("unknown")``)
matching Step 3's ``time_zone = SOURCE_SILENT``.

Rolling-window coverage follows ``de_pegelonline/parse.py`` and
``it_arpae/parse.py``: empty ``[]`` or non-overlapping responses emit
``OutcomeStatus.UNRESOLVED`` (never ``EMPTY``/``COMPLETE``), overlapping
responses emit ``OutcomeStatus.SUCCESS`` on covered bounds plus disjoint
``OutcomeStatus.UNRESOLVED`` outcomes for pre-retention or post-latest gaps,
and ``CALENDAR_DATE`` products (``PTM_Q``, ``PTM_W``) align covered bounds to
full calendar days so the latest published day is never split at ``00:00:00``.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema, ZoneValue
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.source_annotations import AnnotationBundle
from rivretrieve._internal.source_series import (
    ClippingAxis,
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    admission,
    stable_id,
)

from .config import DeRlpSeriesRoute
from .plugin import PROVIDER_ID
from .series import validate_station_id

_UNKNOWN_TIME_ZONE = ZoneValue("unknown").value
_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
_ONE_US = timedelta(microseconds=1)

# Conservative timezone-honest margins inside empirically observed rolling buffers
# (~729 days for PTM, ~91 days for P15), absorbing UTC-vs-local offset without
# asserting a specific time zone (Step 3 time_zone = SOURCE_SILENT).
_RETENTION_SAFE: dict[str, timedelta] = {
    "PTM": timedelta(days=725),
    "P15": timedelta(days=88),
}
_PAST_SAFE_MARGIN: dict[str, timedelta] = {
    "PTM": timedelta(days=2),
    "P15": timedelta(hours=4),
}


def _default_scope(payload: Payload, station: str, product: ProductId) -> SeriesScope:
    return payload.scope or SeriesScope(
        provider_ids=(str(PROVIDER_ID),),
        station_ids=(station,),
        product_ids=(str(product),),
    )


def _numeric_or_none(entry: dict[str, object]) -> float | None:
    if "Value" not in entry:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation is missing required field 'Value'")
    value = entry["Value"]
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation field 'Value' must be numeric or null")
    try:
        numeric = float(value)
    except OverflowError as error:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} observation field 'Value' must be finite numeric or null"
        ) from error
    if not isfinite(numeric):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation field 'Value' must be finite numeric or null")
    return numeric


def _extract_columns(
    records: list[object],
    *,
    station: str,
    expected_parameter: str,
) -> tuple[list[datetime], list[float | None]]:
    times: list[datetime] = []
    values: list[float | None] = []

    for item in records:
        if not isinstance(item, dict):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation record must be a JSON object")
        entry = cast("dict[str, object]", item)

        record_id = entry.get("id")
        if type(record_id) is not int:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation requires an integer 'id' field")

        record_station = entry.get("Station")
        if not isinstance(record_station, str) or record_station != station:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} observation 'Station' {record_station!r} does not match requested station {station!r}"
            )

        parameter = entry.get("Parameter")
        if not isinstance(parameter, str) or parameter != expected_parameter:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} observation 'Parameter' {parameter!r} does not match expected {expected_parameter!r}"
            )

        raw_timestamp = entry.get("Timestamp")
        if not isinstance(raw_timestamp, str) or not _TIMESTAMP_RE.match(raw_timestamp):
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} observation 'Timestamp' must be naive YYYY-MM-DD HH:MM:SS, got {raw_timestamp!r}"
            )
        try:
            timestamp = datetime.strptime(raw_timestamp, "%Y-%m-%d %H:%M:%S")
        except ValueError as error:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} observation 'Timestamp' is not a valid calendar timestamp: {raw_timestamp!r}"
            ) from error

        times.append(timestamp)
        values.append(_numeric_or_none(entry))

    return times, values


def _covered_bounds(
    window: SeriesWindow,
    times: list[datetime],
    retrieved: datetime | None,
    *,
    resolution: str,
    clipping_axis: ClippingAxis,
) -> tuple[datetime, datetime] | None:
    min_time = min(times)
    max_time = max(times)
    if clipping_axis is ClippingAxis.CALENDAR_DATE:
        obs_start = datetime(min_time.year, min_time.month, min_time.day, 0, 0, 0)
        obs_end = datetime(max_time.year, max_time.month, max_time.day, 23, 59, 59, 999999)
    else:
        obs_start = min_time
        obs_end = max_time

    if obs_end < window.start or obs_start > window.end:
        return None

    if retrieved is not None:
        retrieved_naive = retrieved.astimezone(UTC).replace(tzinfo=None) if retrieved.tzinfo is not None else retrieved
        retention_safe_start = retrieved_naive - _RETENTION_SAFE[resolution]
        past_safe_end = retrieved_naive - _PAST_SAFE_MARGIN[resolution]
        covered_start = window.start if window.start >= retention_safe_start else max(window.start, obs_start)
        covered_end = window.end if window.end <= past_safe_end else min(window.end, obs_end)
    else:
        covered_start = max(window.start, obs_start)
        covered_end = min(window.end, obs_end)

    if covered_start > covered_end:
        return None
    return covered_start, covered_end


def _append_disjoint_unresolved_bounds(
    outcomes: list[RetrievalOutcome],
    *,
    acquisition_id: str,
    definition: SourceSeries,
    facts_id: str,
    station: str,
    product: ProductId,
    window: SeriesWindow,
    covered_start: datetime,
    covered_end: datetime,
    retrieved: datetime | None,
) -> None:
    if window.start < covered_start:
        pre_end = min(window.end, covered_start - _ONE_US)
        if window.start <= pre_end:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acquisition_id, definition.series_id, facts_id, "pre-gap"),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=product,
                    window=SeriesWindow(start=window.start, end=pre_end, axis=window.axis),
                    facts_ids=(facts_id,),
                    status=OutcomeStatus.UNRESOLVED,
                    reason=(
                        f"Requested start {window.start.isoformat()} precedes safe rolling-window "
                        f"coverage at {covered_start.isoformat()}"
                    ),
                    retrieved_at=retrieved,
                )
            )
    if window.end > covered_end:
        post_start = max(window.start, covered_end + _ONE_US)
        if post_start <= window.end:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acquisition_id, definition.series_id, facts_id, "post-gap"),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=product,
                    window=SeriesWindow(start=post_start, end=window.end, axis=window.axis),
                    facts_ids=(facts_id,),
                    status=OutcomeStatus.UNRESOLVED,
                    reason=(
                        f"Requested end {window.end.isoformat()} extends past safe rolling-window "
                        f"coverage at {covered_end.isoformat()}"
                    ),
                    retrieved_at=retrieved,
                )
            )


def _parse_records(
    payload: Payload,
    station: str,
    product: ProductId,
    route: DeRlpSeriesRoute,
) -> ParsedSeries:
    try:
        document = json.loads(payload.content)
    except (ValueError, UnicodeDecodeError) as error:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response is not valid JSON") from error
    if not isinstance(document, list):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response must be a JSON array")
    records = cast("list[object]", document)
    del document

    matches = tuple(
        item for item in payload.known_series if item.station_id == station and item.product_id == str(product)
    )
    if len(matches) > 1:
        raise FatalContractError(f"{PROVIDER_ID} payload matches more than one known source series")

    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None

    if not matches:
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, "unresolved"),
            series_id=None,
            station_id=station,
            product_id=product,
            window=window,
            status=OutcomeStatus.UNRESOLVED,
            reason="No established source-series identity for this station and product",
            retrieved_at=retrieved,
        )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,))

    definition = matches[0]
    if len(definition.facts) != 1:
        raise FatalContractError(f"{PROVIDER_ID} source series requires exactly one physical-fact segment")
    fact = definition.facts[0]
    decision = admission(fact)
    scope = _default_scope(payload, station, product)
    evidence = f"source-call:{payload.acquisition_id}"

    if decision.status != "supported":
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id),
            series_id=definition.series_id,
            station_id=station,
            product_id=product,
            window=window,
            facts_ids=(fact.facts_id,),
            status=OutcomeStatus.UNSUPPORTED,
            reason=decision.reason,
            retrieved_at=retrieved,
        )
        inventory = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, "inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.COMPLETE,
            access=str(product),
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
        )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (definition,), (inventory,), (outcome,))

    times, values = _extract_columns(records, station=station, expected_parameter=route.parameter)

    if not times:
        reason = "Empty LfU RLP REST v01 rolling-window response does not establish interval coverage"
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "empty-unresolved"),
            series_id=definition.series_id,
            station_id=station,
            product_id=product,
            window=window,
            facts_ids=(fact.facts_id,),
            status=OutcomeStatus.UNRESOLVED,
            reason=reason,
            retrieved_at=retrieved,
        )
        inventory = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, "empty-inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.INCOMPLETE,
            access=str(product),
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (definition,), (inventory,), (outcome,))

    source_unit = fact.source_unit.value
    assert source_unit is not None
    rows_df = build_rows_frame(
        station_id=station,
        product_id=str(product),
        times=times,
        values=values,
        time_zone=_UNKNOWN_TIME_ZONE,
        series_id=definition.series_id,
        facts_id=fact.facts_id,
        source_unit=source_unit,
    )
    bounds = _covered_bounds(
        window,
        times,
        retrieved,
        resolution=route.resolution,
        clipping_axis=fact.clipping_axis,
    )
    if bounds is None:
        reason = "Returned LfU RLP observations lie outside the requested window"
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "outside-window"),
            series_id=definition.series_id,
            station_id=station,
            product_id=product,
            window=window,
            facts_ids=(fact.facts_id,),
            status=OutcomeStatus.UNRESOLVED,
            reason=reason,
            retrieved_at=retrieved,
        )
        inventory = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, "inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.INCOMPLETE,
            access=str(product),
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(
            rows_df,
            (definition,),
            (inventory,),
            (outcome,),
            annotations=AnnotationBundle.empty(),
        )

    covered_start, covered_end = bounds
    covered_window = SeriesWindow(start=covered_start, end=covered_end, axis=window.axis)
    outcomes: list[RetrievalOutcome] = [
        RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id),
            series_id=definition.series_id,
            station_id=station,
            product_id=product,
            window=covered_window,
            facts_ids=(fact.facts_id,),
            status=OutcomeStatus.SUCCESS,
            retrieved_at=retrieved,
            coverage="interval",
        )
    ]
    _append_disjoint_unresolved_bounds(
        outcomes,
        acquisition_id=payload.acquisition_id,
        definition=definition,
        facts_id=fact.facts_id,
        station=station,
        product=product,
        window=window,
        covered_start=covered_start,
        covered_end=covered_end,
        retrieved=retrieved,
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, "inventory"),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (fact.facts_id,)),),
        completeness=InventoryCompleteness.COMPLETE,
        access=str(product),
        origin="response",
        acquired_at=retrieved,
        window=covered_window,
        evidence=(evidence,),
    )
    return ParsedSeries(
        rows_df,
        (definition,),
        (inventory,),
        tuple(outcomes),
        annotations=AnnotationBundle.empty(),
    )


def _failed_parsed(payload: Payload, station: str, product: ProductId, reason: str) -> ParsedSeries:
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    outcome_id = stable_id(payload.acquisition_id, "failed")
    outcome = RetrievalOutcome(
        outcome_id=outcome_id,
        series_id=None,
        station_id=station,
        product_id=product,
        window=window,
        status=OutcomeStatus.FAILED,
        reason=reason,
        retrieved_at=retrieved,
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=reason,
        details={
            "station_id": station,
            "product_id": str(product),
            "outcome_id": outcome_id,
        },
        provider_id=PROVIDER_ID,
    )
    return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,), (issue,))


def parse_records(
    payload: Payload,
    station: str,
    product: ProductId,
    route: DeRlpSeriesRoute,
) -> ParsedSeries:
    """Interpret payload bytes while bounding structural errors to ``OutcomeStatus.FAILED``."""
    try:
        return _parse_records(payload, station, product, route)
    except UnsupportedSourceStructureError as error:
        return _failed_parsed(payload, station, product, str(error))


def _validated_station_product_route(
    payload: Payload,
    config: ProviderConfig,
) -> tuple[str, ProductId, DeRlpSeriesRoute]:
    if len(payload.station_products) != 1:
        raise FatalContractError(f"{PROVIDER_ID} payload requires exactly one station and product")
    station, product = payload.station_products[0]
    checked_station = validate_station_id(station)
    coordinates = payload.source_coordinates.value
    if (
        not isinstance(coordinates, DeRlpSeriesRoute)
        or product not in config.products
        or config.products[product].coordinates.value != coordinates
    ):
        raise FatalContractError(f"{PROVIDER_ID} payload contradicts configured product coordinates")
    return checked_station, product, coordinates


def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
    """Interpret one LfU RLP REST v01 observation payload for the shared engine."""
    station, product, route = _validated_station_product_route(payload, config)
    return parse_records(payload, station, product, route)
