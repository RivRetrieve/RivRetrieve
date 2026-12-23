"""Columnar Polars CSV parser for Sweden SMHI HydroObs (``se_smhi``) observation payloads."""

from __future__ import annotations

from calendar import monthrange
from datetime import datetime, time, timedelta
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.se_smhi.annotations import QUALITY_CODES, SE_SMHI_QUALITY_SCHEMA
from rivretrieve._internal.providers.se_smhi.config import SeSmhiRouteCoordinates, validate_station_id
from rivretrieve._internal.providers.se_smhi.series import SERIES_SPECS_BY_PRODUCT, SeriesSpec, source_series
from rivretrieve._internal.source_annotations import AnnotationBundle, ObservationAnnotationTable
from rivretrieve._internal.source_series import (
    ClippingAxis,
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

_PROVIDER_ID = ProviderId("se_smhi")
_VALID_QUALITY_CODES: frozenset[str] = frozenset(QUALITY_CODES.keys())

_EXPECTED_COL0_BY_PRODUCT: dict[str, str] = {
    "discharge_daily": "Datum (svensk sommartid)",
    "discharge_15min": "Datum Tid (UTC)",
    "discharge_monthly": "Månad",
    "water_temperature": "Datum (svensk sommartid)",
}

_DATE_RE = r"^\d{4}-\d{2}-\d{2}$"
_DATETIME_RE = r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$"
_MONTH_RE = r"^\d{4}-\d{2}$"


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Parse one SMHI HydroObs CSV payload into rows, quality annotations, and bounded outcomes."""
    if len(payload.station_products) != 1:
        raise FatalContractError(
            f"se_smhi payload requires a single station-product pair: {payload.station_products!r}"
        )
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
        provider_ids=("se_smhi",),
        station_ids=(station,),
        product_ids=(str(product),),
    )
    try:
        return _parse_smhi_csv(payload, station, product, coords, window, retrieved, scope)
    except UnsupportedSourceStructureError as error:
        reason = str(error)
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, station, str(product), coords.period, "failed"),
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
                "period": coords.period,
                "outcome_id": outcome.outcome_id,
            },
            provider_id=_PROVIDER_ID,
        )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,), (issue,))


def _validated_coordinates(
    payload_coords: object,
    product: ProductId,
    provider_config: ProviderConfig,
) -> SeSmhiRouteCoordinates:
    try:
        configured = provider_config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"se_smhi product is absent from provider config: {product}") from error
    if not isinstance(configured, SeSmhiRouteCoordinates):
        raise FatalContractError(f"se_smhi configured product lacks SeSmhiRouteCoordinates: {product}")
    if not isinstance(payload_coords, SeSmhiRouteCoordinates):
        raise FatalContractError(f"se_smhi payload has unsupported coordinate type: {type(payload_coords)!r}")
    if payload_coords.product_id != configured.product_id or payload_coords.parameter_id != configured.parameter_id:
        raise FatalContractError("se_smhi payload coordinates contradict configured product")
    return payload_coords


def _extract_preamble_and_data_bytes(
    raw_bytes: bytes,
    *,
    station: str,
    spec: SeriesSpec,
) -> bytes:
    """Validate SMHI CSV UTF-8 encoding, preamble metadata, and 3-column header; return body bytes after header."""
    if not raw_bytes:
        raise UnsupportedSourceStructureError(
            f"SMHI CSV for station {station} param {spec.parameter_id} is empty (0 B)"
        )
    # Strip UTF-8 BOM if present and validate UTF-8 strictly before scanning preamble offsets.
    body = raw_bytes[3:] if raw_bytes.startswith(b"\xef\xbb\xbf") else raw_bytes
    # Validate UTF-8 strictly across the full payload (fast C-level UTF-8 check).
    try:
        body.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise UnsupportedSourceStructureError(
            f"SMHI CSV for station {station} param {spec.parameter_id} is not valid UTF-8"
        ) from error

    # Walk preamble lines (typically 7 lines, capped to first 32 lines) by scanning newline offsets.
    preamble_lines: list[str] = []
    pos = 0
    header_end_pos: int | None = None
    expected_col0 = _EXPECTED_COL0_BY_PRODUCT[spec.product_id]
    expected_header3 = (expected_col0, spec.smhi_title, "Kvalitet")

    for _ in range(32):
        if pos >= len(body):
            break
        nl = body.find(b"\n", pos)
        if nl == -1:
            line_bytes = body[pos:]
            next_pos = len(body)
        else:
            line_bytes = body[pos:nl]
            next_pos = nl + 1
        line = line_bytes.rstrip(b"\r").decode("utf-8")
        parts = line.split(";")
        if len(parts) >= 3 and (parts[0], parts[1], parts[2]) == expected_header3:
            header_end_pos = next_pos
            break
        preamble_lines.append(line)
        pos = next_pos

    if header_end_pos is None:
        raise UnsupportedSourceStructureError(
            f"SMHI CSV for station {station} param {spec.parameter_id} missing expected header {expected_header3!r}"
        )

    # Validate StationsId and Parameternamn/Enhet in preamble.
    station_id_found: str | None = None
    param_found: tuple[str, str] | None = None
    for idx, line in enumerate(preamble_lines):
        if line.startswith("Stationsnamn;StationsId;") and idx + 1 < len(preamble_lines):
            vals = preamble_lines[idx + 1].split(";")
            if len(vals) >= 2:
                station_id_found = vals[1].strip()
        elif line == "Parameternamn;Enhet" and idx + 1 < len(preamble_lines):
            vals = preamble_lines[idx + 1].split(";")
            if len(vals) >= 2:
                param_found = (vals[0].strip(), vals[1].strip())

    if station_id_found != station:
        raise UnsupportedSourceStructureError(
            f"SMHI CSV StationsId {station_id_found!r} does not match requested station {station!r}"
        )
    if param_found != (spec.smhi_title, spec.source_unit):
        raise UnsupportedSourceStructureError(
            f"SMHI CSV parameter/unit {param_found!r} does not match expected {(spec.smhi_title, spec.source_unit)!r}"
        )
    return body[header_end_pos:]


def _read_observation_columns(data_bytes: bytes, *, station: str, spec: SeriesSpec) -> pl.DataFrame:
    """Read the first three semicolon-delimited columns after the SMHI observation header."""
    empty = pl.DataFrame(schema={"time_raw": pl.String, "value_raw": pl.String, "quality": pl.String})
    if not data_bytes.strip():
        return empty

    # Pre-check that at least one non-empty line exists; Polars parses 2M+ rows in ~100ms.
    try:
        raw_df = pl.read_csv(
            data_bytes,
            separator=";",
            has_header=False,
            columns=[0, 1, 2],
            new_columns=["time_raw", "value_raw", "quality"],
            schema_overrides={"time_raw": pl.String, "value_raw": pl.String, "quality": pl.String},
            extra_columns="ignore",
            null_values=[],
            truncate_ragged_lines=True,
            quote_char=None,
            skip_rows_after_header=0,
        )
    except pl.exceptions.NoDataError:
        return empty
    except pl.exceptions.PolarsError as error:
        raise UnsupportedSourceStructureError(
            f"Malformed SMHI CSV body for station {station} param {spec.parameter_id}: {error}"
        ) from error

    if raw_df.is_empty():
        return empty

    # Drop SMHI legend/note-only rows where all three observation columns are blank (lines starting with ';;;').
    is_legend = (
        (pl.col("time_raw").fill_null("").str.strip_chars() == "")
        & (pl.col("value_raw").fill_null("").str.strip_chars() == "")
        & (pl.col("quality").fill_null("").str.strip_chars() == "")
    )
    obs_df = raw_df.filter(~is_legend)
    if obs_df.is_empty():
        return empty

    # Any surviving row with null (truncated <3 columns) or blank timestamp/value/quality is malformed.
    if (
        obs_df["time_raw"].null_count() > 0
        or obs_df["value_raw"].null_count() > 0
        or obs_df["quality"].null_count() > 0
    ):
        raise UnsupportedSourceStructureError(
            f"Truncated SMHI CSV row (<3 columns) for station {station} param {spec.parameter_id}"
        )
    return obs_df


def _parse_timestamps(time_col: pl.Series, *, station: str, spec: SeriesSpec) -> pl.Series:
    stripped = time_col.str.strip_chars()
    if spec.product_id in ("discharge_daily", "water_temperature"):
        if bool((~stripped.str.contains(_DATE_RE)).any()):
            raise UnsupportedSourceStructureError(
                f"SMHI {spec.product_id} CSV for station {station} contains non-YYYY-MM-DD date"
            )
        parsed = stripped.str.strptime(pl.Date, "%Y-%m-%d", strict=False).cast(pl.Datetime("us"))
    elif spec.product_id == "discharge_15min":
        if bool((~stripped.str.contains(_DATETIME_RE)).any()):
            raise UnsupportedSourceStructureError(
                f"SMHI discharge_15min CSV for station {station} contains non-YYYY-MM-DD HH:MM:SS timestamp"
            )
        parsed = stripped.str.strptime(pl.Datetime("us"), "%Y-%m-%d %H:%M:%S", strict=False)
    else:
        if bool((~stripped.str.contains(_MONTH_RE)).any()):
            raise UnsupportedSourceStructureError(
                f"SMHI discharge_monthly CSV for station {station} contains non-YYYY-MM month label"
            )
        parsed = (stripped + "-01").str.strptime(pl.Date, "%Y-%m-%d", strict=False).cast(pl.Datetime("us"))

    if parsed.null_count() > 0:
        raise UnsupportedSourceStructureError(
            f"SMHI {spec.product_id} CSV for station {station} contains invalid calendar date/timestamp"
        )
    if parsed.len() > 1 and bool((parsed.diff().drop_nulls() <= timedelta(0)).any()):
        raise UnsupportedSourceStructureError(
            f"SMHI {spec.product_id} CSV for station {station} contains non-increasing or duplicate timestamps"
        )
    return parsed


def _calendar_start(ts: datetime, axis: ClippingAxis) -> datetime:
    if axis is ClippingAxis.CALENDAR_DATE:
        return datetime.combine(ts.date(), time.min)
    if axis is ClippingAxis.CALENDAR_MONTH:
        return datetime(ts.year, ts.month, 1, 0, 0)
    return ts


def _calendar_end(ts: datetime, axis: ClippingAxis) -> datetime:
    if axis is ClippingAxis.CALENDAR_DATE:
        return datetime.combine(ts.date(), time.max)
    if axis is ClippingAxis.CALENDAR_MONTH:
        last_day = monthrange(ts.year, ts.month)[1]
        return datetime(ts.year, ts.month, last_day, 23, 59, 59, 999999)
    return ts


def _next_after(bound: datetime, axis: ClippingAxis) -> datetime:
    if axis is ClippingAxis.CALENDAR_DATE:
        return datetime.combine(bound.date() + timedelta(days=1), time.min)
    if axis is ClippingAxis.CALENDAR_MONTH:
        if bound.month == 12:
            return datetime(bound.year + 1, 1, 1, 0, 0)
        return datetime(bound.year, bound.month + 1, 1, 0, 0)
    return bound + timedelta(microseconds=1)


def _row_time_zone(spec: SeriesSpec) -> str:
    return spec.time_zone if spec.time_zone is not None else "unknown"


def build_quality_annotations(rows_df: pl.DataFrame, quality_col: pl.Series) -> AnnotationBundle:
    """Build the ``se_smhi.quality`` observation annotation bundle aligned 1:1 to ``rows_df``."""
    if rows_df.is_empty():
        return AnnotationBundle.empty()
    table = ObservationAnnotationTable.from_measured_rows(
        schema=SE_SMHI_QUALITY_SCHEMA,
        rows=rows_df,
        columns={"quality": quality_col},
    )
    return AnnotationBundle(observation_tables={SE_SMHI_QUALITY_SCHEMA.schema_id: table})


def _build_rows_frame(
    *,
    station: str,
    product: ProductId,
    definition: SourceSeries,
    ts: pl.Series,
    vals: pl.Series,
    tz: str,
) -> pl.DataFrame:
    fact = definition.facts[0]
    height = ts.len()
    return pl.DataFrame(
        {
            "station_id": pl.repeat(station, height, dtype=pl.String, eager=True),
            "product_id": pl.repeat(str(product), height, dtype=pl.String, eager=True),
            "time": ts,
            "value": vals,
            "time_zone": pl.repeat(tz, height, dtype=pl.String, eager=True),
            "series_id": pl.repeat(definition.series_id, height, dtype=pl.String, eager=True),
            "facts_id": pl.repeat(fact.facts_id, height, dtype=pl.String, eager=True),
            "source_unit": pl.repeat(fact.source_unit.value, height, dtype=pl.String, eager=True),
        },
        schema=RowsSchema.polars_schema,
    )


def _parse_smhi_csv(
    payload: Payload,
    station: str,
    product: ProductId,
    coords: SeSmhiRouteCoordinates,
    window: SeriesWindow,
    retrieved: datetime | None,
    scope: SeriesScope,
) -> ParsedSeries:
    spec = SERIES_SPECS_BY_PRODUCT[coords.product_id]
    data_bytes = _extract_preamble_and_data_bytes(payload.content, station=station, spec=spec)
    obs_df = _read_observation_columns(data_bytes, station=station, spec=spec)

    evidence = f"source-call:{payload.acquisition_id}"
    definition = reuse_known_series(source_series(station, coords.product_id), payload.known_series)
    fact = definition.facts[0]
    tz = _row_time_zone(spec)
    empty_rows = pl.DataFrame(schema=RowsSchema.polars_schema)

    if obs_df.is_empty():
        if coords.period != "corrected-archive":
            # Header-only rolling CSV establishes no coverage and must not emit EMPTY over an archive interval.
            return ParsedSeries(empty_rows, (definition,), (), (), ())
        reason = (
            f"Header-only SMHI corrected-archive CSV for station {station} param {spec.parameter_id} "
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
            access=f"parameter/{spec.parameter_id}/period/{coords.period}",
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(empty_rows, (definition,), (incomplete_inv,), (unresolved,))

    ts = _parse_timestamps(obs_df["time_raw"], station=station, spec=spec)

    val_str = obs_df["value_raw"].str.strip_chars()
    if bool((val_str == "").any()):
        raise UnsupportedSourceStructureError(
            f"SMHI {spec.product_id} CSV for station {station} contains blank numeric observation cell"
        )
    vals = val_str.cast(pl.Float64, strict=False)
    if vals.null_count() > 0 or bool((~vals.is_finite()).any()):
        raise UnsupportedSourceStructureError(
            f"SMHI {spec.product_id} CSV for station {station} contains non-numeric or non-finite value"
        )

    quals = obs_df["quality"].str.strip_chars()
    if bool((~quals.is_in(list(_VALID_QUALITY_CODES))).any()):
        raise UnsupportedSourceStructureError(
            f"SMHI {spec.product_id} CSV for station {station} contains unrecognized quality code"
        )

    first_obs = cast("datetime", ts[0])
    last_obs = cast("datetime", ts[-1])

    # Filter rows and quality column to the requested fetch_window after establishing full-CSV bounds.
    in_window_mask = ts.is_between(window.start, window.end, closed="both")
    clipped_ts = ts.filter(in_window_mask)
    clipped_vals = vals.filter(in_window_mask)
    clipped_quals = quals.filter(in_window_mask)

    if coords.period != "corrected-archive":
        if clipped_ts.is_empty():
            return ParsedSeries(empty_rows, (definition,), (), (), ())
        rows_df = _build_rows_frame(
            station=station, product=product, definition=definition, ts=clipped_ts, vals=clipped_vals, tz=tz
        )
        first_clipped = cast("datetime", clipped_ts[0])
        last_clipped = cast("datetime", clipped_ts[-1])
        obs_start = _calendar_start(first_clipped, fact.clipping_axis)
        obs_end = _calendar_end(last_clipped, fact.clipping_axis)
        obs_keys = tuple(dict.fromkeys((fact.facts_id, t, tz) for t in clipped_ts.to_list()))
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id, coords.period, "obs"),
            series_id=definition.series_id,
            station_id=station,
            product_id=str(product),
            window=SeriesWindow(start=obs_start, end=obs_end, axis=TimeAxis.NATIVE),
            status=OutcomeStatus.SUCCESS,
            facts_ids=(fact.facts_id,),
            retrieved_at=retrieved,
            coverage="observations",
            observation_keys=obs_keys,
        )
        # Rolling payloads emit no InventorySnapshot so they never shadow corrected-archive's COMPLETE snapshot.
        return ParsedSeries(
            rows_df,
            (definition,),
            (),
            (outcome,),
            (),
            build_quality_annotations(rows_df, clipped_quals),
        )

    # corrected-archive: bounded interval [min(window.start, first_obs_start), covered_end] + post-tail UNRESOLVED.
    first_obs_start = _calendar_start(first_obs, fact.clipping_axis)
    covered_end = _calendar_end(last_obs, fact.clipping_axis)

    if covered_end < window.start:
        # Entire published archive ended strictly before the requested window -> UNRESOLVED only.
        reason = "Requested interval begins after latest published SMHI corrected-archive observation"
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
            access=f"parameter/{spec.parameter_id}/period/corrected-archive",
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(empty_rows, (definition,), (inv_incomplete,), (post_only,))

    covered_start = min(window.start, first_obs_start)
    covered_window = SeriesWindow(start=covered_start, end=covered_end, axis=TimeAxis.NATIVE)
    rows_df = (
        empty_rows
        if clipped_ts.is_empty()
        else _build_rows_frame(
            station=station, product=product, definition=definition, ts=clipped_ts, vals=clipped_vals, tz=tz
        )
    )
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
        post_start = max(window.start, _next_after(covered_end, fact.clipping_axis))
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
                    reason="Requested interval extends beyond latest published SMHI corrected-archive observation",
                    retrieved_at=retrieved,
                )
            )

    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, definition.series_id, "archive-inventory"),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (fact.facts_id,)),),
        completeness=InventoryCompleteness.COMPLETE,
        access=f"parameter/{spec.parameter_id}/period/corrected-archive",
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
        build_quality_annotations(rows_df, clipped_quals),
    )


__all__ = [
    "build_quality_annotations",
    "parse",
]
