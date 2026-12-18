"""Acquire Israel Water Authority (``il_iwa``) CKAN DataStore observations via ``SourceRequestPlanner``."""

from __future__ import annotations

import json
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import cast

from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    SourceCoordinates,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.page_acquisition import PageAcquisition
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.il_iwa.config import (
    IlIwaPackageLookupCoordinates,
    IlIwaPackageName,
    IlIwaProductCoordinates,
    IlIwaResourceRouteCoordinates,
)
from rivretrieve._internal.providers.il_iwa.parse import (
    HG_STATION_COL,
    LD_HY_COL,
    LD_STATION_COL,
    MX_STATION_COL,
    build_parsed_series_from_records,
    clamped_resource_window,
    decode_ckan_page,
    empty_intermediate_parsed_series,
    failed_parsed_series,
    resolve_package_lookup,
)
from rivretrieve._internal.providers.il_iwa.series import (
    PROVIDER_ID,
    source_series,
    validate_station_id,
)
from rivretrieve._internal.request_planning import (
    BatchPageStep,
    BatchPaginationSpec,
    BatchSelector,
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    ResolvedLookup,
    effective_service_policy,
    failure_targets_for_consumers,
    merge_fetch_windows,
)
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesWindow,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.transport import HttpMethod, TransportRequest

_PACKAGE_SHOW_URL = "https://data.gov.il/api/3/action/package_show"
_DATASTORE_SEARCH_URL = "https://data.gov.il/api/3/action/datastore_search"
_SERVICE_ID = "il_iwa.data_gov_il"
_DEFAULT_PAGE_SIZE = 10_000
_DEFAULT_MAX_STATION_BATCH = 25
_MAX_HY_FILTER_LD = 20
_MAX_HY_FILTER_HG = 15

_STATION_COL_BY_PACKAGE: dict[IlIwaPackageName, str] = {
    "level_discharge": LD_STATION_COL,
    "hidrograph": HG_STATION_COL,
    "maxdischarge_yearlyvolume": MX_STATION_COL,
}


def _fetch_bounds(need: ConsumerNeed) -> tuple[datetime, datetime]:
    return (
        datetime.fromisoformat(need.fetch_window.start.isoformat()),
        datetime.fromisoformat(need.fetch_window.end.isoformat()),
    )


def _hydrological_years_in_span(start: datetime, end: datetime) -> tuple[str, ...]:
    start_hy = start.year if start.month >= 10 else start.year - 1
    end_hy = end.year if end.month >= 10 else end.year - 1
    if end_hy < start_hy:
        return ()
    return tuple(f"{y}/{y + 1}" for y in range(start_hy, end_hy + 1))


def _route_overlaps(route: IlIwaResourceRouteCoordinates, start: datetime, end: datetime) -> bool:
    if route.period_start is not None and end < route.period_start:
        return False
    return not (route.period_end is not None and start > route.period_end)


def _station_filter_value(stations: tuple[str, ...]) -> int | list[int]:
    ints = [int(validate_station_id(s)) for s in stations]
    return ints[0] if len(ints) == 1 else ints


def _hy_filter_value(hys: tuple[str, ...]) -> str | list[str]:
    return hys[0] if len(hys) == 1 else list(hys)


def _build_datastore_request(
    *,
    resource_id: str,
    filters: Mapping[str, object],
    limit: int,
    offset: int = 0,
) -> TransportRequest:
    return TransportRequest(
        method=HttpMethod.GET,
        url=_DATASTORE_SEARCH_URL,
        params={
            "resource_id": resource_id,
            "filters": json.dumps(filters, ensure_ascii=False, separators=(",", ":")),
            "limit": str(limit),
            "offset": str(offset),
            "sort": "_id asc",
        },
        headers={"Accept": "application/json"},
    )


