"""Acquire bounded SENAMHI partitions while preserving the complete source bytes.

Hourly responses may extend before their planned ownership interval. Integration
must enforce that interval before combining responses, including revised values.
This module leaves parsing and public registration to their respective stages.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping

from rivretrieve._internal.engine import (
    ProviderConfig,
    RenderedWindow,
    SourceCoordinates,
    StopConvention,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.pe_senamhi.parse import interpret_planned_group
from rivretrieve._internal.providers.pe_senamhi.series import (
    SenamhiSourceCoordinates as SenamhiSourceCoordinates,
)
from rivretrieve._internal.providers.pe_senamhi.series import (
    series_mappings,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
)
from rivretrieve._internal.transport import HttpMethod, TransportRequest


def window_declaration(coordinates: SenamhiSourceCoordinates) -> WindowDeclaration:
    """Declare request partitions, independently of observation frequency."""
    if coordinates.subsystem == "monthly_archive":
        return WindowDeclaration(
            WindowGranularity("year-month"), WindowRenderingVocabulary.YEAR_MONTH, StopConvention.INCLUSIVE
        )
    if coordinates.resolution == "DAILY":
        return WindowDeclaration(
            WindowGranularity("year"), WindowRenderingVocabulary.DATE, StopConvention.INCLUSIVE, year_start_month=9
        )
    return WindowDeclaration(
        WindowGranularity("fixed-backward-span"), WindowRenderingVocabulary.DATE, StopConvention.INCLUSIVE, size=2
    )


class PeSenamhiRequestPlanner:
    """Coalesce SENAMHI monthly archive requests while preserving separate PHISIS routes."""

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
        groups: dict[tuple[str, str, str | None, str | None, str | None, RenderedWindow], list[ConsumerNeed]] = {}
        for need in needs:
            try:
                route = config.products[need.product].coordinates.value
            except KeyError as error:
                raise FatalContractError(f"SENAMHI product is absent from provider config: {need.product}") from error
            if not isinstance(route, SenamhiSourceCoordinates) or not need.rendered:
                raise FatalContractError("SENAMHI requires coordinates and planned windows for each product")
            for window in need.rendered:
                if window.bounds is None:
                    raise FatalContractError("SENAMHI requires engine-established partition bounds")
                key = (
                    need.station,
                    route.subsystem,
                    route.resolution,
                    route.variable if route.subsystem == "phisis" else None,
                    route.unit if route.subsystem == "phisis" else None,
                    window,
                )
                groups.setdefault(key, []).append(need)

        requests: list[PlannedObservationRequest] = []
        for (station, _sub, _res, _var, _unit, window), group_needs in groups.items():
            assert window.bounds is not None
            consumers = tuple(group_needs)
            head_route = config.products[consumers[0].product].coordinates.value
            assert isinstance(head_route, SenamhiSourceCoordinates)
            targets = tuple(
                mapping.source_series("pe_senamhi", station, consumer.product)
                for consumer in consumers
                for route in (config.products[consumer.product].coordinates.value,)
                if isinstance(route, SenamhiSourceCoordinates)
                for mapping in series_mappings(route.subsystem, route.resolution, route.variable, route.unit).values()
            )
            requests.append(
                PlannedObservationRequest(
                    consumers=consumers,
                    request=_request(station, head_route, window),
                    source_coordinates=SourceCoordinates(head_route),
                    fetch_window=window.bounds,
                    failure_targets=targets,
                    service_id="pe_senamhi.api",
                    interpret_group=interpret_planned_group,
                )
            )
        return ObservationPlan(requests=tuple(requests))


def _request(station: str, route: SenamhiSourceCoordinates, window: RenderedWindow) -> TransportRequest:
    base = "https://servicios.senamhi.gob.pe/api"
    if route.subsystem == "monthly_archive":
        if window.stop is not None:
            raise FatalContractError("SENAMHI monthly selectors require year-month rendering")
        return TransportRequest(
            HttpMethod.GET,
            f"{base}/station/stations/{station}/readings",
            params={"period": window.start.replace("-", "")},
        )
    if window.stop is None:
        raise FatalContractError("SENAMHI PHISIS selectors require rendered date stops")
    clock = "T23:59" if route.resolution == "DAILY" else "T23:59:59"
    return TransportRequest(
        HttpMethod.GET,
        f"{base}/hydrology/stations/{station}/hydrogram",
        params={"type": route.resolution, "variable": route.variable, "date": window.stop + clock},
    )
