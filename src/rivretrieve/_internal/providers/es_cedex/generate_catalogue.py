"""Offline station catalogue and Format v4 metadata builder for Spain MITECO & CEDEX (``es_cedex``)."""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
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
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
)
from rivretrieve._internal.catalogues.source_descriptions import generic_source_descriptions
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.es_cedex.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)

__all__ = [
    "BASIN_SLUGS",
    "NATIVE_SOURCE_SCHEMA",
    "PRODUCT_SPECS",
    "EsCedexCatalogueSources",
    "GeneratedEsCedexCatalogue",
    "ProductSpec",
    "build_catalogue",
    "main",
    "parse_afliq_availability",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
    "write_catalogue",
]

PROVIDER_ID = ProviderId("es_cedex")
PROVIDER_NAME = "MITECO & CEDEX Anuario de Aforos"

BASIN_SLUGS: tuple[str, ...] = (
    "cantabrico",
    "duero",
    "ebro",
    "galicia-costa",
    "guadalquivir",
    "guadiana",
    "jucar",
    "mino-sil",
    "segura",
    "tajo",
)


@dataclass(frozen=True, slots=True)
class ProductSpec:
    product_id: str
    observed_property: str
    unit: str
    native_id: str
    membership_column: str
    available_reason: str
    unavailable_reason: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        product_id="caudal",
        observed_property="discharge",
        unit="m3/s",
        native_id="caudal",
        membership_column="has_caudal",
        available_reason=(
            "Station has non-empty daily discharge values in the retained 2021-2022 CEDEX afliq.csv snapshot; "
            "continuous coverage across requested periods is not implied."
        ),
        unavailable_reason="Station has zero non-empty daily discharge values in the retained 2021-2022 CEDEX afliq.csv snapshot.",
    ),
    ProductSpec(
        product_id="altura",
        observed_property="stage",
        unit="m",
        native_id="altura",
        membership_column="has_altura",
        available_reason=(
            "Station has non-empty daily stage values in the retained 2021-2022 CEDEX afliq.csv snapshot; "
            "continuous coverage across requested periods is not implied."
        ),
        unavailable_reason="Station has zero non-empty daily stage values in the retained 2021-2022 CEDEX afliq.csv snapshot.",
    ),
)

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "indroea": pl.String,
        "basin_slug": pl.String,
        "lugar": pl.String,
        "corriente": pl.String,
        "gr_cuenca": pl.String,
        "munombre": pl.String,
        "prov_nombre": pl.String,
        "serv": pl.Int64,
        "suprest": pl.Float64,
        "suprcnc": pl.Float64,
        "alti": pl.Float64,
        "altimax": pl.Float64,
        "cod_saih": pl.String,
        "comentario": pl.String,
        "observ1": pl.String,
        "num_cuenca": pl.String,
        "muni_id": pl.String,
        "hoja_id": pl.String,
        "naa": pl.Int64,
        "naam": pl.Int64,
        "naai": pl.Int64,
        "xetrs89": pl.Float64,
        "yetrs89": pl.Float64,
        "xutm30": pl.String,
        "yutm30": pl.String,
        "longwgs84": pl.String,
        "latwgs84": pl.String,
        "has_caudal": pl.Boolean,
        "has_altura": pl.Boolean,
    }
)


@dataclass(frozen=True, slots=True)
class GeneratedEsCedexCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions | None = None


@dataclass(frozen=True, slots=True)
class EsCedexCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


def _clean_text(raw: str | None) -> str | None:
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped if stripped else None


def _parse_required_float(raw: str | None, field_name: str, station_id: str) -> float:
    cleaned = _clean_text(raw)
    if cleaned is None:
        raise FatalContractError(f"es_cedex station {station_id!r} missing required numeric field {field_name!r}")
    try:
        return float(cleaned)
    except ValueError as error:
        raise FatalContractError(
            f"es_cedex station {station_id!r} has non-numeric {field_name!r}: {raw!r}"
        ) from error


def _parse_optional_float(raw: str | None, field_name: str, station_id: str) -> float | None:
    cleaned = _clean_text(raw)
    if cleaned is None:
        return None
    try:
        return float(cleaned)
    except ValueError as error:
        raise FatalContractError(
            f"es_cedex station {station_id!r} has non-numeric {field_name!r}: {raw!r}"
        ) from error


