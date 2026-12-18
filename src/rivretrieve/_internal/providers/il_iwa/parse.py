"""Columnar CKAN DataStore parser and ``package_show`` resolver for Israel Water Authority (``il_iwa``)."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import cast

from rivretrieve._internal.engine import Payload, ProviderConfig
from rivretrieve._internal.issues import Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.providers.il_iwa.annotations import (
    IL_IWA_HIDROGRAPH_SCHEMA,
    IL_IWA_LEVEL_DISCHARGE_SCHEMA,
    IL_IWA_MAXDISCHARGE_SCHEMA,
)
from rivretrieve._internal.providers.il_iwa.config import (
    IlIwaPackageLookupCoordinates,
    IlIwaPackageName,
    IlIwaResourceRouteCoordinates,
)
from rivretrieve._internal.providers.il_iwa.series import (
    PROVIDER_ID,
    SPECS_BY_PRODUCT_ID,
    level_discharge_ld1_physical_facts,
    physical_facts,
    source_series_for_facts,
    validate_station_id,
)
from rivretrieve._internal.source_annotations import AnnotationBundle, ObservationAnnotationTable
from rivretrieve._internal.source_series import (
    ClippingAxis,
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    reuse_known_series,
    stable_id,
)

_LD_RANGE_RE = re.compile(r"(?<!\d)(\d{4})\s+עד\s+(\d{4})(?!\d)")
_LD_UNTIL_RE = re.compile(r"עד\s+(\d{4})(?!\d)")
_LD_FROM_RE = re.compile(r"(?<!\d)(\d{4})\s+ואילך")

_HG_RANGE_RE = re.compile(r"משנה\s+הידרולוגית\s+(\d{4})/(\d{4})\s+ועד\s+(\d{4})/(\d{4})")
_HG_UNTIL_RE = re.compile(r"עד\s+סוף\s+שנה\s+הידרולוגית\s+(\d{4})/(\d{4})")
_HG_FROM_RE = re.compile(r"משנה\s+הידרולוגית\s+(\d{4})/(\d{4})\s+ואילך")

_HY_RE = re.compile(r"^(\d{4})/(\d{4})$")

# Column constants across the three CKAN packages
LD_STATION_COL = "זיהוי תחנה הידרומטרית"
LD_DATE_COL = "תאריך"
LD_HY_COL = "שנה הידרולוגית"
LD_Q_STD_COL = "ספיקה יומית ממוצעת (מ''ק/שניה)"
LD_V_STD_COL = "נפח יומי (מ''ק)"
LD_Q_LD1_COL = "ספיקה יומית ממוצעת (מטר קוב/שניה)"
LD_V_LD1_COL = "נפח יומי (מטר קוב)"

HG_STATION_COL = "זיהוי תחנה"
HG_HY_COL = "שנה הידרולוגית"
HG_TS_COL = "זמן מדידת ספיקה"
HG_STAGE_COL = "רום המים (מ')"
HG_Q_COL = "ספיקה (מ''ק/שנייה)"
HG_DATA_TYPE_COL = "סוג נתון"
HG_FLOW_TYPE_COL = "סוג זרימה"
HG_RECORD_TYPE_COL = "סוג רשומה"

MX_STATION_COL = "זיהוי תחנה"
MX_HY_COL = "שנה הידרולוגית"
MX_VOL_COL = "נפח שנתי (מלמ''ק)"
MX_Q_COL = "ספיקה מקסימלית (מ''ק/שניה)"
MX_DATE_COL = "תאריך המדידה"
MX_TIME_COL = "שעת המדידה"
MX_STAGE_COL = "רום המים (מ')"
MX_NOTES_COL = "הערות"

_HG_REQUIRED_FIELDS = frozenset(
    {
        HG_STATION_COL,
        HG_HY_COL,
        HG_TS_COL,
        HG_STAGE_COL,
        HG_Q_COL,
        HG_DATA_TYPE_COL,
        HG_FLOW_TYPE_COL,
        HG_RECORD_TYPE_COL,
    }
)
_MX_REQUIRED_FIELDS = frozenset(
    {
        MX_STATION_COL,
        MX_HY_COL,
        MX_VOL_COL,
        MX_Q_COL,
        MX_DATE_COL,
        MX_TIME_COL,
        MX_STAGE_COL,
        MX_NOTES_COL,
    }
)


@dataclass(frozen=True, slots=True)
class DecodedCkanPage:
    """Validated CKAN DataStore page payload before per-consumer projection."""

    package_name: IlIwaPackageName
    records: list[dict[str, object]]
    total: int | None
    total_was_estimated: bool
    is_ld1_headers: bool


def _hy_start(year: int) -> datetime:
    return datetime(year, 10, 1, 0, 0, 0)


def _hy_end(end_year: int) -> datetime:
    return datetime(end_year, 9, 30, 23, 59, 59, 999999)


def _parse_ld_resource_period(name: str) -> tuple[datetime | None, datetime | None, bool]:
    m_range = _LD_RANGE_RE.search(name)
    if m_range is not None:
        y1, y2 = int(m_range.group(1)), int(m_range.group(2))
        if y1 >= y2:
            raise UnsupportedSourceStructureError(f"Invalid level_discharge period range in {name!r}")
        return _hy_start(y1), _hy_end(y2), True
    m_from = _LD_FROM_RE.search(name)
    if m_from is not None:
        return _hy_start(int(m_from.group(1))), None, False
    m_until = _LD_UNTIL_RE.search(name)
    if m_until is not None:
        return None, _hy_end(int(m_until.group(1))), True
    raise UnsupportedSourceStructureError(f"Unrecognized level_discharge resource period name: {name!r}")


def _parse_hg_resource_period(name: str) -> tuple[datetime | None, datetime | None, bool]:
    m_range = _HG_RANGE_RE.search(name)
    if m_range is not None:
        s1, s2, e1, e2 = (int(m_range.group(i)) for i in (1, 2, 3, 4))
        if s2 != s1 + 1 or e2 != e1 + 1 or s1 > e1:
            raise UnsupportedSourceStructureError(f"Invalid hidrograph hydrological-year range in {name!r}")
        return _hy_start(s1), _hy_end(e2), True
    m_from = _HG_FROM_RE.search(name)
    if m_from is not None:
        s1, s2 = int(m_from.group(1)), int(m_from.group(2))
        if s2 != s1 + 1:
            raise UnsupportedSourceStructureError(f"Invalid hidrograph open-ended hydrological year in {name!r}")
        return _hy_start(s1), None, False
    m_until = _HG_UNTIL_RE.search(name)
    if m_until is not None:
        e1, e2 = int(m_until.group(1)), int(m_until.group(2))
        if e2 != e1 + 1:
            raise UnsupportedSourceStructureError(f"Invalid hidrograph closing hydrological year in {name!r}")
        return None, _hy_end(e2), True
    raise UnsupportedSourceStructureError(f"Unrecognized hidrograph resource period name: {name!r}")


def parse_package_resources(
    package_name: IlIwaPackageName,
    raw_bytes: bytes,
) -> tuple[IlIwaResourceRouteCoordinates, ...]:
    """Resolve active CKAN DataStore resources and verified period bounds from ``package_show`` JSON."""
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UnsupportedSourceStructureError(f"Invalid UTF-8/JSON in il_iwa package_show ({package_name})") from exc
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise UnsupportedSourceStructureError(f"il_iwa package_show ({package_name}) did not return success=true")
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("resources"), list):
        raise UnsupportedSourceStructureError(f"il_iwa package_show ({package_name}) is missing result.resources")

    active: list[dict[str, object]] = [
        res for res in result["resources"] if isinstance(res, dict) and res.get("datastore_active") is True
    ]
    if not active:
        raise UnsupportedSourceStructureError(f"il_iwa package_show ({package_name}) has no active DataStore resources")

    if package_name == "maxdischarge_yearlyvolume":
        if len(active) != 1:
            raise UnsupportedSourceStructureError(
                f"Expected exactly 1 active DataStore resource in maxdischarge_yearlyvolume, got {len(active)}"
            )
        rid = active[0].get("id")
        if not isinstance(rid, str) or not rid.strip():
            raise UnsupportedSourceStructureError("maxdischarge_yearlyvolume resource is missing id")
        return (
            IlIwaResourceRouteCoordinates(
                package_name="maxdischarge_yearlyvolume",
                resource_id=rid.strip(),
                period_start=None,
                period_end=None,
                is_closed=False,
            ),
        )

    routes: list[IlIwaResourceRouteCoordinates] = []
    for res in active:
        rid = res.get("id")
        name = res.get("name")
        if not isinstance(rid, str) or not rid.strip() or not isinstance(name, str) or not name.strip():
            raise UnsupportedSourceStructureError(
                f"il_iwa package_show ({package_name}) resource is missing id or name"
            )
        if package_name == "level_discharge":
            p_start, p_end, closed = _parse_ld_resource_period(name)
        else:
            p_start, p_end, closed = _parse_hg_resource_period(name)
        routes.append(
            IlIwaResourceRouteCoordinates(
                package_name=package_name,
                resource_id=rid.strip(),
                period_start=p_start,
                period_end=p_end,
                is_closed=closed,
            )
        )
    routes.sort(key=lambda item: (item.period_start or datetime.min, item.period_end or datetime.max, item.resource_id))
    return tuple(routes)


def decode_ckan_page(raw_bytes: bytes, package_name: IlIwaPackageName) -> DecodedCkanPage:
    """Decode and schema-validate one CKAN ``datastore_search`` JSON response."""
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UnsupportedSourceStructureError(
            f"Invalid UTF-8/JSON in il_iwa datastore_search ({package_name})"
        ) from exc
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise UnsupportedSourceStructureError(f"il_iwa datastore_search ({package_name}) did not return success=true")
    result = payload.get("result")
    if not isinstance(result, dict):
        raise UnsupportedSourceStructureError(f"il_iwa datastore_search ({package_name}) is missing result object")
    raw_fields = result.get("fields")
    raw_records = result.get("records")
    if not isinstance(raw_fields, list) or not isinstance(raw_records, list):
        raise UnsupportedSourceStructureError(
            f"il_iwa datastore_search ({package_name}) is missing result.fields or result.records"
        )
    field_ids = {str(item["id"]) for item in raw_fields if isinstance(item, dict) and isinstance(item.get("id"), str)}

    is_ld1 = False
    if package_name == "level_discharge":
        base_ok = {LD_STATION_COL, LD_DATE_COL, LD_HY_COL}.issubset(field_ids)
        std_ok = {LD_Q_STD_COL, LD_V_STD_COL}.issubset(field_ids)
        ld1_ok = {LD_Q_LD1_COL, LD_V_LD1_COL}.issubset(field_ids)
        if not base_ok or (not std_ok and not ld1_ok):
            raise UnsupportedSourceStructureError(
                f"il_iwa level_discharge response is missing required columns; observed fields={sorted(field_ids)!r}"
            )
        is_ld1 = ld1_ok and not std_ok
    elif package_name == "hidrograph":
        if not _HG_REQUIRED_FIELDS.issubset(field_ids):
            missing = sorted(_HG_REQUIRED_FIELDS - field_ids)
            raise UnsupportedSourceStructureError(
                f"il_iwa hidrograph response is missing required columns: {missing!r}"
            )
    elif package_name == "maxdischarge_yearlyvolume":
        if not _MX_REQUIRED_FIELDS.issubset(field_ids):
            missing = sorted(_MX_REQUIRED_FIELDS - field_ids)
            raise UnsupportedSourceStructureError(
                f"il_iwa maxdischarge_yearlyvolume response is missing required columns: {missing!r}"
            )

    raw_total = result.get("total")
    total: int | None
    if raw_total is None:
        total = None
    elif isinstance(raw_total, int) and not isinstance(raw_total, bool) and raw_total >= 0:
        total = raw_total
    else:
        raise UnsupportedSourceStructureError(
            f"il_iwa datastore_search ({package_name}) has invalid total: {raw_total!r}"
        )

    records: list[dict[str, object]] = []
    for rec in raw_records:
        if not isinstance(rec, dict):
            raise UnsupportedSourceStructureError(
                f"il_iwa datastore_search ({package_name}) contains non-object record: {type(rec).__name__}"
            )
        records.append(cast("dict[str, object]", rec))
    return DecodedCkanPage(
        package_name=package_name,
        records=records,
        total=total,
        total_was_estimated=bool(result.get("total_was_estimated", False)),
        is_ld1_headers=is_ld1,
    )


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _optional_float(value: object, *, label: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise UnsupportedSourceStructureError(f"il_iwa field {label!r} cannot be boolean: {value!r}")
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            parsed = float(stripped)
        except ValueError as exc:
            raise UnsupportedSourceStructureError(f"il_iwa field {label!r} is not numeric: {value!r}") from exc
    elif isinstance(value, (int, float)):
        parsed = float(value)
    else:
        raise UnsupportedSourceStructureError(f"il_iwa field {label!r} has invalid type: {value!r}")
    if not math.isfinite(parsed):
        raise UnsupportedSourceStructureError(f"il_iwa field {label!r} is non-finite: {value!r}")
    return parsed


def _parse_station_value(raw: object) -> str:
    if raw is None or isinstance(raw, bool):
        raise UnsupportedSourceStructureError(f"il_iwa record has invalid station id: {raw!r}")
    if isinstance(raw, int):
        if raw <= 0:
            raise UnsupportedSourceStructureError(f"il_iwa record has non-positive station id: {raw!r}")
        return str(raw)
    try:
        return validate_station_id(str(raw))
    except Exception as exc:
        raise UnsupportedSourceStructureError(f"il_iwa record has invalid station id: {raw!r}") from exc


def _parse_dmy_date(raw: object) -> datetime:
    text = _optional_str(raw)
    if text is None:
        raise UnsupportedSourceStructureError("il_iwa level_discharge record is missing תאריך")
    try:
        return datetime.strptime(text, "%d/%m/%Y")
    except ValueError as exc:
        raise UnsupportedSourceStructureError(f"il_iwa level_discharge has unparseable תאריך: {text!r}") from exc


def _parse_dmy_hms(raw: object) -> datetime:
    text = _optional_str(raw)
    if text is None:
        raise UnsupportedSourceStructureError("il_iwa hidrograph record is missing זמן מדידת ספיקה")
    try:
        return datetime.strptime(text, "%d/%m/%Y %H:%M:%S")
    except ValueError as exc:
        raise UnsupportedSourceStructureError(f"il_iwa hidrograph has unparseable timestamp: {text!r}") from exc


def _parse_hy_anchor(raw: object) -> tuple[str, datetime]:
    text = _optional_str(raw)
    if text is None:
        raise UnsupportedSourceStructureError("il_iwa maxdischarge record is missing שנה הידרולוגית")
    match = _HY_RE.fullmatch(text)
    if match is None:
        raise UnsupportedSourceStructureError(f"il_iwa maxdischarge has invalid שנה הידרולוגית: {text!r}")
    y1, y2 = int(match.group(1)), int(match.group(2))
    if y2 != y1 + 1:
        raise UnsupportedSourceStructureError(f"il_iwa maxdischarge has non-consecutive שנה הידרולוגית: {text!r}")
    return text, datetime(y1, 10, 1, 0, 0, 0)


def clamped_resource_window(
    requested: SeriesWindow,
    route: IlIwaResourceRouteCoordinates,
) -> SeriesWindow:
    """Clamp ``requested`` to ``route``'s closed or open-ended hydrological-year span."""
    start = max(requested.start, route.period_start) if route.period_start is not None else requested.start
    end = min(requested.end, route.period_end) if route.period_end is not None else requested.end
    if start > end:
        return requested
    return SeriesWindow(start=start, end=end, axis=requested.axis)


