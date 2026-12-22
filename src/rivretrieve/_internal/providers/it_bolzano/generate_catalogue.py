"""Offline catalogue transformations for South Tyrol (``it_bolzano``).

Combines the 52 active river-gauging (``*PG``) stations from the provincial
``v1/stations`` GeoJSON endpoint with the 3 retired ``*PG`` stations
(``22330PG``, ``36750PG``, ``91850PG``) from the official CC0 WFS
``p_bz-Hydrology:GaugingStations`` layer (reprojected from ``EPSG:25832`` to
``EPSG:4326`` via ``pyproj``).

Station-product associations cover every verified ``(station, sensor)`` pair
across ``{Q, W, WT}`` that actually serves observations on ``v1/timeseries``:
all pairs listed in ``v1/sensors`` plus every unlisted pair confirmed non-empty
by a retained census witness capture. Every remaining unlisted pair across the
``55 x 3 = 165`` grid must be accounted for by a retained empty census witness
capture so zero hardcoded station-product lists are required.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import cast

import polars as pl
from pyproj import Transformer

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    RecordingReference,
    RetainedInputReceipt,
    verified_source_terms,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
)
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.it_bolzano.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)
from rivretrieve._internal.providers.it_bolzano.series import (
    IN_SCOPE_SENSOR_CODES,
    PRODUCT_SPECS,
    SPECS_BY_SENSOR_CODE,
    physical_facts,
    source_description,
    validate_station_id,
)

PROVIDER_ID = ProviderId("it_bolzano")
PROVIDER_NAME = "Provincia Autonoma di Bolzano – Alto Adige (South Tyrol Hydrographic Office)"

_AVAILABILITY_REASONS: dict[str, str] = {
    "v1_sensors": "Listed in v1/sensors for an active *PG gauging station and served via v1/timeseries",
    "ts_witness_active_hidden": (
        "Active *PG gauging station serving observations on v1/timeseries (verified by retained witness; "
        "omitted from v1/sensors listing)"
    ),
    "ts_witness_retired": (
        "Retired *PG gauging station from WFS p_bz-Hydrology:GaugingStations serving historical observations "
        "on v1/timeseries (verified by retained witness)"
    ),
}

_PG_CODE_RE = re.compile(r"^\d{5}PG$")
_TRANSFORMER_25832_TO_4326 = Transformer.from_crs("EPSG:25832", "EPSG:4326", always_xy=True)

# South Tyrol bounding box sanity check (WGS84 decimal degrees).
_LAT_BOUNDS = (46.0, 47.2)
_LON_BOUNDS = (10.2, 12.6)

# Active v1/stations LONG/LAT match EPSG:25832 -> EPSG:4326 within rounding noise (~1e-6 deg).
_MAX_COORD_DELTA_DEG = 1e-4

STATION_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "source_register": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "epsg25832_easting": pl.Float64,
        "epsg25832_northing": pl.Float64,
        # Verbatim v1/stations fields (populated for active stations, null for retired).
        "SCODE": pl.String,
        "NAME_I": pl.String,
        "NAME_D": pl.String,
        "NAME_L": pl.String,
        "NAME_E": pl.String,
        "ALT": pl.Float64,
        # Verbatim WFS GaugingStations fields (populated for retired-only stations, null for active).
        "CODE": pl.String,
        "NAME_IT": pl.String,
        "NAME_DE": pl.String,
        "NAME_LD": pl.String,
        "NAME_EN": pl.String,
        "ELEVATION": pl.Float64,
        # Derived verified station-product availability (from v1/sensors + retained census witnesses).
        "q_source": pl.String,
        "w_source": pl.String,
        "wt_source": pl.String,
    }
)
STAMPED_STATION_SCHEMA = pl.Schema({**STATION_SOURCE_SCHEMA, "retrieved_at": pl.Datetime("us", "UTC")})

_SOURCE_COL_FOR_SENSOR = {"Q": "q_source", "W": "w_source", "WT": "wt_source"}

_ALLOWED_SUPPORTING_KINDS = frozenset(
    {
        "stations_epsg4326",
        "sensor_type_json",
        "ckan_misure",
        "ckan_stazioni",
        "datigov_misure",
        "api_doc_de_pdf",
        "api_doc_it_pdf",
        "supporting",
    }
)


@dataclass(frozen=True)
class GeneratedItBolzanoCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions
    station_metadata: pl.DataFrame | None = None


def _require_finite_float(raw: object, *, label: str, station_id: str) -> float:
    if not isinstance(raw, (int, float)) or isinstance(raw, bool):
        raise FatalContractError(f"it_bolzano station {station_id} has non-numeric {label}: {raw!r}")
    value = float(raw)
    if not math.isfinite(value):
        raise FatalContractError(f"it_bolzano station {station_id} has non-finite {label}: {raw!r}")
    return value


def _check_wgs84(lat: float, lon: float, *, station_id: str) -> None:
    if not (_LAT_BOUNDS[0] <= lat <= _LAT_BOUNDS[1]) or not (_LON_BOUNDS[0] <= lon <= _LON_BOUNDS[1]):
        raise FatalContractError(
            f"it_bolzano station {station_id} coordinates ({lat}, {lon}) outside South Tyrol bounds"
        )


def _opt_str(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise FatalContractError(f"Expected string or null metadata field, got {type(value).__name__}")
    return value


def _parse_point_coords(geometry: object, *, label: str, station_id: str) -> tuple[float, float]:
    if not isinstance(geometry, dict):
        raise FatalContractError(f"it_bolzano {label} station {station_id} lacks Point geometry")
    geom = cast("dict[str, object]", geometry)
    if geom.get("type") != "Point":
        raise FatalContractError(f"it_bolzano {label} station {station_id} lacks Point geometry")
    coords = geom.get("coordinates")
    if not isinstance(coords, list) or len(coords) < 2:
        raise FatalContractError(f"it_bolzano {label} station {station_id} has invalid Point coordinates")
    easting = _require_finite_float(coords[0], label="easting", station_id=station_id)
    northing = _require_finite_float(coords[1], label="northing", station_id=station_id)
    return easting, northing


def parse_v1_stations(raw_bytes: bytes) -> dict[str, dict[str, object]]:
    """Extract all active ``*PG`` river-gauging stations from ``v1/stations`` GeoJSON."""
    doc = json.loads(raw_bytes)
    if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection" or not isinstance(doc.get("features"), list):
        raise FatalContractError("it_bolzano v1/stations payload is not a GeoJSON FeatureCollection")

    stations: dict[str, dict[str, object]] = {}
    for feature in doc["features"]:
        props = feature.get("properties") if isinstance(feature, dict) else None
        if not isinstance(props, dict):
            raise FatalContractError("it_bolzano v1/stations feature lacks properties object")
        raw_code = str(props.get("SCODE") or "").strip()
        if not raw_code.endswith("PG"):
            continue
        station_id = validate_station_id(raw_code)
        if station_id in stations:
            raise FatalContractError(f"Duplicate *PG station_id {station_id!r} in v1/stations")

        easting, northing = _parse_point_coords(feature.get("geometry"), label="v1/stations", station_id=station_id)
        lat = _require_finite_float(props.get("LAT"), label="LAT", station_id=station_id)
        lon = _require_finite_float(props.get("LONG"), label="LONG", station_id=station_id)
        _check_wgs84(lat, lon, station_id=station_id)

        proj_lon, proj_lat = _TRANSFORMER_25832_TO_4326.transform(easting, northing)
        if max(abs(proj_lat - lat), abs(proj_lon - lon)) > _MAX_COORD_DELTA_DEG:
            raise FatalContractError(
                f"it_bolzano station {station_id} LONG/LAT ({lon}, {lat}) disagrees with "
                f"EPSG:25832 reprojection ({proj_lon}, {proj_lat})"
            )

        name_i = _opt_str(props.get("NAME_I"))
        if not name_i or not name_i.strip():
            raise FatalContractError(f"it_bolzano active station {station_id} is missing NAME_I")
        raw_alt = props.get("ALT")
        alt = None if raw_alt is None else _require_finite_float(raw_alt, label="ALT", station_id=station_id)

        stations[station_id] = {
            "station_id": station_id,
            "source_register": "v1_stations",
            "latitude": lat,
            "longitude": lon,
            "epsg25832_easting": easting,
            "epsg25832_northing": northing,
            "SCODE": raw_code,
            "NAME_I": name_i,
            "NAME_D": _opt_str(props.get("NAME_D")),
            "NAME_L": _opt_str(props.get("NAME_L")),
            "NAME_E": _opt_str(props.get("NAME_E")),
            "ALT": alt,
            "CODE": None,
            "NAME_IT": None,
            "NAME_DE": None,
            "NAME_LD": None,
            "NAME_EN": None,
            "ELEVATION": None,
        }

    if not stations:
        raise FatalContractError("it_bolzano v1/stations contains no *PG gauging stations")
    return stations


def parse_wfs_gauging_stations(raw_bytes: bytes) -> dict[str, dict[str, object]]:
    """Extract all ``p_bz-Hydrology:GaugingStations`` WFS features (EPSG:25832)."""
    doc = json.loads(raw_bytes)
    if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection" or not isinstance(doc.get("features"), list):
        raise FatalContractError("it_bolzano WFS GaugingStations payload is not a GeoJSON FeatureCollection")

    crs_name = (doc.get("crs") or {}).get("properties", {}).get("name", "") if isinstance(doc.get("crs"), dict) else ""
    if "25832" not in str(crs_name):
        raise FatalContractError(f"Expected EPSG:25832 CRS on WFS GaugingStations, got {crs_name!r}")

    stations: dict[str, dict[str, object]] = {}
    for feature in doc["features"]:
        props = feature.get("properties") if isinstance(feature, dict) else None
        if not isinstance(props, dict):
            raise FatalContractError("it_bolzano WFS feature lacks properties object")
        ftype = props.get("TYPE")
        if ftype != "Hydro-WaterCourses":
            raise FatalContractError(f"Unexpected WFS GaugingStations feature TYPE={ftype!r}")
        raw_code = str(props.get("CODE") or "").strip()
        if not _PG_CODE_RE.match(raw_code):
            raise FatalContractError(f"Unexpected WFS GaugingStations CODE={raw_code!r}")
        station_id = validate_station_id(raw_code)
        if station_id in stations:
            raise FatalContractError(f"Duplicate station_id {station_id!r} in WFS GaugingStations")

        easting, northing = _parse_point_coords(feature.get("geometry"), label="WFS", station_id=station_id)
        lon, lat = _TRANSFORMER_25832_TO_4326.transform(easting, northing)
        _check_wgs84(lat, lon, station_id=station_id)

        name_it = _opt_str(props.get("NAME_IT"))
        if not name_it or not name_it.strip():
            raise FatalContractError(f"it_bolzano WFS station {station_id} is missing NAME_IT")
        raw_elev = props.get("ELEVATION")
        elevation = (
            None if raw_elev is None else _require_finite_float(raw_elev, label="ELEVATION", station_id=station_id)
        )

        stations[station_id] = {
            "station_id": station_id,
            "source_register": "wfs_gauging_stations",
            "latitude": round(float(lat), 8),
            "longitude": round(float(lon), 8),
            "epsg25832_easting": easting,
            "epsg25832_northing": northing,
            "SCODE": None,
            "NAME_I": None,
            "NAME_D": None,
            "NAME_L": None,
            "NAME_E": None,
            "ALT": None,
            "CODE": raw_code,
            "NAME_IT": name_it,
            "NAME_DE": _opt_str(props.get("NAME_DE")),
            "NAME_LD": _opt_str(props.get("NAME_LD")),
            "NAME_EN": _opt_str(props.get("NAME_EN")),
            "ELEVATION": elevation,
        }

    if not stations:
        raise FatalContractError("it_bolzano WFS GaugingStations contains no features")
    return stations


def parse_v1_sensors(raw_bytes: bytes, *, active_station_ids: set[str]) -> set[tuple[str, str]]:
    """Extract verified ``(station_id, sensor_code)`` pairs for active ``*PG`` stations in ``{Q, W, WT}``."""
    doc = json.loads(raw_bytes)
    if not isinstance(doc, list):
        raise FatalContractError("it_bolzano v1/sensors payload is not a JSON array")

    pairs: set[tuple[str, str]] = set()
    for entry in doc:
        if not isinstance(entry, dict):
            raise FatalContractError("it_bolzano v1/sensors item must be an object")
        scode = str(entry.get("SCODE") or "").strip()
        sensor_type = str(entry.get("TYPE") or "").strip()
        if scode not in active_station_ids or sensor_type not in IN_SCOPE_SENSOR_CODES:
            continue
        spec = SPECS_BY_SENSOR_CODE[sensor_type]
        unit = entry.get("UNIT")
        if unit != spec.source_unit:
            raise FatalContractError(
                f"it_bolzano v1/sensors {scode}/{sensor_type} has unexpected UNIT={unit!r} (expected {spec.source_unit!r})"
            )
        pairs.add((scode, sensor_type))
    if not pairs:
        raise FatalContractError("it_bolzano v1/sensors contains no in-scope *PG sensor pairs")
    return pairs


def _parse_witness_target(source_url: str) -> tuple[str, str]:
    query = source_url.split("?", 1)[1].split("#", 1)[0] if "?" in source_url else ""
    params: dict[str, list[str]] = {}
    for pair in query.split("&"):
        if not pair or "=" not in pair:
            continue
        key, val = pair.split("=", 1)
        params.setdefault(key, []).append(val)
    station_list = params.get("station_code")
    sensor_list = params.get("sensor_code")
    if not station_list or not sensor_list or len(station_list) != 1 or len(sensor_list) != 1:
        raise FatalContractError(f"Census witness URL must carry single station_code and sensor_code: {source_url!r}")
    station_id = validate_station_id(station_list[0])
    sensor_code = sensor_list[0].strip()
    if sensor_code not in IN_SCOPE_SENSOR_CODES:
        raise FatalContractError(f"Census witness URL has out-of-scope sensor_code {sensor_code!r}: {source_url!r}")
    return station_id, sensor_code


def _parse_witness_row_count(raw_bytes: bytes, *, source_url: str) -> int:
    doc = json.loads(raw_bytes)
    if not isinstance(doc, list):
        raise FatalContractError(f"Census witness body is not a JSON array: {source_url!r}")
    return len(doc)


def station_native_table(
    v1_stations_bytes: bytes,
    wfs_bytes: bytes,
    v1_sensors_bytes: bytes,
    *,
    witness_non_empty: dict[tuple[str, str], int],
    witness_empty: set[tuple[str, str]],
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the verified 55-station South Tyrol native table with exhaustive ``55 x 3`` coverage."""
    active = parse_v1_stations(v1_stations_bytes)
    wfs = parse_wfs_gauging_stations(wfs_bytes)

    missing_from_wfs = set(active) - set(wfs)
    if missing_from_wfs:
        raise FatalContractError(
            f"Active v1/stations *PG IDs absent from WFS GaugingStations: {sorted(missing_from_wfs)!r}"
        )

    retired_ids = set(wfs) - set(active)
    combined: dict[str, dict[str, object]] = {**active}
    for sid in retired_ids:
        combined[sid] = wfs[sid]

    listed_pairs = parse_v1_sensors(v1_sensors_bytes, active_station_ids=set(active))

    overlap_witness = set(witness_non_empty) & witness_empty
    if overlap_witness:
        raise FatalContractError(
            f"Pairs marked both non-empty and empty in census witnesses: {sorted(overlap_witness)!r}"
        )

    rows: list[dict[str, object]] = []
    for station_id in sorted(combined):
        base = dict(combined[station_id])
        is_retired = station_id in retired_ids
        for sensor_code in ("Q", "W", "WT"):
            pair = (station_id, sensor_code)
            col = _SOURCE_COL_FOR_SENSOR[sensor_code]
            if pair in listed_pairs:
                base[col] = "v1_sensors"
            elif pair in witness_non_empty:
                if witness_non_empty[pair] <= 0:
                    raise FatalContractError(f"Non-empty witness for {pair} has 0 rows")
                base[col] = "ts_witness_retired" if is_retired else "ts_witness_active_hidden"
            elif pair in witness_empty:
                base[col] = None
            else:
                raise FatalContractError(
                    f"Unlisted station-sensor pair {pair} has neither a non-empty nor an empty retained census witness"
                )
        rows.append(base)

    frame = pl.DataFrame(rows, schema=STATION_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def build_products() -> ProductCatalog:
    rows = [
        product_row(str(PROVIDER_ID), spec.product_id, spec.sensor_code, physical_facts(spec)) for spec in PRODUCT_SPECS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_stations(native_table: NativeTable) -> StationCatalog:
    rows = [
        {
            "provider_id": str(PROVIDER_ID),
            "station_id": str(row["station_id"]),
            "latitude": float(row["latitude"]),
            "longitude": float(row["longitude"]),
            "crs": "EPSG:4326",
        }
        for row in native_table.data.iter_rows(named=True)
    ]
    return pl.DataFrame(rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort("station_id")


def build_station_products(native_table: NativeTable, *, checked_on: date) -> StationProductCatalog:
    rows = []
    for row in native_table.data.iter_rows(named=True):
        station_id = str(row["station_id"])
        for spec in PRODUCT_SPECS:
            source_kind = row[_SOURCE_COL_FOR_SENSOR[spec.sensor_code]]
            if source_kind is None:
                continue
            reason = _AVAILABILITY_REASONS.get(str(source_kind))
            if reason is None:
                raise FatalContractError(f"Unknown it_bolzano pair availability source {source_kind!r}")
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": station_id,
                    "product_id": spec.product_id,
                    "availability": "available",
                    "availability_reason": reason,
                    "published_record_start_date": None,
                    "published_record_end_date": None,
                    "last_catalogue_check": checked_on,
                }
            )
    return (
        pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .with_columns(pl.col("availability").cast(AvailabilityDtype))
        .sort(["station_id", "product_id"])
    )


def build_source_descriptions(native_table: NativeTable) -> SourceDescriptions:
    descriptions = tuple(
        source_description(str(row["station_id"]), spec)
        for row in native_table.data.sort("station_id").iter_rows(named=True)
        for spec in PRODUCT_SPECS
        if row[_SOURCE_COL_FOR_SENSOR[spec.sensor_code]] is not None
    )
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=descriptions)


