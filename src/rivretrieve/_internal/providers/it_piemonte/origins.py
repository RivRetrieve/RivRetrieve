"""Italy (Piedmont) ARPA Piemonte MeteoIdro (``it_piemonte``) catalogue origins and provenance declarations."""

from __future__ import annotations

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogue_origins import (
    Authored,
    AuthoredValue,
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

PROVIDER_ID = "it_piemonte"
PROVIDER_NAME = "Arpa Piemonte (Agenzia Regionale per la Protezione Ambientale del Piemonte)"

CRS_SUPPORT = "https://utility.arpa.piemonte.it/meteoidro/stazione_idrologica/"
LICENSE_URL = "https://www.arpa.piemonte.it/note-legali"

VERIFIED_LICENSE = "Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0)"
VERIFIED_CITATION = "Fonte: Arpa Piemonte - www.arpa.piemonte.it"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(PROVIDER_ID)),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_SUPPORT)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Arpa Piemonte (https://www.arpa.piemonte.it/), combining the MeteoIdro "
    "hydrological registry (punti_misura_idro, stazione_idrologica, sensore_idro), the real-time "
    "sensor registry (rischi_naturali/data/tr/sensors.geojson), and the FLORA/RESBA Portate al colmo "
    "Geoportale layer (Portate_al_colmo/MapServer/0; attribution: Arpa Piemonte - Geoportale), all "
    "released under Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0, "
    "https://creativecommons.org/licenses/by/4.0/deed.it). RivRetrieve preserves published station "
    "names, water-body names (when a dedicated column is present), station elevations (m s.l.m.), "
    "and drainage areas (km2; falling back to the earlier era only when the latest era omits it, as "
    "at PIE-004233-901). All 141 MeteoIdro measurement points are retained (including 4 lakes, "
    "historical Q.A./FINO precursors kept separate from successors, and 5 cross-border Po-basin "
    "gauges in Liguria and Lombardy), plus 2 real-time-only gauges and 1 FLORA-only gauge."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "station_name",
        "String",
        core_column="station_name",
        source_scope="arpa_piemonte_hydro_registry",
        source_facts=(
            "source.station.punti_misura_idro",
            "source.station.stazione_idrologica",
            "source.station.tr_sensors",
            "source.station.flora_layer0",
        ),
    ),
    StationMetadataField(
        "water_body_name",
        "String",
        core_column="water_body_name",
        source_scope="arpa_piemonte_hydro_registry",
        source_facts=("source.station.stazione_idrologica", "source.station.tr_sensors"),
    ),
    StationMetadataField(
        "elevation_m",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="arpa_piemonte_hydro_registry",
        source_facts=("source.station.stazione_idrologica", "source.station.tr_sensors"),
    ),
    StationMetadataField(
        "drainage_area_km2",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="arpa_piemonte_hydro_registry",
        source_facts=("source.station.stazione_idrologica", "source.station.tr_sensors"),
    ),
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.punti_misura_idro",
        "source.station.stazione_idrologica",
        "source.station.tr_sensors",
        "source.station.flora_layer0",
    ),
    "product": (
        "source.product.meteoidro_schema",
        "source.product.hydro_guide",
        "source.product.meteo_guide",
        "source.product.realtime_guide",
        "source.product.widget_dati_idro",
        "source.product.monthly_inventory",
        "source.product.flora_colmi",
        "source.product.flora_table",
    ),
    "station_product": (
        "source.station.punti_misura_idro",
        "source.station.stazione_idrologica",
        "source.station.sensore_idro",
        "source.station.tr_sensors",
        "source.station.flora_layer0",
        "source.product.monthly_inventory",
        "source.product.flora_table",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=PROVIDER_ID,
    issuer="Arpa Piemonte",
    operator="Arpa Piemonte (https://www.arpa.piemonte.it/)",
    evidence_description="Captured Arpa Piemonte public response from {source_url}",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.provider.license",
        "source.provider.citation",
        "source.provider.flora_terms",
    ),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    carrier_transformation_name="RivRetrieve it_piemonte {carrier} catalogue table derivation",
    terms_transformation_name="RivRetrieve it_piemonte verbatim terms binding",
    terms_source_facts=("source.provider.license", "source.provider.citation", "source.provider.flora_terms"),
    provider_transformation_name="RivRetrieve it_piemonte identity and live observation capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official Arpa Piemonte source evidence and derived native table to catalogue facts."""
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "it-piemonte-punti-misura-idro",
    "it-piemonte-stazione-idrologica",
    "it-piemonte-sensore-idro",
    "it-piemonte-tr-sensors",
    "it-piemonte-flora-layer0",
    "it-piemonte-flora-table2",
)

CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}

CATALOGUE_BUILD_DECLARATIONS: tuple[tuple[str, str | None], ...] = (
    ("maintenance/catalogue/it_piemonte/official/selection.json", None),
    ("maintenance/catalogue/it_piemonte/station_metadata.json", None),
    ("src/rivretrieve/_internal/providers/it_piemonte/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/it_piemonte/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    ("src/rivretrieve/_internal/providers/it_piemonte/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    ("src/rivretrieve/_internal/providers/it_piemonte/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/it_piemonte/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/it_piemonte/annotations.py", "IT_PIEMONTE_DAILY_OBSERVATION_SCHEMA"),
    ("src/rivretrieve/_internal/providers/it_piemonte/annotations.py", "IT_PIEMONTE_REALTIME_OBSERVATION_SCHEMA"),
    ("src/rivretrieve/_internal/providers/it_piemonte/annotations.py", "IT_PIEMONTE_FLORA_OBSERVATION_SCHEMA"),
    ("src/rivretrieve/_internal/providers/it_piemonte/annotations.py", "IT_PIEMONTE_SERIES_SCHEMA"),
    ("src/rivretrieve/_internal/providers/it_piemonte/series.py", "PRODUCT_SPECS"),
    ("src/rivretrieve/_internal/providers/it_piemonte/series.py", "product_physical_facts"),
    ("src/rivretrieve/_internal/providers/it_piemonte/series.py", "build_source_descriptions"),
    ("src/rivretrieve/_internal/providers/it_piemonte/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/it_piemonte/generate_catalogue.py", "read_catalogue_sources"),
)

__all__ = [
    "CATALOGUE_BUILD_DECLARATIONS",
    "CATALOGUE_SUPPORTING_INPUTS",
    "CRS_SUPPORT",
    "LICENSE_URL",
    "NATIVE_TABLE_ACQUISITION_IDS",
    "PROVIDER_ID",
    "PROVIDER_NAME",
    "STATION_CATALOGUE_ORIGINS",
    "STATION_METADATA_FIELDS",
    "STATION_METADATA_NOTICE",
    "VERIFIED_CITATION",
    "VERIFIED_LICENSE",
    "build_acquisition_provenance",
]
