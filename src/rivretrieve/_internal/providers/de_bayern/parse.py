"""Normalize Bavaria LfU GKD Bayern (``de_bayern``) HTML ``tblsort`` observation tables."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from html.parser import HTMLParser
from math import isfinite
from typing import Literal

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema, narrow_payload_for_pair
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.de_bayern.annotations import DE_BAYERN_SERIES_SCHEMA
from rivretrieve._internal.providers.de_bayern.config import (
    DeBayernProductCoordinates,
    DeBayernRouteCoordinates,
)
from rivretrieve._internal.providers.de_bayern.series import (
    SPECS_BY_PRODUCT_ID,
    DeBayernProductSpec,
    source_series,
    validate_station_id,
)
from rivretrieve._internal.source_annotations import (
    SERIES_STRUCTURAL_SCHEMA,
    AnnotationBundle,
    SeriesAnnotationTable,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
    validate_series_rows,
)

_PROVIDER_ID = ProviderId("de_bayern")
_ONE_US = timedelta(microseconds=1)


@dataclass(frozen=True, slots=True)
class DeBayernStationCodeEntry:
    """Packaged per-station route slugs and Stammdaten provenance attributes."""

    abfluss_slug: str | None
    wasserstand_slug: str | None
    wassertemperatur_slug: str | None
    is_virtual_gauge: bool
    operator: str | None
    gauge_zero_raw: str | None
    vertical_datum: str | None

    def slug_for_theme(self, theme: Literal["abfluss", "wasserstand", "wassertemperatur"]) -> str | None:
        if theme == "abfluss":
            return self.abfluss_slug
        if theme == "wasserstand":
            return self.wasserstand_slug
        return self.wassertemperatur_slug


def _fact_signature(fact: PhysicalFacts) -> tuple[object, ...]:
    return (
        fact.quantity.value,
        fact.source_unit.value,
        fact.normalized_unit,
        fact.frequency.value,
        fact.statistic.value,
        fact.temporal_support.value,
        fact.day_definition.value,
        fact.timestamp_anchor.value,
        fact.time_zone.value,
        fact.vertical_reference.value,
        fact.vertical_datum.value,
        fact.clipping_axis,
        fact.label_time,
    )


def reused_series(definition: SourceSeries, known_series: tuple[SourceSeries, ...]) -> SourceSeries:
    """Preserve prior established identity and matching fact IDs when available."""
    candidate = next((item for item in known_series if item.series_id == definition.series_id), None)
    if candidate is None:
        return definition
    retained = {_fact_signature(fact): fact for fact in candidate.facts}
    return definition.model_copy(
        update={
            "identity": candidate.identity,
            "variant": candidate.variant,
            "facts": tuple(retained.get(_fact_signature(fact), fact) for fact in definition.facts),
        }
    )


class _TblSortParser(HTMLParser):
    """Extract header and row cells from GKD Bayern's single ``<table class="tblsort">`` element."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_table = False
        self._table_depth = 0
        self._in_tr = False
        self._in_cell = False
        self._in_h1 = False
        self._row: list[str] = []
        self._cell: list[str] = []
        self._h1_buf: list[str] = []
        self.found_table = False
        self.rows: list[list[str]] = []
        self.headings: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "h1":
            self._in_h1 = True
            self._h1_buf = []
        elif tag == "table":
            classes = dict(attrs).get("class") or ""
            if not self._in_table and "tblsort" in classes.split():
                if self.found_table:
                    raise UnsupportedSourceStructureError("de_bayern page contains multiple table.tblsort elements")
                self.found_table = True
                self._in_table = True
                self._table_depth = 1
            elif self._in_table:
                self._table_depth += 1
        elif self._in_table and self._table_depth == 1:
            if tag == "tr":
                self._in_tr = True
                self._row = []
            elif tag in ("th", "td") and self._in_tr:
                self._in_cell = True
                self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "h1" and self._in_h1:
            self._in_h1 = False
            text = " ".join("".join(self._h1_buf).split())
            if text:
                self.headings.append(text)
        elif self._in_table:
            if tag == "table":
                self._table_depth -= 1
                if self._table_depth == 0:
                    self._in_table = False
            elif self._table_depth == 1:
                if tag in ("th", "td") and self._in_cell:
                    self._in_cell = False
                    self._row.append(" ".join("".join(self._cell).split()))
                elif tag == "tr" and self._in_tr:
                    self._in_tr = False
                    if self._row:
                        self.rows.append(self._row)

    def handle_data(self, data: str) -> None:
        if self._in_h1:
            self._h1_buf.append(data)
        if self._in_cell:
            self._cell.append(data)


