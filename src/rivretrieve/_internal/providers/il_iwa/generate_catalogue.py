"""Offline station catalogue and metadata builder for Israel Water Authority (``il_iwa``)."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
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
from rivretrieve._internal.catalogues.inputs import (
    guard_catalogue_output_dir,
    read_original_recording,
    read_selection_document,
    selected_supporting_inputs_from_captures,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, read_native_table, stamp_native_table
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
from rivretrieve._internal.catalogues.station_metadata import MetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.il_iwa.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)

__all__ = [
    "NATIVE_SOURCE_SCHEMA",
    "PRODUCT_SPECS",
    "GeneratedIlIwaCatalogue",
    "IlIwaCatalogueSources",
    "ProductSpec",
    "build_catalogue",
    "main",
    "parse_hydro_station",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
    "write_catalogue",
]

PROVIDER_ID = ProviderId("il_iwa")
PROVIDER_NAME = "Israel Water Authority — Hydrological Service (השירות ההידרולוגי)"

_ISRAEL_LON_BOUNDS = (34.0, 36.2)
_ISRAEL_LAT_BOUNDS = (29.0, 33.6)

_ITM_TO_WGS84_TRANSFORMER = Transformer.from_crs("EPSG:2039", "EPSG:4326", always_xy=True)


@dataclass(frozen=True, slots=True)
class ProductSpec:
    product_id: str
    observed_property: str
    unit: str
    native_id: str
    membership_column: str
    available_reason: str
    unknown_reason: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        product_id="level_discharge_daily_discharge",
        observed_property="discharge",
        unit="m3/s",
        native_id="level_discharge:ספיקה יומית ממוצעת",
        membership_column="has_level_discharge_q",
        available_reason="Non-null daily discharge witnessed in retained level_discharge CKAN resources.",
        unknown_reason="No non-null daily discharge witnessed in retained level_discharge CKAN resources.",
    ),
    ProductSpec(
        product_id="hidrograph_event_discharge",
        observed_property="discharge",
        unit="m3/s",
        native_id="hidrograph:ספיקה",
        membership_column="has_hidrograph_q",
        available_reason="Non-null event discharge witnessed in retained hidrograph CKAN resources.",
        unknown_reason="No non-null event discharge witnessed in retained hidrograph CKAN resources.",
    ),
    ProductSpec(
        product_id="hidrograph_event_stage",
        observed_property="stage",
        unit="m",
        native_id="hidrograph:רום המים",
        membership_column="has_hidrograph_stage",
        available_reason="Non-null event stage witnessed in retained hidrograph CKAN resources.",
        unknown_reason="No non-null event stage witnessed in retained hidrograph CKAN resources.",
    ),
    ProductSpec(
        product_id="maxdischarge_annual_peak_discharge",
        observed_property="discharge",
        unit="m3/s",
        native_id="maxdischarge_yearlyvolume:ספיקה מקסימלית",
        membership_column="has_maxdischarge_q",
        available_reason="Non-null annual peak discharge witnessed in retained maxdischarge_yearlyvolume CKAN resource.",
        unknown_reason="No non-null annual peak discharge witnessed in retained maxdischarge_yearlyvolume CKAN resource.",
    ),
    ProductSpec(
        product_id="maxdischarge_annual_peak_stage",
        observed_property="stage",
        unit="m",
        native_id="maxdischarge_yearlyvolume:רום המים",
        membership_column="has_maxdischarge_stage",
        available_reason="Non-null annual peak concurrent stage witnessed in retained maxdischarge_yearlyvolume CKAN resource.",
        unknown_reason="No non-null annual peak concurrent stage witnessed in retained maxdischarge_yearlyvolume CKAN resource.",
    ),
)

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "שם עברית": pl.String,
        "שם אנגלית": pl.String,
        "תאריך הקמה": pl.String,
        "שטח היקוות (קמ''ר)": pl.Float64,
        "שטח משותף": pl.String,
        "itm_x": pl.Float64,
        "itm_y": pl.Float64,
        "מספר קבוצה": pl.String,
        "תחום התנקזות של נחל ראשי": pl.String,
        "סטטוס תחנה נוכחי": pl.String,
        "has_level_discharge_q": pl.Boolean,
        "has_hidrograph_q": pl.Boolean,
        "has_hidrograph_stage": pl.Boolean,
        "has_maxdischarge_q": pl.Boolean,
        "has_maxdischarge_stage": pl.Boolean,
    }
)


@dataclass(frozen=True)
class GeneratedIlIwaCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


@dataclass(frozen=True)
class IlIwaCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _optional_float(value: object, *, label: str, station_id: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    if not isinstance(value, (int, float, str)):
        raise FatalContractError(f"il_iwa station {station_id} has invalid {label}: {value!r}")
    try:
        parsed = float(value)
    except ValueError as exc:
        raise FatalContractError(f"il_iwa station {station_id} has invalid {label}: {value!r}") from exc
    if not math.isfinite(parsed):
        raise FatalContractError(f"il_iwa station {station_id} has non-finite {label}: {value!r}")
    return parsed


def _parse_station_id(raw: object) -> str:
    if raw is None or isinstance(raw, bool):
        raise FatalContractError(f"il_iwa station row has invalid station_id: {raw!r}")
    if isinstance(raw, int):
        if raw <= 0:
            raise FatalContractError(f"il_iwa station row has non-positive station_id: {raw!r}")
        return str(raw)
    text = str(raw).strip()
    if not text.isdigit():
        raise FatalContractError(f"il_iwa station row has non-numeric station_id: {raw!r}")
    return str(int(text))


def _load_ckan_records(raw_bytes: bytes, *, context: str) -> list[dict[str, object]]:
    payload = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise FatalContractError(f"il_iwa CKAN payload {context} did not return success=true")
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("records"), list):
        raise FatalContractError(f"il_iwa CKAN payload {context} is missing result.records")
    return cast("list[dict[str, object]]", result["records"])


def parse_hydro_station(raw_bytes: bytes) -> list[dict[str, object]]:
    """Parse all ``hydro_station`` rows verbatim, validating unique numeric IDs and ITM bounds."""
    records = _load_ckan_records(raw_bytes, context="hydro_station")
    if not records:
        raise FatalContractError("il_iwa hydro_station payload contains no records")

    seen: set[str] = set()
    rows: list[dict[str, object]] = []
    for rec in records:
        station_id = _parse_station_id(rec.get("זיהוי תחנה"))
        if station_id in seen:
            raise FatalContractError(f"Duplicate il_iwa station_id {station_id!r} in hydro_station")
        seen.add(station_id)

        itm_x = _optional_float(rec.get("נ.צ. X (רוחב)"), label="itm_x", station_id=station_id)
        itm_y = _optional_float(rec.get("נ.צ. Y (רוחב)"), label="itm_y", station_id=station_id)
        if (itm_x is None) != (itm_y is None):
            raise FatalContractError(
                f"il_iwa station {station_id} has incomplete ITM coordinate pair: {(itm_x, itm_y)!r}"
            )
        if itm_x is not None and itm_y is not None:
            lon, lat = _ITM_TO_WGS84_TRANSFORMER.transform(itm_x, itm_y)
            if not (
                _ISRAEL_LON_BOUNDS[0] <= lon <= _ISRAEL_LON_BOUNDS[1]
                and _ISRAEL_LAT_BOUNDS[0] <= lat <= _ISRAEL_LAT_BOUNDS[1]
            ):
                raise FatalContractError(
                    f"il_iwa station {station_id} ITM ({itm_x}, {itm_y}) -> ({lon:.4f}, {lat:.4f}) outside Israel bounds"
                )

        group_raw = rec.get("מספר קבוצה")
        group_str = None if group_raw is None or str(group_raw).strip() == "" else str(group_raw).strip()

        rows.append(
            {
                "station_id": station_id,
                "שם עברית": _optional_str(rec.get("שם עברית")),
                "שם אנגלית": _optional_str(rec.get("שם אנגלית")),
                "תאריך הקמה": _optional_str(rec.get("תאריך הקמה")),
                "שטח היקוות (קמ''ר)": _optional_float(
                    rec.get("שטח היקוות (קמ''ר)"), label="drainage_area", station_id=station_id
                ),
                "שטח משותף": _optional_str(rec.get("שטח משותף")),
                "itm_x": itm_x,
                "itm_y": itm_y,
                "מספר קבוצה": group_str,
                "תחום התנקזות של נחל ראשי": _optional_str(rec.get("תחום התנקזות של נחל ראשי")),
                "סטטוס תחנה נוכחי": _optional_str(rec.get("סטטוס תחנה נוכחי")),
            }
        )
    return rows


def _extract_level_discharge_stations(pages: Sequence[bytes]) -> set[str]:
    stations: set[str] = set()
    for idx, page in enumerate(pages):
        for rec in _load_ckan_records(page, context=f"level_discharge[{idx}]"):
            raw_id = rec.get("זיהוי תחנה הידרומטרית")
            if raw_id is None:
                continue
            q_val = rec.get("ספיקה יומית ממוצעת (מ''ק/שניה)")
            if q_val is None and "ספיקה יומית ממוצעת (מטר קוב/שניה)" in rec:
                q_val = rec.get("ספיקה יומית ממוצעת (מטר קוב/שניה)")
            if q_val is not None:
                stations.add(_parse_station_id(raw_id))
    return stations


def _extract_hidrograph_stations(pages: Sequence[bytes]) -> tuple[set[str], set[str]]:
    q_stations: set[str] = set()
    stage_stations: set[str] = set()
    for idx, page in enumerate(pages):
        for rec in _load_ckan_records(page, context=f"hidrograph[{idx}]"):
            raw_id = rec.get("זיהוי תחנה")
            if raw_id is None:
                continue
            sid = _parse_station_id(raw_id)
            if rec.get("ספיקה (מ''ק/שנייה)") is not None:
                q_stations.add(sid)
            if rec.get("רום המים (מ')") is not None:
                stage_stations.add(sid)
    return q_stations, stage_stations


def _extract_maxdischarge_stations(raw_bytes: bytes) -> tuple[set[str], set[str]]:
    q_stations: set[str] = set()
    stage_stations: set[str] = set()
    for rec in _load_ckan_records(raw_bytes, context="maxdischarge_yearlyvolume"):
        raw_id = rec.get("זיהוי תחנה")
        if raw_id is None:
            continue
        sid = _parse_station_id(raw_id)
        if rec.get("ספיקה מקסימלית (מ''ק/שניה)") is not None:
            q_stations.add(sid)
        if rec.get("רום המים (מ')") is not None:
            stage_stations.add(sid)
    return q_stations, stage_stations


def station_native_table(
    hydro_station_bytes: bytes,
    *,
    level_discharge_pages: Sequence[bytes],
    hidrograph_pages: Sequence[bytes],
    maxdischarge_bytes: bytes,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the verified ``il_iwa`` native station table with exhaustive non-null membership flags."""
    station_rows = parse_hydro_station(hydro_station_bytes)
    ld_q = _extract_level_discharge_stations(level_discharge_pages)
    hg_q, hg_stage = _extract_hidrograph_stations(hidrograph_pages)
    mx_q, mx_stage = _extract_maxdischarge_stations(maxdischarge_bytes)

    merged = [
        {
            **row,
            "has_level_discharge_q": str(row["station_id"]) in ld_q,
            "has_hidrograph_q": str(row["station_id"]) in hg_q,
            "has_hidrograph_stage": str(row["station_id"]) in hg_stage,
            "has_maxdischarge_q": str(row["station_id"]) in mx_q,
            "has_maxdischarge_stage": str(row["station_id"]) in mx_stage,
        }
        for row in station_rows
    ]
    frame = pl.DataFrame(merged, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def build_products() -> ProductCatalog:
    rows = [
        {
            "provider_id": str(PROVIDER_ID),
            "product_id": spec.product_id,
            "observed_property": spec.observed_property,
            "frequency": "unknown",
            "statistic": "unknown",
            "period_type": "unknown",
            "period_anchor": "unknown",
            "unit": spec.unit,
            "native_id": spec.native_id,
        }
        for spec in PRODUCT_SPECS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_stations(native_table: NativeTable) -> StationCatalog:
    rows = []
    for row in native_table.data.iter_rows(named=True):
        itm_x = row["itm_x"]
        itm_y = row["itm_y"]
        if itm_x is None or itm_y is None:
            lat, lon, crs = None, None, "unknown"
        else:
            lon_val, lat_val = _ITM_TO_WGS84_TRANSFORMER.transform(float(itm_x), float(itm_y))
            lat, lon, crs = float(lat_val), float(lon_val), "EPSG:4326"
        rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": str(row["station_id"]),
                "latitude": lat,
                "longitude": lon,
                "crs": crs,
            }
        )
    return pl.DataFrame(rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort("station_id")


def build_station_products(native_table: NativeTable, *, checked_on: date) -> StationProductCatalog:
    rows = []
    for row in native_table.data.iter_rows(named=True):
        station_id = str(row["station_id"])
        for spec in PRODUCT_SPECS:
            is_available = bool(row[spec.membership_column])
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": station_id,
                    "product_id": spec.product_id,
                    "availability": "available" if is_available else "unknown",
                    "availability_reason": spec.available_reason if is_available else spec.unknown_reason,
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


def build_provider_info(catalogue_date: date, provenance: AcquisitionProvenance) -> dict[str, object]:
    terms = verified_source_terms(provenance.source_records)
    return {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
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
) -> GeneratedIlIwaCatalogue:
    if native_table.data.is_empty():
        raise FatalContractError("Israel Water Authority native table must not be empty")
    products = build_products()
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)
    station_products = build_station_products(native_table, checked_on=checked_on)
    provider_info = build_provider_info(checked_on, provenance)

    base_artifact = packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        on_issue="raise",
    )
    source_descriptions = generic_source_descriptions(base_artifact, None)
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )
    return GeneratedIlIwaCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def write_catalogue(
    catalogue: GeneratedIlIwaCatalogue,
    destination: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: tuple[MetadataField, ...] = STATION_METADATA_FIELDS,
) -> None:
    """Publish verified format-v3 ``il_iwa`` catalogue artifacts to ``destination``."""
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
        metadata_fields=metadata_fields,
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
    )


