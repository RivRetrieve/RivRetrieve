"""Provider configuration and request coordinates for LVĢMC ``data.gov.lv`` CKAN."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from rivretrieve._internal.engine import (
    Hourly,
    IntervalDefinition,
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
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId

from .plugin import PROVIDER_ID
from .plugin import SERVICE_ID as SERVICE_ID
from .series import PRODUCT_SPECS

DATASET_ID = "40d80be5-0c09-47c4-80f3-fad4bec19f33"
DATASET_SLUG = "hidrometeorologiskie-noverojumi"
DATASET_URL = f"https://data.gov.lv/dati/lv/dataset/{DATASET_SLUG}"
STATIONS_RESOURCE_ID = "93fd5e2c-20c4-496e-a920-ff29bda20383"
PARAMETERS_RESOURCE_ID = "714ab60d-d93e-4403-b76d-2fb865d15d63"
# Stable resource UUID since 2022-10-25 for the rolling 365-day hourly archive.
ARCHIVE_RESOURCE_ID = "a90de53b-e8b6-4cda-97c4-ecb86fbafc2d"

CKAN_ACTION_BASE_URL = "https://data.gov.lv/dati/api/3/action"
DATASTORE_SQL_URL = f"{CKAN_ACTION_BASE_URL}/datastore_search_sql"
PACKAGE_SHOW_URL = f"{CKAN_ACTION_BASE_URL}/package_show?id={DATASET_SLUG}"
LICENSE_LIST_URL = f"{CKAN_ACTION_BASE_URL}/license_list"
PORTAL_TERMS_URL = "https://data.gov.lv/lv/noteikumi"
STATIONS_CSV_URL = (
    f"https://data.gov.lv/dati/dataset/{DATASET_ID}/resource/{STATIONS_RESOURCE_ID}/download/hidro_stacijas.csv"
)
PARAMETERS_CSV_URL = (
    f"https://data.gov.lv/dati/dataset/{DATASET_ID}/resource/{PARAMETERS_RESOURCE_ID}/download/hidro_parametri.csv"
)
STATIONS_RESOURCE_URL = f"{DATASET_URL}/resource/{STATIONS_RESOURCE_ID}"

# Verified silent CKAN DataStore SQL response cap on data.gov.lv (2026-12-18).
# A single station over 365 days holds at most 8,784 rows per parameter
# (17,568 for LIMEN + WTEMD combined); responses hitting this cap fail closed
# in parse.py rather than returning silently truncated data.
DATASTORE_SQL_ROW_CAP = 32_000

_PRODUCT_UNIT: dict[str, Unit] = {
    "stage_hourly_mean": Unit.CM,
    "water_temperature_hourly_mean": Unit.DEG_C,
}


@dataclass(frozen=True, slots=True)
class LvLvgmcSourceCoordinates:
    """Native ``ABBREVIATION`` selector inside ``hidro_arhiva_dati``."""

    abbreviation: Literal["LIMEN", "WTEMD"]

    def __post_init__(self) -> None:
        if self.abbreviation not in ("LIMEN", "WTEMD"):
            raise FatalContractError(f"Unsupported {PROVIDER_ID} abbreviation: {self.abbreviation!r}")


@dataclass(frozen=True, slots=True)
class LvLvgmcArchiveRoute:
    """Shared CKAN DataStore SQL table co-publishing both archive products."""

    resource_id: str = ARCHIVE_RESOURCE_ID


_CONFIG = ProviderConfig(
    zone=ZoneValue("+00:00"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(LvLvgmcSourceCoordinates(spec.abbreviation)),
            unit=_PRODUCT_UNIT[spec.product_id],
            semantics=Hourly(IntervalDefinition("unknown")),
        )
        for spec in PRODUCT_SPECS
    },
    cache=None,
)

# data.gov.lv CKAN DataStore SQL accepts ISO-8601 instants with `+00:00` and
# evaluates `>=` / `<=` inclusively against UTC `DATETIME` timestamps.
_WINDOW_DECLARATION = WindowDeclaration(
    granularity=WindowGranularity("iso-instant"),
    rendering=WindowRenderingVocabulary.ISO_INSTANT,
    stop_convention=StopConvention.INCLUSIVE,
    fetch_padding=timedelta(0),
    render_zone="+00:00",
)
_WINDOWS = ProductWindowDeclarations(products=dict.fromkeys(_CONFIG.products, _WINDOW_DECLARATION))


def config() -> ProviderConfig:
    """Return the immutable ``lv_lvgmc`` ``ProviderConfig``."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return inclusive UTC ``iso-instant`` window declarations for both products."""
    return _WINDOWS
