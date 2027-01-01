"""Columnar Polars CSV and WaterML 2.0 XML parsers for Germany (Berlin) Wasserportal Berlin (``de_berlin``).

Implements both single-consumer ``parse(payload, config)`` and multi-consumer
``SharedParseProvider`` ``parse_group(payload, pair_payloads, config)`` so
shared multi-column CSV responses (daily ``owt`` min/mean/max, monthly
``odf``/``wdf`` min/mean/max, and monthly ``owt`` min/mean/max) decode response
bytes once into independent per-product ``ParsedSeries`` outputs and release
intermediate decoded structures immediately.

Internal decoders raise ``UnsupportedSourceStructureError`` on structural
defects (0-byte CSV, HTML error pages, malformed XML, missing columns,
unexpected units, conflicting duplicate calendar rows). Both ``parse()`` and
``parse_group()`` catch ``UnsupportedSourceStructureError`` and return
per-consumer ``ParsedSeries`` carrying ``OutcomeStatus.FAILED`` and an error
``Issue(code="source.unsupported_structure", ...)`` so malformed payloads never
crash sibling stations in a multi-station batch.
"""

from __future__ import annotations

import csv
import io
import math
import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Final

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema, ZoneValue
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.source_annotations import AnnotationBundle
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    admission,
    stable_id,
)

from .annotations import DE_BERLIN_OBSERVATION_SCHEMA, build_observation_annotations
from .config import DeBerlinRoute, station_routing_metadata
from .plugin import PROVIDER_ID
from .series import (
    CSV_WATER_TEMP_UNIT_HEADER,
    PRODUCT_SPECS_BY_ID,
    decode_wasserportal_bytes,
    deduplicate_calendar_rows,
    is_ew_fifteen_minute_cadence,
    is_missing_stage_value,
    is_missing_standard_value,
    resolve_source_series,
)

__all__ = ["parse", "parse_group"]

_UNKNOWN_TIME_ZONE: Final[str] = ZoneValue("unknown").value

_GERMAN_MONTHS: Final[dict[str, int]] = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}

_EXPECTED_CSV_UNIT_HEADERS: Final[dict[str, frozenset[str]]] = {
    "stage": frozenset({"Wasserstand in m+NHN"}),
    "discharge": frozenset({"Durchfluss in m³/s"}),
    "temperature": frozenset({CSV_WATER_TEMP_UNIT_HEADER, "Wassertemperatur in °C"}),
}

_XML_DECL_ENCODING_RE: Final[re.Pattern[str]] = re.compile(
    r"^(<\?xml[^>]*encoding\s*=\s*['\"])([^'\"]+)(['\"][^>]*\?>)",
    re.IGNORECASE,
)
_XML_TIMESTAMP_RE: Final[re.Pattern[str]] = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?$",
    re.ASCII,
)
_DD_MM_YYYY_RE: Final[re.Pattern[str]] = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$", re.ASCII)
_DD_MM_YYYY_HH_MM_RE: Final[re.Pattern[str]] = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})\s+(\d{2}):(\d{2})$", re.ASCII)

_WML2_NS: Final[str] = "http://www.opengis.net/waterml/2.0"
_ONE_US: Final[timedelta] = timedelta(microseconds=1)
_DAILY_PAST_SAFE_DAYS: Final[int] = 2


@dataclass(frozen=True, slots=True)
class _DecodedSeriesData:
    """Decoded columnar values for one statistic from a single CSV or XML payload."""

    times: list[datetime]
    values: list[float | None]
    occurrence_timestamps: list[str | None] | None
    cadence_supported: bool = True


def _parse_german_float(raw: str, *, context: str) -> float:
    cleaned = raw.strip()
    if not cleaned or not cleaned.isascii() or "_" in cleaned:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} invalid numeric value {cleaned!r} in {context}")
    try:
        value = float(cleaned.replace(",", "."))
    except (ValueError, OverflowError) as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} invalid numeric value {cleaned!r} in {context}") from exc
    if not math.isfinite(value):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} non-finite numeric value {cleaned!r} in {context}")
    return value


def _parse_dd_mm_yyyy(raw: str, *, context: str) -> date:
    match = _DD_MM_YYYY_RE.match(raw.strip())
    if match is None:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} invalid DD.MM.YYYY date {raw!r} in {context}")
    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} out-of-range date {raw!r} in {context}") from exc


