"""Single-pass JSON parser and 1:N settlement for Spain (Catalonia) ACA (``es_aca``) Socrata payloads."""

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
    RequestedSelector,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
)

from .plugin import PROVIDER_ID as _PROVIDER_ID
from .series import parse_socrata_rows, product_spec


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


def decode_socrata_rows_payload(content: bytes) -> list[Mapping[str, object]]:
    """Decode one Socrata SODA 2.1 JSON array response body strictly."""
    try:
        decoded = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} Socrata payload is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(decoded, list):
        raise UnsupportedSourceStructureError(
            f"{_PROVIDER_ID} Socrata payload must be a JSON array, got {type(decoded).__name__}"
        )
    rows: list[Mapping[str, object]] = []
    for index, item in enumerate(decoded):
        if not isinstance(item, Mapping):
            raise UnsupportedSourceStructureError(
                f"{_PROVIDER_ID} Socrata payload row {index} must be a JSON object, got {type(item).__name__}"
            )
        rows.append(cast("Mapping[str, object]", item))
    return rows


def partition_socrata_rows(
    raw_rows: Sequence[Mapping[str, object]],
    expected_pairs: Mapping[tuple[str, str], tuple[str, ProductId]],
) -> dict[tuple[str, ProductId], list[Mapping[str, object]]]:
    """Partition decoded Socrata rows by ``(codi_estacio, tipus_variable)`` failing closed on unexpected rows."""
    partitioned: dict[tuple[str, ProductId], list[Mapping[str, object]]] = {}
    for row in raw_rows:
        raw_station = row.get("codi_estacio")
        if not isinstance(raw_station, str) or not raw_station.strip():
            raise UnsupportedSourceStructureError(
                f"{_PROVIDER_ID} Socrata row missing or blank codi_estacio: {raw_station!r}"
            )
        raw_var = row.get("tipus_variable")
        if not isinstance(raw_var, str) or not raw_var.strip():
            raise UnsupportedSourceStructureError(
                f"{_PROVIDER_ID} Socrata row missing or blank tipus_variable: {raw_var!r}"
            )
        key = (raw_station.strip(), raw_var.strip())
        pair = expected_pairs.get(key)
        if pair is None:
            raise UnsupportedSourceStructureError(
                f"{_PROVIDER_ID} Socrata row ({key[0]!r}, {key[1]!r}) falls outside requested batch"
            )
        partitioned.setdefault(pair, []).append(row)
    return partitioned


def concrete_known_series(
    known_series: tuple[SourceSeries, ...],
    *,
    station: str,
    product: ProductId,
    scope: SeriesScope | None,
) -> tuple[SourceSeries, ...]:
    """Select concrete response-level ``SourceSeries`` matching ``(station, product)`` and ``scope``."""
    product_str = str(product)
    selected: dict[str, SourceSeries] = {}
    for item in known_series:
        if item.station_id != station or item.product_id != product_str:
            continue
        if item.identity.origin != "response" or item.identity.published_id is None:
            continue
        if scope is not None and not scope.matches(item):
            continue
        selected[item.series_id] = item
    return tuple(selected.values())


