"""USGS provenance : ∅ → OriginDeclarations × AcquisitionProvenance (pure)."""

from collections.abc import Mapping
from datetime import datetime

from rivretrieve._internal import catalogue_origins
from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    EvidenceReference,
    ExternalFactReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SemanticDigest,
    SourceRecord,
    SourceStatement,
    Transformation,
    complete_transformed_fact_universe,
)
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FACT_UNIVERSE
from rivretrieve._internal.catalogues.station_metadata import QuantityParseRule, StationMetadataField

STATION_METADATA_NOTICE = (
    "Station metadata from the U.S. Geological Survey (USGS), Water Data for the Nation "
    "monitoring-locations API. USGS-authored or produced data and information are in the U.S. public domain "
    "(https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits); this statement "
    "does not extend to third-party content. RivRetrieve selected the declared source fields from USGS "
    "agency_code records and encoded their values and absence states; source names remain unchanged. "
    "Processing and publication of this projection: RivRetrieve."
)

LEGACY_STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField("drain_area_va", "String", core_column="drainage_area_km2", source_unit="sq mi"),
    StationMetadataField(
        "contrib_drain_area_va",
        "String",
        core_column=None,
        source_unit="sq mi",
        support_facts=("source.usgs.sitefile_drainage_area_definitions",),
    ),
    StationMetadataField(
        "alt_va",
        "String",
        core_column="elevation_m",
        source_unit="feet",
        parse_rule=QuantityParseRule(strip_whitespace=True),
        datum_field="alt_datum_cd",
        datum_dtype="String",
        support_facts=("source.usgs.sitefile_altitude_definition",),
        datum_support=("source.usgs.sitefile_altitude_datum_definition",),
    ),
    StationMetadataField("station_nm", "String", core_column="station_name"),
)

_DATUM_TO_CRS = {
    "NAD27": "EPSG:4267",
    "NAD83": "EPSG:4269",
    "OLDHI": "EPSG:4135",
    "WGS72": "EPSG:4322",
    "WGS84": "EPSG:4326",
}


def crs_from_datum(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("invalid USGS coordinate datum")
    return _DATUM_TO_CRS.get(value, "unknown")


DATUM_TO_CRS_CONVERSION = catalogue_origins.MappedCrsConversion(
    catalogue_origins.ConversionName("usgs_nwis.datum_to_crs"),
    mapping=_DATUM_TO_CRS,
    expected_native_column=catalogue_origins.NativeColumn("dec_coord_datum_cd"),
    on_unmapped="unknown",
)
_OPTIONAL_COORDINATE = catalogue_origins.NullableFloatConversion(
    catalogue_origins.ConversionName("usgs_nwis.optional_coordinate"),
    allow_none=False,
    allow_blank=True,
)


STATION_CATALOGUE_ORIGINS: dict[str, catalogue_origins.CatalogueOrigin] = {
    "provider_id": catalogue_origins.Authored(catalogue_origins.AuthoredValue("usgs_nwis")),
    "station_id": catalogue_origins.Field(catalogue_origins.NativeColumn("site_no")),
    "latitude": catalogue_origins.Field(catalogue_origins.NativeColumn("dec_lat_va"), _OPTIONAL_COORDINATE),
    "longitude": catalogue_origins.Field(catalogue_origins.NativeColumn("dec_long_va"), _OPTIONAL_COORDINATE),
    "crs": catalogue_origins.Field(catalogue_origins.NativeColumn("dec_coord_datum_cd"), DATUM_TO_CRS_CONVERSION),
}
MODERN_STATION_CATALOGUE_ORIGINS: dict[str, catalogue_origins.CatalogueOrigin] = {
    "provider_id": catalogue_origins.Authored(catalogue_origins.AuthoredValue("usgs_nwis")),
    "station_id": catalogue_origins.Field(catalogue_origins.NativeColumn("station_id")),
    **{
        name: catalogue_origins.Field(catalogue_origins.NativeColumn(name)) for name in ("latitude", "longitude", "crs")
    },
}
_OGC_SCHEMA_URL = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json"
_OGC_SCHEMA_FACT = "source.usgs.ogc_monitoring_locations_schema"
_OGC_MIGRATION_FACT = "source.usgs.ogc_migration_guide"

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "monitoring_location_name",
        "String",
        core_column="station_name",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Official name of the monitoring location in the USGS database.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "drainage_area",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="sq mi",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(
            _OGC_SCHEMA_FACT,
            _OGC_MIGRATION_FACT,
            "source.usgs.sitefile_drainage_area_definitions",
        ),
        description="Total topographic drainage area above the monitoring location, in square miles.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "altitude",
        "Float64",
        core_column="elevation_m",
        source_unit="feet",
        datum_field="vertical_datum",
        datum_dtype="String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(
            _OGC_SCHEMA_FACT,
            _OGC_MIGRATION_FACT,
            "source.usgs.sitefile_altitude_definition",
        ),
        datum_support=(
            _OGC_SCHEMA_FACT,
            _OGC_MIGRATION_FACT,
            "source.usgs.sitefile_altitude_datum_definition",
        ),
        description="Altitude of the monitoring location in feet referenced to vertical_datum.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "id",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Unique monitoring location identifier combining agency code and location number (for example USGS-01646500).",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "site_type_code",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Code describing the hydrologic setting of the monitoring location.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "site_type",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Description of the hydrologic setting of the monitoring location.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "hydrologic_unit_code",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Hydrologic unit code (HUC) for the monitoring location.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "basin_code",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Two-digit USGS State Office drainage basin code subdividing the 8-digit HUC.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "contributing_drainage_area",
        "Float64",
        source_unit="sq mi",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(
            _OGC_SCHEMA_FACT,
            "source.usgs.sitefile_drainage_area_definitions",
        ),
        description="Contributing drainage area in square miles when different from total drainage area.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "vertical_datum_name",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Full name of the vertical datum used for altitude at the monitoring location.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "altitude_accuracy",
        "Float64",
        source_unit="feet",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Accuracy of the monitoring location altitude, in feet.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "altitude_method_code",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Code representing the method used to measure altitude.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "altitude_method_name",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Name of the method used to measure altitude.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "horizontal_positional_accuracy_code",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Code indicating the horizontal accuracy of the latitude and longitude values.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "horizontal_position_method_code",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Code indicating the method used to determine latitude and longitude values.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "original_horizontal_datum",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Original horizontal datum used to determine coordinates prior to conversion to EPSG:4326.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "country_code",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Code for the country in which the monitoring location is situated.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "state_code",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Two-digit ANSI (formerly FIPS) code for the state or equivalent subdivision.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "state_name",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Name of the state or equivalent subdivision in which the monitoring location is situated.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "county_code",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="ANSI code for the county or county equivalent in which the monitoring location is situated.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "county_name",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Name of the county or county equivalent in which the monitoring location is situated.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "district_code",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="FIPS state code identifying the USGS Water Science Center managing the monitoring location.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "time_zone_abbreviation",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Short abbreviation describing the time zone used by the monitoring location.",
        reference_url=_OGC_SCHEMA_URL,
    ),
    StationMetadataField(
        "uses_daylight_savings",
        "String",
        source_facts=("source.station.modern_monitoring_locations",),
        support_facts=(_OGC_SCHEMA_FACT,),
        description="Flag indicating whether the monitoring location observes daylight saving time.",
        reference_url=_OGC_SCHEMA_URL,
    ),
)


