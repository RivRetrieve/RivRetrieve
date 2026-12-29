"""Sweden SMHI Hydrological Observations (``se_smhi``) catalogue origins and provenance declarations.

Coordinate CRS: all four retained SMHI INSPIRE/ISO 19139 metadata records
(parameters 1, 2, 10, and 4) explicitly declare ``EPSG:4326``. Six inactive
stations carry ``(0.0, 0.0)`` in ``parameter/{id}.json`` where SMHI's own
``corrected-archive/data.csv`` headers emit empty coordinate fields (``;;``);
these are masked to ``null`` in ``native.parquet`` (preserving
``latitude_raw`` / ``longitude_raw`` companions) so all 878 stations remain
discoverable without Gulf-of-Guinea sentinel coordinates.
"""

from __future__ import annotations

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    ExternalFactReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
    Transformation,
)
from rivretrieve._internal.catalogue_origins import (
    Authored,
    AuthoredValue,
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    NativeColumn,
    NullableFloatConversion,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    CanonicalCompletion,
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

VERIFIED_LICENSE = "Creative commons Erkännande 4.0 SE"
CRS_ISO_URL = "https://opendata-catalog.smhi.se/md/ba15aad9-1b42-4224-bec7-428e592bed14"
STATION_DOCS_URL = "https://opendata.smhi.se/hydroobs/resources/station"
HYDROOBS_XSD_URL = "https://opendata.smhi.se/xsd/hydroobs_v1.xsd"
PORTAL_URL = "https://www.smhi.se/data/hitta-data-for-en-plats/ladda-ner-observationer-fran-sjoar-och-vattendrag"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude"), NullableFloatConversion()),
    "longitude": Field(NativeColumn("longitude"), NullableFloatConversion()),
    "crs": Documented(
        DocumentedValue("EPSG:4326"),
        Evidence(CRS_ISO_URL),
    ),
}

