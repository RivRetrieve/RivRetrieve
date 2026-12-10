"""Parse NIMH daily multi-station river-runoff CSVs into canonical ``ParsedSeries``."""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time
from math import isfinite

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.bg_nimh.annotations import (
    BG_NIMH_OBSERVATION_SCHEMA,
    BG_NIMH_SERIES_SCHEMA,
)
from rivretrieve._internal.providers.bg_nimh.config import BgNimhDailyCsvRoute, BgNimhSourceCoordinates
from rivretrieve._internal.providers.bg_nimh.series import (
    CSV_COLUMNS,
    MISSING_SENTINEL,
    SEDIMENT_UNRELIABLE_STATIONS,
    SPECS_BY_PRODUCT_ID,
    source_series,
)
from rivretrieve._internal.source_annotations import (
    OBSERVATION_STRUCTURAL_SCHEMA,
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
    stable_id,
)

_OBSERVATION_TIME = time(8, 0, 0)


@dataclass(frozen=True, slots=True)
class _RawStationRow:
    station_id: str
    raw_stage_cm: str
    raw_discharge_m3s: str
    raw_delta_h_cm: str
    flow_threshold_code: str
    stage_trend_code: str


def _parse_optional_float(raw: str, *, field: str, station_id: str) -> float | None:
    cleaned = raw.strip()
    if cleaned == MISSING_SENTINEL:
        return None
    try:
        value = float(cleaned)
    except ValueError as error:
        raise UnsupportedSourceStructureError(
            f"bg_nimh CSV station {station_id} has non-numeric {field}: {raw!r}"
        ) from error
    if not isfinite(value):
        raise UnsupportedSourceStructureError(f"bg_nimh CSV station {station_id} has non-finite {field}: {raw!r}")
    return value


def _parse_optional_int(raw: str, *, field: str, station_id: str) -> int | None:
    cleaned = raw.strip()
    if cleaned == MISSING_SENTINEL:
        return None
    try:
        return int(cleaned)
    except ValueError as error:
        raise UnsupportedSourceStructureError(
            f"bg_nimh CSV station {station_id} has non-integer {field}: {raw!r}"
        ) from error


def _decode_daily_csv_structure(content: bytes) -> dict[str, _RawStationRow]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise UnsupportedSourceStructureError("bg_nimh daily CSV payload is not valid UTF-8") from error

    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise UnsupportedSourceStructureError("bg_nimh daily CSV payload is empty")

    reader = csv.reader(io.StringIO("\n".join(lines)))
    try:
        header = [col.strip() for col in next(reader)]
    except csv.Error as error:
        raise UnsupportedSourceStructureError(f"bg_nimh daily CSV could not be decoded: {error}") from error
    if tuple(header) != CSV_COLUMNS:
        raise UnsupportedSourceStructureError(
            f"bg_nimh daily CSV header mismatch: expected {list(CSV_COLUMNS)!r}, got {header!r}"
        )

    rows: dict[str, _RawStationRow] = {}
    try:
        parsed_rows = list(enumerate(reader, start=2))
    except csv.Error as error:
        raise UnsupportedSourceStructureError(f"bg_nimh daily CSV could not be decoded: {error}") from error
    for line_no, raw_row in parsed_rows:
        if len(raw_row) != len(CSV_COLUMNS):
            raise UnsupportedSourceStructureError(
                f"bg_nimh daily CSV line {line_no} expected {len(CSV_COLUMNS)} columns, got {len(raw_row)}"
            )
        station_id = raw_row[0].strip()
        if not station_id:
            raise UnsupportedSourceStructureError(f"bg_nimh daily CSV line {line_no} has blank station code N")
        if station_id in rows:
            raise UnsupportedSourceStructureError(f"bg_nimh daily CSV contains duplicate station code {station_id!r}")
        rows[station_id] = _RawStationRow(
            station_id=station_id,
            raw_stage_cm=raw_row[1],
            raw_discharge_m3s=raw_row[2],
            raw_delta_h_cm=raw_row[3],
            flow_threshold_code=raw_row[4].strip(),
            stage_trend_code=raw_row[5].strip(),
        )
    return rows


def _calendar_date_from_payload(payload: Payload) -> datetime:
    coords = payload.source_coordinates.value
    date_str = coords.calendar_date if isinstance(coords, BgNimhDailyCsvRoute) else payload.fetch_window.start.date
    try:
        day = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError as error:
        raise FatalContractError(f"bg_nimh payload has invalid calendar date: {date_str!r}") from error
    return datetime.combine(day, _OBSERVATION_TIME)


