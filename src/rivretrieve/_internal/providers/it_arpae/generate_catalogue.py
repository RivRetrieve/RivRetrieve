"""Offline certified v3 catalogue builder for Italy (Emilia-Romagna) ARPAE-SIMC (``it_arpae``)."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    CatalogueBuildInputs,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputReceipt,
    SourceStatement,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    PROVIDER_INFO_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    validate_catalogue,
)
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import MetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.it_arpae.origins import (
    PROVIDER_ID,
    PROVIDER_NAME,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_NOTICE,
)
from rivretrieve._internal.providers.it_arpae.series import (
    PRODUCT_SPECS,
    SPECS_BY_EVE_COLLECTION,
    build_source_descriptions,
    product_native_coordinate,
    product_physical_facts,
)

if TYPE_CHECKING:
    from rivretrieve._internal.catalogue_origins import OriginDeclarations

# Non-flowing impoundments excluded per Step 1 maintainer scope decision (#1057):
# 4 dam reservoir _ids (Suviana, Invaso) and 7 off-channel flood-detention basin (Cassa) _ids.
EXCLUDED_RESERVOIR_STATIONS: frozenset[str] = frozenset({"3004", "5564", "12519", "12529"})
EXCLUDED_DETENTION_BASIN_STATIONS: frozenset[str] = frozenset(
    {"3108", "3110", "3112", "12517", "53150", "53151", "53237"}
)
EXCLUDED_STATIONS: frozenset[str] = EXCLUDED_RESERVOIR_STATIONS | EXCLUDED_DETENTION_BASIN_STATIONS

RT_ACTIVE_WINDOW_DAYS = 90

NATIVE_STATION_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "name": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "height": pl.Float64,
        "basin_name": pl.String,
        "subbasin_name": pl.String,
        "region_name": pl.String,
        "province_name": pl.String,
        "municipality_name": pl.String,
        "owner": pl.String,
        "maintainer": pl.String,
        "river_gauge_datum_m": pl.Float64,
        "dballe_id": pl.String,
        "dballe_network": pl.String,
        "lon_e5": pl.Int64,
        "lat_e5": pl.Int64,
        "portata_istantanea_network": pl.String,
        "water_temperature_dballe_id": pl.String,
    }
)

_ASSOCIATION_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "product_id": pl.String,
        "availability": AvailabilityDtype,
        "availability_reason": pl.String,
        "published_record_start_date": pl.Date,
        "published_record_end_date": pl.Date,
    }
)


@dataclass(frozen=True)
class GeneratedItArpaeCatalogue:
    provider_info: dict[str, object]
    products: pl.DataFrame
    stations: pl.DataFrame
    station_products: pl.DataFrame
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions
    station_metadata: pl.DataFrame | None = None


@dataclass(frozen=True)
class CatalogueSources:
    native_table: NativeTable
    associations: pl.DataFrame
    provenance: AcquisitionProvenance
    station_metadata: pl.DataFrame
    checked_on: date


def _parse_rfc1123_date(raw: object) -> date | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    return parsedate_to_datetime(raw).astimezone(UTC).date()


def _parse_iso_date(raw: object) -> date | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    return date.fromisoformat(raw[:10])


def _extract_portata_istantanea_sites(raw_bytes: bytes) -> dict[tuple[int, int], tuple[str, ...]]:
    """Return unique ``(lon_e5, lat_e5) -> sorted networks`` from ``portata_istantanea.json`` NDJSON."""
    by_coord: dict[tuple[int, int], set[str]] = {}
    for line in raw_bytes.decode("utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        coord = (int(obj["lon"]), int(obj["lat"]))
        by_coord.setdefault(coord, set()).add(str(obj["network"]))
    return {coord: tuple(sorted(nets)) for coord, nets in sorted(by_coord.items())}


def _active_archivesummary_map(
    archivesummary: Sequence[Mapping[str, object]],
    *,
    variable: str,
    cutoff_date: date,
) -> dict[str, date | None]:
    active: dict[str, date | None] = {}
    for row in archivesummary:
        if row.get("variable") != variable:
            continue
        end_date = _parse_iso_date(row.get("end"))
        if end_date is not None and end_date >= cutoff_date:
            active[str(row["station"])] = end_date
    return active


def _build_station_rows_and_associations(
    eve_stations_pages: Sequence[Sequence[Mapping[str, object]]],
    rt_stations_list: Sequence[Mapping[str, object]],
    archivesummary: Sequence[Mapping[str, object]],
    portata_bytes: bytes,
    *,
    retrieved_at: datetime | RetrievedAt,
    portata_retrieved_at: datetime | RetrievedAt | None = None,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    retrieved_dt = retrieved_at.value if isinstance(retrieved_at, RetrievedAt) else retrieved_at
    portata_dt = (
        portata_retrieved_at.value
        if isinstance(portata_retrieved_at, RetrievedAt)
        else (portata_retrieved_at if portata_retrieved_at is not None else retrieved_dt)
    )
    rt_by_id: dict[str, Mapping[str, object]] = {str(item["id"]): item for item in rt_stations_list}
    rt_coords: list[tuple[float, float, Mapping[str, object]]] = []
    for item in rt_stations_list:
        geom = item.get("geometry")
        if isinstance(geom, Mapping):
            coords = cast("Mapping[str, object]", geom).get("coordinates")
            if isinstance(coords, list) and len(coords) == 2:
                rt_coords.append((float(cast("float", coords[0])), float(cast("float", coords[1])), item))

    cutoff_date = retrieved_dt.date() - timedelta(days=RT_ACTIVE_WINDOW_DAYS)
    active_rt_daily_q = _active_archivesummary_map(
        archivesummary,
        variable="0,0,86400/1,-,-,-/B13226",
        cutoff_date=cutoff_date,
    )
    active_rt_wt = _active_archivesummary_map(
        archivesummary,
        variable="254,0,0/1,-,-,-/B13082",
        cutoff_date=cutoff_date,
    )
    portata_by_coord = _extract_portata_istantanea_sites(portata_bytes)
    hydro_hrefs = set(SPECS_BY_EVE_COLLECTION)
    portata_checked_on = portata_dt.date()

    eve_stations: list[Mapping[str, object]] = [st for page in eve_stations_pages for st in page]
    native_rows: list[dict[str, object]] = []
    assoc_rows: list[dict[str, object]] = []
    matched_portata_keys: set[tuple[str, int, int]] = set()

    for st in eve_stations:
        station_id = str(st["_id"])
        if station_id in EXCLUDED_STATIONS:
            continue
        summaries = [
            sm for sm in cast("list[dict[str, object]]", st.get("summaries") or []) if sm.get("href") in hydro_hrefs
        ]
        if not summaries:
            continue

        geom = cast("Mapping[str, object]", st["geometry"])
        lon, lat = (
            float(cast("list[float]", geom["coordinates"])[0]),
            float(cast("list[float]", geom["coordinates"])[1]),
        )
        is_annali = any("annali_" in str(sm["href"]) for sm in summaries)

        cands = [
            (abs(rlon - lon) + abs(rlat - lat), str(rv["id"]), rv)
            for rlon, rlat, rv in rt_coords
            if abs(rlon - lon) < 2e-5 and abs(rlat - lat) < 2e-5
        ]
        if not cands:
            raise FatalContractError(f"it_arpae station {station_id!r} failed to match rt_data/stations")
        preferred = [c for c in cands if (c[2].get("network") == "idrtl9") == is_annali]
        rt_match = sorted(preferred or cands, key=lambda x: (x[0], x[1]))[0][2]

        dballe_id = str(rt_match["id"])
        dballe_network = str(rt_match["network"])
        lon_e5 = int(cast("int", rt_match["lon"]))
        lat_e5 = int(cast("int", rt_match["lat"]))

        basin_obj = cast("dict[str, object] | None", rt_match.get("basin"))
        subbasin_obj = cast("dict[str, object] | None", rt_match.get("subbasin"))
        region_obj = cast("dict[str, object] | None", rt_match.get("region"))
        province_obj = cast("dict[str, object] | None", rt_match.get("province"))
        muni_obj = cast("dict[str, object] | None", rt_match.get("municipality"))

        # Route B (portata_istantanea.json) match for non-annali Po telemetry stations.
        pi_net: str | None = None
        if not is_annali and (lon_e5, lat_e5) in portata_by_coord:
            nets = portata_by_coord[(lon_e5, lat_e5)]
            if "simnpr" in nets:
                pi_net = "simnpr"
                matched_portata_keys.add(("simnpr", lon_e5, lat_e5))

        # Route C (active B13082 water temperature) match for non-annali telemetry stations.
        wt_dballe_id: str | None = None
        if not is_annali:
            wt_matches: list[str] = []
            for cand_db_id in sorted(active_rt_wt):
                rv_wt = rt_by_id.get(cand_db_id)
                if (
                    rv_wt is not None
                    and int(cast("int", rv_wt["lon"])) == lon_e5
                    and int(cast("int", rv_wt["lat"])) == lat_e5
                ):
                    wt_matches.append(cand_db_id)
            if len(wt_matches) > 1:
                raise FatalContractError(
                    f"Ambiguous it_arpae water temperature match at ({lon_e5}, {lat_e5}) for station {station_id!r}: {wt_matches!r}"
                )
            if wt_matches:
                wt_dballe_id = wt_matches[0]

        datum_raw = st.get("river_gauge_datum")
        datum_m = float(datum_raw) if isinstance(datum_raw, (int, float)) and not isinstance(datum_raw, bool) else None
        height_raw = st.get("height")
        height_m = (
            float(height_raw) if isinstance(height_raw, (int, float)) and not isinstance(height_raw, bool) else None
        )

        native_rows.append(
            {
                "station_id": station_id,
                "name": str(st["name"]),
                "latitude": lat,
                "longitude": lon,
                "height": height_m,
                "basin_name": str(basin_obj["name"]) if isinstance(basin_obj, dict) and basin_obj.get("name") else None,
                "subbasin_name": (
                    str(subbasin_obj["name"]) if isinstance(subbasin_obj, dict) and subbasin_obj.get("name") else None
                ),
                "region_name": (
                    str(region_obj["name"]) if isinstance(region_obj, dict) and region_obj.get("name") else None
                ),
                "province_name": (
                    str(province_obj["name"]) if isinstance(province_obj, dict) and province_obj.get("name") else None
                ),
                "municipality_name": (
                    str(muni_obj["name"]) if isinstance(muni_obj, dict) and muni_obj.get("name") else None
                ),
                "owner": str(st["owner"]) if st.get("owner") is not None else None,
                "maintainer": str(st["maintainer"]) if st.get("maintainer") is not None else None,
                "river_gauge_datum_m": datum_m,
                "dballe_id": dballe_id,
                "dballe_network": dballe_network,
                "lon_e5": lon_e5,
                "lat_e5": lat_e5,
                "portata_istantanea_network": pi_net,
                "water_temperature_dballe_id": wt_dballe_id,
            }
        )

        for sm in summaries:
            spec = SPECS_BY_EVE_COLLECTION[str(sm["href"])]
            assoc_rows.append(
                {
                    "station_id": station_id,
                    "product_id": spec.product_id,
                    "availability": "available",
                    "availability_reason": None,
                    "published_record_start_date": _parse_rfc1123_date(sm.get("reftime_start")),
                    "published_record_end_date": _parse_rfc1123_date(sm.get("reftime_end")),
                }
            )

        if is_annali and dballe_id in active_rt_daily_q:
            assoc_rows.append(
                {
                    "station_id": station_id,
                    "product_id": "discharge_daily_mean_realtime",
                    "availability": "available",
                    "availability_reason": "Rolling ~15-day Meteozen rt_data window",
                    "published_record_start_date": None,
                    "published_record_end_date": active_rt_daily_q[dballe_id],
                }
            )

        if pi_net is not None:
            assoc_rows.append(
                {
                    "station_id": station_id,
                    "product_id": "discharge_subdaily_realtime",
                    "availability": "available",
                    "availability_reason": "Rolling ~10-day portata_istantanea.json window",
                    "published_record_start_date": None,
                    "published_record_end_date": portata_checked_on,
                }
            )

        if wt_dballe_id is not None:
            assoc_rows.append(
                {
                    "station_id": station_id,
                    "product_id": "water_temperature_subdaily_realtime",
                    "availability": "available",
                    "availability_reason": "Rolling ~15-day Meteozen rt_data window (Kelvin -> degC)",
                    "published_record_start_date": None,
                    "published_record_end_date": active_rt_wt[wt_dballe_id],
                }
            )

    # Add remaining Route B fidupo Po mainstem gauges using their native DB-All.e station IDs.
    for (lon_e5, lat_e5), nets in sorted(portata_by_coord.items()):
        for net in nets:
            if (net, lon_e5, lat_e5) in matched_portata_keys:
                continue
            dballe_id = f"-/{lon_e5},{lat_e5}/{net}"
            rv = rt_by_id.get(dballe_id)
            if rv is None:
                raise FatalContractError(f"portata_istantanea.json station {dballe_id!r} absent from rt_data/stations")
            geom = cast("Mapping[str, object]", rv["geometry"])
            lon, lat = (
                float(cast("list[float]", geom["coordinates"])[0]),
                float(cast("list[float]", geom["coordinates"])[1]),
            )
            basin_obj = cast("dict[str, object] | None", rv.get("basin"))
            subbasin_obj = cast("dict[str, object] | None", rv.get("subbasin"))
            region_obj = cast("dict[str, object] | None", rv.get("region"))
            province_obj = cast("dict[str, object] | None", rv.get("province"))
            muni_obj = cast("dict[str, object] | None", rv.get("municipality"))
            owner_obj = cast("dict[str, object] | None", rv.get("owner"))
            mgr_obj = cast("dict[str, object] | None", rv.get("manager"))
            height_raw = rv.get("height")
            height_m = (
                float(height_raw) if isinstance(height_raw, (int, float)) and not isinstance(height_raw, bool) else None
            )
            native_rows.append(
                {
                    "station_id": dballe_id,
                    "name": str(rv["name"]),
                    "latitude": lat,
                    "longitude": lon,
                    "height": height_m,
                    "basin_name": (
                        str(basin_obj["name"]) if isinstance(basin_obj, dict) and basin_obj.get("name") else None
                    ),
                    "subbasin_name": (
                        str(subbasin_obj["name"])
                        if isinstance(subbasin_obj, dict) and subbasin_obj.get("name")
                        else None
                    ),
                    "region_name": (
                        str(region_obj["name"]) if isinstance(region_obj, dict) and region_obj.get("name") else None
                    ),
                    "province_name": (
                        str(province_obj["name"])
                        if isinstance(province_obj, dict) and province_obj.get("name")
                        else None
                    ),
                    "municipality_name": (
                        str(muni_obj["name"]) if isinstance(muni_obj, dict) and muni_obj.get("name") else None
                    ),
                    "owner": str(owner_obj["name"]) if isinstance(owner_obj, dict) and owner_obj.get("name") else None,
                    "maintainer": str(mgr_obj["name"]) if isinstance(mgr_obj, dict) and mgr_obj.get("name") else None,
                    "river_gauge_datum_m": None,
                    "dballe_id": dballe_id,
                    "dballe_network": net,
                    "lon_e5": lon_e5,
                    "lat_e5": lat_e5,
                    "portata_istantanea_network": net,
                    "water_temperature_dballe_id": None,
                }
            )
            assoc_rows.append(
                {
                    "station_id": dballe_id,
                    "product_id": "discharge_subdaily_realtime",
                    "availability": "available",
                    "availability_reason": "Rolling ~10-day portata_istantanea.json window",
                    "published_record_start_date": None,
                    "published_record_end_date": portata_checked_on,
                }
            )
    return native_rows, assoc_rows


def station_native_table(
    eve_stations_pages: Sequence[Sequence[Mapping[str, object]]],
    rt_stations_list: Sequence[Mapping[str, object]],
    archivesummary: Sequence[Mapping[str, object]],
    portata_bytes: bytes,
    *,
    retrieved_at: datetime | RetrievedAt,
) -> NativeTable:
    """Reconstruct the deterministic ARPAE-SIMC native station table from captured source payloads."""
    retrieved_wrapped = retrieved_at if isinstance(retrieved_at, RetrievedAt) else RetrievedAt(retrieved_at)
    native_rows, _ = _build_station_rows_and_associations(
        eve_stations_pages,
        rt_stations_list,
        archivesummary,
        portata_bytes,
        retrieved_at=retrieved_wrapped,
    )
    if not native_rows:
        raise FatalContractError("No flowing ARPAE stations extracted from source payloads")
    native_df = pl.DataFrame(native_rows, schema=NATIVE_STATION_SCHEMA).sort("station_id")
    return stamp_native_table(native_df, retrieved_wrapped)


def read_original(evidence_root: Path, reference: RecordingReference, *, input_receipt: RetainedInputReceipt) -> bytes:
    """Verify one selected publisher body against ``input_receipt`` before reading it."""
    from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

    selected = {item.consumer_path: item for item in input_receipt.inputs}
    member = selected.get(reference.repository_path)
    if member is None:
        raise FatalContractError(f"it_arpae original {reference.repository_path!r} absent from selected inputs")
    if member.sha256 != reference.sha256:
        raise FatalContractError(f"it_arpae original {reference.repository_path!r} SHA-256 differs from selection")
    verify_retained_input_files(
        input_receipt.model_copy(update={"inputs": (member,), "declaration_inputs": (), "support_inputs": ()}),
        evidence_root,
    )
    return (evidence_root / reference.repository_path).read_bytes()


def _read_selection(evidence_root: Path, selection_path: str, input_receipt: RetainedInputReceipt) -> dict:
    from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

    if selection_path not in {item.consumer_path for item in input_receipt.declaration_inputs}:
        raise FatalContractError("it_arpae selection requires a selected authored declaration")
    verify_retained_input_files(input_receipt, evidence_root)
    selection = json.loads((evidence_root / selection_path).read_bytes())
    if not isinstance(selection, dict) or not isinstance(selection.get("captures"), list):
        raise FatalContractError("it_arpae selection requires explicit captures")
    return selection


def _selection_field(selection: Mapping[str, object], key: str) -> object:
    if key not in selection:
        raise FatalContractError(f"it_arpae selection lacks required key {key!r}")
    return selection[key]


def _extract_native_captures(
    evidence_root: Path,
    captures: list[dict],
    *,
    input_receipt: RetainedInputReceipt,
) -> tuple[
    list[list[Mapping[str, object]]],
    list[Mapping[str, object]],
    list[Mapping[str, object]],
    bytes,
    RetrievedAt,
    RetrievedAt,
    list[RecordingReference],
]:
    eve_pages: list[tuple[int, list[Mapping[str, object]]]] = []
    rt_stations: list[Mapping[str, object]] | None = None
    archivesummary: list[Mapping[str, object]] | None = None
    portata_bytes: bytes | None = None
    portata_retrieved_at: datetime | None = None
    timestamps: list[datetime] = []
    recordings: list[RecordingReference] = []

    for capture in captures:
        kind = capture.get("kind")
        if kind not in {"eve_stations", "rt_stations", "rt_archivesummary", "portata_istantanea"}:
            continue
        reference = RecordingReference.model_validate(capture["recording"])
        if reference.repository_path != capture.get("body"):
            raise FatalContractError(f"it_arpae capture body disagrees with recording identity for {kind!r}")
        raw = read_original(evidence_root, reference, input_receipt=input_receipt)
        recordings.append(reference)
        timestamps.append(reference.retrieved_at)
        if kind == "eve_stations":
            page_doc = json.loads(raw.decode("utf-8"))
            eve_pages.append((int(capture.get("page", len(eve_pages) + 1)), page_doc["_items"]))
        elif kind == "rt_stations":
            if rt_stations is not None:
                raise FatalContractError("it_arpae selection requires exactly one rt_stations capture")
            rt_stations = json.loads(raw.decode("utf-8"))
        elif kind == "rt_archivesummary":
            if archivesummary is not None:
                raise FatalContractError("it_arpae selection requires exactly one rt_archivesummary capture")
            archivesummary = json.loads(raw.decode("utf-8"))
        else:
            if portata_bytes is not None:
                raise FatalContractError("it_arpae selection requires exactly one portata_istantanea capture")
            portata_bytes = raw
            portata_retrieved_at = reference.retrieved_at

    if (
        not eve_pages
        or rt_stations is None
        or archivesummary is None
        or portata_bytes is None
        or portata_retrieved_at is None
    ):
        raise FatalContractError("it_arpae selection lacks required native captures")
    ordered_pages = [items for _, items in sorted(eve_pages, key=lambda x: x[0])]
    latest_ts = max(timestamps)
    return (
        ordered_pages,
        rt_stations,
        archivesummary,
        portata_bytes,
        RetrievedAt(latest_ts),
        RetrievedAt(portata_retrieved_at),
        recordings,
    )


def read_native_sources(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> NativeTable:
    """Reconstruct ``it_arpae`` native table offline from verified retained captures."""
    selection = _read_selection(evidence_root, selection_path, input_receipt)
    eve_pages, rt_stations, archivesummary, portata_bytes, retrieved_at, _, _ = _extract_native_captures(
        evidence_root, selection["captures"], input_receipt=input_receipt
    )
    return station_native_table(
        eve_pages,
        rt_stations,
        archivesummary,
        portata_bytes,
        retrieved_at=retrieved_at,
    )


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> CatalogueSources:
    """Recompute native rows, associations, metadata, and provenance offline from selected originals."""
    from rivretrieve._internal.catalogues.native import read_native_table
    from rivretrieve._internal.providers.it_arpae.origins import build_acquisition_provenance
    from rivretrieve._internal.providers.it_arpae.station_metadata import project_station_metadata

    selection = _read_selection(evidence_root, selection_path, input_receipt)
    captures = selection["captures"]
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = _selection_field(selection, "native_table")
    native_revision = _selection_field(selection, "native_revision")
    raw_acquisitions = _selection_field(selection, "publication_acquisitions")
    raw_bindings = _selection_field(selection, "source_bindings")
    raw_statements = _selection_field(selection, "statements")
    raw_checked_on = _selection_field(selection, "checked_on")
    if (
        not isinstance(native_path, str)
        or not isinstance(native_revision, str)
        or not isinstance(raw_acquisitions, list)
        or not isinstance(raw_bindings, list)
        or not isinstance(raw_statements, list)
        or not isinstance(raw_checked_on, str)
    ):
        raise FatalContractError("it_arpae selection contains invalid metadata types")
    try:
        checked_on = date.fromisoformat(raw_checked_on)
    except ValueError as exc:
        raise FatalContractError(f"it_arpae selection checked_on is not valid ISO date: {raw_checked_on!r}") from exc

    if native_path not in selected:
        raise FatalContractError("it_arpae native table is absent from selected inputs")
    member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path, expected_sha256=member.sha256, expected_byte_size=member.byte_size
    )

    eve_pages, rt_stations, archivesummary, portata_bytes, retrieved_at, portata_retrieved_at, recordings = (
        _extract_native_captures(evidence_root, captures, input_receipt=input_receipt)
    )
    native_rows, assoc_rows = _build_station_rows_and_associations(
        eve_pages,
        rt_stations,
        archivesummary,
        portata_bytes,
        retrieved_at=retrieved_at,
        portata_retrieved_at=portata_retrieved_at,
    )
    reconstructed = stamp_native_table(
        pl.DataFrame(native_rows, schema=NATIVE_STATION_SCHEMA).sort("station_id"),
        retrieved_at,
    ).data
    if not native.data.equals(reconstructed):
        raise FatalContractError("it_arpae retained native differs from selected original reconstruction")

    for capture in captures:
        kind = capture.get("kind")
        if kind in {"eve_stations", "rt_stations", "rt_archivesummary", "portata_istantanea"}:
            continue
        if kind not in {"eve_datasets", "terms", "dballe_tranges"}:
            raise FatalContractError(f"Unknown capture kind {kind!r} in it_arpae selection")
        reference = RecordingReference.model_validate(capture["recording"])
        if reference.repository_path != capture.get("body"):
            raise FatalContractError(f"it_arpae capture body disagrees with recording identity for {kind!r}")
        read_original(evidence_root, reference, input_receipt=input_receipt)
        recordings.append(reference)

    associations = pl.DataFrame(assoc_rows, schema=_ASSOCIATION_SCHEMA).sort("station_id", "product_id")
    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path=native_path,
            revision=native_revision,
            sha256=member.sha256,
            byte_size=member.byte_size,
        ),
        tuple(recordings),
        acquisitions=tuple(AcquisitionRecord.model_validate(item) for item in raw_acquisitions),
        source_bindings=tuple(FactBinding.model_validate(item) for item in raw_bindings),
        statements=tuple(SourceStatement.model_validate(item) for item in raw_statements),
    )
    stations = pl.DataFrame(
        {
            "provider_id": [PROVIDER_ID] * native.data.height,
            "station_id": native.data["station_id"].to_list(),
            "latitude": native.data["latitude"].to_list(),
            "longitude": native.data["longitude"].to_list(),
            "crs": ["EPSG:4326"] * native.data.height,
        },
        schema=STATION_CATALOG_SCHEMA.polars_schema,
    ).sort("station_id")
    return CatalogueSources(
        native_table=native,
        associations=associations,
        provenance=provenance,
        station_metadata=project_station_metadata(native, stations),
        checked_on=checked_on,
    )


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    associations: pl.DataFrame,
    checked_on: date,
    provenance: AcquisitionProvenance,
    station_metadata: pl.DataFrame | None = None,
) -> GeneratedItArpaeCatalogue:
    """Assemble the official ``it_arpae`` v3 catalogue from verified native rows, origins, and associations."""
    from rivretrieve._internal.catalogue_origins import enforce_catalogue_origins
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.providers.it_arpae.station_metadata import project_station_metadata

    stations = pl.DataFrame(
        {
            "provider_id": [PROVIDER_ID] * native_table.data.height,
            "station_id": native_table.data["station_id"].to_list(),
            "latitude": native_table.data["latitude"].to_list(),
            "longitude": native_table.data["longitude"].to_list(),
            "crs": ["EPSG:4326"] * native_table.data.height,
        },
        schema=STATION_CATALOG_SCHEMA.polars_schema,
    ).sort("station_id")
    enforce_catalogue_origins(ProviderId(PROVIDER_ID), origins, native_table, stations)
    if provenance is None or provenance.provider_id != PROVIDER_ID:
        raise FatalContractError("Official it_arpae catalogue requires selected acquisition provenance")

    products = pl.DataFrame(
        [
            product_row(
                PROVIDER_ID,
                spec.product_id,
                product_native_coordinate(spec),
                product_physical_facts(spec),
            )
            for spec in PRODUCT_SPECS
        ],
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    ).sort("product_id")

    station_products = (
        associations.with_columns(
            pl.lit(PROVIDER_ID).cast(pl.String).alias("provider_id"),
            pl.lit(checked_on).cast(pl.Date).alias("last_catalogue_check"),
        )
        .select(list(STATION_PRODUCT_CATALOG_SCHEMA.polars_schema.keys()))
        .cast(STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .sort(["station_id", "product_id"])
    )

    statements = {
        statement.kind: statement.exact_text for source in provenance.source_records for statement in source.statements
    }
    provider_info: dict[str, object] = {
        "provider_id": PROVIDER_ID,
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": checked_on.isoformat(),
        "license": statements.get("license"),
        "citation": statements.get("citation"),
    }
    validate_catalogue(
        pl.DataFrame([provider_info], schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema),
        PROVIDER_INFO_CATALOG_SCHEMA,
        on_issue="raise",
    )
    validate_catalogue(products, PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(stations, STATION_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(station_products, STATION_PRODUCT_CATALOG_SCHEMA, on_issue="raise")

    resolved_metadata = (
        station_metadata if station_metadata is not None else project_station_metadata(native_table, stations)
    )
    source_descriptions = build_source_descriptions(
        tuple(station_products.select("station_id", "product_id").iter_rows())
    )
    return GeneratedItArpaeCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        station_metadata=resolved_metadata,
    )


def write_catalogue(
    catalogue: GeneratedItArpaeCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: tuple[MetadataField, ...] = (),
) -> None:
    """Publish deterministic v3 ``it_arpae`` catalogue tables, metadata, ``station_codes.json``, and descriptor."""
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence import EvidenceHeader
    from rivretrieve._internal.catalogues.evidence_encoding import EVIDENCE_FILENAMES, parse_catalogue_evidence
    from rivretrieve._internal.catalogues.publication import build_catalogue_metadata

    files: dict[str, bytes] = {
        "provider.json": (json.dumps(catalogue.provider_info, sort_keys=True, separators=(",", ":")) + "\n").encode()
    }
    for name, frame in (
        ("products", catalogue.products),
        ("stations", catalogue.stations),
        ("station_products", catalogue.station_products),
    ):
        buf = BytesIO()
        frame.write_parquet(buf)
        files[f"{name}.parquet"] = buf.getvalue()

    metadata = build_catalogue_metadata(
        catalogue.acquisition_provenance,
        (STATION_CATALOGUE_ORIGINS,),
        files,
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=metadata_fields,
        station_metadata=catalogue.station_metadata,
        metadata_implementation=(
            "src/rivretrieve/_internal/providers/it_arpae/station_metadata.py",
            "project_station_metadata",
        )
        if catalogue.station_metadata is not None
        else None,
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
    )
    evidence = parse_catalogue_evidence(
        EvidenceHeader.model_validate_json(metadata["provenance.json"]),
        {filename: metadata[filename] for filename in EVIDENCE_FILENAMES.values()},
    )
    station_codes: dict[str, dict[str, object]] = {}
    for row in native_table.data.sort("station_id").iter_rows(named=True):
        entry: dict[str, object] = {
            "dballe_id": row["dballe_id"],
            "dballe_network": row["dballe_network"],
            "lon_e5": int(row["lon_e5"]),
            "lat_e5": int(row["lat_e5"]),
        }
        if row["river_gauge_datum_m"] is not None:
            entry["river_gauge_datum_m"] = float(row["river_gauge_datum_m"])
        if row["portata_istantanea_network"] is not None:
            entry["portata_istantanea_network"] = row["portata_istantanea_network"]
        if row["water_temperature_dballe_id"] is not None:
            entry["water_temperature_dballe_id"] = row["water_temperature_dballe_id"]
        station_codes[str(row["station_id"])] = entry
    metadata["station_codes.json"] = (json.dumps(station_codes, sort_keys=True, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )
    metadata.pop("croissant.json")
    metadata["croissant.json"] = (
        json.dumps(
            build_catalogue_descriptor(
                evidence,
                (STATION_CATALOGUE_ORIGINS,),
                {**files, **metadata},
                station_metadata_notice=STATION_METADATA_NOTICE,
            ),
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    ).encode("utf-8")

    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    for name, content in {**files, **metadata}.items():
        (output / name).write_bytes(content)


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native table or full v3 catalogue offline from selected originals."""
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.providers.it_arpae.origins import STATION_METADATA_FIELDS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", required=True)
    parser.add_argument("--input-receipt", type=Path, required=True)
    parser.add_argument("--native-only", action="store_true")
    parser.add_argument("--build-inputs", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    output = args.out.resolve()
    evidence_root = args.evidence_root.resolve(strict=True)
    if output.exists() or output.is_relative_to(evidence_root) or evidence_root.is_relative_to(output):
        raise FatalContractError("it_arpae native/catalogue output must be a new path separate from retained inputs")
    if any((parent / ".git").exists() for parent in (output, *output.parents)):
        raise FatalContractError("it_arpae native/catalogue output must stay outside source checkouts")

    receipt = RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
    if args.native_only:
        native = read_native_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
        write_native_table(native, output / "native.parquet")
        return 0

    if args.build_inputs is None:
        raise FatalContractError("it_arpae catalogue publication requires explicit --build-inputs")
    sources = read_catalogue_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
    catalogue = build_catalogue(
        sources.native_table,
        STATION_CATALOGUE_ORIGINS,
        associations=sources.associations,
        checked_on=sources.checked_on,
        provenance=sources.provenance,
        station_metadata=sources.station_metadata,
    )
    write_catalogue(
        catalogue,
        output,
        build_inputs=CatalogueBuildInputs.model_validate_json(args.build_inputs.read_bytes()),
        native_table=sources.native_table,
        metadata_fields=STATION_METADATA_FIELDS,
    )
    return 0


__all__ = [
    "EXCLUDED_DETENTION_BASIN_STATIONS",
    "EXCLUDED_RESERVOIR_STATIONS",
    "EXCLUDED_STATIONS",
    "NATIVE_STATION_SCHEMA",
    "RT_ACTIVE_WINDOW_DAYS",
    "CatalogueSources",
    "GeneratedItArpaeCatalogue",
    "build_catalogue",
    "main",
    "read_catalogue_sources",
    "read_native_sources",
    "read_original",
    "station_native_table",
    "write_catalogue",
]


if __name__ == "__main__":
    raise SystemExit(main())
