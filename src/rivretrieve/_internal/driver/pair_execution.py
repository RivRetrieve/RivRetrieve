"""Group acquisition execution, pair event handling, payload parsing, admission, and reconciliation."""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from types import MappingProxyType
from typing import cast

import polars as pl

from rivretrieve._internal.authentication import CredentialExchangeError
from rivretrieve._internal.conversion import WindowFactPreparation, validate_native_rows
from rivretrieve._internal.coverage import CoverageInterval, RequestedInterval, interval_envelope
from rivretrieve._internal.driver import acquisition
from rivretrieve._internal.driver.acquisition import (
    _AcquiredGroup,
    _acquisition_issue_scope,
    _all_plans_interpreted,
    _effective_pair_payload,
    _finalize_fetched_windowed_inventory,
    _index_source_acquisition,
    _PairRetrieval,
    _snapshot_has_overlapping_failure,
)
from rivretrieve._internal.driver.contributions import _BypassContribution, _exclude_failed_rows_with_annotations
from rivretrieve._internal.driver.ledger import _EvidenceLedger
from rivretrieve._internal.driver.protocols import PlannedAcquisitionProvider, SharedParseProvider
from rivretrieve._internal.driver.provenance import (
    _attempt_call,
    _origin_call,
    _origin_value,
    _PayloadProvenance,
    _secret_call,
    _source_failure_issue,
    _SourceResponseTransport,
)
from rivretrieve._internal.driver.reuse import (
    _bind_acquisition_evidence,
    _observation_failure,
    _reconcile_acquired_inventories,
    _remap_issue_evidence,
)
from rivretrieve._internal.driver.store_cache import _retain_held_successes
from rivretrieve._internal.driver.windows import (
    _clip_native_with_annotations,
    _narrow_series_tables,
    _requested_interval,
    _validate_parsed_series,
)
from rivretrieve._internal.engine import (
    FetchWindow,
    InterpretationContext,
    InterpretedPayload,
    ObservationRequest,
    Payload,
    ProviderConfig,
    Rows,
    RowsSchema,
    SourceAcquisition,
    UnknownOriginFact,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.observations import ObservationProvenance, ReceiptAuthorship, ReceiptEntry, ReceiptMode
from rivretrieve._internal.primitives import CacheMode, ProductId
from rivretrieve._internal.quota import CumulativeWaitBudget, QuotaCoordinator
from rivretrieve._internal.request_planning import ConsumerNeed, execute_planned_acquisition
from rivretrieve._internal.request_policy import EffectiveServicePolicy
from rivretrieve._internal.source_acquisition import SourceResponseMeaning
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    filter_native_with_annotations_by_expr,
    validate_bundle_for_result,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    admission,
    stable_id,
)
from rivretrieve._internal.store import StoreReader, StoreRoot
from rivretrieve._internal.store.accumulation import SuccessfulReplacement
from rivretrieve._internal.store.provenance import encode_source_call
from rivretrieve._internal.store.validation import AccumulatedStoreManifest
from rivretrieve._internal.time_axis import TimeAxis, axis_time_expression
from rivretrieve._internal.transport import Transport, TransportFailure, TransportFailureReason

_REAL_EXECUTE_PLANNED_ACQUISITION = execute_planned_acquisition
_FAILURE_OUTCOME_STATUSES = (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED)


def _issue_matches_outcomes(issue: Issue, outcomes: tuple[RetrievalOutcome, ...]) -> bool:
    if not outcomes:
        return False
    details = issue.details or {}
    explicit = details.get("outcome_id")
    if explicit is not None:
        return any(item.outcome_id == explicit for item in outcomes)
    return any(
        item.reason == issue.message
        and all(
            details.get(key) is None or details[key] == getattr(item, key)
            for key in ("station_id", "product_id", "series_id")
        )
        for item in outcomes
    )


def _clip_acquisition_failure_outcomes(
    fetched: SourceAcquisition,
    group: tuple[_PairRetrieval, ...],
) -> tuple[SourceAcquisition, dict[str, str]]:
    pair_intervals = {(item.station, str(item.product)): item.interval for item in group}
    clipped_outcome_ids: dict[str, str] = {}
    clipped_outcomes: list[RetrievalOutcome] = []
    for outcome in fetched.outcomes:
        if outcome.status in _FAILURE_OUTCOME_STATUSES and outcome.window.axis is TimeAxis.NATIVE:
            pair_interval = pair_intervals.get((outcome.station_id, outcome.product_id))
            if pair_interval is not None:
                overlap_start = max(pair_interval.start, outcome.window.start)
                overlap_end = min(pair_interval.end, outcome.window.end)
                if overlap_start <= overlap_end and (
                    overlap_start != outcome.window.start or overlap_end != outcome.window.end
                ):
                    clipped_window = SeriesWindow(start=overlap_start, end=overlap_end, axis=outcome.window.axis)
                    clipped_id = stable_id(outcome.outcome_id, clipped_window.model_dump_json(), *outcome.facts_ids)
                    clipped_outcome_ids[outcome.outcome_id] = clipped_id
                    clipped_outcomes.append(
                        outcome.model_copy(update={"window": clipped_window, "outcome_id": clipped_id})
                    )
                    continue
        clipped_outcomes.append(outcome)
    if not clipped_outcome_ids:
        return fetched, {}

    original_inventory_ids = tuple(snapshot.snapshot_id for snapshot in fetched.inventories)
    updated_inventories = list(fetched.inventories)
    remapped_inventory_ids: dict[str, str] = {}
    current_inventory_map: dict[str, str] = {}
    for idx, snapshot in enumerate(updated_inventories):
        remapped_evidence = tuple(
            "retrieval-outcome:"
            + clipped_outcome_ids.get(
                reference.removeprefix("retrieval-outcome:"), reference.removeprefix("retrieval-outcome:")
            )
            if reference.startswith("retrieval-outcome:")
            else reference
            for reference in snapshot.evidence
        )
        if remapped_evidence != snapshot.evidence:
            new_id = stable_id(original_inventory_ids[idx], *remapped_evidence)
            current_inventory_map[snapshot.snapshot_id] = new_id
            remapped_inventory_ids[original_inventory_ids[idx]] = new_id
            updated_inventories[idx] = snapshot.model_copy(
                update={"snapshot_id": new_id, "evidence": remapped_evidence}
            )

    for _ in range(len(updated_inventories)):
        if not current_inventory_map:
            break
        changed = False
        for idx, snapshot in enumerate(updated_inventories):
            remapped_evidence = tuple(
                "source-inventory:"
                + current_inventory_map.get(
                    reference.removeprefix("source-inventory:"), reference.removeprefix("source-inventory:")
                )
                if reference.startswith("source-inventory:")
                else reference
                for reference in snapshot.evidence
            )
            if remapped_evidence != snapshot.evidence:
                new_id = stable_id(original_inventory_ids[idx], *remapped_evidence)
                current_inventory_map[snapshot.snapshot_id] = new_id
                remapped_inventory_ids[original_inventory_ids[idx]] = new_id
                updated_inventories[idx] = snapshot.model_copy(
                    update={"snapshot_id": new_id, "evidence": remapped_evidence}
                )
                changed = True
        if not changed:
            break

    remapped_issues = tuple(
        _remap_issue_evidence(issue, clipped_outcome_ids, remapped_inventory_ids) for issue in fetched.issues
    )
    return (
        replace(
            fetched,
            outcomes=tuple(clipped_outcomes),
            inventories=tuple(updated_inventories),
            issues=remapped_issues,
        ),
        remapped_inventory_ids,
    )


