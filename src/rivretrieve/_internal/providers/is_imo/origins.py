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

from .plugin import PROVIDER_ID

CRS_EVIDENCE_URL = "https://vedurstofa.wiskiweb.kisters.cloud/config/config.json"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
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
    "RivRetrieve exposes station_name and water_body_name (river, preserving IMO's '---' placeholder verbatim on "
    "V486, V574, and V633 alongside 12 source nulls) in core columns, plus curated verbatim extra columns "
    "site_no, site_name, owner, station_type, active, station_created, and station_elevation. "
    "The active status label reflects the 19 December 2026 listing snapshot and may since have changed; it is "
    "informational only. Station elevation (station_elevation) is published without a stated unit or vertical "
    "datum and includes 0.0 values on 8 gauges (including inland sites); it stays an extra column while core "
    "elevation_m and elevation_datum remain null. Drainage area (catchment_size) is withheld because IMO's "
    "structured column contains confirmed upstream copy-paste errors across at least 12 stations contradicting "
    "IMO's own station_remark text plus 0.0 placeholders. Staff manager names (manager) and free-text remarks "
    "(station_remark) are withheld. Source values and absence states stay unchanged."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "station_name",
        "String",
        core_column="station_name",
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
        description="Station name published by IMO.",
        reference_url=CRS_EVIDENCE_URL,
    ),
    StationMetadataField(
        "river",
        "String",
        core_column="water_body_name",
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
        description=(
            "Watercourse name published by IMO; preserves IMO's '---' placeholder verbatim on V486, V574, and V633."
        ),
        reference_url=CRS_EVIDENCE_URL,
    ),
    StationMetadataField(
        "site_no",
        "String",
        core_column=None,
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
        description=None,
        reference_url=None,
    ),
    StationMetadataField(
        "site_name",
        "String",
        core_column=None,
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
        description=None,
        reference_url=None,
    ),
    StationMetadataField(
        "owner",
        "String",
        core_column=None,
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
        description=None,
        reference_url=None,
    ),
    StationMetadataField(
        "station_type",
        "String",
        core_column=None,
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
        description="Station type label published by IMO.",
        reference_url=CRS_EVIDENCE_URL,
    ),
    StationMetadataField(
        "active",
        "String",
        core_column=None,
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
        description=(
            "Operational status label published by IMO ('Í Rekstri' for active stations, '0 mælir' for benchmark "
            "gauges). As listed on 19 December 2026; may since have changed."
        ),
        reference_url=CRS_EVIDENCE_URL,
    ),
    StationMetadataField(
        "station_created",
        "Date",
        core_column=None,
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
        description="Station creation or start date published by IMO.",
        reference_url=CRS_EVIDENCE_URL,
    ),
    StationMetadataField(
        "station_elevation",
        "Float64",
        core_column=None,
        source_scope="wiskiweb_surface_water_filters",
        source_facts=("source.station.filter_catalogues",),
        description=(
            "Station elevation above sea level as published by IMO without a stated unit or vertical datum; "
            "preserves 0.0 values verbatim (including inland gauges)."
        ),
        reference_url=CRS_EVIDENCE_URL,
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
    provider_id=str(PROVIDER_ID),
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
    (f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "IS_IMO_QUALITY_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "QUALITY_CODE_BY_KEY"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_product_rows"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "describe_catalogue_series"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
