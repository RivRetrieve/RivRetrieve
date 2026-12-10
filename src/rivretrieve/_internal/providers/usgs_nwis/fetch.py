"""Acquire exact USGS Water Data pages and transaction-bounded inventory evidence.

Contributed by: Thiago von Däniken
"""

from __future__ import annotations

import math
import threading
from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit  # noqa: TID251 - URL validation only; no network access
from uuid import uuid4

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    SourceCoordinates,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.page_acquisition import PageAcquisition
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.usgs_nwis.config import (
    UsgsNwisBatchCoordinates,
    UsgsNwisSourceCoordinates,
)
from rivretrieve._internal.providers.usgs_nwis.parse import interpret_batch_page, interpret_page
from rivretrieve._internal.request_planning import (
    BatchPageStep,
    BatchPaginationSpec,
    BatchSelector,
    ChainFinalization,
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PaginationStopPolicy,
    PlannedLookup,
    PlannedObservationRequest,
    effective_service_policy,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    RequestedSelector,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
)
from rivretrieve._internal.time_axis import TimeAxis
from rivretrieve._internal.transport import (
    HttpMethod,
    RedirectPolicy,
    Transport,
    TransportRequest,
)

_BASE_URL = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/"
_PAGE_LIMIT = 50_000
_DEFAULT_BATCH_SIZE = 50
_MAX_URL_LENGTH = 2000


@dataclass(frozen=True, slots=True)
class _SlotSpec:
    slot_key: tuple[str, ProductId, int]
    station: str
    product: ProductId
    local_scope: SeriesScope
    window: SeriesWindow
    endpoint: str
    empty_selectors: bool


@dataclass(slots=True)
class _ChainTarget:
    slot_key: tuple[str, ProductId, int]
    need: ConsumerNeed
    location: str
    rendered: RenderedWindow
    acquisition_window: FetchWindow
    window: SeriesWindow
    selector: str | None
    selected: tuple[SourceSeries, ...]
    identity_scope: SeriesScope
    members: dict[str, SourceSeries] = field(default_factory=dict)
    observed_ids: set[str] = field(default_factory=set)
    target_errors: list[str] = field(default_factory=list)
    failed_series_ids: set[str] = field(default_factory=set)
    series_failure_reasons: list[str] = field(default_factory=list)
    unsupported_ids: set[str] = field(default_factory=set)
    seen_observations: set[tuple[str, datetime]] = field(default_factory=set)


@dataclass(slots=True)
class _ChainResult:
    members: dict[str, SourceSeries]
    transaction_errors: list[str]
    calls: tuple[str, ...]
    retrieved_at: datetime | None


@dataclass(slots=True)
class _UsgsChainState:
    targets: tuple[_ChainTarget, ...]
    initial: TransportRequest
    is_batch: bool
    lock: threading.Lock
    slot_results: dict[tuple[str, ProductId, int], list[_ChainResult]]


def _estimated_rows(endpoint: str, acquisition_window: FetchWindow) -> int:
    start_dt = datetime.fromisoformat(acquisition_window.start.isoformat())
    end_dt = datetime.fromisoformat(acquisition_window.end.isoformat())
    span_seconds = max(0.0, (end_dt - start_dt).total_seconds())
    span_days = max(1, math.ceil(span_seconds / 86400))
    if endpoint == "daily":
        return max(1, int(1.5 * span_days))
    return max(1, 96 * span_days)


