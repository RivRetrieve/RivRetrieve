"""Acquire Colombia IDEAM S3 historical CSV payloads with per-series failure isolation."""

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
from rivretrieve._internal.providers.co_ideam.config import CoIdeamS3CsvCoordinates
from rivretrieve._internal.providers.co_ideam.series import association_product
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
from rivretrieve._internal.transport import HttpMethod, Transport, TransportRequest

S3_HISTORICOS_CSV_BASE_URL = "https://datos.ideam.gov.co/s3-estacionesideam/observaciones/historicos/csv"


def _validate_station_id(station: str) -> None:
    if len(station) != 10 or not station.isascii() or not station.isdigit():
        raise FatalContractError(f"co_ideam station_id must be a canonical 10-digit ASCII code: {station!r}")


def s3_observation_csv_url(station: str, etiqueta: str) -> str:
    """Build the deterministic anonymous S3 CSV URL for ``(station, etiqueta)``."""
    _validate_station_id(station)
    association_product(etiqueta)
    return f"{S3_HISTORICOS_CSV_BASE_URL}/{etiqueta}/{station}-{etiqueta}.csv"


class CoIdeamRequestPlanner:
    """Plan source-fixed IDEAM S3 historical CSV GET requests."""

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
            _validate_station_id(need.station)
            if need.product not in config.products:
                raise FatalContractError(f"co_ideam product is absent from provider config: {need.product}")
            if need.rendered != ():
                raise FatalContractError(
                    f"co_ideam source-fixed product received unexpected rendered windows: {need.product}"
                )
            coords = config.products[need.product].coordinates.value
            if not isinstance(coords, CoIdeamS3CsvCoordinates):
                raise FatalContractError(f"co_ideam product has invalid source coordinates: {need.product}")
            requests.append(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=TransportRequest(
                        method=HttpMethod.GET,
                        url=s3_observation_csv_url(need.station, coords.etiqueta),
                    ),
                    source_coordinates=config.products[need.product].coordinates,
                    fetch_window=need.fetch_window,
                    failure_targets=(_request_target(need.station, need.product, need.known_series),),
                    service_id="co_ideam.s3_csv",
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
    """Fetch source-fixed IDEAM S3 CSVs while isolating per-series transport failures."""
    if not stations or not products:
        raise FatalContractError("co_ideam fetch requires at least one station and product")

    for station in stations:
        _validate_station_id(station)

    for product in products:
        try:
            product_config = config.products[product]
        except KeyError as error:
            raise FatalContractError(f"co_ideam product is absent from provider config: {product}") from error
        if rendered_windows.get(product, ()) != ():
            raise FatalContractError(f"co_ideam source-fixed product received unexpected rendered windows: {product}")
        coords = product_config.coordinates.value
        if not isinstance(coords, CoIdeamS3CsvCoordinates):
            raise FatalContractError(f"co_ideam product has invalid source coordinates: {product}")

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
                    update={"provider_ids": ("co_ideam",), "station_ids": (station,), "product_ids": (str(product),)}
                )
                if scope is not None
                else SeriesScope(provider_ids=("co_ideam",), station_ids=(station,), product_ids=(str(product),))
            ),
            known_series=known_series,
            interval=interval,
            window=window,
            fetch_window=fetch_window,
            rendered=rendered_windows.get(product, ()),
        )
        for station in stations
        for product in products
    )
    return execute_planned_acquisition(CoIdeamRequestPlanner(), needs, config, transport)


def _request_target(
    station: str, product: ProductId, known_series: tuple[SourceSeries, ...]
) -> SourceSeries | SourceRequestTarget:
    matching = tuple(item for item in known_series if item.station_id == station and item.product_id == str(product))
    if len(matching) == 1:
        return matching[0]
    return SourceRequestTarget(station, str(product))
