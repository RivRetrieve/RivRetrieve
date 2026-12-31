"""Offline station catalogue and Format v4 metadata builder for Germany (Berlin) Wasserportal Berlin (``de_berlin``)."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from html import unescape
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

from .origins import (
    _UTM33_CRS,
    _UTM33_TO_WGS84,
    PROVIDER_NAME,
    STATION_CATALOGUE_ORIGINS,
    build_acquisition_provenance,
)
from .plugin import PROVIDER_ID
from .series import PRODUCT_SPECS, catalogue_product_rows, describe_associations

__all__ = [
    "HOSTED_THEMAS",
    "NATIVE_SOURCE_SCHEMA",
    "DeBerlinCatalogueSources",
    "GeneratedDeBerlinCatalogue",
    "build_catalogue",
    "main",
    "parse_messwerte_station_ids",
    "parse_station_info_pnp",
    "parse_tabelle_ow_hosted",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
]

HOSTED_THEMAS: frozenset[str] = frozenset({"ows", "owq", "wws"})

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "Messstellenname": pl.String,
        "Gewässer": pl.String,
        "Betreiber": pl.String,
        "Ausprägung": pl.String,
        "Flusskilometer": pl.Float64,
        "Messstellenstatus": pl.String,
        "Pegelnullpunkt (m +NHN)": pl.Float64,
        "pegelnullpunkt_datum": pl.String,
        "rechtswert": pl.Float64,
        "hochwert": pl.Float64,
        "station_thema": pl.String,
        "has_stage": pl.Boolean,
        "has_discharge": pl.Boolean,
        "has_water_temperature": pl.Boolean,
    }
)


@dataclass(frozen=True, slots=True)
class DeBerlinCatalogueSources:
    """Verified retained ``de_berlin`` native table, provenance, and check date."""

    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


@dataclass(frozen=True, slots=True)
class GeneratedDeBerlinCatalogue:
    """Canonical ``de_berlin`` Format v4 catalogue tables and provenance ready for publication."""

    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


_TR_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_TH_TD_RE = re.compile(r"<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>", re.S | re.I)
_TABLE_RE = re.compile(r"<table[^>]*>.*?</table>", re.S | re.I)
_HREF_RE = re.compile(r"href=[\"\']([^\"\']+)[\"\']", re.I)
_THEMA_RE = re.compile(r"(?:^|[?&])thema=([a-zA-Z0-9_]+)")
_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"<script.*?</script>|<style.*?</style>", re.S | re.I)
_WS_RE = re.compile(r"\s+")


def _strip_html(fragment: str) -> str:
    return _WS_RE.sub(" ", unescape(_TAG_RE.sub(" ", fragment))).strip()


def _parse_optional_float(raw: str | None, *, field_name: str, context: str) -> float | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned.lower() == "keine angabe":
        return None
    try:
        value = float(cleaned.replace(",", "."))
    except ValueError as exc:
        raise FatalContractError(f"{PROVIDER_ID} invalid float {cleaned!r} for {field_name} in {context}") from exc
    if not math.isfinite(value):
        raise FatalContractError(f"{PROVIDER_ID} non-finite float {cleaned!r} for {field_name} in {context}")
    return value


def _parse_required_float(raw: str, *, field_name: str, context: str) -> float:
    value = _parse_optional_float(raw, field_name=field_name, context=context)
    if value is None:
        raise FatalContractError(f"{PROVIDER_ID} missing required float for {field_name} in {context}")
    return value


def parse_tabelle_ow_hosted(html_bytes: bytes) -> dict[str, dict[str, object]]:
    """Parse hosted surface-water stations (``thema`` in ``ows|owq|wws``) from ``tabelle_ow`` HTML."""
    text = html_bytes.decode("iso-8859-15", errors="strict")
    tables = _TABLE_RE.findall(text)
    if not tables:
        raise FatalContractError(f"{PROVIDER_ID} tabelle_ow HTML contains no <table> element")
    station_table = cast("str", max(tables, key=len))
    rows = _TR_RE.findall(station_table)
    if len(rows) < 2:
        raise FatalContractError(f"{PROVIDER_ID} tabelle_ow HTML contains no data rows")

    stations: dict[str, dict[str, object]] = {}
    for row_html in rows[1:]:
        tds = _TD_RE.findall(row_html)
        if len(tds) < 10:
            continue
        cells = [_strip_html(td) for td in tds]
        hrefs = [unescape(h) for h in _HREF_RE.findall(row_html)]
        first_href = hrefs[0] if hrefs else ""
        if first_href.startswith("http"):
            continue
        thema_match = _THEMA_RE.search(first_href)
        thema = thema_match.group(1) if thema_match is not None else ""
        if thema not in HOSTED_THEMAS:
            continue

        station_id = cells[0]
        if not station_id:
            raise FatalContractError(f"{PROVIDER_ID} empty station_id in tabelle_ow")
        if station_id in stations:
            raise FatalContractError(f"{PROVIDER_ID} duplicate hosted station_id {station_id!r} in tabelle_ow")

        proj = cells[9]
        if proj != "UTM 33N":
            raise FatalContractError(
                f"{PROVIDER_ID} unexpected Projektion {proj!r} on hosted station {station_id!r} (expected 'UTM 33N')"
            )

        ctx = f"tabelle_ow station {station_id}"
        stations[station_id] = {
            "station_id": station_id,
            "Messstellenname": cells[1],
            "Betreiber": cells[2],
            "Ausprägung": cells[3],
            "Gewässer": cells[4],
            "Flusskilometer": _parse_optional_float(cells[5], field_name="Flusskilometer", context=ctx),
            "Messstellenstatus": cells[6] or None,
            "rechtswert": _parse_required_float(cells[7], field_name="Rechtswert", context=ctx),
            "hochwert": _parse_required_float(cells[8], field_name="Hochwert", context=ctx),
            "station_thema": thema,
        }
    if not stations:
        raise FatalContractError(f"{PROVIDER_ID} tabelle_ow parsed zero hosted stations")
    return stations


def parse_messwerte_station_ids(html_bytes: bytes, *, context: str) -> set[str]:
    """Parse hosted station IDs from Table 1 of a ``messwerte.php?anzeige=tabelle`` HTML page."""
    text = html_bytes.decode("iso-8859-15", errors="strict")
    tables = _TABLE_RE.findall(text)
    if len(tables) < 2:
        raise FatalContractError(f"{PROVIDER_ID} {context} HTML lacks main measurement table (found {len(tables)})")
    table = tables[1]
    rows = _TR_RE.findall(table)
    station_ids: set[str] = set()
    for row_html in rows[1:]:
        tds = _TD_RE.findall(row_html)
        if len(tds) < 7:
            continue
        hrefs = [unescape(h) for h in _HREF_RE.findall(row_html)]
        first_href = hrefs[0] if hrefs else ""
        if first_href.startswith("http"):
            continue
        sid = _strip_html(tds[0])
        if sid:
            station_ids.add(sid)
    if not station_ids:
        raise FatalContractError(f"{PROVIDER_ID} {context} parsed zero hosted station IDs")
    return station_ids


def parse_station_info_pnp(html_bytes: bytes, *, station_id: str) -> float | None:
    """Parse ``Pegelnullpunkt (m +NHN)`` from one hosted ``station.php?anzeige=i`` HTML page."""
    text = html_bytes.decode("iso-8859-15", errors="strict")
    if "konnte keine Messstelle" in text:
        raise FatalContractError(f"{PROVIDER_ID} station info page for {station_id!r} reported station not found")
    clean = _SCRIPT_STYLE_RE.sub(" ", text)
    for raw_k, raw_v in _TH_TD_RE.findall(clean):
        key = _strip_html(raw_k)
        if key == "Pegelnullpunkt (m +NHN)":
            return _parse_optional_float(
                _strip_html(raw_v),
                field_name="Pegelnullpunkt (m +NHN)",
                context=f"station_info {station_id}",
            )
    return None


def station_native_table(
    *,
    tabelle_ow_bytes: bytes,
    messwerte_ows_bytes: bytes,
    messwerte_odf_bytes: bytes,
    messwerte_owt_bytes: bytes,
    station_info_by_id: Mapping[str, bytes],
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Assemble deterministic ``de_berlin`` ``NativeTable`` from verified retained HTML bytes."""
    hosted = parse_tabelle_ow_hosted(tabelle_ow_bytes)
    ows_ids = parse_messwerte_station_ids(messwerte_ows_bytes, context="messwerte_ows")
    odf_ids = parse_messwerte_station_ids(messwerte_odf_bytes, context="messwerte_odf")
    owt_ids = parse_messwerte_station_ids(messwerte_owt_bytes, context="messwerte_owt")

    unknown_membership = (ows_ids | odf_ids | owt_ids) - hosted.keys()
    if unknown_membership:
        raise FatalContractError(
            f"{PROVIDER_ID} messwerte tables contain stations absent from hosted tabelle_ow: {sorted(unknown_membership)}"
        )

    rows: list[dict[str, object]] = []
    for sid in sorted(hosted):
        rec = hosted[sid]
        thema = cast("str", rec["station_thema"])
        if sid not in station_info_by_id:
            raise FatalContractError(f"{PROVIDER_ID} missing retained station info page for hosted station {sid!r}")
        pnp_m = parse_station_info_pnp(station_info_by_id[sid], station_id=sid)

        has_stage = sid in ows_ids or thema == "wws"
        has_discharge = sid in odf_ids
        has_water_temperature = sid in owt_ids

        if has_stage and pnp_m is None:
            raise FatalContractError(f"{PROVIDER_ID} missing Pegelnullpunkt (m +NHN) on stage station {sid!r}")
        if not has_stage and pnp_m is not None:
            raise FatalContractError(f"{PROVIDER_ID} unexpected Pegelnullpunkt on non-stage station {sid!r}")
        if not (has_stage or has_discharge or has_water_temperature):
            raise FatalContractError(f"{PROVIDER_ID} hosted station {sid!r} has zero parameter memberships")

        rows.append(
            {
                "station_id": sid,
                "Messstellenname": rec["Messstellenname"],
                "Gewässer": rec["Gewässer"],
                "Betreiber": rec["Betreiber"],
                "Ausprägung": rec["Ausprägung"],
                "Flusskilometer": rec["Flusskilometer"],
                "Messstellenstatus": rec["Messstellenstatus"],
                "Pegelnullpunkt (m +NHN)": pnp_m,
                "pegelnullpunkt_datum": "NHN" if pnp_m is not None else None,
                "rechtswert": rec["rechtswert"],
                "hochwert": rec["hochwert"],
                "station_thema": thema,
                "has_stage": has_stage,
                "has_discharge": has_discharge,
                "has_water_temperature": has_water_temperature,
            }
        )

    frame = pl.DataFrame(rows, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance,
    selection: Mapping[str, object],
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``de_berlin`` acquisition receipts with the facts of their original bodies."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=False,
    )