def _parse_dd_mm_yyyy_hh_mm(raw: str, *, context: str) -> datetime:
    match = _DD_MM_YYYY_HH_MM_RE.match(raw.strip())
    if match is None:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} invalid DD.MM.YYYY HH:MM timestamp {raw!r} in {context}")
    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    hour, minute = int(match.group(4)), int(match.group(5))
    try:
        return datetime(year, month, day, hour, minute)
    except ValueError as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} out-of-range timestamp {raw!r} in {context}") from exc


def _parse_month_date(raw_year: str, raw_month: str, *, context: str) -> date:
    year_str = raw_year.strip()
    if not year_str.isascii() or not year_str.isdigit():
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} invalid year {raw_year!r} in {context}")
    year = int(year_str)
    month = _GERMAN_MONTHS.get(raw_month.strip().casefold())
    if month is None:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} unknown German month {raw_month!r} in {context}")
    try:
        return date(year, month, 1)
    except ValueError as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} invalid year-month {year}-{month} in {context}") from exc


def _decode_waterml_stage(
    raw_bytes: bytes,
    *,
    station_id: str,
    sreihe: str,
    pegelnullpunkt_m: float | None,
) -> _DecodedSeriesData:
    if not raw_bytes or not raw_bytes.strip():
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} empty WaterML XML body for station {station_id!r}")
    text = decode_wasserportal_bytes(raw_bytes).lstrip(" \t\r\n")
    if text.startswith("<?xml"):
        text = _XML_DECL_ENCODING_RE.sub(r"\1UTF-8\3", text, count=1)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} malformed WaterML XML for station {station_id!r}: {exc}"
        ) from exc

    if root.tag != f"{{{_WML2_NS}}}MeasurementTimeseries":
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} unexpected XML root element {root.tag!r} for station {station_id!r}"
        )

    uom_el = root.find(f".//{{{_WML2_NS}}}uom")
    uom = uom_el.attrib.get("uom") if uom_el is not None else None
    if uom != "m+NHN":
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} unexpected WaterML stage uom {uom!r} (expected 'm+NHN') for station {station_id!r}"
        )

    raw_rows: list[tuple[date, float | None, str | None]] = []
    for tvp in root.findall(f".//{{{_WML2_NS}}}MeasurementTVP"):
        t_el = tvp.find(f"{{{_WML2_NS}}}time")
        v_el = tvp.find(f"{{{_WML2_NS}}}value")
        if t_el is None or t_el.text is None or v_el is None or v_el.text is None:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} WaterML MeasurementTVP missing time or value for station {station_id!r}"
            )
        m = _XML_TIMESTAMP_RE.match(t_el.text.strip())
        if m is None:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} unexpected WaterML timestamp {t_el.text!r} for station {station_id!r}"
            )
        yr, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            actual_date = date(yr, mo, dy)
        except ValueError as exc:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} out-of-range WaterML date {t_el.text!r} for station {station_id!r}"
            ) from exc
        row_date = actual_date.replace(day=1) if sreihe == "mw" else actual_date
        val = _parse_german_float(v_el.text, context=f"WaterML {station_id} {t_el.text}")
        masked: float | None = None if is_missing_stage_value(val, pegelnullpunkt_m=pegelnullpunkt_m) else val
        raw_rows.append((row_date, masked, None))

    deduped = deduplicate_calendar_rows(raw_rows)
    times: list[datetime] = []
    values: list[float | None] = []
    for d, val, _ in deduped:
        times.append(datetime(d.year, d.month, d.day))
        values.append(val)
    return _DecodedSeriesData(times=times, values=values, occurrence_timestamps=None)


def _validate_csv_header(header: list[str], *, expected_prefix: tuple[str, ...], quantity: str, context: str) -> None:
    if len(header) < len(expected_prefix) or tuple(header[: len(expected_prefix)]) != expected_prefix:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} unexpected CSV header columns {header[:6]!r} (expected {expected_prefix!r}) in {context}"
        )
    allowed_units = _EXPECTED_CSV_UNIT_HEADERS[quantity]
    if not any(cell.strip() in allowed_units for cell in header[len(expected_prefix) :]):
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} CSV header missing expected unit {sorted(allowed_units)!r} in {context}: {header!r}"
        )


