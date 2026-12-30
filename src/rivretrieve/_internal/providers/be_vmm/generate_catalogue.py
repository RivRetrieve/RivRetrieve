"""Offline transformations of Belgium (Flanders) Waterinfo VMM KiWIS station and timeseries inventories."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    RecordingReference,
    RetainedInputReceipt,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.issues import FatalContractError

from .plugin import PROVIDER_ID
from .series import (
    PRODUCT_SPECS,
    SPEC_BY_ROUTE_KEY,
    catalogue_product_rows,
    describe_associations,
)

EXCLUDED_HYDRAULIC_STRUCTURE_SITES: frozenset[str] = frozenset(
    {
        "AOW_KUNSTWERK",
        "AOW_SAMENWERKING_KUNSTWERKEN",
        "PROVINCIES_KUNSTWERKEN",
        "AOW_KUNSTWERKEN_IOT",
    }
)
EXCLUDED_NON_RIVER_SITES: frozenset[str] = frozenset(
    {
        "ARW_OVERSTORT",
        "AOW_VIRTUEEL",
        "SYSTEM_WERKMAP",
        "AOW_PLUVIO",
        "AOW_METEO",
        "AOW_BODEMVOCHT",
        "ALMC_DEPOSITIE",
        "ALMC_HITTE",
        "AIW_NITRAAT",
        "AOW_GRONDWATER",
        "AOW_OPPGRONDWATER",
        "AOW_PB_OPPGRONDWATER",
        "GEN_BEKKENS",
    }
)
EXCLUDED_SITES: frozenset[str] = EXCLUDED_HYDRAULIC_STRUCTURE_SITES | EXCLUDED_NON_RIVER_SITES

REQUIRED_TSLIST_SCOPES: frozenset[str] = frozenset(
    {
        "q_all",
        "wt_all",
        "h_15m",
        "h_hourly",
        "h_daily",
        "h_monthly",
        "h_yearly",
    }
)

_CATCHMENT_SIZE_PATTERN = re.compile(r"^([0-9]+),([0-9]+)\s*km²$")
_LICENSE_SCALAR = "modellicentie voor gratis hergebruik Vlaanderen v1.0"
_CITATION_SCALAR = (
    "Bij hergebruik van de data vermeld je steeds als bron de VMM-website "
    "(bv. https://vmm.vlaanderen.be,  https://waterinfo.vlaanderen.be, "
    "www.zonderisgezonder.be ...) waar je de data hebt verkregen."
)

STATION_SOURCE_SCHEMA = pl.Schema(
    {
        "station_no": pl.String,
        "station_id": pl.String,
        "station_name": pl.String,
        "station_longname": pl.String,
        "river_name": pl.String,
        "CATCHMENT_SIZE": pl.Float64,
        "CATCHMENT_SIZE_raw": pl.String,
        "station_latitude": pl.String,
        "station_longitude": pl.String,
        "station_georefsystem": pl.String,
        "Portal_Bekken": pl.String,
        "river_code": pl.String,
        "WTO_OBJECT": pl.String,
        "site_no": pl.String,
        "site_name": pl.String,
        "object_type": pl.String,
        "dataowner": pl.String,
        "dataprovider": pl.String,
        "station_status": pl.String,
        "STA_TOWN": pl.String,
        "station_gauge_datum": pl.String,
        "station_gauge_datum_unit": pl.String,
        "in_scope_listed_ts_count": pl.Int64,
    }
)

ASSOCIATION_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "product_id": pl.String,
        "ts_id": pl.String,
        "ts_name": pl.String,
        "ts_shortname": pl.String,
        "stationparameter_name": pl.String,
        "ts_unitsymbol": pl.String,
        "available": pl.Boolean,
    }
)


def parse_kiwis_table(raw_bytes: bytes, label: str) -> list[dict[str, str]]:
    """Decode one KiWIS tabular JSON ``[header, *rows]`` payload strictly."""
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FatalContractError(f"{PROVIDER_ID} KiWIS {label} payload is not valid UTF-8 JSON") from error
    if not isinstance(payload, list) or not payload:
        raise FatalContractError(f"{PROVIDER_ID} KiWIS {label} payload must be a non-empty JSON table")
    header_raw = payload[0]
    if (
        not isinstance(header_raw, list)
        or not header_raw
        or any(not isinstance(col, str) or not col for col in header_raw)
    ):
        raise FatalContractError(f"{PROVIDER_ID} KiWIS {label} table lacks a valid string header row")
    header = cast("list[str]", header_raw)
    rows: list[dict[str, str]] = []
    width = len(header)
    for idx, row in enumerate(payload[1:], start=1):
        if not isinstance(row, list) or len(row) != width:
            raise FatalContractError(f"{PROVIDER_ID} KiWIS {label} table row {idx} has unexpected shape")
        rows.append({str(col): "" if val is None else str(val) for col, val in zip(header, row, strict=True)})
    return rows


def parse_catchment_size(raw_value: str, *, station_no: str) -> float | None:
    """Parse ``CATCHMENT_SIZE`` in km2, mapping blanks and ``0,00 km²`` placeholders to null."""
    stripped = raw_value.strip()
    if not stripped:
        return None
    match = _CATCHMENT_SIZE_PATTERN.fullmatch(stripped)
    if match is None:
        raise FatalContractError(f"{PROVIDER_ID} station {station_no} has unsupported CATCHMENT_SIZE {raw_value!r}")
    numeric = float(f"{match.group(1)}.{match.group(2)}")
    if not math.isfinite(numeric) or numeric < 0.0:
        raise FatalContractError(f"{PROVIDER_ID} station {station_no} has non-finite CATCHMENT_SIZE {raw_value!r}")
    if numeric == 0.0:
        return None
    return numeric


def _opt_kiwis_str(row: Mapping[str, str], key: str, *, treat_placeholder_as_null: bool = True) -> str | None:
    value = row.get(key, "").strip()
    if not value:
        return None
    if treat_placeholder_as_null and value == "---":
        return None
    return value


def _parse_bounded_float(raw_value: str, label: str, *, low: float, high: float) -> float:
    stripped = raw_value.strip()
    if not stripped:
        raise FatalContractError(f"Missing required numeric field {label}")
    try:
        numeric = float(stripped)
    except ValueError as error:
        raise FatalContractError(f"Invalid numeric field {label}: {raw_value!r}") from error
    if not math.isfinite(numeric) or not (low <= numeric <= high):
        raise FatalContractError(f"Out-of-bounds {label}: {numeric!r}")
    return numeric


def station_native_and_associations(
    station_rows: Sequence[Mapping[str, str]],
    tslist_rows: Sequence[Mapping[str, str]],
    *,
    retrieved_at: RetrievedAt,
) -> tuple[NativeTable, pl.DataFrame]:
    """Build the verified VMM native station table and collision-free station-product associations."""
    raw_by_station_no: dict[str, Mapping[str, str]] = {}
    for row in station_rows:
        site_no = row.get("site_no", "").strip()
        if site_no in EXCLUDED_SITES:
            continue
        lat_raw = row.get("station_latitude", "").strip()
        lon_raw = row.get("station_longitude", "").strip()
        if not lat_raw or not lon_raw:
            continue
        sno = row.get("station_no", "").strip()
        if not sno:
            raise FatalContractError(f"{PROVIDER_ID} getStationList row lacks station_no")
        if sno in raw_by_station_no:
            raise FatalContractError(f"Duplicate eligible {PROVIDER_ID} station_no {sno!r} in getStationList")
        raw_by_station_no[sno] = row

    seen_ts_ids: dict[str, tuple[str, str, str, str]] = {}
    pair_rows: dict[tuple[str, str], tuple[int, dict[str, object]]] = {}

    for row in tslist_rows:
        sno = row.get("station_no", "").strip()
        if sno not in raw_by_station_no:
            continue
        pt_name = row.get("parametertype_name", "")
        param_name = row.get("stationparameter_name", "")
        ts_name = row.get("ts_name", "")
        ts_shortname = row.get("ts_shortname", "")
        spec = SPEC_BY_ROUTE_KEY.get((pt_name, param_name, ts_name))
        if spec is None:
            continue
        rank = spec.shortname_rank(ts_shortname)
        if rank is None:
            continue
        ts_id = row.get("ts_id", "").strip()
        unit = row.get("ts_unitsymbol", "").strip()
        if not ts_id:
            raise FatalContractError(f"{PROVIDER_ID} tslist row missing ts_id: {row!r}")
        if unit != spec.source_unit:
            raise FatalContractError(
                f"{PROVIDER_ID} ts_id={ts_id} ({sno} {ts_name}) unit {unit!r} contradicts expected {spec.source_unit!r}"
            )
        prev_ts = seen_ts_ids.get(ts_id)
        if prev_ts is not None:
            if prev_ts != (sno, param_name, ts_name, ts_shortname):
                raise FatalContractError(f"Conflicting KiWIS ts_id={ts_id} rows: {prev_ts!r}")
            continue
        seen_ts_ids[ts_id] = (sno, param_name, ts_name, ts_shortname)

        key = (sno, spec.product_id)
        assoc: dict[str, object] = {
            "station_id": sno,
            "product_id": spec.product_id,
            "ts_id": ts_id,
            "ts_name": ts_name,
            "ts_shortname": ts_shortname,
            "stationparameter_name": param_name,
            "ts_unitsymbol": unit,
            "available": True,
        }
        existing = pair_rows.get(key)
        if existing is not None:
            existing_rank, existing_assoc = existing
            if rank == existing_rank:
                raise FatalContractError(
                    f"Equal-rank duplicate ts_ids for {key!r}: {existing_assoc['ts_id']!r} and {ts_id!r}"
                )
            if rank < existing_rank:
                pair_rows[key] = (rank, assoc)
        else:
            pair_rows[key] = (rank, assoc)

    in_scope_by_station: dict[str, list[dict[str, object]]] = {}
    for (sno, _pid), (_rank, assoc) in pair_rows.items():
        in_scope_by_station.setdefault(sno, []).append(assoc)

    retained_stations: list[dict[str, object]] = []
    retained_associations: list[dict[str, object]] = []

    for sno, raw in sorted(raw_by_station_no.items()):
        station_assocs = in_scope_by_station.get(sno, [])
        if not station_assocs:
            continue

        lat_raw = raw.get("station_latitude", "").strip()
        lon_raw = raw.get("station_longitude", "").strip()
        _parse_bounded_float(lat_raw, f"{sno}.station_latitude", low=49.5, high=52.0)
        _parse_bounded_float(lon_raw, f"{sno}.station_longitude", low=2.4, high=6.5)

        georef = raw.get("station_georefsystem", "").strip()
        if georef != "Belge Lambert 72":
            raise FatalContractError(f"{PROVIDER_ID} gauge {sno} has unexpected station_georefsystem {georef!r}")

        sname = raw.get("station_name", "").strip()
        if not sname:
            raise FatalContractError(f"{PROVIDER_ID} gauge {sno} lacks non-blank station_name")

        catch_raw = raw.get("CATCHMENT_SIZE", "")
        catch_val = parse_catchment_size(catch_raw, station_no=sno)

        retained_associations.extend(station_assocs)
        retained_stations.append(
            {
                "station_no": sno,
                "station_id": raw.get("station_id", "").strip(),
                "station_name": sname,
                "station_longname": _opt_kiwis_str(raw, "station_longname"),
                "river_name": _opt_kiwis_str(raw, "river_name"),
                "CATCHMENT_SIZE": catch_val,
                "CATCHMENT_SIZE_raw": catch_raw,
                "station_latitude": lat_raw,
                "station_longitude": lon_raw,
                "station_georefsystem": georef,
                "Portal_Bekken": _opt_kiwis_str(raw, "Portal_Bekken"),
                "river_code": _opt_kiwis_str(raw, "river_code"),
                "WTO_OBJECT": _opt_kiwis_str(raw, "WTO_OBJECT"),
                "site_no": _opt_kiwis_str(raw, "site_no"),
                "site_name": _opt_kiwis_str(raw, "site_name"),
                "object_type": _opt_kiwis_str(raw, "object_type"),
                "dataowner": _opt_kiwis_str(raw, "dataowner"),
                "dataprovider": _opt_kiwis_str(raw, "dataprovider"),
                "station_status": _opt_kiwis_str(raw, "station_status"),
                "STA_TOWN": _opt_kiwis_str(raw, "STA_TOWN"),
                "station_gauge_datum": _opt_kiwis_str(raw, "station_gauge_datum"),
                "station_gauge_datum_unit": _opt_kiwis_str(raw, "station_gauge_datum_unit"),
                "in_scope_listed_ts_count": len(station_assocs),
            }
        )

    if not retained_stations:
        raise FatalContractError(f"{PROVIDER_ID} KiWIS inputs produced zero eligible gauges")

    native_df = pl.DataFrame(retained_stations, schema=STATION_SOURCE_SCHEMA).sort("station_no")
    assoc_df = pl.DataFrame(retained_associations, schema=ASSOCIATION_SCHEMA).sort("station_id", "product_id")
    return stamp_native_table(native_df, retrieved_at), assoc_df


def catalogue_tables(
    native: NativeTable,
    associations: pl.DataFrame,
    *,
    checked_on: date,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Build canonical VMM product, station, and station-product availability tables."""
    from rivretrieve._internal.catalogues.schemas import (
        PRODUCT_CATALOG_SCHEMA,
        STATION_CATALOG_SCHEMA,
        STATION_PRODUCT_CATALOG_SCHEMA,
        AvailabilityDtype,
        validate_catalogue,
    )

    stations = native.data.select(
        pl.lit(str(PROVIDER_ID)).alias("provider_id"),
        pl.col("station_no").alias("station_id"),
        pl.col("station_latitude").cast(pl.Float64).alias("latitude"),
        pl.col("station_longitude").cast(pl.Float64).alias("longitude"),
        pl.lit("EPSG:4326").alias("crs"),
    ).sort("station_id")

    station_set = set(stations["station_id"])
    if not set(associations["station_id"]) <= station_set:
        raise FatalContractError(f"{PROVIDER_ID} association references a station absent from canonical gauge scope")

    products = pl.DataFrame(catalogue_product_rows(), schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")
    if products.height != len(PRODUCT_SPECS):
        raise FatalContractError(f"{PROVIDER_ID} product catalogue row count disagrees with PRODUCT_SPECS")

    listed_pairs: set[tuple[str, str]] = {
        (str(row["station_id"]), str(row["product_id"]))
        for row in associations.filter(pl.col("available")).select("station_id", "product_id").iter_rows(named=True)
    }

    station_ids_list = stations["station_id"].to_list()
    product_ids_list = products["product_id"].to_list()
    n_products = len(product_ids_list)
    n_total = len(station_ids_list) * n_products

    col_station: list[str] = []
    col_product: list[str] = []
    col_avail: list[str] = []
    col_reason: list[str] = []
    avail_reason = (
        "Series listed in VMM KiWIS getTimeseriesList "
        "(per-series coverage omitted because KiWIS coverage queries time out on datasource=1)"
    )
    unavail_reason = "Series not listed for this station in VMM KiWIS getTimeseriesList"

    for station_id in station_ids_list:
        for product_id in product_ids_list:
            col_station.append(station_id)
            col_product.append(product_id)
            if (station_id, product_id) in listed_pairs:
                col_avail.append("available")
                col_reason.append(avail_reason)
            else:
                col_avail.append("unavailable")
                col_reason.append(unavail_reason)

    pairs = pl.DataFrame(
        {
            "provider_id": pl.repeat(str(PROVIDER_ID), n_total, dtype=pl.String, eager=True),
            "station_id": pl.Series("station_id", col_station, dtype=pl.String),
            "product_id": pl.Series("product_id", col_product, dtype=pl.String),
            "availability": pl.Series("availability", col_avail, dtype=pl.String).cast(AvailabilityDtype),
            "availability_reason": pl.Series("availability_reason", col_reason, dtype=pl.String),
            "published_record_start_date": pl.repeat(None, n_total, dtype=pl.Date, eager=True),
            "published_record_end_date": pl.repeat(None, n_total, dtype=pl.Date, eager=True),
            "last_catalogue_check": pl.repeat(checked_on, n_total, dtype=pl.Date, eager=True),
        },
        schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema,
    ).sort("station_id", "product_id")

    for frame, schema in (
        (products, PRODUCT_CATALOG_SCHEMA),
        (stations, STATION_CATALOG_SCHEMA),
        (pairs, STATION_PRODUCT_CATALOG_SCHEMA),
    ):
        validate_catalogue(frame, schema, on_issue="raise")
    return products, stations, pairs


def read_original(evidence_root: Path, reference: RecordingReference, *, input_receipt: RetainedInputReceipt) -> bytes:
    """Verify one explicitly selected publisher body before parsing it."""
    from rivretrieve._internal.catalogues.inputs import read_original_recording

    return read_original_recording(
        evidence_root, reference, input_receipt=input_receipt, label=f"{PROVIDER_ID} original"
    )


def _read_selection(evidence_root: Path, selection_path: str, input_receipt: RetainedInputReceipt) -> dict:
    from rivretrieve._internal.catalogues.inputs import read_selection_document

    return read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label=str(PROVIDER_ID))