STATION_METADATA_NOTICE = (
    "Station metadata from the Swedish Meteorological and Hydrological Institute (SMHI, "
    "https://opendata-download-hydroobs.smhi.se/api/version/1.0/), published under "
    "Creative commons Erkännande 4.0 SE (CC BY 4.0 SE; attribute SMHI and indicate changes). "
    "Combines 878 unique stations across in-scope river parameters 1 (daily discharge), "
    "2 (15-min discharge), 10 (monthly discharge), and 4 (historical 1946-2003 river water "
    "temperature). Parameter 3 (Vattenstånd, 10 large lakes) and snow/ice parameters 5-9 are "
    "excluded. Network classification distinguishes CORE (SMHIs stationsnät, maintained and "
    "quality-checked by SMHI) from ADDITIONAL (Övriga stationer, third-party stations); "
    "owner='-' is preserved verbatim on the 176 historical water-temperature stations where "
    "no owner name is published. catchmentName is Sweden's main river basin "
    "(huvudavrinningsområde), which can differ from the local river at the gauge "
    "(water_body_name remains unmapped), and gauge elevation is not published by SMHI HydroObs "
    "(elevation_m remains unmapped). catchmentSize (mapped to drainage_area_km2 in km²) "
    "preserves SMHI's published numeric values verbatim, including 203 stations with -9999.0 "
    "(SMHI's missing-area sentinel) and 1 station (90050) with 0.0. active reflects SMHI's "
    "station listing as listed on 2026-12-21 and may since have changed. Missing-coordinate "
    "sentinels (0.0, 0.0) on 6 inactive stations are masked to null in stations.parquet, and "
    "empty catchmentName strings are normalized to null."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        source_scope="smhi_hydroobs_parameters",
        source_facts=("source.station.parameter_listings",),
        description="Station name published in SMHI HydroObs parameter listings.",
        reference_url=STATION_DOCS_URL,
    ),
    StationMetadataField(
        "catchmentSize",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="smhi_hydroobs_parameters",
        source_facts=("source.station.parameter_listings",),
        support_facts=("source.station.catchment_size_unit_and_sentinels",),
        description=(
            "Drainage area in km² from SMHI HydroObs parameter listings. Preserves SMHI's "
            "published numeric values verbatim, including 203 stations with -9999.0 (SMHI's "
            "missing-area sentinel) and 1 station (90050) with 0.0."
        ),
        reference_url=PORTAL_URL,
    ),
    StationMetadataField(
        "catchmentName",
        "String",
        source_scope="smhi_hydroobs_parameters",
        source_facts=("source.station.parameter_listings",),
        description=(
            "Main river basin name (huvudavrinningsområde), not necessarily the local river at "
            "the gauge; empty source strings are normalized to null."
        ),
        reference_url=HYDROOBS_XSD_URL,
    ),
    StationMetadataField(
        "catchmentNumber",
        "Int64",
        source_scope="smhi_hydroobs_parameters",
        source_facts=("source.station.parameter_listings",),
        description="SMHI catchment identifier code (huvudavrinningsområdesnummer or coastal basin code).",
        reference_url=HYDROOBS_XSD_URL,
    ),
    StationMetadataField(
        "owner",
        "String",
        source_scope="smhi_hydroobs_parameters",
        source_facts=("source.station.parameter_listings",),
        description=(
            "Station operator or data owner (SMHI, Extern, Extern/SMHI, or '-' verbatim on "
            "176 historical water-temperature stations with unspecified third-party owners)."
        ),
        reference_url=STATION_DOCS_URL,
    ),
    StationMetadataField(
        "measuringStations",
        "String",
        source_scope="smhi_hydroobs_parameters",
        source_facts=("source.station.parameter_listings",),
        description=(
            "SMHI network classification: CORE (SMHIs stationsnät, maintained and quality-checked "
            "by SMHI) or ADDITIONAL (Övriga stationer, third-party agreement stations)."
        ),
        reference_url=STATION_DOCS_URL,
    ),
    StationMetadataField(
        "active",
        "Boolean",
        source_scope="smhi_hydroobs_parameters",
        source_facts=("source.station.parameter_listings",),
        description=(
            "Whether SMHI marks the station as active ('live') in the HydroObs listing. "
            "As listed on 2026-12-21; may since have changed."
        ),
        reference_url=STATION_DOCS_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = ("se-smhi-parameter-listings-2026-12-21",)

_CATALOGUE_SOURCE_FACTS = {
    "station": ("source.station.parameter_listings",),
    "product": (
        "source.product.parameter_listings",
        "source.series.iso_metadata",
        "source.series.hydroobs_docs",
        "source.series.multistation_witnesses",
    ),
    "station_product": (
        "source.station_product.parameter_listings",
        "source.station_product.observation_witnesses",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Swedish Meteorological and Hydrological Institute (SMHI)",
    operator="SMHI Open Data (opendata-download-hydroobs.smhi.se)",
    evidence_description="Selected official SMHI HydroObs source ({source_url})",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.crs_epsg4326",
        "source.station.catchment_size_unit_and_sentinels",
        "source.station.schema_and_docs",
        "source.series.iso_metadata",
        "source.series.hydroobs_docs",
        "source.series.multistation_witnesses",
        "source.provider.license",
        "source.provider.terms",
        "source.provider.datapolicy",
    ),
    required_statements=(StatementRequirement("license", require_fact=True),),
    forbidden_statement_kinds=("citation",),
    pre_carrier_completions=(
        CanonicalCompletion(
            facts=("station.crs",),
            transformation=Transformation(
                name=(
                    "SMHI INSPIRE/ISO 19139 metadata records (parameters 1, 2, 10, 4) declare "
                    "EPSG:4326; 6 inactive (0.0, 0.0) stations masked to null coordinates"
                ),
                external_inputs=(
                    ExternalFactReference(source_id=str(PROVIDER_ID), fact="source.station.crs_epsg4326"),
                    ExternalFactReference(source_id=str(PROVIDER_ID), fact="source.station.parameter_listings"),
                ),
            ),
            fact_group=f"canonical_{PROVIDER_ID}_crs",
        ),
    ),
    carrier_transformation_name="SMHI HydroObs source facts to canonical {carrier}",
    terms_transformation_name=(
        "Creative commons Erkännande 4.0 SE (CC BY 4.0 SE) open licence and SMHI fair-use/caching "
        "guidelines from villkor-for-anvandning and smhis-datapolicy; no fixed citation string"
    ),
    terms_source_facts=("source.provider.license", "source.provider.terms", "source.provider.datapolicy"),
    provider_transformation_name=f"RivRetrieve {PROVIDER_ID} identity and offline discovery capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official SMHI HydroObs evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "product_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_descriptions"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