def _decode_csv_group(
    raw_bytes: bytes,
    *,
    station_id: str,
    quantity: str,
    sreihe: str,
    pegelnullpunkt_m: float | None,
) -> dict[str, _DecodedSeriesData]:
    """Decode one Wasserportal CSV payload once into per-statistic ``_DecodedSeriesData``."""
    context = f"{station_id}/{quantity}/{sreihe}"
    if not raw_bytes or not raw_bytes.strip():
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} empty 0-byte CSV response for {context}")

    text = decode_wasserportal_bytes(raw_bytes)
    stripped = text.lstrip(" \t\r\n")
    if stripped.startswith("<"):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} received HTML/XML body instead of CSV for {context}")

    try:
        rows_iter = list(csv.reader(io.StringIO(stripped), delimiter=";", quotechar='"'))
    except csv.Error as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} malformed CSV in {context}: {exc}") from exc
    if not rows_iter:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} CSV missing header row for {context}")
    header = rows_iter[0]
    data_rows = rows_iter[1:]

    if sreihe == "ew":
        _validate_csv_header(header, expected_prefix=("Datum", "Einzelwert"), quantity=quantity, context=context)
        meas_times: list[datetime] = []
        meas_values: list[float | None] = []
        seen_ts: dict[datetime, float | None] = {}
        for row in data_rows:
            if not row or all(not c.strip() for c in row):
                continue
            if len(row) < 2:
                raise UnsupportedSourceStructureError(f"{PROVIDER_ID} truncated ew CSV row {row!r} in {context}")
            ts = _parse_dd_mm_yyyy_hh_mm(row[0], context=context)
            val = _parse_german_float(row[1], context=context)
            is_miss = (
                is_missing_stage_value(val, pegelnullpunkt_m=pegelnullpunkt_m)
                if quantity == "stage"
                else is_missing_standard_value(val)
            )
            masked: float | None = None if is_miss else val
            if ts in seen_ts:
                prev = seen_ts[ts]
                same = (prev is None and masked is None) or (
                    prev is not None and masked is not None and math.isclose(prev, masked, rel_tol=0.0, abs_tol=1e-9)
                )
                if not same:
                    raise UnsupportedSourceStructureError(
                        f"{PROVIDER_ID} conflicting duplicate ew timestamp {ts.isoformat()} in {context}"
                    )
                continue
            seen_ts[ts] = masked
            meas_times.append(ts)
            meas_values.append(masked)

        if meas_times and not is_ew_fifteen_minute_cadence(meas_times):
            return {
                "mean": _DecodedSeriesData(
                    times=[],
                    values=[],
                    occurrence_timestamps=None,
                    cadence_supported=False,
                )
            }
        if len(meas_times) > 1 and any(meas_times[i] > meas_times[i + 1] for i in range(len(meas_times) - 1)):
            order = sorted(range(len(meas_times)), key=lambda i: meas_times[i])
            meas_times = [meas_times[i] for i in order]
            meas_values = [meas_values[i] for i in order]
        return {"mean": _DecodedSeriesData(times=meas_times, values=meas_values, occurrence_timestamps=None)}

    if sreihe == "tw" and quantity == "discharge":
        _validate_csv_header(header, expected_prefix=("Datum", "Tagesmittelwert"), quantity=quantity, context=context)
        raw_rows: list[tuple[date, float | None, str | None]] = []
        for row in data_rows:
            if not row or all(not c.strip() for c in row):
                continue
            if len(row) < 2:
                raise UnsupportedSourceStructureError(f"{PROVIDER_ID} truncated tw CSV row {row!r} in {context}")
            d = _parse_dd_mm_yyyy(row[0], context=context)
            val = _parse_german_float(row[1], context=context)
            raw_rows.append((d, None if is_missing_standard_value(val) else val, None))
        deduped = deduplicate_calendar_rows(raw_rows)
        times = [datetime(d.year, d.month, d.day) for d, _, _ in deduped]
        values = [v for _, v, _ in deduped]
        return {"mean": _DecodedSeriesData(times=times, values=values, occurrence_timestamps=None)}

    if sreihe == "tw" and quantity == "temperature":
        _validate_csv_header(
            header,
            expected_prefix=(
                "Datum",
                "Tagesminimum",
                "Zeitpunkt Minimum",
                "Tagesmittelwert",
                "Tagesmaximum",
                "Zeitpunkt Maximum",
            ),
            quantity=quantity,
            context=context,
        )
        raw_min: list[tuple[date, float | None, str | None]] = []
        raw_mean: list[tuple[date, float | None, str | None]] = []
        raw_max: list[tuple[date, float | None, str | None]] = []
        for row in data_rows:
            if not row or all(not c.strip() for c in row):
                continue
            if len(row) < 6:
                raise UnsupportedSourceStructureError(f"{PROVIDER_ID} truncated owt tw CSV row {row!r} in {context}")
            d = _parse_dd_mm_yyyy(row[0], context=context)
            v_min = _parse_german_float(row[1], context=context)
            t_min = row[2].strip() or None
            v_mean = _parse_german_float(row[3], context=context)
            v_max = _parse_german_float(row[4], context=context)
            t_max = row[5].strip() or None
            raw_min.append((d, None if is_missing_standard_value(v_min) else v_min, t_min))
            raw_mean.append((d, None if is_missing_standard_value(v_mean) else v_mean, None))
            raw_max.append((d, None if is_missing_standard_value(v_max) else v_max, t_max))
        return _finalize_multi_stat(raw_min, raw_mean, raw_max)

    if sreihe == "mw" and quantity in {"discharge", "temperature"}:
        _validate_csv_header(
            header,
            expected_prefix=(
                "Jahr",
                "Monat",
                "Monatsminimum",
                "Zeitpunkt Minimum",
                "Monatsmittelwert",
                "Monatsmaximum",
                "Zeitpunkt Maximum",
            ),
            quantity=quantity,
            context=context,
        )
        raw_min = []
        raw_mean = []
        raw_max = []
        for row in data_rows:
            if not row or all(not c.strip() for c in row):
                continue
            if len(row) < 7:
                raise UnsupportedSourceStructureError(f"{PROVIDER_ID} truncated mw CSV row {row!r} in {context}")
            d = _parse_month_date(row[0], row[1], context=context)
            v_min = _parse_german_float(row[2], context=context)
            t_min = row[3].strip() or None
            v_mean = _parse_german_float(row[4], context=context)
            v_max = _parse_german_float(row[5], context=context)
            t_max = row[6].strip() or None
            raw_min.append((d, None if is_missing_standard_value(v_min) else v_min, t_min))
            raw_mean.append((d, None if is_missing_standard_value(v_mean) else v_mean, None))
            raw_max.append((d, None if is_missing_standard_value(v_max) else v_max, t_max))
        return _finalize_multi_stat(raw_min, raw_mean, raw_max)

    raise UnsupportedSourceStructureError(f"{PROVIDER_ID} unsupported CSV route {context}")


