"""Window arithmetic, native row clipping, definition merging, and stage boundary validation."""

from __future__ import annotations

import calendar
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, time, timedelta

import polars as pl

from rivretrieve._internal.catalogues.schemas import validate_catalogue
from rivretrieve._internal.conversion import WindowFactPreparation
from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    CanonicalRows,
    CanonicalRowsSchema,
    Daily,
    FetchWindow,
    Hourly,
    Instant,
    RequestedWindow,
    Rows,
    UnknownTemporalSupport,
    WindowDeclaration,
    WindowEndpoint,
    WindowGranularity,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.physical_window import native_window_envelope
from rivretrieve._internal.request_policy import EffectiveServicePolicy
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    filter_native_with_annotations_by_expr,
    filter_native_with_annotations_by_mask,
)
from rivretrieve._internal.source_series import (
    ClippingAxis,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesScope,
    SourceSeries,
    validate_series_rows,
)
from rivretrieve._internal.time_axis import TimeAxis, axis_time_expression

_FETCH_WINDOW_PADDING = timedelta(days=2)
_IDENTITY_ORIGIN_RANK = {"mapping": 0, "catalogue": 1, "response": 2}


def _require_fetch_window_contains_requested(
    fetch_window: FetchWindow,
    requested_window: RequestedWindow,
) -> None:
    if fetch_window.start <= requested_window.start and fetch_window.end >= requested_window.end:
        return
    raise FatalContractError(
        "Engine-created FetchWindow does not contain RequestedWindow: "
        f"fetch_start={fetch_window.start.isoformat()}, fetch_end={fetch_window.end.isoformat()}, "
        f"requested_start={requested_window.start.isoformat()}, "
        f"requested_end={requested_window.end.isoformat()}. This is an internal engine contract "
        "breach before provider fetch; please report it with these four endpoints."
    )


def _require_canonical_rows_within_requested(
    rows: CanonicalRows,
    series: tuple[SourceSeries, ...],
    requested_window: RequestedWindow,
) -> None:
    """Validate converted output against admitted facts and the caller's physical window."""
    validate_catalogue(rows, CanonicalRowsSchema, on_issue="raise")
    validate_series_rows(rows, series)
    if rows.is_empty():
        return
    prep = WindowFactPreparation.for_request(requested_window, series)
    combos = list(rows.select("facts_id", "quantity", "unit").unique().iter_rows())
    prep.prepare_admissions([fid for fid, _, _ in combos])
    for fid, quantity, unit in combos:
        fact = prep.facts_by_id[fid]
        decision = prep.admissions[fid]
        if quantity != fact.quantity.value or unit != decision.target_unit:
            raise FatalContractError("Canonical row contradicts its admitted physical facts")
    if not bool(prep.window_keep_mask(rows, unknown_facts="raise").all()):
        raise FatalContractError("CanonicalRows contain observations outside the RequestedWindow physical axis")


def _requested_interval(
    window: RequestedWindow,
    semantics: Instant | Daily | Hourly | UnknownTemporalSupport | None,
    *,
    facts: tuple[PhysicalFacts, ...] = (),
) -> RequestedInterval:
    start = datetime.fromisoformat(window.start.isoformat())
    end = datetime.fromisoformat(window.end.isoformat())
    if facts:
        return native_window_envelope(start, end, facts)
    if isinstance(semantics, Daily):
        start = datetime.combine(start.date(), time.min)
        end = datetime.combine(end.date(), time.max)
    return RequestedInterval(start, end)


def _padded_interval(interval: RequestedInterval, *, padding: timedelta | None = None) -> FetchWindow:
    resolved = _FETCH_WINDOW_PADDING if padding is None else padding
    return _make_fetch_window(
        WindowEndpoint.from_datetime(interval.start - resolved),
        WindowEndpoint.from_datetime(interval.end + resolved),
    )