NATIVE_TABLE_REPOSITORY_PATH = "src/rivretrieve/_internal/providers/usgs_nwis/catalogue/native.parquet"
HISTORICAL_NATIVE_TABLE_REVISION = "bfeb825a6f3b3aad4982649625d570c070b4ee32"
HISTORICAL_NATIVE_TABLE_SHA256 = "90fede218826b640963e98515a6e3c4c106bf310a2e5bcf1606f805b55d5e701"
HISTORICAL_NATIVE_TABLE_BYTE_SIZE = 14_093_302
HISTORICAL_NATIVE_TABLE_SEMANTIC_SHA256 = "e4384cea2ff00e5a120d244977d2dd75bc00ec4c8ba941e3e83f06239cd5777f"
NATIVE_TABLE_REVISION = "9bd8aa03bbc13db240be556a958a237f603acbe9"
NATIVE_TABLE_SHA256 = "caaf72c18a6a499b04fe886d8b4b871c066bed0870a7049ff6d6c48c26e966f8"
NATIVE_TABLE_BYTE_SIZE = 14_520_274
NATIVE_TABLE_SEMANTIC_SHA256 = "1af2fdcffdfdf5689cb371dc0d1d41b4aded07e69a878187b1696f6b6bea8fb7"

_LICENSE_TEXT = "USGS-authored or produced data and information are considered to be in the U.S. Public Domain."
_CITATION_TEXT = "Example of how to cite USGS Water Data for the Nation in general: U.S. Geological Survey, [2024], USGS Water Data for the Nation: U.S. Geological Survey National Water Information System database, accessed [April 8, 2024], at https://doi.org/10.5066/F7P55KJN."