def _parse_required_int(raw: str | None, field_name: str, station_id: str) -> int:
    cleaned = _clean_text(raw)
    if cleaned is None or not cleaned.isdigit():
        raise FatalContractError(f"es_cedex station {station_id!r} has invalid integer {field_name!r}: {raw!r}")
    return int(cleaned)


def _read_semicolon_csv_rows(raw: bytes, label: str) -> list[dict[str, str]]:
    text = raw.decode("iso-8859-1")
    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    if not reader.fieldnames:
        raise FatalContractError(f"es_cedex CSV {label!r} is missing a header row")
    return list(reader)


def _consume_afliq_stream(
    stream: io.TextIOBase,
    basin_slug: str,
    in_afliq: set[str],
    has_h: set[str],
    has_q: set[str],
) -> None:
    reader = csv.reader(stream, delimiter=";")
    header = next(reader, None)
    if header != ["indroea", "fecha", "altura", "caudal"]:
        raise FatalContractError(f"es_cedex unexpected afliq.csv header for basin {basin_slug!r}: {header!r}")
    for row in reader:
        if len(row) != 4:
            raise FatalContractError(
                f"es_cedex malformed afliq.csv row for basin {basin_slug!r}: expected 4 columns, got {len(row)}"
            )
        sid = row[0].strip()
        if not sid:
            raise FatalContractError(f"es_cedex blank indroea in afliq.csv for basin {basin_slug!r}")
        in_afliq.add(sid)
        if row[2].strip():
            has_h.add(sid)
        if row[3].strip():
            has_q.add(sid)


def parse_afliq_availability(
    afliq_sources: Mapping[str, bytes | Path],
    estaf_ids_by_basin: Mapping[str, set[str]],
) -> tuple[dict[str, tuple[bool, bool]], tuple[tuple[str, str], ...]]:
    """Stream-scan per-basin ``afliq.csv`` files for empirical ``(has_caudal, has_altura)`` presence."""
    availability: dict[str, tuple[bool, bool]] = {}
    orphans: list[tuple[str, str]] = []
    for basin_slug in sorted(estaf_ids_by_basin):
        if basin_slug not in afliq_sources:
            raise FatalContractError(f"es_cedex missing afliq.csv input for basin {basin_slug!r}")
        source = afliq_sources[basin_slug]
        has_q: set[str] = set()
        has_h: set[str] = set()
        in_afliq: set[str] = set()

        if isinstance(source, Path):
            with source.open("r", encoding="iso-8859-1", newline="") as handle:
                _consume_afliq_stream(handle, basin_slug, in_afliq, has_h, has_q)
        else:
            _consume_afliq_stream(
                io.StringIO(source.decode("iso-8859-1")),
                basin_slug,
                in_afliq,
                has_h,
                has_q,
            )

        estaf_ids = estaf_ids_by_basin[basin_slug]
        for orphan_id in sorted(in_afliq - estaf_ids):
            orphans.append((basin_slug, orphan_id))
        for sid in sorted(estaf_ids):
            if sid in availability:
                raise FatalContractError(f"es_cedex duplicate indroea {sid!r} across basins")
            availability[sid] = (sid in has_q, sid in has_h)
    return availability, tuple(orphans)


