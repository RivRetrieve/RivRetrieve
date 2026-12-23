"""Runtime product configuration and window declarations for Germany BfG/LAWA NIWIS (``de_niwis``).

NIWIS publishes independent daily mean observation routes at
``https://niwis-online.de/api/daten/{abfluss|wasserstand}`` filtered by
inclusive ISO calendar dates (``von`` and ``bis``) with zero timezone drift.
The API caps every response at the 15,000 most recent rows (sorted descending
by date), silently truncating older dates if exceeded.

``window_declarations()`` declares inclusive 14,000-day ``capped-span`` ISO
date windows with ``fetch_padding=timedelta(0)``: every 1991–present history
query fits in one request while century-long queries split cleanly into
disjoint chunks strictly below the 15,000-row ceiling.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    ProductConfig,
    ProductWindowDeclarations,
    ProviderConfig,
    SourceCoordinates,
    StopConvention,
    Unit,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_niwis.series import PRODUCT_SPECS

ROW_CAP = 15_000
MAX_WINDOW_DAYS = 14_000

_TARGET_UNITS: dict[str, Unit] = {
    "discharge": Unit.M3_S,
    "stage": Unit.M,
}

_DAILY_SEMANTICS = Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))

_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("capped-span"),
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    size=MAX_WINDOW_DAYS,
    fetch_padding=timedelta(0),
)


@dataclass(frozen=True, slots=True)
class DeNiwisRoute:
    """Product-level route slug under ``https://niwis-online.de/api/daten``."""

    route: Literal["abfluss", "wasserstand"]

    def __post_init__(self) -> None:
        if self.route not in PRODUCT_SPECS:
            raise FatalContractError(f"Unsupported de_niwis route: {self.route!r}")


_CONFIG = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(DeNiwisRoute(spec.product_id)),
            unit=_TARGET_UNITS[spec.quantity],
            semantics=_DAILY_SEMANTICS,
        )
        for spec in PRODUCT_SPECS.values()
    },
    cache=None,
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(products=dict.fromkeys(_CONFIG.products, _WINDOW))


def config() -> ProviderConfig:
    """Return immutable ``de_niwis`` provider configuration."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return ``de_niwis`` inclusive 14,000-day ``capped-span`` window declarations."""
    return _WINDOW_DECLARATIONS


__all__ = [
    "MAX_WINDOW_DAYS",
    "ROW_CAP",
    "DeNiwisRoute",
    "config",
    "window_declarations",
]
