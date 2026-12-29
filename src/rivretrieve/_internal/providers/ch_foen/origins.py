"""Official Swiss catalogue origins and explicitly selected acquisition evidence."""

from datetime import datetime
from pathlib import PurePosixPath

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    EvidenceReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceRecord,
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
from rivretrieve._internal.catalogues.station_metadata import QuantityParseRule, StationMetadataField

from .plugin import PROVIDER_ID

_HYDRODATEN_STATIONS_URL = "https://www.hydrodaten.admin.ch/en/seen-und-fluesse/stations"
_HYDRODATEN_QUESTIONS_URL = "https://www.hydrodaten.admin.ch/en/questions"
_FOEN_API_PRODUCT_URL = "https://data.bafu.admin.ch/dataproduct-water-observations"

STATION_REFERENCE_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "data-name",
        "String",
        core_column="station_name",
        source_scope="station_directory",
        source_facts=("source.station.foen_directory_identity_and_names",),
        description="Station name published in the FOEN hydrodaten.admin.ch station directory.",
        reference_url=_HYDRODATEN_STATIONS_URL,
    ),
    StationMetadataField(
        "data-hydro-body",
        "String",
        core_column="water_body_name",
        source_scope="station_directory",
        source_facts=("source.station.foen_directory_identity_and_names",),
        description="Water body name published in the FOEN hydrodaten.admin.ch station directory.",
        reference_url=_HYDRODATEN_STATIONS_URL,
    ),
    StationMetadataField(
        "Catchment size",
        "String",
        core_column="drainage_area_km2",
        source_unit="km2",
        parse_rule=QuantityParseRule(inline_suffix="km2"),
        source_scope="station_page",
        source_facts=("source.station.foen_reference_altitude_and_catchment",),
        description="Surface catchment area shown on the FOEN station information page (in km2).",
        reference_url=_HYDRODATEN_STATIONS_URL,
    ),
    StationMetadataField(
        "Station altitude",
        "String",
        core_column="elevation_m",
        source_unit="m",
        parse_rule=QuantityParseRule(inline_suffix="m a.s.l."),
        datum="LN02",
        source_scope="station_page",
        source_facts=("source.station.foen_reference_altitude_and_catchment",),
        support_facts=("source.station.foen_altitude_unit_datum_definition",),
        datum_support=("source.station.foen_altitude_unit_datum_definition",),
        description="Station altitude in metres above sea level (Swiss LN02) shown on the FOEN station page.",
        reference_url=_HYDRODATEN_QUESTIONS_URL,
    ),
    StationMetadataField(
        "Mean catchment altitude",
        "String",
        source_unit="m",
        source_scope="station_page",
        source_facts=("source.station.foen_reference_altitude_and_catchment",),
        description="Mean elevation of the station catchment in metres above sea level shown on the FOEN station page.",
        reference_url=_HYDRODATEN_STATIONS_URL,
    ),
    StationMetadataField(
        "Glacial area",
        "String",
        source_unit="%",
        source_scope="station_page",
        source_facts=("source.station.foen_reference_altitude_and_catchment",),
        description="Glacierized share of the station catchment in percent shown on the FOEN station page.",
        reference_url=_HYDRODATEN_STATIONS_URL,
    ),
)

API_STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        source_scope="station_api",
        description="Station name returned by the FOEN Water Observations GraphQL API.",
        reference_url=_FOEN_API_PRODUCT_URL,
    ),
    StationMetadataField(
        "riverName",
        "String",
        core_column="water_body_name",
        source_scope="station_api",
        description="Water body name returned by the FOEN Water Observations GraphQL API.",
        reference_url=_FOEN_API_PRODUCT_URL,
    ),
    StationMetadataField(
        "catchmentName",
        "String",
        source_scope="station_api",
        description="Catchment name returned by the FOEN Water Observations GraphQL API.",
        reference_url=_FOEN_API_PRODUCT_URL,
    ),
    StationMetadataField(
        "status",
        "String",
        source_scope="station_api",
        description="Operational status of the station (Aufgebaut for active, Aufgehoben for decommissioned).",
        reference_url=_FOEN_API_PRODUCT_URL,
    ),
    StationMetadataField(
        "adminName",
        "String",
        source_scope="station_api",
        description="Name of the administrative unit for the station.",
        reference_url=_FOEN_API_PRODUCT_URL,
    ),
    StationMetadataField(
        "adminLevel",
        "String",
        source_scope="station_api",
        description="Administrative level classification for adminName.",
        reference_url=_FOEN_API_PRODUCT_URL,
    ),
    StationMetadataField(
        "coverageFrom",
        "String",
        source_scope="station_api",
        description="Earliest timestamp with available data reported by the FOEN API (ISO-8601 UTC).",
        reference_url=_FOEN_API_PRODUCT_URL,
    ),
    StationMetadataField(
        "coverageTo",
        "String",
        source_scope="station_api",
        description="Latest timestamp with available data reported by the FOEN API (ISO-8601 UTC).",
        reference_url=_FOEN_API_PRODUCT_URL,
    ),
    StationMetadataField(
        "elevation",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="station_api",
        support_facts=("source.station.foen_api_elevation_unit",),
        description="Station elevation in metres above sea level returned by the FOEN Water Observations API (vertical datum unspecified).",
        reference_url=_FOEN_API_PRODUCT_URL,
    ),
)
STATION_METADATA_FIELDS = (*STATION_REFERENCE_METADATA_FIELDS, *API_STATION_METADATA_FIELDS)


