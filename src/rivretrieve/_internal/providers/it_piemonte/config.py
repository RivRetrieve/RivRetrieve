"""Official Italy (Piedmont) ARPA Piemonte MeteoIdro (``it_piemonte``) runtime product config and windows."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    Instant,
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
from rivretrieve._internal.providers.it_piemonte.series import (
    PRODUCT_SPECS,
    ItPiemonteProductSpec,
)

_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "m": Unit.M,
}


@dataclass(frozen=True, slots=True)
class ItPiemonteDailyCoordinates:
    """Route coordinates for ``dati_giornalieri_idro`` (co-acquired across all daily columns per station-window)."""

    column: str
    product_id: str


@dataclass(frozen=True, slots=True)
class ItPiemonteMonthlyCoordinates:
    """Route coordinates for per-station ``dati_mensili_idro`` (co-acquired across monthly and annual variants)."""

    id_parametro: str
    id_aggregazione: int
    is_annual: bool
    product_id: str


@dataclass(frozen=True, slots=True)
class ItPiemonteRealtimeCoordinates:
    """Route coordinates for rolling ~7-day ``rischi_naturali/data/tr/idro/{id9}.geojson``."""

    parameter: str = "idro"


@dataclass(frozen=True, slots=True)
class ItPiemonteFloraCoordinates:
    """Route coordinates for FLORA/RESBA ``Portate_al_colmo/MapServer/2`` annual flood peaks."""

    field: str = "q_colmo"


type ItPiemonteSourceCoordinates = (
    ItPiemonteDailyCoordinates
    | ItPiemonteMonthlyCoordinates
    | ItPiemonteRealtimeCoordinates
    | ItPiemonteFloraCoordinates
)


def _product_coordinates(spec: ItPiemonteProductSpec) -> ItPiemonteSourceCoordinates:
    if spec.stream == "daily":
        assert spec.daily_column is not None
        return ItPiemonteDailyCoordinates(column=spec.daily_column, product_id=spec.product_id)
    if spec.stream in ("monthly", "annual"):
        assert spec.monthly_param is not None and spec.monthly_agg is not None
        return ItPiemonteMonthlyCoordinates(
            id_parametro=spec.monthly_param,
            id_aggregazione=spec.monthly_agg,
            is_annual=spec.stream == "annual",
            product_id=spec.product_id,
        )
    if spec.stream == "realtime":
        return ItPiemonteRealtimeCoordinates()
    return ItPiemonteFloraCoordinates()


def _product_semantics(spec: ItPiemonteProductSpec) -> Daily | Instant | UnknownTemporalSupport:
    if spec.stream == "daily":
        return Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))
    if spec.stream == "realtime":
        return Instant()
    return UnknownTemporalSupport()


# dati_giornalieri_idro has a fixed server-side page_size of 366 (page_size/limit params ignored).
# 366-day inclusive spans fit every leap or common year in a single page.
_DAILY_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("capped-span"),
    size=366,
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    fetch_padding=timedelta(0),
)

# Per-station dati_mensili_idro (<= 217 rows <= 366), FLORA peaks (<= 100 rows), and rolling
# ~7-day realtime GeoJSON (~168 hourly rows) are each fetched as unwindowed per-station responses.
_UNWINDOWED = WindowDeclaration(
    granularity=WindowGranularity("none"),
    rendering=WindowRenderingVocabulary.NONE,
    stop_convention=StopConvention.INCLUSIVE,
)

_CONFIG = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(_product_coordinates(spec)),
            unit=_UNITS[spec.source_unit],
            semantics=_product_semantics(spec),
        )
        for spec in PRODUCT_SPECS
    },
    cache=None,
)

_WINDOWS = ProductWindowDeclarations(
    products={
        ProductId(spec.product_id): (_DAILY_WINDOW if spec.stream == "daily" else _UNWINDOWED) for spec in PRODUCT_SPECS
    }
)


def config() -> ProviderConfig:
    """Return immutable ``it_piemonte`` provider configuration."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return ``it_piemonte`` window declarations across daily, monthly/annual, realtime, and FLORA routes."""
    return _WINDOWS


__all__ = [
    "ItPiemonteDailyCoordinates",
    "ItPiemonteFloraCoordinates",
    "ItPiemonteMonthlyCoordinates",
    "ItPiemonteRealtimeCoordinates",
    "ItPiemonteSourceCoordinates",
    "config",
    "window_declarations",
]