def _build_provider_acquisition_provenance() -> AcquisitionProvenance:
    """Build USGS acquisition provenance after exact source-word verification."""
    licence = RecordingReference(
        recording_id="usgs_nwis_terms_licence",
        repository_path="tests/test_data/usgs_nwis_terms_licence-1.html",
        source_url="https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits",
        retrieved_at=datetime.fromisoformat("2026-08-20T08:46:24Z"),
        media_type="text/html; charset=UTF-8",
        sha256="a6f640805e5783765fb350d4d60d06a5dbef8ffa3b219fa7713885e5dff9580c",
    )
    citation = RecordingReference(
        recording_id="usgs_nwis_terms_citation",
        repository_path="tests/test_data/usgs_nwis_terms_citation-1.html",
        source_url="https://waterdata.usgs.gov/citation/",
        retrieved_at=datetime.fromisoformat("2026-08-20T15:56:47Z"),
        media_type="text/html; charset=utf-8",
        sha256="11be7513f1f383b3db9856d55afd91324920c954ba9f00eb5032294b2cf81ce3",
    )
    instantaneous_definition = RecordingReference(
        recording_id="usgs_nwis_instantaneous_values_definition",
        repository_path="tests/test_data/usgs_nwis_instantaneous_values_definition.html",
        source_url="https://waterservices.usgs.gov/docs/instantaneous-values/instantaneous-values-details/",
        retrieved_at=datetime.fromisoformat("2026-09-19T20:58:46.743636Z"),
        media_type="text/html; charset=UTF-8",
        sha256="1cec37f8cec8173f635d4afaba2d08814347d9cff672b25c29d427b004d0b3a2",
    )
    sitefile_definition = RecordingReference(
        recording_id="usgs_nwis-nwis-sitefile-manual-body",
        repository_path="maintenance/catalogue/station_metadata/sources/usgs_nwis/nwis-sitefile-manual/body",
        source_url="https://pubs.usgs.gov/of/2005/1251/pdf/gwcoding_Sect2-1.pdf",
        retrieved_at=datetime.fromisoformat("2026-10-04T10:38:02.574170+00:00"),
        media_type="application/pdf",
        sha256="e711a90861425227879decb13605e5fe7408c81ddb4dd40065692f52e35f86bf",
    )
    sitefile_definition_capture = AcquisitionRecord(
        acquisition_id="usgs_nwis-nwis-sitefile-manual",
        method="http_request",
        instant_type="retrieval",
        description="USGS site-file definitions for altitude, altitude datum and drainage areas",
        requested_from=(sitefile_definition.source_url,),
        retrieved_at_start=sitefile_definition.retrieved_at,
        recording_ids=(sitefile_definition.recording_id,),
    )
    ogc_schema = RecordingReference(
        recording_id="usgs_nwis-ogc-monitoring-locations-schema-body",
        repository_path="maintenance/catalogue/station_metadata/sources/usgs_nwis/ogc-monitoring-locations-schema/body",
        source_url="https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json",
        retrieved_at=datetime.fromisoformat("2026-12-21T10:23:07.441473+00:00"),
        media_type="application/schema+json; charset=utf-8",
        sha256="173ef4bb9aa5aa00e73b7bad53840ef1c5e172039a311007c9d313c16bb5a0a6",
    )
    ogc_schema_capture = AcquisitionRecord(
        acquisition_id="usgs_nwis-ogc-monitoring-locations-schema",
        method="http_request",
        instant_type="retrieval",
        description="USGS Water Data OGC API monitoring-locations JSON schema property definitions and units",
        requested_from=(ogc_schema.source_url,),
        retrieved_at_start=ogc_schema.retrieved_at,
        recording_ids=(ogc_schema.recording_id,),
    )
    ogc_migration = RecordingReference(
        recording_id="usgs_nwis-ogc-migration-guide-body",
        repository_path="maintenance/catalogue/station_metadata/sources/usgs_nwis/ogc-migration-guide/body",
        source_url="https://api.waterdata.usgs.gov/docs/ogcapi/migration/",
        retrieved_at=datetime.fromisoformat("2026-12-21T10:23:09.128741+00:00"),
        media_type="text/html",
        sha256="c3b2c5006cfbbf491f475cebcaeff1f12d5908ef86eaf17ef1d955793cb27bd4",
    )
    ogc_migration_capture = AcquisitionRecord(
        acquisition_id="usgs_nwis-ogc-migration-guide",
        method="http_request",
        instant_type="retrieval",
        description="USGS Water Data OGC API migration guide mapping legacy sitefile columns to monitoring-locations properties",
        requested_from=(ogc_migration.source_url,),
        retrieved_at_start=ogc_migration.retrieved_at,
        recording_ids=(ogc_migration.recording_id,),
    )
    instantaneous_definition_capture = AcquisitionRecord(
        acquisition_id="instantaneous_values_definition_capture_2026_09_19",
        method="http_request",
        instant_type="retrieval",
        description="Publisher Instantaneous Values Service Details documentation calls the returned measurement an instantaneous value; it does not establish a concrete series sampling frequency.",
        requested_from=(instantaneous_definition.source_url,),
        retrieved_at_start=instantaneous_definition.retrieved_at,
        recording_ids=(instantaneous_definition.recording_id,),
    )
    catalogue = AcquisitionRecord(
        acquisition_id="national_site_campaign_2026_08_02",
        method="http_campaign",
        instant_type="retrieval",
        description="102 NWIS site-service requests for the fixed 50-state-plus-DC scope; 26,258 sites and 2,036,546 series rows",
        requested_from=(
            "https://waterservices.usgs.gov/nwis/site/?format=rdb&siteType=ST&hasDataTypeCd=dv&parameterCd=00060,00065&stateCd=<51-code>&seriesCatalogOutput=true",
            "https://waterservices.usgs.gov/nwis/site/?format=rdb&siteType=ST&hasDataTypeCd=dv&parameterCd=00060,00065&stateCd=<51-code>&siteOutput=expanded",
        ),
        retrieved_at_start=datetime.fromisoformat("2026-08-02T01:14:11Z"),
    )
    licence_terms = AcquisitionRecord(
        acquisition_id="public_domain_capture_2026_08_20",
        method="http_request",
        instant_type="retrieval",
        description="Agency-wide USGS copyright and credits HTML recording",
        requested_from=(licence.source_url,),
        retrieved_at_start=licence.retrieved_at,
        recording_ids=(licence.recording_id,),
    )
    citation_terms = AcquisitionRecord(
        acquisition_id="citation_capture_2026_08_20",
        method="http_request",
        instant_type="retrieval",
        description="Water Data for the Nation citation HTML recording",
        requested_from=(citation.source_url,),
        retrieved_at_start=citation.retrieved_at,
        recording_ids=(citation.recording_id,),
    )
    runtime = AcquisitionRecord(
        acquisition_id="observation_request",
        method="runtime_http_request",
        instant_type="runtime",
        description="Exact NWIS daily-value or instantaneous-value request and response retained at runtime",
        requested_from=("https://waterservices.usgs.gov/nwis/dv/", "https://waterservices.usgs.gov/nwis/iv/"),
    )
    source = SourceRecord(
        source_id="usgs_nwis",
        issuer="U.S. Geological Survey",
        operator="National Water Information System",
        acquisitions=(
            catalogue,
            runtime,
            licence_terms,
            citation_terms,
            instantaneous_definition_capture,
            sitefile_definition_capture,
            ogc_schema_capture,
            ogc_migration_capture,
        ),
        evidence=(
            EvidenceReference(
                evidence_id=sitefile_definition.recording_id,
                description="USGS site-file metadata definitions",
                recording=sitefile_definition,
            ),
            EvidenceReference(
                evidence_id=ogc_schema.recording_id,
                description="USGS Water Data OGC API monitoring-locations JSON schema",
                recording=ogc_schema,
            ),
            EvidenceReference(
                evidence_id=ogc_migration.recording_id,
                description="USGS Water Data OGC API migration guide",
                recording=ogc_migration,
            ),
            EvidenceReference(
                evidence_id="usgs_instantaneous_value_definition",
                description='Publisher service documentation: "most recent instantaneous value"; the service request URL is /nwis/iv/.',
                recording=instantaneous_definition,
            ),
            EvidenceReference(
                evidence_id="usgs_public_domain_statement",
                description="Agency-wide USGS copyright and credits recording",
                recording=licence,
            ),
            EvidenceReference(
                evidence_id="usgs_water_data_citation",
                description="Water Data for the Nation citation recording",
                recording=citation,
            ),
        ),
        statements=(
            SourceStatement(
                kind="license",
                exact_text=_LICENSE_TEXT,
                recording_id=licence.recording_id,
                fact="source.usgs.license_statement",
            ),
            SourceStatement(
                kind="citation",
                exact_text=_CITATION_TEXT,
                recording_id=citation.recording_id,
                fact="source.usgs.citation_statement",
            ),
        ),
    )
    bindings = (
        FactBinding(
            fact_group="sitefile_metadata_definitions",
            facts=(
                "source.usgs.sitefile_altitude_definition",
                "source.usgs.sitefile_altitude_datum_definition",
                "source.usgs.sitefile_drainage_area_definitions",
            ),
            source_id="usgs_nwis",
            acquisition_id=sitefile_definition_capture.acquisition_id,
        ),
        FactBinding(
            fact_group="ogc_monitoring_locations_schema",
            facts=(_OGC_SCHEMA_FACT,),
            source_id="usgs_nwis",
            acquisition_id=ogc_schema_capture.acquisition_id,
        ),
        FactBinding(
            fact_group="ogc_migration_guide",
            facts=(_OGC_MIGRATION_FACT,),
            source_id="usgs_nwis",
            acquisition_id=ogc_migration_capture.acquisition_id,
        ),
        FactBinding(
            fact_group="instantaneous_value_definition",
            facts=("source.usgs.instantaneous_value_definition",),
            source_id="usgs_nwis",
            acquisition_id=instantaneous_definition_capture.acquisition_id,
        ),
        FactBinding(
            fact_group="license_statement",
            facts=("source.usgs.license_statement",),
            source_id="usgs_nwis",
            acquisition_id=licence_terms.acquisition_id,
        ),
        FactBinding(
            fact_group="citation_statement",
            facts=("source.usgs.citation_statement",),
            source_id="usgs_nwis",
            acquisition_id=citation_terms.acquisition_id,
        ),
        FactBinding(
            fact_group="provider_identity",
            facts=("source.provider.usgs_agency_identity",),
            source_id="usgs_nwis",
            acquisition_id=catalogue.acquisition_id,
        ),
        FactBinding(
            fact_group="station_identity_location_crs",
            facts=("source.station.nwis_identity_location_datum",),
            source_id="usgs_nwis",
            acquisition_id=catalogue.acquisition_id,
        ),
        FactBinding(
            fact_group="product_identity",
            facts=("source.product.nwis_parameter_statistic_data_type_codes",),
            source_id="usgs_nwis",
            acquisition_id=catalogue.acquisition_id,
        ),
        FactBinding(
            fact_group="station_product_availability",
            facts=("source.station_product.nwis_series_availability_and_coverage",),
            source_id="usgs_nwis",
            acquisition_id=catalogue.acquisition_id,
        ),
        FactBinding(
            fact_group="observation_values",
            facts=("source.observation.nwis_values_qualifiers_and_timestamps",),
            source_id="usgs_nwis",
            acquisition_id=runtime.acquisition_id,
        ),
    )
    facts = tuple(f for b in bindings for f in b.facts)
    return AcquisitionProvenance(
        schema_version=2,
        provider_id="usgs_nwis",
        native_table=NativeTableIdentity(
            repository_path=NATIVE_TABLE_REPOSITORY_PATH,
            revision=HISTORICAL_NATIVE_TABLE_REVISION,
            sha256=HISTORICAL_NATIVE_TABLE_SHA256,
            byte_size=HISTORICAL_NATIVE_TABLE_BYTE_SIZE,
            semantic_digest=SemanticDigest(
                name="usgs_nwis.native_table_content_sha256", sha256=HISTORICAL_NATIVE_TABLE_SEMANTIC_SHA256
            ),
        ),
        source_records=(source,),
        fact_universe=facts,
        fact_bindings=bindings,
    )


