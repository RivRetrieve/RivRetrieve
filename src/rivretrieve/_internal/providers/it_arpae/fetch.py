"""Acquire Italy (Emilia-Romagna) ARPAE-SIMC Eve REST, portata_istantanea.json, and rt_data payloads."""

from __future__ import annotations

import json
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    narrow_payload_for_pair,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.it_arpae.config import (
    ItArpaeEveCoordinates,
    ItArpaePortataIstantaneaCoordinates,
    ItArpaeRtDataCoordinates,
)
from rivretrieve._internal.providers.it_arpae.parse import (
    ItArpaeStationCodeEntry,
    _reuse_series,
    decode_eve_page_with_meta,
    parse_eve_items,
    parse_group,
)
from rivretrieve._internal.providers.it_arpae.series import source_series, validate_station_id
from rivretrieve._internal.request_planning import (
    BatchPageStep,
    BatchPaginationSpec,
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_series import RestrictionKind, SeriesScope, SeriesWindow, SourceSeries, TimeAxis
from rivretrieve._internal.transport import HttpMethod, Transport, TransportRequest

EVE_REST_BASE_URL = "https://apps.arpae.it/REST"
PORTATA_ISTANTANEA_URL = "https://dati-simc.arpae.it/opendata/osservati/portata_istantanea/portata_istantanea.json"
RT_DATA_TIMESERIES_BASE_URL = "https://simc.arpae.it/meteozen/rt_data/timeseries"

EVE_MAX_RESULTS = 50_000
EVE_SORT = '[("reftime",1)]'

_RFC1123_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_RFC1123_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def format_rfc1123_gmt(dt: datetime) -> str:
    """Format a naive UTC ``datetime`` as C-locale RFC-1123 GMT required by Python-Eve ``where`` filters."""
    weekday = _RFC1123_WEEKDAYS[dt.weekday()]
    month = _RFC1123_MONTHS[dt.month - 1]
    return f"{weekday}, {dt.day:02d} {month} {dt.year:04d} {dt.hour:02d}:{dt.minute:02d}:{dt.second:02d} GMT"


def _request_target(
    station: str, product: ProductId, known_series: tuple[SourceSeries, ...]
) -> SourceSeries | SourceRequestTarget:
    matching = tuple(item for item in known_series if item.station_id == station and item.product_id == str(product))
    if len(matching) == 1:
        return matching[0]
    return SourceRequestTarget(station, str(product))


def _endpoint_to_datetime(ep: WindowEndpoint | datetime) -> datetime:
    if isinstance(ep, datetime):
        return ep.replace(tzinfo=None)
    return datetime(ep.year, ep.month, ep.day, ep.hour, ep.minute, ep.second, ep.microsecond)


def _eve_bounds_from_rendered(
    rendered: RenderedWindow, fallback: FetchWindow
) -> tuple[FetchWindow, datetime, datetime]:
    bounds = rendered.bounds if rendered.bounds is not None else fallback
    start_dt = _endpoint_to_datetime(bounds.start)
    end_dt = _endpoint_to_datetime(bounds.end)
    return bounds, start_dt, end_dt


def _build_eve_request(
    collection: str,
    station_id: str,
    start_dt: datetime,
    end_dt: datetime,
    *,
    page: int,
) -> TransportRequest:
    where = {
        "station_id": station_id,
        "reftime": {
            "$gte": format_rfc1123_gmt(start_dt),
            "$lte": format_rfc1123_gmt(end_dt),
        },
    }
    return TransportRequest(
        method=HttpMethod.GET,
        url=f"{EVE_REST_BASE_URL}/{collection}",
        params={
            "where": json.dumps(where, separators=(",", ":")),
            "sort": EVE_SORT,
            "max_results": str(EVE_MAX_RESULTS),
            "page": str(page),
        },
        headers={"Accept": "application/json"},
    )


@dataclass(frozen=True, slots=True)
class _EveChainState:
    """Immutable chain state for one paginated Eve REST station window."""

    station_id: str
    collection: str
    start_dt: datetime
    end_dt: datetime
    known_series: tuple[SourceSeries, ...]
    station_entry: ItArpaeStationCodeEntry | None


class ItArpaeRequestPlanner:
    """Plan ARPAE-SIMC Eve REST paginated queries, shared ``portata_istantanea.json`` fetches, and ``rt_data`` calls."""

    def __init__(self, station_codes: Mapping[str, ItArpaeStationCodeEntry] = MappingProxyType({})) -> None:
        self._station_codes: Mapping[str, ItArpaeStationCodeEntry] = MappingProxyType(dict(station_codes))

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
        requests: list[PlannedObservationRequest] = []
        portata_by_window: dict[FetchWindow, list[ConsumerNeed]] = {}

        for need in needs:
            clean_station = validate_station_id(need.station)
            try:
                configured = config.products[need.product]
            except KeyError as error:
                raise FatalContractError(f"it_arpae product is absent from provider config: {need.product}") from error
            coords = configured.coordinates.value
            if isinstance(coords, ItArpaeEveCoordinates):
                if not need.rendered:
                    raise FatalContractError(f"it_arpae Eve REST product requires rendered windows: {need.product}")
                for rendered in need.rendered:
                    bounds, start_dt, end_dt = _eve_bounds_from_rendered(rendered, need.fetch_window)
                    requests.append(
                        self._plan_eve_request(
                            need=need,
                            station_id=clean_station,
                            coords=coords,
                            bounds=bounds,
                            start_dt=start_dt,
                            end_dt=end_dt,
                        )
                    )
            elif isinstance(coords, ItArpaePortataIstantaneaCoordinates):
                if clean_station not in self._station_codes and "/" not in clean_station:
                    raise FatalContractError(
                        f"it_arpae portata_istantanea route lacks packaged station code for {clean_station!r}"
                    )
                portata_by_window.setdefault(need.fetch_window, []).append(need)
            elif isinstance(coords, ItArpaeRtDataCoordinates):
                requests.append(
                    self._plan_rt_data_request(
                        need=need,
                        station_id=clean_station,
                        coords=coords,
                    )
                )
            else:
                raise FatalContractError(f"it_arpae product has invalid source coordinates: {need.product}")

        for portata_window, portata_consumers in portata_by_window.items():
            consumers = tuple(portata_consumers)
            known = tuple(series for need in consumers for series in need.known_series)
            targets = tuple(_request_target(need.station, need.product, need.known_series) for need in consumers)
            station_codes = self._station_codes
            requests.append(
                PlannedObservationRequest(
                    consumers=consumers,
                    request=TransportRequest(
                        method=HttpMethod.GET,
                        url=PORTATA_ISTANTANEA_URL,
                        headers={"Accept": "application/json,text/plain,*/*"},
                    ),
                    source_coordinates=SourceCoordinates(ItArpaePortataIstantaneaCoordinates()),
                    fetch_window=portata_window,
                    acquisition_axis=TimeAxis.NATIVE,
                    failure_targets=targets,
                    service_id="it_arpae.dati_simc",
                    interpret_group=lambda payload, pair_payloads, cfg, _known=known, _codes=station_codes: parse_group(
                        payload,
                        pair_payloads,
                        cfg,
                        known_series=_known,
                        station_codes=_codes,
                    ),
                )
            )

        return ObservationPlan(requests=tuple(requests))

    def _plan_eve_request(
        self,
        *,
        need: ConsumerNeed,
        station_id: str,
        coords: ItArpaeEveCoordinates,
        bounds: FetchWindow,
        start_dt: datetime,
        end_dt: datetime,
    ) -> PlannedObservationRequest:
        station_entry = self._station_codes.get(station_id)
        known = need.known_series

        def _init_chain(
            consumers: tuple[ConsumerNeed, ...],
            cfg: ProviderConfig,
        ) -> _EveChainState:
            del consumers, cfg
            return _EveChainState(
                station_id=station_id,
                collection=coords.collection,
                start_dt=start_dt,
                end_dt=end_dt,
                known_series=known,
                station_entry=station_entry,
            )

        def _step_chain(
            state_obj: object,
            payload: Payload,
            consumers: tuple[ConsumerNeed, ...],
            cfg: ProviderConfig,
        ) -> BatchPageStep:
            del cfg
            assert isinstance(state_obj, _EveChainState)
            consumer = consumers[0]
            narrowed = narrow_payload_for_pair(payload, state_obj.station_id, consumer.product)
            all_known = (*state_obj.known_series, *narrowed.known_series)
            try:
                items, meta_max_results = decode_eve_page_with_meta(payload.content)
                parsed = parse_eve_items(
                    items,
                    station_id=state_obj.station_id,
                    product_id=consumer.product,
                    payload=narrowed,
                    known_series=state_obj.known_series,
                    station_entry=state_obj.station_entry,
                )
            except UnsupportedSourceStructureError as error:
                definition = _reuse_series(
                    source_series(state_obj.station_id, str(consumer.product), origin="response"),
                    all_known,
                )
                reason = str(error)
                issue = Issue(
                    severity="error",
                    code="source.unsupported_structure",
                    message=reason,
                    details={"station_id": state_obj.station_id, "product_id": str(consumer.product)},
                    provider_id=ProviderId("it_arpae"),
                )
                return BatchPageStep(
                    interpretations={},
                    stop_reason=reason,
                    issues=(issue,),
                    extra_series=(definition,),
                )

            params = payload.origin.request_parameters
            raw_page = "1" if isinstance(params, UnknownOriginFact) else params.get("page", "1")
            if isinstance(raw_page, bool) or not isinstance(raw_page, (int, str)):
                raise FatalContractError(f"it_arpae Eve request page parameter must be an integer: {raw_page!r}")
            try:
                current_page = int(raw_page)
            except ValueError as error:
                raise FatalContractError(
                    f"it_arpae Eve request page parameter is not a valid integer: {raw_page!r}"
                ) from error
            if current_page < 1:
                raise FatalContractError(f"it_arpae Eve request page parameter must be >= 1: {current_page!r}")
            effective_max = meta_max_results if meta_max_results is not None else EVE_MAX_RESULTS
            next_request: TransportRequest | None = None
            cursor_key: Hashable | None = None
            if len(items) >= effective_max:
                next_page = current_page + 1
                next_request = _build_eve_request(
                    state_obj.collection,
                    state_obj.station_id,
                    state_obj.start_dt,
                    state_obj.end_dt,
                    page=next_page,
                )
                cursor_key = next_page
            return BatchPageStep(
                interpretations={(state_obj.station_id, consumer.product): parsed},
                next_request=next_request,
                cursor_key=cursor_key,
            )

        return PlannedObservationRequest(
            consumers=(need,),
            request=_build_eve_request(coords.collection, station_id, start_dt, end_dt, page=1),
            source_coordinates=SourceCoordinates(coords),
            fetch_window=bounds,
            acquisition_axis=TimeAxis.NATIVE,
            failure_targets=(_request_target(station_id, need.product, need.known_series),),
            service_id="it_arpae.eve_rest",
            pagination=BatchPaginationSpec(
                init_chain=_init_chain,
                step_chain=_step_chain,
                sanitize_on_stop=True,
                emit_unresolved_on_stop=True,
            ),
        )

    def _plan_rt_data_request(
        self,
        *,
        need: ConsumerNeed,
        station_id: str,
        coords: ItArpaeRtDataCoordinates,
    ) -> PlannedObservationRequest:
        entry = self._station_codes.get(station_id)
        if entry is not None:
            if coords.bcode == "B13082" and entry.water_temperature_dballe_id:
                dballe_id = entry.water_temperature_dballe_id
            else:
                dballe_id = entry.dballe_id
        elif "/" in station_id:
            dballe_id = station_id
        else:
            raise FatalContractError(f"it_arpae rt_data route lacks packaged DB-All.e station code for {station_id!r}")

        start_date = _endpoint_to_datetime(need.fetch_window.start).strftime("%Y-%m-%d")
        end_date = _endpoint_to_datetime(need.fetch_window.end).strftime("%Y-%m-%d")
        url = f"{RT_DATA_TIMESERIES_BASE_URL}/{dballe_id}/{coords.variable_path}/{start_date}/{end_date}"
        return PlannedObservationRequest(
            consumers=(need,),
            request=TransportRequest(
                method=HttpMethod.GET,
                url=url,
                headers={"Accept": "application/json"},
            ),
            source_coordinates=SourceCoordinates(coords),
            fetch_window=need.fetch_window,
            acquisition_axis=TimeAxis.NATIVE,
            failure_targets=(_request_target(station_id, need.product, need.known_series),),
            service_id="it_arpae.rt_data",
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
    station_codes: Mapping[str, ItArpaeStationCodeEntry] = MappingProxyType({}),
) -> SourceAcquisition:
    """Acquire ``it_arpae`` observations through ``ItArpaeRequestPlanner``."""
    if not stations or not products:
        raise FatalContractError("it_arpae fetch requires at least one station and product")
    needs = tuple(
        ConsumerNeed(
            station=station,
            product=product,
            scope=scope
            if scope is not None
            else SeriesScope(
                station_ids=(station,),
                product_ids=(str(product),),
                restriction=RestrictionKind.ALL,
            ),
            known_series=tuple(
                item for item in known_series if item.station_id == station and item.product_id == str(product)
            ),
            interval=RequestedInterval(
                start=_endpoint_to_datetime(fetch_window.start),
                end=_endpoint_to_datetime(fetch_window.end),
            ),
            window=SeriesWindow(
                start=_endpoint_to_datetime(fetch_window.start),
                end=_endpoint_to_datetime(fetch_window.end),
            ),
            fetch_window=fetch_window,
            rendered=rendered_windows.get(product, ()),
        )
        for station in stations
        for product in products
    )
    return execute_planned_acquisition(
        ItArpaeRequestPlanner(station_codes=station_codes),
        needs,
        config,
        transport,
    )


__all__ = [
    "EVE_MAX_RESULTS",
    "EVE_REST_BASE_URL",
    "PORTATA_ISTANTANEA_URL",
    "RT_DATA_TIMESERIES_BASE_URL",
    "ItArpaeRequestPlanner",
    "fetch",
    "format_rfc1123_gmt",
]
