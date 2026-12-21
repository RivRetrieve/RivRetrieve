"""Iceland IMO WISKI Web X (``is_imo``) catalogue origins and provenance declarations.

All 67 public river stations (``external_web_visible == true``, excluding non-river
``V459`` Kleifarvatn and ``V416`` Jökulsárlón II) carry native decimal geographic
coordinates (``station_latitude``, ``station_longitude``) in ``EPSG:4326``,
explicitly declared in ``config/config.json`` (``"key": "EPSG:4326"``,
``"Lat/Long (EPSG:4326)"``). No coordinate reprojection is required.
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
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

CRS_EVIDENCE_URL = "https://vedurstofa.wiskiweb.kisters.cloud/config/config.json"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue("is_imo")),
    "station_id": Field(NativeColumn("station_no")),
    "latitude": Field(NativeColumn("station_latitude")),
    "longitude": Field(NativeColumn("station_longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_EVIDENCE_URL)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from the Icelandic Meteorological Office (Veðurstofa Íslands, IMO) "
    "KISTERS WISKI Web X surface-water filter catalogues "
    "(https://vedurstofa.wiskiweb.kisters.cloud/internet/filters/surface_water_{discharge,level,temperature}.parquet) "
    "and portal configuration (https://vedurstofa.wiskiweb.kisters.cloud/config/config.json). "
    "Open data from IMO is released under Creative Commons Attribution 4.0 International (CC BY 4.0) "
    "in accordance with Icelandic Act No. 45/2018 with required attribution to the Icelandic Meteorological Office, "
    "dataset name, licence terms, and modification notice. One public station (V77, Héraðsvötn, Grundarstokkur) "
    "is co-owned by Vegagerðin og Veðurstofa Íslands and managed by IMO. "
    "Only public rows (external_web_visible == true) are retained; non-river water bodies V459 (Lake Kleifarvatn) "
    "and V416 (Jökulsárlón II glacial lagoon) are excluded, while IMO's 6 site-level discharge entries (vhm*) "
    "remain distinct station_no identities alongside V* gauges. "
    "RivRetrieve selected station_name and water_body_name (river, with IMO's '---' placeholder on V486, V574, "
    "and V633 normalized to null during native.parquet materialization). "
    "Drainage area (catchment_size) is withheld in v1 because IMO's structured column contains confirmed upstream "
    "copy-paste/forward-fill errors across >=12 stations contradicting IMO's own station_remark descriptions plus "
    "0.0 sentinels. Elevation (station_elevation) is withheld in v1 because no unit or vertical datum is published "
    "and 0.0 is used as a missing sentinel on inland gauges. Source names and remaining absence states stay unchanged."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "station_name",
        "String",
        core_column="station_name",
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
    ),
    StationMetadataField(
        "river",
        "String",
        core_column="water_body_name",
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = ("is-imo-filter-catalogues-2026-12-19",)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.filter_catalogues",
        "source.station.epsg4326_crs",
    ),
    "product": (
        "source.product.wiski_series",
        "source.series.fields",
        "source.series.temporal_semantics",
        "source.series.quality_codes",
    ),
    "station_product": (
        "source.station.filter_catalogues",
        "source.product.wiski_series",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id="is_imo",
    issuer="Icelandic Meteorological Office (Veðurstofa Íslands)",
    operator="Veðurstofa Íslands / vedurstofa.wiskiweb.kisters.cloud",
    evidence_description=(
        "Selected official IMO WISKI Web X surface-water filter Parquets, config.json, "
        "qualities.parquet, and Step 3 Zarr .zattrs / historical chunk witnesses"
    ),
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.provider.license",
        "source.provider.citation",
        "source.provider.terms",
        "source.series.fields",
        "source.series.temporal_semantics",
        "source.series.quality_codes",
    ),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("citation", require_fact=True),
        StatementRequirement("terms", require_fact=True),
    ),
    carrier_transformation_name=(
        "IMO WISKI Web X filter catalogues and Step 3 Zarr evidence to canonical {carrier} "
        "with UTC time_zone and explicit variant separation"
    ),
    terms_transformation_name=(
        "Selected IMO config/config.json CC BY 4.0 licence, attribution instruction, and Act No. 45/2018 terms"
    ),
    provider_transformation_name="RivRetrieve is_imo identity and offline catalogue capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official IMO WISKI Web X evidence and derived native table to catalogue facts."""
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
    ("maintenance/catalogue/is_imo/official/selection.json", None),
    ("maintenance/catalogue/is_imo/station_metadata.json", None),
    ("src/rivretrieve/_internal/providers/is_imo/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/is_imo/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/is_imo/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/is_imo/annotations.py", "IS_IMO_QUALITY_SCHEMA"),
    ("src/rivretrieve/_internal/providers/is_imo/annotations.py", "QUALITY_CODE_BY_KEY"),
    ("src/rivretrieve/_internal/providers/is_imo/series.py", "PRODUCT_SPECS"),
    ("src/rivretrieve/_internal/providers/is_imo/series.py", "catalogue_product_rows"),
    ("src/rivretrieve/_internal/providers/is_imo/series.py", "describe_catalogue_series"),
    ("src/rivretrieve/_internal/providers/is_imo/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/is_imo/generate_catalogue.py", "read_catalogue_sources"),
)
