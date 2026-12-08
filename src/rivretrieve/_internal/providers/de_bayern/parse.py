"""HTML table parser for Germany (Bavaria) LfU GKD Bayern (``de_bayern``) observation responses."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import datetime
from html.parser import HTMLParser
from types import MappingProxyType

import polars as pl

from rivretrieve._internal.engine import (
    ParsedSeries,
    Payload,
    ProviderConfig,
    RowsSchema,
    WindowEndpoint,
    narrow_payload_for_pair,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.de_bayern.annotations import (
    DE_BAYERN_SERIES_SCHEMA,
    build_series_annotations,
)
from rivretrieve._internal.providers.de_bayern.config import (
    DeBayernProductCoordinates,
    DeBayernRouteCoordinates,
    DeBayernStationCodeEntry,
)
from rivretrieve._internal.providers.de_bayern.series import (
    PRODUCTS_BY_ID,
    ResolutionKind,
    ThemeName,
    source_series,
)
from rivretrieve._internal.source_annotations import AnnotationBundle
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    PhysicalFacts,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
    validate_series_rows,
)

_PROVIDER_ID = ProviderId("de_bayern")
_TIME_ZONE = "unknown"
_GERMAN_DECIMAL_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:\.\d{3})*|\d+)(?:,\d+)?$", re.ASCII)

_EXPECTED_HEADERS: dict[tuple[ThemeName, ResolutionKind], tuple[str, ...]] = {
    ("abfluss", "daily"): ("Datum", "Mittelwert [m³/s]", "Maximum [m³/s]", "Minimum [m³/s]"),
    ("wasserstand", "daily"): ("Datum", "Mittelwert [cm]", "Maximum [cm]", "Minimum [cm]"),
    ("wassertemperatur", "daily"): ("Datum", "Wassertemperatur [°C]", "Maximum [°C]", "Minimum [°C]"),
    ("abfluss", "subdaily"): ("Datum", "Abfluss [m³/s]"),
    ("wasserstand", "subdaily"): ("Datum", "Wasserstand [cm]"),
    ("wassertemperatur", "subdaily"): ("Datum", "Wassertemperatur [°C]"),
}

_DAILY_COL_INDEX: dict[str, int] = {
    "mean": 1,
    "max": 2,
    "min": 3,
}


class _TblsortParser(HTMLParser):
    """Stdlib HTMLParser extracting the first ``<table class="tblsort">`` header and body rows."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._tbl_depth = 0
        self._done = False
        self._in_thead = False
        self._in_tbody = False
        self._in_cell = False
        self._buf: list[str] = []
        self._cur_row: list[str] = []
        self.found_table = False
        self.headers: tuple[str, ...] | None = None
        self.rows: list[tuple[str, ...]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._done:
            return
        if tag == "table":
            if self._tbl_depth > 0:
                self._tbl_depth += 1
                return
            classes = (dict(attrs).get("class") or "").split()
            if "tblsort" in classes:
                self._tbl_depth = 1
                self.found_table = True
            return
        if self._tbl_depth != 1:
            return
        if tag == "thead":
            self._in_thead = True
        elif tag == "tbody":
            self._in_tbody = True
        elif tag == "tr":
            self._cur_row = []
        elif tag in ("th", "td"):
            self._in_cell = True
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if self._done or self._tbl_depth == 0:
            return
        if tag == "table":
            self._tbl_depth -= 1
            if self._tbl_depth == 0:
                self._in_thead = False
                self._in_tbody = False
                self._in_cell = False
                self._done = True
            return
        if self._tbl_depth != 1:
            return
        if tag == "thead":
            self._in_thead = False
        elif tag == "tbody":
            self._in_tbody = False
        elif tag in ("th", "td") and self._in_cell:
            self._in_cell = False
            self._cur_row.append(" ".join("".join(self._buf).split()))
        elif tag == "tr":
            if self._in_thead and self._cur_row and self.headers is None:
                self.headers = tuple(self._cur_row)
            elif self._in_tbody and self._cur_row:
                self.rows.append(tuple(self._cur_row))

    def handle_data(self, data: str) -> None:
        if self._in_cell and self._tbl_depth == 1:
            self._buf.append(data)


def _endpoint_to_datetime(ep: WindowEndpoint | datetime) -> datetime:
    if isinstance(ep, datetime):
        return ep.replace(tzinfo=None)
    return datetime(ep.year, ep.month, ep.day, ep.hour, ep.minute, ep.second, ep.microsecond)


def _payload_window(payload: Payload) -> SeriesWindow:
    return SeriesWindow(
        start=_endpoint_to_datetime(payload.fetch_window.start),
        end=_endpoint_to_datetime(payload.fetch_window.end),
    )


def _parse_dmy_date(token: str, row_num: int) -> datetime:
    if len(token) != 10 or token[2] != "." or token[5] != ".":
        raise UnsupportedSourceStructureError(f"de_bayern daily row {row_num} has invalid Datum {token!r}")
    day_s, month_s, year_s = token[0:2], token[3:5], token[6:10]
    if not (day_s.isdigit() and month_s.isdigit() and year_s.isdigit()):
        raise UnsupportedSourceStructureError(f"de_bayern daily row {row_num} has non-numeric Datum {token!r}")
    try:
        return datetime(int(year_s), int(month_s), int(day_s), 0, 0, 0)
    except ValueError as exc:
        raise UnsupportedSourceStructureError(
            f"de_bayern daily row {row_num} has invalid calendar date {token!r}"
        ) from exc


def _parse_subdaily_timestamp(token: str, row_num: int) -> datetime:
    cleaned = token[:-4] if token.endswith(" Uhr") else token
    if len(cleaned) != 16 or cleaned[2] != "." or cleaned[5] != "." or cleaned[10] != " " or cleaned[13] != ":":
        raise UnsupportedSourceStructureError(f"de_bayern sub-daily row {row_num} has invalid Datum {token!r}")
    parts = (cleaned[0:2], cleaned[3:5], cleaned[6:10], cleaned[11:13], cleaned[14:16])
    if any(not part.isdigit() for part in parts):
        raise UnsupportedSourceStructureError(f"de_bayern sub-daily row {row_num} has non-numeric Datum {token!r}")
    day, month, year, hour, minute = (int(part) for part in parts)
    try:
        return datetime(year, month, day, hour, minute, 0)
    except ValueError as exc:
        raise UnsupportedSourceStructureError(
            f"de_bayern sub-daily row {row_num} has invalid calendar timestamp {token!r}"
        ) from exc


def _parse_german_cell(raw: str, row_num: int, column_label: str) -> float | None:
    stripped = raw.strip()
    if stripped == "--":
        return None
    if not stripped:
        raise UnsupportedSourceStructureError(
            f"de_bayern row {row_num} column {column_label!r} has unexpected blank cell"
        )
    if not _GERMAN_DECIMAL_RE.match(stripped):
        raise UnsupportedSourceStructureError(
            f"de_bayern row {row_num} column {column_label!r} has malformed German numeric value {raw!r}"
        )
    normalized = stripped.replace(".", "").replace(",", ".")
    try:
        value = float(normalized)
    except ValueError as exc:
        raise UnsupportedSourceStructureError(
            f"de_bayern row {row_num} column {column_label!r} has non-numeric value {raw!r}"
        ) from exc
    if not math.isfinite(value):
        raise UnsupportedSourceStructureError(
            f"de_bayern row {row_num} column {column_label!r} has non-finite value {raw!r}"
        )
    return value


def _core_fact_key(fact: PhysicalFacts) -> tuple[object, ...]:
    return (
        fact.quantity.value,
        fact.source_unit.value,
        fact.normalized_unit,
        fact.frequency.value,
        fact.statistic.value,
        fact.clipping_axis,
    )


def _resolve_series(
    station_id: str,
    product_id: ProductId,
    known_series: tuple[SourceSeries, ...],
) -> SourceSeries:
    """Reuse packaged ``known_series`` (preserving per-station stage ``vertical_datum`` and ``facts_id``)."""
    fallback = source_series(station_id, str(product_id), origin="response")
    for candidate in known_series:
        if (
            candidate.series_id == fallback.series_id
            and candidate.station_id == station_id
            and candidate.product_id == str(product_id)
            and len(candidate.facts) == 1
            and _core_fact_key(candidate.facts[0]) == _core_fact_key(fallback.facts[0])
        ):
            return candidate
    return fallback


def _series_annotation_bundle(
    definition: SourceSeries,
    station_codes: Mapping[str, DeBayernStationCodeEntry],
) -> AnnotationBundle:
    entry = station_codes.get(definition.station_id)
    if entry is None:
        return AnnotationBundle.empty()
    table = build_series_annotations([(definition.series_id, entry.is_virtual_gauge, entry.operator)])
    return AnnotationBundle(series_tables={DE_BAYERN_SERIES_SCHEMA.schema_id: table})


def _retrieved_at(pair_payload: Payload) -> datetime | None:
    raw = pair_payload.origin.retrieved_at
    return raw if isinstance(raw, datetime) else None


def _pair_scope(pair_payload: Payload, station_id: str, product_id: ProductId) -> SeriesScope:
    if pair_payload.scope is not None:
        return pair_payload.scope
    return SeriesScope(station_ids=(station_id,), product_ids=(str(product_id),), restriction=RestrictionKind.ALL)


def _failed_pair_result(
    pair_payload: Payload,
    station_id: str,
    product_id: ProductId,
    reason: str,
) -> ParsedSeries:
    window = _payload_window(pair_payload)
    retrieved_at = _retrieved_at(pair_payload)
    outcome = RetrievalOutcome(
        outcome_id=stable_id(pair_payload.acquisition_id, station_id, str(product_id), "failed"),
        series_id=None,
        station_id=station_id,
        product_id=str(product_id),
        window=window,
        status=OutcomeStatus.FAILED,
        reason=reason,
        retrieved_at=retrieved_at,
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(pair_payload.acquisition_id, station_id, str(product_id), "failed-inventory"),
        scope=_pair_scope(pair_payload, station_id, product_id),
        members=(),
        completeness=InventoryCompleteness.INCOMPLETE,
        access="GKD Bayern HTML /tabelle",
        origin="response",
        acquired_at=retrieved_at,
        window=window,
        evidence=(f"acquisition:{pair_payload.acquisition_id}",),
        reason=reason,
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=reason,
        details={
            "station_id": station_id,
            "product_id": str(product_id),
            "outcome_id": outcome.outcome_id,
        },
        provider_id=_PROVIDER_ID,
    )
    empty_rows = pl.DataFrame(schema=RowsSchema.polars_schema)
    return ParsedSeries(
        rows=empty_rows,
        series=(),
        inventories=(inventory,),
        outcomes=(outcome,),
        issues=(issue,),
    )


def _route_for_payload(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    provider_config: ProviderConfig,
) -> tuple[ThemeName, ResolutionKind]:
    coords = payload.source_coordinates.value
    if isinstance(coords, DeBayernRouteCoordinates):
        return coords.theme, coords.resolution
    if isinstance(coords, DeBayernProductCoordinates):
        return coords.theme, coords.resolution
    for _, product_id in pair_payloads:
        configured = provider_config.products.get(product_id)
        if configured is not None and isinstance(configured.coordinates.value, DeBayernProductCoordinates):
            pc = configured.coordinates.value
            return pc.theme, pc.resolution
    raise FatalContractError(f"de_bayern payload has unsupported source coordinates: {coords!r}")


def _decode_tblsort(
    raw_bytes: bytes,
    *,
    theme: ThemeName,
    resolution: ResolutionKind,
) -> tuple[tuple[str, ...], list[tuple[str, ...]]]:
    try:
        text = raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise UnsupportedSourceStructureError(f"de_bayern HTML response is not valid UTF-8: {exc}") from exc

    parser = _TblsortParser()
    parser.feed(text)
    parser.close()

    expected_headers = _EXPECTED_HEADERS[(theme, resolution)]
    if not parser.found_table or parser.headers is None:
        if "Request Rejected" in text:
            raise UnsupportedSourceStructureError(
                "GKD Bayern returned an upstream WAF 'Request Rejected' page without a data table"
            )
        raise UnsupportedSourceStructureError(
            f"de_bayern {theme}/{resolution} response lacks expected <table class='tblsort'> header"
        )
    if parser.headers != expected_headers:
        raise UnsupportedSourceStructureError(
            f"de_bayern {theme}/{resolution} header mismatch: expected {expected_headers!r}, got {parser.headers!r}"
        )

    expected_width = len(expected_headers)
    for idx, row in enumerate(parser.rows, start=1):
        if len(row) != expected_width:
            raise UnsupportedSourceStructureError(
                f"de_bayern {theme}/{resolution} row {idx} has {len(row)} columns, expected {expected_width}"
            )
    return expected_headers, parser.rows


def _order_chronologically(
    times: list[datetime],
    rows: list[tuple[str, ...]],
) -> tuple[list[datetime], list[tuple[str, ...]]]:
    """Convert GKD Bayern's newest-first table ordering into chronological order preserving duplicates."""
    if len(times) < 2:
        return times, rows
    if times[0] > times[-1]:
        times = list(reversed(times))
        rows = list(reversed(rows))
    if all(times[idx] <= times[idx + 1] for idx in range(len(times) - 1)):
        return times, rows
    paired = sorted(zip(times, rows, strict=True), key=lambda item: item[0])
    return [item[0] for item in paired], [item[1] for item in paired]


def _build_pair_series(
    pair_payload: Payload,
    *,
    station_id: str,
    product_id: ProductId,
    headers: tuple[str, ...],
    times: list[datetime],
    rows: list[tuple[str, ...]],
    known_series: tuple[SourceSeries, ...],
    station_codes: Mapping[str, DeBayernStationCodeEntry],
) -> ParsedSeries:
    spec = PRODUCTS_BY_ID.get(str(product_id))
    if spec is None:
        raise FatalContractError(f"Unsupported de_bayern product_id: {product_id!r}")
    col_idx = 1 if spec.resolution == "subdaily" else _DAILY_COL_INDEX[spec.daily_statistic or "mean"]
    col_label = headers[col_idx]

    effective_known = pair_payload.known_series or known_series
    definition = _resolve_series(station_id, product_id, effective_known)
    fact = definition.facts[0]
    window = _payload_window(pair_payload)

    try:
        values: list[float | None] = [
            _parse_german_cell(row[col_idx], row_num, col_label) for row_num, row in enumerate(rows, start=1)
        ]
    except UnsupportedSourceStructureError as exc:
        return _failed_pair_result(pair_payload, station_id, product_id, str(exc))

    n_rows = len(times)
    if n_rows == 0:
        frame = pl.DataFrame(schema=RowsSchema.polars_schema)
        status = OutcomeStatus.EMPTY
    else:
        frame = pl.DataFrame(
            {
                "station_id": [station_id] * n_rows,
                "product_id": [str(product_id)] * n_rows,
                "time": times,
                "value": values,
                "time_zone": [_TIME_ZONE] * n_rows,
                "series_id": [definition.series_id] * n_rows,
                "facts_id": [fact.facts_id] * n_rows,
                "source_unit": [spec.source_unit] * n_rows,
            },
            schema=RowsSchema.polars_schema,
        )
        validate_series_rows(frame, (definition,))
        status = OutcomeStatus.SUCCESS

    retrieved_at = _retrieved_at(pair_payload)
    outcome = RetrievalOutcome(
        outcome_id=stable_id(pair_payload.acquisition_id, definition.series_id, fact.facts_id, status.value),
        series_id=definition.series_id,
        station_id=station_id,
        product_id=str(product_id),
        window=window,
        status=status,
        facts_ids=(fact.facts_id,),
        retrieved_at=retrieved_at,
        coverage="interval",
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(pair_payload.acquisition_id, definition.series_id, "inventory"),
        scope=_pair_scope(pair_payload, station_id, product_id),
        members=(definition.series_id,),
        member_facts=((definition.series_id, (fact.facts_id,)),),
        completeness=InventoryCompleteness.COMPLETE,
        access=f"GKD Bayern {spec.theme}/{spec.resolution}/tabelle",
        origin="response",
        acquired_at=retrieved_at,
        window=window,
        evidence=(f"acquisition:{pair_payload.acquisition_id}",),
    )
    annotations = _series_annotation_bundle(definition, station_codes)
    return ParsedSeries(
        rows=frame,
        series=(definition,),
        inventories=(inventory,),
        outcomes=(outcome,),
        issues=(),
        annotations=annotations,
    )


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    provider_config: ProviderConfig,
    *,
    known_series: tuple[SourceSeries, ...] = (),
    station_codes: Mapping[str, DeBayernStationCodeEntry] = MappingProxyType({}),
) -> dict[tuple[str, ProductId], ParsedSeries]:
    """Decode one GKD Bayern HTML table once and produce independent ``ParsedSeries`` per consumer pair."""
    if not pair_payloads:
        raise FatalContractError("de_bayern parse_group requires at least one consumer pair")
    theme, resolution = _route_for_payload(payload, pair_payloads, provider_config)

    try:
        headers, raw_rows = _decode_tblsort(payload.content, theme=theme, resolution=resolution)
        time_parser = _parse_dmy_date if resolution == "daily" else _parse_subdaily_timestamp
        parsed_times = [time_parser(row[0], row_num) for row_num, row in enumerate(raw_rows, start=1)]
        ordered_times, ordered_rows = _order_chronologically(parsed_times, raw_rows)
    except UnsupportedSourceStructureError as exc:
        reason = str(exc)
        return {
            pair: _failed_pair_result(pair_payload, pair[0], pair[1], reason)
            for pair, pair_payload in pair_payloads.items()
        }

    results: dict[tuple[str, ProductId], ParsedSeries] = {}
    for pair, pair_payload in pair_payloads.items():
        station_id, product_id = pair
        spec = PRODUCTS_BY_ID.get(str(product_id))
        if spec is None or spec.theme != theme or spec.resolution != resolution:
            raise FatalContractError(f"de_bayern pair {pair!r} does not match payload route {(theme, resolution)!r}")
        results[pair] = _build_pair_series(
            pair_payload,
            station_id=station_id,
            product_id=product_id,
            headers=headers,
            times=ordered_times,
            rows=ordered_rows,
            known_series=known_series,
            station_codes=station_codes,
        )
    return results


def parse(
    payload: Payload,
    provider_config: ProviderConfig,
    *,
    known_series: tuple[SourceSeries, ...] = (),
    station_codes: Mapping[str, DeBayernStationCodeEntry] = MappingProxyType({}),
) -> ParsedSeries:
    """Parse one single-pair GKD Bayern HTML observation payload."""
    if len(payload.station_products) != 1:
        raise FatalContractError(
            f"de_bayern parse requires exactly one station-product pair, got {payload.station_products!r}"
        )
    pair = payload.station_products[0]
    narrowed = narrow_payload_for_pair(payload, *pair)
    grouped = parse_group(
        payload,
        {pair: narrowed},
        provider_config,
        known_series=known_series,
        station_codes=station_codes,
    )
    return grouped[pair]


__all__ = [
    "parse",
    "parse_group",
]
