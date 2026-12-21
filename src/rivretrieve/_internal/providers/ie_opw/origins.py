"""Ireland OPW (`ie_opw`) source declarations for offline river station discovery.

All retained stations carry decimal WGS84 coordinates in ``stations.json``
verified equal to ``https://waterlevel.ie/geojson/`` which explicitly declares
``EPSG:4326``. No coordinate transformation is required beyond ``FloatConversion``.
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
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    FloatConversion,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import QuantityParseRule, StationMetadataField

_CRS_EVIDENCE = Evidence("https://waterlevel.ie/geojson/")

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue("ie_opw")),
    "station_id": Field(NativeColumn("station_no")),
    "latitude": Field(NativeColumn("station_latitude"), FloatConversion()),
    "longitude": Field(NativeColumn("station_longitude"), FloatConversion()),
    "crs": Documented(DocumentedValue("EPSG:4326"), _CRS_EVIDENCE),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Ireland's Office of Public Works (OPW) Hydro-Data "
    "registry (https://waterlevel.ie/hydro-data/data/internet/stations/stations.json): "
    "station name (`station_name`), waterbody (`WTO_OBJECT`), catchment size "
    "(`CATCHMENT_SIZE` in inline km² units), and curated classification, basin, "
    "and staff-gauge datum fields. Core elevation is absent (`station_elevation` "
    "is blank across river stations and `station_gauge_datum` is staff-gauge zero height "
    "above Ordnance Datum kept as an extra column). Contains Irish Public Sector "
    "Information licensed under a Creative Commons Attribution 4.0 International "
    "(CC BY 4.0) licence (source http://waterlevel.ie/hydro-data/ - provided by "
    "the Office of Public Works.)."
)

_WL_COLLECTION_URL = "https://waterlevel.ie/hydro-data/html/wldatacollection.html"

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "station_name",
        "String",
        core_column="station_name",
        source_scope="hydro_stations",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "WTO_OBJECT",
        "String",
        core_column="water_body_name",
        source_scope="hydro_stations",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "CATCHMENT_SIZE",
        "String",
        core_column="drainage_area_km2",
        source_unit="km²",
        parse_rule=QuantityParseRule(inline_suffix="km²"),
        source_scope="hydro_stations",
        source_facts=("source.station.registry",),
        support_facts=("source.station.catchment_size_unit",),
    ),
    StationMetadataField(
        "Stn_Class",
        "String",
        source_scope="hydro_stations",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "station_status",
        "String",
        source_scope="hydro_stations",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "RBD",
        "String",
        source_scope="hydro_stations",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "catchment_name",
        "String",
        source_scope="hydro_stations",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "FFWS",
        "String",
        source_scope="hydro_stations",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "station_gauge_datum",
        "Float64",
        source_scope="hydro_stations",
        source_facts=("source.station.registry",),
        description=(
            "Staff-gauge zero level referenced to Ordnance Datum "
            "(not ground elevation; datum name recorded in station_gauge_datum_unit)."
        ),
        reference_url=_WL_COLLECTION_URL,
    ),
    StationMetadataField(
        "station_gauge_datum_unit",
        "String",
        source_scope="hydro_stations",
        source_facts=("source.station.registry",),
        description="Ordnance Datum reference label for station_gauge_datum (such as Malin Head OSGM15 or Poolbeg).",
        reference_url=_WL_COLLECTION_URL,
    ),
)

_CATALOGUE_SOURCE_FACTS = {
    "station": ("source.station.registry", "source.station.geojson_crs"),
    "product": (
        "source.station_product.associations",
        "source.series.fields",
        "source.product.unit_definitions",
        "source.series.temporal_semantics",
        "source.series.stage_vertical_reference",
    ),
    "station_product": (
        "source.station_product.associations",
        "source.station_product.year_json_q_census",
        "source.station_product.year_json_s_census",
        "source.station_product.year_json_twater_census",
        "source.station_product.complete_zip_census",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id="ie_opw",
    issuer="Office of Public Works (OPW)",
    evidence_description="Selected OPW Hydro-Data catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.catchment_size_unit",
        "source.provider.terms",
        "source.provider.attribution",
        "source.series.annotations",
    ),
    carrier_transformation_name="OPW Hydro-Data source facts to canonical {carrier}",
    terms_transformation_name="Selected OPW CC BY 4.0 terms and attribution",
    terms_source_facts=("source.provider.terms", "source.provider.attribution"),
    provider_transformation_name="RivRetrieve ie_opw identity and live observation capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind Office of Public Works originals and derived native table to catalogue facts."""
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


NATIVE_TABLE_ACQUISITION_IDS = ("opw-hydro-stations-json", "opw-geojson-root")
CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}
CATALOGUE_BUILD_DECLARATIONS = (
    ("maintenance/catalogue/ie_opw/official/selection.json", None),
    ("maintenance/catalogue/ie_opw/station_metadata.json", None),
    ("src/rivretrieve/_internal/providers/ie_opw/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/ie_opw/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    ("src/rivretrieve/_internal/providers/ie_opw/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    ("src/rivretrieve/_internal/providers/ie_opw/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/ie_opw/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/ie_opw/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/ie_opw/annotations.py", "IE_OPW_SERIES_SCHEMA"),
    ("src/rivretrieve/_internal/providers/ie_opw/annotations.py", "IE_OPW_DAILY_STAGE_SCHEMA"),
    ("src/rivretrieve/_internal/providers/ie_opw/series.py", "PRODUCT_SPECS"),
    ("src/rivretrieve/_internal/providers/ie_opw/series.py", "catalogue_product_rows"),
    ("src/rivretrieve/_internal/providers/ie_opw/series.py", "describe_associations"),
    ("src/rivretrieve/_internal/providers/ie_opw/generate_catalogue.py", "read_catalogue_sources"),
)
