"""Adaptive direct CSV request planner and multi-period reconciliation for Sweden SMHI (``se_smhi``)."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time, timedelta, timezone
from typing import cast

import polars as pl

from rivretrieve._internal.engine import (
    InterpretedPayload,
    ProviderConfig,
    RowsSchema,
    SourceAcquisition,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    UnknownOriginReason,
    WindowEndpoint,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.se_smhi.annotations import SE_SMHI_QUALITY_SCHEMA
from rivretrieve._internal.providers.se_smhi.config import (
    API_BASE_URL,
    ROLLING_HORIZON_DAYS,
    ROLLING_PERIODS_BY_PRODUCT,
    SERVICE_ID,
    SeSmhiRouteCoordinates,
    SmhiPeriod,
    validate_station_id,
)
from rivretrieve._internal.providers.se_smhi.parse import (
    _calendar_end,
    _calendar_start,
    _next_after,
    _row_time_zone,
    build_quality_annotations,
    parse,
)
from rivretrieve._internal.providers.se_smhi.series import SERIES_SPECS_BY_PRODUCT, source_series
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
)
from rivretrieve._internal.source_acquisition import FailedSourceRequest, SourceResponseMeaning
from rivretrieve._internal.source_annotations import AnnotationBundle, filter_native_with_annotations_by_expr
from rivretrieve._internal.source_series import (
    ClippingAxis,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesWindow,
    SourceSeries,
    TimeAxis,
    reuse_known_series,
    stable_id,
)
from rivretrieve._internal.transport import HttpMethod, TransportFailure, TransportRequest

_SWEDISH_SUMMER_TZ = timezone(timedelta(hours=2))
# Shared httpx Transport negotiates gzip transfer encoding transparently; keep
# TransportRequest.headers limited to safe ordinary metadata.
_CSV_HEADERS: dict[str, str] = {
    "Accept": "text/plain,*/*",
}
_PERIOD_PRECEDENCE: dict[SmhiPeriod, int] = {
    "corrected-archive": 0,
    "latest-day": 1,
    "latest-hour": 2,
}
# Inactive SMHI stations publish no rolling latest-day/latest-hour feeds and return HTTP 404.
_ROLLING_RESPONSE_MEANINGS: Mapping[int, SourceResponseMeaning] = {
    404: SourceResponseMeaning.NO_OBSERVATIONS,
}


def observation_csv_url(parameter_id: str, station_id: str, period: SmhiPeriod) -> str:
    """Build the pinned SMHI HydroObs v1.0 CSV URL for ``(parameter, station, period)``."""
    validate_station_id(station_id)
    return f"{API_BASE_URL}/parameter/{parameter_id}/station/{station_id}/period/{period}/data.csv"


def _fetch_end_utc(endpoint: WindowEndpoint, product_id: str) -> datetime:
    """Convert a naive ``fetch_window.end`` to UTC using the product's established time zone."""
    naive = datetime.fromisoformat(endpoint.isoformat())
    if product_id == "discharge_daily":
        return naive.replace(tzinfo=_SWEDISH_SUMMER_TZ).astimezone(UTC)
    return naive.replace(tzinfo=UTC)


def _prev_before(bound: datetime, axis: ClippingAxis) -> datetime:
    if axis is ClippingAxis.CALENDAR_DATE:
        return datetime.combine(bound.date() - timedelta(days=1), time.max)
    if axis is ClippingAxis.CALENDAR_MONTH:
        prev_day = bound.date().replace(day=1) - timedelta(days=1)
        return datetime.combine(prev_day, time.max)
    return bound - timedelta(microseconds=1)


