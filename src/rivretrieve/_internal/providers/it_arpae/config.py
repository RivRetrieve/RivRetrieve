"""Official Italy (Emilia-Romagna) ARPAE-SIMC (``it_arpae``) runtime product config and window declarations."""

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
from rivretrieve._internal.providers.it_arpae.series import (
    PRODUCT_SPECS,
    SPECS_BY_EVE_COLLECTION,
    ItArpaeProductSpec,
)

_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "m": Unit.M,
    "K": Unit.K,
}


@dataclass(frozen=True, slots=True)
class ItArpaeEveCoordinates:
    """Product-level route coordinates on ``https://apps.arpae.it/REST/<collection>``."""

    collection: str
    bcode: str
    is_daily: bool

    def __post_init__(self) -> None:
        if self.collection not in SPECS_BY_EVE_COLLECTION:
            raise ValueError(f"Unsupported it_arpae Eve REST collection: {self.collection!r}")


@dataclass(frozen=True, slots=True)
class ItArpaePortataIstantaneaCoordinates:
    """Product-level route coordinates for ``portata_istantanea.json`` rolling Po instantaneous discharge."""

    bcode: Literal["B13226"] = "B13226"


@dataclass(frozen=True, slots=True)
class ItArpaeRtDataCoordinates:
    """Product-level route coordinates for ``https://simc.arpae.it/meteozen/rt_data/timeseries/...``."""

    variable_path: Literal["0,0,86400/1,-,-,-/B13226", "254,0,0/1,-,-,-/B13082"]
    bcode: Literal["B13226", "B13082"]


type ItArpaeSourceCoordinates = ItArpaeEveCoordinates | ItArpaePortataIstantaneaCoordinates | ItArpaeRtDataCoordinates


def _product_coordinates(spec: ItArpaeProductSpec) -> ItArpaeSourceCoordinates:
    if spec.stream == "eve_rest":
        assert spec.eve_collection is not None
        return ItArpaeEveCoordinates(
            collection=spec.eve_collection,
            bcode=spec.bcode,
            is_daily=spec.frequency == "P1D",
        )
    if spec.stream == "portata_istantanea":
        return ItArpaePortataIstantaneaCoordinates(bcode="B13226")
    assert spec.rt_variable_path is not None
    if spec.rt_variable_path == "0,0,86400/1,-,-,-/B13226":
        return ItArpaeRtDataCoordinates(variable_path="0,0,86400/1,-,-,-/B13226", bcode="B13226")
    return ItArpaeRtDataCoordinates(variable_path="254,0,0/1,-,-,-/B13082", bcode="B13082")


def _product_semantics(spec: ItArpaeProductSpec) -> Daily | UnknownTemporalSupport:
    if spec.product_id in ("discharge_daily_mean", "discharge_daily_mean_realtime"):
        return Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))
    return UnknownTemporalSupport()


# Eve REST daily products fit entire decades inside one max_results=50000 page (~3,650 rows/decade).
_EVE_DAILY_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("date"),
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    fetch_padding=timedelta(0),
)

# Eve REST sub-daily telemetry stage: 1 calendar year at 15-min = 35,040 rows (< 50,000 page limit).
_EVE_SUBDAILY_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("year"),
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    fetch_padding=timedelta(0),
)

# Rolling real-time feeds (10-day portata_istantanea.json, 15-day rt_data) are unwindowed snapshots.
_ROLLING_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("none"),
    rendering=WindowRenderingVocabulary.NONE,
    stop_convention=StopConvention.INCLUSIVE,
)


def config() -> ProviderConfig:
    """Return immutable ``it_arpae`` provider configuration."""
    return ProviderConfig(
        zone=ZoneValue("+00:00"),
        products={
            ProductId(spec.product_id): ProductConfig(
                coordinates=SourceCoordinates(_product_coordinates(spec)),
                unit=_UNITS[spec.normalized_unit],
                semantics=_product_semantics(spec),
            )
            for spec in PRODUCT_SPECS
        },
        cache=None,
    )


def window_declarations() -> ProductWindowDeclarations:
    """Return ``it_arpae`` window declarations across Eve REST and rolling real-time streams."""
    declarations: dict[ProductId, WindowDeclaration] = {}
    for spec in PRODUCT_SPECS:
        pid = ProductId(spec.product_id)
        if spec.stream == "eve_rest":
            declarations[pid] = _EVE_DAILY_WINDOW if spec.frequency == "P1D" else _EVE_SUBDAILY_WINDOW
        else:
            declarations[pid] = _ROLLING_WINDOW
    return ProductWindowDeclarations(products=declarations)


__all__ = [
    "ItArpaeEveCoordinates",
    "ItArpaePortataIstantaneaCoordinates",
    "ItArpaeRtDataCoordinates",
    "ItArpaeSourceCoordinates",
    "config",
    "window_declarations",
]
