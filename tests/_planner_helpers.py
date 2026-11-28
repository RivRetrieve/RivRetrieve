"""Test-only SourceRequestPlanner helpers replacing legacy Provider.fetch test stubs."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping
from dataclasses import replace

from rivretrieve._internal.engine import ProviderConfig, SourceAcquisition, WithIssues
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    SourceRequestPlanner,
)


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
