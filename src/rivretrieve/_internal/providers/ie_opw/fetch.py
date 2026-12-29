"""Plan and acquire full-history OPW Hydro-Data ``year.json`` and ``*_complete.zip`` payloads."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from typing import Literal

from rivretrieve._internal.engine import (
    ProviderConfig,
    SourceCoordinates,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    failure_targets_for_consumers,
    merge_fetch_windows,
)
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_series import SourceSeries, reuse_known_series
from rivretrieve._internal.transport import HttpMethod, TransportRequest

from .config import (
    OpwCompleteZipCoordinates,
    OpwDailyYearJsonCoordinates,
    OpwDailyYearJsonEndpointCoordinates,
)
from .config import (
    validate_station_id as validate_station_id,
)
from .parse import parse_group
from .plugin import HYDRO_DATA_SERVICE_ID, PROVIDER_ID
from .series import (
    COMPLETE_ZIP_BY_PARAM,
    source_series,
)

OPW_STATIONS_BASE_URL = "https://waterlevel.ie/hydro-data/data/internet/stations/0"


def daily_year_json_url(station: str, parameter: Literal["Q", "S", "TWater"]) -> str:
    """Build anonymous OPW Hydro-Data ``year.json`` endpoint URL for ``(station, parameter)``."""
    validate_station_id(station)
    if parameter not in ("Q", "S", "TWater"):
        raise FatalContractError(f"Unsupported {PROVIDER_ID} parameter for year.json: {parameter!r}")
    return f"{OPW_STATIONS_BASE_URL}/{station}/{parameter}/year.json"


def complete_zip_url(
    station: str,
    parameter: Literal["Q", "S", "TWater"],
    route: str | None = None,
) -> str:
    """Build anonymous OPW Hydro-Data ``*_complete.zip`` URL for ``(station, parameter)``."""
    validate_station_id(station)
    spec = COMPLETE_ZIP_BY_PARAM.get(parameter)
    if spec is None or (route is not None and route != spec.route):
        raise FatalContractError(
            f"Unsupported {PROVIDER_ID} complete.zip selector: parameter={parameter!r}, route={route!r}"
        )
    return f"{OPW_STATIONS_BASE_URL}/{station}/{parameter}/{spec.route}"


def _ie_opw_failure_targets(consumers: tuple[ConsumerNeed, ...]) -> tuple[SourceSeries | SourceRequestTarget, ...]:
    resolved: list[SourceSeries | SourceRequestTarget] = []
    for target in failure_targets_for_consumers(consumers):
        if isinstance(target, SourceSeries):
            resolved.append(target)
        else:
            known = tuple(
                item
                for need in consumers
                if need.station == target.station_id and str(need.product) == target.product_id
                for item in need.known_series
            )
            try:
                resolved.append(
                    reuse_known_series(source_series(target.station_id, target.product_id, origin="mapping"), known)
                )
            except FatalContractError:
                resolved.append(target)
    return tuple(resolved)


def _validated_coordinates(
    product: ProductId,
    config: ProviderConfig,
) -> OpwDailyYearJsonCoordinates | OpwCompleteZipCoordinates:
    try:
        product_config = config.products[product]
    except KeyError as error:
        raise FatalContractError(f"{PROVIDER_ID} product is absent from provider config: {product}") from error
    coords = product_config.coordinates.value
    if not isinstance(coords, (OpwDailyYearJsonCoordinates, OpwCompleteZipCoordinates)):
        raise FatalContractError(f"{PROVIDER_ID} product has invalid source coordinates: {product}")
    return coords


class IeOpwRequestPlanner:
    """Coalesce ``{param}/year.json`` triplets per ``(station, parameter)`` and plan ``*_complete.zip`` files."""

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
        if not needs:
            return ObservationPlan()

        stations: list[str] = []
        seen_stations: set[str] = set()
        year_groups: dict[str, dict[Literal["Q", "S", "TWater"], list[ConsumerNeed]]] = {}
        zip_items: dict[str, list[tuple[ConsumerNeed, OpwCompleteZipCoordinates]]] = {}

        for need in needs:
            validate_station_id(need.station)
            if need.station not in seen_stations:
                seen_stations.add(need.station)
                stations.append(need.station)
                year_groups[need.station] = {}
                zip_items[need.station] = []
            coords = _validated_coordinates(need.product, config)
            if need.rendered != ():
                raise FatalContractError(
                    f"{PROVIDER_ID} source-fixed product received unexpected rendered windows: {need.product}"
                )
            if isinstance(coords, OpwDailyYearJsonCoordinates):
                year_groups[need.station].setdefault(coords.parameter, []).append(need)
            else:
                zip_items[need.station].append((need, coords))

        requests: list[PlannedObservationRequest] = []
        for station in stations:
            for param, group_needs in year_groups[station].items():
                consumers = tuple(group_needs)
                coords_box = (
                    config.products[consumers[0].product].coordinates
                    if len(consumers) == 1
                    else SourceCoordinates(OpwDailyYearJsonEndpointCoordinates(param))
                )
                requests.append(
                    PlannedObservationRequest(
                        consumers=consumers,
                        request=TransportRequest(
                            method=HttpMethod.GET,
                            url=daily_year_json_url(station, param),
                        ),
                        source_coordinates=coords_box,
                        fetch_window=merge_fetch_windows([need.fetch_window for need in consumers]),
                        failure_targets=_ie_opw_failure_targets(consumers),
                        service_id=HYDRO_DATA_SERVICE_ID,
                        interpret_group=parse_group if len(consumers) > 1 else None,
                    )
                )

            for need, zip_coords in zip_items[station]:
                requests.append(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=TransportRequest(
                            method=HttpMethod.GET,
                            url=complete_zip_url(station, zip_coords.parameter, zip_coords.route),
                        ),
                        source_coordinates=config.products[need.product].coordinates,
                        fetch_window=need.fetch_window,
                        failure_targets=_ie_opw_failure_targets((need,)),
                        service_id=HYDRO_DATA_SERVICE_ID,
                    )
                )

        return ObservationPlan(requests=tuple(requests))
