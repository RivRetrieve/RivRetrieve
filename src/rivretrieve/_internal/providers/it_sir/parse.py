"""Columnar Polars CSV parser for Italy (Tuscany) Regione Toscana SIR (``it_sir``) observations."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.it_sir.annotations import IT_SIR_QUALITY_SCHEMA, MISSING_FLAG
from rivretrieve._internal.providers.it_sir.config import ItSirRouteCoordinates, validate_station_id
from rivretrieve._internal.providers.it_sir.series import SERIES_SPECS_BY_PRODUCT, SeriesSpec, source_series
from rivretrieve._internal.source_annotations import AnnotationBundle, ObservationAnnotationTable
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    TimeAxis,
    reuse_known_series,
    stable_id,
)

_PROVIDER_ID = ProviderId("it_sir")
_TIME_ZONE = "unknown"
_STRICT_DATE_RE = r"^\d{2}/\d{2}/\d{4}$"

_EXPECTED_VALUE_HEADER: dict[str, str] = {
    "discharge_daily": '"Portata [mc/s]"',
    "stage_daily": '"Livello [m]"',
    "stage_daily_historical": '"Livello [m]"',
}


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Parse one SIR ``archivio/download.php`` CSV payload into rows, slot annotations, and outcomes."""
    if len(payload.station_products) != 1:
        raise FatalContractError(f"it_sir payload requires a single station-product pair: {payload.station_products!r}")
    station, product = payload.station_products[0]
    validate_station_id(station)
    coords = _validated_coordinates(payload.source_coordinates.value, product, provider_config)
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        axis=TimeAxis.NATIVE,
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    scope = payload.scope or SeriesScope(
        provider_ids=("it_sir",),
        station_ids=(station,),
        product_ids=(str(product),),
    )
    try:
        return _parse_sir_csv(payload, station, product, coords, window, retrieved, scope)
    except UnsupportedSourceStructureError as error:
        reason = str(error)
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, station, str(product), "failed"),
            series_id=None,
            station_id=station,
            product_id=str(product),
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
                "native_id": coords.native_id,
                "outcome_id": outcome.outcome_id,
            },
            provider_id=_PROVIDER_ID,
        )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,), (issue,))


def _validated_coordinates(
    payload_coords: object,
    product: ProductId,
    provider_config: ProviderConfig,
) -> ItSirRouteCoordinates:
    try:
        configured = provider_config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"it_sir product is absent from provider config: {product}") from error
    if not isinstance(configured, ItSirRouteCoordinates):
        raise FatalContractError(f"it_sir configured product lacks ItSirRouteCoordinates: {product}")
    if not isinstance(payload_coords, ItSirRouteCoordinates):
        raise FatalContractError(f"it_sir payload has unsupported coordinate type: {type(payload_coords)!r}")
    if payload_coords != configured:
        raise FatalContractError("it_sir payload coordinates contradict configured product")
    return payload_coords


def _extract_preamble_and_data_bytes(
    raw_bytes: bytes,
    *,
    station: str,
    spec: SeriesSpec,
) -> tuple[str, bytes]:
    """Validate strict UTF-8, SIR preamble ``Codice``, and 3-column table header; return ``(station_name, data)``."""
    if not raw_bytes:
        raise UnsupportedSourceStructureError(f"SIR CSV for station {station} ({spec.native_id}) is empty (0 B)")
    try:
        raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise UnsupportedSourceStructureError(
            f"SIR CSV for station {station} ({spec.native_id}) is not valid UTF-8"
        ) from error

    expected_header = f'"gg/mm/aaaa";{_EXPECTED_VALUE_HEADER[spec.product_id]};"Tipo Dato"'
    station_name: str | None = None
    station_code: str | None = None
    header_end_pos: int | None = None
    pos = 0

    for idx in range(32):
        if pos >= len(raw_bytes):
            break
        nl = raw_bytes.find(b"\n", pos)
        if nl == -1:
            line_bytes = raw_bytes[pos:]
            next_pos = len(raw_bytes)
        else:
            line_bytes = raw_bytes[pos:nl]
            next_pos = nl + 1
        line = line_bytes.rstrip(b"\r").decode("utf-8")
        if idx == 0:
            line = line.lstrip("\ufeff")
        if line == expected_header:
            header_end_pos = next_pos
            break
        if line.startswith('"Stazione";'):
            station_name = line.split(";", 1)[1].strip().strip('"')
        elif line.startswith('"Codice";'):
            station_code = line.split(";", 1)[1].strip().strip('"')
        pos = next_pos

    if header_end_pos is None:
        raise UnsupportedSourceStructureError(
            f"SIR CSV for station {station} ({spec.native_id}) missing expected table header {expected_header!r}"
        )
    if station_code != station:
        raise UnsupportedSourceStructureError(
            f"SIR CSV Codice {station_code!r} does not match requested station {station!r}"
        )
    return (station_name or "", raw_bytes[header_end_pos:])


