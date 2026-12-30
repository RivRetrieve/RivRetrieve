"""Belgium (Flanders) Waterinfo VMM (`be_vmm`) KiWIS route coordinates and window declarations."""

from __future__ import annotations

from dataclasses import dataclass

from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    Hourly,
    IntervalDefinition,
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
from .series import PRODUCT_BY_ID, PRODUCT_SPECS, ProductSpec, validate_ts_id


@dataclass(frozen=True, slots=True)
class BeVmmTimeseriesListCoordinates:
    """Uncatalogued KiWIS ``getTimeseriesList`` lookup coordinates for one VMM product."""

    product_id: str
    native_id: str

    def __post_init__(self) -> None:
        spec = PRODUCT_BY_ID.get(self.product_id)
        if spec is None or spec.native_id != self.native_id:
            raise FatalContractError(
                f"Invalid {PROVIDER_ID} getTimeseriesList coordinates: product_id={self.product_id!r}, native_id={self.native_id!r}"
            )


@dataclass(frozen=True, slots=True)
class BeVmmTimeseriesValuesCoordinates:
    """KiWIS ``getTimeseriesValues`` coordinates for one admitted VMM product and optional ``ts_id``."""

    product_id: str
    ts_id: str | None = None

    def __post_init__(self) -> None:
        if self.product_id not in PRODUCT_BY_ID:
            raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id: {self.product_id!r}")
        if self.ts_id is not None:
            validate_ts_id(self.ts_id)


_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "m": Unit.M,
    "degC": Unit.DEG_C,
}


def _semantics(spec: ProductSpec) -> Daily | Hourly | UnknownTemporalSupport:
    """Return engine temporal semantics matching VMM fixed CET (+01:00) series."""
    if spec.is_historical_daily_utc_midnight:
        return Daily(DayDefinition("unknown"), DailyLabelTime("01:00:00"))
    if spec.frequency == "P1D":
        return Daily(DayDefinition("00:00"), DailyLabelTime("00:00:00"))
    if spec.frequency == "PT1H":
        return Hourly(IntervalDefinition("unknown"))
    return UnknownTemporalSupport()


def _window_declaration(spec: ProductSpec) -> WindowDeclaration:
    """Return bounded chunking rules for VMM KiWIS ``getTimeseriesValues`` UTC range filters.

    - ``Pv.15`` (``PT15M``, ~35k rows/yr) chunks at 365 days (verified 35,136 rows in 1.59 s).
    - ``P.60`` / ``O.Hist.60`` (``PT1H``, ~8.76k rows/yr) chunks at 1825 days / 5 years
      (verified 37,864 rows in 1.70 s).
    - Daily (``P1D``), monthly (``P1M``), and yearly (``P1Y``) series use unbounded
      single ``iso-instant`` inclusive spans (verified 8,008 daily rows in <1 s).
    """
    if spec.frequency == "PT15M":
        return WindowDeclaration(
            granularity=WindowGranularity("capped-span"),
            rendering=WindowRenderingVocabulary.ISO_INSTANT,
            stop_convention=StopConvention.INCLUSIVE,
            size=365,
        )
    if spec.frequency == "PT1H":
        return WindowDeclaration(
            granularity=WindowGranularity("capped-span"),
            rendering=WindowRenderingVocabulary.ISO_INSTANT,
            stop_convention=StopConvention.INCLUSIVE,
            size=1825,
        )
    return WindowDeclaration(
        granularity=WindowGranularity("iso-instant"),
        rendering=WindowRenderingVocabulary.ISO_INSTANT,
        stop_convention=StopConvention.INCLUSIVE,
    )


_CONFIG = ProviderConfig(
    zone=ZoneValue("+01:00"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(BeVmmTimeseriesValuesCoordinates(spec.product_id)),
            unit=_UNITS[spec.normalized_unit],
            semantics=_semantics(spec),
        )
        for spec in PRODUCT_SPECS
    },
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(
    {ProductId(spec.product_id): _window_declaration(spec) for spec in PRODUCT_SPECS}
)


def config() -> ProviderConfig:
    """Return Belgium (Flanders) Waterinfo VMM (`be_vmm`) configured observation products."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return per-product KiWIS request windowing contracts for all 73 products."""
    return _WINDOW_DECLARATIONS


__all__ = [
    "BeVmmTimeseriesListCoordinates",
    "BeVmmTimeseriesValuesCoordinates",
    "config",
    "window_declarations",
]
