"""Acquire Iceland IMO WISKI Web X (``is_imo``) static Zarr v2 observations via binary-search chunk pruning."""

from __future__ import annotations

from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from types import MappingProxyType

import polars as pl

from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RowsSchema,
    SourceCoordinates,
    WindowEndpoint,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.page_acquisition import PageAcquisition
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.request_planning import (
    BatchPageStep,
    BatchPaginationSpec,
    ChainFinalization,
    ConsumerNeed,
    LookupFailureResult,
    LookupResolution,
    ObservationPlan,
    PaginationStopPolicy,
    PlannedLookup,
    PlannedObservationRequest,
    ResolvedLookup,
    failure_targets_for_consumers,
    merge_fetch_windows,
)
from rivretrieve._internal.source_annotations import AnnotationBundle
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesWindow,
    reuse_known_series,
    stable_id,
)
from rivretrieve._internal.transport import HttpMethod, TransportRequest, TransportResponse

from .config import (
    IMO_FILTERS_BASE_URL,
    FilterFileName,
    IsImoFilterLookupCoordinates,
    IsImoZarrCoordinates,
    filter_file_for_product,
    zarr_store_url,
)
from .parse import (
    FilterLookupEntry,
    decode_data_chunk,
    decode_filter_parquet,
    decode_time_chunk,
    decode_zarr_array_meta,
    decode_zarr_group_attrs,
    parse_zarr_chunk,
)
from .plugin import PROVIDER_ID, WISKIWEB_SERVICE_ID
from .series import (
    EXCLUDED_NON_RIVER_STATIONS,
    source_series,
    spec_for_product,
    validate_station_id,
    verify_or_classify_unit,
)

_SERVICE_ID = WISKIWEB_SERVICE_ID
_FILTER_LOOKUP_KEY = f"{PROVIDER_ID}_filter_parquet"
_HEADERS = {"Accept": "*/*"}
_UTC_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class _FilterLookupResult:
    entries: Mapping[tuple[str, str, str], FilterLookupEntry]
    retrieved_at: datetime | None


_EMPTY_NON_DATA_PARSED = ParsedSeries(
    rows=pl.DataFrame(schema=RowsSchema.polars_schema),
    series=(),
    inventories=(),
    outcomes=(),
    issues=(),
    annotations=AnnotationBundle.empty(),
)


def _endpoint_whole_utc_second(ep: WindowEndpoint) -> int:
    whole_dt = datetime(ep.year, ep.month, ep.day, ep.hour, ep.minute, ep.second, tzinfo=UTC)
    return (whole_dt - _UTC_EPOCH) // timedelta(seconds=1)


def _start_endpoint_to_utc_epoch(ep: WindowEndpoint) -> int:
    """Round start endpoint up (ceil) to the earliest integer UTC second >= ``ep``."""
    return _endpoint_whole_utc_second(ep) + (1 if ep.microsecond > 0 else 0)


def _end_endpoint_to_utc_epoch(ep: WindowEndpoint) -> int:
    """Round end endpoint down (floor) to the latest integer UTC second <= ``ep``."""
    return _endpoint_whole_utc_second(ep)


def _window_from_fetch(fw: FetchWindow, need: ConsumerNeed) -> SeriesWindow:
    start = datetime(
        fw.start.year,
        fw.start.month,
        fw.start.day,
        fw.start.hour,
        fw.start.minute,
        fw.start.second,
        fw.start.microsecond,
    )
    end = datetime(fw.end.year, fw.end.month, fw.end.day, fw.end.hour, fw.end.minute, fw.end.second, fw.end.microsecond)
    return SeriesWindow(start=start, end=end, axis=need.window.axis)


def _get(url: str) -> TransportRequest:
    return TransportRequest(HttpMethod.GET, url, None, _HEADERS)


