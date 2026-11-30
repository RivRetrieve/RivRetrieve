"""Plan and acquire NIMH daily multi-station river-runoff CSVs with cross-station coalescing."""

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
from rivretrieve._internal.providers.bg_nimh.config import (
    BgNimhDailyCsvRoute,
    BgNimhSourceCoordinates,
)
from rivretrieve._internal.providers.bg_nimh.parse import parse_group
from rivretrieve._internal.providers.bg_nimh.series import SPECS_BY_PRODUCT_ID, source_series
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_acquisition import SourceResponseMeaning
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    TimeAxis,
    stable_id,
)
from rivretrieve._internal.transport import (
    HttpMethod,
    Transport,
    TransportRequest,
)

BASE_CSV_URL = "https://info.meteo.bg/openData/static/hydro/maps"
SERVICE_ID = "bg_nimh.opendata"

# NIMH purges daily CSVs on a calendar-month boundary (~3-4 months rolling retention)
# and today's CSV returns 404 before morning generation (~08:20-08:45 UTC).
_DAILY_CSV_RESPONSE_MEANINGS = {404: SourceResponseMeaning.NO_OBSERVATIONS}


class BgNimhRequestPlanner:
    """Coalesce NIMH daily CSV requests across all co-requested stations and products per day."""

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
        # Each WEB_stations_HYDRO{YYYYMMDD}.csv file contains all 68 operational stations
        # and both stage (H) and discharge (Q) for one day: coalesce across stations & products.
        groups: dict[RenderedWindow, list[ConsumerNeed]] = {}
        targets: dict[tuple[str, str], SourceSeries] = {}
        for need in needs:
            _coordinates(need.product, config)
            targets.setdefault(
                (need.station, str(need.product)),
                source_series(need.station, SPECS_BY_PRODUCT_ID[str(need.product)]),
            )
            for window in need.rendered:
                if window.bounds is None:
                    raise FatalContractError("bg_nimh requires engine-established daily bounds")
                groups.setdefault(window, []).append(need)

        requests: list[PlannedObservationRequest] = []
        for window, group_needs in groups.items():
            assert window.bounds is not None
            calendar_date = _calendar_date(window)
            consumers = tuple(group_needs)
            requests.append(
                PlannedObservationRequest(
                    consumers=consumers,
                    request=_request(calendar_date),
                    source_coordinates=SourceCoordinates(BgNimhDailyCsvRoute(calendar_date)),
                    fetch_window=window.bounds,
                    service_id=SERVICE_ID,
                    response_meanings=_DAILY_CSV_RESPONSE_MEANINGS,
                    failure_targets=tuple(targets[(need.station, str(need.product))] for need in consumers),
                    interpret_group=parse_group if len(consumers) > 1 else None,
                )
            )
        return ObservationPlan(
            requests=tuple(requests),
            finalize=lambda acq: _finalize_acquisition(acq, targets),
        )


def _finalize_acquisition(
    acquisition: SourceAcquisition,
    targets: Mapping[tuple[str, str], SourceSeries],
) -> SourceAcquisition:
    """Attach pair-scoped per-day acquisition inventories so multi-day store reuse can compose them."""
    definitions: dict[str, SourceSeries] = {item.series_id: item for item in acquisition.series}
    inventories: list[InventorySnapshot] = list(acquisition.inventories)
    for item in acquisition.value:
        if not isinstance(item.source_coordinates.value, BgNimhDailyCsvRoute):
            continue
        day_window = SeriesWindow(
            start=datetime.fromisoformat(item.fetch_window.start.isoformat()),
            end=datetime.fromisoformat(item.fetch_window.end.isoformat()),
            axis=TimeAxis.NATIVE,
        )
        retrieved_at = item.origin.retrieved_at if isinstance(item.origin.retrieved_at, datetime) else None
        for station, product in item.station_products:
            target = targets.get((station, str(product)))
            if target is None:
                continue
            definitions[target.series_id] = target
            inventories.append(
                InventorySnapshot(
                    snapshot_id=stable_id(
                        "bg_nimh",
                        "daily-csv-acquired-inventory",
                        station,
                        str(product),
                        day_window.model_dump_json(),
                        item.acquisition_id,
                    ),
                    scope=SeriesScope(
                        provider_ids=("bg_nimh",),
                        station_ids=(station,),
                        product_ids=(str(product),),
                    ),
                    members=(target.series_id,),
                    member_facts=((target.series_id, tuple(fact.facts_id for fact in target.facts)),),
                    completeness=InventoryCompleteness.COMPLETE,
                    access="static/hydro/maps/WEB_stations_HYDRO",
                    origin="response",
                    acquired_at=retrieved_at,
                    window=day_window,
                    evidence=(f"source-call:{item.acquisition_id}",),
                )
            )
    return replace(
        acquisition,
        series=tuple(definitions.values()),
        inventories=tuple(inventories),
    )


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
    """Fetch per-day static NIMH CSVs, coalescing across all requested stations and products."""
    for product in products:
        _coordinates(product, config)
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
                        "provider_ids": ("bg_nimh",),
                        "station_ids": (station,),
                        "product_ids": (str(product),),
                    }
                )
                if scope is not None
                else SeriesScope(provider_ids=("bg_nimh",), station_ids=(station,), product_ids=(str(product),))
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
    return execute_planned_acquisition(BgNimhRequestPlanner(), needs, config, transport)


def _coordinates(product: ProductId, config: ProviderConfig) -> BgNimhSourceCoordinates:
    try:
        value = config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"bg_nimh product is absent from provider config: {product}") from error
    if not isinstance(value, BgNimhSourceCoordinates):
        raise FatalContractError(f"bg_nimh product has invalid source coordinates: {product}")
    return value


def _calendar_date(window: RenderedWindow) -> str:
    if window.stop is not None and window.stop != window.start:
        raise FatalContractError(
            f"bg_nimh daily window must span a single calendar date, got {window.start!r}..{window.stop!r}"
        )
    try:
        parsed = datetime.strptime(window.start, "%Y-%m-%d")
    except ValueError as error:
        raise FatalContractError(f"bg_nimh rendered date must be YYYY-MM-DD, got {window.start!r}") from error
    return parsed.date().isoformat()


def _request(calendar_date: str) -> TransportRequest:
    compact = calendar_date.replace("-", "")
    return TransportRequest(
        method=HttpMethod.GET,
        url=f"{BASE_CSV_URL}/WEB_stations_HYDRO{compact}.csv",
        headers={"Accept": "text/csv, text/plain;q=0.9, */*;q=0.1"},
    )
