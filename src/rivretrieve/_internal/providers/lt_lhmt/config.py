"""lt_lhmt config/window_declarations : () → ProviderConfig × ProductWindowDeclarations.

Contributed by: Thiago von Däniken
"""

from __future__ import annotations

from dataclasses import dataclass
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
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import SeriesMapping

from .plugin import PROVIDER_ID


@dataclass(frozen=True, slots=True)
class LtLhmtSourceCoordinates:
    native_field: Literal["waterDischarge", "waterLevel"]

    def __post_init__(self) -> None:
        if self.native_field not in ("waterDischarge", "waterLevel"):
            raise ValueError("native_field must name a Meteo.lt observation field")


@dataclass(frozen=True, slots=True)
class LtLhmtHistoricalRoute:
    """The one source route that co-publishes both configured products."""


_CONFIG = ProviderConfig(
    zone=ZoneValue("+00:00"),
    products={
        ProductId("discharge_daily_mean"): ProductConfig(
            coordinates=SourceCoordinates(LtLhmtSourceCoordinates("waterDischarge")),
            unit=Unit.M3_S,
            semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00")),
        ),
        ProductId("stage_daily_mean"): ProductConfig(
            coordinates=SourceCoordinates(LtLhmtSourceCoordinates("waterLevel")),
            unit=Unit.CM,
            semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00")),
        ),
    },
    cache=None,
)
_MONTH = WindowDeclaration(
    granularity=WindowGranularity("year-month"),
    rendering=WindowRenderingVocabulary.YEAR_MONTH,
    stop_convention=StopConvention.INCLUSIVE,
)
_WINDOWS = ProductWindowDeclarations(products=dict.fromkeys(_CONFIG.products, _MONTH))


def config() -> ProviderConfig:
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    return _WINDOWS


_HISTORICAL_EVIDENCE = (
    "https://api.meteo.lt/: Stoties istoriniai hidrologiniai duomenys; waterLevel/waterDischarge Vidurkis per parą and observationDateUtc",
    f"tests/test_data/{PROVIDER_ID}_terms_licence.html: full publisher API documentation captured 2026-08-21",
)

SERIES_MAPPINGS = {
    "discharge_daily_mean": SeriesMapping(
        f"{PROVIDER_ID}/waterDischarge",
        "discharge",
        "m3/s",
        "m3/s",
        "P1D",
        "mean",
        None,
        "+00:00",
        evidence=_HISTORICAL_EVIDENCE,
        temporal_support="interval",
        label_time="00:00",
    ),
    "stage_daily_mean": SeriesMapping(
        f"{PROVIDER_ID}/waterLevel",
        "stage",
        "cm",
        "cm",
        "P1D",
        "mean",
        None,
        "+00:00",
        evidence=_HISTORICAL_EVIDENCE,
        temporal_support="interval",
        label_time="00:00",
    ),
}
