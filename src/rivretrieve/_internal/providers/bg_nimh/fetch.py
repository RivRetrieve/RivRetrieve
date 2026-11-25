"""Acquire NIMH daily multi-station river-runoff CSVs and retain bounded failures."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from rivretrieve._internal.authentication import CredentialExchangeError
from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.bg_nimh.config import BgNimhSourceCoordinates
from rivretrieve._internal.providers.bg_nimh.series import SPECS_BY_PRODUCT_ID, source_series
from rivretrieve._internal.source_acquisition import (
    FailedSourceRequest,
    SourceResponseMeaning,
    attempt_request,
    http_response_meaning,
)
from rivretrieve._internal.source_series import SeriesScope, SeriesWindow, SourceSeries
from rivretrieve._internal.transport import (
    HttpMethod,
    Transport,
    TransportFailure,
    TransportRequest,
    TransportResponse,
)

BASE_CSV_URL = "https://info.meteo.bg/openData/static/hydro/maps"

# NIMH purges daily CSVs on a calendar-month boundary (~3-4 months rolling retention)
# and today's CSV returns 404 before morning generation (~08:20-08:45 UTC).
_DAILY_CSV_RESPONSE_MEANINGS = {404: SourceResponseMeaning.NO_OBSERVATIONS}


@dataclass(frozen=True, slots=True)
class BgNimhDailyCsvRoute:
    """Single-day static CSV route co-publishing both stage (H) and discharge (Q)."""

    calendar_date: str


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
    """Fetch per-day static NIMH CSVs, sharing one GET across co-requested products."""
    del fetch_window
    for product in products:
        _coordinates(product, config)

    groups: dict[RenderedWindow, list[ProductId]] = {}
    for product in products:
        for window in rendered_windows[product]:
            groups.setdefault(window, []).append(product)

    payloads: list[Payload] = []
    failures: list[FailedSourceRequest] = []
    for station in stations:
        for window, group_products in groups.items():
            if window.bounds is None:
                raise FatalContractError("bg_nimh requires engine-established daily bounds")
            calendar_date = _calendar_date(window)
            request = _request(calendar_date)
            response = attempt_request(transport, request)
            if isinstance(response, (TransportFailure, CredentialExchangeError)):
                meaning = http_response_meaning(response, _DAILY_CSV_RESPONSE_MEANINGS)
                call_id = uuid4().hex
                for product in group_products:
                    spec = SPECS_BY_PRODUCT_ID[str(product)]
                    failures.append(
                        FailedSourceRequest(
                            uuid4().hex,
                            source_series(station, spec),
                            SeriesWindow(
                                start=datetime.fromisoformat(window.bounds.start.isoformat()),
                                end=datetime.fromisoformat(window.bounds.end.isoformat()),
                            ),
                            request,
                            response,
                            meaning=meaning,
                            call_id=call_id,
                        )
                    )
                continue
            payloads.append(
                Payload(
                    source_coordinates=SourceCoordinates(BgNimhDailyCsvRoute(calendar_date)),
                    station_products=tuple((station, product) for product in group_products),
                    fetch_window=window.bounds,
                    content=response.content,
                    origin=_origin(response),
                    prerequisite_calls=response.prerequisite_calls,
                    scope=scope,
                    known_series=known_series,
                    attempt_traces=response.attempt_traces,
                )
            )
    return SourceAcquisition(value=tuple(payloads), failed_requests=tuple(failures))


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


def _origin(response: TransportResponse) -> SourceCallOrigin:
    return SourceCallOrigin(
        url=response.url,
        request_parameters=response.request_parameters,
        status_code=response.status_code,
        retrieved_at=response.retrieved_at,
        content_type=response.content_type if response.content_type is not None else UnknownOriginFact(),
        source_path=UnknownOriginFact(),
        query=UnknownOriginFact(),
        attempts=response.attempts,
    )
