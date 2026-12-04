"""Offline certified v3 catalogue builder for Bavaria LfU GKD Bayern (``de_bayern``)."""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from html.parser import HTMLParser
from io import BytesIO
from math import isfinite
from pathlib import Path
from typing import TYPE_CHECKING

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
from rivretrieve._internal.providers.de_bayern.origins import (
    PROVIDER_ID,
    PROVIDER_NAME,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_NOTICE,
)
from rivretrieve._internal.providers.de_bayern.series import (
    PRODUCT_SPECS,
    build_source_descriptions,
    parse_drainage_area_km2,
    parse_pegelnullpunkt,
    product_native_coordinate,
    route_product_facts,
    validate_station_id,
)

if TYPE_CHECKING:
    from rivretrieve._internal.catalogue_origins import OriginDeclarations

# Defensive exclusion of the two standing/impounded v="S" stage stations whose HTML
# table headers claim 'Wasserstand [cm]' while publishing water-surface elevations in m ü. NHN.
EXCLUDED_VS_STAGE_STATIONS: frozenset[str] = frozenset({"11606353", "13134055"})

_LFUMAP_RE = re.compile(r"LfUMap\.init\((\{.*?\})\);", flags=re.DOTALL)
_URI_SLUG_RE = re.compile(
    r"^https?://www\.gkd\.bayern\.de/de/fluesse/(abfluss|wasserstand|wassertemperatur)/([a-z0-9_]+/[a-z0-9-]+-\d{8})/messwerte/?$"
)
_DATENBESTAND_RE = re.compile(r"Datenbestand\s+vom\s+(\d{2}\.\d{2}\.\d{4})\s+bis\s+zum\s+(\d{2}\.\d{2}\.\d{4})")

NATIVE_STATION_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "station_name": pl.String,
        "water_body": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "has_hydrometric_stammdaten": pl.Boolean,
        "drainage_area_km2": pl.Float64,
        "gauge_zero_m": pl.Float64,
        "gauge_zero_unit": pl.String,
        "gauge_zero_raw": pl.String,
        "operator": pl.String,
        "is_virtual_gauge": pl.Boolean,
        "abfluss_slug": pl.String,
        "wasserstand_slug": pl.String,
        "wassertemperatur_slug": pl.String,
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
class GeneratedDeBayernCatalogue:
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