def station_native_table(
    basin_csvs: Mapping[str, Mapping[str, bytes]],
    availability_by_station: Mapping[str, tuple[bool, bool]],
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Compose the deterministic ``es_cedex`` native table from 10-basin CSVs and ``afliq.csv`` membership."""
    if not basin_csvs:
        raise FatalContractError("es_cedex native table requires at least one basin")
    rows: list[dict[str, object]] = []
    seen_ids: set[str] = set()

    for basin_slug in sorted(basin_csvs):
        tables = basin_csvs[basin_slug]
        for req in ("estaf", "cdr", "gr_cuenca", "muni", "prov"):
            if req not in tables:
                raise FatalContractError(f"es_cedex missing {req}.csv for basin {basin_slug!r}")

        estaf_rows = _read_semicolon_csv_rows(tables["estaf"], f"{basin_slug}/estaf.csv")
        cdr_rows = _read_semicolon_csv_rows(tables["cdr"], f"{basin_slug}/cdr.csv")
        gr_rows = _read_semicolon_csv_rows(tables["gr_cuenca"], f"{basin_slug}/gr_cuenca.csv")
        muni_rows = _read_semicolon_csv_rows(tables["muni"], f"{basin_slug}/muni.csv")
        prov_rows = _read_semicolon_csv_rows(tables["prov"], f"{basin_slug}/prov.csv")

        cdr_by_cuenca: dict[str, str] = {}
        for rec in cdr_rows:
            key = _clean_text(rec.get("num_cuenca"))
            name = _clean_text(rec.get("corriente"))
            if key is None or name is None:
                continue
            prev = cdr_by_cuenca.get(key)
            if prev is not None and prev != name:
                raise FatalContractError(
                    f"es_cedex conflicting corriente for num_cuenca={key!r} in {basin_slug!r}: {prev!r} vs {name!r}"
                )
            cdr_by_cuenca[key] = name

        gr_names = {
            cleaned for rec in gr_rows if (cleaned := _clean_text(rec.get("gr_cuenca"))) is not None
        }
        if len(gr_names) != 1:
            raise FatalContractError(f"es_cedex expected 1 gr_cuenca name for {basin_slug!r}, found {sorted(gr_names)!r}")
        gr_cuenca_name = next(iter(gr_names))

        muni_by_id: dict[str, tuple[str, str]] = {}
        for rec in muni_rows:
            mid = _clean_text(rec.get("muni_id"))
            mname = _clean_text(rec.get("munombre"))
            pid = _clean_text(rec.get("prov_id"))
            if mid is not None and mname is not None and pid is not None:
                prev_muni = muni_by_id.get(mid)
                if prev_muni is not None and prev_muni != (mname, pid):
                    raise FatalContractError(
                        f"es_cedex conflicting muni mapping for muni_id={mid!r} in {basin_slug!r}: {prev_muni!r} vs {(mname, pid)!r}"
                    )
                muni_by_id[mid] = (mname, pid)

        prov_by_id: dict[str, str] = {}
        for rec in prov_rows:
            pid = _clean_text(rec.get("prov_id"))
            pname = _clean_text(rec.get("prov_nombre"))
            if pid is not None and pname is not None:
                prev_prov = prov_by_id.get(pid)
                if prev_prov is not None and prev_prov != pname:
                    raise FatalContractError(
                        f"es_cedex conflicting prov mapping for prov_id={pid!r} in {basin_slug!r}: {prev_prov!r} vs {pname!r}"
                    )
                prov_by_id[pid] = pname

        for rec in estaf_rows:
            sid = _clean_text(rec.get("indroea"))
            if sid is None or not sid.isdigit():
                raise FatalContractError(f"es_cedex invalid indroea {rec.get('indroea')!r} in {basin_slug!r}")
            if sid in seen_ids:
                raise FatalContractError(f"es_cedex duplicate station_id {sid!r}")
            seen_ids.add(sid)

            num_cuenca = _clean_text(rec.get("num_cuenca"))
            if num_cuenca is None or num_cuenca not in cdr_by_cuenca:
                raise FatalContractError(
                    f"es_cedex station {sid!r} references unknown num_cuenca={num_cuenca!r} in {basin_slug!r}"
                )
            muni_id = _clean_text(rec.get("muni_id"))
            if muni_id is None or muni_id not in muni_by_id:
                raise FatalContractError(
                    f"es_cedex station {sid!r} references unknown muni_id={muni_id!r} in {basin_slug!r}"
                )
            munombre, prov_id = muni_by_id[muni_id]
            if prov_id not in prov_by_id:
                raise FatalContractError(
                    f"es_cedex station {sid!r} references unknown prov_id={prov_id!r} in {basin_slug!r}"
                )
            if sid not in availability_by_station:
                raise FatalContractError(f"es_cedex missing afliq.csv availability entry for station {sid!r}")
            has_caudal, has_altura = availability_by_station[sid]

            serv = _parse_required_int(rec.get("serv"), "serv", sid)
            if serv not in (0, 1):
                raise FatalContractError(f"es_cedex unexpected serv value {serv!r} for station {sid!r}")

            rows.append(
                {
                    "station_id": sid,
                    "indroea": sid,
                    "basin_slug": basin_slug,
                    "lugar": _clean_text(rec.get("lugar")),
                    "corriente": cdr_by_cuenca[num_cuenca],
                    "gr_cuenca": gr_cuenca_name,
                    "munombre": munombre,
                    "prov_nombre": prov_by_id[prov_id],
                    "serv": serv,
                    "suprest": _parse_required_float(rec.get("suprest"), "suprest", sid),
                    "suprcnc": _parse_required_float(rec.get("suprcnc"), "suprcnc", sid),
                    "alti": _parse_optional_float(rec.get("alti"), "alti", sid),
                    "altimax": _parse_optional_float(rec.get("altimax"), "altimax", sid),
                    "cod_saih": _clean_text(rec.get("cod_saih")),
                    "comentario": _clean_text(rec.get("comentario")),
                    "observ1": _clean_text(rec.get("observ1")),
                    "num_cuenca": num_cuenca,
                    "muni_id": muni_id,
                    "hoja_id": _clean_text(rec.get("hoja_id")),
                    "naa": _parse_required_int(rec.get("naa"), "naa", sid),
                    "naam": _parse_required_int(rec.get("naam"), "naam", sid),
                    "naai": _parse_required_int(rec.get("naai"), "naai", sid),
                    "xetrs89": _parse_required_float(rec.get("xetrs89"), "xetrs89", sid),
                    "yetrs89": _parse_required_float(rec.get("yetrs89"), "yetrs89", sid),
                    "xutm30": _clean_text(rec.get("xutm30")),
                    "yutm30": _clean_text(rec.get("yutm30")),
                    "longwgs84": _clean_text(rec.get("longwgs84")),
                    "latwgs84": _clean_text(rec.get("latwgs84")),
                    "has_caudal": bool(has_caudal),
                    "has_altura": bool(has_altura),
                }
            )

    if not rows:
        raise FatalContractError("es_cedex native table contains zero stations")
    frame = pl.DataFrame(rows, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def _build_products() -> ProductCatalog:
    return pl.DataFrame(
        [
            product_row(
                PROVIDER_ID,
                spec.product_id,
                spec.native_id,
                observed_property=spec.observed_property,
                unit=spec.unit,
                frequency="unknown",
                statistic="unknown",
                period_type="unknown",
                period_anchor="unknown",
            )
            for spec in PRODUCT_SPECS
        ],
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    ).sort("product_id")


def _build_stations(native_table: NativeTable, origin_declarations: OriginDeclarations) -> StationCatalog:
    lat_decl = origin_declarations["latitude"]
    lon_decl = origin_declarations["longitude"]
    crs_decl = origin_declarations["crs"]
    rows: list[dict[str, object]] = []
    for native_row in native_table.data.sort("station_id").iter_rows(named=True):
        rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": native_row["station_id"],
                "latitude": lat_decl.conversion.apply("latitude", lat_decl.native_column, native_row),
                "longitude": lon_decl.conversion.apply("longitude", lon_decl.native_column, native_row),
                "crs": crs_decl.conversion.apply("crs", crs_decl.native_column, native_row),
            }
        )
    stations = pl.DataFrame(rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort("station_id")
    enforce_catalogue_origins(PROVIDER_ID, origin_declarations, native_table, stations)
    return stations


def _build_station_products(native_table: NativeTable, *, checked_on: date) -> StationProductCatalog:
    rows: list[dict[str, object]] = []
    for native_row in native_table.data.sort("station_id").iter_rows(named=True):
        sid = native_row["station_id"]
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
    return pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema).with_columns(
        pl.col("availability").cast(AvailabilityDtype)
    ).sort("station_id", "product_id")


def build_catalogue(
    native_table: NativeTable,
    origin_declarations: OriginDeclarations,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedEsCedexCatalogue:
    """Build canonical Format v4 ``es_cedex`` catalogue tables from a verified native table."""
    products = _build_products()
    stations = _build_stations(native_table, origin_declarations)
    station_products = _build_station_products(native_table, checked_on=checked_on)
    terms = verified_source_terms(provenance.source_records)
    provider_info: dict[str, object] = {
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
    artifact = packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
    )
    source_descriptions = generic_source_descriptions(artifact, None)
    return GeneratedEsCedexCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def write_catalogue(
    catalogue: GeneratedEsCedexCatalogue,
    output_dir: Path,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: Sequence[StationMetadataField] = STATION_METADATA_FIELDS,
    metadata_notice: str = STATION_METADATA_NOTICE,
) -> Path:
    """Write Format v4 canonical ``es_cedex`` catalogue, station metadata, provenance, and Croissant descriptor."""
    publish_catalogue_dir(
        output_dir,
        provider_info=catalogue.provider_info,
        products=catalogue.products,
        stations=catalogue.stations,
        station_products=catalogue.station_products,
        provenance=catalogue.acquisition_provenance,
        origins=(STATION_CATALOGUE_ORIGINS,),
        source_descriptions=catalogue.source_descriptions,
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=tuple(metadata_fields),
        station_metadata_notice=metadata_notice,
    )
    return output_dir


def _read_selection_and_originals(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = read_selection_document(evidence_root, selection_path, input_receipt=input_receipt)
    captures = cast("list[dict[str, object]]", selection["captures"])
    recordings: list[RecordingReference] = []
    for capture in captures:
        rec = RecordingReference.model_validate(capture["recording"])
        read_original_recording(evidence_root, rec, input_receipt=input_receipt)
        recordings.append(rec)

    basin_files = cast("dict[str, dict[str, str]]", selection["basin_csvs"])
    afliq_files = cast("dict[str, str]", selection["afliq_csvs"])
    if tuple(sorted(basin_files)) != BASIN_SLUGS:
        raise FatalContractError(f"es_cedex selection basin_csvs keys mismatch: {sorted(basin_files)!r}")
    if tuple(sorted(afliq_files)) != BASIN_SLUGS:
        raise FatalContractError(f"es_cedex selection afliq_csvs keys mismatch: {sorted(afliq_files)!r}")

    basin_csvs: dict[str, dict[str, bytes]] = {}
    estaf_ids_by_basin: dict[str, set[str]] = {}
    for basin_slug in sorted(basin_files):
        table_paths = basin_files[basin_slug]
        basin_csvs[basin_slug] = {}
        for table_name in ("estaf", "cdr", "gr_cuenca", "muni", "prov"):
            rel_path = table_paths[table_name]
            raw = read_verified_input_bytes(evidence_root, rel_path, input_receipt=input_receipt)
            basin_csvs[basin_slug][table_name] = raw
            if table_name == "estaf":
                estaf_rows = _read_semicolon_csv_rows(raw, f"{basin_slug}/estaf.csv")
                estaf_ids_by_basin[basin_slug] = {
                    cleaned for r in estaf_rows if (cleaned := _clean_text(r.get("indroea"))) is not None
                }

    selected = {item.consumer_path: item for item in input_receipt.inputs}
    afliq_paths: dict[str, Path] = {}
    for basin_slug in sorted(afliq_files):
        rel_path = afliq_files[basin_slug]
        if rel_path not in selected:
            raise FatalContractError(f"es_cedex required afliq input {rel_path!r} is absent from selected inputs")
        afliq_paths[basin_slug] = evidence_root / rel_path

    availability, orphans = parse_afliq_availability(afliq_paths, estaf_ids_by_basin)
    if orphans:
        raise FatalContractError(f"es_cedex afliq.csv contains orphan station IDs absent from estaf.csv: {orphans[:5]!r}")

    retrieved_at = RetrievedAt(datetime.fromisoformat(cast("str", selection["retrieved_at"])))
    reconstructed = station_native_table(basin_csvs, availability, retrieved_at=retrieved_at)
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Reconstruct the deterministic ``es_cedex`` native table directly from verified retained originals."""
    _, _, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    return reconstructed


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> EsCedexCatalogueSources:
    """Read an explicitly selected offline ``es_cedex`` build after exact member verification."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.providers.es_cedex.origins import build_acquisition_provenance

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"es_cedex required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("es_cedex retained native table differs from selected original reconstruction")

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
    return EsCedexCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``es_cedex`` acquisition receipts with the facts of their original bodies."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=False,
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``es_cedex`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/es_cedex/official/selection.json")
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
        raise FatalContractError("es_cedex catalogue publication requires explicit --build-inputs")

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
