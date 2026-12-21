"""Offline certified v3 catalogue builder for Italy (Piedmont) ARPA Piemonte MeteoIdro (``it_piemonte``)."""

from __future__ import annotations

import argparse
import calendar
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite
from pathlib import Path
from typing import TYPE_CHECKING, cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    CatalogueBuildInputs,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputReceipt,
    SourceStatement,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    PROVIDER_INFO_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    validate_catalogue,
)
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.it_piemonte.origins import (
    PROVIDER_ID,
    PROVIDER_NAME,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_NOTICE,
)
from rivretrieve._internal.providers.it_piemonte.series import (
    DAILY_SPECS,
    MONTH_FIELDS,
    MONTHLY_ANNUAL_SPECS,
    PRODUCT_SPECS,
    build_source_descriptions,
    id9_to_station_id,
    product_physical_facts,
    validate_station_id,
)

if TYPE_CHECKING:
    from rivretrieve._internal.catalogue_origins import OriginDeclarations

NATIVE_CAPTURE_KINDS: frozenset[str] = frozenset(
    {
        "punti_misura_idro",
        "stazione_idrologica",
        "sensore_idro",
        "tr_sensors",
        "flora_layer0",
        "flora_table2",
    }
)

SUPPORTING_CAPTURE_KINDS: frozenset[str] = frozenset(
    {
        "monthly_station",
        "terms",
        "flora_terms",
        "access_policy",
        "schema",
        "guide",
        "widget",
        "daily_latest",
        "tr_idro_sensors",
        "flora_colmi",
    }
)

FLORA_COORD_TOLERANCE_DEG = 1e-6

NATIVE_STATION_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "source_registry": pl.String,
        "has_datum_shift_note": pl.Boolean,
        "record_start_date": pl.Date,
        "record_end_date": pl.Date,
        "denominazione": pl.String,
        "corso_acqua": pl.String,
        "quota_stazione": pl.Float64,
        "superficie_bacino": pl.Float64,
        "codice_stazione": pl.String,
        "zero_idrometrico": pl.Float64,
        "bacino_idrografico": pl.String,
        "comune": pl.String,
        "codice_istat_comune": pl.String,
        "sigla_prov": pl.String,
        "indirizzo_localita": pl.String,
        "tipo_staz": pl.String,
        "data_inizio_dati": pl.Date,
        "data_fine_dati": pl.Date,
        "note": pl.String,
        "name": pl.String,
        "river": pl.String,
        "quote": pl.Float64,
        "basin_surface": pl.Float64,
        "zero_hydrometric": pl.Float64,
        "basin": pl.String,
        "municipality": pl.String,
        "province": pl.String,
        "province_sign": pl.String,
        "region": pl.String,
        "area": pl.String,
        "locality": pl.String,
        "station_type": pl.String,
        "date_start_publication": pl.String,
        "stazione": pl.String,
        "flora_comune": pl.String,
        "periodo": pl.String,
    }
)

_ASSOCIATION_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "product_id": pl.String,
        "availability": AvailabilityDtype,
        "availability_reason": pl.String,
        "published_record_start_date": pl.Date,
        "published_record_end_date": pl.Date,
    }
)

_DAILY_SPECS_BY_SENSOR = {spec.required_sensor_param: spec for spec in DAILY_SPECS if spec.required_sensor_param}


@dataclass(frozen=True)
class GeneratedItPiemonteCatalogue:
    """In-memory assembled v3 catalogue tables and metadata for ``it_piemonte``."""

    provider_info: dict[str, object]
    products: pl.DataFrame
    stations: pl.DataFrame
    station_products: pl.DataFrame
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions
    station_metadata: pl.DataFrame | None = None


@dataclass(frozen=True)
class CatalogueSources:
    """Verified offline inputs needed to compose the official ``it_piemonte`` catalogue."""

    native_table: NativeTable
    associations: pl.DataFrame
    provenance: AcquisitionProvenance
    checked_on: date


def _opt_str(raw: object, *, label: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise FatalContractError(f"it_piemonte {label} must be a string or null: {raw!r}")
    cleaned = raw.strip()
    return cleaned if cleaned else None


def _opt_float(raw: object, *, label: str) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise FatalContractError(f"it_piemonte {label} must be numeric or null, got bool: {raw!r}")
    if isinstance(raw, (int, float)):
        val = float(raw)
    elif isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return None
        try:
            val = float(stripped)
        except ValueError as exc:
            raise FatalContractError(f"it_piemonte {label} is not a valid float string: {raw!r}") from exc
    else:
        raise FatalContractError(f"it_piemonte {label} must be numeric, numeric string, or null: {raw!r}")
    if not isfinite(val):
        raise FatalContractError(f"it_piemonte {label} is non-finite: {raw!r}")
    return val


def _req_float(raw: object, *, label: str) -> float:
    val = _opt_float(raw, label=label)
    if val is None:
        raise FatalContractError(f"it_piemonte {label} is required and cannot be null")
    return val


def _opt_date(raw: object, *, label: str) -> date | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise FatalContractError(f"it_piemonte {label} must be an ISO date string or null: {raw!r}")
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError as exc:
        raise FatalContractError(f"it_piemonte {label} is not a valid ISO date: {raw!r}") from exc


def _url_tail(raw: object, *, label: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise FatalContractError(f"it_piemonte {label} must be a non-empty URL string: {raw!r}")
    return raw.strip().rstrip("/").rsplit("/", 1)[-1]


def _decode_drf_results(raw: bytes, *, label: str, require_single_page: bool = True) -> list[dict[str, object]]:
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"it_piemonte {label} is not valid UTF-8 JSON") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("results"), list):
        raise FatalContractError(f"it_piemonte {label} lacks DRF 'results' list")
    if require_single_page and doc.get("next") is not None:
        raise FatalContractError(f"it_piemonte {label} is unexpectedly paginated (next={doc.get('next')!r})")
    results = doc["results"]
    if not all(isinstance(item, dict) for item in results):
        raise FatalContractError(f"it_piemonte {label} 'results' entries must be JSON objects")
    return cast("list[dict[str, object]]", results)


