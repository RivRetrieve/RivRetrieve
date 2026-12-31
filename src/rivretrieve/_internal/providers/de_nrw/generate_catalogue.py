"""Offline station catalogue and Format v4 metadata builder for Germany NRW LANUK OpenGeodata (``de_nrw``)."""

from __future__ import annotations

import csv
import io
import math
import struct
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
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
from rivretrieve._internal.catalogue_origins import NativeColumn, OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
from rivretrieve._internal.catalogues.inputs import (
    read_original_recording,
    read_selection_document,
    read_verified_input_bytes,
    require_selection_native_revision,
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

from .origins import (
    STATION_CATALOGUE_ORIGINS,
    DeNrwMixedCoordinateConversion,
    DeNrwMixedCrsConversion,
)
from .plugin import PROVIDER_ID
from .series import (
    PRODUCT_SPECS,
    catalogue_product_rows,
    describe_associations,
    parse_hydro_csv_filename,
)

__all__ = [
    "NATIVE_SOURCE_SCHEMA",
    "PROVIDER_ID",
    "DeNrwCatalogueSources",
    "GeneratedDeNrwCatalogue",
    "build_catalogue",
    "main",
    "parse_hydro_zip_cd_members",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
]

PROVIDER_NAME = "Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen (LANUK NRW)"

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "station_name": pl.String,
        "KOORDX": pl.Float64,
        "KOORDYY": pl.Float64,
        "hygon_latitude": pl.Float64,
        "hygon_longitude": pl.Float64,
        "EZG": pl.Float64,
        "Nullpunkt": pl.Float64,
        "Name": pl.String,
        "Betreiber": pl.String,
        "Datenpfleger": pl.String,
        "Zweck": pl.String,
        "Meldepegel": pl.String,
        "Errichtung": pl.Date,
        "Kommune": pl.String,
        "Kreis": pl.String,
        "GewS": pl.Float64,
        "has_discharge": pl.Boolean,
        "has_stage": pl.Boolean,
        "discharge_unit": pl.String,
        "stage_unit": pl.String,
        "metadata_source": pl.String,
    }
)


@dataclass(frozen=True, slots=True)
class DeNrwCatalogueSources:
    """Verified retained ``de_nrw`` native table, provenance, and check date."""

    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


@dataclass(frozen=True, slots=True)
class GeneratedDeNrwCatalogue:
    """Canonical ``de_nrw`` Format v4 catalogue tables and provenance ready for publication."""

    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped or stripped in {"NA", "#NV"}:
        return None
    return stripped


def _parse_float(value: str | None, *, field_name: str, context: str) -> float | None:
    cleaned = _clean_text(value)
    if cleaned is None:
        return None
    try:
        parsed = float(cleaned.replace(",", "."))
    except ValueError as exc:
        raise FatalContractError(f"{PROVIDER_ID} invalid float {cleaned!r} for {field_name} in {context}") from exc
    if not math.isfinite(parsed):
        raise FatalContractError(f"{PROVIDER_ID} non-finite float {cleaned!r} for {field_name} in {context}")
    return parsed


def _parse_yyyymmdd(value: str | None, *, context: str) -> date | None:
    cleaned = _clean_text(value)
    if cleaned is None:
        return None
    digits = cleaned.split(".")[0]
    if len(digits) != 8 or not digits.isdigit():
        raise FatalContractError(f"{PROVIDER_ID} invalid YYYYMMDD date {cleaned!r} in {context}")
    return date(int(digits[0:4]), int(digits[4:6]), int(digits[6:8]))


def parse_hydro_zip_cd_members(raw_bytes: bytes) -> tuple[str, ...]:
    """Extract CSV member filenames from a complete ZIP or HTTP-206 ZIP Central Directory tail buffer."""
    eocd = raw_bytes.rfind(b"PK\x05\x06")
    if eocd == -1 or eocd + 22 > len(raw_bytes):
        raise FatalContractError(f"{PROVIDER_ID} ZIP End-of-Central-Directory signature not found")
    cd_size, _cd_offset = struct.unpack("<II", raw_bytes[eocd + 12 : eocd + 20])
    cd_start = eocd - cd_size
    if cd_start < 0:
        raise FatalContractError(f"{PROVIDER_ID} ZIP Central Directory ({cd_size} B) exceeds tail buffer ({eocd} B)")
    members: list[str] = []
    pos = cd_start
    while pos < eocd:
        if raw_bytes[pos : pos + 4] != b"PK\x01\x02" or pos + 46 > eocd:
            raise FatalContractError(f"{PROVIDER_ID} malformed ZIP Central Directory header at offset {pos}")
        fn_len, ex_len, cm_len = struct.unpack("<HHH", raw_bytes[pos + 28 : pos + 34])
        fn_end = pos + 46 + fn_len
        if fn_end > eocd:
            raise FatalContractError(f"{PROVIDER_ID} truncated ZIP Central Directory entry at offset {pos}")
        members.append(raw_bytes[pos + 46 : fn_end].decode("utf-8"))
        pos = fn_end + ex_len + cm_len
    return tuple(members)


