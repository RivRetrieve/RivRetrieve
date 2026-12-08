"""Offline station catalogue and metadata builder for Germany (Bavaria) LfU GKD Bayern (``de_bayern``)."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from typing import Any, cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    RecordingReference,
    RetainedInputReceipt,
    verified_source_terms,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
from rivretrieve._internal.catalogues.evidence_encoding import (
    EVIDENCE_FILENAMES,
    EvidenceHeader,
    parse_catalogue_evidence,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.publication import build_catalogue_metadata
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    PROVIDER_INFO_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
    validate_catalogue,
)
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import MetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.de_bayern.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)
from rivretrieve._internal.providers.de_bayern.series import (
    PRODUCT_SPECS,
    physical_facts,
    source_series,
)
from rivretrieve._internal.source_series import PhysicalFacts, SourceIdentity

PROVIDER_ID = ProviderId("de_bayern")
PROVIDER_NAME = "Bayerisches Landesamt für Umwelt (LfU) — Gewässerkundlicher Dienst Bayern"
EXCLUDED_VS_STATIONS: frozenset[str] = frozenset({"11606353", "13134055"})

_LFU_MAP_RE = re.compile(r"LfUMap\.init\((\{.*?\})\);", re.DOTALL)
_STATION_ID_RE = re.compile(r"^\d{8}$")
_AREA_RE = re.compile(r"^([0-9][0-9.]*(?:,[0-9]+)?)\s*km(?:²|2)$")
_PNP_RE = re.compile(r"^([+-]?[0-9][0-9.]*(?:,[0-9]+)?)\s+(m\s+\S+(?:\s+\([^)]+\))?)$")
_UTM_EASTING_RE = re.compile(r"^(\d+)")

_BAVARIA_LAT_BOUNDS = (47.0, 51.0)
_BAVARIA_LON_BOUNDS = (8.0, 14.5)

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "station_name": pl.String,
        "water_body": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "abfluss_slug": pl.String,
        "wasserstand_slug": pl.String,
        "wassertemperatur_slug": pl.String,
        "abfluss_eligible": pl.Boolean,
        "wasserstand_eligible": pl.Boolean,
        "wassertemperatur_eligible": pl.Boolean,
        "abfluss_dl": pl.String,
        "wasserstand_dl": pl.String,
        "wasserstand_v": pl.String,
        "abfluss_name": pl.String,
        "wasserstand_name": pl.String,
        "wassertemperatur_name": pl.String,
        "stammdaten_source": pl.String,
        "drainage_area_km2": pl.Float64,
        "drainage_area_raw": pl.String,
        "gauge_zero_m": pl.Float64,
        "gauge_zero_unit": pl.String,
        "gauge_zero_raw": pl.String,
        "operator": pl.String,
        "municipality": pl.String,
        "district": pl.String,
        "river_km_raw": pl.String,
        "easting_utm32n": pl.String,
        "northing_utm32n": pl.String,
        "is_virtual_gauge": pl.Boolean,
    }
)


@dataclass(frozen=True)
class GeneratedDeBayernCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions
    station_metadata: pl.DataFrame | None = None


class _StammdatenParser(HTMLParser):
    """Stdlib HTMLParser extractor for GKD Bayern ``<table class="no-dt">`` Stammdaten sheets."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_table = False
        self._in_cell = False
        self._buf: list[str] = []
        self._cells: list[str] = []
        self.kv: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            classes = dict(attrs).get("class") or ""
            if "no-dt" in classes.split():
                self._in_table = True
        elif self._in_table:
            if tag == "tr":
                self._cells = []
            elif tag == "td":
                self._in_cell = True
                self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "table" and self._in_table:
            self._in_table = False
        elif self._in_table:
            if tag == "td" and self._in_cell:
                self._in_cell = False
                self._cells.append(" ".join("".join(self._buf).split()))
            elif tag == "tr" and len(self._cells) == 2:
                self.kv[self._cells[0]] = self._cells[1]

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._buf.append(data)