def _decode_arcgis_features(raw: bytes, *, label: str) -> tuple[list[dict[str, object]], bool]:
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"it_piemonte {label} is not valid UTF-8 JSON") from exc
    if not isinstance(doc, dict):
        raise FatalContractError(f"it_piemonte {label} must be a JSON object")
    if doc.get("error") is not None:
        raise FatalContractError(f"it_piemonte {label} contains ArcGIS error: {doc['error']!r}")
    features = doc.get("features")
    if not isinstance(features, list) or not all(isinstance(item, dict) for item in features):
        raise FatalContractError(f"it_piemonte {label} lacks 'features' list")
    return cast("list[dict[str, object]]", features), bool(doc.get("exceededTransferLimit") is True)


def _verify_flora_table2(
    table2_pages: Sequence[tuple[int, Sequence[Mapping[str, object]], bool]],
) -> dict[str, list[int]]:
    """Return ``station_id -> sorted list of non-null q_colmo years`` after checking pagination & unique objectids."""
    if not table2_pages:
        raise FatalContractError("it_piemonte selection requires at least one flora_table2 capture")
    ordered = sorted(table2_pages, key=lambda item: item[0])
    if ordered[-1][2]:
        raise FatalContractError("it_piemonte final flora_table2 page reports exceededTransferLimit=True")
    seen_oids: set[int] = set()
    years_by_station: dict[str, set[int]] = defaultdict(set)
    for _, features, _ in ordered:
        for feat in features:
            attrs_raw = feat.get("attributes")
            if not isinstance(attrs_raw, Mapping):
                raise FatalContractError("it_piemonte flora_table2 feature lacks 'attributes'")
            attrs = cast("Mapping[str, object]", attrs_raw)
            oid = attrs.get("objectid")
            if type(oid) is not int or oid in seen_oids:
                raise FatalContractError(f"it_piemonte flora_table2 has invalid or duplicate objectid: {oid!r}")
            seen_oids.add(oid)
            codtot = attrs.get("codtot")
            if not isinstance(codtot, str):
                raise FatalContractError(f"it_piemonte flora_table2 row has invalid codtot: {codtot!r}")
            station_id = id9_to_station_id(codtot)
            anno_raw = attrs.get("anno")
            if isinstance(anno_raw, bool) or not isinstance(anno_raw, (int, float)) or anno_raw != int(anno_raw):
                raise FatalContractError(f"it_piemonte flora_table2 row has invalid anno: {anno_raw!r}")
            year = int(anno_raw)
            q_colmo = _opt_float(attrs.get("q_colmo"), label="flora.q_colmo")
            if q_colmo is not None:
                years_by_station[station_id].add(year)
    return {pid: sorted(years) for pid, years in years_by_station.items()}