def _on_filter_parquet_response(
    response: TransportResponse,
    consumers: tuple[ConsumerNeed, ...],
    acquisition_id: str,
    config: ProviderConfig,
) -> ResolvedLookup:
    del config
    try:
        entries = decode_filter_parquet(response.content, content_type=response.content_type)
    except UnsupportedSourceStructureError as error:
        reason = str(error)
        outcomes: list[RetrievalOutcome] = []
        inventories: list[InventorySnapshot] = []
        issues: list[Issue] = []
        evidence = (f"source-call:{acquisition_id}",)
        for need in consumers:
            outcome = RetrievalOutcome(
                outcome_id=stable_id(acquisition_id, need.station, str(need.product), "filter-failed"),
                series_id=None,
                station_id=need.station,
                product_id=str(need.product),
                window=need.window,
                status=OutcomeStatus.FAILED,
                reason=reason,
                retrieved_at=response.retrieved_at,
                calls=(acquisition_id,),
            )
            outcomes.append(outcome)
            inventories.append(
                InventorySnapshot(
                    snapshot_id=stable_id(acquisition_id, need.station, str(need.product), "filter-failed-inv"),
                    scope=need.scope,
                    members=(),
                    completeness=InventoryCompleteness.INCOMPLETE,
                    access="IMO WISKI Web X filter Parquet",
                    origin="response",
                    acquired_at=response.retrieved_at,
                    window=need.window,
                    evidence=evidence,
                    reason=reason,
                )
            )
            issues.append(
                Issue(
                    severity="error",
                    code="source.unsupported_structure",
                    message=reason,
                    details={
                        "station_id": need.station,
                        "product_id": str(need.product),
                        "outcome_id": outcome.outcome_id,
                    },
                    provider_id=PROVIDER_ID,
                )
            )
        return ResolvedLookup(
            value=None,
            acquisition_id=acquisition_id,
            outcomes=tuple(outcomes),
            inventories=tuple(inventories),
            issues=tuple(issues),
        )
    return ResolvedLookup(
        value=_FilterLookupResult(entries=entries, retrieved_at=response.retrieved_at),
        acquisition_id=acquisition_id,
    )


@dataclass(slots=True)
class _ZarrChainState:
    base_url: str
    station_id: str
    product_id: ProductId
    req_start_epoch: int
    req_end_epoch: int
    window: SeriesWindow
    phase: str = "zattrs"
    total_rows: int = 0
    chunk_rows: int = 0
    num_chunks: int = 0
    lo_min: int = 0
    lo_max: int = 0
    hi_min: int = -1
    hi_max: int = -1
    pending_chunk: int = -1
    current_chunk: int = 0
    end_chunk: int = -1
    time_cache: dict[int, array[int]] = field(default_factory=dict)
    bounds_cache: dict[int, tuple[int, int]] = field(default_factory=dict)
    measured_rows: int = 0
    data_chunks_parsed: int = 0
    terminal_empty: bool = False
    terminal_failed_reason: str | None = None


def _valid_rows_for_chunk(state: _ZarrChainState, chunk_idx: int) -> int:
    return min(state.chunk_rows, state.total_rows - chunk_idx * state.chunk_rows)


def _init_zarr_chain(consumers: tuple[ConsumerNeed, ...], config: ProviderConfig) -> _ZarrChainState:
    if len(consumers) != 1:
        raise FatalContractError(f"{PROVIDER_ID} Zarr chain expects a single consumer, got {len(consumers)}")
    need = consumers[0]
    del config
    station_id = validate_station_id(need.station)
    spec_for_product(str(need.product))
    window = _window_from_fetch(need.fetch_window, need)
    return _ZarrChainState(
        base_url="",
        station_id=station_id,
        product_id=need.product,
        req_start_epoch=_start_endpoint_to_utc_epoch(need.fetch_window.start),
        req_end_epoch=_end_endpoint_to_utc_epoch(need.fetch_window.end),
        window=window,
    )


def _fail_step(
    state: _ZarrChainState,
    non_data_interp: dict[tuple[str, ProductId], ParsedSeries],
    reason: str,
) -> BatchPageStep:
    state.terminal_failed_reason = reason
    return BatchPageStep(
        interpretations=non_data_interp,
        stop_reason=reason,
    )


