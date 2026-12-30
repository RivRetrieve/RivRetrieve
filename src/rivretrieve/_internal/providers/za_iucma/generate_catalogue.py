"""Generate and certify the South Africa (Inkomati-Usuthu) IUCMA Water DSS (`za_iucma`) v4 catalogue."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, cast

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
    read_verified_input_bytes,
    require_selection_native_revision,
    selected_supporting_inputs_from_captures,
    verify_terminal_http_receipt,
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
from rivretrieve._internal.primitives import ProviderId

from .origins import (
    PROVIDER_ID,
    PROVIDER_NAME,
    SRID_TO_EPSG_CONVERSION,
    WKT_MULTIPOINT_CONVERSION,
    build_acquisition_provenance,
)
from .series import (
    PRODUCT_SPECS,
    catalogue_source_descriptions,
    product_catalogue_rows,
)

_STATION_CODE_RE = re.compile(r"^[A-Z]\dH\d{3}$", re.ASCII)
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.ASCII)
_VALID_SUB_BASINS = frozenset({"Crocodile", "Inkomati", "Sabie-Sand", "Usuthu"})
# Inkomati-Usuthu WMA bounding box (Mpumalanga & northern KwaZulu-Natal, South Africa).
_WMA2_LAT_BOUNDS = (-28.0, -24.0)
_WMA2_LON_BOUNDS = (29.5, 32.5)

NATIVE_SCHEMA = pl.Schema(
    {
        "feature_id": pl.String,
        "feature_name": pl.String,
        "sub_basin": pl.String,
        "geometry": pl.String,
        "srid": pl.Int64,
        "gis_feature_uuid": pl.String,
        "dws_realtime_uuid": pl.String,
        "zednet_realtime_uuid": pl.String,
        "merged_daily_uuid": pl.String,
    }
)


@dataclass(frozen=True, slots=True)
class ZaIucmaCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


@dataclass(frozen=True, slots=True)
class GeneratedZaIucmaCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


def _require_nonblank_str(value: object, *, field: str, code: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FatalContractError(f"{PROVIDER_ID} station {code!r} missing non-blank {field}")
    return value.strip()


def _require_uuid(value: object, *, field: str, code: str) -> str:
    text = _require_nonblank_str(value, field=field, code=code).lower()
    if _UUID_RE.fullmatch(text) is None:
        raise FatalContractError(f"{PROVIDER_ID} station {code!r} has invalid UUID {field}: {value!r}")
    return text


def _full_jstree_path(node: dict[str, Any], by_id: Mapping[str, dict[str, Any]]) -> str:
    parts = [str(node.get("text", ""))]
    parent = node.get("parent")
    seen = {str(node.get("id", ""))}
    while isinstance(parent, str) and parent and parent != "#" and parent in by_id and parent not in seen:
        seen.add(parent)
        parts.append(str(by_id[parent].get("text", "")))
        parent = by_id[parent].get("parent")
    return " / ".join(reversed(parts))


def station_native_table(
    flow_gauges_rows: Any,
    jstree_nodes: Any,
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Reconstruct the verified ``za_iucma`` native station table from WaterDSSWeb v2 originals."""
    if not isinstance(flow_gauges_rows, list) or not isinstance(jstree_nodes, list):
        raise FatalContractError(f"{PROVIDER_ID} FlowGauges and JsTreeDataTable payloads must decode as JSON arrays")

    stations: dict[str, dict[str, object]] = {}
    for entry in flow_gauges_rows:
        if not isinstance(entry, dict):
            raise FatalContractError(f"{PROVIDER_ID} FlowGauges entry must be a JSON object")
        code = _require_nonblank_str(entry.get("feature_id"), field="feature_id", code="<unknown>")
        if _STATION_CODE_RE.fullmatch(code) is None:
            raise FatalContractError(f"{PROVIDER_ID} unexpected FlowGauges feature_id: {code!r}")
        if code in stations:
            raise FatalContractError(f"{PROVIDER_ID} duplicate FlowGauges feature_id: {code!r}")
        feature_name = _require_nonblank_str(entry.get("feature_name"), field="feature_name", code=code)
        geometry = _require_nonblank_str(entry.get("geometry"), field="geometry", code=code)
        srid = entry.get("srid")
        if type(srid) is not int or srid != 4326:
            raise FatalContractError(f"{PROVIDER_ID} station {code!r} expected integer srid=4326, got {srid!r}")
        gis_uuid = _require_uuid(entry.get("id"), field="id", code=code)
        # Validate WKT syntax eagerly during native construction.
        WKT_MULTIPOINT_CONVERSION.apply("latitude", NativeColumn("geometry"), {"geometry": geometry})
        WKT_MULTIPOINT_CONVERSION.apply("longitude", NativeColumn("geometry"), {"geometry": geometry})
        stations[code] = {
            "feature_id": code,
            "feature_name": feature_name,
            "geometry": geometry,
            "srid": srid,
            "gis_feature_uuid": gis_uuid,
            "sub_basins": set(),
            "dws_realtime_uuid": None,
            "zednet_realtime_uuid": None,
            "merged_daily_uuid": None,
        }

    if not stations:
        raise FatalContractError(f"{PROVIDER_ID} FlowGauges yielded zero stations")

    by_id: dict[str, dict[str, Any]] = {}
    for node in jstree_nodes:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str):
            raise FatalContractError(f"{PROVIDER_ID} JsTreeDataTable entry must be an object with string id")
        by_id[node["id"]] = node

    for node in jstree_nodes:
        if node.get("type") == "group":
            continue
        path = _full_jstree_path(node, by_id)
        parts = path.split(" / ")
        if "Processed" in parts:
            continue

        matched_spec = None
        for spec in PRODUCT_SPECS:
            if path.startswith(spec.jstree_prefix):
                matched_spec = spec
                break
        if matched_spec is None:
            continue

        if len(parts) < 4:
            raise FatalContractError(f"{PROVIDER_ID} unexpected JsTree path depth: {path!r}")
        basin = parts[2].strip()
        if basin not in _VALID_SUB_BASINS:
            raise FatalContractError(f"{PROVIDER_ID} unexpected sub-basin {basin!r} in path {path!r}")

        text = str(node.get("text", "")).strip()
        code = text.split()[0] if text else ""
        if code not in stations:
            raise FatalContractError(
                f"{PROVIDER_ID} JsTree node {path!r} references station {code!r} not in FlowGauges"
            )

        data = node.get("data")
        unit = data.get("timeseries_unit") if isinstance(data, dict) else None
        # Empty placeholder nodes (e.g. X3H023 MergedTS/Flow with timeseries_unit={})
        # lack an established unit and carry zero observations; exclude from series admission.
        if matched_spec.product_id == "discharge_daily_merged" and unit == {}:
            continue
        if unit != "m^3/s":
            raise FatalContractError(
                f"{PROVIDER_ID} JsTree node {path!r} has unexpected timeseries_unit {unit!r}; expected 'm^3/s'"
            )

        ts_uuid = _require_uuid(node.get("id"), field="id", code=code)
        station_entry = stations[code]
        if station_entry[matched_spec.uuid_col] is not None:
            raise FatalContractError(f"{PROVIDER_ID} duplicate {matched_spec.product_id} series for station {code!r}")
        station_entry[matched_spec.uuid_col] = ts_uuid
        cast("set[str]", station_entry["sub_basins"]).add(basin)

    native_rows: list[dict[str, object]] = []
    for code in sorted(stations):
        entry = stations[code]
        basins = sorted(cast("set[str]", entry["sub_basins"]))
        if len(basins) != 1:
            raise FatalContractError(
                f"{PROVIDER_ID} station {code!r} must resolve to exactly one sub-basin, got {basins!r}"
            )
        if not any(entry[spec.uuid_col] is not None for spec in PRODUCT_SPECS):
            raise FatalContractError(f"{PROVIDER_ID} station {code!r} has zero admitted discharge series")
        native_rows.append(
            {
                "feature_id": entry["feature_id"],
                "feature_name": entry["feature_name"],
                "sub_basin": basins[0],
                "geometry": entry["geometry"],
                "srid": entry["srid"],
                "gis_feature_uuid": entry["gis_feature_uuid"],
                "dws_realtime_uuid": entry["dws_realtime_uuid"],
                "zednet_realtime_uuid": entry["zednet_realtime_uuid"],
                "merged_daily_uuid": entry["merged_daily_uuid"],
            }
        )

    frame = pl.DataFrame(native_rows, schema=NATIVE_SCHEMA).sort("feature_id")
    return stamp_native_table(frame, retrieved_at=retrieved_at)


