"""Acquire Belgium - Wallonia (`be_wal`) KiWIS series lookups and observation chunks."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    SourceCoordinates,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.be_wal.config import (
    BeWalTimeseriesListCoordinates,
    BeWalTimeseriesValuesCoordinates,
)
from rivretrieve._internal.providers.be_wal.parse import (
    interpret_timeseries_list_payload,
    resolve_timeseries_list,
)
from rivretrieve._internal.providers.be_wal.series import (
    KIWIS_NAMESPACE,
    KIWIS_URL,
    PRODUCT_BY_ID,
    ProductSpec,
    reused_series,
    source_series,
    validate_station_id,
    validate_ts_id,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupFailureResult,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    ResolvedLookup,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_acquisition import FailedSourceRequest
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    ParsedSeries,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.time_axis import TimeAxis
from rivretrieve._internal.transport import HttpMethod, Transport, TransportRequest

_JSON_HEADERS = {"Accept": "application/json"}
_LIST_RETURNFIELDS = "ts_id,ts_name,station_no,stationparameter_name,parametertype_name,ts_unitsymbol"
_VALUES_RETURNFIELDS = "Timestamp,Value,Quality Code,Quality Code Name"
_VALUES_MD_RETURNFIELDS = "ts_id,ts_name,station_no,stationparameter_name,parametertype_name,ts_unitsymbol"


def _resolve_from_known(
    station: str,
    product: ProductId,
    pair_scope: SeriesScope,
    known_series: tuple[SourceSeries, ...],
) -> str | None:
    """Return ``KiWIS.ts_id`` when ``known_series`` uniquely matches the active pair scope."""
    matched = [
        item
        for item in known_series
        if item.station_id == station
        and item.product_id == str(product)
        and item.identity.namespace == KIWIS_NAMESPACE
        and item.identity.published_id is not None
        and pair_scope.matches(item)
    ]
    if not matched:
        return None
    if len(matched) != 1:
        raise FatalContractError(
            f"be_wal known_series has multiple matching identities for ({station!r}, {str(product)!r})"
        )
    published_id = matched[0].identity.published_id
    assert published_id is not None
    return validate_ts_id(published_id)


def _pair_scope(need: ConsumerNeed) -> SeriesScope:
    return need.scope.model_copy(
        update={
            "provider_ids": ("be_wal",),
            "station_ids": (need.station,),
            "product_ids": (str(need.product),),
        }
    )


def _validate_needs(
    needs: tuple[ConsumerNeed, ...],
    config: ProviderConfig,
) -> list[tuple[ConsumerNeed, SeriesScope, ProductSpec]]:
    if not needs:
        raise FatalContractError("be_wal fetch requires at least one station and product")
    validated: list[tuple[ConsumerNeed, SeriesScope, ProductSpec]] = []
    for need in needs:
        validate_station_id(need.station)
        try:
            product_config = config.products[need.product]
        except KeyError as error:
            raise FatalContractError(f"be_wal product is absent from provider config: {need.product}") from error
        coords = product_config.coordinates.value
        if not isinstance(coords, BeWalTimeseriesValuesCoordinates) or coords.product_id != str(need.product):
            raise FatalContractError(f"be_wal product has invalid source coordinates: {need.product}")
        spec = PRODUCT_BY_ID.get(str(need.product))
        if spec is None:
            raise FatalContractError(f"be_wal product lacks series specification: {need.product}")
        if not need.rendered:
            raise FatalContractError(f"be_wal product requires at least one rendered window: {need.product}")
        for window in need.rendered:
            if window.bounds is None or window.stop is None:
                raise FatalContractError(f"be_wal rendered window requires closed bounds and stop: {need.product}")
        pair_scope = _pair_scope(need)
        validated.append((replace(need, scope=pair_scope), pair_scope, spec))
    return validated


def _resolve_timeseries_list_payload(
    _payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
) -> tuple[str | None, Mapping[tuple[str, ProductId], ParsedSeries]]:
    pair_key, pair_payload = next(iter(pair_payloads.items()))
    list_interp = interpret_timeseries_list_payload(pair_payload, config)
    resolved_ts_id = list_interp.resolved_ts_id if list_interp.scope_matched else None
    grouped: dict[tuple[str, ProductId], ParsedSeries] = {pair_key: list_interp.parsed}
    for extra_key, extra_payload in pair_payloads.items():
        if extra_key != pair_key:
            grouped[extra_key] = interpret_timeseries_list_payload(extra_payload, config).parsed
    return resolved_ts_id, grouped


@dataclass(frozen=True, slots=True)
class _PlannedPairSpec:
    need: ConsumerNeed
    ts_id: str
    target: SourceSeries
    prereq_ids: tuple[str, ...]
    expected_requests: int
    unrestricted_scope: SeriesScope
    requested_window: SeriesWindow


def _finalize_acquisition(
    acquisition: SourceAcquisition,
    pair_specs: Mapping[tuple[str, str], _PlannedPairSpec],
) -> SourceAcquisition:
    payloads_by_pair: dict[tuple[str, str], list[Payload]] = {}
    for item in acquisition.value:
        if len(item.station_products) != 1 or not isinstance(
            item.source_coordinates.value, BeWalTimeseriesValuesCoordinates
        ):
            continue
        station, product = item.station_products[0]
        payloads_by_pair.setdefault((station, str(product)), []).append(item)

    failures_by_pair: dict[tuple[str, str], list[FailedSourceRequest]] = {}
    for failure in acquisition.failed_requests:
        failures_by_pair.setdefault((failure.series.station_id, failure.series.product_id), []).append(failure)

    definitions: dict[str, SourceSeries] = {item.series_id: item for item in acquisition.series}
    inventories: list[InventorySnapshot] = list(acquisition.inventories)

    for pair_key, spec in pair_specs.items():
        station, product = pair_key
        pair_payloads = payloads_by_pair.get(pair_key, [])
        if not pair_payloads:
            continue
        definitions[spec.target.series_id] = spec.target
        pair_failures = failures_by_pair.get(pair_key, [])
        is_complete = not pair_failures and len(pair_payloads) == spec.expected_requests
        instants = tuple(
            item.origin.retrieved_at for item in pair_payloads if isinstance(item.origin.retrieved_at, datetime)
        )
        inventories.append(
            InventorySnapshot(
                snapshot_id=stable_id(
                    "be_wal",
                    "kiwis-pair-inventory",
                    station,
                    product,
                    spec.ts_id,
                    spec.requested_window.model_dump_json(),
                    *(item.acquisition_id for item in pair_payloads),
                ),
                scope=spec.unrestricted_scope,
                members=(spec.target.series_id,),
                member_facts=((spec.target.series_id, tuple(fact.facts_id for fact in spec.target.facts)),),
                completeness=InventoryCompleteness.COMPLETE if is_complete else InventoryCompleteness.INCOMPLETE,
                access=f"KiWIS getTimeseriesValues ts_id={spec.ts_id}",
                origin="response",
                acquired_at=max(instants) if instants else None,
                window=spec.requested_window,
                evidence=tuple(
                    f"source-call:{cid}" for cid in (*spec.prereq_ids, *(item.acquisition_id for item in pair_payloads))
                ),
            )
        )

    return replace(
        acquisition,
        series=tuple(definitions.values()),
        inventories=tuple(inventories),
    )


class BeWalRequestPlanner:
    """Declarative request planner for SPW KiWIS ``getTimeseriesList`` and ``getTimeseriesValues``."""

    def plan_lookups(self, needs: tuple[ConsumerNeed, ...], config: ProviderConfig) -> tuple[PlannedLookup, ...]:
        lookups: list[PlannedLookup] = []
        for need, pair_scope, spec in _validate_needs(needs, config):
            if _resolve_from_known(need.station, need.product, pair_scope, need.known_series) is not None:
                continue
            lookups.append(
                PlannedLookup(
                    key=("be_wal_tslist", need.station, need.product),
                    consumers=(need,),
                    request=TransportRequest(
                        method=HttpMethod.GET,
                        url=KIWIS_URL,
                        params={
                            "service": "kisters",
                            "type": "queryServices",
                            "datasource": "0",
                            "request": "getTimeseriesList",
                            "station_no": need.station,
                            "ts_name": spec.native_id,
                            "format": "json",
                            "returnfields": _LIST_RETURNFIELDS,
                        },
                        headers=_JSON_HEADERS,
                    ),
                    source_coordinates=SourceCoordinates(
                        BeWalTimeseriesListCoordinates(str(need.product), spec.native_id)
                    ),
                    fetch_window=need.fetch_window,
                    axis=TimeAxis.UTC,
                    window_in_identity=False,
                    emit_payload=True,
                    service_id="be_wal.kiwis",
                    resolve_payload=_resolve_timeseries_list_payload,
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
        pair_specs: dict[tuple[str, str], _PlannedPairSpec] = {}

        for need, pair_scope, _spec in _validate_needs(needs, config):
            ts_id = _resolve_from_known(need.station, need.product, pair_scope, need.known_series)
            prereq_ids: tuple[str, ...] = ()
            resolved_series: SourceSeries | None = None

            if ts_id is None:
                resolution = lookups.get((("be_wal_tslist", need.station, need.product), need.station, need.product))
                if resolution is None or isinstance(resolution, LookupFailureResult):
                    continue
                if not isinstance(resolution, ResolvedLookup) or not isinstance(resolution.value, str):
                    # Reused list_interp.parsed (or fallback parse) classifies FAILED, NO_MATCH, and scope mismatch.
                    continue
                ts_id = resolution.value
                prereq_ids = (resolution.acquisition_id,) if resolution.acquisition_id else ()
                if resolution.parsed is not None and resolution.parsed.series:
                    resolved_series = resolution.parsed.series[0]

            obs_coords = BeWalTimeseriesValuesCoordinates(str(need.product), ts_id=ts_id)
            target = (
                resolved_series
                if resolved_series is not None
                else reused_series(
                    source_series(need.station, str(need.product), ts_id=ts_id, origin="mapping"),
                    need.known_series,
                )
            )

            for window in need.rendered:
                assert window.bounds is not None and window.stop is not None
                requests.append(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=TransportRequest(
                            method=HttpMethod.GET,
                            url=KIWIS_URL,
                            params={
                                "service": "kisters",
                                "type": "queryServices",
                                "datasource": "0",
                                "request": "getTimeseriesValues",
                                "ts_id": ts_id,
                                "from": window.start,
                                "to": window.stop,
                                "timezone": "UTC",
                                "format": "json",
                                "metadata": "true",
                                "returnfields": _VALUES_RETURNFIELDS,
                                "md_returnfields": _VALUES_MD_RETURNFIELDS,
                            },
                            headers=_JSON_HEADERS,
                        ),
                        source_coordinates=SourceCoordinates(obs_coords),
                        fetch_window=window.bounds,
                        acquisition_axis=TimeAxis.UTC,
                        prerequisite_acquisition_ids=prereq_ids,
                        failure_targets=(target,),
                        service_id="be_wal.kiwis",
                    )
                )

            requested_window = SeriesWindow(
                start=datetime.fromisoformat(need.fetch_window.start.isoformat()),
                end=datetime.fromisoformat(need.fetch_window.end.isoformat()),
                axis=TimeAxis.UTC,
            )
            pair_specs[(need.station, str(need.product))] = _PlannedPairSpec(
                need=need,
                ts_id=ts_id,
                target=target,
                prereq_ids=prereq_ids,
                expected_requests=len(need.rendered),
                unrestricted_scope=SeriesScope(
                    provider_ids=("be_wal",),
                    station_ids=(need.station,),
                    product_ids=(str(need.product),),
                ),
                requested_window=requested_window,
            )

        return ObservationPlan(
            requests=tuple(requests),
            finalize=lambda acq: _finalize_acquisition(acq, pair_specs),
        )


def fetch(
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    rendered_windows: Mapping[ProductId, tuple[RenderedWindow, ...]],
    fetch_window: FetchWindow,
    config: ProviderConfig,
    transport: Transport,
    *,
    scope: SeriesScope | None = None,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceAcquisition:
    """Acquire SPW KiWIS observation chunks using catalogued or live-resolved ``ts_id`` values."""
    if not stations or not products:
        raise FatalContractError("be_wal fetch requires at least one station and product")
    start = datetime.fromisoformat(fetch_window.start.isoformat())
    end = datetime.fromisoformat(fetch_window.end.isoformat())
    interval = RequestedInterval(start, end, axis=TimeAxis.UTC)
    window = SeriesWindow(start=start, end=end, axis=TimeAxis.UTC)
    needs = tuple(
        ConsumerNeed(
            station=station,
            product=product,
            scope=(
                scope.model_copy(
                    update={
                        "provider_ids": ("be_wal",),
                        "station_ids": (station,),
                        "product_ids": (str(product),),
                    }
                )
                if scope is not None
                else SeriesScope(
                    provider_ids=("be_wal",),
                    station_ids=(station,),
                    product_ids=(str(product),),
                )
            ),
            known_series=known_series,
            interval=interval,
            window=window,
            fetch_window=fetch_window,
            rendered=rendered_windows.get(product, ()),
        )
        for station in stations
        for product in products
    )
    return execute_planned_acquisition(BeWalRequestPlanner(), needs, config, transport)


__all__ = ["BeWalRequestPlanner", "fetch", "resolve_timeseries_list"]
