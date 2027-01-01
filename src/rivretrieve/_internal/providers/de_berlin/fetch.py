"""Plan Germany (Berlin) Wasserportal Berlin (``de_berlin``) observation requests.

Each coalesced ``(station_id, thema, sreihe, smode)`` group maps to one
stateless, anonymous HTTPS ``GET`` against ``https://wasserportal.berlin.de/station.php``
with ``anzeige=d``, ``station``, ``thema``, ``sreihe``, ``smode``, and optional
start-only ``sdatum``:

- Daily (``tw``): ``sdatum = DD.MM.YYYY`` from the merged ``FetchWindow.start``.
- Monthly (``mw``): first-of-month ``sdatum = 01.MM.YYYY`` from the merged
  ``FetchWindow.start`` so mid-month bounds never skip the first requested month.
- 15-minute (``ew``): ``station.php`` silently truncates ``sdatum`` queries at
  ``sdatum + 1,825 days`` (``5 * 365`` days at ``00:00``), whereas omitting
  ``sdatum`` returns the entire retained ~5-year rolling window through the
  latest reading. Accordingly, ``sdatum`` is passed only when
  ``(end_date - start_date).days < 1800`` and omitted otherwise, keeping
  planning 100% clock-free and lossless.

Multi-column products sharing a CSV endpoint (daily ``owt`` min/mean/max,
monthly ``odf``/``wdf`` min/mean/max, and monthly ``owt`` min/mean/max) coalesce
into one HTTP request with ``interpret_group`` when multiple products are
requested for the same station.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Final, Literal

from rivretrieve._internal.engine import FetchWindow, Payload, ProviderConfig, SourceCoordinates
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
from rivretrieve._internal.source_series import ParsedSeries
from rivretrieve._internal.transport import HttpMethod, ReplaySafety, TransportRequest

from .config import DeBerlinRoute, station_routing_metadata
from .plugin import PROVIDER_ID, SERVICE_ID

__all__ = [
    "BASE_URL",
    "EW_MAX_SDATUM_SPAN_DAYS",
    "DeBerlinRequestPlanner",
    "resolve_thema",
    "select_sdatum",
]

BASE_URL: Final[str] = "https://wasserportal.berlin.de/station.php"
EW_MAX_SDATUM_SPAN_DAYS: Final[int] = 1800

Thema = Literal["ows", "wws", "odf", "wdf", "owt"]

_ACCEPT_BY_SMODE: Final[dict[str, str]] = {
    "c": "text/csv",
    "x": "application/xml, text/xml",
}


def resolve_thema(
    station_id: str,
    quantity: Literal["stage", "discharge", "temperature"],
) -> Thema:
    """Resolve upstream ``thema`` for ``(station_id, quantity)`` from packaged station metadata."""
    meta = station_routing_metadata().get(station_id)
    if meta is None:
        raise FatalContractError(f"{PROVIDER_ID} unknown station_id in request plan: {station_id!r}")
    is_land_berlin = meta.betreiber == "Land Berlin"
    if quantity == "stage":
        return "ows" if is_land_berlin else "wws"
    if quantity == "discharge":
        return "odf" if is_land_berlin else "wdf"
    if quantity == "temperature":
        if not is_land_berlin:
            raise FatalContractError(
                f"{PROVIDER_ID} water temperature (owt) is unsupported for operator {meta.betreiber!r} ({station_id!r})"
            )
        return "owt"
    raise FatalContractError(f"{PROVIDER_ID} unsupported quantity {quantity!r}")


def select_sdatum(
    sreihe: Literal["tw", "mw", "ew"],
    fetch_window: FetchWindow | None,
) -> str | None:
    """Return start-only ``DD.MM.YYYY`` ``sdatum`` or ``None`` (omitted) to avoid silent truncation."""
    if fetch_window is None:
        return None
    start = fetch_window.start
    end = fetch_window.end
    if sreihe == "tw":
        return f"{start.day:02d}.{start.month:02d}.{start.year:04d}"
    if sreihe == "mw":
        return f"01.{start.month:02d}.{start.year:04d}"
    if sreihe == "ew":
        start_d = date(start.year, start.month, start.day)
        end_d = date(end.year, end.month, end.day)
        if (end_d - start_d).days >= EW_MAX_SDATUM_SPAN_DAYS:
            return None
        return f"{start.day:02d}.{start.month:02d}.{start.year:04d}"
    raise FatalContractError(f"{PROVIDER_ID} unsupported sreihe {sreihe!r}")


def _validated_route(product: ProductId, config: ProviderConfig) -> DeBerlinRoute:
    product_cfg = config.products.get(product)
    if product_cfg is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product in request plan: {product!r}")
    route = product_cfg.coordinates.value
    if not isinstance(route, DeBerlinRoute):
        raise FatalContractError(f"{PROVIDER_ID} product has invalid source coordinates: {product!r}")
    return route


@dataclass(frozen=True, slots=True)
class DeBerlinRequestPlanner:
    """Plan coalesced per-station x thema x sreihe Wasserportal Berlin GET requests."""

    interpret_payload: Callable[[Payload, ProviderConfig], ParsedSeries] | None = None
    interpret_group: (
        Callable[
            [Payload, Mapping[tuple[str, ProductId], Payload], ProviderConfig],
            Mapping[tuple[str, ProductId], ParsedSeries],
        ]
        | None
    ) = None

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
        groups: dict[
            tuple[str, Thema, Literal["tw", "mw", "ew"], Literal["c", "x"]], list[tuple[ConsumerNeed, DeBerlinRoute]]
        ] = {}
        for need in needs:
            if need.rendered != ():
                raise FatalContractError(f"{PROVIDER_ID} unwindowed product received an unexpected rendered window")
            route = _validated_route(need.product, config)
            thema = resolve_thema(need.station, route.quantity)
            key = (need.station, thema, route.sreihe, route.smode)
            groups.setdefault(key, []).append((need, route))

        requests: list[PlannedObservationRequest] = []
        for (station_id, thema, sreihe, smode), entries in groups.items():
            consumers = tuple(need for need, _ in entries)
            first_route = entries[0][1]
            merged = merge_fetch_windows(tuple(need.fetch_window for need in consumers))
            sdatum = select_sdatum(sreihe, merged)
            params: dict[str, str] = {
                "anzeige": "d",
                "station": station_id,
                "thema": thema,
                "sreihe": sreihe,
                "smode": smode,
            }
            if sdatum is not None:
                params["sdatum"] = sdatum
            request = TransportRequest(
                method=HttpMethod.GET,
                url=BASE_URL,
                params=params,
                headers={"Accept": _ACCEPT_BY_SMODE[smode]},
                replay_safety=ReplaySafety.SAFE,
            )
            requests.append(
                PlannedObservationRequest(
                    consumers=consumers,
                    request=request,
                    source_coordinates=SourceCoordinates(first_route),
                    fetch_window=merged,
                    failure_targets=failure_targets_for_consumers(consumers),
                    service_id=SERVICE_ID,
                    interpret_payload=self.interpret_payload if len(consumers) == 1 else None,
                    interpret_group=self.interpret_group if len(consumers) > 1 else None,
                )
            )
        return ObservationPlan(requests=tuple(requests))
