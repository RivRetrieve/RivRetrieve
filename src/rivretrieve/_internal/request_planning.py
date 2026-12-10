"""Whole-selection source request planning, lookup deduplication, and batch execution."""

from __future__ import annotations

import contextvars
import hashlib
import threading
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Protocol, cast, runtime_checkable
from uuid import uuid4

import polars as pl

from rivretrieve._internal.authentication import CredentialExchangeError
from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    InterpretedPayload,
    Payload,
    ProviderConfig,
    RenderedWindow,
    RowsSchema,
    SourceAcquisition,
    SourceCallOrigin,
    SourceCoordinates,
    _clamp_fetch_window,
    _make_fetch_window,
)
from rivretrieve._internal.execution import RequestScheduler, ScheduledTask
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.page_acquisition import PageAcquisition, PageStep, acquire_pages
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.quota import CumulativeWaitBudget, QuotaCoordinator, QuotaRefused
from rivretrieve._internal.request_policy import (
    DEFAULT_SERVICE_POLICY,
    EffectiveServicePolicy,
    resolve_service_policy,
)
from rivretrieve._internal.source_acquisition import (
    FailedSourceRequest,
    SourceRequestTarget,
    SourceResponseMeaning,
    attempt_request,
    http_response_meaning,
)
from rivretrieve._internal.source_annotations import AnnotationBundle, filter_native_with_annotations_by_expr
from rivretrieve._internal.source_series import (
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    TimeAxis,
    stable_id,
)
from rivretrieve._internal.transport import (
    Transport,
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)


@dataclass(frozen=True, slots=True)
class ConsumerNeed:
    """Uncached consumer request unit passed to a provider request planner."""

    station: str
    product: ProductId
    scope: SeriesScope
    known_series: tuple[SourceSeries, ...]
    interval: RequestedInterval
    window: SeriesWindow
    fetch_window: FetchWindow
    rendered: tuple[RenderedWindow, ...]


@dataclass(frozen=True, slots=True)
class SourceRequestIdentity:
    """Canonical key identifying one deduplicable publisher HTTP request."""

    method: str
    url: str
    params: tuple[tuple[str, str | None], ...]
    body_digest: str
    window_start: str | None
    window_end: str | None
    axis: TimeAxis
    access_context: str = "default"


def request_identity(
    request: TransportRequest,
    *,
    window: FetchWindow | None = None,
    axis: TimeAxis = TimeAxis.NATIVE,
    access_context: str = "default",
) -> SourceRequestIdentity:
    """Compute a canonical request identity for deduplicating identical calls.

    Parameters
    ----------
    request : TransportRequest
        Outbound HTTP request specification.
    window : FetchWindow | None, optional
        Engine-established source fetch window when request bounds distinguish
        distinct acquisitions.
    axis : TimeAxis, optional
        Time axis associated with the request bounds.
    access_context : str, optional
        Credential or route context distinguishing separate access tiers.
    """
    params = tuple(sorted((str(k), None if v is None else str(v)) for k, v in (request.params or {}).items()))
    raw_body = (
        request.body.encode("utf-8")
        if isinstance(request.body, str)
        else (request.body if request.body is not None else b"")
    )
    return SourceRequestIdentity(
        method=str(request.method.value),
        url=request.url,
        params=params,
        body_digest=hashlib.sha256(raw_body).hexdigest(),
        window_start=window.start.isoformat() if window is not None else None,
        window_end=window.end.isoformat() if window is not None else None,
        axis=axis,
        access_context=access_context,
    )


@dataclass(frozen=True, slots=True)
class LookupFailureOutcome:
    """Custom evidence emitted when a planned lookup request fails."""

    series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    outcomes: tuple[RetrievalOutcome, ...] = ()
    issues: tuple[Issue, ...] = ()
    failed_requests: tuple[FailedSourceRequest, ...] = ()
    calls: tuple[SourceCallOrigin, ...] = ()


@dataclass(frozen=True, slots=True)
class LookupFailureResult:
    """Lookup resolution entry indicating the deduplicated lookup failed."""

    call_id: str
    failure: TransportFailure | CredentialExchangeError


@dataclass(frozen=True, slots=True)
class ResolvedLookup:
    """Resolved prerequisite lookup shared across matching consumers."""

    value: object
    acquisition_id: str = ""
    payload: Payload | None = None
    parsed: ParsedSeries | None = None
    series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    outcomes: tuple[RetrievalOutcome, ...] = ()
    issues: tuple[Issue, ...] = ()
    calls: tuple[SourceCallOrigin, ...] = ()
    failed_requests: tuple[FailedSourceRequest, ...] = ()


LookupResolution = ResolvedLookup | LookupFailureResult


@dataclass(frozen=True, slots=True)
class PlannedLookup:
    """Deduplicable prerequisite metadata or discovery HTTP request."""

    key: Hashable
    consumers: tuple[ConsumerNeed, ...]
    request: TransportRequest
    source_coordinates: SourceCoordinates
    fetch_window: FetchWindow
    axis: TimeAxis = TimeAxis.NATIVE
    access_context: str = "default"
    window_in_identity: bool = False
    prerequisite_acquisition_ids: tuple[str, ...] = ()
    emit_payload: bool = False
    record_auxiliary_call: bool = True
    service_id: str | None = None
    optional: bool = False
    response_meanings: Mapping[int, SourceResponseMeaning] | None = None
    on_response: Callable[[TransportResponse, tuple[ConsumerNeed, ...], str, ProviderConfig], ResolvedLookup] | None = (
        None
    )
    interpret_payload: Callable[[Payload, ProviderConfig], ParsedSeries] | None = None
    interpret_group: (
        Callable[
            [Payload, Mapping[tuple[str, ProductId], Payload], ProviderConfig],
            Mapping[tuple[str, ProductId], ParsedSeries],
        ]
        | None
    ) = None
    resolve_payload: (
        Callable[
            [Payload, Mapping[tuple[str, ProductId], Payload], ProviderConfig],
            tuple[object, Mapping[tuple[str, ProductId], ParsedSeries]],
        ]
        | None
    ) = None
    on_failure: (
        Callable[
            [TransportFailure | CredentialExchangeError, TransportRequest, tuple[ConsumerNeed, ...], str, str],
            LookupFailureOutcome | Iterable[FailedSourceRequest],
        ]
        | None
    ) = None

    @property
    def identity(self) -> SourceRequestIdentity:
        return request_identity(
            self.request,
            window=self.fetch_window if self.window_in_identity else None,
            axis=self.axis,
            access_context=self.access_context,
        )


_ACTIVE_SERVICE_POLICIES: contextvars.ContextVar[Mapping[str, EffectiveServicePolicy] | None] = contextvars.ContextVar(
    "rivretrieve_active_service_policies",
    default=None,
)


def effective_service_policy(service_id: str) -> EffectiveServicePolicy | None:
    """Return the active effective policy for ``service_id`` during request planning."""
    policies = _ACTIVE_SERVICE_POLICIES.get()
    return policies.get(service_id) if policies is not None else None


@dataclass(frozen=True, slots=True)
class BatchPageStep:
    """Single decoded page inside a batched pagination chain."""

    interpretations: Mapping[tuple[str, ProductId], ParsedSeries] = field(default_factory=dict)
    next_request: TransportRequest | None = None
    cursor_key: Hashable | None = None
    stop_reason: str | None = None
    issues: tuple[Issue, ...] = ()
    extra_series: tuple[SourceSeries, ...] = ()


