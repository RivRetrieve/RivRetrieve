"""Request planning, decade routing, row-budgeted batching, and ``:id`` keyset pagination for ``it_lombardia``."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlencode  # noqa: TID251 - URL length estimation only; no network access

from rivretrieve._internal.catalogues.verified_json import load_verified_catalogue_json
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
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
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
    failure_targets_for_consumers,
    merge_fetch_windows,
)
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SourceSeries,
    reuse_known_series,
    stable_id,
)
from rivretrieve._internal.time_axis import TimeAxis
from rivretrieve._internal.transport import HttpMethod, ReplaySafety, TransportRequest

from .config import (
    ARCHIVE_DECADE1_END_DATE,
    ARCHIVE_DECADE2_END_DATE,
    ARCHIVE_DECADE2_START_DATE,
    ARCHIVE_DECADE3_START_DATE,
    ARCHIVE_MIN_DATE,
    ItLombardiaArchiveCoordinates,
    ItLombardiaLiveCoordinates,
    ItLombardiaRequestCoordinates,
    LombardyViewId,
)
from .parse import (
    build_consumer_settlement,
    decode_socrata_rows_payload,
    empty_rows_frame,
    partition_socrata_rows,
    resolve_sensor_id,
    retrieved_at_from_payload,
    window_from_payload,
)
from .plugin import PROVIDER_ID, SOCRATA_SERVICE_ID
from .series import LIVE_EXPECTED_OPERATOR_CODE, parse_socrata_rows, source_series

SOCRATA_BASE_URL = "https://www.dati.lombardia.it/resource"
SERVICE_ID = SOCRATA_SERVICE_ID

DEFAULT_BATCH_SIZE = 25
MAX_URL_LENGTH = 2000
DEFAULT_PAGE_SIZE = 50_000
WORST_CASE_ROWS_PER_SENSOR_DAY = 288
_PAGE_CURSOR_PLACEHOLDER = "row-0000-0000~00000000-0000-0000-0000"

ARCHIVE_SELECT_COLUMNS = ":id,idsensore,data,valore,stato"
LIVE_SELECT_COLUMNS = ":id,idsensore,data,valore,stato,idoperatore"

_PRE_1998_END_EP = WindowEndpoint(1997, 12, 31, 23, 59, 59, 999999)
_DECADE1_START_EP = WindowEndpoint(ARCHIVE_MIN_DATE.year, ARCHIVE_MIN_DATE.month, ARCHIVE_MIN_DATE.day, 0, 0, 0, 0)
_DECADE1_END_EP = WindowEndpoint(
    ARCHIVE_DECADE1_END_DATE.year, ARCHIVE_DECADE1_END_DATE.month, ARCHIVE_DECADE1_END_DATE.day, 23, 59, 59, 999999
)
_DECADE2_START_EP = WindowEndpoint(
    ARCHIVE_DECADE2_START_DATE.year, ARCHIVE_DECADE2_START_DATE.month, ARCHIVE_DECADE2_START_DATE.day, 0, 0, 0, 0
)
_DECADE2_END_EP = WindowEndpoint(
    ARCHIVE_DECADE2_END_DATE.year, ARCHIVE_DECADE2_END_DATE.month, ARCHIVE_DECADE2_END_DATE.day, 23, 59, 59, 999999
)
_DECADE3_START_EP = WindowEndpoint(
    ARCHIVE_DECADE3_START_DATE.year, ARCHIVE_DECADE3_START_DATE.month, ARCHIVE_DECADE3_START_DATE.day, 0, 0, 0, 0
)


@lru_cache(maxsize=4)
def load_sensor_ids(catalogue: Path | None = None) -> Mapping[str, Mapping[str, str]]:
    """Verify and load packaged ``catalogue/sensor_ids.json`` against ``croissant.json`` digest."""
    catalogue_dir = catalogue if catalogue is not None else Path(__file__).with_name("catalogue")
    raw = load_verified_catalogue_json(catalogue_dir, "sensor_ids.json", label=str(PROVIDER_ID))
    parsed: dict[str, Mapping[str, str]] = {}
    for station_id, entry in raw.items():
        if not isinstance(station_id, str) or not station_id.strip() or not isinstance(entry, Mapping):
            raise FatalContractError(f"{PROVIDER_ID} sensor_ids.json invalid station entry for {station_id!r}")
        sensors: dict[str, str] = {}
        for quantity, sensor_id in entry.items():
            if not isinstance(quantity, str) or quantity not in ("stage", "discharge"):
                raise FatalContractError(
                    f"{PROVIDER_ID} sensor_ids.json unsupported quantity {quantity!r} for station {station_id!r}"
                )
            if (
                not isinstance(sensor_id, str)
                or not sensor_id.strip()
                or sensor_id != sensor_id.strip()
                or any(ch in sensor_id for ch in ("'", "\r", "\n"))
            ):
                raise FatalContractError(
                    f"{PROVIDER_ID} sensor_ids.json invalid {quantity!r} sensor_id {sensor_id!r} for {station_id!r}"
                )
            sensors[quantity] = sensor_id
        if "stage" not in sensors:
            raise FatalContractError(f"{PROVIDER_ID} sensor_ids.json missing 'stage' sensor for {station_id!r}")
        parsed[station_id] = MappingProxyType(sensors)
    return MappingProxyType(parsed)


def _date_iso(endpoint: WindowEndpoint) -> str:
    return f"{endpoint.year:04d}-{endpoint.month:02d}-{endpoint.day:02d}"


def _inclusive_days(start: WindowEndpoint, end: WindowEndpoint) -> int:
    start_d = date(start.year, start.month, start.day)
    end_d = date(end.year, end.month, end.day)
    return max(1, (end_d - start_d).days + 1)


def _soql_string_list(values: tuple[str, ...]) -> str:
    return ",".join(f"'{value}'" for value in values)


def _build_base_where(
    *,
    sensor_ids: tuple[str, ...],
    is_live: bool,
    start_date: str,
    stop_date: str,
) -> str:
    sensor_clause = (
        f"idsensore = '{sensor_ids[0]}'" if len(sensor_ids) == 1 else f"idsensore IN ({_soql_string_list(sensor_ids)})"
    )
    clauses = [sensor_clause]
    if is_live:
        clauses.append(f"idoperatore = '{LIVE_EXPECTED_OPERATOR_CODE}'")
    clauses.append(f"data >= '{start_date}T00:00:00.000'")
    clauses.append(f"data <= '{stop_date}T23:59:59.999'")
    return " AND ".join(clauses)


def _build_socrata_request(
    *,
    view_id: LombardyViewId,
    is_live: bool,
    base_where: str,
    after_id: str | None = None,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> TransportRequest:
    where = base_where if after_id is None else f"({base_where}) AND :id > '{after_id}'"
    select = LIVE_SELECT_COLUMNS if is_live else ARCHIVE_SELECT_COLUMNS
    return TransportRequest(
        method=HttpMethod.GET,
        url=f"{SOCRATA_BASE_URL}/{view_id}.json",
        params={
            "$select": select,
            "$where": where,
            "$order": ":id",
            "$limit": str(page_size),
        },
        headers={"Accept": "application/json"},
        replay_safety=ReplaySafety.SAFE,
    )


def _estimate_url_length(request: TransportRequest) -> int:
    query = urlencode(request.params or {})
    return len(request.url) + (1 + len(query) if query else 0)


def _clamp_window(window: FetchWindow, low: WindowEndpoint | None, high: WindowEndpoint | None) -> FetchWindow | None:
    start = window.start if low is None else max(window.start, low)
    end = window.end if high is None else min(window.end, high)
    if start > end:
        return None
    return _make_fetch_window(start, end)


def _rendered_bounds(rendered: RenderedWindow, fallback: FetchWindow) -> FetchWindow:
    return rendered.bounds if rendered.bounds is not None else fallback


@dataclass(frozen=True, slots=True)
class _PlannedTarget:
    need: ConsumerNeed
    sensor_id: str
    window: FetchWindow


@dataclass(slots=True)
class _LombardiaChainState:
    """Mutable per-chain state across ``:id`` keyset pages for one Socrata request."""

    sensor_ids: Mapping[str, Mapping[str, str]]
    base_where: str | None = None
    view_id: LombardyViewId | None = None
    is_live: bool = False
    page_limit: int = DEFAULT_PAGE_SIZE
    observed_pairs: set[tuple[str, ProductId]] = field(default_factory=set)
    known_by_pair: dict[tuple[str, ProductId], dict[str, SourceSeries]] = field(default_factory=dict)
    failed_pairs: dict[tuple[str, ProductId], str] = field(default_factory=dict)
    structural_failure_reason: str | None = None


def _extract_request_param(payload: Payload, key: str) -> str:
    params = payload.origin.request_parameters
    if isinstance(params, UnknownOriginFact):
        raise FatalContractError(f"{PROVIDER_ID} Socrata payload origin is missing request_parameters[{key!r}]")
    raw = params.get(key)
    if not isinstance(raw, str) or not raw:
        raise FatalContractError(
            f"{PROVIDER_ID} Socrata request parameter {key!r} must be a non-empty string, got {raw!r}"
        )
    return raw


def _step_chain(
    state_obj: object,
    payload: Payload,
    consumers: tuple[ConsumerNeed, ...],
    config: ProviderConfig,
) -> BatchPageStep:
    del config
    if not isinstance(state_obj, _LombardiaChainState):
        raise FatalContractError(f"{PROVIDER_ID} pagination chain state has unexpected type")

    coords = payload.source_coordinates.value
    if not isinstance(coords, ItLombardiaRequestCoordinates):
        raise FatalContractError(f"{PROVIDER_ID} paginated payload has invalid source coordinates: {coords!r}")

    if state_obj.base_where is None:
        state_obj.base_where = _extract_request_param(payload, "$where")
        state_obj.view_id = coords.view_id
        state_obj.is_live = coords.is_live
        raw_limit = _extract_request_param(payload, "$limit")
        try:
            state_obj.page_limit = int(raw_limit)
        except ValueError as exc:
            raise FatalContractError(f"{PROVIDER_ID} Socrata $limit must be an integer, got {raw_limit!r}") from exc
        if state_obj.page_limit < 1:
            raise FatalContractError(f"{PROVIDER_ID} Socrata $limit must be positive, got {state_obj.page_limit!r}")

    expected_by_sensor: dict[str, tuple[str, ProductId]] = {}
    sensor_by_pair: dict[tuple[str, ProductId], str] = {}
    for need in consumers:
        pair = (need.station, need.product)
        sensor_id = resolve_sensor_id(need.station, need.product, state_obj.sensor_ids)
        if sensor_id in expected_by_sensor:
            raise FatalContractError(
                f"{PROVIDER_ID} duplicate sensor_id {sensor_id!r} across batch consumers "
                f"{expected_by_sensor[sensor_id]!r} and {pair!r}"
            )
        expected_by_sensor[sensor_id] = pair
        sensor_by_pair[pair] = sensor_id

    raw_rows: list[Mapping[str, object]] = []
    partitioned: dict[tuple[str, ProductId], list[Mapping[str, object]]] = {}
    try:
        raw_rows = decode_socrata_rows_payload(payload.content)
        partitioned = partition_socrata_rows(raw_rows, expected_by_sensor)

        page_window = window_from_payload(payload)
        page_retrieved_at = retrieved_at_from_payload(payload)
        page_calls = (payload.acquisition_id,)
        interpretations: dict[tuple[str, ProductId], ParsedSeries] = {}
        for need in consumers:
            pair = (need.station, need.product)
            if pair in state_obj.failed_pairs:
                interpretations[pair] = ParsedSeries(empty_rows_frame(), (), (), ())
                continue
            pair_rows = partitioned.get(pair)
            if not pair_rows:
                interpretations[pair] = ParsedSeries(empty_rows_frame(), (), (), ())
                continue
            known_tuple = tuple(state_obj.known_by_pair[pair].values())
            try:
                decoded = parse_socrata_rows(
                    pair_rows,
                    station_id=need.station,
                    product_id=str(need.product),
                    expected_sensor_id=sensor_by_pair[pair],
                    known_series=known_tuple,
                )
            except UnsupportedSourceStructureError as error:
                state_obj.failed_pairs[pair] = str(error)
                interpretations[pair] = ParsedSeries(empty_rows_frame(), (), (), ())
                continue
            series_def = decoded.series
            state_obj.observed_pairs.add(pair)
            state_obj.known_by_pair[pair][series_def.series_id] = series_def
            outcome = RetrievalOutcome(
                outcome_id=stable_id(
                    payload.acquisition_id,
                    need.station,
                    str(need.product),
                    series_def.series_id,
                    "success",
                ),
                series_id=series_def.series_id,
                station_id=need.station,
                product_id=str(need.product),
                window=page_window,
                status=OutcomeStatus.SUCCESS,
                facts_ids=tuple(f.facts_id for f in series_def.facts),
                reason=None,
                retrieved_at=page_retrieved_at,
                calls=page_calls,
            )
            interpretations[pair] = ParsedSeries(
                rows=decoded.rows,
                series=(series_def,),
                inventories=(),
                outcomes=(outcome,),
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
                    f"{PROVIDER_ID} Socrata full page has missing or unsafe :id cursor {raw_last_id!r}"
                )
            if state_obj.view_id is None:
                raise FatalContractError(f"{PROVIDER_ID} pagination chain missing view_id")
            next_request = _build_socrata_request(
                view_id=state_obj.view_id,
                is_live=state_obj.is_live,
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
        state_obj.structural_failure_reason = reason
        return BatchPageStep(
            interpretations={
                (need.station, need.product): ParsedSeries(empty_rows_frame(), (), (), ()) for need in consumers
            },
            stop_reason=reason,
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
    if not isinstance(state_obj, _LombardiaChainState):
        raise FatalContractError(f"{PROVIDER_ID} pagination chain state has unexpected type")
    if not page_acq.payloads:
        return ChainFinalization()

    first_payload = page_acq.payloads[0]
    last_payload = page_acq.payloads[-1]
    chunk_window = window_from_payload(first_payload)
    retrieved_at = retrieved_at_from_payload(last_payload)
    calls = tuple(dict.fromkeys(page_acq.calls))

    if page_acq.stop_reason is not None:
        failure_reason = state_obj.structural_failure_reason
        if failure_reason is None:
            return ChainFinalization()
        all_series: dict[str, SourceSeries] = {}
        outcomes = []
        issues: list[Issue] = []
        for need in consumers:
            pair = (need.station, need.product)
            product_str = str(need.product)
            known = tuple(state_obj.known_by_pair.get(pair, {}).values()) or need.known_series
            definition = reuse_known_series(source_series(need.station, product_str), known)
            all_series[definition.series_id] = definition
            outcome = RetrievalOutcome(
                outcome_id=stable_id(first_payload.acquisition_id, need.station, product_str, "failed", *calls),
                series_id=definition.series_id,
                station_id=need.station,
                product_id=product_str,
                window=chunk_window,
                status=OutcomeStatus.FAILED,
                facts_ids=tuple(f.facts_id for f in definition.facts),
                reason=failure_reason,
                retrieved_at=retrieved_at,
                calls=calls,
            )
            outcomes.append(outcome)
            issues.append(
                Issue(
                    severity="error",
                    code="source.unsupported_structure",
                    message=failure_reason,
                    details={
                        "station_id": need.station,
                        "product_id": product_str,
                        "outcome_id": outcome.outcome_id,
                    },
                    provider_id=PROVIDER_ID,
                )
            )
        return ChainFinalization(
            series=tuple(all_series.values()),
            outcomes=tuple(outcomes),
            issues=tuple(issues),
            suppress_default_unresolved=True,
        )

    all_series: dict[str, SourceSeries] = {}
    inventories = []
    outcomes = []
    issues: list[Issue] = []
    for need in consumers:
        pair = (need.station, need.product)
        failure_reason = state_obj.failed_pairs.get(pair)
        if failure_reason is not None:
            product_str = str(need.product)
            known = tuple(state_obj.known_by_pair[pair].values())
            definition = reuse_known_series(source_series(need.station, product_str), known)
            all_series[definition.series_id] = definition
            outcome = RetrievalOutcome(
                outcome_id=stable_id(first_payload.acquisition_id, need.station, product_str, "failed", *calls),
                series_id=definition.series_id,
                station_id=need.station,
                product_id=product_str,
                window=chunk_window,
                status=OutcomeStatus.FAILED,
                facts_ids=tuple(f.facts_id for f in definition.facts),
                reason=failure_reason,
                retrieved_at=retrieved_at,
                calls=calls,
            )
            outcomes.append(outcome)
            issues.append(
                Issue(
                    severity="error",
                    code="source.unsupported_structure",
                    message=failure_reason,
                    details={
                        "station_id": need.station,
                        "product_id": product_str,
                        "outcome_id": outcome.outcome_id,
                    },
                    provider_id=PROVIDER_ID,
                )
            )
            continue
        observed = pair in state_obj.observed_pairs
        known = tuple(state_obj.known_by_pair[pair].values())
        definition, inventory, pair_outcomes = build_consumer_settlement(
            station=need.station,
            product=need.product,
            window=chunk_window,
            observed=observed,
            known_series=known,
            acquisition_id=first_payload.acquisition_id,
            calls=calls,
            retrieved_at=retrieved_at,
            emit_observed_success=False,
        )
        all_series[definition.series_id] = definition
        inventories.append(inventory)
        outcomes.extend(pair_outcomes)

    return ChainFinalization(
        series=tuple(all_series.values()),
        inventories=tuple(inventories),
        outcomes=tuple(outcomes),
        issues=tuple(issues),
        sanitize_pairs=frozenset(state_obj.failed_pairs),
    )


def _on_cycle(consumers: tuple[ConsumerNeed, ...]) -> tuple[str, tuple[Issue, ...]]:
    reason = f"{PROVIDER_ID} Socrata :id keyset cursor repeated without advancing"
    issue = Issue(
        severity="error",
        code="source.acquisition_incomplete",
        message=reason,
        details={"stations": sorted({need.station for need in consumers})},
        provider_id=PROVIDER_ID,
    )
    return reason, (issue,)


class ItLombardiaRequestPlanner:
    """Plan decade-routed, row-budgeted, ``:id`` keyset paginated ARPA Lombardia Socrata requests."""

    def __init__(self, sensor_ids: Mapping[str, Mapping[str, str]]) -> None:
        self._sensor_ids: Mapping[str, Mapping[str, str]] = MappingProxyType(
            {station: MappingProxyType(dict(mapping)) for station, mapping in sensor_ids.items()}
        )
        self._pagination = BatchPaginationSpec(
            init_chain=self._init_chain,
            step_chain=_step_chain,
            finalize_chain=_finalize_chain,
            on_cycle=_on_cycle,
            stop_policy=PaginationStopPolicy.SANITIZE_AND_UNRESOLVED,
        )

    def _init_chain(self, consumers: tuple[ConsumerNeed, ...], config: ProviderConfig) -> _LombardiaChainState:
        del config
        state = _LombardiaChainState(sensor_ids=self._sensor_ids)
        for need in consumers:
            pair = (need.station, need.product)
            state.known_by_pair[pair] = {item.series_id: item for item in need.known_series}
        return state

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

        policy = effective_service_policy(SERVICE_ID)
        batch_size = policy.batch_size if (policy is not None and policy.batch_size is not None) else DEFAULT_BATCH_SIZE
        page_limit = policy.page_size if (policy is not None and policy.page_size is not None) else DEFAULT_PAGE_SIZE
        row_budget = max(1, int(0.8 * page_limit))

        # Bucket targets by (view_id, is_live, start_date, stop_date) so same-table/same-window
        # consumers (including stage_live + discharge_live on 647i-nhxk) pack cleanly together.
        buckets: dict[tuple[LombardyViewId, bool, str, str], list[_PlannedTarget]] = {}
        pre_1998_tails: dict[
            tuple[str, ProductId, LombardyViewId, str],
            tuple[ConsumerNeed, list[FetchWindow]],
        ] = {}

        def _add_target(
            view_id: LombardyViewId, is_live: bool, need: ConsumerNeed, sensor_id: str, window: FetchWindow
        ) -> None:
            key = (view_id, is_live, _date_iso(window.start), _date_iso(window.end))
            buckets.setdefault(key, []).append(_PlannedTarget(need=need, sensor_id=sensor_id, window=window))

        for need in needs:
            try:
                configured = config.products[need.product]
            except KeyError as exc:
                raise FatalContractError(
                    f"{PROVIDER_ID} product is absent from provider config: {need.product}"
                ) from exc
            if not need.rendered:
                raise FatalContractError(f"{PROVIDER_ID} observation request requires rendered windows: {need.product}")
            sensor_id = resolve_sensor_id(need.station, need.product, self._sensor_ids)
            coords = configured.coordinates.value
            if isinstance(coords, ItLombardiaArchiveCoordinates):
                for rendered in need.rendered:
                    if rendered.stop is None:
                        raise FatalContractError(
                            f"{PROVIDER_ID} archive rendered window requires an inclusive stop date"
                        )
                    bounds = _rendered_bounds(rendered, need.fetch_window)

                    pre = _clamp_window(bounds, None, _PRE_1998_END_EP)
                    if pre is not None:
                        entry = pre_1998_tails.setdefault(
                            (need.station, need.product, coords.view_pre_2011, sensor_id),
                            (need, []),
                        )
                        entry[1].append(pre)

                    d1 = _clamp_window(bounds, _DECADE1_START_EP, _DECADE1_END_EP)
                    if d1 is not None:
                        _add_target(coords.view_pre_2011, False, need, sensor_id, d1)

                    d2 = _clamp_window(bounds, _DECADE2_START_EP, _DECADE2_END_EP)
                    if d2 is not None:
                        _add_target(coords.view_2011_2020, False, need, sensor_id, d2)

                    d3 = _clamp_window(bounds, _DECADE3_START_EP, None)
                    if d3 is not None:
                        _add_target(coords.view_from_2021, False, need, sensor_id, d3)
            elif isinstance(coords, ItLombardiaLiveCoordinates):
                for rendered in need.rendered:
                    if rendered.stop is None:
                        raise FatalContractError(f"{PROVIDER_ID} live rendered window requires an inclusive stop date")
                    bounds = _rendered_bounds(rendered, need.fetch_window)
                    _add_target(coords.view_id, True, need, sensor_id, bounds)
            else:
                raise FatalContractError(f"{PROVIDER_ID} unsupported product coordinates: {coords!r}")

        for (_station, _product, view_id, sensor_id), (need, tail_windows) in pre_1998_tails.items():
            merged_tail = merge_fetch_windows(tail_windows)
            _add_target(view_id, False, need, sensor_id, merged_tail)

        # Deterministic chronological order across buckets.
        ordered_keys = sorted(buckets.keys(), key=lambda k: (k[2], k[3], k[0], k[1]))

        requests: list[PlannedObservationRequest] = []
        for view_id, is_live, start_date, stop_date in ordered_keys:
            targets = buckets[(view_id, is_live, start_date, stop_date)]
            # Deduplicate identical (station, product) within a bucket while preserving order.
            seen_pairs: set[tuple[str, ProductId]] = set()
            unique_targets: list[_PlannedTarget] = []
            for item in targets:
                pair = (item.need.station, item.need.product)
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    unique_targets.append(item)

            days = _inclusive_days(unique_targets[0].window.start, unique_targets[0].window.end)
            est_rows_per_sensor = max(1, days * WORST_CASE_ROWS_PER_SENSOR_DAY)
            max_by_rows = max(1, row_budget // est_rows_per_sensor)
            selector = BatchSelector(max_items=min(batch_size, max_by_rows), max_url_length=MAX_URL_LENGTH)

            def _estimate_url(
                candidate: tuple[_PlannedTarget, ...],
                *,
                _view_id: LombardyViewId = view_id,
                _is_live: bool = is_live,
                _start_date: str = start_date,
                _stop_date: str = stop_date,
                _page_limit: int = page_limit,
            ) -> int:
                where = _build_base_where(
                    sensor_ids=tuple(t.sensor_id for t in candidate),
                    is_live=_is_live,
                    start_date=_start_date,
                    stop_date=_stop_date,
                )
                req = _build_socrata_request(
                    view_id=_view_id,
                    is_live=_is_live,
                    base_where=where,
                    after_id=_PAGE_CURSOR_PLACEHOLDER,
                    page_size=_page_limit,
                )
                return _estimate_url_length(req)

            for batch in selector.pack_batches(unique_targets, estimate_url_length=_estimate_url):
                consumers = tuple(t.need for t in batch)
                sensor_tuple = tuple(t.sensor_id for t in batch)
                fetch_window = merge_fetch_windows([t.window for t in batch])
                where = _build_base_where(
                    sensor_ids=sensor_tuple,
                    is_live=is_live,
                    start_date=start_date,
                    stop_date=stop_date,
                )
                req = _build_socrata_request(
                    view_id=view_id,
                    is_live=is_live,
                    base_where=where,
                    page_size=page_limit,
                )
                requests.append(
                    PlannedObservationRequest(
                        consumers=consumers,
                        request=req,
                        source_coordinates=SourceCoordinates(
                            ItLombardiaRequestCoordinates(
                                view_id=view_id,
                                is_live=is_live,
                                sensor_ids=sensor_tuple,
                            )
                        ),
                        fetch_window=fetch_window,
                        acquisition_axis=TimeAxis.NATIVE,
                        failure_targets=failure_targets_for_consumers(consumers),
                        service_id=SERVICE_ID,
                        pagination=self._pagination,
                    )
                )

        return ObservationPlan(requests=tuple(requests))


__all__ = [
    "ARCHIVE_SELECT_COLUMNS",
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_PAGE_SIZE",
    "LIVE_SELECT_COLUMNS",
    "MAX_URL_LENGTH",
    "SERVICE_ID",
    "SOCRATA_BASE_URL",
    "WORST_CASE_ROWS_PER_SENSOR_DAY",
    "ItLombardiaRequestPlanner",
    "load_sensor_ids",
]