@dataclass(slots=True)
class _IlIwaChainState:
    route: IlIwaResourceRouteCoordinates | None = None
    is_ld1_headers: bool = False
    expected_total: int | None = None
    total_was_estimated: bool = False
    accumulated_raw_rows: int = 0
    records_by_station: dict[str, list[dict[str, object]]] = field(default_factory=dict)
    call_ids: list[str] = field(default_factory=list)
    retrieved_at: datetime | None = None


def _init_chain(consumers: tuple[ConsumerNeed, ...], config: ProviderConfig) -> _IlIwaChainState:
    del consumers, config
    return _IlIwaChainState()


def _parse_station_key(raw: object) -> str:
    if raw is None or isinstance(raw, bool):
        raise UnsupportedSourceStructureError(f"il_iwa record has invalid station id: {raw!r}")
    if isinstance(raw, int):
        if raw <= 0:
            raise UnsupportedSourceStructureError(f"il_iwa record has non-positive station id: {raw!r}")
        return str(raw)
    try:
        return validate_station_id(str(raw))
    except Exception as exc:
        raise UnsupportedSourceStructureError(f"il_iwa record has invalid station id: {raw!r}") from exc


def _acquisition_issue(station: str, product: ProductId, reason: str) -> Issue:
    return Issue(
        severity="error",
        code="source.acquisition_incomplete",
        message=reason,
        provider_id=ProviderId(PROVIDER_ID),
        details={"station_id": station, "product_id": str(product)},
    )


def _fail_all_consumers(
    consumers: tuple[ConsumerNeed, ...],
    *,
    route: IlIwaResourceRouteCoordinates | None,
    acquisition_id: str,
    retrieved_at: datetime | None,
    calls: tuple[str, ...],
    reason: str,
    code: str = "source.unsupported_structure",
) -> BatchPageStep:
    interpretations: dict[tuple[str, ProductId], ParsedSeries] = {}
    for need in consumers:
        win = clamped_resource_window(need.window, route) if route is not None else need.window
        interpretations[(need.station, need.product)] = failed_parsed_series(
            station=need.station,
            product=need.product,
            scope=need.scope,
            window=win,
            acquisition_id=acquisition_id,
            retrieved_at=retrieved_at,
            calls=calls,
            reason=reason,
            code=code,
        )
    return BatchPageStep(interpretations=interpretations)