def _finalize_multi_stat(
    raw_min: list[tuple[date, float | None, str | None]],
    raw_mean: list[tuple[date, float | None, str | None]],
    raw_max: list[tuple[date, float | None, str | None]],
) -> dict[str, _DecodedSeriesData]:
    result: dict[str, _DecodedSeriesData] = {}
    for stat, raw, keep_occ in (("min", raw_min, True), ("mean", raw_mean, False), ("max", raw_max, True)):
        deduped = deduplicate_calendar_rows(raw)
        times: list[datetime] = []
        values: list[float | None] = []
        occs: list[str | None] | None = [] if keep_occ else None
        for d, val, occ in deduped:
            times.append(datetime(d.year, d.month, d.day))
            values.append(val)
            if occs is not None:
                occs.append(None if val is None else occ)
        result[stat] = _DecodedSeriesData(times=times, values=values, occurrence_timestamps=occs)
    return result


def _series_window(payload: Payload) -> SeriesWindow:
    return SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        axis=payload.acquisition_axis,
    )


def _default_scope(payload: Payload, station: str, product: ProductId) -> SeriesScope:
    return payload.scope or SeriesScope(
        station_ids=(station,),
        product_ids=(str(product),),
        series_ids=(),
    )


def _failed_parsed(
    payload: Payload,
    station: str,
    product: ProductId,
    window: SeriesWindow,
    retrieved: datetime | None,
    reason: str,
) -> ParsedSeries:
    outcome_id = stable_id(payload.acquisition_id, station, str(product), "failed")
    outcome = RetrievalOutcome(
        outcome_id=outcome_id,
        series_id=None,
        station_id=station,
        product_id=product,
        window=window,
        status=OutcomeStatus.FAILED,
        reason=reason,
        retrieved_at=retrieved,
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=reason,
        details={
            "station_id": station,
            "product_id": str(product),
            "outcome_id": outcome_id,
        },
        provider_id=PROVIDER_ID,
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, station, str(product), "failed-inventory"),
        scope=_default_scope(payload, station, product),
        members=(),
        completeness=InventoryCompleteness.INCOMPLETE,
        access=str(product),
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(f"acquisition:{payload.acquisition_id}",),
        reason=reason,
    )
    return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (inventory,), (outcome,), (issue,))


