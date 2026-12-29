"""Source coordinates and request windows of the Environment Agency Hydrology API (``uk_ea``).

Readings are requested on the published ``dateTime`` with ``mineq-dateTime`` and
``max-dateTime``, rendered in UTC with ``Z``. Retained responses show that these
filters select ``[start, stop)`` exactly on the published stamps, which are GMT
(``+00:00``). Requests are split into fixed spans that stay well under the
explicit ``_limit``; a response that reaches its limit is split again, never
reported as complete.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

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
from .series import PRODUCT_FACTS

__all__ = [
    "MEASURE_NAMESPACE",
    "READINGS_LIMIT",
    "TIMESTAMP_PRECISION",
    "UkEaMeasureCoordinates",
    "UkEaReadingsCoordinates",
    "config",
    "window_declarations",
]

#: Namespace of the published measure ``@id`` that identifies each series.
MEASURE_NAMESPACE = f"{PROVIDER_ID}/measures"

#: Explicit ``_limit`` on every readings request: the documented default, below the 2,000,000-row hard limit.
READINGS_LIMIT = 100_000

#: Grid on which a window that reached its limit is split. Published stamps have whole seconds.
TIMESTAMP_PRECISION = timedelta(seconds=1)

# A year of 15-minute readings is 35,040 rows; ten years of daily readings is under 7,500
# even where a daily minimum or maximum repeats a date.
_SPAN_DAYS = {"PT15M": 365, "P1D": 3653}

_UNITS = {"m3/s": Unit.M3_S, "m": Unit.M, "degC": Unit.DEG_C}


@dataclass(frozen=True, slots=True)
class UkEaReadingsCoordinates:
    """Readings of one product; ``measure`` is the published measure ``@id`` once planned."""

    product_id: str
    measure: str | None = None

    def __post_init__(self) -> None:
        if self.product_id not in PRODUCT_FACTS:
            raise FatalContractError(f"{PROVIDER_ID} has no product {self.product_id!r}")
        if self.measure is not None and not self.measure:
            raise FatalContractError(f"{PROVIDER_ID} readings coordinates require a non-empty measure")


@dataclass(frozen=True, slots=True)
class UkEaMeasureCoordinates:
    """The measure resource that establishes whether a published measure exists."""

    measure: str


_CONFIG = ProviderConfig(
    zone=ZoneValue("+00:00"),
    products={
        ProductId(product): ProductConfig(
            coordinates=SourceCoordinates(UkEaReadingsCoordinates(product)),
            unit=_UNITS[facts.normalized_unit],
            semantics=UnknownTemporalSupport(),
        )
        for product, facts in PRODUCT_FACTS.items()
    },
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(
    {
        ProductId(product): WindowDeclaration(
            WindowGranularity("capped-span"),
            WindowRenderingVocabulary.ISO_INSTANT,
            StopConvention.EXCLUSIVE,
            size=_SPAN_DAYS[facts.frequency],
        )
        for product, facts in PRODUCT_FACTS.items()
    }
)


def config() -> ProviderConfig:
    """Return the ``uk_ea`` provider configuration for its 11 products."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return the ``dateTime`` request windows of the 11 ``uk_ea`` products."""
    return _WINDOW_DECLARATIONS