def _pack_row_budgeted_batches(
    items: list[_ChainTarget],
    *,
    batch_size: int,
    row_budget: int,
    rendered: RenderedWindow,
    endpoint: Literal["daily", "continuous"],
    parameter_code: str,
    statistic_code: str | None,
    page_limit: int,
) -> list[tuple[_ChainTarget, ...]]:
    row_chunks: list[list[_ChainTarget]] = []
    current_chunk: list[_ChainTarget] = []
    current_rows = 0
    seen_locations: set[str] = set()
    for item in items:
        est = _estimated_rows(endpoint, item.acquisition_window)
        duplicate_loc = item.location in seen_locations
        if current_chunk and (duplicate_loc or current_rows + est > row_budget):
            row_chunks.append(current_chunk)
            current_chunk = [item]
            current_rows = est
            seen_locations = {item.location}
        else:
            current_chunk.append(item)
            current_rows += est
            seen_locations.add(item.location)
    if current_chunk:
        row_chunks.append(current_chunk)

    selector = BatchSelector(max_items=batch_size, max_url_length=_MAX_URL_LENGTH)

    def _estimate_url(candidate: tuple[_ChainTarget, ...]) -> int:
        if len(candidate) == 1:
            coords: UsgsNwisSourceCoordinates | UsgsNwisBatchCoordinates = UsgsNwisSourceCoordinates(
                endpoint=endpoint,
                parameter_code=parameter_code,
                statistic_code=statistic_code,
                monitoring_location_id=candidate[0].location,
            )
        else:
            coords = UsgsNwisBatchCoordinates(
                endpoint=endpoint,
                parameter_code=parameter_code,
                statistic_code=statistic_code,
                monitoring_locations=tuple((t.need.station, t.location) for t in candidate),
            )
        req = _request(coords, rendered, None, limit=page_limit)
        query = urlencode(req.params or {})
        return len(req.url) + (1 + len(query) if query else 0)

    packed: list[tuple[_ChainTarget, ...]] = []
    for chunk in row_chunks:
        packed.extend(selector.pack_batches(chunk, estimate_url_length=_estimate_url))
    return packed