@dataclass(frozen=True, slots=True)
class UnseenConsumerEvidence:
    """Complete-chain evidence emitted for a consumer unseen on any page."""

    series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    outcomes: tuple[RetrievalOutcome, ...] = ()


@dataclass(frozen=True, slots=True)
class ChainFinalization:
    """Structured final evidence emitted when a pagination chain completes or stops."""

    series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    outcomes: tuple[RetrievalOutcome, ...] = ()
    issues: tuple[Issue, ...] = ()
    suppress_default_unresolved: bool = False
    sanitize_pairs: frozenset[tuple[str, ProductId]] = frozenset()
    sanitize_series_ids: frozenset[str] = frozenset()


class PaginationStopPolicy(StrEnum):
    """How a stopped pagination chain handles partial pages and unresolved outcomes."""

    SANITIZE_AND_UNRESOLVED = "sanitize_and_unresolved"
    SANITIZE_ONLY = "sanitize_only"
    PRESERVE_PARTIAL = "preserve_partial"


@dataclass(frozen=True, slots=True)
class BatchPaginationSpec:
    """Pagination hooks for single or multi-station cursor/page chains."""

    step_page: Callable[[Payload, tuple[ConsumerNeed, ...], ProviderConfig], BatchPageStep] | None = None
    finalize_unseen_consumer: (
        Callable[
            [ConsumerNeed, tuple[Payload, ...], ProviderConfig],
            RetrievalOutcome | UnseenConsumerEvidence | None,
        ]
        | None
    ) = None
    build_unresolved_outcome: Callable[[ConsumerNeed, PageAcquisition, ProviderConfig], RetrievalOutcome] | None = None
    on_cycle: Callable[[tuple[ConsumerNeed, ...]], tuple[str, tuple[Issue, ...]]] | None = None
    init_chain: Callable[[tuple[ConsumerNeed, ...], ProviderConfig], object] | None = None
    finalize_chain: (
        Callable[
            [object, PageAcquisition, tuple[ConsumerNeed, ...], ProviderConfig],
            ChainFinalization | tuple[tuple[RetrievalOutcome, ...], tuple[Issue, ...]],
        ]
        | None
    ) = None
    step_chain: Callable[[object, Payload, tuple[ConsumerNeed, ...], ProviderConfig], BatchPageStep] | None = None
    failure_targets: (
        Callable[[object, tuple[ConsumerNeed, ...]], tuple[SourceSeries | SourceRequestTarget, ...]] | None
    ) = None
    stop_policy: PaginationStopPolicy = PaginationStopPolicy.SANITIZE_AND_UNRESOLVED

    def __post_init__(self) -> None:
        if (self.step_page is None) == (self.step_chain is None):
            raise ValueError("BatchPaginationSpec requires exactly one of step_page or step_chain")
        if not isinstance(self.stop_policy, PaginationStopPolicy):
            raise ValueError("BatchPaginationSpec stop_policy must be a PaginationStopPolicy")
        if self.stop_policy is not PaginationStopPolicy.SANITIZE_AND_UNRESOLVED and self.finalize_chain is None:
            raise ValueError(f"BatchPaginationSpec stop_policy={self.stop_policy.value!r} requires finalize_chain")


@dataclass(frozen=True, slots=True)
class SubdivisionStep:
    """Response-driven window subdivision emitted after a parent request completes."""

    children: tuple[PlannedObservationRequest, ...]
    payloads: tuple[Payload, ...] = ()
    interpretations: tuple[InterpretedPayload, ...] = ()
    series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    outcomes: tuple[RetrievalOutcome, ...] = ()
    issues: tuple[Issue, ...] = ()
    calls: tuple[SourceCallOrigin, ...] = ()
    failed_requests: tuple[FailedSourceRequest, ...] = ()
    stop_parent: bool = True
    record_parent_call: bool = True
    parent_origin: SourceCallOrigin | None = None


@dataclass(frozen=True, slots=True)
class WindowSubdivisionSpec:
    """Hook inspecting a completed response to emit subdivided child requests."""

    on_response: Callable[
        [TransportResponse, tuple[ConsumerNeed, ...], str, ProviderConfig],
        SubdivisionStep | None,
    ]


@dataclass(frozen=True, slots=True)
class PlannedObservationRequest:
    """Deduplicable or batched source observation request."""

    consumers: tuple[ConsumerNeed, ...]
    request: TransportRequest
    source_coordinates: SourceCoordinates
    fetch_window: FetchWindow
    acquisition_axis: TimeAxis = TimeAxis.NATIVE
    access_context: str = "default"
    prerequisite_acquisition_ids: tuple[str, ...] = ()
    failure_targets: tuple[SourceSeries | SourceRequestTarget, ...] = ()
    service_id: str | None = None
    response_meanings: Mapping[int, SourceResponseMeaning] | None = None
    interpret_payload: Callable[[Payload, ProviderConfig], ParsedSeries] | None = None
    interpret_group: (
        Callable[
            [Payload, Mapping[tuple[str, ProductId], Payload], ProviderConfig],
            Mapping[tuple[str, ProductId], ParsedSeries],
        ]
        | None
    ) = None
    pagination: BatchPaginationSpec | None = None
    subdivision: WindowSubdivisionSpec | None = None
    pre_failure_outcomes: (
        Callable[
            [tuple[ConsumerNeed, ...], TransportFailure | CredentialExchangeError, TransportRequest, str],
            tuple[RetrievalOutcome, ...],
        ]
        | None
    ) = None

    @property
    def identity(self) -> SourceRequestIdentity:
        return request_identity(
            self.request,
            window=self.fetch_window,
            axis=self.acquisition_axis,
            access_context=self.access_context,
        )


@dataclass(frozen=True, slots=True)
class ObservationPlan:
    """Observation requests plus metadata-settled outcomes, issues, and calls."""

    requests: tuple[PlannedObservationRequest, ...] = ()
    series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    outcomes: tuple[RetrievalOutcome, ...] = ()
    issues: tuple[Issue, ...] = ()
    calls: tuple[SourceCallOrigin, ...] = ()
    failed_requests: tuple[FailedSourceRequest, ...] = ()
    finalize: Callable[[SourceAcquisition], SourceAcquisition] | None = None


@dataclass(frozen=True, slots=True)
class BatchSelector:
    """Deterministic selector packing respecting count and URL length limits."""

    max_items: int
    max_url_length: int | None = None

    def __post_init__(self) -> None:
        if self.max_items < 1:
            raise ValueError("BatchSelector max_items must be positive")
        if self.max_url_length is not None and self.max_url_length < 1:
            raise ValueError("BatchSelector max_url_length must be positive")

    def pack_batches[T](
        self,
        items: Sequence[T],
        *,
        estimate_url_length: Callable[[tuple[T, ...]], int] | None = None,
    ) -> tuple[tuple[T, ...], ...]:
        """Group ``items`` into bounded deterministic batches in input order."""
        batches: list[tuple[T, ...]] = []
        current: list[T] = []
        for item in items:
            candidate = (*current, item)
            over_items = len(candidate) > self.max_items
            over_url = (
                self.max_url_length is not None
                and estimate_url_length is not None
                and len(current) > 0
                and estimate_url_length(candidate) > self.max_url_length
            )
            if current and (over_items or over_url):
                batches.append(tuple(current))
                current = [item]
            else:
                current.append(item)
        if current:
            batches.append(tuple(current))
        return tuple(batches)


@runtime_checkable
class SourceRequestPlanner(Protocol):
    """Provider planner declaring lookup and observation requests for a selection."""

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]: ...

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan: ...