def _read_strict_three_column_body(data_bytes: bytes, *, station: str, spec: SeriesSpec) -> pl.DataFrame:
    """Validate every non-empty body line has strictly 3 semicolon-separated columns and read via Polars."""
    empty = pl.DataFrame(schema={"date_raw": pl.String, "value_raw": pl.String, "flag_raw": pl.String})
    if not data_bytes.strip():
        return empty

    # Verify exact 3-column structure (strictly 2 semicolons per non-blank line) before Polars parse.
    non_empty_lines: list[bytes] = []
    for line_no, raw_line in enumerate(data_bytes.split(b"\n"), start=1):
        line_no_cr = raw_line.rstrip(b"\r")
        if not line_no_cr.strip():
            continue
        if b"\r" in line_no_cr or line_no_cr.count(b";") != 2:
            raise UnsupportedSourceStructureError(
                f"SIR {spec.native_id} CSV for station {station} line {line_no} does not have exactly 3 columns"
            )
        non_empty_lines.append(line_no_cr)

    if not non_empty_lines:
        return empty

    try:
        raw_df = pl.read_csv(
            b"\n".join(non_empty_lines) + b"\n",
            separator=";",
            has_header=False,
            new_columns=["date_raw", "value_raw", "flag_raw"],
            schema_overrides={"date_raw": pl.String, "value_raw": pl.String, "flag_raw": pl.String},
            null_values=[],
            truncate_ragged_lines=False,
            quote_char=None,
        )
    except pl.exceptions.NoDataError:
        return empty
    except pl.exceptions.PolarsError as error:
        raise UnsupportedSourceStructureError(
            f"Malformed SIR {spec.native_id} CSV body for station {station}: {error}"
        ) from error

    if raw_df.width != 3:
        raise UnsupportedSourceStructureError(
            f"SIR {spec.native_id} CSV for station {station} did not parse into exactly 3 columns"
        )
    return raw_df


def _build_rows_frame(
    *,
    station: str,
    product: ProductId,
    definition: SourceSeries,
    ts: pl.Series,
    vals: pl.Series,
) -> pl.DataFrame:
    fact = definition.facts[0]
    height = ts.len()
    return pl.DataFrame(
        {
            "station_id": pl.repeat(station, height, dtype=pl.String, eager=True),
            "product_id": pl.repeat(str(product), height, dtype=pl.String, eager=True),
            "time": ts,
            "value": vals,
            "time_zone": pl.repeat(_TIME_ZONE, height, dtype=pl.String, eager=True),
            "series_id": pl.repeat(definition.series_id, height, dtype=pl.String, eager=True),
            "facts_id": pl.repeat(fact.facts_id, height, dtype=pl.String, eager=True),
            "source_unit": pl.repeat(fact.source_unit.value, height, dtype=pl.String, eager=True),
        },
        schema=RowsSchema.polars_schema,
    )