def _read_hydro_csv_zip(raw_zip: bytes) -> dict[str, dict[str, str]]:
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        csv_members = [name for name in zf.namelist() if name.lower().endswith(".csv")]
        if len(csv_members) != 1:
            raise FatalContractError(f"{PROVIDER_ID} expected 1 CSV in hydro station ZIP, found {csv_members!r}")
        text = zf.read(csv_members[0]).decode("cp1252")
    rows_by_id: dict[str, dict[str, str]] = {}
    for row in csv.DictReader(io.StringIO(text), delimiter=";"):
        sid = _clean_text(row.get("station_id"))
        if sid is None:
            # Drop the all-NA Emschereinzugsgebiet_NRW spatial-join artifact row.
            continue
        if not (sid.isascii() and sid.isdigit()):
            raise FatalContractError(f"{PROVIDER_ID} invalid station_id {sid!r} in hydro station CSV")
        if sid in rows_by_id:
            raise FatalContractError(f"{PROVIDER_ID} duplicate station_id {sid!r} in hydro station CSV")
        rows_by_id[sid] = row
    return rows_by_id


def _read_hydro_shape_zip(raw_zip: bytes) -> dict[str, dict[str, str]]:
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        dbf_members = [name for name in zf.namelist() if name.lower().endswith(".dbf")]
        if len(dbf_members) != 1:
            raise FatalContractError(f"{PROVIDER_ID} expected 1 DBF in hydro station Shapefile ZIP, found {dbf_members!r}")
        dbf = zf.read(dbf_members[0])
    num_rec = struct.unpack("<I", dbf[4:8])[0]
    hdr_len = struct.unpack("<H", dbf[8:10])[0]
    rec_len = struct.unpack("<H", dbf[10:12])[0]
    fields: list[tuple[str, int]] = []
    pos = 32
    while pos < hdr_len - 1 and dbf[pos] != 0x0D:
        fname = dbf[pos : pos + 11].split(b"\x00")[0].decode("ascii")
        flen = dbf[pos + 16]
        fields.append((fname, flen))
        pos += 32

    rows_by_id: dict[str, dict[str, str]] = {}
    offset = hdr_len
    for _ in range(num_rec):
        rec = dbf[offset : offset + rec_len]
        offset += rec_len
        if rec[0:1] == b"*":
            continue
        p = 1
        row: dict[str, str] = {}
        for fname, flen in fields:
            row[fname] = rec[p : p + flen].decode("cp1252", errors="replace").strip()
            p += flen
        raw_sid = row.get("statn_d", "").split(".")[0].strip()
        if not raw_sid or not raw_sid.isdigit():
            raise FatalContractError(f"{PROVIDER_ID} invalid statn_d {row.get('statn_d')!r} in hydro station DBF")
        if raw_sid in rows_by_id:
            raise FatalContractError(f"{PROVIDER_ID} duplicate statn_d {raw_sid!r} in hydro station DBF")
        rows_by_id[raw_sid] = row
    return rows_by_id


def _read_hygon_stations_txt(raw_bytes: bytes) -> dict[str, dict[str, str]]:
    text = raw_bytes.decode("utf-8")
    rows_by_id: dict[str, dict[str, str]] = {}
    for row in csv.DictReader(io.StringIO(text), delimiter=";"):
        sid = _clean_text(row.get("station_no"))
        if sid is None:
            continue
        if not (sid.isascii() and sid.isdigit()):
            raise FatalContractError(f"{PROVIDER_ID} invalid station_no {sid!r} in OpenHygon station table")
        if sid in rows_by_id:
            raise FatalContractError(f"{PROVIDER_ID} duplicate station_no {sid!r} in OpenHygon station table")
        rows_by_id[sid] = row
    return rows_by_id