def _merge_consumers(needs: Sequence[ConsumerNeed]) -> tuple[ConsumerNeed, ...]:
    merged: dict[tuple[str, ProductId], ConsumerNeed] = {}
    for need in needs:
        merged.setdefault((need.station, need.product), need)
    return tuple(merged.values())


def merge_fetch_windows(windows: Sequence[FetchWindow]) -> FetchWindow:
    """Return the bounding fetch window covering all supplied windows."""
    if not windows:
        raise ValueError("merge_fetch_windows requires at least one fetch window")
    start = min(window.start for window in windows)
    end = max(window.end for window in windows)
    return _make_fetch_window(start, end)


def _merge_group_scope(consumers: Sequence[ConsumerNeed]) -> SeriesScope | None:
    if not consumers:
        return None
    if len(consumers) == 1:
        return consumers[0].scope
    first = consumers[0].scope
    return first.model_copy(
        update={
            "station_ids": tuple(dict.fromkeys(need.station for need in consumers)),
            "product_ids": tuple(dict.fromkeys(str(need.product) for need in consumers)),
            "series_ids": tuple(dict.fromkeys(key for need in consumers for key in need.scope.series_ids)),
        }
    )


def _merge_known_series(consumers: Sequence[ConsumerNeed]) -> tuple[SourceSeries, ...]:
    merged: dict[str, SourceSeries] = {}
    for need in consumers:
        for item in need.known_series:
            merged.setdefault(item.series_id, item)
    return tuple(merged.values())


def _append_call_station_products(
    target: list[tuple[str, tuple[tuple[str, ProductId], ...]]],
    origins: Sequence[SourceCallOrigin],
    station_products: tuple[tuple[str, ProductId], ...],
) -> None:
    for origin in origins:
        if origin.acquisition_id:
            target.append((origin.acquisition_id, station_products))


def _narrow_consumer_payload(received: Payload, need: ConsumerNeed, *, shared: bool) -> Payload:
    if shared:
        pair_known = tuple(
            item
            for item in received.known_series
            if item.station_id == need.station and item.product_id == need.product
        )
        return replace(
            received,
            station_products=((need.station, need.product),),
            fetch_window=_clamp_fetch_window(received.fetch_window, need.fetch_window),
            scope=need.scope,
            known_series=pair_known or need.known_series,
        )
    return replace(
        received,
        scope=received.scope or need.scope,
        known_series=received.known_series or need.known_series,
    )


def failure_targets_for_consumers(
    consumers: Sequence[ConsumerNeed],
    explicit_targets: Sequence[SourceSeries | SourceRequestTarget] = (),
) -> tuple[SourceSeries | SourceRequestTarget, ...]:
    """Resolve deduplicated failure targets matching each consumer's scope."""
    seen: dict[tuple[str | None, str, str], SourceSeries | SourceRequestTarget] = {}
    if explicit_targets:
        for target in explicit_targets:
            seen.setdefault((target.series_id, target.station_id, target.product_id), target)
        return tuple(seen.values())
    for need in consumers:
        product_id = str(need.product)
        matched = tuple(
            item
            for item in need.known_series
            if item.station_id == need.station and item.product_id == product_id and need.scope.matches(item)
        )
        if matched:
            for item in matched:
                seen.setdefault((item.series_id, item.station_id, item.product_id), item)
        else:
            fallback = SourceRequestTarget(need.station, product_id)
            seen.setdefault((fallback.series_id, fallback.station_id, fallback.product_id), fallback)
    return tuple(seen.values())


def _validate_grouped_parsed(
    grouped: object,
    expected_keys: AbstractSet[tuple[str, ProductId]],
    label: str,
) -> Mapping[tuple[str, ProductId], ParsedSeries]:
    if not isinstance(grouped, Mapping):
        raise FatalContractError(f"{label} must return a mapping")
    if set(grouped.keys()) != set(expected_keys):
        raise FatalContractError(f"{label} keys must match requested pair payloads")
    for pair_parsed in grouped.values():
        if not isinstance(pair_parsed, ParsedSeries):
            raise FatalContractError(f"{label} values must be ParsedSeries")
    return cast("Mapping[tuple[str, ProductId], ParsedSeries]", grouped)


def _sanitize_interpreted_payload(
    ip: InterpretedPayload,
    *,
    sanitize_pairs: AbstractSet[tuple[str, ProductId]],
    sanitize_series_ids: AbstractSet[str],
) -> InterpretedPayload:
    if len(ip.context.station_products) == 1 and ip.context.station_products[0] in sanitize_pairs:
        return replace(
            ip,
            parsed=replace(
                ip.parsed,
                rows=pl.DataFrame(schema=RowsSchema.polars_schema),
                annotations=AnnotationBundle.empty(),
                inventories=(),
                outcomes=tuple(
                    o for o in ip.parsed.outcomes if o.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
                ),
            ),
        )
    if not sanitize_series_ids:
        return ip
    excluded = list(sanitize_series_ids)
    has_excluded_rows = not ip.parsed.rows.is_empty() and bool(
        ip.parsed.rows.select(pl.col("series_id").is_in(excluded).any()).item()
    )
    has_excluded_outcomes = any(
        o.series_id in sanitize_series_ids and o.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
        for o in ip.parsed.outcomes
    )
    has_excluded_annotations = not ip.parsed.annotations.is_empty and (
        any(
            bool(table.rows.select(pl.col("series_id").is_in(excluded).any()).item())
            for table in ip.parsed.annotations.observation_tables.values()
        )
        or any(
            bool(table.rows.select(pl.col("series_id").is_in(excluded).any()).item())
            for table in ip.parsed.annotations.series_tables.values()
        )
    )
    if not (has_excluded_rows or has_excluded_outcomes or has_excluded_annotations):
        return ip
    filtered_rows, filtered_annotations = filter_native_with_annotations_by_expr(
        ip.parsed.rows,
        ip.parsed.annotations,
        ~pl.col("series_id").is_in(excluded),
    )
    if filtered_annotations.series_tables:
        narrowed_series_tables = {}
        for schema_id, table in filtered_annotations.series_tables.items():
            kept_ids = {sid for sid in table.rows["series_id"].to_list() if sid not in sanitize_series_ids}
            if kept_ids:
                narrowed = table.narrow(kept_ids)
                if narrowed.row_count > 0:
                    narrowed_series_tables[schema_id] = narrowed
        filtered_annotations = AnnotationBundle(
            observation_tables=filtered_annotations.observation_tables,
            series_tables=narrowed_series_tables,
        )
    filtered_outcomes = tuple(
        o
        for o in ip.parsed.outcomes
        if not (o.series_id in sanitize_series_ids and o.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY))
    )
    return replace(
        ip,
        parsed=replace(
            ip.parsed,
            rows=filtered_rows,
            annotations=filtered_annotations,
            outcomes=filtered_outcomes,
        ),
    )


