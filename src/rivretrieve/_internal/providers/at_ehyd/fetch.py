"""Acquire Austria eHYD historical CSV and live JSON payloads with bounded failures."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from typing import Literal, cast

from rivretrieve._internal.engine import (
    ProviderConfig,
    SourceCoordinates,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.at_ehyd.config import (
    AtEhydInfoCoordinates,
    AtEhydOwfCoordinates,
    AtEhydPegelCoordinates,
    AtEhydPegelEndpointCoordinates,
)
from rivretrieve._internal.providers.at_ehyd.parse import (
    parse_group,
    resolve_info_group,
)
from rivretrieve._internal.providers.at_ehyd.parse import (
    resolve_messstellen_info_files as resolve_messstellen_info_files,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    ResolvedLookup,
    failure_targets_for_consumers,
    merge_fetch_windows,
)
from rivretrieve._internal.transport import (
    HttpMethod,
    TransportRequest,
)

_INFO_URL = "https://ehyd.gv.at/services/Messstellen/info"
_OWF_URL = "https://ehyd.gv.at/services/MessstellenExtraData/owf"
_PEGEL_URLS: dict[Literal["pegel_bgis", "pegel_longterm"], str] = {
    "pegel_bgis": "https://ehyd.gv.at/services/Diagram/pegelBgis",
    "pegel_longterm": "https://ehyd.gv.at/services/Diagram/pegelLongterm",
}


class AtEhydRequestPlanner:
    """Deduplicate ``Messstellen/info`` prerequisite lookups and share Pegel Aktuell endpoints."""

    def _partition_needs(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[
        dict[str, list[ConsumerNeed]],
        dict[str, dict[Literal["pegel_bgis", "pegel_longterm"], list[ConsumerNeed]]],
    ]:
        owf_by_station: dict[str, list[ConsumerNeed]] = {}
        pegel_by_station: dict[str, dict[Literal["pegel_bgis", "pegel_longterm"], list[ConsumerNeed]]] = {}
        for need in needs:
            try:
                product_config = config.products[need.product]
            except KeyError as error:
                raise FatalContractError(f"at_ehyd product is absent from provider config: {need.product}") from error
            if need.rendered != ():
                raise FatalContractError(
                    f"at_ehyd source-fixed product received unexpected rendered windows: {need.product}"
                )
            coords = product_config.coordinates.value
            if isinstance(coords, AtEhydOwfCoordinates):
                owf_by_station.setdefault(need.station, []).append(need)
            elif isinstance(coords, AtEhydPegelCoordinates):
                pegel_by_station.setdefault(need.station, {}).setdefault(coords.subsystem, []).append(need)
            else:
                raise FatalContractError(f"at_ehyd product has invalid source coordinates: {need.product}")
        return owf_by_station, pegel_by_station

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        owf_by_station, _ = self._partition_needs(needs, config)
        return tuple(
            PlannedLookup(
                key=("at_ehyd_info", station),
                consumers=tuple(station_needs),
                request=TransportRequest(
                    method=HttpMethod.GET,
                    url=_INFO_URL,
                    params={"hzbnr": station},
                    headers={"Accept": "application/json"},
                ),
                source_coordinates=SourceCoordinates(AtEhydInfoCoordinates()),
                fetch_window=merge_fetch_windows([item.fetch_window for item in station_needs]),
                window_in_identity=False,
                emit_payload=True,
                service_id="at_ehyd.ehyd",
                resolve_payload=resolve_info_group,
            )
            for station, station_needs in owf_by_station.items()
        )

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        owf_by_station, pegel_by_station = self._partition_needs(needs, config)
        requests: list[PlannedObservationRequest] = []
        for station in tuple(dict.fromkeys(need.station for need in needs)):
            for need in owf_by_station.get(station, ()):
                resolution = lookups.get((("at_ehyd_info", station), station, need.product))
                if not isinstance(resolution, ResolvedLookup) or not isinstance(resolution.value, Mapping):
                    continue
                file_nr = cast("Mapping[ProductId, int]", resolution.value).get(need.product)
                if file_nr is None:
                    continue
                requests.append(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=TransportRequest(
                            method=HttpMethod.GET,
                            url=_OWF_URL,
                            params={"id": station, "file": str(file_nr)},
                        ),
                        source_coordinates=config.products[need.product].coordinates,
                        fetch_window=need.fetch_window,
                        prerequisite_acquisition_ids=(resolution.acquisition_id,),
                        failure_targets=failure_targets_for_consumers((need,)),
                        service_id="at_ehyd.ehyd",
                    )
                )

            for subsystem, group_needs in pegel_by_station.get(station, {}).items():
                consumers = tuple(group_needs)
                coordinates = (
                    config.products[consumers[0].product].coordinates
                    if len(consumers) == 1
                    else SourceCoordinates(AtEhydPegelEndpointCoordinates(subsystem))
                )
                requests.append(
                    PlannedObservationRequest(
                        consumers=consumers,
                        request=TransportRequest(
                            method=HttpMethod.GET,
                            url=_PEGEL_URLS[subsystem],
                            params={"hzbnr": station},
                            headers={"Accept": "application/json"},
                        ),
                        source_coordinates=coordinates,
                        fetch_window=merge_fetch_windows([item.fetch_window for item in consumers]),
                        failure_targets=failure_targets_for_consumers(consumers),
                        service_id="at_ehyd.ehyd",
                        interpret_group=parse_group if len(consumers) > 1 else None,
                    )
                )
        return ObservationPlan(requests=tuple(requests))
