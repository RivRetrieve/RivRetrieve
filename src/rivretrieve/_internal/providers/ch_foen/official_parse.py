"""Normalize official response rows without selecting preferred source variants."""

import json
from datetime import datetime, timedelta
from math import isfinite
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.providers.ch_foen.annotations import CH_FOEN_ARCHIVE_SCHEMA, CH_FOEN_RECENT_SCHEMA
from rivretrieve._internal.providers.ch_foen.official_config import OfficialRoute
from rivretrieve._internal.providers.ch_foen.official_series import source_series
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
    admission,
    stable_id,
)

_INT64_MIN = -(2**63)
_INT64_MAX = 2**63
_ZERO_OFFSET = timedelta(0)


def _annotation_value_error(value: object, *, recent: bool) -> str | None:
    if value is None:
        return None
    if recent:
        if type(value) is not int or not (_INT64_MIN <= value < _INT64_MAX):
            return "Official Swiss releaseStatus must be a 64-bit integer or null"
        return None
    if not isinstance(value, str):
        return "Official Swiss releaseState must be a string or null"
    return None


def _validated_route_coordinates(payload: Payload, config: ProviderConfig) -> tuple[OfficialRoute, str, str]:
    coordinates = payload.source_coordinates.value
    if not isinstance(coordinates, OfficialRoute) or len(payload.station_products) != 1:
        raise FatalContractError("Official Swiss payload requires one station and route")
    station, product = payload.station_products[0]
    if product not in config.products or config.products[product].coordinates.value != coordinates:
        raise FatalContractError("Official Swiss payload contradicts configured route coordinates")
    return coordinates, station, product


