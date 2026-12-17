"""Group acquisition indexing, payload slot lifecycle, and deferred inventory finalization."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from rivretrieve._internal.acquisition_dependencies import validate_acquisition_dependencies
from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.driver.reuse import _observation_failure, _ReusePlan
from rivretrieve._internal.engine import (
    FetchWindow,
    InterpretationContext,
    InterpretedPayload,
    Payload,
    RenderedWindow,
    SourceAcquisition,
    WithIssues,
    _clamp_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.source_acquisition import FailedSourceRequest
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
)


@dataclass(frozen=True, slots=True)
class _PairRetrieval:
    """Independent selection, cache proof and source bounds for one station product."""

    station: str
    product: ProductId
    scope: SeriesScope
    series: tuple[SourceSeries, ...]
    interval: RequestedInterval
    window: SeriesWindow
    reuse: _ReusePlan | None
    fetch_window: FetchWindow | None
    rendered: tuple[RenderedWindow, ...]


@dataclass(frozen=True, slots=True)
class _AcquisitionIndex:
    series_by_id: dict[str, SourceSeries] = field(default_factory=dict)
    non_empty_outcomes: tuple[RetrievalOutcome, ...] = ()
    non_empty_outcomes_by_pair: dict[tuple[str, str], tuple[RetrievalOutcome, ...]] = field(default_factory=dict)
    empty_outcomes_by_pair: dict[tuple[str, str], tuple[RetrievalOutcome, ...]] = field(default_factory=dict)
    failed_outcomes_by_pair: dict[tuple[str, str], tuple[RetrievalOutcome, ...]] = field(default_factory=dict)
    failure_outcomes_by_series_id: dict[str, tuple[RetrievalOutcome, ...]] = field(default_factory=dict)
    failed_requests_by_pair: dict[tuple[str, str], tuple[FailedSourceRequest, ...]] = field(default_factory=dict)
    evidence_pairs: frozenset[tuple[str, str]] = frozenset()
    inventories_by_pair: dict[tuple[str, str], tuple[InventorySnapshot, ...]] = field(default_factory=dict)
    global_inventories: tuple[InventorySnapshot, ...] = ()


def _index_source_acquisition(fetched: SourceAcquisition) -> _AcquisitionIndex:
    series_by_id = {item.series_id: item for item in fetched.series}
    non_empty_outcomes_list: list[RetrievalOutcome] = []
    non_empty_by_pair_mut: dict[tuple[str, str], list[RetrievalOutcome]] = {}
    empty_by_pair_mut: dict[tuple[str, str], list[RetrievalOutcome]] = {}
    failed_by_pair_mut: dict[tuple[str, str], list[RetrievalOutcome]] = {}
    failure_by_sid_mut: dict[str, list[RetrievalOutcome]] = {}
    evidence_pairs_mut: set[tuple[str, str]] = set()
    for item in fetched.outcomes:
        evidence_pairs_mut.add((item.station_id, item.product_id))
        if item.status is OutcomeStatus.EMPTY:
            definition = series_by_id.get(item.series_id) if item.series_id is not None else None
            if definition is None:
                raise FatalContractError("Acquired empty outcome lacks a concrete source definition")
            established_ids = {fact.facts_id for fact in definition.facts}
            if any(key not in established_ids for key in item.facts_ids):
                raise FatalContractError("Acquired empty outcome references unknown physical facts")
            empty_by_pair_mut.setdefault((definition.station_id, definition.product_id), []).append(item)
            continue
        non_empty_outcomes_list.append(item)
        non_empty_by_pair_mut.setdefault((item.station_id, item.product_id), []).append(item)
        if _observation_failure(item):
            failed_by_pair_mut.setdefault((item.station_id, item.product_id), []).append(item)
        if item.series_id is not None and item.status in (
            OutcomeStatus.FAILED,
            OutcomeStatus.UNSUPPORTED,
            OutcomeStatus.UNRESOLVED,
        ):
            failure_by_sid_mut.setdefault(item.series_id, []).append(item)
    failed_req_mut: dict[tuple[str, str], list[FailedSourceRequest]] = {}
    for event in fetched.failed_requests:
        pair_key = (event.series.station_id, event.series.product_id)
        evidence_pairs_mut.add(pair_key)
        failed_req_mut.setdefault(pair_key, []).append(event)
    inv_by_pair_mut: dict[tuple[str, str], list[InventorySnapshot]] = {}
    global_invs_list: list[InventorySnapshot] = []
    for snapshot in fetched.inventories:
        if len(snapshot.scope.station_ids) == 1 and len(snapshot.scope.product_ids) == 1:
            inv_by_pair_mut.setdefault((snapshot.scope.station_ids[0], snapshot.scope.product_ids[0]), []).append(
                snapshot
            )
        else:
            global_invs_list.append(snapshot)
    return _AcquisitionIndex(
        series_by_id=series_by_id,
        non_empty_outcomes=tuple(non_empty_outcomes_list),
        non_empty_outcomes_by_pair={k: tuple(v) for k, v in non_empty_by_pair_mut.items()},
        empty_outcomes_by_pair={k: tuple(v) for k, v in empty_by_pair_mut.items()},
        failed_outcomes_by_pair={k: tuple(v) for k, v in failed_by_pair_mut.items()},
        failure_outcomes_by_series_id={k: tuple(v) for k, v in failure_by_sid_mut.items()},
        failed_requests_by_pair={k: tuple(v) for k, v in failed_req_mut.items()},
        evidence_pairs=frozenset(evidence_pairs_mut),
        inventories_by_pair={k: tuple(v) for k, v in inv_by_pair_mut.items()},
        global_inventories=tuple(global_invs_list),
    )


def _snapshot_has_overlapping_failure(
    snapshot: InventorySnapshot,
    failure_outcomes_by_series_id: Mapping[str, tuple[RetrievalOutcome, ...] | list[RetrievalOutcome]],
    unidentified_failure_outcomes: tuple[RetrievalOutcome, ...] | list[RetrievalOutcome] = (),
) -> bool:
    snapshot_member_facts = dict(snapshot.member_facts)
    if any(
        (not item.facts_ids or not set(item.facts_ids).issubset(snapshot_member_facts.get(member_id, ())))
        and (snapshot.window is None or item.window.axis is snapshot.window.axis)
        and (
            snapshot.window is None
            or (item.window.start <= snapshot.window.end and item.window.end >= snapshot.window.start)
        )
        for member_id in snapshot.members
        for item in failure_outcomes_by_series_id.get(member_id, ())
    ):
        return True
    if snapshot.window is None or not unidentified_failure_outcomes:
        return False
    return any(
        item.window.axis is snapshot.window.axis
        and item.window.start <= snapshot.window.end
        and item.window.end >= snapshot.window.start
        and (not snapshot.scope.station_ids or item.station_id in snapshot.scope.station_ids)
        and (not snapshot.scope.product_ids or item.product_id in snapshot.scope.product_ids)
        for item in unidentified_failure_outcomes
    )


def _finalize_fetched_windowed_inventory(
    original_snapshot: InventorySnapshot,
    failure_outcomes_by_series_id: Mapping[str, tuple[RetrievalOutcome, ...] | list[RetrievalOutcome]],
    unidentified_failure_outcomes: tuple[RetrievalOutcome, ...] | list[RetrievalOutcome],
    remapped_ids: dict[str, str],
) -> InventorySnapshot:
    updated = original_snapshot
    if remapped_ids:
        remapped_evidence = tuple(
            "source-inventory:"
            + remapped_ids.get(reference.removeprefix("source-inventory:"), reference.removeprefix("source-inventory:"))
            if reference.startswith("source-inventory:")
            else reference
            for reference in updated.evidence
        )
        if remapped_evidence != updated.evidence:
            updated = updated.model_copy(update={"evidence": remapped_evidence})
    if (
        updated.window is not None
        and updated.completeness is InventoryCompleteness.COMPLETE
        and _snapshot_has_overlapping_failure(updated, failure_outcomes_by_series_id, unidentified_failure_outcomes)
    ):
        updated = updated.model_copy(
            update={
                "completeness": InventoryCompleteness.INCOMPLETE,
                "reason": "The source transaction has failed, unsupported or unresolved outcomes",
            }
        )
    if updated != original_snapshot:
        updated = updated.model_copy(
            update={
                "snapshot_id": stable_id(
                    original_snapshot.snapshot_id, updated.model_dump_json(exclude={"snapshot_id"})
                )
            }
        )
        remapped_ids[original_snapshot.snapshot_id] = updated.snapshot_id
    return updated


@dataclass(slots=True)
class _AcquiredGroup:
    """Acquired payload group releasing each ``Payload`` once all consumers parse it."""

    acquisition: WithIssues[tuple[Payload, ...]]
    payload_slots: list[Payload | None]
    interpretation_slots: list[dict[tuple[tuple[str, ProductId], ...], list[InterpretedPayload]]]
    pending_plans: list[dict[tuple[str, ProductId], _PairRetrieval]]
    remaining_consumers: list[int]
    slot_is_shared: list[bool]
    slot_indices_by_pair: dict[tuple[str, ProductId], tuple[int, ...]]
    pairs_with_payloads: frozenset[tuple[str, ProductId]]
    payload_acquisition_ids: tuple[str, ...]
    remaining_plans: int
    group_scope: SeriesScope
    fetched_index: _AcquisitionIndex = field(default_factory=_AcquisitionIndex)
    group_recorded: bool = False
    recorded_failed_call_ids: set[str] = field(default_factory=set)
    immediate_pair_inventories: dict[tuple[str, str], list[InventorySnapshot]] = field(default_factory=dict)
    immediate_global_inventories: list[InventorySnapshot] = field(default_factory=list)
    deferred_pair_inventories: dict[tuple[str, str], list[InventorySnapshot]] = field(default_factory=dict)
    deferred_global_inventories: list[InventorySnapshot] = field(default_factory=list)
    remapped_fetched_inventory_ids: dict[str, str] = field(default_factory=dict)
    group_failure_outcomes_by_series_id: dict[str, list[RetrievalOutcome]] = field(default_factory=dict)
    group_unidentified_failure_outcomes: list[RetrievalOutcome] = field(default_factory=list)
    fetched_issue_indices: list[int] = field(default_factory=list)
    parsed_issue_indices: list[int] = field(default_factory=list)
    recorded_inventory_ids: set[str] = field(default_factory=set)
    deferred_reconcile_contexts: list[
        tuple[
            SeriesScope,
            SeriesWindow,
            tuple[ParsedSeries, ...],
            tuple[RetrievalOutcome, ...],
            tuple[FailedSourceRequest, ...],
        ]
    ] = field(default_factory=list)
    deferred_empty_pair_checks: list[tuple[str, ProductId, SeriesScope, SeriesWindow]] = field(default_factory=list)


def _effective_pair_payload(
    received: Payload,
    plan: _PairRetrieval,
    *,
    shared: bool,
    multi_pair_group: bool = False,
) -> Payload:
    if shared:
        pair_known = tuple(
            item
            for item in received.known_series
            if item.station_id == plan.station and item.product_id == plan.product
        )
        return replace(
            received,
            station_products=((plan.station, plan.product),),
            fetch_window=_clamp_fetch_window(received.fetch_window, plan.fetch_window),
            scope=plan.scope,
            known_series=pair_known or plan.series,
        )
    return replace(
        received,
        scope=plan.scope if multi_pair_group else (received.scope or plan.scope),
        known_series=received.known_series or plan.series,
    )


def _all_plans_interpreted(
    received: Payload,
    plans: Mapping[tuple[str, ProductId], _PairRetrieval],
    slot_interpretations: Mapping[tuple[tuple[str, ProductId], ...], list[InterpretedPayload]],
    *,
    shared: bool,
    multi_pair_group: bool = False,
) -> bool:
    if not plans:
        return False
    used_indices: dict[tuple[tuple[str, ProductId], ...], set[int]] = {}
    for item in plans.values():
        context = InterpretationContext.from_payload(
            _effective_pair_payload(received, item, shared=shared, multi_pair_group=multi_pair_group)
        )
        bucket = slot_interpretations.get(context.station_products)
        if not bucket:
            return False
        used = used_indices.setdefault(context.station_products, set())
        matched_index = next(
            (idx for idx, entry in enumerate(bucket) if idx not in used and entry.context == context),
            None,
        )
        if matched_index is None:
            return False
        used.add(matched_index)
    return True


def _acquire_group(
    raw_fetched: WithIssues[tuple[Payload, ...]],
    group: tuple[_PairRetrieval, ...],
    *,
    retain_bytes: bool = True,
    group_scope: SeriesScope | None = None,
) -> _AcquiredGroup:
    dependencies: dict[str, tuple[str, ...]] = {}
    payload_ids_list: list[str] = []
    for payload in raw_fetched.value:
        if payload.acquisition_id in dependencies:
            raise FatalContractError("Duplicate payload acquisition identity")
        dependencies[payload.acquisition_id] = payload.prerequisite_acquisition_ids
        payload_ids_list.append(payload.acquisition_id)
    payload_ids = set(dependencies)
    if isinstance(raw_fetched, SourceAcquisition):
        for event in raw_fetched.failed_requests:
            identity = event.call_id or event.event_id
            if identity in payload_ids:
                raise FatalContractError("Failed request shares a successful payload acquisition identity")
            previous = dependencies.setdefault(identity, event.prerequisite_acquisition_ids)
            if previous != event.prerequisite_acquisition_ids:
                raise FatalContractError("Prerequisite declarations conflict for one acquisition")
        for origin in raw_fetched.calls:
            if origin.acquisition_id is not None:
                if origin.acquisition_id in dependencies:
                    raise FatalContractError("Duplicate auxiliary acquisition identity")
                dependencies[origin.acquisition_id] = origin.prerequisite_acquisition_ids
    validate_acquisition_dependencies(dependencies)

    slot_by_acquisition_id: dict[str, int] = {}
    remaining_consumers: list[int] = []
    slot_is_shared: list[bool] = []
    payload_slots: list[Payload | None] = []
    pending_plans: list[dict[tuple[str, ProductId], _PairRetrieval]] = []
    slot_indices_by_pair_mut: dict[tuple[str, ProductId], list[int]] = {}
    group_by_pair = {(item.station, item.product): item for item in group}
    group_size = len(group)
    for slot_index, received in enumerate(raw_fetched.value):
        slot_by_acquisition_id[received.acquisition_id] = slot_index
        if group_size == 1:
            slot_plans = [group[0]]
        else:
            slot_plans = [
                group_by_pair[pair] for pair in dict.fromkeys(received.station_products) if pair in group_by_pair
            ]
        for item in slot_plans:
            slot_indices_by_pair_mut.setdefault((item.station, item.product), []).append(slot_index)
        consumers = len(slot_plans)
        is_shared = consumers > 1 or len(received.station_products) > 1
        remaining_consumers.append(consumers)
        slot_is_shared.append(is_shared)
        pending_plans.append({(item.station, item.product): item for item in slot_plans})
        payload_slots.append(received if consumers > 0 else None)

    slot_indices_by_pair = {pair: tuple(indices) for pair, indices in slot_indices_by_pair_mut.items()}
    pairs_with_payloads = frozenset(slot_indices_by_pair)
    interpretation_slots: list[dict[tuple[tuple[str, ProductId], ...], list[InterpretedPayload]]] = [
        {} for _ in payload_slots
    ]
    if isinstance(raw_fetched, SourceAcquisition):
        if not isinstance(raw_fetched.interpretations, tuple) or any(
            not isinstance(item, InterpretedPayload) or not isinstance(item.parsed, ParsedSeries)
            for item in raw_fetched.interpretations
        ):
            raise FatalContractError("SourceAcquisition interpretations must be a tuple of InterpretedPayload values")
        for entry in raw_fetched.interpretations:
            slot_index = slot_by_acquisition_id.get(entry.context.acquisition_id)
            if slot_index is None:
                raise FatalContractError("Payload interpretation references an unknown acquisition")
            existing_bucket = interpretation_slots[slot_index].setdefault(entry.context.station_products, [])
            if any(existing.context == entry.context for existing in existing_bucket):
                raise FatalContractError("Duplicate payload interpretation for one acquisition context")
            existing_bucket.append(entry)
        for slot_index, consumers in enumerate(remaining_consumers):
            if consumers == 0:
                interpretation_slots[slot_index].clear()
            elif not retain_bytes:
                slot_payload = payload_slots[slot_index]
                if slot_payload is not None and _all_plans_interpreted(
                    slot_payload,
                    pending_plans[slot_index],
                    interpretation_slots[slot_index],
                    shared=slot_is_shared[slot_index],
                    multi_pair_group=group_size > 1,
                ):
                    payload_slots[slot_index] = replace(slot_payload, content=b"")
        fetched_index = _index_source_acquisition(raw_fetched)
        cleared_acquisition: WithIssues[tuple[Payload, ...]] = replace(raw_fetched, value=(), interpretations=())
    else:
        fetched_index = _AcquisitionIndex()
        cleared_acquisition = replace(raw_fetched, value=())

    resolved_group_scope = (
        group_scope
        if group_scope is not None
        else group[0].scope
        if len(group) == 1
        else group[0].scope.model_copy(
            update={
                "station_ids": tuple(dict.fromkeys(item.station for item in group)),
                "product_ids": tuple(dict.fromkeys(str(item.product) for item in group)),
                "series_ids": tuple(dict.fromkeys(key for item in group for key in item.scope.series_ids)),
            }
        )
    )
    return _AcquiredGroup(
        acquisition=cleared_acquisition,
        payload_slots=payload_slots,
        interpretation_slots=interpretation_slots,
        pending_plans=pending_plans,
        remaining_consumers=remaining_consumers,
        slot_is_shared=slot_is_shared,
        slot_indices_by_pair=slot_indices_by_pair,
        pairs_with_payloads=pairs_with_payloads,
        payload_acquisition_ids=tuple(payload_ids_list),
        remaining_plans=group_size,
        group_scope=resolved_group_scope,
        fetched_index=fetched_index,
    )


def _acquisition_issue_scope(
    issue: Issue,
    fetched: WithIssues[tuple[Payload, ...]],
    group: tuple[_PairRetrieval, ...],
    group_scope: SeriesScope,
) -> SeriesScope:
    """Resolve the acquisition scope attributable to one source-acquisition issue."""
    if len(group) == 1:
        return group[0].scope
    pair_scopes = {(item.station, str(item.product)): item.scope for item in group}
    details = issue.details or {}
    station_id = details.get("station_id")
    product_id = details.get("product_id")
    if isinstance(station_id, str) and isinstance(product_id, str) and (station_id, product_id) in pair_scopes:
        return pair_scopes[(station_id, product_id)]
    if isinstance(fetched, SourceAcquisition):
        outcome_id = details.get("outcome_id")
        if isinstance(outcome_id, str):
            for outcome in fetched.outcomes:
                if outcome.outcome_id == outcome_id:
                    pair = (outcome.station_id, outcome.product_id)
                    if pair in pair_scopes:
                        return pair_scopes[pair]
                    break
        series_id = details.get("series_id")
        if isinstance(series_id, str):
            for item in group:
                for known in item.series:
                    if known.series_id == series_id:
                        return item.scope
            for known in fetched.series:
                if known.series_id == series_id:
                    pair = (known.station_id, known.product_id)
                    if pair in pair_scopes:
                        return pair_scopes[pair]
    return group_scope
