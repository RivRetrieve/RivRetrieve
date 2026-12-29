"""Decode one South Tyrol ``v1/timeseries`` JSON payload into rows and outcomes.

Each response is a JSON array of ``{"DATE": "YYYY-MM-DDTHH:MM:SS{CET|CEST}",
"VALUE": <number|null>}`` objects returned in strictly descending timestamp
order. ``DATE`` carries an explicit ``CET`` (``+01:00``) or ``CEST``
(``+02:00``) abbreviation; any other suffix is rejected via
``UnsupportedSourceStructureError``.

The server silently truncates responses at 120,000 rows (dropping the oldest
rows). If ``len(records) >= 120_000``, the payload is failed via
``UnsupportedSourceStructureError`` so truncated intervals are never cached
as complete coverage.

Empty responses (``[]``) whose requested window ends at or before
``retrieved_local - 1h`` are recorded as ``OutcomeStatus.SUCCESS`` with
``coverage="interval"``; empty responses touching near-realtime or future time
are recorded as ``OutcomeStatus.UNRESOLVED`` so future time is never cached as
permanently empty.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from math import isfinite
from typing import cast
from zoneinfo import ZoneInfo

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    admission,
    reuse_known_series,
    stable_id,
)

from .plugin import PROVIDER_ID
from .series import SPECS_BY_PRODUCT_ID, source_series

ROW_CAP = 120_000
_ZONE = ZoneInfo("Europe/Rome")
_PAST_SAFE_MARGIN = timedelta(hours=1)
_ONE_US = timedelta(microseconds=1)
_SUFFIX_TO_OFFSET: dict[str, str] = {
    "CET": "+01:00",
    "CEST": "+02:00",
}


def _numeric_or_none(entry: dict[str, object], key: str) -> float | None:
    if key not in entry:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation is missing required field {key!r}")
    value = entry.get(key)
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation field {key!r} must be numeric or null")
    try:
        numeric = float(value)
    except OverflowError as error:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} observation field {key!r} must be numeric or null"
        ) from error
    if not isfinite(numeric):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation field {key!r} must be numeric or null")
    return numeric


def _parse_date(label: object) -> tuple[datetime, str]:
    if not isinstance(label, str) or len(label) < 22:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} observation DATE must be 'YYYY-MM-DDTHH:MM:SS{{CET|CEST}}'"
        )
    stamp_part = label[:19]
    suffix = label[19:]
    offset = _SUFFIX_TO_OFFSET.get(suffix)
    if offset is None or stamp_part[10] != "T":
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation DATE has unsupported zone suffix: {label!r}")
    try:
        dt = datetime.fromisoformat(stamp_part)
    except ValueError as error:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation DATE is invalid: {label!r}") from error
    if dt.tzinfo is not None:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation DATE must not embed an offset: {label!r}")
    return dt, offset


def _extract_columns(records: list[object]) -> tuple[list[datetime], list[float | None], list[str]]:
    times: list[datetime] = []
    values: list[float | None] = []
    time_zones: list[str] = []
    for item in records:
        if not isinstance(item, dict):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation must be a JSON object")
        entry = cast("dict[str, object]", item)
        dt, offset = _parse_date(entry.get("DATE"))
        times.append(dt)
        values.append(_numeric_or_none(entry, "VALUE"))
        time_zones.append(offset)
    return times, values, time_zones


def _default_scope(payload: Payload, station: str, product: ProductId) -> SeriesScope:
    return payload.scope or SeriesScope(
        provider_ids=(str(PROVIDER_ID),),
        station_ids=(station,),
        product_ids=(str(product),),
    )


def _resolve_definition(payload: Payload, station: str, product: ProductId) -> SourceSeries | None:
    spec = SPECS_BY_PRODUCT_ID.get(str(product))
    if spec is None:
        return None
    matches = tuple(
        item for item in payload.known_series if item.station_id == station and item.product_id == str(product)
    )
    if len(matches) > 1:
        raise FatalContractError(f"{PROVIDER_ID} payload matches more than one known source series")
    if matches:
        return matches[0]
    try:
        candidate = source_series(station, spec, origin="catalogue")
    except FatalContractError:
        return None
    return reuse_known_series(candidate, payload.known_series)


def _build_rows_frame(
    *,
    station: str,
    product: ProductId,
    definition: SourceSeries,
    times: list[datetime],
    values: list[float | None],
    time_zones: list[str],
) -> pl.DataFrame:
    n = len(times)
    if n == 0:
        return pl.DataFrame(schema=RowsSchema.polars_schema)
    fact = definition.facts[0]
    source_unit = fact.source_unit.value
    assert source_unit is not None
    # Server returns rows strictly descending; reverse to ascending order when building the frame.
    return pl.DataFrame(
        {
            "station_id": pl.repeat(station, n, dtype=pl.String, eager=True),
            "product_id": pl.repeat(str(product), n, dtype=pl.String, eager=True),
            "time": pl.Series("time", times[::-1], dtype=pl.Datetime("us")),
            "value": pl.Series("value", values[::-1], dtype=pl.Float64),
            "time_zone": pl.Series("time_zone", time_zones[::-1], dtype=pl.String),
            "series_id": pl.repeat(definition.series_id, n, dtype=pl.String, eager=True),
            "facts_id": pl.repeat(fact.facts_id, n, dtype=pl.String, eager=True),
            "source_unit": pl.repeat(source_unit, n, dtype=pl.String, eager=True),
        },
        schema=RowsSchema.polars_schema,
    )


def _retrieved_local_naive(retrieved: datetime | None) -> datetime | None:
    if retrieved is None:
        return None
    if retrieved.tzinfo is None:
        return retrieved
    return retrieved.astimezone(_ZONE).replace(tzinfo=None)


def _covered_bounds(
    window: SeriesWindow,
    times: list[datetime],
    retrieved: datetime | None,
) -> tuple[datetime, datetime] | None:
    min_time = min(times)
    max_time = max(times)
    if max_time < window.start or min_time > window.end:
        return None
    retrieved_local = _retrieved_local_naive(retrieved)
    if retrieved_local is not None:
        past_safe_end = retrieved_local - _PAST_SAFE_MARGIN
        covered_start = window.start
        covered_end = window.end if window.end <= past_safe_end else min(window.end, max(max_time, past_safe_end))
    else:
        covered_start = window.start
        covered_end = min(window.end, max_time)
    if covered_start > covered_end:
        return None
    return covered_start, covered_end


def _parse_records(payload: Payload, station: str, product: ProductId) -> ParsedSeries:
    try:
        document = json.loads(payload.content)
    except (ValueError, UnicodeDecodeError) as error:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response is not valid JSON") from error
    if not isinstance(document, list):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response is not a JSON array")
    records = cast("list[object]", document)
    del document

    if len(records) >= ROW_CAP:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} v1/timeseries response returned {len(records)} rows (>= {ROW_CAP} silent truncation cap)"
        )

    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None

    definition = _resolve_definition(payload, station, product)
    if definition is None:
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

    times, values, time_zones = _extract_columns(records)
    retrieved_local = _retrieved_local_naive(retrieved)

    if not times:
        if retrieved_local is not None and window.end <= retrieved_local - _PAST_SAFE_MARGIN:
            outcome = RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "empty"),
                series_id=definition.series_id,
                station_id=station,
                product_id=product,
                window=window,
                facts_ids=(fact.facts_id,),
                status=OutcomeStatus.SUCCESS,
                retrieved_at=retrieved,
                coverage="interval",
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

        reason = f"Empty near-realtime or future {PROVIDER_ID} response does not establish interval coverage"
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

    rows_df = _build_rows_frame(
        station=station,
        product=product,
        definition=definition,
        times=times,
        values=values,
        time_zones=time_zones,
    )
    bounds = _covered_bounds(window, times, retrieved)
    if bounds is None:
        reason = f"Returned {PROVIDER_ID} observations lie outside the requested window"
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
        return ParsedSeries(rows_df, (definition,), (inventory,), (outcome,))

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
    if window.end > covered_end:
        post_start = max(window.start, covered_end + _ONE_US)
        if post_start <= window.end:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "post-gap"),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=product,
                    window=SeriesWindow(start=post_start, end=window.end, axis=window.axis),
                    facts_ids=(fact.facts_id,),
                    status=OutcomeStatus.UNRESOLVED,
                    reason=(
                        f"Requested end {window.end.isoformat()} extends past safe covered horizon "
                        f"at {covered_end.isoformat()}"
                    ),
                    retrieved_at=retrieved,
                )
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
    return ParsedSeries(rows_df, (definition,), (inventory,), tuple(outcomes))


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


def parse_records(payload: Payload, station: str, product: ProductId) -> ParsedSeries:
    """Interpret pre-decoded payload content while isolating structural errors as failures."""
    try:
        return _parse_records(payload, station, product)
    except UnsupportedSourceStructureError as error:
        return _failed_parsed(payload, station, product, str(error))


def _validated_station_product(payload: Payload, config: ProviderConfig) -> tuple[str, ProductId]:
    if len(payload.station_products) != 1:
        raise FatalContractError(f"{PROVIDER_ID} payload requires exactly one station and product")
    station, product = payload.station_products[0]
    coordinates = payload.source_coordinates.value
    if product not in config.products or config.products[product].coordinates.value != coordinates:
        raise FatalContractError(f"{PROVIDER_ID} payload contradicts configured product coordinates")
    return station, product


def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
    """Interpret one South Tyrol ``v1/timeseries`` payload for the shared engine."""
    station, product = _validated_station_product(payload, config)
    return parse_records(payload, station, product)


__all__ = ["ROW_CAP", "parse", "parse_records"]
