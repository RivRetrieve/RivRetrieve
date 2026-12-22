"""Acquire Argentina SSRH SNIH (``ar_snih``) observations via ASP.NET JSON POST WebMethods."""

from __future__ import annotations

import json
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from typing import Literal

from rivretrieve._internal.engine import ProviderConfig, SourceCoordinates
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.ar_snih.config import ArSnihSourceCoordinates
from rivretrieve._internal.providers.ar_snih.series import VALIDATED_NETWORK_IDS, validate_station_id
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
)
from rivretrieve._internal.transport import HttpMethod, ReplaySafety, TransportRequest

HISTORICAL_URL = "https://snih.hidricosargentina.gob.ar/MuestraDatos.aspx/LeerDatosHistoricos"
TELEMETRY_URL = "https://snih.hidricosargentina.gob.ar/MuestraDatos.aspx/LeerUltimosRegistros"
SERVICE_ID = "ar_snih.portal"


@dataclass(frozen=True, slots=True)
class StationRouting:
    """Verified per-station network and hydrological-year metadata loaded from the catalogue."""

    red_id: int
    red_name: str
    mes_hidrologico: int


@dataclass(frozen=True, slots=True)
class ArSnihRequestCoordinates:
    """Per-request SNIH coordinates passed into the pure parser via ``Payload.source_coordinates``."""

    product_id: str
    codigo: int
    route: Literal["historical", "telemetry"]
    validados: bool | None
    red_id: int | None
    red_name: str | None
    mes_hidrologico: int | None


def _product_coordinates(product: ProductId, config: ProviderConfig) -> ArSnihSourceCoordinates:
    try:
        value = config.products[product].coordinates.value
    except KeyError as exc:
        raise FatalContractError(f"ar_snih product is absent from provider config: {product}") from exc
    if not isinstance(value, ArSnihSourceCoordinates):
        raise FatalContractError(f"ar_snih product {product!r} has unexpected coordinates: {value!r}")
    return value


def _build_post_request(
    *,
    station: str,
    coords: ArSnihSourceCoordinates,
    start: str,
    stop: str,
    validados: bool | None,
) -> TransportRequest:
    if coords.route == "historical":
        assert validados is not None
        payload: dict[str, object] = {
            "fechaDesde": start,
            "fechaHasta": stop,
            "estacion": station,
            "codigo": str(coords.codigo),
            "validados": validados,
        }
        url = HISTORICAL_URL
    else:
        payload = {
            "fechaDesde": start,
            "fechaHasta": stop,
            "estacion": station,
            "codigo": str(coords.codigo),
        }
        url = TELEMETRY_URL
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return TransportRequest(
        method=HttpMethod.POST,
        url=url,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
        },
        body=body,
        replay_safety=ReplaySafety.SAFE,
    )


class ArSnihRequestPlanner:
    """Plan stateless JSON POST requests to SNIH historical and raw-telemetry WebMethods."""

    def __init__(self, station_routing: Mapping[str, StationRouting] | None = None) -> None:
        self._station_routing: Mapping[str, StationRouting] = station_routing or {}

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
        for need in needs:
            clean_station = validate_station_id(need.station)
            coords = _product_coordinates(need.product, config)
            routing = self._station_routing.get(clean_station)
            red_id = routing.red_id if routing is not None else int(clean_station) // 10_000
            red_name = routing.red_name if routing is not None else None
            mes_hidrologico = routing.mes_hidrologico if routing is not None else None
            validados = (red_id in VALIDATED_NETWORK_IDS) if coords.route == "historical" else None
            req_coords = ArSnihRequestCoordinates(
                product_id=coords.product_id,
                codigo=coords.codigo,
                route=coords.route,
                validados=validados,
                red_id=red_id,
                red_name=red_name,
                mes_hidrologico=mes_hidrologico,
            )
            for window in need.rendered:
                if window.bounds is None or window.stop is None:
                    raise FatalContractError("ar_snih requires engine-established window bounds and stop")
                requests.append(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=_build_post_request(
                            station=clean_station,
                            coords=coords,
                            start=window.start,
                            stop=window.stop,
                            validados=validados,
                        ),
                        source_coordinates=SourceCoordinates(req_coords),
                        fetch_window=window.bounds,
                        service_id=SERVICE_ID,
                    )
                )
        return ObservationPlan(requests=tuple(requests))


__all__ = [
    "HISTORICAL_URL",
    "SERVICE_ID",
    "TELEMETRY_URL",
    "ArSnihRequestCoordinates",
    "ArSnihRequestPlanner",
    "StationRouting",
]