def _complete_catalogue_carrier(provenance: AcquisitionProvenance) -> AcquisitionProvenance:
    return complete_transformed_fact_universe(
        provenance,
        CATALOGUE_FACT_UNIVERSE,
        transformation=Transformation(
            name="usgs_nwis external facts to RivRetrieve canonical catalogue carriers",
            external_inputs=tuple(
                ExternalFactReference(source_id="usgs_nwis", fact=fact)
                for fact in (
                    "source.provider.usgs_agency_identity",
                    "source.station.nwis_identity_location_datum",
                    "source.product.nwis_parameter_statistic_data_type_codes",
                    "source.station_product.nwis_series_availability_and_coverage",
                )
            ),
        ),
    )


def build_acquisition_provenance() -> AcquisitionProvenance:
    """Build closed usgs_nwis acquisition provenance."""
    return _complete_catalogue_carrier(_build_provider_acquisition_provenance())


def selected_native_provenance(
    native_identity: NativeTableIdentity,
    acquisitions: tuple[AcquisitionRecord, ...],
    recordings: tuple[RecordingReference, ...],
    *,
    retained_acquisition_ids: tuple[str, ...] = (),
) -> AcquisitionProvenance:
    """Bind a selected station inventory to its original acquisition events.

    Recording paths must be approved consumer references, not private archive
    paths. Historical station claims remain historical and do not govern the
    newly selected station coordinates. This function does not acquire inputs.
    """
    if not acquisitions and not retained_acquisition_ids:
        raise ValueError("Selected native inputs require original acquisition events")
    base = build_acquisition_provenance()
    source = base.source_records[0]
    known = {item.acquisition_id for item in source.acquisitions}
    if not set(retained_acquisition_ids) <= known:
        raise ValueError("Unknown retained acquisition identity")
    selected_event_ids = tuple(event.acquisition_id for event in acquisitions) + retained_acquisition_ids
    if len(selected_event_ids) != len(set(selected_event_ids)):
        raise ValueError("Selected station acquisitions must be distinct")
    source = source.model_copy(
        update={
            "acquisitions": source.acquisitions + acquisitions,
            "evidence": source.evidence
            + tuple(
                EvidenceReference(
                    evidence_id=record.recording_id, description="Selected original station input", recording=record
                )
                for record in recordings
            ),
        }
    )
    facts = tuple(f"source.station.selected_input_{index}" for index in range(len(selected_event_ids)))
    bindings = tuple(
        FactBinding(
            fact_group=f"selected_station_input_{index}",
            facts=(facts[index],),
            source_id="usgs_nwis",
            acquisition_id=event_id,
        )
        for index, event_id in enumerate(selected_event_ids)
    )
    updated = []
    for binding in base.fact_bindings:
        if binding.transformation is not None and any(fact.startswith("station.") for fact in binding.facts):
            dependencies = tuple(
                item
                for item in binding.transformation.external_inputs
                if item.fact != "source.station.nwis_identity_location_datum"
            ) + tuple(ExternalFactReference(source_id="usgs_nwis", fact=fact) for fact in facts)
            binding = binding.model_copy(
                update={"transformation": binding.transformation.model_copy(update={"external_inputs": dependencies})}
            )
        updated.append(binding)
    return AcquisitionProvenance.model_validate(
        {
            **base.model_dump(),
            "native_table": native_identity,
            "source_records": (source,),
            "fact_universe": base.fact_universe + facts,
            "fact_bindings": tuple(updated) + bindings,
        }
    )


