"""Plan and acquire Bavaria LfU GKD Bayern (``de_bayern``) stateless HTML ``tblsort`` tables."""

from __future__ import annotations

import re
from collections.abc import Hashable, Mapping
from datetime import datetime
from typing import Literal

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
from rivretrieve._internal.providers.de_bayern.config import (
    DeBayernProductCoordinates,
    DeBayernRouteCoordinates,
)
from rivretrieve._internal.providers.de_bayern.parse import (
    DeBayernStationCodeEntry,
    parse,
    parse_group,
)
from rivretrieve._internal.providers.de_bayern.series import validate_station_id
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

GKD_BASE_URL = "https://www.gkd.bayern.de/de/fluesse"
GKD_SERVICE_ID = "de_bayern.gkd_html"

_SAFE_SLUG_RE = re.compile(r"^[a-z0-9_]+/[a-z0-9-]+-\d{8}$")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def _iso_to_dmy(iso_date: str) -> str:
    match = _ISO_DATE_RE.match(iso_date)
    if match is None:
        raise FatalContractError(f"de_bayern rendered window bound must be YYYY-MM-DD, got {iso_date!r}")
    year, month, day = match.groups()
    return f"{day}.{month}.{year}"


def _validate_dmy_pair(rendered: RenderedWindow) -> tuple[str, str]:
    if rendered.stop is None:
        raise FatalContractError(f"de_bayern rendered window must carry start and stop dates: {rendered!r}")
    if rendered.start > rendered.stop:
        raise FatalContractError(f"de_bayern rendered start exceeds stop: {rendered.start}..{rendered.stop}")
    return _iso_to_dmy(rendered.start), _iso_to_dmy(rendered.stop)


def build_table_url(
    theme: Literal["abfluss", "wasserstand", "wassertemperatur"],
    route_slug: str,
    stream: Literal["jahreswerte", "messwerte"],
) -> str:
    """Build and strictly validate a ``robots.txt``-allowed GKD Bayern ``/tabelle`` URL."""
    if theme not in ("abfluss", "wasserstand", "wassertemperatur"):
        raise FatalContractError(f"Unsupported de_bayern theme: {theme!r}")
    if stream not in ("jahreswerte", "messwerte"):
        raise FatalContractError(f"Unsupported de_bayern stream: {stream!r}")
    if not _SAFE_SLUG_RE.match(route_slug) or ".." in route_slug:
        raise FatalContractError(f"Invalid or unsafe de_bayern route_slug: {route_slug!r}")
    url = f"{GKD_BASE_URL}/{theme}/{route_slug}/{stream}/tabelle"
    for forbidden in ("/webservices/", "/downloadcenter/"):
        if forbidden in url:
            raise FatalContractError(f"Forbidden robots.txt path in de_bayern URL: {url!r}")
    return url


def _request_target(
    station: str, product: ProductId, known_series: tuple[SourceSeries, ...]
) -> SourceSeries | SourceRequestTarget:
    matching = tuple(item for item in known_series if item.station_id == station and item.product_id == str(product))
    if len(matching) == 1:
        return matching[0]
    return SourceRequestTarget(station, str(product))