def _execute_group_acquisition(
    group: tuple[_PairRetrieval, ...],
    *,
    pair_scope: SeriesScope,
    scope: SeriesScope,
    provider: PlannedAcquisitionProvider,
    config: ProviderConfig,
    resolved_transport: Transport,
    receipts: ReceiptMode,
    service_policies: Mapping[str, EffectiveServicePolicy] | None,
    service_transports: Mapping[str, Transport] | None,
    default_service_id: str | None,
    coordinator: QuotaCoordinator | None,
    wait_budget: CumulativeWaitBudget | None,
    account_keys: Mapping[str, str] | None,
    cancel_event: threading.Event | None,
) -> _AcquiredGroup | TransportFailure | CredentialExchangeError:
    group_series_ids = {key for item in group for key in item.scope.series_ids}
    group_scope = pair_scope.model_copy(
        update={
            "station_ids": tuple(dict.fromkeys(item.station for item in group)),
            "product_ids": tuple(dict.fromkeys(str(item.product) for item in group)),
            "series_ids": tuple(key for key in scope.series_ids if key in group_series_ids),
        }
    )
    try:
        needs = tuple(
            ConsumerNeed(
                station=item.station,
                product=item.product,
                scope=item.scope,
                known_series=item.series,
                interval=item.interval,
                window=item.window,
                fetch_window=cast("FetchWindow", item.fetch_window),
                rendered=item.rendered,
            )
            for item in group
        )
        wrapped_service_transports = (
            {sid: _SourceResponseTransport(tr) for sid, tr in service_transports.items()}
            if service_transports is not None
            else None
        )
        source_transport = _SourceResponseTransport(resolved_transport)
        if execute_planned_acquisition is _REAL_EXECUTE_PLANNED_ACQUISITION:
            acquisition_result = execute_planned_acquisition(
                provider.request_planner,
                needs,
                config,
                source_transport,
                retain_bytes=True,
                service_policies=service_policies,
                service_transports=wrapped_service_transports,
                default_service_id=default_service_id,
                coordinator=coordinator,
                wait_budget=wait_budget,
                account_keys=account_keys,
                cancel_event=cancel_event,
            )
        else:
            extra_kwargs: dict[str, object] = {}
            if service_policies is not None:
                extra_kwargs["service_policies"] = service_policies
            if wrapped_service_transports is not None:
                extra_kwargs["service_transports"] = wrapped_service_transports
            if default_service_id is not None:
                extra_kwargs["default_service_id"] = default_service_id
            if coordinator is not None:
                extra_kwargs["coordinator"] = coordinator
            if wait_budget is not None:
                extra_kwargs["wait_budget"] = wait_budget
            if account_keys is not None:
                extra_kwargs["account_keys"] = account_keys
            if cancel_event is not None:
                extra_kwargs["cancel_event"] = cancel_event
            acquisition_result = execute_planned_acquisition(
                provider.request_planner,
                needs,
                config,
                source_transport,
                **extra_kwargs,
            )
        acquired_group = acquisition._acquire_group(
            acquisition_result,
            group,
            retain_bytes=receipts is ReceiptMode.INCLUDE,
            group_scope=group_scope,
        )
        del acquisition_result
        return acquired_group
    except (TransportFailure, CredentialExchangeError) as failure:
        return failure


def _record_group_transport_failure(
    plan: _PairRetrieval,
    failure: TransportFailure | CredentialExchangeError,
    *,
    request: ObservationRequest,
    provenance: ObservationProvenance,
    credential_names: tuple[str, ...],
    cache: CacheMode,
    manifest: AccumulatedStoreManifest | None,
    store: StoreRoot | None,
    reader: StoreReader,
    request_prep: WindowFactPreparation,
    receipts: ReceiptMode,
    ledger: _EvidenceLedger,
    served: list[CoverageInterval],
    result_parts: list[tuple[Rows, AnnotationBundle]],
    receipt_entries: list[ReceiptEntry],
) -> None:
    station, product = plan.station, plan.product
    pair_scope, pair_series = plan.scope, plan.series
    interval, window = plan.interval, plan.window
    issue = _source_failure_issue(request.provider_id, station, product, failure, credential_names)
    issue = issue.model_copy(
        update={"details": {**(issue.details or {}), "inventory_scope": pair_scope.model_dump(mode="json")}}
    )
    ledger.all_issues.append(issue)
    _retain_held_successes(
        cache=cache,
        manifest=manifest,
        store=store,
        reader=reader,
        provider_id=request.provider_id,
        requested_window=request.window,
        request_prep=request_prep,
        receipts=receipts,
        ledger=ledger,
        served=served,
        result_parts=result_parts,
        receipt_entries=receipt_entries,
        held_scope=pair_scope,
        held_interval=interval,
        held_station=station,
        held_product=product,
    )
    known_members = {
        key
        for snapshot in (*request.inventories, *(manifest.inventories if manifest is not None else ()))
        for key in snapshot.members
    }
    targets = tuple(item for item in pair_series if pair_scope.matches(item) and item.series_id in known_members)
    ledger.record_definitions(targets, fresh=True)
    for target in targets or (None,):
        outcome = RetrievalOutcome(
            outcome_id=stable_id(
                "failure",
                str(request.provider_id),
                station,
                str(product),
                window.model_dump_json(),
                str(len(ledger.fresh_outcomes)),
                provenance.requested_at.isoformat() if provenance.requested_at else None,
            ),
            series_id=target.series_id if target else None,
            station_id=station,
            product_id=str(product),
            window=window,
            status=OutcomeStatus.FAILED,
            reason=issue.message,
        )
        ledger.record_outcome(outcome, fresh=True)