class _StammdatenTableParser(HTMLParser):
    """Extract ``(key, value)`` rows from GKD Bayern's ``Stammdaten`` ``<table>``."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_table = False
        self._table_depth = 0
        self._saw_stammdaten_th = False
        self._in_th = False
        self._in_tr = False
        self._in_td = False
        self._th_buf: list[str] = []
        self._td_buf: list[str] = []
        self._row: list[str] = []
        self.pairs: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag == "table":
            if not self._in_table:
                self._in_table = True
                self._table_depth = 1
                self._saw_stammdaten_th = False
            else:
                self._table_depth += 1
        elif self._in_table and self._table_depth == 1:
            if tag == "th":
                self._in_th = True
                self._th_buf = []
            elif tag == "tr" and self._saw_stammdaten_th:
                self._in_tr = True
                self._row = []
            elif tag == "td" and self._in_tr:
                self._in_td = True
                self._td_buf = []

    def handle_endtag(self, tag: str) -> None:
        if not self._in_table:
            return
        if tag == "table":
            self._table_depth -= 1
            if self._table_depth == 0:
                self._in_table = False
                self._saw_stammdaten_th = False
        elif self._table_depth == 1:
            if tag == "th" and self._in_th:
                self._in_th = False
                th_text = " ".join("".join(self._th_buf).split())
                if th_text.startswith("Stammdaten"):
                    self._saw_stammdaten_th = True
            elif tag == "td" and self._in_td:
                self._in_td = False
                self._row.append(" ".join("".join(self._td_buf).split()))
            elif tag == "tr" and self._in_tr:
                self._in_tr = False
                if len(self._row) == 2:
                    self.pairs[self._row[0]] = self._row[1]

    def handle_data(self, data: str) -> None:
        if self._in_th:
            self._th_buf.append(data)
        elif self._in_td:
            self._td_buf.append(data)


def parse_lfumap_pointers(
    raw_html: bytes, expected_theme: str
) -> dict[str, tuple[dict[str, object], str]]:
    """Extract ``station_id -> (pointer_dict, route_slug)`` from a GKD map index page."""
    text = raw_html.decode("utf-8", errors="strict")
    match = _LFUMAP_RE.search(text)
    if match is None:
        raise FatalContractError(f"de_bayern {expected_theme} map HTML lacks LfUMap.init JSON")
    payload = json.loads(match.group(1))
    pointers = payload.get("pointer")
    if not isinstance(pointers, list) or not pointers:
        raise FatalContractError(f"de_bayern {expected_theme} LfUMap.init lacks non-empty pointer list")

    out: dict[str, tuple[dict[str, object], str]] = {}
    for item in pointers:
        if not isinstance(item, dict):
            raise FatalContractError(f"de_bayern {expected_theme} pointer item is not an object")
        sid = validate_station_id(str(item.get("p", "")))
        uri = str(item.get("uri", "")).strip()
        uri_match = _URI_SLUG_RE.match(uri)
        if uri_match is None or uri_match.group(1) != expected_theme:
            raise FatalContractError(f"de_bayern {expected_theme} station {sid} has unexpected uri {uri!r}")
        slug = uri_match.group(2)
        if not slug.endswith(f"-{sid}"):
            raise FatalContractError(f"de_bayern {expected_theme} slug {slug!r} does not end with -{sid}")
        if sid in out:
            raise FatalContractError(f"Duplicate station {sid} in de_bayern {expected_theme} LfUMap.init")
        out[sid] = (item, slug)
    return out


def parse_wt_download_page(raw_html: bytes) -> tuple[bool, date | None, date | None]:
    """Parse read-only ``wassertemperatur`` ``/download?wertart=tmw`` page for eligibility and span."""
    text = raw_html.decode("utf-8", errors="strict")
    if "Für diese Station ist kein Daten-Download möglich" in text:
        return False, None, None
    plain = " ".join(re.sub(r"<[^>]+>", " ", text).split())
    span_match = _DATENBESTAND_RE.search(plain)
    if span_match is not None:
        s_dmy, e_dmy = span_match.groups()
        s_date = date(int(s_dmy[6:10]), int(s_dmy[3:5]), int(s_dmy[0:2]))
        e_date = date(int(e_dmy[6:10]), int(e_dmy[3:5]), int(e_dmy[0:2]))
        return True, s_date, e_date
    if 'id="btn_dl"' in text:
        return True, None, None
    raise FatalContractError("de_bayern WT /download page carries neither disabled notice nor download form")


def parse_stammdaten_html(raw_html: bytes, expected_station_id: str) -> dict[str, str]:
    """Extract verified key-value pairs from a station's ``Stammdaten`` HTML page."""
    parser = _StammdatenTableParser()
    parser.feed(raw_html.decode("utf-8", errors="strict"))
    parser.close()
    if not parser.pairs:
        raise FatalContractError(f"de_bayern Stammdaten HTML for {expected_station_id} lacks Stammdaten table")
    found_id = parser.pairs.get("Messstellen-Nr.")
    if found_id != expected_station_id:
        raise FatalContractError(
            f"de_bayern Stammdaten Messstellen-Nr. {found_id!r} disagrees with expected {expected_station_id!r}"
        )
    return parser.pairs


def _parse_wgs84_coord(raw: object, *, name: str, lo: float, hi: float, station_id: str) -> float:
    if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
        raise FatalContractError(f"de_bayern {station_id} {name} must be numeric string/float, got {raw!r}")
    val = float(raw)
    if not isfinite(val) or not (lo <= val <= hi):
        raise FatalContractError(f"de_bayern {station_id} {name}={val} outside expected bounds [{lo}, {hi}]")
    return val