class DeBayernRequestPlanner:
    """Coalesce GKD Bayern requests across co-published daily statistics sharing station, theme, and window."""

    def __init__(self, station_codes: Mapping[str, DeBayernStationCodeEntry] | None = None) -> None:
        self._station_codes = station_codes or {}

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
        type _GroupKey = tuple[str, DeBayernRouteCoordinates, tuple[str, str]]
        groups: dict[_GroupKey, tuple[FetchWindow, list[ConsumerNeed]]] = {}

        for need in needs:
            clean_station = validate_station_id(need.station)
            try:
                configured = config.products[need.product]
            except KeyError as error:
                raise FatalContractError(f"de_bayern product is absent from provider config: {need.product}") from error
            coords = configured.coordinates.value
            if not isinstance(coords, DeBayernProductCoordinates):
                raise FatalContractError(f"de_bayern product has invalid source coordinates: {need.product}")
            if not need.rendered:
                raise FatalContractError(f"de_bayern product requires rendered windows: {need.product}")

            route = DeBayernRouteCoordinates(theme=coords.theme, stream=coords.stream)
            for rendered in need.rendered:
                dmy_pair = _validate_dmy_pair(rendered)
                bounds = rendered.bounds if rendered.bounds is not None else need.fetch_window
                key: _GroupKey = (clean_station, route, dmy_pair)
                existing = groups.get(key)
                if existing is None:
                    groups[key] = (bounds, [need])
                else:
                    if existing[0] != bounds:
                        raise FatalContractError("de_bayern shared route received differing fetch bounds")
                    if need not in existing[1]:
                        existing[1].append(need)

        requests: list[PlannedObservationRequest] = []
        station_codes = self._station_codes
        for (station, route, (beginn, ende)), (bounds, group_needs) in groups.items():
            entry = station_codes.get(station)
            slug = entry.slug_for_theme(route.theme) if entry is not None else None
            if slug is None:
                # Valid regional prefix fallback so unknown stations reach GKD's 404 router cleanly
                slug = f"kelheim/station-{station}"
            url = build_table_url(route.theme, slug, route.stream)
            consumers = tuple(group_needs)
            known = tuple(s for n in consumers for s in n.known_series)
            targets = tuple(_request_target(n.station, n.product, n.known_series) for n in consumers)
            requests.append(
                PlannedObservationRequest(
                    consumers=consumers,
                    request=TransportRequest(
                        method=HttpMethod.GET,
                        url=url,
                        params={"beginn": beginn, "ende": ende},
                        headers={"Accept": "text/html,application/xhtml+xml,*/*"},
                        replay_safety=ReplaySafety.SAFE,
                    ),
                    source_coordinates=SourceCoordinates(route),
                    fetch_window=bounds,
                    acquisition_axis=TimeAxis.NATIVE,
                    failure_targets=targets,
                    service_id=GKD_SERVICE_ID,
                    interpret_payload=(
                        None
                        if len(consumers) > 1
                        else (
                            lambda payload, cfg, _known=known, _codes=station_codes: parse(
                                payload, cfg, known_series=_known, station_codes=_codes
                            )
                        )
                    ),
                    interpret_group=(
                        (
                            lambda payload, pair_payloads, cfg, _known=known, _codes=station_codes: parse_group(
                                payload, pair_payloads, cfg, known_series=_known, station_codes=_codes
                            )
                        )
                        if len(consumers) > 1
                        else None
                    ),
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
    station_codes: Mapping[str, DeBayernStationCodeEntry] | None = None,
) -> SourceAcquisition:
    """Acquire one GKD Bayern HTML response per ``(station, route, window)`` and share across co-published columns."""
    if not stations or not products:
        raise FatalContractError("de_bayern fetch requires at least one station and product")

    start = datetime.fromisoformat(fetch_window.start.isoformat())
    end = datetime.fromisoformat(fetch_window.end.isoformat())
    interval = RequestedInterval(start, end, axis=TimeAxis.NATIVE)
    window = SeriesWindow(start=start, end=end, axis=TimeAxis.NATIVE)
    needs = tuple(
        ConsumerNeed(
            station=validate_station_id(station),
            product=product,
            scope=(
                scope.model_copy(
                    update={
                        "provider_ids": ("de_bayern",),
                        "station_ids": (validate_station_id(station),),
                        "product_ids": (str(product),),
                    }
                )
                if scope is not None
                else SeriesScope(
                    provider_ids=("de_bayern",),
                    station_ids=(validate_station_id(station),),
                    product_ids=(str(product),),
                )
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
    return execute_planned_acquisition(DeBayernRequestPlanner(station_codes=station_codes), needs, config, transport)