def _record_group_acquisition(
    group_state: _AcquiredGroup,
    group: tuple[_PairRetrieval, ...],
    *,
    ledger: _EvidenceLedger,
    non_payload_calls: list[dict[str, object]],
) -> None:
    if group_state.group_recorded:
        return
    group_state.group_recorded = True
    fetched = group_state.acquisition
    if isinstance(fetched, SourceAcquisition) and fetched.calls:
        group_station_products = tuple((item.station, str(item.product)) for item in group)
        call_pairs_by_id = dict(fetched.call_station_products)
        # These origins support this acquired inventory. Give the existing
        # evidence records content identities so compaction can retain their
        # dependencies without storing unlimited anonymous call history.
        auxiliary_calls = tuple(
            {
                **(record := _origin_call(origin)),
                "prerequisite_acquisition_ids": origin.prerequisite_acquisition_ids,
                "call_id": origin.acquisition_id
                or stable_id(
                    "source-call-origin",
                    tuple(snapshot.snapshot_id for snapshot in fetched.inventories)
                    or tuple(outcome.outcome_id for outcome in fetched.outcomes)
                    or group_state.payload_acquisition_ids,
                    json.dumps(encode_source_call(record), sort_keys=True),
                ),
                "station_products": (
                    tuple((st, str(pr)) for st, pr in call_pairs_by_id.get(origin.acquisition_id or "", ()))
                    or group_station_products
                ),
            }
            for origin in fetched.calls
        )
        references = tuple(
            str(call["call_id"])
            for call, origin in zip(auxiliary_calls, fetched.calls, strict=True)
            if origin.acquisition_id is None
        )
        bound_outcomes, bound_inventories, bound_issues = _bind_acquisition_evidence(
            fetched.outcomes, fetched.inventories, fetched.issues, references
        )
        fetched = replace(fetched, outcomes=bound_outcomes, inventories=bound_inventories, issues=bound_issues)
        group_state.acquisition = fetched
        group_state.fetched_index = _index_source_acquisition(fetched)
        non_payload_calls.extend(auxiliary_calls)
    if isinstance(fetched, SourceAcquisition) and fetched.outcomes:
        clipped_fetched, clipped_inventory_ids = _clip_acquisition_failure_outcomes(fetched, group)
        if clipped_fetched is not fetched:
            fetched = clipped_fetched
            group_state.acquisition = fetched
            group_state.fetched_index = _index_source_acquisition(fetched)
            group_state.remapped_fetched_inventory_ids.update(clipped_inventory_ids)
    fetched_failure_outcomes = (
        tuple(item for item in fetched.outcomes if item.status in _FAILURE_OUTCOME_STATUSES)
        if isinstance(fetched, SourceAcquisition)
        else ()
    )
    fetched_issue_start = len(ledger.all_issues)
    ledger.all_issues.extend(
        issue.model_copy(
            update={
                "details": {
                    **(issue.details or {}),
                    "inventory_scope": _acquisition_issue_scope(
                        issue, fetched, group, group_state.group_scope
                    ).model_dump(mode="json"),
                }
            }
        )
        if (issue.details or {}).get("inventory_scope") is None
        and (
            issue.code in {"source.inventory_unresolved", "source.request_failed"}
            or _issue_matches_outcomes(issue, fetched_failure_outcomes)
        )
        else issue
        for issue in fetched.issues
    )
    group_state.fetched_issue_indices.extend(range(fetched_issue_start, len(ledger.all_issues)))
    if isinstance(fetched, SourceAcquisition):
        ledger.record_definitions(fetched.series, fresh=True)
        for sid, items in group_state.fetched_index.failure_outcomes_by_series_id.items():
            group_state.group_failure_outcomes_by_series_id.setdefault(sid, []).extend(items)
        for item in fetched.outcomes:
            if item.series_id is None and item.status in (
                OutcomeStatus.FAILED,
                OutcomeStatus.UNSUPPORTED,
                OutcomeStatus.UNRESOLVED,
            ):
                group_state.group_unidentified_failure_outcomes.append(item)
        deferred_ids = {
            snapshot.snapshot_id
            for snapshot in fetched.inventories
            if snapshot.window is not None and snapshot.completeness is InventoryCompleteness.COMPLETE
        }
        if deferred_ids:
            changed = True
            while changed:
                changed = False
                for snapshot in fetched.inventories:
                    if snapshot.snapshot_id in deferred_ids:
                        continue
                    if any(
                        reference.removeprefix("source-inventory:") in deferred_ids
                        for reference in snapshot.evidence
                        if reference.startswith("source-inventory:")
                    ):
                        deferred_ids.add(snapshot.snapshot_id)
                        changed = True
        immediate_fetched_inventories: list[InventorySnapshot] = []
        for snapshot in fetched.inventories:
            is_pair_scoped = len(snapshot.scope.station_ids) == 1 and len(snapshot.scope.product_ids) == 1
            pair_key = (snapshot.scope.station_ids[0], snapshot.scope.product_ids[0]) if is_pair_scoped else None
            if snapshot.snapshot_id in deferred_ids:
                if (
                    pair_key is not None
                    and snapshot.window is not None
                    and snapshot.completeness is InventoryCompleteness.COMPLETE
                    and not any(
                        reference.removeprefix("source-inventory:") in deferred_ids
                        for reference in snapshot.evidence
                        if reference.startswith("source-inventory:")
                    )
                ):
                    group_state.deferred_pair_inventories.setdefault(pair_key, []).append(snapshot)
                else:
                    group_state.deferred_global_inventories.append(snapshot)
            else:
                immediate_fetched_inventories.append(snapshot)
                if pair_key is not None:
                    group_state.immediate_pair_inventories.setdefault(pair_key, []).append(snapshot)
                else:
                    group_state.immediate_global_inventories.append(snapshot)
        ledger.record_inventories(immediate_fetched_inventories, fresh=True)
        group_state.recorded_inventory_ids.update(item.snapshot_id for item in immediate_fetched_inventories)
        ledger.record_outcomes(group_state.fetched_index.non_empty_outcomes, fresh=True)


