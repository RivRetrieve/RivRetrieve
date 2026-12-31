"""Offline station catalogue and Format v4 metadata builder for Italy (Lombardy) ARPA Lombardia (``it_lombardia``)."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    RecordingReference,
    RetainedInputReceipt,
    verified_source_terms,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
from rivretrieve._internal.catalogues.inputs import (
    read_original_recording,
    read_selection_document,
    selected_supporting_inputs_from_captures,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, read_native_table, stamp_native_table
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
from rivretrieve._internal.issues import FatalContractError

from .origins import PROVIDER_NAME
from .plugin import PROVIDER_ID
from .series import catalogue_product_rows, source_descriptions

__all__ = [
    "NATIVE_SOURCE_SCHEMA",
    "GeneratedItLombardiaCatalogue",
    "ItLombardiaCatalogueSources",
    "build_catalogue",
    "build_sensor_ids_bytes",
    "main",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
]

_STAGE_TIPOLOGIA = "Livello Idrometrico"
_DISCHARGE_TIPOLOGIA = "Portata fiume"
_ADMITTED_TIPOLOGIE = frozenset({_STAGE_TIPOLOGIA, _DISCHARGE_TIPOLOGIA})

_STAGE_ARCHIVE_KINDS = frozenset({"inv_xubc_puka", "inv_gsyu_uxt3", "inv_3e8b_w7ay"})
_DISCHARGE_ARCHIVE_KINDS = frozenset({"inv_3iu8_z7xf", "inv_rdbp_83r6", "inv_ujnt_2rtf"})
_SUPPORTED_CAPTURE_KINDS = frozenset(
    {
        "catalogue_nf78_nj6b",
        "view_nf78_nj6b",
        "view_xubc_puka",
        "view_gsyu_uxt3",
        "view_3e8b_w7ay",
        "view_3iu8_z7xf",
        "view_rdbp_83r6",
        "view_ujnt_2rtf",
        "view_647i_nhxk",
        "inv_xubc_puka",
        "inv_gsyu_uxt3",
        "inv_3e8b_w7ay",
        "inv_3iu8_z7xf",
        "inv_rdbp_83r6",
        "inv_ujnt_2rtf",
        "live_stage_counts",
        "live_discharge_counts",
        "live_stage_stato_op",
        "live_discharge_stato_op",
        "codici_qualita_stage",
        "codici_qualita_discharge",
        "dst_2024_03_31_stage",
        "dst_2024_10_27_stage",
        "dst_2026_10_25_live_q",
        "terms_cc0_1_0",
        "terms_iodl_2_0",
        "terms_portal_note_legali",
        "crs_socrata_point_doc",
        "arpa_form_richiesta",
        "arpa_anagrafica_csv",
    }
)

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "nomestazione": pl.String,
        "provincia": pl.String,
        "quota": pl.Float64,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "stage_sensor_id": pl.String,
        "discharge_sensor_id": pl.String,
        "has_stage_validated": pl.Boolean,
        "has_stage_live": pl.Boolean,
        "has_discharge_validated": pl.Boolean,
        "has_discharge_live": pl.Boolean,
    }
)

_AVAILABILITY_REASONS: dict[tuple[str, bool], str] = {
    (
        "stage_validated",
        True,
    ): "Stage sensor present in retained ARPA Lombardia validated stage archives (xubc-puka, gsyu-uxt3, 3e8b-w7ay).",
    (
        "stage_validated",
        False,
    ): "Active nf78-nj6b stage sensor absent from retained historical stage archives (xubc-puka, gsyu-uxt3, 3e8b-w7ay) at catalogue check time.",
    ("stage_live", True): "Stage sensor present in retained ARPA Lombardia rolling live feed (647i-nhxk).",
    (
        "stage_live",
        False,
    ): "Active nf78-nj6b stage sensor had zero rows in retained rolling live feed (647i-nhxk) at catalogue check time.",
    (
        "discharge_validated",
        True,
    ): "Discharge sensor present in retained ARPA Lombardia validated discharge archives (3iu8-z7xf, rdbp-83r6, ujnt-2rtf).",
    (
        "discharge_validated",
        False,
    ): "Active nf78-nj6b discharge sensor absent from retained historical discharge archives (3iu8-z7xf, rdbp-83r6, ujnt-2rtf) at catalogue check time.",
    ("discharge_live", True): "Discharge sensor present in retained ARPA Lombardia rolling live feed (647i-nhxk).",
    (
        "discharge_live",
        False,
    ): "Active nf78-nj6b discharge sensor had zero rows in retained rolling live feed (647i-nhxk) at catalogue check time.",
}


@dataclass(frozen=True, slots=True)
class GeneratedItLombardiaCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


@dataclass(frozen=True, slots=True)
class ItLombardiaCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


def _required_str(row: Mapping[str, object], field: str, *, context: str) -> str:
    value = row.get(field)
    if not isinstance(value, str) or not value.strip():
        raise FatalContractError(f"{PROVIDER_ID} {context} requires non-empty string {field!r}")
    return value.strip()


def _required_float(row: Mapping[str, object], field: str, *, context: str) -> float:
    raw = row.get(field)
    if isinstance(raw, bool) or raw is None:
        raise FatalContractError(f"{PROVIDER_ID} {context} requires finite numeric {field!r}, got {raw!r}")
    if isinstance(raw, (int, float)):
        numeric = float(raw)
    elif isinstance(raw, str) and raw.strip():
        try:
            numeric = float(raw.strip())
        except ValueError as exc:
            raise FatalContractError(f"{PROVIDER_ID} {context} invalid float {field!r}: {raw!r}") from exc
    else:
        raise FatalContractError(f"{PROVIDER_ID} {context} unsupported {field!r}: {raw!r}")
    if not math.isfinite(numeric):
        raise FatalContractError(f"{PROVIDER_ID} {context} non-finite {field!r}: {raw!r}")
    return numeric


def _verify_geojson_point(row: Mapping[str, object], *, latitude: float, longitude: float, context: str) -> None:
    location = row.get("location")
    if not isinstance(location, Mapping):
        raise FatalContractError(f"{PROVIDER_ID} {context} missing GeoJSON 'location' object")
    loc = cast("Mapping[str, object]", location)
    coords = loc.get("coordinates")
    if loc.get("type") != "Point" or not isinstance(coords, list) or len(coords) != 2:
        raise FatalContractError(f"{PROVIDER_ID} {context} malformed GeoJSON 'location': {location!r}")
    c0, c1 = coords
    if (
        isinstance(c0, bool)
        or isinstance(c1, bool)
        or not isinstance(c0, (int, float))
        or not isinstance(c1, (int, float))
    ):
        raise FatalContractError(f"{PROVIDER_ID} {context} non-numeric GeoJSON 'location': {location!r}")
    if abs(float(c0) - longitude) > 1e-6 or abs(float(c1) - latitude) > 1e-6:
        raise FatalContractError(
            f"{PROVIDER_ID} {context} location.coordinates {coords!r} disagree with (lng={longitude}, lat={latitude})"
        )


def _extract_sensor_ids(payload: object, *, label: str) -> frozenset[str]:
    if not isinstance(payload, list):
        raise FatalContractError(f"{PROVIDER_ID} {label} payload must be a JSON array")
    sensors: set[str] = set()
    for idx, item in enumerate(payload):
        if not isinstance(item, Mapping):
            raise FatalContractError(f"{PROVIDER_ID} {label}[{idx}] must be a JSON object")
        row = cast("Mapping[str, object]", item)
        sid = _required_str(row, "idsensore", context=f"{label}[{idx}]")
        count_raw = row.get("count")
        if count_raw is not None:
            try:
                count_val = int(str(count_raw))
            except ValueError as exc:
                raise FatalContractError(f"{PROVIDER_ID} {label}[{idx}] invalid count: {count_raw!r}") from exc
            if count_val <= 0:
                continue
        sensors.add(sid)
    return frozenset(sensors)


def station_native_table(
    nf78_payload: object,
    *,
    stage_validated_sensors: frozenset[str],
    stage_live_sensors: frozenset[str],
    discharge_validated_sensors: frozenset[str],
    discharge_live_sensors: frozenset[str],
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build deterministic active hydrometric ``native.parquet`` from ``nf78-nj6b`` and sensor inventories."""
    if not isinstance(nf78_payload, list) or not nf78_payload:
        raise FatalContractError(f"{PROVIDER_ID} nf78-nj6b payload must be a non-empty JSON array")

    stage_by_station: dict[str, dict[str, object]] = {}
    discharge_by_station: dict[str, dict[str, object]] = {}

    for idx, item in enumerate(nf78_payload):
        if not isinstance(item, Mapping):
            raise FatalContractError(f"{PROVIDER_ID} nf78-nj6b[{idx}] must be a JSON object")
        row = cast("Mapping[str, object]", item)
        tipologia = row.get("tipologia")
        if tipologia not in _ADMITTED_TIPOLOGIE:
            continue
        if row.get("storico") != "N":
            continue

        ctx = f"nf78-nj6b[{idx}]"
        station_id = _required_str(row, "idstazione", context=ctx)
        sensor_id = _required_str(row, "idsensore", context=ctx)
        nomestazione = _required_str(row, "nomestazione", context=ctx)
        provincia = _required_str(row, "provincia", context=ctx)
        quota = _required_float(row, "quota", context=ctx)
        latitude = _required_float(row, "lat", context=ctx)
        longitude = _required_float(row, "lng", context=ctx)
        _verify_geojson_point(row, latitude=latitude, longitude=longitude, context=ctx)

        record: dict[str, object] = {
            "station_id": station_id,
            "sensor_id": sensor_id,
            "nomestazione": nomestazione,
            "provincia": provincia,
            "quota": quota,
            "latitude": latitude,
            "longitude": longitude,
        }
        target = stage_by_station if tipologia == _STAGE_TIPOLOGIA else discharge_by_station
        if station_id in target:
            raise FatalContractError(
                f"{PROVIDER_ID} duplicate active {tipologia!r} sensor at station_id={station_id!r}"
            )
        target[station_id] = record

    if not stage_by_station:
        raise FatalContractError(f"{PROVIDER_ID} nf78-nj6b yielded zero active stage stations")

    if orphan_q := set(discharge_by_station) - set(stage_by_station):
        raise FatalContractError(
            f"{PROVIDER_ID} active discharge stations without co-located stage sensor: {sorted(orphan_q)!r}"
        )

    rows: list[dict[str, object]] = []
    for station_id in sorted(stage_by_station):
        st = stage_by_station[station_id]
        q = discharge_by_station.get(station_id)
        if q is not None:
            for field in ("nomestazione", "provincia", "quota", "latitude", "longitude"):
                if st[field] != q[field]:
                    raise FatalContractError(
                        f"{PROVIDER_ID} station {station_id!r} stage vs discharge mismatch on {field!r}: "
                        f"{st[field]!r} != {q[field]!r}"
                    )
        stage_sid = cast("str", st["sensor_id"])
        q_sid = cast("str | None", q["sensor_id"] if q is not None else None)
        rows.append(
            {
                "station_id": station_id,
                "nomestazione": st["nomestazione"],
                "provincia": st["provincia"],
                "quota": st["quota"],
                "latitude": st["latitude"],
                "longitude": st["longitude"],
                "stage_sensor_id": stage_sid,
                "discharge_sensor_id": q_sid,
                "has_stage_validated": stage_sid in stage_validated_sensors,
                "has_stage_live": stage_sid in stage_live_sensors,
                "has_discharge_validated": q_sid is not None and q_sid in discharge_validated_sensors,
                "has_discharge_live": q_sid is not None and q_sid in discharge_live_sensors,
            }
        )

    frame = pl.DataFrame(rows, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def build_sensor_ids_bytes(native_table: NativeTable) -> bytes:
    """Serialize deterministic croissant-verified ``sensor_ids.json`` mapping ``station_id`` to Socrata ``idsensore``."""
    mapping: dict[str, dict[str, str]] = {}
    for row in native_table.data.sort("station_id").iter_rows(named=True):
        entry: dict[str, str] = {"stage": str(row["stage_sensor_id"])}
        if row["discharge_sensor_id"] is not None:
            entry["discharge"] = str(row["discharge_sensor_id"])
        mapping[str(row["station_id"])] = entry
    return (json.dumps(mapping, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _build_products() -> ProductCatalog:
    return pl.DataFrame(catalogue_product_rows(), schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def _build_stations(native_table: NativeTable) -> StationCatalog:
    rows: list[dict[str, object]] = []
    for row in native_table.data.iter_rows(named=True):
        rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": row["station_id"],
                "latitude": row["latitude"],
                "longitude": row["longitude"],
                "crs": "EPSG:4326",
            }
        )
    return pl.DataFrame(rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort("station_id")


def _build_station_products(native_table: NativeTable, checked_on: date) -> StationProductCatalog:
    rows: list[dict[str, object]] = []
    for row in native_table.data.iter_rows(named=True):
        station_id = str(row["station_id"])
        pairs: list[tuple[str, bool]] = [
            ("stage_validated", bool(row["has_stage_validated"])),
            ("stage_live", bool(row["has_stage_live"])),
        ]
        if row["discharge_sensor_id"] is not None:
            pairs.extend(
                [
                    ("discharge_validated", bool(row["has_discharge_validated"])),
                    ("discharge_live", bool(row["has_discharge_live"])),
                ]
            )
        for product_id, available in pairs:
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": station_id,
                    "product_id": product_id,
                    "availability": "available" if available else "unknown",
                    "availability_reason": _AVAILABILITY_REASONS[(product_id, available)],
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


def _build_provider_info(checked_on: date, provenance: AcquisitionProvenance) -> dict[str, object]:
    terms = verified_source_terms(provenance.source_records)
    return {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": checked_on.isoformat(),
        "license": terms.get("license"),
        "citation": terms.get("citation"),
    }


def build_catalogue(
    native_table: NativeTable,
    station_origins: OriginDeclarations,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedItLombardiaCatalogue:
    """Build validated Format v4 ``it_lombardia`` catalogue tables from ``native_table``."""
    stations = _build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, station_origins, native_table, stations)
    products = _build_products()
    station_products = _build_station_products(native_table, checked_on)
    provider_info = _build_provider_info(checked_on, provenance)
    descriptions = source_descriptions()
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=descriptions,
        on_issue="raise",
    )
    return GeneratedItLombardiaCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=descriptions,
    )


def _read_selection_and_originals(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label=str(PROVIDER_ID)),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    nf78_payload: object | None = None
    nf78_retrieved_at: RetrievedAt | None = None
    stage_validated: set[str] = set()
    stage_live: set[str] = set()
    discharge_validated: set[str] = set()
    discharge_live: set[str] = set()
    seen_live_stage = False
    seen_live_discharge = False

    for cap in captures:
        kind = str(cap["kind"])
        if kind not in _SUPPORTED_CAPTURE_KINDS:
            raise FatalContractError(f"Unsupported {PROVIDER_ID} capture kind {kind!r}")
        rec = RecordingReference.model_validate(cap["recording"])
        if rec.repository_path != cap["body"]:
            raise FatalContractError(f"{PROVIDER_ID} selected body disagrees with recording identity for {kind!r}")
        body_bytes = read_original_recording(
            evidence_root,
            rec,
            input_receipt=input_receipt,
            label=f"{PROVIDER_ID} original",
        )
        recordings.append(rec)

        if kind == "catalogue_nf78_nj6b":
            if nf78_payload is not None:
                raise FatalContractError(f"{PROVIDER_ID} selection requires exactly one 'catalogue_nf78_nj6b' capture")
            nf78_payload = json.loads(body_bytes)
            nf78_retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind in _STAGE_ARCHIVE_KINDS:
            stage_validated |= _extract_sensor_ids(json.loads(body_bytes), label=kind)
        elif kind in _DISCHARGE_ARCHIVE_KINDS:
            discharge_validated |= _extract_sensor_ids(json.loads(body_bytes), label=kind)
        elif kind == "live_stage_counts":
            seen_live_stage = True
            stage_live |= _extract_sensor_ids(json.loads(body_bytes), label=kind)
        elif kind == "live_discharge_counts":
            seen_live_discharge = True
            discharge_live |= _extract_sensor_ids(json.loads(body_bytes), label=kind)

    if nf78_payload is None or nf78_retrieved_at is None:
        raise FatalContractError(f"{PROVIDER_ID} selection requires a 'catalogue_nf78_nj6b' capture")
    if not seen_live_stage or not seen_live_discharge:
        raise FatalContractError(
            f"{PROVIDER_ID} selection requires both 'live_stage_counts' and 'live_discharge_counts' captures"
        )

    reconstructed = station_native_table(
        nf78_payload,
        stage_validated_sensors=frozenset(stage_validated),
        stage_live_sensors=frozenset(stage_live),
        discharge_validated_sensors=frozenset(discharge_validated),
        discharge_live_sensors=frozenset(discharge_live),
        retrieved_at=nf78_retrieved_at,
    )
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Reconstruct ``native.parquet`` offline from verified selected originals."""
    _, _, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    return reconstructed


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> ItLombardiaCatalogueSources:
    """Read an explicitly selected offline ``it_lombardia`` build after exact member verification."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )

    from .origins import build_acquisition_provenance

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"{PROVIDER_ID} required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError(f"{PROVIDER_ID} retained native table differs from selected original reconstruction")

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
    return ItLombardiaCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``it_lombardia`` acquisition receipts with the facts of their original bodies."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``it_lombardia`` catalogue outside source checkouts."""
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(CATALOGUE_PLUGIN, argv)


if __name__ == "__main__":
    raise SystemExit(main())
