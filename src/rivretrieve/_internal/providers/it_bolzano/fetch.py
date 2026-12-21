"""Plan South Tyrol (``it_bolzano``) Open Meteo Data ``v1/timeseries`` requests.

Each ``(station_code, sensor_code)`` series is fetched independently with
``output_format=JSON`` (gzip-compressed on the wire by the provincial nginx
server). Inclusive ISO calendar dates from the engine's 365-day ``capped-span``
planner are formatted as ``YYYYMMDD0000`` / ``YYYYMMDD2359`` so every request
covers complete ``Europe/Rome`` local days and never places a boundary inside
the ambiguous autumn DST fallback hour (``02:00``–``02:59``).
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from datetime import date

from rivretrieve._internal.engine import ProviderConfig, SourceCoordinates
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.it_bolzano.config import ItBolzanoTimeseriesRoute
from rivretrieve._internal.providers.it_bolzano.parse import parse
from rivretrieve._internal.providers.it_bolzano.series import validate_station_id
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    failure_targets_for_consumers,
)
from rivretrieve._internal.transport import HttpMethod, ReplaySafety, TransportRequest

TIMESERIES_URL = "https://geoservices.buergernetz.bz.it/services/meteo/v1/timeseries"
SERVICE_ID = "it_bolzano.meteo_v1"


def _format_day_stamp(iso_date: str, suffix: str) -> str:
    try:
        parsed = date.fromisoformat(iso_date)
    except ValueError as error:
        raise FatalContractError(f"it_bolzano planner received invalid ISO date {iso_date!r}") from error
    return f"{parsed:%Y%m%d}{suffix}"


class ItBolzanoRequestPlanner:
    """Plan independent per-station x product x window ``v1/timeseries`` requests."""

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
            station_id = validate_station_id(need.station)
            coordinates = config.products[need.product].coordinates.value
            if not isinstance(coordinates, ItBolzanoTimeseriesRoute):
                raise FatalContractError(f"it_bolzano product has invalid source coordinates: {need.product}")
            for window in need.rendered:
                if window.bounds is None or window.stop is None:
                    raise FatalContractError("it_bolzano acquisition requires engine-rendered bounds and stop")
                request = TransportRequest(
                    HttpMethod.GET,
                    TIMESERIES_URL,
                    params={
                        "station_code": station_id,
                        "sensor_code": coordinates.sensor_code,
                        "output_format": "JSON",
                        "date_from": _format_day_stamp(window.start, "0000"),
                        "date_to": _format_day_stamp(window.stop, "2359"),
                    },
                    headers={"Accept": "application/json"},
                    replay_safety=ReplaySafety.SAFE,
                )
                requests.append(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=request,
                        source_coordinates=SourceCoordinates(coordinates),
                        fetch_window=window.bounds,
                        failure_targets=failure_targets_for_consumers((need,)),
                        service_id=SERVICE_ID,
                        interpret_payload=parse,
                    )
                )
        return ObservationPlan(requests=tuple(requests))


__all__ = ["SERVICE_ID", "TIMESERIES_URL", "ItBolzanoRequestPlanner"]
