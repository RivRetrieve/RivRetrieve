"""Build the Panama Canal Authority (``pa_acp``) station catalogue offline from retained ACP recordings."""

from __future__ import annotations

import io
import json
import math
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputReceipt,
    SourceStatement,
    verified_source_terms,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.inputs import (
    read_original_recording,
    read_selection_document,
    require_selection_native_revision,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, read_native_table, stamp_native_table
from rivretrieve._internal.catalogues.plugin import BuiltCatalogue
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
)
from rivretrieve._internal.issues import FatalContractError

from .origins import build_acquisition_provenance
from .plugin import PROVIDER_ID
from .series import (
    MONTHLY_PROVISIONAL,
    PRODUCT_SPECS,
    describe_series,
    listed_series,
    physical_facts,
    verify_export_header,
)
from .station_metadata import project_station_metadata

PROVIDER_NAME = "Autoridad del Canal de Panamá (ACP)"

# ACP treats each of these as a river gauge and lists a continuous series in scope for it. The portal's
# location type does not decide this: "Hydrology Station" also covers lake gauges, locks and water plants.
ADMITTED_GAUGES: tuple[str, ...] = (
    "ALA",
    "BURA",
    "CAN",
    "CDL",
    "CHI",
    "CHR",
    "CNT",
    "CQA",
    "GRM",
    "GTC",
    "LMA",
    "PEL",
    "THE",
    "TIN",
)

NATIVE_SCHEMA = pl.Schema(
    {
        "LocationIdentifier": pl.String,
        "Location": pl.String,
        "LocX": pl.Float64,
        "LocY": pl.Float64,
        "in_yearbook_table_16": pl.Boolean,
        "Río o Lago o Mar": pl.String,
        "Área de drenaje": pl.Float64,
    }
)

_LISTING_REASON = (
    "Listed by ACP's portal; its listed start and end times do not establish continuous coverage "
    "and observation availability has not been verified"
)


@dataclass(frozen=True, slots=True)
class CatalogueSources:
    """Verified inputs for one offline build."""

    native_table: NativeTable
    series: pl.DataFrame
    provenance: AcquisitionProvenance
    checked_on: date


def _gauge_locations(payload: object) -> dict[str, Mapping[str, Any]]:
    if not isinstance(payload, dict):
        raise FatalContractError(f"{PROVIDER_ID} location list is not a JSON object")
    entries = payload.get("Data")
    if not isinstance(entries, list) or payload.get("Total") != len(entries):
        raise FatalContractError(f"{PROVIDER_ID} location list has no complete Data array")
    selected: dict[str, Mapping[str, Any]] = {}
    for entry in entries:
        identifier = entry["LocationIdentifier"]
        if identifier not in ADMITTED_GAUGES:
            continue
        if identifier in selected:
            raise FatalContractError(f"{PROVIDER_ID} location list has a duplicate {identifier}")
        selected[identifier] = entry
    if missing := sorted(set(ADMITTED_GAUGES) - selected.keys()):
        raise FatalContractError(f"{PROVIDER_ID} location list omits admitted gauges: {missing}")
    return selected