def _build_native_rows(
    pm_rows: Sequence[Mapping[str, object]],
    stz_rows: Sequence[Mapping[str, object]],
    sens_rows: Sequence[Mapping[str, object]],
    tr_geojson: Mapping[str, object],
    flora_layer0_features: Sequence[Mapping[str, object]],
    flora_years_by_station: Mapping[str, Sequence[int]],
) -> tuple[
    list[dict[str, object]],
    dict[str, dict[str, tuple[date, date]]],
    set[str],
]:
    """Assemble deterministic 144-station native rows plus daily-sensor and realtime presence maps."""
    from pyproj import Transformer

    stz_by_pid: dict[str, list[Mapping[str, object]]] = defaultdict(list)
    stz_url_to_pid: dict[str, str] = {}
    for row in stz_rows:
        pid = validate_station_id(_url_tail(row.get("fk_id_punto_misura_idro"), label="stazione.fk"))
        stz_by_pid[pid].append(row)
        stz_url_to_pid[_url_tail(row.get("url"), label="stazione.url")] = pid
    for eras in stz_by_pid.values():
        eras.sort(key=lambda r: (str(r.get("data_inizio") or ""), str(r.get("data_fine") or "")))

    sensor_spans: dict[str, dict[str, tuple[date, date]]] = defaultdict(dict)
    datum_shift_from_sensor: set[str] = set()
    for row in sens_rows:
        stz_key = _url_tail(row.get("fk_id_stazione_idrologica"), label="sensore.fk")
        pid = stz_url_to_pid.get(stz_key)
        if pid is None:
            raise FatalContractError(f"it_piemonte sensore_idro references unknown stazione_idrologica {stz_key!r}")
        param = _opt_str(row.get("id_parametro"), label="sensore.id_parametro")
        if param is None:
            raise FatalContractError(f"it_piemonte sensore_idro lacks id_parametro for {pid!r}")
        d_start = _opt_date(row.get("data_inizio"), label="sensore.data_inizio")
        d_end = _opt_date(row.get("data_fine"), label="sensore.data_fine")
        if d_start is None or d_end is None:
            raise FatalContractError(f"it_piemonte sensore_idro lacks dates for {pid!r}/{param!r}")
        if param in sensor_spans[pid]:
            prev_s, prev_e = sensor_spans[pid][param]
            sensor_spans[pid][param] = (min(prev_s, d_start), max(prev_e, d_end))
        else:
            sensor_spans[pid][param] = (d_start, d_end)
        note = _opt_str(row.get("note"), label="sensore.note")
        if note is not None and "zero" in note.lower():
            datum_shift_from_sensor.add(pid)

    native_rows: list[dict[str, object]] = []
    pm_pids: set[str] = set()
    for pm in pm_rows:
        pid = validate_station_id(_url_tail(pm.get("url"), label="punti_misura.url"))
        if pid in pm_pids:
            raise FatalContractError(f"Duplicate punti_misura_idro station_id: {pid!r}")
        pm_pids.add(pid)
        eras = stz_by_pid.get(pid)
        if not eras:
            raise FatalContractError(f"punti_misura_idro station {pid!r} has no stazione_idrologica row")
        latest = eras[-1]

        # Fall back to the latest earlier era with a non-null drainage area when the newest era drops it
        # (for example PIE-004233-901 Andonno Gesso drops '213.000' to null in its 2025 era).
        area_km2: float | None = None
        for era in reversed(eras):
            candidate = _opt_float(era.get("superficie_bacino"), label=f"{pid}.superficie_bacino")
            if candidate is not None:
                area_km2 = candidate
                break

        z0_values = {
            _opt_float(era.get("zero_idrometrico"), label=f"{pid}.zero_idrometrico")
            for era in eras
            if era.get("zero_idrometrico") is not None
        }
        has_datum_shift = len(z0_values) > 1 or pid in datum_shift_from_sensor

        notes = []
        for era in eras:
            n_val = _opt_str(era.get("note"), label=f"{pid}.note")
            if n_val is not None and n_val not in notes:
                notes.append(n_val)
        weir_note = "; ".join(notes) if notes else None

        station_name = _opt_str(latest.get("denominazione"), label=f"{pid}.denominazione") or _opt_str(
            pm.get("denominazione"), label=f"{pid}.pm.denominazione"
        )
        if station_name is None:
            raise FatalContractError(f"it_piemonte station {pid!r} lacks denominazione")

        data_inizio_dati = _opt_date(pm.get("data_inizio_dati"), label=f"{pid}.data_inizio_dati")
        data_fine_dati = _opt_date(pm.get("data_fine_dati"), label=f"{pid}.data_fine_dati")
        native_rows.append(
            {
                "station_id": pid,
                "latitude": _req_float(latest.get("latitudine_n_wgs84_d"), label=f"{pid}.latitude"),
                "longitude": _req_float(latest.get("longitudine_e_wgs84_d"), label=f"{pid}.longitude"),
                "source_registry": "meteoidro",
                "has_datum_shift_note": has_datum_shift,
                "record_start_date": data_inizio_dati,
                "record_end_date": data_fine_dati,
                "denominazione": station_name,
                "corso_acqua": _opt_str(latest.get("corso_acqua"), label=f"{pid}.corso_acqua"),
                "quota_stazione": _opt_float(latest.get("quota_stazione"), label=f"{pid}.quota_stazione"),
                "superficie_bacino": area_km2,
                "codice_stazione": _opt_str(latest.get("codice_stazione"), label=f"{pid}.codice_stazione"),
                "zero_idrometrico": _opt_float(latest.get("zero_idrometrico"), label=f"{pid}.zero_idrometrico"),
                "bacino_idrografico": _opt_str(latest.get("bacino_idrografico"), label=f"{pid}.bacino_idrografico"),
                "comune": _opt_str(latest.get("comune"), label=f"{pid}.comune"),
                "codice_istat_comune": _opt_str(latest.get("codice_istat_comune"), label=f"{pid}.codice_istat_comune"),
                "sigla_prov": _opt_str(latest.get("sigla_prov"), label=f"{pid}.sigla_prov"),
                "indirizzo_localita": _opt_str(latest.get("indirizzo_localita"), label=f"{pid}.indirizzo_localita"),
                "tipo_staz": _opt_str(latest.get("tipo_staz"), label=f"{pid}.tipo_staz"),
                "data_inizio_dati": data_inizio_dati,
                "data_fine_dati": data_fine_dati,
                "note": weir_note,
                "name": None,
                "river": None,
                "quote": None,
                "basin_surface": None,
                "zero_hydrometric": None,
                "basin": None,
                "municipality": None,
                "province": None,
                "province_sign": None,
                "region": None,
                "area": None,
                "locality": None,
                "station_type": None,
                "date_start_publication": None,
                "stazione": None,
                "flora_comune": None,
                "periodo": None,
            }
        )

    # Real-time-only gauges present in rischi_naturali/data/tr/sensors.geojson with an 'idro' sensor.
    tr_features = tr_geojson.get("features")
    if not isinstance(tr_features, list):
        raise FatalContractError("it_piemonte tr_sensors GeoJSON lacks 'features' list")
    rt_pids: set[str] = set()
    rt_only_pids: set[str] = set()
    for feat in tr_features:
        if not isinstance(feat, Mapping):
            continue
        feat_map = cast("Mapping[str, object]", feat)
        props_raw = feat_map.get("properties")
        geom_raw = feat_map.get("geometry")
        if not isinstance(props_raw, Mapping) or not isinstance(geom_raw, Mapping):
            raise FatalContractError("it_piemonte tr_sensors feature lacks properties or geometry")
        props = cast("Mapping[str, object]", props_raw)
        geom = cast("Mapping[str, object]", geom_raw)
        sensors_raw = props.get("sensors")
        if not isinstance(sensors_raw, Mapping) or not cast("Mapping[str, object]", sensors_raw).get("idro"):
            continue
        sensor_raw = props.get("sensor")
        if not isinstance(sensor_raw, str):
            raise FatalContractError(f"it_piemonte tr_sensors feature lacks string 'sensor': {sensor_raw!r}")
        pid = id9_to_station_id(sensor_raw)
        if pid in rt_pids:
            raise FatalContractError(f"Duplicate idro sensor {pid!r} in tr_sensors.geojson")
        rt_pids.add(pid)
        if pid in pm_pids:
            continue
        coords = geom.get("coordinates")
        if not isinstance(coords, list) or len(coords) < 2:
            raise FatalContractError(f"it_piemonte tr_sensors feature {pid!r} lacks coordinates")
        lon = _req_float(coords[0], label=f"{pid}.tr.lon")
        lat = _req_float(coords[1], label=f"{pid}.tr.lat")
        station_name = _opt_str(props.get("name"), label=f"{pid}.tr.name")
        if station_name is None:
            raise FatalContractError(f"it_piemonte RT-only station {pid!r} lacks name")
        rt_only_pids.add(pid)
        native_rows.append(
            {
                "station_id": pid,
                "latitude": lat,
                "longitude": lon,
                "source_registry": "rischi_naturali",
                "has_datum_shift_note": False,
                "record_start_date": None,
                "record_end_date": None,
                "denominazione": None,
                "corso_acqua": None,
                "quota_stazione": None,
                "superficie_bacino": None,
                "codice_stazione": None,
                "zero_idrometrico": None,
                "bacino_idrografico": None,
                "comune": None,
                "codice_istat_comune": None,
                "sigla_prov": None,
                "indirizzo_localita": None,
                "tipo_staz": None,
                "data_inizio_dati": None,
                "data_fine_dati": None,
                "note": _opt_str(props.get("note"), label=f"{pid}.tr.note"),
                "name": station_name,
                "river": _opt_str(props.get("river"), label=f"{pid}.tr.river"),
                "quote": _opt_float(props.get("quote"), label=f"{pid}.tr.quote"),
                "basin_surface": _opt_float(props.get("basin_surface"), label=f"{pid}.tr.basin_surface"),
                "zero_hydrometric": _opt_float(props.get("zero_hydrometric"), label=f"{pid}.tr.zero_hydrometric"),
                "basin": _opt_str(props.get("basin"), label=f"{pid}.tr.basin"),
                "municipality": _opt_str(props.get("municipality"), label=f"{pid}.tr.municipality"),
                "province": _opt_str(props.get("province"), label=f"{pid}.tr.province"),
                "province_sign": _opt_str(props.get("province_sign"), label=f"{pid}.tr.province_sign"),
                "region": _opt_str(props.get("region"), label=f"{pid}.tr.region"),
                "area": _opt_str(props.get("area"), label=f"{pid}.tr.area"),
                "locality": _opt_str(props.get("locality"), label=f"{pid}.tr.locality"),
                "station_type": _opt_str(props.get("station_type"), label=f"{pid}.tr.station_type"),
                "date_start_publication": _opt_str(
                    props.get("date_start_publication"), label=f"{pid}.tr.date_start_publication"
                ),
                "stazione": None,
                "flora_comune": None,
                "periodo": None,
            }
        )

    # FLORA/RESBA-only gauges present in Portate_al_colmo/MapServer/0 (cross-checking UTM32N -> WGS84).
    transformer = Transformer.from_crs("EPSG:32632", "EPSG:4326", always_xy=True)
    flora_layer_pids: set[str] = set()
    known_pids = pm_pids | rt_only_pids
    for feat in flora_layer0_features:
        attrs_raw = feat.get("attributes")
        geom_raw = feat.get("geometry")
        if not isinstance(attrs_raw, Mapping) or not isinstance(geom_raw, Mapping):
            raise FatalContractError("it_piemonte flora_layer0 feature lacks attributes or geometry")
        attrs = cast("Mapping[str, object]", attrs_raw)
        geom = cast("Mapping[str, object]", geom_raw)
        codtot = attrs.get("codtot")
        if not isinstance(codtot, str):
            raise FatalContractError(f"it_piemonte flora_layer0 feature lacks string codtot: {codtot!r}")
        pid = id9_to_station_id(codtot)
        if pid in flora_layer_pids:
            raise FatalContractError(f"Duplicate codtot {pid!r} in flora_layer0")
        flora_layer_pids.add(pid)
        if pid in known_pids:
            continue
        utm_x = _req_float(attrs.get("utm_x_wgs84"), label=f"{pid}.flora.utm_x")
        utm_y = _req_float(attrs.get("utm_y_wgs84"), label=f"{pid}.flora.utm_y")
        geom_lon = _req_float(geom.get("x"), label=f"{pid}.flora.geom.x")
        geom_lat = _req_float(geom.get("y"), label=f"{pid}.flora.geom.y")
        reproj_lon, reproj_lat = transformer.transform(utm_x, utm_y)
        if (
            abs(reproj_lon - geom_lon) > FLORA_COORD_TOLERANCE_DEG
            or abs(reproj_lat - geom_lat) > FLORA_COORD_TOLERANCE_DEG
        ):
            raise FatalContractError(
                f"it_piemonte FLORA-only station {pid!r} outSR=4326 disagrees with EPSG:32632 reprojection: "
                f"({geom_lon}, {geom_lat}) vs ({reproj_lon}, {reproj_lat})"
            )
        station_name = _opt_str(attrs.get("stazione"), label=f"{pid}.flora.stazione")
        if station_name is None:
            raise FatalContractError(f"it_piemonte FLORA-only station {pid!r} lacks stazione name")
        years = flora_years_by_station.get(pid, ())
        native_rows.append(
            {
                "station_id": pid,
                "latitude": geom_lat,
                "longitude": geom_lon,
                "source_registry": "flora",
                "has_datum_shift_note": False,
                "record_start_date": date(min(years), 1, 1) if years else None,
                "record_end_date": date(max(years), 12, 31) if years else None,
                "denominazione": None,
                "corso_acqua": None,
                "quota_stazione": None,
                "superficie_bacino": None,
                "codice_stazione": None,
                "zero_idrometrico": None,
                "bacino_idrografico": None,
                "comune": None,
                "codice_istat_comune": None,
                "sigla_prov": None,
                "indirizzo_localita": None,
                "tipo_staz": None,
                "data_inizio_dati": None,
                "data_fine_dati": None,
                "note": None,
                "name": None,
                "river": None,
                "quote": None,
                "basin_surface": None,
                "zero_hydrometric": None,
                "basin": None,
                "municipality": None,
                "province": None,
                "province_sign": None,
                "region": None,
                "area": None,
                "locality": None,
                "station_type": None,
                "date_start_publication": None,
                "stazione": station_name,
                "flora_comune": _opt_str(attrs.get("comune"), label=f"{pid}.flora.comune"),
                "periodo": _opt_str(attrs.get("periodo"), label=f"{pid}.flora.periodo"),
            }
        )

    orphan_flora = set(flora_years_by_station) - flora_layer_pids
    if orphan_flora:
        raise FatalContractError(
            f"it_piemonte flora_table2 references stations absent from layer 0: {sorted(orphan_flora)!r}"
        )

    return native_rows, sensor_spans, rt_pids