def _record_chunk_bounds(state: _ZarrChainState, chunk_idx: int, times: array[int]) -> None:
    c_min = times[0]
    c_max = times[-1]
    for other_idx, (other_min, other_max) in state.bounds_cache.items():
        if other_idx < chunk_idx and other_max >= c_min:
            raise UnsupportedSourceStructureError(
                f"IMO Zarr chunks {other_idx} and {chunk_idx} violate monotonic timestamp order: {other_max} >= {c_min}"
            )
        if other_idx > chunk_idx and c_max >= other_min:
            raise UnsupportedSourceStructureError(
                f"IMO Zarr chunks {chunk_idx} and {other_idx} violate monotonic timestamp order: {c_max} >= {other_min}"
            )
    state.bounds_cache[chunk_idx] = (c_min, c_max)
    state.time_cache[chunk_idx] = times

    if c_max < state.req_start_epoch:
        state.lo_min = max(state.lo_min, chunk_idx + 1)
    else:
        state.lo_max = min(state.lo_max, chunk_idx)
        if c_min <= state.req_start_epoch:
            state.lo_min = max(state.lo_min, chunk_idx)

    if c_min > state.req_end_epoch:
        state.hi_max = min(state.hi_max, chunk_idx - 1)
    else:
        state.hi_min = max(state.hi_min, chunk_idx)
        if c_max >= state.req_end_epoch:
            state.hi_max = min(state.hi_max, chunk_idx)

    # Tighten lo_max using hi_max so search_lo never probes strictly beyond the upper window bound.
    if state.hi_max + 1 < state.lo_max:
        state.lo_max = max(state.lo_min, state.hi_max + 1)


def _next_binary_search_or_data_step(
    state: _ZarrChainState,
    non_data_interp: dict[tuple[str, ProductId], ParsedSeries],
) -> BatchPageStep:
    if state.lo_min > state.hi_max:
        state.terminal_empty = True
        return BatchPageStep(interpretations=non_data_interp)

    if state.lo_min < state.lo_max:
        probe = (state.lo_min + state.lo_max) // 2
        state.phase = "search_time"
        state.pending_chunk = probe
        url = f"{state.base_url}/time/{probe}"
        return BatchPageStep(interpretations=non_data_interp, next_request=_get(url), cursor_key=("time", probe))

    first_chunk = state.lo_min
    if first_chunk > state.hi_max:
        state.terminal_empty = True
        return BatchPageStep(interpretations=non_data_interp)

    if state.hi_min < state.hi_max:
        probe = (state.hi_min + state.hi_max + 1) // 2
        state.phase = "search_time"
        state.pending_chunk = probe
        url = f"{state.base_url}/time/{probe}"
        return BatchPageStep(interpretations=non_data_interp, next_request=_get(url), cursor_key=("time", probe))

    last_chunk = state.hi_min
    if first_chunk > last_chunk:
        state.terminal_empty = True
        return BatchPageStep(interpretations=non_data_interp)

    state.current_chunk = first_chunk
    state.end_chunk = last_chunk
    return _advance_chunk_fetch(state, non_data_interp)


def _advance_chunk_fetch(
    state: _ZarrChainState,
    interpretations: dict[tuple[str, ProductId], ParsedSeries],
) -> BatchPageStep:
    while state.current_chunk <= state.end_chunk:
        idx = state.current_chunk
        if idx not in state.time_cache:
            state.phase = "fetch_time"
            state.pending_chunk = idx
            url = f"{state.base_url}/time/{idx}"
            return BatchPageStep(interpretations=interpretations, next_request=_get(url), cursor_key=("time", idx))
        times = state.time_cache[idx]
        if bisect_left(times, state.req_start_epoch) >= bisect_right(times, state.req_end_epoch):
            # Decoded time chunk proves window sits inside a recording gap; skip data/{idx}.0 download!
            state.time_cache.pop(idx, None)
            state.current_chunk = idx + 1
            continue
        state.phase = "fetch_data"
        state.pending_chunk = idx
        url = f"{state.base_url}/data/{idx}.0"
        return BatchPageStep(interpretations=interpretations, next_request=_get(url), cursor_key=("data", idx))
    return BatchPageStep(interpretations=interpretations)