def _subtract_spans(
    window: SeriesWindow,
    excluded: list[tuple[datetime, datetime]],
    axis: ClippingAxis,
) -> list[tuple[datetime, datetime]]:
    """Return disjoint sub-intervals of ``window`` strictly outside every ``(start, end)`` in ``excluded``."""
    remaining: list[tuple[datetime, datetime]] = [(window.start, window.end)]
    for ex_start, ex_end in sorted(excluded):
        next_remaining: list[tuple[datetime, datetime]] = []
        for cur_start, cur_end in remaining:
            if ex_end < cur_start or ex_start > cur_end:
                next_remaining.append((cur_start, cur_end))
                continue
            left_end = _prev_before(ex_start, axis)
            if cur_start <= left_end:
                next_remaining.append((cur_start, min(cur_end, left_end)))
            right_start = _next_after(ex_end, axis)
            if right_start <= cur_end:
                next_remaining.append((max(cur_start, right_start), cur_end))
        remaining = next_remaining
    return remaining


def _interp_period(interp: InterpretedPayload) -> SmhiPeriod | None:
    coords = interp.context.source_coordinates.value
    return coords.period if isinstance(coords, SeSmhiRouteCoordinates) else None


def _failure_period(failure: FailedSourceRequest) -> SmhiPeriod | None:
    url = failure.request.url
    if "/period/corrected-archive/" in url:
        return "corrected-archive"
    if "/period/latest-day/" in url:
        return "latest-day"
    if "/period/latest-hour/" in url:
        return "latest-hour"
    return None


def _call_origin_from_failed_request(failed: FailedSourceRequest) -> SourceCallOrigin:
    """Preserve a suppressed rolling HTTP 404 probe in ``SourceAcquisition.calls`` for provenance."""
    failure = failed.failure
    acq_id = failed.call_id or failed.event_id
    if isinstance(failure, TransportFailure):
        resp = failure.response
        return SourceCallOrigin(
            url=resp.url if resp is not None else failed.request.url,
            request_parameters=resp.request_parameters if resp is not None else {},
            status_code=failure.status_code or UnknownOriginFact(UnknownOriginReason.UNAVAILABLE),
            retrieved_at=(
                resp.retrieved_at
                if resp is not None and resp.retrieved_at is not None
                else UnknownOriginFact(UnknownOriginReason.UNAVAILABLE)
            ),
            content_type=(
                resp.content_type
                if resp is not None and resp.content_type is not None
                else UnknownOriginFact(UnknownOriginReason.NOT_PUBLISHED)
            ),
            source_path=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            query=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            attempts=failure.attempts,
            attempt_traces=failure.attempt_traces,
            acquisition_id=acq_id,
        )
    return SourceCallOrigin(
        url=failed.request.url,
        request_parameters={},
        status_code=UnknownOriginFact(UnknownOriginReason.UNAVAILABLE),
        retrieved_at=UnknownOriginFact(UnknownOriginReason.UNAVAILABLE),
        content_type=UnknownOriginFact(UnknownOriginReason.UNAVAILABLE),
        source_path=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
        query=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
        acquisition_id=acq_id,
    )


@dataclass(frozen=True, slots=True)
class _PlannedPairSpec:
    station: str
    product: ProductId
    product_id: str
    clipping_axis: ClippingAxis
    planned_periods: tuple[SmhiPeriod, ...]
    target: SourceSeries


def _empty_parsed(series: tuple[SourceSeries, ...]) -> ParsedSeries:
    return ParsedSeries(
        pl.DataFrame(schema=RowsSchema.polars_schema),
        series,
        (),
        (),
        (),
        AnnotationBundle.empty(),
    )


