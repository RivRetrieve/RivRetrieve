"""Normalize VandA water-flows/water-levels/measurements-results-current pages.

Stage (examinationTypeSc 25) is parsed by hand into two distinct source
series per `series.py`'s `result`/`resultElevationCorrected`
identities; discharge and temperature go through the shared
`parse_mapped_series` machinery with `config.py`'s single-field
`SeriesMapping`, matching `lt_lhmt`'s precedent.

Multi-version-results tolerance (research/dk-vanda-source-access.md): more
than one result per native timestamp has never been reproduced for this port
across four probing rounds, but this parser does not assert or rely on
per-timestamp uniqueness anywhere -- every row VandA returns becomes its own
observation row, so a future doubling would be preserved, not silently
collapsed or rejected.

`reasonSc`/`reason` are published only on `/measurements/results/current`'s
richer response shape (`ResultResponse`), not on `/water-flows`'s or
`/water-levels`'s streamline shape (`ResultStreamlineResponse` /
`WaterLevelResultStreamlineResponse` -- checked directly against
`swagger.json` and real retained bytes in step 4; discharge and stage simply
carry no such field to surface. When present (temperature, via
`/measurements/results/current`), `reasonSc`/`reason` are preserved verbatim
in the declared `dk_vanda.temperature` observation-annotation schema
(`annotations.py`), never as a per-row `Issue` -- `/config/examination-types`'
`reasonCodesSc` vocabulary has no published textual meaning for any code
(every `description` is `null`), so this port does not invent one.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from math import isfinite
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema, WithIssues
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.provider_series import (
    MappedAnnotationColumns,
    MappedNativeSeries,
    MappedNativeValue,
    UnsupportedSourceStructureError,
    build_native_frame,
    build_rows_frame,
    parse_mapped_series,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    admission,
    stable_id,
)

from .annotations import DK_VANDA_TEMPERATURE_SCHEMA
from .config import DkVandaSourceCoordinates, series_mapping
from .plugin import PROVIDER_ID as _PROVIDER_ID
from .series import STAGE_FIELDS, stage_facts, stage_identity

_INSTANT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?Z$")
_INT64_MIN = -(1 << 63)
_INT64_MAX = (1 << 63) - 1


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Dispatch one payload's single station-product pair to its parser."""
    if len(payload.station_products) != 1:
        raise FatalContractError(f"{_PROVIDER_ID} payload must identify exactly one station-product pair")
    station, product = payload.station_products[0]
    configured = provider_config.products.get(product)
    if configured is None:
        raise FatalContractError(f"{_PROVIDER_ID} product is absent from provider config: {product}")
    coordinates = payload.source_coordinates.value
    if not isinstance(coordinates, DkVandaSourceCoordinates) or coordinates != configured.coordinates.value:
        raise FatalContractError(f"{_PROVIDER_ID} payload coordinates contradict configured product")

    if product == "stage":
        return _parse_stage(payload, station, coordinates)
    return parse_mapped_series(
        payload,
        provider_config,
        provider=str(_PROVIDER_ID),
        mappings={product: series_mapping(product)},
        native_parse=_native_parse_single_field,
    )


def _native_parse_single_field(
    payload: Payload,
    provider_config: ProviderConfig,
) -> WithIssues[MappedNativeValue]:
    del provider_config
    if len(payload.station_products) != 1:
        raise FatalContractError(f"{_PROVIDER_ID} mapped payload must identify exactly one station-product pair")
    station, product = payload.station_products[0]
    coordinates = payload.source_coordinates.value
    if not isinstance(coordinates, DkVandaSourceCoordinates):
        raise FatalContractError(f"{_PROVIDER_ID} payload requires source coordinates")

    raw_rows = _station_results(payload.content, station)
    include_annotations = product == "temperature"
    product_str = str(product)
    times: list[datetime] = []
    values: list[float] = []
    reason_scs: list[int | None] = []
    reasons: list[str | None] = []
    for index, raw_row in enumerate(raw_rows):
        row, timestamp = _validated_row_header(raw_row, coordinates.examination_type_sc, index)
        number = _validated_numeric_field(row, "result", index)
        if number is None:
            raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} result {index} result must not be null")
        times.append(timestamp)
        values.append(number)
        if include_annotations:
            reason_sc, reason = _reason_annotation_values(row, index)
            reason_scs.append(reason_sc)
            reasons.append(reason)
    frame = build_native_frame(
        station_id=station,
        product_id=product_str,
        times=times,
        values=values,
        time_zone="+00:00",
    )
    if not include_annotations:
        return WithIssues(frame)
    return WithIssues(
        MappedNativeSeries(
            rows=frame,
            annotations=MappedAnnotationColumns(
                schema=DK_VANDA_TEMPERATURE_SCHEMA,
                columns={
                    "reasonSc": pl.Series("reasonSc", reason_scs, dtype=pl.Int64),
                    "reason": pl.Series("reason", reasons, dtype=pl.String),
                },
            ),
        )
    )