def _step_chain(
    state_obj: object,
    payload: Payload,
    consumers: tuple[ConsumerNeed, ...],
    config: ProviderConfig,
) -> BatchPageStep:
    del config
    assert isinstance(state_obj, _IlIwaChainState)
    retrieved_at = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    if retrieved_at is not None:
        state_obj.retrieved_at = retrieved_at
    state_obj.call_ids.append(payload.acquisition_id)
    calls = tuple(dict.fromkeys(state_obj.call_ids))

    coords = payload.source_coordinates.value
    if not isinstance(coords, IlIwaResourceRouteCoordinates):
        return _fail_all_consumers(
            consumers,
            route=None,
            acquisition_id=payload.acquisition_id,
            retrieved_at=retrieved_at,
            calls=calls,
            reason=f"Unexpected il_iwa observation route coordinates: {coords!r}",
        )
    state_obj.route = coords

    try:
        decoded = decode_ckan_page(payload.content, coords.package_name)
    except UnsupportedSourceStructureError as exc:
        return _fail_all_consumers(
            consumers,
            route=coords,
            acquisition_id=payload.acquisition_id,
            retrieved_at=retrieved_at,
            calls=calls,
            reason=str(exc),
        )

    state_obj.is_ld1_headers = decoded.is_ld1_headers
    if state_obj.expected_total is None and decoded.total is not None:
        state_obj.expected_total = decoded.total
        state_obj.total_was_estimated = decoded.total_was_estimated

    station_col = _STATION_COL_BY_PACKAGE[coords.package_name]
    try:
        for rec in decoded.records:
            sid = _parse_station_key(rec.get(station_col))
            state_obj.records_by_station.setdefault(sid, []).append(rec)
    except UnsupportedSourceStructureError as exc:
        return _fail_all_consumers(
            consumers,
            route=coords,
            acquisition_id=payload.acquisition_id,
            retrieved_at=retrieved_at,
            calls=calls,
            reason=str(exc),
        )
    state_obj.accumulated_raw_rows += len(decoded.records)

    raw_req_params = payload.origin.request_parameters
    req_params: dict[str, object] = (
        {str(k): v for k, v in raw_req_params.items()} if isinstance(raw_req_params, Mapping) else {}
    )
    try:
        page_size = int(str(req_params.get("limit", _DEFAULT_PAGE_SIZE)))
        current_offset = int(str(req_params.get("offset", 0)))
    except ValueError:
        page_size = _DEFAULT_PAGE_SIZE
        current_offset = 0

    has_more_pages = len(decoded.records) >= page_size and (
        state_obj.total_was_estimated
        or state_obj.expected_total is None
        or state_obj.accumulated_raw_rows < state_obj.expected_total
    )
    if has_more_pages:
        next_offset = current_offset + page_size
        next_params: dict[str, str | int | float | None] = {
            str(k): v if isinstance(v, (str, int, float)) or v is None else str(v) for k, v in req_params.items()
        }
        next_params["offset"] = str(next_offset)
        next_params["limit"] = str(page_size)
        next_request = TransportRequest(
            method=HttpMethod.GET,
            url=_DATASTORE_SEARCH_URL,
            params=next_params,
            headers={"Accept": "application/json"},
        )
        # Emit empty ParsedSeries on intermediate pages so page_interpreted=True while
        # avoiding cross-page coverage="observations" observation_key overlaps.
        intermediates = {
            (need.station, need.product): empty_intermediate_parsed_series(need.station, need.product)
            for need in consumers
        }
        return BatchPageStep(
            interpretations=intermediates,
            next_request=next_request,
            cursor_key=(coords.resource_id, next_offset),
        )

    # Terminal page: verify exact total completeness when CKAN did not estimate total.
    if (
        not state_obj.total_was_estimated
        and state_obj.expected_total is not None
        and state_obj.accumulated_raw_rows < state_obj.expected_total
    ):
        reason = (
            f"il_iwa CKAN pagination returned {state_obj.accumulated_raw_rows} of "
            f"{state_obj.expected_total} reported records for resource {coords.resource_id}"
        )
        return BatchPageStep(
            interpretations={
                (need.station, need.product): empty_intermediate_parsed_series(need.station, need.product)
                for need in consumers
            },
            stop_reason=reason,
            issues=tuple(_acquisition_issue(need.station, need.product, reason) for need in consumers),
        )

    # Emit one consolidated ParsedSeries per consumer on the terminal page.
    consolidated: dict[tuple[str, ProductId], ParsedSeries] = {}
    for need in consumers:
        station_recs = state_obj.records_by_station.get(need.station, ())
        try:
            consolidated[(need.station, need.product)] = build_parsed_series_from_records(
                station=need.station,
                product=need.product,
                scope=need.scope,
                known_series=need.known_series,
                requested_window=need.window,
                route=coords,
                records=station_recs,
                is_ld1_headers=state_obj.is_ld1_headers,
                acquisition_id=payload.acquisition_id,
                retrieved_at=state_obj.retrieved_at,
                calls=calls,
            )
        except UnsupportedSourceStructureError as exc:
            consolidated[(need.station, need.product)] = failed_parsed_series(
                station=need.station,
                product=need.product,
                scope=need.scope,
                window=clamped_resource_window(need.window, coords),
                acquisition_id=payload.acquisition_id,
                retrieved_at=state_obj.retrieved_at,
                calls=calls,
                reason=str(exc),
            )
    return BatchPageStep(interpretations=consolidated)