def _parse_records(payload: Payload, config: ProviderConfig, records: list[object]) -> ParsedSeries:
    coordinates, station, product = _validated_route_coordinates(payload, config)
    if not isinstance(records, list):
        raise UnsupportedSourceStructureError("Official Swiss response does not contain successful rows")
    recent = coordinates.route == "data_live"
    ann_schema = CH_FOEN_RECENT_SCHEMA if recent else CH_FOEN_ARCHIVE_SCHEMA
    ann_field = ann_schema.fields[0].name
    evidence = f"source-call:{payload.acquisition_id}"
    recent_groups: dict[str | None, list[dict[str, object]]] = {}
    archive_groups: dict[str | None, dict[str | None, list[dict[str, object]]]] = {}
    ann_present_count = 0
    first_ann_error: str | None = None
    for item in records:
        if not isinstance(item, dict):
            raise UnsupportedSourceStructureError("Official Swiss observation must be an object")
        record = cast("dict[str, object]", item)
        station_record = record.get("station")
        if recent:
            observed_station = record.get("stationNo")
        else:
            if not isinstance(station_record, dict):
                raise UnsupportedSourceStructureError("Official Swiss archive station must be an object")
            observed_station = cast("dict[str, object]", station_record).get("no")
        if observed_station != station or record.get("parameterName") != coordinates.parameter:
            raise UnsupportedSourceStructureError("Official Swiss observation contradicts requested coordinates")
        if recent:
            recent_groups.setdefault(None, []).append(record)
        else:
            name = record.get("tsName")
            if not isinstance(name, str) or not name:
                raise UnsupportedSourceStructureError("Official Swiss archive observation lacks its source name")
            raw_unit = record.get("unitSymbol")
            unit_key = raw_unit if isinstance(raw_unit, str) and raw_unit else None
            archive_groups.setdefault(name, {}).setdefault(unit_key, []).append(record)
        if ann_field in record:
            ann_present_count += 1
            if first_ann_error is None:
                first_ann_error = _annotation_value_error(record[ann_field], recent=recent)
    if records and 0 < ann_present_count < len(records):
        raise UnsupportedSourceStructureError(
            f"Official Swiss observation payload mixes present and missing {ann_field} fields"
        )
    include_annotations = bool(records) and ann_present_count > 0
    if include_annotations and first_ann_error is not None:
        raise UnsupportedSourceStructureError(first_ann_error)
    definitions = []
    frames: list[pl.DataFrame] = []
    all_ann_values: list[str | int | None] = []
    outcomes = []
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    known = {
        item.variant: item for item in payload.known_series if item.station_id == station and item.product_id == product
    }
    group_names = recent_groups if recent else archive_groups
    for name in dict.fromkeys((*group_names, *known)):
        unit_buckets: dict[str | None, list[dict[str, object]]] = {}
        if recent:
            candidate = known.get(name)
            units = tuple(dict.fromkeys(fact.source_unit.value for fact in candidate.facts)) if candidate else (None,)
            if len(units) != 1:
                raise UnsupportedSourceStructureError("Recent source unit binding is ambiguous")
            recent_entries = recent_groups.get(name, [])
        else:
            unit_buckets = archive_groups.get(name, {})
            if None in unit_buckets:
                raise UnsupportedSourceStructureError("Official Swiss archive observation lacks a unit")
            units = tuple(unit_buckets.keys())
            if not units and name in known:
                units = tuple(fact.source_unit.value for fact in known[name].facts)
            if any(not isinstance(unit, str) or not unit for unit in units):
                raise UnsupportedSourceStructureError("Official Swiss archive observation lacks a unit")
            recent_entries = []
        definition = source_series(
            station,
            coordinates.route,
            coordinates.parameter,
            name,
            units=units,
            evidence=evidence,
            temporal_evidence="catalogue:ch_foen:source.product.temporal_meaning",
            origin="response",
        )
        candidate = known.get(name)
        if candidate is not None:
            retained = {fact.source_unit.value: fact for fact in candidate.facts}
            definition = definition.model_copy(
                update={
                    "facts": tuple(retained.get(fact.source_unit.value, fact) for fact in definition.facts),
                }
            )
        definitions.append(definition)
        for fact in definition.facts:
            decision = admission(fact)
            selected = recent_entries if recent else unit_buckets.get(fact.source_unit.value, [])
            fact_times: list[datetime] = []
            fact_values: list[float | None] = []
            fact_ann: list[str | int | None] = []
            if decision.status == "supported":
                for entry in selected:
                    label = entry.get("timestamp")
                    if not isinstance(label, str):
                        raise UnsupportedSourceStructureError("Official Swiss timestamp must be explicit UTC")
                    try:
                        timestamp = datetime.fromisoformat(label)
                    except ValueError as error:
                        raise UnsupportedSourceStructureError("Official Swiss timestamp is invalid") from error
                    if timestamp.utcoffset() != _ZERO_OFFSET:
                        raise UnsupportedSourceStructureError("Official Swiss timestamp must be explicit UTC")
                    timestamp = timestamp.replace(tzinfo=None)
                    value = entry.get("value")
                    if "value" not in entry or (value is not None and type(value) not in (int, float)):
                        raise UnsupportedSourceStructureError("Official Swiss observation must be numeric or null")
                    try:
                        numeric = None if value is None else float(cast("int | float", value))
                    except OverflowError as error:
                        raise UnsupportedSourceStructureError(
                            "Official Swiss observation must be numeric or null"
                        ) from error
                    if numeric is not None and not isfinite(numeric):
                        raise UnsupportedSourceStructureError("Official Swiss observation must be numeric or null")
                    fact_times.append(timestamp)
                    fact_values.append(numeric)
                    if include_annotations:
                        fact_ann.append(cast("str | int | None", entry[ann_field]))
                if fact_times:
                    frames.append(
                        build_rows_frame(
                            station_id=station,
                            product_id=product,
                            times=fact_times,
                            values=fact_values,
                            time_zone="+00:00",
                            series_id=definition.series_id,
                            facts_id=fact.facts_id,
                            source_unit=fact.source_unit.value,
                        )
                    )
                    if include_annotations:
                        if not all_ann_values:
                            all_ann_values = fact_ann
                        else:
                            all_ann_values.extend(fact_ann)
            status = (
                OutcomeStatus.UNSUPPORTED
                if decision.status != "supported"
                else OutcomeStatus.UNRESOLVED
                if recent and not fact_times
                else OutcomeStatus.SUCCESS
                if fact_times
                else OutcomeStatus.EMPTY
            )
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(payload.acquisition_id, definition.series_id, fact.facts_id),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=product,
                    window=window,
                    facts_ids=(fact.facts_id,),
                    status=status,
                    reason="Recent response does not establish retention or empty interval coverage"
                    if status is OutcomeStatus.UNRESOLVED
                    else "Source unit is not established"
                    if status is OutcomeStatus.UNSUPPORTED
                    else None,
                    retrieved_at=retrieved,
                    coverage="observations" if recent else "interval",
                    observation_keys=tuple(
                        dict.fromkeys((fact.facts_id, timestamp, "+00:00") for timestamp in fact_times)
                    )
                    if recent
                    else (),
                )
            )
    if not definitions:
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, "unresolved"),
                series_id=None,
                station_id=station,
                product_id=product,
                window=window,
                status=OutcomeStatus.UNRESOLVED,
                reason="Successful empty response establishes no concrete source-series identity",
                retrieved_at=retrieved,
            )
        )
    scope = payload.scope or SeriesScope(provider_ids=("ch_foen",), station_ids=(station,), product_ids=(product,))
    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, "inventory"),
        scope=scope,
        members=tuple(item.series_id for item in definitions),
        completeness=InventoryCompleteness.INCOMPLETE,
        access=coordinates.route,
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(evidence,),
        reason="Returned series establish this response, not an exhaustive historical inventory",
    )
    rows_frame = (
        frames[0]
        if len(frames) == 1
        else (pl.concat(frames) if frames else pl.DataFrame(schema=RowsSchema.polars_schema))
    )
    if include_annotations and rows_frame.height > 0:
        ann_dtype = pl.Int64 if recent else pl.String
        ann_table = ObservationAnnotationTable.from_measured_rows(
            schema=ann_schema,
            rows=rows_frame,
            columns={ann_field: pl.Series(ann_field, all_ann_values, dtype=ann_dtype)},
        )
        annotations = AnnotationBundle(observation_tables={ann_schema.schema_id: ann_table})
    else:
        annotations = AnnotationBundle.empty()
    return ParsedSeries(
        rows_frame,
        tuple(definitions),
        (inventory,),
        tuple(outcomes),
        annotations=annotations,
    )