def _step_zarr_chain(
    state_obj: object,
    payload: Payload,
    consumers: tuple[ConsumerNeed, ...],
    config: ProviderConfig,
) -> BatchPageStep:
    del consumers, config
    assert isinstance(state_obj, _ZarrChainState)
    coords = payload.source_coordinates.value
    if not isinstance(coords, IsImoZarrCoordinates) or coords.site_no is None:
        raise FatalContractError(f"{PROVIDER_ID} Zarr chain requires resolved IsImoZarrCoordinates, got {coords!r}")

    if not state_obj.base_url:
        state_obj.base_url = zarr_store_url(
            coords.site_no,
            state_obj.station_id,
            spec_for_product(str(state_obj.product_id)),
        )

    pair_key = (state_obj.station_id, state_obj.product_id)
    non_data_interp = {pair_key: _EMPTY_NON_DATA_PARSED}
    ctype = payload.origin.content_type

    try:
        if state_obj.phase == "zattrs":
            decode_zarr_group_attrs(payload.content, content_type=ctype)
            state_obj.phase = "time_zarray"
            url = f"{state_obj.base_url}/time/.zarray"
            return BatchPageStep(interpretations=non_data_interp, next_request=_get(url), cursor_key="time/.zarray")

        if state_obj.phase == "time_zarray":
            t_meta = decode_zarr_array_meta(
                payload.content,
                content_type=ctype,
                expected_dtype="<i8",
                expected_ndim=1,
            )
            state_obj.total_rows = t_meta.shape[0]
            state_obj.chunk_rows = t_meta.chunks[0]
            state_obj.phase = "data_zarray"
            url = f"{state_obj.base_url}/data/.zarray"
            return BatchPageStep(interpretations=non_data_interp, next_request=_get(url), cursor_key="data/.zarray")

        if state_obj.phase == "data_zarray":
            d_meta = decode_zarr_array_meta(
                payload.content,
                content_type=ctype,
                expected_dtype="<f8",
                expected_ndim=2,
                expected_cols=2,
            )
            if d_meta.shape[0] != state_obj.total_rows or d_meta.chunks[0] != state_obj.chunk_rows:
                raise UnsupportedSourceStructureError(
                    f"IMO Zarr data/.zarray shape/chunks {d_meta.shape}/{d_meta.chunks} disagree with "
                    f"time/.zarray ({state_obj.total_rows})/({state_obj.chunk_rows})"
                )
            if state_obj.total_rows == 0 or state_obj.req_start_epoch > state_obj.req_end_epoch:
                state_obj.terminal_empty = True
                return BatchPageStep(interpretations=non_data_interp)
            state_obj.num_chunks = (state_obj.total_rows + state_obj.chunk_rows - 1) // state_obj.chunk_rows
            state_obj.lo_min = 0
            state_obj.lo_max = state_obj.num_chunks
            state_obj.hi_min = -1
            state_obj.hi_max = state_obj.num_chunks - 1
            return _next_binary_search_or_data_step(state_obj, non_data_interp)

        if state_obj.phase == "search_time":
            idx = state_obj.pending_chunk
            times = decode_time_chunk(
                payload.content,
                chunk_rows=state_obj.chunk_rows,
                valid_rows=_valid_rows_for_chunk(state_obj, idx),
                content_type=ctype,
            )
            _record_chunk_bounds(state_obj, idx, times)
            return _next_binary_search_or_data_step(state_obj, non_data_interp)

        if state_obj.phase == "fetch_time":
            idx = state_obj.pending_chunk
            times = decode_time_chunk(
                payload.content,
                chunk_rows=state_obj.chunk_rows,
                valid_rows=_valid_rows_for_chunk(state_obj, idx),
                content_type=ctype,
            )
            _record_chunk_bounds(state_obj, idx, times)
            return _advance_chunk_fetch(state_obj, non_data_interp)

        if state_obj.phase == "fetch_data":
            idx = state_obj.pending_chunk
            times = state_obj.time_cache.pop(idx)
            data_vals = decode_data_chunk(
                payload.content,
                chunk_rows=state_obj.chunk_rows,
                valid_rows=_valid_rows_for_chunk(state_obj, idx),
                content_type=ctype,
            )
            parsed = parse_zarr_chunk(
                payload,
                station_id=state_obj.station_id,
                product_id=state_obj.product_id,
                times=times,
                data_values=data_vals,
                req_start_epoch=state_obj.req_start_epoch,
                req_end_epoch=state_obj.req_end_epoch,
                window=state_obj.window,
                emit_outcome=True,
                emit_inventory=False,
            )
            state_obj.measured_rows += parsed.rows.height
            state_obj.data_chunks_parsed += 1
            state_obj.current_chunk = idx + 1
            return _advance_chunk_fetch(state_obj, {pair_key: parsed})

        raise FatalContractError(f"Unexpected {PROVIDER_ID} Zarr chain phase: {state_obj.phase!r}")
    except UnsupportedSourceStructureError as error:
        return _fail_step(state_obj, non_data_interp, str(error))