def _on_cycle(consumers: tuple[ConsumerNeed, ...]) -> tuple[str, tuple[Issue, ...]]:
    reason = "il_iwa CKAN pagination offset cycle"
    return reason, tuple(_acquisition_issue(need.station, need.product, reason) for need in consumers)


def _clamped_fetch_window(
    consumers: Sequence[ConsumerNeed],
    route: IlIwaResourceRouteCoordinates,
) -> FetchWindow:
    merged = merge_fetch_windows([c.fetch_window for c in consumers])
    start = datetime.fromisoformat(merged.start.isoformat())
    end = datetime.fromisoformat(merged.end.isoformat())
    if route.period_start is not None and start < route.period_start:
        start = route.period_start
    if route.period_end is not None and end > route.period_end:
        end = route.period_end
    if end < start:
        end = start
    return _make_fetch_window(
        WindowEndpoint.from_datetime(start),
        WindowEndpoint.from_datetime(end),
    )


def _build_unresolved_outcome(
    need: ConsumerNeed,
    page_acq: PageAcquisition,
    config: ProviderConfig,
) -> RetrievalOutcome:
    del config
    route: IlIwaResourceRouteCoordinates | None = None
    if page_acq.payloads:
        coords = page_acq.payloads[0].source_coordinates.value
        if isinstance(coords, IlIwaResourceRouteCoordinates):
            route = coords
    bounds: SeriesWindow = clamped_resource_window(need.window, route) if route is not None else need.window
    calls = tuple(dict.fromkeys(page_acq.calls))
    return RetrievalOutcome(
        outcome_id=stable_id(
            "il-iwa-unresolved",
            need.station,
            str(need.product),
            route.resource_id if route is not None else "unknown-route",
            bounds.model_dump_json(),
            *calls,
        ),
        series_id=None,
        station_id=need.station,
        product_id=str(need.product),
        window=bounds,
        status=OutcomeStatus.UNRESOLVED,
        reason=page_acq.stop_reason or "il_iwa paginated CKAN acquisition did not complete",
        facts_ids=(),
        calls=calls,
        coverage="interval",
    )


_PAGINATION_SPEC = BatchPaginationSpec(
    init_chain=_init_chain,
    step_chain=_step_chain,
    build_unresolved_outcome=_build_unresolved_outcome,
    on_cycle=_on_cycle,
)


