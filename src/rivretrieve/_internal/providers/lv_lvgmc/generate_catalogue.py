"""Offline station catalogue builder for Latvia LVĢMC (``lv_lvgmc``).

Derives ``native.parquet`` and the v4 packaged catalogue artifacts from the
retained ``data.gov.lv`` originals in ``RivRetrieve/verification-evidence``
(``maintenance/catalogue/lv_lvgmc/official/``). Keeps the 74 inland ``HD*``
surface-water stations and excludes the 10 coastal sea stations (which only
publish ``SEHL`` and ``SEDUT``).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputReceipt,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
from rivretrieve._internal.catalogues.inputs import (
    read_verified_input_bytes,
    verify_retained_input_files,
)
from rivretrieve._internal.catalogues.native import (
    NativeTable,
    RetrievedAt,
    read_native_table,
    stamp_native_table,
    write_native_table,
)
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
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError

from .config import (
    ARCHIVE_RESOURCE_ID,
    DATASTORE_SQL_URL,
    PACKAGE_SHOW_URL,
    PARAMETERS_CSV_URL,
    STATIONS_CSV_URL,
)
from .plugin import PROVIDER_ID as PROVIDER_ID
from .series import (
    IN_SCOPE_ABBREVIATIONS,
    PRODUCT_SPECS,
    SERIES_MAPPINGS,
    validate_station_id,
)

ATTESTED_STATIONS_RETRIEVED_AT = datetime(2026, 12, 18, 8, 49, 21, tzinfo=UTC)
ATTESTED_PARAMETERS_RETRIEVED_AT = datetime(2026, 12, 18, 8, 49, 22, tzinfo=UTC)
ATTESTED_PACKAGE_RETRIEVED_AT = datetime(2026, 12, 18, 8, 49, 22, tzinfo=UTC)
ATTESTED_ASSOCIATIONS_RETRIEVED_AT = datetime(2026, 12, 18, 8, 49, 24, tzinfo=UTC)
ATTESTED_LICENSE_TEXT = "CC0-1.0"

ASSOCIATIONS_QUERY_URL = (
    f"{DATASTORE_SQL_URL}?sql="
    f"SELECT%20%22STATION_ID%22%2C%20%22ABBREVIATION%22%2C%20COUNT%28%2A%29%20AS%20n_rows%2C%20"
    f"MIN%28%22DATETIME%22%29%20AS%20min_dt%2C%20MAX%28%22DATETIME%22%29%20AS%20max_dt%20"
    f"FROM%20%22{ARCHIVE_RESOURCE_ID}%22%20GROUP%20BY%20%22STATION_ID%22%2C%20%22ABBREVIATION%22%20"
    f"ORDER%20BY%20%22STATION_ID%22%2C%20%22ABBREVIATION%22"
)

PROVIDER_NAME = 'VSIA "Latvijas Vides, ģeoloģijas un meteoroloģijas centrs" (LVĢMC), data.gov.lv'

EXPECTED_STATION_COLUMNS = (
    "STATION_ID",
    "NAME",
    "BEGIN_DATE",
    "END_DATE",
    "LATITUDE",
    "LONGITUDE",
    "GAUSS1",
    "GAUSS2",
    "GEOGR1",
    "GEOGR2",
    "ELEVATION",
)
EXPECTED_PARAMETER_COLUMNS = (
    "ABBREVIATION",
    "EN_DESCRIPTION",
    "LV_DESCRIPTION",
    "SCALE",
    "LOWER_LIMIT",
    "UPPER_LIMIT",
    "MEASUREMENT_UNIT",
)

NATIVE_SCHEMA = pl.Schema(
    {
        "STATION_ID": pl.String,
        "NAME": pl.String,
        "BEGIN_DATE": pl.String,
        "END_DATE": pl.String,
        "LATITUDE": pl.String,
        "LONGITUDE": pl.String,
        "GAUSS1": pl.String,
        "GAUSS2": pl.String,
        "GEOGR1": pl.Float64,
        "GEOGR2": pl.Float64,
        "ELEVATION": pl.Float64,
        "ABBREVIATIONS": pl.List(pl.String),
    }
)


def _decode_csv(raw: bytes, *, expected_columns: tuple[str, ...], label: str) -> list[dict[str, str]]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise FatalContractError(f"{PROVIDER_ID} {label} is not valid UTF-8") from error
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames is None or tuple(reader.fieldnames) != expected_columns:
        raise FatalContractError(
            f"{PROVIDER_ID} {label} header mismatch: expected {expected_columns!r}, got {reader.fieldnames!r}"
        )
    rows: list[dict[str, str]] = []
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise FatalContractError(f"{PROVIDER_ID} {label} contains a malformed CSV row")
        rows.append(cast("dict[str, str]", row))
    return rows


def verify_parameters_csv(raw: bytes) -> None:
    """Confirm ``hidro_parametri.csv`` declares the expected units for ``LIMEN`` and ``WTEMD``."""
    rows = _decode_csv(raw, expected_columns=EXPECTED_PARAMETER_COLUMNS, label="hidro_parametri.csv")
    by_abbr = {row["ABBREVIATION"]: row for row in rows}
    for spec in PRODUCT_SPECS:
        entry = by_abbr.get(spec.abbreviation)
        if entry is None:
            raise FatalContractError(f"{PROVIDER_ID} hidro_parametri.csv is missing {spec.abbreviation!r}")
        if entry["MEASUREMENT_UNIT"] != spec.source_unit:
            raise FatalContractError(
                f"{PROVIDER_ID} {spec.abbreviation} unit mismatch: expected {spec.source_unit!r}, "
                f"got {entry['MEASUREMENT_UNIT']!r}"
            )


def parse_associations(raw: bytes) -> dict[str, tuple[str, ...]]:
    """Parse CKAN DataStore SQL ``(STATION_ID, ABBREVIATION)`` membership rows."""
    try:
        document = json.loads(raw)
    except (UnicodeDecodeError, ValueError) as error:
        raise FatalContractError(f"{PROVIDER_ID} archive_associations.json is not valid JSON") from error
    if not isinstance(document, dict) or document.get("success") is not True:
        raise FatalContractError(f"{PROVIDER_ID} archive_associations.json must have success=true")
    result = document.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("records"), list):
        raise FatalContractError(f"{PROVIDER_ID} archive_associations.json is missing result.records")
    by_station: dict[str, set[str]] = {}
    for item in result["records"]:
        if not isinstance(item, dict):
            raise FatalContractError(f"{PROVIDER_ID} association record must be an object")
        station_id = item.get("STATION_ID")
        abbr = item.get("ABBREVIATION")
        if not isinstance(station_id, str) or not isinstance(abbr, str):
            raise FatalContractError(f"{PROVIDER_ID} association record requires string STATION_ID and ABBREVIATION")
        if abbr in IN_SCOPE_ABBREVIATIONS:
            by_station.setdefault(station_id, set()).add(abbr)
    return {station: tuple(sorted(abbrs)) for station, abbrs in by_station.items()}


def _required_float(value: str, *, field: str, station_id: str) -> float:
    clean = value.strip()
    if not clean:
        raise FatalContractError(f"{PROVIDER_ID} station {station_id} is missing required numeric {field}")
    try:
        return float(clean)
    except ValueError as error:
        raise FatalContractError(f"{PROVIDER_ID} station {station_id} has invalid {field}: {value!r}") from error


def _optional_trimmed(value: str) -> str | None:
    clean = value.strip()
    return clean if clean else None


def station_native_table(
    stations_csv: bytes,
    associations_json: bytes,
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the 74-row inland ``HD*`` native station table from retained originals."""
    raw_rows = _decode_csv(stations_csv, expected_columns=EXPECTED_STATION_COLUMNS, label="hidro_stacijas.csv")
    associations = parse_associations(associations_json)

    parsed: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    for row in raw_rows:
        station_id = validate_station_id(row["STATION_ID"])
        if station_id in seen_ids:
            raise FatalContractError(f"{PROVIDER_ID} duplicate STATION_ID: {station_id!r}")
        seen_ids.add(station_id)
        if not station_id.startswith("HD"):
            if station_id in associations:
                raise FatalContractError(
                    f"{PROVIDER_ID} non-HD* station {station_id!r} unexpectedly publishes in-scope abbreviations "
                    f"{associations[station_id]!r}"
                )
            continue
        name = row["NAME"].strip()
        if not name:
            raise FatalContractError(f"{PROVIDER_ID} station {station_id!r} has a blank NAME")
        parsed.append(
            {
                "STATION_ID": station_id,
                "NAME": name,
                "BEGIN_DATE": row["BEGIN_DATE"],
                "END_DATE": row["END_DATE"],
                "LATITUDE": row["LATITUDE"],
                "LONGITUDE": row["LONGITUDE"],
                "GAUSS1": _optional_trimmed(row["GAUSS1"]),
                "GAUSS2": _optional_trimmed(row["GAUSS2"]),
                "GEOGR1": _required_float(row["GEOGR1"], field="GEOGR1", station_id=station_id),
                "GEOGR2": _required_float(row["GEOGR2"], field="GEOGR2", station_id=station_id),
                "ELEVATION": _required_float(row["ELEVATION"], field="ELEVATION", station_id=station_id),
                "ABBREVIATIONS": list(associations.get(station_id, ())),
            }
        )
    frame = pl.DataFrame(parsed, schema=NATIVE_SCHEMA).sort("STATION_ID")
    unknown_assoc = sorted(set(associations) - set(frame["STATION_ID"].to_list()))
    if unknown_assoc:
        raise FatalContractError(f"{PROVIDER_ID} archive associations reference unknown stations: {unknown_assoc!r}")
    return stamp_native_table(frame, retrieved_at)


