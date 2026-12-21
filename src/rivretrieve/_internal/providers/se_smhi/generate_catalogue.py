"""Offline station catalogue and Format v4 metadata builder for Sweden SMHI (``se_smhi``)."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

import polars as pl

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
from rivretrieve._internal.catalogues.inputs import (
    guard_catalogue_output_dir,
    read_original_recording,
    read_selection_document,
    read_verified_input_bytes,
    selected_supporting_inputs_from_captures,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, read_native_table, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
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
from rivretrieve._internal.providers.se_smhi.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)
from rivretrieve._internal.providers.se_smhi.series import (
    product_facts,
)
from rivretrieve._internal.providers.se_smhi.series import (
    source_descriptions as se_smhi_source_descriptions,
)

__all__ = [
    "NATIVE_SOURCE_SCHEMA",
    "PRODUCT_SPECS",
    "GeneratedSeSmhiCatalogue",
    "ProductSpec",
    "SeSmhiCatalogueSources",
    "build_catalogue",
    "csv_has_observations",
    "main",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
    "write_catalogue",
]

PROVIDER_ID = ProviderId("se_smhi")
PROVIDER_NAME = "Swedish Meteorological and Hydrological Institute (SMHI)"
IN_SCOPE_PARAM_IDS: tuple[str, ...] = ("1", "2", "10", "4")
_SENTINEL_MISSING_INT = -9999
_SWEDEN_LAT_BOUNDS = (54.0, 70.0)
_SWEDEN_LON_BOUNDS = (10.0, 25.0)
_CROSS_PARAM_META_FIELDS: tuple[str, ...] = (
    "name",
    "latitude",
    "longitude",
    "catchmentName",
    "catchmentNumber",
    "catchmentSize",
    "region",
    "owner",
    "measuringStations",
    "active",
)


@dataclass(frozen=True, slots=True)
class ProductSpec:
    product_id: str
    observed_property: str
    unit: str
    native_id: str
    listed_col: str
    witnessed_col: str
    witnessed_empty_col: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec("discharge_daily", "discharge", "m3/s", "1", "listed_p1", "witnessed_p1", "witnessed_empty_p1"),
    ProductSpec("discharge_15min", "discharge", "m3/s", "2", "listed_p2", "witnessed_p2", "witnessed_empty_p2"),
    ProductSpec("discharge_monthly", "discharge", "m3/s", "10", "listed_p10", "witnessed_p10", "witnessed_empty_p10"),
    ProductSpec(
        "water_temperature", "water_temperature", "degC", "4", "listed_p4", "witnessed_p4", "witnessed_empty_p4"
    ),
)

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "name": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "latitude_raw": pl.Float64,
        "longitude_raw": pl.Float64,
        "catchmentName": pl.String,
        "catchmentName_raw": pl.String,
        "catchmentNumber": pl.Int64,
        "catchmentNumber_raw": pl.Int64,
        "catchmentSize": pl.Float64,
        "catchmentSize_raw": pl.Float64,
        "region": pl.Int64,
        "owner": pl.String,
        "measuringStations": pl.String,
        "active": pl.Boolean,
        "listed_p1": pl.Boolean,
        "listed_p2": pl.Boolean,
        "listed_p10": pl.Boolean,
        "listed_p4": pl.Boolean,
        "from_ms_p1": pl.Int64,
        "to_ms_p1": pl.Int64,
        "from_ms_p2": pl.Int64,
        "to_ms_p2": pl.Int64,
        "from_ms_p10": pl.Int64,
        "to_ms_p10": pl.Int64,
        "from_ms_p4": pl.Int64,
        "to_ms_p4": pl.Int64,
        "witnessed_p1": pl.Boolean,
        "witnessed_p2": pl.Boolean,
        "witnessed_p10": pl.Boolean,
        "witnessed_p4": pl.Boolean,
        "witnessed_empty_p1": pl.Boolean,
        "witnessed_empty_p2": pl.Boolean,
        "witnessed_empty_p10": pl.Boolean,
        "witnessed_empty_p4": pl.Boolean,
    }
)


@dataclass(frozen=True, slots=True)
class GeneratedSeSmhiCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


@dataclass(frozen=True, slots=True)
class SeSmhiCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


def csv_has_observations(raw_bytes: bytes) -> bool:
    """Return True iff an SMHI ``corrected-archive/data.csv`` payload contains at least one data row."""
    text = raw_bytes.decode("utf-8-sig")
    lines = text.splitlines()
    header_idx: int | None = None
    for idx, line in enumerate(lines):
        if line.startswith(("Datum (", "Datum Tid (", "Månad;")):
            header_idx = idx
            break
    if header_idx is None:
        raise FatalContractError("SMHI CSV witness missing expected observation table header")
    for line in lines[header_idx + 1 :]:
        if not line or line.startswith(";"):
            continue
        parts = line.split(";")
        if len(parts) >= 2 and parts[0].strip() and parts[1].strip():
            return True
    return False


def _require_str(row: Mapping[str, object], field: str, *, context: str) -> str:
    value = row.get(field)
    if not isinstance(value, str) or not value.strip():
        raise FatalContractError(f"se_smhi {context} requires nonblank string {field!r}")
    return value


def _optional_raw_str(row: Mapping[str, object], field: str, *, context: str) -> str | None:
    value = row.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise FatalContractError(f"se_smhi {context} field {field!r} must be string or null")
    return value


def _optional_float(row: Mapping[str, object], field: str, *, context: str) -> float | None:
    value = row.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise FatalContractError(f"se_smhi {context} field {field!r} must be finite numeric or null, got {value!r}")
    return float(value)


def _optional_int(row: Mapping[str, object], field: str, *, context: str) -> int | None:
    value = row.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise FatalContractError(f"se_smhi {context} field {field!r} must be int or null, got {value!r}")
    return int(value)


def _require_bool(row: Mapping[str, object], field: str, *, context: str) -> bool:
    value = row.get(field)
    if not isinstance(value, bool):
        raise FatalContractError(f"se_smhi {context} field {field!r} must be bool, got {value!r}")
    return value


def station_native_table(
    param_payloads: Mapping[str, object],
    *,
    witnessed_nonempty: set[tuple[str, str]] | frozenset[tuple[str, str]],
    witnessed_empty: set[tuple[str, str]] | frozenset[tuple[str, str]],
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the deterministic ``se_smhi`` native table from the four retained parameter listings."""
    if set(param_payloads.keys()) != set(IN_SCOPE_PARAM_IDS):
        raise FatalContractError(
            f"se_smhi requires parameter payloads for {IN_SCOPE_PARAM_IDS}, got {sorted(param_payloads.keys())}"
        )

    by_station: dict[str, dict[str, Mapping[str, object]]] = {}
    for pid in IN_SCOPE_PARAM_IDS:
        raw_payload = param_payloads[pid]
        if not isinstance(raw_payload, Mapping):
            raise FatalContractError(f"se_smhi parameter/{pid}.json must contain a JSON object")
        payload = cast("Mapping[str, object]", raw_payload)
        raw_stations = payload.get("station")
        if not isinstance(raw_stations, list):
            raise FatalContractError(f"se_smhi parameter/{pid}.json must contain a 'station' array")
        seen_in_param: set[str] = set()
        for entry in cast("list[object]", raw_stations):
            if not isinstance(entry, Mapping):
                raise FatalContractError(f"se_smhi parameter/{pid}.json station entry must be an object")
            row = cast("Mapping[str, object]", entry)
            raw_id = row.get("id")
            raw_key = row.get("key")
            if isinstance(raw_id, bool) or not isinstance(raw_id, int):
                raise FatalContractError(f"se_smhi parameter/{pid}.json station lacks integer id: {raw_id!r}")
            station_id = str(raw_id)
            if str(raw_key) != station_id:
                raise FatalContractError(f"se_smhi station id {station_id!r} != key {raw_key!r} in param {pid}")
            if station_id in seen_in_param:
                raise FatalContractError(f"se_smhi duplicate station_id {station_id!r} in param {pid}")
            seen_in_param.add(station_id)
            by_station.setdefault(station_id, {})[pid] = row

    if not by_station:
        raise FatalContractError("se_smhi parameter listings contain zero stations")

    nonempty_set = set(witnessed_nonempty)
    empty_set = set(witnessed_empty)
    if overlap := nonempty_set & empty_set:
        raise FatalContractError(f"se_smhi observation witnesses cannot be both non-empty and empty: {sorted(overlap)}")
    listed_pairs = {(sid, pid) for sid, pmap in by_station.items() for pid in pmap}
    if unknown_witnesses := (nonempty_set | empty_set) - listed_pairs:
        raise FatalContractError(
            f"se_smhi observation witnesses absent from parameter listings: {sorted(unknown_witnesses)}"
        )

    rows: list[dict[str, object]] = []
    for station_id in sorted(by_station):
        pmap = by_station[station_id]
        # Verify zero cross-parameter drift across station-level fields
        ordered_pids = [p for p in IN_SCOPE_PARAM_IDS if p in pmap]
        canonical = pmap[ordered_pids[0]]
        for other_pid in ordered_pids[1:]:
            other = pmap[other_pid]
            for field in _CROSS_PARAM_META_FIELDS:
                if canonical.get(field) != other.get(field):
                    raise FatalContractError(
                        f"se_smhi station {station_id} field {field!r} differs across parameters "
                        f"{ordered_pids[0]} ({canonical.get(field)!r}) and {other_pid} ({other.get(field)!r})"
                    )

        ctx = f"station[{station_id}]"
        lat_raw = _optional_float(canonical, "latitude", context=ctx)
        lon_raw = _optional_float(canonical, "longitude", context=ctx)
        if (lat_raw is None) != (lon_raw is None):
            raise FatalContractError(
                f"se_smhi station {station_id} has half-missing coordinates: ({lat_raw}, {lon_raw})"
            )
        if lat_raw == 0.0 and lon_raw == 0.0:
            lat: float | None = None
            lon: float | None = None
        else:
            if lat_raw is None or lon_raw is None:
                lat, lon = None, None
            else:
                if not (
                    _SWEDEN_LAT_BOUNDS[0] <= lat_raw <= _SWEDEN_LAT_BOUNDS[1]
                    and _SWEDEN_LON_BOUNDS[0] <= lon_raw <= _SWEDEN_LON_BOUNDS[1]
                ):
                    raise FatalContractError(
                        f"se_smhi station {station_id} coordinates ({lat_raw}, {lon_raw}) outside Sweden bounds"
                    )
                lat, lon = lat_raw, lon_raw

        cname_raw = _optional_raw_str(canonical, "catchmentName", context=ctx)
        cname = None if cname_raw is None or not cname_raw.strip() else cname_raw

        cnum_raw = _optional_int(canonical, "catchmentNumber", context=ctx)
        cnum = None if cnum_raw is None or cnum_raw == _SENTINEL_MISSING_INT else cnum_raw

        csize_raw = _optional_float(canonical, "catchmentSize", context=ctx)
        csize = None if csize_raw is None or csize_raw <= 0.0 else csize_raw

        row_out: dict[str, object] = {
            "station_id": station_id,
            "name": _require_str(canonical, "name", context=ctx),
            "latitude": lat,
            "longitude": lon,
            "latitude_raw": lat_raw,
            "longitude_raw": lon_raw,
            "catchmentName": cname,
            "catchmentName_raw": cname_raw,
            "catchmentNumber": cnum,
            "catchmentNumber_raw": cnum_raw,
            "catchmentSize": csize,
            "catchmentSize_raw": csize_raw,
            "region": _optional_int(canonical, "region", context=ctx),
            "owner": _require_str(canonical, "owner", context=ctx),
            "measuringStations": _require_str(canonical, "measuringStations", context=ctx),
            "active": _require_bool(canonical, "active", context=ctx),
        }
        for pid in IN_SCOPE_PARAM_IDS:
            entry = pmap.get(pid)
            row_out[f"listed_p{pid}"] = entry is not None
            row_out[f"from_ms_p{pid}"] = None if entry is None else _optional_int(entry, "from", context=ctx)
            row_out[f"to_ms_p{pid}"] = None if entry is None else _optional_int(entry, "to", context=ctx)
            row_out[f"witnessed_p{pid}"] = (station_id, pid) in witnessed_nonempty
            row_out[f"witnessed_empty_p{pid}"] = (station_id, pid) in witnessed_empty
        rows.append(row_out)

    df = pl.DataFrame(rows, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(df, retrieved_at)


def _build_stations(native_table: NativeTable) -> StationCatalog:
    return native_table.data.select(
        pl.lit(str(PROVIDER_ID)).alias("provider_id"),
        pl.col("station_id").cast(pl.String),
        pl.col("latitude").cast(pl.Float64),
        pl.col("longitude").cast(pl.Float64),
        pl.lit("EPSG:4326").alias("crs"),
    ).sort("station_id")


def _build_products() -> ProductCatalog:
    rows = [
        product_row(
            PROVIDER_ID,
            spec.product_id,
            spec.native_id,
            product_facts(spec.product_id),
        )
        for spec in PRODUCT_SPECS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def _build_station_products(native_table: NativeTable, checked_on: date) -> StationProductCatalog:
    rows: list[dict[str, object]] = []
    for rec in native_table.data.iter_rows(named=True):
        sid = str(rec["station_id"])
        for spec in PRODUCT_SPECS:
            if not bool(rec[spec.listed_col]):
                continue
            if bool(rec[spec.witnessed_col]):
                availability = "available"
                reason: str | None = (
                    f"Empirically witnessed non-empty corrected-archive CSV for SMHI parameter {spec.native_id}"
                )
            elif bool(rec[spec.witnessed_empty_col]):
                availability = "unknown"
                reason = (
                    f"Listed in SMHI parameter/{spec.native_id}.json, but retained corrected-archive CSV "
                    "witness was header-only (0 rows); point-in-time emptiness does not prove permanent absence"
                )
            else:
                availability = "unknown"
                reason = (
                    f"Listed in SMHI parameter/{spec.native_id}.json without an exhaustive per-station "
                    "archive probe (avoiding mass downloads of unwindowed archives per SMHI fair-use policy)"
                )
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": sid,
                    "product_id": spec.product_id,
                    "availability": availability,
                    "availability_reason": reason,
                    "published_record_start_date": None,
                    "published_record_end_date": None,
                    "last_catalogue_check": checked_on,
                }
            )
    return (
        pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .with_columns(pl.col("availability").cast(AvailabilityDtype))
        .sort("station_id", "product_id")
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
) -> GeneratedSeSmhiCatalogue:
    """Build validated Format v4 ``se_smhi`` catalogue tables from ``native_table``."""
    stations = _build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, station_origins, native_table, stations)
    products = _build_products()
    station_products = _build_station_products(native_table, checked_on)
    provider_info = _build_provider_info(checked_on, provenance)
    source_descriptions = se_smhi_source_descriptions()
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )
    return GeneratedSeSmhiCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def write_catalogue(
    catalogue: GeneratedSeSmhiCatalogue,
    destination: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: Sequence[StationMetadataField] = STATION_METADATA_FIELDS,
) -> None:
    """Publish verified Format v4 ``se_smhi`` catalogue artifacts to ``destination``."""
    publish_catalogue_dir(
        Path(destination),
        provider_info=catalogue.provider_info,
        products=catalogue.products,
        stations=catalogue.stations,
        station_products=catalogue.station_products,
        provenance=catalogue.acquisition_provenance,
        origins=(STATION_CATALOGUE_ORIGINS,),
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=tuple(metadata_fields),
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
    )