def _coordinates(product: ProductId, config: ProviderConfig) -> BgNimhSourceCoordinates:
    try:
        value = config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"bg_nimh product is absent from provider config: {product}") from error
    if not isinstance(value, BgNimhSourceCoordinates):
        raise FatalContractError(f"bg_nimh product has invalid source coordinates: {product}")
    return value


def _series_annotation_table(definition: SourceSeries, *, provisional_rating_curve: bool) -> SeriesAnnotationTable:
    is_sediment_unreliable = definition.station_id in SEDIMENT_UNRELIABLE_STATIONS
    return SeriesAnnotationTable.from_rows(
        schema=BG_NIMH_SERIES_SCHEMA,
        rows=pl.DataFrame(
            {
                "series_id": [definition.series_id],
                "provisional_rating_curve": [provisional_rating_curve],
                "sediment_unreliable_flag": [is_sediment_unreliable],
            },
            schema={
                "series_id": pl.String(),
                "provisional_rating_curve": pl.Boolean(),
                "sediment_unreliable_flag": pl.Boolean(),
            },
        ),
    )


def _failed_parsed_series(
    pair_payload: Payload,
    station: str,
    product: ProductId,
    error: UnsupportedSourceStructureError,
) -> ParsedSeries:
    spec = SPECS_BY_PRODUCT_ID[str(product)]
    definition = source_series(station, spec)
    fact = definition.facts[0]
    window = SeriesWindow(
        start=datetime.fromisoformat(pair_payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(pair_payload.fetch_window.end.isoformat()),
    )
    raw_retrieved = pair_payload.origin.retrieved_at
    retrieved = raw_retrieved if isinstance(raw_retrieved, datetime) else None
    raw_url = pair_payload.origin.url
    origin_url = raw_url if isinstance(raw_url, str) else "bg_nimh"
    outcome = RetrievalOutcome(
        outcome_id=stable_id(pair_payload.acquisition_id, definition.series_id, "unsupported-structure"),
        series_id=definition.series_id,
        station_id=station,
        product_id=str(product),
        window=window,
        status=OutcomeStatus.FAILED,
        facts_ids=(fact.facts_id,),
        reason=str(error),
        retrieved_at=retrieved,
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=str(error),
        details={"station_id": station, "product_id": str(product), "url": origin_url},
        provider_id=ProviderId("bg_nimh"),
    )
    return ParsedSeries(
        pl.DataFrame(schema=RowsSchema.polars_schema),
        (definition,),
        (),
        (outcome,),
        (issue,),
        AnnotationBundle.empty(),
    )


def _build_pair_parsed_series(
    pair_payload: Payload,
    station: str,
    product: ProductId,
    obs_time: datetime,
    station_row: _RawStationRow | None,
) -> ParsedSeries:
    spec = SPECS_BY_PRODUCT_ID[str(product)]
    definition = source_series(station, spec)
    fact = definition.facts[0]
    window = SeriesWindow(
        start=datetime.fromisoformat(pair_payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(pair_payload.fetch_window.end.isoformat()),
    )
    raw_retrieved = pair_payload.origin.retrieved_at
    retrieved = raw_retrieved if isinstance(raw_retrieved, datetime) else None
    raw_url = pair_payload.origin.url
    origin_url = raw_url if isinstance(raw_url, str) else "bg_nimh"
    scope = pair_payload.scope or SeriesScope(state=ScopeState.ACTIVE)
    series_table = _series_annotation_table(definition, provisional_rating_curve=spec.provisional_rating_curve)

    inventory = InventorySnapshot(
        snapshot_id=stable_id(pair_payload.acquisition_id, definition.series_id, "daily-csv-inventory"),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (fact.facts_id,)),),
        completeness=InventoryCompleteness.COMPLETE,
        access="static/hydro/maps/WEB_stations_HYDRO",
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(origin_url,),
    )

    if station_row is None:
        outcome = RetrievalOutcome(
            outcome_id=stable_id(pair_payload.acquisition_id, definition.series_id, "station-absent"),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
            window=window,
            status=OutcomeStatus.EMPTY,
            facts_ids=(fact.facts_id,),
            reason=f"Station {station} is absent from NIMH daily CSV for {obs_time.date().isoformat()}",
            retrieved_at=retrieved,
        )
        return ParsedSeries(
            pl.DataFrame(schema=RowsSchema.polars_schema),
            (definition,),
            (inventory,),
            (outcome,),
            (),
            AnnotationBundle(series_tables={BG_NIMH_SERIES_SCHEMA.schema_id: series_table}),
        )

    try:
        raw_value = station_row.raw_discharge_m3s if spec.csv_column == "Q" else station_row.raw_stage_cm
        value = _parse_optional_float(raw_value, field=spec.csv_column, station_id=station)
        delta_h_cm = _parse_optional_int(station_row.raw_delta_h_cm, field="dH", station_id=station)
    except UnsupportedSourceStructureError as error:
        return _failed_parsed_series(pair_payload, station, product, error)
    measured = value is not None

    ann_schema = {**OBSERVATION_STRUCTURAL_SCHEMA, **BG_NIMH_OBSERVATION_SCHEMA.polars_schema()}
    ann_frame = pl.DataFrame(
        {
            "series_id": [definition.series_id],
            "facts_id": [fact.facts_id],
            "station_id": [station],
            "product_id": [str(product)],
            "time": [obs_time],
            "time_zone": ["Europe/Sofia"],
            "measured": [measured],
            "delta_h_cm": [delta_h_cm],
            "flow_threshold_code": [station_row.flow_threshold_code],
            "stage_trend_code": [station_row.stage_trend_code],
        },
        schema=ann_schema,
    )
    obs_table = ObservationAnnotationTable.from_rows(
        schema=BG_NIMH_OBSERVATION_SCHEMA,
        rows=ann_frame,
        measurement_indices=[0] if measured else [None],
    )
    annotations = AnnotationBundle(
        observation_tables={BG_NIMH_OBSERVATION_SCHEMA.schema_id: obs_table},
        series_tables={BG_NIMH_SERIES_SCHEMA.schema_id: series_table},
    )

    if not measured:
        outcome = RetrievalOutcome(
            outcome_id=stable_id(pair_payload.acquisition_id, definition.series_id, "unmeasured-slot"),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
            window=window,
            status=OutcomeStatus.EMPTY,
            facts_ids=(fact.facts_id,),
            reason=f"NIMH published '{MISSING_SENTINEL}' for {spec.csv_column} on {obs_time.date().isoformat()}",
            retrieved_at=retrieved,
        )
        return ParsedSeries(
            pl.DataFrame(schema=RowsSchema.polars_schema),
            (definition,),
            (inventory,),
            (outcome,),
            (),
            annotations,
        )

    rows_df = pl.DataFrame(
        {
            "station_id": [station],
            "product_id": [str(product)],
            "time": [obs_time],
            "value": [value],
            "time_zone": ["Europe/Sofia"],
            "series_id": [definition.series_id],
            "facts_id": [fact.facts_id],
            "source_unit": [fact.source_unit.value],
        },
        schema=RowsSchema.polars_schema,
    )
    outcome = RetrievalOutcome(
        outcome_id=stable_id(pair_payload.acquisition_id, definition.series_id, fact.facts_id, "day"),
        series_id=definition.series_id,
        station_id=station,
        product_id=str(product),
        window=window,
        status=OutcomeStatus.SUCCESS,
        facts_ids=(fact.facts_id,),
        retrieved_at=retrieved,
    )
    return ParsedSeries(
        rows_df,
        (definition,),
        (inventory,),
        (outcome,),
        (),
        annotations,
    )


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    provider_config: ProviderConfig,
) -> dict[tuple[str, ProductId], ParsedSeries]:
    """Decode one NIMH daily CSV once into independent per-product ``ParsedSeries`` results."""
    if not pair_payloads:
        raise FatalContractError("bg_nimh payload must contain at least one station-product pair")
    for _, product in pair_payloads:
        _coordinates(product, provider_config)

    obs_time = _calendar_date_from_payload(payload)
    try:
        station_rows = _decode_daily_csv_structure(payload.content)
    except UnsupportedSourceStructureError as error:
        return {
            key: _failed_parsed_series(pair_payload, key[0], key[1], error)
            for key, pair_payload in pair_payloads.items()
        }

    results: dict[tuple[str, ProductId], ParsedSeries] = {}
    for key, pair_payload in pair_payloads.items():
        station, product = key
        results[key] = _build_pair_parsed_series(
            pair_payload,
            station,
            product,
            obs_time,
            station_rows.get(station),
        )
    return results


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Parse one single-pair NIMH daily CSV payload."""
    if len(payload.station_products) != 1:
        raise FatalContractError("bg_nimh parse requires exactly one station-product pair")
    pair = payload.station_products[0]
    return parse_group(payload, {pair: payload}, provider_config)[pair]