def build_products() -> ProductCatalog:
    rows = [
        product_row(
            str(PROVIDER_ID), spec.product_id, spec.abbreviation, SERIES_MAPPINGS[spec.product_id].physical_facts()
        )
        for spec in PRODUCT_SPECS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_stations(native_table: NativeTable) -> StationCatalog:
    return (
        native_table.data.select(
            pl.lit(str(PROVIDER_ID)).alias("provider_id"),
            pl.col("STATION_ID").alias("station_id"),
            pl.col("GEOGR2").alias("latitude"),
            pl.col("GEOGR1").alias("longitude"),
            pl.lit("EPSG:4326").alias("crs"),
        )
        .sort("station_id")
        .cast(STATION_CATALOG_SCHEMA.polars_schema)
    )


def build_station_products(native_table: NativeTable, checked_on: date) -> StationProductCatalog:
    rows = []
    for station in native_table.data.iter_rows(named=True):
        present = set(station["ABBREVIATIONS"])
        for spec in PRODUCT_SPECS:
            available = spec.abbreviation in present
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": station["STATION_ID"],
                    "product_id": spec.product_id,
                    "availability": "available" if available else "unknown",
                    "availability_reason": (
                        "Witnessed in the 2026-12-18 hidro_arhiva_dati DataStore census (rolling 365-day window)"
                        if available
                        else "Not witnessed in the 2026-12-18 hidro_arhiva_dati DataStore census"
                    ),
                    "published_record_start_date": None,
                    "published_record_end_date": None,
                    "last_catalogue_check": checked_on,
                }
            )
    return pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema).with_columns(
        pl.col("availability").cast(AvailabilityDtype)
    )