def failed_parsed_series(
    *,
    station: str,
    product: ProductId,
    scope: SeriesScope,
    window: SeriesWindow,
    acquisition_id: str,
    retrieved_at: datetime | None,
    calls: tuple[str, ...],
    reason: str,
    code: str = "source.unsupported_structure",
) -> ParsedSeries:
    """Build a failed ``ParsedSeries`` isolated to one ``(station, product)`` pair."""
    issue = Issue(
        severity="error",
        code=code,
        message=reason,
        provider_id=ProviderId(PROVIDER_ID),
        details={"station_id": station, "product_id": str(product)},
    )
    inv = InventorySnapshot(
        snapshot_id=stable_id("il-iwa-fail-inv", station, str(product), acquisition_id, window.model_dump_json()),
        scope=scope,
        members=(),
        completeness=InventoryCompleteness.UNRESOLVED,
        access="il_iwa CKAN DataStore",
        origin="response",
        acquired_at=retrieved_at,
        window=window,
        evidence=("il_iwa CKAN response",),
        reason=reason,
    )
    outcome = RetrievalOutcome(
        outcome_id=stable_id("il-iwa-fail-out", station, str(product), acquisition_id, window.model_dump_json()),
        series_id=None,
        station_id=station,
        product_id=str(product),
        window=window,
        status=OutcomeStatus.FAILED,
        reason=reason,
        retrieved_at=retrieved_at,
        calls=calls,
    )
    return ParsedSeries(
        rows=build_rows_frame(
            station_id=station,
            product_id=str(product),
            times=(),
            values=(),
            time_zone="unknown",
            series_id="",
            facts_id="",
            source_unit=None,
        ),
        series=(),
        inventories=(inv,),
        outcomes=(outcome,),
        issues=(issue,),
    )