class UsgsNwisRequestPlanner:
    """Plan row-budgeted multi-station and paginated USGS Water Data requests."""

    def __init__(self, monitoring_locations: Mapping[str, str]) -> None:
        self._monitoring_locations = dict(monitoring_locations)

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
        if not needs:
            return ObservationPlan()

        policy = effective_service_policy("usgs_nwis.waterdata")
        batch_size = (
            policy.batch_size if (policy is not None and policy.batch_size is not None) else _DEFAULT_BATCH_SIZE
        )
        page_limit = (
            min(policy.page_size, _PAGE_LIMIT) if (policy is not None and policy.page_size is not None) else _PAGE_LIMIT
        )
        row_budget = max(1, int(0.8 * page_limit))

        lock = threading.Lock()
        slot_results: dict[tuple[str, ProductId, int], list[_ChainResult]] = {}
        slot_specs: list[_SlotSpec] = []
        batch_buckets: dict[
            tuple[Literal["daily", "continuous"], str, str | None, str, str | None, TimeAxis], list[_ChainTarget]
        ] = {}
        singleton_targets: list[_ChainTarget] = []

        for need in needs:
            station = need.station
            product = need.product
            try:
                location = self._monitoring_locations[station]
            except KeyError as error:
                raise FatalContractError(f"No acquired USGS monitoring location identity for {station}") from error
            base_coords = _coordinates(product, config)
            if not need.rendered:
                raise FatalContractError("USGS acquisition requires at least one rendered request window")
            acquisition_axis = TimeAxis.UTC if base_coords.endpoint == "continuous" else TimeAxis.NATIVE
            local_scope = need.scope.model_copy(update={"station_ids": (station,), "product_ids": (str(product),)})
            known = tuple(item for item in need.known_series if local_scope.matches(item))

            if local_scope.restriction is RestrictionKind.EXPLICIT:
                selectors: tuple[str | None, ...] = tuple(
                    sorted(
                        {item.identity.published_id for item in known if item.identity.published_id is not None}
                        | set(local_scope.variants)
                    )
                )
            else:
                selectors = (None,)

            for rendered_idx, rendered in enumerate(need.rendered):
                if rendered.bounds is None and len(need.rendered) != 1:
                    raise FatalContractError("USGS capped spans require engine-established bounds")
                acquisition_window = rendered.bounds or need.fetch_window
                series_window = SeriesWindow(
                    start=datetime.fromisoformat(acquisition_window.start.isoformat()),
                    end=datetime.fromisoformat(acquisition_window.end.isoformat()),
                    axis=acquisition_axis,
                )
                slot_key = (station, product, rendered_idx)
                slot_specs.append(
                    _SlotSpec(
                        slot_key=slot_key,
                        station=station,
                        product=product,
                        local_scope=local_scope,
                        window=series_window,
                        endpoint=base_coords.endpoint,
                        empty_selectors=(len(selectors) == 0),
                    )
                )
                slot_results[slot_key] = []
                for selector in selectors:
                    request_scope = (
                        local_scope
                        if selector is None
                        else local_scope.model_copy(
                            update={"restriction": RestrictionKind.EXPLICIT, "variants": (selector,), "series_ids": ()}
                        )
                    )
                    selected = tuple(
                        item for item in known if selector is None or item.identity.published_id == selector
                    )
                    target = _ChainTarget(
                        slot_key=slot_key,
                        need=replace(need, scope=request_scope, known_series=selected, fetch_window=acquisition_window),
                        location=location,
                        rendered=rendered,
                        acquisition_window=acquisition_window,
                        window=series_window,
                        selector=selector,
                        selected=selected,
                        identity_scope=request_scope.model_copy(update={"predicates": ()}),
                        members={item.series_id: item for item in selected},
                    )
                    if selector is None and local_scope.restriction is RestrictionKind.ALL:
                        group_key = (
                            base_coords.endpoint,
                            base_coords.parameter_code,
                            base_coords.statistic_code,
                            rendered.start,
                            rendered.stop,
                            acquisition_axis,
                        )
                        batch_buckets.setdefault(group_key, []).append(target)
                    else:
                        singleton_targets.append(target)

        planned_batches: list[tuple[_ChainTarget, ...]] = [(target,) for target in singleton_targets]
        for (endpoint, param_code, stat_code, _r_start, _r_stop, _axis), bucket_items in batch_buckets.items():
            planned_batches.extend(
                _pack_row_budgeted_batches(
                    bucket_items,
                    batch_size=batch_size,
                    row_budget=row_budget,
                    rendered=bucket_items[0].rendered,
                    endpoint=endpoint,
                    parameter_code=param_code,
                    statistic_code=stat_code,
                    page_limit=page_limit,
                )
            )

        requests: list[PlannedObservationRequest] = []
        for batch in planned_batches:
            first = batch[0]
            base_coords = _coordinates(first.need.product, config)
            if len(batch) == 1:
                req_coords: UsgsNwisSourceCoordinates | UsgsNwisBatchCoordinates = replace(
                    base_coords, monitoring_location_id=first.location
                )
            else:
                req_coords = UsgsNwisBatchCoordinates(
                    endpoint=base_coords.endpoint,
                    parameter_code=base_coords.parameter_code,
                    statistic_code=base_coords.statistic_code,
                    monitoring_locations=tuple((t.need.station, t.location) for t in batch),
                )
            initial = _request(req_coords, first.rendered, first.selector, limit=page_limit)
            merged_fetch_window = _make_fetch_window(
                min(t.acquisition_window.start for t in batch),
                max(t.acquisition_window.end for t in batch),
            )

            def _init_chain(
                consumers: tuple[ConsumerNeed, ...],
                cfg: ProviderConfig,
                *,
                _batch: tuple[_ChainTarget, ...] = batch,
                _initial: TransportRequest = initial,
                _lock: threading.Lock = lock,
                _slot_results: dict[tuple[str, ProductId, int], list[_ChainResult]] = slot_results,
            ) -> _UsgsChainState:
                del consumers, cfg
                targets = tuple(
                    _ChainTarget(
                        slot_key=t.slot_key,
                        need=t.need,
                        location=t.location,
                        rendered=t.rendered,
                        acquisition_window=t.acquisition_window,
                        window=t.window,
                        selector=t.selector,
                        selected=t.selected,
                        identity_scope=t.identity_scope,
                        members={item.series_id: item for item in t.selected},
                    )
                    for t in _batch
                )
                return _UsgsChainState(
                    targets=targets,
                    initial=_initial,
                    is_batch=(len(targets) > 1),
                    lock=_lock,
                    slot_results=_slot_results,
                )

            def _step_chain(
                state_obj: object,
                payload: Payload,
                consumers: tuple[ConsumerNeed, ...],
                cfg: ProviderConfig,
            ) -> BatchPageStep:
                del consumers
                assert isinstance(state_obj, _UsgsChainState)
                target_by_pair = {(t.need.station, t.need.product): t for t in state_obj.targets}

                if not state_obj.is_batch:
                    interpreted = interpret_page(payload, cfg)
                    pair_results = {
                        (state_obj.targets[0].need.station, state_obj.targets[0].need.product): (
                            interpreted.parsed,
                            interpreted.observation_keys,
                        )
                    }
                    document_error = interpreted.document_error
                    links_error = interpreted.links_error
                    next_href = interpreted.next_href
                    unattributable_error = False
                else:
                    pair_payloads = {
                        (t.need.station, t.need.product): replace(
                            payload,
                            station_products=((t.need.station, t.need.product),),
                            fetch_window=t.acquisition_window,
                            scope=t.need.scope,
                            known_series=tuple(t.members.values()) or t.selected,
                        )
                        for t in state_obj.targets
                    }
                    batch_interp = interpret_batch_page(payload, pair_payloads, cfg)
                    pair_results = {
                        pair_key: (
                            batch_interp.interpretations[pair_key],
                            batch_interp.observation_keys_by_pair[pair_key],
                        )
                        for pair_key in pair_payloads
                    }
                    document_error = batch_interp.document_error
                    links_error = batch_interp.links_error
                    next_href = batch_interp.next_href
                    unattributable_error = batch_interp.unattributable_error

                interpretations = {pair_key: pair_parsed for pair_key, (pair_parsed, _keys) in pair_results.items()}

                for pair_key, (parsed, _keys) in pair_results.items():
                    t = target_by_pair[pair_key]
                    for definition in parsed.series:
                        if definition.series_id in t.observed_ids:
                            previous = t.members[definition.series_id]
                            facts = {item.facts_id: item for item in previous.facts}
                            for item in definition.facts:
                                if item.facts_id in facts and facts[item.facts_id] != item:
                                    raise FatalContractError("USGS physical fact identity changes between pages")
                                facts[item.facts_id] = item
                            definition = definition.model_copy(update={"facts": tuple(facts.values())})
                        t.members[definition.series_id] = definition
                        t.observed_ids.add(definition.series_id)
                    requested_ids = {item.series_id for item in parsed.series if t.identity_scope.matches(item)}
                    requested_ids.update(item.series_id for item in t.selected)
                    for outcome in parsed.outcomes:
                        if outcome.status not in (
                            OutcomeStatus.FAILED,
                            OutcomeStatus.UNSUPPORTED,
                            OutcomeStatus.UNRESOLVED,
                        ):
                            continue
                        if (
                            unattributable_error
                            or outcome.series_id is None
                            or (t.selector is not None and outcome.series_id not in requested_ids)
                        ):
                            t.target_errors.append(
                                "An observation page contains an unattributable or out-of-scope source failure"
                            )
                        else:
                            t.failed_series_ids.add(outcome.series_id)
                            t.series_failure_reasons.append(outcome.reason or "Identified source series is unsupported")

                def _targets_issues(reason_text: str) -> tuple[Issue, ...]:
                    return tuple(
                        _issue(t.need.station, t.need.product, reason_text, failed_id)
                        for t in state_obj.targets
                        for failed_id in (tuple(t.members) or (None,))
                    )

                if document_error is not None:
                    return BatchPageStep(
                        interpretations=interpretations,
                        stop_reason=document_error,
                        issues=_targets_issues(document_error),
                    )

                if unattributable_error:
                    reason = "An observation page contains an unattributable source failure"
                    return BatchPageStep(
                        interpretations=interpretations,
                        stop_reason=reason,
                        issues=_targets_issues(reason),
                    )

                step_issues: list[Issue] = []
                duplicate_reason = "USGS cursor chain repeats a logical series/time observation"
                any_repeated = False
                for pair_key, (_parsed, obs_keys) in pair_results.items():
                    t = target_by_pair[pair_key]
                    repeated = {key[0] for key in obs_keys if key in t.seen_observations}
                    t.seen_observations.update(obs_keys)
                    if repeated:
                        any_repeated = True
                        t.unsupported_ids.update(repeated)
                        t.target_errors.append(duplicate_reason)
                        for failed_id in tuple(t.members) or (None,):
                            step_issues.append(_issue(t.need.station, t.need.product, duplicate_reason, failed_id))
                if any_repeated and all(t.target_errors for t in state_obj.targets):
                    return BatchPageStep(
                        interpretations=interpretations,
                        stop_reason=duplicate_reason,
                        issues=tuple(step_issues),
                    )

                if links_error is not None:
                    return BatchPageStep(
                        interpretations=interpretations,
                        stop_reason=links_error,
                        issues=(*step_issues, *_targets_issues(links_error)),
                    )

                if next_href is None:
                    return BatchPageStep(interpretations=interpretations, issues=tuple(step_issues))

                try:
                    next_request, cursor_key = _next_request_from_href(next_href, state_obj.initial)
                except ValueError as error:
                    reason = str(error)
                    return BatchPageStep(
                        interpretations=interpretations,
                        stop_reason=reason,
                        issues=(*step_issues, *_targets_issues(reason)),
                    )
                return BatchPageStep(
                    interpretations=interpretations,
                    next_request=next_request,
                    cursor_key=cursor_key,
                    issues=tuple(step_issues),
                )

            def _finalize_chain(
                state_obj: object,
                page_acq: PageAcquisition,
                consumers: tuple[ConsumerNeed, ...],
                cfg: ProviderConfig,
            ) -> ChainFinalization:
                del consumers, cfg
                assert isinstance(state_obj, _UsgsChainState)
                chain_series: list[SourceSeries] = []
                chain_outcomes: list[RetrievalOutcome] = []
                sanitize_pairs: set[tuple[str, ProductId]] = set()
                sanitize_series_ids: set[str] = set()
                failed_pairs = {(fr.series.station_id, str(fr.series.product_id)) for fr in page_acq.failed_requests}
                target_calls = page_acq.calls
                retrieved_at = page_acq.retrieved_at

                for t in state_obj.targets:
                    transaction_errors: list[str] = []
                    chain_series.extend(t.members.values())
                    pair_failed = (t.need.station, str(t.need.product)) in failed_pairs
                    if page_acq.stop_reason is not None:
                        t.target_errors.append(page_acq.stop_reason)
                    if t.selector is not None and not t.members and not t.target_errors and not pair_failed:
                        t.target_errors.append(
                            "An empty selected response does not establish the requested source identity"
                        )
                    if t.failed_series_ids:
                        sanitize_series_ids.update(t.failed_series_ids)
                        transaction_errors.extend(dict.fromkeys(t.series_failure_reasons))
                    if pair_failed:
                        if t.target_errors:
                            transaction_errors.append("; ".join(dict.fromkeys(t.target_errors)))
                        elif page_acq.stop_reason is not None:
                            transaction_errors.append(page_acq.stop_reason)
                    elif t.target_errors:
                        sanitize_pairs.add((t.need.station, t.need.product))
                        reason = "; ".join(dict.fromkeys(t.target_errors))
                        transaction_errors.append(reason)
                        for definition in t.members.values():
                            if definition.series_id in t.failed_series_ids and (
                                definition.identity.published_id not in t.unsupported_ids
                            ):
                                continue
                            chain_outcomes.append(
                                _outcome(
                                    definition,
                                    t.need.station,
                                    t.need.product,
                                    t.window,
                                    OutcomeStatus.UNSUPPORTED
                                    if definition.identity.published_id in t.unsupported_ids
                                    else OutcomeStatus.UNRESOLVED,
                                    reason,
                                    retrieved_at,
                                    calls=target_calls,
                                )
                            )
                        if not t.members:
                            chain_outcomes.append(
                                _outcome(
                                    None,
                                    t.need.station,
                                    t.need.product,
                                    t.window,
                                    OutcomeStatus.UNRESOLVED,
                                    reason,
                                    retrieved_at,
                                    calls=target_calls,
                                ).model_copy(
                                    update={
                                        "requested_selector": RequestedSelector(kind="variant", value=t.selector)
                                        if t.selector
                                        else None
                                    }
                                )
                            )
                    else:
                        for definition in t.members.values():
                            if definition.series_id not in t.observed_ids:
                                chain_outcomes.append(
                                    _outcome(
                                        definition,
                                        t.need.station,
                                        t.need.product,
                                        t.window,
                                        OutcomeStatus.EMPTY,
                                        None,
                                        retrieved_at,
                                        calls=target_calls,
                                    )
                                )
                    with state_obj.lock:
                        state_obj.slot_results[t.slot_key].append(
                            _ChainResult(
                                members=dict(t.members),
                                transaction_errors=transaction_errors,
                                calls=target_calls,
                                retrieved_at=retrieved_at,
                            )
                        )
                return ChainFinalization(
                    series=tuple(chain_series),
                    outcomes=tuple(chain_outcomes),
                    suppress_default_unresolved=True,
                    sanitize_pairs=frozenset(sanitize_pairs),
                    sanitize_series_ids=frozenset(sanitize_series_ids),
                )

            def _failure_targets(
                state_obj: object, consumers: tuple[ConsumerNeed, ...]
            ) -> tuple[SourceSeries | SourceRequestTarget, ...]:
                del consumers
                assert isinstance(state_obj, _UsgsChainState)
                result_targets: list[SourceSeries | SourceRequestTarget] = []
                for t in state_obj.targets:
                    if t.members:
                        result_targets.extend(t.members.values())
                    else:
                        result_targets.append(SourceRequestTarget(t.need.station, str(t.need.product)))
                return tuple(result_targets)

            def _on_cycle(batch_consumers: tuple[ConsumerNeed, ...]) -> tuple[str, tuple[Issue, ...]]:
                return (
                    "USGS pagination cursor cycle",
                    tuple(_issue(c.station, c.product, "USGS pagination cursor cycle", None) for c in batch_consumers),
                )

            spec = BatchPaginationSpec(
                init_chain=_init_chain,
                step_chain=_step_chain,
                finalize_chain=_finalize_chain,
                failure_targets=_failure_targets,
                on_cycle=_on_cycle,
                stop_policy=PaginationStopPolicy.SANITIZE_ONLY,
            )
            failure_targets = tuple(
                target
                for t in batch
                for target in (tuple(t.members.values()) or (SourceRequestTarget(t.need.station, str(t.need.product)),))
            )
            requests.append(
                PlannedObservationRequest(
                    consumers=tuple(t.need for t in batch),
                    request=initial,
                    source_coordinates=SourceCoordinates(req_coords),
                    fetch_window=merged_fetch_window,
                    acquisition_axis=first.window.axis,
                    access_context=f"usgs:{first.selector}" if first.selector is not None else "default",
                    failure_targets=failure_targets,
                    service_id="usgs_nwis.waterdata",
                    pagination=spec,
                )
            )

        def _finalize_plan(acquisition: SourceAcquisition) -> SourceAcquisition:
            definitions: dict[str, SourceSeries] = {}
            inventories: list[InventorySnapshot] = []
            extra_outcomes: list[RetrievalOutcome] = []

            for slot in slot_specs:
                results = slot_results[slot.slot_key]
                slot_members: dict[str, SourceSeries] = {}
                slot_errors: list[str] = []
                slot_calls: list[str] = []
                slot_retrieved_at: datetime | None = None
                if slot.empty_selectors:
                    slot_errors.append("No published USGS series ID is established for the requested selector")
                for res in results:
                    slot_members.update(res.members)
                    slot_errors.extend(res.transaction_errors)
                    slot_calls.extend(res.calls)
                    if res.retrieved_at is not None:
                        slot_retrieved_at = res.retrieved_at
                if not slot_members and not slot_errors:
                    extra_outcomes.append(
                        _outcome(
                            None,
                            slot.station,
                            slot.product,
                            slot.window,
                            OutcomeStatus.NO_MATCH,
                            "Exhausted observation response contains no matching series in this finite window",
                            slot_retrieved_at,
                            calls=tuple(slot_calls),
                        )
                    )
                for identifier, member in slot_members.items():
                    previous = definitions.get(identifier)
                    if previous is not None:
                        facts = {fact.facts_id: fact for fact in previous.facts}
                        for fact in member.facts:
                            if fact.facts_id in facts and facts[fact.facts_id] != fact:
                                raise FatalContractError("USGS physical fact identity changes between spans")
                            facts[fact.facts_id] = fact
                        member = member.model_copy(update={"facts": tuple(facts.values())})
                    definitions[identifier] = member
                reason = "; ".join(dict.fromkeys(slot_errors)) or None
                if slot.empty_selectors:
                    extra_outcomes.append(
                        _outcome(
                            None,
                            slot.station,
                            slot.product,
                            slot.window,
                            OutcomeStatus.UNRESOLVED,
                            reason,
                            slot_retrieved_at,
                        )
                    )
                inventories.append(
                    InventorySnapshot(
                        snapshot_id=uuid4().hex,
                        scope=slot.local_scope,
                        members=tuple(slot_members),
                        member_facts=tuple(
                            (key, tuple(f.facts_id for f in item.facts)) for key, item in slot_members.items()
                        ),
                        completeness=InventoryCompleteness.INCOMPLETE if reason else InventoryCompleteness.COMPLETE,
                        access=f"USGS Water Data v1 {slot.endpoint} exhausted observation cursor chains",
                        origin="response",
                        acquired_at=slot_retrieved_at,
                        window=slot.window,
                        evidence=(
                            "Exact publisher pages; finite requested observation scope, not historical availability",
                        ),
                        reason=reason,
                    )
                )

            all_series = {**{item.series_id: item for item in acquisition.series}, **definitions}
            return replace(
                acquisition,
                series=tuple(all_series.values()),
                inventories=(*acquisition.inventories, *inventories),
                outcomes=(*acquisition.outcomes, *extra_outcomes),
            )

        return ObservationPlan(requests=tuple(requests), finalize=_finalize_plan)


