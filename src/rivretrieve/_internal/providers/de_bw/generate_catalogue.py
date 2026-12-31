"""Offline station catalogue and Format v4 metadata builder for Germany (Baden-Württemberg) LUBW UDO 4.0 (``de_bw``)."""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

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
from rivretrieve._internal.catalogue_origins import NativeColumn, OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
from rivretrieve._internal.catalogues.inputs import (
    read_original_recording,
    read_selection_document,
    require_selection_native_revision,
    selected_supporting_inputs_from_captures,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, read_native_table, stamp_native_table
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
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.issues import FatalContractError

from .origins import (
    CRS_CONVERSION,
    PROVIDER_NAME,
    STATION_CATALOGUE_ORIGINS,
    build_acquisition_provenance,
)
from .plugin import PROVIDER_ID
from .series import SERIES_SPECS, SeriesSpec, product_facts
from .series import source_descriptions as de_bw_source_descriptions

__all__ = [
    "EXCLUDED_BODENSEE_IDS",
    "NATIVE_SOURCE_SCHEMA",
    "PRODUCT_SPECS",
    "DeBwCatalogueSources",
    "GeneratedDeBwCatalogue",
    "build_catalogue",
    "main",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
]

# Three standing-water Lake Constance (Bodensee) stage-only lake-level gauges in D Messstelle.
EXCLUDED_BODENSEE_IDS: frozenset[str] = frozenset(
    {
        "906",  # Konstanz (Bodensee)
        "913",  # Friedrichshafen (Bodensee)
        "76171",  # Radolfzell (Bodensee (Untersee))
    }
)

_KML_NS = {"kml": "http://www.opengis.net/kml/2.2"}
_NORTH_POLE_SENTINEL = (0.0, 90.0)  # (lon, lat) placeholder emitted by UDO 4.0 KML on stations without geometry

PRODUCT_SPECS: tuple[SeriesSpec, ...] = SERIES_SPECS

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "Station": pl.String,
        "Gewässer": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "has_15min_q": pl.Boolean,
        "has_15min_w": pl.Boolean,
    }
)


@dataclass(frozen=True, slots=True)
class DeBwCatalogueSources:
    """Verified offline inputs needed to build the ``de_bw`` catalogue."""

    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


@dataclass(frozen=True, slots=True)
class GeneratedDeBwCatalogue:
    """In-memory canonical Format v4 ``de_bw`` catalogue components."""

    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


def _parse_kml_stations(kml_bytes: bytes) -> dict[str, tuple[str, str, float | None, float | None]]:
    root = ET.fromstring(kml_bytes)
    stations: dict[str, tuple[str, str, float | None, float | None]] = {}
    for pm in root.findall(".//kml:Placemark", _KML_NS):
        sd = {
            str(el.attrib.get("name", "")): (el.text or "").strip() for el in pm.findall(".//kml:SimpleData", _KML_NS)
        }
        raw_id = sd.get("Messstellennummer", "").strip()
        if not raw_id or not raw_id.isascii() or not raw_id.isdigit():
            raise FatalContractError(f"de_bw KML Placemark has invalid Messstellennummer {raw_id!r}")
        numeric_id = int(raw_id)
        if numeric_id <= 0:
            raise FatalContractError(f"de_bw KML Placemark has non-positive Messstellennummer {raw_id!r}")
        sid = str(numeric_id)
        if sid in stations:
            raise FatalContractError(f"Duplicate Messstellennummer {sid!r} in de_bw KML")
        station_name = sd.get("Station", "").strip()
        water_body = sd.get("Gewässer", "").strip()
        if not station_name or not water_body:
            raise FatalContractError(f"de_bw KML station {sid!r} missing Station or Gewässer")

        coords_el = pm.find(".//kml:coordinates", _KML_NS)
        if coords_el is None or not coords_el.text or not coords_el.text.strip():
            raise FatalContractError(f"de_bw KML station {sid!r} missing coordinates element")
        parts = [p.strip() for p in coords_el.text.strip().split(",")]
        if len(parts) < 2:
            raise FatalContractError(f"de_bw KML station {sid!r} has malformed coordinates {coords_el.text!r}")
        try:
            lon = float(parts[0])
            lat = float(parts[1])
        except ValueError as err:
            raise FatalContractError(
                f"de_bw KML station {sid!r} has non-numeric coordinates {coords_el.text!r}"
            ) from err
        if not (math.isfinite(lon) and math.isfinite(lat)):
            raise FatalContractError(f"de_bw KML station {sid!r} has non-finite coordinates ({lon}, {lat})")

        if (lon, lat) == _NORTH_POLE_SENTINEL:
            lat_out: float | None = None
            lon_out: float | None = None
        else:
            if not (7.0 <= lon <= 11.0 and 47.0 <= lat <= 50.0):
                raise FatalContractError(
                    f"de_bw KML station {sid!r} has unexpected out-of-range coordinates ({lon}, {lat})"
                )
            lat_out = lat
            lon_out = lon

        stations[sid] = (station_name, water_body, lat_out, lon_out)
    if not stations:
        raise FatalContractError("de_bw KML contains zero Placemarks")
    return stations


