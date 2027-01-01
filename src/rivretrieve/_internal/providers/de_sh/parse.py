"""Decode LfU SH static observation CSV payloads into rows, slot annotations, and archive outcomes."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.source_annotations import AnnotationBundle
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
    stable_id,
)

from .annotations import build_observation_annotations
from .config import DeShRouteCoordinates, validate_station_id
from .plugin import PROVIDER_ID
from .series import PRODUCT_SPECS, ParsedDeShStream, parse_observation_csv

_ONE_US = timedelta(microseconds=1)


def _validated_coordinates(
    payload_coords: object,
    product: ProductId,
    provider_config: ProviderConfig,
) -> DeShRouteCoordinates:
    product_cfg = provider_config.products.get(product)
    if product_cfg is None:
        raise FatalContractError(f"{PROVIDER_ID} product is absent from provider config: {product!r}")
    configured = product_cfg.coordinates.value
    if not isinstance(configured, DeShRouteCoordinates) or configured.product_id != str(product):
        raise FatalContractError(f"{PROVIDER_ID} configured product lacks DeShRouteCoordinates: {product!r}")
    if not isinstance(payload_coords, DeShRouteCoordinates):
        raise FatalContractError(f"{PROVIDER_ID} payload has unsupported coordinate type: {type(payload_coords)!r}")
    if payload_coords != configured:
        raise FatalContractError(
            f"{PROVIDER_ID} payload coordinates {payload_coords!r} contradict configured {configured!r}"
        )
    return payload_coords


def _bound_start(ts: datetime, axis: ClippingAxis) -> datetime:
    if axis is ClippingAxis.CALENDAR_DATE:
        return datetime.combine(ts.date(), time.min)
    return ts


def _bound_end(ts: datetime, axis: ClippingAxis) -> datetime:
    if axis is ClippingAxis.CALENDAR_DATE:
        return datetime.combine(ts.date(), time.max)
    return ts


def _file_archive_bounds(streams: tuple[ParsedDeShStream, ...]) -> tuple[datetime, datetime]:
    first_start: datetime | None = None
    last_end: datetime | None = None
    for stream in streams:
        slot_times = stream.annotations.rows["time"]
        axis = stream.series.facts[0].clipping_axis
        stream_first = _bound_start(cast("datetime", slot_times[0]), axis)
        stream_last = _bound_end(cast("datetime", slot_times[-1]), axis)
        if first_start is None or stream_first < first_start:
            first_start = stream_first
        if last_end is None or stream_last > last_end:
            last_end = stream_last
    if first_start is None or last_end is None:
        raise FatalContractError(f"{PROVIDER_ID} archive bounds require at least one parsed stream")
    return first_start, last_end


def _build_rows_frame(
    native_frame: pl.DataFrame,
    *,
    series: SourceSeries,
) -> pl.DataFrame:
    if native_frame.is_empty():
        return pl.DataFrame(schema=RowsSchema.polars_schema)
    fact = series.facts[0]
    source_unit = fact.source_unit.value
    if source_unit is None:
        raise FatalContractError(f"{PROVIDER_ID} series {series.series_id!r} lacks known source_unit")
    return build_rows_frame(
        station_id=series.station_id,
        product_id=series.product_id,
        times=native_frame["time"],
        values=native_frame["value"],
        time_zone=native_frame["time_zone"],
        series_id=series.series_id,
        facts_id=fact.facts_id,
        source_unit=source_unit,
    )


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Parse one LfU SH static observation CSV into rows, slot annotations, and bounded archive outcomes."""
    if len(payload.station_products) != 1:
        raise FatalContractError(
            f"{PROVIDER_ID} payload requires a single (station, product) pair: {payload.station_products!r}"
        )
    raw_station, product = payload.station_products[0]
    station = validate_station_id(raw_station)
    coords = _validated_coordinates(payload.source_coordinates.value, product, provider_config)
    product_str = str(product)
    spec = PRODUCT_SPECS[product_str]

    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        axis=TimeAxis.NATIVE,
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    evidence = f"source-call:{payload.acquisition_id}"
    # One CSV establishes full pair membership across all valueType streams; use unrestricted pair scope.
    pair_scope = SeriesScope(
        provider_ids=(str(PROVIDER_ID),),
        station_ids=(station,),
        product_ids=(product_str,),
    )
    empty_rows = pl.DataFrame(schema=RowsSchema.polars_schema)

    try:
        parsed_csv = parse_observation_csv(
            payload.content,
            station_id=station,
            product_id=product_str,
            known_series=payload.known_series,
        )
    except UnsupportedSourceStructureError as error:
        reason = str(error)
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, station, product_str, "failed"),
            series_id=None,
            station_id=station,
            product_id=product_str,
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
                "product_id": product_str,
                "outcome_id": outcome.outcome_id,
            },
            provider_id=PROVIDER_ID,
        )
        return ParsedSeries(empty_rows, (), (), (outcome,), (issue,))

    if not parsed_csv.streams:
        reason = (
            f"Header-only LfU SH {product_str} CSV for station {station} contains zero observation rows "
            "and establishes no covered interval"
        )
        unresolved = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, station, product_str, "header-only-unresolved"),
            series_id=None,
            station_id=station,
            product_id=product_str,
            window=window,
            status=OutcomeStatus.UNRESOLVED,
            reason=reason,
            retrieved_at=retrieved,
        )
        incomplete_inv = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, station, product_str, "header-only-inventory"),
            scope=pair_scope,
            members=(),
            completeness=InventoryCompleteness.INCOMPLETE,
            access=f"{coords.product_id}_{coords.suffix}_messwerte.csv",
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(empty_rows, (), (incomplete_inv,), (unresolved,))

    all_series = tuple(stream.series for stream in parsed_csv.streams)
    member_ids = tuple(item.series_id for item in all_series)
    member_facts = tuple((item.series_id, (item.facts[0].facts_id,)) for item in all_series)
    file_first_start, file_last_end = _file_archive_bounds(parsed_csv.streams)

    if file_last_end < window.start:
        reason = (
            f"Requested interval starting {window.start.isoformat()} begins after latest published "
            f"LfU SH {product_str} row at {file_last_end.isoformat()}"
        )
        post_only_outcomes = tuple(
            RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, item.series_id, item.facts[0].facts_id, "post-only"),
                series_id=item.series_id,
                station_id=station,
                product_id=product_str,
                window=window,
                status=OutcomeStatus.UNRESOLVED,
                facts_ids=(item.facts[0].facts_id,),
                reason=reason,
                retrieved_at=retrieved,
            )
            for item in all_series
        )
        incomplete_inv = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, station, product_str, "post-only-inventory"),
            scope=pair_scope,
            members=member_ids,
            member_facts=member_facts,
            completeness=InventoryCompleteness.INCOMPLETE,
            access=f"{coords.product_id}_{coords.suffix}_messwerte.csv",
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
            reason=reason,
        )
        return ParsedSeries(empty_rows, all_series, (incomplete_inv,), post_only_outcomes)

    covered_window = SeriesWindow(
        start=min(window.start, file_first_start),
        end=file_last_end,
        axis=TimeAxis.NATIVE,
    )
    post_start = max(window.start, file_last_end + _ONE_US) if window.end > file_last_end else None
    has_post_tail = post_start is not None and post_start <= window.end

    row_frames: list[pl.DataFrame] = []
    stream_bundles: list[AnnotationBundle] = []
    row_offsets: list[int] = []
    outcomes: list[RetrievalOutcome] = []
    total_measured = 0
    status_col = spec.status_field

    for stream in parsed_csv.streams:
        item = stream.series
        fact = item.facts[0]

        clipped_native = stream.native_frame.filter(pl.col("time").is_between(window.start, window.end, closed="both"))
        clipped_slots = stream.annotations.rows.filter(
            pl.col("time").is_between(window.start, window.end, closed="both")
        )

        if clipped_native.height > 0:
            row_frames.append(_build_rows_frame(clipped_native, series=item))

        if clipped_slots.height > 0:
            slot_times = cast("list[datetime]", clipped_slots["time"].to_list())
            slot_measured = cast("list[bool]", clipped_slots["measured"].to_list())
            slot_statuses = cast("list[int]", clipped_slots[status_col].to_list())
            slot_indices: list[int | None] = []
            local_idx = 0
            for is_measured in slot_measured:
                if is_measured:
                    slot_indices.append(local_idx)
                    local_idx += 1
                else:
                    slot_indices.append(None)
            if local_idx != clipped_native.height:
                raise FatalContractError(
                    f"{PROVIDER_ID} measured slot count ({local_idx}) disagrees with clipped rows ({clipped_native.height})"
                )
            ann_table = build_observation_annotations(
                product_str,
                series_id=item.series_id,
                facts_id=fact.facts_id,
                station_id=station,
                times=slot_times,
                measured=slot_measured,
                measurement_indices=slot_indices,
                statuses=slot_statuses,
            )
            stream_bundles.append(AnnotationBundle(observation_tables={ann_table.schema.schema_id: ann_table}))
            row_offsets.append(total_measured)

        total_measured += clipped_native.height

        primary_status = OutcomeStatus.SUCCESS if clipped_native.height > 0 else OutcomeStatus.EMPTY
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, item.series_id, fact.facts_id, "interval"),
                series_id=item.series_id,
                station_id=station,
                product_id=product_str,
                window=covered_window,
                status=primary_status,
                facts_ids=(fact.facts_id,),
                retrieved_at=retrieved,
                coverage="interval",
            )
        )
        if has_post_tail and post_start is not None:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(payload.acquisition_id, item.series_id, fact.facts_id, "post"),
                    series_id=item.series_id,
                    station_id=station,
                    product_id=product_str,
                    window=SeriesWindow(start=post_start, end=window.end, axis=TimeAxis.NATIVE),
                    status=OutcomeStatus.UNRESOLVED,
                    facts_ids=(fact.facts_id,),
                    reason=(
                        f"Requested interval extends beyond latest published LfU SH {product_str} "
                        f"row at {file_last_end.isoformat()}"
                    ),
                    retrieved_at=retrieved,
                )
            )

    rows_df = empty_rows if not row_frames else (row_frames[0] if len(row_frames) == 1 else pl.concat(row_frames))
    if not stream_bundles:
        annotations = AnnotationBundle.empty()
    elif len(stream_bundles) == 1:
        annotations = stream_bundles[0]
    else:
        identity_map = {idx: idx for idx in range(total_measured)}
        annotations = AnnotationBundle.merge_sorted(
            stream_bundles,
            row_offsets=row_offsets,
            old_to_new=identity_map,
        )

    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, station, product_str, "archive-inventory"),
        scope=pair_scope,
        members=member_ids,
        member_facts=member_facts,
        completeness=InventoryCompleteness.COMPLETE,
        access=f"{coords.product_id}_{coords.suffix}_messwerte.csv",
        origin="response",
        acquired_at=retrieved,
        window=covered_window,
        evidence=(evidence,),
    )
    return ParsedSeries(
        rows_df,
        all_series,
        (inventory,),
        tuple(outcomes),
        (),
        annotations,
    )


__all__ = ["parse"]
