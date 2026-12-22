"""Direct whole-record CSV request planner for Regione Toscana SIR (``it_sir``)."""

from __future__ import annotations

from collections.abc import Hashable, Mapping

from rivretrieve._internal.engine import ProviderConfig
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.it_sir.config import (
    DOWNLOAD_BASE_URL,
    SERVICE_ID,
    ItSirRouteCoordinates,
    validate_station_id,
)
from rivretrieve._internal.providers.it_sir.series import SERIES_SPECS_BY_NATIVE_ID, source_series
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
)
from rivretrieve._internal.source_series import reuse_known_series
from rivretrieve._internal.transport import HttpMethod, TransportRequest

_CSV_HEADERS: dict[str, str] = {
    "Accept": "text/csv, text/plain;q=0.9, */*;q=0.1",
}


def observation_csv_url(station_id: str, native_id: str) -> str:
    """Build the canonical SIR ``archivio/download.php`` CSV URL for ``(station_id, native_id)``."""
    clean_station = validate_station_id(station_id)
    if native_id not in SERIES_SPECS_BY_NATIVE_ID:
        raise FatalContractError(f"Unsupported it_sir archive native_id: {native_id!r}")
    return f"{DOWNLOAD_BASE_URL}?IDST={native_id}&IDS={clean_station}"


class ItSirRequestPlanner:
    """Plan source-fixed whole-record SIR CSV GET requests with per-series failure isolation."""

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
            station = validate_station_id(need.station)
            if need.product not in config.products:
                raise FatalContractError(f"it_sir product is absent from provider config: {need.product}")
            if need.rendered != ():
                raise FatalContractError(
                    f"it_sir source-fixed product received unexpected rendered windows: {need.product}"
                )
            coords_wrapper = config.products[need.product].coordinates
            coords = coords_wrapper.value
            if not isinstance(coords, ItSirRouteCoordinates):
                raise FatalContractError(f"it_sir product has invalid source coordinates: {need.product}")
            target = reuse_known_series(source_series(station, coords.product_id), need.known_series)
            # Keep HTTP 500 uncoerced (no response_meanings override) so server errors and
            # invalid station IDs surface as OutcomeStatus.FAILED rather than silent empty data.
            requests.append(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=TransportRequest(
                        method=HttpMethod.GET,
                        url=observation_csv_url(station, coords.native_id),
                        headers=_CSV_HEADERS,
                    ),
                    source_coordinates=coords_wrapper,
                    fetch_window=need.fetch_window,
                    failure_targets=(target,),
                    service_id=SERVICE_ID,
                )
            )
        return ObservationPlan(requests=tuple(requests))


__all__ = [
    "ItSirRequestPlanner",
    "observation_csv_url",
]
