"""Single-pass JSON parser and 1:1 settlement for Italy (Lombardy) ``it_lombardia`` Socrata payloads."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema, UnknownOriginFact
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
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

from .plugin import PROVIDER_ID
from .series import SERIES_SPECS_BY_PRODUCT, parse_socrata_rows, source_series


def empty_rows_frame() -> pl.DataFrame:
    """Return an empty Polars frame matching ``RowsSchema``."""
    return pl.DataFrame(schema=RowsSchema.polars_schema)


def window_from_payload(payload: Payload) -> SeriesWindow:
    """Build the ``SeriesWindow`` corresponding to ``payload.fetch_window``."""
    return SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        axis=payload.acquisition_axis,
    )


def retrieved_at_from_payload(payload: Payload) -> datetime | None:
    """Return UTC retrieval timestamp from ``payload.origin`` when known."""
    value = payload.origin.retrieved_at
    return None if isinstance(value, UnknownOriginFact) else value


def resolve_sensor_id(
    station_id: str,
    product_id: ProductId | str,
    sensor_ids: Mapping[str, Mapping[str, str]],
) -> str:
    """Resolve the verified ``idsensore`` string for ``(station_id, product_id)`` or fail fast."""
    product_str = str(product_id)
    spec = SERIES_SPECS_BY_PRODUCT.get(product_str)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product {product_str!r}")
    station_entry = sensor_ids.get(station_id)
    if station_entry is None:
        raise FatalContractError(f"No verified {PROVIDER_ID} sensor mapping for station {station_id!r}")
    raw_sensor = station_entry.get(spec.quantity)
    if not isinstance(raw_sensor, str) or not raw_sensor.strip() or raw_sensor != raw_sensor.strip():
        raise FatalContractError(
            f"No verified {PROVIDER_ID} {spec.quantity!r} sensor mapping for station {station_id!r}"
        )
    if any(ch in raw_sensor for ch in ("'", "\r", "\n")):
        raise FatalContractError(f"Unsafe {PROVIDER_ID} sensor identifier {raw_sensor!r} for station {station_id!r}")
    return raw_sensor


def decode_socrata_rows_payload(content: bytes) -> list[Mapping[str, object]]:
    """Decode one Socrata SODA 2.1 JSON array response body strictly."""
    try:
        decoded = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} Socrata payload is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(decoded, list):
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} Socrata payload must be a JSON array, got {type(decoded).__name__}"
        )
    rows: list[Mapping[str, object]] = []
    for index, item in enumerate(decoded):
        if not isinstance(item, Mapping):
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} Socrata payload row {index} must be a JSON object, got {type(item).__name__}"
            )
        rows.append(cast("Mapping[str, object]", item))
    return rows


def partition_socrata_rows(
    raw_rows: Sequence[Mapping[str, object]],
    expected_by_sensor: Mapping[str, tuple[str, ProductId]],
) -> dict[tuple[str, ProductId], list[Mapping[str, object]]]:
    """Partition decoded Socrata rows by ``idsensore`` failing closed on missing or unexpected IDs."""
    partitioned: dict[tuple[str, ProductId], list[Mapping[str, object]]] = {}
    for index, row in enumerate(raw_rows):
        raw_sensor = row.get("idsensore")
        if not isinstance(raw_sensor, str) or not raw_sensor.strip():
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} Socrata row {index} missing or blank idsensore: {raw_sensor!r}"
            )
        sensor_id = raw_sensor.strip()
        pair = expected_by_sensor.get(sensor_id)
        if pair is None:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} Socrata row {index} idsensore {sensor_id!r} falls outside requested batch"
            )
        partitioned.setdefault(pair, []).append(row)
    return partitioned


def build_consumer_settlement(
    *,
    station: str,
    product: ProductId,
    window: SeriesWindow,
    observed: bool,
    known_series: Sequence[SourceSeries],
    acquisition_id: str,
    calls: tuple[str, ...],
    retrieved_at: datetime | None,
    emit_observed_success: bool = True,
) -> tuple[SourceSeries, InventorySnapshot, tuple[RetrievalOutcome, ...]]:
    """Build complete-window 1:1 inventory and ``SUCCESS``/``EMPTY`` settlement for one consumer.

    ``it_lombardia`` has a deterministic 1:1 ``SourceSeries`` per
    ``(station, product)`` from mapping. When ``emit_observed_success=False``,
    per-page ``SUCCESS`` outcomes were already emitted during pagination and
    only unseen consumers emit ``EMPTY``.
    """
    product_str = str(product)
    definition = reuse_known_series(source_series(station, product_str), tuple(known_series))
    inventory_scope = SeriesScope(
        provider_ids=(PROVIDER_ID,),
        station_ids=(station,),
        product_ids=(product_str,),
    )
    evidence = tuple(f"source-call:{call_id}" for call_id in calls) if calls else (f"source-call:{acquisition_id}",)
    members = (definition.series_id,) if observed else ()
    member_facts = ((definition.series_id, tuple(f.facts_id for f in definition.facts)),) if observed else ()
    inventory = InventorySnapshot(
        snapshot_id=stable_id(acquisition_id, station, product_str, "inventory", *calls),
        scope=inventory_scope,
        members=members,
        member_facts=member_facts,
        completeness=InventoryCompleteness.COMPLETE,
        access=product_str,
        origin="response",
        acquired_at=retrieved_at,
        window=window,
        evidence=evidence,
    )

    outcomes: list[RetrievalOutcome] = []
    if observed:
        if emit_observed_success:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acquisition_id, station, product_str, definition.series_id, "success", *calls),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=product_str,
                    window=window,
                    status=OutcomeStatus.SUCCESS,
                    facts_ids=tuple(f.facts_id for f in definition.facts),
                    reason=None,
                    retrieved_at=retrieved_at,
                    calls=calls,
                )
            )
    else:
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(acquisition_id, station, product_str, definition.series_id, "empty", *calls),
                series_id=definition.series_id,
                station_id=station,
                product_id=product_str,
                window=window,
                status=OutcomeStatus.EMPTY,
                facts_ids=tuple(f.facts_id for f in definition.facts),
                reason=None,
                retrieved_at=retrieved_at,
                calls=calls,
            )
        )
    return definition, inventory, tuple(outcomes)


def _failed_parsed(payload: Payload, station: str, product: ProductId, reason: str) -> ParsedSeries:
    product_str = str(product)
    outcome = RetrievalOutcome(
        outcome_id=stable_id(payload.acquisition_id, station, product_str, "failed"),
        series_id=None,
        station_id=station,
        product_id=product_str,
        window=window_from_payload(payload),
        status=OutcomeStatus.FAILED,
        reason=reason,
        retrieved_at=retrieved_at_from_payload(payload),
        calls=(payload.acquisition_id,),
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
    return ParsedSeries(empty_rows_frame(), (), (), (outcome,), (issue,))


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
    *,
    sensor_ids: Mapping[str, Mapping[str, str]],
) -> Mapping[tuple[str, ProductId], ParsedSeries]:
    """Decode one shared ``it_lombardia`` Socrata response once into per-pair ``ParsedSeries``."""
    del config
    if not pair_payloads:
        raise FatalContractError(f"{PROVIDER_ID} parse_group() requires at least one (station, product) pair")

    expected_by_sensor: dict[str, tuple[str, ProductId]] = {}
    sensor_by_pair: dict[tuple[str, ProductId], str] = {}
    for pair in pair_payloads:
        station, product = pair
        sensor_id = resolve_sensor_id(station, product, sensor_ids)
        if sensor_id in expected_by_sensor:
            raise FatalContractError(
                f"{PROVIDER_ID} duplicate sensor_id {sensor_id!r} across pairs "
                f"{expected_by_sensor[sensor_id]!r} and {pair!r}"
            )
        expected_by_sensor[sensor_id] = pair
        sensor_by_pair[pair] = sensor_id

    raw_rows: list[Mapping[str, object]] = []
    partitioned: dict[tuple[str, ProductId], list[Mapping[str, object]]] = {}
    try:
        try:
            raw_rows = decode_socrata_rows_payload(payload.content)
            partitioned = partition_socrata_rows(raw_rows, expected_by_sensor)
        except UnsupportedSourceStructureError as error:
            reason = str(error)
            return {
                pair: _failed_parsed(pair_payload, pair[0], pair[1], reason)
                for pair, pair_payload in pair_payloads.items()
            }

        results: dict[tuple[str, ProductId], ParsedSeries] = {}
        for pair, pair_payload in pair_payloads.items():
            station, product = pair
            pair_rows = partitioned.get(pair, ())
            expected_sensor = sensor_by_pair[pair]
            try:
                decoded = parse_socrata_rows(
                    pair_rows,
                    station_id=station,
                    product_id=str(product),
                    expected_sensor_id=expected_sensor,
                    known_series=pair_payload.known_series,
                )
            except UnsupportedSourceStructureError as error:
                results[pair] = _failed_parsed(pair_payload, station, product, str(error))
                continue

            definition, inventory, outcomes = build_consumer_settlement(
                station=station,
                product=product,
                window=window_from_payload(pair_payload),
                observed=bool(pair_rows),
                known_series=(*pair_payload.known_series, decoded.series),
                acquisition_id=pair_payload.acquisition_id,
                calls=(pair_payload.acquisition_id,),
                retrieved_at=retrieved_at_from_payload(pair_payload),
            )
            results[pair] = ParsedSeries(
                rows=decoded.rows,
                series=(definition,),
                inventories=(inventory,),
                outcomes=outcomes,
                annotations=decoded.annotations,
            )
        return results
    finally:
        raw_rows.clear()
        partitioned.clear()


def parse(
    payload: Payload,
    config: ProviderConfig,
    *,
    sensor_ids: Mapping[str, Mapping[str, str]],
) -> ParsedSeries:
    """Parse one single-pair ``it_lombardia`` Socrata response payload."""
    if len(payload.station_products) != 1:
        raise FatalContractError(
            f"{PROVIDER_ID} parse() expects a single (station, product) pair; use parse_group() for shared payloads"
        )
    pair = payload.station_products[0]
    return parse_group(payload, {pair: payload}, config, sensor_ids=sensor_ids)[pair]


__all__ = [
    "build_consumer_settlement",
    "decode_socrata_rows_payload",
    "empty_rows_frame",
    "parse",
    "parse_group",
    "partition_socrata_rows",
    "resolve_sensor_id",
    "retrieved_at_from_payload",
    "window_from_payload",
]
