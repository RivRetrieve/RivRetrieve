"""Acquire VandA water-flows/water-levels/measurements-results-current pages.

One request per station-product pair, each covering the whole rendered
window: VandA has no pagination (research/dk-vanda-source-access.md, step 1,
reconfirmed step 4), so there is no cursor-chain or chunking logic here,
unlike `fi_syke`'s nextLink loop.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping

from rivretrieve._internal.engine import (
    ProviderConfig,
    RenderedWindow,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.dk_vanda.config import (
    ENDPOINT_PATH,
    REQUIRES_EXAMINATION_TYPE_SC,
    DkVandaSourceCoordinates,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    failure_targets_for_consumers,
)
from rivretrieve._internal.transport import (
    HttpMethod,
    TransportRequest,
)

_BASE_URL = "https://vandah.miljoeportal.dk/api"


class DkVandaRequestPlanner:
    """Plan one unpaginated request per requested VandA station-product pair."""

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
            if need.product not in config.products:
                raise FatalContractError(f"dk_vanda product is absent from provider config: {need.product}")
            coordinates = config.products[need.product].coordinates.value
            if not isinstance(coordinates, DkVandaSourceCoordinates):
                raise FatalContractError(f"dk_vanda product has invalid source coordinates: {need.product}")
            if len(need.rendered) != 1:
                raise FatalContractError(f"dk_vanda product requires exactly one rendered window: {need.product}")
            requests.append(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=_request(need.station, coordinates, need.rendered[0]),
                    source_coordinates=config.products[need.product].coordinates,
                    fetch_window=need.fetch_window,
                    failure_targets=failure_targets_for_consumers((need,)),
                    service_id="dk_vanda.vanda",
                    response_meanings=None,
                )
            )
        return ObservationPlan(requests=tuple(requests))


def _request(station: str, coordinates: DkVandaSourceCoordinates, rendered: RenderedWindow) -> TransportRequest:
    if rendered.stop is None:
        raise FatalContractError("dk_vanda requires a rendered window with an explicit stop")
    params: dict[str, str | int] = {"stationId": station, "from": rendered.start, "to": rendered.stop}
    if coordinates.endpoint in REQUIRES_EXAMINATION_TYPE_SC:
        params["examinationTypeSc"] = coordinates.examination_type_sc
    return TransportRequest(
        method=HttpMethod.GET,
        url=f"{_BASE_URL}/{ENDPOINT_PATH[coordinates.endpoint]}",
        params=params,
        headers={"Accept": "application/json"},
    )