def build_native_and_associations(
    *,
    abfluss_map_html: bytes,
    wasserstand_map_html: bytes,
    wassertemperatur_map_html: bytes,
    wt_download_pages: Mapping[str, bytes],
    stammdaten_pages: Mapping[str, tuple[str, bytes]],
    retrieved_at: RetrievedAt,
) -> tuple[NativeTable, pl.DataFrame]:
    """Construct verified ``NativeTable`` and ``station_products`` associations from retained GKD HTML."""
    q_map = parse_lfumap_pointers(abfluss_map_html, "abfluss")
    w_map = parse_lfumap_pointers(wasserstand_map_html, "wasserstand")
    wt_map = parse_lfumap_pointers(wassertemperatur_map_html, "wassertemperatur")

    admitted_q = {sid for sid, (ptr, _) in q_map.items() if ptr.get("dl") == "2"}
    admitted_w = {
        sid
        for sid, (ptr, _) in w_map.items()
        if ptr.get("dl") == "2" and ptr.get("v") != "S" and sid not in EXCLUDED_VS_STAGE_STATIONS
    }

    if set(wt_download_pages.keys()) != set(wt_map.keys()):
        missing = sorted(set(wt_map.keys()) ^ set(wt_download_pages.keys()))
        raise FatalContractError(f"de_bayern WT download pages mismatch LfUMap WT stations: {missing[:5]!r}")

    admitted_wt: dict[str, tuple[date | None, date | None]] = {}
    for sid in sorted(wt_map):
        enabled, s_date, e_date = parse_wt_download_page(wt_download_pages[sid])
        if enabled:
            admitted_wt[sid] = (s_date, e_date)

    admitted_all = sorted(admitted_q | admitted_w | set(admitted_wt))
    if set(stammdaten_pages.keys()) != set(admitted_all):
        diff = sorted(set(admitted_all) ^ set(stammdaten_pages.keys()))
        raise FatalContractError(f"de_bayern Stammdaten pages mismatch admitted station union: {diff[:5]!r}")

    native_rows: list[dict[str, object]] = []
    assoc_rows: list[dict[str, object]] = []

    for sid in admitted_all:
        # Canonical pointer priority: admitted wasserstand > admitted abfluss > admitted wassertemperatur
        if sid in admitted_w:
            primary_ptr = w_map[sid][0]
            expected_src = "w"
        elif sid in admitted_q:
            primary_ptr = q_map[sid][0]
            expected_src = "q"
        else:
            primary_ptr = wt_map[sid][0]
            expected_src = "wt"

        st_src, st_bytes = stammdaten_pages[sid]
        if st_src != expected_src:
            raise FatalContractError(
                f"de_bayern station {sid} Stammdaten source {st_src!r} disagrees with priority {expected_src!r}"
            )
        st_kv = parse_stammdaten_html(st_bytes, sid)
        has_hydro = st_src in ("w", "q")

        if has_hydro:
            ezg_val = parse_drainage_area_km2(st_kv.get("Einzugsgebiet"))
            pnp_raw_cell = st_kv.get("Pegelnullpunktshöhe")
            pnp_val, pnp_unit = parse_pegelnullpunkt(pnp_raw_cell)
            pnp_raw = (
                " ".join(pnp_raw_cell.split())
                if pnp_raw_cell is not None and pnp_raw_cell.strip() not in ("", "--")
                else None
            )
        else:
            # WT-only Stammdaten omits Einzugsgebiet and Pegelnullpunktshöhe (never map Geländehöhe to gauge zero!)
            ezg_val = None
            pnp_val = None
            pnp_unit = None
            pnp_raw = None

        betreiber_raw = st_kv.get("Betreiber")
        operator = (
            " ".join(betreiber_raw.split())
            if betreiber_raw is not None and betreiber_raw.strip() not in ("", "--")
            else None
        )

        q_name = str(q_map[sid][0].get("n", "")) if sid in admitted_q else ""
        is_virtual = "(virtuell)" in q_name.lower() or "(virtuell)" in str(primary_ptr.get("n", "")).lower()

        station_name = str(primary_ptr.get("n", "")).strip()
        water_body = str(primary_ptr.get("g", "")).strip()
        if not station_name or not water_body:
            raise FatalContractError(f"de_bayern station {sid} lacks station_name or water_body in LfUMap.init")

        lat = _parse_wgs84_coord(primary_ptr.get("lat"), name="lat", lo=46.5, hi=51.5, station_id=sid)
        lon = _parse_wgs84_coord(primary_ptr.get("lon"), name="lon", lo=7.5, hi=14.5, station_id=sid)

        q_slug = q_map[sid][1] if sid in admitted_q else None
        w_slug = w_map[sid][1] if sid in admitted_w else None
        wt_slug = wt_map[sid][1] if sid in admitted_wt else None

        native_rows.append(
            {
                "station_id": sid,
                "station_name": station_name,
                "water_body": water_body,
                "latitude": lat,
                "longitude": lon,
                "has_hydrometric_stammdaten": has_hydro,
                "drainage_area_km2": ezg_val,
                "gauge_zero_m": pnp_val,
                "gauge_zero_unit": pnp_unit,
                "gauge_zero_raw": pnp_raw,
                "operator": operator,
                "is_virtual_gauge": is_virtual,
                "abfluss_slug": q_slug,
                "wasserstand_slug": w_slug,
                "wassertemperatur_slug": wt_slug,
            }
        )

        for spec in PRODUCT_SPECS:
            if spec.theme == "abfluss" and sid in admitted_q:
                assoc_rows.append(
                    {
                        "station_id": sid,
                        "product_id": spec.product_id,
                        "availability": "available",
                        "availability_reason": "Listed on /de/fluesse/abfluss with dl='2' (CC BY 4.0 Download-Daten)",
                        "published_record_start_date": None,
                        "published_record_end_date": None,
                    }
                )
            elif spec.theme == "wasserstand" and sid in admitted_w:
                assoc_rows.append(
                    {
                        "station_id": sid,
                        "product_id": spec.product_id,
                        "availability": "available",
                        "availability_reason": "Listed on /de/fluesse/wasserstand with dl='2' and v='W' (CC BY 4.0 Download-Daten)",
                        "published_record_start_date": None,
                        "published_record_end_date": None,
                    }
                )
            elif spec.theme == "wassertemperatur" and sid in admitted_wt:
                wt_start, wt_end = admitted_wt[sid]
                assoc_rows.append(
                    {
                        "station_id": sid,
                        "product_id": spec.product_id,
                        "availability": "available",
                        "availability_reason": "Listed on /de/fluesse/wassertemperatur with verified /download?wertart=tmw eligibility",
                        "published_record_start_date": wt_start if spec.stream == "jahreswerte" else None,
                        "published_record_end_date": wt_end if spec.stream == "jahreswerte" else None,
                    }
                )

    native = stamp_native_table(
        pl.DataFrame(native_rows, schema=NATIVE_STATION_SCHEMA).sort("station_id"),
        retrieved_at,
    )
    associations = pl.DataFrame(assoc_rows, schema=_ASSOCIATION_SCHEMA).sort("station_id", "product_id")
    return native, associations