def _read_selection_and_originals(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="il_iwa"),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    hydro_bytes: bytes | None = None
    maxdischarge_bytes: bytes | None = None
    ld_pages: list[bytes] = []
    hg_pages: list[bytes] = []
    hydro_retrieved_at: RetrievedAt | None = None

    for item in captures:
        kind = str(item["kind"])
        recording = RecordingReference.model_validate(item["recording"])
        if recording.repository_path != item["body"]:
            raise FatalContractError(f"il_iwa selected body disagrees with recording identity for {kind!r}")
        body_bytes = read_original_recording(
            evidence_root,
            recording,
            input_receipt=input_receipt,
            label="il_iwa original",
        )
        recordings.append(recording)
        if kind == "hydro_station":
            if hydro_bytes is not None:
                raise FatalContractError("il_iwa selection requires exactly one hydro_station capture")
            hydro_bytes = body_bytes
            hydro_retrieved_at = RetrievedAt(recording.retrieved_at)
        elif kind == "level_discharge_page":
            ld_pages.append(body_bytes)
        elif kind == "hidrograph_page":
            hg_pages.append(body_bytes)
        elif kind == "maxdischarge_yearlyvolume":
            if maxdischarge_bytes is not None:
                raise FatalContractError("il_iwa selection requires exactly one maxdischarge_yearlyvolume capture")
            maxdischarge_bytes = body_bytes
        elif kind not in {"terms", "package_show", "schema_check"}:
            raise FatalContractError(f"Unsupported il_iwa capture kind {kind!r}")

    if hydro_bytes is None or hydro_retrieved_at is None:
        raise FatalContractError("il_iwa selection is missing hydro_station capture")
    if maxdischarge_bytes is None:
        raise FatalContractError("il_iwa selection is missing maxdischarge_yearlyvolume capture")
    if not ld_pages or not hg_pages:
        raise FatalContractError("il_iwa selection is missing level_discharge_page or hidrograph_page captures")

    reconstructed = station_native_table(
        hydro_bytes,
        level_discharge_pages=ld_pages,
        hidrograph_pages=hg_pages,
        maxdischarge_bytes=maxdischarge_bytes,
        retrieved_at=hydro_retrieved_at,
    )
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Recompute the ``il_iwa`` native table strictly offline from verified retained originals."""
    _, _, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    return reconstructed


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> IlIwaCatalogueSources:
    """Read an explicitly selected offline ``il_iwa`` build after exact member verification."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.providers.il_iwa.origins import build_acquisition_provenance

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"il_iwa required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("il_iwa retained native table differs from selected original reconstruction")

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
    return IlIwaCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``il_iwa`` acquisition receipts with the facts of their original bodies."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=False,
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``il_iwa`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/il_iwa/official/selection.json")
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
        raise FatalContractError("il_iwa catalogue publication requires explicit --build-inputs")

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