def _parse_stage(payload: Payload, station: str, coordinates: object) -> ParsedSeries:
    if not isinstance(coordinates, DkVandaSourceCoordinates) or coordinates.examination_type_sc != 25:
        raise FatalContractError(f"{_PROVIDER_ID} stage payload requires sc-25 source coordinates")

    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    scope = payload.scope or SeriesScope(
        provider_ids=(str(_PROVIDER_ID),), station_ids=(station,), product_ids=("stage",)
    )
    evidence = f"source-call:{payload.acquisition_id}"

    try:
        stage_times, stage_results, stage_corrected = _validated_stage_rows(payload.content, station)
    except UnsupportedSourceStructureError as error:
        reason = str(error)
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, station, "stage", "failed"),
            series_id=None,
            station_id=station,
            product_id="stage",
            window=window,
            status=OutcomeStatus.FAILED,
            reason=reason,
            retrieved_at=retrieved,
        )
        issue = Issue(
            severity="error",
            code="source.unsupported_structure",
            message=reason,
            details={"station_id": station, "product_id": "stage", "outcome_id": outcome.outcome_id},
            provider_id=_PROVIDER_ID,
        )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,), (issue,))

    definitions: list[SourceSeries] = []
    frames: list[pl.DataFrame] = []
    outcomes: list[RetrievalOutcome] = []
    inventories: list[InventorySnapshot] = []
    issues: list[Issue] = []
    complete_members: list[str] = []
    complete_member_facts: list[tuple[str, tuple[str, ...]]] = []

    time_series = pl.Series("time", stage_times, dtype=pl.Datetime("us")) if stage_times else None
    for field in STAGE_FIELDS:
        identity = stage_identity(field)
        facts = stage_facts(field)
        series = SourceSeries(
            series_id=stable_id(str(_PROVIDER_ID), station, identity.namespace, field),
            provider_id=str(_PROVIDER_ID),
            station_id=station,
            product_id="stage",
            variant=field,
            identity=identity,
            facts=(facts,),
        )
        definitions.append(series)
        if not scope.matches(series):
            continue

        if admission(facts).status != "supported":
            reason = f"Stage field {field!r} is not admitted for numeric conversion"
            outcomes.append(_unsupported_outcome(payload, series, facts, station, window, retrieved, reason))
            inventories.append(
                _unsupported_inventory(payload, series, facts, station, scope, window, retrieved, reason, evidence)
            )
            issues.append(_unsupported_issue(station, series, reason))
            continue

        if time_series is not None:
            frame = build_rows_frame(
                station_id=station,
                product_id="stage",
                times=time_series,
                values=stage_results if field == "result" else stage_corrected,
                time_zone="+00:00",
                series_id=series.series_id,
                facts_id=facts.facts_id,
                source_unit=facts.source_unit.value,
            )
            frames.append(frame)
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, series.series_id, facts.facts_id, "interval"),
                series_id=series.series_id,
                station_id=station,
                product_id="stage",
                window=window,
                status=OutcomeStatus.SUCCESS if stage_times else OutcomeStatus.EMPTY,
                facts_ids=(facts.facts_id,),
                retrieved_at=retrieved,
                coverage="interval",
            )
        )
        complete_members.append(series.series_id)
        complete_member_facts.append((series.series_id, (facts.facts_id,)))

    if complete_members:
        inventories.append(
            InventorySnapshot(
                snapshot_id=stable_id(payload.acquisition_id, station, "stage", "stage-inventory"),
                scope=scope,
                members=tuple(complete_members),
                member_facts=tuple(complete_member_facts),
                completeness=InventoryCompleteness.COMPLETE,
                access="water-levels",
                origin="response",
                acquired_at=retrieved,
                window=window,
                evidence=(evidence,),
            )
        )

    combined = (
        frames[0]
        if len(frames) == 1
        else (pl.concat(frames) if frames else pl.DataFrame(schema=RowsSchema.polars_schema))
    )
    return ParsedSeries(combined, tuple(definitions), tuple(inventories), tuple(outcomes), tuple(issues))


def _validated_stage_rows(content: bytes, station: str) -> tuple[list[datetime], list[float], list[float | None]]:
    """Validate every row's both fields eagerly, before any series is built.

    Raising here (rather than partway through the per-field loop in
    `_parse_stage`) keeps exactly one place that can fail the whole payload,
    so the caller can convert it to one `FAILED` outcome with no concrete
    series identity -- matching `at_ehyd`'s established per-payload
    unsupported-structure handling, instead of a crash reaching the engine.
    """
    raw_rows = _station_results(content, station)
    times: list[datetime] = []
    results: list[float] = []
    corrected_values: list[float | None] = []
    for index, raw_row in enumerate(raw_rows):
        row, timestamp = _validated_row_header(raw_row, 25, index)
        result = _validated_numeric_field(row, "result", index)
        if result is None:
            raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} stage result {index} field result must not be null")
        corrected = _validated_numeric_field(row, "resultElevationCorrected", index)
        times.append(timestamp)
        results.append(result)
        corrected_values.append(corrected)
    return times, results, corrected_values


def _finite(value: float, index: int, field: str) -> float:
    if not isfinite(value):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} stage result {index} field {field} must be finite")
    return value


