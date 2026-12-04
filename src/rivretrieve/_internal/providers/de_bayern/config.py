"""Official Bavaria LfU GKD Bayern (``de_bayern``) runtime product config and window declarations."""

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
    UnknownTemporalSupport,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_bayern.series import (
    PRODUCT_SPECS,
    SPECS_BY_ROUTE_COLUMN,
    DeBayernProductSpec,
)

_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "cm": Unit.CM,
    "degC": Unit.DEG_C,
}


@dataclass(frozen=True, slots=True)
class DeBayernProductCoordinates:
    """Product-level route coordinates inside GKD Bayern ``tblsort`` HTML tables."""

    theme: Literal["abfluss", "wasserstand", "wassertemperatur"]
    stream: Literal["jahreswerte", "messwerte"]
    column_header: str

    def __post_init__(self) -> None:
        if (self.theme, self.stream, self.column_header) not in SPECS_BY_ROUTE_COLUMN:
            raise ValueError(
                f"Unsupported de_bayern product coordinates: {(self.theme, self.stream, self.column_header)!r}"
            )


@dataclass(frozen=True, slots=True)
class DeBayernRouteCoordinates:
    """Source-call route coordinates shared by co-published columns in one HTML table."""

    theme: Literal["abfluss", "wasserstand", "wassertemperatur"]
    stream: Literal["jahreswerte", "messwerte"]

    def __post_init__(self) -> None:
        if self.theme not in ("abfluss", "wasserstand", "wassertemperatur"):
            raise ValueError(f"Unsupported de_bayern theme: {self.theme!r}")
        if self.stream not in ("jahreswerte", "messwerte"):
            raise ValueError(f"Unsupported de_bayern stream: {self.stream!r}")


def _product_semantics(spec: DeBayernProductSpec) -> Daily | UnknownTemporalSupport:
    if spec.stream == "jahreswerte":
        return Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))
    return UnknownTemporalSupport()


_DAILY_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("date"),
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    fetch_padding=timedelta(0),
)

# GKD's sub-daily /messwerte/tabelle queries [D1 00:00 MEZ, D2 23:45 MEZ] and shifts
# summer display labels by +1 h into Europe/Berlin ([D1 01:00 MESZ, (D2+1) 00:45 MESZ]).
# One day of symmetric fetch padding ensures D1 00:00..00:45 MESZ (stored under D1-1 MEZ)
# is included in the source query before exact timestamp clipping.
_SUBDAILY_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("date"),
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    fetch_padding=timedelta(days=1),
)

_CONFIG = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(DeBayernProductCoordinates(spec.theme, spec.stream, spec.column_header)),
            unit=_UNITS[spec.normalized_unit],
            semantics=_product_semantics(spec),
        )
        for spec in PRODUCT_SPECS
    },
    cache=None,
)

_WINDOWS = ProductWindowDeclarations(
    products={
        ProductId(spec.product_id): _DAILY_WINDOW if spec.stream == "jahreswerte" else _SUBDAILY_WINDOW
        for spec in PRODUCT_SPECS
    }
)


def config() -> ProviderConfig:
    """Return immutable ``de_bayern`` provider configuration."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return ``de_bayern`` window declarations for daily and sub-daily streams."""
    return _WINDOWS
