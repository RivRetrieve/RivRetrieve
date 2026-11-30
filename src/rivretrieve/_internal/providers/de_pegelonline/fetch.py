"""Plan and acquire PEGELONLINE REST API v2 `measurements.json` windows.

Request construction and shared planning only: response-body decoding lives in
`parse.py` (`parse`, `parse_records`, `_parse_records`, `_failed_parsed`,
`_numeric_or_none`, `_TRM_PRODUCTS`), split out to match every other live
provider in this codebase.

Each of the five products (`W`, `Q`, `WT`, `TRM`, `TRM_WT`) lives at its own
independent `/stations/{uuid}/{shortname}/measurements.json` route; there is
nothing to decode jointly and no pagination or overflow subdivision is needed
(PEGELONLINE documents no row cap, and a full 31-day 1-minute window is at most
~44,640 rows, comfortably one response).

PEGELONLINE's REST API v2 requires an explicit `start`/`end` ISO-8601 instant
with a `Europe/Berlin` UTC offset (never a fixed offset: MEZ `+01:00`/MESZ
`+02:00` alternate across the DST boundary) and never omits `start` (omitting
it silently truncates the response to the last 10 days). This module reads
`RenderedWindow.bounds` (the engine's own UTC wall-clock bounds) directly and
converts each endpoint to a DST-aware `Europe/Berlin` offset string.

A request outside the rolling ~31-day retention buffer returns `HTTP 200` with
an empty JSON array `[]`; `parse.py` maps this to an ordinary
`OutcomeStatus.EMPTY` without pre-clipping retention bounds. Any unexpected
non-2xx response is turned into a `TransportFailure` by the shared engine
transport wrapper and mapped to `OutcomeStatus.FAILED`.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    SourceCoordinates,
    WindowEndpoint,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_pegelonline.config import PegelOnlineTimeseries
from rivretrieve._internal.providers.de_pegelonline.parse import parse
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
from rivretrieve._internal.transport import HttpMethod, ReplaySafety, Transport, TransportRequest

_BASE_URL = "https://www.pegelonline.wsv.de/webservices/rest-api/v2"
_ZONE = ZoneInfo("Europe/Berlin")
PEGELONLINE_SERVICE_ID = "de_pegelonline.rest_v2"


class PegelOnlineRequestPlanner:
    """Plan independent per-station x product x window REST API v2 requests."""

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
            coordinates = config.products[need.product].coordinates.value
            if not isinstance(coordinates, PegelOnlineTimeseries):
                raise FatalContractError(f"de_pegelonline product has invalid source coordinates: {need.product}")
            for window in need.rendered:
                if window.bounds is None:
                    raise FatalContractError("de_pegelonline acquisition requires engine-rendered bounds")
                request = TransportRequest(
                    HttpMethod.GET,
                    f"{_BASE_URL}/stations/{need.station}/{coordinates.shortname}/measurements.json",
                    params={
                        "start": _local_offset_isoformat(window.bounds.start),
                        "end": _local_offset_isoformat(window.bounds.end),
                    },
                    headers={"Accept": "application/json"},
                    replay_safety=ReplaySafety.SAFE,
                )
                requests.append(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=request,
                        source_coordinates=SourceCoordinates(coordinates),
                        fetch_window=window.bounds,
                        failure_targets=(SourceRequestTarget(need.station, str(need.product)),),
                        service_id=PEGELONLINE_SERVICE_ID,
                        interpret_payload=parse,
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
    """Acquire bounded PEGELONLINE REST API v2 windows via the shared request planner."""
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
                        "provider_ids": ("de_pegelonline",),
                        "station_ids": (station,),
                        "product_ids": (str(product),),
                    }
                )
                if scope is not None
                else SeriesScope(provider_ids=("de_pegelonline",), station_ids=(station,), product_ids=(str(product),))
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
    return execute_planned_acquisition(PegelOnlineRequestPlanner(), needs, config, transport)


def _local_offset_isoformat(endpoint: WindowEndpoint) -> str:
    """Render an engine UTC wall-clock endpoint as a DST-aware Europe/Berlin ISO-8601 instant.

    `requests` (the sender behind `Transport`) percent-encodes the literal `+`
    in the rendered offset as `%2B` automatically when building the query
    string from `TransportRequest.params`; no manual encoding is needed here.
    """
    utc_instant = datetime.fromisoformat(endpoint.isoformat()).replace(tzinfo=UTC)
    return utc_instant.astimezone(_ZONE).isoformat()
