"""Plan and acquire NIMH daily multi-station river-runoff CSVs with cross-station coalescing."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from datetime import datetime

from rivretrieve._internal.engine import (
    ProviderConfig,
    RenderedWindow,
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
)
from rivretrieve._internal.source_acquisition import SourceResponseMeaning
from rivretrieve._internal.source_series import (
    SourceSeries,
)
from rivretrieve._internal.transport import (
    HttpMethod,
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
        return ObservationPlan(requests=tuple(requests))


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