def _build_associations(
    station_ids: set[str],
    sensor_spans: Mapping[str, Mapping[str, tuple[date, date]]],
    rt_pids: set[str],
    monthly_by_station: Mapping[str, Sequence[Mapping[str, object]]],
    flora_years_by_station: Mapping[str, Sequence[int]],
) -> list[dict[str, object]]:
    """Build exact ``station_products`` association rows across all 25 ``it_piemonte`` products."""
    rows: list[dict[str, object]] = []

    for pid, params in sorted(sensor_spans.items()):
        for sensor_param, (d_start, d_end) in sorted(params.items()):
            spec = _DAILY_SPECS_BY_SENSOR.get(sensor_param)
            if spec is None:
                continue
            rows.append(
                {
                    "station_id": pid,
                    "product_id": spec.product_id,
                    "availability": "available",
                    "availability_reason": None,
                    "published_record_start_date": d_start,
                    "published_record_end_date": d_end,
                }
            )

    for pid in sorted(rt_pids):
        if pid not in station_ids:
            continue
        rows.append(
            {
                "station_id": pid,
                "product_id": "stage_hourly_realtime",
                "availability": "available",
                "availability_reason": "Rolling ~7-day rischi_naturali hourly GeoJSON snapshot",
                "published_record_start_date": None,
                "published_record_end_date": None,
            }
        )

    for pid, items in sorted(monthly_by_station.items()):
        if pid not in station_ids:
            raise FatalContractError(f"it_piemonte monthly capture references unknown station {pid!r}")
        monthly_ym: dict[tuple[str, int], list[tuple[int, int]]] = defaultdict(list)
        annual_y: dict[tuple[str, int], list[int]] = defaultdict(list)
        seen_keys: set[tuple[str, int, int]] = set()
        for item in items:
            row_pid = validate_station_id(_url_tail(item.get("fk_id_punto_misura_idro"), label="monthly.fk"))
            if row_pid != pid:
                raise FatalContractError(f"it_piemonte monthly capture for {pid!r} contains row for {row_pid!r}")
            param = item.get("id_parametro")
            agg = item.get("id_aggregazione")
            anno_raw = item.get("anno")
            if (
                not isinstance(param, str)
                or type(agg) is not int
                or not isinstance(anno_raw, str)
                or not anno_raw.isdigit()
            ):
                raise FatalContractError(f"it_piemonte monthly row has invalid key fields for {pid!r}")
            year = int(anno_raw)
            key = (param, agg, year)
            if key in seen_keys:
                raise FatalContractError(f"it_piemonte monthly capture has duplicate key {key!r} for {pid!r}")
            seen_keys.add(key)
            for col, month_num in MONTH_FIELDS:
                if _opt_float(item.get(col), label=f"{pid}.monthly.{col}") is not None:
                    monthly_ym[(param, agg)].append((year, month_num))
            if _opt_float(item.get("val_anno"), label=f"{pid}.monthly.val_anno") is not None:
                annual_y[(param, agg)].append(year)

        for spec in MONTHLY_ANNUAL_SPECS:
            assert spec.monthly_param is not None and spec.monthly_agg is not None
            key2 = (spec.monthly_param, spec.monthly_agg)
            if spec.stream == "monthly":
                pts = monthly_ym.get(key2)
                if not pts:
                    continue
                min_y, min_m = min(pts)
                max_y, max_m = max(pts)
                rows.append(
                    {
                        "station_id": pid,
                        "product_id": spec.product_id,
                        "availability": "available",
                        "availability_reason": None,
                        "published_record_start_date": date(min_y, min_m, 1),
                        "published_record_end_date": date(max_y, max_m, calendar.monthrange(max_y, max_m)[1]),
                    }
                )
            else:
                yrs = annual_y.get(key2)
                if not yrs:
                    continue
                rows.append(
                    {
                        "station_id": pid,
                        "product_id": spec.product_id,
                        "availability": "available",
                        "availability_reason": None,
                        "published_record_start_date": date(min(yrs), 1, 1),
                        "published_record_end_date": date(max(yrs), 12, 31),
                    }
                )

    for pid, years in sorted(flora_years_by_station.items()):
        if not years or pid not in station_ids:
            continue
        rows.append(
            {
                "station_id": pid,
                "product_id": "discharge_annual_peak",
                "availability": "available",
                "availability_reason": None,
                "published_record_start_date": date(min(years), 1, 1),
                "published_record_end_date": date(max(years), 12, 31),
            }
        )

    return rows


