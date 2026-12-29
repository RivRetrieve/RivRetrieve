"""Parse Italy (Piedmont) ARPA Piemonte MeteoIdro, realtime GeoJSON, and FLORA payloads."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import isfinite
from types import MappingProxyType
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_annotations import (
    SERIES_STRUCTURAL_SCHEMA,
    AnnotationBundle,
    ObservationAnnotationTable,
    SeriesAnnotationTable,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    reuse_known_series,
    stable_id,
)

from .annotations import (
    IT_PIEMONTE_DAILY_OBSERVATION_SCHEMA,
    IT_PIEMONTE_FLORA_OBSERVATION_SCHEMA,
    IT_PIEMONTE_REALTIME_OBSERVATION_SCHEMA,
    IT_PIEMONTE_SERIES_SCHEMA,
)
from .plugin import PROVIDER_ID
from .series import (
    MONTH_FIELDS,
    SPECS_BY_PRODUCT_ID,
    ItPiemonteProductSpec,
    diversion_role_for,
    source_series,
    station_id_to_id9,
    validate_station_id,
)

_UTC_ZONE = "+00:00"
_UNKNOWN_ZONE = "unknown"
_ONE_US = timedelta(microseconds=1)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_RT_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
_YEAR_RE = re.compile(r"^\d{4}$")


@dataclass(frozen=True, slots=True)
class ItPiemonteStationCodeEntry:
    """Packaged runtime annotation metadata for one ``it_piemonte`` station."""

    station_code: str | None = None
    gauge_zero_m: float | None = None
    has_datum_shift_note: bool = False
    weir_backwater_note: str | None = None


def _retrieved_at(payload: Payload) -> datetime | None:
    return payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None


def _payload_window(payload: Payload) -> SeriesWindow:
    s = payload.fetch_window.start
    e = payload.fetch_window.end
    return SeriesWindow(
        start=datetime(s.year, s.month, s.day, s.hour, s.minute, s.second, s.microsecond),
        end=datetime(e.year, e.month, e.day, e.hour, e.minute, e.second, e.microsecond),
        axis=payload.acquisition_axis,
    )


def _optional_float(raw: object, *, label: str) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} must be numeric or null: {raw!r}")
    try:
        val = float(raw)
    except OverflowError as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} overflows Float64: {raw!r}") from exc
    if not isfinite(val):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} is non-finite: {raw!r}")
    return val


def _optional_str(raw: object, *, label: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} must be string or null: {raw!r}")
    return raw


def _decode_json_dict(body: bytes, *, label: str) -> dict[str, object]:
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} response is not valid UTF-8 JSON") from exc
    if not isinstance(doc, dict):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} response must be a JSON object")
    return doc


def decode_drf_page(body: bytes, *, label: str) -> tuple[list[dict[str, object]], str | None, int | None]:
    """Decode one Django REST Framework paginated envelope into ``(results, next_url, count)``."""
    doc = _decode_json_dict(body, label=label)
    results = doc.get("results")
    if not isinstance(results, list):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} response lacks 'results' list")
    for item in results:
        if not isinstance(item, dict):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} 'results' item must be a JSON object")
    next_raw = doc.get("next")
    if next_raw is not None and (not isinstance(next_raw, str) or not next_raw):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} 'next' must be a non-empty string or null")
    count_raw = doc.get("count")
    count: int | None = None
    if count_raw is not None:
        if type(count_raw) is not int or count_raw < 0:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} 'count' must be a non-negative integer")
        count = count_raw
    return cast("list[dict[str, object]]", results), next_raw, count


def decode_flora_page(body: bytes) -> tuple[list[dict[str, object]], bool]:
    """Decode one ArcGIS MapServer/2 JSON query response into ``(attributes_list, exceeded_limit)``."""
    doc = _decode_json_dict(body, label="FLORA")
    if "error" in doc and doc["error"] is not None:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} FLORA ArcGIS error response: {doc['error']!r}")
    features = doc.get("features")
    if not isinstance(features, list):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} FLORA response lacks 'features' list")
    attrs_list: list[dict[str, object]] = []
    for feat in features:
        if not isinstance(feat, dict):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} FLORA feature must be a JSON object")
        feat_map = cast("dict[str, object]", feat)
        attrs = feat_map.get("attributes")
        if not isinstance(attrs, dict):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} FLORA feature lacks 'attributes' object")
        attrs_list.append(cast("dict[str, object]", attrs))
    exceeded = bool(doc.get("exceededTransferLimit") is True)
    return attrs_list, exceeded


def _series_annotation_table(
    definition: SourceSeries,
    spec: ItPiemonteProductSpec,
    entry: ItPiemonteStationCodeEntry | None,
    *,
    live_gauge_zero_m: float | None = None,
) -> SeriesAnnotationTable:
    gauge_zero = live_gauge_zero_m if live_gauge_zero_m is not None else (entry.gauge_zero_m if entry else None)
    frame = pl.DataFrame(
        {
            "series_id": [definition.series_id],
            "validation_status": [spec.validation_status],
            "source_endpoint": [spec.source_endpoint],
            "source_parameter": [spec.source_parameter],
            "diversion_role": [diversion_role_for(definition.station_id, spec)],
            "station_code": [entry.station_code if entry is not None else None],
            "gauge_zero_m": [gauge_zero],
            "has_datum_shift_note": [entry.has_datum_shift_note if entry is not None else False],
            "weir_backwater_note": [entry.weir_backwater_note if entry is not None else None],
        },
        schema={
            **SERIES_STRUCTURAL_SCHEMA,
            "validation_status": pl.String,
            "source_endpoint": pl.String,
            "source_parameter": pl.String,
            "diversion_role": pl.String,
            "station_code": pl.String,
            "gauge_zero_m": pl.Float64,
            "has_datum_shift_note": pl.Boolean,
            "weir_backwater_note": pl.String,
        },
    )
    return SeriesAnnotationTable(schema=IT_PIEMONTE_SERIES_SCHEMA, rows=frame)


def failed_parsed_series(
    payload: Payload,
    station_id: str,
    product_id: ProductId,
    *,
    spec: ItPiemonteProductSpec,
    known_series: tuple[SourceSeries, ...],
    reason: str,
) -> ParsedSeries:
    """Build a failed ``ParsedSeries`` carrying an ``source.unsupported_structure`` issue."""
    all_known = (*known_series, *payload.known_series)
    definition = reuse_known_series(source_series(station_id, str(product_id), origin="response"), all_known)
    facts = definition.facts[0]
    window = _payload_window(payload)
    retrieved = _retrieved_at(payload)
    acq_id = payload.acquisition_id
    scope = payload.scope or SeriesScope(
        provider_ids=(str(PROVIDER_ID),),
        station_ids=(station_id,),
        product_ids=(str(product_id),),
    )
    outcome = RetrievalOutcome(
        outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "failed"),
        series_id=definition.series_id,
        station_id=station_id,
        product_id=str(product_id),
        window=window,
        status=OutcomeStatus.FAILED,
        facts_ids=(facts.facts_id,),
        reason=reason,
        retrieved_at=retrieved,
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(acq_id, station_id, str(product_id), "failed-inventory"),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (facts.facts_id,)),),
        completeness=InventoryCompleteness.INCOMPLETE,
        access=f"ARPA Piemonte {spec.source_endpoint}",
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(f"{PROVIDER_ID}:{spec.source_endpoint}:{acq_id}",),
        reason=reason,
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=reason,
        details={"station_id": station_id, "product_id": str(product_id), "outcome_id": outcome.outcome_id},
        provider_id=PROVIDER_ID,
    )
    return ParsedSeries(
        rows=pl.DataFrame(schema=RowsSchema.polars_schema),
        series=(definition,),
        inventories=(inventory,),
        outcomes=(outcome,),
        issues=(issue,),
    )


def _finalize_series(
    *,
    station_id: str,
    product_id: ProductId,
    spec: ItPiemonteProductSpec,
    times: list[datetime],
    values: list[float | None],
    time_zone: str,
    payload: Payload,
    known_series: tuple[SourceSeries, ...],
    station_entry: ItPiemonteStationCodeEntry | None,
    completeness: InventoryCompleteness,
    obs_table: ObservationAnnotationTable | None = None,
    live_gauge_zero_m: float | None = None,
    rolling: bool = False,
) -> ParsedSeries:
    all_known = (*known_series, *payload.known_series)
    definition = reuse_known_series(source_series(station_id, str(product_id), origin="response"), all_known)
    facts = definition.facts[0]
    row_count = len(times)
    if row_count:
        if len(set(times)) != row_count:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {spec.product_id} response contains duplicate timestamps for {station_id!r}"
            )
        rows = pl.DataFrame(
            {
                "station_id": [station_id] * row_count,
                "product_id": [str(product_id)] * row_count,
                "time": times,
                "value": values,
                "time_zone": [time_zone] * row_count,
                "series_id": [definition.series_id] * row_count,
                "facts_id": [facts.facts_id] * row_count,
                "source_unit": [spec.source_unit] * row_count,
            },
            schema=RowsSchema.polars_schema,
        )
    else:
        rows = pl.DataFrame(schema=RowsSchema.polars_schema)

    window = _payload_window(payload)
    retrieved = _retrieved_at(payload)
    acq_id = payload.acquisition_id
    scope = payload.scope or SeriesScope(
        provider_ids=(str(PROVIDER_ID),),
        station_ids=(station_id,),
        product_ids=(str(product_id),),
    )
    inv_reason = (
        "Rolling ~7-day real-time snapshot does not establish complete historical coverage" if rolling else None
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(acq_id, station_id, str(product_id), "inventory"),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (facts.facts_id,)),),
        completeness=completeness,
        access=f"ARPA Piemonte {spec.source_endpoint}",
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(f"{PROVIDER_ID}:{spec.source_endpoint}:{acq_id}",),
        reason=inv_reason,
    )

    outcomes: list[RetrievalOutcome] = []
    if rolling:
        if row_count:
            covered_start = times[0]
            covered_end = times[-1]
            covered_window = SeriesWindow(start=covered_start, end=covered_end, axis=window.axis)
            obs_keys = tuple((facts.facts_id, ts, time_zone) for ts in times)
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "outcome"),
                    series_id=definition.series_id,
                    station_id=station_id,
                    product_id=str(product_id),
                    window=covered_window,
                    status=OutcomeStatus.SUCCESS,
                    facts_ids=(facts.facts_id,),
                    reason=None,
                    retrieved_at=retrieved,
                    coverage="observations",
                    observation_keys=obs_keys,
                )
            )
            if window.start < covered_start:
                pre_end = min(window.end, covered_start - _ONE_US)
                if window.start <= pre_end:
                    outcomes.append(
                        RetrievalOutcome(
                            outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "pre-gap"),
                            series_id=definition.series_id,
                            station_id=station_id,
                            product_id=str(product_id),
                            window=SeriesWindow(start=window.start, end=pre_end, axis=window.axis),
                            status=OutcomeStatus.UNRESOLVED,
                            facts_ids=(facts.facts_id,),
                            reason=(
                                f"{PROVIDER_ID} rolling realtime snapshot does not establish coverage "
                                f"before {covered_start.isoformat()}"
                            ),
                            retrieved_at=retrieved,
                        )
                    )
            if window.end > covered_end:
                post_start = max(window.start, covered_end + _ONE_US)
                if post_start <= window.end:
                    outcomes.append(
                        RetrievalOutcome(
                            outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "post-gap"),
                            series_id=definition.series_id,
                            station_id=station_id,
                            product_id=str(product_id),
                            window=SeriesWindow(start=post_start, end=window.end, axis=window.axis),
                            status=OutcomeStatus.UNRESOLVED,
                            facts_ids=(facts.facts_id,),
                            reason=(
                                f"{PROVIDER_ID} rolling realtime snapshot does not establish coverage "
                                f"after {covered_end.isoformat()}"
                            ),
                            retrieved_at=retrieved,
                        )
                    )
        else:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "outcome"),
                    series_id=definition.series_id,
                    station_id=station_id,
                    product_id=str(product_id),
                    window=window,
                    status=OutcomeStatus.UNRESOLVED,
                    facts_ids=(facts.facts_id,),
                    reason=f"No observations returned in rolling {PROVIDER_ID} realtime snapshot",
                    retrieved_at=retrieved,
                )
            )
    else:
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "outcome"),
                series_id=definition.series_id,
                station_id=station_id,
                product_id=str(product_id),
                window=window,
                status=OutcomeStatus.SUCCESS if row_count else OutcomeStatus.EMPTY,
                facts_ids=(facts.facts_id,),
                reason=None if row_count else f"No observations returned by {spec.source_endpoint}",
                retrieved_at=retrieved,
            )
        )

    series_table = _series_annotation_table(definition, spec, station_entry, live_gauge_zero_m=live_gauge_zero_m)
    obs_tables = {obs_table.schema.schema_id: obs_table} if obs_table is not None else {}
    return ParsedSeries(
        rows=rows,
        series=(definition,),
        inventories=(inventory,),
        outcomes=tuple(outcomes),
        issues=(),
        annotations=AnnotationBundle(
            observation_tables=obs_tables,
            series_tables={IT_PIEMONTE_SERIES_SCHEMA.schema_id: series_table},
        ),
    )


def _check_fk_station(item: dict[str, object], station_id: str, *, label: str) -> None:
    fk = item.get("fk_id_punto_misura_idro")
    if not isinstance(fk, str) or not fk:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {label} item lacks fk_id_punto_misura_idro")
    row_pid = fk.rstrip("/").rsplit("/", 1)[-1]
    if row_pid != station_id:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {label} row belongs to {row_pid!r}, expected {station_id!r}"
        )


def parse_daily_items_group(
    items: list[dict[str, object]],
    *,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    known_series: tuple[SourceSeries, ...],
    station_codes: Mapping[str, ItPiemonteStationCodeEntry],
) -> dict[tuple[str, ProductId], ParsedSeries]:
    """Convert decoded ``dati_giornalieri_idro`` items into per-product ``ParsedSeries``."""
    stations = {validate_station_id(st) for st, _ in pair_payloads}
    if len(stations) != 1:
        raise FatalContractError(
            f"{PROVIDER_ID} daily payload must target exactly one station, got {sorted(stations)!r}"
        )
    station_id = next(iter(stations))
    entry = station_codes.get(station_id)

    # Sort items by date once so every product's rows and annotations stay strictly aligned.
    parsed_items: list[tuple[datetime, dict[str, object]]] = []
    seen_dates: set[datetime] = set()
    for item in items:
        _check_fk_station(item, station_id, label="dati_giornalieri_idro")
        raw_date = item.get("data")
        if not isinstance(raw_date, str) or not _DATE_RE.fullmatch(raw_date):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} daily row has invalid 'data': {raw_date!r}")
        try:
            day = date.fromisoformat(raw_date)
        except ValueError as exc:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} daily row has invalid calendar date: {raw_date!r}"
            ) from exc
        ts = datetime(day.year, day.month, day.day, 0, 0, 0)
        if ts in seen_dates:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} daily response has duplicate date {raw_date!r}")
        seen_dates.add(ts)
        parsed_items.append((ts, item))
    parsed_items.sort(key=lambda pair: pair[0])

    out: dict[tuple[str, ProductId], ParsedSeries] = {}
    for (st, product_id), pair_payload in pair_payloads.items():
        spec = SPECS_BY_PRODUCT_ID[str(product_id)]
        assert spec.daily_column is not None and spec.class_column is not None and spec.class_slot_index is not None
        times: list[datetime] = []
        values: list[float | None] = []
        src_classes: list[str | None] = []
        val_levels: list[str | None] = []
        val_flags: list[str | None] = []
        reconstructed: list[bool | None] = []
        for ts, item in parsed_items:
            val = _optional_float(item.get(spec.daily_column), label=spec.daily_column)
            cls_str = _optional_str(item.get(spec.class_column), label=spec.class_column)
            v_lvl = cls_str[0] if cls_str else None
            v_flg = cls_str[spec.class_slot_index] if cls_str and len(cls_str) > spec.class_slot_index else None
            recon: bool | None = None
            if spec.daily_column == "portatamedia" and val is not None:
                lvl = _optional_float(item.get("livellomedio"), label="livellomedio")
                recon = lvl is None
            times.append(ts)
            values.append(val)
            src_classes.append(cls_str)
            val_levels.append(v_lvl)
            val_flags.append(v_flg)
            reconstructed.append(recon)

        all_known = (*known_series, *pair_payload.known_series)
        definition = reuse_known_series(source_series(st, str(product_id), origin="response"), all_known)
        facts = definition.facts[0]
        n = len(times)
        obs_table: ObservationAnnotationTable | None = None
        if n:
            obs_table = ObservationAnnotationTable.from_slot_rows(
                schema=IT_PIEMONTE_DAILY_OBSERVATION_SCHEMA,
                series_id=definition.series_id,
                facts_id=facts.facts_id,
                station_id=st,
                product_id=str(product_id),
                times=times,
                time_zone=_UNKNOWN_ZONE,
                measured=[True] * n,
                measurement_indices=list(range(n)),
                columns={
                    "source_class": src_classes,
                    "validation_level": val_levels,
                    "value_flag": val_flags,
                    "reconstructed_without_stage": reconstructed,
                },
            )
        out[(st, product_id)] = _finalize_series(
            station_id=st,
            product_id=product_id,
            spec=spec,
            times=times,
            values=values,
            time_zone=_UNKNOWN_ZONE,
            payload=pair_payload,
            known_series=known_series,
            station_entry=entry,
            completeness=InventoryCompleteness.COMPLETE,
            obs_table=obs_table,
        )
    return out


def parse_monthly_items_group(
    items: list[dict[str, object]],
    *,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    known_series: tuple[SourceSeries, ...],
    station_codes: Mapping[str, ItPiemonteStationCodeEntry],
) -> dict[tuple[str, ProductId], ParsedSeries]:
    """Convert decoded ``dati_mensili_idro`` items into monthly and annual ``ParsedSeries``."""
    stations = {validate_station_id(st) for st, _ in pair_payloads}
    if len(stations) != 1:
        raise FatalContractError(f"{PROVIDER_ID} monthly payload must target one station, got {sorted(stations)!r}")
    station_id = next(iter(stations))
    entry = station_codes.get(station_id)

    by_param_agg: dict[tuple[str, int], list[tuple[int, dict[str, object]]]] = {}
    seen_keys: set[tuple[str, int, int]] = set()
    for item in items:
        _check_fk_station(item, station_id, label="dati_mensili_idro")
        param = item.get("id_parametro")
        agg = item.get("id_aggregazione")
        anno_raw = item.get("anno")
        if (
            not isinstance(param, str)
            or type(agg) is not int
            or not isinstance(anno_raw, str)
            or not _YEAR_RE.fullmatch(anno_raw)
        ):
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} monthly row has invalid key fields: param={param!r} agg={agg!r} anno={anno_raw!r}"
            )
        year = int(anno_raw)
        key = (param, agg, year)
        if key in seen_keys:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} monthly response has duplicate key {key!r}")
        seen_keys.add(key)
        by_param_agg.setdefault((param, agg), []).append((year, item))
    for bucket in by_param_agg.values():
        bucket.sort(key=lambda pair: pair[0])

    out: dict[tuple[str, ProductId], ParsedSeries] = {}
    for (st, product_id), pair_payload in pair_payloads.items():
        spec = SPECS_BY_PRODUCT_ID[str(product_id)]
        assert spec.monthly_param is not None and spec.monthly_agg is not None
        bucket = by_param_agg.get((spec.monthly_param, spec.monthly_agg), [])
        times: list[datetime] = []
        values: list[float | None] = []
        if spec.stream == "monthly":
            for year, item in bucket:
                for col, month_num in MONTH_FIELDS:
                    if col not in item:
                        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} monthly row lacks {col!r}")
                    times.append(datetime(year, month_num, 1, 0, 0, 0))
                    values.append(_optional_float(item[col], label=col))
        else:
            for year, item in bucket:
                if "val_anno" not in item:
                    raise UnsupportedSourceStructureError(f"{PROVIDER_ID} monthly row lacks 'val_anno'")
                times.append(datetime(year, 1, 1, 0, 0, 0))
                values.append(_optional_float(item["val_anno"], label="val_anno"))

        out[(st, product_id)] = _finalize_series(
            station_id=st,
            product_id=product_id,
            spec=spec,
            times=times,
            values=values,
            time_zone=_UNKNOWN_ZONE,
            payload=pair_payload,
            known_series=known_series,
            station_entry=entry,
            completeness=InventoryCompleteness.COMPLETE,
        )
    return out


def parse_realtime_geojson(
    body: bytes,
    *,
    station_id: str,
    product_id: ProductId,
    payload: Payload,
    known_series: tuple[SourceSeries, ...],
    station_entry: ItPiemonteStationCodeEntry | None,
) -> ParsedSeries:
    """Parse one ``rischi_naturali/data/tr/idro/{id9}.geojson`` feature."""
    spec = SPECS_BY_PRODUCT_ID[str(product_id)]
    doc = _decode_json_dict(body, label="realtime GeoJSON")
    props_raw = doc.get("properties")
    if not isinstance(props_raw, dict):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} realtime GeoJSON lacks 'properties' object")
    props = cast("dict[str, object]", props_raw)
    expected_id9 = station_id_to_id9(station_id)
    got_sensor = props.get("sensor")
    if got_sensor != expected_id9:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} realtime GeoJSON sensor {got_sensor!r} disagrees with expected {expected_id9!r}"
        )
    live_z0 = _optional_float(props.get("zero_hydrometric"), label="zero_hydrometric")
    idro = props.get("idro")
    if idro is None:
        idro = {}
    if not isinstance(idro, dict):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} realtime GeoJSON 'properties.idro' must be an object")

    entries: list[tuple[datetime, float | None, str | None, str | None]] = []
    for raw_ts, raw_obs in idro.items():
        if not isinstance(raw_ts, str) or not _RT_TS_RE.fullmatch(raw_ts):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} realtime timestamp has invalid format: {raw_ts!r}")
        try:
            ts = datetime.strptime(raw_ts, "%Y-%m-%dT%H:%M")
        except ValueError as exc:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} realtime timestamp is invalid: {raw_ts!r}") from exc
        if not isinstance(raw_obs, dict):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} realtime entry at {raw_ts!r} must be an object")
        obs_map = cast("dict[str, object]", raw_obs)
        val = _optional_float(obs_map.get("value"), label="idro.value")
        vt = _optional_str(obs_map.get("valid_type"), label="idro.valid_type")
        ft = _optional_str(obs_map.get("flag_type"), label="idro.flag_type")
        entries.append((ts, val, vt, ft))
    entries.sort(key=lambda item: item[0])

    times = [e[0] for e in entries]
    values = [e[1] for e in entries]
    all_known = (*known_series, *payload.known_series)
    definition = reuse_known_series(source_series(station_id, str(product_id), origin="response"), all_known)
    facts = definition.facts[0]
    n = len(times)
    obs_table: ObservationAnnotationTable | None = None
    if n:
        obs_table = ObservationAnnotationTable.from_slot_rows(
            schema=IT_PIEMONTE_REALTIME_OBSERVATION_SCHEMA,
            series_id=definition.series_id,
            facts_id=facts.facts_id,
            station_id=station_id,
            product_id=str(product_id),
            times=times,
            time_zone=_UTC_ZONE,
            measured=[True] * n,
            measurement_indices=list(range(n)),
            columns={
                "valid_type": [e[2] for e in entries],
                "flag_type": [e[3] for e in entries],
            },
        )
    return _finalize_series(
        station_id=station_id,
        product_id=product_id,
        spec=spec,
        times=times,
        values=values,
        time_zone=_UTC_ZONE,
        payload=payload,
        known_series=known_series,
        station_entry=station_entry,
        completeness=InventoryCompleteness.INCOMPLETE,
        obs_table=obs_table,
        live_gauge_zero_m=live_z0,
        rolling=True,
    )


def parse_flora_items(
    attrs_list: list[dict[str, object]],
    *,
    station_id: str,
    product_id: ProductId,
    payload: Payload,
    known_series: tuple[SourceSeries, ...],
    station_entry: ItPiemonteStationCodeEntry | None,
) -> ParsedSeries:
    """Convert decoded FLORA ``Portate_al_colmo/MapServer/2`` attribute dicts into ``ParsedSeries``."""
    spec = SPECS_BY_PRODUCT_ID[str(product_id)]
    expected_id9 = station_id_to_id9(station_id)
    entries: list[tuple[datetime, float | None, float | None]] = []
    seen_years: set[int] = set()
    for attrs in attrs_list:
        codtot = attrs.get("codtot")
        if codtot != expected_id9:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} FLORA row codtot {codtot!r} disagrees with expected {expected_id9!r}"
            )
        anno_raw = attrs.get("anno")
        if isinstance(anno_raw, bool) or not isinstance(anno_raw, (int, float)) or anno_raw != int(anno_raw):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} FLORA row has invalid 'anno': {anno_raw!r}")
        year = int(anno_raw)
        if not (1800 <= year <= 2200):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} FLORA row 'anno' out of range: {year!r}")
        if year in seen_years:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} FLORA duplicate anno {year} for {station_id!r}")
        seen_years.add(year)
        q_colmo = _optional_float(attrs.get("q_colmo"), label="q_colmo")
        t_ritorno = _optional_float(attrs.get("t_ritorno"), label="t_ritorno")
        entries.append((datetime(year, 1, 1, 0, 0, 0), q_colmo, t_ritorno))
    entries.sort(key=lambda item: item[0])

    times = [e[0] for e in entries]
    values = [e[1] for e in entries]
    all_known = (*known_series, *payload.known_series)
    definition = reuse_known_series(source_series(station_id, str(product_id), origin="response"), all_known)
    facts = definition.facts[0]
    n = len(times)
    obs_table: ObservationAnnotationTable | None = None
    if n:
        obs_table = ObservationAnnotationTable.from_slot_rows(
            schema=IT_PIEMONTE_FLORA_OBSERVATION_SCHEMA,
            series_id=definition.series_id,
            facts_id=facts.facts_id,
            station_id=station_id,
            product_id=str(product_id),
            times=times,
            time_zone=_UNKNOWN_ZONE,
            measured=[True] * n,
            measurement_indices=list(range(n)),
            columns={"return_period_years": [e[2] for e in entries]},
        )
    return _finalize_series(
        station_id=station_id,
        product_id=product_id,
        spec=spec,
        times=times,
        values=values,
        time_zone=_UNKNOWN_ZONE,
        payload=payload,
        known_series=known_series,
        station_entry=station_entry,
        completeness=InventoryCompleteness.COMPLETE,
        obs_table=obs_table,
    )


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    provider_config: ProviderConfig,
    *,
    known_series: tuple[SourceSeries, ...] = (),
    station_codes: Mapping[str, ItPiemonteStationCodeEntry] = MappingProxyType({}),
) -> dict[tuple[str, ProductId], ParsedSeries]:
    """Decode a shared ``it_piemonte`` payload once into per-product ``ParsedSeries``."""
    del provider_config
    if not pair_payloads:
        raise FatalContractError(f"{PROVIDER_ID} parse_group requires at least one station-product pair")
    streams = {SPECS_BY_PRODUCT_ID[str(prod)].stream for _, prod in pair_payloads}
    try:
        if streams == {"daily"}:
            items, _, _ = decode_drf_page(payload.content, label="dati_giornalieri_idro")
            return parse_daily_items_group(
                items,
                pair_payloads=pair_payloads,
                known_series=known_series,
                station_codes=station_codes,
            )
        if streams <= {"monthly", "annual"}:
            items, _, _ = decode_drf_page(payload.content, label="dati_mensili_idro")
            return parse_monthly_items_group(
                items,
                pair_payloads=pair_payloads,
                known_series=known_series,
                station_codes=station_codes,
            )
        if streams == {"realtime"} and len(pair_payloads) == 1:
            (st, prod), pp = next(iter(pair_payloads.items()))
            return {
                (st, prod): parse_realtime_geojson(
                    payload.content,
                    station_id=validate_station_id(st),
                    product_id=prod,
                    payload=pp,
                    known_series=known_series,
                    station_entry=station_codes.get(st),
                )
            }
        if streams == {"flora"} and len(pair_payloads) == 1:
            (st, prod), pp = next(iter(pair_payloads.items()))
            attrs, _ = decode_flora_page(payload.content)
            return {
                (st, prod): parse_flora_items(
                    attrs,
                    station_id=validate_station_id(st),
                    product_id=prod,
                    payload=pp,
                    known_series=known_series,
                    station_entry=station_codes.get(st),
                )
            }
    except UnsupportedSourceStructureError as error:
        reason = str(error)
        return {
            (st, prod): failed_parsed_series(
                pp,
                validate_station_id(st),
                prod,
                spec=SPECS_BY_PRODUCT_ID[str(prod)],
                known_series=known_series,
                reason=reason,
            )
            for (st, prod), pp in pair_payloads.items()
        }
    raise FatalContractError(f"{PROVIDER_ID} parse_group received incompatible stream mix: {sorted(streams)!r}")


def parse(
    payload: Payload,
    provider_config: ProviderConfig,
    *,
    known_series: tuple[SourceSeries, ...] = (),
    station_codes: Mapping[str, ItPiemonteStationCodeEntry] = MappingProxyType({}),
) -> ParsedSeries:
    """Parse one single-pair ``it_piemonte`` payload."""
    if len(payload.station_products) != 1:
        raise FatalContractError(f"{PROVIDER_ID} parse requires exactly one station-product pair")
    pair = payload.station_products[0]
    return parse_group(
        payload,
        {pair: payload},
        provider_config,
        known_series=known_series,
        station_codes=station_codes,
    )[pair]


__all__ = [
    "ItPiemonteStationCodeEntry",
    "decode_drf_page",
    "decode_flora_page",
    "failed_parsed_series",
    "parse",
    "parse_daily_items_group",
    "parse_flora_items",
    "parse_group",
    "parse_monthly_items_group",
    "parse_realtime_geojson",
]
