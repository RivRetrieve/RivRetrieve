"""Parse Environment Agency Hydrology API (``uk_ea``) readings of one measure.

A reading without ``value`` (EA marks it ``quality`` ``Missing``) stays a row
with a null value and its annotations. ``items: []`` is an empty window of an
existing measure: the measure lookup has already established that it exists.
A response whose item count reached its ``meta.limit`` may be truncated and is
never reported as complete.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import (
    MappedAnnotationColumns,
    UnsupportedSourceStructureError,
    build_rows_frame,
)
from rivretrieve._internal.providers.uk_ea.annotations import reading_annotation_columns
from rivretrieve._internal.providers.uk_ea.config import MEASURE_NAMESPACE, UkEaReadingsCoordinates
from rivretrieve._internal.providers.uk_ea.series import physical_facts
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    ObservationAnnotationTable,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceIdentity,
    SourceSeries,
    reuse_known_series,
    stable_id,
)

__all__ = ["DecodedReadings", "decode_readings", "parse", "parse_decoded", "series_definition"]

_PROVIDER_ID = ProviderId("uk_ea")
_DATE_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")


@dataclass(frozen=True, slots=True)
class DecodedReadings:
    """Validated readings of one response and the row limit the source applied to it."""

    items: Sequence[Mapping[str, object]]
    times: Sequence[datetime]
    values: Sequence[float | None]
    annotations: MappedAnnotationColumns
    limit: int

    @property
    def reached_limit(self) -> bool:
        """Whether the response may have been cut off at its limit."""
        return len(self.items) >= self.limit


def series_definition(
    station: str, product: str, measure: str, known_series: Sequence[SourceSeries], *, evidence: str
) -> SourceSeries:
    """Return the source series of the measure a response names, reusing a known definition of it."""
    definition = SourceSeries(
        series_id=stable_id(str(_PROVIDER_ID), station, MEASURE_NAMESPACE, measure),
        provider_id=str(_PROVIDER_ID),
        station_id=station,
        product_id=product,
        identity=SourceIdentity(
            namespace=MEASURE_NAMESPACE,
            published_id=measure,
            origin="response",
            evidence=(evidence,),
        ),
        facts=(physical_facts(product),),
    )
    return reuse_known_series(definition, tuple(known_series))


def decode_readings(content: bytes, *, measure: str, start: datetime, end: datetime) -> DecodedReadings:
    """Decode one readings response, requiring every item to belong to ``measure`` within ``[start, end]``.

    Raises
    ------
    UnsupportedSourceStructureError
        If the body is not the published readings structure, an item names
        another measure, or a stamp falls outside the requested window.
    """
    try:
        document = json.loads(content)
    except (UnicodeDecodeError, ValueError) as error:
        raise UnsupportedSourceStructureError("uk_ea readings response is not valid JSON") from error
    if not isinstance(document, dict):
        raise UnsupportedSourceStructureError("uk_ea readings response is not a JSON object")
    meta = document.get("meta")
    limit = meta.get("limit") if isinstance(meta, dict) else None
    if type(limit) is not int or limit <= 0:
        raise UnsupportedSourceStructureError("uk_ea readings response does not state a positive meta.limit")
    items = document.get("items")
    if not isinstance(items, list):
        raise UnsupportedSourceStructureError("uk_ea readings response has no items list")
    times: list[datetime] = []
    values: list[float | None] = []
    for item in items:
        if not isinstance(item, dict):
            raise UnsupportedSourceStructureError("uk_ea reading is not a JSON object")
        reference = item.get("measure")
        if not isinstance(reference, dict) or reference.get("@id") != measure:
            raise UnsupportedSourceStructureError(f"uk_ea reading does not belong to measure {measure}")
        stamp = item.get("dateTime")
        if not isinstance(stamp, str) or _DATE_TIME.fullmatch(stamp) is None:
            raise UnsupportedSourceStructureError(f"uk_ea reading dateTime is not a published stamp: {stamp!r}")
        try:
            time = datetime.fromisoformat(stamp)
        except ValueError as error:
            raise UnsupportedSourceStructureError(
                f"uk_ea reading dateTime is not a valid calendar stamp: {stamp!r}"
            ) from error
        if not start <= time <= end:
            raise UnsupportedSourceStructureError(f"uk_ea reading {stamp} lies outside the requested window")
        value = item.get("value")
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise UnsupportedSourceStructureError(f"uk_ea reading value is not a finite number: {value!r}")
        times.append(time)
        values.append(None if value is None else float(value))
    annotations = reading_annotation_columns(items)
    return DecodedReadings(items=items, times=times, values=values, annotations=annotations, limit=limit)


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Parse one readings payload of one station-product."""
    station, product, measure = _payload_contract(payload, provider_config)
    start, end = _bounds(payload)
    try:
        decoded = decode_readings(payload.content, measure=measure, start=start, end=end)
    except UnsupportedSourceStructureError as error:
        return failed_readings(payload, station, product, str(error))
    return parse_decoded(payload, provider_config, decoded)


