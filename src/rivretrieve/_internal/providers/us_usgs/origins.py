"""USGS Water Data provenance : ∅ → OriginDeclarations × AcquisitionProvenance (pure)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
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
    SourceRecord,
    SourceStatement,
    Transformation,
    complete_transformed_fact_universe,
)
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FACT_UNIVERSE
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

_PROVIDER = str(PROVIDER_ID)

STATION_METADATA_NOTICE = (
    "Station metadata from the U.S. Geological Survey (USGS), Water Data for the Nation "
    "monitoring-locations API. USGS-authored or produced data and information are in the U.S. public domain "
    "(https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits); this statement "
    "does not extend to third-party content. RivRetrieve selected the declared source fields from USGS "
    "agency_code records and encoded their values and absence states; source names remain unchanged. "
    "Processing and publication of this projection: RivRetrieve."
)

STATION_CATALOGUE_ORIGINS: dict[str, catalogue_origins.CatalogueOrigin] = {
    "provider_id": catalogue_origins.Authored(catalogue_origins.AuthoredValue(_PROVIDER)),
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

_LICENSE_TEXT = "USGS-authored or produced data and information are considered to be in the U.S. Public Domain."
_CITATION_TEXT = "Example of how to cite USGS Water Data for the Nation in general: U.S. Geological Survey, [2024], USGS Water Data for the Nation: U.S. Geological Survey National Water Information System database, accessed [April 8, 2024], at https://doi.org/10.5066/F7P55KJN."

SELECTED_SOURCE_ROLES = (
    "modern_monitoring_locations",
    "modern_series",
    "retained_historical_metadata",
)


def _support_source_components() -> tuple[
    tuple[AcquisitionRecord, ...],
    tuple[EvidenceReference, ...],
    tuple[SourceStatement, ...],
    tuple[FactBinding, ...],
]:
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
    sitefile_definition = RecordingReference(
        recording_id="usgs_nwis-nwis-sitefile-manual-body",
        repository_path=f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/nwis-sitefile-manual/body",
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
        repository_path=f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/ogc-monitoring-locations-schema/body",
        source_url=_OGC_SCHEMA_URL,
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
        repository_path=f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/ogc-migration-guide/body",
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
    modern_runtime = AcquisitionRecord(
        acquisition_id="modern_observation_request",
        method="runtime_http_request",
        instant_type="runtime",
        description="Modern Water Data daily or continuous retrieval; independent of historical NWIS routes",
        requested_from=(
            "https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items",
            "https://api.waterdata.usgs.gov/ogcapi/v1/collections/continuous/items",
        ),
    )
    acquisitions = (
        licence_terms,
        citation_terms,
        sitefile_definition_capture,
        modern_runtime,
        ogc_schema_capture,
        ogc_migration_capture,
    )
    evidence = (
        EvidenceReference(
            evidence_id=sitefile_definition.recording_id,
            description="USGS site-file metadata definitions",
            recording=sitefile_definition,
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
    )
    statements = (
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
    )
    bindings = (
        FactBinding(
            fact_group="sitefile_metadata_definitions",
            facts=(
                "source.usgs.sitefile_altitude_definition",
                "source.usgs.sitefile_altitude_datum_definition",
                "source.usgs.sitefile_drainage_area_definitions",
            ),
            source_id=_PROVIDER,
            acquisition_id=sitefile_definition_capture.acquisition_id,
        ),
        FactBinding(
            fact_group="ogc_monitoring_locations_schema",
            facts=(_OGC_SCHEMA_FACT,),
            source_id=_PROVIDER,
            acquisition_id=ogc_schema_capture.acquisition_id,
        ),
        FactBinding(
            fact_group="ogc_migration_guide",
            facts=(_OGC_MIGRATION_FACT,),
            source_id=_PROVIDER,
            acquisition_id=ogc_migration_capture.acquisition_id,
        ),
        FactBinding(
            fact_group="license_statement",
            facts=("source.usgs.license_statement",),
            source_id=_PROVIDER,
            acquisition_id=licence_terms.acquisition_id,
        ),
        FactBinding(
            fact_group="citation_statement",
            facts=("source.usgs.citation_statement",),
            source_id=_PROVIDER,
            acquisition_id=citation_terms.acquisition_id,
        ),
        FactBinding(
            fact_group="modern_observation_values",
            facts=("source.observation.modern_values_qualifiers_and_timestamps",),
            source_id=_PROVIDER,
            acquisition_id=modern_runtime.acquisition_id,
        ),
    )
    return acquisitions, evidence, statements, bindings


def default_provider_terms() -> dict[str, str]:
    """Return the verified USGS license and citation statements."""
    return {
        "license": _LICENSE_TEXT,
        "citation": _CITATION_TEXT,
    }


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
            or reference.source_id != _PROVIDER
            or source is None
            or source.transformation is not None
            or source.source_id != _PROVIDER
        ):
            raise ValueError("Selected USGS role must reference its declared direct inputs")
    return tuple(reference.fact for reference in inputs)


def selected_station_metadata_fields(provenance: AcquisitionProvenance) -> tuple[StationMetadataField, ...]:
    """Resolve modern OGC monitoring-locations metadata fields to their adopted source inputs."""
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
    if (
        baseline.method != "repository_recovery"
        or baseline.material is None
        or len(baseline.requested_from) != 1
        or re.fullmatch(r"https://github\.com/RivRetrieve/RivRetrieve/blob/[0-9a-f]{40}/.+", baseline.requested_from[0])
        is None
    ):
        raise ValueError("Baseline identity requires recovered repository material")
    support, support_evidence, statements, base_bindings = _support_source_components()
    bindings: list[FactBinding] = list(base_bindings)
    source = SourceRecord(
        source_id=_PROVIDER,
        issuer="U.S. Geological Survey",
        operator="Water Data for the Nation",
        acquisitions=support + acquisitions,
        evidence=support_evidence
        + tuple(
            EvidenceReference(
                evidence_id=record.recording_id,
                description="Selected original USGS source recording",
                recording=record,
            )
            for record in recordings
        ),
        statements=statements,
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
                    fact_group=f"{role}_input_{index}", facts=(fact,), source_id=_PROVIDER, acquisition_id=event
                )
            )
            inputs.append(ExternalFactReference(source_id=_PROVIDER, fact=fact))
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
                    external_inputs=(ExternalFactReference(source_id=_PROVIDER, fact=f"source.usgs.{kind}_statement"),),
                ),
            )
        )
    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id=_PROVIDER,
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


CATALOGUE_BUILD_DECLARATIONS = (
    (f"maintenance/catalogue/{_PROVIDER}/station_metadata.json", None),
    (f"maintenance/catalogue/{_PROVIDER}/selected-acquisitions.json", None),
    (f"maintenance/catalogue/{_PROVIDER}/retention.json", None),
    (f"src/rivretrieve/_internal/providers/{_PROVIDER}/catalogue_series.py", "retain_source_descriptions"),
    (f"src/rivretrieve/_internal/providers/{_PROVIDER}/origins.py", "build_modern_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{_PROVIDER}/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    (f"src/rivretrieve/_internal/providers/{_PROVIDER}/origins.py", "station_metadata_supporting_inputs"),
    (f"src/rivretrieve/_internal/providers/{_PROVIDER}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{_PROVIDER}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{_PROVIDER}/generate_catalogue.py", "build_modern_catalogue"),
    (f"src/rivretrieve/_internal/providers/{_PROVIDER}/station_metadata.py", "project_modern_station_metadata"),
    ("src/rivretrieve/_internal/assembly.py", "assemble"),
    (f"src/rivretrieve/_internal/providers/{_PROVIDER}/config.py", "config"),
    (f"src/rivretrieve/_internal/providers/{_PROVIDER}/catalogue_series.py", "modern_source_descriptions"),
)

CATALOGUE_SUPPORTING_INPUTS = {
    "source.usgs.sitefile_altitude_definition": (
        f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/nwis-sitefile-manual/body",
        f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/nwis-sitefile-manual/receipt.json",
    ),
    "source.usgs.sitefile_altitude_datum_definition": (
        f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/nwis-sitefile-manual/body",
        f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/nwis-sitefile-manual/receipt.json",
    ),
    "source.usgs.sitefile_drainage_area_definitions": (
        f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/nwis-sitefile-manual/body",
        f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/nwis-sitefile-manual/receipt.json",
    ),
    _OGC_SCHEMA_FACT: (
        f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/ogc-monitoring-locations-schema/body",
        f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/ogc-monitoring-locations-schema/receipt.json",
    ),
    _OGC_MIGRATION_FACT: (
        f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/ogc-migration-guide/body",
        f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}/ogc-migration-guide/receipt.json",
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
    """Select adopted baseline and documentation support for the declared source roles."""
    supporting: dict[str, tuple[str, ...]] = dict(CATALOGUE_SUPPORTING_INPUTS)
    if "source.station.baseline_identity" in provenance.fact_universe:
        supporting["source.station.baseline_identity"] = (
            f"maintenance/catalogue/{_PROVIDER}/baseline-monitoring-locations.json",
            f"maintenance/catalogue/{_PROVIDER}/baseline/recovery.receipt.json",
        )
    return supporting
