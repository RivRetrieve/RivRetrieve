"""Plan independent per-station LUBW UDO 4.0 ``EXPORTVIEWS`` observation requests.

Both ``landespegel-bw-tagesmittelwert`` (full historical daily mean discharge
and stage) and ``landespegel-bw-tagesaktuelle-werte`` (rolling 5-day 15-minute
mean discharge and stage) are stateless, anonymous, unwindowed HTTPS ``GET``
endpoints. UDO 4.0 honors only the first ``filter.messstellen-id`` query
parameter and silently ignores unknown date filters, so each requested
``(station, product)`` maps cleanly to one clock-free per-station JSON request.

No ``response_meanings`` suppression is attached: unmeasured station-parameter
pairs and unknown IDs return ``HTTP 200`` with ``values: []`` (classified as
``OutcomeStatus.UNRESOLVED`` in ``parse.py``), while HTTP ``4xx``/``5xx``
responses surface normally as ``OutcomeStatus.FAILED``.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from typing import Final

from rivretrieve._internal.engine import ProviderConfig, SourceCoordinates
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    failure_targets_for_consumers,
)
from rivretrieve._internal.transport import HttpMethod, ReplaySafety, TransportRequest

from .config import DeBwSeriesRoute
from .parse import parse
from .plugin import PROVIDER_ID, SERVICE_ID
from .series import validate_station_id

BASE_URL: Final[str] = "https://umweltdaten.lubw.baden-wuerttemberg.de/w"


def _validated_route(product: ProductId, config: ProviderConfig) -> DeBwSeriesRoute:
    try:
        coordinates = config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"{PROVIDER_ID} product is absent from provider config: {product}") from error
    if not isinstance(coordinates, DeBwSeriesRoute):
        raise FatalContractError(f"{PROVIDER_ID} product has invalid source coordinates: {product}")
    return coordinates


class DeBwRequestPlanner:
    """Plan independent per-station, clock-free LUBW UDO 4.0 observation GETs."""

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
            if need.rendered != ():
                raise FatalContractError(f"{PROVIDER_ID} unwindowed product received an unexpected rendered window")
            station = validate_station_id(need.station)
            route = _validated_route(need.product, config)
            request = TransportRequest(
                HttpMethod.GET,
                f"{BASE_URL}/{route.endpoint_slug}",
                params={
                    "filter.messstellen-id": station,
                    "filter.parameter-id": str(route.parameter_id),
                    "dataType": "json",
                },
                headers={"Accept": "application/json"},
                replay_safety=ReplaySafety.SAFE,
            )
            requests.append(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=request,
                    source_coordinates=SourceCoordinates(route),
                    fetch_window=need.fetch_window,
                    failure_targets=failure_targets_for_consumers((need,)),
                    service_id=SERVICE_ID,
                    interpret_payload=parse,
                )
            )
        return ObservationPlan(requests=tuple(requests))


__all__ = [
    "BASE_URL",
    "SERVICE_ID",
    "DeBwRequestPlanner",
]
