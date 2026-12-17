"""Test-only SourceRequestPlanner helpers replacing legacy Provider.fetch test stubs."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping
from dataclasses import replace
from datetime import datetime

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    WithIssues,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    SourceRequestPlanner,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_series import SeriesScope, SeriesWindow, SourceSeries, TimeAxis
from rivretrieve._internal.transport import Transport


class StaticAcquisitionPlanner:
    """Planner stub returning a prebuilt SourceAcquisition or WithIssues without HTTP calls."""

    def __init__(self, build_fn: Callable[[tuple[ConsumerNeed, ...], ProviderConfig], object]) -> None:
        self._build_fn = build_fn

    def plan_lookups(self, needs: tuple[ConsumerNeed, ...], config: ProviderConfig) -> tuple[PlannedLookup, ...]:
        del needs, config
        return ()

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        del lookups
        raw = self._build_fn(needs, config)
        if isinstance(raw, SourceAcquisition):
            acq = raw
        elif isinstance(raw, WithIssues):
            acq = SourceAcquisition(value=raw.value, issues=raw.issues)
        else:
            raise TypeError(f"Expected SourceAcquisition or WithIssues, got {type(raw)!r}")
        return ObservationPlan(requests=(), finalize=lambda _empty, _acq=acq: _acq)


class WrappingPlanner:
    """Delegate planning to ``inner`` and post-process its SourceAcquisition via ``transform``."""

    def __init__(
        self,
        inner: SourceRequestPlanner,
        transform: Callable[[SourceAcquisition], SourceAcquisition],
    ) -> None:
        self._inner = inner
        self._transform = transform

    def plan_lookups(self, needs: tuple[ConsumerNeed, ...], config: ProviderConfig) -> tuple[PlannedLookup, ...]:
        return self._inner.plan_lookups(needs, config)

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        plan = self._inner.plan_observations(needs, lookups, config)
        inner_finalize = plan.finalize

        def _finalize(acquisition: SourceAcquisition) -> SourceAcquisition:
            base = inner_finalize(acquisition) if inner_finalize is not None else acquisition
            return self._transform(base)

        return replace(plan, finalize=_finalize)


def execute_planner_fetch(
    planner: SourceRequestPlanner,
    provider_id: str,
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    rendered_windows: Mapping[ProductId, tuple[RenderedWindow, ...]],
    fetch_window: FetchWindow,
    config: ProviderConfig,
    transport: Transport,
    *,
    scope: SeriesScope | None = None,
    known_series: tuple[SourceSeries, ...] = (),
    axis: TimeAxis | Callable[[ProductId], TimeAxis] = TimeAxis.NATIVE,
) -> SourceAcquisition:
    """Execute a live provider ``SourceRequestPlanner`` across station-product pairs."""
    start = datetime.fromisoformat(fetch_window.start.isoformat())
    end = datetime.fromisoformat(fetch_window.end.isoformat())
    needs: list[ConsumerNeed] = []
    for station in stations:
        for product in products:
            product_axis = axis(product) if callable(axis) else axis
            need_scope = (
                scope.model_copy(
                    update={
                        "provider_ids": (provider_id,),
                        "station_ids": (station,),
                        "product_ids": (str(product),),
                    }
                )
                if scope is not None
                else SeriesScope(
                    provider_ids=(provider_id,),
                    station_ids=(station,),
                    product_ids=(str(product),),
                )
            )
            needs.append(
                ConsumerNeed(
                    station=station,
                    product=product,
                    scope=need_scope,
                    known_series=known_series,
                    interval=RequestedInterval(start, end, axis=product_axis),
                    window=SeriesWindow(start=start, end=end, axis=product_axis),
                    fetch_window=fetch_window,
                    rendered=rendered_windows.get(product, ()),
                )
            )
    return execute_planned_acquisition(planner, tuple(needs), config, transport)