def _parse_d_messstelle_tabledata(tabledata_bytes: bytes) -> dict[str, str]:
    payload = json.loads(tabledata_bytes.decode("utf-8"))
    rows = payload.get("rows")
    if not isinstance(rows, list) or not rows:
        raise FatalContractError("de_bw D Messstelle tableData has empty or invalid rows")
    rivers_by_id: dict[str, str] = {}
    for row in rows:
        values = row.get("values") if isinstance(row, dict) else None
        if not isinstance(values, list) or len(values) < 3:
            raise FatalContractError(f"de_bw D Messstelle row has unexpected shape: {row!r}")
        raw_id = values[1]
        if type(raw_id) is not int or raw_id <= 0:
            raise FatalContractError(f"de_bw D Messstelle row has invalid Messstellennummer: {raw_id!r}")
        sid = str(raw_id)
        river = str(values[2]).strip()
        if sid in rivers_by_id:
            raise FatalContractError(f"Duplicate Messstellennummer {sid!r} in de_bw D Messstelle")
        rivers_by_id[sid] = river
    return rivers_by_id


def _parse_tagesaktuelle_station_ids(json_bytes: bytes, *, label: str) -> set[str]:
    payload = json.loads(json_bytes.decode("utf-8"))
    columns = payload.get("columns")
    values = payload.get("values")
    if not isinstance(columns, list) or "messstellen_id" not in columns or not isinstance(values, list):
        raise FatalContractError(f"de_bw {label} JSON missing columns/values or messstellen_id")
    id_idx = columns.index("messstellen_id")
    return {str(int(row[id_idx])) for row in values}