def build_series_uuids_bytes(native_table: NativeTable) -> bytes:
    """Serialize the packaged ``station_codes.json`` lookup mapping verified against ``croissant.json``."""
    mapping: dict[str, dict[str, str]] = {}
    for row in native_table.data.sort("feature_id").to_dicts():
        station_id = str(row["feature_id"])
        per_station: dict[str, str] = {}
        for spec in PRODUCT_SPECS:
            raw_uuid = row.get(spec.uuid_col)
            if isinstance(raw_uuid, str) and raw_uuid:
                per_station[spec.product_id] = raw_uuid
        if per_station:
            mapping[station_id] = per_station
    return (json.dumps(mapping, indent=2, sort_keys=True) + "\n").encode("utf-8")


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedZaIucmaCatalogue:
    """Build canonical ``za_iucma`` catalogue tables and verify origin and provenance contracts."""
    station_rows: list[dict[str, object]] = []
    sp_rows: list[dict[str, object]] = []

    for row in native_table.data.sort("feature_id").to_dicts():
        sid = str(row["feature_id"])
        lat = WKT_MULTIPOINT_CONVERSION.apply("latitude", NativeColumn("geometry"), row)
        lon = WKT_MULTIPOINT_CONVERSION.apply("longitude", NativeColumn("geometry"), row)
        crs = SRID_TO_EPSG_CONVERSION.apply("crs", NativeColumn("srid"), row)
        if not isinstance(lat, float) or not isinstance(lon, float):
            raise FatalContractError(f"{PROVIDER_ID} failed to extract coordinates for {sid!r}")
        if not (
            _WMA2_LAT_BOUNDS[0] <= lat <= _WMA2_LAT_BOUNDS[1] and _WMA2_LON_BOUNDS[0] <= lon <= _WMA2_LON_BOUNDS[1]
        ):
            raise FatalContractError(f"{PROVIDER_ID} coordinates out of WMA 2 bounds for {sid!r}: ({lat}, {lon})")
        station_rows.append(
            {
                "provider_id": PROVIDER_ID,
                "station_id": sid,
                "latitude": lat,
                "longitude": lon,
                "crs": crs,
            }
        )
        for spec in PRODUCT_SPECS:
            raw_uuid = row.get(spec.uuid_col)
            if isinstance(raw_uuid, str) and raw_uuid:
                sp_rows.append(
                    {
                        "provider_id": PROVIDER_ID,
                        "station_id": sid,
                        "product_id": spec.product_id,
                        "availability": "available",
                        "availability_reason": f"JsTreeDataTable lists {spec.jstree_prefix} series UUID {raw_uuid}",
                        "published_record_start_date": None,
                        "published_record_end_date": None,
                        "last_catalogue_check": checked_on,
                    }
                )

    products: ProductCatalog = pl.DataFrame(
        product_catalogue_rows(),
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    ).sort("product_id")
    stations: StationCatalog = pl.DataFrame(
        station_rows,
        schema=STATION_CATALOG_SCHEMA.polars_schema,
    ).sort("station_id")
    station_products: StationProductCatalog = (
        pl.DataFrame(sp_rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .with_columns(pl.col("availability").cast(AvailabilityDtype))
        .sort(["station_id", "product_id"])
    )
    enforce_catalogue_origins(ProviderId(PROVIDER_ID), origins, native_table, stations)

    terms = verified_source_terms(provenance.source_records)
    provider_info: dict[str, object] = {
        "provider_id": PROVIDER_ID,
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": checked_on.isoformat(),
        "license": terms.get("license"),
        "citation": terms.get("citation"),
    }
    source_descriptions = catalogue_source_descriptions(native_table.data)

    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )
    return GeneratedZaIucmaCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