def _stable_past_end(sreihe: str, retrieved: datetime | None) -> datetime | None:
    if retrieved is None:
        return None
    retrieved_day = retrieved.astimezone(UTC).date()
    if sreihe == "mw":
        stable_day = retrieved_day.replace(day=1) - timedelta(days=1)
    else:
        stable_day = retrieved_day - timedelta(days=_DAILY_PAST_SAFE_DAYS)
    return datetime.combine(stable_day, time.max)


def _observation_keys_in_window(
    times: list[datetime],
    *,
    facts_id: str,
    start: datetime,
    end: datetime,
) -> tuple[tuple[str, datetime, str], ...]:
    return tuple(dict.fromkeys((facts_id, ts, _UNKNOWN_TIME_ZONE) for ts in times if start <= ts <= end))


def _append_unresolved(
    outcomes: list[RetrievalOutcome],
    *,
    acquisition_id: str,
    series_id: str,
    facts_id: str,
    station: str,
    product: ProductId,
    axis,
    start: datetime,
    end: datetime,
    suffix: str,
    reason: str,
    retrieved: datetime | None,
) -> None:
    if start > end:
        return
    outcomes.append(
        RetrievalOutcome(
            outcome_id=stable_id(acquisition_id, series_id, facts_id, suffix),
            series_id=series_id,
            station_id=station,
            product_id=product,
            window=SeriesWindow(start=start, end=end, axis=axis),
            facts_ids=(facts_id,),
            status=OutcomeStatus.UNRESOLVED,
            reason=reason,
            retrieved_at=retrieved,
        )
    )