def parse_german_float(raw: str) -> float:
    """Parse a German-formatted number (thousands dot, decimal comma) into a finite float."""
    cleaned = raw.strip().replace(".", "").replace(",", ".")
    try:
        value = float(cleaned)
    except ValueError as error:
        raise FatalContractError(f"Invalid German numeric literal in GKD Stammdaten: {raw!r}") from error
    if not math.isfinite(value):
        raise FatalContractError(f"Non-finite numeric literal in GKD Stammdaten: {raw!r}")
    return value


def parse_einzugsgebiet(raw: str | None) -> float | None:
    """Parse GKD ``Einzugsgebiet`` (km2) or map ``--``/blank to ``None``."""
    if raw is None:
        return None
    stripped = raw.strip()
    if stripped in ("", "--"):
        return None
    match = _AREA_RE.match(stripped)
    if match is None:
        raise FatalContractError(f"Unrecognized GKD Einzugsgebiet format: {raw!r}")
    return parse_german_float(match.group(1))


def parse_pegelnullpunkt(raw: str | None) -> tuple[float | None, str | None]:
    """Parse GKD ``Pegelnullpunktshöhe`` into ``(metres, verbatim_datum_label)`` or ``(None, None)``."""
    if raw is None:
        return (None, None)
    stripped = raw.strip()
    if stripped in ("", "--"):
        return (None, None)
    match = _PNP_RE.match(stripped)
    if match is None:
        raise FatalContractError(f"Unrecognized GKD Pegelnullpunktshöhe format: {raw!r}")
    return (parse_german_float(match.group(1)), match.group(2))


def is_wt_download_enabled(raw_html: bytes) -> bool:
    """Determine download eligibility from a read-only GKD ``/download?wertart=tmw`` page."""
    text = raw_html.decode("utf-8")
    if "Für diese Station ist kein Daten-Download möglich" in text:
        return False
    if "Datenbestand vom" in text:
        return True
    raise FatalContractError("GKD /download page contains neither Datenbestand nor disabled-download notice")


def parse_stammdaten_html(raw_html: bytes) -> dict[str, str]:
    """Parse key-value metadata fields from a GKD Bayern Stammdaten HTML page."""
    parser = _StammdatenParser()
    parser.feed(raw_html.decode("utf-8"))
    if not parser.kv:
        raise FatalContractError("GKD Stammdaten HTML did not contain a populated <table class='no-dt'>")
    return parser.kv


def parse_map_pointers(raw_html: bytes) -> dict[str, dict[str, Any]]:
    """Extract the ``LfUMap.init({"pointer": [...]})`` JSON station index keyed by 8-digit ``station_id``."""
    text = raw_html.decode("utf-8")
    match = _LFU_MAP_RE.search(text)
    if match is None:
        raise FatalContractError("GKD map HTML missing LfUMap.init({...}); payload")
    payload = json.loads(match.group(1))
    pointers = payload.get("pointer")
    if not isinstance(pointers, list) or not pointers:
        raise FatalContractError("GKD LfUMap.init payload has empty or invalid pointer list")
    by_id: dict[str, dict[str, Any]] = {}
    for entry in pointers:
        station_id = str(entry.get("p", "")).strip()
        if not _STATION_ID_RE.match(station_id):
            raise FatalContractError(f"Invalid GKD station_id in LfUMap.init: {station_id!r}")
        if station_id in by_id:
            raise FatalContractError(f"Duplicate station_id {station_id!r} in GKD LfUMap.init")
        by_id[station_id] = entry
    return by_id


def extract_route_slug(uri: str, *, theme: str, station_id: str) -> str:
    """Extract canonical ``{region}/{slug}-{station_id}`` from a map pointer ``uri``."""
    prefix = f"https://www.gkd.bayern.de/de/fluesse/{theme}/"
    suffix = "/messwerte"
    if not uri.startswith(prefix) or not uri.endswith(suffix):
        raise FatalContractError(f"Unexpected GKD pointer URI {uri!r} for {theme}/{station_id}")
    slug = uri[len(prefix) : -len(suffix)]
    if not slug.endswith(f"-{station_id}") or "/" not in slug:
        raise FatalContractError(f"Invalid GKD route slug {slug!r} for {theme}/{station_id}")
    return slug