def read_original(
    evidence_root: Path,
    reference: RecordingReference,
    *,
    input_receipt: RetainedInputReceipt,
) -> bytes:
    """Verify one selected publisher body against ``input_receipt`` before reading it."""
    from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

    selected = {item.consumer_path: item for item in input_receipt.inputs}
    member = selected.get(reference.repository_path)
    if member is None:
        raise FatalContractError(f"de_bayern original {reference.repository_path!r} absent from selected inputs")
    if member.sha256 != reference.sha256:
        raise FatalContractError(f"de_bayern original {reference.repository_path!r} SHA-256 differs from selection")
    verify_retained_input_files(
        input_receipt.model_copy(update={"inputs": (member,), "declaration_inputs": (), "support_inputs": ()}),
        evidence_root,
    )
    return (evidence_root / reference.repository_path).read_bytes()


def _read_selection(evidence_root: Path, selection_path: str, input_receipt: RetainedInputReceipt) -> dict:
    from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

    if selection_path not in {item.consumer_path for item in input_receipt.declaration_inputs}:
        raise FatalContractError("de_bayern selection requires a selected authored declaration")
    verify_retained_input_files(input_receipt, evidence_root)
    selection = json.loads((evidence_root / selection_path).read_bytes())
    if not isinstance(selection, dict) or not isinstance(selection.get("captures"), list):
        raise FatalContractError("de_bayern selection requires explicit captures")
    return selection


def _selection_field(selection: Mapping[str, object], key: str) -> object:
    if key not in selection:
        raise FatalContractError(f"de_bayern selection lacks required key {key!r}")
    return selection[key]