_ALLOWED_SUPPORT_KINDS = frozenset(
    {
        "terms_riverops_robots",
        "terms_riverops_flowsview",
        "terms_riverops_timeseriesview",
        "terms_riverops_contact",
        "terms_riverops_privacy",
        "terms_riverops_terms_404",
        "terms_riverops_about_404",
        "terms_iucma_robots",
        "terms_iucma_root",
        "terms_iucma_hydrology",
        "terms_iucma_documents",
        "v2_gis_link",
        "v2_flows_datatable",
        "obs_x1h001_dws_null_start",
        "obs_x1h001_dws_sample",
        "obs_x1h001_merged_1999",
        "obs_x2h006_dws_parallel",
        "obs_x2h006_zednet_parallel",
        "obs_x2h006_merged_1990",
        "obs_x3h001_merged_jan2020",
        "obs_x3h001_merged_dec2026",
        "obs_x3h001_zednet_dec2026",
        "obs_w5h006_dws_sample",
        "obs_w5h022_zednet_sample",
        "obs_w5h022_merged_sample",
        "boundary_utc_z",
        "boundary_offset_plus02",
        "boundary_midnight_cross",
        "empty_prehistory",
        "empty_x3h023_merged",
    }
)


def _read_selection_and_originals(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label=PROVIDER_ID),
    )
    require_selection_native_revision(selection, provider=PROVIDER_ID)
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    flow_gauges_rows: list[object] | None = None
    jstree_nodes: list[object] | None = None
    retrieved_at: RetrievedAt | None = None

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
        receipt_rel = cap.get("receipt")
        if not isinstance(receipt_rel, str) or not receipt_rel:
            raise FatalContractError(f"{PROVIDER_ID} capture {kind!r} missing required receipt path")
        receipt_bytes = read_verified_input_bytes(
            evidence_root,
            receipt_rel,
            input_receipt=input_receipt,
            label=f"{PROVIDER_ID} receipt",
        )
        if kind in {"v2_gis_flowgauges", "v2_jstree"}:
            verify_terminal_http_receipt(
                receipt_bytes,
                body_bytes,
                source_url=rec.source_url,
                media_type_prefix="application/json",
                expected_body_file=Path(rec.repository_path).name,
                require_utf8_body=True,
                error_message=f"{PROVIDER_ID} {kind} HTTP receipt violates its acquisition identity",
            )
        recordings.append(rec)

        if kind == "v2_gis_flowgauges":
            flow_gauges_rows = cast("list[object]", json.loads(body_bytes))
            retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind == "v2_jstree":
            jstree_nodes = cast("list[object]", json.loads(body_bytes))
        elif kind not in _ALLOWED_SUPPORT_KINDS:
            raise FatalContractError(f"Unsupported {PROVIDER_ID} capture kind {kind!r}")

    if retrieved_at is None or flow_gauges_rows is None or jstree_nodes is None:
        raise FatalContractError(f"{PROVIDER_ID} selection missing required v2_gis_flowgauges or v2_jstree captures")

    native = station_native_table(flow_gauges_rows, jstree_nodes, retrieved_at=retrieved_at)
    return selection, tuple(recordings), native


def read_native_sources(
    evidence_root: Path,
    *,
    selection_path: str = f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json",
    input_receipt: RetainedInputReceipt,
) -> NativeTable:
    """Reconstruct ``za_iucma``'s derived native table strictly from retained originals."""
    _, _, native = _read_selection_and_originals(
        evidence_root, selection_path=selection_path, input_receipt=input_receipt
    )
    return native


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str = f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json",
    input_receipt: RetainedInputReceipt,
) -> ZaIucmaCatalogueSources:
    """Verify retained native table parity against selected originals and construct provenance."""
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
            revision=require_selection_native_revision(selection, provider=PROVIDER_ID),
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
    return ZaIucmaCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``za_iucma`` capture receipts with their provenance facts."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=True,
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``za_iucma`` catalogue outside source checkouts."""
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(CATALOGUE_PLUGIN, argv)


if __name__ == "__main__":
    raise SystemExit(main())