def _read_selection_and_originals(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> tuple[dict, tuple[RecordingReference, ...], NativeTable, pl.DataFrame]:
    selection = _read_selection(evidence_root, selection_path, input_receipt)
    recordings: list[RecordingReference] = []
    station_rows: list[dict[str, str]] | None = None
    station_retrieved_at: datetime | None = None
    tslist_scopes: dict[str, list[dict[str, str]]] = {}

    for capture in selection["captures"]:
        kind = capture["kind"]
        reference = RecordingReference.model_validate(capture["recording"])
        if reference.repository_path != capture["body"]:
            raise FatalContractError(f"{PROVIDER_ID} selected body disagrees with recording identity for {kind!r}")
        raw = read_original(evidence_root, reference, input_receipt=input_receipt)
        recordings.append(reference)
        if kind in {"terms", "series_meaning"}:
            continue
        if kind == "station_list":
            if station_rows is not None:
                raise FatalContractError(f"{PROVIDER_ID} selection requires exactly one station_list capture")
            station_rows = parse_kiwis_table(raw, "station_list")
            station_retrieved_at = reference.retrieved_at
        elif kind == "tslist":
            scope = str(capture.get("scope", ""))
            if scope in tslist_scopes:
                raise FatalContractError(f"Duplicate {PROVIDER_ID} tslist scope {scope!r}")
            tslist_scopes[scope] = parse_kiwis_table(raw, f"tslist[{scope}]")
        else:
            raise FatalContractError(f"Unsupported {PROVIDER_ID} capture kind {kind!r}")

    if station_rows is None or station_retrieved_at is None:
        raise FatalContractError(f"{PROVIDER_ID} selection requires a station_list capture")
    if set(tslist_scopes) != REQUIRED_TSLIST_SCOPES:
        missing = sorted(REQUIRED_TSLIST_SCOPES - set(tslist_scopes))
        raise FatalContractError(f"{PROVIDER_ID} selection missing required tslist scopes: {missing!r}")

    all_tslist_rows = [row for scope in sorted(tslist_scopes) for row in tslist_scopes[scope]]
    native_table, associations = station_native_and_associations(
        station_rows,
        all_tslist_rows,
        retrieved_at=RetrievedAt(station_retrieved_at),
    )
    return selection, tuple(recordings), native_table, associations


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Derive verified native station rows from selected KiWIS captures without reading native.parquet."""
    _, _, native_table, _ = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    return native_table


@dataclass(frozen=True)
class CatalogueSources:
    native_table: NativeTable
    associations: pl.DataFrame
    provenance: AcquisitionProvenance
    checked_on: date


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> CatalogueSources:
    """Read an explicitly selected offline be_vmm build after exact member verification."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.catalogues.native import read_native_table

    from . import origins

    selection, recordings, recomputed_native, associations = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"{PROVIDER_ID} native table is absent from selected retained inputs")
    native_member = selected[native_path]
    retained_native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not retained_native.data.equals(recomputed_native.data):
        raise FatalContractError(f"{PROVIDER_ID} retained native table differs from recomputed KiWIS station snapshot")

    native_revision = selection.get("native_revision")
    checked_on_raw = selection.get("checked_on")
    if not isinstance(native_revision, str) or not isinstance(checked_on_raw, str):
        raise FatalContractError(f"{PROVIDER_ID} selection requires native_revision and checked_on strings")

    provenance = origins.build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path=native_path,
            revision=native_revision,
            sha256=native_member.sha256,
            byte_size=native_member.byte_size,
        ),
        recordings,
        acquisitions=tuple(
            AcquisitionRecord.model_validate(item)
            for item in cast("list[object]", selection["publication_acquisitions"])
        ),
        source_bindings=tuple(
            FactBinding.model_validate(item) for item in cast("list[object]", selection["source_bindings"])
        ),
        statements=tuple(
            SourceStatement.model_validate(item) for item in cast("list[object]", selection["statements"])
        ),
    )
    verify_provenance_statement_recordings(provenance, evidence_root)
    return CatalogueSources(
        native_table=retained_native,
        associations=associations,
        provenance=provenance,
        checked_on=date.fromisoformat(checked_on_raw),
    )