def _process_pair_acquisition_events(
    plan: _PairRetrieval,
    group_state: _AcquiredGroup,
    group: tuple[_PairRetrieval, ...],
    *,
    request: ObservationRequest,
    provenance: ObservationProvenance,
    credential_names: tuple[str, ...],
    cache: CacheMode,
    manifest: AccumulatedStoreManifest | None,
    store: StoreRoot | None,
    reader: StoreReader,
    request_prep: WindowFactPreparation,
    receipts: ReceiptMode,
    ledger: _EvidenceLedger,
    served: list[CoverageInterval],
    result_parts: list[tuple[Rows, AnnotationBundle]],
    receipt_entries: list[ReceiptEntry],
    failed_calls: list[dict[str, object]],
    pending: list[SuccessfulReplacement],
    bypass_pending: list[_BypassContribution],
) -> None:
    station, product = plan.station, plan.product
    pair_scope, interval, window = plan.scope, plan.interval, plan.window
    fetched = group_state.acquisition
    f_idx = group_state.fetched_index
    if isinstance(fetched, SourceAcquisition):
        # Transaction-level failures are known before any individual page is
        # assembled. Restore held concrete successes first, so later partial
        # page rows cannot overlap them. Inventory-only unknown failures do
        # not override independently successful concrete requests.
        for failed_outcome in f_idx.failed_outcomes_by_pair.get((station, str(product)), ()):
            requested_failure_axis = interval_envelope(interval, failed_outcome.window.axis)
            failed_start = max(requested_failure_axis.start, failed_outcome.window.start)
            failed_end = min(requested_failure_axis.end, failed_outcome.window.end)
            if failed_start <= failed_end:
                _retain_held_successes(
                    cache=cache,
                    manifest=manifest,
                    store=store,
                    reader=reader,
                    provider_id=request.provider_id,
                    requested_window=request.window,
                    request_prep=request_prep,
                    receipts=receipts,
                    ledger=ledger,
                    served=served,
                    result_parts=result_parts,
                    receipt_entries=receipt_entries,
                    held_scope=pair_scope,
                    held_interval=RequestedInterval(failed_start, failed_end, axis=failed_outcome.window.axis),
                    held_station=station,
                    held_product=product,
                    target_ids=(failed_outcome.series_id,) if failed_outcome.series_id is not None else (),
                    failed_facts=failed_outcome.facts_ids if failed_outcome.series_id is not None else (),
                )
        # A fully exhausted source transaction can establish an empty answer
        # for a known concrete member even when no page contains its rows.
        for original in f_idx.empty_outcomes_by_pair.get((station, str(product)), ()):
            definition = f_idx.series_by_id[cast("str", original.series_id)]
            established = {fact.facts_id: fact for fact in definition.facts}
            matching_facts = tuple(
                key
                for key in original.facts_ids
                if pair_scope.matches_facts(established[key]) and admission(established[key]).status == "supported"
            )
            if not pair_scope.matches(definition) or not matching_facts:
                continue
            physical = _requested_interval(
                request.window,
                None,
                facts=tuple(established[key] for key in matching_facts),
            )
            start, end = (
                (original.window.start, original.window.end)
                if original.window.axis is TimeAxis.UTC
                else (max(physical.start, original.window.start), min(physical.end, original.window.end))
            )
            if start > end:
                continue
            empty_outcome = original.model_copy(
                update={
                    "window": SeriesWindow(start=start, end=end, axis=original.window.axis),
                    "facts_ids": matching_facts,
                    "outcome_id": stable_id(original.outcome_id, start.isoformat(), end.isoformat(), *matching_facts),
                }
            )
            ledger.record_outcome(empty_outcome, fresh=True)
            empty_coverage = CoverageInterval(
                definition.series_id,
                RequestedInterval(start, end, axis=original.window.axis),
                empty_outcome.retrieved_at,
                empty_outcome.outcome_id,
                matching_facts,
            )
            if cache == "bypass":
                bypass_pending.append(
                    _BypassContribution(
                        coverage=empty_coverage,
                        has_rows=False,
                        replaced_facts_ids=matching_facts,
                    )
                )
            else:
                pending.append(
                    SuccessfulReplacement(
                        empty_coverage,
                        pl.DataFrame(schema=RowsSchema.polars_schema),
                        replaced_facts_ids=matching_facts,
                    )
                )
        pair_failed_requests = (
            fetched.failed_requests
            if len(group) == 1
            else f_idx.failed_requests_by_pair.get((station, str(product)), ())
        )
        for event in pair_failed_requests:
            target = event.series
            call_identity = event.call_id or event.event_id
            response = event.failure.response if isinstance(event.failure, TransportFailure) else None
            attempt_traces = event.failure.attempt_traces if isinstance(event.failure, TransportFailure) else ()
            call_ids = tuple(attempt.attempt_id for attempt in attempt_traces) if attempt_traces else (call_identity,)
            if call_identity not in group_state.recorded_failed_call_ids:
                group_state.recorded_failed_call_ids.add(call_identity)
                matching_failed = tuple(
                    item for item in fetched.failed_requests if (item.call_id or item.event_id) == call_identity
                )
                call_station_products = tuple(
                    dict.fromkeys((item.series.station_id, item.series.product_id) for item in matching_failed)
                )
                call_series_ids = tuple(
                    dict.fromkeys(
                        item.series.series_id for item in matching_failed if item.series.series_id is not None
                    )
                )
                call = {
                    "call_id": call_identity,
                    "prerequisite_acquisition_ids": event.prerequisite_acquisition_ids,
                    **(
                        {
                            "station_id": target.station_id,
                            "product_id": target.product_id,
                            "series_id": target.series_id,
                        }
                        if len(matching_failed) == 1
                        else {}
                    ),
                    "station_products": call_station_products,
                    "series_ids": call_series_ids,
                    "url": event.request.url,
                    "request_parameters": dict(event.request.params or {}),
                    "status_code": event.failure.status_code,
                    "retrieved_at": _origin_value(UnknownOriginFact()),
                    "content_type": _origin_value(UnknownOriginFact()),
                    "window": event.window.model_dump(mode="json"),
                    "failure_reason": event.failure.reason.value,
                    "attempts": event.failure.attempts,
                    "response_meaning": event.meaning.value,
                }
                if response is not None:
                    call.update(
                        url=response.url,
                        request_parameters=dict(response.request_parameters),
                        retrieved_at=response.retrieved_at,
                        content_type=response.content_type or _origin_value(UnknownOriginFact()),
                    )
                    failed_calls.extend(
                        {**_secret_call(item), "acquisition_id": call_identity} for item in response.prerequisite_calls
                    )
                if attempt_traces:
                    failed_calls.extend(
                        {
                            **call,
                            **_attempt_call(attempt),
                            "acquisition_id": call_identity,
                            "acquisition_failure_reason": event.failure.reason.value,
                            "attempt": index,
                            "response_meaning": (
                                event.meaning.value
                                if index == len(attempt_traces)
                                else SourceResponseMeaning.UNSPECIFIED.value
                            ),
                        }
                        for index, attempt in enumerate(attempt_traces, 1)
                    )
                else:
                    failed_calls.append(call)
            requested_failure_axis = interval_envelope(interval, event.window.axis)
            overlap_start = max(requested_failure_axis.start, event.window.start)
            overlap_end = min(requested_failure_axis.end, event.window.end)
            outside = overlap_start > overlap_end
            if (
                outside
                and event.meaning is SourceResponseMeaning.NO_OBSERVATIONS
                and isinstance(event.failure, TransportFailure)
                and event.failure.reason is TransportFailureReason.HTTP_STATUS
                and event.failure.status_code == 404
            ):
                continue
            if isinstance(target, SourceSeries):
                ledger.record_definitions((target,), fresh=True)
            failed_window = (
                event.window if outside else SeriesWindow(start=overlap_start, end=overlap_end, axis=event.window.axis)
            )
            if not outside:
                _retain_held_successes(
                    cache=cache,
                    manifest=manifest,
                    store=store,
                    reader=reader,
                    provider_id=request.provider_id,
                    requested_window=request.window,
                    request_prep=request_prep,
                    receipts=receipts,
                    ledger=ledger,
                    served=served,
                    result_parts=result_parts,
                    receipt_entries=receipt_entries,
                    held_scope=pair_scope,
                    held_interval=RequestedInterval(overlap_start, overlap_end, axis=event.window.axis),
                    held_station=station,
                    held_product=product,
                    target_ids=(target.series_id,) if target.series_id is not None else (),
                )
            issue = _source_failure_issue(
                request.provider_id,
                target.station_id,
                ProductId(target.product_id),
                event.failure,
                credential_names,
            )
            issue = issue.model_copy(
                update={
                    "details": {
                        **(issue.details or {}),
                        "series_id": target.series_id,
                        "variant": target.variant,
                        "window": event.window.model_dump(mode="json"),
                        "outcome_id": event.event_id,
                        "inventory_scope": pair_scope.model_dump(mode="json"),
                    },
                    "message": issue.message
                    + (f" Source variant: {target.variant}." if target.variant is not None else "")
                    + f" Source interval: {event.window.start.isoformat()}..{event.window.end.isoformat()}.",
                }
            )
            ledger.all_issues.append(issue)
            outcome = RetrievalOutcome(
                outcome_id=event.event_id,
                series_id=target.series_id,
                station_id=target.station_id,
                product_id=target.product_id,
                window=failed_window,
                status=OutcomeStatus.FAILED,
                reason=issue.message,
                calls=call_ids,
            )
            ledger.record_outcome(outcome, fresh=True)
            if outcome.series_id is not None:
                group_state.group_failure_outcomes_by_series_id.setdefault(outcome.series_id, []).append(outcome)
            else:
                group_state.group_unidentified_failure_outcomes.append(outcome)
    has_pair_payload = (station, product) in group_state.pairs_with_payloads
    has_pair_evidence = isinstance(fetched, SourceAcquisition) and ((station, str(product)) in f_idx.evidence_pairs)
    if not has_pair_payload and not has_pair_evidence:
        reason = "Source acquisition returned no response; successful coverage is not established"
        outcome = RetrievalOutcome(
            outcome_id=stable_id(
                "no-response", station, str(product), window.model_dump_json(), str(provenance.requested_at)
            ),
            series_id=None,
            station_id=station,
            product_id=str(product),
            window=window,
            status=OutcomeStatus.UNRESOLVED,
            reason=reason,
        )
        ledger.record_outcome(outcome, fresh=True)
        group_state.group_unidentified_failure_outcomes.append(outcome)
        ledger.all_issues.append(
            Issue(
                severity="warning",
                code="source.inventory_unresolved",
                message=reason,
                details={
                    "station_id": station,
                    "product_id": str(product),
                    "outcome_id": outcome.outcome_id,
                    "inventory_scope": pair_scope.model_dump(mode="json"),
                },
                provider_id=request.provider_id,
            )
        )


