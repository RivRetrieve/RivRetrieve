"""Request planning and acquisition for Germany (Bavaria) LfU GKD Bayern (``de_bayern``)."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from types import MappingProxyType

from rivretrieve._internal.engine import (
    ParsedSeries,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceCoordinates,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.de_bayern.config import (
    GKD_BASE_URL,
    GKD_SERVICE_ID,
    DeBayernProductCoordinates,
    DeBayernRouteCoordinates,
    DeBayernStationCodeEntry,
    validate_station_id,
)
from rivretrieve._internal.providers.de_bayern.parse import parse_group
from rivretrieve._internal.providers.de_bayern.series import ResolutionKind, ThemeName
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
)
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    RetrievalOutcome,
    SourceSeries,
    TimeAxis,
    stable_id,
)
from rivretrieve._internal.transport import HttpMethod, TransportRequest

_PROVIDER_ID = ProviderId("de_bayern")


def _iso_to_german_date(iso_date: str) -> str:
    parts = iso_date.split("-")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise FatalContractError(f"Expected ISO YYYY-MM-DD rendered date, got {iso_date!r}")
    year, month, day = parts
    return f"{day}.{month}.{year}"


def _query_params_for_rendered(rendered: RenderedWindow, *, resolution: str) -> dict[str, str]:
    if rendered.stop is None:
        raise FatalContractError(f"de_bayern rendered window requires an inclusive stop: {rendered!r}")
    if resolution == "daily":
        if (
            len(rendered.start) == 4
            and len(rendered.stop) == 4
            and rendered.start.isdigit()
            and rendered.stop.isdigit()
        ):
            return {"beginn": f"01.01.{rendered.start}", "ende": f"31.12.{rendered.stop}"}
        return {"beginn": _iso_to_german_date(rendered.start), "ende": _iso_to_german_date(rendered.stop)}
    return {"beginn": _iso_to_german_date(rendered.start), "ende": _iso_to_german_date(rendered.stop)}


def _request_target(
    station: str,
    product: ProductId,
    known_series: tuple[SourceSeries, ...],
) -> SourceSeries | SourceRequestTarget:
    matching = tuple(item for item in known_series if item.station_id == station and item.product_id == str(product))
    if len(matching) == 1:
        return matching[0]
    return SourceRequestTarget(station, str(product))


class DeBayernRequestPlanner:
    """Plan GKD Bayern HTML ``/jahreswerte/tabelle`` (shared daily) and ``/messwerte/tabelle`` requests."""

    def __init__(self, station_codes: Mapping[str, DeBayernStationCodeEntry] = MappingProxyType({})) -> None:
        self._station_codes: Mapping[str, DeBayernStationCodeEntry] = MappingProxyType(dict(station_codes))

    def _parse_group(
        self,
        payload: Payload,
        pair_payloads: Mapping[tuple[str, ProductId], Payload],
        config: ProviderConfig,
    ) -> dict[tuple[str, ProductId], ParsedSeries]:
        return parse_group(
            payload,
            pair_payloads,
            config,
            station_codes=self._station_codes,
        )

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
        grouped_needs: dict[tuple[str, ThemeName, ResolutionKind, str, RenderedWindow], list[ConsumerNeed]] = {}
        unresolved_outcomes: list[RetrievalOutcome] = []
        unresolved_inventories: list[InventorySnapshot] = []
        unresolved_issues: list[Issue] = []

        for need in needs:
            clean_station = validate_station_id(need.station)
            try:
                configured = config.products[need.product]
            except KeyError as exc:
                raise FatalContractError(f"de_bayern product is absent from provider config: {need.product}") from exc
            coords = configured.coordinates.value
            if not isinstance(coords, DeBayernProductCoordinates):
                raise FatalContractError(f"de_bayern product has invalid source coordinates: {need.product}")

            entry = self._station_codes.get(clean_station)
            slug = entry.slug_for_theme(coords.theme) if entry is not None else None
            if entry is None or slug is None:
                reason = (
                    f"Station {clean_station} is absent from de_bayern packaged CC BY 4.0 station_codes.json"
                    if entry is None
                    else f"Station {clean_station} has no eligible de_bayern {coords.theme} route in station_codes.json"
                )
                outcome_id = stable_id(
                    "de_bayern",
                    "station_codes",
                    clean_station,
                    str(need.product),
                    need.window.model_dump_json(),
                )
                unresolved_outcomes.append(
                    RetrievalOutcome(
                        outcome_id=outcome_id,
                        series_id=None,
                        station_id=clean_station,
                        product_id=str(need.product),
                        window=need.window,
                        status=OutcomeStatus.UNRESOLVED,
                        reason=reason,
                    )
                )
                unresolved_inventories.append(
                    InventorySnapshot(
                        snapshot_id=stable_id(
                            "de_bayern",
                            "station_codes-unresolved",
                            clean_station,
                            str(need.product),
                            need.window.model_dump_json(),
                        ),
                        scope=need.scope,
                        members=(),
                        completeness=InventoryCompleteness.INCOMPLETE,
                        access="Packaged de_bayern station_codes.json",
                        origin="catalogue",
                        window=need.window,
                        evidence=("catalogue:de_bayern:station_codes.json",),
                        reason=reason,
                    )
                )
                unresolved_issues.append(
                    Issue(
                        severity="warning",
                        code="source.inventory_unresolved",
                        message=reason,
                        details={
                            "station_id": clean_station,
                            "product_id": str(need.product),
                            "outcome_id": outcome_id,
                        },
                        provider_id=_PROVIDER_ID,
                    )
                )
                continue

            if not need.rendered:
                raise FatalContractError(f"de_bayern product requires rendered windows: {need.product}")
            for rendered in need.rendered:
                group_key = (clean_station, coords.theme, coords.resolution, slug, rendered)
                grouped_needs.setdefault(group_key, []).append(need)

        requests: list[PlannedObservationRequest] = []
        for (_station_id, theme, resolution, slug, rendered), raw_consumers in grouped_needs.items():
            consumers = tuple(raw_consumers)
            subpath = "jahreswerte/tabelle" if resolution == "daily" else "messwerte/tabelle"
            url = f"{GKD_BASE_URL}/{theme}/{slug}/{subpath}"
            params = _query_params_for_rendered(rendered, resolution=resolution)
            bounds = rendered.bounds if rendered.bounds is not None else consumers[0].fetch_window
            targets = tuple(_request_target(need.station, need.product, need.known_series) for need in consumers)
            route_coords = DeBayernRouteCoordinates(theme=theme, resolution=resolution)
            requests.append(
                PlannedObservationRequest(
                    consumers=consumers,
                    request=TransportRequest(
                        method=HttpMethod.GET,
                        url=url,
                        params=params,
                        headers={"Accept": "text/html,application/xhtml+xml,*/*"},
                    ),
                    source_coordinates=SourceCoordinates(route_coords),
                    fetch_window=bounds,
                    acquisition_axis=TimeAxis.NATIVE,
                    failure_targets=targets,
                    service_id=GKD_SERVICE_ID,
                    interpret_group=self._parse_group if len(consumers) > 1 else None,
                )
            )

        return ObservationPlan(
            requests=tuple(requests),
            outcomes=tuple(unresolved_outcomes),
            inventories=tuple(unresolved_inventories),
            issues=tuple(unresolved_issues),
        )


__all__ = [
    "DeBayernRequestPlanner",
]
