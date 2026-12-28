"""Provider configuration and request coordinates for LfU RLP Wasserportal (``de_rlp``) REST v01."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast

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
from .series import PRODUCT_SPECS

_VALID_ROUTES: frozenset[tuple[str, str]] = frozenset(
    (spec.native_id.split("/", 1)[0], spec.native_id.split("/", 1)[1]) for spec in PRODUCT_SPECS
)

_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "cm": Unit.CM,
}


@dataclass(frozen=True, slots=True)
class DeRlpSeriesRoute:
    """Native LfU RLP REST v01 route coordinates (``{resolution}/{parameter}``)."""

    resolution: Literal["P15", "PTM"]
    parameter: Literal["Q", "W"]

    def __post_init__(self) -> None:
        if (self.resolution, self.parameter) not in _VALID_ROUTES:
            raise FatalContractError(
                f"Unsupported {PROVIDER_ID} REST v01 route: {self.resolution!r}/{self.parameter!r}"
            )

    @property
    def native_id(self) -> str:
        return f"{self.resolution}/{self.parameter}"


def _route_for_native_id(native_id: str) -> DeRlpSeriesRoute:
    resolution, parameter = native_id.split("/", 1)
    return DeRlpSeriesRoute(
        cast("Literal['P15', 'PTM']", resolution),
        cast("Literal['Q', 'W']", parameter),
    )


_UNWINDOWED = WindowDeclaration(
    WindowGranularity("none"),
    WindowRenderingVocabulary.NONE,
    StopConvention.INCLUSIVE,
)

_CONFIG = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(_route_for_native_id(spec.native_id)),
            unit=_UNITS[spec.normalized_unit],
            semantics=UnknownTemporalSupport(),
        )
        for spec in PRODUCT_SPECS
    },
    cache=None,
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(dict.fromkeys(_CONFIG.products, _UNWINDOWED))


def config() -> ProviderConfig:
    """Return the immutable ``de_rlp`` runtime ``ProviderConfig``."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Declare unwindowed rolling-buffer acquisition for all four ``de_rlp`` products."""
    return _WINDOW_DECLARATIONS