def build_provider_info(catalogue_date: date, provenance: AcquisitionProvenance) -> dict[str, object]:
    terms = verified_source_terms(provenance.source_records)
    return {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": (
            "false: per-station, per-sensor JSON requests on services/meteo/v1/timeseries "
            "(gzipped on the wire; 365-day inclusive local-calendar chunks to stay below the 120,000-row cap)"
        ),
        "catalogue_version": catalogue_date.isoformat(),
        "license": terms.get("license"),
        "citation": terms.get("citation"),
    }


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
    station_metadata: pl.DataFrame | None = None,
) -> GeneratedItBolzanoCatalogue:
    if native_table.data.is_empty():
        raise FatalContractError("it_bolzano native table must not be empty")
    products = build_products()
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)
    station_products = build_station_products(native_table, checked_on=checked_on)
    source_descriptions = build_source_descriptions(native_table)
    provider_info = build_provider_info(checked_on, provenance)

    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )
    return GeneratedItBolzanoCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        station_metadata=station_metadata,
    )


def write_catalogue(
    catalogue: GeneratedItBolzanoCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: tuple[StationMetadataField, ...] = STATION_METADATA_FIELDS,
) -> None:
    """Write all approved packaged catalogue artifacts for ``it_bolzano``."""
    from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
    from rivretrieve._internal.providers.it_bolzano.station_metadata import project_station_metadata

    station_metadata, field_catalog = project_station_metadata(native_table, catalogue.stations)
    publish_catalogue_dir(
        Path(out_dir),
        provider_info=catalogue.provider_info,
        products=catalogue.products,
        stations=catalogue.stations,
        station_products=catalogue.station_products,
        provenance=catalogue.acquisition_provenance,
        origins=(STATION_CATALOGUE_ORIGINS,),
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=metadata_fields,
        station_metadata=station_metadata,
        metadata_field_catalog=field_catalog,
        metadata_implementation=(
            "src/rivretrieve/_internal/providers/it_bolzano/station_metadata.py",
            "project_station_metadata",
        ),
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
    )