def _payload_window(payload: Payload) -> SeriesWindow:
    return SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        axis=payload.acquisition_axis,
    )


def _payload_scope(payload: Payload, station: str, product: ProductId) -> SeriesScope:
    if payload.scope is not None:
        return payload.scope
    return SeriesScope(provider_ids=(PROVIDER_ID,), station_ids=(station,), product_ids=(str(product),))


def resolve_package_lookup(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
) -> tuple[object, Mapping[tuple[str, ProductId], ParsedSeries]]:
    """Resolve ``package_show`` JSON for a ``PlannedLookup``, failing closed on invalid structure."""
    del config
    coords = payload.source_coordinates.value
    if not isinstance(coords, IlIwaPackageLookupCoordinates):
        reason = f"Unexpected il_iwa lookup coordinates: {coords!r}"
        return None, {
            pair: failed_parsed_series(
                station=pair[0],
                product=pair[1],
                scope=_payload_scope(pair_payload, pair[0], pair[1]),
                window=_payload_window(pair_payload),
                acquisition_id=pair_payload.acquisition_id,
                retrieved_at=pair_payload.origin.retrieved_at
                if isinstance(pair_payload.origin.retrieved_at, datetime)
                else None,
                calls=(pair_payload.acquisition_id,),
                reason=reason,
            )
            for pair, pair_payload in pair_payloads.items()
        }
    try:
        routes = parse_package_resources(coords.package_name, payload.content)
    except UnsupportedSourceStructureError as exc:
        reason = str(exc)
        return None, {
            pair: failed_parsed_series(
                station=pair[0],
                product=pair[1],
                scope=_payload_scope(pair_payload, pair[0], pair[1]),
                window=_payload_window(pair_payload),
                acquisition_id=pair_payload.acquisition_id,
                retrieved_at=pair_payload.origin.retrieved_at
                if isinstance(pair_payload.origin.retrieved_at, datetime)
                else None,
                calls=(pair_payload.acquisition_id,),
                reason=reason,
            )
            for pair, pair_payload in pair_payloads.items()
        }
    return routes, {pair: empty_intermediate_parsed_series(pair[0], pair[1]) for pair in pair_payloads}


