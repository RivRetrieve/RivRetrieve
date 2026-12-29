"""Decode LVĢMC CKAN ``datastore_search_sql`` payloads into rows and outcomes.

Decodes each JSON envelope once in ``parse_group`` when both
``stage_hourly_mean`` (``LIMEN``) and ``water_temperature_hourly_mean`` (``WTEMD``)
are co-requested for one station and window. Enforces rolling-window cache
safety (following ``de_pegelonline``) so empty responses outside or near the
edge of the rolling 365-day ``hidro_arhiva_dati`` archive never poison local
cache coverage, and fails closed if a response hits the 32,000-row silent
DataStore SQL cap.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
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

from .config import DATASTORE_SQL_ROW_CAP
from .plugin import PROVIDER_ID
from .series import (
    SPECS_BY_ABBREVIATION,
    SPECS_BY_PRODUCT_ID,
    source_series,
)

# Conservative bounds inside the rolling 365-day archive (updated once daily
# around 23:20 UTC with up to ~25 h lag before refresh).
_RETENTION_SAFE_DAYS = timedelta(days=360)
_PAST_SAFE_MARGIN = timedelta(days=2)
_ONE_US = timedelta(microseconds=1)
_ZERO_OFFSET = timedelta(0)


def _window_and_retrieved(payload: Payload) -> tuple[SeriesWindow, datetime | None]:
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    return window, retrieved


def _default_scope(payload: Payload, station: str, product: ProductId) -> SeriesScope:
    return payload.scope or SeriesScope(
        provider_ids=(str(PROVIDER_ID),),
        station_ids=(station,),
        product_ids=(str(product),),
    )


def _failed_parsed(
    payload: Payload,
    station: str,
    product: ProductId,
    *,
    code: str,
    reason: str,
) -> ParsedSeries:
    window, retrieved = _window_and_retrieved(payload)
    outcome_id = stable_id(payload.acquisition_id, station, str(product), "failed", code)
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
        code=code,
        message=reason,
        details={
            "station_id": station,
            "product_id": str(product),
            "outcome_id": outcome_id,
        },
        provider_id=PROVIDER_ID,
    )
    return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,), (issue,))


def _decode_records(content: bytes) -> list[object]:
    try:
        document = json.loads(content)
    except (UnicodeDecodeError, ValueError) as error:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response is not valid JSON") from error
    if not isinstance(document, dict):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response must be a JSON object")
    if document.get("success") is not True:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} CKAN DataStore response reported success=false")
    result = document.get("result")
    if not isinstance(result, dict):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} CKAN DataStore response is missing result object")
    records = result.get("records")
    if not isinstance(records, list):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} CKAN DataStore response is missing result.records list")
    return cast("list[object]", records)


def _parse_utc_timestamp(raw: object, index: int) -> datetime:
    if not isinstance(raw, str):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} record {index} DATETIME must be a string")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as error:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} record {index} DATETIME is not valid ISO-8601") from error
    if parsed.tzinfo is not None:
        if parsed.utcoffset() != _ZERO_OFFSET:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} record {index} DATETIME carries a non-UTC offset")
        return parsed.replace(tzinfo=None)
    return parsed


def _parse_value(entry: dict[str, object], index: int) -> float | None:
    if "VALUE" not in entry:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} record {index} is missing VALUE")
    raw = entry["VALUE"]
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} record {index} VALUE must be numeric or null")
    try:
        numeric = float(raw)
    except OverflowError as error:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} record {index} VALUE overflows float64") from error
    if not isfinite(numeric):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} record {index} VALUE must be finite")
    return numeric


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
        retrieved_utc = (retrieved.astimezone(UTC) if retrieved.tzinfo is not None else retrieved).replace(tzinfo=None)
        retention_safe_start = retrieved_utc - _RETENTION_SAFE_DAYS
        past_safe_end = retrieved_utc - _PAST_SAFE_MARGIN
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


def _assemble_pair(
    payload: Payload,
    *,
    station: str,
    product: ProductId,
    times: list[datetime],
    values: list[float | None],
) -> ParsedSeries:
    window, retrieved = _window_and_retrieved(payload)
    definition = reuse_known_series(source_series(station, str(product)), payload.known_series)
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

    if not times:
        reason = "Empty LVĢMC rolling-window response does not establish interval coverage"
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

    rows_df = build_rows_frame(
        station_id=station,
        product_id=str(product),
        times=times,
        values=values,
        time_zone="+00:00",
        series_id=definition.series_id,
        facts_id=fact.facts_id,
        source_unit=fact.source_unit.value,
    )
    bounds = _covered_bounds(window, times, retrieved)
    if bounds is None:
        reason = "Returned LVĢMC observations lie outside the requested window"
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
    return ParsedSeries(rows_df, (definition,), (inventory,), tuple(outcomes))


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    provider_config: ProviderConfig,
) -> dict[tuple[str, ProductId], ParsedSeries]:
    """Decode one coalesced station payload once into independent per-product results."""
    if not pair_payloads:
        raise FatalContractError(f"{PROVIDER_ID} payload must contain at least one station-product pair")
    stations = {station for station, _ in pair_payloads}
    if len(stations) != 1:
        raise FatalContractError(f"{PROVIDER_ID} payload must contain exactly one station")
    station = next(iter(stations))
    for _, product in pair_payloads:
        if product not in provider_config.products or str(product) not in SPECS_BY_PRODUCT_ID:
            raise FatalContractError(f"{PROVIDER_ID} payload references unsupported product: {product!r}")

    try:
        records = _decode_records(payload.content)
    except UnsupportedSourceStructureError as error:
        return {
            pair: _failed_parsed(pair_payload, pair[0], pair[1], code="source.unsupported_structure", reason=str(error))
            for pair, pair_payload in pair_payloads.items()
        }

    if len(records) >= DATASTORE_SQL_ROW_CAP:
        reason = (
            f"LVĢMC CKAN DataStore SQL response reached the {DATASTORE_SQL_ROW_CAP}-row cap; "
            "refusing potentially truncated output"
        )
        return {
            pair: _failed_parsed(pair_payload, pair[0], pair[1], code="source.response_truncated", reason=reason)
            for pair, pair_payload in pair_payloads.items()
        }

    requested_abbrs = {SPECS_BY_PRODUCT_ID[str(product)].abbreviation for _, product in pair_payloads}
    times_by_abbr: dict[str, list[datetime]] = {abbr: [] for abbr in requested_abbrs}
    values_by_abbr: dict[str, list[float | None]] = {abbr: [] for abbr in requested_abbrs}

    try:
        for index, raw_item in enumerate(records):
            if not isinstance(raw_item, dict):
                raise UnsupportedSourceStructureError(f"{PROVIDER_ID} record {index} must be a JSON object")
            entry = cast("dict[str, object]", raw_item)
            row_station = entry.get("STATION_ID")
            if row_station != station:
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} record {index} STATION_ID {row_station!r} does not match requested station {station!r}"
                )
            abbr = entry.get("ABBREVIATION")
            if not isinstance(abbr, str):
                raise UnsupportedSourceStructureError(f"{PROVIDER_ID} record {index} ABBREVIATION must be a string")
            if abbr not in requested_abbrs:
                if abbr in SPECS_BY_ABBREVIATION:
                    continue
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} record {index} returned unexpected ABBREVIATION {abbr!r}"
                )
            timestamp = _parse_utc_timestamp(entry.get("DATETIME"), index)
            value = _parse_value(entry, index)
            times_by_abbr[abbr].append(timestamp)
            values_by_abbr[abbr].append(value)
    except UnsupportedSourceStructureError as error:
        return {
            pair: _failed_parsed(pair_payload, pair[0], pair[1], code="source.unsupported_structure", reason=str(error))
            for pair, pair_payload in pair_payloads.items()
        }
    finally:
        del records

    results: dict[tuple[str, ProductId], ParsedSeries] = {}
    for pair, pair_payload in pair_payloads.items():
        pair_station, product = pair
        abbr = SPECS_BY_PRODUCT_ID[str(product)].abbreviation
        results[pair] = _assemble_pair(
            pair_payload,
            station=pair_station,
            product=product,
            times=times_by_abbr[abbr],
            values=values_by_abbr[abbr],
        )
    return results


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Interpret a single station-product ``datastore_search_sql`` payload."""
    if len(payload.station_products) != 1:
        raise FatalContractError(f"{PROVIDER_ID} single-pair parse requires exactly one station and product")
    pair = payload.station_products[0]
    return parse_group(payload, {pair: payload}, provider_config)[pair]