def _finalize_zarr_chain(
    state_obj: object,
    page_acq: PageAcquisition,
    consumers: tuple[ConsumerNeed, ...],
    config: ProviderConfig,
) -> ChainFinalization:
    del config
    assert isinstance(state_obj, _ZarrChainState)
    need = consumers[0]
    spec = spec_for_product(str(need.product))
    definition = reuse_known_series(source_series(state_obj.station_id, need.product), need.known_series)
    facts = definition.facts[0]
    calls = tuple(dict.fromkeys(page_acq.calls))

    # Non-transport structural stop: emit FAILED outcome + INCOMPLETE inventory + issue here so
    # SANITIZE_AND_UNRESOLVED sanitizes prior chunks while preserving INCOMPLETE inventory and
    # suppressing a duplicate synthetic UNRESOLVED outcome.
    if state_obj.terminal_failed_reason is not None:
        reason = state_obj.terminal_failed_reason
        outcome = RetrievalOutcome(
            outcome_id=stable_id(
                str(PROVIDER_ID), state_obj.station_id, str(need.product), definition.series_id, "failed", *calls
            ),
            series_id=definition.series_id,
            station_id=state_obj.station_id,
            product_id=str(need.product),
            window=state_obj.window,
            status=OutcomeStatus.FAILED,
            facts_ids=(facts.facts_id,),
            reason=reason,
            retrieved_at=page_acq.retrieved_at,
            calls=calls,
        )
        inventory = InventorySnapshot(
            snapshot_id=stable_id(str(PROVIDER_ID), state_obj.station_id, str(need.product), "failed-inv", *calls),
            scope=need.scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (facts.facts_id,)),),
            completeness=InventoryCompleteness.INCOMPLETE,
            access=f"IMO WISKI Web X Zarr {spec.native_id}",
            origin="response",
            acquired_at=page_acq.retrieved_at,
            window=state_obj.window,
            evidence=tuple(f"source-call:{cid}" for cid in calls) or (f"{PROVIDER_ID}:zarr",),
            reason=reason,
        )
        issue = Issue(
            severity="error",
            code="source.unsupported_structure",
            message=reason,
            details={
                "station_id": state_obj.station_id,
                "product_id": str(need.product),
                "series_id": definition.series_id,
                "outcome_id": outcome.outcome_id,
            },
            provider_id=PROVIDER_ID,
        )
        return ChainFinalization(
            series=(definition,),
            inventories=(inventory,),
            outcomes=(outcome,),
            issues=(issue,),
            suppress_default_unresolved=True,
        )

    # Transport failure or cycle stop: let SANITIZE_AND_UNRESOLVED sanitize partial pages cleanly.
    if not page_acq.completed:
        return ChainFinalization()

    status = OutcomeStatus.SUCCESS if state_obj.measured_rows > 0 else OutcomeStatus.EMPTY
    inventory = InventorySnapshot(
        snapshot_id=stable_id(str(PROVIDER_ID), state_obj.station_id, str(need.product), f"{status.value}-inv", *calls),
        scope=need.scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (facts.facts_id,)),),
        completeness=InventoryCompleteness.COMPLETE,
        access=f"IMO WISKI Web X Zarr {spec.native_id}",
        origin="response",
        acquired_at=page_acq.retrieved_at,
        window=state_obj.window,
        evidence=tuple(f"source-call:{cid}" for cid in calls) or (f"{PROVIDER_ID}:zarr",),
    )
    # When fetch_data chunks ran, each chunk already emitted its ParsedSeries.outcomes entry so the
    # shared driver admits rows, unmeasured-slot annotations, and cache replacements cleanly. Emit
    # chain-level EMPTY only when zero data chunks were fetched (shape=[0], out-of-range, or gap).
    if state_obj.data_chunks_parsed > 0:
        return ChainFinalization(
            series=(definition,),
            inventories=(inventory,),
            outcomes=(),
        )
    outcome = RetrievalOutcome(
        outcome_id=stable_id(
            str(PROVIDER_ID),
            state_obj.station_id,
            str(need.product),
            definition.series_id,
            OutcomeStatus.EMPTY.value,
            *calls,
        ),
        series_id=definition.series_id,
        station_id=state_obj.station_id,
        product_id=str(need.product),
        window=state_obj.window,
        status=OutcomeStatus.EMPTY,
        facts_ids=(facts.facts_id,),
        retrieved_at=page_acq.retrieved_at,
        calls=calls,
    )
    return ChainFinalization(
        series=(definition,),
        inventories=(inventory,),
        outcomes=(outcome,),
    )