def _parse_pair_payloads(
    plan: _PairRetrieval,
    group_index: int,
    group_state: _AcquiredGroup,
    group: tuple[_PairRetrieval, ...],
    *,
    provider: PlannedAcquisitionProvider,
    config: ProviderConfig,
    receipts: ReceiptMode,
    payload_indices: dict[tuple[int, int], int],
    payload_provenance: list[_PayloadProvenance],
    source_series_by_payload: list[tuple[str, ...]],
    receipt_entries: list[ReceiptEntry],
) -> tuple[list[ParsedSeries], list[tuple[int, ParsedSeries]]]:
    station, product = plan.station, plan.product
    transaction_parsed: list[ParsedSeries] = []
    parsed_payloads: list[tuple[int, ParsedSeries]] = []
    for received_index in group_state.slot_indices_by_pair.get((station, product), ()):
        received = group_state.payload_slots[received_index]
        if received is None:
            continue
        slot_shared = group_state.slot_is_shared[received_index]
        multi_pair_group = len(group) > 1
        payload = _effective_pair_payload(received, plan, shared=slot_shared, multi_pair_group=multi_pair_group)
        # Pair-local parsing must not multiply the acquired bytes or call evidence.
        # Identity is the acquisition and payload position, never URL/content equality.
        payload_key = (group_index, received_index)
        if payload_key not in payload_indices:
            payload_indices[payload_key] = len(payload_provenance)
            payload_provenance.append(_PayloadProvenance.from_payload(received))
            source_series_by_payload.append(())
            if receipts is ReceiptMode.INCLUDE:
                receipt_entries.append(
                    ReceiptEntry(received.content, received.origin, ReceiptAuthorship.PUBLISHER_PAYLOAD)
                )
        payload_index = payload_indices[payload_key]
        acq_id = payload.acquisition_id
        acq_axis = payload.acquisition_axis
        fw_start = datetime.fromisoformat(payload.fetch_window.start.isoformat())
        fw_end = datetime.fromisoformat(payload.fetch_window.end.isoformat())
        effective_context = InterpretationContext.from_payload(payload)
        reused_parsed: ParsedSeries | None = None
        slot_interpretations = group_state.interpretation_slots[received_index]
        interp_bucket = slot_interpretations.get(effective_context.station_products)
        if interp_bucket:
            for interp_index, entry in enumerate(interp_bucket):
                if entry.context == effective_context:
                    reused_parsed = interp_bucket.pop(interp_index).parsed
                    if not interp_bucket:
                        slot_interpretations.pop(effective_context.station_products, None)
                    break
        slot_pending = group_state.pending_plans[received_index]
        slot_pending.pop((station, product), None)
        if reused_parsed is not None:
            parsed = reused_parsed
        elif isinstance(provider, SharedParseProvider):
            used_sibling_indices: dict[tuple[tuple[str, ProductId], ...], set[int]] = {}
            unparsed_pairs: dict[tuple[str, ProductId], Payload] = {(station, product): payload}
            for sibling_key, sibling_plan in slot_pending.items():
                sibling_payload = _effective_pair_payload(
                    received, sibling_plan, shared=slot_shared, multi_pair_group=multi_pair_group
                )
                sibling_context = InterpretationContext.from_payload(sibling_payload)
                sibling_bucket = slot_interpretations.get(sibling_context.station_products, ())
                used = used_sibling_indices.setdefault(sibling_context.station_products, set())
                matched_idx = next(
                    (
                        idx
                        for idx, existing in enumerate(sibling_bucket)
                        if idx not in used and existing.context == sibling_context
                    ),
                    None,
                )
                if matched_idx is not None:
                    used.add(matched_idx)
                else:
                    unparsed_pairs[sibling_key] = sibling_payload
            if len(unparsed_pairs) >= 2:
                grouped_parsed = provider.parse_group(received, MappingProxyType(unparsed_pairs), config)
                if not isinstance(grouped_parsed, Mapping):
                    raise FatalContractError("Provider parse_group must return a mapping")
                if set(grouped_parsed.keys()) != set(unparsed_pairs.keys()):
                    raise FatalContractError("Provider parse_group keys must match its requested pair payloads")
                for pair_parsed in grouped_parsed.values():
                    if not isinstance(pair_parsed, ParsedSeries):
                        raise FatalContractError("Provider parse_group values must be ParsedSeries")
                for pair_key, pair_parsed in grouped_parsed.items():
                    if pair_key != (station, product):
                        interp_entry = InterpretedPayload.from_payload(unparsed_pairs[pair_key], pair_parsed)
                        slot_interpretations.setdefault(interp_entry.context.station_products, []).append(interp_entry)
                parsed = grouped_parsed[(station, product)]
            else:
                parsed = provider.parse(payload, config)
            if receipts is ReceiptMode.OMIT and _all_plans_interpreted(
                received, slot_pending, slot_interpretations, shared=slot_shared, multi_pair_group=multi_pair_group
            ):
                group_state.payload_slots[received_index] = replace(received, content=b"")
        else:
            parsed = provider.parse(payload, config)
        group_state.remaining_consumers[received_index] -= 1
        if group_state.remaining_consumers[received_index] == 0:
            group_state.payload_slots[received_index] = None
            group_state.interpretation_slots[received_index].clear()
            group_state.pending_plans[received_index].clear()
        del payload, received, effective_context, reused_parsed, slot_interpretations, slot_pending
        if not isinstance(parsed, ParsedSeries):
            raise FatalContractError("Provider parse must return ParsedSeries")
        _validate_parsed_series(parsed)
        # The shared engine knows which immutable payload was parsed even
        # when a provider supplies no separate source-call identifier.
        bound_outcomes, bound_inventories, bound_issues = _bind_acquisition_evidence(
            parsed.outcomes, parsed.inventories, parsed.issues, (acq_id,)
        )
        parsed = replace(parsed, outcomes=bound_outcomes, inventories=bound_inventories, issues=bound_issues)
        validate_native_rows(parsed.rows, config.products, series=parsed.series)
        validate_bundle_for_result(parsed.annotations, parsed.rows, parsed.series)
        # A source response may include revised rows owned by another partition.
        # Apply acquisition bounds before combining snapshots; retain duplicates
        # inside the owned interval and leave receipt bytes unchanged.
        owned_expr = axis_time_expression(acq_axis).is_between(fw_start, fw_end, closed="both")
        owned_rows, owned_ann = filter_native_with_annotations_by_expr(parsed.rows, parsed.annotations, owned_expr)
        parsed = replace(parsed, rows=owned_rows, annotations=owned_ann)
        transaction_parsed.append(parsed)
        parsed_payloads.append((payload_index, parsed))
    return transaction_parsed, parsed_payloads


