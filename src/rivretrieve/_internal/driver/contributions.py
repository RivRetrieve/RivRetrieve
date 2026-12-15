"""Contribution composition, failure exclusion, and fact retirement authorization."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import cast

import polars as pl

from rivretrieve._internal.coverage import CoverageInterval, RequestedInterval, remainder
from rivretrieve._internal.driver.reuse import _complete_inventory
from rivretrieve._internal.driver.windows import (
    _exclude_native_intervals,
    _exclude_native_intervals_with_annotations,
)
from rivretrieve._internal.engine import Rows, RowsSchema
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    concat_native_with_annotations,
    filter_native_with_annotations_by_expr,
)
from rivretrieve._internal.source_series import (
    InventorySnapshot,
    OutcomeStatus,
    RetrievalOutcome,
    SeriesWindow,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.store.accumulation import SuccessfulReplacement
from rivretrieve._internal.time_axis import TimeAxis, axis_time_expression


def _failure_affects(
    failure: RetrievalOutcome, series_id: str, station_id: str, product_id: str, facts_id: str
) -> bool:
    """Keep unknown fact scope conservative, but inventory uncertainty independent."""
    if failure.status not in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED):
        return False
    if failure.series_id is None:
        return (
            failure.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED)
            and failure.station_id == station_id
            and failure.product_id == product_id
        )
    return failure.series_id == series_id and (not failure.facts_ids or facts_id in failure.facts_ids)


def _failed_interval_scopes(
    series: tuple[SourceSeries, ...], failures: tuple[RetrievalOutcome, ...]
) -> tuple[tuple[str, tuple[str, ...], RequestedInterval], ...]:
    return tuple(
        (
            definition.series_id,
            (fact.facts_id,),
            RequestedInterval(item.window.start, item.window.end, axis=item.window.axis),
        )
        for item in failures
        for definition in series
        for fact in definition.facts
        if _failure_affects(item, definition.series_id, definition.station_id, definition.product_id, fact.facts_id)
    )


def _exclude_failed_rows_with_annotations(
    rows: Rows, bundle: AnnotationBundle, series: tuple[SourceSeries, ...], failures: tuple[RetrievalOutcome, ...]
) -> tuple[Rows, AnnotationBundle]:
    return _exclude_native_intervals_with_annotations(rows, bundle, series, _failed_interval_scopes(series, failures))


def _exclude_failed_rows(rows: Rows, series: tuple[SourceSeries, ...], failures: tuple[RetrievalOutcome, ...]) -> Rows:
    return _exclude_native_intervals(rows, series, _failed_interval_scopes(series, failures))


def _authorize_fact_retirement(
    replacements: list[SuccessfulReplacement],
    definitions: tuple[SourceSeries, ...],
    inventories: list[InventorySnapshot],
    outcomes: list[RetrievalOutcome],
) -> list[SuccessfulReplacement]:
    """Retire absent facts only with complete acquired membership for this interval."""
    by_series = {item.series_id: item for item in definitions}
    by_outcome = {item.outcome_id: item for item in outcomes}
    authorized = []
    for replacement in replacements:
        coverage = replacement.coverage
        outcome = by_outcome[coverage.outcome_id]
        definition = by_series[coverage.series_id]
        retired = []
        if outcome.coverage == "interval":
            for fact in definition.facts:
                if fact.facts_id in coverage.facts_ids:
                    continue
                if any(
                    _failure_affects(
                        item, definition.series_id, definition.station_id, definition.product_id, fact.facts_id
                    )
                    and (
                        item.window.axis is not coverage.interval.axis
                        or (item.window.start <= coverage.interval.end and item.window.end >= coverage.interval.start)
                    )
                    for item in outcomes
                ):
                    continue
                latest = next(
                    (
                        snapshot
                        for snapshot in reversed(inventories)
                        if snapshot.origin == "response"
                        and snapshot.window is not None
                        and snapshot.window.axis is coverage.interval.axis
                        and snapshot.window.start <= coverage.interval.start
                        and snapshot.window.end >= coverage.interval.end
                        and snapshot.scope.matches(definition)
                        and snapshot.scope.matches_facts(fact)
                    ),
                    None,
                )
                if (
                    latest is not None
                    and _complete_inventory(latest, tuple(inventories))
                    and definition.series_id in dict(latest.member_facts)
                    and fact.facts_id not in dict(latest.member_facts)[definition.series_id]
                    and set(coverage.facts_ids).issubset(dict(latest.member_facts)[definition.series_id])
                ):
                    retired.append(fact.facts_id)
        authorized.append(replace(replacement, replaced_facts_ids=(*coverage.facts_ids, *retired)))
    return authorized


@dataclass(frozen=True, slots=True)
class _BypassContribution:
    """Outcome, observation-key and lazy split state for ``cache='bypass'`` composition."""

    coverage: CoverageInterval
    has_rows: bool
    observation_keys: tuple[tuple[str, datetime, str], ...] = ()
    source_rows: pl.DataFrame | None = None
    source_filter: pl.Expr | None = None
    replaced_facts_ids: tuple[str, ...] = ()

    def materialize_split(self, expr: pl.Expr, *, track_keys: bool) -> _BypassContribution:
        if self.source_rows is None or self.source_rows.is_empty():
            return _BypassContribution(
                coverage=self.coverage,
                has_rows=False,
                observation_keys=(),
                source_rows=None,
                source_filter=None,
                replaced_facts_ids=self.replaced_facts_ids,
            )
        combined_expr = expr if self.source_filter is None else (self.source_filter & expr)
        if track_keys:
            matched = self.source_rows.filter(combined_expr)
            return _BypassContribution(
                coverage=self.coverage,
                has_rows=not matched.is_empty(),
                observation_keys=tuple(dict.fromkeys(matched.select("facts_id", "time", "time_zone").iter_rows())),
                source_rows=matched,
                source_filter=None,
                replaced_facts_ids=self.replaced_facts_ids,
            )
        has_rows = bool(self.source_rows.select(combined_expr.any()).item())
        return _BypassContribution(
            coverage=self.coverage,
            has_rows=has_rows,
            observation_keys=(),
            source_rows=self.source_rows if has_rows else None,
            source_filter=combined_expr if has_rows else None,
            replaced_facts_ids=self.replaced_facts_ids,
        )


def _split_contribution[T: (SuccessfulReplacement, _BypassContribution)](
    part: T,
    *,
    series_id: str,
    expr: pl.Expr,
    interval: RequestedInterval,
    outcome: RetrievalOutcome,
    facts_ids: tuple[str, ...],
) -> T:
    if isinstance(part, _BypassContribution):
        split_bypass = part.materialize_split(expr, track_keys=outcome.coverage == "observations")
        return cast(
            "T",
            replace(
                split_bypass,
                coverage=replace(
                    part.coverage,
                    interval=interval,
                    outcome_id=outcome.outcome_id,
                    facts_ids=facts_ids,
                ),
                replaced_facts_ids=facts_ids,
            ),
        )
    native, split_ann = filter_native_with_annotations_by_expr(
        part.rows,
        part.annotations,
        expr,
        allowed_series_ids={series_id},
    )
    return cast(
        "T",
        replace(
            part,
            rows=native,
            annotations=split_ann,
            coverage=replace(part.coverage, interval=interval, outcome_id=outcome.outcome_id, facts_ids=facts_ids),
            replaced_facts_ids=facts_ids,
        ),
    )


def _contribution_snapshot_keys(
    part: SuccessfulReplacement | _BypassContribution, series_id: str
) -> set[tuple[str, str, datetime, str]]:
    if isinstance(part, _BypassContribution):
        return {(series_id, *key) for key in part.observation_keys}
    return {(series_id, *key) for key in part.rows.select("facts_id", "time", "time_zone").iter_rows()}


def _contribution_empty(part: SuccessfulReplacement | _BypassContribution) -> bool:
    if isinstance(part, _BypassContribution):
        return not part.has_rows
    return part.rows.is_empty()


def _compose_contributions[T: (SuccessfulReplacement, _BypassContribution)](
    contributions: list[T],
    fresh_outcomes: list[RetrievalOutcome],
    outcomes: list[RetrievalOutcome],
    *,
    persist: bool,
) -> list[T]:
    """Subtract failed facts and times before composing dependent contributions."""
    grouped: dict[tuple[str, RequestedInterval, tuple[str, ...]], list[T]] = {}
    by_id = {item.outcome_id: item for item in fresh_outcomes}
    failures = tuple(item for item in fresh_outcomes if item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY))
    acquisition_axes: dict[tuple[str, str], TimeAxis] = {}
    for replacement in contributions:
        original = by_id[replacement.coverage.outcome_id]
        fact_intervals: dict[RequestedInterval, list[str]] = {}
        for facts_id in replacement.coverage.facts_ids:
            key = replacement.coverage.series_id, facts_id
            previous_axis = acquisition_axes.setdefault(key, replacement.coverage.interval.axis)
            if previous_axis is not replacement.coverage.interval.axis:
                raise FatalContractError("One source series cannot mix acquisition time axes")
            excluded = tuple(
                RequestedInterval(item.window.start, item.window.end, axis=item.window.axis)
                for item in failures
                if _failure_affects(
                    item, replacement.coverage.series_id, original.station_id, original.product_id, facts_id
                )
            )
            if any(item.axis is not replacement.coverage.interval.axis for item in excluded):
                raise FatalContractError("One source series cannot mix acquisition time axes")
            for interval in remainder(replacement.coverage.interval, excluded):
                fact_intervals.setdefault(interval, []).append(facts_id)
        for interval, facts in fact_intervals.items():
            facts_ids = tuple(facts)
            part = replacement
            if interval != replacement.coverage.interval or facts_ids != replacement.coverage.facts_ids:
                split_expr = (
                    (pl.col("series_id") == replacement.coverage.series_id)
                    & pl.col("facts_id").is_in(facts_ids)
                    & axis_time_expression(interval.axis).is_between(interval.start, interval.end)
                )
                temp_id = stable_id(
                    original.outcome_id, interval.start.isoformat(), interval.end.isoformat(), *facts_ids
                )
                tentative_outcome = original.model_copy(
                    update={
                        "outcome_id": temp_id,
                        "window": SeriesWindow(start=interval.start, end=interval.end, axis=interval.axis),
                        "facts_ids": facts_ids,
                    }
                )
                part = _split_contribution(
                    replacement,
                    series_id=replacement.coverage.series_id,
                    expr=split_expr,
                    interval=interval,
                    outcome=tentative_outcome,
                    facts_ids=facts_ids,
                )
                part_empty = _contribution_empty(part)
                part_keys = (
                    part.observation_keys
                    if isinstance(part, _BypassContribution)
                    else tuple(dict.fromkeys(part.rows.select("facts_id", "time", "time_zone").iter_rows()))
                    if original.coverage == "observations"
                    else ()
                )
                outcome = tentative_outcome.model_copy(
                    update={
                        "status": OutcomeStatus.EMPTY if part_empty else OutcomeStatus.SUCCESS,
                        "observation_keys": part_keys if original.coverage == "observations" else (),
                    }
                )
                outcomes.append(outcome)
                fresh_outcomes.append(outcome)
                by_id[outcome.outcome_id] = outcome
            key = part.coverage.series_id, part.coverage.interval, part.coverage.facts_ids
            grouped.setdefault(key, []).append(part)
    # Partition partially shared fact sets by their actual contributors. This
    # keeps a multi-fact page and a same-window single-fact page composable without
    # making an unrelated fact inherit the second page's evidence.
    windows: dict[tuple[str, RequestedInterval], list[T]] = {}
    for (series_id, interval, _), parts in grouped.items():
        windows.setdefault((series_id, interval), []).extend(parts)
    grouped = {}
    for (series_id, interval), parts in windows.items():
        contributors = {
            fact: tuple(index for index, part in enumerate(parts) if fact in part.coverage.facts_ids)
            for part in parts
            for fact in part.coverage.facts_ids
        }
        for part in parts:
            cohorts: dict[tuple[int, ...], list[str]] = {}
            for fact in part.coverage.facts_ids:
                cohorts.setdefault(contributors[fact], []).append(fact)
            for facts in cohorts.values():
                facts_ids = tuple(facts)
                fragment = part
                if facts_ids != part.coverage.facts_ids:
                    cohort_expr = (pl.col("series_id") == part.coverage.series_id) & pl.col("facts_id").is_in(facts_ids)
                    original = by_id[part.coverage.outcome_id]
                    temp_id = stable_id(original.outcome_id, "contributing-facts", *facts_ids)
                    tentative_outcome = original.model_copy(
                        update={
                            "outcome_id": temp_id,
                            "facts_ids": facts_ids,
                        }
                    )
                    fragment = _split_contribution(
                        part,
                        series_id=part.coverage.series_id,
                        expr=cohort_expr,
                        interval=part.coverage.interval,
                        outcome=tentative_outcome,
                        facts_ids=facts_ids,
                    )
                    frag_empty = _contribution_empty(fragment)
                    frag_keys = (
                        fragment.observation_keys
                        if isinstance(fragment, _BypassContribution)
                        else tuple(dict.fromkeys(fragment.rows.select("facts_id", "time", "time_zone").iter_rows()))
                        if original.coverage == "observations"
                        else ()
                    )
                    outcome = tentative_outcome.model_copy(
                        update={
                            "status": OutcomeStatus.EMPTY if frag_empty else OutcomeStatus.SUCCESS,
                            "observation_keys": frag_keys if original.coverage == "observations" else (),
                        }
                    )
                    outcomes.append(outcome)
                    fresh_outcomes.append(outcome)
                    by_id[outcome.outcome_id] = outcome
                grouped.setdefault((series_id, interval, tuple(sorted(facts_ids))), []).append(fragment)
    combined: list[T] = []
    snapshot_keys: set[tuple[str, str, datetime, str]] = set()
    for (series_id, interval, _), parts in grouped.items():
        for part in parts:
            if by_id[part.coverage.outcome_id].coverage != "observations":
                continue
            keys = _contribution_snapshot_keys(part, series_id)
            if snapshot_keys.intersection(keys):
                raise FatalContractError("Independent snapshot acquisitions overlap observation keys")
            snapshot_keys.update(keys)
        if len(parts) == 1:
            if persist:
                combined.append(parts[0])
            continue
        if any(by_id[part.coverage.outcome_id].coverage == "observations" for part in parts):
            if not all(by_id[part.coverage.outcome_id].coverage == "observations" for part in parts):
                raise FatalContractError("A replacement window mixes interval and observation-only evidence")
            if persist:
                combined.extend(parts)
            continue
        # Equal fact windows can be dependent pages of one acquisition. Keep their
        # row multiplicity and established composition; disjoint facts never share
        # this attribution merely because a store writes them in one batch.
        contributors = tuple(by_id[item.coverage.outcome_id] for item in parts)
        instants = tuple(item.retrieved_at for item in contributors if item.retrieved_at is not None)
        merged_calls = tuple(dict.fromkeys(call for item in contributors for call in item.calls))
        merged_id = stable_id("combined", *(item.outcome_id for item in contributors))
        if persist:
            repl_parts = cast("list[SuccessfulReplacement]", parts)
            native, combined_part_ann = concat_native_with_annotations(
                [(item.rows, item.annotations) for item in repl_parts],
                empty_schema=RowsSchema.polars_schema,
                series_conflict="prefer_last",
            )
            outcome = contributors[0].model_copy(
                update={
                    "outcome_id": merged_id,
                    "status": OutcomeStatus.EMPTY if native.is_empty() else OutcomeStatus.SUCCESS,
                    "retrieved_at": max(instants) if instants else None,
                    "calls": merged_calls,
                }
            )
            outcomes.append(outcome)
            fresh_outcomes.append(outcome)
            combined.append(
                cast(
                    "T",
                    SuccessfulReplacement(
                        CoverageInterval(
                            series_id, interval, outcome.retrieved_at, outcome.outcome_id, outcome.facts_ids
                        ),
                        native,
                        annotations=combined_part_ann,
                        replaced_facts_ids=tuple(
                            dict.fromkeys(
                                fact
                                for item in repl_parts
                                for fact in (item.replaced_facts_ids or item.coverage.facts_ids)
                            )
                        ),
                    ),
                )
            )
        else:
            has_any_rows = any(not _contribution_empty(item) for item in parts)
            outcome = contributors[0].model_copy(
                update={
                    "outcome_id": merged_id,
                    "status": OutcomeStatus.EMPTY if not has_any_rows else OutcomeStatus.SUCCESS,
                    "retrieved_at": max(instants) if instants else None,
                    "calls": merged_calls,
                }
            )
            outcomes.append(outcome)
            fresh_outcomes.append(outcome)
    return combined


def _combine_replacements(
    replacements: list[SuccessfulReplacement],
    fresh_outcomes: list[RetrievalOutcome],
    outcomes: list[RetrievalOutcome],
) -> list[SuccessfulReplacement]:
    """Subtract failed facts and times before composing dependent contributions."""
    return _compose_contributions(replacements, fresh_outcomes, outcomes, persist=True)


def _combine_bypass_contributions(
    contributions: list[_BypassContribution],
    fresh_outcomes: list[RetrievalOutcome],
    outcomes: list[RetrievalOutcome],
) -> None:
    """Validate axes, snapshot overlaps and outcome composition for ``cache='bypass'``."""
    _compose_contributions(contributions, fresh_outcomes, outcomes, persist=False)