def _on_zarr_cycle(consumers: tuple[ConsumerNeed, ...]) -> tuple[str, tuple[Issue, ...]]:
    reason = "IMO Zarr chunk pagination detected a repeated request cursor cycle"
    issues = tuple(
        Issue(
            severity="error",
            code="source.unsupported_structure",
            message=reason,
            details={"station_id": need.station, "product_id": str(need.product)},
            provider_id=PROVIDER_ID,
        )
        for need in consumers
    )
    return reason, issues


_ZARR_PAGINATION = BatchPaginationSpec(
    init_chain=_init_zarr_chain,
    step_chain=_step_zarr_chain,
    finalize_chain=_finalize_zarr_chain,
    on_cycle=_on_zarr_cycle,
    stop_policy=PaginationStopPolicy.SANITIZE_AND_UNRESOLVED,
)


def _no_match_evidence(
    need: ConsumerNeed,
    *,
    reason: str,
    access: str,
    evidence: tuple[str, ...],
    acquisition_id: str | None = None,
    retrieved_at: datetime | None = None,
) -> tuple[RetrievalOutcome, InventorySnapshot]:
    calls = (acquisition_id,) if acquisition_id else ()
    outcome = RetrievalOutcome(
        outcome_id=stable_id(
            str(PROVIDER_ID), "no-match", need.station, str(need.product), need.window.model_dump_json(), *calls
        ),
        series_id=None,
        station_id=need.station,
        product_id=str(need.product),
        window=need.window,
        status=OutcomeStatus.NO_MATCH,
        reason=reason,
        retrieved_at=retrieved_at,
        calls=calls,
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(
            str(PROVIDER_ID), "no-match-inv", need.station, str(need.product), need.window.model_dump_json(), *calls
        ),
        scope=need.scope,
        members=(),
        completeness=InventoryCompleteness.COMPLETE,
        access=access,
        origin="response" if acquisition_id else "catalogue",
        acquired_at=retrieved_at,
        window=need.window,
        evidence=evidence,
        reason=reason,
    )
    return outcome, inventory


