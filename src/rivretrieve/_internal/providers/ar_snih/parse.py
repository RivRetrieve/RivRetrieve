"""Parse Argentina SSRH SNIH (``ar_snih``) JSON WebMethod responses into canonical ``ParsedSeries``."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Literal, cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.source_annotations import (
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
    ScopeState,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    reuse_known_series,
    stable_id,
)

from .annotations import (
    AR_SNIH_OBSERVATION_SCHEMA,
    AR_SNIH_SERIES_SCHEMA,
)
from .config import ArSnihSourceCoordinates
from .fetch import ArSnihRequestCoordinates
from .plugin import PROVIDER_ID as _PROVIDER_ID
from .series import (
    NO_DATA_MIN,
    SPECS_BY_PRODUCT_ID,
    ArSnihProductSpec,
    source_series,
)

_SOURCE_ZONE = "+00:00"
_EPOCH_NAIVE_UTC = datetime(1970, 1, 1)
_DOTNET_DATE_RE = re.compile(r"^/Date\((-?\d+)\)/$")


def parse_dotnet_date_ms(raw: object) -> datetime:
    """Decode an ASP.NET ``/Date(<epoch_ms>)/`` string into a naive UTC ``datetime``."""
    if not isinstance(raw, str):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} FechaHora must be a string, got {type(raw).__name__}")
    match = _DOTNET_DATE_RE.fullmatch(raw.strip())
    if match is None:
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} FechaHora does not match /Date(<ms>)/: {raw!r}")
    millis = int(match.group(1))
    try:
        return _EPOCH_NAIVE_UTC + timedelta(milliseconds=millis)
    except OverflowError as exc:
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} FechaHora out of datetime range: {raw!r}") from exc


def _parse_numeric_value(raw: object, *, field: str) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise UnsupportedSourceStructureError(
            f"{_PROVIDER_ID} {field} must be numeric or null, got {type(raw).__name__}"
        )
    value = float(raw)
    if not isfinite(value):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} {field} is non-finite: {raw!r}")
    if value < NO_DATA_MIN:
        return None
    return value


def _parse_respuesta_ok(raw: object, *, route: Literal["historical", "telemetry"]) -> bool:
    # LeerDatosHistoricos returns string "True"/"False" whereas
    # LeerUltimosRegistros returns boolean true/false.
    if route == "historical":
        if isinstance(raw, str):
            lowered = raw.strip().lower()
            if lowered == "true":
                return True
            if lowered == "false":
                return False
        if isinstance(raw, bool):
            return raw
    else:
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str):
            lowered = raw.strip().lower()
            if lowered == "true":
                return True
            if lowered == "false":
                return False
    raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} {route} RespuestaOK has unexpected value: {raw!r}")


def _decode_envelope(content: bytes, *, route: Literal["historical", "telemetry"]) -> tuple[bool, str, list[object]]:
    try:
        text = content.decode("utf-8")
        decoded = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} {route} response is not valid UTF-8 JSON") from exc
    if not isinstance(decoded, dict) or "d" not in decoded:
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} {route} JSON response missing 'd' envelope")
    inner = decoded["d"]
    if not isinstance(inner, dict):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} {route} response 'd' must be a JSON object")
    ok = _parse_respuesta_ok(inner.get("RespuestaOK"), route=route)
    raw_msg = inner.get("MsgErr")
    msg = raw_msg.strip() if isinstance(raw_msg, str) else ""
    meds = inner.get("Mediciones")
    if not ok:
        return False, msg or f"SNIH {route} returned RespuestaOK=false", []
    if meds is None:
        return True, msg, []
    if not isinstance(meds, list):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} {route} Mediciones must be a list or null")
    return True, msg, meds


def _series_annotation_table(
    definition: SourceSeries,
    spec: ArSnihProductSpec,
    coords: ArSnihRequestCoordinates | None,
) -> SeriesAnnotationTable:
    red_id = coords.red_id if coords is not None else None
    red_name = coords.red_name if coords is not None else None
    mes_hidrologico = coords.mes_hidrologico if coords is not None else None
    return SeriesAnnotationTable.from_rows(
        schema=AR_SNIH_SERIES_SCHEMA,
        rows=pl.DataFrame(
            {
                "series_id": [definition.series_id],
                "red_id": [red_id],
                "red_name": [red_name],
                "validation_tier": [spec.validation_tier],
                "mes_hidrologico": [mes_hidrologico],
            },
            schema={
                "series_id": pl.String(),
                "red_id": pl.Int64(),
                "red_name": pl.String(),
                "validation_tier": pl.String(),
                "mes_hidrologico": pl.Int64(),
            },
        ),
    )


def _failed_result(
    payload: Payload,
    definition: SourceSeries,
    station: str,
    product: ProductId,
    window: SeriesWindow,
    *,
    code: str,
    message: str,
) -> ParsedSeries:
    fact = definition.facts[0]
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    origin_url = payload.origin.url if isinstance(payload.origin.url, str) else str(_PROVIDER_ID)
    outcome = RetrievalOutcome(
        outcome_id=stable_id(payload.acquisition_id, definition.series_id, code),
        series_id=definition.series_id,
        station_id=station,
        product_id=str(product),
        window=window,
        status=OutcomeStatus.FAILED,
        facts_ids=(fact.facts_id,),
        reason=message,
        retrieved_at=retrieved,
    )
    issue = Issue(
        severity="error",
        code=code,
        message=message,
        details={"station_id": station, "product_id": str(product), "url": origin_url},
        provider_id=_PROVIDER_ID,
    )
    return ParsedSeries(
        pl.DataFrame(schema=RowsSchema.polars_schema),
        (definition,),
        (),
        (outcome,),
        (issue,),
        AnnotationBundle.empty(),
    )


def _parse_historical(
    meds: list[object],
    *,
    window: SeriesWindow,
) -> tuple[list[datetime], list[float], list[datetime], list[bool], list[int | None], list[str], list[bool], int, int]:
    dedup: dict[datetime, tuple[float | None, str, bool]] = {}
    duplicate_count = 0
    for raw_item in meds:
        if not isinstance(raw_item, dict):
            raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} historical Mediciones entry must be a JSON object")
        item = cast("dict[str, object]", raw_item)
        ts = parse_dotnet_date_ms(item.get("FechaHora"))
        if ts < window.start or ts > window.end:
            continue
        value = _parse_numeric_value(item.get("Medicion"), field="Medicion")
        raw_cal = item.get("Calificador")
        if raw_cal is None:
            cal = ""
        elif isinstance(raw_cal, str):
            cal = raw_cal.strip()
        else:
            raise UnsupportedSourceStructureError(
                f"{_PROVIDER_ID} historical Calificador must be a string or null, got {type(raw_cal).__name__}"
            )
        raw_val = item.get("Validado")
        if not isinstance(raw_val, bool):
            raise UnsupportedSourceStructureError(
                f"{_PROVIDER_ID} historical Validado must be a boolean, got {type(raw_val).__name__}"
            )
        if ts in dedup:
            duplicate_count += 1
        else:
            dedup[ts] = (value, cal, raw_val)

    times: list[datetime] = []
    values: list[float] = []
    slot_times: list[datetime] = []
    slot_measured: list[bool] = []
    slot_indices: list[int | None] = []
    slot_cal: list[str] = []
    slot_val: list[bool] = []
    gap_count = 0

    for ts in sorted(dedup):
        val, cal, validado = dedup[ts]
        if val is None:
            gap_count += 1
            if cal != "":
                slot_times.append(ts)
                slot_measured.append(False)
                slot_indices.append(None)
                slot_cal.append(cal)
                slot_val.append(validado)
        else:
            idx = len(times)
            times.append(ts)
            values.append(val)
            slot_times.append(ts)
            slot_measured.append(True)
            slot_indices.append(idx)
            slot_cal.append(cal)
            slot_val.append(validado)

    return times, values, slot_times, slot_measured, slot_indices, slot_cal, slot_val, gap_count, duplicate_count


def _parse_telemetry(
    meds: list[object],
    *,
    codigo: int,
    window: SeriesWindow,
) -> tuple[list[datetime], list[float], int, int]:
    dedup: dict[datetime, float | None] = {}
    duplicate_count = 0
    for raw_outer in meds:
        if not isinstance(raw_outer, dict):
            raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} telemetry Mediciones entry must be a JSON object")
        outer = cast("dict[str, object]", raw_outer)
        ts = parse_dotnet_date_ms(outer.get("FechaHora"))
        if ts < window.start or ts > window.end:
            continue
        inner_list = outer.get("Mediciones")
        if inner_list is None:
            continue
        if not isinstance(inner_list, list):
            raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} telemetry inner Mediciones must be a list or null")
        for raw_reading in inner_list:
            if not isinstance(raw_reading, dict):
                raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} telemetry reading entry must be a JSON object")
            item = cast("dict[str, object]", raw_reading)
            raw_codigo = item.get("Codigo")
            if type(raw_codigo) is not int or raw_codigo != codigo:
                continue
            value = _parse_numeric_value(item.get("Valor"), field="Valor")
            if ts in dedup:
                duplicate_count += 1
            else:
                dedup[ts] = value
            break

    times: list[datetime] = []
    values: list[float] = []
    gap_count = 0
    for ts in sorted(dedup):
        val = dedup[ts]
        if val is None:
            gap_count += 1
        else:
            times.append(ts)
            values.append(val)
    return times, values, gap_count, duplicate_count


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Parse one single-pair SNIH historical or raw-telemetry JSON payload."""
    if len(payload.station_products) != 1:
        raise FatalContractError(f"{_PROVIDER_ID} parse requires exactly one station-product pair")
    station, product = payload.station_products[0]
    spec = SPECS_BY_PRODUCT_ID.get(str(product))
    if spec is None or product not in provider_config.products:
        raise FatalContractError(f"Unsupported {_PROVIDER_ID} product: {product!r}")

    raw_coords = payload.source_coordinates.value
    req_coords: ArSnihRequestCoordinates | None = None
    if isinstance(raw_coords, ArSnihRequestCoordinates):
        req_coords = raw_coords
        if req_coords.product_id != spec.product_id or req_coords.route != spec.route:
            raise FatalContractError(f"{_PROVIDER_ID} payload coordinates mismatch product {product!r}")
    elif not isinstance(raw_coords, ArSnihSourceCoordinates):
        raise FatalContractError(f"{_PROVIDER_ID} payload has unexpected source_coordinates: {raw_coords!r}")

    definition = reuse_known_series(source_series(station, spec), payload.known_series)
    fact = definition.facts[0]
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        axis=payload.acquisition_axis,
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    origin_url = payload.origin.url if isinstance(payload.origin.url, str) else str(_PROVIDER_ID)
    scope = payload.scope or SeriesScope(state=ScopeState.ACTIVE)

    try:
        ok, msg, meds = _decode_envelope(payload.content, route=spec.route)
    except UnsupportedSourceStructureError as exc:
        return _failed_result(
            payload,
            definition,
            station,
            product,
            window,
            code="source.unsupported_structure",
            message=str(exc),
        )

    if not ok:
        return _failed_result(
            payload,
            definition,
            station,
            product,
            window,
            code="source.request_rejected",
            message=msg,
        )

    issues: list[Issue] = []
    series_table = _series_annotation_table(definition, spec, req_coords)
    obs_tables: dict[str, ObservationAnnotationTable] = {}

    try:
        if spec.route == "historical":
            (
                times,
                values,
                slot_times,
                slot_measured,
                slot_indices,
                slot_cal,
                slot_val,
                gap_count,
                duplicate_count,
            ) = _parse_historical(meds, window=window)
            if slot_times:
                obs_tables[AR_SNIH_OBSERVATION_SCHEMA.schema_id] = ObservationAnnotationTable.from_slot_rows(
                    schema=AR_SNIH_OBSERVATION_SCHEMA,
                    series_id=definition.series_id,
                    facts_id=fact.facts_id,
                    station_id=station,
                    product_id=str(product),
                    times=slot_times,
                    time_zone=_SOURCE_ZONE,
                    measured=slot_measured,
                    measurement_indices=slot_indices,
                    columns={
                        "calificador": slot_cal,
                        "validado": slot_val,
                    },
                )
        else:
            times, values, gap_count, duplicate_count = _parse_telemetry(meds, codigo=spec.codigo, window=window)
    except UnsupportedSourceStructureError as exc:
        return _failed_result(
            payload,
            definition,
            station,
            product,
            window,
            code="source.unsupported_structure",
            message=str(exc),
        )

    if gap_count:
        issues.append(
            Issue(
                severity="info",
                code="source.gap_marker",
                message=(
                    f"Omitted {gap_count} SNIH missing-value sentinel/null row(s) (< {NO_DATA_MIN}) "
                    f"on station {station} {spec.product_id}"
                ),
                details={
                    "station_id": station,
                    "product_id": str(product),
                    "series_id": definition.series_id,
                    "count": gap_count,
                },
                provider_id=_PROVIDER_ID,
            )
        )
    if duplicate_count:
        issues.append(
            Issue(
                severity="info",
                code="source.duplicate_timestamp",
                message=(
                    f"Retained first occurrence for {duplicate_count} duplicate timestamp(s) "
                    f"on station {station} {spec.product_id}"
                ),
                details={
                    "station_id": station,
                    "product_id": str(product),
                    "series_id": definition.series_id,
                    "count": duplicate_count,
                },
                provider_id=_PROVIDER_ID,
            )
        )

    frame = (
        build_rows_frame(
            station_id=station,
            product_id=str(product),
            times=times,
            values=values,
            time_zone=_SOURCE_ZONE,
            series_id=definition.series_id,
            facts_id=fact.facts_id,
            source_unit=spec.source_unit,
        )
        if times
        else pl.DataFrame(schema=RowsSchema.polars_schema)
    )

    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, definition.series_id, window.model_dump_json(), spec.route),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (fact.facts_id,)),),
        completeness=InventoryCompleteness.COMPLETE,
        access=(
            "MuestraDatos.aspx/LeerDatosHistoricos"
            if spec.route == "historical"
            else "MuestraDatos.aspx/LeerUltimosRegistros"
        ),
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(origin_url,),
    )
    retrieved_utc = (
        retrieved.astimezone(UTC).replace(tzinfo=None)
        if retrieved is not None and retrieved.tzinfo is not None
        else retrieved
    )
    if frame.is_empty():
        if retrieved_utc is not None and window.end > retrieved_utc:
            status = OutcomeStatus.UNRESOLVED
            reason = (
                f"SNIH {spec.route} returned no observations for station {station} codigo={spec.codigo} "
                "in a window extending past retrieval time"
            )
        else:
            status = OutcomeStatus.EMPTY
            reason = f"SNIH {spec.route} returned no observations for station {station} codigo={spec.codigo} in window"
    else:
        status = OutcomeStatus.SUCCESS
        reason = f"Parsed {frame.height} SNIH {spec.route} observation(s)"
    outcome = RetrievalOutcome(
        outcome_id=stable_id(
            payload.acquisition_id, definition.series_id, fact.facts_id, window.model_dump_json(), spec.route
        ),
        series_id=definition.series_id,
        station_id=station,
        product_id=str(product),
        window=window,
        status=status,
        facts_ids=(fact.facts_id,),
        reason=reason,
        retrieved_at=retrieved,
    )
    annotations = AnnotationBundle(
        observation_tables=obs_tables,
        series_tables={AR_SNIH_SERIES_SCHEMA.schema_id: series_table},
    )
    return ParsedSeries(
        frame,
        (definition,),
        (inventory,),
        (outcome,),
        tuple(issues),
        annotations,
    )


__all__ = ["parse", "parse_dotnet_date_ms"]