def _load_capture_bytes(
    evidence_root: Path,
    capture: Mapping[str, Any],
    *,
    input_receipt: RetainedInputReceipt,
    require_terminal_receipt: bool,
) -> tuple[bytes, RecordingReference]:
    body_rel = cast("str", capture["body"])
    rec_meta = cast("Mapping[str, Any]", capture["recording"])
    recording = RecordingReference(
        recording_id=cast("str", rec_meta["recording_id"]),
        repository_path=cast("str", rec_meta["repository_path"]),
        source_url=cast("str", rec_meta["source_url"]),
        retrieved_at=datetime.fromisoformat(cast("str", rec_meta["retrieved_at"])),
        media_type=cast("str", rec_meta["media_type"]),
        sha256=cast("str", rec_meta["sha256"]),
    )
    if recording.repository_path != body_rel:
        raise FatalContractError(
            f"{PROVIDER_ID} capture recording path {recording.repository_path!r} != body {body_rel!r}"
        )
    body_bytes = read_verified_input_bytes(
        evidence_root,
        body_rel,
        input_receipt=input_receipt,
        expected_sha256=recording.sha256,
    )
    if require_terminal_receipt:
        receipt_rel = cast("str", capture["receipt"])
        receipt_bytes = read_verified_input_bytes(
            evidence_root,
            receipt_rel,
            input_receipt=input_receipt,
        )
        verify_terminal_http_receipt(
            receipt_bytes,
            body_bytes,
            source_url=recording.source_url,
            expected_body_file=Path(body_rel).name,
            error_message=f"{PROVIDER_ID} terminal HTTP receipt verification failed for {recording.recording_id}",
        )
    return body_bytes, recording


