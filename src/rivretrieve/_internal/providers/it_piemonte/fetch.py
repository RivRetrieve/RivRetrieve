"""Plan and acquire ARPA Piemonte MeteoIdro, realtime GeoJSON, and FLORA payloads."""

from __future__ import annotations

import re
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceCoordinates,
    UnknownOriginFact,
    narrow_payload_for_pair,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.it_piemonte.config import (
    ItPiemonteDailyCoordinates,
    ItPiemonteFloraCoordinates,
    ItPiemonteMonthlyCoordinates,
    ItPiemonteRealtimeCoordinates,
)
from rivretrieve._internal.providers.it_piemonte.parse import (
    ItPiemonteStationCodeEntry,
    decode_drf_page,
    decode_flora_page,
    parse_daily_items_group,
    parse_flora_items,
    parse_group,
    parse_monthly_items_group,
)
from rivretrieve._internal.providers.it_piemonte.series import (
    source_series,
    station_id_to_id9,
    validate_station_id,
)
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

METEOIDRO_BASE_URL = "https://utility.arpa.piemonte.it/meteoidro"
REALTIME_IDRO_BASE_URL = "https://www.arpa.piemonte.it/rischi_naturali/data/tr/idro"
FLORA_QUERY_URL = (
    "https://webgis.arpa.piemonte.it/server/rest/services/meteorologia_clima/Portate_al_colmo/MapServer/2/query"
)
FLORA_OUT_FIELDS = "objectid,codtot,stazione,anno,q_colmo,t_ritorno"
FLORA_PAGE_SIZE = 2000

SERVICE_METEOIDRO = "it_piemonte.meteoidro"
SERVICE_REALTIME = "it_piemonte.rischi_naturali"
SERVICE_FLORA = "it_piemonte.webgis_flora"


def _build_daily_request(
    station_id: str, start_date: str, end_date: str, *, page: int | None = None
) -> TransportRequest:
    params: dict[str, str] = {
        "fk_id_punto_misura_idro": station_id,
        "data_min": start_date,
        "data_max": end_date,
    }
    if page is not None and page > 1:
        params["page"] = str(page)
    return TransportRequest(
        method=HttpMethod.GET,
        url=f"{METEOIDRO_BASE_URL}/dati_giornalieri_idro/",
        params=params,
        headers={"Accept": "application/json"},
    )


def _build_monthly_request(station_id: str, *, page: int | None = None) -> TransportRequest:
    params: dict[str, str] = {"fk_id_punto_misura_idro": station_id}
    if page is not None and page > 1:
        params["page"] = str(page)
    return TransportRequest(
        method=HttpMethod.GET,
        url=f"{METEOIDRO_BASE_URL}/dati_mensili_idro/",
        params=params,
        headers={"Accept": "application/json"},
    )


def _build_flora_request(station_id: str, *, offset: int = 0) -> TransportRequest:
    id9 = station_id_to_id9(station_id)
    params: dict[str, str] = {
        "where": f"codtot='{id9}'",
        "outFields": FLORA_OUT_FIELDS,
        "orderByFields": "anno ASC",
        "f": "json",
    }
    if offset > 0:
        params["resultOffset"] = str(offset)
        params["resultRecordCount"] = str(FLORA_PAGE_SIZE)
    return TransportRequest(
        method=HttpMethod.GET,
        url=FLORA_QUERY_URL,
        params=params,
        headers={"Accept": "application/json"},
    )


_PAGE_PARAM_RE = re.compile(r"[?&]page=(\d+)(?:&|#|$)")


def _next_drf_page_number(next_url: str) -> int:
    match = _PAGE_PARAM_RE.search(next_url)
    if match is None:
        raise UnsupportedSourceStructureError(f"it_piemonte DRF 'next' link lacks numeric page: {next_url!r}")
    return int(match.group(1))


def _error_step(consumers: tuple[ConsumerNeed, ...], payload: Payload, reason: str) -> BatchPageStep:
    known = tuple(series for need in consumers for series in need.known_series)
    all_known = (*known, *payload.known_series)
    extra = tuple(
        reuse_known_series(
            source_series(validate_station_id(need.station), str(need.product), origin="response"), all_known
        )
        for need in consumers
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=reason,
        details={
            "station_ids": sorted({need.station for need in consumers}),
            "product_ids": sorted({str(need.product) for need in consumers}),
        },
        provider_id=ProviderId("it_piemonte"),
    )
    return BatchPageStep(interpretations={}, stop_reason=reason, issues=(issue,), extra_series=extra)


