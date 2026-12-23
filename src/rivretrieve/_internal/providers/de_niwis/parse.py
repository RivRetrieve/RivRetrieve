"""Decode one Germany BfG/LAWA NIWIS (``de_niwis``) observation JSON payload into rows, annotations, and outcomes.

Each ``/api/daten/{abfluss|wasserstand}`` response is a JSON array of
``{"messstelleNr", "datum", "messwert", "einheit", "flag"}`` objects sorted
descending by ``datum`` and capped by the server at 15,000 rows.

- Any response with ``len(records) >= ROW_CAP`` (15,000), malformed JSON,
  cross-station ``messstelleNr`` mismatch, duplicate ``datum``, or invalid row
  schema fails closed via ``UnsupportedSourceStructureError`` ->
  ``OutcomeStatus.FAILED`` with ``source.unsupported_structure``.
- ``-777.0`` and ``null`` values are masked from ``rows`` while preserved as
  unmeasured slots with verbatim ``flag`` strings in
  ``DE_NIWIS_OBSERVATION_SCHEMA`` via ``ObservationAnnotationTable.from_slot_rows``.
- Empty ``HTTP 200 []`` responses and uncovered prefix/tail bounds outside
  ``[min(datum), max(datum)]`` map to ``OutcomeStatus.UNRESOLVED`` so lagging
  state uploads, pre-1991 windows, and unserved pairs never poison the local
  cache with permanent emptiness. Non-empty responses whose rows are all
  explicit ``-777.0`` / ``null`` sentinel slots map to ``OutcomeStatus.EMPTY``
  (``coverage="interval"``) with all slot annotations preserved.
"""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.providers.de_niwis.annotations import (
    DE_NIWIS_OBSERVATION_SCHEMA,
    build_observation_annotations,
)
from rivretrieve._internal.providers.de_niwis.config import ROW_CAP
from rivretrieve._internal.providers.de_niwis.series import (
    PRODUCT_SPECS,
    PROVIDER_ID,
    classify_observation_row,
    source_series,
    validate_station_id,
)
from rivretrieve._internal.source_annotations import AnnotationBundle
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

_PROVIDER_ID = ProviderId(PROVIDER_ID)
_ONE_US = timedelta(microseconds=1)


def _default_scope(payload: Payload, station: str, product: ProductId) -> SeriesScope:
    return payload.scope or SeriesScope(
        provider_ids=(PROVIDER_ID,),
        station_ids=(station,),
        product_ids=(str(product),),
    )


def _resolve_definition(payload: Payload, station: str, product: ProductId) -> SourceSeries | None:
    product_str = str(product)
    if product_str not in PRODUCT_SPECS:
        return None
    matches = tuple(
        item for item in payload.known_series if item.station_id == station and item.product_id == product_str
    )
    if len(matches) > 1:
        raise FatalContractError(f"de_niwis payload matches more than one known source series for {station!r}")
    if matches:
        return matches[0]
    # Stage (wasserstand) vertical_datum (hoehensystem) is not published in observation JSON;
    # never guess a datum when known_series omits this station.
    if product_str != "abfluss":
        return None
    return reuse_known_series(source_series(station, "abfluss", origin="response"), payload.known_series)


def _extract_sorted_slots(
    records: list[object],
    *,
    station: str,
    product_id: str,
) -> tuple[list[datetime], list[bool], list[float | None], list[str | None]]:
    times: list[datetime] = []
    measured: list[bool] = []
    values: list[float | None] = []
    flags: list[str | None] = []
    seen_dates: set[datetime] = set()
    strictly_ascending = True
    strictly_descending = True
    prev_dt: datetime | None = None

    for item in records:
        if not isinstance(item, dict):
            raise UnsupportedSourceStructureError(f"de_niwis {product_id} observation must be a JSON object")
        entry = cast("dict[str, object]", item)
        row_station = entry.get("messstelleNr")
        if row_station != station:
            raise UnsupportedSourceStructureError(
                f"de_niwis {product_id} row messstelleNr {row_station!r} contradicts requested station {station!r}"
            )
        classified = classify_observation_row(entry, product_id=product_id)
        obs_dt = classified.observation_date
        if obs_dt in seen_dates:
            raise UnsupportedSourceStructureError(
                f"de_niwis {product_id} response contains duplicate datum {obs_dt.date().isoformat()!r}"
            )
        seen_dates.add(obs_dt)
        if prev_dt is not None:
            if obs_dt <= prev_dt:
                strictly_ascending = False
            if obs_dt >= prev_dt:
                strictly_descending = False
        prev_dt = obs_dt
        times.append(obs_dt)
        measured.append(classified.measured)
        values.append(classified.value)
        flags.append(classified.flag)

    if len(times) > 1 and not strictly_ascending:
        if strictly_descending:
            times.reverse()
            measured.reverse()
            values.reverse()
            flags.reverse()
        else:
            order = sorted(range(len(times)), key=times.__getitem__)
            times = [times[i] for i in order]
            measured = [measured[i] for i in order]
            values = [values[i] for i in order]
            flags = [flags[i] for i in order]

    return times, measured, values, flags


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
        product_id=str(product),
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
        provider_id=_PROVIDER_ID,
    )
    return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,), (issue,))