def _execute_paginated_group(
    head: PlannedObservationRequest,
    consumers: tuple[ConsumerNeed, ...],
    station_products: tuple[tuple[str, ProductId], ...],
    prereqs: tuple[str, ...],
    targets: tuple[SourceSeries | SourceRequestTarget, ...],
    shared_scope: SeriesScope | None,
    shared_known: tuple[SourceSeries, ...],
    bounds: SeriesWindow,
    config: ProviderConfig,
    transport: Transport,
    *,
    payloads: list[Payload],
    interpretations: list[InterpretedPayload],
    definitions: list[SourceSeries],
    inventories: list[InventorySnapshot],
    outcomes: list[RetrievalOutcome],
    failed_requests: list[FailedSourceRequest],
    issues: list[Issue],
    retain_bytes: bool = True,
) -> None:
    spec = head.pagination
    assert spec is not None
    chain_state = spec.init_chain(consumers, config) if spec.init_chain is not None else None
    page_interpretations: list[InterpretedPayload] = []
    seen_pairs: set[tuple[str, ProductId]] = set()
    series_by_pair: dict[tuple[str, ProductId], SourceSeries] = {}

    def _build_page_payload(response: TransportResponse) -> Payload:
        return Payload(
            source_coordinates=head.source_coordinates,
            station_products=station_products,
            fetch_window=head.fetch_window,
            content=response.content,
            origin=SourceCallOrigin.from_response(response),
            prerequisite_calls=response.prerequisite_calls,
            scope=shared_scope,
            known_series=shared_known,
            attempt_traces=response.attempt_traces,
            acquisition_axis=head.acquisition_axis,
            prerequisite_acquisition_ids=prereqs,
        )

    def _step(payload: Payload) -> PageStep:
        if spec.step_chain is not None:
            step = spec.step_chain(chain_state, payload, consumers, config)
        else:
            assert spec.step_page is not None
            step = spec.step_page(payload, consumers, config)
        if not isinstance(step.interpretations, Mapping):
            raise FatalContractError("Batch page step interpretations must be a mapping")
        is_shared = len(payload.station_products) > 1
        definitions.extend(step.extra_series)
        for s_def in step.extra_series:
            series_by_pair[(s_def.station_id, ProductId(s_def.product_id))] = s_def
        for pair_key, pair_parsed in step.interpretations.items():
            if not isinstance(pair_parsed, ParsedSeries):
                raise FatalContractError("Batch page step interpretations must contain ParsedSeries values")
            definitions.extend(pair_parsed.series)
            for s_def in pair_parsed.series:
                series_by_pair[(s_def.station_id, ProductId(s_def.product_id))] = s_def
            need = next((item for item in consumers if (item.station, item.product) == pair_key), None)
            if need is None:
                raise FatalContractError("Batch page step returned interpretation for an unrequested pair")
            narrowed = _narrow_consumer_payload(payload, need, shared=is_shared)
            page_interpretations.append(InterpretedPayload.from_payload(narrowed, pair_parsed))
            has_settled_evidence = (not pair_parsed.rows.is_empty()) or any(
                outcome.status
                in (
                    OutcomeStatus.SUCCESS,
                    OutcomeStatus.EMPTY,
                    OutcomeStatus.FAILED,
                    OutcomeStatus.UNSUPPORTED,
                    OutcomeStatus.UNRESOLVED,
                )
                for outcome in pair_parsed.outcomes
            )
            if has_settled_evidence:
                seen_pairs.add(pair_key)
        page_interpreted = bool(step.interpretations) or step.stop_reason is not None
        if page_interpreted:
            for need in consumers:
                pair_key = (need.station, need.product)
                if pair_key in step.interpretations:
                    continue
                narrowed = _narrow_consumer_payload(payload, need, shared=is_shared)
                page_interpretations.append(
                    InterpretedPayload.from_payload(
                        narrowed,
                        ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), ()),
                    )
                )
        return PageStep(
            parsed=None,
            next_request=step.next_request,
            cursor_key=step.cursor_key,
            stop_reason=step.stop_reason,
            issues=step.issues,
            interpreted=page_interpreted,
        )

    on_cycle_cb = spec.on_cycle
    failure_targets_cb = (
        (lambda cb=spec.failure_targets, st=chain_state, batch=consumers: cb(st, batch))
        if spec.failure_targets is not None
        else (lambda: targets)
    )
    page_acq = acquire_pages(
        head.request,
        transport=transport,
        window=bounds,
        build_payload=_build_page_payload,
        interpret_page=_step,
        failure_targets=failure_targets_cb,
        on_cycle=(lambda cb=on_cycle_cb, batch=consumers: cb(batch)) if on_cycle_cb is not None else None,
        prerequisite_acquisition_ids=prereqs,
        response_meanings=head.response_meanings,
        retain_bytes=retain_bytes,
    )
    payloads.extend(page_acq.payloads)
    failed_requests.extend(page_acq.failed_requests)
    issues.extend(page_acq.issues)
    suppress_unresolved = spec.stop_policy is not PaginationStopPolicy.SANITIZE_AND_UNRESOLVED
    sanitize_pairs: frozenset[tuple[str, ProductId]] = frozenset()
    sanitize_series_ids: frozenset[str] = frozenset()
    if spec.finalize_chain is not None:
        finalized = spec.finalize_chain(chain_state, page_acq, consumers, config)
        if isinstance(finalized, ChainFinalization):
            definitions.extend(finalized.series)
            inventories.extend(finalized.inventories)
            outcomes.extend(finalized.outcomes)
            issues.extend(finalized.issues)
            if finalized.suppress_default_unresolved:
                suppress_unresolved = True
            sanitize_pairs = finalized.sanitize_pairs
            sanitize_series_ids = finalized.sanitize_series_ids
        else:
            chain_outcomes, chain_issues = finalized
            outcomes.extend(chain_outcomes)
            issues.extend(chain_issues)
    if page_acq.stop_reason is not None:
        if spec.stop_policy is not PaginationStopPolicy.PRESERVE_PARTIAL:
            sanitized_page_interpretations = [
                replace(
                    ip,
                    parsed=replace(
                        ip.parsed,
                        rows=pl.DataFrame(schema=RowsSchema.polars_schema),
                        annotations=AnnotationBundle.empty(),
                        inventories=(),
                        outcomes=tuple(
                            o
                            for o in ip.parsed.outcomes
                            if o.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
                        ),
                    ),
                )
                for ip in page_interpretations
            ]
            interpretations.extend(sanitized_page_interpretations)
        else:
            interpretations.extend(page_interpretations)
        if not suppress_unresolved:
            failed_pairs = {(fr.series.station_id, str(fr.series.product_id)) for fr in page_acq.failed_requests}
            call_refs = tuple(dict.fromkeys(page_acq.calls))
            for need in consumers:
                if (need.station, str(need.product)) in failed_pairs:
                    continue
                if spec.build_unresolved_outcome is not None:
                    outcomes.append(spec.build_unresolved_outcome(need, page_acq, config))
                else:
                    candidate = series_by_pair.get((need.station, need.product))
                    s_def = (
                        candidate
                        if candidate is not None and need.scope.matches(candidate)
                        else next(
                            (item for item in need.known_series if need.scope.matches(item)),
                            None,
                        )
                    )
                    outcomes.append(
                        RetrievalOutcome(
                            outcome_id=stable_id(
                                "batch-unresolved",
                                need.station,
                                str(need.product),
                                *call_refs,
                            ),
                            series_id=s_def.series_id if s_def is not None else None,
                            station_id=need.station,
                            product_id=str(need.product),
                            window=bounds,
                            status=OutcomeStatus.UNRESOLVED,
                            reason=page_acq.stop_reason,
                            facts_ids=(
                                tuple(f.facts_id for f in s_def.facts if need.scope.matches_facts(f))
                                if s_def is not None
                                else ()
                            ),
                            calls=call_refs,
                        )
                    )
        return

    if sanitize_pairs or sanitize_series_ids:
        interpretations.extend(
            _sanitize_interpreted_payload(
                ip,
                sanitize_pairs=sanitize_pairs,
                sanitize_series_ids=sanitize_series_ids,
            )
            for ip in page_interpretations
        )
    else:
        interpretations.extend(page_interpretations)
    if spec.finalize_unseen_consumer is not None:
        for need in consumers:
            if (need.station, need.product) in seen_pairs or (need.station, need.product) in sanitize_pairs:
                continue
            unseen_result = spec.finalize_unseen_consumer(need, page_acq.payloads, config)
            if isinstance(unseen_result, UnseenConsumerEvidence):
                definitions.extend(unseen_result.series)
                inventories.extend(unseen_result.inventories)
                outcomes.extend(unseen_result.outcomes)
            elif unseen_result is not None:
                outcomes.append(unseen_result)