def _build_slot_annotations(
    *,
    definition: SourceSeries,
    clipped_ts: pl.Series,
    clipped_measured: pl.Series,
    clipped_flags: pl.Series,
) -> AnnotationBundle:
    """Build ``it_sir.quality`` slot annotations for all clipped slots (empty only when zero slots)."""
    if clipped_ts.is_empty():
        return AnnotationBundle.empty()
    measured_list = clipped_measured.to_list()
    indices: list[int | None] = []
    meas_idx = 0
    for is_measured in measured_list:
        if is_measured:
            indices.append(meas_idx)
            meas_idx += 1
        else:
            indices.append(None)
    table = ObservationAnnotationTable.from_slot_rows(
        schema=IT_SIR_QUALITY_SCHEMA,
        series_id=definition.series_id,
        facts_id=definition.facts[0].facts_id,
        station_id=definition.station_id,
        product_id=definition.product_id,
        times=clipped_ts,
        time_zone=_TIME_ZONE,
        measured=clipped_measured,
        measurement_indices=indices,
        columns={"tipo_dato": clipped_flags},
    )
    return AnnotationBundle(observation_tables={IT_SIR_QUALITY_SCHEMA.schema_id: table})


def _parse_sir_csv(
    payload: Payload,
    station: str,
    product: ProductId,
    coords: ItSirRouteCoordinates,
    window: SeriesWindow,
    retrieved: datetime | None,
    scope: SeriesScope,
) -> ParsedSeries:
    spec = SERIES_SPECS_BY_PRODUCT[coords.product_id]
    station_name, data_bytes = _extract_preamble_and_data_bytes(payload.content, station=station, spec=spec)
    obs_df = _read_strict_three_column_body(data_bytes, station=station, spec=spec)

    evidence = f"source-call:{payload.acquisition_id}"
    definition = reuse_known_series(source_series(station, coords.product_id), payload.known_series)
    fact = definition.facts[0]
    access = f"archivio/download.php?IDST={spec.native_id}"
    empty_rows = pl.DataFrame(schema=RowsSchema.polars_schema)

    if obs_df.is_empty():
        preamble_kind = "blank-preamble" if not station_name else "populated-preamble"
        reason = (
            f"Header-only ({preamble_kind}) SIR {spec.native_id} CSV for station {station} "
            "contains zero observation rows and establishes no covered interval"
        )
        unresolved = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "header-only-unresolved"),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
            window=window,
            status=OutcomeStatus.UNRESOLVED,
            facts_ids=(fact.facts_id,),
            reason=reason,
            retrieved_at=retrieved,
        )
        incomplete_inv = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, definition.series_id, "header-only-inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.INCOMPLETE,
            access=access,
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(empty_rows, (definition,), (incomplete_inv,), (unresolved,))

    date_clean = obs_df["date_raw"].fill_null("").str.strip_chars()
    if bool((~date_clean.str.contains(_STRICT_DATE_RE)).any()):
        raise UnsupportedSourceStructureError(
            f"SIR {spec.native_id} CSV for station {station} contains non-DD/MM/YYYY calendar date"
        )
    ts = date_clean.str.strptime(pl.Datetime("us"), format="%d/%m/%Y", strict=False)
    if ts.null_count() > 0:
        raise UnsupportedSourceStructureError(
            f"SIR {spec.native_id} CSV for station {station} contains invalid calendar date"
        )
    if ts.len() > 1 and bool((ts.diff().slice(1) <= timedelta(0)).any()):
        raise UnsupportedSourceStructureError(
            f"SIR {spec.native_id} CSV for station {station} contains duplicate or out-of-order calendar dates"
        )

    val_clean = obs_df["value_raw"].fill_null("").str.strip_chars()
    flag_clean = obs_df["flag_raw"].fill_null("").str.strip_chars()

    # '@' ("dato mancante") takes precedence over any numeric string; empty value cells are unmeasured.
    # Build aligned slot frame once and validate numeric values on measured slots only.
    slots_df = pl.DataFrame(
        {
            "time": ts,
            "val_clean": val_clean,
            "flag_clean": flag_clean,
        }
    ).select(
        pl.col("time"),
        ((pl.col("val_clean") != "") & (pl.col("flag_clean") != MISSING_FLAG)).alias("measured"),
        pl.when((pl.col("val_clean") != "") & (pl.col("flag_clean") != MISSING_FLAG))
        .then(pl.col("val_clean").str.replace(",", ".", literal=True).cast(pl.Float64, strict=False))
        .otherwise(None)
        .alias("value"),
        pl.when(pl.col("flag_clean") == "").then(None).otherwise(pl.col("flag_clean")).alias("tipo_dato"),
    )
    measured_vals = slots_df.filter(pl.col("measured"))["value"]
    if measured_vals.null_count() > 0 or bool((~measured_vals.is_finite()).any()):
        raise UnsupportedSourceStructureError(
            f"SIR {spec.native_id} CSV for station {station} contains non-numeric or non-finite value"
        )

    # Archive span comes from ALL calendar-date rows (including '@' / 'A' unmeasured rows).
    first_dt = cast("datetime", ts[0])
    last_dt = cast("datetime", ts[-1])
    first_obs_start = datetime.combine(first_dt.date(), time.min)
    covered_end = datetime.combine(last_dt.date(), time.max)

    if covered_end < window.start:
        reason = "Requested interval begins after latest published SIR archive calendar-date row"
        post_only = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "post-only"),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
            window=window,
            status=OutcomeStatus.UNRESOLVED,
            facts_ids=(fact.facts_id,),
            reason=reason,
            retrieved_at=retrieved,
        )
        inv_incomplete = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, definition.series_id, "post-only-inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (fact.facts_id,)),),
            completeness=InventoryCompleteness.INCOMPLETE,
            access=access,
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(empty_rows, (definition,), (inv_incomplete,), (post_only,))

    # Clip BOTH measured rows and slot annotations to fetch_window.
    clipped_slots = slots_df.filter(pl.col("time").is_between(window.start, window.end, closed="both"))
    clipped_measured_df = clipped_slots.filter(pl.col("measured"))

    rows_df = (
        empty_rows
        if clipped_measured_df.is_empty()
        else _build_rows_frame(
            station=station,
            product=product,
            definition=definition,
            ts=clipped_measured_df["time"],
            vals=clipped_measured_df["value"],
        )
    )
    annotations = _build_slot_annotations(
        definition=definition,
        clipped_ts=clipped_slots["time"],
        clipped_measured=clipped_slots["measured"],
        clipped_flags=clipped_slots["tipo_dato"],
    )

    covered_start = min(window.start, first_obs_start)
    covered_window = SeriesWindow(start=covered_start, end=covered_end, axis=TimeAxis.NATIVE)
    archive_status = OutcomeStatus.EMPTY if rows_df.is_empty() else OutcomeStatus.SUCCESS
    outcomes: list[RetrievalOutcome] = [
        RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "interval"),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
            window=covered_window,
            status=archive_status,
            facts_ids=(fact.facts_id,),
            retrieved_at=retrieved,
            coverage="interval",
        )
    ]

    if window.end > covered_end:
        next_day_start = datetime.combine(last_dt.date() + timedelta(days=1), time.min)
        post_start = max(window.start, next_day_start)
        if post_start <= window.end:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, "post"),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=str(product),
                    window=SeriesWindow(start=post_start, end=window.end, axis=TimeAxis.NATIVE),
                    status=OutcomeStatus.UNRESOLVED,
                    facts_ids=(fact.facts_id,),
                    reason="Requested interval extends beyond latest published SIR archive calendar-date row",
                    retrieved_at=retrieved,
                )
            )

    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, definition.series_id, "archive-inventory"),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (fact.facts_id,)),),
        completeness=InventoryCompleteness.COMPLETE,
        access=access,
        origin="response",
        acquired_at=retrieved,
        window=covered_window,
        evidence=(evidence,),
    )
    return ParsedSeries(
        rows_df,
        (definition,),
        (inventory,),
        tuple(outcomes),
        (),
        annotations,
    )


__all__ = ["parse"]