def _extract_native_captures(
    evidence_root: Path,
    captures: list[dict],
    *,
    input_receipt: RetainedInputReceipt,
) -> tuple[
    bytes,
    bytes,
    bytes,
    dict[str, bytes],
    dict[str, tuple[str, bytes]],
    RetrievedAt,
    list[RecordingReference],
]:
    q_html: bytes | None = None
    w_html: bytes | None = None
    wt_html: bytes | None = None
    wt_downloads: dict[str, bytes] = {}
    stammdaten_pages: dict[str, tuple[str, bytes]] = {}
    timestamps: list[datetime] = []
    recordings: list[RecordingReference] = []

    for capture in captures:
        kind = capture.get("kind")
        if kind not in {"map_abfluss", "map_wasserstand", "map_wassertemperatur", "wt_download", "stammdaten"}:
            continue
        reference = RecordingReference.model_validate(capture["recording"])
        if reference.repository_path != capture.get("body"):
            raise FatalContractError(f"de_bayern capture body disagrees with recording identity for {kind!r}")
        raw = read_original(evidence_root, reference, input_receipt=input_receipt)
        recordings.append(reference)
        timestamps.append(reference.retrieved_at)
        if kind == "map_abfluss":
            if q_html is not None:
                raise FatalContractError("de_bayern selection requires exactly one map_abfluss capture")
            q_html = raw
        elif kind == "map_wasserstand":
            if w_html is not None:
                raise FatalContractError("de_bayern selection requires exactly one map_wasserstand capture")
            w_html = raw
        elif kind == "map_wassertemperatur":
            if wt_html is not None:
                raise FatalContractError("de_bayern selection requires exactly one map_wassertemperatur capture")
            wt_html = raw
        elif kind == "wt_download":
            sid = validate_station_id(str(capture.get("station", "")))
            if sid in wt_downloads:
                raise FatalContractError(f"Duplicate wt_download capture for station {sid}")
            wt_downloads[sid] = raw
        elif kind == "stammdaten":
            sid = validate_station_id(str(capture.get("station", "")))
            st_src = str(capture.get("stammdaten_source", ""))
            if st_src not in ("w", "q", "wt") or sid in stammdaten_pages:
                raise FatalContractError(f"Invalid or duplicate stammdaten capture for station {sid}")
            stammdaten_pages[sid] = (st_src, raw)

    if q_html is None or w_html is None or wt_html is None or not wt_downloads or not stammdaten_pages:
        raise FatalContractError("de_bayern selection lacks required native map/stammdaten/wt_download captures")
    return (
        q_html,
        w_html,
        wt_html,
        wt_downloads,
        stammdaten_pages,
        RetrievedAt(max(timestamps)),
        recordings,
    )


