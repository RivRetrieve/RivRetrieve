"""Plan Germany BfG/LAWA NIWIS (``de_niwis``) observation requests.

Each ``(station, product, window)`` maps to one independent anonymous HTTPS
``GET`` against ``https://niwis-online.de/api/daten/{abfluss|wasserstand}``
with inclusive ISO calendar dates ``von`` and ``bis`` produced by the engine's
14,000-day ``capped-span`` window planner. No prerequisite ``/stammdaten``
lookup is issued per fetch, and no special ``4xx``/``5xx`` response meanings
are declared so unexpected HTTP errors surface normally as
``OutcomeStatus.FAILED``.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass

from rivretrieve._internal.engine import Payload, ProviderConfig, SourceCoordinates
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_niwis.config import DeNiwisRoute
from rivretrieve._internal.providers.de_niwis.series import validate_station_id
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    failure_targets_for_consumers,
)
from rivretrieve._internal.source_series import ParsedSeries
from rivretrieve._internal.transport import HttpMethod, ReplaySafety, TransportRequest

BASE_URL = "https://niwis-online.de/api/daten"
SERVICE_ID = "de_niwis.api"


@dataclass(frozen=True, slots=True)
class DeNiwisRequestPlanner:
    """Plan independent per-station x product x window NIWIS ``/api/daten`` requests."""

    interpret_payload: Callable[[Payload, ProviderConfig], ParsedSeries] | None = None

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
            product_cfg = config.products.get(need.product)
            if product_cfg is None:
                raise FatalContractError(f"Unsupported de_niwis product in request plan: {need.product!r}")
            coordinates = product_cfg.coordinates.value
            if not isinstance(coordinates, DeNiwisRoute):
                raise FatalContractError(f"de_niwis product has invalid source coordinates: {need.product!r}")
            for window in need.rendered:
                if window.bounds is None or window.stop is None:
                    raise FatalContractError("de_niwis acquisition requires engine-rendered bounds and stop")
                request = TransportRequest(
                    HttpMethod.GET,
                    f"{BASE_URL}/{coordinates.route}",
                    params={
                        "messstelleNr": station_id,
                        "von": window.start,
                        "bis": window.stop,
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
                        interpret_payload=self.interpret_payload,
                    )
                )
        return ObservationPlan(requests=tuple(requests))


__all__ = ["BASE_URL", "SERVICE_ID", "DeNiwisRequestPlanner"]