SELECTED_SOURCE_ROLES = (
    "modern_monitoring_locations",
    "legacy_series_claims",
    "modern_series",
    "retained_historical_metadata",
)


def selected_role_inputs(provenance: AcquisitionProvenance, role: str) -> tuple[str, ...]:
    """Return the declared direct inputs of one selected source role."""
    if role not in SELECTED_SOURCE_ROLES:
        raise ValueError("Unknown selected USGS source role")
    bindings = {fact: binding for binding in provenance.fact_bindings for fact in binding.facts}
    binding = bindings.get(f"selected.{role}")
    if binding is None or binding.transformation is None:
        raise ValueError("Missing selected USGS source role")
    inputs = binding.transformation.external_inputs
    for index, reference in enumerate(inputs):
        expected = f"source.{role}.input_{index}"
        source = bindings.get(expected)
        if (
            reference.fact != expected
            or reference.source_id != "usgs_nwis"
            or source is None
            or source.transformation is not None
            or source.source_id != "usgs_nwis"
        ):
            raise ValueError("Selected USGS role must reference its declared direct inputs")
    return tuple(reference.fact for reference in inputs)


def selected_station_metadata_fields(provenance: AcquisitionProvenance) -> tuple[StationMetadataField, ...]:
    """Resolve modern OGC monitoring-locations metadata fields to their adopted source inputs."""
    from dataclasses import replace

    modern_inputs = selected_role_inputs(provenance, "modern_monitoring_locations")
    return tuple(replace(field, source_facts=modern_inputs) for field in STATION_METADATA_FIELDS)