def _effective_window_declaration(
    declaration: WindowDeclaration,
    service_policies: Mapping[str, EffectiveServicePolicy] | None,
    default_service_id: str | None,
) -> WindowDeclaration:
    if not service_policies or declaration.size is None:
        return declaration
    selected = (
        (service_policies[default_service_id],)
        if default_service_id is not None and default_service_id in service_policies
        else tuple(service_policies.values())
    )
    if declaration.granularity == WindowGranularity("capped-span"):
        day_caps = [policy.request_window_days for policy in selected if policy.request_window_days is not None]
        if day_caps:
            effective_days = min(day_caps)
            if effective_days < declaration.size:
                return replace(declaration, size=effective_days)
    elif declaration.granularity == WindowGranularity("n-year-chunk"):
        year_caps = [policy.request_window_years for policy in selected if policy.request_window_years is not None]
        if year_caps:
            effective_years = min(year_caps)
            if effective_years < declaration.size:
                return replace(declaration, size=effective_years)
    return declaration


def _scope_for_pair(scope: SeriesScope, provider: str, station: str, product: str) -> SeriesScope:
    return scope.model_copy(update={"provider_ids": (provider,), "station_ids": (station,), "product_ids": (product,)})


def _merge_definitions(definitions: dict[str, SourceSeries], additions: tuple[SourceSeries, ...]) -> None:
    for item in additions:
        previous = definitions.get(item.series_id)
        if previous is None:
            definitions[item.series_id] = item
            continue
        if (
            previous.provider_id,
            previous.station_id,
            previous.product_id,
            previous.identity.namespace,
            previous.identity.published_id,
        ) != (item.provider_id, item.station_id, item.product_id, item.identity.namespace, item.identity.published_id):
            raise FatalContractError("A source-series identifier changed its source identity")
        facts = {fact.facts_id: fact for fact in previous.facts}
        for fact in item.facts:
            if fact.facts_id in facts and facts[fact.facts_id] != fact:
                raise FatalContractError("A physical-facts identifier changed its meaning")
            facts[fact.facts_id] = fact
        base = (
            previous
            if _IDENTITY_ORIGIN_RANK.get(previous.identity.origin, -1)
            > _IDENTITY_ORIGIN_RANK.get(item.identity.origin, -1)
            else item
        )
        definitions[item.series_id] = base.model_copy(update={"facts": tuple(facts.values())})


def _validate_parsed_series(parsed: ParsedSeries) -> None:
    """Reject ambiguous coverage claims within one payload, without deduplicating source rows."""
    identities: set[str] = set()
    windows: dict[tuple[str, str], list[RetrievalOutcome]] = {}
    for outcome in parsed.outcomes:
        if outcome.outcome_id in identities:
            raise FatalContractError(f"ParsedSeries contains duplicate outcome_id {outcome.outcome_id!r}")
        identities.add(outcome.outcome_id)
        if outcome.series_id is None:
            continue
        for facts_id in dict.fromkeys(outcome.facts_ids):
            windows.setdefault((outcome.series_id, facts_id), []).append(outcome)
    for (series_id, facts_id), outcomes in windows.items():
        positive: RetrievalOutcome | None = None
        unsuccessful: RetrievalOutcome | None = None
        for outcome in sorted(outcomes, key=lambda item: item.window.start):
            is_positive = outcome.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
            conflicts = (positive, unsuccessful) if is_positive else (positive,)
            for previous in conflicts:
                if previous is not None and outcome.window.axis is not previous.window.axis:
                    raise FatalContractError("One source series cannot mix acquisition time axes")
                if previous is not None and outcome.window.start <= previous.window.end:
                    raise FatalContractError(
                        "ParsedSeries positive outcome coverage overlaps for "
                        f"series_id={series_id!r}, facts_id={facts_id!r}: "
                        f"outcome_id={previous.outcome_id!r} ({previous.status.value}) and "
                        f"outcome_id={outcome.outcome_id!r} ({outcome.status.value})"
                    )
            if is_positive:
                if positive is None or outcome.window.end > positive.window.end:
                    positive = outcome
            elif unsuccessful is None or outcome.window.end > unsuccessful.window.end:
                unsuccessful = outcome


