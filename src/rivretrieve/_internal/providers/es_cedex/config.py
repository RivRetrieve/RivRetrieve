"""Spain MITECO & CEDEX Anuario de Aforos (``es_cedex``) ``ProviderConfig``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from rivretrieve._internal.engine import (
    CacheConfig,
    Daily,
    DailyLabelTime,
    DayDefinition,
    ObservationStoreConfig,
    ProductConfig,
    ProviderConfig,
    SourceCoordinates,
    Unit,
    ZoneValue,
)
from rivretrieve._internal.primitives import ProductId


@dataclass(frozen=True, slots=True)
class EsCedexSourceCoordinates:
    """Native CEDEX ``afliq.csv`` column compiled for one daily river product."""

    column: str


AFLIQ_HEADER: Final[tuple[str, ...]] = ("indroea", "fecha", "altura", "caudal")

# Conservative pre-download free-space admission covering ~461 MB raw 20-file CSVs,
# ~461 MB year-partitioned spill files, external sort workspace, and compiled Parquet store.
ES_CEDEX_REQUIRED_FREE_BYTES: Final[int] = 2_500_000_000

config: Final[ProviderConfig] = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId("caudal"): ProductConfig(
            coordinates=SourceCoordinates(EsCedexSourceCoordinates("caudal")),
            unit=Unit.M3_S,
            semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00")),
        ),
        ProductId("altura"): ProductConfig(
            coordinates=SourceCoordinates(EsCedexSourceCoordinates("altura")),
            unit=Unit.M,
            semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00")),
        ),
    },
    cache=CacheConfig(
        store=ObservationStoreConfig(
            format_version=12,
            required_free_bytes=ES_CEDEX_REQUIRED_FREE_BYTES,
        )
    ),
)

__all__ = [
    "AFLIQ_HEADER",
    "ES_CEDEX_REQUIRED_FREE_BYTES",
    "EsCedexSourceCoordinates",
    "config",
]
