"""Accumulated store loading, reuse serving, held-success fallback, rolling retention, and publication."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime

from rivretrieve._internal.conversion import WindowFactPreparation
from rivretrieve._internal.coverage import (
    CoverageInterval,
    RequestedInterval,
    interval_envelope,
    remainder,
    served_coverage,
)
from rivretrieve._internal.driver import windows
from rivretrieve._internal.driver.acquisition import _PairRetrieval
from rivretrieve._internal.driver.ledger import _EvidenceLedger
from rivretrieve._internal.driver.provenance import _issue_with_acquisition_references
from rivretrieve._internal.driver.reuse import _held_outcomes, _issue_in_scope
from rivretrieve._internal.driver.windows import (
    _clip_native_with_annotations,
    _exclude_native_intervals_with_annotations,
    _merge_definitions,
)
from rivretrieve._internal.engine import ObservationRequest, ProviderConfig, RequestedWindow, Rows, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.observations import ObservationProvenance, ReceiptEntry, ReceiptMode
from rivretrieve._internal.physical_window import native_window_envelope
from rivretrieve._internal.primitives import CacheMode, ProductId, ProviderId
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    anti_join_native_with_annotations,
    concat_native_with_annotations,
    filter_native_with_annotations_by_expr,
    merge_series_tables,
)
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    RetrievalOutcome,
    SeriesScope,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.store import StoreQuery, StoreReader, StoreRoot
from rivretrieve._internal.store.accumulation import (
    StoreUpdate,
    SuccessfulReplacement,
    accumulate,
    evict_expired_retention,
    manifest_has_expired_retention,
)
from rivretrieve._internal.store.authority import CurrentEvidence
from rivretrieve._internal.store.receipts import encode_store_excerpt
from rivretrieve._internal.store.validation import AccumulatedStoreManifest
from rivretrieve._internal.time_axis import TimeAxis, axis_time_expression


@dataclass(frozen=True, slots=True)
class _StoreContext:
    reader: StoreReader
    manifest: AccumulatedStoreManifest | None
    held_evidence: CurrentEvidence | None
    retention_cutoff: datetime | None


def _load_store_state(
    request: ObservationRequest,
    config: ProviderConfig,
    provenance: ObservationProvenance,
    *,
    cache: CacheMode,
    store: StoreRoot | None,
    reader: StoreReader | None,
) -> _StoreContext:
    resolved_reader = reader or StoreReader()
    manifest: AccumulatedStoreManifest | None = None
    held_evidence: CurrentEvidence | None = None
    retention_cutoff: datetime | None = None
    if cache != "bypass" and config.cache is not None and config.cache.max_retention is not None:
        reference_now = provenance.requested_at
        if reference_now is None:
            from rivretrieve._internal.transport import _SystemClock

            reference_now = _SystemClock().utcnow()
        if reference_now.tzinfo is None:
            raise FatalContractError("Retention evaluation requires a timezone-aware requested_at instant")
        retention_cutoff = reference_now.astimezone(UTC) - config.cache.max_retention
    if cache != "bypass":
        assert store is not None
        from rivretrieve._internal.store.reader import require_readable_store

        require_readable_store(store)
        held = resolved_reader.status(store, request.provider_id).manifest
        if held is not None:
            if not isinstance(held, AccumulatedStoreManifest):
                raise FatalContractError("Live retrieval requires an accumulated store")
            if retention_cutoff is not None and manifest_has_expired_retention(held, retention_cutoff):
                evict_expired_retention(store, request.provider_id, cutoff=retention_cutoff)
                resolved_reader.invalidate()
                held = resolved_reader.status(store, request.provider_id).manifest
                assert isinstance(held, AccumulatedStoreManifest)
            manifest = held
            held_evidence = resolved_reader.evidence(store, request.provider_id)
    return _StoreContext(
        reader=resolved_reader,
        manifest=manifest,
        held_evidence=held_evidence,
        retention_cutoff=retention_cutoff,
    )


def _serve_reused_pair(
    plan: _PairRetrieval,
    *,
    provider_id: ProviderId,
    store: StoreRoot | None,
    manifest: AccumulatedStoreManifest,
    reader: StoreReader,
    receipts: ReceiptMode,
    ledger: _EvidenceLedger,
    served: list[CoverageInterval],
    result_parts: list[tuple[Rows, AnnotationBundle]],
    receipt_entries: list[ReceiptEntry],
) -> None:
    reuse = plan.reuse
    assert reuse is not None
    station, product = plan.station, plan.product
    pair_scope, interval, window = plan.scope, plan.interval, plan.window
    members = reuse.series
    referenced = {key for item in reuse.inventories for key in item.members}
    acquired_members = tuple(item for item in manifest.series if item.series_id in referenced)
    ledger.record_definitions(acquired_members)
    ledger.record_inventories(reuse.inventories)
    snapshot = reuse.inventories[0]
    ids = tuple(item.series_id for item in members)
    matching_facts = tuple(fact.facts_id for item in members for fact in item.facts if pair_scope.matches_facts(fact))
    if not ids:
        reason = "The retained source inventory contains no matching series"
        ledger.record_outcome(
            RetrievalOutcome(
                outcome_id=stable_id(
                    snapshot.snapshot_id, pair_scope.model_dump_json(), window.model_dump_json(), "no_match"
                ),
                series_id=None,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.NO_MATCH,
                reason=reason,
            )
        )
        ledger.all_issues.append(
            Issue(
                severity="warning",
                code="source.no_match",
                message=reason,
                details={"station_id": station, "product_id": str(product)},
                provider_id=provider_id,
            )
        )
    ledger.record_outcomes(_held_outcomes(manifest, station, str(product), ids, matching_facts, interval))
    ledger.all_issues.extend(
        issue
        for issue in manifest.issues
        if _issue_in_scope(
            issue,
            station,
            str(product),
            ids,
            interval=interval,
            outcomes=manifest.outcomes,
            resolved_scope=pair_scope,
            facts_ids=matching_facts,
        )
    )
    for key in ids:
        served.extend(
            replace(item, facts_ids=tuple(fact for fact in item.facts_ids if fact in matching_facts))
            for axis in TimeAxis
            for item in served_coverage(manifest.coverage, key, interval_envelope(interval, axis))
            if set(item.facts_ids).intersection(matching_facts)
        )
    if ids:
        assert store is not None
        rows_read = reader.query(
            StoreQuery(
                store,
                provider_id,
                (station,),
                (product,),
                interval.start,
                interval.end,
                series_ids=ids,
                facts_ids=matching_facts,
            )
        )
        result_parts.append((rows_read.rows, rows_read.annotations))
        if receipts is ReceiptMode.INCLUDE:
            receipt_entries.append(encode_store_excerpt(rows_read))


def _retain_held_successes(
    *,
    cache: CacheMode,
    manifest: AccumulatedStoreManifest | None,
    store: StoreRoot | None,
    reader: StoreReader,
    provider_id: ProviderId,
    requested_window: RequestedWindow,
    request_prep: WindowFactPreparation,
    receipts: ReceiptMode,
    ledger: _EvidenceLedger,
    served: list[CoverageInterval],
    result_parts: list[tuple[Rows, AnnotationBundle]],
    receipt_entries: list[ReceiptEntry],
    held_scope: SeriesScope,
    held_interval: RequestedInterval,
    held_station: str,
    held_product: ProductId,
    target_ids: tuple[str, ...] = (),
    failed_facts: tuple[str, ...] = (),
) -> None:
    if cache == "bypass" or manifest is None or store is None:
        return
    held_series = tuple(
        item
        for item in manifest.series
        if held_scope.matches(item) and (not target_ids or item.series_id in target_ids)
    )
    ids = tuple(item.series_id for item in held_series)
    fact_ids = tuple(
        fact.facts_id
        for item in held_series
        for fact in item.facts
        if held_scope.matches_facts(fact) and (not failed_facts or fact.facts_id in failed_facts)
    )
    coverage = tuple(
        replace(item, interval=remaining, facts_ids=(fact_id,))
        for key in ids
        for axis in TimeAxis
        for item in served_coverage(manifest.coverage, key, interval_envelope(held_interval, axis))
        for fact_id in item.facts_ids
        if fact_id in fact_ids
        for remaining in remainder(
            item.interval,
            tuple(
                previous.interval
                for previous in served
                if previous.series_id == item.series_id
                and fact_id in previous.facts_ids
                and previous.interval.axis is item.interval.axis
            ),
        )
    )
    if not coverage:
        return
    held_read = reader.query(
        StoreQuery(
            store,
            provider_id,
            (held_station,),
            (held_product,),
            interval_envelope(held_interval, TimeAxis.NATIVE).start,
            interval_envelope(held_interval, TimeAxis.NATIVE).end,
            series_ids=ids,
            facts_ids=fact_ids,
        )
    )
    held_rows, held_ann = filter_native_with_annotations_by_expr(
        held_read.rows,
        held_read.annotations,
        axis_time_expression(held_interval.axis).is_between(held_interval.start, held_interval.end),
        allowed_series_ids=set(ids),
    )
    held_rows, held_ann = _exclude_native_intervals_with_annotations(
        held_rows,
        held_ann,
        held_series,
        tuple((item.series_id, item.facts_ids, item.interval) for item in served),
    )
    held_rows, held_ann = _clip_native_with_annotations(
        held_rows, held_ann, held_series, requested_window, preparation=request_prep
    )
    result_parts.append((held_rows, held_ann))
    ledger.record_definitions(held_series)
    selected_snapshots = tuple(item for item in manifest.inventories if set(item.members).intersection(ids))
    referenced_ids = {key for item in selected_snapshots for key in item.members}
    ledger.record_definitions(tuple(item for item in manifest.series if item.series_id in referenced_ids))
    ledger.record_inventories(selected_snapshots, prepend=True)
    ledger.record_outcomes(_held_outcomes(manifest, held_station, str(held_product), ids, fact_ids, held_interval))
    served.extend(coverage)
    ledger.all_issues.extend(
        issue
        for issue in manifest.issues
        if _issue_in_scope(
            issue,
            held_station,
            str(held_product),
            ids,
            interval=held_interval,
            outcomes=manifest.outcomes,
            resolved_scope=held_scope,
            facts_ids=fact_ids,
        )
    )
    if receipts is ReceiptMode.INCLUDE:
        receipt_entries.append(encode_store_excerpt(held_read))


def _merge_rolling_snapshot_rows(
    combined: Rows,
    combined_ann: AnnotationBundle,
    *,
    request: ObservationRequest,
    scope: SeriesScope,
    requested_pairs: frozenset[tuple[str, ProductId]],
    manifest: AccumulatedStoreManifest | None,
    store: StoreRoot | None,
    reader: StoreReader,
    request_prep: WindowFactPreparation,
    receipts: ReceiptMode,
    ledger: _EvidenceLedger,
    receipt_entries: list[ReceiptEntry],
) -> tuple[Rows, AnnotationBundle]:
    # A rolling publication establishes only its explicit observation keys.
    # Preserve older snapshot rows absent from the new publication, without
    # presenting their dates as reusable interval coverage.
    if manifest is None or store is None:
        return combined, combined_ann
    snapshot_ids = {
        item.series_id
        for item in manifest.outcomes
        if item.coverage == "observations" and item.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
    }
    held_series = tuple(
        item
        for item in manifest.series
        if item.series_id in snapshot_ids
        and (item.station_id, ProductId(item.product_id)) in requested_pairs
        and scope.matches(item)
    )
    if not held_series:
        return combined, combined_ann
    ledger.record_definitions(held_series)
    held_facts = tuple(fact for item in held_series for fact in item.facts if scope.matches_facts(fact))
    held_scan = native_window_envelope(
        datetime.fromisoformat(request.window.start.isoformat()),
        datetime.fromisoformat(request.window.end.isoformat()),
        held_facts,
    )
    held_read = reader.query(
        StoreQuery(
            store,
            request.provider_id,
            request.stations,
            request.products,
            held_scan.start - windows._FETCH_WINDOW_PADDING,
            held_scan.end + windows._FETCH_WINDOW_PADDING,
            series_ids=tuple(item.series_id for item in held_series),
            facts_ids=tuple(dict.fromkeys(fact.facts_id for fact in held_facts)),
        )
    )
    held_rows, held_ann = _clip_native_with_annotations(
        held_read.rows, held_read.annotations, held_series, request.window, preparation=request_prep
    )
    held_rows, held_ann = anti_join_native_with_annotations(held_rows, held_ann, combined)
    combined, combined_ann = concat_native_with_annotations(
        [(combined, combined_ann), (held_rows, held_ann)],
        empty_schema=RowsSchema.polars_schema,
        series_conflict="prefer_last",
    )
    held_keys = set(held_rows.select("series_id", "facts_id", "time", "time_zone").iter_rows())
    # Outcomes remain immutable acquisition evidence in the store. The
    # last acquired reference owns a currently held observation key.
    attributed: set[tuple[str, str, datetime, str]] = set()
    for item in reversed(manifest.outcomes):
        if item.series_id is None or item.coverage != "observations":
            continue
        keys = tuple(
            key
            for key in item.observation_keys
            if (item.series_id, *key) in held_keys and (item.series_id, *key) not in attributed
        )
        if not keys:
            continue
        attributed.update((item.series_id, *key) for key in keys)
        ledger.record_outcome(item)
    if receipts is ReceiptMode.INCLUDE and not held_rows.is_empty():
        receipt_entries.append(encode_store_excerpt(held_read))
    return combined, combined_ann


def _publish_accumulated_store(
    *,
    request: ObservationRequest,
    store: StoreRoot,
    reader: StoreReader,
    retention_cutoff: datetime | None,
    plans: list[_PairRetrieval],
    ledger: _EvidenceLedger,
    pending: list[SuccessfulReplacement],
    acquired_calls: tuple[dict[str, object], ...],
    held_evidence: CurrentEvidence | None,
    available_definitions: dict[str, SourceSeries],
    retained_outcomes: tuple[RetrievalOutcome, ...],
) -> tuple[CurrentEvidence | None, tuple[RetrievalOutcome, ...], list[Issue]]:
    published = accumulate(
        store,
        request.provider_id,
        StoreUpdate(
            tuple(ledger.fresh_definitions.values()),
            tuple(ledger.fresh_inventories),
            tuple(ledger.fresh_outcomes),
            tuple(pending),
            tuple(
                _issue_with_acquisition_references(issue, ledger.issue_acquisitions[id(issue)])
                if id(issue) in ledger.issue_acquisitions
                else issue
                for issue in ledger.all_issues
                # Public source diagnostics remain intact. Only admitted
                # outcomes can authorize a stored active diagnostic.
                if (issue.details or {}).get("outcome_id") not in ledger.unadmitted_outcome_ids
            ),
            acquired_calls,
            supporting_outcomes=tuple(ledger.supporting_outcomes),
            series_annotations=tuple(
                merge_series_tables(
                    [table for item in pending for table in item.annotations.series_tables.values()],
                    conflict="prefer_last",
                ).values()
            ),
        ),
    )
    reader.invalidate()
    if retention_cutoff is not None and manifest_has_expired_retention(published, retention_cutoff):
        evicted = evict_expired_retention(store, request.provider_id, cutoff=retention_cutoff)
        if evicted is not None:
            published = evicted
        reader.invalidate()
    prior_diagnostics = (
        {
            item.outcome_id
            for item in held_evidence.outcomes
            if item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
        }
        if held_evidence is not None
        else set()
    )
    all_issues = ledger.all_issues
    if prior_diagnostics:
        assert held_evidence is not None
        # Publication owns successful supersession. A rolling acquisition
        # does not settle an earlier failed interval merely by returning keys.
        # Inspect the new generation rather than reproduce that authority.
        current = reader.evidence(store, request.provider_id)
        selected_successes = {
            item.outcome_id for item in retained_outcomes if item.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
        }
        original_notes = tuple(
            issue
            for issue in held_evidence.issues
            if (issue.details or {}).get("outcome_id") in selected_successes
            and any(
                (note.details or {}).get("original_outcome_id")
                == (issue.details or {}).get("original_outcome_id", (issue.details or {}).get("outcome_id"))
                and (note.provider_id, note.code, note.severity, note.message)
                == (issue.provider_id, issue.code, issue.severity, issue.message)
                and all(
                    (note.details or {}).get(key) == value
                    for key, value in (issue.details or {}).items()
                    if key not in {"outcome_id", "original_outcome_id", "window", "facts_ids"}
                )
                for note in current.issues
            )
        )
        # Current authority retires diagnoses. Explicit fragment lineage can
        # still support the unchanged note on a selected original acquisition.
        held_evidence = replace(held_evidence, issues=(*current.issues, *original_notes))
        _merge_definitions(available_definitions, published.series)
        current_scopes = tuple(
            (
                plan,
                tuple(definition.series_id for definition in published.series if plan.scope.matches(definition)),
                tuple(
                    fact.facts_id
                    for definition in published.series
                    if plan.scope.matches(definition)
                    for fact in definition.facts
                    if plan.scope.matches_facts(fact)
                ),
            )
            for plan in plans
        )
        applicable = tuple(
            item
            for plan, identities, facts in current_scopes
            for item in _held_outcomes(published, plan.station, str(plan.product), identities, facts, plan.interval)
            if item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
        )
        retained_outcomes = tuple(item for item in retained_outcomes if item.outcome_id not in prior_diagnostics)
        retained_outcomes = (*retained_outcomes, *applicable)
        all_issues = [
            issue
            for issue in current.issues
            if any(
                _issue_in_scope(
                    issue,
                    plan.station,
                    str(plan.product),
                    identities,
                    interval=plan.interval,
                    outcomes=current.outcomes,
                    resolved_scope=plan.scope,
                    facts_ids=facts,
                )
                for plan, identities, facts in current_scopes
            )
        ] + [issue for issue in all_issues if (issue.details or {}).get("outcome_id") in ledger.unadmitted_outcome_ids]
    return held_evidence, retained_outcomes, all_issues
