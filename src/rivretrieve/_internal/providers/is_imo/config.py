"""Runtime product configuration and UTC window declarations for Iceland IMO (``is_imo``)."""

from __future__ import annotations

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

from .plugin import PROVIDER_ID
from .series import PRODUCT_SPECS, SPECS_BY_PRODUCT_ID, ProductSpec

IMO_BASE_URL = "https://vedurstofa.wiskiweb.kisters.cloud"
IMO_TIMESERIES_BASE_URL = f"{IMO_BASE_URL}/internet/timeseries"
IMO_FILTERS_BASE_URL = f"{IMO_BASE_URL}/internet/filters"

type FilterFileName = Literal[
    "surface_water_discharge.parquet",
    "surface_water_level.parquet",
    "surface_water_temperature.parquet",
]

_FILTER_FILE_BY_QUANTITY: dict[str, FilterFileName] = {
    "discharge": "surface_water_discharge.parquet",
    "stage": "surface_water_level.parquet",
    "temperature": "surface_water_temperature.parquet",
}

_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "m": Unit.M,
    "cm": Unit.CM,
    "degC": Unit.DEG_C,
}


def filter_file_for_product(product_id: str | ProductId) -> FilterFileName:
    """Return the IMO filter Parquet filename publishing ``product_id``."""
    pid = str(product_id)
    spec = SPECS_BY_PRODUCT_ID.get(pid)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id: {pid!r}")
    return _FILTER_FILE_BY_QUANTITY[spec.quantity]


def zarr_store_url(site_no: str, station_id: str, spec: ProductSpec) -> str:
    """Return the canonical IMO static Zarr v2 directory URL for ``(site_no, station_id, spec)``."""
    param_segment = spec.stationparameter_name.replace(".", "_")
    return f"{IMO_TIMESERIES_BASE_URL}/{site_no}/{station_id}/{param_segment}/{spec.ts_shortname}"


@dataclass(frozen=True, slots=True)
class IsImoFilterLookupCoordinates:
    """Route coordinates for live IMO filter Parquet ``site_no`` fallback lookups."""

    filter_file: FilterFileName

    def __post_init__(self) -> None:
        if self.filter_file not in _FILTER_FILE_BY_QUANTITY.values():
            raise FatalContractError(f"Unsupported {PROVIDER_ID} filter file: {self.filter_file!r}")


@dataclass(frozen=True, slots=True)
class IsImoZarrCoordinates:
    """Route coordinates for one admitted IMO static Zarr v2 product store."""

    product_id: str
    site_no: str | None = None

    def __post_init__(self) -> None:
        if self.product_id not in SPECS_BY_PRODUCT_ID:
            raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id: {self.product_id!r}")
        if self.site_no is not None and (
            not self.site_no
            or not self.site_no.isascii()
            or self.site_no.strip() != self.site_no
            or any(ch in "/?#" or ch.isspace() for ch in self.site_no)
        ):
            raise FatalContractError(f"Invalid {PROVIDER_ID} site_no: {self.site_no!r}")


# Exact closed UTC instant window with zero fetch padding: static Zarr chunks are pruned
# locally on integer UTC epoch seconds, so ±2-day padding would waste boundary chunks and
# misalign cached window attestation.
_ZARR_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("iso-instant"),
    rendering=WindowRenderingVocabulary.ISO_INSTANT,
    stop_convention=StopConvention.INCLUSIVE,
    fetch_padding=timedelta(0),
)

_CONFIG = ProviderConfig(
    zone=ZoneValue("+00:00"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(IsImoZarrCoordinates(spec.product_id)),
            unit=_UNITS[spec.normalized_unit],
            semantics=UnknownTemporalSupport(),
        )
        for spec in PRODUCT_SPECS
    },
    cache=None,
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations({ProductId(spec.product_id): _ZARR_WINDOW for spec in PRODUCT_SPECS})


def config() -> ProviderConfig:
    """Return immutable ``is_imo`` provider configuration for all 11 admitted products."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return exact zero-padded UTC ``iso-instant`` window declarations for all 11 products."""
    return _WINDOW_DECLARATIONS


__all__ = [
    "IMO_BASE_URL",
    "IMO_FILTERS_BASE_URL",
    "IMO_TIMESERIES_BASE_URL",
    "FilterFileName",
    "IsImoFilterLookupCoordinates",
    "IsImoZarrCoordinates",
    "config",
    "filter_file_for_product",
    "window_declarations",
    "zarr_store_url",
]
