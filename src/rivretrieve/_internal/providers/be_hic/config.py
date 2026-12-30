"""Belgium (Flanders) Waterinfo HIC (``be_hic``) KiWIS route coordinates and window declarations."""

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
class BeHicTimeseriesListCoordinates:
    """Uncatalogued KiWIS ``getTimeseriesList`` lookup coordinates for one HIC product."""

    product_id: str
    native_id: str

    def __post_init__(self) -> None:
        spec = PRODUCT_BY_ID.get(self.product_id)
        if spec is None or spec.native_id != self.native_id:
            raise FatalContractError(
                f"Invalid {PROVIDER_ID} getTimeseriesList coordinates: "
                f"product_id={self.product_id!r}, native_id={self.native_id!r}"
            )


@dataclass(frozen=True, slots=True)
class BeHicTimeseriesValuesCoordinates:
    """KiWIS ``getTimeseriesValues`` coordinates for one admitted HIC product and optional ``ts_id``."""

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
    """Return engine temporal semantics matching HIC fixed CET (+01:00) series.

    Verified interval anchoring (``DagGem`` interval_start vs ``60Gem`` interval_end)
    is carried on ``PhysicalFacts`` in ``series.py``.
    """
    if spec.frequency == "P1D":
        return Daily(DayDefinition("00:00"), DailyLabelTime("00:00:00"))
    if spec.frequency == "PT1H":
        return Hourly(IntervalDefinition("unknown"))
    return UnknownTemporalSupport()


def _window_declaration(spec: ProductSpec) -> WindowDeclaration:
    """Return bounded chunking rules respecting HIC KiWIS 250,000-value and response-time limits.

    - High-resolution ``Pv`` (5-min ~26k rows/90d) and ``Pv.10`` (10-min ~13k rows/90d)
      chunk at 90 days so every request stays safely below both the 250,000-value cap
      and HIC's nginx upstream timeout observed on 365-day ``Pv.10`` spans.
    - Hourly ``60Gem`` (~8,760 rows/yr) chunks at 1825 days (~43.8k rows/chunk).
    - Daily ``DagGem`` (~365 rows/yr) and tidal extremes ``Pv.HWLW``/``Pv.HW``/``Pv.LW``
      (~1,410 rows/yr) fit comfortably within a single unbounded ``iso-instant`` span.
    """
    if (spec.frequency is None and not spec.is_cmdtide) or spec.frequency == "PT10M":
        return WindowDeclaration(
            granularity=WindowGranularity("capped-span"),
            rendering=WindowRenderingVocabulary.ISO_INSTANT,
            stop_convention=StopConvention.INCLUSIVE,
            size=90,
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
            coordinates=SourceCoordinates(BeHicTimeseriesValuesCoordinates(spec.product_id)),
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
    """Return Belgium (Flanders) Waterinfo HIC (``be_hic``) configured observation products."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return per-product KiWIS request windowing contracts for all 11 HIC products."""
    return _WINDOW_DECLARATIONS


__all__ = [
    "BeHicTimeseriesListCoordinates",
    "BeHicTimeseriesValuesCoordinates",
    "config",
    "window_declarations",
]