class IsImoRequestPlanner:
    """``SourceRequestPlanner`` for Iceland IMO static Zarr v2 observations."""

    def __init__(self, *, station_codes: Mapping[str, str]) -> None:
        self._station_codes: Mapping[str, str] = MappingProxyType(dict(station_codes))

    def _validate_need(self, need: ConsumerNeed, config: ProviderConfig) -> tuple[str, IsImoZarrCoordinates]:
        station_id = validate_station_id(need.station)
        try:
            product_cfg = config.products[need.product]
        except KeyError as error:
            raise FatalContractError(f"{PROVIDER_ID} product is absent from provider config: {need.product}") from error
        coords = product_cfg.coordinates.value
        if not isinstance(coords, IsImoZarrCoordinates):
            raise FatalContractError(f"{PROVIDER_ID} product has invalid source coordinates: {need.product}")
        return station_id, coords

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        by_filter: dict[FilterFileName, list[ConsumerNeed]] = {}
        for need in needs:
            station_id, _ = self._validate_need(need, config)
            if station_id in EXCLUDED_NON_RIVER_STATIONS:
                continue
            if station_id in self._station_codes:
                continue
            filter_file = filter_file_for_product(need.product)
            by_filter.setdefault(filter_file, []).append(need)

        lookups: list[PlannedLookup] = []
        for filter_file, grouped_needs in by_filter.items():
            consumers = tuple(grouped_needs)
            lookups.append(
                PlannedLookup(
                    key=(_FILTER_LOOKUP_KEY, filter_file),
                    consumers=consumers,
                    request=_get(f"{IMO_FILTERS_BASE_URL}/{filter_file}"),
                    source_coordinates=SourceCoordinates(IsImoFilterLookupCoordinates(filter_file)),
                    fetch_window=merge_fetch_windows([item.fetch_window for item in consumers]),
                    window_in_identity=False,
                    emit_payload=False,
                    record_auxiliary_call=True,
                    service_id=_SERVICE_ID,
                    on_response=_on_filter_parquet_response,
                )
            )
        return tuple(lookups)

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        requests: list[PlannedObservationRequest] = []
        definitions = []
        inventories: list[InventorySnapshot] = []
        outcomes: list[RetrievalOutcome] = []
        issues: list[Issue] = []

        for need in needs:
            station_id, coords = self._validate_need(need, config)
            spec = spec_for_product(str(need.product))
            if station_id in EXCLUDED_NON_RIVER_STATIONS:
                outcome, inv = _no_match_evidence(
                    need,
                    reason=f"Station {station_id} is an excluded non-river IMO water body",
                    access=f"{PROVIDER_ID} excluded non-river stations",
                    evidence=(f"catalogue:{PROVIDER_ID}:excluded_non_river_stations",),
                )
                outcomes.append(outcome)
                inventories.append(inv)
                continue

            site_no = self._station_codes.get(station_id)
            prereqs: tuple[str, ...] = ()
            if site_no is None:
                filter_file = filter_file_for_product(need.product)
                resolution = lookups.get(((_FILTER_LOOKUP_KEY, filter_file), need.station, need.product))
                if resolution is None:
                    raise FatalContractError(
                        f"Missing {PROVIDER_ID} filter Parquet resolution for {station_id}/{need.product}"
                    )
                if isinstance(resolution, LookupFailureResult):
                    continue
                if resolution.value is None:
                    # Malformed Parquet already emitted FAILED outcome + issue in _on_filter_parquet_response.
                    continue
                lookup_result = resolution.value
                if not isinstance(lookup_result, _FilterLookupResult):
                    raise FatalContractError(
                        f"Invalid {PROVIDER_ID} filter Parquet resolution value: {type(lookup_result)!r}"
                    )
                retrieved_at = lookup_result.retrieved_at
                entry = lookup_result.entries.get((station_id, spec.stationparameter_name, spec.ts_shortname))
                if not isinstance(entry, FilterLookupEntry):
                    outcome, inv = _no_match_evidence(
                        need,
                        reason=(
                            f"Station {station_id} has no publicly visible IMO {spec.native_id} entry in {filter_file}"
                        ),
                        access=f"IMO WISKI Web X {filter_file}",
                        evidence=(f"source-call:{resolution.acquisition_id}",),
                        acquisition_id=resolution.acquisition_id,
                        retrieved_at=retrieved_at,
                    )
                    outcomes.append(outcome)
                    inventories.append(inv)
                    continue

                # Strict unit verification against Step 3 SeriesMapping before fetching Zarr chunks.
                try:
                    decision = verify_or_classify_unit(
                        str(need.product),
                        "" if entry.unit_symbol is None else entry.unit_symbol,
                    )
                except UnsupportedSourceStructureError as error:
                    reason = str(error)
                    outcome = RetrievalOutcome(
                        outcome_id=stable_id(resolution.acquisition_id, station_id, str(need.product), "unit-failed"),
                        series_id=None,
                        station_id=station_id,
                        product_id=str(need.product),
                        window=need.window,
                        status=OutcomeStatus.FAILED,
                        reason=reason,
                        retrieved_at=retrieved_at,
                        calls=(resolution.acquisition_id,),
                    )
                    outcomes.append(outcome)
                    inventories.append(
                        InventorySnapshot(
                            snapshot_id=stable_id(
                                resolution.acquisition_id, station_id, str(need.product), "unit-failed-inv"
                            ),
                            scope=need.scope,
                            members=(),
                            completeness=InventoryCompleteness.INCOMPLETE,
                            access=f"IMO WISKI Web X {filter_file}",
                            origin="response",
                            acquired_at=retrieved_at,
                            window=need.window,
                            evidence=(f"source-call:{resolution.acquisition_id}",),
                            reason=reason,
                        )
                    )
                    issues.append(
                        Issue(
                            severity="error",
                            code="source.unsupported_structure",
                            message=reason,
                            details={
                                "station_id": station_id,
                                "product_id": str(need.product),
                                "outcome_id": outcome.outcome_id,
                            },
                            provider_id=PROVIDER_ID,
                        )
                    )
                    continue

                if decision.status != "supported":
                    reason = decision.reason or f"Unsupported IMO unit {entry.unit_symbol!r} for {need.product}"
                    definition = reuse_known_series(source_series(station_id, need.product), need.known_series)
                    definitions.append(definition)
                    outcome = RetrievalOutcome(
                        outcome_id=stable_id(resolution.acquisition_id, station_id, str(need.product), "unsupported"),
                        series_id=definition.series_id,
                        station_id=station_id,
                        product_id=str(need.product),
                        window=need.window,
                        status=OutcomeStatus.UNSUPPORTED,
                        facts_ids=(definition.facts[0].facts_id,),
                        reason=reason,
                        retrieved_at=retrieved_at,
                        calls=(resolution.acquisition_id,),
                    )
                    outcomes.append(outcome)
                    inventories.append(
                        InventorySnapshot(
                            snapshot_id=stable_id(
                                resolution.acquisition_id, station_id, str(need.product), "unsupported-inv"
                            ),
                            scope=need.scope,
                            members=(definition.series_id,),
                            member_facts=((definition.series_id, (definition.facts[0].facts_id,)),),
                            completeness=InventoryCompleteness.COMPLETE,
                            access=f"IMO WISKI Web X {filter_file}",
                            origin="response",
                            acquired_at=retrieved_at,
                            window=need.window,
                            evidence=(f"source-call:{resolution.acquisition_id}",),
                            reason=reason,
                        )
                    )
                    continue

                site_no = entry.site_no
                prereqs = (resolution.acquisition_id,)

            resolved_coords = replace(coords, site_no=site_no)
            base_url = zarr_store_url(site_no, station_id, spec)
            target = reuse_known_series(source_series(station_id, need.product), need.known_series)
            requests.append(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=_get(f"{base_url}/.zattrs"),
                    source_coordinates=SourceCoordinates(resolved_coords),
                    fetch_window=need.fetch_window,
                    acquisition_axis=need.window.axis,
                    prerequisite_acquisition_ids=prereqs,
                    failure_targets=failure_targets_for_consumers((need,), (target,)),
                    service_id=_SERVICE_ID,
                    pagination=_ZARR_PAGINATION,
                )
            )

        return ObservationPlan(
            requests=tuple(requests),
            series=tuple(definitions),
            inventories=tuple(inventories),
            outcomes=tuple(outcomes),
            issues=tuple(issues),
        )


__all__ = ["IsImoRequestPlanner"]
