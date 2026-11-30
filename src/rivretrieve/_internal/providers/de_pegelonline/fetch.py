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
`RenderedWindow.bounds` (the engine's naive wall-clock bounds in the station's
native `Europe/Berlin` calendar) directly and attaches the DST-aware
`Europe/Berlin` offset (`fold=0` for `start`, `fold=1` for `end`, advancing
nonexistent spring-forward local times to the first valid post-gap instant).

A request returning `HTTP 200 []` (outside the rolling ~31-day retention buffer
or in the future) is mapped by `parse.py` to `OutcomeStatus.UNRESOLVED` so
empty rolling responses never poison the observation cache. Any unexpected
non-2xx response is turned into a `TransportFailure` by the shared engine
transport wrapper and mapped to `OutcomeStatus.FAILED`.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Literal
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
                        "start": _local_offset_isoformat(window.bounds.start, fold=0),
                        "end": _local_offset_isoformat(window.bounds.end, fold=1),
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


def _local_offset_isoformat(endpoint: WindowEndpoint, *, fold: Literal[0, 1]) -> str:
    """Render a native `Europe/Berlin` wall-clock endpoint as an offset ISO-8601 instant.

    Uses ``fold=0`` for interval starts and ``fold=1`` for interval ends across
    autumn fall-back transitions, and advances nonexistent spring-forward gap
    local times to the first valid post-gap local instant so ``start <= end``
    always holds.

    `requests` (the sender behind `Transport`) percent-encodes the literal `+`
    in the rendered offset as `%2B` automatically when building the query
    string from `TransportRequest.params`; no manual encoding is needed here.
    """
    naive = datetime.fromisoformat(endpoint.isoformat())
    local = naive.replace(tzinfo=_ZONE, fold=fold)
    roundtripped = local.astimezone(UTC).astimezone(_ZONE)
    if roundtripped.replace(tzinfo=None) != naive:
        low_utc = naive.replace(tzinfo=_ZONE, fold=1).astimezone(UTC)
        high_utc = naive.replace(tzinfo=_ZONE, fold=0).astimezone(UTC)
        post_offset = high_utc.astimezone(_ZONE).utcoffset()
        span_us = (high_utc - low_utc) // timedelta(microseconds=1)
        lo, hi = 0, span_us
        while lo < hi:
            mid = (lo + hi) // 2
            candidate = low_utc + timedelta(microseconds=mid)
            if candidate.astimezone(_ZONE).utcoffset() == post_offset:
                hi = mid
            else:
                lo = mid + 1
        return (low_utc + timedelta(microseconds=lo)).astimezone(_ZONE).isoformat()
    return local.isoformat()
