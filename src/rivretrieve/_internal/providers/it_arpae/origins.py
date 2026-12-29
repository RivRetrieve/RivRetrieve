"""Italy (Emilia-Romagna) ARPAE-SIMC (``it_arpae``) catalogue origins and provenance declarations."""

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

PROVIDER_NAME = "Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (SIMC)"

CRS_SUPPORT = "https://apps.arpae.it/REST/meteo_opendata_stazioni"
LICENSE_URL = "https://www.arpae.it/it/note-legali-e-copyright"
TRANGES_URL = "https://arpa-simc.github.io/dballe/general_ref/tranges.html"

VERIFIED_LICENSE = "Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0)"
VERIFIED_CITATION = (
    "citare la fonte, indicando “Arpae Emilia-Romagna” e l’indirizzo URL: "
    "https://www.arpae.it/, e segnalare se sono state apportate modifiche; "
    "fornire un link alla licenza (https://creativecommons.org/licenses/by/4.0/deed.it)"
)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_SUPPORT)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (https://www.arpae.it/), "
    "published via apps.arpae.it/REST/meteo_opendata_stazioni and enriched with basin, subbasin, "
    "macroarea, and administrative geography from simc.arpae.it/meteozen/rt_data/stations under "
    "Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0, "
    "https://creativecommons.org/licenses/by/4.0/deed.it). RivRetrieve preserves published station "
    "names, subbasin water-body names, station elevations (m a.s.l.), basin and administrative "
    "names (underscore-flattened from nested rt_data objects), owner, maintainer (populated from "
    "rt_data manager.name on the 4 fidupo Po gauges), and verbatim river_gauge_datum (m a.s.l. "
    "where published on Eve); drainage area is not published in ARPAE JSON APIs and remains absent."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        source_scope="arpae_station_registry",
        source_facts=("source.station.eve_stations", "source.station.rt_data_stations"),
    ),
    StationMetadataField(
        "subbasin_name",
        "String",
        core_column="water_body_name",
        source_scope="arpae_station_registry",
        source_facts=("source.station.rt_data_stations",),
    ),
    StationMetadataField(
        "height",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="arpae_station_registry",
        source_facts=("source.station.eve_stations", "source.station.rt_data_stations"),
    ),
    StationMetadataField(
        "basin_name",
        "String",
        source_scope="arpae_station_registry",
        source_facts=("source.station.rt_data_stations",),
    ),
    StationMetadataField(
        "macroarea_name",
        "String",
        source_scope="arpae_station_registry",
        source_facts=("source.station.rt_data_stations",),
    ),
    StationMetadataField(
        "region_name",
        "String",
        source_scope="arpae_station_registry",
        source_facts=("source.station.rt_data_stations",),
    ),
    StationMetadataField(
        "province_name",
        "String",
        source_scope="arpae_station_registry",
        source_facts=("source.station.rt_data_stations",),
    ),
    StationMetadataField(
        "municipality_name",
        "String",
        source_scope="arpae_station_registry",
        source_facts=("source.station.rt_data_stations",),
    ),
    StationMetadataField(
        "owner",
        "String",
        source_scope="arpae_station_registry",
        source_facts=("source.station.eve_stations", "source.station.rt_data_stations"),
    ),
    StationMetadataField(
        "maintainer",
        "String",
        source_scope="arpae_station_registry",
        source_facts=("source.station.eve_stations", "source.station.rt_data_stations"),
    ),
    StationMetadataField(
        "river_gauge_datum",
        "Float64",
        source_unit="m",
        source_scope="arpae_station_registry",
        source_facts=("source.station.eve_stations",),
    ),
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.eve_stations",
        "source.station.rt_data_stations",
    ),
    "product": (
        "source.product.eve_datasets",
        "source.product.dballe_tranges",
        "source.product.portata_istantanea",
        "source.product.rt_data_timeseries",
    ),
    "station_product": (
        "source.station.eve_stations",
        "source.station.rt_data_stations",
        "source.product.portata_istantanea",
        "source.product.rt_data_timeseries",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Arpae Emilia-Romagna",
    operator="Struttura Idro-Meteo-Clima (SIMC)",
    evidence_description="Captured ARPAE-SIMC public response from {source_url}",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=("source.provider.license", "source.provider.citation"),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    carrier_transformation_name=f"RivRetrieve {PROVIDER_ID} {{carrier}} catalogue table derivation",
    terms_transformation_name=f"RivRetrieve {PROVIDER_ID} verbatim terms binding",
    terms_source_facts=("source.provider.license", "source.provider.citation"),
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
    """Bind selected official ARPAE-SIMC source evidence and derived native table to catalogue facts."""
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


NATIVE_TABLE_ACQUISITION_IDS = (
    "it-arpae-eve-stations",
    "it-arpae-portata-istantanea",
    "it-arpae-rt-archivesummary",
    "it-arpae-rt-stations",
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "IT_ARPAE_SERIES_SCHEMA"),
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
    "TRANGES_URL",
    "VERIFIED_CITATION",
    "VERIFIED_LICENSE",
    "build_acquisition_provenance",
]
