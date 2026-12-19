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
from rivretrieve._internal.catalogues.station_metadata import MetadataField

REFERENCE_URL = "https://environment.data.gov.uk/hydrology/doc/reference"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue("uk_ea")),
    "station_id": Field(NativeColumn("notation")),
    "latitude": Field(NativeColumn("lat")),
    "longitude": Field(NativeColumn("long")),
    "crs": NotPublished(Evidence(REFERENCE_URL)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from the Environment Agency Hydrology API station listing "
    "(https://environment.data.gov.uk/hydrology/id/stations.json), published under the "
    "Open Government Licence v3 (OGL 3). Station name is the station label and water-body "
    "name is riverName. Where a station publishes more than one label or riverName, "
    "RivRetrieve publishes no value for that role rather than choosing, joining or encoding "
    "the published values. Drainage area is catchmentArea, which the Hydrology API reference "
    "defines in km2. No elevation is published for these stations. Source names and absence "
    "remain unchanged."
)

STATION_METADATA_FIELDS: tuple[MetadataField, ...] = (
    MetadataField(
        "station_name",
        "label",
        source_scope="hydrology_station_listing",
        source_facts=("source.station.listing",),
    ),
    MetadataField(
        "water_body_name",
        "riverName",
        source_scope="hydrology_station_listing",
        source_facts=("source.station.listing",),
    ),
    MetadataField(
        "drainage_area",
        "catchmentArea",
        "km2",
        source_scope="hydrology_station_listing",
        source_facts=("source.station.listing",),
        support_facts=("source.station.catchment_area_definition",),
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
    provider_id="uk_ea",
    issuer="Environment Agency",
    operator="Environment Agency / environment.data.gov.uk",
    evidence_description=(
        "Selected Environment Agency Hydrology API station listing, measure inventories and reference, "
        "with the Hydrology Open Data water-day and GMT statements"
    ),
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.catchment_area_definition",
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
    provider_transformation_name="RivRetrieve uk_ea identity and offline catalogue capabilities",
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
    ("maintenance/catalogue/uk_ea/official/selection.json", None),
    ("src/rivretrieve/_internal/providers/uk_ea/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/uk_ea/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/uk_ea/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/uk_ea/station_metadata.py", "project_station_metadata"),
    ("src/rivretrieve/_internal/providers/uk_ea/series.py", "PRODUCT_FACTS"),
    ("src/rivretrieve/_internal/providers/uk_ea/series.py", "physical_facts"),
    ("src/rivretrieve/_internal/providers/uk_ea/annotations.py", "UK_EA_READINGS_SCHEMA"),
    ("src/rivretrieve/_internal/providers/uk_ea/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/uk_ea/generate_catalogue.py", "read_catalogue_sources"),
)
