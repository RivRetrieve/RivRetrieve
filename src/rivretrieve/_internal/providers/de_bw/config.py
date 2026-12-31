"""Provider configuration and unwindowed route coordinates for LUBW UDO 4.0 (``de_bw``)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from rivretrieve._internal.engine import (
    ProductConfig,
    ProductWindowDeclarations,
    ProviderConfig,
    SourceCoordinates,
    StopConvention,
    Unit,
    UnknownTemporalSupport,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId

from .plugin import PROVIDER_ID
from .series import SERIES_SPECS

_VALID_ROUTES: frozenset[tuple[str, int]] = frozenset((spec.endpoint_slug, spec.parameter_id) for spec in SERIES_SPECS)

_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "cm": Unit.CM,
}


@dataclass(frozen=True, slots=True)
class DeBwSeriesRoute:
    """Stateless LUBW UDO 4.0 ``EXPORTVIEWS`` endpoint slug and numeric parameter ID."""

    endpoint_slug: Literal["landespegel-bw-tagesmittelwert", "landespegel-bw-tagesaktuelle-werte"]
    parameter_id: Literal[1, 2]

    def __post_init__(self) -> None:
        if type(self.parameter_id) is not int or (self.endpoint_slug, self.parameter_id) not in _VALID_ROUTES:
            raise FatalContractError(
                f"Unsupported {PROVIDER_ID} UDO 4.0 route: {self.endpoint_slug!r} parameter_id={self.parameter_id!r}"
            )

    @property
    def native_id(self) -> str:
        return f"{self.endpoint_slug}:parameter-id={self.parameter_id}"


_UNWINDOWED = WindowDeclaration(
    WindowGranularity("none"),
    WindowRenderingVocabulary.NONE,
    StopConvention.INCLUSIVE,
)

_CONFIG = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(DeBwSeriesRoute(spec.endpoint_slug, spec.parameter_id)),
            unit=_UNITS[spec.normalized_unit],
            semantics=UnknownTemporalSupport(),
        )
        for spec in SERIES_SPECS
    },
    cache=None,
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(dict.fromkeys(_CONFIG.products, _UNWINDOWED))


def config() -> ProviderConfig:
    """Return the immutable ``de_bw`` runtime ``ProviderConfig``."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Declare unwindowed acquisition for all four LUBW UDO 4.0 ``de_bw`` products."""
    return _WINDOW_DECLARATIONS


__all__ = [
    "DeBwSeriesRoute",
    "config",
    "window_declarations",
]