def _parse_dmy_date(token: str, row_num: int) -> datetime:
    if len(token) != 10 or token[2] != "." or token[5] != ".":
        raise UnsupportedSourceStructureError(f"de_bayern daily row {row_num} has invalid Datum {token!r}")
    day_s, month_s, year_s = token[0:2], token[3:5], token[6:10]
    if not (day_s.isdigit() and month_s.isdigit() and year_s.isdigit()):
        raise UnsupportedSourceStructureError(f"de_bayern daily row {row_num} has non-numeric Datum {token!r}")
    try:
        d = date(int(year_s), int(month_s), int(day_s))
    except ValueError as error:
        raise UnsupportedSourceStructureError(
            f"de_bayern daily row {row_num} has invalid calendar Datum {token!r}"
        ) from error
    return datetime.combine(d, time.min)


def _parse_dmy_hm_uhr(token: str, row_num: int) -> datetime:
    cleaned = token.removesuffix(" Uhr").strip() if token.endswith(" Uhr") else token
    if len(cleaned) != 16 or cleaned[2] != "." or cleaned[5] != "." or cleaned[10] != " " or cleaned[13] != ":":
        raise UnsupportedSourceStructureError(f"de_bayern sub-daily row {row_num} has invalid timestamp {token!r}")
    parts = (cleaned[0:2], cleaned[3:5], cleaned[6:10], cleaned[11:13], cleaned[14:16])
    if any(not part.isdigit() for part in parts):
        raise UnsupportedSourceStructureError(f"de_bayern sub-daily row {row_num} has non-numeric timestamp {token!r}")
    day, month, year, hour, minute = (int(part) for part in parts)
    try:
        return datetime(year, month, day, hour, minute)
    except ValueError as error:
        raise UnsupportedSourceStructureError(
            f"de_bayern sub-daily row {row_num} has invalid datetime {token!r}"
        ) from error


def _parse_german_number_or_null(token: str, row_num: int, col_name: str) -> float | None:
    stripped = token.strip()
    if stripped == "--":
        return None
    if not stripped or "_" in stripped:
        raise UnsupportedSourceStructureError(
            f"de_bayern row {row_num} column {col_name!r} has invalid value {token!r}"
        )
    normalized = stripped.replace(",", ".")
    try:
        number = float(normalized)
    except ValueError as error:
        raise UnsupportedSourceStructureError(
            f"de_bayern row {row_num} column {col_name!r} has non-numeric value {token!r}"
        ) from error
    if not isfinite(number):
        raise UnsupportedSourceStructureError(
            f"de_bayern row {row_num} column {col_name!r} has non-finite value {token!r}"
        )
    return number


@dataclass(frozen=True, slots=True)
class _ParsedColumn:
    times: list[datetime]
    values: list[float]
    covered_bounds: tuple[datetime, datetime] | None
    heading_is_virtual: bool


def _validated_product_route(
    product: ProductId,
    raw_coords: object,
    provider_config: ProviderConfig,
) -> DeBayernRouteCoordinates:
    try:
        configured = provider_config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"de_bayern product is absent from provider config: {product}") from error
    if not isinstance(configured, DeBayernProductCoordinates):
        raise FatalContractError(f"de_bayern product has invalid configured coordinates: {product}")
    expected = DeBayernRouteCoordinates(theme=configured.theme, stream=configured.stream)
    if isinstance(raw_coords, DeBayernRouteCoordinates):
        if raw_coords != expected:
            raise FatalContractError(f"de_bayern payload route {raw_coords!r} contradicts configured {expected!r}")
        return expected
    if isinstance(raw_coords, DeBayernProductCoordinates):
        candidate = DeBayernRouteCoordinates(theme=raw_coords.theme, stream=raw_coords.stream)
        if candidate != expected or raw_coords.column_header != configured.column_header:
            raise FatalContractError(f"de_bayern payload coordinates {raw_coords!r} contradict configured {configured!r}")
        return expected
    raise FatalContractError(f"de_bayern payload has unsupported source coordinates: {raw_coords!r}")


