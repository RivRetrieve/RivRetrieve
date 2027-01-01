"""Germany (Schleswig-Holstein) LfU SH Pegel open data (``de_sh``) catalogue origins and provenance.

Coordinate CRS: the retained CKAN DCAT-AP.de package search
(``de-sh-ckan-lfu-pegel-all``) publishes RFC 7946 GeoJSON ``Point`` coordinates
in ``extras.spatial`` alongside OGC GeoSPARQL ``POINT(lon lat)^^geo:wktLiteral``
statements in ``extras.original_rdf`` (WGS84 / ``EPSG:4326``). One stage-only
station (``114511`` *Bottschlotter See*) publishes ``(0.0, 0.0)`` in
``extras.spatial`` and has no entry in the 2020 ``llur`` snapshot; those Null
Island sentinel coordinates are masked to ``null`` in ``native.parquet`` (while
preserving ``latitude_raw`` / ``longitude_raw`` for lineage) so all 514
stations remain discoverable without Gulf-of-Guinea coordinates.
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
    ConstantCrsConversion,
    ConversionName,
    Field,
    NativeColumn,
    NullableFloatConversion,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

CKAN_PEGEL_SEARCH_URL = (
    "https://opendata.schleswig-holstein.de/api/3/action/package_search?fq=organization:lfu+AND+tags:Pegel&rows=1000"
)
LLUR_STAMMDATEN_SCHEMA_URL = (
    "https://opendata.schleswig-holstein.de/dataset/a78f23ef-7180-4274-96a3-b32150359035/"
    "resource/40cfad89-b3cc-4d6c-9b6d-465c271366cb/download/pegel-stammdaten.json"
)

_LAT_COL = NativeColumn("latitude")
_LON_COL = NativeColumn("longitude")

CRS_CONVERSION = ConstantCrsConversion(
    ConversionName("de_sh_crs_epsg4326"),
    crs="EPSG:4326",
    coordinate_columns=(_LON_COL, _LAT_COL),
    on_missing="unknown",
    require_complete_pair=True,
)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(_LAT_COL, NullableFloatConversion()),
    "longitude": Field(_LON_COL, NullableFloatConversion()),
    "crs": Field(_LAT_COL, CRS_CONVERSION),
}

STATION_METADATA_NOTICE = (
    "Station metadata combines two Schleswig-Holstein open-data publications under separate "
    "licences: primary station listings from Landesamt für Umwelt des Landes Schleswig-Holstein "
    "(LfU SH) CKAN Pegel datasets (CC BY 4.0, attribution 'LfU-SH', covering all 514 retained "
    "stations) and a partial historical supplement from predecessor LLUR pegel-stammdaten "
    "(dl-by-de/2.0, attribution 'LLUR-SH', frozen 2020-01-22, matching 465/514 stations; "
    "49 stations are absent from the 2020 supplement, tracked via source_scopes). "
    "Metadata-only filtering excludes only stations explicitly tagged 'Nordsee' (103) or "
    "'Salzwasserbiotop Beltringharde' (3), so the 514 retained gauges include inland rivers, "
    "canals, Binnenpegel drainage, estuarine river gauges, inland lakes, and coastal lagoons "
    "without a 'Nordsee' tag; verbatim station_name and water_body_name are preserved for "
    "downstream filtering. Gauge-zero height pnp (Pegelnullpunkt) is exposed verbatim as an "
    "extra column rather than core elevation_m because pegel-stammdaten.json publishes neither "
    "unit nor vertical datum (NHN vs. NN) and includes 0.0 values on 136 stations. Missing "
    "coordinate sentinel (0.0, 0.0) on station 114511 (Bottschlotter See) is masked to null "
    "in stations.parquet."
)

CKAN_LFU_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "station_name",
        "String",
        core_column="station_name",
        source_scope="ckan_lfu",
        source_facts=("source.station.ckan_lfu_pegel",),
    ),
    StationMetadataField(
        "water_body_name",
        "String",
        core_column="water_body_name",
        source_scope="ckan_lfu",
        source_facts=("source.station.ckan_lfu_pegel",),
    ),
    StationMetadataField(
        "betriebsstatus",
        "String",
        source_scope="ckan_lfu",
        source_facts=("source.station.ckan_lfu_pegel",),
    ),
    StationMetadataField(
        "contact_name",
        "String",
        source_scope="ckan_lfu",
        source_facts=("source.station.ckan_lfu_pegel",),
    ),
)

LLUR_STAMMDATEN_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "einzugsgebiet",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km²",
        source_scope="llur_stammdaten",
        source_facts=("source.station.llur_stammdaten",),
        support_facts=("source.station.llur_einzugsgebiet_unit",),
        description="Catchment area in square kilometres (German: Größe des Einzugsgebiets in km²).",
        reference_url=LLUR_STAMMDATEN_SCHEMA_URL,
    ),
    StationMetadataField(
        "gewaesserfolge",
        "String",
        source_scope="llur_stammdaten",
        source_facts=("source.station.llur_stammdaten",),
        description="Hydrographic river-chain hierarchy (German: Gewässerfolge); not populated for all stations.",
        reference_url=LLUR_STAMMDATEN_SCHEMA_URL,
    ),
    StationMetadataField(
        "stillgelegtAm",
        "Date",
        source_scope="llur_stammdaten",
        source_facts=("source.station.llur_stammdaten",),
        description="Decommissioning date in ISO 8601 (German: Datum der Stilllegung).",
        reference_url=LLUR_STAMMDATEN_SCHEMA_URL,
    ),
    StationMetadataField(
        "pnp",
        "Float64",
        source_scope="llur_stammdaten",
        source_facts=("source.station.llur_stammdaten",),
        description=(
            "Gauge-zero height (German: Höhe des Pegelnullpunkt); kept verbatim as an extra column "
            "because pegel-stammdaten.json states neither unit nor vertical datum and includes 0.0 values."
        ),
        reference_url=LLUR_STAMMDATEN_SCHEMA_URL,
    ),
    StationMetadataField(
        "pnp_gueltig_ab",
        "Date",
        source_scope="llur_stammdaten",
        source_facts=("source.station.llur_stammdaten",),
        description="Validity start date of the recorded gauge-zero height in ISO 8601 (German: Gültigkeit des Pegelnullpunkts).",
        reference_url=LLUR_STAMMDATEN_SCHEMA_URL,
    ),
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    *CKAN_LFU_METADATA_FIELDS,
    *LLUR_STAMMDATEN_METADATA_FIELDS,
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "de-sh-catalogue-ckan-2026-12-31",
    "de-sh-catalogue-llur-2026-12-31",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.ckan_lfu_pegel",
        "source.station.llur_stammdaten",
    ),
    "product": (
        "source.product.ckan_pegel_listings",
        "source.product.frictionless_schemas",
    ),
    "station_product": (
        "source.station.ckan_lfu_pegel",
        "source.station_product.ckan_membership",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer=(
        "Landesamt für Umwelt des Landes Schleswig-Holstein (LfU) / "
        "Vorgänger Landesamt für Landwirtschaft, Umwelt und ländliche Räume (LLUR)"
    ),
    evidence_description="Selected official Schleswig-Holstein Open Data recording from {source_url}",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.llur_einzugsgebiet_unit",
        "source.provider.terms_lfu_cc_by_4",
        "source.provider.terms_llur_dl_by_de_2",
    ),
    terms_source_facts=(
        "source.provider.terms_lfu_cc_by_4",
        "source.provider.terms_llur_dl_by_de_2",
    ),
    required_statements=(StatementRequirement("terms", require_fact=True),),
    forbidden_statement_kinds=("license", "citation"),
    carrier_transformation_name=(
        "Schleswig-Holstein LfU CKAN, LLUR, and Frictionless schema source facts to canonical {carrier}; "
        "response-discovered valueType stream cadence and station availability remain unestablished offline"
    ),
    terms_transformation_name=(
        "Selected LfU SH (CC BY 4.0) and predecessor LLUR (dl-by-de/2.0) dual-licence terms and attribution notices"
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
    """Bind selected official LfU SH / LLUR evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_CATALOGUE_ORIGINS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "DE_SH_ABFLUSS_OBSERVATION_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "DE_SH_WASSERSTAND_OBSERVATION_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "placeholder_physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "describe_catalogue_placeholders"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py", "project_station_metadata"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