def station_native_table(
    pm_rows: Sequence[Mapping[str, object]],
    stz_rows: Sequence[Mapping[str, object]],
    sens_rows: Sequence[Mapping[str, object]],
    tr_geojson: Mapping[str, object],
    flora_layer0_features: Sequence[Mapping[str, object]],
    flora_table2_pages: Sequence[tuple[int, Sequence[Mapping[str, object]], bool]],
    *,
    retrieved_at: datetime | RetrievedAt,
) -> NativeTable:
    """Reconstruct the deterministic ARPA Piemonte native station table from captured source payloads."""
    retrieved_wrapped = retrieved_at if isinstance(retrieved_at, RetrievedAt) else RetrievedAt(retrieved_at)
    flora_years = _verify_flora_table2(flora_table2_pages)
    native_rows, _, _ = _build_native_rows(pm_rows, stz_rows, sens_rows, tr_geojson, flora_layer0_features, flora_years)
    if not native_rows:
        raise FatalContractError("No it_piemonte stations extracted from source payloads")
    native_df = pl.DataFrame(native_rows, schema=NATIVE_STATION_SCHEMA).sort("station_id")
    return stamp_native_table(native_df, retrieved_wrapped)


def read_original(evidence_root: Path, reference: RecordingReference, *, input_receipt: RetainedInputReceipt) -> bytes:
    """Verify one selected publisher body against ``input_receipt`` before reading it."""
    from rivretrieve._internal.catalogues.inputs import read_original_recording

    return read_original_recording(evidence_root, reference, input_receipt=input_receipt, label="it_piemonte original")