def station_native_table(
    *,
    hydro_csv_zip: bytes,
    hydro_shape_zip: bytes,
    hygon_stations_txt: bytes,
    zip_cd_payloads: Mapping[str, bytes],
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Compose the deterministic ``de_nrw`` native table from retained station files and ZIP Central Directories."""
    if not zip_cd_payloads:
        raise FatalContractError(f"{PROVIDER_ID} native table requires at least one ZIP Central Directory payload")

    csv_by_id = _read_hydro_csv_zip(hydro_csv_zip)
    shape_by_id = _read_hydro_shape_zip(hydro_shape_zip)
    hygon_by_id = _read_hygon_stations_txt(hygon_stations_txt)

    q_units: dict[str, str] = {}
    w_units: dict[str, str] = {}
    archive_names: dict[str, str] = {}

    for key in sorted(zip_cd_payloads):
        for member in sorted(parse_hydro_zip_cd_members(zip_cd_payloads[key])):
            parsed = parse_hydro_csv_filename(member)
            archive_names.setdefault(parsed.station_id, parsed.station_name)
            unit_map = q_units if parsed.product_id == "discharge" else w_units
            prev_unit = unit_map.get(parsed.station_id)
            if prev_unit is not None and prev_unit != parsed.source_unit:
                raise FatalContractError(
                    f"{PROVIDER_ID} conflicting native {parsed.product_id} units for station "
                    f"{parsed.station_id!r}: {prev_unit!r} vs {parsed.source_unit!r}"
                )
            unit_map[parsed.station_id] = parsed.source_unit

    all_station_ids = sorted(set(q_units) | set(w_units))
    if not all_station_ids:
        raise FatalContractError(f"{PROVIDER_ID} no stations discovered across ZIP Central Directories")

    rows: list[dict[str, object]] = []
    for sid in all_station_ids:
        ctx = f"station {sid}"
        q_unit = q_units.get(sid)
        w_unit = w_units.get(sid)

        if sid in csv_by_id:
            rec = csv_by_id[sid]
            rows.append(
                {
                    "station_id": sid,
                    "station_name": _clean_text(rec.get("station_name")) or archive_names[sid],
                    "KOORDX": _parse_float(rec.get("KOORDX"), field_name="KOORDX", context=ctx),
                    "KOORDYY": _parse_float(rec.get("KOORDYY"), field_name="KOORDYY", context=ctx),
                    "hygon_latitude": None,
                    "hygon_longitude": None,
                    "EZG": _parse_float(rec.get("EZG"), field_name="EZG", context=ctx),
                    "Nullpunkt": _parse_float(rec.get("Nullpunkt"), field_name="Nullpunkt", context=ctx),
                    "Name": _clean_text(rec.get("Name")),
                    "Betreiber": _clean_text(rec.get("Betreiber")),
                    "Datenpfleger": _clean_text(rec.get("Datenpfleger")),
                    "Zweck": _clean_text(rec.get("Zweck")),
                    "Meldepegel": _clean_text(rec.get("Meldepegel")),
                    "Errichtung": _parse_yyyymmdd(rec.get("Errichtung"), context=ctx),
                    "Kommune": _clean_text(rec.get("Kommune")),
                    "Kreis": _clean_text(rec.get("Kreis")),
                    "GewS": _parse_float(rec.get("GewS"), field_name="GewS", context=ctx),
                    "has_discharge": q_unit is not None,
                    "has_stage": w_unit is not None,
                    "discharge_unit": q_unit,
                    "stage_unit": w_unit,
                    "metadata_source": "hydro_csv",
                }
            )
        elif sid in shape_by_id:
            rec = shape_by_id[sid]
            rows.append(
                {
                    "station_id": sid,
                    "station_name": _clean_text(rec.get("sttn_nm")) or archive_names[sid],
                    "KOORDX": _parse_float(rec.get("KOORDX"), field_name="KOORDX", context=ctx),
                    "KOORDYY": _parse_float(rec.get("KOORDYY"), field_name="KOORDYY", context=ctx),
                    "hygon_latitude": None,
                    "hygon_longitude": None,
                    "EZG": _parse_float(rec.get("EZG"), field_name="EZG", context=ctx),
                    "Nullpunkt": _parse_float(rec.get("Nllpnkt"), field_name="Nllpnkt", context=ctx),
                    "Name": None,
                    "Betreiber": _clean_text(rec.get("Betrebr")),
                    "Datenpfleger": _clean_text(rec.get("Dtnpflg")),
                    "Zweck": _clean_text(rec.get("Zweck")),
                    "Meldepegel": _clean_text(rec.get("Meldpgl")),
                    "Errichtung": _parse_yyyymmdd(rec.get("Errchtn"), context=ctx),
                    "Kommune": _clean_text(rec.get("Kommune")),
                    "Kreis": _clean_text(rec.get("Kreis")),
                    "GewS": _parse_float(rec.get("GewS"), field_name="GewS", context=ctx),
                    "has_discharge": q_unit is not None,
                    "has_stage": w_unit is not None,
                    "discharge_unit": q_unit,
                    "stage_unit": w_unit,
                    "metadata_source": "hydro_shape",
                }
            )
        elif sid in hygon_by_id:
            rec = hygon_by_id[sid]
            rows.append(
                {
                    "station_id": sid,
                    "station_name": _clean_text(rec.get("station_name")) or archive_names[sid],
                    "KOORDX": None,
                    "KOORDYY": None,
                    "hygon_latitude": _parse_float(
                        rec.get("station_latitude"), field_name="station_latitude", context=ctx
                    ),
                    "hygon_longitude": _parse_float(
                        rec.get("station_longitude"), field_name="station_longitude", context=ctx
                    ),
                    "EZG": None,
                    "Nullpunkt": None,
                    "Name": None,
                    "Betreiber": None,
                    "Datenpfleger": None,
                    "Zweck": None,
                    "Meldepegel": None,
                    "Errichtung": None,
                    "Kommune": None,
                    "Kreis": None,
                    "GewS": None,
                    "has_discharge": q_unit is not None,
                    "has_stage": w_unit is not None,
                    "discharge_unit": q_unit,
                    "stage_unit": w_unit,
                    "metadata_source": "hygon_fallback",
                }
            )
        else:
            rows.append(
                {
                    "station_id": sid,
                    "station_name": archive_names[sid],
                    "KOORDX": None,
                    "KOORDYY": None,
                    "hygon_latitude": None,
                    "hygon_longitude": None,
                    "EZG": None,
                    "Nullpunkt": None,
                    "Name": None,
                    "Betreiber": None,
                    "Datenpfleger": None,
                    "Zweck": None,
                    "Meldepegel": None,
                    "Errichtung": None,
                    "Kommune": None,
                    "Kreis": None,
                    "GewS": None,
                    "has_discharge": q_unit is not None,
                    "has_stage": w_unit is not None,
                    "discharge_unit": q_unit,
                    "stage_unit": w_unit,
                    "metadata_source": "archive_only",
                }
            )

    frame = pl.DataFrame(rows, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def _stations_from_native(native: NativeTable, origins: OriginDeclarations) -> StationCatalog:
    coord_conv = DeNrwMixedCoordinateConversion()
    crs_conv = DeNrwMixedCrsConversion()
    x_col = NativeColumn("KOORDX")
    y_col = NativeColumn("KOORDYY")
    station_rows: list[dict[str, object]] = []
    for row in native.data.sort("station_id").iter_rows(named=True):
        station_rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": str(row["station_id"]),
                "latitude": coord_conv.apply("latitude", y_col, row),
                "longitude": coord_conv.apply("longitude", x_col, row),
                "crs": crs_conv.apply("crs", x_col, row),
            }
        )
    stations: StationCatalog = pl.DataFrame(station_rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort(
        "station_id"
    )
    enforce_catalogue_origins(PROVIDER_ID, origins, native, stations)
    return stations


def _station_products_from_native(native: NativeTable, *, checked_on: date) -> StationProductCatalog:
    rows: list[dict[str, object]] = []
    for native_row in native.data.sort("station_id").iter_rows(named=True):
        sid = cast("str", native_row["station_id"])
        for spec in PRODUCT_SPECS:
            is_available = bool(native_row[spec.membership_column])
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": sid,
                    "product_id": spec.product_id,
                    "availability": "available" if is_available else "unavailable",
                    "availability_reason": spec.available_reason if is_available else spec.unavailable_reason,
                    "published_record_start_date": None,
                    "published_record_end_date": None,
                    "last_catalogue_check": checked_on,
                }
            )
    frame: StationProductCatalog = (
        pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .with_columns(pl.col("availability").cast(AvailabilityDtype))
        .sort("station_id", "product_id")
    )
    return frame


def build_catalogue(
    native: NativeTable,
    origins: OriginDeclarations = STATION_CATALOGUE_ORIGINS,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedDeNrwCatalogue:
    """Build canonical ``de_nrw`` Format v4 catalogue tables from a verified native table."""
    stations = _stations_from_native(native, origins)
    products: ProductCatalog = pl.DataFrame(
        catalogue_product_rows(), schema=PRODUCT_CATALOG_SCHEMA.polars_schema
    ).sort("product_id")
    station_products = _station_products_from_native(native, checked_on=checked_on)

    associations: list[tuple[str, str, str]] = []
    for native_row in native.data.sort("station_id").iter_rows(named=True):
        sid = cast("str", native_row["station_id"])
        for spec in PRODUCT_SPECS:
            if bool(native_row[spec.membership_column]):
                unit = native_row[spec.unit_column]
                if not isinstance(unit, str) or not unit:
                    raise FatalContractError(f"{PROVIDER_ID} missing {spec.unit_column} for available station {sid!r}")
                associations.append((sid, spec.product_id, unit))

    source_descriptions = describe_associations(associations)
    terms = verified_source_terms(provenance.source_records)
    provider_info: dict[str, object] = {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "catalogue_version": checked_on.isoformat(),
        "license": terms.get("license"),
        "citation": terms.get("citation"),
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": (
            "true: explicit download compiles LANUK NRW's 16-catchment hydro/q and hydro/w decade ZIP archives "
            "into a local native observation store; retrieval reads that store without network access or "
            "implicit download; no authentication required"
        ),
    }
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )
    return GeneratedDeNrwCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def _read_selection_and_originals(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = read_selection_document(
        evidence_root,
        selection_path,
        input_receipt=input_receipt,
        label=str(PROVIDER_ID),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])
    recordings: list[RecordingReference] = []
    capture_bytes_by_kind: dict[str, bytes] = {}
    for entry in captures:
        kind = cast("str", entry["kind"])
        rec = RecordingReference.model_validate(entry["recording"])
        if rec.repository_path != entry["body"]:
            raise FatalContractError(f"{PROVIDER_ID} selected body disagrees with recording identity for {kind!r}")
        raw = read_original_recording(
            evidence_root,
            rec,
            input_receipt=input_receipt,
            label=f"{PROVIDER_ID} original",
        )
        recordings.append(rec)
        capture_bytes_by_kind[kind] = raw

    for req_kind in ("hydro_stations_csv", "hydro_stations_shape", "hygon_stations_txt"):
        if req_kind not in capture_bytes_by_kind:
            raise FatalContractError(f"{PROVIDER_ID} selection missing required capture kind {req_kind!r}")

    cd_dir_rel = selection.get("zip_cd_root")
    cd_files = selection.get("zip_cd_files")
    if not isinstance(cd_dir_rel, str) or not isinstance(cd_files, list) or not cd_files:
        raise FatalContractError(f"{PROVIDER_ID} selection missing zip_cd_root or zip_cd_files")

    cd_payloads: dict[str, bytes] = {}
    for rel_item in cd_files:
        if not isinstance(rel_item, str):
            raise FatalContractError(f"{PROVIDER_ID} invalid zip_cd_files entry {rel_item!r}")
        consumer_path = f"{cd_dir_rel.rstrip('/')}/{rel_item}"
        cd_payloads[rel_item] = read_verified_input_bytes(
            evidence_root,
            consumer_path,
            input_receipt=input_receipt,
            label=f"{PROVIDER_ID} zip cd",
        )

    retrieved_at = RetrievedAt(datetime.fromisoformat(cast("str", selection["retrieved_at"])))
    reconstructed = station_native_table(
        hydro_csv_zip=capture_bytes_by_kind["hydro_stations_csv"],
        hydro_shape_zip=capture_bytes_by_kind["hydro_stations_shape"],
        hygon_stations_txt=capture_bytes_by_kind["hygon_stations_txt"],
        zip_cd_payloads=cd_payloads,
        retrieved_at=retrieved_at,
    )
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Reconstruct the deterministic ``de_nrw`` native table directly from verified retained originals."""
    _, _, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    return reconstructed


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> DeNrwCatalogueSources:
    """Read an explicitly selected offline ``de_nrw`` build after exact member verification."""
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

    native_revision = require_selection_native_revision(selection, provider=str(PROVIDER_ID))
    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path=native_path,
            revision=native_revision,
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
    return DeNrwCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``de_nrw`` acquisition receipts with the facts of their original bodies."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=False,
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``de_nrw`` catalogue outside source checkouts."""
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(CATALOGUE_PLUGIN, argv)


if __name__ == "__main__":
    raise SystemExit(main())
