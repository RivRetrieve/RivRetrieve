"""Environment Agency Hydrology API (``uk_ea``) catalogue origins and provenance declarations.

Stations come from one retained full station listing
(``/hydrology/id/stations.json``). Each station's own embedded ``measures`` give
its station-product associations; the retained measure inventories give the
published fields that classify each embedded measure.

``lat`` and ``long`` are published without a defined reference system: the
Hydrology API reference gives "No definition found" for ``lat``, ``long``,
``easting`` and ``northing``. Coordinates are therefore carried as published
with ``crs = "unknown"``. Agreement checks against British National Grid and
NRFA positions are supporting research context only and certify no CRS.
"""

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
    Evidence,
    Field,
    NativeColumn,
    NotPublished,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import CoreMetadataTarget, StationMetadataField

from .plugin import PROVIDER_ID

REFERENCE_URL = "https://environment.data.gov.uk/hydrology/doc/reference"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("notation")),
    "latitude": Field(NativeColumn("lat")),
    "longitude": Field(NativeColumn("long")),
    "crs": NotPublished(Evidence(REFERENCE_URL)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from the Environment Agency Hydrology API station listing "
    "(https://environment.data.gov.uk/hydrology/id/stations.json), published under the "
    "Open Government Licence v3 (OGL 3). Station name is the station label and water-body "
    "name is riverName, each only where a station publishes exactly one; every published value "
    "is kept in the label and riverName columns. Drainage area is catchmentArea, which the "
    "Hydrology API reference defines in km2. No elevation is published for these stations. "
    "status, statusReason and dataQualityMessage describe each station as listed on "
    "19 December 2026 and may since have changed. Source names and absence remain unchanged."
)

_LISTING_SCOPE = "hydrology_station_listing"
_AS_LISTED = "As listed on 19 December 2026; may since have changed."


def _listed(
    source_field: str,
    dtype: str,
    description: str,
    *,
    core_column: CoreMetadataTarget | None = None,
    source_unit: str | None = None,
    support_fact: str = "source.station.metadata_definitions",
) -> StationMetadataField:
    return StationMetadataField(
        source_field,
        dtype,
        core_column=core_column,
        source_unit=source_unit,
        source_scope=_LISTING_SCOPE,
        source_facts=("source.station.listing",),
        support_facts=(support_fact,),
        description=description,
        reference_url=REFERENCE_URL,
    )


#: A field that any catalogue station publishes more than once is a list at every station.
STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    _listed("label", "List(String)", "Published name or names of the station.", core_column="station_name"),
    _listed(
        "riverName",
        "List(String)",
        "Name or names of the river, or other water body, associated with the station.",
        core_column="water_body_name",
    ),
    _listed(
        "catchmentArea",
        "Float64",
        "Area of the catchment related to this sampling point.",
        core_column="drainage_area_km2",
        source_unit="km2",
        support_fact="source.station.catchment_area_definition",
    ),
    _listed("dateOpened", "Date", "Date on which the station opened."),
    _listed("dateClosed", "List(Date)", "Date or dates on which the station closed."),
    _listed(
        "stationGuid",
        "List(String)",
        "Station unique identifier; may differ from station_id where the identifier was ambiguous.",
    ),
    _listed("wiskiID", "List(String)", "Identifier for the station in the WISKI hydrology dataset."),
    _listed(
        "stationReference",
        "String",
        "Identifier for the telemetry feed used by the Environment Agency's National Flood Forecasting System.",
    ),
    _listed("RLOIid", "List(String)", "Identifier for the station, as used by River Levels On the Internet."),
    _listed("nrfaStationID", "String", "ID of the corresponding station in the National River Flow Archive (NRFA)."),
    _listed(
        "colocatedStation",
        "List(String)",
        "Identifiers of stations at the same location, in the same form as station_id. The agency publishes "
        "web links; RivRetrieve gives the identifier of each linked station, which may be outside this catalogue.",
    ),
    _listed(
        "status",
        "List(String)",
        f"Labels indicating whether the station is active, suspended or closed. {_AS_LISTED}",
    ),
    _listed(
        "statusReason",
        "String",
        f"Some explanation of the status, or change in status, of the station. {_AS_LISTED}",
    ),
    _listed(
        "dataQualityMessage",
        "String",
        f"Some explanation of the data quality statement of the station. {_AS_LISTED}",
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = ("uk-ea-stations-listing-full", "uk-ea-measure-inventories-2026-12-19")

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.listing",
        "source.station.crs_not_published",
    ),
    "product": (
        "source.product.measure_inventories",
        "source.series.field_definitions",
        "source.series.recorded_in_gmt",
        "source.series.dataset_gmt_note",
        "source.series.water_day",
    ),
    "station_product": (
        "source.station.listing",
        "source.product.measure_inventories",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Environment Agency",
    operator="Environment Agency / environment.data.gov.uk",
    evidence_description=(
        "Selected Environment Agency Hydrology API station listing, measure inventories and reference, "
        "with the Hydrology Open Data water-day and GMT statements"
    ),
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.catchment_area_definition",
        "source.station.metadata_definitions",
        "source.series.field_definitions",
        "source.series.recorded_in_gmt",
        "source.series.dataset_gmt_note",
        "source.series.water_day",
        "source.provider.license",
        "source.provider.citation",
    ),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    carrier_transformation_name=(
        "Environment Agency Hydrology API listing and measure inventories to canonical {carrier} "
        "with published unit, period, statistic, GMT time zone and water day; availability remains unknown"
    ),
    terms_transformation_name="Selected Environment Agency OGL 3 licence name and data.gov.uk attribution statement",
    provider_transformation_name=f"RivRetrieve {PROVIDER_ID} identity and offline catalogue capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected Hydrology API evidence and the derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_FACTS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "UK_EA_READINGS_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