def _read_selection_and_originals(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="se_smhi"),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    param_payloads: dict[str, object] = {}
    retrieved_at: RetrievedAt | None = None

    param_kind_map = {f"param_{pid}_stations": pid for pid in IN_SCOPE_PARAM_IDS}
    allowed_other_kinds = frozenset(
        {
            "terms_villkor",
            "terms_datapolicy",
            "iso_param1",
            "iso_param2",
            "iso_param10",
            "iso_param4",
            "portal_html",
            "portal_explorehydroobs_js",
            "xsd_hydroobs_v1",
            "xsd_portal",
            "docs_station_chunk_js",
            "docs_hydroobs_index_js",
            "docs_hydroobs_intro_js",
            "docs_hydroobs_common_js",
            "docs_hydroobs_parameter_js",
            "docs_hydroobs_period_js",
            "docs_hydroobs_data_js",
            "series_p4_s80278_csv",
            "series_p4_s80267_csv",
            "series_p4_s80288_csv",
            "series_p1_s1069_csv",
            "series_p10_s1069_csv",
            "series_p10_s10357_csv",
            "series_p10_s1890_csv",
        }
    )

    for cap in captures:
        kind = str(cap["kind"])
        rec = RecordingReference.model_validate(cap["recording"])
        if rec.repository_path != cap["body"]:
            raise FatalContractError(f"se_smhi selected body disagrees with recording identity for {kind!r}")
        body_bytes = read_original_recording(
            evidence_root,
            rec,
            input_receipt=input_receipt,
            label="se_smhi original",
        )
        recordings.append(rec)
        if kind in param_kind_map:
            pid = param_kind_map[kind]
            if pid in param_payloads:
                raise FatalContractError(f"se_smhi selection duplicates parameter {pid} stations capture")
            param_payloads[pid] = json.loads(body_bytes)
            if pid == "1":
                retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind not in allowed_other_kinds:
            raise FatalContractError(f"Unsupported se_smhi capture kind {kind!r}")

    if retrieved_at is None or set(param_payloads) != set(IN_SCOPE_PARAM_IDS):
        raise FatalContractError(
            "se_smhi selection requires all four in-scope parameter station captures (1, 2, 10, 4)"
        )

    witnesses = cast("list[dict[str, object]]", selection.get("observation_witnesses", []))
    witnessed_nonempty: set[tuple[str, str]] = set()
    witnessed_empty: set[tuple[str, str]] = set()
    for item in witnesses:
        sid = str(item["station_id"])
        pid = str(item["parameter_id"])
        if pid not in IN_SCOPE_PARAM_IDS:
            raise FatalContractError(f"Unsupported witness parameter_id {pid!r}")
        consumer_path = str(item["body"])
        raw = read_verified_input_bytes(
            evidence_root,
            consumer_path,
            input_receipt=input_receipt,
            label=f"se_smhi observation witness p{pid}/{sid}",
        )
        if csv_has_observations(raw):
            witnessed_nonempty.add((sid, pid))
        else:
            witnessed_empty.add((sid, pid))

    reconstructed = station_native_table(
        param_payloads,
        witnessed_nonempty=witnessed_nonempty,
        witnessed_empty=witnessed_empty,
        retrieved_at=retrieved_at,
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
) -> SeSmhiCatalogueSources:
    """Read an explicitly selected offline ``se_smhi`` build after exact member verification."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.providers.se_smhi.origins import build_acquisition_provenance

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"se_smhi required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("se_smhi retained native table differs from selected original reconstruction")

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
    return SeSmhiCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``se_smhi`` acquisition receipts and CSV witnesses with their facts."""
    supporting = selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=False,
    )
    witnesses = selection.get("observation_witnesses")
    if isinstance(witnesses, list):
        for raw_witness in witnesses:
            if isinstance(raw_witness, dict):
                witness = cast("dict[str, object]", raw_witness)
                body_path = witness.get("body")
                if isinstance(body_path, str):
                    supporting[body_path] = ("source.station_product.observation_witnesses",)
    return dict(sorted(supporting.items()))


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``se_smhi`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/se_smhi/official/selection.json")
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
        raise FatalContractError("se_smhi catalogue publication requires explicit --build-inputs")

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