def build_modern_acquisition_provenance(
    native_identity: NativeTableIdentity,
    acquisitions: tuple[AcquisitionRecord, ...],
    recordings: tuple[RecordingReference, ...],
    *,
    role_acquisitions: Mapping[str, tuple[str, ...]],
    baseline: AcquisitionRecord,
) -> AcquisitionProvenance:
    """Bind selected modern sources without changing original acquisition identities.

    Role membership identifies the original events supporting each source meaning.
    The baseline is a recovered published identity map, not a publisher response.
    """
    if set(role_acquisitions) != set(SELECTED_SOURCE_ROLES):
        raise ValueError("Selected USGS provenance requires every source role")
    event_ids = {event.acquisition_id for event in acquisitions}
    if len(event_ids) != len(acquisitions) or baseline.acquisition_id in event_ids:
        raise ValueError("Selected USGS acquisition identities must be distinct")
    import re

    if (
        baseline.method != "repository_recovery"
        or baseline.material is None
        or len(baseline.requested_from) != 1
        or re.fullmatch(r"https://github\.com/RivRetrieve/RivRetrieve/blob/[0-9a-f]{40}/.+", baseline.requested_from[0])
        is None
    ):
        raise ValueError("Baseline identity requires recovered repository material")
    base = _build_provider_acquisition_provenance()
    source = base.source_records[0]
    retained_facts = {
        "source.usgs.sitefile_altitude_definition",
        "source.usgs.sitefile_altitude_datum_definition",
        "source.usgs.sitefile_drainage_area_definitions",
        _OGC_SCHEMA_FACT,
        _OGC_MIGRATION_FACT,
        "source.usgs.instantaneous_value_definition",
        "source.usgs.license_statement",
        "source.usgs.citation_statement",
        "source.observation.nwis_values_qualifiers_and_timestamps",
    }
    bindings = [binding for binding in base.fact_bindings if set(binding.facts) <= retained_facts]
    support_events = {binding.acquisition_id for binding in bindings}
    support = tuple(event for event in source.acquisitions if event.acquisition_id in support_events)
    support += (
        AcquisitionRecord(
            acquisition_id="modern_observation_request",
            method="runtime_http_request",
            instant_type="runtime",
            description="Modern Water Data daily or continuous retrieval; independent of historical NWIS routes",
            requested_from=(
                "https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items",
                "https://api.waterdata.usgs.gov/ogcapi/v1/collections/continuous/items",
            ),
        ),
    )
    bindings.append(
        FactBinding(
            fact_group="modern_observation_values",
            facts=("source.observation.modern_values_qualifiers_and_timestamps",),
            source_id="usgs_nwis",
            acquisition_id="modern_observation_request",
        )
    )
    recording_ids = {key for event in support for key in event.recording_ids}
    evidence = tuple(item for item in source.evidence if item.recording.recording_id in recording_ids)
    source = source.model_copy(
        update={
            "acquisitions": support + acquisitions,
            "evidence": evidence
            + tuple(
                EvidenceReference(
                    evidence_id=record.recording_id,
                    description="Selected original USGS source recording",
                    recording=record,
                )
                for record in recordings
            ),
        }
    )
    for role in SELECTED_SOURCE_ROLES:
        events = role_acquisitions[role]
        if not events or len(events) != len(set(events)) or not set(events) <= event_ids:
            raise ValueError("Selected USGS role has missing or repeated original events")
        inputs = []
        for index, event in enumerate(events):
            fact = f"source.{role}.input_{index}"
            bindings.append(
                FactBinding(
                    fact_group=f"{role}_input_{index}", facts=(fact,), source_id="usgs_nwis", acquisition_id=event
                )
            )
            inputs.append(ExternalFactReference(source_id="usgs_nwis", fact=fact))
        bindings.append(
            FactBinding(
                fact_group=f"selected_{role}",
                facts=(f"selected.{role}",),
                source_id=None,
                acquisition_id=None,
                transformation=Transformation(
                    name=f"Select verified USGS {role} records", external_inputs=tuple(inputs)
                ),
            )
        )
    bindings.append(
        FactBinding(
            fact_group="baseline_identity",
            facts=("source.station.baseline_identity",),
            source_id="rivretrieve_baseline",
            acquisition_id=baseline.acquisition_id,
        )
    )
    for kind in ("license", "citation"):
        bindings.append(
            FactBinding(
                fact_group=f"provider_{kind}",
                facts=(f"provider.{kind}",),
                source_id=None,
                acquisition_id=None,
                transformation=Transformation(
                    name=f"Preserve USGS {kind} statement",
                    external_inputs=(
                        ExternalFactReference(source_id="usgs_nwis", fact=f"source.usgs.{kind}_statement"),
                    ),
                ),
            )
        )
    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id="usgs_nwis",
        native_table=native_identity,
        source_records=(
            source,
            SourceRecord(source_id="rivretrieve_baseline", issuer="RivRetrieve", acquisitions=(baseline,)),
        ),
        fact_universe=tuple(fact for binding in bindings for fact in binding.facts),
        fact_bindings=tuple(bindings),
    )
    return complete_transformed_fact_universe(
        provenance,
        CATALOGUE_FACT_UNIVERSE,
        transformation=Transformation(
            name="Selected USGS locations, series and baseline keys to catalogue carriers",
            external_inputs=tuple(
                ExternalFactReference(source_id=None, fact=f"selected.{role}") for role in SELECTED_SOURCE_ROLES
            )
            + (ExternalFactReference(source_id="rivretrieve_baseline", fact="source.station.baseline_identity"),),
        ),
    )