def _parse_coord(raw: object, *, label: str, station_id: str, bounds: tuple[float, float]) -> float:
    try:
        value = float(str(raw).strip())
    except ValueError as error:
        raise FatalContractError(f"GKD station {station_id} has invalid {label}: {raw!r}") from error
    if not math.isfinite(value) or not (bounds[0] <= value <= bounds[1]):
        raise FatalContractError(f"GKD station {station_id} {label}={value!r} outside expected bounds {bounds!r}")
    return value


def _clean_optional(raw: str | None) -> str | None:
    if raw is None:
        return None
    stripped = raw.strip()
    return None if stripped in ("", "--") else stripped


def _extract_easting(raw: str | None) -> str | None:
    cleaned = _clean_optional(raw)
    if cleaned is None:
        return None
    match = _UTM_EASTING_RE.match(cleaned)
    return match.group(1) if match else cleaned


def build_native_table(
    *,
    q_map: Mapping[str, Mapping[str, Any]],
    w_map: Mapping[str, Mapping[str, Any]],
    wt_map: Mapping[str, Mapping[str, Any]],
    wt_download_bodies: Mapping[str, bytes],
    stammdaten_bodies: Mapping[str, tuple[str, bytes]],
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Construct the deterministic Step 2 ``de_bayern`` native table from verified originals."""
    if set(wt_download_bodies) != set(wt_map):
        missing = sorted(set(wt_map) - set(wt_download_bodies))
        extra = sorted(set(wt_download_bodies) - set(wt_map))
        raise FatalContractError(
            f"GKD WT /download corpus does not match WT map index: missing={missing!r}, extra={extra!r}"
        )

    admitted_q = {sid for sid, ptr in q_map.items() if str(ptr.get("dl") or "") == "2"}
    admitted_w = {
        sid
        for sid, ptr in w_map.items()
        if str(ptr.get("dl") or "") == "2" and str(ptr.get("v") or "") == "W" and sid not in EXCLUDED_VS_STATIONS
    }
    admitted_wt = {sid for sid, raw in wt_download_bodies.items() if is_wt_download_enabled(raw)}

    universe = sorted(admitted_q | admitted_w | admitted_wt)
    if not universe:
        raise FatalContractError("No eligible GKD Bayern stations found")
    if set(stammdaten_bodies) != set(universe):
        missing = sorted(set(universe) - set(stammdaten_bodies))
        extra = sorted(set(stammdaten_bodies) - set(universe))
        raise FatalContractError(
            f"GKD Stammdaten corpus does not match admitted universe: missing={missing!r}, extra={extra!r}"
        )

    rows: list[dict[str, object]] = []
    for sid in universe:
        if sid in admitted_w:
            primary = w_map[sid]
        elif sid in admitted_q:
            primary = q_map[sid]
        else:
            primary = wt_map[sid]

        st_source, st_raw = stammdaten_bodies[sid]
        kv = parse_stammdaten_html(st_raw)
        if kv.get("Messstellen-Nr.") != sid:
            raise FatalContractError(
                f"GKD Stammdaten Messstellen-Nr. mismatch on {sid}: got {kv.get('Messstellen-Nr.')!r}"
            )
        if st_source not in {"w", "q", "wt"}:
            raise FatalContractError(f"Invalid stammdaten_source {st_source!r} on {sid}")

        is_hydro = sid in admitted_q or sid in admitted_w
        if is_hydro and st_source == "wt":
            raise FatalContractError(f"Hydrometric station {sid} must not use water-temperature Stammdaten")
        if not is_hydro and st_source != "wt":
            raise FatalContractError(f"Water-temperature-only station {sid} must use water-temperature Stammdaten")

        if st_source == "wt":
            if "Einzugsgebiet" in kv or "Pegelnullpunktshöhe" in kv:
                raise FatalContractError(f"Unexpected hydrometric fields on WT-only Stammdaten {sid}")
            area_raw: str | None = None
            area_km2: float | None = None
            pnp_raw: str | None = None
            gz_m: float | None = None
            gz_unit: str | None = None
        else:
            area_raw = kv.get("Einzugsgebiet")
            area_km2 = parse_einzugsgebiet(area_raw)
            pnp_raw = kv.get("Pegelnullpunktshöhe")
            gz_m, gz_unit = parse_pegelnullpunkt(pnp_raw)

        q_ptr = q_map.get(sid)
        w_ptr = w_map.get(sid)
        wt_ptr = wt_map.get(sid)

        q_slug = (
            extract_route_slug(str(q_ptr["uri"]), theme="abfluss", station_id=sid)
            if sid in admitted_q and q_ptr
            else None
        )
        w_slug = (
            extract_route_slug(str(w_ptr["uri"]), theme="wasserstand", station_id=sid)
            if sid in admitted_w and w_ptr
            else None
        )
        wt_slug = (
            extract_route_slug(str(wt_ptr["uri"]), theme="wassertemperatur", station_id=sid)
            if sid in admitted_wt and wt_ptr
            else None
        )

        q_name = str(q_ptr["n"]).strip() if q_ptr is not None and q_ptr.get("n") is not None else None
        w_name = str(w_ptr["n"]).strip() if w_ptr is not None and w_ptr.get("n") is not None else None
        wt_name = str(wt_ptr["n"]).strip() if wt_ptr is not None and wt_ptr.get("n") is not None else None
        station_name = str(primary["n"]).strip()
        water_body = str(primary["g"]).strip()
        if not station_name or not water_body:
            raise FatalContractError(f"GKD station {sid} missing station_name or water_body")

        is_virtual = "(virtuell)" in (q_name or "").lower() or "(virtuell)" in station_name.lower()
        lat = _parse_coord(primary.get("lat"), label="latitude", station_id=sid, bounds=_BAVARIA_LAT_BOUNDS)
        lon = _parse_coord(primary.get("lon"), label="longitude", station_id=sid, bounds=_BAVARIA_LON_BOUNDS)

        rows.append(
            {
                "station_id": sid,
                "station_name": station_name,
                "water_body": water_body,
                "latitude": lat,
                "longitude": lon,
                "abfluss_slug": q_slug,
                "wasserstand_slug": w_slug,
                "wassertemperatur_slug": wt_slug,
                "abfluss_eligible": sid in admitted_q,
                "wasserstand_eligible": sid in admitted_w,
                "wassertemperatur_eligible": sid in admitted_wt,
                "abfluss_dl": str(q_ptr["dl"]) if q_ptr is not None and q_ptr.get("dl") is not None else None,
                "wasserstand_dl": str(w_ptr["dl"]) if w_ptr is not None and w_ptr.get("dl") is not None else None,
                "wasserstand_v": str(w_ptr["v"]) if w_ptr is not None and w_ptr.get("v") is not None else None,
                "abfluss_name": q_name,
                "wasserstand_name": w_name,
                "wassertemperatur_name": wt_name,
                "stammdaten_source": st_source,
                "drainage_area_km2": area_km2,
                "drainage_area_raw": area_raw,
                "gauge_zero_m": gz_m,
                "gauge_zero_unit": gz_unit,
                "gauge_zero_raw": pnp_raw,
                "operator": _clean_optional(kv.get("Betreiber")),
                "municipality": _clean_optional(kv.get("Gemeinde")),
                "district": _clean_optional(kv.get("Landkreis")),
                "river_km_raw": _clean_optional(kv.get("Flusskilometer")),
                "easting_utm32n": _extract_easting(kv.get("Ostwert")),
                "northing_utm32n": _clean_optional(kv.get("Nordwert")),
                "is_virtual_gauge": is_virtual,
            }
        )

    frame = pl.DataFrame(rows, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def build_products() -> ProductCatalog:
    return pl.DataFrame(catalogue_product_rows(), schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_stations(native_table: NativeTable) -> StationCatalog:
    rows = [
        {
            "provider_id": str(PROVIDER_ID),
            "station_id": str(row["station_id"]),
            "latitude": float(row["latitude"]),
            "longitude": float(row["longitude"]),
            "crs": "unknown",
        }
        for row in native_table.data.iter_rows(named=True)
    ]
    return pl.DataFrame(rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort("station_id")


def _availability_for_theme(row: Mapping[str, Any], theme: str) -> tuple[str, str]:
    if theme == "abfluss":
        if row["abfluss_eligible"]:
            return (
                "available",
                "Station listed on GKD Bayern /de/fluesse/abfluss with dl='2' (CC BY 4.0 Download-Daten)",
            )
        if row["abfluss_dl"] is not None:
            return (
                "unknown",
                f"Station listed on /de/fluesse/abfluss with dl={row['abfluss_dl']!r} (outside dl='2' scope)",
            )
        return ("unknown", "Station absent from GKD Bayern /de/fluesse/abfluss map index")

    if theme == "wasserstand":
        if row["wasserstand_eligible"]:
            return (
                "available",
                "Station listed on GKD Bayern /de/fluesse/wasserstand with dl='2' and v='W'",
            )
        if row["wasserstand_dl"] == "2" and row["wasserstand_v"] != "W":
            return (
                "unknown",
                f"Station listed on /de/fluesse/wasserstand with dl='2' but v={row['wasserstand_v']!r} (requires v='W')",
            )
        if row["wasserstand_dl"] is not None:
            return (
                "unknown",
                f"Station listed on /de/fluesse/wasserstand with dl={row['wasserstand_dl']!r} (outside dl='2' scope)",
            )
        return ("unknown", "Station absent from GKD Bayern /de/fluesse/wasserstand map index")

    if row["wassertemperatur_eligible"]:
        return (
            "available",
            "Station listed on GKD Bayern /de/fluesse/wassertemperatur and verified download-enabled on /download",
        )
    return ("unknown", "Station absent from eligible GKD Bayern /de/fluesse/wassertemperatur listing")


def build_station_products(native_table: NativeTable, *, checked_on: date) -> StationProductCatalog:
    rows = []
    for row in native_table.data.iter_rows(named=True):
        sid = str(row["station_id"])
        for spec in PRODUCT_SPECS:
            availability, reason = _availability_for_theme(row, spec.theme)
            rows.append(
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
    return (
        pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .with_columns(pl.col("availability").cast(AvailabilityDtype))
        .sort(["station_id", "product_id"])
    )


def catalogue_product_rows() -> list[dict[str, object]]:
    """Build canonical product rows reflecting Step 3 established physical facts."""
    return [
        product_row(str(PROVIDER_ID), spec.product_id, spec.native_coordinate, physical_facts(spec))
        for spec in PRODUCT_SPECS
    ]


def describe_station_products(native_table: NativeTable) -> SourceDescriptions:
    """Emit station-scoped ``SourceDescriptions`` for all ``available`` GKD Bayern station-product pairs."""
    grouped: dict[tuple[str, str, SourceIdentity, tuple[PhysicalFacts, ...]], list[str]] = {}
    for row in native_table.data.iter_rows(named=True):
        sid = str(row["station_id"])
        gauge_zero_unit = cast("str | None", row["gauge_zero_unit"])
        for spec in PRODUCT_SPECS:
            if (
                (spec.theme == "abfluss" and not row["abfluss_eligible"])
                or (spec.theme == "wasserstand" and not row["wasserstand_eligible"])
                or (spec.theme == "wassertemperatur" and not row["wassertemperatur_eligible"])
            ):
                continue
            series = source_series(
                sid,
                spec.product_id,
                gauge_zero_unit=gauge_zero_unit if spec.theme == "wasserstand" else None,
                origin="catalogue",
            )
            grouped.setdefault((spec.product_id, spec.native_coordinate, series.identity, series.facts), []).append(sid)

    descriptions = [
        SourceDescription(
            product_id=product_id,
            station_ids=tuple(sorted(station_list)),
            identity_key=(identity.namespace, identity.published_id),
            native_coordinate=native_coordinate,
            identity=identity,
            facts=facts,
        )
        for (product_id, native_coordinate, identity, facts), station_list in sorted(
            grouped.items(),
            key=lambda item: (
                item[0][0],
                item[0][2].namespace,
                item[0][2].published_id or "",
                tuple(fact.facts_id for fact in item[0][3]),
                sorted(item[1])[0],
            ),
        )
    ]
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=tuple(descriptions))


def build_provider_info(catalogue_date: date, provenance: AcquisitionProvenance) -> dict[str, object]:
    terms = verified_source_terms(provenance.source_records)
    return {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "false: Step 3 catalogue-only registration; observation retrieval is deferred to Step 5",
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
    station_metadata: pl.DataFrame | None = None,
) -> GeneratedDeBayernCatalogue:
    """Build and validate canonical Step 3 ``de_bayern`` catalogue tables."""
    if native_table.data.is_empty():
        raise FatalContractError("GKD Bayern native table must not be empty")
    products = build_products()
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)
    station_products = build_station_products(native_table, checked_on=checked_on)
    source_descriptions = describe_station_products(native_table)
    provider_info = build_provider_info(checked_on, provenance)

    provider_info_df = pl.DataFrame([provider_info], schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema)
    validate_catalogue(provider_info_df, PROVIDER_INFO_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(products, PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(stations, STATION_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(station_products, STATION_PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )
    return GeneratedDeBayernCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        station_metadata=station_metadata,
    )


def build_station_codes(native_table: NativeTable) -> dict[str, dict[str, object]]:
    """Build deterministic ``station_codes.json`` payload from the verified ``de_bayern`` native table."""
    station_codes: dict[str, dict[str, object]] = {}
    for row in native_table.data.sort("station_id").iter_rows(named=True):
        sid = str(row["station_id"])
        station_codes[sid] = {
            "abfluss_slug": cast("str | None", row["abfluss_slug"]) if row["abfluss_eligible"] else None,
            "wasserstand_slug": cast("str | None", row["wasserstand_slug"]) if row["wasserstand_eligible"] else None,
            "wassertemperatur_slug": (
                cast("str | None", row["wassertemperatur_slug"]) if row["wassertemperatur_eligible"] else None
            ),
            "is_virtual_gauge": bool(row["is_virtual_gauge"]),
            "operator": cast("str | None", row["operator"]),
        }
    return station_codes


def write_catalogue(
    catalogue: GeneratedDeBayernCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: tuple[MetadataField, ...] = STATION_METADATA_FIELDS,
) -> None:
    """Write all approved packaged format-v3 catalogue artifacts and ``station_codes.json`` for ``de_bayern``."""
    files: dict[str, bytes] = {
        "provider.json": (json.dumps(catalogue.provider_info, sort_keys=True, separators=(",", ":")) + "\n").encode(
            "utf-8"
        )
    }
    for name, frame in (
        ("products", catalogue.products),
        ("stations", catalogue.stations),
        ("station_products", catalogue.station_products),
    ):
        buffer = BytesIO()
        frame.write_parquet(buffer)
        files[f"{name}.parquet"] = buffer.getvalue()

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
    station_codes = build_station_codes(native_table)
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


def read_original(evidence_root: Path, reference: RecordingReference, *, input_receipt: RetainedInputReceipt) -> bytes:
    """Verify one explicitly selected publisher body before parsing it."""
    from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

    selected = {item.consumer_path: item for item in input_receipt.inputs}
    member = selected.get(reference.repository_path)
    if member is None:
        raise FatalContractError(
            f"de_bayern original {reference.repository_path!r} is absent from selected retained inputs"
        )
    if member.sha256 != reference.sha256:
        raise FatalContractError(f"de_bayern original {reference.repository_path!r} differs from recording identity")
    verify_retained_input_files(
        input_receipt.model_copy(update={"inputs": (member,), "declaration_inputs": (), "support_inputs": ()}),
        evidence_root,
    )
    return (evidence_root / reference.repository_path).read_bytes()


def _read_selection(evidence_root: Path, selection_path: str, input_receipt: RetainedInputReceipt) -> dict[str, object]:
    from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

    declarations = {item.consumer_path: item for item in input_receipt.declaration_inputs}
    if selection_path not in declarations:
        raise FatalContractError(f"de_bayern selection {selection_path!r} is absent from declaration_inputs")
    verify_retained_input_files(input_receipt, evidence_root)
    raw = (evidence_root / selection_path).read_bytes()
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("captures"), list):
        raise FatalContractError("de_bayern catalogue selection must be a JSON object with explicit captures")
    return cast("dict[str, object]", data)


def _read_selection_and_originals(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = _read_selection(evidence_root, selection_path, input_receipt)
    recordings: list[RecordingReference] = []
    q_bytes: bytes | None = None
    w_bytes: bytes | None = None
    wt_bytes: bytes | None = None
    wt_dl_bodies: dict[str, bytes] = {}
    st_bodies: dict[str, tuple[str, bytes]] = {}
    latest_retrieved_at: datetime | None = None

    for raw_capture in cast("list[dict[str, object]]", selection["captures"]):
        kind = str(raw_capture["kind"])
        reference = RecordingReference.model_validate(raw_capture["recording"])
        if reference.repository_path != raw_capture["body"]:
            raise FatalContractError(f"de_bayern selected body disagrees with recording identity for {kind!r}")
        raw = read_original(evidence_root, reference, input_receipt=input_receipt)
        recordings.append(reference)
        if kind in {"map_abfluss", "map_wasserstand", "map_wassertemperatur", "wt_download", "stammdaten"} and (
            latest_retrieved_at is None or reference.retrieved_at > latest_retrieved_at
        ):
            latest_retrieved_at = reference.retrieved_at
        if kind == "map_abfluss":
            q_bytes = raw
        elif kind == "map_wasserstand":
            w_bytes = raw
        elif kind == "map_wassertemperatur":
            wt_bytes = raw
        elif kind == "wt_download":
            wt_dl_bodies[str(raw_capture["station"])] = raw
        elif kind == "stammdaten":
            src = str(raw_capture["stammdaten_source"])
            st_bodies[str(raw_capture["station"])] = (src, raw)
        elif kind not in {
            "terms",
            "robots",
            "download_methodology",
            "daily_witness",
            "subdaily_witness",
            "excluded_witness",
            "series_meaning_witness",
        }:
            raise FatalContractError(f"Unsupported de_bayern capture kind {kind!r}")

    if q_bytes is None or w_bytes is None or wt_bytes is None or latest_retrieved_at is None:
        raise FatalContractError("de_bayern selection requires all three GKD river map captures")

    reconstructed = build_native_table(
        q_map=parse_map_pointers(q_bytes),
        w_map=parse_map_pointers(w_bytes),
        wt_map=parse_map_pointers(wt_bytes),
        wt_download_bodies=wt_dl_bodies,
        stammdaten_bodies=st_bodies,
        retrieved_at=RetrievedAt(latest_retrieved_at),
    )
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Derive verified GKD Bayern native table from selected HTML originals."""
    _, _, native_table = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    return native_table


@dataclass(frozen=True)
class CatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    station_metadata: pl.DataFrame
    checked_on: date


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> CatalogueSources:
    """Recompute the 593-station GKD Bayern native table and provenance from verified originals."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.catalogues.native import read_native_table
    from rivretrieve._internal.providers.de_bayern.origins import build_acquisition_provenance
    from rivretrieve._internal.providers.de_bayern.station_metadata import project_station_metadata

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}

    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"de_bayern required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("de_bayern retained native table differs from selected original reconstruction")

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
    max_retrieved = native.data["retrieved_at"].max()
    if not isinstance(max_retrieved, datetime):
        raise FatalContractError("de_bayern native table missing retrieved_at timestamp")
    checked_on = max_retrieved.date()
    stations = build_stations(native)
    return CatalogueSources(native, provenance, project_station_metadata(native, stations), checked_on)


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``de_bayern`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/de_bayern/official/selection.json")
    parser.add_argument("--input-receipt", type=Path, required=True)
    parser.add_argument("--native-only", action="store_true")
    parser.add_argument("--build-inputs", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    output = args.out.resolve()
    evidence_root = args.evidence_root.resolve(strict=True)
    if output.exists() or output.is_relative_to(evidence_root) or evidence_root.is_relative_to(output):
        raise FatalContractError("de_bayern catalogue output must be a new path separate from retained inputs")
    if any((parent / ".git").exists() for parent in (output, *output.parents)):
        raise FatalContractError("de_bayern catalogue output must stay outside source checkouts")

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


if __name__ == "__main__":
    raise SystemExit(main())