def build_consumer_settlement(
    *,
    station: str,
    product: ProductId,
    window: SeriesWindow,
    scope: SeriesScope | None,
    observed_series: tuple[SourceSeries, ...],
    known_series: tuple[SourceSeries, ...],
    acquisition_id: str,
    calls: tuple[str, ...],
    retrieved_at: datetime | None,
    emit_observed_success: bool = True,
) -> tuple[tuple[SourceSeries, ...], InventorySnapshot, tuple[RetrievalOutcome, ...]]:
    """Build complete-window inventory and dynamic 1:N outcomes (``SUCCESS``, ``EMPTY``, or ``NO_MATCH``).

    Socrata queries filter only by ``(codi_estacio, tipus_variable)`` (never by
    ``codi_variable`` or caller predicates), so ``InventorySnapshot.scope``
    always records the unrestricted ``(es_aca, station, product)`` scope while
    caller ``scope`` restricts known-series ``EMPTY`` and explicit ``NO_MATCH``
    settlement. Set ``emit_observed_success=False`` when per-page
    ``OutcomeStatus.SUCCESS`` outcomes were already emitted during pagination.
    """
    product_str = str(product)
    inventory_scope = SeriesScope(
        provider_ids=(_PROVIDER_ID,),
        station_ids=(station,),
        product_ids=(product_str,),
    )
    effective_scope = scope or inventory_scope
    known_concrete = concrete_known_series(known_series, station=station, product=product, scope=effective_scope)
    observed_by_id = {item.series_id: item for item in observed_series}
    known_by_id = {item.series_id: item for item in known_concrete}

    all_series: dict[str, SourceSeries] = dict(known_by_id)
    all_series.update(observed_by_id)

    evidence = tuple(f"source-call:{call_id}" for call_id in calls) if calls else (f"source-call:{acquisition_id}",)
    inventory = InventorySnapshot(
        snapshot_id=stable_id(acquisition_id, station, product_str, "inventory", *calls),
        scope=inventory_scope,
        members=tuple(observed_by_id),
        member_facts=tuple(
            (series_id, tuple(f.facts_id for f in item.facts)) for series_id, item in observed_by_id.items()
        ),
        completeness=InventoryCompleteness.COMPLETE,
        access=product_str,
        origin="response",
        acquired_at=retrieved_at,
        window=window,
        evidence=evidence,
    )

    outcomes: list[RetrievalOutcome] = []
    if emit_observed_success:
        for series_id, item in observed_by_id.items():
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acquisition_id, station, product_str, series_id, "success", *calls),
                    series_id=series_id,
                    station_id=station,
                    product_id=product_str,
                    window=window,
                    status=OutcomeStatus.SUCCESS,
                    facts_ids=tuple(f.facts_id for f in item.facts),
                    reason=None,
                    retrieved_at=retrieved_at,
                    calls=calls,
                )
            )

    for series_id, item in known_by_id.items():
        if series_id in observed_by_id:
            continue
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(acquisition_id, station, product_str, series_id, "empty", *calls),
                series_id=series_id,
                station_id=station,
                product_id=product_str,
                window=window,
                status=OutcomeStatus.EMPTY,
                facts_ids=tuple(f.facts_id for f in item.facts),
                reason=None,
                retrieved_at=retrieved_at,
                calls=calls,
            )
        )

    if not observed_by_id and not outcomes:
        reason = f"No ACA Socrata observations returned for {station}/{product_str} in requested window"
        if effective_scope.restriction is RestrictionKind.EXPLICIT and (
            effective_scope.variants or effective_scope.series_ids
        ):
            for variant in effective_scope.variants:
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            acquisition_id, station, product_str, "no-match", "variant", variant, *calls
                        ),
                        series_id=None,
                        station_id=station,
                        product_id=product_str,
                        window=window,
                        status=OutcomeStatus.NO_MATCH,
                        reason=reason,
                        retrieved_at=retrieved_at,
                        calls=calls,
                        requested_selector=RequestedSelector(kind="variant", value=variant),
                    )
                )
            for series_id in effective_scope.series_ids:
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            acquisition_id, station, product_str, "no-match", "series_id", series_id, *calls
                        ),
                        series_id=None,
                        station_id=station,
                        product_id=product_str,
                        window=window,
                        status=OutcomeStatus.NO_MATCH,
                        reason=reason,
                        retrieved_at=retrieved_at,
                        calls=calls,
                        requested_selector=RequestedSelector(kind="series_id", value=series_id),
                    )
                )
        else:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acquisition_id, station, product_str, "no-match", *calls),
                    series_id=None,
                    station_id=station,
                    product_id=product_str,
                    window=window,
                    status=OutcomeStatus.NO_MATCH,
                    reason=reason,
                    retrieved_at=retrieved_at,
                    calls=calls,
                )
            )

    return tuple(all_series.values()), inventory, tuple(outcomes)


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
        provider_id=_PROVIDER_ID,
    )
    return ParsedSeries(empty_rows_frame(), (), (), (outcome,), (issue,))


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
) -> Mapping[tuple[str, ProductId], ParsedSeries]:
    """Decode a shared ACA Socrata response once into independent per-pair ``ParsedSeries``."""
    del config
    if not pair_payloads:
        raise FatalContractError(f"{_PROVIDER_ID} parse_group() requires at least one (station, product) pair")

    expected_pairs: dict[tuple[str, str], tuple[str, ProductId]] = {
        (station, product_spec(str(product)).tipus_variable): (station, product) for station, product in pair_payloads
    }

    raw_rows: list[Mapping[str, object]] = []
    partitioned: dict[tuple[str, ProductId], list[Mapping[str, object]]] = {}
    try:
        try:
            raw_rows = decode_socrata_rows_payload(payload.content)
            partitioned = partition_socrata_rows(raw_rows, expected_pairs)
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
            try:
                decoded = parse_socrata_rows(
                    pair_rows,
                    station_id=station,
                    product_id=str(product),
                    known_series=pair_payload.known_series,
                )
            except UnsupportedSourceStructureError as error:
                results[pair] = _failed_parsed(pair_payload, station, product, str(error))
                continue

            settled_series, inventory, outcomes = build_consumer_settlement(
                station=station,
                product=product,
                window=window_from_payload(pair_payload),
                scope=pair_payload.scope,
                observed_series=decoded.series,
                known_series=pair_payload.known_series,
                acquisition_id=pair_payload.acquisition_id,
                calls=(pair_payload.acquisition_id,),
                retrieved_at=retrieved_at_from_payload(pair_payload),
            )
            results[pair] = ParsedSeries(
                rows=decoded.rows,
                series=settled_series,
                inventories=(inventory,),
                outcomes=outcomes,
                annotations=decoded.annotations,
            )
        return results
    finally:
        raw_rows.clear()
        partitioned.clear()


def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
    """Parse one single-pair ACA Socrata response payload."""
    if len(payload.station_products) != 1:
        raise FatalContractError(
            f"{_PROVIDER_ID} parse() expects a single (station, product) pair; use parse_group() for shared payloads"
        )
    pair = payload.station_products[0]
    return parse_group(payload, {pair: payload}, config)[pair]


__all__ = [
    "build_consumer_settlement",
    "concrete_known_series",
    "decode_socrata_rows_payload",
    "empty_rows_frame",
    "parse",
    "parse_group",
    "partition_socrata_rows",
    "retrieved_at_from_payload",
    "window_from_payload",
]