def station_native_table(
    kml_bytes: bytes,
    tabledata_bytes: bytes,
    tagesaktuelle_q_bytes: bytes,
    tagesaktuelle_w_bytes: bytes,
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the deterministic Step 2 native table from retained UDO 4.0 Step 1 originals."""
    kml_stations = _parse_kml_stations(kml_bytes)
    table_rivers = _parse_d_messstelle_tabledata(tabledata_bytes)

    if set(kml_stations) != set(table_rivers):
        raise FatalContractError(
            "de_bw station ID mismatch between UDO 4.0 KML and D Messstelle: "
            f"kml_only={sorted(set(kml_stations) - set(table_rivers))}, "
            f"table_only={sorted(set(table_rivers) - set(kml_stations))}"
        )

    q_ids = _parse_tagesaktuelle_station_ids(tagesaktuelle_q_bytes, label="tagesaktuelle_all_q")
    w_ids = _parse_tagesaktuelle_station_ids(tagesaktuelle_w_bytes, label="tagesaktuelle_all_w")
    unknown_q = q_ids - set(kml_stations)
    unknown_w = w_ids - set(kml_stations)
    if unknown_q or unknown_w:
        raise FatalContractError(
            f"de_bw tagesaktuelle snapshots contain station IDs outside D Messstelle: q={sorted(unknown_q)}, w={sorted(unknown_w)}"
        )

    kept_rows: list[dict[str, object]] = []
    for sid in sorted(kml_stations, key=lambda item: int(item)):
        station_name, water_body, lat, lon = kml_stations[sid]
        if table_rivers[sid] != water_body:
            raise FatalContractError(
                f"de_bw station {sid!r} Gewässer mismatch: KML {water_body!r} vs D Messstelle {table_rivers[sid]!r}"
            )
        if sid in EXCLUDED_BODENSEE_IDS:
            if sid in q_ids:
                raise FatalContractError(f"Excluded Bodensee lake-level station {sid!r} unexpectedly has 15-min Q")
            continue
        kept_rows.append(
            {
                "station_id": sid,
                "Station": station_name,
                "Gewässer": water_body,
                "latitude": lat,
                "longitude": lon,
                "has_15min_q": sid in q_ids,
                "has_15min_w": sid in w_ids,
            }
        )

    df = pl.DataFrame(kept_rows, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(df, retrieved_at=retrieved_at)


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations = STATION_CATALOGUE_ORIGINS,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedDeBwCatalogue:
    """Build canonical Format v4 ``de_bw`` catalogue tables from the verified native table."""
    lat_col = NativeColumn("latitude")

    station_rows: list[dict[str, object]] = []
    sp_rows: list[dict[str, object]] = []
    for row in native_table.data.to_dicts():
        sid = str(row["station_id"])
        station_rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": sid,
                "latitude": row["latitude"],
                "longitude": row["longitude"],
                "crs": CRS_CONVERSION.apply("crs", lat_col, row),
            }
        )
        for spec in PRODUCT_SPECS:
            if spec.product_id in ("daily_discharge", "daily_stage"):
                availability = "unknown"
                reason = (
                    "LUBW publishes no per-station parameter availability index for "
                    "landespegel-bw-tagesmittelwert; daily availability cannot be inferred "
                    "from rolling 5-day tagesaktuelle-werte snapshots."
                )
            elif spec.product_id == "15min_discharge":
                if bool(row["has_15min_q"]):
                    availability = "available"
                    reason = (
                        "Witnessed in unfiltered LUBW UDO 4.0 landespegel-bw-tagesaktuelle-werte "
                        "parameter-id=1 snapshot."
                    )
                else:
                    availability = "unknown"
                    reason = (
                        "Absent from unfiltered LUBW UDO 4.0 landespegel-bw-tagesaktuelle-werte "
                        "parameter-id=1 rolling 5-day snapshot."
                    )
            else:
                if bool(row["has_15min_w"]):
                    availability = "available"
                    reason = (
                        "Witnessed in unfiltered LUBW UDO 4.0 landespegel-bw-tagesaktuelle-werte "
                        "parameter-id=2 snapshot."
                    )
                else:
                    availability = "unknown"
                    reason = (
                        "Absent from unfiltered LUBW UDO 4.0 landespegel-bw-tagesaktuelle-werte "
                        "parameter-id=2 rolling 5-day snapshot."
                    )
            sp_rows.append(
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

    stations: StationCatalog = pl.DataFrame(station_rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort(
        "station_id"
    )
    products: ProductCatalog = pl.DataFrame(
        [
            product_row(
                str(PROVIDER_ID),
                spec.product_id,
                spec.native_id,
                product_facts(spec.product_id),
            )
            for spec in PRODUCT_SPECS
        ],
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    ).sort("product_id")
    station_products: StationProductCatalog = (
        pl.DataFrame(sp_rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .with_columns(pl.col("availability").cast(AvailabilityDtype))
        .sort(["station_id", "product_id"])
    )

    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)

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

    source_descriptions = de_bw_source_descriptions()
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )

    return GeneratedDeBwCatalogue(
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
    selection = cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label=str(PROVIDER_ID)),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    kml_bytes: bytes | None = None
    tabledata_bytes: bytes | None = None
    tagesaktuelle_q_bytes: bytes | None = None
    tagesaktuelle_w_bytes: bytes | None = None
    retrieved_at: RetrievedAt | None = None

    allowed_support_kinds = frozenset(
        {
            "terms_uis",
            "rips_meta_html",
            "rips_meta_csw_xml",
            "udo_workbook_html",
            "series_daily_3329_q",
            "series_daily_76191_q",
            "series_daily_1137_w",
            "series_15min_1137_w",
            "series_daily_76170_q",
            "series_daily_105_q_csv",
            "series_15min_105_q_csv",
        }
    )

    for cap in captures:
        kind = str(cap["kind"])
        rec = RecordingReference.model_validate(cap["recording"])
        if rec.repository_path != cap["body"]:
            raise FatalContractError(f"de_bw selected body disagrees with recording identity for {kind!r}")
        body_bytes = read_original_recording(
            evidence_root,
            rec,
            input_receipt=input_receipt,
            label=f"{PROVIDER_ID} original",
        )
        recordings.append(rec)
        if kind == "udo_kml":
            kml_bytes = body_bytes
            retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind == "udo_d_messstelle":
            tabledata_bytes = body_bytes
        elif kind == "tagesaktuelle_all_q":
            tagesaktuelle_q_bytes = body_bytes
        elif kind == "tagesaktuelle_all_w":
            tagesaktuelle_w_bytes = body_bytes
        elif kind not in allowed_support_kinds:
            raise FatalContractError(f"Unsupported de_bw capture kind {kind!r}")

    if (
        retrieved_at is None
        or kml_bytes is None
        or tabledata_bytes is None
        or tagesaktuelle_q_bytes is None
        or tagesaktuelle_w_bytes is None
    ):
        raise FatalContractError(
            "de_bw selection missing required UDO KML, D Messstelle, or tagesaktuelle-werte captures"
        )

    native = station_native_table(
        kml_bytes,
        tabledata_bytes,
        tagesaktuelle_q_bytes,
        tagesaktuelle_w_bytes,
        retrieved_at=retrieved_at,
    )
    return selection, tuple(recordings), native


def read_native_sources(
    evidence_root: Path,
    *,
    selection_path: str = f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json",
    input_receipt: RetainedInputReceipt,
) -> NativeTable:
    """Reconstruct ``de_bw``'s derived native table strictly from retained originals."""
    _, _, native = _read_selection_and_originals(
        evidence_root, selection_path=selection_path, input_receipt=input_receipt
    )
    return native


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str = f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json",
    input_receipt: RetainedInputReceipt,
) -> DeBwCatalogueSources:
    """Verify retained native table parity against selected originals and construct provenance."""
    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"de_bw required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("de_bw retained native table differs from selected original reconstruction")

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
    return DeBwCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``de_bw`` captures with their provenance source facts."""
    return dict(
        sorted(
            selected_supporting_inputs_from_captures(
                provenance,
                cast("list[dict[str, object]]", selection["captures"]),
                require_receipt=True,
            ).items()
        )
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``de_bw`` catalogue outside source checkouts."""
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(CATALOGUE_PLUGIN, argv)


if __name__ == "__main__":
    raise SystemExit(main())