@dataclass(slots=True)
class _AcquisitionBucket:
    """Isolated per-task output collector merged in deterministic ``order_key`` order."""

    order_key: tuple[int, ...]
    payloads: list[Payload] = field(default_factory=list)
    interpretations: list[InterpretedPayload] = field(default_factory=list)
    definitions: list[SourceSeries] = field(default_factory=list)
    inventories: list[InventorySnapshot] = field(default_factory=list)
    outcomes: list[RetrievalOutcome] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    calls: list[SourceCallOrigin] = field(default_factory=list)
    call_station_products: list[tuple[str, tuple[tuple[str, ProductId], ...]]] = field(default_factory=list)
    failed_requests: list[FailedSourceRequest] = field(default_factory=list)
    lookup_entries: list[tuple[tuple[Hashable, str, ProductId], LookupResolution]] = field(default_factory=list)
    child_requests: list[PlannedObservationRequest] = field(default_factory=list)


def _quota_refusal_failure(request: TransportRequest, refused: QuotaRefused) -> TransportFailure:
    reason = (
        TransportFailureReason.QUOTA_WAIT_EXCEEDED
        if refused.wait_budget_exceeded
        else TransportFailureReason.QUOTA_EXHAUSTED
    )
    return TransportFailure(
        request,
        reason,
        0,
        category=TransportFailureCategory.HTTP_STATUS,
        quota_diagnostics=refused.diagnostics,
    )


def _run_lookup_group(
    lookup_key: Hashable,
    head: PlannedLookup,
    entries: tuple[PlannedLookup, ...],
    order_key: tuple[int, ...],
    config: ProviderConfig,
    transport: Transport,
    *,
    attempted: TransportResponse | TransportFailure | CredentialExchangeError | None = None,
    retain_bytes: bool = True,
) -> _AcquisitionBucket:
    bucket = _AcquisitionBucket(order_key=order_key)
    consumers = _merge_consumers([need for entry in entries for need in entry.consumers])
    station_products = tuple((need.station, need.product) for need in consumers)
    prereqs = tuple(dict.fromkeys(pid for entry in entries for pid in entry.prerequisite_acquisition_ids))
    merged_window = merge_fetch_windows([entry.fetch_window for entry in entries])
    if attempted is None:
        attempted = attempt_request(transport, head.request)
    if isinstance(attempted, (TransportFailure, CredentialExchangeError)):
        call_id = uuid4().hex
        if head.on_failure is not None:
            failure_outcome = head.on_failure(attempted, head.request, consumers, call_id, call_id)
            if isinstance(failure_outcome, LookupFailureOutcome):
                bucket.definitions.extend(failure_outcome.series)
                bucket.inventories.extend(failure_outcome.inventories)
                bucket.outcomes.extend(failure_outcome.outcomes)
                bucket.issues.extend(failure_outcome.issues)
                bucket.failed_requests.extend(failure_outcome.failed_requests)
                bucket.calls.extend(failure_outcome.calls)
                _append_call_station_products(bucket.call_station_products, failure_outcome.calls, station_products)
            else:
                bucket.failed_requests.extend(failure_outcome)
        elif not head.optional:
            meaning = (
                http_response_meaning(attempted, head.response_meanings)
                if head.response_meanings is not None
                else SourceResponseMeaning.UNSPECIFIED
            )
            for target in failure_targets_for_consumers(consumers):
                bucket.failed_requests.append(
                    FailedSourceRequest(
                        uuid4().hex,
                        target,
                        _series_window_from_fetch(merged_window, head.axis),
                        head.request,
                        attempted,
                        meaning=meaning,
                        call_id=call_id,
                        prerequisite_acquisition_ids=prereqs,
                    )
                )
        failure_result = LookupFailureResult(call_id=call_id, failure=attempted)
        for need in consumers:
            bucket.lookup_entries.append(((lookup_key, need.station, need.product), failure_result))
        return bucket

    acq_id = uuid4().hex
    if head.emit_payload:
        payload = Payload(
            source_coordinates=head.source_coordinates,
            station_products=station_products,
            fetch_window=merged_window,
            content=attempted.content,
            origin=SourceCallOrigin.from_response(attempted),
            prerequisite_calls=attempted.prerequisite_calls,
            scope=_merge_group_scope(consumers),
            known_series=_merge_known_series(consumers),
            attempt_traces=attempted.attempt_traces,
            acquisition_id=acq_id,
            acquisition_axis=head.axis,
            prerequisite_acquisition_ids=prereqs,
        )
        parsed: ParsedSeries | None = None
        resolved_with_interpretation = False
        is_shared = len(consumers) > 1 or len(payload.station_products) > 1
        if head.resolve_payload is not None:
            pair_payloads = {
                (need.station, need.product): _narrow_consumer_payload(payload, need, shared=is_shared)
                for need in consumers
            }
            resolved_value, raw_grouped = head.resolve_payload(payload, pair_payloads, config)
            grouped = _validate_grouped_parsed(raw_grouped, pair_payloads.keys(), "PlannedLookup resolve_payload")
            for pair_key, pair_parsed in grouped.items():
                bucket.interpretations.append(InterpretedPayload.from_payload(pair_payloads[pair_key], pair_parsed))
                bucket.definitions.extend(pair_parsed.series)
            parsed = next(iter(grouped.values()), None)
            resolved_with_interpretation = True
            resolution: LookupResolution = ResolvedLookup(
                value=resolved_value,
                acquisition_id=acq_id,
                payload=payload,
                parsed=parsed,
            )
        else:
            if head.interpret_group is not None:
                pair_payloads = {
                    (need.station, need.product): _narrow_consumer_payload(payload, need, shared=is_shared)
                    for need in consumers
                }
                grouped = _validate_grouped_parsed(
                    head.interpret_group(payload, pair_payloads, config),
                    pair_payloads.keys(),
                    "PlannedLookup interpret_group",
                )
                for pair_key, pair_parsed in grouped.items():
                    bucket.interpretations.append(InterpretedPayload.from_payload(pair_payloads[pair_key], pair_parsed))
                    bucket.definitions.extend(pair_parsed.series)
                parsed = next(iter(grouped.values()), None)
                resolved_with_interpretation = True
            elif head.interpret_payload is not None:
                parsed = head.interpret_payload(payload, config)
                bucket.definitions.extend(parsed.series)
                for need in consumers:
                    narrowed = _narrow_consumer_payload(payload, need, shared=is_shared)
                    bucket.interpretations.append(InterpretedPayload.from_payload(narrowed, parsed))
                resolved_with_interpretation = True
            resolution = ResolvedLookup(
                value=attempted.content,
                acquisition_id=acq_id,
                payload=payload,
                parsed=parsed,
            )
        bucket.payloads.append(
            replace(payload, content=b"") if (not retain_bytes and resolved_with_interpretation) else payload
        )
    else:
        if head.record_auxiliary_call:
            origin = SourceCallOrigin.from_response(attempted)
            bucket.calls.append(
                replace(
                    origin,
                    acquisition_id=acq_id,
                    prerequisite_acquisition_ids=prereqs,
                    attempt_traces=attempted.attempt_traces,
                )
            )
            bucket.call_station_products.append((acq_id, station_products))
        if head.on_response is not None:
            resolution = head.on_response(attempted, consumers, acq_id, config)
            if not resolution.acquisition_id:
                resolution = replace(resolution, acquisition_id=acq_id)
            bucket.definitions.extend(resolution.series)
            bucket.inventories.extend(resolution.inventories)
            bucket.outcomes.extend(resolution.outcomes)
            bucket.issues.extend(resolution.issues)
            bucket.calls.extend(resolution.calls)
            _append_call_station_products(bucket.call_station_products, resolution.calls, station_products)
            bucket.failed_requests.extend(resolution.failed_requests)
        else:
            resolution = ResolvedLookup(value=attempted.content, acquisition_id=acq_id)
    for need in consumers:
        bucket.lookup_entries.append(((lookup_key, need.station, need.product), resolution))
    return bucket


