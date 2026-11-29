"""Official Bulgaria NIMH (``bg_nimh``) runtime product config and window declarations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from rivretrieve._internal.engine import (
    Instant,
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
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.bg_nimh.series import PRODUCT_SPECS, SPECS_BY_CSV_COLUMN

_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "cm": Unit.CM,
}


@dataclass(frozen=True, slots=True)
class BgNimhSourceCoordinates:
    """Product-level CSV column coordinates inside ``WEB_stations_HYDRO{YYYYMMDD}.csv``."""

    csv_column: Literal["Q", "H"]

    def __post_init__(self) -> None:
        if self.csv_column not in SPECS_BY_CSV_COLUMN:
            raise ValueError(f"Unsupported bg_nimh csv_column: {self.csv_column!r}")


@dataclass(frozen=True, slots=True)
class BgNimhDailyCsvRoute:
    """Single-day static CSV route co-publishing all 68 stations and both stage (H) and discharge (Q)."""

    calendar_date: str


# Each daily CSV covers a single calendar day's 08:00 Europe/Sofia snapshot (05:00Z/06:00Z),
# which never crosses a UTC calendar boundary; zero fetch padding avoids extra daily GETs.
_DAY_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("capped-span"),
    size=1,
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    fetch_padding=timedelta(0),
)

_CONFIG = ProviderConfig(
    zone=ZoneValue("Europe/Sofia"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(BgNimhSourceCoordinates(spec.csv_column)),
            unit=_UNITS[spec.normalized_unit],
            semantics=Instant(),
        )
        for spec in PRODUCT_SPECS
    },
    cache=None,
)

_WINDOWS = ProductWindowDeclarations(products={ProductId(spec.product_id): _DAY_WINDOW for spec in PRODUCT_SPECS})


def config() -> ProviderConfig:
    """Return immutable ``bg_nimh`` provider configuration."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return ``bg_nimh`` per-day window declarations."""
    return _WINDOWS


__all__ = [
    "BgNimhDailyCsvRoute",
    "BgNimhSourceCoordinates",
    "config",
    "window_declarations",
]