def _facts_for_product(product_id: str, *, is_ld1_headers: bool) -> PhysicalFacts:
    if product_id == "level_discharge_daily_discharge" and is_ld1_headers:
        return level_discharge_ld1_physical_facts()
    return physical_facts(SPECS_BY_PRODUCT_ID[product_id])


def build_parsed_series_from_records(
    *,
    station: str,
    product: ProductId,
    scope: SeriesScope,
    known_series: tuple[SourceSeries, ...],
    requested_window: SeriesWindow,
    route: IlIwaResourceRouteCoordinates,
    records: Sequence[dict[str, object]],
    is_ld1_headers: bool,
    acquisition_id: str,
    retrieved_at: datetime | None,
    calls: tuple[str, ...],
) -> ParsedSeries:
    """Build columnar ``ParsedSeries`` with unmeasured annotation slots and hybrid coverage."""
    product_id = str(product)
    eff_window = clamped_resource_window(requested_window, route)
    base_facts = _facts_for_product(product_id, is_ld1_headers=is_ld1_headers)
    raw_series = source_series_for_facts(station, product_id, base_facts, origin="response")
    series = reuse_known_series(raw_series, known_series)
    active_facts = series.facts[0]
    src_unit = active_facts.source_unit.value

    meas_times: list[datetime] = []
    meas_values: list[float] = []
    slot_times: list[datetime] = []
    slot_measured: list[bool] = []
    slot_indices: list[int | None] = []

    if route.package_name == "level_discharge":
        q_col = LD_Q_LD1_COL if is_ld1_headers else LD_Q_STD_COL
        v_col = LD_V_LD1_COL if is_ld1_headers else LD_V_STD_COL
        ann_vol: list[float | None] = []
        ann_hy: list[str | None] = []
        start_d, end_d = eff_window.start.date(), eff_window.end.date()
        for rec in records:
            if _parse_station_value(rec.get(LD_STATION_COL)) != station:
                continue
            dt = _parse_dmy_date(rec.get(LD_DATE_COL))
            if not (start_d <= dt.date() <= end_d):
                continue
            q_val = _optional_float(rec.get(q_col), label=q_col)
            v_val = _optional_float(rec.get(v_col), label=v_col)
            hy_val = _optional_str(rec.get(LD_HY_COL))
            slot_times.append(dt)
            ann_vol.append(v_val)
            ann_hy.append(hy_val)
            if q_val is not None:
                slot_indices.append(len(meas_times))
                slot_measured.append(True)
                meas_times.append(dt)
                meas_values.append(q_val)
            else:
                slot_indices.append(None)
                slot_measured.append(False)
        ann_table = ObservationAnnotationTable.from_slot_rows(
            schema=IL_IWA_LEVEL_DISCHARGE_SCHEMA,
            series_id=series.series_id,
            facts_id=active_facts.facts_id,
            station_id=station,
            product_id=product_id,
            times=slot_times,
            time_zone="unknown",
            measured=slot_measured,
            measurement_indices=slot_indices,
            columns={"daily_volume_m3": ann_vol, "hydrological_year": ann_hy},
        )
        schema_id = IL_IWA_LEVEL_DISCHARGE_SCHEMA.schema_id
    elif route.package_name == "hidrograph":
        val_col = HG_Q_COL if product_id == "hidrograph_event_discharge" else HG_STAGE_COL
        ann_dt: list[str | None] = []
        ann_ft: list[str | None] = []
        ann_rt: list[str | None] = []
        ann_hy = []
        for rec in records:
            if _parse_station_value(rec.get(HG_STATION_COL)) != station:
                continue
            ts = _parse_dmy_hms(rec.get(HG_TS_COL))
            if not (eff_window.start <= ts <= eff_window.end):
                continue
            val = _optional_float(rec.get(val_col), label=val_col)
            slot_times.append(ts)
            ann_dt.append(_optional_str(rec.get(HG_DATA_TYPE_COL)))
            ann_ft.append(_optional_str(rec.get(HG_FLOW_TYPE_COL)))
            ann_rt.append(_optional_str(rec.get(HG_RECORD_TYPE_COL)))
            ann_hy.append(_optional_str(rec.get(HG_HY_COL)))
            if val is not None:
                slot_indices.append(len(meas_times))
                slot_measured.append(True)
                meas_times.append(ts)
                meas_values.append(val)
            else:
                slot_indices.append(None)
                slot_measured.append(False)
        ann_table = ObservationAnnotationTable.from_slot_rows(
            schema=IL_IWA_HIDROGRAPH_SCHEMA,
            series_id=series.series_id,
            facts_id=active_facts.facts_id,
            station_id=station,
            product_id=product_id,
            times=slot_times,
            time_zone="unknown",
            measured=slot_measured,
            measurement_indices=slot_indices,
            columns={
                "data_type": ann_dt,
                "flow_type": ann_ft,
                "record_type": ann_rt,
                "hydrological_year": ann_hy,
            },
        )
        schema_id = IL_IWA_HIDROGRAPH_SCHEMA.schema_id
    else:
        val_col = MX_Q_COL if product_id == "maxdischarge_annual_peak_discharge" else MX_STAGE_COL
        ann_hy = []
        ann_pdate: list[str | None] = []
        ann_ptime: list[str | None] = []
        ann_avol: list[float | None] = []
        ann_notes: list[str | None] = []
        for rec in records:
            if _parse_station_value(rec.get(MX_STATION_COL)) != station:
                continue
            hy_str, anchor = _parse_hy_anchor(rec.get(MX_HY_COL))
            if not (eff_window.start <= anchor <= eff_window.end):
                continue
            val = _optional_float(rec.get(val_col), label=val_col)
            avol = _optional_float(rec.get(MX_VOL_COL), label=MX_VOL_COL)
            slot_times.append(anchor)
            ann_hy.append(hy_str)
            ann_pdate.append(_optional_str(rec.get(MX_DATE_COL)))
            ann_ptime.append(_optional_str(rec.get(MX_TIME_COL)))
            ann_avol.append(avol)
            ann_notes.append(_optional_str(rec.get(MX_NOTES_COL)))
            if val is not None:
                slot_indices.append(len(meas_times))
                slot_measured.append(True)
                meas_times.append(anchor)
                meas_values.append(val)
            else:
                slot_indices.append(None)
                slot_measured.append(False)
        ann_table = ObservationAnnotationTable.from_slot_rows(
            schema=IL_IWA_MAXDISCHARGE_SCHEMA,
            series_id=series.series_id,
            facts_id=active_facts.facts_id,
            station_id=station,
            product_id=product_id,
            times=slot_times,
            time_zone="unknown",
            measured=slot_measured,
            measurement_indices=slot_indices,
            columns={
                "hydrological_year": ann_hy,
                "peak_date": ann_pdate,
                "peak_time": ann_ptime,
                "annual_volume_mcm": ann_avol,
                "notes": ann_notes,
            },
        )
        schema_id = IL_IWA_MAXDISCHARGE_SCHEMA.schema_id

    rows = build_rows_frame(
        station_id=station,
        product_id=product_id,
        times=meas_times,
        values=meas_values,
        time_zone="unknown",
        series_id=series.series_id,
        facts_id=active_facts.facts_id,
        source_unit=src_unit,
    )
    annotations = (
        AnnotationBundle(observation_tables={schema_id: ann_table})
        if ann_table.row_count > 0
        else AnnotationBundle.empty()
    )

    matching_facts = tuple(f.facts_id for f in series.facts if scope.matches_facts(f))
    matched = scope.matches(series) and bool(matching_facts)

    if route.is_closed:
        completeness = InventoryCompleteness.COMPLETE
        inv_reason = None
    else:
        completeness = InventoryCompleteness.INCOMPLETE
        inv_reason = f"Open-ended il_iwa CKAN resource {route.resource_id} does not establish future interval coverage"

    inv = InventorySnapshot(
        snapshot_id=stable_id(
            "il-iwa-inv",
            series.series_id if matched else f"unmatched:{station}:{product_id}",
            route.resource_id,
            eff_window.model_dump_json(),
            acquisition_id,
            *calls,
        ),
        scope=scope,
        members=(series.series_id,) if matched else (),
        member_facts=((series.series_id, matching_facts),) if matched else (),
        completeness=completeness,
        access=f"il_iwa CKAN DataStore ({route.package_name})",
        origin="response",
        acquired_at=retrieved_at,
        window=eff_window,
        evidence=(f"il_iwa CKAN resource {route.resource_id}",),
        reason=inv_reason,
    )

    if not matched:
        return ParsedSeries(
            rows=build_rows_frame(
                station_id=station,
                product_id=product_id,
                times=(),
                values=(),
                time_zone="unknown",
                series_id="",
                facts_id="",
                source_unit=None,
            ),
            series=(),
            inventories=(inv,),
            outcomes=(),
            annotations=AnnotationBundle.empty(),
        )

    outcomes: list[RetrievalOutcome] = []
    if route.is_closed:
        status = OutcomeStatus.SUCCESS if meas_times else OutcomeStatus.EMPTY
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(
                    "il-iwa-out",
                    series.series_id,
                    route.resource_id,
                    eff_window.model_dump_json(),
                    status.value,
                    acquisition_id,
                    *calls,
                ),
                series_id=series.series_id,
                station_id=station,
                product_id=product_id,
                window=eff_window,
                status=status,
                facts_ids=matching_facts,
                retrieved_at=retrieved_at,
                calls=calls,
                coverage="interval",
            )
        )
    elif slot_times:
        first_slot = min(slot_times)
        last_slot = max(slot_times)
        if active_facts.clipping_axis is ClippingAxis.CALENDAR_DATE:
            covered_start = max(eff_window.start, datetime.combine(first_slot.date(), time.min))
            covered_end = min(eff_window.end, datetime.combine(last_slot.date(), time.max))
        else:
            covered_start = max(eff_window.start, first_slot)
            covered_end = min(eff_window.end, last_slot)
        covered_window = SeriesWindow(start=covered_start, end=covered_end, axis=eff_window.axis)
        status = OutcomeStatus.SUCCESS if meas_times else OutcomeStatus.EMPTY
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(
                    "il-iwa-out",
                    series.series_id,
                    route.resource_id,
                    covered_window.model_dump_json(),
                    status.value,
                    acquisition_id,
                    *calls,
                ),
                series_id=series.series_id,
                station_id=station,
                product_id=product_id,
                window=covered_window,
                status=status,
                facts_ids=matching_facts,
                retrieved_at=retrieved_at,
                calls=calls,
                coverage="interval",
            )
        )
        if eff_window.start < covered_start:
            pre_window = SeriesWindow(
                start=eff_window.start,
                end=covered_start - timedelta(microseconds=1),
                axis=eff_window.axis,
            )
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(
                        "il-iwa-out",
                        series.series_id,
                        route.resource_id,
                        pre_window.model_dump_json(),
                        "pre-unresolved",
                        acquisition_id,
                        *calls,
                    ),
                    series_id=series.series_id,
                    station_id=station,
                    product_id=product_id,
                    window=pre_window,
                    status=OutcomeStatus.UNRESOLVED,
                    reason=(
                        f"Requested window precedes first published slot in open-ended "
                        f"il_iwa CKAN resource {route.resource_id}"
                    ),
                    facts_ids=matching_facts,
                    retrieved_at=retrieved_at,
                    calls=calls,
                )
            )
        if covered_end < eff_window.end:
            post_window = SeriesWindow(
                start=covered_end + timedelta(microseconds=1),
                end=eff_window.end,
                axis=eff_window.axis,
            )
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(
                        "il-iwa-out",
                        series.series_id,
                        route.resource_id,
                        post_window.model_dump_json(),
                        "post-unresolved",
                        acquisition_id,
                        *calls,
                    ),
                    series_id=series.series_id,
                    station_id=station,
                    product_id=product_id,
                    window=post_window,
                    status=OutcomeStatus.UNRESOLVED,
                    reason=(
                        f"Requested window extends beyond latest published slot in open-ended "
                        f"il_iwa CKAN resource {route.resource_id}"
                    ),
                    facts_ids=matching_facts,
                    retrieved_at=retrieved_at,
                    calls=calls,
                )
            )
    else:
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(
                    "il-iwa-out",
                    series.series_id,
                    route.resource_id,
                    eff_window.model_dump_json(),
                    OutcomeStatus.UNRESOLVED.value,
                    acquisition_id,
                    *calls,
                ),
                series_id=series.series_id,
                station_id=station,
                product_id=product_id,
                window=eff_window,
                status=OutcomeStatus.UNRESOLVED,
                reason=f"Open-ended il_iwa CKAN resource {route.resource_id} returned no rows in requested window",
                facts_ids=matching_facts,
                retrieved_at=retrieved_at,
                calls=calls,
            )
        )

    return ParsedSeries(
        rows=rows,
        series=(series,),
        inventories=(inv,),
        outcomes=tuple(outcomes),
        annotations=annotations,
    )


