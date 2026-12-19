"""Israel Water Authority (``il_iwa``) runtime product configuration and window declarations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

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
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.il_iwa.series import PRODUCT_SPECS, SPECS_BY_PRODUCT_ID

type IlIwaPackageName = Literal["level_discharge", "hidrograph", "maxdischarge_yearlyvolume"]

_VALID_PACKAGES: frozenset[str] = frozenset({"level_discharge", "hidrograph", "maxdischarge_yearlyvolume"})
_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "m": Unit.M,
}


@dataclass(frozen=True, slots=True)
class IlIwaPackageLookupCoordinates:
    """Prerequisite CKAN ``package_show`` lookup resolving active period DataStore resources."""

    package_name: IlIwaPackageName

    def __post_init__(self) -> None:
        if self.package_name not in _VALID_PACKAGES:
            raise FatalContractError(f"Unsupported il_iwa CKAN package: {self.package_name!r}")


@dataclass(frozen=True, slots=True)
class IlIwaProductCoordinates:
    """Static product-level CKAN package and column coordinates."""

    package_name: IlIwaPackageName
    product_id: str

    def __post_init__(self) -> None:
        spec = SPECS_BY_PRODUCT_ID.get(self.product_id)
        if spec is None or spec.package_name != self.package_name:
            raise FatalContractError(
                f"Invalid il_iwa product coordinates: package={self.package_name!r}, product_id={self.product_id!r}"
            )


@dataclass(frozen=True, slots=True)
class IlIwaResourceRouteCoordinates:
    """Resolved CKAN DataStore resource route with verified closed or open-ended period bounds."""

    package_name: IlIwaPackageName
    resource_id: str
    period_start: datetime | None
    period_end: datetime | None
    is_closed: bool

    def __post_init__(self) -> None:
        if self.package_name not in _VALID_PACKAGES:
            raise FatalContractError(f"Unsupported il_iwa CKAN package: {self.package_name!r}")
        if not self.resource_id or not self.resource_id.strip():
            raise FatalContractError("il_iwa resource route requires a nonempty resource_id")
        if self.is_closed and self.period_end is None:
            raise FatalContractError("Closed il_iwa period resource requires a finite period_end")
        if self.period_start is not None and self.period_end is not None and self.period_start > self.period_end:
            raise FatalContractError(
                f"Invalid il_iwa resource bounds: {self.period_start.isoformat()} > {self.period_end.isoformat()}"
            )


def _product_semantics(product_id: str, temporal_support: str | None) -> Instant | Daily | UnknownTemporalSupport:
    if temporal_support == "instantaneous":
        return Instant()
    if product_id == "level_discharge_daily_discharge":
        return Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))
    return UnknownTemporalSupport()


_CONFIG = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(
                IlIwaProductCoordinates(package_name=spec.package_name, product_id=spec.product_id)
            ),
            unit=_UNITS[spec.normalized_unit],
            semantics=_product_semantics(spec.product_id, spec.temporal_support),
        )
        for spec in PRODUCT_SPECS
    },
    cache=None,
)

# Native wall-clock/calendar dates with time_zone=SOURCE_SILENT; zero fetch padding avoids
# spilling Oct 1 / Sep 30 requests into adjacent hydrological years and CKAN period resources.
_SOURCE_FIXED_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("none"),
    rendering=WindowRenderingVocabulary.NONE,
    stop_convention=StopConvention.INCLUSIVE,
    fetch_padding=timedelta(0),
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(dict.fromkeys(_CONFIG.products, _SOURCE_FIXED_WINDOW))


def config() -> ProviderConfig:
    """Return immutable ``il_iwa`` runtime provider configuration."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return zero-padded source-fixed window declarations for all five ``il_iwa`` products."""
    return _WINDOW_DECLARATIONS


__all__ = [
    "IlIwaPackageLookupCoordinates",
    "IlIwaPackageName",
    "IlIwaProductCoordinates",
    "IlIwaResourceRouteCoordinates",
    "config",
    "window_declarations",
]
