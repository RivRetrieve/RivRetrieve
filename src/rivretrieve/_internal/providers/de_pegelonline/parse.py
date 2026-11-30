"""Decode one PEGELONLINE `measurements.json` response body into rows and outcomes.

Split from `fetch.py` to match every other live-`fetch`/`parse` provider in this
codebase (`ch_foen`, `lt_lhmt`, `au_bom`, etc.): `fetch.py` keeps request
planning while `PegelOnlineRequestPlanner` wires `parse()` directly as
`interpret_payload`, and `driver.py` also calls `parse(payload, config)` when
reusing a cached or replayed payload, deriving `(station, product)` from
`payload.station_products[0]`.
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
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.de_pegelonline.annotations import DE_PEGELONLINE_TRM_SCHEMA
from rivretrieve._internal.source_annotations import (
    OBSERVATION_STRUCTURAL_SCHEMA,
    AnnotationBundle,
    ObservationAnnotationTable,
)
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
    stable_id,
)

# TRM and TRM_WT (and only these two) additionally publish a per-observation
# "difference" field (change from the previous day's scheduled reading),
# matching step 3's DE_PEGELONLINE_TRM_SCHEMA annotation (live-verified for TRM).
_TRM_PRODUCTS = frozenset({"TRM", "TRM_WT"})
_ZONE = ZoneInfo("Europe/Berlin")
_RETENTION_SAFE_DAYS = timedelta(days=29)
_PAST_SAFE_MARGIN = timedelta(hours=1)
_ONE_US = timedelta(microseconds=1)
_VALID_OFFSETS = {timedelta(hours=1): "+01:00", timedelta(hours=2): "+02:00"}


def _numeric_or_none(entry: dict[str, object], key: str, *, required: bool = True) -> float | None:
    if key not in entry:
        if not required:
            return None
        raise UnsupportedSourceStructureError(f"de_pegelonline observation is missing required field {key!r}")
    value = entry.get(key)
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise UnsupportedSourceStructureError(f"de_pegelonline observation field {key!r} must be numeric or null")
    try:
        numeric = float(value)
    except OverflowError as error:
        raise UnsupportedSourceStructureError(
            f"de_pegelonline observation field {key!r} must be numeric or null"
        ) from error
    if not isfinite(numeric):
        raise UnsupportedSourceStructureError(f"de_pegelonline observation field {key!r} must be numeric or null")
    return numeric


def _default_scope(payload: Payload, station: str, product: ProductId) -> SeriesScope:
    return payload.scope or SeriesScope(
        provider_ids=("de_pegelonline",),
        station_ids=(station,),
        product_ids=(str(product),),
    )


def _extract_columns(
    records: list[object],
    *,
    product: ProductId,
) -> tuple[list[datetime], list[float | None], list[str], list[float | None]]:
    product_str = str(product)
    track_difference = product_str in _TRM_PRODUCTS
    require_difference = product_str == "TRM"
    times: list[datetime] = []
    values: list[float | None] = []
    time_zones: list[str] = []
    differences: list[float | None] = []

    for item in records:
        if not isinstance(item, dict):
            raise UnsupportedSourceStructureError("de_pegelonline observation must be an object")
        entry = cast("dict[str, object]", item)
        label = entry.get("timestamp")
        if not isinstance(label, str):
            raise UnsupportedSourceStructureError("de_pegelonline observation requires a string timestamp")
        try:
            timestamp = datetime.fromisoformat(label)
        except ValueError as error:
            raise UnsupportedSourceStructureError("de_pegelonline observation timestamp is invalid") from error
        offset = timestamp.utcoffset() if timestamp.tzinfo is not None else None
        time_zone = _VALID_OFFSETS.get(offset) if offset is not None else None
        if time_zone is None:
            raise UnsupportedSourceStructureError(
                "de_pegelonline observation timestamp must carry the Europe/Berlin +01:00 or +02:00 offset"
            )
        times.append(timestamp.replace(tzinfo=None))
        values.append(_numeric_or_none(entry, "value"))
        time_zones.append(time_zone)
        if track_difference:
            differences.append(_numeric_or_none(entry, "difference", required=require_difference))

    return times, values, time_zones, differences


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
    return pl.DataFrame(
        {
            "station_id": pl.repeat(station, n, dtype=pl.String, eager=True),
            "product_id": pl.repeat(str(product), n, dtype=pl.String, eager=True),
            "time": pl.Series("time", times, dtype=pl.Datetime("us")),
            "value": pl.Series("value", values, dtype=pl.Float64),
            "time_zone": pl.Series("time_zone", time_zones, dtype=pl.String),
            "series_id": pl.repeat(definition.series_id, n, dtype=pl.String, eager=True),
            "facts_id": pl.repeat(fact.facts_id, n, dtype=pl.String, eager=True),
            "source_unit": pl.repeat(source_unit, n, dtype=pl.String, eager=True),
        },
        schema=RowsSchema.polars_schema,
    )


def _build_annotations(
    *,
    station: str,
    product: ProductId,
    definition: SourceSeries,
    times: list[datetime],
    time_zones: list[str],
    differences: list[float | None],
) -> AnnotationBundle:
    n = len(times)
    if not differences or n == 0:
        return AnnotationBundle.empty()
    fact = definition.facts[0]
    ann_frame = pl.DataFrame(
        {
            "series_id": pl.repeat(definition.series_id, n, dtype=pl.String, eager=True),
            "facts_id": pl.repeat(fact.facts_id, n, dtype=pl.String, eager=True),
            "station_id": pl.repeat(station, n, dtype=pl.String, eager=True),
            "product_id": pl.repeat(str(product), n, dtype=pl.String, eager=True),
            "time": pl.Series("time", times, dtype=pl.Datetime("us")),
            "time_zone": pl.Series("time_zone", time_zones, dtype=pl.String),
            "measured": pl.repeat(True, n, dtype=pl.Boolean, eager=True),
            "difference": pl.Series("difference", differences, dtype=pl.Float64),
        },
        schema={**OBSERVATION_STRUCTURAL_SCHEMA, **DE_PEGELONLINE_TRM_SCHEMA.polars_schema()},
    )
    ann_table = ObservationAnnotationTable.from_rows(
        schema=DE_PEGELONLINE_TRM_SCHEMA,
        rows=ann_frame,
        measurement_indices=list(range(n)),
    )
    return AnnotationBundle(observation_tables={DE_PEGELONLINE_TRM_SCHEMA.schema_id: ann_table})


def _covered_bounds(
    window: SeriesWindow,
    times: list[datetime],
    retrieved: datetime | None,
) -> tuple[datetime, datetime] | None:
    min_time = min(times)
    max_time = max(times)
    if max_time < window.start or min_time > window.end:
        return None
    if retrieved is not None:
        retrieved_local = retrieved.astimezone(_ZONE).replace(tzinfo=None)
        retention_safe_start = retrieved_local - _RETENTION_SAFE_DAYS
        past_safe_end = retrieved_local - _PAST_SAFE_MARGIN
        covered_start = window.start if window.start >= retention_safe_start else max(window.start, min_time)
        covered_end = window.end if window.end <= past_safe_end else min(window.end, max_time)
    else:
        covered_start = max(window.start, min_time)
        covered_end = min(window.end, max_time)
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


def _parse_records(payload: Payload, station: str, product: ProductId) -> ParsedSeries:
    """Interpret one station/product's pre-decoded `measurements.json` response."""
    try:
        document = json.loads(payload.content)
    except (ValueError, UnicodeDecodeError) as error:
        raise UnsupportedSourceStructureError("de_pegelonline response is not valid JSON") from error
    if not isinstance(document, list):
        raise UnsupportedSourceStructureError("de_pegelonline response is not a JSON array")
    records = cast("list[object]", document)
    del document

    matches = tuple(
        item for item in payload.known_series if item.station_id == station and item.product_id == str(product)
    )
    if len(matches) > 1:
        raise FatalContractError("de_pegelonline payload matches more than one known source series")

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
        raise FatalContractError("de_pegelonline source series requires exactly one physical-fact segment")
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

    times, values, time_zones, differences = _extract_columns(records, product=product)

    if not times:
        reason = "Empty PEGELONLINE rolling-window response does not establish interval coverage"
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
    annotations = _build_annotations(
        station=station,
        product=product,
        definition=definition,
        times=times,
        time_zones=time_zones,
        differences=differences,
    )
    bounds = _covered_bounds(window, times, retrieved)
    if bounds is None:
        reason = "Returned PEGELONLINE observations lie outside the requested window"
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
        return ParsedSeries(rows_df, (definition,), (inventory,), (outcome,), annotations=annotations)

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
        annotations=annotations,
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
        provider_id=ProviderId("de_pegelonline"),
    )
    return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,), (issue,))


def parse_records(payload: Payload, station: str, product: ProductId) -> ParsedSeries:
    """Interpret pre-decoded payload content while preserving bounded failures."""
    try:
        return _parse_records(payload, station, product)
    except UnsupportedSourceStructureError as error:
        return _failed_parsed(payload, station, product, str(error))


def _validated_station_product(payload: Payload, config: ProviderConfig) -> tuple[str, ProductId]:
    """Derive and validate `(station, product)` for a single-pair payload."""
    if len(payload.station_products) != 1:
        raise FatalContractError("de_pegelonline payload requires exactly one station and product")
    station, product = payload.station_products[0]
    coordinates = payload.source_coordinates.value
    if product not in config.products or config.products[product].coordinates.value != coordinates:
        raise FatalContractError("de_pegelonline payload contradicts configured product coordinates")
    return station, product


def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
    """Interpret one `measurements.json` payload for the shared engine."""
    station, product = _validated_station_product(payload, config)
    return parse_records(payload, station, product)