def _build_parsed_series(
    payload: Payload,
    *,
    station: str,
    product: ProductId,
    decoded: _DecodedSeriesData,
) -> ParsedSeries:
    window = _series_window(payload)
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    scope = _default_scope(payload, station, product)
    evidence = f"acquisition:{payload.acquisition_id}"
    definition = resolve_source_series(station, str(product), known_series=payload.known_series)
    fact = definition.facts[0]
    decision = admission(fact)

    if decision.status != "supported" or not decoded.cadence_supported:
        reason = (
            decision.reason
            if decision.status != "supported"
            else (
                f"Upstream Wasserportal Berlin ew response for station {station!r} ({product}) does not "
                "have 15-minute cadence (observed daily-only timestamps); use the corresponding daily product instead."
            )
        )
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "unsupported"),
            series_id=definition.series_id,
            station_id=station,
            product_id=product,
            window=window,
            facts_ids=(fact.facts_id,),
            status=OutcomeStatus.UNSUPPORTED,
            reason=reason,
            retrieved_at=retrieved,
        )
        inventory = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, definition.series_id, "unsupported-inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.INCOMPLETE,
            access=str(product),
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(
            pl.DataFrame(schema=RowsSchema.polars_schema),
            (definition,),
            (inventory,),
            (outcome,),
            annotations=AnnotationBundle.empty(),
        )

    spec = PRODUCT_SPECS_BY_ID[str(product)]
    if decoded.times:
        rows_df = build_rows_frame(
            station_id=station,
            product_id=str(product),
            times=decoded.times,
            values=decoded.values,
            time_zone=_UNKNOWN_TIME_ZONE,
            series_id=definition.series_id,
            facts_id=fact.facts_id,
            source_unit=fact.source_unit.value,
        )
        if decoded.occurrence_timestamps is not None:
            ann_table = build_observation_annotations(rows_df, decoded.occurrence_timestamps)
            annotations = AnnotationBundle(observation_tables={DE_BERLIN_OBSERVATION_SCHEMA.schema_id: ann_table})
        else:
            annotations = AnnotationBundle.empty()
    else:
        rows_df = pl.DataFrame(schema=RowsSchema.polars_schema)
        annotations = AnnotationBundle.empty()

    stable_end = _stable_past_end(spec.sreihe, retrieved)
    outcomes: list[RetrievalOutcome] = []

    if spec.sreihe == "ew":
        if not decoded.times:
            reason = "Empty rolling 15-minute Wasserportal Berlin ew response does not establish interval coverage"
            _append_unresolved(
                outcomes,
                acquisition_id=payload.acquisition_id,
                series_id=definition.series_id,
                facts_id=fact.facts_id,
                station=station,
                product=product,
                axis=window.axis,
                start=window.start,
                end=window.end,
                suffix="ew-empty-unresolved",
                reason=reason,
                retrieved=retrieved,
            )
        else:
            obs_start = min(decoded.times)
            obs_end = max(decoded.times)
            if obs_end < window.start or obs_start > window.end:
                reason = (
                    "Returned rolling 15-minute Wasserportal Berlin ew observations lie outside the requested window"
                )
                _append_unresolved(
                    outcomes,
                    acquisition_id=payload.acquisition_id,
                    series_id=definition.series_id,
                    facts_id=fact.facts_id,
                    station=station,
                    product=product,
                    axis=window.axis,
                    start=window.start,
                    end=window.end,
                    suffix="ew-outside-unresolved",
                    reason=reason,
                    retrieved=retrieved,
                )
            else:
                ov_start = max(window.start, obs_start)
                ov_end = min(window.end, obs_end)
                if window.start < ov_start:
                    _append_unresolved(
                        outcomes,
                        acquisition_id=payload.acquisition_id,
                        series_id=definition.series_id,
                        facts_id=fact.facts_id,
                        station=station,
                        product=product,
                        axis=window.axis,
                        start=window.start,
                        end=ov_start - _ONE_US,
                        suffix="ew-pre-gap",
                        reason=(
                            f"Requested start {window.start.isoformat()} precedes rolling 15-minute "
                            f"Wasserportal Berlin coverage starting at {obs_start.isoformat()}"
                        ),
                        retrieved=retrieved,
                    )

                if stable_end is not None:
                    hist_start = ov_start
                    hist_end = min(ov_end, stable_end)
                    if hist_start <= hist_end:
                        has_hist = any(hist_start <= ts <= hist_end for ts in decoded.times)
                        outcomes.append(
                            RetrievalOutcome(
                                outcome_id=stable_id(
                                    payload.acquisition_id, definition.series_id, fact.facts_id, "ew-historical"
                                ),
                                series_id=definition.series_id,
                                station_id=station,
                                product_id=product,
                                window=SeriesWindow(start=hist_start, end=hist_end, axis=window.axis),
                                facts_ids=(fact.facts_id,),
                                status=OutcomeStatus.SUCCESS if has_hist else OutcomeStatus.EMPTY,
                                retrieved_at=retrieved,
                                coverage="interval",
                            )
                        )
                    tail_start = max(ov_start, stable_end + _ONE_US)
                    tail_end = ov_end
                    if tail_start <= tail_end:
                        tail_keys = _observation_keys_in_window(
                            decoded.times, facts_id=fact.facts_id, start=tail_start, end=tail_end
                        )
                        if tail_keys:
                            outcomes.append(
                                RetrievalOutcome(
                                    outcome_id=stable_id(
                                        payload.acquisition_id, definition.series_id, fact.facts_id, "ew-recent-tail"
                                    ),
                                    series_id=definition.series_id,
                                    station_id=station,
                                    product_id=product,
                                    window=SeriesWindow(start=tail_start, end=tail_end, axis=window.axis),
                                    facts_ids=(fact.facts_id,),
                                    status=OutcomeStatus.SUCCESS,
                                    retrieved_at=retrieved,
                                    coverage="observations",
                                    observation_keys=tail_keys,
                                )
                            )
                        else:
                            _append_unresolved(
                                outcomes,
                                acquisition_id=payload.acquisition_id,
                                series_id=definition.series_id,
                                facts_id=fact.facts_id,
                                station=station,
                                product=product,
                                axis=window.axis,
                                start=tail_start,
                                end=tail_end,
                                suffix="ew-recent-tail-gap",
                                reason="No 15-minute observations returned inside the recent mutating tail interval",
                                retrieved=retrieved,
                            )
                else:
                    ov_keys = _observation_keys_in_window(
                        decoded.times, facts_id=fact.facts_id, start=ov_start, end=ov_end
                    )
                    if ov_keys:
                        outcomes.append(
                            RetrievalOutcome(
                                outcome_id=stable_id(
                                    payload.acquisition_id, definition.series_id, fact.facts_id, "ew-rolling"
                                ),
                                series_id=definition.series_id,
                                station_id=station,
                                product_id=product,
                                window=SeriesWindow(start=ov_start, end=ov_end, axis=window.axis),
                                facts_ids=(fact.facts_id,),
                                status=OutcomeStatus.SUCCESS,
                                retrieved_at=retrieved,
                                coverage="observations",
                                observation_keys=ov_keys,
                            )
                        )
                    else:
                        _append_unresolved(
                            outcomes,
                            acquisition_id=payload.acquisition_id,
                            series_id=definition.series_id,
                            facts_id=fact.facts_id,
                            station=station,
                            product=product,
                            axis=window.axis,
                            start=ov_start,
                            end=ov_end,
                            suffix="ew-rolling-gap",
                            reason="No 15-minute Wasserportal Berlin observations fell inside the requested window",
                            retrieved=retrieved,
                        )

                if window.end > ov_end:
                    _append_unresolved(
                        outcomes,
                        acquisition_id=payload.acquisition_id,
                        series_id=definition.series_id,
                        facts_id=fact.facts_id,
                        station=station,
                        product=product,
                        axis=window.axis,
                        start=ov_end + _ONE_US,
                        end=window.end,
                        suffix="ew-post-gap",
                        reason=(
                            f"Requested end {window.end.isoformat()} extends past published 15-minute "
                            f"Wasserportal Berlin coverage at {obs_end.isoformat()}"
                        ),
                        retrieved=retrieved,
                    )
    else:
        hist_start = window.start
        hist_end = min(window.end, stable_end) if stable_end is not None else window.end
        if hist_start <= hist_end:
            if spec.sreihe == "mw":
                check_start = datetime.combine(hist_start.date().replace(day=1), time.min)
            else:
                check_start = datetime.combine(hist_start.date(), time.min)
            check_end = datetime.combine(hist_end.date(), time.max)
            has_hist = any(check_start <= ts <= check_end for ts in decoded.times)
            hist_status = OutcomeStatus.SUCCESS if has_hist else OutcomeStatus.EMPTY
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(
                        payload.acquisition_id, definition.series_id, fact.facts_id, f"historical-{hist_status.value}"
                    ),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=product,
                    window=SeriesWindow(start=hist_start, end=hist_end, axis=window.axis),
                    facts_ids=(fact.facts_id,),
                    status=hist_status,
                    retrieved_at=retrieved,
                    coverage="interval",
                )
            )

        if stable_end is not None and window.end > stable_end:
            tail_start = max(window.start, stable_end + _ONE_US)
            tail_end = window.end
            tail_keys = _observation_keys_in_window(
                decoded.times, facts_id=fact.facts_id, start=tail_start, end=tail_end
            )
            if tail_keys:
                obs_tail_max_day = max(ts.date() for _, ts, _ in tail_keys)
                obs_tail_end = min(tail_end, datetime.combine(obs_tail_max_day, time.max))
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            payload.acquisition_id, definition.series_id, fact.facts_id, "recent-tail"
                        ),
                        series_id=definition.series_id,
                        station_id=station,
                        product_id=product,
                        window=SeriesWindow(start=tail_start, end=obs_tail_end, axis=window.axis),
                        facts_ids=(fact.facts_id,),
                        status=OutcomeStatus.SUCCESS,
                        retrieved_at=retrieved,
                        coverage="observations",
                        observation_keys=tail_keys,
                    )
                )
                if tail_end > obs_tail_end:
                    _append_unresolved(
                        outcomes,
                        acquisition_id=payload.acquisition_id,
                        series_id=definition.series_id,
                        facts_id=fact.facts_id,
                        station=station,
                        product=product,
                        axis=window.axis,
                        start=obs_tail_end + _ONE_US,
                        end=tail_end,
                        suffix="recent-tail-post-gap",
                        reason=(
                            f"Requested end {tail_end.isoformat()} extends past published Wasserportal Berlin "
                            f"coverage at {obs_tail_end.isoformat()}"
                        ),
                        retrieved=retrieved,
                    )
            else:
                _append_unresolved(
                    outcomes,
                    acquisition_id=payload.acquisition_id,
                    series_id=definition.series_id,
                    facts_id=fact.facts_id,
                    station=station,
                    product=product,
                    axis=window.axis,
                    start=tail_start,
                    end=tail_end,
                    suffix="recent-tail-gap",
                    reason="No observations returned inside the recent mutating or future tail interval",
                    retrieved=retrieved,
                )

    positive = [o for o in outcomes if o.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)]
    if positive:
        inv_window = SeriesWindow(
            start=min(o.window.start for o in positive),
            end=max(o.window.end for o in positive),
            axis=window.axis,
        )
        inventory = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, definition.series_id, "inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.COMPLETE,
            access=str(product),
            origin="response",
            acquired_at=retrieved,
            window=inv_window,
            evidence=(evidence,),
        )
    else:
        inventory = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, definition.series_id, "incomplete-inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.INCOMPLETE,
            access=str(product),
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason="No positive coverage interval established inside the requested window",
        )
    return ParsedSeries(
        rows_df,
        (definition,),
        (inventory,),
        tuple(outcomes),
        annotations=annotations,
    )