def _unsupported_outcome(
    payload: Payload,
    series: SourceSeries,
    facts: PhysicalFacts,
    station: str,
    window: SeriesWindow,
    retrieved: datetime | None,
    reason: str,
) -> RetrievalOutcome:
    return RetrievalOutcome(
        outcome_id=stable_id(payload.acquisition_id, series.series_id, facts.facts_id, "unsupported"),
        series_id=series.series_id,
        station_id=station,
        product_id="stage",
        window=window,
        status=OutcomeStatus.UNSUPPORTED,
        facts_ids=(facts.facts_id,),
        reason=reason,
        retrieved_at=retrieved,
    )


def _unsupported_inventory(
    payload: Payload,
    series: SourceSeries,
    facts: PhysicalFacts,
    station: str,
    scope: SeriesScope,
    window: SeriesWindow,
    retrieved: datetime | None,
    reason: str,
    evidence: str,
) -> InventorySnapshot:
    return InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, series.series_id, "stage-unsupported-inventory"),
        scope=scope,
        members=(series.series_id,),
        member_facts=((series.series_id, (facts.facts_id,)),),
        completeness=InventoryCompleteness.INCOMPLETE,
        access="water-levels",
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(evidence,),
        reason=reason,
    )


def _unsupported_issue(station: str, series: SourceSeries, reason: str) -> Issue:
    return Issue(
        severity="warning",
        code="source.unsupported_series",
        message=reason,
        details={"station_id": station, "product_id": "stage", "series_id": series.series_id},
        provider_id=_PROVIDER_ID,
    )


def _station_results(content: bytes, station: str) -> list[dict[str, object]]:
    """Validate the one-measurement-point response envelope and return its rows.

    More than one entry in the top-level array would mean the station has
    more than one measurement point for this examination (`measurementPointNumber`
    is never selected here, so VandA returns all of them); no response checked
    in this port's research shows that shape, so it is treated as an
    unsupported structure rather than guessed at.
    """
    try:
        document = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} response is not valid JSON") from error
    if not isinstance(document, list):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} response must be a JSON array")
    if len(document) == 0:
        return []
    if len(document) > 1:
        raise UnsupportedSourceStructureError(
            f"{_PROVIDER_ID} response carries more than one measurement-point entry; unsupported by this port"
        )
    envelope = document[0]
    if not isinstance(envelope, dict):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} response entry must be a JSON object")
    if envelope.get("stationId") != station:
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} response stationId contradicts the requested station")
    results = envelope.get("results")
    if results is None:
        return []
    if not isinstance(results, list):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} response results must be a JSON array")
    return cast("list[dict[str, object]]", results)


def _validated_row_header(raw_row: object, expected_sc: int, index: int) -> tuple[dict[str, object], datetime]:
    if not isinstance(raw_row, dict):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} result {index} must be a JSON object")
    row = cast("dict[str, object]", raw_row)
    sc = row.get("examinationTypeSc")
    if sc != expected_sc:
        raise UnsupportedSourceStructureError(
            f"{_PROVIDER_ID} result {index} examinationTypeSc {sc!r} contradicts requested {expected_sc}"
        )
    label = row.get("measurementDateTime")
    if not isinstance(label, str):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} result {index} measurementDateTime must be a string")
    return row, _parse_instant(label, index)


def _validated_numeric_field(row: dict[str, object], field: str, index: int) -> float | None:
    value = row.get(field)
    if value is None:
        return None
    if type(value) not in (int, float):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} result {index} field {field} must be numeric or null")
    return _finite(float(cast("int | float", value)), index, field)


def _parse_instant(label: str, index: int) -> datetime:
    if _INSTANT_RE.fullmatch(label) is None:
        raise UnsupportedSourceStructureError(
            f"{_PROVIDER_ID} result {index} measurementDateTime {label!r} is not a strict UTC instant"
        )
    try:
        return datetime.fromisoformat(label[:-1])
    except ValueError as error:
        raise UnsupportedSourceStructureError(
            f"{_PROVIDER_ID} result {index} measurementDateTime {label!r} is invalid"
        ) from error


def _reason_annotation_values(raw_row: dict[str, object], index: int) -> tuple[int | None, str | None]:
    """Extract one row's `reasonSc`/`reason` pair, verbatim and type-checked.

    Only `/measurements/results/current` (temperature) carries these fields;
    `/water-flows` and `/water-levels` never do (checked against swagger.json
    and real retained bytes, step 4), so this helper is only ever invoked from
    temperature's native parse (see `parse`'s dispatch).
    """
    reason_sc = raw_row.get("reasonSc")
    if reason_sc is not None and (
        isinstance(reason_sc, bool) or not isinstance(reason_sc, int) or not (_INT64_MIN <= reason_sc <= _INT64_MAX)
    ):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} result {index} reasonSc must be an integer or null")
    reason = raw_row.get("reason")
    if reason is not None and not isinstance(reason, str):
        raise UnsupportedSourceStructureError(f"{_PROVIDER_ID} result {index} reason must be a string or null")
    return reason_sc, reason
