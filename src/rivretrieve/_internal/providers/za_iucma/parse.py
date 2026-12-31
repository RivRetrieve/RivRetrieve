"""Normalize South Africa (Inkomati-Usuthu) IUCMA Water DSS v2 JSON observation payloads."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import datetime
from math import isfinite
from typing import cast

from rivretrieve._internal.engine import Payload, ProviderConfig, UnknownOriginFact
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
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

from .config import ZaIucmaCoordinates
from .plugin import PROVIDER_ID
from .series import source_series

_ISO_NAIVE_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$", re.ASCII)


def _validated_coordinates(
    payload_coords: object,
    product: ProductId,
    provider_config: ProviderConfig,
) -> ZaIucmaCoordinates:
    try:
        configured = provider_config.products[product].coordinates.value
    except KeyError as exc:
        raise FatalContractError(f"{PROVIDER_ID} product absent from provider config: {product}") from exc
    if not isinstance(configured, ZaIucmaCoordinates) or payload_coords != configured:
        raise FatalContractError(f"{PROVIDER_ID} payload coordinates contradict product {product}: {payload_coords!r}")
    return configured


def _resolve_timeseries_uuid(
    payload: Payload,
    station: str,
    product: ProductId,
    known_series: tuple[SourceSeries, ...],
    series_uuids: Mapping[tuple[str, str], str] | None,
) -> str:
    if series_uuids is not None:
        packaged = series_uuids.get((station, str(product)))
        if packaged is not None:
            return packaged
    for series in (*known_series, *payload.known_series):
        if (
            series.station_id == station
            and series.product_id == str(product)
            and series.identity.published_id is not None
        ):
            return series.identity.published_id
    params = payload.origin.request_parameters
    if not isinstance(params, UnknownOriginFact):
        raw_tid = params.get("timeseries_id")
        if isinstance(raw_tid, str) and raw_tid:
            return raw_tid.lower()
    raise FatalContractError(f"{PROVIDER_ID} payload lacks timeseries_id for {station}/{product}")


def _decode_json_array(content: bytes) -> list[object]:
    try:
        doc = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} TimeSeries response is not valid JSON") from exc
    if not isinstance(doc, list):
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} TimeSeries response must be a JSON array, got {type(doc).__name__}"
        )
    return cast("list[object]", doc)


def _finite_float_or_none(raw: object, *, index: int) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} row {index} value must be numeric or null, got {raw!r}")
    try:
        num = float(raw)
    except OverflowError as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} row {index} value overflows float64") from exc
    if not isfinite(num):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} row {index} value must be finite, got {raw!r}")
    return num


def _failed_parsed(
    *,
    acquisition_id: str,
    definition: SourceSeries,
    station: str,
    product: ProductId,
    variant: str,
    window: SeriesWindow,
    scope: SeriesScope,
    retrieved: datetime | None,
    reason: str,
) -> ParsedSeries:
    fact_id = definition.facts[0].facts_id
    inv_id = stable_id(acquisition_id, definition.series_id, window.model_dump_json(), "failed")
    outcome_id = stable_id(
        acquisition_id, definition.series_id, fact_id, window.model_dump_json(), OutcomeStatus.FAILED
    )
    return ParsedSeries(
        rows=build_rows_frame(
            station_id=station,
            product_id=str(product),
            times=(),
            values=(),
            time_zone="+02:00",
            series_id=definition.series_id,
            facts_id=fact_id,
            source_unit="m^3/s",
        ),
        series=(definition,),
        inventories=(
            InventorySnapshot(
                snapshot_id=inv_id,
                scope=scope,
                members=(definition.series_id,),
                member_facts=((definition.series_id, (fact_id,)),),
                completeness=InventoryCompleteness.INCOMPLETE,
                access=f"WaterDSSWeb v2 TimeSeries ({variant})",
                origin="response",
                acquired_at=retrieved,
                window=window,
                evidence=(f"source-call:{acquisition_id}",),
                reason=reason,
            ),
        ),
        outcomes=(
            RetrievalOutcome(
                outcome_id=outcome_id,
                series_id=definition.series_id,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.FAILED,
                facts_ids=(fact_id,),
                retrieved_at=retrieved,
                reason=reason,
            ),
        ),
        issues=(
            Issue(
                severity="error",
                code="source.unsupported_structure",
                message=reason,
                details={"station_id": station, "product_id": str(product)},
                provider_id=str(PROVIDER_ID),
            ),
        ),
    )


def parse(
    payload: Payload,
    provider_config: ProviderConfig,
    *,
    known_series: tuple[SourceSeries, ...] = (),
    series_uuids: Mapping[tuple[str, str], str] | None = None,
) -> ParsedSeries:
    """Parse one WaterDSSWeb v2 ``TimeSeries`` JSON response into a columnar ``ParsedSeries``."""
    if len(payload.station_products) != 1:
        raise FatalContractError(
            f"{PROVIDER_ID} expects single-station/single-product payloads, got {payload.station_products!r}"
        )
    station, product = payload.station_products[0]
    coords = _validated_coordinates(payload.source_coordinates.value, product, provider_config)
    ts_uuid = _resolve_timeseries_uuid(payload, station, product, known_series, series_uuids)

    all_known = (*known_series, *payload.known_series)
    definition = reuse_known_series(
        source_series(station, coords.product_id, ts_uuid, origin="response"),
        all_known,
    )
    facts_id = definition.facts[0].facts_id
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        axis=payload.acquisition_axis,
    )
    scope = payload.scope or SeriesScope(
        provider_ids=(str(PROVIDER_ID),),
        station_ids=(station,),
        product_ids=(str(product),),
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None

    try:
        raw_rows = _decode_json_array(payload.content)
        is_daily = coords.product_id == "discharge_daily_merged"
        seen_times: set[datetime] = set()
        times: list[datetime] = []
        values: list[float | None] = []
        prev_dt: datetime | None = None
        monotonic = True

        for index, entry in enumerate(raw_rows):
            if not isinstance(entry, dict):
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} row {index} must be a JSON object, got {type(entry).__name__}"
                )
            row = cast("dict[str, object]", entry)

            unit = row.get("measurement_unit")
            if unit != "m^3/s":
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} row {index} measurement_unit {unit!r} contradicts expected 'm^3/s'"
                )
            mtype = row.get("measurement_type")
            if mtype != "Discharge":
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} row {index} measurement_type {mtype!r} contradicts expected 'Discharge'"
                )

            raw_ts = row.get("date_time")
            if not isinstance(raw_ts, str) or _ISO_NAIVE_TS_RE.fullmatch(raw_ts) is None:
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} row {index} date_time must be naive ISO-8601 YYYY-MM-DDTHH:MM:SS, got {raw_ts!r}"
                )
            if is_daily and not raw_ts.endswith("T00:00:00"):
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} daily row {index} expected T00:00:00 label, got {raw_ts!r}"
                )
            try:
                obs_dt = datetime.fromisoformat(raw_ts)
            except ValueError as exc:
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} row {index} invalid calendar timestamp {raw_ts!r}"
                ) from exc

            if obs_dt in seen_times:
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} {station}/{coords.product_id} duplicates timestamp {raw_ts}"
                )
            seen_times.add(obs_dt)

            value = _finite_float_or_none(row.get("value"), index=index)
            if prev_dt is not None and obs_dt < prev_dt:
                monotonic = False
            prev_dt = obs_dt
            times.append(obs_dt)
            values.append(value)

        if not monotonic:
            order = sorted(range(len(times)), key=lambda i: times[i])
            times = [times[i] for i in order]
            values = [values[i] for i in order]
    except UnsupportedSourceStructureError as error:
        return _failed_parsed(
            acquisition_id=payload.acquisition_id,
            definition=definition,
            station=station,
            product=product,
            variant=coords.variant,
            window=window,
            scope=scope,
            retrieved=retrieved,
            reason=str(error),
        )

    n = len(times)
    rows = build_rows_frame(
        station_id=station,
        product_id=str(product),
        times=times,
        values=values,
        time_zone="+02:00",
        series_id=definition.series_id,
        facts_id=facts_id,
        source_unit="m^3/s",
    )
    status = OutcomeStatus.SUCCESS if n > 0 else OutcomeStatus.EMPTY
    inv_id = stable_id(payload.acquisition_id, definition.series_id, window.model_dump_json(), "inventory")
    outcome_id = stable_id(payload.acquisition_id, definition.series_id, facts_id, window.model_dump_json(), status)
    return ParsedSeries(
        rows=rows,
        series=(definition,),
        inventories=(
            InventorySnapshot(
                snapshot_id=inv_id,
                scope=scope,
                members=(definition.series_id,),
                member_facts=((definition.series_id, (facts_id,)),),
                completeness=InventoryCompleteness.COMPLETE,
                access=f"WaterDSSWeb v2 TimeSeries ({coords.variant})",
                origin="response",
                acquired_at=retrieved,
                window=window,
                evidence=(f"source-call:{payload.acquisition_id}",),
            ),
        ),
        outcomes=(
            RetrievalOutcome(
                outcome_id=outcome_id,
                series_id=definition.series_id,
                station_id=station,
                product_id=str(product),
                window=window,
                status=status,
                facts_ids=(facts_id,),
                retrieved_at=retrieved,
            ),
        ),
    )


__all__ = ["parse"]
