"""fr_hydroportail fetch : stations × products × rendered windows × FetchWindow × ProviderConfig × Transport → SourceAcquisition.

Contributed by: Thiago von Däniken
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import replace
from datetime import datetime

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    SourceCoordinates,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.fr_hydroportail.config import (
    VARIANTS,
    FrHydroportailSourceCoordinates,
    source_series,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_series import SeriesScope, SeriesWindow, SourceSeries, TimeAxis
from rivretrieve._internal.transport import HttpMethod, Transport, TransportRequest

_HYDROPORTAIL_ROOT = "https://hydro.eaufrance.fr"


class FrHydroportailRequestPlanner:
    """Plan per-variant chunked AJAX GET requests for French HydroPortail stations."""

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
            source = config.products[need.product].coordinates
            coordinates = source.value
            if not isinstance(coordinates, FrHydroportailSourceCoordinates):
                raise FatalContractError(f"fr_hydroportail product has invalid source coordinates: {need.product}")
            for window in need.rendered:
                if window.stop is None:
                    raise FatalContractError("fr_hydroportail product requires a rendered stop")
                sub_fetch_window = window.bounds or need.fetch_window
                for variant in VARIANTS:
                    target = source_series(need.station, need.product, variant)
                    if not need.scope.matches(target):
                        continue
                    request = TransportRequest(
                        HttpMethod.GET,
                        f"{_HYDROPORTAIL_ROOT}/stationhydro/ajax/{need.station}/series",
                        {
                            "hydro_series[startAt]": window.start,
                            "hydro_series[endAt]": window.stop,
                            "hydro_series[variableType]": "simple_and_interpolated_and_hourly_variable",
                            "hydro_series[simpleAndInterpolatedAndHourlyVariable]": coordinates.field,
                            "hydro_series[statusData]": variant,
                        },
                        {"Accept": "application/json"},
                    )
                    scoped_need = replace(need, known_series=(target,))
                    requests.append(
                        PlannedObservationRequest(
                            consumers=(scoped_need,),
                            request=request,
                            source_coordinates=SourceCoordinates(replace(coordinates, variant=variant)),
                            fetch_window=sub_fetch_window,
                            failure_targets=(target,),
                            service_id="fr_hydroportail.ajax",
                        )
                    )
        return ObservationPlan(requests=tuple(requests))


def fetch(
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    rendered_windows: Mapping[ProductId, tuple[RenderedWindow, ...]],
    fetch_window: FetchWindow,
    config: ProviderConfig,
    transport: Transport,
    *,
    scope: SeriesScope | None = None,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceAcquisition:
    """Acquire HydroPortail series chunks for each station, product, and selected variant."""
    start = datetime.fromisoformat(fetch_window.start.isoformat())
    end = datetime.fromisoformat(fetch_window.end.isoformat())
    interval = RequestedInterval(start, end, axis=TimeAxis.NATIVE)
    window = SeriesWindow(start=start, end=end, axis=TimeAxis.NATIVE)
    needs = tuple(
        ConsumerNeed(
            station=station,
            product=product,
            scope=(
                scope.model_copy(
                    update={
                        "provider_ids": ("fr_hydroportail",),
                        "station_ids": (station,),
                        "product_ids": (str(product),),
                    }
                )
                if scope is not None
                else SeriesScope(provider_ids=("fr_hydroportail",), station_ids=(station,), product_ids=(str(product),))
            ),
            known_series=known_series,
            interval=interval,
            window=window,
            fetch_window=fetch_window,
            rendered=rendered_windows[product],
        )
        for station in stations
        for product in products
    )
    return execute_planned_acquisition(FrHydroportailRequestPlanner(), needs, config, transport)