def _finalize_acquisition(
    acquisition: SourceAcquisition,
    pair_specs: Mapping[tuple[str, str], _PlannedPairSpec],
) -> SourceAcquisition:
    """Reconcile multi-period SMHI payloads per ``(station, product)`` with archive > latest-day > latest-hour precedence."""
    interps_by_pair: dict[tuple[str, str], list[InterpretedPayload]] = {}
    for interp in acquisition.interpretations:
        if len(interp.context.station_products) != 1:
            continue
        st, prod = interp.context.station_products[0]
        interps_by_pair.setdefault((st, str(prod)), []).append(interp)

    failures_by_pair: dict[tuple[str, str], list[FailedSourceRequest]] = {}
    for failure in acquisition.failed_requests:
        failures_by_pair.setdefault((failure.series.station_id, failure.series.product_id), []).append(failure)

    rewritten_interps: dict[str, ParsedSeries] = {}
    suppressed_failure_ids: set[str] = set()
    rewritten_failures: dict[str, FailedSourceRequest] = {}
    extra_calls: list[SourceCallOrigin] = []
    extra_call_pairs: list[tuple[str, tuple[tuple[str, ProductId], ...]]] = []

    for pair_key, spec in pair_specs.items():
        if len(spec.planned_periods) <= 1:
            continue
        pair_interps = interps_by_pair.get(pair_key, [])
        pair_failures = failures_by_pair.get(pair_key, [])

        archive_interp = next((ip for ip in pair_interps if _interp_period(ip) == "corrected-archive"), None)
        rolling_interps = sorted(
            (ip for ip in pair_interps if _interp_period(ip) in ("latest-day", "latest-hour")),
            key=lambda ip: _PERIOD_PRECEDENCE[_interp_period(ip) or "latest-hour"],
        )
        archive_failed_reqs = [f for f in pair_failures if _failure_period(f) == "corrected-archive"]
        rolling_failed_reqs = [f for f in pair_failures if _failure_period(f) in ("latest-day", "latest-hour")]

        archive_parse_failed = archive_interp is not None and any(
            o.status is OutcomeStatus.FAILED for o in archive_interp.parsed.outcomes
        )
        archive_failed = bool(archive_failed_reqs) or archive_interp is None or archive_parse_failed

        if archive_failed:
            # Sanitize sibling rolling interpretations so the pair fails cleanly without phantom SUCCESS outcomes.
            for rip in rolling_interps:
                rewritten_interps[rip.context.acquisition_id] = _empty_parsed(())
            continue

        assert archive_interp is not None
        archive_parsed = archive_interp.parsed
        interval_outcome = next(
            (
                o
                for o in archive_parsed.outcomes
                if o.coverage == "interval" and o.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
            ),
            None,
        )
        archive_covered_end: datetime | None = interval_outcome.window.end if interval_outcome is not None else None
        series_spec = SERIES_SPECS_BY_PRODUCT[spec.product_id]
        tz = _row_time_zone(series_spec)

        # Deduplicate rolling interpretations in strict precedence order: corrected-archive > latest-day > latest-hour.
        seen_rolling_ts: set[datetime] = set()
        surviving_rolling_spans: list[tuple[datetime, datetime]] = []

        for rip in rolling_interps:
            rparsed = rip.parsed
            if any(o.status is OutcomeStatus.FAILED for o in rparsed.outcomes):
                # Malformed rolling CSV body: keep archive safe if archive succeeded, or narrow failure to post-archive tail.
                if archive_covered_end is not None:
                    narrowed_outcomes: list[RetrievalOutcome] = []
                    for out in rparsed.outcomes:
                        tail_start = max(out.window.start, _next_after(archive_covered_end, spec.clipping_axis))
                        if tail_start <= out.window.end:
                            narrowed_outcomes.append(
                                out.model_copy(
                                    update={
                                        "window": SeriesWindow(
                                            start=tail_start, end=out.window.end, axis=TimeAxis.NATIVE
                                        )
                                    }
                                )
                            )
                    if narrowed_outcomes:
                        rewritten_interps[rip.context.acquisition_id] = replace(
                            rparsed,
                            outcomes=tuple(narrowed_outcomes),
                        )
                    else:
                        rewritten_interps[rip.context.acquisition_id] = _empty_parsed(rparsed.series)
                continue

            if rparsed.rows.is_empty():
                rewritten_interps[rip.context.acquisition_id] = _empty_parsed(rparsed.series)
                continue

            keep_expr: pl.Expr | None = None
            if archive_covered_end is not None:
                keep_expr = pl.col("time") > pl.lit(archive_covered_end)
            if seen_rolling_ts:
                not_seen = ~pl.col("time").is_in(list(seen_rolling_ts))
                keep_expr = not_seen if keep_expr is None else (keep_expr & not_seen)

            if keep_expr is not None:
                kept_rows, kept_ann = filter_native_with_annotations_by_expr(
                    rparsed.rows, rparsed.annotations, keep_expr
                )
            else:
                kept_rows, kept_ann = rparsed.rows, rparsed.annotations
            if kept_rows.is_empty():
                rewritten_interps[rip.context.acquisition_id] = _empty_parsed(rparsed.series)
                continue

            surviving_times = cast("list[datetime]", kept_rows["time"].to_list())
            seen_rolling_ts.update(surviving_times)
            obs_start = _calendar_start(min(surviving_times), spec.clipping_axis)
            obs_end = _calendar_end(max(surviving_times), spec.clipping_axis)
            surviving_rolling_spans.append((obs_start, obs_end))

            definition = rparsed.series[0]
            fact = definition.facts[0]
            obs_keys = tuple(dict.fromkeys((fact.facts_id, t, tz) for t in surviving_times))
            retrieved = (
                rip.context.origin.retrieved_at if isinstance(rip.context.origin.retrieved_at, datetime) else None
            )
            period_label = _interp_period(rip) or "rolling"
            obs_outcome = RetrievalOutcome(
                outcome_id=stable_id(
                    rip.context.acquisition_id, definition.series_id, fact.facts_id, period_label, "obs-final"
                ),
                series_id=definition.series_id,
                station_id=spec.station,
                product_id=str(spec.product),
                window=SeriesWindow(start=obs_start, end=obs_end, axis=TimeAxis.NATIVE),
                status=OutcomeStatus.SUCCESS,
                facts_ids=(fact.facts_id,),
                retrieved_at=retrieved,
                coverage="observations",
                observation_keys=obs_keys,
            )
            qual_table = kept_ann.observation_tables.get(SE_SMHI_QUALITY_SCHEMA.schema_id)
            rebuilt_ann = (
                build_quality_annotations(kept_rows, qual_table.rows["quality"])
                if qual_table is not None
                else AnnotationBundle.empty()
            )
            rewritten_interps[rip.context.acquisition_id] = ParsedSeries(
                kept_rows,
                rparsed.series,
                (),
                (obs_outcome,),
                rparsed.issues,
                rebuilt_ann,
            )

        # Reconcile archive UNRESOLVED intervals so they remain strictly disjoint from surviving rolling spans.
        if surviving_rolling_spans:
            new_archive_outcomes: list[RetrievalOutcome] = []
            archive_changed = False
            for out in archive_parsed.outcomes:
                if out.status is not OutcomeStatus.UNRESOLVED:
                    new_archive_outcomes.append(out)
                    continue
                archive_changed = True
                pieces = _subtract_spans(out.window, surviving_rolling_spans, spec.clipping_axis)
                for idx, (p_start, p_end) in enumerate(pieces):
                    new_archive_outcomes.append(
                        out.model_copy(
                            update={
                                "outcome_id": stable_id(
                                    out.outcome_id, f"split-{idx}", p_start.isoformat(), p_end.isoformat()
                                ),
                                "window": SeriesWindow(start=p_start, end=p_end, axis=TimeAxis.NATIVE),
                            }
                        )
                    )
            if archive_changed:
                rewritten_interps[archive_interp.context.acquisition_id] = replace(
                    archive_parsed,
                    outcomes=tuple(new_archive_outcomes),
                )

        # Reconcile rolling FailedSourceRequests when archive succeeded.
        for rf in rolling_failed_reqs:
            if rf.meaning is SourceResponseMeaning.NO_OBSERVATIONS:
                suppressed_failure_ids.add(rf.event_id)
                origin = _call_origin_from_failed_request(rf)
                extra_calls.append(origin)
                if origin.acquisition_id is not None:
                    extra_call_pairs.append((origin.acquisition_id, ((spec.station, spec.product),)))
                continue

            if archive_covered_end is not None:
                tail_start = max(rf.window.start, _next_after(archive_covered_end, spec.clipping_axis))
                if tail_start <= rf.window.end:
                    rewritten_failures[rf.event_id] = replace(
                        rf,
                        window=SeriesWindow(start=tail_start, end=rf.window.end, axis=TimeAxis.NATIVE),
                    )
                else:
                    suppressed_failure_ids.add(rf.event_id)
                    origin = _call_origin_from_failed_request(rf)
                    extra_calls.append(origin)
                    if origin.acquisition_id is not None:
                        extra_call_pairs.append((origin.acquisition_id, ((spec.station, spec.product),)))

    if not rewritten_interps and not suppressed_failure_ids and not rewritten_failures:
        return acquisition

    final_interps = tuple(
        replace(ip, parsed=rewritten_interps[ip.context.acquisition_id])
        if ip.context.acquisition_id in rewritten_interps
        else ip
        for ip in acquisition.interpretations
    )
    final_failures = tuple(
        rewritten_failures.get(f.event_id, f)
        for f in acquisition.failed_requests
        if f.event_id not in suppressed_failure_ids
    )
    return replace(
        acquisition,
        interpretations=final_interps,
        failed_requests=final_failures,
        calls=(*acquisition.calls, *extra_calls),
        call_station_products=(*acquisition.call_station_products, *extra_call_pairs),
    )


