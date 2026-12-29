"""Israel Water Authority (``il_iwa``) catalogue origins and provenance declarations.

Coordinate conversion: ``hydro_station`` publishes projected grid coordinates
``נ.צ. X (רוחב)`` and ``נ.צ. Y (רוחב)`` without explicitly naming a CRS in its
CKAN schema. Reprojecting all 458 populated coordinate pairs with ``pyproj``
under Israel's statutory national grid — Israeli Transverse Mercator / New
Israel Grid (``EPSG:2039``) — places every station cleanly inside Israel
(``34.4008..35.7910 °E``, ``29.5262..33.2831 °N``, 0 outliers; Keziv Bridge
``2105`` at ``X=210315, Y=772922`` maps to ``35.107 °E, 33.051 °N``), whereas
Israel's legacy ICS grid differs by ~50 km east and ~500 km north. Following
``fi_syke``'s documentation precedent for an unstated national grid and
``si_arso``'s ``PyprojCrsConversion`` + ``ConstantCrsConversion`` pattern, the
458 reprojected stations publish ``crs="EPSG:4326"`` while station ``17141``
(missing native coordinates) keeps ``latitude=None``, ``longitude=None``, and
``crs="unknown"``.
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
    PyprojCrsConversion,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

_ITM_TO_WGS84 = PyprojCrsConversion(
    ConversionName("itm_epsg2039_to_wgs84"),
    source_crs="EPSG:2039",
    target_crs="EPSG:4326",
    x_column=NativeColumn("itm_x"),
    y_column=NativeColumn("itm_y"),
    require_complete_pair=True,
    strict_numeric=True,
)
_ITM_CRS = ConstantCrsConversion(
    ConversionName("itm_epsg2039_to_wgs84_crs"),
    crs="EPSG:4326",
    coordinate_columns=(NativeColumn("itm_x"), NativeColumn("itm_y")),
    on_missing="unknown",
    require_complete_pair=True,
    strict_numeric=True,
)


STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("itm_y"), _ITM_TO_WGS84),
    "longitude": Field(NativeColumn("itm_x"), _ITM_TO_WGS84),
    "crs": Field(NativeColumn("itm_x"), _ITM_CRS),
}

STATION_METADATA_NOTICE = (
    "Station metadata from the Hydrological Service of the Government Authority for Water and Sewage "
    "(Israel Water Authority), published on Israel's National Open Data Portal (https://data.gov.il). "
    "The station registry package (hydro_station) declares Creative Commons Attribution (cc-by), while "
    "the observation packages (level_discharge, hidrograph, maxdischarge_yearlyvolume) declare other-open "
    "under the Data.Gov.il Open Data License (updated 30/08/2025), which permits commercial and non-commercial "
    "reuse, distribution, and derivatives with mandatory source attribution (ציון מקור המידע). Core "
    "station_name uses the Hebrew station name (שם עברית) and core drainage_area_km2 uses catchment area "
    "in km² (שטח היקוות (קמ''ר)), preserving undocumented values 99999 at karst-spring headwater gauges "
    "30110 (Banyas) and 30131 (Dan) and 0 at gauge 23103 (Haro'a) verbatim. Core water_body_name and "
    "elevation_m remain null because hydro_station publishes no individual watercourse or station elevation "
    "field; main-stream drainage basin (תחום התנקזות של נחל ראשי) is exposed as an extra column alongside "
    "English station name (שם אנגלית), establishment date (תאריך הקמה), artificial-disturbance indicator "
    "(שטח משותף, flagging 15 stations with at least 20% artificial catchment disturbance), station group "
    "identifier (מספר קבוצה), and current operational status (סטטוס תחנה נוכחי). Operational status reflects "
    "the 18 December 2026 snapshot (resource last modified 1 December 2026), is informational only, and may "
    "since have changed. Source strings and absence states remain unchanged."
)

_HYDRO_STATION_PACKAGE_URL = "https://data.gov.il/api/3/action/package_show?id=hydro_station"

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "שם עברית",
        "String",
        core_column="station_name",
        source_scope="hydro_station",
        source_facts=("source.station.hydro_station_registry",),
    ),
    StationMetadataField(
        "שטח היקוות (קמ''ר)",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="hydro_station",
        source_facts=("source.station.hydro_station_registry",),
        support_facts=("source.station.hydro_station_registry",),
    ),
    StationMetadataField(
        "תחום התנקזות של נחל ראשי",
        "String",
        source_scope="hydro_station",
        source_facts=("source.station.hydro_station_registry",),
    ),
    StationMetadataField(
        "שם אנגלית",
        "String",
        source_scope="hydro_station",
        source_facts=("source.station.hydro_station_registry",),
    ),
    StationMetadataField(
        "תאריך הקמה",
        "String",
        source_scope="hydro_station",
        source_facts=("source.station.hydro_station_registry",),
    ),
    StationMetadataField(
        "שטח משותף",
        "String",
        source_scope="hydro_station",
        source_facts=("source.station.hydro_station_registry",),
        support_facts=("source.product.ckan_packages",),
        description=(
            "Indicator ('כן' = yes, 'לא' = no) flagging a drainage-basin area with at least 20% "
            "artificial disturbance (such as a reservoir or diversion), per hydro_station resource notes."
        ),
        reference_url=_HYDRO_STATION_PACKAGE_URL,
    ),
    StationMetadataField(
        "מספר קבוצה",
        "String",
        source_scope="hydro_station",
        source_facts=("source.station.hydro_station_registry",),
    ),
    StationMetadataField(
        "סטטוס תחנה נוכחי",
        "String",
        source_scope="hydro_station",
        source_facts=("source.station.hydro_station_registry",),
        support_facts=("source.product.ckan_packages",),
        description=(
            "Current operational status of the station ('פעילה' = active, 'לא פעילה' = inactive). "
            "Informational only; reflects the 18 December 2026 snapshot (resource modified 1 December 2026) "
            "and may since have changed."
        ),
        reference_url=_HYDRO_STATION_PACKAGE_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "il-iwa-hydro-station-2026-12-18",
    "il-iwa-level-discharge-2026-12-18",
    "il-iwa-hidrograph-2026-12-18",
    "il-iwa-maxdischarge-2026-12-17",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.hydro_station_registry",
        "source.station.itm_coordinates",
    ),
    "product": (
        "source.product.ckan_packages",
        "source.product.series_meaning_witnesses",
    ),
    "station_product": (
        "source.station.hydro_station_registry",
        "source.station_product.level_discharge_membership",
        "source.station_product.hidrograph_membership",
        "source.station_product.maxdischarge_membership",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Government Authority for Water and Sewage — Hydrological Service (Israel Water Authority)",
    operator="data.gov.il (Israel National Digital Agency CKAN portal)",
    evidence_description="Selected official Israel Water Authority CKAN DataStore catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=("source.provider.terms", "source.provider.citation"),
    required_statements=(
        StatementRequirement("terms", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    forbidden_statement_kinds=("license",),
    carrier_transformation_name="Israel Water Authority source facts to canonical {carrier}",
    terms_transformation_name="Selected hydro_station CC BY and Data.Gov.il Open Data License terms and attribution",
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
    """Bind selected official Israel Water Authority evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "ANNOTATION_SCHEMAS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "UNIT_CODE_DEFINITIONS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "build_source_descriptions"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
