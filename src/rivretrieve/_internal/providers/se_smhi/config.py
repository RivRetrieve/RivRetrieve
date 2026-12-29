"""Sweden SMHI Hydrological Observations (``se_smhi``) runtime config and window declarations."""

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
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId

from .plugin import HYDROOBS_SERVICE_ID, PROVIDER_ID
from .series import SERIES_SPECS, SERIES_SPECS_BY_PRODUCT

type SmhiPeriod = Literal["corrected-archive", "latest-day", "latest-hour"]

API_BASE_URL = "https://opendata-download-hydroobs.smhi.se/api/version/1.0"
SERVICE_ID = HYDROOBS_SERVICE_ID
ROLLING_HORIZON_DAYS = 3

ROLLING_PERIODS_BY_PRODUCT: dict[str, tuple[SmhiPeriod, ...]] = {
    "discharge_daily": ("latest-day",),
    "discharge_15min": ("latest-day", "latest-hour"),
    "discharge_monthly": (),
    "water_temperature": (),
}

_VALID_PERIODS: frozenset[str] = frozenset({"corrected-archive", "latest-day", "latest-hour"})

_NATIVE_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "degC": Unit.DEG_C,
}


def validate_station_id(station_id: str) -> str:
    """Validate that ``station_id`` is a canonical positive ASCII integer identifier."""
    if not station_id or not station_id.isascii() or not station_id.isdigit() or station_id.startswith("0"):
        raise FatalContractError(f"{PROVIDER_ID} station_id must be a positive ASCII integer string: {station_id!r}")
    return station_id


@dataclass(frozen=True, slots=True)
class SeSmhiRouteCoordinates:
    """Typed route coordinates identifying one SMHI HydroObs parameter and period CSV."""

    product_id: Literal["discharge_daily", "discharge_15min", "discharge_monthly", "water_temperature"]
    parameter_id: Literal["1", "2", "10", "4"]
    period: SmhiPeriod = "corrected-archive"

    def __post_init__(self) -> None:
        spec = SERIES_SPECS_BY_PRODUCT.get(self.product_id)
        if spec is None or spec.parameter_id != self.parameter_id:
            raise FatalContractError(
                f"Invalid {PROVIDER_ID} route coordinates: product_id={self.product_id!r}, parameter_id={self.parameter_id!r}"
            )
        if self.period not in _VALID_PERIODS:
            raise FatalContractError(f"Unsupported {PROVIDER_ID} period: {self.period!r}")
        if self.period != "corrected-archive" and self.period not in ROLLING_PERIODS_BY_PRODUCT[self.product_id]:
            raise FatalContractError(
                f"{PROVIDER_ID} period {self.period!r} is not supported for product {self.product_id!r}"
            )


def _product_semantics(product_id: str) -> Daily | UnknownTemporalSupport:
    if product_id == "discharge_daily":
        return Daily(DayDefinition("00:00"), DailyLabelTime("00:00"))
    if product_id == "water_temperature":
        return Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))
    return UnknownTemporalSupport()


_CONFIG = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(
                SeSmhiRouteCoordinates(
                    product_id=spec.product_id,
                    parameter_id=spec.parameter_id,
                    period="corrected-archive",
                )
            ),
            unit=_NATIVE_UNITS[spec.normalized_unit],
            semantics=_product_semantics(spec.product_id),
        )
        for spec in SERIES_SPECS
    },
)

# SMHI HydroObs ignores server-side date bounds; fetch_padding=0 prevents window expansion.
_SOURCE_FIXED_WINDOW = WindowDeclaration(
    WindowGranularity("none"),
    WindowRenderingVocabulary.NONE,
    StopConvention.INCLUSIVE,
    fetch_padding=timedelta(0),
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(dict.fromkeys(_CONFIG.products, _SOURCE_FIXED_WINDOW))


def config() -> ProviderConfig:
    """Return the static ``se_smhi`` provider runtime configuration."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return the source-fixed ``WindowGranularity('none')`` declarations for all four products."""
    return _WINDOW_DECLARATIONS


__all__ = [
    "API_BASE_URL",
    "ROLLING_HORIZON_DAYS",
    "ROLLING_PERIODS_BY_PRODUCT",
    "SERVICE_ID",
    "SeSmhiRouteCoordinates",
    "SmhiPeriod",
    "config",
    "validate_station_id",
    "window_declarations",
]