def read_native_sources(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> NativeTable:
    """Reconstruct ``de_bayern`` native table offline from verified retained captures."""
    selection = _read_selection(evidence_root, selection_path, input_receipt)
    q_html, w_html, wt_html, wt_downloads, stammdaten_pages, retrieved_at, _ = _extract_native_captures(
        evidence_root, selection["captures"], input_receipt=input_receipt
    )
    native, _ = build_native_and_associations(
        abfluss_map_html=q_html,
        wasserstand_map_html=w_html,
        wassertemperatur_map_html=wt_html,
        wt_download_pages=wt_downloads,
        stammdaten_pages=stammdaten_pages,
        retrieved_at=retrieved_at,
    )
    return native


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> CatalogueSources:
    """Recompute native rows, associations, metadata, and provenance offline from selected originals."""
    from rivretrieve._internal.catalogues.native import read_native_table
    from rivretrieve._internal.providers.de_bayern.origins import build_acquisition_provenance
    from rivretrieve._internal.providers.de_bayern.station_metadata import project_station_metadata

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
        raise FatalContractError("de_bayern selection contains invalid metadata types")
    try:
        checked_on = date.fromisoformat(raw_checked_on)
    except ValueError as exc:
        raise FatalContractError(f"de_bayern selection checked_on is not valid ISO date: {raw_checked_on!r}") from exc

    if native_path not in selected:
        raise FatalContractError("de_bayern native table is absent from selected inputs")
    member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path, expected_sha256=member.sha256, expected_byte_size=member.byte_size
    )

    q_html, w_html, wt_html, wt_downloads, stammdaten_pages, retrieved_at, recordings = _extract_native_captures(
        evidence_root, captures, input_receipt=input_receipt
    )
    reconstructed, associations = build_native_and_associations(
        abfluss_map_html=q_html,
        wasserstand_map_html=w_html,
        wassertemperatur_map_html=wt_html,
        wt_download_pages=wt_downloads,
        stammdaten_pages=stammdaten_pages,
        retrieved_at=retrieved_at,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("de_bayern retained native differs from selected original reconstruction")

    for capture in captures:
        kind = capture.get("kind")
        if kind in {"map_abfluss", "map_wasserstand", "map_wassertemperatur", "wt_download", "stammdaten"}:
            continue
        if kind not in {"terms", "robots", "download_methodology", "daily_witness", "subdaily_witness", "excluded_witness"}:
            raise FatalContractError(f"Unknown capture kind {kind!r} in de_bayern selection")
        reference = RecordingReference.model_validate(capture["recording"])
        if reference.repository_path != capture.get("body"):
            raise FatalContractError(f"de_bayern capture body disagrees with recording identity for {kind!r}")
        read_original(evidence_root, reference, input_receipt=input_receipt)
        recordings.append(reference)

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
) -> GeneratedDeBayernCatalogue:
    """Assemble the official ``de_bayern`` v3 catalogue from verified native rows, origins, and associations."""
    from rivretrieve._internal.catalogue_origins import enforce_catalogue_origins
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.providers.de_bayern.station_metadata import project_station_metadata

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
        raise FatalContractError("Official de_bayern catalogue requires selected acquisition provenance")

    products = pl.DataFrame(
        [
            product_row(
                PROVIDER_ID,
                spec.product_id,
                product_native_coordinate(spec),
                route_product_facts(spec.product_id),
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

    datum_by_station = {
        str(row["station_id"]): (str(row["gauge_zero_unit"]) if row["gauge_zero_unit"] is not None else None)
        for row in native_table.data.select("station_id", "gauge_zero_unit").iter_rows(named=True)
    }
    grouped: dict[tuple[str, str | None], list[str]] = {}
    for sid, pid in station_products.select("station_id", "product_id").iter_rows():
        v_datum = datum_by_station.get(sid) if pid.startswith("stage_") else None
        grouped.setdefault((pid, v_datum), []).append(sid)

    source_descriptions = SourceDescriptions(
        provider_id=PROVIDER_ID,
        descriptions=build_source_descriptions(
            tuple(
                (pid, v_datum, sids)
                for (pid, v_datum), sids in sorted(grouped.items(), key=lambda x: (x[0][0], x[0][1] or ""))
            )
        ),
    )
    return GeneratedDeBayernCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        station_metadata=resolved_metadata,
    )


def write_catalogue(
    catalogue: GeneratedDeBayernCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: tuple[MetadataField, ...] = (),
) -> None:
    """Publish deterministic v3 ``de_bayern`` catalogue tables, metadata, ``station_codes.json``, and descriptor."""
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
            "src/rivretrieve/_internal/providers/de_bayern/station_metadata.py",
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
            "is_virtual_gauge": bool(row["is_virtual_gauge"]),
        }
        for key in ("abfluss_slug", "wasserstand_slug", "wassertemperatur_slug", "operator", "gauge_zero_raw", "gauge_zero_unit"):
            if row[key] is not None:
                out_key = "vertical_datum" if key == "gauge_zero_unit" else key
                entry[out_key] = str(row[key])
        station_codes[str(row["station_id"])] = entry

    metadata["station_codes.json"] = (
        json.dumps(station_codes, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode()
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
    ).encode()

    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    for name, content in {**files, **metadata}.items():
        (output / name).write_bytes(content)


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native table or full v3 catalogue offline from selected originals."""
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.providers.de_bayern.origins import STATION_METADATA_FIELDS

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
        raise FatalContractError("de_bayern native/catalogue output must be a new path separate from retained inputs")
    if any((parent / ".git").exists() for parent in (output, *output.parents)):
        raise FatalContractError("de_bayern native/catalogue output must stay outside source checkouts")

    receipt = RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
    if args.native_only:
        native = read_native_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
        write_native_table(native, output / "native.parquet")
        return 0

    if args.build_inputs is None:
        raise FatalContractError("de_bayern catalogue publication requires explicit --build-inputs")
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
    "EXCLUDED_VS_STAGE_STATIONS",
    "NATIVE_STATION_SCHEMA",
    "CatalogueSources",
    "GeneratedDeBayernCatalogue",
    "build_catalogue",
    "build_native_and_associations",
    "main",
    "parse_lfumap_pointers",
    "parse_stammdaten_html",
    "parse_wt_download_page",
    "read_catalogue_sources",
    "read_native_sources",
    "read_original",
    "write_catalogue",
]


if __name__ == "__main__":
    raise SystemExit(main())