def _read_and_verify_capture(
    evidence_root: Path,
    capture: Mapping[str, object],
    *,
    input_receipt: RetainedInputReceipt,
) -> tuple[RecordingReference, bytes]:
    from rivretrieve._internal.catalogues.inputs import read_verified_input_bytes, verify_terminal_http_receipt

    reference = RecordingReference.model_validate(capture["recording"])
    if reference.repository_path != capture.get("body"):
        raise FatalContractError(
            f"it_piemonte capture body disagrees with recording identity for {reference.recording_id!r}"
        )
    raw = read_original(evidence_root, reference, input_receipt=input_receipt)
    receipt_path = capture.get("receipt")
    if not isinstance(receipt_path, str) or not receipt_path:
        raise FatalContractError(f"it_piemonte capture {reference.recording_id!r} lacks receipt path")
    receipt_bytes = read_verified_input_bytes(
        evidence_root,
        receipt_path,
        input_receipt=input_receipt,
        label=f"it_piemonte receipt {reference.recording_id}",
    )
    _, received_at, _ = verify_terminal_http_receipt(
        receipt_bytes,
        raw,
        source_url=reference.source_url,
        expected_body_file=Path(reference.repository_path).name,
        error_message=f"it_piemonte receipt verification failed for {reference.recording_id!r}",
    )
    if received_at != reference.retrieved_at:
        raise FatalContractError(
            f"it_piemonte receipt timestamp disagrees with recording retrieved_at for {reference.recording_id!r}"
        )
    return reference, raw


def _read_selection(evidence_root: Path, selection_path: str, input_receipt: RetainedInputReceipt) -> dict:
    from rivretrieve._internal.catalogues.inputs import read_selection_document

    return read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="it_piemonte")


def _selection_field(selection: Mapping[str, object], key: str) -> object:
    if key not in selection:
        raise FatalContractError(f"it_piemonte selection lacks required key {key!r}")
    return selection[key]


def _extract_native_captures(
    evidence_root: Path,
    captures: Sequence[Mapping[str, object]],
    *,
    input_receipt: RetainedInputReceipt,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
    dict[str, object],
    list[dict[str, object]],
    list[tuple[int, list[dict[str, object]], bool]],
    RetrievedAt,
    list[RecordingReference],
]:
    pm_rows: list[dict[str, object]] | None = None
    stz_rows: list[dict[str, object]] | None = None
    sens_rows: list[dict[str, object]] | None = None
    tr_geojson: dict[str, object] | None = None
    flora_layer0: list[dict[str, object]] | None = None
    flora_table2_pages: list[tuple[int, list[dict[str, object]], bool]] = []
    timestamps: list[datetime] = []
    recordings: list[RecordingReference] = []

    for capture in captures:
        kind = capture.get("kind")
        if kind not in NATIVE_CAPTURE_KINDS:
            continue
        reference, raw = _read_and_verify_capture(evidence_root, capture, input_receipt=input_receipt)
        recordings.append(reference)
        timestamps.append(reference.retrieved_at)
        if kind == "punti_misura_idro":
            if pm_rows is not None:
                raise FatalContractError("it_piemonte selection requires exactly one punti_misura_idro capture")
            pm_rows = _decode_drf_results(raw, label="punti_misura_idro")
        elif kind == "stazione_idrologica":
            if stz_rows is not None:
                raise FatalContractError("it_piemonte selection requires exactly one stazione_idrologica capture")
            stz_rows = _decode_drf_results(raw, label="stazione_idrologica")
        elif kind == "sensore_idro":
            if sens_rows is not None:
                raise FatalContractError("it_piemonte selection requires exactly one sensore_idro capture")
            sens_rows = _decode_drf_results(raw, label="sensore_idro")
        elif kind == "tr_sensors":
            if tr_geojson is not None:
                raise FatalContractError("it_piemonte selection requires exactly one tr_sensors capture")
            parsed_tr = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed_tr, dict):
                raise FatalContractError("it_piemonte tr_sensors must be a JSON object")
            tr_geojson = cast("dict[str, object]", parsed_tr)
        elif kind == "flora_layer0":
            if flora_layer0 is not None:
                raise FatalContractError("it_piemonte selection requires exactly one flora_layer0 capture")
            feats, exceeded = _decode_arcgis_features(raw, label="flora_layer0")
            if exceeded:
                raise FatalContractError("it_piemonte flora_layer0 unexpectedly exceeded transfer limit")
            flora_layer0 = feats
        else:
            page_raw = capture.get("page")
            page_num = int(page_raw) if isinstance(page_raw, int) else len(flora_table2_pages) + 1
            feats, exceeded = _decode_arcgis_features(raw, label=f"flora_table2 page {page_num}")
            flora_table2_pages.append((page_num, feats, exceeded))

    if (
        pm_rows is None
        or stz_rows is None
        or sens_rows is None
        or tr_geojson is None
        or flora_layer0 is None
        or not flora_table2_pages
    ):
        raise FatalContractError("it_piemonte selection lacks required native captures")

    return (
        pm_rows,
        stz_rows,
        sens_rows,
        tr_geojson,
        flora_layer0,
        flora_table2_pages,
        RetrievedAt(max(timestamps)),
        recordings,
    )