def parse_decoded(payload: Payload, provider_config: ProviderConfig, decoded: DecodedReadings) -> ParsedSeries:
    """Build rows, annotations, inventory and outcome from decoded readings of one payload."""
    station, product, measure = _payload_contract(payload, provider_config)
    if decoded.reached_limit:
        return failed_readings(
            payload,
            station,
            product,
            f"uk_ea readings response reached its limit of {decoded.limit} rows and may be truncated",
            code="source.acquisition_incomplete",
        )
    annotations = decoded.annotations
    definition = series_definition(
        station, product, measure, payload.known_series, evidence=f"source-call:{payload.acquisition_id}"
    )
    facts = definition.facts[0]
    window = _series_window(payload)
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    scope = payload.scope or SeriesScope(
        provider_ids=(str(_PROVIDER_ID),), station_ids=(station,), product_ids=(product,)
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, definition.series_id, facts.facts_id, "readings-inventory"),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (facts.facts_id,)),),
        completeness=InventoryCompleteness.COMPLETE,
        access="readings",
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(f"source-call:{payload.acquisition_id}",),
    )
    if not scope.matches(definition):
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (definition,), (inventory,), ())
    rows = build_rows_frame(
        station_id=station,
        product_id=product,
        times=decoded.times,
        values=decoded.values,
        time_zone="+00:00",
        series_id=definition.series_id,
        facts_id=facts.facts_id,
        source_unit=facts.source_unit.value,
    )
    bundle = AnnotationBundle.empty()
    if decoded.items:
        table = ObservationAnnotationTable.from_measured_rows(
            schema=annotations.schema, rows=rows, columns=annotations.columns
        )
        bundle = AnnotationBundle(observation_tables={annotations.schema.schema_id: table})
    outcome = RetrievalOutcome(
        outcome_id=stable_id(payload.acquisition_id, definition.series_id, facts.facts_id, "readings"),
        series_id=definition.series_id,
        station_id=station,
        product_id=product,
        window=window,
        status=OutcomeStatus.SUCCESS if decoded.items else OutcomeStatus.EMPTY,
        facts_ids=(facts.facts_id,),
        retrieved_at=retrieved,
        coverage="interval",
    )
    return ParsedSeries(rows, (definition,), (inventory,), (outcome,), (), annotations=bundle)


def failed_readings(
    payload: Payload, station: str, product: str, reason: str, *, code: str = "source.unsupported_structure"
) -> ParsedSeries:
    """Report one readings payload as failed, linked to its source call."""
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    outcome = RetrievalOutcome(
        outcome_id=stable_id(payload.acquisition_id, station, product, "failed"),
        series_id=None,
        station_id=station,
        product_id=product,
        window=_series_window(payload),
        status=OutcomeStatus.FAILED,
        reason=reason,
        retrieved_at=retrieved,
        calls=(payload.acquisition_id,),
    )
    issue = Issue(
        severity="error",
        code=code,
        message=reason,
        details={"station_id": station, "product_id": product, "outcome_id": outcome.outcome_id},
        provider_id=_PROVIDER_ID,
    )
    return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,), (issue,))


def _payload_contract(payload: Payload, provider_config: ProviderConfig) -> tuple[str, str, str]:
    if len(payload.station_products) != 1:
        raise FatalContractError("uk_ea readings payload must identify one station-product")
    station, product = payload.station_products[0]
    if not station or ProductId(product) not in provider_config.products:
        raise FatalContractError(f"uk_ea readings payload has an unknown station-product: {station!r}, {product!r}")
    coordinates = payload.source_coordinates.value
    if (
        not isinstance(coordinates, UkEaReadingsCoordinates)
        or coordinates.product_id != str(product)
        or coordinates.measure is None
    ):
        raise FatalContractError("uk_ea readings payload requires planned readings coordinates of its product")
    return station, str(product), coordinates.measure


def _bounds(payload: Payload) -> tuple[datetime, datetime]:
    return (
        datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )


def _series_window(payload: Payload) -> SeriesWindow:
    start, end = _bounds(payload)
    return SeriesWindow(start=start, end=end, axis=payload.acquisition_axis)
