"""Offline station catalogue and Format v4 metadata builder for Germany (Schleswig-Holstein) LfU SH Pegel (``de_sh``)."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, cast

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
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
)
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.issues import FatalContractError

from .plugin import PROVIDER_ID
from .series import describe_catalogue_placeholders

__all__ = [
    "NATIVE_SOURCE_SCHEMA",
    "DeShCatalogueSources",
    "GeneratedDeShCatalogue",
    "build_catalogue",
    "main",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
]

PROVIDER_NAME = "Landesamt für Umwelt des Landes Schleswig-Holstein (LfU SH)"
_BOILERPLATE_TAGS = frozenset({"Pegel", "Abfluss", "Wasserstand", "in Betrieb", "stillgelegt"})
_STATUS_TAGS = frozenset({"in Betrieb", "stillgelegt"})
_EXCLUDED_WATER_BODIES = frozenset({"Nordsee", "Salzwasserbiotop Beltringharde"})
_URI_RE = re.compile(r"^http://lfu\.landsh\.de/pegel/(\d{6})/(Abfluss|Wasserstand)$")
_SH_LAT_BOUNDS = (53.0, 55.2)
_SH_LON_BOUNDS = (7.5, 11.5)
_LLUR_CONSISTENCY_FIELDS = (
    "gewaesser",
    "gewaesserfolge",
    "einzugsgebiet",
    "stillgelegtAm",
    "pnp",
    "pnp_gueltig_ab",
)

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "station_name": pl.String,
        "water_body_name": pl.String,
        "betriebsstatus": pl.String,
        "contact_name": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "latitude_raw": pl.Float64,
        "longitude_raw": pl.Float64,
        "has_llur_stammdaten": pl.Boolean,
        "einzugsgebiet": pl.Float64,
        "gewaesserfolge": pl.String,
        "stillgelegtAm": pl.Date,
        "pnp": pl.Float64,
        "pnp_gueltig_ab": pl.Date,
        "has_abfluss": pl.Boolean,
        "has_wasserstand": pl.Boolean,
        "abfluss_csv_url": pl.String,
        "wasserstand_csv_url": pl.String,
    }
)


@dataclass(frozen=True, slots=True)
class GeneratedDeShCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions
    station_metadata: pl.DataFrame
    metadata_field_catalog: list[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class DeShCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


def _as_dict(value: object) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return cast("dict[str, Any]", value)
    return None


_DECIMAL_RE = re.compile(r"\A-?[0-9]+(?:\.[0-9]+)?\Z")


def _parse_optional_float(raw: str, *, field: str, station_id: str) -> float | None:
    text = raw.strip()
    if not text:
        return None
    if _DECIMAL_RE.fullmatch(text) is None:
        raise FatalContractError(f"{PROVIDER_ID} station {station_id} invalid float {field!r}: {raw!r}")
    try:
        value = float(text)
    except ValueError as exc:
        raise FatalContractError(f"{PROVIDER_ID} station {station_id} invalid float {field!r}: {raw!r}") from exc
    if not math.isfinite(value):
        raise FatalContractError(f"{PROVIDER_ID} station {station_id} non-finite float {field!r}: {raw!r}")
    return value


def _parse_optional_iso_date(raw: str, *, field: str, station_id: str) -> date | None:
    text = raw.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise FatalContractError(f"{PROVIDER_ID} station {station_id} invalid ISO date {field!r}: {raw!r}") from exc


def _parse_llur_csv(llur_csv_bytes: bytes) -> dict[str, dict[str, str]]:
    try:
        text = llur_csv_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FatalContractError(f"{PROVIDER_ID} LLUR pegel.csv must be valid UTF-8") from exc

    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    required = {"pegelNummer", *_LLUR_CONSISTENCY_FIELDS}
    if reader.fieldnames is None or not required.issubset(set(reader.fieldnames)):
        raise FatalContractError(f"{PROVIDER_ID} LLUR pegel.csv missing required columns: {sorted(required)!r}")

    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in reader:
        station_id = (row.get("pegelNummer") or "").strip()
        if not station_id:
            raise FatalContractError(f"{PROVIDER_ID} LLUR pegel.csv contains blank pegelNummer")
        grouped[station_id].append({k: (v or "").strip() for k, v in row.items() if k is not None})

    result: dict[str, dict[str, str]] = {}
    for station_id, rows in grouped.items():
        first = rows[0]
        for other in rows[1:]:
            for field in _LLUR_CONSISTENCY_FIELDS:
                if first[field] != other[field]:
                    raise FatalContractError(
                        f"{PROVIDER_ID} LLUR pegel.csv station {station_id} conflicts on {field!r}: "
                        f"{first[field]!r} vs {other[field]!r}"
                    )
        result[station_id] = first
    return result


def _parse_ckan_package(
    pkg: Mapping[str, object],
    extras: Mapping[str, str],
    *,
    mstnr: str,
    param: str,
) -> dict[str, object]:
    raw_tags = pkg.get("tags")
    if not isinstance(raw_tags, list):
        raise FatalContractError(f"{PROVIDER_ID} station {mstnr} ({param}) missing tags list")
    tag_names: set[str] = set()
    for raw_tag in raw_tags:
        tag = _as_dict(raw_tag)
        if tag is not None:
            name = tag.get("name")
            if isinstance(name, str) and name.strip():
                tag_names.add(name)
    wb_tags = tag_names - _BOILERPLATE_TAGS
    if len(wb_tags) > 1:
        raise FatalContractError(
            f"{PROVIDER_ID} station {mstnr} ({param}) has multiple water-body tags: {sorted(wb_tags)!r}"
        )
    water_body_name = next(iter(wb_tags)) if wb_tags else None

    status_tags = tag_names & _STATUS_TAGS
    if len(status_tags) != 1:
        raise FatalContractError(
            f"{PROVIDER_ID} station {mstnr} ({param}) requires exactly one operational status tag, got {sorted(status_tags)!r}"
        )
    betriebsstatus = next(iter(status_tags))

    title = pkg.get("title")
    prefix = f"{param} Pegel "
    if not isinstance(title, str) or not title.startswith(prefix):
        raise FatalContractError(f"{PROVIDER_ID} station {mstnr} ({param}) unexpected title: {title!r}")
    station_name = title[len(prefix) :]
    if water_body_name is not None:
        suffix = f" - {water_body_name}"
        if station_name.endswith(suffix):
            station_name = station_name[: -len(suffix)]
    station_name = station_name.strip()
    if not station_name:
        raise FatalContractError(f"{PROVIDER_ID} station {mstnr} ({param}) produced blank station_name from {title!r}")

    contact_name = extras.get("contact_name")
    if not isinstance(contact_name, str) or not contact_name.strip():
        raise FatalContractError(f"{PROVIDER_ID} station {mstnr} ({param}) missing extras.contact_name")

    spatial_raw = extras.get("spatial")
    if not isinstance(spatial_raw, str):
        raise FatalContractError(f"{PROVIDER_ID} station {mstnr} ({param}) missing extras.spatial")
    try:
        spatial = json.loads(spatial_raw)
    except json.JSONDecodeError as exc:
        raise FatalContractError(f"{PROVIDER_ID} station {mstnr} ({param}) invalid extras.spatial JSON") from exc
    if (
        not isinstance(spatial, Mapping)
        or spatial.get("type") != "Point"
        or not isinstance(spatial.get("coordinates"), list)
        or len(spatial["coordinates"]) != 2
    ):
        raise FatalContractError(f"{PROVIDER_ID} station {mstnr} ({param}) requires GeoJSON Point in extras.spatial")
    coords = spatial["coordinates"]
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) for v in coords):
        raise FatalContractError(f"{PROVIDER_ID} station {mstnr} ({param}) has non-finite coordinates: {coords!r}")
    lon_raw = float(coords[0])
    lat_raw = float(coords[1])

    resources = pkg.get("resources")
    if not isinstance(resources, list):
        raise FatalContractError(f"{PROVIDER_ID} station {mstnr} ({param}) missing resources list")
    csv_resources: list[dict[str, Any]] = []
    for raw_res in resources:
        res = _as_dict(raw_res)
        if res is not None and (
            str(res.get("mimetype", "")).lower() == "text/csv" or str(res.get("url", "")).lower().endswith(".csv")
        ):
            csv_resources.append(res)
    if len(csv_resources) != 1:
        raise FatalContractError(
            f"{PROVIDER_ID} station {mstnr} ({param}) requires exactly one CSV resource, got {len(csv_resources)}"
        )
    csv_url = csv_resources[0].get("url")
    expected_suffix = "q" if param == "Abfluss" else "w"
    expected_url = f"https://hsi-sh.de/pegel/download/{mstnr}_{expected_suffix}_messwerte.csv"
    if csv_url != expected_url:
        raise FatalContractError(
            f"{PROVIDER_ID} station {mstnr} ({param}) CSV URL {csv_url!r} disagrees with expected template {expected_url!r}"
        )

    return {
        "station_name": station_name,
        "water_body_name": water_body_name,
        "betriebsstatus": betriebsstatus,
        "contact_name": contact_name.strip(),
        "latitude_raw": lat_raw,
        "longitude_raw": lon_raw,
        "csv_url": expected_url,
    }


def station_native_table(
    ckan_payload: object,
    llur_csv_bytes: bytes,
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Materialize the deterministic post-filter ``de_sh`` native table offline from CKAN + LLUR originals."""
    payload_dict = _as_dict(ckan_payload)
    result_obj = _as_dict(payload_dict.get("result")) if payload_dict is not None else None
    if result_obj is None:
        raise FatalContractError(f"{PROVIDER_ID} CKAN package_search payload must be a JSON object with 'result'")
    results = result_obj.get("results")
    if not isinstance(results, list) or not results:
        raise FatalContractError(f"{PROVIDER_ID} CKAN package_search 'result.results' must be a non-empty list")

    llur_by_station = _parse_llur_csv(llur_csv_bytes)

    by_station: dict[str, dict[str, dict[str, object]]] = defaultdict(dict)
    for item in results:
        pkg = _as_dict(item)
        if pkg is None:
            raise FatalContractError(f"{PROVIDER_ID} CKAN package entry must be a JSON object")
        raw_extras = pkg.get("extras")
        if not isinstance(raw_extras, list):
            continue
        extras: dict[str, str] = {}
        for raw_entry in raw_extras:
            entry = _as_dict(raw_entry)
            if entry is not None and isinstance(entry.get("key"), str) and entry.get("value") is not None:
                extras[str(entry["key"])] = str(entry["value"])
        uri = extras.get("uri", "")
        match = _URI_RE.fullmatch(uri)
        if match is None:
            continue
        mstnr, param = match.groups()
        if param in by_station[mstnr]:
            raise FatalContractError(f"{PROVIDER_ID} duplicate CKAN package for station {mstnr} ({param})")
        by_station[mstnr][param] = _parse_ckan_package(pkg, extras, mstnr=mstnr, param=param)

    if not by_station:
        raise FatalContractError(f"{PROVIDER_ID} CKAN package_search yielded zero station packages")

    rows: list[dict[str, object]] = []
    for station_id in sorted(by_station):
        pkgs = by_station[station_id]
        canonical = pkgs.get("Wasserstand") or next(iter(pkgs.values()))
        for other_param, other in pkgs.items():
            for field in (
                "station_name",
                "water_body_name",
                "betriebsstatus",
                "contact_name",
                "latitude_raw",
                "longitude_raw",
            ):
                if canonical[field] != other[field]:
                    raise FatalContractError(
                        f"{PROVIDER_ID} station {station_id} field {field!r} disagrees across packages ({other_param})"
                    )

        llur = llur_by_station.get(station_id)
        ckan_wb = cast("str | None", canonical["water_body_name"])
        llur_wb = llur["gewaesser"] if llur is not None else ""
        effective_wb = ckan_wb if ckan_wb is not None else (llur_wb if llur_wb and llur_wb != "---" else None)
        if effective_wb in _EXCLUDED_WATER_BODIES:
            continue

        lat_raw = cast("float", canonical["latitude_raw"])
        lon_raw = cast("float", canonical["longitude_raw"])
        if lat_raw == 0.0 and lon_raw == 0.0:
            latitude: float | None = None
            longitude: float | None = None
        else:
            if not (
                _SH_LAT_BOUNDS[0] <= lat_raw <= _SH_LAT_BOUNDS[1] and _SH_LON_BOUNDS[0] <= lon_raw <= _SH_LON_BOUNDS[1]
            ):
                raise FatalContractError(
                    f"{PROVIDER_ID} station {station_id} coordinates ({lat_raw}, {lon_raw}) outside Schleswig-Holstein bounds"
                )
            latitude = lat_raw
            longitude = lon_raw

        einzugsgebiet = (
            _parse_optional_float(llur["einzugsgebiet"], field="einzugsgebiet", station_id=station_id)
            if llur is not None
            else None
        )
        if einzugsgebiet is not None and einzugsgebiet <= 0.0:
            raise FatalContractError(
                f"{PROVIDER_ID} station {station_id} einzugsgebiet must be positive when present, got {einzugsgebiet}"
            )

        rows.append(
            {
                "station_id": station_id,
                "station_name": canonical["station_name"],
                "water_body_name": ckan_wb,
                "betriebsstatus": canonical["betriebsstatus"],
                "contact_name": canonical["contact_name"],
                "latitude": latitude,
                "longitude": longitude,
                "latitude_raw": lat_raw,
                "longitude_raw": lon_raw,
                "has_llur_stammdaten": llur is not None,
                "einzugsgebiet": einzugsgebiet,
                "gewaesserfolge": (llur["gewaesserfolge"] or None) if llur is not None else None,
                "stillgelegtAm": (
                    _parse_optional_iso_date(llur["stillgelegtAm"], field="stillgelegtAm", station_id=station_id)
                    if llur is not None
                    else None
                ),
                "pnp": (
                    _parse_optional_float(llur["pnp"], field="pnp", station_id=station_id) if llur is not None else None
                ),
                "pnp_gueltig_ab": (
                    _parse_optional_iso_date(llur["pnp_gueltig_ab"], field="pnp_gueltig_ab", station_id=station_id)
                    if llur is not None
                    else None
                ),
                "has_abfluss": "Abfluss" in pkgs,
                "has_wasserstand": "Wasserstand" in pkgs,
                "abfluss_csv_url": cast("str", pkgs["Abfluss"]["csv_url"]) if "Abfluss" in pkgs else None,
                "wasserstand_csv_url": cast("str", pkgs["Wasserstand"]["csv_url"]) if "Wasserstand" in pkgs else None,
            }
        )

    if not rows:
        raise FatalContractError(f"{PROVIDER_ID} CKAN package_search yielded zero retained stations after filtering")
    frame = pl.DataFrame(rows, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def _build_products() -> ProductCatalog:
    rows = [
        product_row(
            str(PROVIDER_ID),
            "abfluss",
            "abfluss",
            observed_property="discharge",
            unit="m3/s",
        ),
        product_row(
            str(PROVIDER_ID),
            "wasserstand",
            "wasserstand",
            observed_property="stage",
            unit="m",
        ),
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def _build_stations(native_table: NativeTable) -> StationCatalog:
    return native_table.data.select(
        pl.lit(str(PROVIDER_ID)).alias("provider_id"),
        pl.col("station_id").cast(pl.String),
        pl.col("latitude").cast(pl.Float64),
        pl.col("longitude").cast(pl.Float64),
        pl.when(pl.col("latitude").is_not_null() & pl.col("longitude").is_not_null())
        .then(pl.lit("EPSG:4326"))
        .otherwise(pl.lit("unknown"))
        .alias("crs"),
    ).sort("station_id")


def _build_station_products(native_table: NativeTable, checked_on: date) -> StationProductCatalog:
    rows: list[dict[str, object]] = []
    reason = "Listed in LfU SH CKAN open-data catalogue; observation availability not yet verified"
    for rec in native_table.data.iter_rows(named=True):
        station_id = rec["station_id"]
        if rec["has_abfluss"]:
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": station_id,
                    "product_id": "abfluss",
                    "availability": "unknown",
                    "availability_reason": reason,
                    "published_record_start_date": None,
                    "published_record_end_date": None,
                    "last_catalogue_check": checked_on,
                }
            )
        if rec["has_wasserstand"]:
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": station_id,
                    "product_id": "wasserstand",
                    "availability": "unknown",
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
    station_metadata: pl.DataFrame | None = None,
    metadata_field_catalog: list[dict[str, Any]] | None = None,
) -> GeneratedDeShCatalogue:
    """Build validated Format v4 ``de_sh`` catalogue tables and scoped station metadata."""
    from .station_metadata import project_station_metadata

    stations = _build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, station_origins, native_table, stations)
    products = _build_products()
    station_products = _build_station_products(native_table, checked_on)
    provider_info = _build_provider_info(checked_on, provenance)
    source_descriptions = describe_catalogue_placeholders()
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )
    if station_metadata is None or metadata_field_catalog is None:
        station_metadata, metadata_field_catalog = project_station_metadata(native_table, stations)
    return GeneratedDeShCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        station_metadata=station_metadata,
        metadata_field_catalog=metadata_field_catalog,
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
    ckan_payload: object | None = None
    ckan_retrieved_at: RetrievedAt | None = None
    llur_csv_bytes: bytes | None = None

    for cap in captures:
        kind = str(cap["kind"])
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
        if kind == "ckan_pegel_all":
            if ckan_payload is not None:
                raise FatalContractError(f"{PROVIDER_ID} selection requires exactly one 'ckan_pegel_all' capture")
            ckan_payload = json.loads(body_bytes)
            ckan_retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind == "llur_pegel_csv":
            if llur_csv_bytes is not None:
                raise FatalContractError(f"{PROVIDER_ID} selection requires exactly one 'llur_pegel_csv' capture")
            llur_csv_bytes = body_bytes
        elif kind not in (
            "llur_stammdaten_schema",
            "llur_ckan_package",
            "ckan_hydro_messnetz",
            "schema_abfluss",
            "schema_wasserstand",
        ):
            raise FatalContractError(f"Unsupported {PROVIDER_ID} capture kind {kind!r}")

    if ckan_payload is None or ckan_retrieved_at is None:
        raise FatalContractError(f"{PROVIDER_ID} selection requires a 'ckan_pegel_all' capture")
    if llur_csv_bytes is None:
        raise FatalContractError(f"{PROVIDER_ID} selection requires a 'llur_pegel_csv' capture")

    reconstructed = station_native_table(
        ckan_payload,
        llur_csv_bytes,
        retrieved_at=ckan_retrieved_at,
    )
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Reconstruct ``native.parquet`` offline from verified selected Step 1 originals."""
    _, _, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    return reconstructed


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> DeShCatalogueSources:
    """Read an explicitly selected offline ``de_sh`` build after exact member verification."""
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
    return DeShCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``de_sh`` acquisition receipts with the facts of their original bodies."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``de_sh`` catalogue outside source checkouts."""
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(CATALOGUE_PLUGIN, argv)


if __name__ == "__main__":
    raise SystemExit(main())
