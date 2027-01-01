"""Plan unwindowed static CSV observation requests for Germany (Schleswig-Holstein) LfU SH Pegel (``de_sh``).

Each catalogued ``(station_id, product_id)`` maps to one independent anonymous HTTPS
``GET https://hsi-sh.de/pegel/download/{station_id}_{q|w}_messwerte.csv``. Query
parameters are ignored by ``hsi-sh.de``, so requests are unwindowed and clock-free.

No ``response_meanings`` override is declared for ``HTTP 404``: missing files for
catalogued stations surface explicitly as bounded ``OutcomeStatus.FAILED`` outcomes.
Offline catalogue placeholders (``published_id is None``) are stripped from
``need.known_series`` before building ``failure_targets`` so transport/HTTP failures
fall back to ``SourceRequestTarget(station, product)`` instead of leaking placeholders.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import replace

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

from .config import BASE_URL, DeShRouteCoordinates, validate_station_id
from .parse import parse
from .plugin import PROVIDER_ID, SERVICE_ID
from .series import concrete_known_series

_CSV_HEADERS: dict[str, str] = {"Accept": "text/csv,*/*"}


def _validated_route(product: ProductId, provider_config: ProviderConfig) -> DeShRouteCoordinates:
    product_cfg = provider_config.products.get(product)
    if product_cfg is None:
        raise FatalContractError(f"{PROVIDER_ID} product is absent from provider config: {product!r}")
    coordinates = product_cfg.coordinates.value
    if not isinstance(coordinates, DeShRouteCoordinates) or coordinates.product_id != str(product):
        raise FatalContractError(f"{PROVIDER_ID} product has invalid source coordinates: {product!r}")
    return coordinates


class DeShRequestPlanner:
    """Plan independent per-station static CSV GET requests against ``hsi-sh.de``."""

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
                raise FatalContractError(f"{PROVIDER_ID} unwindowed product received unexpected rendered windows")
            station = validate_station_id(need.station)
            route = _validated_route(need.product, config)
            filtered_need = replace(need, known_series=concrete_known_series(need.known_series))
            request = TransportRequest(
                HttpMethod.GET,
                f"{BASE_URL}/{station}_{route.suffix}_messwerte.csv",
                params=None,
                headers=dict(_CSV_HEADERS),
                replay_safety=ReplaySafety.SAFE,
            )
            requests.append(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=request,
                    source_coordinates=SourceCoordinates(route),
                    fetch_window=need.fetch_window,
                    failure_targets=failure_targets_for_consumers((filtered_need,)),
                    service_id=SERVICE_ID,
                    interpret_payload=parse,
                )
            )
        return ObservationPlan(requests=tuple(requests))


__all__ = [
    "BASE_URL",
    "SERVICE_ID",
    "DeShRequestPlanner",
]