def describe_station_products(native_table: NativeTable) -> SourceDescriptions:
    """Describe every witnessed LVĢMC source series grouped by product."""
    descriptions: list[SourceDescription] = []
    for spec in PRODUCT_SPECS:
        mapping = SERIES_MAPPINGS[spec.product_id]
        station_ids = tuple(
            sorted(
                row["STATION_ID"]
                for row in native_table.data.iter_rows(named=True)
                if spec.abbreviation in row["ABBREVIATIONS"]
            )
        )
        if not station_ids:
            continue
        identity = mapping.identity()
        descriptions.append(
            SourceDescription(
                product_id=spec.product_id,
                station_ids=station_ids,
                identity_key=(identity.namespace, identity.published_id),
                native_coordinate=spec.abbreviation,
                identity=identity,
                facts=(mapping.physical_facts(),),
            )
        )
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=tuple(descriptions))


def build_provider_info(
    checked_on: date,
    *,
    license: str | None,
    citation: str | None,
) -> dict[str, object]:
    return {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": checked_on.isoformat(),
        "license": license,
        "citation": citation,
    }


@dataclass(frozen=True)
class GeneratedLvLvgmcCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    source_descriptions: SourceDescriptions
    acquisition_provenance: AcquisitionProvenance
    station_metadata: pl.DataFrame | None = None


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    acquisition_provenance: AcquisitionProvenance,
    station_metadata: pl.DataFrame | None = None,
) -> GeneratedLvLvgmcCatalogue:
    """Assemble and validate the official ``lv_lvgmc`` catalogue tables."""
    if native_table.data.is_empty():
        raise FatalContractError(f"{PROVIDER_ID} native table must not be empty")
    if acquisition_provenance is None or acquisition_provenance.provider_id != str(PROVIDER_ID):
        raise FatalContractError(f"{PROVIDER_ID} catalogue requires its selected acquisition provenance")
    maximum_retrieved_at = native_table.data["retrieved_at"].max()
    if not isinstance(maximum_retrieved_at, datetime):
        raise FatalContractError(f"{PROVIDER_ID} native table has no valid retrieved_at values")
    checked_on = maximum_retrieved_at.date()
    products = build_products()
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)
    station_products = build_station_products(native_table, checked_on)
    statements = {
        statement.kind: statement.exact_text
        for source in acquisition_provenance.source_records
        for statement in source.statements
    }
    provider_info = build_provider_info(
        checked_on,
        license=statements.get("license"),
        citation=statements.get("citation"),
    )
    source_descriptions = describe_station_products(native_table)
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=acquisition_provenance,
        on_issue="raise",
    )
    return GeneratedLvLvgmcCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        source_descriptions=source_descriptions,
        acquisition_provenance=acquisition_provenance,
        station_metadata=station_metadata,
    )