def _parse_records(payload: Payload, station: str, product: ProductId) -> ParsedSeries:
    try:
        document = json.loads(payload.content)
    except (ValueError, UnicodeDecodeError) as error:
        raise UnsupportedSourceStructureError("de_niwis response is not valid UTF-8 JSON") from error
    if not isinstance(document, list):
        raise UnsupportedSourceStructureError("de_niwis response must be a JSON array")
    records = cast("list[object]", document)
    del document

    if len(records) >= ROW_CAP:
        raise UnsupportedSourceStructureError(
            f"de_niwis {product} response returned {len(records)} rows (>= {ROW_CAP} silent truncation cap)"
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
            product_id=str(product),
            window=window,
            status=OutcomeStatus.UNRESOLVED,
            reason="No established source-series identity for this station and product",
            retrieved_at=retrieved,
        )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,))

    if len(definition.facts) != 1:
        raise FatalContractError("de_niwis source series requires exactly one physical-fact segment")
    fact = definition.facts[0]
    decision = admission(fact)
    scope = _default_scope(payload, station, product)
    evidence = f"source-call:{payload.acquisition_id}"
    access = f"api/daten/{product}"

    if decision.status != "supported":
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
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
            access=access,
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
        )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (definition,), (inventory,), (outcome,))

    if not records:
        reason = "Empty NIWIS observation response does not establish permanent interval absence"
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "empty-unresolved"),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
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
            access=access,
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (definition,), (inventory,), (outcome,))

    all_times, all_measured, all_values, all_flags = _extract_sorted_slots(
        records,
        station=station,
        product_id=str(product),
    )
    del records

    meas_times: list[datetime] = []
    meas_values: list[float | None] = []
    measurement_indices: list[int | None] = []
    for dt, is_measured, val in zip(all_times, all_measured, all_values, strict=True):
        if is_measured:
            measurement_indices.append(len(meas_times))
            meas_times.append(dt)
            meas_values.append(val)
        else:
            measurement_indices.append(None)

    rows_df = build_rows_frame(
        station_id=station,
        product_id=str(product),
        times=meas_times,
        values=meas_values,
        time_zone="unknown",
        series_id=definition.series_id,
        facts_id=fact.facts_id,
        source_unit=fact.source_unit.value,
    )
    ann_table = build_observation_annotations(
        series_id=definition.series_id,
        facts_id=fact.facts_id,
        station_id=station,
        product_id=str(product),
        times=pl.Series("time", all_times, dtype=pl.Datetime("us")),
        measured=pl.Series("measured", all_measured, dtype=pl.Boolean),
        measurement_indices=measurement_indices,
        flags=pl.Series("flag", all_flags, dtype=pl.String),
    )
    annotations = AnnotationBundle(observation_tables={DE_NIWIS_OBSERVATION_SCHEMA.schema_id: ann_table})

    first_day = datetime.combine(all_times[0].date(), time.min)
    last_day = datetime.combine(all_times[-1].date(), time.max)
    covered_start = max(window.start, first_day)
    covered_end = min(window.end, last_day)

    if covered_start > covered_end:
        reason = "Returned NIWIS observations lie outside the requested window"
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "outside-window"),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
            window=window,
            facts_ids=(fact.facts_id,),
            status=OutcomeStatus.UNRESOLVED,
            reason=reason,
            retrieved_at=retrieved,
        )
        inventory = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, "outside-inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.INCOMPLETE,
            access=access,
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(rows_df, (definition,), (inventory,), (outcome,), (), annotations)

    covered_window = SeriesWindow(start=covered_start, end=covered_end, axis=window.axis)
    status = OutcomeStatus.EMPTY if rows_df.is_empty() else OutcomeStatus.SUCCESS
    outcomes: list[RetrievalOutcome] = [
        RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "interval", status),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
            window=covered_window,
            facts_ids=(fact.facts_id,),
            status=status,
            retrieved_at=retrieved,
            coverage="interval",
        )
    ]
    if window.start < covered_start:
        pre_end = min(window.end, covered_start - _ONE_US)
        if window.start <= pre_end:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "pre-gap"),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=str(product),
                    window=SeriesWindow(start=window.start, end=pre_end, axis=window.axis),
                    facts_ids=(fact.facts_id,),
                    status=OutcomeStatus.UNRESOLVED,
                    reason=(
                        f"Requested start {window.start.isoformat()} precedes first returned NIWIS slot "
                        f"at {covered_start.isoformat()}"
                    ),
                    retrieved_at=retrieved,
                )
            )
    if window.end > covered_end:
        post_start = max(window.start, covered_end + _ONE_US)
        if post_start <= window.end:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "post-gap"),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=str(product),
                    window=SeriesWindow(start=post_start, end=window.end, axis=window.axis),
                    facts_ids=(fact.facts_id,),
                    status=OutcomeStatus.UNRESOLVED,
                    reason=(
                        f"Requested end {window.end.isoformat()} extends past latest returned NIWIS slot "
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
        access=access,
        origin="response",
        acquired_at=retrieved,
        window=covered_window,
        evidence=(evidence,),
    )
    return ParsedSeries(rows_df, (definition,), (inventory,), tuple(outcomes), (), annotations)


def parse_records(payload: Payload, station: str, product: ProductId) -> ParsedSeries:
    """Interpret one NIWIS observation payload while isolating structural errors as failures."""
    try:
        return _parse_records(payload, station, product)
    except UnsupportedSourceStructureError as error:
        return _failed_parsed(payload, station, product, str(error))


def _validated_station_product(payload: Payload, config: ProviderConfig) -> tuple[str, ProductId]:
    if len(payload.station_products) != 1:
        raise FatalContractError("de_niwis payload requires exactly one station and product")
    station, product = payload.station_products[0]
    clean_station = validate_station_id(station)
    coordinates = payload.source_coordinates.value
    if product not in config.products or config.products[product].coordinates.value != coordinates:
        raise FatalContractError("de_niwis payload contradicts configured product coordinates")
    return clean_station, product


def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
    """Interpret one NIWIS ``/api/daten`` observation payload for the shared engine."""
    station, product = _validated_station_product(payload, config)
    return parse_records(payload, station, product)


__all__ = ["parse", "parse_records"]
