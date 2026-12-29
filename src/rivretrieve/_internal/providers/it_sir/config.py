"""Italy (Tuscany) Regione Toscana SIR (``it_sir``) runtime config and window declarations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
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
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId

from .plugin import PORTAL_SERVICE_ID, PROVIDER_ID
from .series import SERIES_SPECS, SERIES_SPECS_BY_PRODUCT

DOWNLOAD_BASE_URL = "https://www.sir.toscana.it/archivio/download.php"
SERVICE_ID = PORTAL_SERVICE_ID

_STATION_ID_RE = re.compile(r"^TOS[0-9]{8}$")

_NATIVE_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "m": Unit.M,
}


def validate_station_id(station_id: str) -> str:
    """Validate that ``station_id`` matches SIR's canonical ``TOS`` + 8 ASCII digits identifier shape."""
    if not isinstance(station_id, str) or _STATION_ID_RE.fullmatch(station_id) is None:
        raise FatalContractError(f"{PROVIDER_ID} station_id must match '^TOS[0-9]{{8}}$': {station_id!r}")
    return station_id


@dataclass(frozen=True, slots=True)
class ItSirRouteCoordinates:
    """Typed route coordinates identifying one SIR historical archive CSV product."""

    product_id: Literal["discharge_daily", "stage_daily", "stage_daily_historical"]
    native_id: Literal["idro_p", "idro_l", "idro_h12"]

    def __post_init__(self) -> None:
        spec = SERIES_SPECS_BY_PRODUCT.get(self.product_id)
        if spec is None or spec.native_id != self.native_id:
            raise FatalContractError(
                f"Invalid {PROVIDER_ID} route coordinates: product_id={self.product_id!r}, native_id={self.native_id!r}"
            )


_CONFIG = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(
                ItSirRouteCoordinates(
                    product_id=spec.product_id,
                    native_id=spec.native_id,
                )
            ),
            unit=_NATIVE_UNITS[spec.normalized_unit],
            semantics=UnknownTemporalSupport(),
        )
        for spec in SERIES_SPECS
    },
    cache=None,
)

# SIR archivio/download.php ignores date/year parameters and always serves the full station-product CSV.
_SOURCE_FIXED_WINDOW = WindowDeclaration(
    WindowGranularity("none"),
    WindowRenderingVocabulary.NONE,
    StopConvention.INCLUSIVE,
    fetch_padding=timedelta(0),
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(dict.fromkeys(_CONFIG.products, _SOURCE_FIXED_WINDOW))


def config() -> ProviderConfig:
    """Return the static ``it_sir`` provider runtime configuration."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return source-fixed ``WindowGranularity('none')`` declarations for all three SIR products."""
    return _WINDOW_DECLARATIONS


__all__ = [
    "DOWNLOAD_BASE_URL",
    "SERVICE_ID",
    "ItSirRouteCoordinates",
    "config",
    "validate_station_id",
    "window_declarations",
]