@dataclass(frozen=True)
class GeneratedBeVmmCatalogue:
    provider_info: dict[str, object]
    products: pl.DataFrame
    stations: pl.DataFrame
    station_products: pl.DataFrame
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    associations: pl.DataFrame,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedBeVmmCatalogue:
    """Assemble the official Belgium (Flanders) Waterinfo VMM (`be_vmm`) offline catalogue."""
    from rivretrieve._internal.catalogue_origins import enforce_catalogue_origins

    if native_table.data.drop("retrieved_at").schema != STATION_SOURCE_SCHEMA:
        raise FatalContractError(f"{PROVIDER_ID} native table does not match STATION_SOURCE_SCHEMA")
    if native_table.data.is_empty():
        raise FatalContractError(f"{PROVIDER_ID} native table must not be empty")

    products, stations, pairs = catalogue_tables(native_table, associations, checked_on=checked_on)
    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)
    if provenance is None or provenance.provider_id != str(PROVIDER_ID):
        raise FatalContractError(f"Official {PROVIDER_ID} catalogue requires its selected acquisition provenance")

    provider_info: dict[str, object] = {
        "provider_id": str(PROVIDER_ID),
        "name": "Vlaamse Milieumaatschappij (VMM) — Waterinfo.be",
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": checked_on.isoformat(),
        "license": _LICENSE_SCALAR,
        "citation": _CITATION_SCALAR,
    }
    return GeneratedBeVmmCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=pairs,
        acquisition_provenance=provenance,
        source_descriptions=describe_associations(associations),
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime be_vmm catalogue outside source checkouts."""
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(CATALOGUE_PLUGIN, argv)


if __name__ == "__main__":
    raise SystemExit(main())
