"""Provider protocols consumed by the shared engine driver."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from rivretrieve._internal.engine import Payload, ProductWindowDeclarations, ProviderConfig
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.request_planning import SourceRequestPlanner
from rivretrieve._internal.source_series import ParsedSeries
from rivretrieve._internal.transport import Transport


@runtime_checkable
class SharedParseProvider(Protocol):
    """Decode a multi-product payload once into per-pair ``ParsedSeries`` results."""

    @staticmethod
    def parse_group(
        payload: Payload,
        pair_payloads: Mapping[tuple[str, ProductId], Payload],
        config: ProviderConfig,
    ) -> Mapping[tuple[str, ProductId], ParsedSeries]: ...


@runtime_checkable
class PlannedAcquisitionProvider(Protocol):
    """Declare whole-selection request planning with single-pair parse fallback."""

    config: ProviderConfig
    window_declarations: ProductWindowDeclarations

    @property
    def request_planner(self) -> SourceRequestPlanner: ...

    @staticmethod
    def parse(
        payload: Payload,
        config: ProviderConfig,
    ) -> ParsedSeries: ...


@runtime_checkable
class TransportWindowDeclarationProvider(Protocol):
    """Select source window semantics from an engine-supplied transport capability."""

    @staticmethod
    def window_declarations_for_transport(transport: Transport) -> ProductWindowDeclarations: ...