def historical_modern_acquisition_provenance(
    receipts,
    metadata_directory,
    *,
    native_provenance: AcquisitionProvenance | None = None,
    metadata_acquisition_id: str = "modern_time_series_metadata_2026_09_22",
    metadata_recording_root: str = "research/usgs-modern-coverage",
):
    """Supplement retained station provenance with independently acquired modern facts."""
    import hashlib

    legacy = native_provenance or _build_provider_acquisition_provenance()
    recordings = tuple(
        RecordingReference(
            recording_id=f"modern_metadata_{index}",
            repository_path=f"{metadata_recording_root}/{receipt['file']}",
            source_url=receipt["url"],
            retrieved_at=datetime.fromisoformat(receipt["retrieved_at"]),
            media_type="application/gzip",
            sha256=hashlib.sha256((metadata_directory / receipt["file"]).read_bytes()).hexdigest(),
        )
        for index, receipt in enumerate(receipts)
    )
    acquisition = AcquisitionRecord(
        acquisition_id=metadata_acquisition_id,
        method="http_campaign",
        instant_type="retrieval_interval",
        description="Complete unsorted v1 metadata pagination for parameters 00060 and 00065, including discontinued records; exact decompressed response hashes and request receipts retained alongside gzip recordings. Station identity and geometry follow the selected monitoring-location source facts. UTC metadata ranges do not establish physical daily support.",
        requested_from=tuple(item.source_url for item in recordings),
        retrieved_at_start=min(item.retrieved_at for item in recordings),
        retrieved_at_end=max(item.retrieved_at for item in recordings),
        recording_ids=tuple(item.recording_id for item in recordings),
    )
    observation_request = AcquisitionRecord(
        acquisition_id="modern_observation_request",
        method="runtime_http_request",
        instant_type="runtime",
        description="Exact modern Water Data v1 daily or continuous request and response retained at runtime; independent of historical WaterServices calls",
        requested_from=(
            "https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items",
            "https://api.waterdata.usgs.gov/ogcapi/v1/collections/continuous/items",
        ),
    )
    observation_binding = FactBinding(
        fact_group="modern_observation_values",
        facts=("source.observation.modern_values_qualifiers_and_timestamps",),
        source_id="usgs_nwis",
        acquisition_id=observation_request.acquisition_id,
    )
    source = legacy.source_records[0]
    prior = next((item for item in source.acquisitions if item.acquisition_id == acquisition.acquisition_id), None)
    acquisitions = source.acquisitions
    if prior is not None:
        instants = tuple(
            value
            for value in (
                prior.retrieved_at_start,
                prior.retrieved_at_end,
                acquisition.retrieved_at_start,
                acquisition.retrieved_at_end,
            )
            if value is not None
        )
        acquisition = acquisition.model_copy(
            update={
                "description": "Selected original station and modern metadata responses from one acquisition campaign",
                "requested_from": tuple(dict.fromkeys(prior.requested_from + acquisition.requested_from)),
                "recording_ids": prior.recording_ids + acquisition.recording_ids,
                "retrieved_at_start": min(instants),
                "retrieved_at_end": max(instants),
            }
        )
        acquisitions = tuple(item for item in acquisitions if item.acquisition_id != acquisition.acquisition_id)
    source = source.model_copy(
        update={
            "acquisitions": acquisitions + (acquisition, observation_request),
            "evidence": source.evidence
            + tuple(
                EvidenceReference(
                    evidence_id=item.recording_id,
                    description="Exact modern metadata response compressed losslessly",
                    recording=item,
                )
                for item in recordings
            ),
        }
    )
    modern_facts = (
        "source.product.modern_parameter_statistic_computation_codes",
        "source.station_product.modern_series_availability",
        "source.series.modern_identity_description_and_utc_ranges",
    )
    binding = FactBinding(
        fact_group="modern_series_metadata",
        facts=modern_facts,
        source_id="usgs_nwis",
        acquisition_id=acquisition.acquisition_id,
    )
    provenance = legacy.model_copy(
        update={
            "source_records": (source,),
            "fact_universe": legacy.fact_universe + modern_facts + observation_binding.facts,
            "fact_bindings": legacy.fact_bindings + (binding, observation_binding),
        }
    )
    if native_provenance is not None:
        canonical = set(CATALOGUE_FACT_UNIVERSE)
        payload = provenance.model_dump()
        payload["fact_universe"] = tuple(fact for fact in provenance.fact_universe if fact not in canonical)
        payload["fact_bindings"] = tuple(
            binding for binding in provenance.fact_bindings if not canonical.intersection(binding.facts)
        )
        provenance = AcquisitionProvenance.model_validate(payload)
    station_facts = (
        ("source.station.modern_monitoring_locations",)
        if "source.station.modern_monitoring_locations" in provenance.fact_universe
        else tuple(fact for fact in provenance.fact_universe if fact.startswith("source.station.selected_input_"))
        or ("source.station.nwis_identity_location_datum",)
    )
    return complete_transformed_fact_universe(
        provenance,
        CATALOGUE_FACT_UNIVERSE,
        transformation=Transformation(
            name="USGS selected station inputs and modern series metadata to canonical catalogue carriers",
            external_inputs=tuple(
                ExternalFactReference(source_id="usgs_nwis", fact=fact)
                for fact in ("source.provider.usgs_agency_identity", *station_facts, *modern_facts)
            ),
        ),
    )