def read_native_sources(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> NativeTable:
    """Reconstruct the ``it_piemonte`` native station table offline from verified retained captures."""
    selection = _read_selection(evidence_root, selection_path, input_receipt)
    pm_rows, stz_rows, sens_rows, tr_geojson, flora_layer0, flora_table2_pages, retrieved_at, _ = (
        _extract_native_captures(evidence_root, selection["captures"], input_receipt=input_receipt)
    )
    return station_native_table(
        pm_rows,
        stz_rows,
        sens_rows,
        tr_geojson,
        flora_layer0,
        flora_table2_pages,
        retrieved_at=retrieved_at,
    )


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> CatalogueSources:
    """Recompute native rows, associations, metadata, and provenance offline from selected originals."""
    from rivretrieve._internal.catalogues.native import read_native_table
    from rivretrieve._internal.providers.it_piemonte.origins import build_acquisition_provenance

    selection = _read_selection(evidence_root, selection_path, input_receipt)
    captures = selection["captures"]
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = _selection_field(selection, "native_table")
    native_revision = _selection_field(selection, "native_revision")
    raw_acquisitions = _selection_field(selection, "publication_acquisitions")
    raw_bindings = _selection_field(selection, "source_bindings")
    raw_statements = _selection_field(selection, "statements")
    raw_checked_on = _selection_field(selection, "checked_on")
    if (
        not isinstance(native_path, str)
        or not isinstance(native_revision, str)
        or not isinstance(raw_acquisitions, list)
        or not isinstance(raw_bindings, list)
        or not isinstance(raw_statements, list)
        or not isinstance(raw_checked_on, str)
    ):
        raise FatalContractError("it_piemonte selection contains invalid metadata types")
    try:
        checked_on = date.fromisoformat(raw_checked_on)
    except ValueError as exc:
        raise FatalContractError(f"it_piemonte selection checked_on is not valid ISO date: {raw_checked_on!r}") from exc

    if native_path not in selected:
        raise FatalContractError("it_piemonte native table is absent from selected inputs")
    member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path, expected_sha256=member.sha256, expected_byte_size=member.byte_size
    )

    pm_rows, stz_rows, sens_rows, tr_geojson, flora_layer0, flora_table2_pages, retrieved_at, recordings = (
        _extract_native_captures(evidence_root, captures, input_receipt=input_receipt)
    )
    flora_years = _verify_flora_table2(flora_table2_pages)
    native_rows, sensor_spans, rt_pids = _build_native_rows(
        pm_rows, stz_rows, sens_rows, tr_geojson, flora_layer0, flora_years
    )
    reconstructed = stamp_native_table(
        pl.DataFrame(native_rows, schema=NATIVE_STATION_SCHEMA).sort("station_id"),
        retrieved_at,
    ).data
    if not native.data.equals(reconstructed):
        raise FatalContractError("it_piemonte retained native differs from selected original reconstruction")

    monthly_by_station: dict[str, list[dict[str, object]]] = {}
    for capture in captures:
        kind = capture.get("kind")
        if kind in NATIVE_CAPTURE_KINDS:
            continue
        if kind not in SUPPORTING_CAPTURE_KINDS:
            raise FatalContractError(f"Unknown capture kind {kind!r} in it_piemonte selection")
        reference, raw = _read_and_verify_capture(evidence_root, capture, input_receipt=input_receipt)
        recordings.append(reference)
        if kind == "monthly_station":
            station_id = validate_station_id(str(capture.get("station_id") or ""))
            if station_id in monthly_by_station:
                raise FatalContractError(f"Duplicate monthly_station capture for {station_id!r}")
            monthly_by_station[station_id] = _decode_drf_results(raw, label=f"monthly-{station_id}")

    pm_pids = {str(r["station_id"]) for r in native_rows if r["source_registry"] == "meteoidro"}
    missing_monthly = pm_pids - set(monthly_by_station)
    if missing_monthly:
        raise FatalContractError(
            f"it_piemonte selection lacks monthly_station captures for: {sorted(missing_monthly)!r}"
        )

    all_station_ids = {str(r["station_id"]) for r in native_rows}
    assoc_rows = _build_associations(all_station_ids, sensor_spans, rt_pids, monthly_by_station, flora_years)
    associations = pl.DataFrame(assoc_rows, schema=_ASSOCIATION_SCHEMA).sort("station_id", "product_id")

    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path=native_path,
            revision=native_revision,
            sha256=member.sha256,
            byte_size=member.byte_size,
        ),
        tuple(recordings),
        acquisitions=tuple(AcquisitionRecord.model_validate(item) for item in raw_acquisitions),
        source_bindings=tuple(FactBinding.model_validate(item) for item in raw_bindings),
        statements=tuple(SourceStatement.model_validate(item) for item in raw_statements),
    )
    verify_provenance_statement_recordings(provenance, evidence_root)
    return CatalogueSources(
        native_table=native,
        associations=associations,
        provenance=provenance,
        checked_on=checked_on,
    )


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    associations: pl.DataFrame,
    checked_on: date,
    provenance: AcquisitionProvenance,
    station_metadata: pl.DataFrame | None = None,
) -> GeneratedItPiemonteCatalogue:
    """Assemble the official ``it_piemonte`` v3 catalogue from verified native rows, origins, and associations."""
    from rivretrieve._internal.catalogue_origins import enforce_catalogue_origins
    from rivretrieve._internal.primitives import ProviderId

    stations = pl.DataFrame(
        {
            "provider_id": [PROVIDER_ID] * native_table.data.height,
            "station_id": native_table.data["station_id"].to_list(),
            "latitude": native_table.data["latitude"].to_list(),
            "longitude": native_table.data["longitude"].to_list(),
            "crs": ["EPSG:4326"] * native_table.data.height,
        },
        schema=STATION_CATALOG_SCHEMA.polars_schema,
    ).sort("station_id")
    enforce_catalogue_origins(ProviderId(PROVIDER_ID), origins, native_table, stations)
    if provenance is None or provenance.provider_id != PROVIDER_ID:
        raise FatalContractError("Official it_piemonte catalogue requires selected acquisition provenance")

    products = pl.DataFrame(
        [
            product_row(
                PROVIDER_ID,
                spec.product_id,
                spec.native_coordinate,
                product_physical_facts(spec),
            )
            for spec in PRODUCT_SPECS
        ],
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    ).sort("product_id")

    station_products = (
        associations.with_columns(
            pl.lit(PROVIDER_ID).cast(pl.String).alias("provider_id"),
            pl.lit(checked_on).cast(pl.Date).alias("last_catalogue_check"),
        )
        .select(list(STATION_PRODUCT_CATALOG_SCHEMA.polars_schema.keys()))
        .cast(STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .sort(["station_id", "product_id"])
    )

    statements = {
        statement.kind: statement.exact_text for source in provenance.source_records for statement in source.statements
    }
    provider_info: dict[str, object] = {
        "provider_id": PROVIDER_ID,
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": checked_on.isoformat(),
        "license": statements.get("license"),
        "citation": statements.get("citation"),
    }
    validate_catalogue(
        pl.DataFrame([provider_info], schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema),
        PROVIDER_INFO_CATALOG_SCHEMA,
        on_issue="raise",
    )
    validate_catalogue(products, PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(stations, STATION_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(station_products, STATION_PRODUCT_CATALOG_SCHEMA, on_issue="raise")

    source_descriptions = build_source_descriptions(
        tuple(station_products.select("station_id", "product_id").iter_rows())
    )
    return GeneratedItPiemonteCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        station_metadata=station_metadata,
    )


def write_catalogue(
    catalogue: GeneratedItPiemonteCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: tuple[StationMetadataField, ...] = (),
) -> None:
    """Publish deterministic v4 ``it_piemonte`` catalogue tables, metadata, ``station_codes.json``, and descriptor."""
    from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
    from rivretrieve._internal.providers.it_piemonte.origins import STATION_METADATA_FIELDS
    from rivretrieve._internal.providers.it_piemonte.station_metadata import project_station_metadata

    station_codes: dict[str, dict[str, object]] = {}
    for row in native_table.data.sort("station_id").iter_rows(named=True):
        entry: dict[str, object] = {
            "has_datum_shift_note": bool(row["has_datum_shift_note"]),
        }
        if row["codice_stazione"] is not None:
            entry["station_code"] = str(row["codice_stazione"])
        gauge_zero = row["zero_idrometrico"] if row["zero_idrometrico"] is not None else row["zero_hydrometric"]
        if gauge_zero is not None:
            entry["gauge_zero_m"] = float(gauge_zero)
        if row["note"] is not None:
            entry["weir_backwater_note"] = str(row["note"])
        station_codes[str(row["station_id"])] = entry
    station_codes_bytes = (json.dumps(station_codes, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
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
        metadata_fields=metadata_fields or STATION_METADATA_FIELDS,
        station_metadata=station_metadata,
        metadata_field_catalog=field_catalog,
        metadata_implementation=(
            "src/rivretrieve/_internal/providers/it_piemonte/station_metadata.py",
            "project_station_metadata",
        ),
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
        extra_files={"station_codes.json": station_codes_bytes},
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native table or full v3 catalogue offline from selected originals."""
    from rivretrieve._internal.catalogues.inputs import guard_catalogue_output_dir
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.providers.it_piemonte.origins import STATION_METADATA_FIELDS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", required=True)
    parser.add_argument("--input-receipt", type=Path, required=True)
    parser.add_argument("--native-only", action="store_true")
    parser.add_argument("--build-inputs", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    evidence_root = args.evidence_root.resolve(strict=True)
    output = guard_catalogue_output_dir(args.out, evidence_root, allow_empty_existing=True)

    receipt = RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
    if args.native_only:
        native = read_native_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
        write_native_table(native, output / "native.parquet")
        return 0

    if args.build_inputs is None:
        raise FatalContractError("it_piemonte catalogue publication requires explicit --build-inputs")
    sources = read_catalogue_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
    catalogue = build_catalogue(
        sources.native_table,
        STATION_CATALOGUE_ORIGINS,
        associations=sources.associations,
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


__all__ = [
    "FLORA_COORD_TOLERANCE_DEG",
    "NATIVE_CAPTURE_KINDS",
    "NATIVE_STATION_SCHEMA",
    "SUPPORTING_CAPTURE_KINDS",
    "CatalogueSources",
    "GeneratedItPiemonteCatalogue",
    "build_catalogue",
    "main",
    "read_catalogue_sources",
    "read_native_sources",
    "read_original",
    "station_native_table",
    "write_catalogue",
]


if __name__ == "__main__":
    raise SystemExit(main())