def read_original(evidence_root: Path, reference: RecordingReference, *, input_receipt: RetainedInputReceipt) -> bytes:
    """Verify one explicitly selected publisher body before parsing it."""
    from rivretrieve._internal.catalogues.inputs import read_original_recording

    return read_original_recording(evidence_root, reference, input_receipt=input_receipt, label="it_bolzano original")


def _read_selection(evidence_root: Path, selection_path: str, input_receipt: RetainedInputReceipt) -> dict[str, object]:
    from rivretrieve._internal.catalogues.inputs import read_selection_document

    return cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="it_bolzano"),
    )


def _read_selection_and_originals(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = _read_selection(evidence_root, selection_path, input_receipt)
    recordings: list[RecordingReference] = []
    v1_stations_bytes: bytes | None = None
    v1_stations_retrieved_at: datetime | None = None
    wfs_bytes: bytes | None = None
    v1_sensors_bytes: bytes | None = None
    witness_non_empty: dict[tuple[str, str], int] = {}
    witness_empty: set[tuple[str, str]] = set()

    for raw_capture in cast("list[dict[str, object]]", selection["captures"]):
        kind = str(raw_capture["kind"])
        reference = RecordingReference.model_validate(raw_capture["recording"])
        if reference.repository_path != raw_capture["body"]:
            raise FatalContractError(f"it_bolzano selected body disagrees with recording identity for {kind!r}")
        raw = read_original(evidence_root, reference, input_receipt=input_receipt)
        recordings.append(reference)
        if kind == "v1_stations":
            if v1_stations_bytes is not None:
                raise FatalContractError("it_bolzano selection requires exactly one v1_stations capture")
            v1_stations_bytes = raw
            v1_stations_retrieved_at = reference.retrieved_at
        elif kind == "wfs_gauging_stations":
            if wfs_bytes is not None:
                raise FatalContractError("it_bolzano selection requires exactly one wfs_gauging_stations capture")
            wfs_bytes = raw
        elif kind == "v1_sensors":
            if v1_sensors_bytes is not None:
                raise FatalContractError("it_bolzano selection requires exactly one v1_sensors capture")
            v1_sensors_bytes = raw
        elif kind == "census_witness_non_empty":
            pair = _parse_witness_target(reference.source_url)
            count = _parse_witness_row_count(raw, source_url=reference.source_url)
            if count <= 0:
                raise FatalContractError(f"it_bolzano non-empty census witness for {pair} returned 0 rows")
            if pair in witness_non_empty:
                raise FatalContractError(f"Duplicate non-empty census witness for {pair}")
            witness_non_empty[pair] = count
        elif kind == "census_witness_empty":
            pair = _parse_witness_target(reference.source_url)
            count = _parse_witness_row_count(raw, source_url=reference.source_url)
            if count != 0:
                raise FatalContractError(f"it_bolzano empty census witness for {pair} returned {count} rows")
            if pair in witness_empty:
                raise FatalContractError(f"Duplicate empty census witness for {pair}")
            witness_empty.add(pair)
        elif kind not in _ALLOWED_SUPPORTING_KINDS:
            raise FatalContractError(f"Unsupported it_bolzano capture kind {kind!r}")

    if v1_stations_bytes is None or v1_stations_retrieved_at is None or wfs_bytes is None or v1_sensors_bytes is None:
        raise FatalContractError("it_bolzano selection requires v1_stations, wfs_gauging_stations, and v1_sensors")

    reconstructed = station_native_table(
        v1_stations_bytes,
        wfs_bytes,
        v1_sensors_bytes,
        witness_non_empty=witness_non_empty,
        witness_empty=witness_empty,
        retrieved_at=RetrievedAt(v1_stations_retrieved_at),
    )
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Derive verified South Tyrol native station table from selected retained originals."""
    _, _, native_table = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    return native_table


@dataclass(frozen=True)
class CatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> CatalogueSources:
    """Recompute the 55-station South Tyrol native table and provenance from verified retained originals."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.catalogues.native import read_native_table
    from rivretrieve._internal.providers.it_bolzano.origins import build_acquisition_provenance

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}

    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"it_bolzano required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("it_bolzano retained native table differs from selected original reconstruction")

    acquisitions = tuple(
        AcquisitionRecord.model_validate(item) for item in cast("list[object]", selection["publication_acquisitions"])
    )
    source_bindings = tuple(
        FactBinding.model_validate(item) for item in cast("list[object]", selection["source_bindings"])
    )
    statements = tuple(SourceStatement.model_validate(item) for item in cast("list[object]", selection["statements"]))

    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path=native_path,
            revision=cast("str", selection["native_revision"]),
            sha256=native_member.sha256,
            byte_size=native_member.byte_size,
        ),
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )
    verify_provenance_statement_recordings(provenance, evidence_root)
    checked_on = date.fromisoformat(cast("str", selection["checked_on"]))
    return CatalogueSources(native, provenance, checked_on)


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``it_bolzano`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.inputs import guard_catalogue_output_dir
    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/it_bolzano/official/selection.json")
    parser.add_argument("--input-receipt", type=Path, required=True)
    parser.add_argument("--native-only", action="store_true")
    parser.add_argument("--build-inputs", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    evidence_root = args.evidence_root.resolve(strict=True)
    output = guard_catalogue_output_dir(args.out, evidence_root)

    receipt = RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
    if args.native_only:
        native = read_native_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
        write_native_table(native, output / "native.parquet")
        return 0

    if args.build_inputs is None:
        raise FatalContractError("it_bolzano catalogue publication requires explicit --build-inputs")

    sources = read_catalogue_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
    catalogue = build_catalogue(
        sources.native_table,
        STATION_CATALOGUE_ORIGINS,
        checked_on=sources.checked_on,
        provenance=sources.provenance,
    )
    write_catalogue(
        catalogue,
        output,
        build_inputs=CatalogueBuildInputs.model_validate_json(args.build_inputs.read_bytes()),
        native_table=sources.native_table,
        metadata_fields=STATION_METADATA_FIELDS,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