def _handle_observation_failure(
    bucket: _AcquisitionBucket,
    head: PlannedObservationRequest,
    consumers: tuple[ConsumerNeed, ...],
    prereqs: tuple[str, ...],
    targets: tuple[SourceSeries | SourceRequestTarget, ...],
    bounds: SeriesWindow,
    attempted: TransportFailure | CredentialExchangeError,
) -> None:
    call_id = uuid4().hex
    meaning = (
        http_response_meaning(attempted, head.response_meanings)
        if head.response_meanings is not None
        else SourceResponseMeaning.UNSPECIFIED
    )
    if head.pre_failure_outcomes is not None:
        bucket.outcomes.extend(head.pre_failure_outcomes(consumers, attempted, head.request, call_id))
    for target in targets:
        bucket.failed_requests.append(
            FailedSourceRequest(
                uuid4().hex,
                target,
                bounds,
                head.request,
                attempted,
                meaning=meaning,
                call_id=call_id,
                prerequisite_acquisition_ids=prereqs,
            )
        )


def _run_observation_group(
    entries: tuple[PlannedObservationRequest, ...],
    order_key: tuple[int, ...],
    config: ProviderConfig,
    transport: Transport,
    *,
    stage_parse: Callable[[Payload, ProviderConfig], ParsedSeries] | None = None,
    attempted_override: TransportFailure | None = None,
    retain_bytes: bool = True,
) -> _AcquisitionBucket:
    bucket = _AcquisitionBucket(order_key=order_key)
    head = entries[0]
    consumers = _merge_consumers([need for entry in entries for need in entry.consumers])
    station_products = tuple((need.station, need.product) for need in consumers)
    prereqs = tuple(dict.fromkeys(pid for entry in entries for pid in entry.prerequisite_acquisition_ids))
    targets = failure_targets_for_consumers(
        consumers, [target for entry in entries for target in entry.failure_targets]
    )
    shared_scope = _merge_group_scope(consumers)
    shared_known = _merge_known_series(consumers)
    bounds = _series_window_from_fetch(head.fetch_window, head.acquisition_axis)

    if attempted_override is not None:
        _handle_observation_failure(bucket, head, consumers, prereqs, targets, bounds, attempted_override)
        if head.pagination is not None:
            spec = head.pagination
            suppress_unresolved = spec.stop_policy is not PaginationStopPolicy.SANITIZE_AND_UNRESOLVED
            if spec.finalize_chain is not None:
                chain_state = spec.init_chain(consumers, config) if spec.init_chain is not None else None
                stopped_acq = PageAcquisition(
                    payloads=(),
                    interpretations=(),
                    failed_requests=tuple(bucket.failed_requests),
                    calls=tuple(fr.call_id for fr in bucket.failed_requests if fr.call_id is not None),
                    issues=(),
                    retrieved_at=None,
                    stop_reason=str(attempted_override),
                )
                finalized = spec.finalize_chain(chain_state, stopped_acq, consumers, config)
                if isinstance(finalized, ChainFinalization):
                    bucket.definitions.extend(finalized.series)
                    bucket.inventories.extend(finalized.inventories)
                    bucket.outcomes.extend(finalized.outcomes)
                    bucket.issues.extend(finalized.issues)
                    if finalized.suppress_default_unresolved:
                        suppress_unresolved = True
                else:
                    chain_outcomes, chain_issues = finalized
                    bucket.outcomes.extend(chain_outcomes)
                    bucket.issues.extend(chain_issues)
            if not suppress_unresolved:
                failed_pairs = {(fr.series.station_id, str(fr.series.product_id)) for fr in bucket.failed_requests}
                for need in consumers:
                    if (need.station, str(need.product)) in failed_pairs:
                        continue
                    bucket.outcomes.append(
                        RetrievalOutcome(
                            outcome_id=stable_id("batch-unresolved", need.station, str(need.product)),
                            series_id=None,
                            station_id=need.station,
                            product_id=str(need.product),
                            window=bounds,
                            status=OutcomeStatus.UNRESOLVED,
                            reason=str(attempted_override),
                            facts_ids=(),
                            calls=(),
                        )
                    )
        return bucket

    if head.pagination is not None:
        _execute_paginated_group(
            head,
            consumers,
            station_products,
            prereqs,
            targets,
            shared_scope,
            shared_known,
            bounds,
            config,
            transport,
            payloads=bucket.payloads,
            interpretations=bucket.interpretations,
            definitions=bucket.definitions,
            inventories=bucket.inventories,
            outcomes=bucket.outcomes,
            failed_requests=bucket.failed_requests,
            issues=bucket.issues,
            retain_bytes=retain_bytes,
        )
        return bucket

    attempted = attempt_request(transport, head.request)
    if isinstance(attempted, (TransportFailure, CredentialExchangeError)):
        _handle_observation_failure(bucket, head, consumers, prereqs, targets, bounds, attempted)
        return bucket

    acq_id = uuid4().hex
    if head.subdivision is not None:
        sub_step = head.subdivision.on_response(attempted, consumers, acq_id, config)
        if sub_step is not None:
            if sub_step.record_parent_call:
                origin = sub_step.parent_origin or SourceCallOrigin.from_response(attempted)
                bucket.calls.append(
                    replace(
                        origin,
                        acquisition_id=acq_id,
                        prerequisite_acquisition_ids=prereqs,
                        attempt_traces=attempted.attempt_traces,
                    )
                )
                bucket.call_station_products.append((acq_id, station_products))
            sub_payloads = tuple(
                replace(
                    item,
                    prerequisite_acquisition_ids=tuple(dict.fromkeys((*prereqs, *item.prerequisite_acquisition_ids))),
                )
                if prereqs
                else item
                for item in sub_step.payloads
            )
            interpreted_by_payload_id: set[str] = set()
            sub_interpretations: list[InterpretedPayload] = []
            payload_by_id = {item.acquisition_id: item for item in sub_payloads}
            for ip in sub_step.interpretations:
                matched_payload = payload_by_id.get(ip.context.acquisition_id)
                if matched_payload is not None:
                    interpreted_by_payload_id.add(matched_payload.acquisition_id)
                    if prereqs:
                        sub_interpretations.append(InterpretedPayload.from_payload(matched_payload, ip.parsed))
                        continue
                sub_interpretations.append(ip)
            bucket.payloads.extend(
                replace(item, content=b"")
                if (not retain_bytes and item.acquisition_id in interpreted_by_payload_id)
                else item
                for item in sub_payloads
            )
            bucket.interpretations.extend(sub_interpretations)
            bucket.definitions.extend(sub_step.series)
            bucket.inventories.extend(sub_step.inventories)
            bucket.outcomes.extend(sub_step.outcomes)
            bucket.issues.extend(sub_step.issues)
            bucket.calls.extend(sub_step.calls)
            _append_call_station_products(bucket.call_station_products, sub_step.calls, station_products)
            bucket.failed_requests.extend(sub_step.failed_requests)
            for child in sub_step.children:
                child_prereqs = tuple(dict.fromkeys((*prereqs, *child.prerequisite_acquisition_ids, acq_id)))
                bucket.child_requests.append(replace(child, prerequisite_acquisition_ids=child_prereqs))
            if sub_step.stop_parent:
                return bucket

    payload = Payload(
        source_coordinates=head.source_coordinates,
        station_products=station_products,
        fetch_window=head.fetch_window,
        content=attempted.content,
        origin=SourceCallOrigin.from_response(attempted),
        prerequisite_calls=attempted.prerequisite_calls,
        scope=shared_scope,
        known_series=shared_known,
        attempt_traces=attempted.attempt_traces,
        acquisition_id=acq_id,
        acquisition_axis=head.acquisition_axis,
        prerequisite_acquisition_ids=prereqs,
    )
    interpreted = False
    is_shared = len(consumers) > 1 or len(payload.station_products) > 1
    if head.interpret_group is not None:
        pair_payloads = {
            (need.station, need.product): _narrow_consumer_payload(payload, need, shared=is_shared)
            for need in consumers
        }
        grouped = _validate_grouped_parsed(
            head.interpret_group(payload, pair_payloads, config),
            pair_payloads.keys(),
            "PlannedObservationRequest interpret_group",
        )
        for pair_key, pair_parsed in grouped.items():
            bucket.interpretations.append(InterpretedPayload.from_payload(pair_payloads[pair_key], pair_parsed))
            bucket.definitions.extend(pair_parsed.series)
        interpreted = True
    elif head.interpret_payload is not None:
        parsed = head.interpret_payload(payload, config)
        bucket.definitions.extend(parsed.series)
        for need in consumers:
            narrowed = _narrow_consumer_payload(payload, need, shared=is_shared)
            bucket.interpretations.append(InterpretedPayload.from_payload(narrowed, parsed))
        interpreted = True
    elif stage_parse is not None:
        for need in consumers:
            narrowed = _narrow_consumer_payload(payload, need, shared=is_shared)
            parsed = stage_parse(narrowed, config)
            bucket.definitions.extend(parsed.series)
            bucket.interpretations.append(InterpretedPayload.from_payload(narrowed, parsed))
        interpreted = True

    stored_payload = replace(payload, content=b"") if (interpreted and not retain_bytes) else payload
    bucket.payloads.append(stored_payload)
    return bucket


