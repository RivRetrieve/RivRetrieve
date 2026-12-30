"""Decode one LUBW UDO 4.0 ``EXPORTVIEWS`` JSON payload into columnar rows and honest coverage outcomes.

``DeBwRequestPlanner`` wires ``parse()`` directly as ``interpret_payload`` for
per-station JSON responses, and the shared driver calls ``parse(payload, config)``
when replaying cached payloads.

Validation delegates to ``de_bw.series.parse_payload_rows`` (exact columns,
dimension, parameter, ``messstellen_id``, German decimal comma, leading spaces,
space-after-minus, zero thousands separators, ``-999`` sentinel -> ``None``
preserving timestamps, verbatim finite negatives, strict ``DD.MM.YYYY HH:MM``
``00:00``/quarter-hour timestamps, and duplicate rejection); any structural
violation maps to a bounded ``OutcomeStatus.FAILED`` with issue code
``source.unsupported_structure``.

Coverage semantics:
- Empty ``HTTP 200`` ``values: []`` and non-overlapping responses emit
  ``OutcomeStatus.UNRESOLVED`` with ``InventoryCompleteness.INCOMPLETE`` (never
  ``EMPTY`` / ``COMPLETE``) because unmeasured series and unknown IDs are
  wire-identical.
- ``daily_discharge`` / ``daily_stage`` (``CALENDAR_DATE``) split observed
  bounds at a conservative timezone-honest 2-day past-safe UTC cutoff:
  historical days ``<= stable_end`` emit ``coverage="interval"`` (cached;
  ``EMPTY`` on zero-row internal gaps), while trailing mutating recent days
  (covering LUBW's live-mutating intraday partial daily mean for today) emit
  ``coverage="observations"`` with strictly window-filtered 3-tuple
  ``observation_keys`` (returned live and always re-fetched; ``UNRESOLVED`` on
  zero-row tail gaps).
- ``15min_discharge`` / ``15min_stage`` (``SOURCE_TIMESTAMP``, rolling 5-day
  raw buffer with 2-4 h lag) emit ``coverage="observations"`` with strictly
  window-filtered ``observation_keys`` (or ``UNRESOLVED`` + ``INCOMPLETE`` on
  zero-row internal gaps), preserving aged-out rows in the accumulated store
  while refreshing active queries.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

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

from .config import DeBwSeriesRoute
from .plugin import PROVIDER_ID
from .series import parse_payload_rows, validate_station_id

_UNKNOWN_TIME_ZONE = ZoneValue("unknown").value
_ONE_US = timedelta(microseconds=1)
_DAILY_PAST_SAFE_DAYS = 2


def _default_scope(payload: Payload, station: str, product: ProductId) -> SeriesScope:
    return payload.scope or SeriesScope(
        provider_ids=(str(PROVIDER_ID),),
        station_ids=(station,),
        product_ids=(str(product),),
    )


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
                        f"Requested start {window.start.isoformat()} precedes published LUBW UDO 4.0 "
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
                        f"Requested end {window.end.isoformat()} extends past published LUBW UDO 4.0 "
                        f"coverage at {covered_end.isoformat()}"
                    ),
                    retrieved_at=retrieved,
                )
            )


def _observation_keys_in_window(
    times: list[datetime],
    *,
    facts_id: str,
    start: datetime,
    end: datetime,
) -> tuple[tuple[str, datetime, str], ...]:
    return tuple(dict.fromkeys((facts_id, ts, _UNKNOWN_TIME_ZONE) for ts in times if start <= ts <= end))


def _failed_parsed(
    payload: Payload,
    station: str,
    product: ProductId,
    window: SeriesWindow,
    retrieved: datetime | None,
    reason: str,
) -> ParsedSeries:
    outcome_id = stable_id(payload.acquisition_id, station, str(product), "failed")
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


def _parse_validated(
    payload: Payload,
    station: str,
    product: ProductId,
) -> ParsedSeries:
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        axis=payload.acquisition_axis,
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None

    matches = tuple(
        item for item in payload.known_series if item.station_id == station and item.product_id == str(product)
    )
    if len(matches) > 1:
        raise FatalContractError(f"{PROVIDER_ID} payload matches more than one known source series")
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

    try:
        parsed_rows = parse_payload_rows(payload.content, product_id=str(product), station_id=station)
    except UnsupportedSourceStructureError as error:
        return _failed_parsed(payload, station, product, window, retrieved, str(error))

    if not parsed_rows:
        reason = "Empty LUBW UDO 4.0 EXPORTVIEWS response does not establish interval coverage"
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

    times = [row.timestamp for row in parsed_rows]
    values = [row.value for row in parsed_rows]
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

    min_time = min(times)
    max_time = max(times)
    if fact.clipping_axis is ClippingAxis.CALENDAR_DATE:
        obs_start = datetime.combine(min_time.date(), time.min)
        obs_end = datetime.combine(max_time.date(), time.max)
    else:
        obs_start = min_time
        obs_end = max_time

    if obs_end < window.start or obs_start > window.end:
        reason = "Returned LUBW UDO 4.0 observations lie outside the requested window"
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
            snapshot_id=stable_id(payload.acquisition_id, "outside-inventory"),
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

    outcomes: list[RetrievalOutcome] = []

    if fact.clipping_axis is ClippingAxis.CALENDAR_DATE:
        if retrieved is not None:
            stable_day = retrieved.astimezone(UTC).date() - timedelta(days=_DAILY_PAST_SAFE_DAYS)
            stable_end = datetime.combine(stable_day, time.max)
        else:
            stable_end = obs_end

        hist_start = max(window.start, obs_start)
        hist_end = min(window.end, obs_end, stable_end)
        if hist_start <= hist_end:
            has_hist_rows = any(hist_start <= ts <= hist_end for ts in times)
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "historical"),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=product,
                    window=SeriesWindow(start=hist_start, end=hist_end, axis=window.axis),
                    facts_ids=(fact.facts_id,),
                    status=OutcomeStatus.SUCCESS if has_hist_rows else OutcomeStatus.EMPTY,
                    retrieved_at=retrieved,
                    coverage="interval",
                )
            )

        tail_start = max(window.start, obs_start, stable_end + _ONE_US)
        tail_end = min(window.end, obs_end)
        if tail_start <= tail_end:
            tail_keys = _observation_keys_in_window(times, facts_id=fact.facts_id, start=tail_start, end=tail_end)
            if tail_keys:
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            payload.acquisition_id, definition.series_id, fact.facts_id, "recent-tail"
                        ),
                        series_id=definition.series_id,
                        station_id=station,
                        product_id=product,
                        window=SeriesWindow(start=tail_start, end=tail_end, axis=window.axis),
                        facts_ids=(fact.facts_id,),
                        status=OutcomeStatus.SUCCESS,
                        retrieved_at=retrieved,
                        coverage="observations",
                        observation_keys=tail_keys,
                    )
                )
            else:
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            payload.acquisition_id, definition.series_id, fact.facts_id, "recent-tail-gap"
                        ),
                        series_id=definition.series_id,
                        station_id=station,
                        product_id=product,
                        window=SeriesWindow(start=tail_start, end=tail_end, axis=window.axis),
                        facts_ids=(fact.facts_id,),
                        status=OutcomeStatus.UNRESOLVED,
                        reason="No daily observations returned inside the recent mutating tail interval",
                        retrieved_at=retrieved,
                    )
                )

        _append_disjoint_unresolved_bounds(
            outcomes,
            acquisition_id=payload.acquisition_id,
            definition=definition,
            facts_id=fact.facts_id,
            station=station,
            product=product,
            window=window,
            covered_start=obs_start,
            covered_end=obs_end,
            retrieved=retrieved,
        )
    else:
        ov_start = max(window.start, obs_start)
        ov_end = min(window.end, obs_end)
        ov_keys = _observation_keys_in_window(times, facts_id=fact.facts_id, start=ov_start, end=ov_end)
        if not ov_keys:
            reason = "No 15-minute LUBW UDO 4.0 observations fell inside the requested window"
            outcome = RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "gap-unresolved"),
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
                snapshot_id=stable_id(payload.acquisition_id, "gap-inventory"),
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
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "rolling-15min"),
                series_id=definition.series_id,
                station_id=station,
                product_id=product,
                window=SeriesWindow(start=ov_start, end=ov_end, axis=window.axis),
                facts_ids=(fact.facts_id,),
                status=OutcomeStatus.SUCCESS,
                retrieved_at=retrieved,
                coverage="observations",
                observation_keys=ov_keys,
            )
        )
        _append_disjoint_unresolved_bounds(
            outcomes,
            acquisition_id=payload.acquisition_id,
            definition=definition,
            facts_id=fact.facts_id,
            station=station,
            product=product,
            window=window,
            covered_start=ov_start,
            covered_end=ov_end,
            retrieved=retrieved,
        )

    positive = [o for o in outcomes if o.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)]
    if positive:
        inv_window = SeriesWindow(
            start=min(o.window.start for o in positive),
            end=max(o.window.end for o in positive),
            axis=window.axis,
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
            window=inv_window,
            evidence=(evidence,),
        )
    else:
        inventory = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, "incomplete-inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.INCOMPLETE,
            access=str(product),
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason="No positive coverage interval established inside the requested window",
        )

    return ParsedSeries(
        rows_df,
        (definition,),
        (inventory,),
        tuple(outcomes),
        annotations=AnnotationBundle.empty(),
    )


def _validated_station_product(payload: Payload, config: ProviderConfig) -> tuple[str, ProductId]:
    if len(payload.station_products) != 1:
        raise FatalContractError(f"{PROVIDER_ID} payload requires exactly one station and product")
    station, product = payload.station_products[0]
    checked_station = validate_station_id(station)
    coordinates = payload.source_coordinates.value
    if (
        not isinstance(coordinates, DeBwSeriesRoute)
        or product not in config.products
        or config.products[product].coordinates.value != coordinates
    ):
        raise FatalContractError(f"{PROVIDER_ID} payload contradicts configured product coordinates")
    return checked_station, product


def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
    """Interpret one LUBW UDO 4.0 ``EXPORTVIEWS`` JSON payload for the shared engine."""
    station, product = _validated_station_product(payload, config)
    return _parse_validated(payload, station, product)


__all__ = ["parse"]