@dataclass(frozen=True, slots=True)
class IlIwaRequestPlanner:
    """Plan deduplicated ``package_show`` lookups and batched/paginated CKAN DataStore fetches."""

    page_size: int = _DEFAULT_PAGE_SIZE
    max_station_batch: int = _DEFAULT_MAX_STATION_BATCH

    def _partition_by_package(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> dict[IlIwaPackageName, list[ConsumerNeed]]:
        grouped: dict[IlIwaPackageName, list[ConsumerNeed]] = {}
        for need in needs:
            canonical_station = validate_station_id(need.station)
            if canonical_station != need.station:
                raise FatalContractError(
                    f"il_iwa station id must be canonical digits without leading zeros or whitespace: {need.station!r}"
                )
            try:
                product_cfg = config.products[need.product]
            except KeyError as exc:
                raise FatalContractError(f"il_iwa product is absent from provider config: {need.product}") from exc
            if need.rendered != ():
                raise FatalContractError(
                    f"il_iwa source-fixed product received unexpected rendered windows: {need.product}"
                )
            coords = product_cfg.coordinates.value
            if not isinstance(coords, IlIwaProductCoordinates):
                raise FatalContractError(f"il_iwa product has invalid source coordinates: {need.product}")
            grouped.setdefault(coords.package_name, []).append(need)
        return grouped

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        by_pkg = self._partition_by_package(needs, config)
        return tuple(
            PlannedLookup(
                key=("il_iwa_pkg", package_name),
                consumers=tuple(pkg_needs),
                request=TransportRequest(
                    method=HttpMethod.GET,
                    url=_PACKAGE_SHOW_URL,
                    params={"id": package_name},
                    headers={"Accept": "application/json"},
                ),
                source_coordinates=SourceCoordinates(IlIwaPackageLookupCoordinates(package_name)),
                fetch_window=merge_fetch_windows([item.fetch_window for item in pkg_needs]),
                window_in_identity=False,
                emit_payload=True,
                service_id=_SERVICE_ID,
                resolve_payload=resolve_package_lookup,
            )
            for package_name, pkg_needs in by_pkg.items()
        )

    def _effective_limits(self) -> tuple[int, int]:
        policy = effective_service_policy(_SERVICE_ID)
        page_size = policy.page_size if policy is not None and policy.page_size is not None else self.page_size
        batch_cap = (
            min(self.max_station_batch, policy.batch_size)
            if policy is not None and policy.batch_size is not None
            else self.max_station_batch
        )
        return max(1, page_size), max(1, batch_cap)

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        if not needs:
            return ObservationPlan()
        by_pkg = self._partition_by_package(needs, config)
        page_size, batch_cap = self._effective_limits()
        requests: list[PlannedObservationRequest] = []
        definitions: list[SourceSeries] = []

        for package_name, pkg_needs in by_pkg.items():
            resolved_needs: list[tuple[ConsumerNeed, tuple[IlIwaResourceRouteCoordinates, ...], str]] = []
            for need in pkg_needs:
                resolution = lookups.get((("il_iwa_pkg", package_name), need.station, need.product))
                if not isinstance(resolution, ResolvedLookup) or not isinstance(resolution.value, tuple):
                    continue
                routes = cast("tuple[IlIwaResourceRouteCoordinates, ...]", resolution.value)
                resolved_needs.append((need, routes, resolution.acquisition_id))
                definitions.append(source_series(need.station, str(need.product), origin="response"))

            if not resolved_needs:
                continue

            if package_name == "maxdischarge_yearlyvolume":
                # Pack stations into conservative multi-station batches sharing Q + H in one call.
                by_station: dict[str, list[ConsumerNeed]] = {}
                route = resolved_needs[0][1][0]
                prereq_ids = tuple(dict.fromkeys(acq_id for _, _, acq_id in resolved_needs if acq_id))
                for need, _, _ in resolved_needs:
                    by_station.setdefault(need.station, []).append(need)
                station_batches = BatchSelector(max_items=batch_cap).pack_batches(tuple(by_station.keys()))
                for station_batch in station_batches:
                    batch_consumers = tuple(n for sid in station_batch for n in by_station[sid])
                    filters: dict[str, object] = {MX_STATION_COL: _station_filter_value(station_batch)}
                    requests.append(
                        PlannedObservationRequest(
                            consumers=batch_consumers,
                            request=_build_datastore_request(
                                resource_id=route.resource_id,
                                filters=filters,
                                limit=page_size,
                            ),
                            source_coordinates=SourceCoordinates(route),
                            fetch_window=merge_fetch_windows([c.fetch_window for c in batch_consumers]),
                            prerequisite_acquisition_ids=prereq_ids,
                            failure_targets=failure_targets_for_consumers(batch_consumers),
                            service_id=_SERVICE_ID,
                            pagination=_PAGINATION_SPEC,
                        )
                    )
            elif package_name == "level_discharge":
                # Group by (overlapping period resource, bounded HY tuple) and pack multi-station batches.
                ld_groups: dict[
                    tuple[IlIwaResourceRouteCoordinates, tuple[str, ...]],
                    tuple[list[ConsumerNeed], list[str]],
                ] = {}
                for need, routes, acq_id in resolved_needs:
                    fw_start, fw_end = _fetch_bounds(need)
                    for route in routes:
                        if not _route_overlaps(route, fw_start, fw_end):
                            continue
                        eff_start = max(fw_start, route.period_start) if route.period_start is not None else fw_start
                        eff_end = min(fw_end, route.period_end) if route.period_end is not None else fw_end
                        hys = _hydrological_years_in_span(eff_start, eff_end)
                        hy_key = hys if 1 <= len(hys) <= _MAX_HY_FILTER_LD else ()
                        entry = ld_groups.setdefault((route, hy_key), ([], []))
                        entry[0].append(need)
                        if acq_id:
                            entry[1].append(acq_id)

                for (route, hy_key), (group_needs, acq_ids) in ld_groups.items():
                    years_est = len(hy_key) if hy_key else 10
                    safe_batch = min(batch_cap, max(1, page_size // (366 * max(1, years_est))))
                    by_station = {}
                    for need in group_needs:
                        by_station.setdefault(need.station, []).append(need)
                    prereq_ids = tuple(dict.fromkeys(acq_ids))
                    for station_batch in BatchSelector(max_items=safe_batch).pack_batches(tuple(by_station.keys())):
                        batch_consumers = tuple(n for sid in station_batch for n in by_station[sid])
                        filters: dict[str, object] = {LD_STATION_COL: _station_filter_value(station_batch)}
                        if hy_key:
                            filters[LD_HY_COL] = _hy_filter_value(hy_key)
                        requests.append(
                            PlannedObservationRequest(
                                consumers=batch_consumers,
                                request=_build_datastore_request(
                                    resource_id=route.resource_id,
                                    filters=filters,
                                    limit=page_size,
                                ),
                                source_coordinates=SourceCoordinates(route),
                                fetch_window=_clamped_fetch_window(batch_consumers, route),
                                prerequisite_acquisition_ids=prereq_ids,
                                failure_targets=failure_targets_for_consumers(batch_consumers),
                                service_id=_SERVICE_ID,
                                pagination=_PAGINATION_SPEC,
                            )
                        )
            else:
                # hidrograph: per-station chains sharing Q + H in one request, filtered by overlapping HYs.
                hg_groups: dict[
                    tuple[str, IlIwaResourceRouteCoordinates, tuple[str, ...]],
                    tuple[list[ConsumerNeed], list[str]],
                ] = {}
                for need, routes, acq_id in resolved_needs:
                    fw_start, fw_end = _fetch_bounds(need)
                    for route in routes:
                        if not _route_overlaps(route, fw_start, fw_end):
                            continue
                        eff_start = max(fw_start, route.period_start) if route.period_start is not None else fw_start
                        eff_end = min(fw_end, route.period_end) if route.period_end is not None else fw_end
                        hys = _hydrological_years_in_span(eff_start, eff_end)
                        hy_key = hys if 1 <= len(hys) <= _MAX_HY_FILTER_HG else ()
                        entry = hg_groups.setdefault((need.station, route, hy_key), ([], []))
                        entry[0].append(need)
                        if acq_id:
                            entry[1].append(acq_id)

                for (station, route, hy_key), (group_needs, acq_ids) in hg_groups.items():
                    consumers = tuple(group_needs)
                    filters_hg: dict[str, object] = {HG_STATION_COL: int(validate_station_id(station))}
                    if hy_key:
                        filters_hg[LD_HY_COL] = _hy_filter_value(hy_key)
                    requests.append(
                        PlannedObservationRequest(
                            consumers=consumers,
                            request=_build_datastore_request(
                                resource_id=route.resource_id,
                                filters=filters_hg,
                                limit=page_size,
                            ),
                            source_coordinates=SourceCoordinates(route),
                            fetch_window=_clamped_fetch_window(consumers, route),
                            prerequisite_acquisition_ids=tuple(dict.fromkeys(acq_ids)),
                            failure_targets=failure_targets_for_consumers(consumers),
                            service_id=_SERVICE_ID,
                            pagination=_PAGINATION_SPEC,
                        )
                    )

        return ObservationPlan(requests=tuple(requests), series=tuple(definitions))


__all__ = ["IlIwaRequestPlanner"]