def _failed_parsed(payload: Payload, reason: str) -> ParsedSeries:
    station, product = payload.station_products[0]
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )
    outcome = RetrievalOutcome(
        outcome_id=stable_id(payload.acquisition_id, "unsupported"),
        series_id=None,
        station_id=station,
        product_id=product,
        window=window,
        status=OutcomeStatus.FAILED,
        reason=reason,
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=reason,
        provider_id=ProviderId("ch_foen"),
        details={"station_id": station, "product_id": str(product)},
    )
    return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,), (issue,))


def parse_records(payload: Payload, config: ProviderConfig, records: list[object]) -> ParsedSeries:
    """Interpret pre-decoded observation records while preserving bounded failures."""
    try:
        return _parse_records(payload, config, records)
    except UnsupportedSourceStructureError as error:
        return _failed_parsed(payload, str(error))


def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
    """Preserve unsupported source responses as bounded failures, not lost siblings."""
    coordinates, _, _ = _validated_route_coordinates(payload, config)
    try:
        try:
            document = json.loads(payload.content)
            records = document["data"]["water"]["observations"][coordinates.route]
        except (ValueError, UnicodeDecodeError, KeyError, TypeError) as error:
            raise UnsupportedSourceStructureError("Official Swiss response envelope is invalid") from error
        if not isinstance(records, list) or document.get("errors"):
            raise UnsupportedSourceStructureError("Official Swiss response does not contain successful rows")
        del document
        return _parse_records(payload, config, records)
    except UnsupportedSourceStructureError as error:
        return _failed_parsed(payload, str(error))
