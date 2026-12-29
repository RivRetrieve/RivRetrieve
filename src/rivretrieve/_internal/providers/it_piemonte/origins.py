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

from .plugin import PROVIDER_ID

PROVIDER_NAME = "Arpa Piemonte (Agenzia Regionale per la Protezione Ambientale del Piemonte)"

CRS_SUPPORT = "https://utility.arpa.piemonte.it/meteoidro/stazione_idrologica/"
LICENSE_URL = "https://www.arpa.piemonte.it/note-legali"

VERIFIED_LICENSE = "Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0)"
VERIFIED_CITATION = "Fonte: Arpa Piemonte - www.arpa.piemonte.it"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_SUPPORT)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Arpa Piemonte (https://www.arpa.piemonte.it/), combining the MeteoIdro "
    "hydrological registry (source_scope='meteoidro': punti_misura_idro and stazione_idrologica), "
    "the real-time sensor registry (source_scope='rischi_naturali': "
    "rischi_naturali/data/tr/sensors.geojson), and the FLORA/RESBA Portate al colmo Geoportale "
    "layer (source_scope='flora': Portate_al_colmo/MapServer/0; attribution: Arpa Piemonte - "
    "Geoportale), all released under Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0, "
    "https://creativecommons.org/licenses/by/4.0/deed.it). RivRetrieve preserves verbatim scoped "
    "native field names across the three non-overlapping registries with source_scopes, keeping "
    "prior-era superficie_bacino fallback where the latest era omits it (as at PIE-004233-901) "
    "and leaving water_body_name null for the composite FLORA-only label at PIE-006037-700. "
    "All 141 MeteoIdro measurement points are retained (including 4 lakes, historical Q.A./FINO "
    "precursors kept separate from successors, and 5 cross-border Po-basin gauges in Liguria and "
    "Lombardy), plus 2 real-time-only gauges and 1 FLORA-only gauge."
)

_HYDRO_GUIDE_URL = (
    "https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dati_idrologici_-_Banca_Dati_Storica.pdf"
)

METEOIDRO_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "denominazione",
        "String",
        core_column="station_name",
        source_scope="meteoidro",
        source_facts=("source.station.punti_misura_idro", "source.station.stazione_idrologica"),
    ),
    StationMetadataField(
        "corso_acqua",
        "String",
        core_column="water_body_name",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
    ),
    StationMetadataField(
        "quota_stazione",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
    ),
    StationMetadataField(
        "superficie_bacino",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
        description="Catchment area in square kilometres from the Arpa Piemonte MeteoIdro hydrological registry.",
        reference_url=_HYDRO_GUIDE_URL,
    ),
    StationMetadataField(
        "codice_stazione",
        "String",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
    ),
    StationMetadataField(
        "zero_idrometrico",
        "Float64",
        source_unit="m",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
        description="Fixed local staff-gauge zero reference height in metres (Italian: zero idrometrico).",
        reference_url=_HYDRO_GUIDE_URL,
    ),
    StationMetadataField(
        "bacino_idrografico",
        "String",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
    ),
    StationMetadataField(
        "comune",
        "String",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
    ),
    StationMetadataField(
        "codice_istat_comune",
        "String",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
    ),
    StationMetadataField(
        "sigla_prov",
        "String",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
    ),
    StationMetadataField(
        "indirizzo_localita",
        "String",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
    ),
    StationMetadataField(
        "tipo_staz",
        "String",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
    ),
    StationMetadataField(
        "data_inizio_dati",
        "Date",
        source_scope="meteoidro",
        source_facts=("source.station.punti_misura_idro",),
    ),
    StationMetadataField(
        "data_fine_dati",
        "Date",
        source_scope="meteoidro",
        source_facts=("source.station.punti_misura_idro",),
    ),
    StationMetadataField(
        "note",
        "String",
        source_scope="meteoidro",
        source_facts=("source.station.stazione_idrologica",),
    ),
)

RISCHI_NATURALI_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "river",
        "String",
        core_column="water_body_name",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "quote",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "basin_surface",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "zero_hydrometric",
        "Float64",
        source_unit="m",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "basin",
        "String",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "municipality",
        "String",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "province",
        "String",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "province_sign",
        "String",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "region",
        "String",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "area",
        "String",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "locality",
        "String",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "station_type",
        "String",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
    StationMetadataField(
        "date_start_publication",
        "String",
        source_scope="rischi_naturali",
        source_facts=("source.station.tr_sensors",),
    ),
)

FLORA_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "stazione",
        "String",
        core_column="station_name",
        source_scope="flora",
        source_facts=("source.station.flora_layer0",),
    ),
    StationMetadataField(
        "comune",
        "String",
        source_scope="flora",
        source_facts=("source.station.flora_layer0",),
    ),
    StationMetadataField(
        "periodo",
        "String",
        source_scope="flora",
        source_facts=("source.station.flora_layer0",),
    ),
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    *METEOIDRO_METADATA_FIELDS,
    *RISCHI_NATURALI_METADATA_FIELDS,
    *FLORA_METADATA_FIELDS,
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
    provider_id=str(PROVIDER_ID),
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
    carrier_transformation_name=f"RivRetrieve {PROVIDER_ID} {{carrier}} catalogue table derivation",
    terms_transformation_name=f"RivRetrieve {PROVIDER_ID} verbatim terms binding",
    terms_source_facts=("source.provider.license", "source.provider.citation", "source.provider.flora_terms"),
    provider_transformation_name=f"RivRetrieve {PROVIDER_ID} identity and live observation capabilities",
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
    (f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py", "project_station_metadata"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "IT_PIEMONTE_DAILY_OBSERVATION_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "IT_PIEMONTE_REALTIME_OBSERVATION_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "IT_PIEMONTE_FLORA_OBSERVATION_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "IT_PIEMONTE_SERIES_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "product_physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "build_source_descriptions"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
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
