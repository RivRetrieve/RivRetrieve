"""Germany (North Rhine-Westphalia) LANUK OpenGeodata (``de_nrw``) ``ProviderConfig``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from rivretrieve._internal.engine import (
    CacheConfig,
    ObservationStoreConfig,
    ProductConfig,
    ProviderConfig,
    SourceCoordinates,
    Unit,
    UnknownTemporalSupport,
    ZoneValue,
)
from rivretrieve._internal.primitives import ProductId


@dataclass(frozen=True, slots=True)
class DeNrwSourceCoordinates:
    """Native LANUK NRW OpenGeodata ``hydro/`` route compiled for one checked product."""

    route: Literal["hydro/q", "hydro/w"]


# Conservative pre-download free-space admission covering ~1.46 GB compressed
# catchment-decade ZIPs, max ~3.40 GB active single-decade spill/sort workspace,
# and ~3-5 GB Revision-12 compiled Parquet store with retained raw value text.
DE_NRW_REQUIRED_FREE_BYTES: Final[int] = 12_000_000_000

config: Final[ProviderConfig] = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId("discharge"): ProductConfig(
            coordinates=SourceCoordinates(DeNrwSourceCoordinates("hydro/q")),
            unit=Unit.M3_S,
            semantics=UnknownTemporalSupport(),
        ),
        ProductId("stage"): ProductConfig(
            coordinates=SourceCoordinates(DeNrwSourceCoordinates("hydro/w")),
            unit=Unit.M,
            semantics=UnknownTemporalSupport(),
        ),
    },
    cache=CacheConfig(
        store=ObservationStoreConfig(
            format_version=12,
            required_free_bytes=DE_NRW_REQUIRED_FREE_BYTES,
        )
    ),
)

__all__ = [
    "DE_NRW_REQUIRED_FREE_BYTES",
    "DeNrwSourceCoordinates",
    "config",
]