def empty_intermediate_parsed_series(station: str, product: ProductId) -> ParsedSeries:
    """Emit an empty ``ParsedSeries`` on intermediate paginated pages so ``page_interpreted`` stays true."""
    return ParsedSeries(
        rows=build_rows_frame(
            station_id=station,
            product_id=str(product),
            times=(),
            values=(),
            time_zone="unknown",
            series_id="",
            facts_id="",
            source_unit=None,
        ),
        series=(),
        inventories=(),
        outcomes=(),
        annotations=AnnotationBundle.empty(),
    )


def _extract_route(payload: Payload) -> IlIwaResourceRouteCoordinates:
    coords = payload.source_coordinates.value
    if isinstance(coords, IlIwaResourceRouteCoordinates):
        return coords
    raise UnsupportedSourceStructureError(f"Unexpected il_iwa observation payload coordinates: {coords!r}")


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
) -> Mapping[tuple[str, ProductId], ParsedSeries]:
    """Decode one CKAN ``datastore_search`` response once for all co-requested ``(station, product)`` pairs."""
    del config
    retrieved_at = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    calls = (payload.acquisition_id,)
    route: IlIwaResourceRouteCoordinates | None = None
    try:
        route = _extract_route(payload)
        decoded = decode_ckan_page(payload.content, route.package_name)
    except UnsupportedSourceStructureError as exc:
        reason = str(exc)
        return {
            pair: failed_parsed_series(
                station=pair[0],
                product=pair[1],
                scope=_payload_scope(pp, pair[0], pair[1]),
                window=clamped_resource_window(_payload_window(pp), route)
                if route is not None
                else _payload_window(pp),
                acquisition_id=pp.acquisition_id,
                retrieved_at=retrieved_at,
                calls=(pp.acquisition_id,),
                reason=reason,
            )
            for pair, pp in pair_payloads.items()
        }

    results: dict[tuple[str, ProductId], ParsedSeries] = {}
    for pair, pp in pair_payloads.items():
        station, product = pair
        req_window = _payload_window(pp)
        scope = _payload_scope(pp, station, product)
        try:
            results[pair] = build_parsed_series_from_records(
                station=station,
                product=product,
                scope=scope,
                known_series=pp.known_series,
                requested_window=req_window,
                route=route,
                records=decoded.records,
                is_ld1_headers=decoded.is_ld1_headers,
                acquisition_id=pp.acquisition_id,
                retrieved_at=retrieved_at,
                calls=calls,
            )
        except UnsupportedSourceStructureError as exc:
            results[pair] = failed_parsed_series(
                station=station,
                product=product,
                scope=scope,
                window=clamped_resource_window(req_window, route),
                acquisition_id=pp.acquisition_id,
                retrieved_at=retrieved_at,
                calls=calls,
                reason=str(exc),
            )
    return results


def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
    """Parse one single-pair ``il_iwa`` CKAN ``datastore_search`` payload."""
    if len(payload.station_products) != 1:
        raise UnsupportedSourceStructureError(
            f"il_iwa single-pair parse expected 1 station-product, got {len(payload.station_products)}"
        )
    pair = payload.station_products[0]
    return parse_group(payload, {pair: payload}, config)[pair]


__all__ = [
    "DecodedCkanPage",
    "HG_STATION_COL",
    "LD_HY_COL",
    "LD_STATION_COL",
    "MX_STATION_COL",
    "build_parsed_series_from_records",
    "clamped_resource_window",
    "decode_ckan_page",
    "empty_intermediate_parsed_series",
    "failed_parsed_series",
    "parse",
    "parse_group",
    "parse_package_resources",
    "resolve_package_lookup",
]
