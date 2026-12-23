"""Request planning, batching, epoch routing, and ``:id`` keyset pagination for Spain (Catalonia) ACA (``es_aca``)."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlencode  # noqa: TID251 - URL length estimation only; no network access

from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.page_acquisition import PageAcquisition
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.es_aca.config import (
    DAILY_VIEW_ID,
    FIVE_MIN_EARLY_END_DATE,
    FIVE_MIN_EARLY_VIEW_ID,
    FIVE_MIN_LATE_VIEW_ID,
    FIVE_MIN_MAX_DATE,
    FIVE_MIN_MIN_DATE,
    FIVE_MIN_SPLIT_DATE,
    EsAcaDailyCoordinates,
    EsAcaFiveMinCoordinates,
    EsAcaRequestCoordinates,
)
from rivretrieve._internal.providers.es_aca.parse import (
    build_consumer_settlement,
    decode_socrata_rows_payload,
    empty_rows_frame,
    partition_socrata_rows,
    retrieved_at_from_payload,
    window_from_payload,
)
from rivretrieve._internal.providers.es_aca.series import (
    PROVIDER_ID,
    parse_socrata_rows,
    product_spec,
)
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
    failure_targets_for_consumers,
    merge_fetch_windows,
)
from rivretrieve._internal.source_series import OutcomeStatus, ParsedSeries, RetrievalOutcome, SourceSeries, stable_id
from rivretrieve._internal.time_axis import TimeAxis
from rivretrieve._internal.transport import HttpMethod, ReplaySafety, TransportRequest

SOCRATA_BASE_URL = "https://analisi.transparenciacatalunya.cat/resource"
SERVICE_ID = "es_aca.socrata"

DAILY_MAX_STATIONS = 10
DAILY_MAX_URL_LENGTH = 2000
PAGE_SIZE = 50_000

DAILY_SELECT_COLUMNS = (
    ":id,dia,codi_estacio,tipus_variable,codi_variable,descripcio_variable,nivell_qualitat,valor,unitat_mesura"
)
FIVE_MIN_SELECT_COLUMNS = (
    ":id,dia,hora,codi_estacio,tipus_variable,codi_variable,descripcio_variable,nivell_qualitat,valor,unitat_mesura"
)

_PROVIDER_ID = ProviderId(PROVIDER_ID)
_EARLY_START_EP = WindowEndpoint(FIVE_MIN_MIN_DATE.year, FIVE_MIN_MIN_DATE.month, FIVE_MIN_MIN_DATE.day, 0, 0, 0, 0)
_EARLY_END_EP = WindowEndpoint(
    FIVE_MIN_EARLY_END_DATE.year, FIVE_MIN_EARLY_END_DATE.month, FIVE_MIN_EARLY_END_DATE.day, 23, 59, 59, 999999
)
_LATE_START_EP = WindowEndpoint(
    FIVE_MIN_SPLIT_DATE.year, FIVE_MIN_SPLIT_DATE.month, FIVE_MIN_SPLIT_DATE.day, 0, 0, 0, 0
)
_LATE_END_EP = WindowEndpoint(
    FIVE_MIN_MAX_DATE.year, FIVE_MIN_MAX_DATE.month, FIVE_MIN_MAX_DATE.day, 23, 59, 59, 999999
)
_PRE_END_EP = WindowEndpoint(1995, 12, 31, 23, 59, 59, 999999)
_POST_START_EP = WindowEndpoint(2020, 1, 1, 0, 0, 0, 0)


def _validate_station_id(station_id: str) -> str:
    clean = station_id.strip()
    if not clean or clean != station_id or "'" in clean or "\n" in clean or "\r" in clean:
        raise FatalContractError(f"Unsupported es_aca station identifier {station_id!r}")
    return clean


def _soql_string_list(values: tuple[str, ...]) -> str:
    return ",".join(f"'{value}'" for value in values)


def _date_iso(endpoint: WindowEndpoint) -> str:
    return f"{endpoint.year:04d}-{endpoint.month:02d}-{endpoint.day:02d}"


def _build_base_where(
    *,
    stations: tuple[str, ...],
    tipus_variables: tuple[Literal["Cabal riu", "Nivell riu"], ...],
    start_date: str,
    stop_date: str,
) -> str:
    station_clause = (
        f"codi_estacio = '{stations[0]}'" if len(stations) == 1 else f"codi_estacio IN ({_soql_string_list(stations)})"
    )
    var_clause = (
        f"tipus_variable = '{tipus_variables[0]}'"
        if len(tipus_variables) == 1
        else f"tipus_variable IN ({_soql_string_list(tipus_variables)})"
    )
    return f"{station_clause} AND {var_clause} AND dia >= '{start_date}T00:00:00' AND dia <= '{stop_date}T23:59:59.999'"


def _build_socrata_request(
    *,
    view_id: Literal["hprm-xuw7", "mmzz-keb8", "9evs-b5nk"],
    cadence: Literal["daily", "5min"],
    base_where: str,
    after_id: str | None = None,
    page_size: int | None = None,
) -> TransportRequest:
    limit = PAGE_SIZE if page_size is None else page_size
    where = base_where if after_id is None else f"({base_where}) AND :id > '{after_id}'"
    select = DAILY_SELECT_COLUMNS if cadence == "daily" else FIVE_MIN_SELECT_COLUMNS
    return TransportRequest(
        method=HttpMethod.GET,
        url=f"{SOCRATA_BASE_URL}/{view_id}.json",
        params={
            "$select": select,
            "$where": where,
            "$order": ":id",
            "$limit": str(limit),
        },
        headers={"Accept": "application/json"},
        replay_safety=ReplaySafety.SAFE,
    )


def _estimate_url_length(request: TransportRequest) -> int:
    query = urlencode(request.params or {})
    return len(request.url) + (1 + len(query) if query else 0)


def _ordered_tipus_variables(products: set[ProductId]) -> tuple[Literal["Cabal riu", "Nivell riu"], ...]:
    ordered: list[Literal["Cabal riu", "Nivell riu"]] = []
    for candidate in ("Cabal riu", "Nivell riu"):
        if any(product_spec(str(pid)).tipus_variable == candidate for pid in products):
            ordered.append(candidate)
    if not ordered:
        raise FatalContractError(f"es_aca request has no valid tipus_variable for products {products!r}")
    return tuple(ordered)


def _clamp_window(window: FetchWindow, low: WindowEndpoint | None, high: WindowEndpoint | None) -> FetchWindow | None:
    start = window.start if low is None else max(window.start, low)
    end = window.end if high is None else min(window.end, high)
    if start > end:
        return None
    return _make_fetch_window(start, end)


def _rendered_bounds(rendered: RenderedWindow, fallback: FetchWindow) -> FetchWindow:
    return rendered.bounds if rendered.bounds is not None else fallback


@dataclass(slots=True)
class _EsAcaChainState:
    """Mutable per-chain state across ``:id`` keyset pages for one Socrata request."""

    base_where: str | None = None
    view_id: Literal["hprm-xuw7", "mmzz-keb8", "9evs-b5nk"] | None = None
    cadence: Literal["daily", "5min"] | None = None
    page_limit: int = PAGE_SIZE
    observed_series: dict[tuple[str, ProductId], dict[str, SourceSeries]] = field(default_factory=dict)
    known_by_pair: dict[tuple[str, ProductId], dict[str, SourceSeries]] = field(default_factory=dict)


def _init_chain(consumers: tuple[ConsumerNeed, ...], config: ProviderConfig) -> _EsAcaChainState:
    del config
    state = _EsAcaChainState(page_limit=PAGE_SIZE)
    for need in consumers:
        pair = (need.station, need.product)
        state.observed_series[pair] = {}
        state.known_by_pair[pair] = {item.series_id: item for item in need.known_series}
    return state


def _extract_request_param(payload: Payload, key: str) -> str:
    params = payload.origin.request_parameters
    if isinstance(params, UnknownOriginFact):
        raise FatalContractError(f"es_aca Socrata payload origin is missing request_parameters[{key!r}]")
    raw = params.get(key)
    if not isinstance(raw, str) or not raw:
        raise FatalContractError(f"es_aca Socrata request parameter {key!r} must be a non-empty string, got {raw!r}")
    return raw


def _step_chain(
    state_obj: object,
    payload: Payload,
    consumers: tuple[ConsumerNeed, ...],
    config: ProviderConfig,
) -> BatchPageStep:
    del config
    if not isinstance(state_obj, _EsAcaChainState):
        raise FatalContractError("es_aca pagination chain state has unexpected type")

    coords = payload.source_coordinates.value
    if not isinstance(coords, EsAcaRequestCoordinates):
        raise FatalContractError(f"es_aca paginated payload has invalid source coordinates: {coords!r}")

    if state_obj.base_where is None:
        state_obj.base_where = _extract_request_param(payload, "$where")
        state_obj.view_id = coords.view_id
        state_obj.cadence = coords.cadence
        raw_limit = _extract_request_param(payload, "$limit")
        try:
            state_obj.page_limit = int(raw_limit)
        except ValueError as exc:
            raise FatalContractError(f"es_aca Socrata $limit must be an integer, got {raw_limit!r}") from exc
        if state_obj.page_limit < 1:
            raise FatalContractError(f"es_aca Socrata $limit must be positive, got {state_obj.page_limit!r}")

    expected_pairs: dict[tuple[str, str], tuple[str, ProductId]] = {
        (need.station, product_spec(str(need.product)).tipus_variable): (need.station, need.product)
        for need in consumers
    }

    raw_rows: list[Mapping[str, object]] = []
    partitioned: dict[tuple[str, ProductId], list[Mapping[str, object]]] = {}
    try:
        raw_rows = decode_socrata_rows_payload(payload.content)
        partitioned = partition_socrata_rows(raw_rows, expected_pairs)

        page_window = window_from_payload(payload)
        page_retrieved_at = retrieved_at_from_payload(payload)
        page_calls = (payload.acquisition_id,)
        interpretations: dict[tuple[str, ProductId], ParsedSeries] = {}
        for need in consumers:
            pair = (need.station, need.product)
            pair_rows = partitioned.get(pair)
            if not pair_rows:
                # Emit an empty unsettled ParsedSeries so page_interpreted=True on empty pages
                # (preventing fallback re-parse while leaving zero-row consumers unsettled until finalize_chain).
                interpretations[pair] = ParsedSeries(empty_rows_frame(), (), (), ())
                continue
            known_tuple = tuple(state_obj.known_by_pair[pair].values())
            decoded = parse_socrata_rows(
                pair_rows,
                station_id=need.station,
                product_id=str(need.product),
                known_series=known_tuple,
            )
            page_outcomes: list[RetrievalOutcome] = []
            for item in decoded.series:
                state_obj.observed_series[pair][item.series_id] = item
                state_obj.known_by_pair[pair][item.series_id] = item
                page_outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            payload.acquisition_id,
                            need.station,
                            str(need.product),
                            item.series_id,
                            "success",
                        ),
                        series_id=item.series_id,
                        station_id=need.station,
                        product_id=str(need.product),
                        window=page_window,
                        status=OutcomeStatus.SUCCESS,
                        facts_ids=tuple(f.facts_id for f in item.facts),
                        reason=None,
                        retrieved_at=page_retrieved_at,
                        calls=page_calls,
                    )
                )
            interpretations[pair] = ParsedSeries(
                rows=decoded.rows,
                series=decoded.series,
                inventories=(),
                outcomes=tuple(page_outcomes),
                annotations=decoded.annotations,
            )

        next_request: TransportRequest | None = None
        cursor_key: Hashable | None = None
        if len(raw_rows) >= state_obj.page_limit:
            raw_last_id = raw_rows[-1].get(":id")
            if (
                not isinstance(raw_last_id, str)
                or not raw_last_id.strip()
                or any(ch in raw_last_id for ch in ("'", "\r", "\n"))
            ):
                raise UnsupportedSourceStructureError(
                    f"es_aca Socrata full page has missing or unsafe :id cursor {raw_last_id!r}"
                )
            assert state_obj.view_id is not None and state_obj.cadence is not None
            next_request = _build_socrata_request(
                view_id=state_obj.view_id,
                cadence=state_obj.cadence,
                base_where=state_obj.base_where,
                after_id=raw_last_id,
                page_size=state_obj.page_limit,
            )
            cursor_key = raw_last_id

        return BatchPageStep(
            interpretations=interpretations,
            next_request=next_request,
            cursor_key=cursor_key,
        )
    except UnsupportedSourceStructureError as error:
        reason = str(error)
        issue = Issue(
            severity="error",
            code="source.unsupported_structure",
            message=reason,
            details={
                "view_id": coords.view_id,
                "stations": sorted({need.station for need in consumers}),
            },
            provider_id=_PROVIDER_ID,
        )
        return BatchPageStep(
            interpretations={},
            stop_reason=reason,
            issues=(issue,),
        )
    finally:
        raw_rows.clear()
        partitioned.clear()


def _finalize_chain(
    state_obj: object,
    page_acq: PageAcquisition,
    consumers: tuple[ConsumerNeed, ...],
    config: ProviderConfig,
) -> ChainFinalization:
    del config
    if not isinstance(state_obj, _EsAcaChainState):
        raise FatalContractError("es_aca pagination chain state has unexpected type")
    if page_acq.stop_reason is not None or not page_acq.payloads:
        return ChainFinalization()

    first_payload = page_acq.payloads[0]
    last_payload = page_acq.payloads[-1]
    chunk_window = window_from_payload(first_payload)
    retrieved_at = retrieved_at_from_payload(last_payload)
    calls = tuple(dict.fromkeys(page_acq.calls))

    all_series: dict[str, SourceSeries] = {}
    inventories = []
    outcomes = []
    for need in consumers:
        pair = (need.station, need.product)
        observed = tuple(state_obj.observed_series[pair].values())
        known = tuple(state_obj.known_by_pair[pair].values())
        settled_series, inventory, pair_outcomes = build_consumer_settlement(
            station=need.station,
            product=need.product,
            window=chunk_window,
            scope=need.scope,
            observed_series=observed,
            known_series=known,
            acquisition_id=first_payload.acquisition_id,
            calls=calls,
            retrieved_at=retrieved_at,
            emit_observed_success=False,
        )
        for item in settled_series:
            all_series[item.series_id] = item
        inventories.append(inventory)
        outcomes.extend(pair_outcomes)

    return ChainFinalization(
        series=tuple(all_series.values()),
        inventories=tuple(inventories),
        outcomes=tuple(outcomes),
    )


def _on_cycle(consumers: tuple[ConsumerNeed, ...]) -> tuple[str, tuple[Issue, ...]]:
    reason = "es_aca Socrata :id keyset cursor repeated without advancing"
    issue = Issue(
        severity="error",
        code="source.acquisition_incomplete",
        message=reason,
        details={"stations": sorted({need.station for need in consumers})},
        provider_id=_PROVIDER_ID,
    )
    return reason, (issue,)


_SOCRATA_PAGINATION = BatchPaginationSpec(
    init_chain=_init_chain,
    step_chain=_step_chain,
    finalize_chain=_finalize_chain,
    on_cycle=_on_cycle,
    stop_policy=PaginationStopPolicy.SANITIZE_AND_UNRESOLVED,
)


class EsAcaRequestPlanner:
    """Plan batched daily and epoch-routed 5-minute Socrata queries with ``:id`` keyset pagination."""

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

        # Daily buckets keyed by rendered (start, stop) date pair -> station -> list[ConsumerNeed]
        daily_buckets: dict[tuple[str, str], dict[str, list[tuple[ConsumerNeed, FetchWindow]]]] = {}
        # 5-minute per-station slices grouped by (station, view_id, sub_window)
        five_min_in_range: dict[
            tuple[str, Literal["mmzz-keb8", "9evs-b5nk"], FetchWindow],
            list[ConsumerNeed],
        ] = {}
        # 5-minute out-of-range tails per (station, product, side) -> list[FetchWindow]
        five_min_tails: dict[tuple[str, ProductId, Literal["pre", "post"]], tuple[ConsumerNeed, list[FetchWindow]]] = {}

        for need in needs:
            clean_station = _validate_station_id(need.station)
            try:
                configured = config.products[need.product]
            except KeyError as exc:
                raise FatalContractError(f"es_aca product is absent from provider config: {need.product}") from exc
            if not need.rendered:
                raise FatalContractError(f"es_aca observation request requires rendered windows: {need.product}")

            coords = configured.coordinates.value
            if isinstance(coords, EsAcaDailyCoordinates):
                for rendered in need.rendered:
                    if rendered.stop is None:
                        raise FatalContractError("es_aca daily rendered window requires an inclusive stop date")
                    bounds = _rendered_bounds(rendered, need.fetch_window)
                    bucket = daily_buckets.setdefault((rendered.start, rendered.stop), {})
                    bucket.setdefault(clean_station, []).append((need, bounds))
            elif isinstance(coords, EsAcaFiveMinCoordinates):
                for rendered in need.rendered:
                    if rendered.stop is None:
                        raise FatalContractError("es_aca 5-minute rendered window requires an inclusive stop date")
                    bounds = _rendered_bounds(rendered, need.fetch_window)

                    pre = _clamp_window(bounds, None, _PRE_END_EP)
                    if pre is not None:
                        entry = five_min_tails.setdefault((clean_station, need.product, "pre"), (need, []))
                        entry[1].append(pre)

                    early = _clamp_window(bounds, _EARLY_START_EP, _EARLY_END_EP)
                    if early is not None:
                        five_min_in_range.setdefault((clean_station, FIVE_MIN_EARLY_VIEW_ID, early), []).append(need)

                    late = _clamp_window(bounds, _LATE_START_EP, _LATE_END_EP)
                    if late is not None:
                        five_min_in_range.setdefault((clean_station, FIVE_MIN_LATE_VIEW_ID, late), []).append(need)

                    post = _clamp_window(bounds, _POST_START_EP, None)
                    if post is not None:
                        entry = five_min_tails.setdefault((clean_station, need.product, "post"), (need, []))
                        entry[1].append(post)
            else:
                raise FatalContractError(f"es_aca unsupported product coordinates: {coords!r}")

        requests: list[PlannedObservationRequest] = []
        batch_selector = BatchSelector(max_items=DAILY_MAX_STATIONS, max_url_length=DAILY_MAX_URL_LENGTH)

        # 1. Daily batched requests on hprm-xuw7 (<= 10 stations, grouped by exact requested tipus_variable subset)
        for (start_str, stop_str), station_map in daily_buckets.items():
            by_var_subset: dict[tuple[Literal["Cabal riu", "Nivell riu"], ...], list[str]] = {}
            for sid, items in station_map.items():
                var_subset = _ordered_tipus_variables({need.product for need, _ in items})
                by_var_subset.setdefault(var_subset, []).append(sid)

            for tipus_vars, subset_stations in by_var_subset.items():
                station_ids = tuple(subset_stations)

                def _estimate_daily_url(
                    candidate: tuple[str, ...],
                    *,
                    _tipus_vars: tuple[Literal["Cabal riu", "Nivell riu"], ...] = tipus_vars,
                    _start: str = start_str,
                    _stop: str = stop_str,
                ) -> int:
                    base_where = _build_base_where(
                        stations=candidate,
                        tipus_variables=_tipus_vars,
                        start_date=_start,
                        stop_date=_stop,
                    )
                    req = _build_socrata_request(view_id=DAILY_VIEW_ID, cadence="daily", base_where=base_where)
                    return _estimate_url_length(req)

                for station_batch in batch_selector.pack_batches(station_ids, estimate_url_length=_estimate_daily_url):
                    batch_items = [item for sid in station_batch for item in station_map[sid]]
                    consumers = tuple(need for need, _ in batch_items)
                    fetch_window = merge_fetch_windows([win for _, win in batch_items])
                    base_where = _build_base_where(
                        stations=station_batch,
                        tipus_variables=tipus_vars,
                        start_date=start_str,
                        stop_date=stop_str,
                    )
                    req = _build_socrata_request(view_id=DAILY_VIEW_ID, cadence="daily", base_where=base_where)
                    requests.append(
                        PlannedObservationRequest(
                            consumers=consumers,
                            request=req,
                            source_coordinates=SourceCoordinates(
                                EsAcaRequestCoordinates(
                                    view_id=DAILY_VIEW_ID,
                                    cadence="daily",
                                    tipus_variables=tipus_vars,
                                )
                            ),
                            fetch_window=fetch_window,
                            acquisition_axis=TimeAxis.NATIVE,
                            failure_targets=failure_targets_for_consumers(consumers),
                            service_id=SERVICE_ID,
                            pagination=_SOCRATA_PAGINATION,
                        )
                    )

        # 2. Collapse 5-minute out-of-range tails per (station, view_id, merged_tail_window) for joint Q+H single probes
        collapsed_tail_requests: dict[
            tuple[str, Literal["mmzz-keb8", "9evs-b5nk"], FetchWindow],
            list[ConsumerNeed],
        ] = {}
        for (station, _product, side), (need, tail_windows) in five_min_tails.items():
            merged_tail = merge_fetch_windows(tail_windows)
            view_id: Literal["mmzz-keb8", "9evs-b5nk"] = (
                FIVE_MIN_EARLY_VIEW_ID if side == "pre" else FIVE_MIN_LATE_VIEW_ID
            )
            collapsed_tail_requests.setdefault((station, view_id, merged_tail), []).append(need)

        # 3. Emit all 5-minute single-station joint Q+H requests in chronological order per station
        all_five_min: list[tuple[str, Literal["mmzz-keb8", "9evs-b5nk"], FetchWindow, tuple[ConsumerNeed, ...]]] = []
        for (station, view_id, window), need_list in five_min_in_range.items():
            all_five_min.append((station, view_id, window, tuple(need_list)))
        for (station, view_id, window), need_list in collapsed_tail_requests.items():
            all_five_min.append((station, view_id, window, tuple(need_list)))

        # Preserve station encounter order, sorting each station's disjoint windows chronologically.
        station_order: dict[str, int] = {}
        for station, _view_id, _window, _consumers in all_five_min:
            station_order.setdefault(station, len(station_order))
        all_five_min.sort(key=lambda item: (station_order[item[0]], item[2].start, item[2].end, item[1]))

        for station, view_id, window, consumers in all_five_min:
            tipus_vars = _ordered_tipus_variables({need.product for need in consumers})
            base_where = _build_base_where(
                stations=(station,),
                tipus_variables=tipus_vars,
                start_date=_date_iso(window.start),
                stop_date=_date_iso(window.end),
            )
            req = _build_socrata_request(view_id=view_id, cadence="5min", base_where=base_where)
            requests.append(
                PlannedObservationRequest(
                    consumers=consumers,
                    request=req,
                    source_coordinates=SourceCoordinates(
                        EsAcaRequestCoordinates(
                            view_id=view_id,
                            cadence="5min",
                            tipus_variables=tipus_vars,
                        )
                    ),
                    fetch_window=window,
                    acquisition_axis=TimeAxis.NATIVE,
                    failure_targets=failure_targets_for_consumers(consumers),
                    service_id=SERVICE_ID,
                    pagination=_SOCRATA_PAGINATION,
                )
            )

        return ObservationPlan(requests=tuple(requests))


__all__ = [
    "DAILY_MAX_STATIONS",
    "DAILY_MAX_URL_LENGTH",
    "DAILY_SELECT_COLUMNS",
    "FIVE_MIN_SELECT_COLUMNS",
    "PAGE_SIZE",
    "SERVICE_ID",
    "SOCRATA_BASE_URL",
    "EsAcaRequestPlanner",
]