def _decode_tblsort_columns(
    payload: Payload,
    route: DeBayernRouteCoordinates,
    requested: list[tuple[ProductId, DeBayernProductSpec]],
) -> dict[ProductId, _ParsedColumn]:
    try:
        html_text = payload.content.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise UnsupportedSourceStructureError("de_bayern response is not valid UTF-8 HTML") from error

    parser = _TblSortParser()
    parser.feed(html_text)
    parser.close()
    if not parser.found_table or not parser.rows:
        raise UnsupportedSourceStructureError("de_bayern HTML response lacks a table.tblsort header")

    header = parser.rows[0]
    if not header or header[0] != "Datum":
        raise UnsupportedSourceStructureError(f"de_bayern table.tblsort has unexpected header {header!r}")

    col_indices: dict[ProductId, int] = {}
    for product, spec in requested:
        try:
            col_indices[product] = header.index(spec.column_header)
        except ValueError as error:
            raise UnsupportedSourceStructureError(
                f"de_bayern {route.stream} table lacks expected column {spec.column_header!r} in {header!r}"
            ) from error

    expected_width = len(header)
    data_rows = parser.rows[1:]
    heading_is_virtual = any("(virtuell)" in h.lower() for h in parser.headings)

    # GKD renders newest-first; verify strict descending order (no duplicate or out-of-order timestamps)
    parsed_timestamps: list[datetime] = []
    prev_ts: datetime | None = None
    for idx, row in enumerate(data_rows, start=1):
        if len(row) != expected_width:
            raise UnsupportedSourceStructureError(
                f"de_bayern row {idx} has {len(row)} cells, expected {expected_width}"
            )
        ts = _parse_dmy_date(row[0], idx) if route.stream == "jahreswerte" else _parse_dmy_hm_uhr(row[0], idx)
        if prev_ts is not None and ts >= prev_ts:
            raise UnsupportedSourceStructureError(
                f"de_bayern {route.stream} timestamps are duplicate or non-monotonic at row {idx}: {row[0]!r}"
            )
        prev_ts = ts
        parsed_timestamps.append(ts)

    # Reverse into chronological ascending order
    results: dict[ProductId, _ParsedColumn] = {}
    for product, spec in requested:
        col_idx = col_indices[product]
        times: list[datetime] = []
        values: list[float] = []
        for rev_pos in range(len(data_rows) - 1, -1, -1):
            row = data_rows[rev_pos]
            val = _parse_german_number_or_null(row[col_idx], rev_pos + 1, spec.column_header)
            if val is not None:
                times.append(parsed_timestamps[rev_pos])
                values.append(val)
        if times:
            bounds = (
                (datetime.combine(times[0].date(), time.min), datetime.combine(times[-1].date(), time.max))
                if route.stream == "jahreswerte"
                else (times[0], times[-1])
            )
        else:
            bounds = None
        results[product] = _ParsedColumn(
            times=times,
            values=values,
            covered_bounds=bounds,
            heading_is_virtual=heading_is_virtual,
        )
    return results


def _build_series_annotations(
    definition: SourceSeries,
    entry: DeBayernStationCodeEntry | None,
    *,
    heading_is_virtual: bool,
) -> AnnotationBundle:
    is_virtual = entry.is_virtual_gauge if entry is not None else heading_is_virtual
    operator = entry.operator if entry is not None else None
    gauge_zero_raw = entry.gauge_zero_raw if entry is not None else None
    ann_schema = {**SERIES_STRUCTURAL_SCHEMA, **DE_BAYERN_SERIES_SCHEMA.polars_schema()}
    ann_table = SeriesAnnotationTable.from_rows(
        schema=DE_BAYERN_SERIES_SCHEMA,
        rows=pl.DataFrame(
            {
                "series_id": pl.Series("series_id", [definition.series_id], dtype=pl.String),
                "is_virtual_gauge": pl.Series("is_virtual_gauge", [is_virtual], dtype=pl.Boolean),
                "operator": pl.Series("operator", [operator], dtype=pl.String),
                "gauge_zero_raw": pl.Series("gauge_zero_raw", [gauge_zero_raw], dtype=pl.String),
            },
            schema=ann_schema,
        ),
    )
    return AnnotationBundle(series_tables={DE_BAYERN_SERIES_SCHEMA.schema_id: ann_table})