def fetch(
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    rendered_windows: Mapping[ProductId, tuple[RenderedWindow, ...]],
    fetch_window: FetchWindow,
    config: ProviderConfig,
    transport: Transport,
    *,
    monitoring_locations: Mapping[str, str],
    scope: SeriesScope | None = None,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceAcquisition:
    """Acquire exact USGS Water Data pages via the shared request planner."""
    needs: list[ConsumerNeed] = []
    for station in stations:
        if station not in monitoring_locations:
            raise FatalContractError(f"No acquired USGS monitoring location identity for {station}")
        for product in products:
            coords = _coordinates(product, config)
            rendered = rendered_windows.get(product, ())
            if not rendered:
                raise FatalContractError("USGS acquisition requires at least one rendered request window")
            axis = TimeAxis.UTC if coords.endpoint == "continuous" else TimeAxis.NATIVE
            start = datetime.fromisoformat(fetch_window.start.isoformat())
            end = datetime.fromisoformat(fetch_window.end.isoformat())
            needs.append(
                ConsumerNeed(
                    station=station,
                    product=product,
                    scope=(
                        scope.model_copy(
                            update={
                                "provider_ids": ("usgs_nwis",),
                                "station_ids": (station,),
                                "product_ids": (str(product),),
                            }
                        )
                        if scope is not None
                        else SeriesScope(
                            provider_ids=("usgs_nwis",), station_ids=(station,), product_ids=(str(product),)
                        )
                    ),
                    known_series=known_series,
                    interval=RequestedInterval(start, end, axis=axis),
                    window=SeriesWindow(start=start, end=end, axis=axis),
                    fetch_window=fetch_window,
                    rendered=rendered,
                )
            )
    return execute_planned_acquisition(
        UsgsNwisRequestPlanner(monitoring_locations),
        needs,
        config,
        transport,
    )


def _coordinates(product: ProductId, config: ProviderConfig) -> UsgsNwisSourceCoordinates:
    try:
        coordinates = config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"usgs_nwis product is absent from provider config: {product}") from error
    if not isinstance(coordinates, UsgsNwisSourceCoordinates):
        raise FatalContractError(f"usgs_nwis product has invalid source coordinates: {product}")
    return coordinates


