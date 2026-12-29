"""Official source-annotation schema definition for ``it_arpae``."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

ARPAE_OPENDATA_URL = "https://dati.arpae.it/"

IT_ARPAE_SERIES_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.series",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.SERIES,
    fields=(
        AnnotationField(
            name="validation_status",
            dtype="String",
            description=(
                "ARPAE-SIMC product-level validation regime: 'annali_validated' for hydrologically "
                "validated Annali Idrologici yearbook series (meteo_opendata_stazioni_annali_*), "
                "versus 'operational_telemetry' for unvalidated real-time RIRER telemetry and rolling "
                "feeds (livello_idrometrico, portata_istantanea.json, meteozen/rt_data). "
                "Not a RivRetrieve quality ranking."
            ),
            reference_url=ARPAE_OPENDATA_URL,
        ),
        AnnotationField(
            name="dballe_network",
            dtype="String",
            description=(
                "ARPAE-SIMC DB-All.e station network identifier from simc.arpae.it/meteozen/rt_data/stations "
                "or portata_istantanea.json (e.g. 'idrtl9' for Annali Idrologici, 'simnpr'/'simnbo'/'spdsra'/'idrost' "
                "for RIRER telemetry, 'fidupo' for inter-agency Po mainstem exchange)."
            ),
            reference_url=ARPAE_OPENDATA_URL,
        ),
        AnnotationField(
            name="river_gauge_datum_m",
            dtype="Float64",
            description=(
                "Verbatim ARPAE-SIMC 'river_gauge_datum' (zero idrometrico) elevation in metres above sea "
                "level when published on apps.arpae.it/REST/meteo_opendata_stazioni; null when unpublished."
            ),
            reference_url=ARPAE_OPENDATA_URL,
        ),
    ),
)

__all__ = [
    "ARPAE_OPENDATA_URL",
    "IT_ARPAE_SERIES_SCHEMA",
]