def _append_disjoint_unresolved_bounds(
    outcomes: list[RetrievalOutcome],
    *,
    acquisition_id: str,
    definition: SourceSeries,
    fact_id: str,
    station: str,
    product: ProductId,
    requested_window: SeriesWindow,
    covered_start: datetime,
    covered_end: datetime,
    retrieved: datetime | None,
    stream: str,
) -> None:
    if requested_window.start < covered_start:
        lead_end = min(requested_window.end, covered_start - _ONE_US)
        if requested_window.start <= lead_end:
            lead_win = SeriesWindow(start=requested_window.start, end=lead_end, axis=requested_window.axis)
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(
                        acquisition_id, station, str(product), definition.series_id, lead_win.model_dump_json(), "lead"
                    ),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=str(product),
                    window=lead_win,
                    status=OutcomeStatus.UNRESOLVED,
                    facts_ids=(fact_id,),
                    reason=f"de_bayern {stream} response starts after requested window start",
                    retrieved_at=retrieved,
                )
            )
    if covered_end < requested_window.end:
        tail_start = max(requested_window.start, covered_end + _ONE_US)
        if tail_start <= requested_window.end:
            tail_win = SeriesWindow(start=tail_start, end=requested_window.end, axis=requested_window.axis)
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(
                        acquisition_id, station, str(product), definition.series_id, tail_win.model_dump_json(), "tail"
                    ),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=str(product),
                    window=tail_win,
                    status=OutcomeStatus.UNRESOLVED,
                    facts_ids=(fact_id,),
                    reason=f"de_bayern {stream} response ends before requested window end",
                    retrieved_at=retrieved,
                )
            )


def _failed_pair_result(
    pair_payload: Payload,
    *,
    station: str,
    product: ProductId,
    definition: SourceSeries,
    window: SeriesWindow,
    retrieved: datetime | None,
    pair_scope: SeriesScope,
    reason: str,
) -> ParsedSeries:
    fact = definition.facts[0]
    evidence = f"source-call:{pair_payload.acquisition_id}"
    outcome = RetrievalOutcome(
        outcome_id=stable_id(pair_payload.acquisition_id, station, str(product), definition.series_id, "failed", reason),
        series_id=definition.series_id,
        station_id=station,
        product_id=str(product),
        window=window,
        status=OutcomeStatus.FAILED,
        facts_ids=(fact.facts_id,),
        reason=reason,
        retrieved_at=retrieved,
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(pair_payload.acquisition_id, station, str(product), "failed-inventory"),
        scope=pair_scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (fact.facts_id,)),),
        completeness=InventoryCompleteness.UNRESOLVED,
        access="GKD Bayern HTML tblsort",
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(evidence,),
        reason=reason,
    )
    issue = Issue(
        severity="error",
        code="de_bayern.unsupported_html_structure",
        message=reason,
        details={"station_id": station, "product_id": str(product)},
        provider_id=_PROVIDER_ID,
    )
    return ParsedSeries(
        pl.DataFrame(schema=RowsSchema.polars_schema),
        (definition,),
        (inventory,),
        (outcome,),
        (issue,),
    )


