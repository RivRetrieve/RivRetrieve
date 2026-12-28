"""Belgium - Wallonia (SPW Hydrométrie) source declarations for offline station discovery."""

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
    FloatConversion,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

CRS_EVIDENCE_URL = (
    "https://hydrometrie.wallonie.be/services/KiWIS/KiWIS"
    "?service=kisters&type=queryServices&datasource=0&format=json"
    "&request=getStationList&returnfields=all&ca_sta=all"
)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_no")),
    "latitude": Field(NativeColumn("station_latitude"), FloatConversion()),
    "longitude": Field(NativeColumn("station_longitude"), FloatConversion()),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_EVIDENCE_URL)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Service public de Wallonie (SPW) — Hydrométrie "
    "(https://hydrometrie.wallonie.be/mentions-legales.html; DataSPW-CGU.pdf v1.1). "
    "This metadata projection is excluded from RivRetrieve's MIT software licence. "
    "Curated non-PII station-and-basin discovery attributes from KiWIS getStationList "
    "(names, catchment areas, station types, network/administrator descriptors, "
    "administrative geography, basin hierarchy, and status flags) remain unchanged; "
    "third-party redistribution or commercial diffusion requires SPW authorization. "
    "Attribution: Sources des données : Service public de Wallonie."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "station_name",
        "String",
        core_column="station_name",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "river_name",
        "String",
        core_column="water_body_name",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "CATCHMENT_SIZE",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        support_facts=("source.station.catchment_size_unit",),
    ),
    StationMetadataField(
        "station_longname",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "TYPE_STATION",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "ADMINISTRATEUR",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "RESEAUX",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "site_no",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "site_name",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "object_type",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "station_status",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "PAYS",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "REGION",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "PROVINCE",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "COMMUNE_LOCALITE",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "ISIN_COMMUNE",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "DISTHYDRO",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "BV_DCE",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "BASSIN_GESTION_WEB",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "CATEGORIE_COURS_DEAU",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "river_code",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "STA_PUBINT",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "STATEL",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "STABILITE_JAUGE",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "station_timezone",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = ("kiwis-getStationList-allfields",)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.kiwis_station_list",
        "source.station.documented_crs",
    ),
    "product": (
        "source.station_product.kiwis_tslist",
        "source.series.fields",
        "source.series.temporal_semantics",
        "source.series.stage_vertical_reference",
    ),
    "station_product": (
        "source.station.kiwis_station_list",
        "source.station_product.kiwis_tslist",
        "source.station_product.empty_coverage_checks",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Service public de Wallonie (SPW) — Hydrométrie",
    evidence_description="Selected SPW Hydrométrie KiWIS or legal recording",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.catchment_size_unit",
        "source.provider.terms",
        "source.provider.attribution",
        "source.series.annotations",
    ),
    required_statements=(
        StatementRequirement("terms", require_fact=False),
        StatementRequirement("citation", require_fact=False),
    ),
    carrier_transformation_name="SPW Hydrométrie source facts to canonical {carrier}; unverified meanings remain unknown",
    terms_transformation_name="Selected SPW attribution; non-redistribution terms leave software license null",
    terms_source_facts=("source.provider.terms", "source.provider.attribution"),
    provider_transformation_name=f"RivRetrieve {PROVIDER_ID} provider identity and live observation capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected SPW Hydrométrie KiWIS evidence and native table to catalogue facts.

    Acquisitions and verbatim statements come from the verified archive selection.
    Step 3 establishes temporal semantics, stage vertical references, and the
    ``be_wal.quality`` observation annotation schema; published record bounds remain
    unknown until Step 4 establishes retrieval window witnesses. SPW's non-redistribution
    terms leave provider license unset (``None``).
    """
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}
CATALOGUE_BUILD_DECLARATIONS = (
    (f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "BE_WAL_QUALITY_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_product_rows"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "describe_associations"),
)