class SeSmhiRequestPlanner:
    """Adaptive direct CSV planner for SMHI HydroObs ``corrected-archive`` and rolling periods."""

    def __init__(self, *, now_fn: Callable[[], datetime] | None = None) -> None:
        self._now_fn: Callable[[], datetime] = now_fn if now_fn is not None else lambda: datetime.now(UTC)

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        del needs, config
        return ()

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        del lookups
        now_utc = self._now_fn()
        now_utc = now_utc.replace(tzinfo=UTC) if now_utc.tzinfo is None else now_utc.astimezone(UTC)
        rolling_cutoff = now_utc - timedelta(days=ROLLING_HORIZON_DAYS)

        requests: list[PlannedObservationRequest] = []
        pair_specs: dict[tuple[str, str], _PlannedPairSpec] = {}

        for need in needs:
            station = validate_station_id(need.station)
            if need.product not in config.products:
                raise FatalContractError(f"se_smhi product is absent from provider config: {need.product}")
            if need.rendered != ():
                raise FatalContractError(
                    f"se_smhi source-fixed product received unexpected rendered windows: {need.product}"
                )
            coords = config.products[need.product].coordinates.value
            if not isinstance(coords, SeSmhiRouteCoordinates):
                raise FatalContractError(f"se_smhi product has invalid source coordinates: {need.product}")

            target = reuse_known_series(source_series(station, coords.product_id), need.known_series)
            spec = SERIES_SPECS_BY_PRODUCT[coords.product_id]
            rolling_candidates = ROLLING_PERIODS_BY_PRODUCT[coords.product_id]
            periods: list[SmhiPeriod] = ["corrected-archive"]
            if rolling_candidates and _fetch_end_utc(need.fetch_window.end, coords.product_id) >= rolling_cutoff:
                periods.extend(rolling_candidates)

            for period in periods:
                period_coords = replace(coords, period=period)
                requests.append(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=TransportRequest(
                            method=HttpMethod.GET,
                            url=observation_csv_url(coords.parameter_id, station, period),
                            headers=_CSV_HEADERS,
                        ),
                        source_coordinates=SourceCoordinates(period_coords),
                        fetch_window=need.fetch_window,
                        acquisition_axis=TimeAxis.NATIVE,
                        failure_targets=(target,),
                        service_id=SERVICE_ID,
                        response_meanings=_ROLLING_RESPONSE_MEANINGS if period != "corrected-archive" else None,
                        interpret_payload=parse,
                    )
                )

            pair_specs[(station, str(need.product))] = _PlannedPairSpec(
                station=station,
                product=need.product,
                product_id=coords.product_id,
                clipping_axis=spec.clipping_axis,
                planned_periods=tuple(periods),
                target=target,
            )

        return ObservationPlan(
            requests=tuple(requests),
            finalize=lambda acq: _finalize_acquisition(acq, pair_specs),
        )


__all__ = [
    "SeSmhiRequestPlanner",
    "observation_csv_url",
]
