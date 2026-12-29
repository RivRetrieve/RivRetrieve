"""Acquire Italy (Emilia-Romagna) ARPAE-SIMC Eve REST, portata_istantanea.json, and rt_data payloads."""

from __future__ import annotations

import json
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType

from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    narrow_payload_for_pair,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.request_planning import (
    BatchPageStep,
    BatchPaginationSpec,
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    failure_targets_for_consumers,
)
from rivretrieve._internal.source_series import TimeAxis, reuse_known_series
from rivretrieve._internal.transport import HttpMethod, TransportRequest

from .config import (
    ItArpaeEveCoordinates,
    ItArpaePortataIstantaneaCoordinates,
    ItArpaeRtDataCoordinates,
)
from .parse import (
    ItArpaeStationCodeEntry,
    decode_eve_page_with_meta,
    parse_eve_items,
    parse_group,
)
from .plugin import DATI_SIMC_SERVICE_ID, EVE_REST_SERVICE_ID, PROVIDER_ID, RT_DATA_SERVICE_ID
from .series import source_series, validate_station_id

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
class _EvePageStepper:
    """Stateless page stepper for paginated ARPAE-SIMC Eve REST queries."""

    station_codes: Mapping[str, ItArpaeStationCodeEntry]

    def __call__(
        self,
        payload: Payload,
        consumers: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> BatchPageStep:
        del config
        coords = payload.source_coordinates.value
        if not isinstance(coords, ItArpaeEveCoordinates):
            raise FatalContractError(f"{PROVIDER_ID} Eve payload has invalid source coordinates: {coords!r}")
        consumer = consumers[0]
        station_id = validate_station_id(consumer.station)
        station_entry = self.station_codes.get(station_id)
        known_series = tuple(series for need in consumers for series in need.known_series)
        narrowed = narrow_payload_for_pair(payload, station_id, consumer.product)
        all_known = (*known_series, *narrowed.known_series)
        try:
            items, meta_max_results = decode_eve_page_with_meta(payload.content)
            parsed = parse_eve_items(
                items,
                station_id=station_id,
                product_id=consumer.product,
                payload=narrowed,
                known_series=known_series,
                station_entry=station_entry,
            )
        except UnsupportedSourceStructureError as error:
            definition = reuse_known_series(
                source_series(station_id, str(consumer.product), origin="response"),
                all_known,
            )
            reason = str(error)
            issue = Issue(
                severity="error",
                code="source.unsupported_structure",
                message=reason,
                details={"station_id": station_id, "product_id": str(consumer.product)},
                provider_id=PROVIDER_ID,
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
            raise FatalContractError(f"{PROVIDER_ID} Eve request page parameter must be an integer: {raw_page!r}")
        try:
            current_page = int(raw_page)
        except ValueError as error:
            raise FatalContractError(
                f"{PROVIDER_ID} Eve request page parameter is not a valid integer: {raw_page!r}"
            ) from error
        if current_page < 1:
            raise FatalContractError(f"{PROVIDER_ID} Eve request page parameter must be >= 1: {current_page!r}")
        effective_max = meta_max_results if meta_max_results is not None else EVE_MAX_RESULTS
        next_request: TransportRequest | None = None
        cursor_key: Hashable | None = None
        if len(items) >= effective_max:
            next_page = current_page + 1
            start_dt = _endpoint_to_datetime(payload.fetch_window.start)
            end_dt = _endpoint_to_datetime(payload.fetch_window.end)
            next_request = _build_eve_request(
                coords.collection,
                station_id,
                start_dt,
                end_dt,
                page=next_page,
            )
            cursor_key = next_page
        return BatchPageStep(
            interpretations={(station_id, consumer.product): parsed},
            next_request=next_request,
            cursor_key=cursor_key,
        )


class ItArpaeRequestPlanner:
    """Plan ARPAE-SIMC Eve REST paginated queries, shared ``portata_istantanea.json`` fetches, and ``rt_data`` calls."""

    def __init__(self, station_codes: Mapping[str, ItArpaeStationCodeEntry] = MappingProxyType({})) -> None:
        self._station_codes: Mapping[str, ItArpaeStationCodeEntry] = MappingProxyType(dict(station_codes))
        self._eve_pagination = BatchPaginationSpec(step_page=_EvePageStepper(self._station_codes))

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
                raise FatalContractError(
                    f"{PROVIDER_ID} product is absent from provider config: {need.product}"
                ) from error
            coords = configured.coordinates.value
            if isinstance(coords, ItArpaeEveCoordinates):
                if not need.rendered:
                    raise FatalContractError(
                        f"{PROVIDER_ID} Eve REST product requires rendered windows: {need.product}"
                    )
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
                        f"{PROVIDER_ID} portata_istantanea route lacks packaged station code for {clean_station!r}"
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
                raise FatalContractError(f"{PROVIDER_ID} product has invalid source coordinates: {need.product}")

        for portata_window, portata_consumers in portata_by_window.items():
            consumers = tuple(portata_consumers)
            known = tuple(series for need in consumers for series in need.known_series)
            targets = failure_targets_for_consumers(consumers)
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
                    service_id=DATI_SIMC_SERVICE_ID,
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
        return PlannedObservationRequest(
            consumers=(need,),
            request=_build_eve_request(coords.collection, station_id, start_dt, end_dt, page=1),
            source_coordinates=SourceCoordinates(coords),
            fetch_window=bounds,
            acquisition_axis=TimeAxis.NATIVE,
            failure_targets=failure_targets_for_consumers((need,)),
            service_id=EVE_REST_SERVICE_ID,
            pagination=self._eve_pagination,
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
            raise FatalContractError(
                f"{PROVIDER_ID} rt_data route lacks packaged DB-All.e station code for {station_id!r}"
            )

        if len(need.rendered) != 1 or need.rendered[0].stop is None:
            raise FatalContractError(f"{PROVIDER_ID} rt_data route requires one inclusive rendered date window")
        rendered = need.rendered[0]
        url = f"{RT_DATA_TIMESERIES_BASE_URL}/{dballe_id}/{coords.variable_path}/{rendered.start}/{rendered.stop}"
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
            failure_targets=failure_targets_for_consumers((need,)),
            service_id=RT_DATA_SERVICE_ID,
        )


__all__ = [
    "EVE_MAX_RESULTS",
    "EVE_REST_BASE_URL",
    "PORTATA_ISTANTANEA_URL",
    "RT_DATA_TIMESERIES_BASE_URL",
    "ItArpaeRequestPlanner",
    "format_rfc1123_gmt",
]