def _narrow_series_tables(bundle: AnnotationBundle, allowed_series_ids: set[str]) -> AnnotationBundle:
    if not bundle.series_tables:
        return bundle
    ser = {
        schema_id: narrowed
        for schema_id, table in bundle.series_tables.items()
        if (narrowed := table.narrow(allowed_series_ids)).row_count > 0
    }
    return AnnotationBundle(observation_tables=bundle.observation_tables, series_tables=ser)


def _clip_native_with_annotations(
    rows: Rows,
    bundle: AnnotationBundle,
    series: tuple[SourceSeries, ...],
    window: RequestedWindow,
    *,
    preparation: WindowFactPreparation | None = None,
) -> tuple[Rows, AnnotationBundle]:
    prep = preparation or WindowFactPreparation.for_request(window, ())
    prep.register_series(series)
    allowed_facts = {fact.facts_id for item in series for fact in item.facts}
    keep_mask = prep.window_keep_mask(rows, allowed_facts=allowed_facts, unknown_facts="raise")
    return filter_native_with_annotations_by_mask(
        rows,
        bundle,
        keep_mask,
        unmeasured_mask_fn=lambda df: prep.window_keep_mask(df, allowed_facts=allowed_facts, unknown_facts="raise"),
    )


def _clip_native(rows: Rows, series: tuple[SourceSeries, ...], window: RequestedWindow) -> Rows:
    return _clip_native_with_annotations(rows, AnnotationBundle.empty(), series, window)[0]


def _exclude_intervals_keep_expr(
    series: tuple[SourceSeries, ...], intervals: tuple[tuple[str, tuple[str, ...], RequestedInterval], ...]
) -> pl.Expr:
    daily_facts = tuple(
        facts.facts_id for item in series for facts in item.facts if facts.clipping_axis is ClippingAxis.CALENDAR_DATE
    )
    monthly_facts = tuple(
        facts.facts_id for item in series for facts in item.facts if facts.clipping_axis is ClippingAxis.CALENDAR_MONTH
    )
    daily = pl.col("facts_id").is_in(daily_facts)
    monthly = pl.col("facts_id").is_in(monthly_facts)
    keep = pl.lit(True)
    for series_id, facts_ids, interval in intervals:
        month_start = interval.start.date().replace(day=1)
        month_end = interval.end.date().replace(day=calendar.monthrange(interval.end.year, interval.end.month)[1])
        inside = (
            axis_time_expression(interval.axis).is_between(interval.start, interval.end, closed="both")
            if interval.axis is TimeAxis.UTC
            else (
                daily & pl.col("time").dt.date().is_between(interval.start.date(), interval.end.date(), closed="both")
            )
            | (monthly & pl.col("time").dt.date().is_between(month_start, month_end, closed="both"))
            | (~daily & ~monthly & pl.col("time").is_between(interval.start, interval.end, closed="both"))
        )
        keep = keep & ~((pl.col("series_id") == series_id) & pl.col("facts_id").is_in(facts_ids) & inside)
    return keep


def _exclude_native_intervals_with_annotations(
    rows: Rows,
    bundle: AnnotationBundle,
    series: tuple[SourceSeries, ...],
    intervals: tuple[tuple[str, tuple[str, ...], RequestedInterval], ...],
) -> tuple[Rows, AnnotationBundle]:
    """Exclude concrete source intervals on each physical fact's clipping axis."""
    if not intervals or (rows.is_empty() and bundle.is_empty):
        return rows, bundle
    return filter_native_with_annotations_by_expr(rows, bundle, _exclude_intervals_keep_expr(series, intervals))


def _exclude_native_intervals(
    rows: Rows, series: tuple[SourceSeries, ...], intervals: tuple[tuple[str, tuple[str, ...], RequestedInterval], ...]
) -> Rows:
    """Exclude concrete source intervals on each physical fact's clipping axis."""
    return _exclude_native_intervals_with_annotations(rows, AnnotationBundle.empty(), series, intervals)[0]