def _load_station_info_pages(
    evidence_root: Path,
    selection: Mapping[str, Any],
    *,
    input_receipt: RetainedInputReceipt,
) -> dict[str, bytes]:
    info_root = cast("str", selection["station_info_root"])
    entries = cast("Sequence[Mapping[str, Any]]", selection["station_info_files"])
    if not entries:
        raise FatalContractError(f"{PROVIDER_ID} selection.json station_info_files is empty")
    result: dict[str, bytes] = {}
    for entry in entries:
        sid = cast("str", entry["station_id"])
        body_rel = f"{info_root}/{entry['body']}"
        receipt_rel = f"{info_root}/{entry['receipt']}"
        expected_sha = cast("str", entry["sha256"])
        source_url = cast("str", entry["source_url"])
        body_bytes = read_verified_input_bytes(
            evidence_root,
            body_rel,
            input_receipt=input_receipt,
            expected_sha256=expected_sha,
        )
        receipt_bytes = read_verified_input_bytes(
            evidence_root,
            receipt_rel,
            input_receipt=input_receipt,
        )
        verify_terminal_http_receipt(
            receipt_bytes,
            body_bytes,
            source_url=source_url,
            expected_body_file=Path(body_rel).name,
            error_message=f"{PROVIDER_ID} station info receipt verification failed for {sid}",
        )
        if sid in result:
            raise FatalContractError(f"{PROVIDER_ID} duplicate station_info_files entry for {sid!r}")
        result[sid] = body_bytes
    return result


