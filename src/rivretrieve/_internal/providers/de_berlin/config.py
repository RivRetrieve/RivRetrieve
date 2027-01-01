"""Provider configuration, route coordinates, and offline station routing metadata for Wasserportal Berlin (``de_berlin``)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from io import BytesIO
from types import MappingProxyType
from typing import Literal

import polars as pl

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
from .series import PRODUCT_SPECS

__all__ = [
    "DeBerlinRoute",
    "StationRoutingMetadata",
    "config",
    "station_routing_metadata",
    "window_declarations",
]

_UNITS: dict[str, Unit] = {
    "m": Unit.M,
    "m3/s": Unit.M3_S,
    "degC": Unit.DEG_C,
}

_VALID_SPECS: frozenset[tuple[str, str, str, str]] = frozenset(
    (spec.quantity, spec.sreihe, spec.smode, spec.statistic) for spec in PRODUCT_SPECS
)


@dataclass(frozen=True, slots=True)
class DeBerlinRoute:
    """Stateless Wasserportal Berlin ``station.php`` route descriptor for one product."""

    quantity: Literal["stage", "discharge", "temperature"]
    sreihe: Literal["tw", "mw", "ew"]
    smode: Literal["c", "x"]
    statistic: Literal["mean", "min", "max"]

    def __post_init__(self) -> None:
        if (self.quantity, self.sreihe, self.smode, self.statistic) not in _VALID_SPECS:
            raise FatalContractError(
                f"Unsupported {PROVIDER_ID} route: quantity={self.quantity!r}, sreihe={self.sreihe!r}, "
                f"smode={self.smode!r}, statistic={self.statistic!r}"
            )


@dataclass(frozen=True, slots=True)
class StationRoutingMetadata:
    """Offline operator and gauge-zero metadata loaded from packaged ``station_metadata.parquet``."""

    station_id: str
    betreiber: str
    pegelnullpunkt_m: float | None


@cache
def station_routing_metadata() -> Mapping[str, StationRoutingMetadata]:
    """Load immutable per-station ``Betreiber`` and ``Pegelnullpunkt`` from the packaged catalogue."""
    parquet_bytes = (
        files("rivretrieve._internal.providers.de_berlin.catalogue").joinpath("station_metadata.parquet").read_bytes()
    )
    frame = pl.read_parquet(BytesIO(parquet_bytes), columns=["station_id", "Betreiber", "elevation_m"])
    result: dict[str, StationRoutingMetadata] = {}
    for row in frame.iter_rows(named=True):
        sid = str(row["station_id"])
        betreiber = row["Betreiber"]
        if not isinstance(betreiber, str) or not betreiber:
            raise FatalContractError(f"{PROVIDER_ID} station_metadata.parquet missing Betreiber for {sid!r}")
        raw_elev = row["elevation_m"]
        pnp = float(raw_elev) if raw_elev is not None else None
        result[sid] = StationRoutingMetadata(
            station_id=sid,
            betreiber=betreiber,
            pegelnullpunkt_m=pnp,
        )
    return MappingProxyType(result)


_UNWINDOWED = WindowDeclaration(
    WindowGranularity("none"),
    WindowRenderingVocabulary.NONE,
    StopConvention.INCLUSIVE,
)

_CONFIG = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(
                DeBerlinRoute(
                    quantity=spec.quantity,
                    sreihe=spec.sreihe,
                    smode=spec.smode,
                    statistic=spec.statistic,
                )
            ),
            unit=_UNITS[spec.normalized_unit],
            semantics=UnknownTemporalSupport(),
        )
        for spec in PRODUCT_SPECS
    },
    cache=None,
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(dict.fromkeys(_CONFIG.products, _UNWINDOWED))


def config() -> ProviderConfig:
    """Return the immutable ``de_berlin`` runtime ``ProviderConfig``."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Declare unwindowed acquisition for all 15 Wasserportal Berlin products."""
    return _WINDOW_DECLARATIONS