def _build_pair_parsed_series(
    pair_payload: Payload,
    *,
    station: str,
    product: ProductId,
    route: DeBayernRouteCoordinates,
    col: _ParsedColumn,
    definition: SourceSeries,
    entry: DeBayernStationCodeEntry | None,
    window: SeriesWindow,
    retrieved: datetime | None,
    pair_scope: SeriesScope,
) -> ParsedSeries:
    fact = definition.facts[0]
    evidence = f"source-call:{pair_payload.acquisition_id}"
    annotations = _build_series_annotations(definition, entry, heading_is_virtual=col.heading_is_virtual)

    if col.covered_bounds is None:
        reason = f"de_bayern {route.stream} response publishes no numeric observations in requested window"
        outcome = RetrievalOutcome(
            outcome_id=stable_id(
                pair_payload.acquisition_id,
                station,
                str(product),
                definition.series_id,
                window.model_dump_json(),
                "no-numeric-observations",
            ),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
            window=window,
            status=OutcomeStatus.UNRESOLVED,
            facts_ids=(fact.facts_id,),
            reason=reason,
            retrieved_at=retrieved,
        )
        inv = InventorySnapshot(
            snapshot_id=stable_id(pair_payload.acquisition_id, station, str(product), "empty-series-inventory"),
            scope=pair_scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.UNRESOLVED,
            access=f"GKD Bayern {route.stream}/tabelle",
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(
            pl.DataFrame(schema=RowsSchema.polars_schema),
            (definition,),
            (inv,),
            (outcome,),
            (),
            annotations=annotations,
        )

    span_start, span_end = col.covered_bounds
    covered_window = SeriesWindow(start=span_start, end=span_end, axis=window.axis)
    pair_outcomes: list[RetrievalOutcome] = [
        RetrievalOutcome(
            outcome_id=stable_id(
                pair_payload.acquisition_id,
                definition.series_id,
                fact.facts_id,
                covered_window.model_dump_json(),
                OutcomeStatus.SUCCESS,
            ),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
            window=covered_window,
            status=OutcomeStatus.SUCCESS,
            facts_ids=(fact.facts_id,),
            retrieved_at=retrieved,
            coverage="interval",
        )
    ]
    _append_disjoint_unresolved_bounds(
        pair_outcomes,
        acquisition_id=pair_payload.acquisition_id,
        definition=definition,
        fact_id=fact.facts_id,
        station=station,
        product=product,
        requested_window=window,
        covered_start=span_start,
        covered_end=span_end,
        retrieved=retrieved,
        stream=route.stream,
    )
    inv = InventorySnapshot(
        snapshot_id=stable_id(pair_payload.acquisition_id, station, str(product), definition.series_id, "inventory"),
        scope=pair_scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (fact.facts_id,)),),
        completeness=InventoryCompleteness.COMPLETE,
        access=f"GKD Bayern {route.stream}/tabelle",
        origin="response",
        acquired_at=retrieved,
        window=covered_window,
        evidence=(evidence,),
    )

    count = len(col.times)
    frame = pl.DataFrame(
        {
            "station_id": pl.repeat(station, count, dtype=pl.String, eager=True),
            "product_id": pl.repeat(str(product), count, dtype=pl.String, eager=True),
            "time": pl.Series("time", col.times, dtype=pl.Datetime("us")),
            "value": pl.Series("value", col.values, dtype=pl.Float64),
            "time_zone": pl.repeat("unknown", count, dtype=pl.String, eager=True),
            "series_id": pl.repeat(definition.series_id, count, dtype=pl.String, eager=True),
            "facts_id": pl.repeat(fact.facts_id, count, dtype=pl.String, eager=True),
            "source_unit": pl.repeat(fact.source_unit.value, count, dtype=pl.String, eager=True),
        },
        schema=RowsSchema.polars_schema,
    )
    validate_series_rows(frame, (definition,))

    return ParsedSeries(
        frame,
        (definition,),
        (inv,),
        tuple(pair_outcomes),
        (),
        annotations=annotations,
    )


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    provider_config: ProviderConfig,
    *,
    known_series: tuple[SourceSeries, ...] = (),
    station_codes: Mapping[str, DeBayernStationCodeEntry] | None = None,
) -> dict[tuple[str, ProductId], ParsedSeries]:
    """Decode one shared GKD Bayern HTML payload once and project independent per-pair ``ParsedSeries``."""
    if not pair_payloads:
        raise FatalContractError("de_bayern group parse requires at least one pair payload")
    stations = {validate_station_id(station) for station, _ in pair_payloads}
    if len(stations) != 1:
        raise FatalContractError("de_bayern payload must contain exactly one station")
    station = next(iter(stations))

    if not payload.station_products:
        raise FatalContractError("de_bayern payload must contain at least one station-product pair")
    payload_stations = {validate_station_id(item_station) for item_station, _ in payload.station_products}
    if payload_stations != {station}:
        raise FatalContractError("de_bayern payload must match its requested group station")

    first_product = next(iter(pair_payloads))[1]
    route = _validated_product_route(first_product, payload.source_coordinates.value, provider_config)
    entry = station_codes.get(station) if station_codes is not None else None
    v_datum = entry.vertical_datum if entry is not None else None

    requested: list[tuple[ProductId, DeBayernProductSpec]] = []
    base_series_cache: dict[tuple[str, ProductId], SourceSeries] = {}
    definitions_by_pair: dict[tuple[str, ProductId], SourceSeries] = {}
    meta_by_pair: dict[tuple[str, ProductId], tuple[Payload, SeriesWindow, datetime | None, SeriesScope]] = {}

    for key, pair_payload in pair_payloads.items():
        pair_station, product = key
        if pair_payload.station_products != ((pair_station, product),):
            raise FatalContractError("de_bayern pair payload station_products does not match its group key")
        pair_route = _validated_product_route(product, pair_payload.source_coordinates.value, provider_config)
        if pair_route != route:
            raise FatalContractError(f"de_bayern pair payload route {pair_route!r} contradicts shared route {route!r}")

        spec = SPECS_BY_PRODUCT_ID[str(product)]
        requested.append((product, spec))
        evidence = f"source-call:{pair_payload.acquisition_id}"
        base_key = (pair_payload.acquisition_id, product)
        base_def = base_series_cache.get(base_key)
        if base_def is None:
            base_def = source_series(
                station,
                str(product),
                vertical_datum=v_datum,
                origin="response",
                identity_evidence=(evidence,),
            )
            base_series_cache[base_key] = base_def
        effective_known = pair_payload.known_series or known_series
        definitions_by_pair[key] = reused_series(base_def, effective_known)

        window = SeriesWindow(
            start=datetime.fromisoformat(pair_payload.fetch_window.start.isoformat()),
            end=datetime.fromisoformat(pair_payload.fetch_window.end.isoformat()),
            axis=pair_payload.acquisition_axis,
        )
        retrieved = pair_payload.origin.retrieved_at if isinstance(pair_payload.origin.retrieved_at, datetime) else None
        pair_scope = pair_payload.scope or SeriesScope(
            provider_ids=("de_bayern",),
            station_ids=(station,),
            product_ids=(str(product),),
        )
        meta_by_pair[key] = (pair_payload, window, retrieved, pair_scope)

    try:
        cols = _decode_tblsort_columns(payload, route, requested)
    except UnsupportedSourceStructureError as error:
        reason = str(error)
        return {
            key: _failed_pair_result(
                pair_payload,
                station=station,
                product=key[1],
                definition=definitions_by_pair[key],
                window=window,
                retrieved=retrieved,
                pair_scope=pair_scope,
                reason=reason,
            )
            for key, (pair_payload, window, retrieved, pair_scope) in meta_by_pair.items()
        }

    return {
        key: _build_pair_parsed_series(
            pair_payload,
            station=station,
            product=key[1],
            route=route,
            col=cols[key[1]],
            definition=definitions_by_pair[key],
            entry=entry,
            window=window,
            retrieved=retrieved,
            pair_scope=pair_scope,
        )
        for key, (pair_payload, window, retrieved, pair_scope) in meta_by_pair.items()
    }


