"""Reuse planning, inventory reconciliation, held evidence projection, and selector assessments."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from rivretrieve._internal.coverage import RequestedInterval, interval_envelope, remainder
from rivretrieve._internal.driver.provenance import _unique_calls
from rivretrieve._internal.driver.windows import _requested_interval
from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, SourceAcquisition
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.physical_window import native_window_envelope
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.source_acquisition import FailedSourceRequest
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RequestedSelector,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    admission,
    stable_id,
)
from rivretrieve._internal.store.authority import CurrentEvidence, project_evidence
from rivretrieve._internal.store.validation import AccumulatedStoreManifest
from rivretrieve._internal.time_axis import TimeAxis


def _observation_failure(outcome: RetrievalOutcome) -> bool:
    return outcome.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED) or (
        outcome.status is OutcomeStatus.UNRESOLVED and outcome.series_id is not None
    )


def _complete_inventory(snapshot: InventorySnapshot, inventories: tuple[InventorySnapshot, ...]) -> bool:
    """A completeness claim cannot outrun its required inventory dependencies."""
    by_id = {item.snapshot_id: item for item in inventories}

    def established(item: InventorySnapshot, visiting: frozenset[str]) -> bool:
        if item.completeness is not InventoryCompleteness.COMPLETE or item.snapshot_id in visiting:
            return False
        dependencies = tuple(
            reference.removeprefix("source-inventory:")
            for reference in item.evidence
            if reference.startswith("source-inventory:")
        )
        return all(key in by_id and established(by_id[key], visiting | {item.snapshot_id}) for key in dependencies)

    return established(snapshot, frozenset())


def _snapshot_matches(snapshot: InventorySnapshot, scope: SeriesScope, window: SeriesWindow) -> bool:
    held = snapshot.scope
    if snapshot.window is not None and snapshot.window.axis is not window.axis:
        converted = interval_envelope(
            RequestedInterval(window.start, window.end, axis=window.axis), snapshot.window.axis
        )
        window = SeriesWindow(start=converted.start, end=converted.end, axis=converted.axis)
    if snapshot.origin == "catalogue":
        return False
    if snapshot.window is not None and (snapshot.window.start > window.start or snapshot.window.end < window.end):
        return False
    if (
        held.provider_ids != scope.provider_ids
        or held.station_ids != scope.station_ids
        or held.product_ids != scope.product_ids
        or not set(held.predicates).issubset(scope.predicates)
    ):
        return False
    if scope.restriction is RestrictionKind.ALL:
        return held.restriction is RestrictionKind.ALL and snapshot.completeness is InventoryCompleteness.COMPLETE
    if held == scope:
        return snapshot.completeness is InventoryCompleteness.COMPLETE
    return held.restriction is RestrictionKind.ALL and snapshot.completeness is InventoryCompleteness.COMPLETE


@dataclass(frozen=True, slots=True)
class _ReusePlan:
    inventories: tuple[InventorySnapshot, ...]
    series: tuple[SourceSeries, ...]


def _remap_issue_evidence(issue: Issue, outcome_ids: Mapping[str, str], inventory_ids: Mapping[str, str]) -> Issue:
    if not issue.details:
        return issue
    details = dict(issue.details)
    for detail_key, identities in (("outcome_id", outcome_ids), ("snapshot_id", inventory_ids)):
        key = details.get(detail_key)
        if isinstance(key, str) and key in identities:
            details[detail_key] = identities[key]
    return issue.model_copy(update={"details": details})


def _bind_acquisition_evidence(
    outcomes: tuple[RetrievalOutcome, ...],
    inventories: tuple[InventorySnapshot, ...],
    issues: tuple[Issue, ...],
    calls: tuple[str, ...],
) -> tuple[tuple[RetrievalOutcome, ...], tuple[InventorySnapshot, ...], tuple[Issue, ...]]:
    """Bind derived evidence to the actual acquisition without changing source facts."""
    # Check raw identities before projections can give contradictory records
    # different IDs merely because their windows or facts differ.
    for records, key in ((outcomes, "outcome_id"), (inventories, "snapshot_id")):
        held: dict[str, object] = {}
        for item in records:
            identity = getattr(item, key)
            if identity in held and held[identity] != item:
                raise FatalContractError(f"Acquisition contradicts existing {key}")
            held[identity] = item
    outcome_ids = {item.outcome_id: stable_id(item.outcome_id, "acquisition", *calls) for item in outcomes}
    inventory_ids = {item.snapshot_id: stable_id(item.snapshot_id, "acquisition", *calls) for item in inventories}

    def reference(value: str) -> str:
        for prefix, identities in (("retrieval-outcome:", outcome_ids), ("source-inventory:", inventory_ids)):
            if value.startswith(prefix):
                key = value.removeprefix(prefix)
                return prefix + identities.get(key, key)
        return value

    return (
        tuple(
            item.model_copy(
                update={
                    "outcome_id": outcome_ids[item.outcome_id],
                    "calls": tuple(dict.fromkeys((*item.calls, *calls))),
                }
            )
            for item in outcomes
        ),
        tuple(
            item.model_copy(
                update={
                    "snapshot_id": inventory_ids[item.snapshot_id],
                    "evidence": tuple(
                        dict.fromkeys((*map(reference, item.evidence), *(f"source-call:{key}" for key in calls)))
                    ),
                }
            )
            for item in inventories
        ),
        tuple(_remap_issue_evidence(item, outcome_ids, inventory_ids) for item in issues),
    )


def _reconcile_acquired_inventories(
    acquired: SourceAcquisition,
    parsed_results: tuple[ParsedSeries, ...],
    scope: SeriesScope,
    window: SeriesWindow,
    *,
    durable_outcomes: tuple[RetrievalOutcome, ...] | None = None,
    declared_series: Mapping[str, SourceSeries] | None = None,
    candidate_inventories: tuple[InventorySnapshot, ...] | None = None,
    candidate_failed_requests: tuple[FailedSourceRequest, ...] | None = None,
    parsed_inventories: tuple[InventorySnapshot, ...] = (),
) -> tuple[InventorySnapshot, ...]:
    """Keep current inventory knowledge separate from transaction-bounded retrieval proof."""
    target_inventories = acquired.inventories if candidate_inventories is None else candidate_inventories
    if not target_inventories and not parsed_inventories:
        return ()
    declared = declared_series if declared_series is not None else {item.series_id: item for item in acquired.series}
    outcomes = (
        durable_outcomes
        if durable_outcomes is not None
        else (*acquired.outcomes, *(item for parsed in parsed_results for item in parsed.outcomes))
    )
    target_failed_requests = (
        acquired.failed_requests if candidate_failed_requests is None else candidate_failed_requests
    )
    reconciled = []
    for snapshot in target_inventories:
        compared = interval_envelope(
            RequestedInterval(window.start, window.end, axis=window.axis),
            snapshot.window.axis if snapshot.window is not None else window.axis,
        )
        snapshot_window = (
            SeriesWindow(start=compared.start, end=compared.end, axis=compared.axis)
            if snapshot.window is None
            else SeriesWindow(
                start=max(compared.start, snapshot.window.start),
                end=min(compared.end, snapshot.window.end),
                axis=compared.axis,
            )
            if snapshot.window.start <= compared.end and snapshot.window.end >= compared.start
            else None
        )
        if snapshot_window is None or not _snapshot_matches(snapshot, scope, snapshot_window):
            continue
        scoped_outcomes = tuple(
            item
            for item in outcomes
            if item.window.axis is snapshot_window.axis
            and item.window.start <= snapshot_window.end
            and item.window.end >= snapshot_window.start
        )
        reasons: list[str] = []
        members = set(snapshot.members)
        declared_facts = dict(snapshot.member_facts)
        scoped_observed = tuple(
            definition
            for parsed in parsed_results
            if any(
                item.window.axis is snapshot_window.axis
                and item.window.start <= snapshot_window.end
                and item.window.end >= snapshot_window.start
                for item in parsed.outcomes
            )
            for definition in parsed.series
        )
        if not members.issubset(declared):
            reasons.append("Acquisition inventory members lack declared physical definitions")
        for item in scoped_observed:
            definition = declared.get(item.series_id)
            if item.series_id not in members or definition is None:
                reasons.append("An observation response identifies a member outside the acquired inventory")
                continue
            if any(
                fact not in definition.facts
                or (item.series_id in declared_facts and fact.facts_id not in declared_facts[item.series_id])
                for fact in item.facts
            ):
                reasons.append("Observation physical facts differ from the acquired inventory facts")
        if any(
            event.window.axis is snapshot_window.axis
            and event.window.start <= snapshot_window.end
            and event.window.end >= snapshot_window.start
            and (not scope.station_ids or event.series.station_id in scope.station_ids)
            and (not scope.product_ids or event.series.product_id in scope.product_ids)
            for event in target_failed_requests
        ) or any(
            outcome.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED)
            and (
                outcome.series_id is None
                or not outcome.facts_ids
                or not set(outcome.facts_ids).issubset(declared_facts.get(outcome.series_id, ()))
            )
            for outcome in scoped_outcomes
        ):
            reasons.append("This acquisition has failed, unsupported or unresolved observation outcomes")
        for key in snapshot.members:
            definition = declared.get(key)
            if definition is None or not scope.matches(definition):
                continue
            for fact in definition.facts:
                if key in declared_facts and fact.facts_id not in declared_facts[key]:
                    continue
                if not scope.matches_facts(fact) or admission(fact).status != "supported":
                    continue
                observed_definition = any(item.series_id == key and fact in item.facts for item in scoped_observed)
                acquired_empty = any(
                    item.series_id == key and fact.facts_id in item.facts_ids and item.status is OutcomeStatus.EMPTY
                    for item in scoped_outcomes
                )
                identified_failure = any(
                    item.series_id == key
                    and fact.facts_id in item.facts_ids
                    and set(item.facts_ids).issubset(declared_facts.get(key, ()))
                    and _observation_failure(item)
                    for item in scoped_outcomes
                )
                if not observed_definition and not acquired_empty and not identified_failure:
                    reasons.append("A matching admitted member lacks a concrete response definition")
                coverage = tuple(
                    RequestedInterval(outcome.window.start, outcome.window.end, axis=outcome.window.axis)
                    for outcome in scoped_outcomes
                    if outcome.series_id == key
                    and fact.facts_id in outcome.facts_ids
                    and outcome.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
                )
                if not identified_failure and remainder(
                    RequestedInterval(snapshot_window.start, snapshot_window.end, axis=snapshot_window.axis), coverage
                ):
                    reasons.append("A matching admitted member lacks successful coverage in this acquisition")
        reason = "; ".join(dict.fromkeys(reasons)) if reasons else None
        linked_outcomes = tuple(
            outcome
            for outcome in scoped_outcomes
            if not (outcome.status is OutcomeStatus.NO_MATCH and outcome.requested_selector is not None)
        )
        evidence = (
            *snapshot.evidence,
            f"source-inventory:{snapshot.snapshot_id}",
            *(f"retrieval-outcome:{outcome.outcome_id}" for outcome in linked_outcomes),
        )
        instants = tuple(
            instant
            for instant in (snapshot.acquired_at, *(outcome.retrieved_at for outcome in linked_outcomes))
            if instant is not None
        )
        reconciled.append(
            InventorySnapshot(
                snapshot_id=stable_id(
                    snapshot.snapshot_id, scope.model_dump_json(), snapshot_window.model_dump_json(), *evidence, reason
                ),
                scope=scope,
                members=snapshot.members,
                member_facts=tuple(
                    (
                        key,
                        tuple(
                            fact.facts_id
                            for fact in declared[key].facts
                            if key not in declared_facts or fact.facts_id in declared_facts[key]
                        ),
                    )
                    for key in snapshot.members
                    if key in declared
                ),
                completeness=InventoryCompleteness.INCOMPLETE if reasons else InventoryCompleteness.COMPLETE,
                access=f"{snapshot.access}; reconciled against this retrieval's concrete outcomes",
                origin="response",
                acquired_at=max(instants) if instants else None,
                window=snapshot_window,
                evidence=evidence,
                reason=reason,
            )
        )
    for axis in TimeAxis:
        requested = interval_envelope(RequestedInterval(window.start, window.end, axis=window.axis), axis)
        if any(
            event.window.axis is axis
            and event.window.start <= requested.end
            and event.window.end >= requested.start
            and (not scope.station_ids or event.series.station_id in scope.station_ids)
            and (not scope.product_ids or event.series.product_id in scope.product_ids)
            for event in target_failed_requests
        ) or any(
            outcome.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED)
            and outcome.series_id is None
            and outcome.window.axis is axis
            and outcome.window.start <= requested.end
            and outcome.window.end >= requested.start
            for outcome in outcomes
        ):
            continue
        reconciled_complete = tuple(
            item
            for item in reconciled
            if item.completeness is InventoryCompleteness.COMPLETE
            and item.window is not None
            and item.window.axis is axis
        )
        has_incomplete_reconciled = any(
            item.completeness is not InventoryCompleteness.COMPLETE
            and item.window is not None
            and item.window.axis is axis
            and item.window.start <= requested.end
            and item.window.end >= requested.start
            for item in reconciled
        )
        parsed_complete = (
            tuple(
                item
                for item in parsed_inventories
                if item.completeness is InventoryCompleteness.COMPLETE
                and item.window is not None
                and item.window.axis is axis
                and _snapshot_matches(item, scope, item.window)
            )
            if not reconciled_complete and not has_incomplete_reconciled
            else ()
        )
        complete = reconciled_complete if reconciled_complete else parsed_complete
        intervals = tuple(
            RequestedInterval(item.window.start, item.window.end, axis=axis)
            for item in complete
            if item.window is not None
        )
        if (
            len(complete) < 2
            or any(not remainder(requested, (interval,)) for interval in intervals)
            or remainder(requested, intervals)
        ):
            continue
        members = tuple(dict.fromkeys(key for item in complete for key in item.members))
        member_facts = tuple(
            (
                key,
                tuple(
                    dict.fromkeys(
                        fact
                        for item in complete
                        for member, facts in item.member_facts
                        if member == key
                        for fact in facts
                    )
                ),
            )
            for key in members
        )
        member_facts_map = dict(member_facts)
        if not reconciled_complete and any(
            outcome.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED)
            and outcome.window.axis is axis
            and outcome.window.start <= requested.end
            and outcome.window.end >= requested.start
            and (
                outcome.series_id is None
                or not outcome.facts_ids
                or not set(outcome.facts_ids).issubset(member_facts_map.get(outcome.series_id, ()))
            )
            for outcome in outcomes
        ):
            continue
        instants = tuple(item.acquired_at for item in complete if item.acquired_at is not None)
        reconciled.append(
            InventorySnapshot(
                snapshot_id=stable_id("complete-acquisition-inventory", *(item.snapshot_id for item in complete)),
                scope=scope,
                members=members,
                member_facts=member_facts,
                completeness=InventoryCompleteness.COMPLETE,
                access="Complete independently bounded source acquisitions",
                origin="response",
                acquired_at=max(instants) if instants else None,
                window=SeriesWindow(start=requested.start, end=requested.end, axis=axis),
                evidence=tuple(f"source-inventory:{item.snapshot_id}" for item in complete),
            )
        )
    return tuple(reconciled)


def _covered_facts(
    manifest: AccumulatedStoreManifest,
    definition: SourceSeries,
    scope: SeriesScope,
    window: SeriesWindow,
    inventories: tuple[InventorySnapshot, ...] = (),
    requested: RequestedWindow | None = None,
) -> bool:
    interval = RequestedInterval(window.start, window.end, axis=window.axis)
    return all(
        any(
            not remainder(
                interval_envelope(
                    _requested_interval(requested, None, facts=(fact,)) if requested is not None else interval, axis
                ),
                (
                    *(
                        item.interval
                        for item in manifest.coverage
                        if item.series_id == definition.series_id
                        and fact.facts_id in item.facts_ids
                        and item.interval.axis is axis
                    ),
                    *(
                        RequestedInterval(item.window.start, item.window.end, axis=axis)
                        for item in inventories
                        if item.completeness is InventoryCompleteness.COMPLETE
                        and item.origin != "catalogue"
                        and item.window is not None
                        and _snapshot_matches(item, scope, item.window)
                        and item.window.axis is axis
                        and (
                            definition.series_id not in item.members
                            or (
                                definition.series_id in dict(item.member_facts)
                                and fact.facts_id not in dict(item.member_facts)[definition.series_id]
                            )
                        )
                    ),
                ),
            )
            for axis in TimeAxis
        )
        for fact in definition.facts
        if scope.matches_facts(fact) and admission(fact).status == "supported"
    )


def _explicit_reuse(
    manifest: AccumulatedStoreManifest,
    scope: SeriesScope,
    window: SeriesWindow,
    requested: RequestedWindow | None = None,
) -> _ReusePlan | None:
    """A closed identity scope may use independently acquired member inventories."""
    identity_scope = scope.model_copy(update={"predicates": ()})
    members = []
    snapshots: dict[str, InventorySnapshot] = {}
    for definition in manifest.series:
        if not identity_scope.matches(definition):
            continue
        observed = None
        for snapshot in reversed(manifest.inventories):
            held = snapshot.scope
            if snapshot.origin == "catalogue" or (held.provider_ids, held.station_ids, held.product_ids) != (
                scope.provider_ids,
                scope.station_ids,
                scope.product_ids,
            ):
                continue
            compared = interval_envelope(
                RequestedInterval(window.start, window.end, axis=window.axis),
                snapshot.window.axis if snapshot.window else window.axis,
            )
            if snapshot.window is not None and (
                snapshot.window.start > compared.end or snapshot.window.end < compared.start
            ):
                continue
            if definition.series_id in snapshot.members:
                facts = dict(snapshot.member_facts).get(definition.series_id)
                observed = (
                    definition
                    if facts is None
                    else definition.model_copy(
                        update={"facts": tuple(fact for fact in definition.facts if fact.facts_id in facts)}
                    )
                )
                if scope.matches(observed):
                    snapshots[snapshot.snapshot_id] = snapshot
                break
            if snapshot.completeness is InventoryCompleteness.COMPLETE and _snapshot_matches(snapshot, scope, window):
                break
        if observed is None or not scope.matches(observed):
            continue
        contributors = tuple(
            item for item in manifest.inventories if f"source-inventory:{item.snapshot_id}" in snapshot.evidence
        )
        if not _covered_facts(manifest, observed, scope, window, contributors, requested):
            return None
        members.append(observed)
    ids = {item.series_id for item in members}
    variants = {value for item in members for value in (item.variant, item.identity.published_id) if value is not None}
    if not members or not set(scope.series_ids).issubset(ids) or not set(scope.variants).issubset(variants):
        return None
    if not any(
        scope.matches_facts(fact) and admission(fact).status == "supported" for item in members for fact in item.facts
    ):
        return None
    return _ReusePlan(tuple(snapshots.values()), tuple(members))


def _reusable_snapshot(
    manifest: AccumulatedStoreManifest,
    scope: SeriesScope,
    window: SeriesWindow,
    requested: RequestedWindow | None = None,
) -> _ReusePlan | None:
    if scope.restriction is RestrictionKind.EXPLICIT:
        return _explicit_reuse(manifest, scope, window, requested)
    definitions = {item.series_id: item for item in manifest.series}
    newer_overlaps: list[InventorySnapshot] = []
    for snapshot in reversed(manifest.inventories):
        held = snapshot.scope
        if snapshot.origin == "catalogue":
            continue
        compared = interval_envelope(
            RequestedInterval(window.start, window.end, axis=window.axis),
            snapshot.window.axis if snapshot.window else window.axis,
        )
        if (held.provider_ids, held.station_ids, held.product_ids) != (
            scope.provider_ids,
            scope.station_ids,
            scope.product_ids,
        ):
            continue
        if any(
            left.field == right.field and left.value != right.value
            for left in held.predicates
            for right in scope.predicates
        ):
            continue
        if held.restriction is RestrictionKind.EXPLICIT and scope.restriction is RestrictionKind.EXPLICIT:
            if held.series_ids and scope.series_ids and not set(held.series_ids).intersection(scope.series_ids):
                continue
            if held.variants and scope.variants and not set(held.variants).intersection(scope.variants):
                continue
        if snapshot.window is not None and (
            snapshot.window.start > compared.start or snapshot.window.end < compared.end
        ):
            if snapshot.window.start <= compared.end and snapshot.window.end >= compared.start:
                newer_overlaps.append(snapshot)
            continue
        # New narrower source knowledge can invalidate an older broad identity
        # proof even when the old interval still has successfully cached rows.
        if any(
            (
                item.scope.restriction is RestrictionKind.ALL
                and (
                    item.completeness is not InventoryCompleteness.COMPLETE
                    or set(item.members) != set(snapshot.members)
                    or (item.member_facts and dict(item.member_facts) != dict(snapshot.member_facts))
                )
            )
            or not set(item.members).issubset(snapshot.members)
            or any(
                not set(facts).issubset(dict(snapshot.member_facts).get(member, ()))
                for member, facts in item.member_facts
            )
            for item in newer_overlaps
        ):
            return None
        # A newer applicable observation cannot be hidden by an older inventory.
        if scope.restriction is RestrictionKind.ALL and not _snapshot_matches(snapshot, scope, window):
            return None
        if not _complete_inventory(snapshot, manifest.inventories):
            return None
        acquired_facts = dict(snapshot.member_facts)
        observed_members = tuple(
            definitions[key].model_copy(
                update={
                    "facts": tuple(
                        fact
                        for fact in definitions[key].facts
                        if key not in acquired_facts or fact.facts_id in acquired_facts[key]
                    )
                }
            )
            for key in snapshot.members
            if key in definitions
        )
        members = tuple(item for item in observed_members if scope.matches(item))
        if scope.restriction is RestrictionKind.EXPLICIT:
            ids = {item.series_id for item in members}
            variants = {
                value for item in members for value in (item.variant, item.identity.published_id) if value is not None
            }
            if not members or not set(scope.series_ids).issubset(ids) or not set(scope.variants).issubset(variants):
                return None
        if members and not any(
            scope.matches_facts(fact) and admission(fact).status == "supported"
            for definition in members
            for fact in definition.facts
        ):
            return None
        contributors = tuple(
            item for item in manifest.inventories if f"source-inventory:{item.snapshot_id}" in snapshot.evidence
        )
        if all(_covered_facts(manifest, definition, scope, window, contributors, requested) for definition in members):
            return _ReusePlan((snapshot,), members)
        return None
    return None


def _overlaps(outcome: RetrievalOutcome, interval: RequestedInterval) -> bool:
    compared = interval_envelope(interval, outcome.window.axis)
    return outcome.window.start <= compared.end and outcome.window.end >= compared.start


def _issue_in_scope(
    issue: Issue,
    station: str,
    product: str,
    series_ids: tuple[str, ...],
    *,
    interval: RequestedInterval,
    outcomes: tuple[RetrievalOutcome, ...],
    resolved_scope: SeriesScope | None = None,
    facts_ids: tuple[str, ...] = (),
) -> bool:
    details = issue.details or {}
    explicit = details.get("outcome_id")
    if explicit is not None:
        associated = tuple(item for item in outcomes if item.outcome_id == explicit)
        if not any(
            item.station_id == station
            and item.product_id == product
            and (item.series_id is None or item.series_id in series_ids)
            and (not facts_ids or not item.facts_ids or set(item.facts_ids).intersection(facts_ids))
            and _overlaps(item, interval)
            for item in associated
        ):
            return False
    if facts_ids:
        if details.get("facts_id") is not None and details["facts_id"] not in facts_ids:
            return False
        declared = details.get("facts_ids")
        if isinstance(declared, (tuple, list)) and declared and not set(declared).intersection(facts_ids):
            return False
    inventory_scope = details.get("inventory_scope")
    if (
        issue.code == "source.inventory_unresolved"
        and not any(
            details.get(key) is not None
            for key in ("series_id", "series_ids", "variant", "variants", "facts_id", "facts_ids")
        )
        and resolved_scope is not None
        and resolved_scope.restriction is RestrictionKind.EXPLICIT
        and inventory_scope is not None
    ):
        try:
            assessed_scope = SeriesScope.model_validate(inventory_scope)
        except (ValueError, TypeError) as error:
            raise FatalContractError("Stored inventory diagnostic scope is malformed") from error
        if assessed_scope.restriction is RestrictionKind.ALL:
            return False
    if not all(
        details.get(key) is None or details[key] in allowed
        for key, allowed in (
            ("station_id", (station,)),
            ("product_id", (product,)),
            ("series_id", series_ids),
        )
    ):
        return False
    references = details.get("acquisition_ids")
    if references is not None:
        if not isinstance(references, (list, tuple)) or not all(isinstance(key, str) for key in references):
            raise FatalContractError("Stored issue acquisition references are malformed")
        return any(
            set(item.calls).intersection(references)
            and item.station_id == station
            and item.product_id == product
            and (item.series_id is None or item.series_id in series_ids)
            and _overlaps(item, interval)
            for item in outcomes
        )
    assessments = tuple(
        item
        for item in outcomes
        if item.station_id == station
        and item.product_id == product
        and (item.series_id is None or item.series_id in series_ids)
        and (details.get("series_id") is None or item.series_id == details["series_id"])
        and item.reason == issue.message
    )
    return not assessments or any(_overlaps(item, interval) for item in assessments)


def _held_outcomes(
    manifest: AccumulatedStoreManifest,
    station: str,
    product: str,
    series_ids: tuple[str, ...],
    facts_ids: tuple[str, ...],
    interval: RequestedInterval,
) -> tuple[RetrievalOutcome, ...]:
    """Keep original applicable acquisitions rather than manufacture read-time ones."""
    compared = {axis: interval_envelope(interval, axis) for axis in TimeAxis}
    supported = {
        record.outcome_id
        for record in manifest.coverage
        if (not facts_ids or set(record.facts_ids).intersection(facts_ids))
        and record.interval.start <= compared[record.interval.axis].end
        and record.interval.end >= compared[record.interval.axis].start
    }
    retained = []
    for item in manifest.outcomes:
        if (
            item.station_id != station
            or item.product_id != product
            or (item.series_id is not None and item.series_id not in series_ids)
            or (item.facts_ids and facts_ids and not set(item.facts_ids).intersection(facts_ids))
        ):
            continue
        if item.coverage == "observations" and item.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
            native = interval_envelope(interval, TimeAxis.NATIVE)
            keys = tuple(
                key
                for key in item.observation_keys
                if (not facts_ids or key[0] in facts_ids) and native.start <= key[1] <= native.end
            )
            if keys:
                retained.append(item)
            continue
        if not _overlaps(item, interval):
            continue
        if item.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY) and item.outcome_id not in supported:
            continue
        retained.append(item)
    return tuple(retained)


def _inventory_in_request(
    snapshot: InventorySnapshot,
    scope: SeriesScope,
    request: ObservationRequest,
    definitions: Mapping[str, SourceSeries],
) -> bool:
    """Select applicable inventory claims without rewriting their source scope."""
    requested = scope.model_copy(update={"station_ids": request.stations, "product_ids": tuple(request.products)})
    allowed_stations = set(snapshot.scope.station_ids) if snapshot.scope.station_ids else set(request.stations)
    allowed_products = (
        {ProductId(item) for item in snapshot.scope.product_ids}
        if snapshot.scope.product_ids
        else set(request.products)
    )
    if not any(station in allowed_stations and product in allowed_products for station, product in request.pairs):
        return False
    for scope_field in ("provider_ids", "series_ids", "variants"):
        left, right = getattr(snapshot.scope, scope_field), getattr(requested, scope_field)
        if left and right and not set(left).intersection(right):
            return False
    for left in snapshot.scope.predicates:
        if any(right.field == left.field and right.value != left.value for right in requested.predicates):
            return False
    if snapshot.window is not None:
        interval = _requested_interval(
            request.window,
            None,
            facts=tuple(
                fact
                for key in snapshot.members
                if key in definitions
                for fact in definitions[key].facts
                if scope.matches_facts(fact)
            ),
        )
        compared = interval_envelope(interval, snapshot.window.axis)
        if snapshot.window.start > compared.end or snapshot.window.end < compared.start:
            return False
    return True


def _held_issues(
    evidence: CurrentEvidence,
    request: ObservationRequest,
    scope: SeriesScope,
    definitions: dict[str, SourceSeries],
) -> tuple[Issue, ...]:
    """Select source issue scopes before acquisition-reference projection."""
    start = datetime.fromisoformat(request.window.start.isoformat())
    end = datetime.fromisoformat(request.window.end.isoformat())
    identity_scope = scope.model_copy(update={"predicates": ()})
    pairs = []
    for station, product in request.pairs:
        members = tuple(
            item
            for item in definitions.values()
            if item.station_id == station and item.product_id == product and identity_scope.matches(item)
        )
        facts = tuple(fact for item in members for fact in item.facts if scope.matches_facts(fact))
        interval = native_window_envelope(start, end, facts)
        pairs.append(
            (
                station,
                product,
                tuple(item.series_id for item in members),
                tuple(fact.facts_id for fact in facts),
                interval,
            )
        )
    return tuple(
        issue
        for issue in evidence.issues
        if any(
            _issue_in_scope(
                issue,
                station,
                str(product),
                identities,
                facts_ids=facts,
                interval=interval,
                outcomes=evidence.outcomes,
                resolved_scope=scope,
            )
            for station, product, identities, facts, interval in pairs
        )
    )


def _project_returned_evidence(
    request: ObservationRequest,
    scope: SeriesScope,
    definitions: dict[str, SourceSeries],
    inventories: tuple[InventorySnapshot, ...],
    outcomes: tuple[RetrievalOutcome, ...],
    issues: tuple[Issue, ...],
    calls: tuple[dict[str, object], ...],
    *,
    held: CurrentEvidence | None = None,
    supporting_outcomes: tuple[RetrievalOutcome, ...] = (),
) -> tuple[CurrentEvidence, tuple[SourceSeries, ...]]:
    """Close request evidence over intact inventories and acquisition identities."""
    original_issues = _held_issues(held, request, scope, definitions) if held is not None else ()
    # Do not collapse equal notes from independent fresh acquisitions. Only
    # avoid adding a held record already carried by the current result path.
    issues = (*tuple(item for item in original_issues if item not in issues), *issues)
    evidence = project_evidence(
        CurrentEvidence(
            (*outcomes, *(held.outcomes if held is not None else ())),
            (*inventories, *(held.inventories if held is not None else ())),
            issues,
            _unique_calls((*(held.source_calls if held is not None else ()), *calls)),
            (*supporting_outcomes, *(held.supporting_outcomes if held is not None else ())),
        ),
        outcome_ids=frozenset(item.outcome_id for item in outcomes),
        inventory_ids=frozenset(
            item.snapshot_id for item in inventories if _inventory_in_request(item, scope, request, definitions)
        ),
    )
    needed = {
        item.series_id for item in (*evidence.outcomes, *evidence.supporting_outcomes) if item.series_id is not None
    }
    needed.update(key for item in evidence.inventories for key in item.members)
    requested_pairs = frozenset(request.pairs)
    needed.update(
        item.series_id
        for item in definitions.values()
        if (item.station_id, ProductId(item.product_id)) in requested_pairs and scope.matches(item)
    )
    return evidence, tuple(item for key, item in definitions.items() if key in needed)


def _dedupe_outcomes(items: Sequence[RetrievalOutcome]) -> tuple[RetrievalOutcome, ...]:
    unique: dict[str, RetrievalOutcome] = {}
    for item in items:
        previous = unique.setdefault(item.outcome_id, item)
        if previous != item:
            raise FatalContractError("Conflicting acquisition outcome identities")
    return tuple(unique.values())


def _assess_finite_selectors(
    provider_id: ProviderId,
    assessments: list[tuple[SeriesScope, SeriesWindow]],
    definitions: dict[str, SourceSeries],
    inventories: list[InventorySnapshot],
    outcomes: list[RetrievalOutcome],
) -> tuple[tuple[RetrievalOutcome, ...], tuple[Issue, ...]]:
    generated: list[RetrievalOutcome] = []
    generated_issues: list[Issue] = []
    for scope, window in assessments:
        if scope.restriction is not RestrictionKind.EXPLICIT:
            continue
        station, product = scope.station_ids[0], scope.product_ids[0]
        selectors = (
            *(RequestedSelector(kind="variant", value=value) for value in scope.variants),
            *(RequestedSelector(kind="series_id", value=value) for value in scope.series_ids),
        )
        for selector in selectors:
            narrowed = scope.model_copy(
                update={"variants" if selector.kind == "variant" else "series_ids": (selector.value,)}
            )
            identity_scope = narrowed.model_copy(update={"predicates": ()})
            represented = False
            for outcome in outcomes:
                definition = definitions.get(outcome.series_id) if outcome.series_id is not None else None
                if definition is None or not identity_scope.matches(definition):
                    continue
                if not _overlaps(outcome, RequestedInterval(window.start, window.end, axis=window.axis)):
                    continue
                if outcome.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                    represented = True
                    break
                if any(
                    fact.facts_id in outcome.facts_ids and narrowed.matches_facts(fact) for fact in definition.facts
                ):
                    represented = True
                    break
            if represented:
                continue
            relevant = [
                item
                for item in inventories
                if item.origin != "catalogue"
                and (not item.scope.provider_ids or set(narrowed.provider_ids).issubset(item.scope.provider_ids))
                and (not item.scope.station_ids or set(narrowed.station_ids).issubset(item.scope.station_ids))
                and (not item.scope.product_ids or set(narrowed.product_ids).issubset(item.scope.product_ids))
                and set(item.scope.predicates).issubset(narrowed.predicates)
                and (
                    item.window is None
                    or (
                        item.window.start
                        <= interval_envelope(
                            RequestedInterval(window.start, window.end, axis=window.axis), item.window.axis
                        ).start
                        and item.window.end
                        >= interval_envelope(
                            RequestedInterval(window.start, window.end, axis=window.axis), item.window.axis
                        ).end
                    )
                )
                and (
                    not item.scope.series_ids
                    or (bool(narrowed.series_ids) and set(narrowed.series_ids).issubset(item.scope.series_ids))
                )
                and (
                    not item.scope.variants
                    or (bool(narrowed.variants) and set(narrowed.variants).issubset(item.scope.variants))
                )
            ]
            settled = bool(relevant) and relevant[-1].completeness is InventoryCompleteness.COMPLETE
            reason = (
                f"No source series matches requested {selector.kind} {selector.value!r} in the acquired scoped inventory"
                if settled
                else f"The acquired evidence cannot settle requested {selector.kind} {selector.value!r}"
            )
            outcome = RetrievalOutcome(
                outcome_id=stable_id(
                    "requested-selector",
                    str(provider_id),
                    station,
                    product,
                    narrowed.model_dump_json(),
                    window.model_dump_json(),
                    *(item.snapshot_id for item in relevant),
                    reason,
                ),
                series_id=None,
                station_id=station,
                product_id=product,
                window=window,
                status=OutcomeStatus.NO_MATCH if settled else OutcomeStatus.UNRESOLVED,
                reason=reason,
                requested_selector=selector,
            )
            generated.append(outcome)
            generated_issues.append(
                Issue(
                    severity="warning",
                    code="source.no_match" if settled else "source.inventory_unresolved",
                    message=reason,
                    details={
                        "station_id": station,
                        "product_id": product,
                        "outcome_id": outcome.outcome_id,
                        "requested_selector": selector.model_dump(mode="json"),
                        "inventory_scope": scope.model_dump(mode="json"),
                    },
                    provider_id=provider_id,
                )
            )
    return tuple(generated), tuple(generated_issues)


def _finite_selector_assessments(
    provider_id: ProviderId,
    assessments: list[tuple[SeriesScope, SeriesWindow]],
    definitions: dict[str, SourceSeries],
    inventories: list[InventorySnapshot],
    outcomes: list[RetrievalOutcome],
    issues: list[Issue],
) -> tuple[RetrievalOutcome, ...]:
    """Account for each finite caller member without inventing a source identity."""
    previous = {item.outcome_id for item in outcomes if item.requested_selector is not None}
    outcomes[:] = [item for item in outcomes if item.requested_selector is None]
    issues[:] = [item for item in issues if (item.details or {}).get("outcome_id") not in previous]
    generated, generated_issues = _assess_finite_selectors(provider_id, assessments, definitions, inventories, outcomes)
    outcomes.extend(generated)
    issues.extend(generated_issues)
    return generated


def _result_metadata(
    scope: SeriesScope,
    definitions: dict[str, SourceSeries],
    inventories: list[InventorySnapshot],
    outcomes: list[RetrievalOutcome],
    *,
    requested_pairs: frozenset[tuple[str, ProductId]] | None = None,
) -> tuple[
    tuple[SourceSeries, ...],
    tuple[InventorySnapshot, ...],
    tuple[RetrievalOutcome, ...],
    tuple[RetrievalOutcome, ...],
]:
    selected_ids = {
        item.series_id
        for item in definitions.values()
        if scope.matches(item)
        and (requested_pairs is None or (item.station_id, ProductId(item.product_id)) in requested_pairs)
    }
    identity_scope = scope.model_copy(update={"predicates": ()})
    requested_ids = {
        item.series_id
        for item in definitions.values()
        if identity_scope.matches(item)
        and (requested_pairs is None or (item.station_id, ProductId(item.product_id)) in requested_pairs)
    }
    retained_outcomes: list[RetrievalOutcome] = []
    excluded_outcomes: list[RetrievalOutcome] = []
    for item in _dedupe_outcomes(outcomes):
        if (
            (
                item.series_id is None
                and (requested_pairs is None or (item.station_id, ProductId(item.product_id)) in requested_pairs)
            )
            or item.series_id in selected_ids
            or (item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY) and item.series_id in requested_ids)
        ):
            retained_outcomes.append(item)
        else:
            excluded_outcomes.append(item)
    return (
        tuple(definitions.values()),
        tuple({item.snapshot_id: item for item in inventories}.values()),
        tuple(retained_outcomes),
        tuple(excluded_outcomes),
    )
