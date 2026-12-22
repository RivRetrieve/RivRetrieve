"""Official Spain (Catalonia) ACA (``es_aca``) runtime product config and window declarations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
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
from rivretrieve._internal.providers.es_aca.series import PRODUCT_SPECS, EsAcaProductSpec

_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "m": Unit.M,
}

DAILY_VIEW_ID: Literal["hprm-xuw7"] = "hprm-xuw7"
FIVE_MIN_EARLY_VIEW_ID: Literal["mmzz-keb8"] = "mmzz-keb8"
FIVE_MIN_LATE_VIEW_ID: Literal["9evs-b5nk"] = "9evs-b5nk"
FIVE_MIN_MIN_DATE = date(1996, 1, 1)
FIVE_MIN_EARLY_END_DATE = date(2009, 12, 31)
FIVE_MIN_SPLIT_DATE = date(2010, 1, 1)
FIVE_MIN_MAX_DATE = date(2019, 12, 31)

DAILY_WINDOW_SIZE_DAYS = 3650
FIVE_MIN_WINDOW_SIZE_DAYS = 60


@dataclass(frozen=True, slots=True)
class EsAcaDailyCoordinates:
    """Product-level route coordinates on Socrata daily view ``hprm-xuw7``."""

    tipus_variable: Literal["Cabal riu", "Nivell riu"]
    view_id: Literal["hprm-xuw7"] = DAILY_VIEW_ID


@dataclass(frozen=True, slots=True)
class EsAcaFiveMinCoordinates:
    """Product-level route coordinates across unified 5-minute Socrata views ``mmzz-keb8`` + ``9evs-b5nk``."""

    tipus_variable: Literal["Cabal riu", "Nivell riu"]
    early_view_id: Literal["mmzz-keb8"] = FIVE_MIN_EARLY_VIEW_ID
    late_view_id: Literal["9evs-b5nk"] = FIVE_MIN_LATE_VIEW_ID
    split_date: date = FIVE_MIN_SPLIT_DATE


@dataclass(frozen=True, slots=True)
class EsAcaRequestCoordinates:
    """Concrete single-view request coordinates emitted by ``EsAcaRequestPlanner``."""

    view_id: Literal["hprm-xuw7", "mmzz-keb8", "9evs-b5nk"]
    cadence: Literal["daily", "5min"]
    tipus_variables: tuple[Literal["Cabal riu", "Nivell riu"], ...]


type EsAcaSourceCoordinates = EsAcaDailyCoordinates | EsAcaFiveMinCoordinates | EsAcaRequestCoordinates


def _product_coordinates(spec: EsAcaProductSpec) -> EsAcaDailyCoordinates | EsAcaFiveMinCoordinates:
    if spec.cadence == "daily":
        return EsAcaDailyCoordinates(tipus_variable=spec.tipus_variable)
    return EsAcaFiveMinCoordinates(tipus_variable=spec.tipus_variable)


def _product_semantics(spec: EsAcaProductSpec) -> Daily | UnknownTemporalSupport:
    if spec.cadence == "daily":
        return Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))
    return UnknownTemporalSupport()


# Daily hprm-xuw7 queries filter directly on calendar dates; 3650d (~10 yr) fits 10 stations x Q+H near 50k rows.
_DAILY_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("capped-span"),
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    size=DAILY_WINDOW_SIZE_DAYS,
    fetch_padding=timedelta(0),
)

# 5-minute queries filter directly on calendar dates; 60d single-station Q+H is <= ~34,560 rows (< 50k page cap)
# and zero fetch_padding avoids +/-2d bleed across 1996-01-01, 2009-12-31 | 2010-01-01, and 2019-12-31.
_FIVE_MIN_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("capped-span"),
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    size=FIVE_MIN_WINDOW_SIZE_DAYS,
    fetch_padding=timedelta(0),
)


def config() -> ProviderConfig:
    """Return immutable ``es_aca`` provider configuration."""
    return ProviderConfig(
        zone=ZoneValue("unknown"),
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
    """Return ``es_aca`` capped-span inclusive calendar-date window declarations with zero padding."""
    return ProductWindowDeclarations(
        products={
            ProductId(spec.product_id): _DAILY_WINDOW if spec.cadence == "daily" else _FIVE_MIN_WINDOW
            for spec in PRODUCT_SPECS
        }
    )


__all__ = [
    "DAILY_VIEW_ID",
    "DAILY_WINDOW_SIZE_DAYS",
    "FIVE_MIN_EARLY_END_DATE",
    "FIVE_MIN_EARLY_VIEW_ID",
    "FIVE_MIN_LATE_VIEW_ID",
    "FIVE_MIN_MAX_DATE",
    "FIVE_MIN_MIN_DATE",
    "FIVE_MIN_SPLIT_DATE",
    "FIVE_MIN_WINDOW_SIZE_DAYS",
    "EsAcaDailyCoordinates",
    "EsAcaFiveMinCoordinates",
    "EsAcaRequestCoordinates",
    "EsAcaSourceCoordinates",
    "config",
    "window_declarations",
]