def _validated_route(product: ProductId, provider_config: ProviderConfig) -> DeBerlinRoute:
    product_cfg = provider_config.products.get(product)
    if product_cfg is None:
        raise FatalContractError(f"{PROVIDER_ID} product is absent from provider config: {product!r}")
    route = product_cfg.coordinates.value
    if not isinstance(route, DeBerlinRoute):
        raise FatalContractError(f"{PROVIDER_ID} product has invalid source coordinates: {product!r}")
    return route


def _station_pnp(station_id: str) -> float | None:
    meta = station_routing_metadata().get(station_id)
    if meta is None:
        raise FatalContractError(f"{PROVIDER_ID} unknown station_id in parser payload: {station_id!r}")
    return meta.pegelnullpunkt_m


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Parse one single-consumer Wasserportal Berlin CSV or WaterML XML payload."""
    if len(payload.station_products) != 1:
        raise FatalContractError(f"{PROVIDER_ID} single-consumer parse requires exactly one station and product")
    station, product = payload.station_products[0]
    route = _validated_route(product, provider_config)
    pnp = _station_pnp(station)
    window = _series_window(payload)
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None

    try:
        if route.smode == "x":
            decoded = _decode_waterml_stage(
                payload.content,
                station_id=station,
                sreihe=route.sreihe,
                pegelnullpunkt_m=pnp,
            )
        else:
            decoded_map = _decode_csv_group(
                payload.content,
                station_id=station,
                quantity=route.quantity,
                sreihe=route.sreihe,
                pegelnullpunkt_m=pnp,
            )
            decoded = decoded_map[route.statistic]
    except UnsupportedSourceStructureError as exc:
        return _failed_parsed(payload, station, product, window, retrieved, str(exc))

    return _build_parsed_series(payload, station=station, product=product, decoded=decoded)


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    provider_config: ProviderConfig,
) -> dict[tuple[str, ProductId], ParsedSeries]:
    """Decode one shared multi-column Wasserportal Berlin CSV once into independent per-product results."""
    if not pair_payloads:
        raise FatalContractError(f"{PROVIDER_ID} group parse requires at least one pair payload")
    stations = {station for station, _ in pair_payloads}
    if len(stations) != 1:
        raise FatalContractError(f"{PROVIDER_ID} group parse requires a single station, got {sorted(stations)!r}")
    station = next(iter(stations))
    pnp = _station_pnp(station)

    routes = {pair: _validated_route(pair[1], provider_config) for pair in pair_payloads}
    shared_keys = {(r.quantity, r.sreihe, r.smode) for r in routes.values()}
    if len(shared_keys) != 1:
        raise FatalContractError(f"{PROVIDER_ID} group parse received heterogeneous routes: {shared_keys!r}")
    quantity, sreihe, smode = next(iter(shared_keys))
    if smode != "c":
        raise FatalContractError(
            f"{PROVIDER_ID} group parse only applies to multi-column CSV routes, got smode={smode!r}"
        )

    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    try:
        decoded_map = _decode_csv_group(
            payload.content,
            station_id=station,
            quantity=quantity,
            sreihe=sreihe,
            pegelnullpunkt_m=pnp,
        )
    except UnsupportedSourceStructureError as exc:
        reason = str(exc)
        return {
            pair: _failed_parsed(pair_payload, pair[0], pair[1], _series_window(pair_payload), retrieved, reason)
            for pair, pair_payload in pair_payloads.items()
        }

    try:
        return {
            pair: _build_parsed_series(
                pair_payload,
                station=pair[0],
                product=pair[1],
                decoded=decoded_map[routes[pair].statistic],
            )
            for pair, pair_payload in pair_payloads.items()
        }
    finally:
        decoded_map.clear()