# Existing acquisition facts materialised in the retained native table.
# This declares derived-input support, not preservation of original responses.
NATIVE_TABLE_ACQUISITION_IDS = (
    "usgs-station-inventory-2026-10-31-01",
    "usgs-station-inventory-2026-10-31-02",
    "usgs-station-supplement-2026-10-31-01",
    "national_site_campaign_2026_08_02",
)


# Authored catalogue, physical-fact and support declarations selected at build time.
CATALOGUE_BUILD_DECLARATIONS = (
    ("maintenance/catalogue/usgs_nwis/station_metadata.json", None),
    ("maintenance/catalogue/usgs_nwis/selected-acquisitions.json", None),
    ("maintenance/catalogue/usgs_nwis/retention.json", None),
    ("src/rivretrieve/_internal/providers/usgs_nwis/catalogue_series.py", "retain_source_descriptions"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/origins.py", "build_modern_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/origins.py", "selected_native_provenance"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/origins.py", "station_metadata_supporting_inputs"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/generate_catalogue.py", "build_modern_catalogue"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/station_metadata.py", "project_modern_station_metadata"),
    ("src/rivretrieve/_internal/assembly.py", "assemble"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/config.py", "config"),
    ("src/rivretrieve/_internal/providers/usgs_nwis/catalogue_series.py", "modern_source_descriptions"),
)


CATALOGUE_SUPPORTING_INPUTS = {
    "source.usgs.sitefile_altitude_definition": (
        "maintenance/catalogue/station_metadata/sources/usgs_nwis/nwis-sitefile-manual/body",
        "maintenance/catalogue/station_metadata/sources/usgs_nwis/nwis-sitefile-manual/receipt.json",
    ),
    "source.usgs.sitefile_altitude_datum_definition": (
        "maintenance/catalogue/station_metadata/sources/usgs_nwis/nwis-sitefile-manual/body",
        "maintenance/catalogue/station_metadata/sources/usgs_nwis/nwis-sitefile-manual/receipt.json",
    ),
    "source.usgs.sitefile_drainage_area_definitions": (
        "maintenance/catalogue/station_metadata/sources/usgs_nwis/nwis-sitefile-manual/body",
        "maintenance/catalogue/station_metadata/sources/usgs_nwis/nwis-sitefile-manual/receipt.json",
    ),
    _OGC_SCHEMA_FACT: (
        "maintenance/catalogue/station_metadata/sources/usgs_nwis/ogc-monitoring-locations-schema/body",
        "maintenance/catalogue/station_metadata/sources/usgs_nwis/ogc-monitoring-locations-schema/receipt.json",
    ),
    _OGC_MIGRATION_FACT: (
        "maintenance/catalogue/station_metadata/sources/usgs_nwis/ogc-migration-guide/body",
        "maintenance/catalogue/station_metadata/sources/usgs_nwis/ogc-migration-guide/receipt.json",
    ),
}


def selected_native_acquisition_ids(provenance: AcquisitionProvenance) -> tuple[str, ...]:
    """Select original events represented by the adopted modern station table."""
    facts = set(selected_role_inputs(provenance, "modern_monitoring_locations"))
    return tuple(
        dict.fromkeys(
            binding.acquisition_id
            for binding in provenance.fact_bindings
            if facts.intersection(binding.facts) and binding.acquisition_id is not None
        )
    )


def station_metadata_supporting_inputs(provenance: AcquisitionProvenance) -> dict[str, tuple[str, ...]]:
    """Select adopted legacy claims and baseline support for the declared source roles."""
    supporting: dict[str, tuple[str, ...]] = dict(CATALOGUE_SUPPORTING_INPUTS)
    if "selected.modern_monitoring_locations" in provenance.fact_universe:
        for fact in selected_role_inputs(provenance, "legacy_series_claims"):
            supporting[fact] = ("maintenance/catalogue/usgs_nwis/legacy-native.parquet",)
        supporting["source.station.baseline_identity"] = (
            "maintenance/catalogue/usgs_nwis/baseline-monitoring-locations.json",
            "maintenance/catalogue/usgs_nwis/baseline/recovery.receipt.json",
        )
        return supporting
    for binding in provenance.fact_bindings:
        if binding.acquisition_id == "national_site_campaign_2026_08_02":
            for fact in binding.facts:
                if fact.startswith("source.station.selected_input_"):
                    supporting[fact] = ("tests/test_data/usgs_nwis_historical/native.parquet",)
    return supporting
