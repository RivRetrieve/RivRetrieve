"""Runtime configuration, route coordinates, and unwindowed declarations for LfU SH Pegel (``de_sh``)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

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
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

from .plugin import PROVIDER_ID
from .series import PRODUCT_SPECS

BASE_URL: Final[str] = "https://hsi-sh.de/pegel/download"
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.hsi"

_EXPECTED_SUFFIX: Final[dict[str, Literal["q", "w"]]] = {
    "abfluss": "q",
    "wasserstand": "w",
}
_UNITS: Final[dict[str, Unit]] = {
    "m3/s": Unit.M3_S,
    "cm": Unit.CM,
}


def validate_station_id(station_id: str) -> str:
    """Validate that ``station_id`` is a strict 6-digit ASCII LfU SH station identifier."""
    if not isinstance(station_id, str) or len(station_id) != 6 or not station_id.isascii() or not station_id.isdigit():
        raise FatalContractError(f"{PROVIDER_ID} station_id must be a 6-digit ASCII string: {station_id!r}")
    return station_id


@dataclass(frozen=True, slots=True)
class DeShRouteCoordinates:
    """Typed static CSV download coordinates for one LfU SH observation product."""

    product_id: Literal["abfluss", "wasserstand"]
    suffix: Literal["q", "w"]

    def __post_init__(self) -> None:
        expected = _EXPECTED_SUFFIX.get(self.product_id)
        if expected is None or self.suffix != expected:
            raise FatalContractError(
                f"Unsupported {PROVIDER_ID} route coordinates: product_id={self.product_id!r}, suffix={self.suffix!r}"
            )


HSI_SERVICE_POLICY: Final[PublisherServicePolicy] = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://hsi-sh.de",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        timeout_seconds=60.0,
        reason="Conservative RivRetrieve operating recommendation for hsi-sh.de static observation CSV downloads.",
    ),
    notes=(
        "hsi-sh.de returns HTTP 404 on /robots.txt and publishes no numeric rate limit; "
        "offline catalogue capture on opendata.schleswig-holstein.de separately honors Crawl-delay: 10."
    ),
)

# Each product can carry mw, ew, thw, or tlw dynamically; keep UnknownTemporalSupport and engine default
# fetch_padding=None (+/- 2 days) so intraday queries cover 00:00:00 for response-discovered mw streams.
_UNWINDOWED: Final[WindowDeclaration] = WindowDeclaration(
    WindowGranularity("none"),
    WindowRenderingVocabulary.NONE,
    StopConvention.INCLUSIVE,
)

_CONFIG: Final[ProviderConfig] = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(
                DeShRouteCoordinates(
                    product_id=spec.product_id,
                    suffix=_EXPECTED_SUFFIX[spec.product_id],
                )
            ),
            unit=_UNITS[spec.normalized_unit],
            semantics=UnknownTemporalSupport(),
        )
        for spec in PRODUCT_SPECS.values()
    },
    cache=None,
)

_WINDOW_DECLARATIONS: Final[ProductWindowDeclarations] = ProductWindowDeclarations(
    dict.fromkeys(_CONFIG.products, _UNWINDOWED)
)


def config() -> ProviderConfig:
    """Return the immutable ``de_sh`` runtime ``ProviderConfig``."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return unwindowed whole-record declarations for both ``de_sh`` products."""
    return _WINDOW_DECLARATIONS


__all__ = [
    "BASE_URL",
    "HSI_SERVICE_POLICY",
    "SERVICE_ID",
    "DeShRouteCoordinates",
    "config",
    "validate_station_id",
    "window_declarations",
]