def write_catalogue(
    catalogue: GeneratedLvLvgmcCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
) -> None:
    """Write the packaged v4 catalogue tables, metadata, provenance, and Croissant descriptor."""
    from rivretrieve._internal.catalogues.publication import publish_catalogue_dir

    from .origins import (
        STATION_CATALOGUE_ORIGINS,
        STATION_METADATA_FIELDS,
        STATION_METADATA_NOTICE,
    )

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
        metadata_fields=STATION_METADATA_FIELDS,
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
    )


@dataclass(frozen=True)
class CatalogueSources:
    """Verified retained inputs and derived provenance for an offline build."""

    native_table: NativeTable
    checked_on: date
    provenance: AcquisitionProvenance


def read_catalogue_sources(
    evidence_root: Path,
    *,
    input_receipt: object,
) -> CatalogueSources:
    """Read and verify retained ``lv_lvgmc`` originals and native table offline."""
    from . import origins

    if not isinstance(input_receipt, RetainedInputReceipt):
        raise FatalContractError(f"{PROVIDER_ID} catalogue build requires a RetainedInputReceipt")

    verify_retained_input_files(input_receipt, evidence_root)
    selected = {item.consumer_path: item for item in input_receipt.inputs}

    native_rel = f"maintenance/catalogue/{PROVIDER_ID}/official/native.parquet"
    stations_rel = f"maintenance/catalogue/{PROVIDER_ID}/official/hidro_stacijas.csv"
    params_rel = f"maintenance/catalogue/{PROVIDER_ID}/official/hidro_parametri.csv"
    package_rel = f"maintenance/catalogue/{PROVIDER_ID}/official/package_show.json"
    assoc_rel = f"maintenance/catalogue/{PROVIDER_ID}/official/archive_associations.json"

    native_member = selected.get(native_rel)
    if native_member is None:
        raise FatalContractError(f"{PROVIDER_ID} build requires native.parquet in input receipt")
    retained_native = read_native_table(
        evidence_root / native_rel,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )

    stations_bytes = read_verified_input_bytes(
        evidence_root, stations_rel, input_receipt=input_receipt, label=f"{PROVIDER_ID} retained input"
    )
    params_bytes = read_verified_input_bytes(
        evidence_root, params_rel, input_receipt=input_receipt, label=f"{PROVIDER_ID} retained input"
    )
    read_verified_input_bytes(
        evidence_root, package_rel, input_receipt=input_receipt, label=f"{PROVIDER_ID} retained input"
    )
    assoc_bytes = read_verified_input_bytes(
        evidence_root, assoc_rel, input_receipt=input_receipt, label=f"{PROVIDER_ID} retained input"
    )

    verify_parameters_csv(params_bytes)
    recomputed = station_native_table(
        stations_bytes,
        assoc_bytes,
        retrieved_at=RetrievedAt(ATTESTED_STATIONS_RETRIEVED_AT),
    )
    if not recomputed.data.equals(retained_native.data):
        raise FatalContractError(f"{PROVIDER_ID} recomputed native table differs from retained native.parquet")

    stations_recording = RecordingReference(
        recording_id=f"{PROVIDER_ID}-stations-csv",
        repository_path=stations_rel,
        source_url=STATIONS_CSV_URL,
        retrieved_at=ATTESTED_STATIONS_RETRIEVED_AT,
        media_type="text/csv; charset=utf-8",
        sha256=selected[stations_rel].sha256,
    )
    parameters_recording = RecordingReference(
        recording_id=f"{PROVIDER_ID}-parameters-csv",
        repository_path=params_rel,
        source_url=PARAMETERS_CSV_URL,
        retrieved_at=ATTESTED_PARAMETERS_RETRIEVED_AT,
        media_type="text/csv; charset=utf-8",
        sha256=selected[params_rel].sha256,
    )
    package_recording = RecordingReference(
        recording_id=f"{PROVIDER_ID}-package-show",
        repository_path=package_rel,
        source_url=PACKAGE_SHOW_URL,
        retrieved_at=ATTESTED_PACKAGE_RETRIEVED_AT,
        media_type="application/json; charset=utf-8",
        sha256=selected[package_rel].sha256,
    )
    associations_recording = RecordingReference(
        recording_id=f"{PROVIDER_ID}-archive-associations",
        repository_path=assoc_rel,
        source_url=ASSOCIATIONS_QUERY_URL,
        retrieved_at=ATTESTED_ASSOCIATIONS_RETRIEVED_AT,
        media_type="application/json; charset=utf-8",
        sha256=selected[assoc_rel].sha256,
    )
    provenance = origins.build_acquisition_provenance(
        stations_retrieved_at=ATTESTED_STATIONS_RETRIEVED_AT,
        native_identity=NativeTableIdentity(
            location_kind="retained",
            repository_path=native_rel,
            revision=origins.NATIVE_TABLE_REVISION,
            sha256=native_member.sha256,
            byte_size=native_member.byte_size,
        ),
        stations_recording=stations_recording,
        parameters_recording=parameters_recording,
        package_recording=package_recording,
        associations_recording=associations_recording,
        license_exact_text=ATTESTED_LICENSE_TEXT,
    )
    verify_provenance_statement_recordings(provenance, evidence_root)
    return CatalogueSources(
        native_table=retained_native,
        checked_on=ATTESTED_STATIONS_RETRIEVED_AT.date(),
        provenance=provenance,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Derive ``native.parquet`` or publish a packaged catalogue outside source checkouts."""
    parser = argparse.ArgumentParser(description=f"Generate {PROVIDER_ID} native or packaged catalogue artifacts.")
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("--native-out", type=Path, help="Output path for the derived native Parquet table.")
    destination.add_argument("--out", type=Path, help="New output directory outside source checkouts.")
    parser.add_argument("--stations-csv", type=Path)
    parser.add_argument("--parameters-csv", type=Path)
    parser.add_argument("--associations-json", type=Path)
    parser.add_argument("--retrieved-at", type=lambda value: RetrievedAt(datetime.fromisoformat(value)))
    parser.add_argument("--evidence-root", type=Path)
    parser.add_argument("--input-receipt", type=Path)
    parser.add_argument("--build-inputs", type=Path)
    args = parser.parse_args(argv)

    if args.native_out is not None:
        if not (args.stations_csv and args.parameters_csv and args.associations_json and args.retrieved_at):
            parser.error("--native-out requires --stations-csv, --parameters-csv, --associations-json, --retrieved-at")
        if args.evidence_root is not None or args.input_receipt is not None or args.build_inputs is not None:
            parser.error("--native-out cannot be combined with --evidence-root/--input-receipt/--build-inputs")
        verify_parameters_csv(args.parameters_csv.read_bytes())
        native = station_native_table(
            args.stations_csv.read_bytes(),
            args.associations_json.read_bytes(),
            retrieved_at=args.retrieved_at,
        )
        write_native_table(native, args.native_out)
        return 0

    if (
        args.stations_csv is not None
        or args.parameters_csv is not None
        or args.associations_json is not None
        or args.retrieved_at is not None
    ):
        parser.error(
            "--out cannot be combined with --stations-csv, --parameters-csv, --associations-json, or --retrieved-at"
        )
    if not (args.evidence_root and args.input_receipt and args.build_inputs):
        parser.error("--out requires --evidence-root, --input-receipt, and --build-inputs")

    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(
        CATALOGUE_PLUGIN,
        [
            "--evidence-root",
            str(args.evidence_root),
            "--input-receipt",
            str(args.input_receipt),
            "--build-inputs",
            str(args.build_inputs),
            "--out",
            str(args.out),
        ],
    )


if __name__ == "__main__":
    raise SystemExit(main())