STATION_METADATA_NOTICE = (
    "Station metadata is from the Federal Office for the Environment (FOEN). "
    "Source field values remain unchanged. "
    "This metadata projection is produced by RivRetrieve."
)

CRS_EVIDENCE_URL = "https://data.bafu.admin.ch/dataproduct-water-observations"
STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("no")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_EVIDENCE_URL)),
}

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.native_identity",
        "source.station.native_geometry",
        "source.station.documented_crs",
    ),
    "product": ("source.product.native_physics", "source.product.temporal_meaning"),
    "station_product": (
        "source.station.native_identity",
        "source.station_product.source_associations",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Federal Office for the Environment (FOEN)",
    evidence_description="Selected official FOEN catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    required_statements=(StatementRequirement("license", require_fact=True),),
    fact_group_prefix="canonical_foen",
    carrier_transformation_name=(
        "Official FOEN source facts to canonical {carrier} fields; "
        "route-wide temporal fields and sampled record bounds remain unresolved"
    ),
    terms_transformation_name="Selected FOEN terms statements; unestablished licence or citation remains null",
    provider_transformation_name="RivRetrieve Swiss provider identity and catalogue capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official source evidence to the Swiss catalogue.

    Parameters
    ----------
    native_identity
        Identity of the derived native table selected for this build.
    recordings
        Selected original responses and documentation, with their exact identities.
    acquisitions
        Acquisition records claiming the selected recordings, including any page campaigns.
    source_bindings
        Direct ``ch_foen`` bindings for station identity, geometry, CRS, physical facts,
        and source associations. Temporal meaning requires its own source binding.
        Approved station metadata uses its existing source fact names.
    statements
        An exact license statement is required. Citation wording is optional;
        an unestablished citation remains null, without claiming source silence.

    Returns
    -------
    AcquisitionProvenance
        Closed source and canonical fact bindings. This pure operation does not
        verify bytes, select archive members or approve metadata disclosure.

    Raises
    ------
    ValueError
        If required source facts are missing or supplied relations do not close.
    """
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


STATION_DIRECTORY_REFERENCE = RecordingReference(
    recording_id=f"{PROVIDER_ID}-foen-station-directory-body",
    repository_path=f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-station-directory/body",
    source_url="https://www.hydrodaten.admin.ch/en/seen-und-fluesse/stations",
    retrieved_at=datetime.fromisoformat("2026-10-04T10:21:35.238298+00:00"),
    media_type="text/html; charset=utf-8",
    sha256="45236552617612f7f4c29203fcfaa4d5a269ea2a09a016184297059cfe035b11",
)

STATION_DATUM_REFERENCE = RecordingReference(
    recording_id=f"{PROVIDER_ID}-foen-questions-body",
    repository_path=f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-questions/body",
    source_url="https://www.hydrodaten.admin.ch/en/questions",
    retrieved_at=datetime.fromisoformat("2026-10-04T10:20:47.014071+00:00"),
    media_type="text/html; charset=utf-8",
    sha256="08f018954ac867f30c0958cd8993468d7992b3a63d777a530fb390f47b7acd68",
)

STATION_TERMS_REFERENCE = RecordingReference(
    recording_id=f"{PROVIDER_ID}-foen-station-bulk-body",
    repository_path=f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-station-bulk/body",
    source_url="https://data.geo.admin.ch/ch.bafu.hydroweb-messstationen_zustand/data.zip",
    retrieved_at=datetime.fromisoformat("2026-10-04T10:24:03.413551+00:00"),
    media_type="application/octet-stream",
    sha256="8997c6d31e88e962d91de2604555dc04fdd2a8c4e6b0fe22445d113fcf878934",
)

STATION_PAGE_ROOT = f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/station_pages"
STATION_PAGE_MANIFEST_SHA256 = "398ddad76cbccb24c50d3ae6f2112a90c81ef4867146de163ee9fcae1acfdb40"


def with_station_metadata_sources(
    provenance: AcquisitionProvenance, page_recordings: tuple[RecordingReference, ...]
) -> AcquisitionProvenance:
    """Keep direct FOEN metadata acquisitions separate from the historical intermediary."""
    if not page_recordings:
        raise ValueError("FOEN metadata publication requires its selected station page recordings")
    source_id = f"{PROVIDER_ID}.foen_station_reference"
    records = (STATION_DIRECTORY_REFERENCE, STATION_DATUM_REFERENCE, STATION_TERMS_REFERENCE)
    acquisitions = (
        AcquisitionRecord(
            acquisition_id=f"{PROVIDER_ID}-foen-station-directory",
            method="http_request",
            instant_type="retrieval",
            description="Retained direct FOEN station metadata source",
            requested_from=(STATION_DIRECTORY_REFERENCE.source_url,),
            retrieved_at_start=STATION_DIRECTORY_REFERENCE.retrieved_at,
            recording_ids=(STATION_DIRECTORY_REFERENCE.recording_id,),
        ),
        AcquisitionRecord(
            acquisition_id=f"{PROVIDER_ID}-foen-questions",
            method="http_request",
            instant_type="retrieval",
            description="Retained direct FOEN station metadata source",
            requested_from=(STATION_DATUM_REFERENCE.source_url,),
            retrieved_at_start=STATION_DATUM_REFERENCE.retrieved_at,
            recording_ids=(STATION_DATUM_REFERENCE.recording_id,),
        ),
        AcquisitionRecord(
            acquisition_id=f"{PROVIDER_ID}-foen-station-bulk",
            method="http_request",
            instant_type="retrieval",
            description="Retained direct FOEN station metadata source",
            requested_from=(STATION_TERMS_REFERENCE.source_url,),
            retrieved_at_start=STATION_TERMS_REFERENCE.retrieved_at,
            recording_ids=(STATION_TERMS_REFERENCE.recording_id,),
        ),
        AcquisitionRecord(
            acquisition_id="station_reference_pages",
            method="http_campaign",
            instant_type="retrieval_interval",
            description="Directory-linked FOEN station reference page responses; separate from historical intermediary inputs",
            requested_from=tuple(item.source_url for item in page_recordings),
            retrieved_at_start=min(item.retrieved_at for item in page_recordings),
            retrieved_at_end=max(item.retrieved_at for item in page_recordings),
            recording_ids=tuple(item.recording_id for item in page_recordings),
        ),
    )
    source = SourceRecord(
        source_id=source_id,
        issuer="Federal Office for the Environment (FOEN)",
        operator="www.hydrodaten.admin.ch",
        acquisitions=acquisitions,
        evidence=tuple(
            EvidenceReference(
                evidence_id=item.recording_id,
                description="Retained direct FOEN station metadata source",
                recording=item,
            )
            for item in (*records, *page_recordings)
        ),
    )
    bindings = (
        FactBinding(
            fact_group=f"{PROVIDER_ID}-foen-station-directory-body",
            facts=("source.station.foen_directory_identity_and_names",),
            source_id=source_id,
            acquisition_id=f"{PROVIDER_ID}-foen-station-directory",
        ),
        FactBinding(
            fact_group=f"{PROVIDER_ID}-foen-questions-body",
            facts=("source.station.foen_altitude_unit_datum_definition", "source.provider.foen_station_metadata_reuse"),
            source_id=source_id,
            acquisition_id=f"{PROVIDER_ID}-foen-questions",
        ),
        FactBinding(
            fact_group=f"{PROVIDER_ID}-foen-station-bulk-body",
            facts=("source.provider.foen_station_metadata_terms",),
            source_id=source_id,
            acquisition_id=f"{PROVIDER_ID}-foen-station-bulk",
        ),
        FactBinding(
            fact_group="station_reference_pages",
            facts=("source.station.foen_reference_altitude_and_catchment",),
            source_id=source_id,
            acquisition_id="station_reference_pages",
        ),
    )
    return AcquisitionProvenance.model_validate(
        {
            **provenance.model_dump(mode="python"),
            "source_records": (*provenance.source_records, source),
            "fact_bindings": (*provenance.fact_bindings, *bindings),
            "fact_universe": (*provenance.fact_universe, *(fact for binding in bindings for fact in binding.facts)),
        }
    )


def station_metadata_supporting_inputs(provenance: AcquisitionProvenance) -> dict[str, tuple[str, ...]]:
    """Include unchanged per-page receipts beside their selected original bodies."""
    paths: dict[str, tuple[str, ...]] = dict(CATALOGUE_SUPPORTING_INPUTS)
    receipts = tuple(
        str(PurePosixPath(item.recording.repository_path).with_name("receipt.json"))
        for source in provenance.source_records
        if source.source_id == f"{PROVIDER_ID}.foen_station_reference"
        for item in source.evidence
        if item.recording.repository_path.startswith(STATION_PAGE_ROOT + "/")
    )
    fact = "source.station.foen_reference_altitude_and_catchment"
    paths[fact] = (*paths[fact], *receipts)
    return paths


CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {
    "source.station.foen_directory_identity_and_names": (
        f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-station-directory/body",
        f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-station-directory/receipt.json",
    ),
    "source.station.foen_altitude_unit_datum_definition": (
        f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-questions/body",
        f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-questions/receipt.json",
    ),
    "source.provider.foen_station_metadata_reuse": (
        f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-questions/body",
        f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-questions/receipt.json",
    ),
    "source.provider.foen_station_metadata_terms": (
        f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-station-bulk/body",
        f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/foen-station-bulk/receipt.json",
    ),
    "source.station.foen_reference_altitude_and_catchment": (
        f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/station_pages/documents.json",
        f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}/station_pages/acquisition-run.json",
    ),
}


CATALOGUE_BUILD_DECLARATIONS = (
    (f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "with_station_metadata_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/official_series.py", "source_series"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py", "project_official_station_metadata"),
)
