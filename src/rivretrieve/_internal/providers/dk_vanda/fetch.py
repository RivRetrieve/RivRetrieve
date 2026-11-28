"""Acquire VandA water-flows/water-levels/measurements-results-current pages.

One request per station-product pair, each covering the whole rendered
window: VandA has no pagination (research/dk-vanda-source-access.md, step 1,
reconfirmed step 4), so there is no cursor-chain or chunking logic here,
unlike `fi_syke`'s nextLink loop.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from datetime import datetime

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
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
    execute_planned_acquisition,
)
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_series import SeriesScope, SeriesWindow, SourceSeries, TimeAxis
from rivretrieve._internal.transport import (
    HttpMethod,
    Transport,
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
                    failure_targets=(_request_target(need.station, need.product, need.known_series),),
                    service_id="dk_vanda.vanda",
                    response_meanings=None,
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
    """Fetch each station-product's whole rendered window in one request.

    A VandA HTTP 400 for an unresolved station/operator-station identity
    (research, step 1 and 4) is a request-shape error, not "this window has
    no observations": no `SourceResponseMeaning` mapping is supplied here, so
    it is retained as `SourceResponseMeaning.UNSPECIFIED`, exactly like any
    other undeclared failure, rather than being folded into an empty-result
    meaning it does not have.
    """
    if not stations or not products:
        raise FatalContractError("dk_vanda fetch requires at least one station and product")

    for product in products:
        if product not in config.products:
            raise FatalContractError(f"dk_vanda product is absent from provider config: {product}")
        if len(rendered_windows.get(product, ())) != 1:
            raise FatalContractError(f"dk_vanda product requires exactly one rendered window: {product}")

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
                    update={"provider_ids": ("dk_vanda",), "station_ids": (station,), "product_ids": (str(product),)}
                )
                if scope is not None
                else SeriesScope(provider_ids=("dk_vanda",), station_ids=(station,), product_ids=(str(product),))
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
    return execute_planned_acquisition(DkVandaRequestPlanner(), needs, config, transport)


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


def _request_target(
    station: str, product: ProductId, known_series: tuple[SourceSeries, ...]
) -> SourceSeries | SourceRequestTarget:
    matching = tuple(item for item in known_series if item.station_id == station and item.product_id == str(product))
    if len(matching) == 1:
        return matching[0]
    return SourceRequestTarget(station, str(product))