def station_native_table(
    locations: object,
    yearbook_rows: Sequence[Mapping[str, str]],
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Join each admitted portal location to its transcribed yearbook row, where one exists."""
    yearbook = {row["LocationIdentifier"]: row for row in yearbook_rows}
    if len(yearbook) != len(yearbook_rows):
        raise FatalContractError(f"{PROVIDER_ID} yearbook transcription repeats a gauge")
    if unknown := sorted(yearbook.keys() - set(ADMITTED_GAUGES)):
        raise FatalContractError(f"{PROVIDER_ID} yearbook transcription covers gauges not admitted: {unknown}")

    rows: list[dict[str, object]] = []
    for identifier, entry in sorted(_gauge_locations(locations).items()):
        name = entry.get("Location")
        if not isinstance(name, str) or not name:
            raise FatalContractError(f"{PROVIDER_ID} gauge {identifier} has no Location name")
        for column in ("LocX", "LocY"):
            value = entry.get(column)
            if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
                raise FatalContractError(f"{PROVIDER_ID} gauge {identifier} has no numeric {column}")
        detail = yearbook.get(identifier)
        rows.append(
            {
                "LocationIdentifier": identifier,
                "Location": name,
                "LocX": float(entry["LocX"]),
                "LocY": float(entry["LocY"]),
                "in_yearbook_table_16": detail is not None,
                "Río o Lago o Mar": None if detail is None else detail["Río o Lago o Mar"],
                "Área de drenaje": None if detail is None else float(detail["Área de drenaje"]),
            }
        )
    return stamp_native_table(pl.DataFrame(rows, schema=NATIVE_SCHEMA), retrieved_at)


def build_stations(native_table: NativeTable) -> StationCatalog:
    """Carry the portal's identifiers and positions unchanged."""
    return native_table.data.select(
        pl.lit(str(PROVIDER_ID)).alias("provider_id"),
        pl.col("LocationIdentifier").alias("station_id"),
        pl.col("LocY").alias("latitude"),
        pl.col("LocX").alias("longitude"),
        pl.lit("EPSG:4326").alias("crs"),
    ).sort("station_id")


def catalogue_products() -> ProductCatalog:
    """State what all series of a product share; monthly discharge stays provisional."""
    rows = [
        product_row(
            str(PROVIDER_ID),
            spec.product_id,
            spec.parameter_name,
            observed_property=spec.observed_property,
            unit="unknown",
        )
        if spec is MONTHLY_PROVISIONAL
        else product_row(str(PROVIDER_ID), spec.product_id, spec.parameter_name, physical_facts(spec))
        for spec in PRODUCT_SPECS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_station_products(series: pl.DataFrame, checked_on: date) -> StationProductCatalog:
    """List each gauge's quantities without turning listed dates into coverage."""
    rows = [
        {
            "provider_id": str(PROVIDER_ID),
            "station_id": station_id,
            "product_id": product_id,
            "availability": "unknown",
            "availability_reason": _LISTING_REASON,
            "published_record_start_date": None,
            "published_record_end_date": None,
            "last_catalogue_check": checked_on,
        }
        for station_id, product_id in series.select("station_id", "product_id").unique().iter_rows()
    ]
    return (
        pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .with_columns(pl.col("availability").cast(AvailabilityDtype))
        .sort("station_id", "product_id")
    )


def build_catalogue(
    native_table: NativeTable,
    station_origins: OriginDeclarations,
    *,
    series: pl.DataFrame,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> BuiltCatalogue:
    """Assemble the canonical ``pa_acp`` catalogue tables."""
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, station_origins, native_table, stations)
    metadata, field_catalog = project_station_metadata(native_table, stations)
    terms = verified_source_terms(provenance.source_records)
    return BuiltCatalogue(
        provider_info={
            "provider_id": str(PROVIDER_ID),
            "name": PROVIDER_NAME,
            "live_stations": False,
            "live_products": False,
            "live_station_products": False,
            "bulk_observations": "none",
            "catalogue_version": checked_on.isoformat(),
            "license": terms.get("license"),
            "citation": terms.get("citation"),
        },
        products=catalogue_products(),
        stations=stations,
        station_products=build_station_products(series, checked_on),
        acquisition_provenance=provenance,
        source_descriptions=describe_series(series),
        station_metadata=metadata,
        metadata_field_catalog=field_catalog,
    )


def _export_header(body: bytes) -> str:
    """Return the column header of the single CSV inside a portal export."""
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        (member,) = archive.namelist()
        lines = archive.read(member).decode("utf-8-sig").splitlines()
    return next(line for line in lines if line.startswith("Timestamp ("))


def _verify_exports(series: pl.DataFrame, exports: Mapping[str, bytes]) -> None:
    reviewed = series.filter(pl.col("product_id") != MONTHLY_PROVISIONAL.product_id)["DisplayText"]
    if exports.keys() != set(reviewed):
        raise FatalContractError(
            f"{PROVIDER_ID} selection needs one export per reviewed series: {sorted(exports.keys() ^ set(reviewed))}"
        )
    for display_text, body in exports.items():
        verify_export_header(series, display_text, _export_header(body))


def _read_originals(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> tuple[dict[str, Any], tuple[RecordingReference, ...], NativeTable, pl.DataFrame]:
    selection = read_selection_document(
        evidence_root, selection_path, input_receipt=input_receipt, label=str(PROVIDER_ID)
    )
    recordings: list[RecordingReference] = []
    locations: tuple[object, RetrievedAt] | None = None
    series_lists: dict[str, list[dict[str, Any]]] = {}
    exports: dict[str, bytes] = {}
    for capture in selection["captures"]:
        reference = RecordingReference.model_validate(capture["recording"])
        if reference.repository_path != capture["body"]:
            raise FatalContractError(f"{PROVIDER_ID} capture body disagrees with its recording identity")
        body = read_original_recording(evidence_root, reference, input_receipt=input_receipt, label=str(PROVIDER_ID))
        recordings.append(reference)
        match capture["kind"]:
            case "location_list" if locations is None:
                locations = (json.loads(body), RetrievedAt(reference.retrieved_at))
            case "series_list" if capture["station_id"] not in series_lists:
                series_lists[capture["station_id"]] = json.loads(body)
            case "series_export" if capture["display_text"] not in exports:
                exports[capture["display_text"]] = body
            case "yearbook" | "terms" | "daily_mean_comparison":
                pass
            case kind:
                raise FatalContractError(f"{PROVIDER_ID} selection has an unexpected or repeated {kind!r} capture")
    if locations is None or series_lists.keys() != set(ADMITTED_GAUGES):
        raise FatalContractError(f"{PROVIDER_ID} selection needs one location list and one series list per gauge")

    table = selection["yearbook_table_16"]
    if table["recording_id"] not in {item.recording_id for item in recordings}:
        raise FatalContractError(f"{PROVIDER_ID} yearbook transcription does not name a selected recording")
    native = station_native_table(locations[0], table["rows"], retrieved_at=locations[1])
    series = listed_series(series_lists)
    _verify_exports(series, exports)
    return selection, tuple(recordings), native, series


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Reconstruct the native table from the selected originals."""
    return _read_originals(evidence_root, selection_path=selection_path, input_receipt=input_receipt)[2]


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> CatalogueSources:
    """Verify the retained native table against the originals and assemble its provenance."""
    selection, recordings, reconstructed, series = _read_originals(
        evidence_root, selection_path=selection_path, input_receipt=input_receipt
    )
    native_path = selection["native_table"]
    member = next((item for item in input_receipt.inputs if item.consumer_path == native_path), None)
    if member is None:
        raise FatalContractError(f"{PROVIDER_ID} selected inputs omit the native table {native_path!r}")
    native = read_native_table(
        evidence_root / native_path, expected_sha256=member.sha256, expected_byte_size=member.byte_size
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError(f"{PROVIDER_ID} retained native table differs from its originals")
    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path=native_path,
            revision=require_selection_native_revision(selection, provider=str(PROVIDER_ID)),
            sha256=member.sha256,
            byte_size=member.byte_size,
        ),
        recordings,
        acquisitions=tuple(AcquisitionRecord.model_validate(item) for item in selection["publication_acquisitions"]),
        source_bindings=tuple(FactBinding.model_validate(item) for item in selection["source_bindings"]),
        statements=tuple(SourceStatement.model_validate(item) for item in selection["statements"]),
    )
    verify_provenance_statement_recordings(provenance, evidence_root)
    return CatalogueSources(native, series, provenance, date.fromisoformat(selection["checked_on"]))


def main(argv: list[str] | None = None) -> int:
    """Write a native candidate or a packaged catalogue outside source checkouts."""
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(CATALOGUE_PLUGIN, argv)


if __name__ == "__main__":
    raise SystemExit(main())
