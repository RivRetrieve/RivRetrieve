"""Belgium (Flanders) Waterinfo VMM (`be_vmm`) source declarations for offline station discovery."""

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

KIWIS_STATION_LIST_URL = (
    "https://download.waterinfo.be/tsmdownload/KiWIS/KiWIS"
    "?service=kisters&type=queryServices&datasource=1&format=json&request=getStationList"
)
VMM_FAQ_OPEN_DATA_URL = (
    "https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data"
)
VMM_DISCLAIMER_URL = "https://vmm.vlaanderen.be/disclaimer"
VLAANDEREN_MODELLICENTIE_URL = (
    "https://www.vlaanderen.be/digitaal-vlaanderen/onze-diensten-en-platformen/"
    "open-data/voorwaarden-voor-het-hergebruik-van-overheidsinformatie/modellicentie-gratis-hergebruik"
)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_no")),
    "latitude": Field(NativeColumn("station_latitude"), FloatConversion()),
    "longitude": Field(NativeColumn("station_longitude"), FloatConversion()),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(KIWIS_STATION_LIST_URL)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Vlaamse Milieumaatschappij (VMM) via Waterinfo.be "
    "(https://vmm.vlaanderen.be/disclaimer; Modellicentie voor gratis hergebruik Vlaanderen v1.0). "
    "Curated non-PII station-and-basin discovery attributes from KiWIS getStationList (datasource=1, "
    "snapshot 2026-12-30) are retained verbatim (including multi-owner dataowner and site_no "
    "classifications, and CATCHMENT_SIZE values including 100x hectare-magnitude entries on legacy "
    "HIS_* and three active stations); "
    "personal contact details, street addresses, telemetry/alarm thresholds, and sparse elevations "
    "(populated on 3 stations) are withheld. "
    "Attribution: Bij hergebruik van de data vermeld je steeds als bron de VMM-website "
    "(https://waterinfo.vlaanderen.be)."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "station_name",
        "String",
        core_column="station_name",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Published VMM Waterinfo station name from KiWIS getStationList.",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "river_name",
        "String",
        core_column="water_body_name",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Published river or watercourse name from KiWIS getStationList.",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "CATCHMENT_SIZE",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        support_facts=("source.station.catchment_size_unit",),
        description=(
            "Upstream catchment drainage area parsed verbatim from KiWIS CATCHMENT_SIZE strings in km². "
            "Preserves VMM's published values without rescaling; many legacy HIS_* stations and three "
            "active stations (L07_28E, L02_459, L08_114) carry 100x hectare-magnitude values."
        ),
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "station_longname",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Alternative or extended KiWIS station label when populated.",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "Portal_Bekken",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Flemish hydrographic river basin (bekken) displayed on Waterinfo.be.",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "river_code",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="VMM watercourse identifier code.",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "WTO_OBJECT",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Watercourse or hydrological object label in VMM station custom attributes.",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "site_no",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="VMM KiWIS monitoring network site code (e.g. AOW_LIMNIGRAFEN, AOW_SAMENWERKING, ARW_MPS, EXT_OVL, EXT_WALLONIE, EXT_NL).",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "site_name",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Human-readable VMM KiWIS monitoring network site name.",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "object_type",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Semicolon-delimited KiWIS station classification tags (e.g. Surface Water, VMM IoT station, Water Quality).",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "dataowner",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Data-owning organization for the station (e.g. VMM, VMM-ARW, Flemish provinces, polders, SPW, BIM, Dutch water boards).",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "dataprovider",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Publishing data provider reported in KiWIS custom attributes (VMM).",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "station_status",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Station operational status (Active or Closed) as of the 2026-12-30 catalogue snapshot when populated.",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "STA_TOWN",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Municipality or town name when populated in station custom attributes.",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "station_gauge_datum",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Verbatim KiWIS gauge-zero datum value (2026-12-30 snapshot; historical datum shifts are handled internally by KiWIS Absolute Value).",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "station_gauge_datum_unit",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Verbatim gauge-zero vertical datum label as of the 2026-12-30 snapshot (TAW for Tweede Algemene Waterpassing, or unset when absent/placeholder '---').",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
    ),
    StationMetadataField(
        "station_georefsystem",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Native projected coordinate reference system reported alongside WGS84 coordinates (Belge Lambert 72).",
        reference_url=VMM_FAQ_OPEN_DATA_URL,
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
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Vlaamse Milieumaatschappij (VMM) — Waterinfo.be",
    evidence_description="Selected VMM Waterinfo KiWIS or official Vlaanderen/VMM legal recording",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.catchment_size_unit",
        "source.provider.license",
        "source.provider.terms",
        "source.provider.attribution",
        "source.series.annotations",
    ),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("terms", require_fact=False),
        StatementRequirement("citation", require_fact=False),
    ),
    carrier_transformation_name="VMM Waterinfo source facts to canonical {carrier}; unverified meanings remain unknown",
    terms_transformation_name="VMM Modellicentie voor gratis hergebruik Vlaanderen v1.0 and mandatory Waterinfo.be source attribution",
    terms_source_facts=("source.provider.license", "source.provider.terms", "source.provider.attribution"),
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
    """Bind selected VMM Waterinfo KiWIS evidence and native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "BE_VMM_QUALITY_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_product_rows"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "describe_associations"),
)