def _finalize_pair_failures_and_deferred_inventories(
    plan: _PairRetrieval,
    group_state: _AcquiredGroup,
    parsed_payloads: list[tuple[int, ParsedSeries]],
    *,
    request: ObservationRequest,
    cache: CacheMode,
    manifest: AccumulatedStoreManifest | None,
    store: StoreRoot | None,
    reader: StoreReader,
    request_prep: WindowFactPreparation,
    receipts: ReceiptMode,
    ledger: _EvidenceLedger,
    served: list[CoverageInterval],
    result_parts: list[tuple[Rows, AnnotationBundle]],
    receipt_entries: list[ReceiptEntry],
) -> tuple[dict[str, list[RetrievalOutcome]], list[InventorySnapshot]]:
    station, product = plan.station, plan.product
    pair_scope, interval = plan.scope, plan.interval
    # Resolve held fallback for the entire acquisition before admitting fresh
    # rows. A late incomplete page has the same effect as an early one.
    for _, parsed in parsed_payloads:
        for failed_outcome in parsed.outcomes:
            if not _observation_failure(failed_outcome) or (
                failed_outcome.station_id,
                failed_outcome.product_id,
            ) != (station, str(product)):
                continue
            requested_failure_axis = interval_envelope(interval, failed_outcome.window.axis)
            failed_start = max(requested_failure_axis.start, failed_outcome.window.start)
            failed_end = min(requested_failure_axis.end, failed_outcome.window.end)
            if failed_start <= failed_end:
                _retain_held_successes(
                    cache=cache,
                    manifest=manifest,
                    store=store,
                    reader=reader,
                    provider_id=request.provider_id,
                    requested_window=request.window,
                    request_prep=request_prep,
                    receipts=receipts,
                    ledger=ledger,
                    served=served,
                    result_parts=result_parts,
                    receipt_entries=receipt_entries,
                    held_scope=pair_scope,
                    held_interval=RequestedInterval(failed_start, failed_end, axis=failed_outcome.window.axis),
                    held_station=station,
                    held_product=product,
                    target_ids=(failed_outcome.series_id,) if failed_outcome.series_id is not None else (),
                    failed_facts=failed_outcome.facts_ids if failed_outcome.series_id is not None else (),
                )
    parsed_failure_outcomes_by_series_id: dict[str, list[RetrievalOutcome]] = {}
    for _, parsed in parsed_payloads:
        for item in parsed.outcomes:
            if item.status in (
                OutcomeStatus.FAILED,
                OutcomeStatus.UNSUPPORTED,
                OutcomeStatus.UNRESOLVED,
            ):
                if item.series_id is not None:
                    parsed_failure_outcomes_by_series_id.setdefault(item.series_id, []).append(item)
                    group_state.group_failure_outcomes_by_series_id.setdefault(item.series_id, []).append(item)
                else:
                    group_state.group_unidentified_failure_outcomes.append(item)
    finalized_pair_fetched_inventories: list[InventorySnapshot] = []
    if isinstance(group_state.acquisition, SourceAcquisition):
        deferred_for_pair = group_state.deferred_pair_inventories.pop((station, str(product)), ())
        for original_fetched_snapshot in deferred_for_pair:
            finalized_pair_fetched_inventories.append(
                _finalize_fetched_windowed_inventory(
                    original_fetched_snapshot,
                    group_state.group_failure_outcomes_by_series_id,
                    group_state.group_unidentified_failure_outcomes,
                    group_state.remapped_fetched_inventory_ids,
                )
            )
        ledger.record_inventories(finalized_pair_fetched_inventories, fresh=True)
        group_state.recorded_inventory_ids.update(item.snapshot_id for item in finalized_pair_fetched_inventories)
    return parsed_failure_outcomes_by_series_id, finalized_pair_fetched_inventories


