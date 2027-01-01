"""Runtime product config, table coordinates, and window declarations for Italy (Lombardy) ``it_lombardia``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from rivretrieve._internal.engine import (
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

from .series import FIXED_CET_TIME_ZONE, SERIES_SPECS, SeriesSpec

_UNITS: dict[str, Unit] = {
    "cm": Unit.CM,
    "m3/s": Unit.M3_S,
}

# Disjoint historical decade Socrata views for stage_validated and discharge_validated.
STAGE_VIEW_PRE_2011: Literal["xubc-puka"] = "xubc-puka"
STAGE_VIEW_2011_2020: Literal["gsyu-uxt3"] = "gsyu-uxt3"
STAGE_VIEW_FROM_2021: Literal["3e8b-w7ay"] = "3e8b-w7ay"

DISCHARGE_VIEW_PRE_2011: Literal["3iu8-z7xf"] = "3iu8-z7xf"
DISCHARGE_VIEW_2011_2020: Literal["rdbp-83r6"] = "rdbp-83r6"
DISCHARGE_VIEW_FROM_2021: Literal["ujnt-2rtf"] = "ujnt-2rtf"

LIVE_VIEW_ID: Literal["647i-nhxk"] = "647i-nhxk"

type LombardyViewId = Literal[
    "xubc-puka",
    "gsyu-uxt3",
    "3e8b-w7ay",
    "3iu8-z7xf",
    "rdbp-83r6",
    "ujnt-2rtf",
    "647i-nhxk",
]

ARCHIVE_MIN_DATE = date(1998, 1, 1)
ARCHIVE_DECADE1_END_DATE = date(2010, 12, 31)
ARCHIVE_DECADE2_START_DATE = date(2011, 1, 1)
ARCHIVE_DECADE2_END_DATE = date(2020, 12, 31)
ARCHIVE_DECADE3_START_DATE = date(2021, 1, 1)

# 180 inclusive CET calendar days keeps 10-min sensors in one 50,000-row page
# (<= 25,920 rows) and 5-min sensors in 1–2 pages (<= 51,840 rows).
WINDOW_SIZE_DAYS = 180

_WINDOW_DECLARATION = WindowDeclaration(
    granularity=WindowGranularity("capped-span"),
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    size=WINDOW_SIZE_DAYS,
    fetch_padding=timedelta(0),
)


@dataclass(frozen=True, slots=True)
class ItLombardiaArchiveCoordinates:
    """Product-level disjoint decade-table coordinates for validated historical products."""

    quantity: Literal["stage", "discharge"]
    view_pre_2011: Literal["xubc-puka", "3iu8-z7xf"]
    view_2011_2020: Literal["gsyu-uxt3", "rdbp-83r6"]
    view_from_2021: Literal["3e8b-w7ay", "ujnt-2rtf"]


@dataclass(frozen=True, slots=True)
class ItLombardiaLiveCoordinates:
    """Product-level rolling live coordinates on Socrata ``647i-nhxk``."""

    quantity: Literal["stage", "discharge"]
    view_id: Literal["647i-nhxk"] = LIVE_VIEW_ID


@dataclass(frozen=True, slots=True)
class ItLombardiaRequestCoordinates:
    """Concrete single-table Socrata request coordinates emitted by ``ItLombardiaRequestPlanner``."""

    view_id: LombardyViewId
    is_live: bool
    sensor_ids: tuple[str, ...]


type ItLombardiaSourceCoordinates = (
    ItLombardiaArchiveCoordinates | ItLombardiaLiveCoordinates | ItLombardiaRequestCoordinates
)


def _product_coordinates(spec: SeriesSpec) -> ItLombardiaArchiveCoordinates | ItLombardiaLiveCoordinates:
    if spec.is_live:
        return ItLombardiaLiveCoordinates(quantity=spec.quantity)
    if spec.quantity == "stage":
        return ItLombardiaArchiveCoordinates(
            quantity="stage",
            view_pre_2011=STAGE_VIEW_PRE_2011,
            view_2011_2020=STAGE_VIEW_2011_2020,
            view_from_2021=STAGE_VIEW_FROM_2021,
        )
    return ItLombardiaArchiveCoordinates(
        quantity="discharge",
        view_pre_2011=DISCHARGE_VIEW_PRE_2011,
        view_2011_2020=DISCHARGE_VIEW_2011_2020,
        view_from_2021=DISCHARGE_VIEW_FROM_2021,
    )


def config() -> ProviderConfig:
    """Return immutable ``it_lombardia`` provider configuration."""
    return ProviderConfig(
        zone=ZoneValue(FIXED_CET_TIME_ZONE),
        products={
            ProductId(spec.product_id): ProductConfig(
                coordinates=SourceCoordinates(_product_coordinates(spec)),
                unit=_UNITS[spec.normalized_unit],
                semantics=UnknownTemporalSupport(),
            )
            for spec in SERIES_SPECS
        },
        cache=None,
    )


def window_declarations() -> ProductWindowDeclarations:
    """Return ``it_lombardia`` inclusive 180-day ``capped-span`` calendar-date window declarations."""
    return ProductWindowDeclarations(
        products={ProductId(spec.product_id): _WINDOW_DECLARATION for spec in SERIES_SPECS}
    )


__all__ = [
    "ARCHIVE_DECADE1_END_DATE",
    "ARCHIVE_DECADE2_END_DATE",
    "ARCHIVE_DECADE2_START_DATE",
    "ARCHIVE_DECADE3_START_DATE",
    "ARCHIVE_MIN_DATE",
    "DISCHARGE_VIEW_2011_2020",
    "DISCHARGE_VIEW_FROM_2021",
    "DISCHARGE_VIEW_PRE_2011",
    "LIVE_VIEW_ID",
    "STAGE_VIEW_2011_2020",
    "STAGE_VIEW_FROM_2021",
    "STAGE_VIEW_PRE_2011",
    "WINDOW_SIZE_DAYS",
    "ItLombardiaArchiveCoordinates",
    "ItLombardiaLiveCoordinates",
    "ItLombardiaRequestCoordinates",
    "ItLombardiaSourceCoordinates",
    "LombardyViewId",
    "config",
    "window_declarations",
]