def _resolve_execution_policies(
    service_policies: Mapping[str, EffectiveServicePolicy] | None,
    default_service_id: str | None,
) -> tuple[dict[str, EffectiveServicePolicy], EffectiveServicePolicy, str]:
    resolved_policies = dict(service_policies) if service_policies is not None else {}
    fallback_id = default_service_id or "default.service"
    fallback_policy = resolved_policies.get(fallback_id)
    if fallback_policy is None:
        if len(resolved_policies) == 1 and default_service_id is None:
            fallback_id, fallback_policy = next(iter(resolved_policies.items()))
        else:
            fallback_policy = replace(
                resolve_service_policy(DEFAULT_SERVICE_POLICY, provider_ids=()),
                service_id=fallback_id,
            )
            resolved_policies.setdefault(fallback_id, fallback_policy)
    return resolved_policies, fallback_policy, fallback_id


def execute_planned_acquisition(
    planner: SourceRequestPlanner,
    needs: Sequence[ConsumerNeed],
    config: ProviderConfig,
    transport: Transport,
    *,
    retain_bytes: bool = True,
    stage_parse: Callable[[Payload, ProviderConfig], ParsedSeries] | None = None,
    service_policies: Mapping[str, EffectiveServicePolicy] | None = None,
    service_transports: Mapping[str, Transport] | None = None,
    default_service_id: str | None = None,
    coordinator: QuotaCoordinator | None = None,
    wait_budget: CumulativeWaitBudget | None = None,
    account_keys: Mapping[str, str] | None = None,
    cancel_event: threading.Event | None = None,
) -> SourceAcquisition:
    """Execute deduplicated lookups and observation requests for one provider selection."""
    needs_tuple = tuple(needs)
    policies_map, default_policy, fallback_svc_id = _resolve_execution_policies(service_policies, default_service_id)
    transports_map = dict(service_transports) if service_transports is not None else {}
    keys_map = dict(account_keys) if account_keys is not None else {}

    payloads: list[Payload] = []
    interpretations: list[InterpretedPayload] = []
    issues: list[Issue] = []
    definitions: list[SourceSeries] = []
    inventories: list[InventorySnapshot] = []
    outcomes: list[RetrievalOutcome] = []
    calls: list[SourceCallOrigin] = []
    call_station_products: list[tuple[str, tuple[tuple[str, ProductId], ...]]] = []
    failed_requests: list[FailedSourceRequest] = []

    token = _ACTIVE_SERVICE_POLICIES.set(policies_map)
    try:
        planned_lookups = planner.plan_lookups(needs_tuple, config)
    finally:
        _ACTIVE_SERVICE_POLICIES.reset(token)
    grouped_lookups: dict[tuple[Hashable, SourceRequestIdentity], list[PlannedLookup]] = {}
    for item in planned_lookups:
        grouped_lookups.setdefault((item.key, item.identity), []).append(item)

    lookup_tasks: list[ScheduledTask[_AcquisitionBucket]] = []
    lookup_specs: dict[str, tuple[Hashable, PlannedLookup, tuple[PlannedLookup, ...], tuple[int, ...], Transport]] = {}
    for idx, ((lookup_key, _identity), entries_list) in enumerate(grouped_lookups.items()):
        entries = tuple(entries_list)
        head = entries[0]
        if any(
            entry.emit_payload != head.emit_payload
            or entry.record_auxiliary_call != head.record_auxiliary_call
            or entry.window_in_identity != head.window_in_identity
            or entry.axis is not head.axis
            or entry.access_context != head.access_context
            or entry.service_id != head.service_id
            or entry.optional != head.optional
            or entry.response_meanings != head.response_meanings
            or (entry.on_response is None) != (head.on_response is None)
            or (entry.on_failure is None) != (head.on_failure is None)
            or (entry.interpret_payload is None) != (head.interpret_payload is None)
            or (entry.interpret_group is None) != (head.interpret_group is None)
            or (entry.resolve_payload is None) != (head.resolve_payload is None)
            for entry in entries[1:]
        ):
            raise FatalContractError("Planned lookups sharing a key and identity disagree on execution spec")
        svc_id = head.service_id or fallback_svc_id
        task_transport = transports_map.get(svc_id, transport)
        task_id = f"lookup-{idx}"
        order_key = (idx,)
        lookup_specs[task_id] = (lookup_key, head, entries, order_key, task_transport)
        lookup_tasks.append(
            ScheduledTask(
                task_id=task_id,
                service_id=svc_id,
                order_key=order_key,
                run=lambda lk=lookup_key, h=head, es=entries, ok=order_key, tr=task_transport: _run_lookup_group(
                    lk, h, es, ok, config, tr, retain_bytes=retain_bytes
                ),
                account_key=keys_map.get(svc_id),
            )
        )

    lookup_buckets: list[_AcquisitionBucket] = []
    if lookup_tasks:
        lookup_scheduler = RequestScheduler(
            service_policies=policies_map,
            default_policy=default_policy,
            coordinator=coordinator,
            wait_budget=wait_budget,
            cancel_event=cancel_event,
        )
        for task_outcome in lookup_scheduler.iter_completed(lookup_tasks):
            if task_outcome.error is not None:
                raise task_outcome.error
            if task_outcome.quota_refused is not None:
                lk, h, es, ok, tr = lookup_specs[task_outcome.task_id]
                bucket = _run_lookup_group(
                    lk,
                    h,
                    es,
                    ok,
                    config,
                    tr,
                    attempted=_quota_refusal_failure(h.request, task_outcome.quota_refused),
                    retain_bytes=retain_bytes,
                )
            else:
                assert task_outcome.value is not None
                bucket = task_outcome.value
            lookup_buckets.append(bucket)

    lookup_resolutions: dict[tuple[Hashable, str, ProductId], LookupResolution] = {}
    lookup_buckets.sort(key=lambda b: b.order_key)
    for bucket in lookup_buckets:
        payloads.extend(bucket.payloads)
        interpretations.extend(bucket.interpretations)
        definitions.extend(bucket.definitions)
        inventories.extend(bucket.inventories)
        outcomes.extend(bucket.outcomes)
        issues.extend(bucket.issues)
        calls.extend(bucket.calls)
        call_station_products.extend(bucket.call_station_products)
        failed_requests.extend(bucket.failed_requests)
        for res_key, res_value in bucket.lookup_entries:
            lookup_resolutions[res_key] = res_value

    token = _ACTIVE_SERVICE_POLICIES.set(policies_map)
    try:
        plan = planner.plan_observations(needs_tuple, lookup_resolutions, config)
    finally:
        _ACTIVE_SERVICE_POLICIES.reset(token)
    del lookup_resolutions
    definitions.extend(plan.series)
    inventories.extend(plan.inventories)
    outcomes.extend(plan.outcomes)
    issues.extend(plan.issues)
    calls.extend(plan.calls)
    failed_requests.extend(plan.failed_requests)

    grouped_obs: dict[SourceRequestIdentity, list[PlannedObservationRequest]] = {}
    for req in plan.requests:
        grouped_obs.setdefault(req.identity, []).append(req)

    obs_tasks: list[ScheduledTask[_AcquisitionBucket]] = []
    obs_specs: dict[str, tuple[tuple[PlannedObservationRequest, ...], tuple[int, ...], Transport]] = {}
    for idx, entries_list in enumerate(grouped_obs.values()):
        entries = tuple(entries_list)
        head = entries[0]
        for entry in entries[1:]:
            if entry.pagination != head.pagination:
                raise FatalContractError(
                    "Planned observation requests sharing an identity disagree on pagination spec "
                    "(use a stateless or shared BatchPaginationSpec when requests can deduplicate, "
                    "not per-request closures capturing a single consumer)"
                )
            if entry.subdivision != head.subdivision:
                raise FatalContractError(
                    "Planned observation requests sharing an identity disagree on subdivision spec "
                    "(use a stateless or shared WindowSubdivisionSpec when requests can deduplicate, "
                    "not per-request closures capturing a single consumer)"
                )
            if (
                entry.acquisition_axis is not head.acquisition_axis
                or entry.access_context != head.access_context
                or entry.service_id != head.service_id
                or entry.response_meanings != head.response_meanings
                or (entry.interpret_payload is None) != (head.interpret_payload is None)
                or (entry.interpret_group is None) != (head.interpret_group is None)
                or (entry.pre_failure_outcomes is None) != (head.pre_failure_outcomes is None)
            ):
                raise FatalContractError("Planned observation requests sharing an identity disagree on execution spec")
        svc_id = head.service_id or fallback_svc_id
        task_transport = transports_map.get(svc_id, transport)
        task_id = f"obs-{idx}"
        order_key = (idx,)
        obs_specs[task_id] = (entries, order_key, task_transport)
        obs_tasks.append(
            ScheduledTask(
                task_id=task_id,
                service_id=svc_id,
                order_key=order_key,
                run=lambda es=entries, ok=order_key, tr=task_transport: _run_observation_group(
                    es,
                    ok,
                    config,
                    tr,
                    stage_parse=stage_parse,
                    retain_bytes=retain_bytes,
                ),
                account_key=keys_map.get(svc_id),
            )
        )

    obs_buckets: list[_AcquisitionBucket] = []
    if obs_tasks:
        obs_scheduler = RequestScheduler(
            service_policies=policies_map,
            default_policy=default_policy,
            coordinator=coordinator,
            wait_budget=wait_budget,
            cancel_event=cancel_event,
        )
        child_seq = 0
        for task_outcome in obs_scheduler.iter_completed(obs_tasks):
            if task_outcome.error is not None:
                raise task_outcome.error
            if task_outcome.quota_refused is not None:
                es, ok, tr = obs_specs[task_outcome.task_id]
                bucket = _run_observation_group(
                    es,
                    ok,
                    config,
                    tr,
                    stage_parse=stage_parse,
                    attempted_override=_quota_refusal_failure(es[0].request, task_outcome.quota_refused),
                    retain_bytes=retain_bytes,
                )
            else:
                assert task_outcome.value is not None
                bucket = task_outcome.value
            obs_buckets.append(bucket)
            for child_idx, child_req in enumerate(bucket.child_requests):
                child_seq += 1
                child_svc = child_req.service_id or fallback_svc_id
                child_tr = transports_map.get(child_svc, transport)
                child_ok = (*bucket.order_key, child_idx)
                child_id = f"obs-child-{child_seq}"
                child_entries = (child_req,)
                obs_specs[child_id] = (child_entries, child_ok, child_tr)
                obs_scheduler.submit(
                    ScheduledTask(
                        task_id=child_id,
                        service_id=child_svc,
                        order_key=child_ok,
                        run=lambda es=child_entries, ok=child_ok, tr=child_tr: _run_observation_group(
                            es,
                            ok,
                            config,
                            tr,
                            stage_parse=stage_parse,
                            retain_bytes=retain_bytes,
                        ),
                        account_key=keys_map.get(child_svc),
                    )
                )

    obs_buckets.sort(key=lambda b: b.order_key)
    for bucket in obs_buckets:
        payloads.extend(bucket.payloads)
        interpretations.extend(bucket.interpretations)
        definitions.extend(bucket.definitions)
        inventories.extend(bucket.inventories)
        outcomes.extend(bucket.outcomes)
        issues.extend(bucket.issues)
        calls.extend(bucket.calls)
        call_station_products.extend(bucket.call_station_products)
        failed_requests.extend(bucket.failed_requests)

    unique_defs = tuple({item.series_id: item for item in definitions}.values())
    acquisition = SourceAcquisition(
        value=tuple(payloads),
        issues=tuple(issues),
        series=unique_defs,
        inventories=tuple(inventories),
        outcomes=tuple(outcomes),
        calls=tuple(calls),
        failed_requests=tuple(failed_requests),
        interpretations=tuple(interpretations),
        call_station_products=tuple(call_station_products),
    )
    return plan.finalize(acquisition) if plan.finalize is not None else acquisition


def _series_window_from_fetch(fetch_window: FetchWindow, axis: TimeAxis) -> SeriesWindow:
    return SeriesWindow(
        start=datetime.fromisoformat(fetch_window.start.isoformat()),
        end=datetime.fromisoformat(fetch_window.end.isoformat()),
        axis=axis,
    )