def _admit_parsed_payloads(
    plan: _PairRetrieval,
    group_state: _AcquiredGroup,
    transaction_parsed: list[ParsedSeries],
    parsed_payloads: list[tuple[int, ParsedSeries]],
    parsed_failure_outcomes_by_series_id: dict[str, list[RetrievalOutcome]],
    acquisition_outcome_start: int,
    *,
    request: ObservationRequest,
    cache: CacheMode,
    request_prep: WindowFactPreparation,
    ledger: _EvidenceLedger,
    result_parts: list[tuple[Rows, AnnotationBundle]],
    payload_provenance: list[_PayloadProvenance],
    source_series_by_payload: list[tuple[str, ...]],
    pending: list[SuccessfulReplacement],
    bypass_pending: list[_BypassContribution],
) -> list[InventorySnapshot]:
    pair_scope, interval = plan.scope, plan.interval
    fetched = group_state.acquisition
    f_idx = group_state.fetched_index
    pair_admitted_parsed_inventories: list[InventorySnapshot] = []
    for payload_index, parsed in parsed_payloads:
        parsed_outcome_start = len(ledger.fresh_outcomes)
        source_series_by_payload[payload_index] = tuple(
            dict.fromkeys((*source_series_by_payload[payload_index], *(item.series_id for item in parsed.series)))
        )
        ledger.record_definitions(parsed.series, fresh=True)
        acquired_facts = {item.series_id: tuple(fact.facts_id for fact in item.facts) for item in parsed.series}
        acquired_snapshots = []
        for original_snapshot in parsed.inventories:
            combined_member_failures = {
                member_id: (
                    *f_idx.failure_outcomes_by_series_id.get(member_id, ()),
                    *parsed_failure_outcomes_by_series_id.get(member_id, ()),
                )
                for member_id in original_snapshot.members
            }
            if _snapshot_has_overlapping_failure(original_snapshot, combined_member_failures):
                original_snapshot = original_snapshot.model_copy(
                    update={
                        "completeness": InventoryCompleteness.INCOMPLETE,
                        "reason": "The source transaction has failed, unsupported or unresolved outcomes",
                    }
                )
            snapshot = original_snapshot.model_copy(
                update={
                    "member_facts": tuple(
                        (key, dict(original_snapshot.member_facts).get(key, acquired_facts[key]))
                        for key in original_snapshot.members
                        if key in acquired_facts
                    ),
                }
            )
            acquired_snapshots.append(
                snapshot.model_copy(
                    update={
                        "snapshot_id": stable_id(
                            original_snapshot.snapshot_id, snapshot.model_dump_json(exclude={"snapshot_id"})
                        ),
                    }
                )
            )
        admitted_outcome_ids: dict[str, str] = {}
        native, native_ann = _clip_native_with_annotations(
            parsed.rows, parsed.annotations, parsed.series, request.window, preparation=request_prep
        )
        selected_ids = {item.series_id for item in parsed.series if pair_scope.matches(item)}
        selected_facts = {
            fact.facts_id for item in parsed.series for fact in item.facts if pair_scope.matches_facts(fact)
        }
        scope_expr = pl.col("series_id").is_in(selected_ids) & pl.col("facts_id").is_in(selected_facts)
        native, native_ann = filter_native_with_annotations_by_expr(
            native, native_ann, scope_expr, allowed_series_ids=selected_ids
        )
        # Coverage/outcome evidence describes the current source page even
        # when reuse serves held values instead of overlapping partial rows.
        if any(item.window.axis is TimeAxis.UTC for item in parsed.outcomes):
            if cache == "bypass":
                coverage_native = parsed.rows.filter(scope_expr.fill_null(False))
                coverage_ann = AnnotationBundle.empty()
            else:
                coverage_native, coverage_ann = filter_native_with_annotations_by_expr(
                    parsed.rows, parsed.annotations, scope_expr, allowed_series_ids=selected_ids
                )
        else:
            coverage_native, coverage_ann = native, native_ann
        failures = (
            *(fetched.outcomes if isinstance(fetched, SourceAcquisition) else ()),
            *(item for result in transaction_parsed for item in result.outcomes),
            *ledger.fresh_outcomes[acquisition_outcome_start:],
        )
        native, native_ann = _exclude_failed_rows_with_annotations(native, native_ann, parsed.series, failures)
        positive_parsed_ids = {
            item.series_id
            for item in parsed.outcomes
            if item.series_id is not None and item.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
        } | set(native["series_id"].unique().to_list())
        # A prerequisite payload (e.g. a series lookup) can identify a series and publish
        # a series-scope annotation for it while carrying no outcome of its own; the child
        # payload that fetches observations owns that outcome. Keep such a payload's own
        # published series annotations instead of discarding them for lacking an outcome
        # this payload never claims to have -- but still drop them when this same payload
        # does claim a negative outcome (failed, unsupported, unresolved or no_match) for
        # that series, since a bad outcome is exactly what the per-payload gate exists to
        # exclude.
        unresolved_ids = {
            item.series_id
            for item in parsed.outcomes
            if item.series_id is not None and item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
        }
        self_published_ids = (
            {item.series_id for item in parsed.series}
            & {sid for table in native_ann.series_tables.values() for sid in table.rows["series_id"].to_list()}
        ) - unresolved_ids
        native_ann = _narrow_series_tables(native_ann, selected_ids & (positive_parsed_ids | self_published_ids))
        result_parts.append((native, native_ann))
        identity_scope = pair_scope.model_copy(update={"predicates": ()})
        requested_ids = {item.series_id for item in parsed.series if identity_scope.matches(item)}
        for original in parsed.outcomes:
            # Failure facts describe the source limitation, not admitted observations.
            # Keep that context without relaxing physical filtering of successful rows.
            failed = original.status in (
                OutcomeStatus.FAILED,
                OutcomeStatus.UNSUPPORTED,
                OutcomeStatus.UNRESOLVED,
            )
            eligible_ids = requested_ids if failed else selected_ids
            if original.series_id is not None and original.series_id not in eligible_ids:
                continue
            matching_outcome_facts = (
                original.facts_ids if failed else tuple(key for key in original.facts_ids if key in selected_facts)
            )
            if original.facts_ids and not matching_outcome_facts:
                continue
            physical = (
                _requested_interval(
                    request.window,
                    None,
                    facts=tuple(
                        fact
                        for definition in parsed.series
                        if definition.series_id == original.series_id
                        for fact in definition.facts
                        if fact.facts_id in matching_outcome_facts
                    ),
                )
                if original.series_id is not None
                else interval
            )
            overlap_start = (
                original.window.start
                if original.window.axis is TimeAxis.UTC
                else max(physical.start, original.window.start)
            )
            overlap_end = (
                original.window.end if original.window.axis is TimeAxis.UTC else min(physical.end, original.window.end)
            )
            if overlap_start > overlap_end:
                continue
            observed_window = SeriesWindow(start=overlap_start, end=overlap_end, axis=original.window.axis)
            observed_interval = RequestedInterval(overlap_start, overlap_end, axis=original.window.axis)
            if original.window.axis is TimeAxis.UTC and original.status in (
                OutcomeStatus.SUCCESS,
                OutcomeStatus.EMPTY,
            ):
                candidate = coverage_native.filter(
                    (pl.col("series_id") == original.series_id) & pl.col("facts_id").is_in(original.facts_ids)
                )
                if candidate.select(axis_time_expression(TimeAxis.UTC).is_null().any()).item():
                    raise FatalContractError("UTC acquisition rows require published fixed offsets")
            updates: dict[str, object] = {
                "window": observed_window,
                "outcome_id": stable_id(
                    original.outcome_id, observed_window.model_dump_json(), *matching_outcome_facts
                ),
                "facts_ids": matching_outcome_facts,
            }
            track_keys = original.coverage == "observations"
            if cache == "bypass":
                has_concrete = False
                obs_keys: tuple[tuple[str, datetime, str], ...] = ()
                concrete_expr: pl.Expr | None = None
                if original.series_id and not coverage_native.is_empty():
                    concrete_expr = (
                        (pl.col("series_id") == original.series_id)
                        & pl.col("facts_id").is_in(original.facts_ids)
                        & axis_time_expression(original.window.axis).is_between(
                            overlap_start, overlap_end, closed="both"
                        )
                    )
                    row_mask = coverage_native.select(concrete_expr.alias("_k"))["_k"]
                    has_concrete = bool(row_mask.any())
                    if track_keys and has_concrete:
                        obs_keys = tuple(
                            dict.fromkeys(
                                coverage_native.filter(row_mask).select("facts_id", "time", "time_zone").iter_rows()
                            )
                        )
                if original.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                    updates["status"] = OutcomeStatus.SUCCESS if has_concrete else OutcomeStatus.EMPTY
                if track_keys:
                    updates["observation_keys"] = obs_keys
                outcome = original.model_copy(update=updates)
                admitted_outcome_ids[original.outcome_id] = outcome.outcome_id
                ledger.record_outcome(outcome, fresh=True)
                if outcome.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                    assert outcome.series_id is not None
                    bypass_pending.append(
                        _BypassContribution(
                            coverage=CoverageInterval(
                                outcome.series_id,
                                observed_interval,
                                outcome.retrieved_at,
                                outcome.outcome_id,
                                outcome.facts_ids,
                            ),
                            has_rows=has_concrete,
                            observation_keys=obs_keys,
                            source_rows=coverage_native if has_concrete else None,
                            source_filter=concrete_expr if has_concrete else None,
                            replaced_facts_ids=outcome.facts_ids,
                        )
                    )
            else:
                if original.series_id:
                    concrete_expr = (
                        (pl.col("series_id") == original.series_id)
                        & pl.col("facts_id").is_in(original.facts_ids)
                        & axis_time_expression(original.window.axis).is_between(
                            overlap_start, overlap_end, closed="both"
                        )
                    )
                    concrete, concrete_ann = filter_native_with_annotations_by_expr(
                        coverage_native,
                        coverage_ann,
                        concrete_expr,
                        allowed_series_ids={original.series_id},
                    )
                else:
                    concrete = pl.DataFrame(schema=RowsSchema.polars_schema)
                    concrete_ann = AnnotationBundle.empty()
                if original.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                    updates["status"] = OutcomeStatus.EMPTY if concrete.is_empty() else OutcomeStatus.SUCCESS
                if track_keys:
                    updates["observation_keys"] = tuple(
                        dict.fromkeys(concrete.select("facts_id", "time", "time_zone").iter_rows())
                    )
                outcome = original.model_copy(update=updates)
                admitted_outcome_ids[original.outcome_id] = outcome.outcome_id
                ledger.record_outcome(outcome, fresh=True)
                if outcome.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                    assert outcome.series_id is not None
                    pending.append(
                        SuccessfulReplacement(
                            CoverageInterval(
                                outcome.series_id,
                                observed_interval,
                                outcome.retrieved_at,
                                outcome.outcome_id,
                                outcome.facts_ids,
                            ),
                            concrete,
                            annotations=concrete_ann,
                            replaced_facts_ids=outcome.facts_ids,
                        )
                    )
        admitted_snapshots = []
        admitted_snapshot_ids = {}
        # Unadmitted source evidence can still justify an inventory. Keep it
        # separate from active outcomes and from successful row coverage.
        ledger.unadmitted_outcome_ids.update(
            item.outcome_id for item in parsed.outcomes if item.outcome_id not in admitted_outcome_ids
        )
        inventory_outcome_ids = {
            reference.removeprefix("retrieval-outcome:")
            for snapshot in acquired_snapshots
            for reference in snapshot.evidence
            if reference.startswith("retrieval-outcome:")
        }
        ledger.record_supporting_outcomes(
            tuple(
                item
                for item in parsed.outcomes
                if item.outcome_id not in admitted_outcome_ids and item.outcome_id in inventory_outcome_ids
            )
        )
        for original_snapshot, snapshot in zip(parsed.inventories, acquired_snapshots, strict=True):
            evidence = tuple(
                "retrieval-outcome:"
                + admitted_outcome_ids.get(
                    reference.removeprefix("retrieval-outcome:"), reference.removeprefix("retrieval-outcome:")
                )
                if reference.startswith("retrieval-outcome:")
                else reference
                for reference in snapshot.evidence
            )
            snapshot_id = stable_id(snapshot.snapshot_id, *evidence)
            admitted_snapshot_ids[original_snapshot.snapshot_id] = snapshot_id
            admitted_snapshot_ids[snapshot.snapshot_id] = snapshot_id
            admitted_snapshots.append(snapshot.model_copy(update={"snapshot_id": snapshot_id, "evidence": evidence}))
        snapshot_id_map = {**group_state.remapped_fetched_inventory_ids, **admitted_snapshot_ids}
        admitted_snapshots = [
            snapshot.model_copy(
                update={
                    "evidence": tuple(
                        "source-inventory:"
                        + snapshot_id_map.get(
                            reference.removeprefix("source-inventory:"), reference.removeprefix("source-inventory:")
                        )
                        if reference.startswith("source-inventory:")
                        else reference
                        for reference in snapshot.evidence
                    )
                }
            )
            for snapshot in admitted_snapshots
        ]
        ledger.record_inventories(admitted_snapshots, fresh=True)
        pair_admitted_parsed_inventories.extend(admitted_snapshots)
        group_state.recorded_inventory_ids.update(item.snapshot_id for item in admitted_snapshots)
        admitted_failure_outcomes = tuple(
            item for item in ledger.fresh_outcomes[parsed_outcome_start:] if item.status in _FAILURE_OUTCOME_STATUSES
        )
        pair_scope_json = pair_scope.model_dump(mode="json")
        admitted_issues = tuple(
            remapped.model_copy(update={"details": {**(remapped.details or {}), "inventory_scope": pair_scope_json}})
            if (remapped.details or {}).get("inventory_scope") is None
            and _issue_matches_outcomes(remapped, admitted_failure_outcomes)
            else remapped
            for issue in parsed.issues
            for remapped in (_remap_issue_evidence(issue, admitted_outcome_ids, snapshot_id_map),)
        )
        parsed_issue_start = len(ledger.all_issues)
        ledger.all_issues.extend(admitted_issues)
        if group_state.deferred_global_inventories or group_state.deferred_pair_inventories:
            group_state.parsed_issue_indices.extend(range(parsed_issue_start, len(ledger.all_issues)))
        if len(ledger.fresh_outcomes) > parsed_outcome_start:
            for issue in admitted_issues:
                if (issue.details or {}).get("outcome_id") is None:
                    ledger.issue_acquisitions[id(issue)] = tuple(
                        dict.fromkeys(
                            (
                                *ledger.issue_acquisitions.get(id(issue), ()),
                                payload_provenance[payload_index].acquisition_id,
                            )
                        )
                    )
    return pair_admitted_parsed_inventories