@dataclass(frozen=True, slots=True)
class _DailyPageStepper:
    """Stateless DRF page stepper for co-acquired ``dati_giornalieri_idro`` products."""

    station_codes: Mapping[str, ItPiemonteStationCodeEntry]

    def __call__(
        self,
        payload: Payload,
        consumers: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> BatchPageStep:
        del config
        pair_payloads = {
            (validate_station_id(need.station), need.product): narrow_payload_for_pair(
                payload, validate_station_id(need.station), need.product
            )
            for need in consumers
        }
        known = tuple(series for need in consumers for series in need.known_series)
        try:
            items, next_url, _ = decode_drf_page(payload.content, label="dati_giornalieri_idro")
            parsed = parse_daily_items_group(
                items,
                pair_payloads=pair_payloads,
                known_series=known,
                station_codes=self.station_codes,
            )
            next_request: TransportRequest | None = None
            cursor_key: Hashable | None = None
            if next_url is not None:
                next_page = _next_drf_page_number(next_url)
                station_id = validate_station_id(consumers[0].station)
                params = payload.origin.request_parameters
                if isinstance(params, UnknownOriginFact):
                    raise UnsupportedSourceStructureError("it_piemonte daily pagination requires request parameters")
                next_request = _build_daily_request(
                    station_id,
                    str(params["data_min"]),
                    str(params["data_max"]),
                    page=next_page,
                )
                cursor_key = next_page
        except UnsupportedSourceStructureError as error:
            return _error_step(consumers, payload, str(error))
        return BatchPageStep(interpretations=parsed, next_request=next_request, cursor_key=cursor_key)


@dataclass(frozen=True, slots=True)
class _MonthlyPageStepper:
    """Stateless DRF page stepper for per-station ``dati_mensili_idro`` (guards against >366 future rows)."""

    station_codes: Mapping[str, ItPiemonteStationCodeEntry]

    def __call__(
        self,
        payload: Payload,
        consumers: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> BatchPageStep:
        del config
        pair_payloads = {
            (validate_station_id(need.station), need.product): narrow_payload_for_pair(
                payload, validate_station_id(need.station), need.product
            )
            for need in consumers
        }
        known = tuple(series for need in consumers for series in need.known_series)
        try:
            items, next_url, _ = decode_drf_page(payload.content, label="dati_mensili_idro")
            if next_url is not None:
                # DRF dati_mensili_idro omits ORDER BY on unfiltered scans; refuse unverified multi-page drift.
                raise UnsupportedSourceStructureError(
                    "it_piemonte per-station dati_mensili_idro exceeded one page (366 rows); "
                    "cannot paginate safely without guaranteed server-side ordering"
                )
            parsed = parse_monthly_items_group(
                items,
                pair_payloads=pair_payloads,
                known_series=known,
                station_codes=self.station_codes,
            )
        except UnsupportedSourceStructureError as error:
            return _error_step(consumers, payload, str(error))
        return BatchPageStep(interpretations=parsed)


@dataclass(frozen=True, slots=True)
class _FloraPageStepper:
    """Stateless ArcGIS offset stepper for FLORA ``Portate_al_colmo/MapServer/2``."""

    station_codes: Mapping[str, ItPiemonteStationCodeEntry]

    def __call__(
        self,
        payload: Payload,
        consumers: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> BatchPageStep:
        del config
        consumer = consumers[0]
        station_id = validate_station_id(consumer.station)
        narrowed = narrow_payload_for_pair(payload, station_id, consumer.product)
        known = tuple(series for need in consumers for series in need.known_series)
        try:
            attrs, exceeded = decode_flora_page(payload.content)
            parsed = parse_flora_items(
                attrs,
                station_id=station_id,
                product_id=consumer.product,
                payload=narrowed,
                known_series=known,
                station_entry=self.station_codes.get(station_id),
            )
            next_request: TransportRequest | None = None
            cursor_key: Hashable | None = None
            if exceeded:
                params = payload.origin.request_parameters
                raw_offset = "0" if isinstance(params, UnknownOriginFact) else params.get("resultOffset", "0")
                next_offset = int(str(raw_offset)) + len(attrs)
                if len(attrs) == 0:
                    raise UnsupportedSourceStructureError("it_piemonte FLORA exceededTransferLimit on empty page")
                next_request = _build_flora_request(station_id, offset=next_offset)
                cursor_key = next_offset
        except UnsupportedSourceStructureError as error:
            return _error_step(consumers, payload, str(error))
        return BatchPageStep(
            interpretations={(station_id, consumer.product): parsed},
            next_request=next_request,
            cursor_key=cursor_key,
        )


class ItPiemonteRequestPlanner:
    """Plan and coalesce ARPA Piemonte MeteoIdro, realtime GeoJSON, and FLORA requests."""

    def __init__(self, station_codes: Mapping[str, ItPiemonteStationCodeEntry] = MappingProxyType({})) -> None:
        self._station_codes: Mapping[str, ItPiemonteStationCodeEntry] = MappingProxyType(dict(station_codes))
        self._daily_pagination = BatchPaginationSpec(step_page=_DailyPageStepper(self._station_codes))
        self._monthly_pagination = BatchPaginationSpec(step_page=_MonthlyPageStepper(self._station_codes))
        self._flora_pagination = BatchPaginationSpec(step_page=_FloraPageStepper(self._station_codes))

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
        daily_groups: dict[tuple[str, RenderedWindow], list[ConsumerNeed]] = {}
        monthly_groups: dict[tuple[str, FetchWindow], list[ConsumerNeed]] = {}

        for need in needs:
            station_id = validate_station_id(need.station)
            try:
                configured = config.products[need.product]
            except KeyError as error:
                raise FatalContractError(
                    f"it_piemonte product is absent from provider config: {need.product}"
                ) from error
            coords = configured.coordinates.value
            if isinstance(coords, ItPiemonteDailyCoordinates):
                if not need.rendered:
                    raise FatalContractError(f"it_piemonte daily product requires rendered windows: {need.product}")
                for rendered in need.rendered:
                    if rendered.bounds is None or rendered.stop is None:
                        raise FatalContractError("it_piemonte daily window requires inclusive bounded dates")
                    daily_groups.setdefault((station_id, rendered), []).append(need)
            elif isinstance(coords, ItPiemonteMonthlyCoordinates):
                monthly_groups.setdefault((station_id, need.fetch_window), []).append(need)
            elif isinstance(coords, ItPiemonteRealtimeCoordinates):
                id9 = station_id_to_id9(station_id)
                requests.append(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=TransportRequest(
                            method=HttpMethod.GET,
                            url=f"{REALTIME_IDRO_BASE_URL}/{id9}.geojson",
                            headers={"Accept": "application/json"},
                        ),
                        source_coordinates=SourceCoordinates(coords),
                        fetch_window=need.fetch_window,
                        acquisition_axis=TimeAxis.NATIVE,
                        failure_targets=failure_targets_for_consumers((need,)),
                        service_id=SERVICE_REALTIME,
                    )
                )
            elif isinstance(coords, ItPiemonteFloraCoordinates):
                requests.append(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=_build_flora_request(station_id),
                        source_coordinates=SourceCoordinates(coords),
                        fetch_window=need.fetch_window,
                        acquisition_axis=TimeAxis.NATIVE,
                        failure_targets=failure_targets_for_consumers((need,)),
                        service_id=SERVICE_FLORA,
                        pagination=self._flora_pagination,
                    )
                )
            else:
                raise FatalContractError(f"it_piemonte product has invalid source coordinates: {need.product}")

        codes = self._station_codes
        for (station_id, rendered), group_needs in daily_groups.items():
            assert rendered.bounds is not None and rendered.stop is not None
            consumers = tuple(group_needs)
            known = tuple(series for need in consumers for series in need.known_series)
            first_coords = config.products[consumers[0].product].coordinates
            requests.append(
                PlannedObservationRequest(
                    consumers=consumers,
                    request=_build_daily_request(station_id, rendered.start, rendered.stop),
                    source_coordinates=first_coords,
                    fetch_window=rendered.bounds,
                    acquisition_axis=TimeAxis.NATIVE,
                    failure_targets=failure_targets_for_consumers(consumers),
                    service_id=SERVICE_METEOIDRO,
                    pagination=self._daily_pagination,
                    interpret_group=(
                        (
                            lambda payload, pair_payloads, cfg, _known=known, _codes=codes: parse_group(
                                payload, pair_payloads, cfg, known_series=_known, station_codes=_codes
                            )
                        )
                        if len(consumers) > 1
                        else None
                    ),
                )
            )

        for (station_id, fetch_window), group_needs in monthly_groups.items():
            consumers = tuple(group_needs)
            known = tuple(series for need in consumers for series in need.known_series)
            first_coords = config.products[consumers[0].product].coordinates
            requests.append(
                PlannedObservationRequest(
                    consumers=consumers,
                    request=_build_monthly_request(station_id),
                    source_coordinates=first_coords,
                    fetch_window=fetch_window,
                    acquisition_axis=TimeAxis.NATIVE,
                    failure_targets=failure_targets_for_consumers(consumers),
                    service_id=SERVICE_METEOIDRO,
                    pagination=self._monthly_pagination,
                    interpret_group=(
                        (
                            lambda payload, pair_payloads, cfg, _known=known, _codes=codes: parse_group(
                                payload, pair_payloads, cfg, known_series=_known, station_codes=_codes
                            )
                        )
                        if len(consumers) > 1
                        else None
                    ),
                )
            )

        return ObservationPlan(requests=tuple(requests))


__all__ = [
    "FLORA_OUT_FIELDS",
    "FLORA_PAGE_SIZE",
    "FLORA_QUERY_URL",
    "METEOIDRO_BASE_URL",
    "REALTIME_IDRO_BASE_URL",
    "SERVICE_FLORA",
    "SERVICE_METEOIDRO",
    "SERVICE_REALTIME",
    "ItPiemonteRequestPlanner",
]