def parse(
    payload: Payload,
    provider_config: ProviderConfig,
    *,
    known_series: tuple[SourceSeries, ...] = (),
    station_codes: Mapping[str, DeBayernStationCodeEntry] | None = None,
) -> ParsedSeries:
    """Parse one GKD Bayern HTML ``tblsort`` payload with bounded failure handling."""
    if not payload.station_products:
        raise FatalContractError("de_bayern payload must contain at least one station-product pair")
    stations = {validate_station_id(station) for station, _ in payload.station_products}
    if len(stations) != 1:
        raise FatalContractError("de_bayern payload must contain exactly one station")

    seen_products: set[ProductId] = set()
    raw_coords = payload.source_coordinates.value
    for _, product in payload.station_products:
        if product in seen_products:
            raise FatalContractError(f"de_bayern payload contains duplicate product {product!r}")
        seen_products.add(product)
        _validated_product_route(product, raw_coords, provider_config)

    if len(payload.station_products) == 1:
        pair = payload.station_products[0]
        return parse_group(
            payload,
            {pair: payload},
            provider_config,
            known_series=known_series,
            station_codes=station_codes,
        )[pair]

    pair_payloads = {
        (station, product): narrow_payload_for_pair(payload, station, product)
        for station, product in payload.station_products
    }
    grouped = parse_group(
        payload,
        pair_payloads,
        provider_config,
        known_series=known_series,
        station_codes=station_codes,
    )

    frames: list[pl.DataFrame] = []
    definitions: dict[str, SourceSeries] = {}
    inventories: list[InventorySnapshot] = []
    outcomes: list[RetrievalOutcome] = []
    issues: list[Issue] = []
    annotation_bundles: list[AnnotationBundle] = []
    annotation_offsets: list[int] = []
    offset = 0
    for pair in payload.station_products:
        part = grouped[pair]
        if not part.annotations.is_empty:
            annotation_bundles.append(part.annotations)
            annotation_offsets.append(offset)
        if not part.rows.is_empty():
            frames.append(part.rows)
            offset += part.rows.height
        for item in part.series:
            definitions[item.series_id] = item
        inventories.extend(part.inventories)
        outcomes.extend(part.outcomes)
        issues.extend(part.issues)
    combined = pl.concat(frames) if frames else pl.DataFrame(schema=RowsSchema.polars_schema)
    annotations = (
        AnnotationBundle.merge_sorted(
            annotation_bundles,
            row_offsets=annotation_offsets,
            old_to_new={i: i for i in range(combined.height)},
        )
        if annotation_bundles
        else AnnotationBundle.empty()
    )
    return ParsedSeries(
        combined,
        tuple(definitions.values()),
        tuple(inventories),
        tuple(outcomes),
        tuple(issues),
        annotations=annotations,
    )