def _reconcile_and_finalize_group(
    plan: _PairRetrieval,
    group_index: int,
    group_state: _AcquiredGroup,
    group: tuple[_PairRetrieval, ...],
    acquired: dict[int, _AcquiredGroup | TransportFailure | CredentialExchangeError],
    transaction_parsed: list[ParsedSeries],
    finalized_pair_fetched_inventories: list[InventorySnapshot],
    pair_admitted_parsed_inventories: list[InventorySnapshot],
    acquisition_outcome_start: int,
    *,
    request: ObservationRequest,
    provenance: ObservationProvenance,
    ledger: _EvidenceLedger,
) -> None:
    station, product = plan.station, plan.product
    pair_scope, window = plan.scope, plan.window
    fetched = group_state.acquisition
    f_idx = group_state.fetched_index
    if isinstance(fetched, SourceAcquisition):
        pair_fetched_outcomes = (
            f_idx.non_empty_outcomes
            if len(group) == 1
            else f_idx.non_empty_outcomes_by_pair.get((station, str(product)), ())
        )
        pair_durable_outcomes = (*pair_fetched_outcomes, *ledger.fresh_outcomes[acquisition_outcome_start:])
        pair_failed_requests = (
            fetched.failed_requests
            if len(group) == 1
            else f_idx.failed_requests_by_pair.get((station, str(product)), ())
        )
        reconciled = _reconcile_acquired_inventories(
            fetched,
            tuple(transaction_parsed),
            pair_scope,
            window,
            durable_outcomes=pair_durable_outcomes,
            declared_series=f_idx.series_by_id,
            candidate_inventories=(
                *group_state.immediate_pair_inventories.get((station, str(product)), ()),
                *finalized_pair_fetched_inventories,
                *group_state.immediate_global_inventories,
            ),
            candidate_failed_requests=pair_failed_requests,
            parsed_inventories=tuple(pair_admitted_parsed_inventories),
        )
        ledger.record_inventories(reconciled, fresh=True)
        group_state.recorded_inventory_ids.update(item.snapshot_id for item in reconciled)
        if group_state.deferred_global_inventories:
            group_state.deferred_reconcile_contexts.append(
                (
                    pair_scope,
                    window,
                    tuple(transaction_parsed),
                    pair_durable_outcomes,
                    pair_failed_requests,
                )
            )
    pair_definitions = tuple(
        item
        for item in ledger.definitions_by_pair.get((station, str(product)), {}).values()
        if pair_scope.matches(item)
    )
    pair_outcomes = tuple(ledger.outcomes_by_pair.get((station, str(product)), ()))
    if pair_scope.restriction is RestrictionKind.ALL and not pair_definitions and not pair_outcomes:
        if group_state.deferred_global_inventories:
            group_state.deferred_empty_pair_checks.append((station, product, pair_scope, window))
        else:
            ledger.record_empty_pair_settlement(
                request.provider_id, station, product, pair_scope, window, provenance.requested_at
            )
    group_state.remaining_plans -= 1
    if group_state.remaining_plans == 0:
        if isinstance(fetched, SourceAcquisition):
            remaining_deferred: list[InventorySnapshot] = []
            for deferred_items in group_state.deferred_pair_inventories.values():
                remaining_deferred.extend(deferred_items)
            group_state.deferred_pair_inventories.clear()
            remaining_deferred.extend(group_state.deferred_global_inventories)
            group_state.deferred_global_inventories.clear()
            finalized_remaining: list[InventorySnapshot] = []
            if remaining_deferred:
                finalized_remaining = [
                    _finalize_fetched_windowed_inventory(
                        item,
                        group_state.group_failure_outcomes_by_series_id,
                        group_state.group_unidentified_failure_outcomes,
                        group_state.remapped_fetched_inventory_ids,
                    )
                    for item in remaining_deferred
                ]
                ledger.record_inventories(finalized_remaining, fresh=True)
                group_state.recorded_inventory_ids.update(item.snapshot_id for item in finalized_remaining)
            if group_state.remapped_fetched_inventory_ids:
                ledger.remap_inventory_evidence(
                    group_state.remapped_fetched_inventory_ids, group_state.recorded_inventory_ids
                )
                for issue_idx in (*group_state.fetched_issue_indices, *group_state.parsed_issue_indices):
                    old_issue = ledger.all_issues[issue_idx]
                    remapped_issue = _remap_issue_evidence(old_issue, {}, group_state.remapped_fetched_inventory_ids)
                    ledger.all_issues[issue_idx] = remapped_issue
                    if id(old_issue) in ledger.issue_acquisitions and remapped_issue is not old_issue:
                        ledger.issue_acquisitions[id(remapped_issue)] = ledger.issue_acquisitions.pop(id(old_issue))
            if finalized_remaining and group_state.deferred_reconcile_contexts:
                for (
                    ctx_scope,
                    ctx_window,
                    ctx_parsed,
                    ctx_outcomes,
                    ctx_failed,
                ) in group_state.deferred_reconcile_contexts:
                    reconciled_global = _reconcile_acquired_inventories(
                        fetched,
                        ctx_parsed,
                        ctx_scope,
                        ctx_window,
                        durable_outcomes=ctx_outcomes,
                        declared_series=f_idx.series_by_id,
                        candidate_inventories=tuple(finalized_remaining),
                        candidate_failed_requests=ctx_failed,
                    )
                    ledger.record_inventories(reconciled_global, fresh=True)
            for (
                deferred_station,
                deferred_product,
                deferred_scope,
                deferred_window,
            ) in group_state.deferred_empty_pair_checks:
                ledger.record_empty_pair_settlement(
                    request.provider_id,
                    deferred_station,
                    deferred_product,
                    deferred_scope,
                    deferred_window,
                    provenance.requested_at,
                )
        acquired.pop(group_index, None)