def read_native_sources(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> NativeTable:
    """Reconstruct ``de_berlin`` ``NativeTable`` deterministically from retained originals."""
    selection = read_selection_document(
        evidence_root,
        selection_path,
        input_receipt=input_receipt,
        label=f"{PROVIDER_ID} catalogue selection",
    )
    captures_by_kind = {
        cast("str", cap["kind"]): cap for cap in cast("Sequence[Mapping[str, Any]]", selection["captures"])
    }
    tabelle_bytes, _ = _load_capture_bytes(
        evidence_root,
        captures_by_kind["tabelle_ow"],
        input_receipt=input_receipt,
        require_terminal_receipt=False,
    )
    ows_bytes, _ = _load_capture_bytes(
        evidence_root,
        captures_by_kind["messwerte_ows"],
        input_receipt=input_receipt,
        require_terminal_receipt=True,
    )
    odf_bytes, _ = _load_capture_bytes(
        evidence_root,
        captures_by_kind["messwerte_odf"],
        input_receipt=input_receipt,
        require_terminal_receipt=True,
    )
    owt_bytes, _ = _load_capture_bytes(
        evidence_root,
        captures_by_kind["messwerte_owt"],
        input_receipt=input_receipt,
        require_terminal_receipt=True,
    )
    station_info_by_id = _load_station_info_pages(evidence_root, selection, input_receipt=input_receipt)
    retrieved_at = RetrievedAt(datetime.fromisoformat(cast("str", selection["retrieved_at"])))
    return station_native_table(
        tabelle_ow_bytes=tabelle_bytes,
        messwerte_ows_bytes=ows_bytes,
        messwerte_odf_bytes=odf_bytes,
        messwerte_owt_bytes=owt_bytes,
        station_info_by_id=station_info_by_id,
        retrieved_at=retrieved_at,
    )


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> DeBerlinCatalogueSources:
    """Load verified ``de_berlin`` native table, retained recordings, and provenance for publication."""
    selection = read_selection_document(
        evidence_root,
        selection_path,
        input_receipt=input_receipt,
        label=f"{PROVIDER_ID} catalogue selection",
    )
    checked_on = date.fromisoformat(cast("str", selection["checked_on"]))
    native_rel = cast("str", selection["native_table"])
    native_revision = require_selection_native_revision(selection, provider=str(PROVIDER_ID))

    rebuilt_native = read_native_sources(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    if native_rel not in selected:
        raise FatalContractError(f"{PROVIDER_ID} required input {native_rel!r} is absent from selected inputs")
    native_member = selected[native_rel]
    native_path = evidence_root / native_rel
    retained_native = read_native_table(
        native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not rebuilt_native.data.equals(retained_native.data):
        raise FatalContractError(
            f"{PROVIDER_ID} retained native.parquet differs from offline rebuild of retained source captures"
        )
    native_identity = NativeTableIdentity(
        location_kind="retained",
        repository_path=native_rel,
        revision=native_revision,
        sha256=native_member.sha256,
        byte_size=native_member.byte_size,
    )

    captures_by_kind = {
        cast("str", cap["kind"]): cap for cap in cast("Sequence[Mapping[str, Any]]", selection["captures"])
    }
    capture_kinds = (
        "tabelle_ow",
        "messwerte_ows",
        "messwerte_odf",
        "messwerte_owt",
        "station_info_witness",
        "getting_data_pdf",
        "ckan_package",
        "govdata_dl_de_by",
        "series_ows_tw_xml",
        "series_ows_ew_csv",
        "series_odf_mw_csv",
        "series_owt_tw_csv",
        "series_wdf_ew_wsv_daily",
        "series_wws_tw_mv_xml",
    )
    recordings: list[RecordingReference] = []
    for kind in capture_kinds:
        cap = captures_by_kind[kind]
        require_term = kind not in {"tabelle_ow", "getting_data_pdf", "ckan_package", "govdata_dl_de_by"}
        _, rec = _load_capture_bytes(
            evidence_root,
            cap,
            input_receipt=input_receipt,
            require_terminal_receipt=require_term,
        )
        recordings.append(rec)

    acquisitions = tuple(
        AcquisitionRecord.model_validate(item)
        for item in cast("Sequence[object]", selection["publication_acquisitions"])
    )
    source_bindings = tuple(
        FactBinding.model_validate(item) for item in cast("Sequence[object]", selection["source_bindings"])
    )
    statements = tuple(
        SourceStatement.model_validate(item) for item in cast("Sequence[object]", selection["statements"])
    )

    provenance = build_acquisition_provenance(
        native_table=native_identity,
        recordings=tuple(recordings),
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )
    verify_provenance_statement_recordings(provenance, evidence_root)
    return DeBerlinCatalogueSources(
        native_table=retained_native,
        provenance=provenance,
        checked_on=checked_on,
    )


def _stations_from_native(native: NativeTable, origins: OriginDeclarations) -> StationCatalog:
    x_col = NativeColumn("rechtswert")
    y_col = NativeColumn("hochwert")
    station_rows: list[dict[str, object]] = []
    for row in native.data.sort("station_id").iter_rows(named=True):
        station_rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": str(row["station_id"]),
                "latitude": _UTM33_TO_WGS84.apply("latitude", y_col, row),
                "longitude": _UTM33_TO_WGS84.apply("longitude", x_col, row),
                "crs": _UTM33_CRS.apply("crs", x_col, row),
            }
        )
    stations: StationCatalog = pl.DataFrame(station_rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort(
        "station_id"
    )
    enforce_catalogue_origins(PROVIDER_ID, origins, native, stations)
    return stations


def _station_products_from_native(
    native: NativeTable, *, checked_on: date
) -> tuple[StationProductCatalog, list[tuple[str, str]]]:
    rows: list[dict[str, object]] = []
    associations: list[tuple[str, str]] = []
    for native_row in native.data.sort("station_id").iter_rows(named=True):
        sid = cast("str", native_row["station_id"])
        for spec in PRODUCT_SPECS:
            if not bool(native_row[spec.membership_column]):
                continue
            associations.append((sid, spec.product_id))
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": sid,
                    "product_id": spec.product_id,
                    "availability": "unknown",
                    "availability_reason": spec.unknown_reason,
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
    return frame, associations


def build_catalogue(
    native: NativeTable,
    origins: OriginDeclarations = STATION_CATALOGUE_ORIGINS,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedDeBerlinCatalogue:
    """Build canonical Format v4 ``de_berlin`` catalogue tables from verified ``NativeTable``."""
    stations = _stations_from_native(native, origins)
    products: ProductCatalog = pl.DataFrame(
        catalogue_product_rows(),
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    ).sort("product_id")
    station_products, associations = _station_products_from_native(native, checked_on=checked_on)
    source_descriptions = describe_associations(associations)

    terms = verified_source_terms(provenance.source_records)
    provider_info: dict[str, object] = {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "not_supported",
        "catalogue_version": checked_on.isoformat(),
        "license": terms.get("license"),
        "citation": terms.get("citation"),
    }
    packaged_catalogue_artifact_from_components(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )
    return GeneratedDeBerlinCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the shared offline catalogue CLI for ``de_berlin``."""
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(CATALOGUE_PLUGIN, argv)


if __name__ == "__main__":
    raise SystemExit(main())
