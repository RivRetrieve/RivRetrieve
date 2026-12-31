"""Germany (North Rhine-Westphalia) LANUK OpenGeodata (``de_nrw``) catalogue origins and provenance declarations.

Coordinate conversion:
- Primary stations (232 gauges present in ``Hydrologische-Stationen-NRW_EPSG25832_CSV.zip``
  and reconciled with ``_Shape.zip``) publish ETRS89 / UTM zone 32N (``EPSG:25832``)
  coordinates ``KOORDX`` / ``KOORDYY``, reprojected offline via ``pyproj`` to
  ``EPSG:4326`` (verified to 0.0 m against 46/46 matched ``de_niwis`` DENW gauges).
  Rows with broken projected eastings (``KOORDX < 100_000``, such as Shapefile-only
  ``9284500000200`` ``KOORDX=356.537``) are not rescaled and resolve to ``null`` /
  ``crs="unknown"``.
- Post-2024-06-12 stations present in ``hydro/`` ZIPs but absent from the 2024-06-12
  ``hydro/`` station tables (12 gauges) fall back to LANUK's WGS84 station table
  ``OpenHygon-Pegel-Stationen_EPSG4326.txt`` (``EPSG:4326``).
- Archive-only historical stations absent from both station tables (7 gauges) resolve
  to ``latitude=null``, ``longitude=null``, ``crs="unknown"``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from functools import lru_cache

from pyproj import Transformer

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
    ConversionName,
    Field,
    FieldConversion,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

HYDRO_PORTAL_URL = "https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/"
OPENNRW_STAGE_URL = "https://open.nrw/dataset/90dd4fb9-1182-455c-9154-ff465c1fe33d"

_HYDRO_X_COL = NativeColumn("KOORDX")
_HYDRO_Y_COL = NativeColumn("KOORDYY")
_HYGON_LAT_COL = NativeColumn("hygon_latitude")
_HYGON_LON_COL = NativeColumn("hygon_longitude")

# NRW UTM32N bounds guard: rejects unscaled km typos such as KOORDX=356.537.
_MIN_VALID_UTM32_EASTING = 100_000.0
_MIN_VALID_UTM32_NORTHING = 5_000_000.0


@lru_cache(maxsize=1)
def _utm32_to_wgs84() -> Transformer:
    return Transformer.from_crs("EPSG:25832", "EPSG:4326", always_xy=True)


def _finite_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        num = float(value)
        return num if math.isfinite(num) else None
    return None


def _resolve_de_nrw_wgs84(native_row: Mapping[str, object]) -> tuple[float, float] | None:
    x = _finite_float(native_row.get(str(_HYDRO_X_COL)))
    y = _finite_float(native_row.get(str(_HYDRO_Y_COL)))
    if x is not None and y is not None and x >= _MIN_VALID_UTM32_EASTING and y >= _MIN_VALID_UTM32_NORTHING:
        lon, lat = _utm32_to_wgs84().transform(x, y)
        return float(lat), float(lon)
    h_lat = _finite_float(native_row.get(str(_HYGON_LAT_COL)))
    h_lon = _finite_float(native_row.get(str(_HYGON_LON_COL)))
    if h_lat is not None and h_lon is not None:
        return h_lat, h_lon
    return None


class DeNrwMixedCoordinateConversion(FieldConversion):
    """Resolve hydro EPSG:25832 (via pyproj, guarding against unscaled eastings) or OpenHygon WGS84 fallback."""

    __slots__ = ()

    @property
    def name(self) -> ConversionName:
        return ConversionName("de_nrw_mixed_epsg25832_or_hygon_wgs84")

    def _identity_fields(self) -> tuple[tuple[str, object], ...]:
        return (
            ("hydro_x", _HYDRO_X_COL),
            ("hydro_y", _HYDRO_Y_COL),
            ("hygon_lat", _HYGON_LAT_COL),
            ("hygon_lon", _HYGON_LON_COL),
            ("min_utm32_x", _MIN_VALID_UTM32_EASTING),
            ("min_utm32_y", _MIN_VALID_UTM32_NORTHING),
        )

    def apply(
        self,
        canonical_column: str,
        native_column: NativeColumn,
        native_row: Mapping[str, object],
    ) -> object:
        del native_column
        if canonical_column not in {"latitude", "longitude"}:
            raise ValueError(f"{self.name} applies only to latitude or longitude")
        resolved = _resolve_de_nrw_wgs84(native_row)
        if resolved is None:
            return None
        return resolved[0] if canonical_column == "latitude" else resolved[1]


class DeNrwMixedCrsConversion(FieldConversion):
    """Emit ``EPSG:4326`` when ``de_nrw`` coordinates resolve and ``unknown`` on masked or archive-only rows."""

    __slots__ = ()

    @property
    def name(self) -> ConversionName:
        return ConversionName("de_nrw_mixed_crs")

    def _identity_fields(self) -> tuple[tuple[str, object], ...]:
        return (
            ("hydro_x", _HYDRO_X_COL),
            ("hydro_y", _HYDRO_Y_COL),
            ("hygon_lat", _HYGON_LAT_COL),
            ("hygon_lon", _HYGON_LON_COL),
            ("min_utm32_x", _MIN_VALID_UTM32_EASTING),
            ("min_utm32_y", _MIN_VALID_UTM32_NORTHING),
            ("crs", "EPSG:4326"),
            ("on_missing", "unknown"),
        )

    def apply(
        self,
        canonical_column: str,
        native_column: NativeColumn,
        native_row: Mapping[str, object],
    ) -> object:
        del canonical_column, native_column
        return "EPSG:4326" if _resolve_de_nrw_wgs84(native_row) is not None else "unknown"


STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(_HYDRO_Y_COL, DeNrwMixedCoordinateConversion()),
    "longitude": Field(_HYDRO_X_COL, DeNrwMixedCoordinateConversion()),
    "crs": Field(_HYDRO_X_COL, DeNrwMixedCrsConversion()),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen (LANUK NRW, "
    "formerly LANUV NRW prior to 2025-04-01), published on OpenGeodata.NRW under Datenlizenz "
    "Deutschland – Zero – Version 2.0 (dl-de/zero-2-0; GDI-DE ISO 19139 records set quelle=''). "
    "Covers 251 gauges with published CSV members across all 262 hydro/q/ and hydro/w/ decade ZIPs: "
    "232 primary gauges from Hydrologische-Stationen-NRW_EPSG25832_CSV.zip (EPSG:25832 reprojected "
    "to EPSG:4326; 46/46 matched de_niwis DENW gauges agree to 0.0 m), 12 post-2024-06-12 gauges "
    "enriched with WGS84 coordinates and station names from OpenHygon-Pegel-Stationen_EPSG4326.txt, "
    "and 7 archive-only historical gauges with null coordinates (crs='unknown'). 48 listed CSV rows, "
    "the all-NA Emschereinzugsgebiet_NRW spatial-join artifact, and both Shapefile-only rows "
    "(4589000000100 Uchtdorf and 9284500000200 Stadtlohn_Schanzring) have zero hydro/ ZIP members "
    "and are excluded. Core drainage_area_km2 (EZG, km²) and elevation_m (Nullpunkt, m; elevation_datum "
    "is null because per-station DHHN92/DHHN2016 is unpublished) preserve LANUK's numeric values "
    "verbatim, including EZG=0.0 on 3 gauges (Bliesheim2, Hemer_Hüttenspring, Veert), Nullpunkt=0.0 "
    "on 2 gauges (Hemer_Hüttenspring, Langenfeld), and Nullpunkt=9999.9 on 2766424000100 Rehringhausen; "
    "water_body_name is null because neither station table publishes a river-name column."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "station_name",
        "String",
        core_column="station_name",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table", "source.station.hygon_wgs84_fallback"),
        description=(
            "Gauge name from LANUK's Hydrologische-Stationen-NRW CSV (232 gauges), "
            "OpenHygon-Pegel-Stationen_EPSG4326.txt fallback (12 post-2024-06-12 gauges), "
            "or hydro/ archive CSV filename (7 archive-only historical gauges)."
        ),
        reference_url=HYDRO_PORTAL_URL,
    ),
    StationMetadataField(
        "EZG",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        support_facts=("source.station.hydro_table_schema",),
        description=(
            "Catchment area (Einzugsgebiet) in km² from Hydrologische-Stationen-NRW CSV; "
            "published numeric values are preserved verbatim, including 0.0 on 3 gauges "
            "(2745400000100 Bliesheim2, 2764590000200 Hemer_Hüttenspring, 2850000000200 Veert) "
            "where 0.0 acts as an agency placeholder, while NA maps to null."
        ),
        reference_url=HYDRO_PORTAL_URL,
    ),
    StationMetadataField(
        "Nullpunkt",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        datum=None,
        datum_field=None,
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        support_facts=("source.station.hydro_table_schema",),
        description=(
            "Gauge-zero elevation (Pegelnullpunkt) in metres from Hydrologische-Stationen-NRW CSV; "
            "published numeric values are preserved verbatim, including 0.0 on 2 gauges "
            "(2764590000200 Hemer_Hüttenspring, 2721421000100 Langenfeld) and sentinel 9999.9 on "
            "2766424000100 Rehringhausen. Per-station vertical datum (DHHN92 vs. DHHN2016) is unpublished."
        ),
        reference_url=OPENNRW_STAGE_URL,
    ),
    StationMetadataField(
        "Name",
        "String",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        description="NRW catchment polygon name (Einzugsgebiet) from Hydrologische-Stationen-NRW CSV.",
        reference_url=HYDRO_PORTAL_URL,
    ),
    StationMetadataField(
        "Betreiber",
        "String",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        description="Station operator name as published in Hydrologische-Stationen-NRW CSV (older rows still show LANUV).",
        reference_url=HYDRO_PORTAL_URL,
    ),
    StationMetadataField(
        "Datenpfleger",
        "String",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        description="Responsible regional data-stewardship office in Hydrologische-Stationen-NRW CSV.",
        reference_url=HYDRO_PORTAL_URL,
    ),
    StationMetadataField(
        "Zweck",
        "String",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        description="Monitoring network tier (Grundmessnetz, Verdichtungsmessnetz, or Sondermessnetz des Landes).",
        reference_url=HYDRO_PORTAL_URL,
    ),
    StationMetadataField(
        "Meldepegel",
        "String",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        description="Flood-reporting gauge indicator ('ja' or 'nein') in Hydrologische-Stationen-NRW CSV.",
        reference_url=HYDRO_PORTAL_URL,
    ),
    StationMetadataField(
        "Errichtung",
        "Date",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        description="Station establishment date parsed from YYYYMMDD in Hydrologische-Stationen-NRW CSV.",
        reference_url=HYDRO_PORTAL_URL,
    ),
    StationMetadataField(
        "Kommune",
        "String",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        description="Municipality (Kommune) where the gauge is located in Hydrologische-Stationen-NRW CSV.",
        reference_url=HYDRO_PORTAL_URL,
    ),
    StationMetadataField(
        "Kreis",
        "String",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        description="Administrative district (Kreis) in Hydrologische-Stationen-NRW CSV.",
        reference_url=HYDRO_PORTAL_URL,
    ),
    StationMetadataField(
        "GewS",
        "Float64",
        source_scope="nrw_hydro",
        source_facts=("source.station.hydro_table",),
        description=None,
        reference_url=HYDRO_PORTAL_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "de-nrw-access-2026-12-31",
    "de-nrw-catalogue-2026-12-31",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.hydro_table",
        "source.station.crs_etrs89_utm32",
        "source.station.hygon_wgs84_fallback",
    ),
    "product": (
        "source.product.hydro_archive_columns",
        "source.series.meaning_witnesses",
    ),
    "station_product": (
        "source.station.hydro_table",
        "source.station_product.zip_cd_membership",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen (LANUK NRW)",
    operator="Landesbetrieb Information und Technik Nordrhein-Westfalen (IT.NRW) — OpenGeodata.NRW",
    evidence_description="Selected official LANUK NRW / OpenGeodata.NRW recording from {source_url}",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.hydro_table_schema",
        "source.provider.license_dl_de_zero",
    ),
    terms_source_facts=("source.provider.license_dl_de_zero",),
    required_statements=(StatementRequirement("license", require_fact=True),),
    forbidden_statement_kinds=("citation",),
    carrier_transformation_name=(
        "LANUK NRW OpenGeodata source facts to canonical {carrier} with verified Step 3 +01:00 time_zone and stage gauge_zero semantics"
    ),
    terms_transformation_name="Selected LANUK NRW open.nrw / GDI-DE Datenlizenz Deutschland Zero 2.0 licence",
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
    """Bind selected official LANUK NRW evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_product_rows"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "describe_associations"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
