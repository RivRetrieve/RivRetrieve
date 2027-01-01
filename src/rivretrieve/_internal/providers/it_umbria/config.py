"""Italy (Umbria) Regione Umbria Servizio Idrografico (``it_umbria``) ``ProviderConfig``."""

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
class ItUmbriaSourceCoordinates:
    """Published CKAN ``storico`` ZIP filename and CSV value column compiled for one daily product."""

    archive_filename: str
    value_column: str


IT_UMBRIA_PORTATA_FILENAME: Final[str] = "rilevazioni_idrometro_portata_storico_dati_giornalieri.zip"
IT_UMBRIA_LIVELLO_FILENAME: Final[str] = "rilevazioni_idrometro_livello_storico_dati_giornalieri.zip"

# Conservative pre-download free-space admission covering ~7.6 MB compressed ZIPs,
# ~120 MB uncompressed CSVs, year-partitioned spill/sort workspace, and compiled Parquet store.
IT_UMBRIA_REQUIRED_FREE_BYTES: Final[int] = 500_000_000

_DAILY_SEMANTICS: Final[Daily] = Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))

config: Final[ProviderConfig] = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={
        ProductId("discharge_daily_avgday"): ProductConfig(
            coordinates=SourceCoordinates(ItUmbriaSourceCoordinates(IT_UMBRIA_PORTATA_FILENAME, "AVGDAY")),
            unit=Unit.M3_S,
            semantics=_DAILY_SEMANTICS,
        ),
        ProductId("discharge_daily_min"): ProductConfig(
            coordinates=SourceCoordinates(ItUmbriaSourceCoordinates(IT_UMBRIA_PORTATA_FILENAME, "MINDAY")),
            unit=Unit.M3_S,
            semantics=_DAILY_SEMANTICS,
        ),
        ProductId("discharge_daily_max"): ProductConfig(
            coordinates=SourceCoordinates(ItUmbriaSourceCoordinates(IT_UMBRIA_PORTATA_FILENAME, "MAXDAY")),
            unit=Unit.M3_S,
            semantics=_DAILY_SEMANTICS,
        ),
        ProductId("stage_daily_avgday"): ProductConfig(
            coordinates=SourceCoordinates(ItUmbriaSourceCoordinates(IT_UMBRIA_LIVELLO_FILENAME, "AVGDAY")),
            unit=Unit.M,
            semantics=_DAILY_SEMANTICS,
        ),
        ProductId("stage_daily_min"): ProductConfig(
            coordinates=SourceCoordinates(ItUmbriaSourceCoordinates(IT_UMBRIA_LIVELLO_FILENAME, "MINDAY")),
            unit=Unit.M,
            semantics=_DAILY_SEMANTICS,
        ),
        ProductId("stage_daily_max"): ProductConfig(
            coordinates=SourceCoordinates(ItUmbriaSourceCoordinates(IT_UMBRIA_LIVELLO_FILENAME, "MAXDAY")),
            unit=Unit.M,
            semantics=_DAILY_SEMANTICS,
        ),
    },
    cache=CacheConfig(
        store=ObservationStoreConfig(
            format_version=12,
            required_free_bytes=IT_UMBRIA_REQUIRED_FREE_BYTES,
        )
    ),
)

__all__ = [
    "IT_UMBRIA_LIVELLO_FILENAME",
    "IT_UMBRIA_PORTATA_FILENAME",
    "IT_UMBRIA_REQUIRED_FREE_BYTES",
    "ItUmbriaSourceCoordinates",
    "config",
]
