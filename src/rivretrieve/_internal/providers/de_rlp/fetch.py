"""Plan and acquire per-station LfU RLP REST v01 rolling-window observation payloads.

Each admitted product (``P15_Q``, ``P15_W``, ``PTM_Q``, ``PTM_W``) is fetched per
station via a deterministic, clock-free ``GET /{resolution}/{parameter}/{station}``
request omitting ``start=`` and ``end=``. Single-station full rolling buffers stay
far below LfU RLP's 500,000-row cap (``PTM`` ~729 rows / ~74 KB; ``P15`` ~8,737 rows
/ ~0.9 MB), avoiding pagination, window subdivision, and out-of-catalogue station
leakage.

HTTP 404 (``{"error":"Keine Daten gefunden","code":-2}``) is tagged with
``SourceResponseMeaning.NO_OBSERVATIONS`` under the shared engine contract so
in-window missing/inactive responses never poison the observation cache as
permanently ``EMPTY``.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping

from rivretrieve._internal.engine import ProviderConfig, SourceCoordinates
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_rlp.config import DeRlpSeriesRoute
from rivretrieve._internal.providers.de_rlp.parse import parse
from rivretrieve._internal.providers.de_rlp.series import validate_station_id
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    failure_targets_for_consumers,
)
from rivretrieve._internal.source_acquisition import SourceResponseMeaning
from rivretrieve._internal.transport import HttpMethod, ReplaySafety, TransportRequest

BASE_URL = "https://restdienste.rlp-umwelt.de/webservices/lfu/v01"
DE_RLP_SERVICE_ID = "de_rlp.restdienste"

# REST v01 returns HTTP 404 {"error":"Keine Daten gefunden","code":-2} for no data in range,
# inactive catalogue gauges without recent telemetry, and unknown station identifiers.
_RESPONSE_MEANINGS = {404: SourceResponseMeaning.NO_OBSERVATIONS}


def _validated_route(product: ProductId, config: ProviderConfig) -> DeRlpSeriesRoute:
    try:
        coordinates = config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"de_rlp product is absent from provider config: {product}") from error
    if not isinstance(coordinates, DeRlpSeriesRoute):
        raise FatalContractError(f"de_rlp product has invalid source coordinates: {product}")
    return coordinates


class DeRlpRequestPlanner:
    """Plan independent per-station, clock-free LfU RLP REST v01 observation GETs."""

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
                raise FatalContractError("de_rlp unwindowed product received an unexpected rendered window")
            station = validate_station_id(need.station)
            route = _validated_route(need.product, config)
            request = TransportRequest(
                HttpMethod.GET,
                f"{BASE_URL}/{route.resolution}/{route.parameter}/{station}",
                params=None,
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
                    service_id=DE_RLP_SERVICE_ID,
                    response_meanings=_RESPONSE_MEANINGS,
                    interpret_payload=parse,
                )
            )
        return ObservationPlan(requests=tuple(requests))
