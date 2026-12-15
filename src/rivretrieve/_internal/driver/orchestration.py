"""Top-level live and compiled-store driver orchestration entry points."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

import polars as pl

from rivretrieve._internal.assembly import _AssemblyResult, assemble
from rivretrieve._internal.authentication import CredentialExchangeError
from rivretrieve._internal.conversion import (
    WindowFactPreparation,
    convert,
    convert_with_annotations,
    filter_annotations_for_window,
)
from rivretrieve._internal.coverage import CoverageInterval
from rivretrieve._internal.driver import contributions, windows
from rivretrieve._internal.driver.acquisition import _AcquiredGroup, _PairRetrieval
from rivretrieve._internal.driver.contributions import (
    _BypassContribution,
    _combine_bypass_contributions,
    _combine_replacements,
)
from rivretrieve._internal.driver.ledger import _EvidenceLedger
from rivretrieve._internal.driver.pair_execution import (
    _admit_parsed_payloads,
    _execute_group_acquisition,
    _finalize_pair_failures_and_deferred_inventories,
    _parse_pair_payloads,
    _process_pair_acquisition_events,
    _reconcile_and_finalize_group,
    _record_group_acquisition,
    _record_group_transport_failure,
)
from rivretrieve._internal.driver.protocols import (
    PlannedAcquisitionProvider,
    TransportWindowDeclarationProvider,
)
from rivretrieve._internal.driver.provenance import (
    _calls_with_failed_acquisitions,
    _order_support_calls,
    _PayloadProvenance,
    _provenance_with_calls,
    _provenance_with_payload_origins,
    _public_issues,
    _unique_calls,
)
from rivretrieve._internal.driver.reuse import (
    _finite_selector_assessments,
    _overlaps,
    _project_returned_evidence,
    _result_metadata,
    _reusable_snapshot,
)
from rivretrieve._internal.driver.store_cache import (
    _load_store_state,
    _merge_rolling_snapshot_rows,
    _publish_accumulated_store,
    _serve_reused_pair,
)
from rivretrieve._internal.driver.windows import (
    _effective_window_declaration,
    _merge_definitions,
    _narrow_series_tables,
    _requested_interval,
    _require_canonical_rows_within_requested,
    _require_fetch_window_contains_requested,
    _scope_for_pair,
)
from rivretrieve._internal.engine import (
    CanonicalRows,
    ObservationRequest,
    ProviderConfig,
    RequestedWindow,
    Rows,
    RowsSchema,
    WithIssues,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.observations import ObservationProvenance, ReceiptEntry, ReceiptMode, Receipts
from rivretrieve._internal.physical_window import native_window_envelope
from rivretrieve._internal.primitives import CacheMode, ProductId
from rivretrieve._internal.quota import CumulativeWaitBudget, QuotaCoordinator
from rivretrieve._internal.request_policy import EffectiveServicePolicy
from rivretrieve._internal.source_annotations import AnnotationBundle, concat_native_with_annotations
from rivretrieve._internal.source_series import (
    ClippingAxis,
    InventoryCompleteness,
    OutcomeStatus,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    admission,
    stable_id,
)
from rivretrieve._internal.store import StoreQuery, StoreReader, StoreRoot
from rivretrieve._internal.store.accumulation import SuccessfulReplacement
from rivretrieve._internal.store.receipts import encode_store_excerpt
from rivretrieve._internal.store.validation import (
    AccumulatedStoreManifest,
    ObservationStoreRefusedError,
    StoreManifest,
    StoreRefusal,
    StoreRefusalKind,
)
from rivretrieve._internal.transport import HttpClient, Transport, TransportFailure
from rivretrieve._internal.window_planning import plan_windows

_DEFAULT_CONVERT = convert


@dataclass(frozen=True, slots=True)
class _PlannedRetrievals:
    plans: list[_PairRetrieval]
    finite_assessments: list[tuple[SeriesScope, SeriesWindow]]
    groups: tuple[tuple[_PairRetrieval, ...], ...]
    group_for_pair: dict[tuple[str, ProductId], int]
    resolved_transport: Transport


def _plan_pair_retrievals(
    request: ObservationRequest,
    provider: PlannedAcquisitionProvider,
    scope: SeriesScope,
    config: ProviderConfig,
    *,
    cache: CacheMode,
    manifest: AccumulatedStoreManifest | None,
    transport: Transport | None,
    service_policies: Mapping[str, EffectiveServicePolicy] | None,
    default_service_id: str | None,
) -> _PlannedRetrievals:
    resolved_transport = HttpClient() if transport is None else transport
    declarations = (
        provider.window_declarations_for_transport(resolved_transport)
        if isinstance(provider, TransportWindowDeclarationProvider)
        else provider.window_declarations
    )
    known_by_pair: dict[tuple[str, ProductId], list[SourceSeries]] = {}
    known_identities: dict[str, SourceSeries] = {}
    for item in request.known_series:
        known_identities[item.series_id] = item
        known_by_pair.setdefault((item.station_id, ProductId(item.product_id)), []).append(item)
    manifest_series_by_pair: dict[tuple[str, ProductId], list[SourceSeries]] = {}
    if manifest is not None:
        for item in manifest.series:
            known_identities[item.series_id] = item
            manifest_series_by_pair.setdefault((item.station_id, ProductId(item.product_id)), []).append(item)
    series_ids_by_pair: dict[tuple[str, ProductId], list[str]] = {}
    unknown_scope_series_ids: list[str] = []
    if scope.series_ids:
        for key in scope.series_ids:
            known_item = known_identities.get(key)
            if known_item is None:
                unknown_scope_series_ids.append(key)
            else:
                series_ids_by_pair.setdefault((known_item.station_id, ProductId(known_item.product_id)), []).append(key)

    finite_assessments: list[tuple[SeriesScope, SeriesWindow]] = []
    plans: list[_PairRetrieval] = []
    for station, product in request.pairs:
        pair_scope = _scope_for_pair(scope, str(request.provider_id), station, str(product))
        if scope.series_ids:
            pair_known_ids = series_ids_by_pair.get((station, product), ())
            if unknown_scope_series_ids or pair_known_ids:
                known_set = set(pair_known_ids)
                unknown_set = set(unknown_scope_series_ids)
                local_ids = tuple(key for key in scope.series_ids if key in known_set or key in unknown_set)
            else:
                local_ids = ()
            if not local_ids:
                continue
            pair_scope = pair_scope.model_copy(update={"series_ids": local_ids})
        pair_series = tuple(known_by_pair.get((station, product), ()))
        acquired_series = manifest_series_by_pair.get((station, product))
        if acquired_series:
            candidates = {item.series_id: item for item in pair_series}
            _merge_definitions(candidates, tuple(acquired_series))
            pair_series = tuple(candidates.values())
        interval = _requested_interval(
            request.window,
            config.products[product].semantics,
            facts=tuple(
                fact
                for item in pair_series
                if pair_scope.matches(item)
                for fact in item.facts
                if pair_scope.matches_facts(fact)
            ),
        )
        window = SeriesWindow(start=interval.start, end=interval.end)
        finite_assessments.append((pair_scope, window))
        reuse = (
            _reusable_snapshot(manifest, pair_scope, window, request.window) if cache == "reuse" and manifest else None
        )
        fetch_window = None
        rendered = ()
        if reuse is None:
            if product not in declarations.products:
                raise FatalContractError(f"Missing window declaration for {product}")
            declaration = _effective_window_declaration(
                declarations.products[product],
                service_policies,
                default_service_id,
            )
            fetch_window = windows._padded_interval(interval, padding=declaration.fetch_padding)
            _require_fetch_window_contains_requested(fetch_window, request.window)
            rendered = plan_windows(fetch_window, declaration)
        plans.append(
            _PairRetrieval(station, product, pair_scope, pair_series, interval, window, reuse, fetch_window, rendered)
        )
    uncached_plans = tuple(plan for plan in plans if plan.reuse is None)
    groups = (uncached_plans,) if uncached_plans else ()
    group_for_pair = {(plan.station, plan.product): index for index, group in enumerate(groups) for plan in group}
    return _PlannedRetrievals(
        plans=plans,
        finite_assessments=finite_assessments,
        groups=groups,
        group_for_pair=group_for_pair,
        resolved_transport=resolved_transport,
    )


def _convert_and_validate(
    native: Rows,
    native_ann: AnnotationBundle,
    config: ProviderConfig,
    window: RequestedWindow,
    series: tuple[SourceSeries, ...],
    *,
    preparation: WindowFactPreparation | None = None,
) -> tuple[WithIssues[CanonicalRows], AnnotationBundle]:
    if convert is _DEFAULT_CONVERT:
        converted, filtered_annotations = convert_with_annotations(
            native,
            native_ann,
            config,
            window,
            series=series,
            preparation=preparation,
        )
    else:
        converted = convert(native, config, window, series=series)
        filtered_annotations = filter_annotations_for_window(
            native,
            native_ann,
            window,
            series=series,
            preparation=preparation,
        )
    _require_canonical_rows_within_requested(converted.value, series, window)
    return converted, filtered_annotations


def drive(
    request: ObservationRequest,
    provider: PlannedAcquisitionProvider,
    *,
    provenance: ObservationProvenance,
    receipts: ReceiptMode = ReceiptMode.OMIT,
    transport: Transport | None = None,
    credential_names: tuple[str, ...] = (),
    cache: CacheMode = "bypass",
    store: StoreRoot | None = None,
    reader: StoreReader | None = None,
    service_policies: Mapping[str, EffectiveServicePolicy] | None = None,
    service_transports: Mapping[str, Transport] | None = None,
    default_service_id: str | None = None,
    coordinator: QuotaCoordinator | None = None,
    wait_budget: CumulativeWaitBudget | None = None,
    account_keys: Mapping[str, str] | None = None,
    cancel_event: threading.Event | None = None,
) -> _AssemblyResult:
    if not isinstance(receipts, ReceiptMode):
        raise TypeError("receipts must be ReceiptMode")
    if cache not in ("bypass", "reuse", "refresh"):
        raise ValueError("cache must be bypass, reuse, or refresh")
    if cache != "bypass" and store is None:
        raise FatalContractError("Caching requires a resolved store path")
    scope = request.scope or SeriesScope(
        provider_ids=(str(request.provider_id),), station_ids=request.stations, product_ids=tuple(request.products)
    )
    config = provider.config
    requested_pairs = frozenset(request.pairs)
    ledger = _EvidenceLedger()
    result_parts: list[tuple[Rows, AnnotationBundle]] = [
        (pl.DataFrame(schema=RowsSchema.polars_schema), AnnotationBundle.empty())
    ]
    receipt_entries: list[ReceiptEntry] = []
    payload_provenance: list[_PayloadProvenance] = []
    source_series_by_payload: list[tuple[str, ...]] = []
    non_payload_calls: list[dict[str, object]] = []
    failed_calls: list[dict[str, object]] = []
    served: list[CoverageInterval] = []
    pending: list[SuccessfulReplacement] = []
    bypass_pending: list[_BypassContribution] = []
    request_prep = WindowFactPreparation.for_request(request.window, ())

    ledger.record_inventories(
        tuple(
            item
            for item in request.inventories
            if item.catalogue_claims
            and (not item.scope.provider_ids or str(request.provider_id) in item.scope.provider_ids)
            and any(
                (not item.scope.station_ids or station in item.scope.station_ids)
                and (not item.scope.product_ids or str(product) in item.scope.product_ids)
                for station, product in requested_pairs
            )
        ),
        fresh=True,
    )

    store_ctx = _load_store_state(request, config, provenance, cache=cache, store=store, reader=reader)
    planned = _plan_pair_retrievals(
        request,
        provider,
        scope,
        config,
        cache=cache,
        manifest=store_ctx.manifest,
        transport=transport,
        service_policies=service_policies,
        default_service_id=default_service_id,
    )

    acquired: dict[int, _AcquiredGroup | TransportFailure | CredentialExchangeError] = {}
    payload_indices: dict[tuple[int, int], int] = {}
    for plan in planned.plans:
        if plan.reuse is not None:
            assert store_ctx.manifest is not None
            _serve_reused_pair(
                plan,
                provider_id=request.provider_id,
                store=store,
                manifest=store_ctx.manifest,
                reader=store_ctx.reader,
                receipts=receipts,
                ledger=ledger,
                served=served,
                result_parts=result_parts,
                receipt_entries=receipt_entries,
            )
            continue

        group_index = planned.group_for_pair[(plan.station, plan.product)]
        group = planned.groups[group_index]
        if group_index not in acquired:
            acquired[group_index] = _execute_group_acquisition(
                group,
                pair_scope=plan.scope,
                scope=scope,
                provider=provider,
                config=config,
                resolved_transport=planned.resolved_transport,
                receipts=receipts,
                service_policies=service_policies,
                service_transports=service_transports,
                default_service_id=default_service_id,
                coordinator=coordinator,
                wait_budget=wait_budget,
                account_keys=account_keys,
                cancel_event=cancel_event,
            )
        result = acquired[group_index]
        if isinstance(result, (TransportFailure, CredentialExchangeError)):
            _record_group_transport_failure(
                plan,
                result,
                request=request,
                provenance=provenance,
                credential_names=credential_names,
                cache=cache,
                manifest=store_ctx.manifest,
                store=store,
                reader=store_ctx.reader,
                request_prep=request_prep,
                receipts=receipts,
                ledger=ledger,
                served=served,
                result_parts=result_parts,
                receipt_entries=receipt_entries,
            )
            continue

        group_state = result
        _record_group_acquisition(group_state, group, ledger=ledger, non_payload_calls=non_payload_calls)
        acquisition_outcome_start = len(ledger.fresh_outcomes)
        _process_pair_acquisition_events(
            plan,
            group_state,
            group,
            request=request,
            provenance=provenance,
            credential_names=credential_names,
            cache=cache,
            manifest=store_ctx.manifest,
            store=store,
            reader=store_ctx.reader,
            request_prep=request_prep,
            receipts=receipts,
            ledger=ledger,
            served=served,
            result_parts=result_parts,
            receipt_entries=receipt_entries,
            failed_calls=failed_calls,
            pending=pending,
            bypass_pending=bypass_pending,
        )
        transaction_parsed, parsed_payloads = _parse_pair_payloads(
            plan,
            group_index,
            group_state,
            group,
            provider=provider,
            config=config,
            receipts=receipts,
            payload_indices=payload_indices,
            payload_provenance=payload_provenance,
            source_series_by_payload=source_series_by_payload,
            receipt_entries=receipt_entries,
        )
        parsed_failure_outcomes_by_series_id, finalized_pair_fetched_inventories = (
            _finalize_pair_failures_and_deferred_inventories(
                plan,
                group_state,
                parsed_payloads,
                request=request,
                cache=cache,
                manifest=store_ctx.manifest,
                store=store,
                reader=store_ctx.reader,
                request_prep=request_prep,
                receipts=receipts,
                ledger=ledger,
                served=served,
                result_parts=result_parts,
                receipt_entries=receipt_entries,
            )
        )
        pair_admitted_parsed_inventories = _admit_parsed_payloads(
            plan,
            group_state,
            transaction_parsed,
            parsed_payloads,
            parsed_failure_outcomes_by_series_id,
            acquisition_outcome_start,
            request=request,
            cache=cache,
            request_prep=request_prep,
            ledger=ledger,
            result_parts=result_parts,
            payload_provenance=payload_provenance,
            source_series_by_payload=source_series_by_payload,
            pending=pending,
            bypass_pending=bypass_pending,
        )
        _reconcile_and_finalize_group(
            plan,
            group_index,
            group_state,
            group,
            acquired,
            transaction_parsed,
            finalized_pair_fetched_inventories,
            pair_admitted_parsed_inventories,
            acquisition_outcome_start,
            request=request,
            provenance=provenance,
            ledger=ledger,
        )
        del group_state

    ledger.fresh_outcomes.extend(
        _finite_selector_assessments(
            request.provider_id,
            planned.finite_assessments,
            ledger.definitions,
            ledger.inventories,
            ledger.outcomes,
            ledger.all_issues,
        )
    )
    if cache == "bypass":
        _combine_bypass_contributions(bypass_pending, ledger.fresh_outcomes, ledger.outcomes)
        bypass_pending.clear()
    else:
        pending = _combine_replacements(pending, ledger.fresh_outcomes, ledger.outcomes)
        retirement_definitions = {
            item.series_id: item for item in (store_ctx.manifest.series if store_ctx.manifest is not None else ())
        }
        _merge_definitions(retirement_definitions, tuple(ledger.definitions.values()))
        pending = contributions._authorize_fact_retirement(
            pending, tuple(retirement_definitions.values()), ledger.fresh_inventories, ledger.fresh_outcomes
        )
    combined, combined_ann = concat_native_with_annotations(
        result_parts,
        empty_schema=RowsSchema.polars_schema,
        series_conflict="prefer_last",
    )
    combined, combined_ann = _merge_rolling_snapshot_rows(
        combined,
        combined_ann,
        request=request,
        scope=scope,
        requested_pairs=requested_pairs,
        manifest=store_ctx.manifest,
        store=store,
        reader=store_ctx.reader,
        request_prep=request_prep,
        receipts=receipts,
        ledger=ledger,
        receipt_entries=receipt_entries,
    )
    _, retained_inventories, retained_outcomes = _result_metadata(
        scope, ledger.definitions, ledger.inventories, ledger.outcomes, requested_pairs=requested_pairs
    )
    series_defs = tuple(ledger.definitions.values())
    converted, filtered_annotations = _convert_and_validate(
        combined,
        combined_ann,
        config,
        request.window,
        series_defs,
        preparation=request_prep,
    )
    enriched = _provenance_with_payload_origins(
        provenance, tuple(payload_provenance), source_series_by_payload=tuple(source_series_by_payload)
    )
    acquired_calls = _unique_calls(
        _calls_with_failed_acquisitions(
            _order_support_calls(tuple(non_payload_calls), enriched.calls_made),
            tuple(failed_calls),
        )
    )
    available_definitions = dict(ledger.definitions)
    if store_ctx.manifest is not None:
        _merge_definitions(available_definitions, store_ctx.manifest.series)
    held_evidence = store_ctx.held_evidence
    all_issues = ledger.all_issues
    if cache != "bypass" and (
        ledger.fresh_outcomes
        or ledger.fresh_definitions
        or any(item.origin != "catalogue" for item in ledger.fresh_inventories)
    ):
        assert store is not None
        held_evidence, retained_outcomes, all_issues = _publish_accumulated_store(
            request=request,
            store=store,
            reader=store_ctx.reader,
            retention_cutoff=store_ctx.retention_cutoff,
            plans=planned.plans,
            ledger=ledger,
            pending=pending,
            acquired_calls=acquired_calls,
            held_evidence=held_evidence,
            available_definitions=available_definitions,
            retained_outcomes=retained_outcomes,
        )
    evidence, selected = _project_returned_evidence(
        request,
        scope,
        available_definitions,
        retained_inventories,
        retained_outcomes,
        tuple(
            issue
            for issue in all_issues
            if (issue.details or {}).get("outcome_id") not in ledger.unadmitted_outcome_ids
        )
        + converted.issues,
        acquired_calls,
        held=held_evidence,
        supporting_outcomes=tuple(ledger.supporting_outcomes),
    )
    # Current invocation attempts are evidence even when padding establishes no
    # admitted outcome. Only held acquisition history is request-projected.
    held_calls = tuple(call for call in evidence.source_calls if call not in acquired_calls)
    enriched = _provenance_with_calls(enriched, _unique_calls((*held_calls, *acquired_calls)))
    if served:
        enriched = enriched.model_copy(update={"served_intervals": tuple(served)})
    result_annotations = _narrow_series_tables(filtered_annotations, {item.series_id for item in selected})
    return assemble(
        converted.value,
        enriched,
        _public_issues(
            (
                *evidence.issues,
                *(
                    issue
                    for issue in all_issues
                    if (issue.details or {}).get("outcome_id") in ledger.unadmitted_outcome_ids
                ),
            )
        ),
        Receipts(request.provider_id, tuple(receipt_entries)),
        source_series=selected,
        inventories=evidence.inventories,
        outcomes=evidence.outcomes,
        supporting_outcomes=evidence.supporting_outcomes,
        scope=scope,
        annotations=result_annotations,
    )


def _build_compiled_store_outcomes(
    request: ObservationRequest,
    config: ProviderConfig,
    manifest: StoreManifest,
    scope: SeriesScope,
    selected: tuple[SourceSeries, ...],
    matching_facts: tuple[str, ...],
    pair_order: Mapping[tuple[str, ProductId], int],
    converted_rows: CanonicalRows,
    start: datetime,
    end: datetime,
) -> tuple[list[RetrievalOutcome], list[Issue], dict[str, SourceSeries]]:
    present_series_facts = (
        set(converted_rows.select("series_id", "facts_id").unique().iter_rows())
        if not converted_rows.is_empty()
        else set()
    )
    fact_admissions = {
        fact.facts_id: admission(fact)
        for definition in selected
        for fact in definition.facts
        if scope.matches_facts(fact)
    }
    # Compilation describes the artifact. These outcomes describe this local
    # query, not a new publisher call or a fresh publisher retrieval instant.
    outcomes: list[RetrievalOutcome] = []
    for definition in selected:
        for axis in ClippingAxis:
            facts = tuple(fact for fact in definition.facts if scope.matches_facts(fact) and fact.clipping_axis is axis)
            if not facts:
                continue
            physical = native_window_envelope(start, end, facts)
            window = SeriesWindow(start=physical.start, end=physical.end)
            supported = tuple(fact.facts_id for fact in facts if fact_admissions[fact.facts_id].status == "supported")
            if supported:
                has_rows = any((definition.series_id, fid) in present_series_facts for fid in supported)
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            "compiled-query",
                            str(manifest.publisher_artifact.sha256),
                            definition.series_id,
                            *supported,
                            window.model_dump_json(),
                        ),
                        series_id=definition.series_id,
                        station_id=definition.station_id,
                        product_id=definition.product_id,
                        window=window,
                        status=OutcomeStatus.EMPTY if not has_rows else OutcomeStatus.SUCCESS,
                        facts_ids=supported,
                    )
                )
            unsupported = tuple(fact for fact in facts if fact_admissions[fact.facts_id].status == "unsupported")
            if unsupported:
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            "compiled-query-unsupported",
                            str(manifest.publisher_artifact.sha256),
                            definition.series_id,
                            *(fact.facts_id for fact in unsupported),
                            window.model_dump_json(),
                        ),
                        series_id=definition.series_id,
                        station_id=definition.station_id,
                        product_id=definition.product_id,
                        window=window,
                        status=OutcomeStatus.UNSUPPORTED,
                        facts_ids=tuple(fact.facts_id for fact in unsupported),
                        reason="; ".join(
                            dict.fromkeys(
                                fact_admissions[fact.facts_id].reason or "Physical admission is not established"
                                for fact in unsupported
                            )
                        ),
                    )
                )
    query_issues: list[Issue] = []
    finite_assessments: list[tuple[SeriesScope, SeriesWindow]] = []
    known_identities = {item.series_id: item for item in manifest.series}
    for station, product in request.pairs:
        if scope.restriction is RestrictionKind.EXPLICIT:
            local_ids = tuple(
                key
                for key in scope.series_ids
                if key not in known_identities
                or (known_identities[key].station_id == station and known_identities[key].product_id == product)
            )
            if scope.series_ids and not local_ids:
                continue
            pair_scope = _scope_for_pair(scope, str(request.provider_id), station, str(product)).model_copy(
                update={"series_ids": local_ids}
            )
            interval = _requested_interval(
                request.window,
                config.products[product].semantics,
                facts=tuple(
                    fact
                    for definition in selected
                    if definition.station_id == station and definition.product_id == product
                    for fact in definition.facts
                    if scope.matches_facts(fact)
                ),
            )
            finite_assessments.append((pair_scope, SeriesWindow(start=interval.start, end=interval.end)))
            continue
        if any(item.station_id == station and item.product_id == product for item in selected):
            continue
        window = SeriesWindow(start=start, end=end)
        complete = any(
            inventory.origin == "compiled"
            and inventory.completeness is InventoryCompleteness.COMPLETE
            and inventory.scope.restriction is RestrictionKind.ALL
            and (not inventory.scope.provider_ids or str(request.provider_id) in inventory.scope.provider_ids)
            and (not inventory.scope.station_ids or station in inventory.scope.station_ids)
            and (not inventory.scope.product_ids or product in inventory.scope.product_ids)
            and set(inventory.scope.predicates).issubset(scope.predicates)
            and (inventory.window is None or inventory.window.start <= start and inventory.window.end >= end)
            for inventory in manifest.inventories
        )
        reason = (
            "The certified local artifact inventory contains no matching source series"
            if complete
            else "The local artifact inventory cannot settle the requested source scope"
        )
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(
                    "compiled-query-scope",
                    str(manifest.publisher_artifact.sha256),
                    station,
                    str(product),
                    scope.model_dump_json(),
                    window.model_dump_json(),
                ),
                series_id=None,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.NO_MATCH if complete else OutcomeStatus.UNRESOLVED,
                reason=reason,
            )
        )
        query_issues.append(
            Issue(
                severity="warning",
                code="source.no_match" if complete else "source.inventory_unresolved",
                message=reason,
                details={"station_id": station, "product_id": str(product)},
                provider_id=request.provider_id,
            )
        )
    _finite_selector_assessments(
        request.provider_id,
        finite_assessments,
        known_identities,
        list(manifest.inventories),
        outcomes,
        query_issues,
    )
    selected_ids = {item.series_id for item in selected}
    # Compiled acquisitions support observations and empty answers independently
    # of inventory links. A local query assessment is not their replacement.
    outcomes.extend(
        item
        for item in manifest.outcomes
        if (item.station_id, ProductId(item.product_id)) in pair_order
        and (item.series_id is None or item.series_id in selected_ids)
        and (not item.facts_ids or not matching_facts or set(item.facts_ids).intersection(matching_facts))
        and _overlaps(
            item,
            _requested_interval(
                request.window,
                config.products[ProductId(item.product_id)].semantics,
                facts=tuple(
                    fact
                    for definition in selected
                    if definition.series_id == item.series_id
                    for fact in definition.facts
                    if scope.matches_facts(fact)
                ),
            ),
        )
    )
    return outcomes, query_issues, known_identities


def drive_store(
    request: ObservationRequest,
    config: ProviderConfig,
    store: StoreRoot,
    *,
    provenance: ObservationProvenance,
    receipts: ReceiptMode = ReceiptMode.OMIT,
    reader: StoreReader | None = None,
) -> _AssemblyResult:
    if not isinstance(receipts, ReceiptMode):
        raise TypeError("receipts must be ReceiptMode")
    scope = request.scope or SeriesScope(
        provider_ids=(str(request.provider_id),), station_ids=request.stations, product_ids=tuple(request.products)
    )
    from rivretrieve._internal.store.reader import require_readable_store

    require_readable_store(store)
    resolved = reader or StoreReader()
    status = resolved.status(store, request.provider_id)
    if not isinstance(status.manifest, StoreManifest):
        raise FatalContractError("Bulk retrieval requires a compiled store")
    manifest = status.manifest
    retired_products = sorted({item.product_id for item in manifest.series} - set(config.products))
    if retired_products:
        raise ObservationStoreRefusedError(
            StoreRefusal(
                StoreRefusalKind.INCOMPATIBLE,
                store,
                request.provider_id,
                f"compiled source products are no longer supported: {', '.join(retired_products)}",
            )
        )
    pair_order = {pair: idx for idx, pair in enumerate(request.pairs)}
    selected = tuple(
        sorted(
            (
                item
                for item in manifest.series
                if (item.station_id, ProductId(item.product_id)) in pair_order and scope.matches(item)
            ),
            key=lambda item: pair_order[(item.station_id, ProductId(item.product_id))],
        )
    )
    selected_facts = tuple(fact for definition in selected for fact in definition.facts if scope.matches_facts(fact))
    matching_facts = tuple(dict.fromkeys(fact.facts_id for fact in selected_facts))
    start = datetime.fromisoformat(request.window.start.isoformat())
    end = datetime.fromisoformat(request.window.end.isoformat())
    if selected:
        scan_window = native_window_envelope(start, end, selected_facts)
        read = resolved.query(
            StoreQuery(
                store,
                request.provider_id,
                request.stations,
                request.products,
                scan_window.start - windows._FETCH_WINDOW_PADDING,
                scan_window.end + windows._FETCH_WINDOW_PADDING,
                series_ids=tuple(item.series_id for item in selected),
                facts_ids=matching_facts,
            )
        )
        native = read.rows
        native_ann = read.annotations
        receipt_entries = () if receipts is ReceiptMode.OMIT else (encode_store_excerpt(read),)
    else:
        native = pl.DataFrame(schema=RowsSchema.polars_schema)
        native_ann = AnnotationBundle.empty()
        receipt_entries = ()
    converted, filtered_annotations = _convert_and_validate(native, native_ann, config, request.window, selected)
    outcomes, query_issues, known_identities = _build_compiled_store_outcomes(
        request,
        config,
        manifest,
        scope,
        selected,
        matching_facts,
        pair_order,
        converted.value,
        start,
        end,
    )
    held_evidence = resolved.evidence(store, request.provider_id)
    evidence, returned_series = _project_returned_evidence(
        request,
        scope,
        known_identities,
        manifest.inventories,
        tuple(outcomes),
        converted.issues + tuple(query_issues),
        (),
        held=held_evidence,
    )
    provenance = _provenance_with_calls(provenance, evidence.source_calls)
    provenance = provenance.model_copy(
        update={
            "source_vintage": manifest.source_vintage,
            "publisher_artifact_checksum": str(manifest.publisher_artifact.sha256),
            "publisher_artifact_checksums": tuple(str(item.sha256) for item in manifest.publisher_artifacts),
            "publisher_artifact_urls": tuple(item.url for item in manifest.publisher_artifacts),
        }
    )
    result_annotations = _narrow_series_tables(filtered_annotations, {item.series_id for item in returned_series})
    return assemble(
        converted.value,
        provenance,
        _public_issues(evidence.issues),
        Receipts(request.provider_id, receipt_entries),
        source_series=returned_series,
        inventories=evidence.inventories,
        outcomes=evidence.outcomes,
        supporting_outcomes=evidence.supporting_outcomes,
        scope=scope,
        annotations=result_annotations,
    )