def _request(
    coordinates: UsgsNwisSourceCoordinates | UsgsNwisBatchCoordinates,
    window: RenderedWindow,
    selector: str | None,
    *,
    limit: int = _PAGE_LIMIT,
) -> TransportRequest:
    if window.stop is None:
        raise FatalContractError("USGS requests require closed rendered bounds")
    if isinstance(coordinates, UsgsNwisBatchCoordinates):
        location_param: str | None = ",".join(loc for _station, loc in coordinates.monitoring_locations)
    else:
        location_param = coordinates.monitoring_location_id
    params: dict[str, str | int | float | None] = {
        "f": "json",
        "monitoring_location_id": location_param,
        "parameter_code": coordinates.parameter_code,
        "datetime": f"{window.start}/{window.stop}",
        "limit": limit,
        "skipGeometry": "true",
    }
    if coordinates.statistic_code is not None:
        params["statistic_id"] = coordinates.statistic_code
    if selector is not None:
        params["time_series_id"] = selector
    return TransportRequest(
        method=HttpMethod.GET,
        url=f"{_BASE_URL}{coordinates.endpoint}/items",
        params=params,
        headers={"Accept": "application/json"},
        redirect_policy=RedirectPolicy.REFUSE,
    )


def _next_request_from_href(
    href: str, initial: TransportRequest
) -> tuple[TransportRequest, tuple[tuple[str, str], ...]]:
    parsed = urlsplit(href)
    expected = urlsplit(initial.url)
    if (parsed.scheme, parsed.netloc, parsed.path) != (
        expected.scheme,
        expected.netloc,
        expected.path,
    ) or parsed.fragment:
        raise ValueError("USGS next link changes publisher origin or v1 collection")
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    params = dict(pairs)
    base = {key: str(value) for key, value in (initial.params or {}).items()}
    if len(pairs) != len(params) or set(params) != set(base) | {"cursor"} or not params.get("cursor"):
        raise ValueError("USGS next link has malformed cursor or query parameters")
    if any(params.get(key) != value for key, value in base.items()):
        raise ValueError("USGS next link changes request filters")
    identity = tuple(sorted(params.items()))
    return (
        TransportRequest(
            method=HttpMethod.GET,
            url=href,
            headers={"Accept": "application/json"},
            redirect_policy=RedirectPolicy.REFUSE,
        ),
        identity,
    )


def _outcome(definition, station, product, window, status, reason, retrieved_at, *, calls=()) -> RetrievalOutcome:
    return RetrievalOutcome(
        outcome_id=uuid4().hex,
        series_id=definition.series_id if definition else None,
        station_id=station,
        product_id=product,
        window=window,
        status=status,
        facts_ids=tuple(f.facts_id for f in definition.facts) if definition else (),
        reason=reason,
        retrieved_at=retrieved_at,
        calls=tuple(dict.fromkeys(calls)),
    )


def _issue(station: str, product: ProductId, reason: str, series_id: str | None = None) -> Issue:
    return Issue(
        severity="error",
        code="source.acquisition_incomplete",
        message=reason,
        provider_id=ProviderId("usgs_nwis"),
        details={"station_id": station, "product_id": product, "series_id": series_id},
    )
