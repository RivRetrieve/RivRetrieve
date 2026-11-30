"""Parse Italy (Emilia-Romagna) ARPAE-SIMC JSON REST, NDJSON, and rt_data payloads."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from math import isfinite
from types import MappingProxyType

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema, narrow_payload_for_pair
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.it_arpae.annotations import IT_ARPAE_SERIES_SCHEMA
from rivretrieve._internal.providers.it_arpae.config import (
    ItArpaeEveCoordinates,
    ItArpaePortataIstantaneaCoordinates,
    ItArpaeRtDataCoordinates,
)
from rivretrieve._internal.providers.it_arpae.series import (
    SPECS_BY_PRODUCT_ID,
    ItArpaeProductSpec,
    source_series,
    validate_station_id,
)
from rivretrieve._internal.source_annotations import (
    SERIES_STRUCTURAL_SCHEMA,
    AnnotationBundle,
    SeriesAnnotationTable,
)
from rivretrieve._internal.source_series import (
    ClippingAxis,
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
    validate_series_rows,
)

_PROVIDER_ID = ProviderId("it_arpae")
_UTC_ZONE = "+00:00"
_ONE_US = timedelta(microseconds=1)


@dataclass(frozen=True, slots=True)
class ItArpaeStationCodeEntry:
    """Packaged runtime routing and annotation metadata for one ``it_arpae`` station."""

    dballe_id: str
    dballe_network: str
    lon_e5: int
    lat_e5: int
    river_gauge_datum_m: float | None = None
    portata_istantanea_network: str | None = None
    water_temperature_dballe_id: str | None = None


def _fact_signature(fact: PhysicalFacts) -> tuple[object, ...]:
    return (
        fact.quantity.value,
        fact.source_unit.value,
        fact.normalized_unit,
        fact.frequency.value,
        fact.statistic.value,
        fact.temporal_support.value,
        fact.day_definition.value,
        fact.timestamp_anchor.value,
        fact.time_zone.value,
        fact.vertical_reference.value,
        fact.vertical_datum.value,
        fact.clipping_axis,
        fact.label_time,
    )


def _reuse_series(definition: SourceSeries, known_series: tuple[SourceSeries, ...]) -> SourceSeries:
    candidate = next((item for item in known_series if item.series_id == definition.series_id), None)
    if candidate is None:
        return definition
    retained = {_fact_signature(fact): fact for fact in candidate.facts}
    return definition.model_copy(
        update={
            "identity": candidate.identity,
            "variant": candidate.variant,
            "facts": tuple(retained.get(_fact_signature(fact), fact) for fact in definition.facts),
        }
    )


def _parse_rfc1123_utc(raw: object) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise UnsupportedSourceStructureError(f"it_arpae Eve reftime must be a non-empty string: {raw!r}")
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError) as exc:
        raise UnsupportedSourceStructureError(f"it_arpae Eve reftime is not valid RFC-1123: {raw!r}") from exc
    if parsed.tzinfo is None:
        raise UnsupportedSourceStructureError(f"it_arpae Eve reftime lacks timezone: {raw!r}")
    return parsed.astimezone(UTC).replace(tzinfo=None)


def _parse_iso_utc(raw: object) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise UnsupportedSourceStructureError(f"it_arpae ISO timestamp must be a non-empty string: {raw!r}")
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise UnsupportedSourceStructureError(f"it_arpae ISO timestamp is invalid: {raw!r}") from exc
    if parsed.tzinfo is None:
        raise UnsupportedSourceStructureError(f"it_arpae ISO timestamp lacks timezone: {raw!r}")
    return parsed.astimezone(UTC).replace(tzinfo=None)


def _parse_numeric_or_null(raw: object) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise UnsupportedSourceStructureError(f"it_arpae observation value must be numeric or null: {raw!r}")
    try:
        value = float(raw)
    except OverflowError as exc:
        raise UnsupportedSourceStructureError(f"it_arpae observation value overflows Float64: {raw!r}") from exc
    if not isfinite(value):
        raise UnsupportedSourceStructureError(f"it_arpae observation value is non-finite: {raw!r}")
    return value


def _build_series_annotations(
    definition: SourceSeries,
    spec: ItArpaeProductSpec,
    entry: ItArpaeStationCodeEntry | None,
) -> AnnotationBundle:
    network = entry.dballe_network if entry is not None else "unknown"
    if spec.product_id == "discharge_subdaily_realtime" and entry is not None and entry.portata_istantanea_network:
        network = entry.portata_istantanea_network
    elif (
        spec.product_id == "water_temperature_subdaily_realtime"
        and entry is not None
        and entry.water_temperature_dballe_id
    ):
        network = entry.water_temperature_dballe_id.rsplit("/", 1)[-1]
    datum = entry.river_gauge_datum_m if entry is not None else None
    frame = pl.DataFrame(
        {
            "series_id": [definition.series_id],
            "validation_status": [spec.validation_status],
            "dballe_network": [network],
            "river_gauge_datum_m": [datum],
        },
        schema={
            **SERIES_STRUCTURAL_SCHEMA,
            "validation_status": pl.String,
            "dballe_network": pl.String,
            "river_gauge_datum_m": pl.Float64,
        },
    )
    table = SeriesAnnotationTable(schema=IT_ARPAE_SERIES_SCHEMA, rows=frame)
    return AnnotationBundle(series_tables={IT_ARPAE_SERIES_SCHEMA.schema_id: table})


def _payload_window(payload: Payload) -> SeriesWindow:
    start_ep = payload.fetch_window.start
    end_ep = payload.fetch_window.end
    return SeriesWindow(
        start=datetime(
            start_ep.year,
            start_ep.month,
            start_ep.day,
            start_ep.hour,
            start_ep.minute,
            start_ep.second,
            start_ep.microsecond,
        ),
        end=datetime(
            end_ep.year, end_ep.month, end_ep.day, end_ep.hour, end_ep.minute, end_ep.second, end_ep.microsecond
        ),
        axis=payload.acquisition_axis,
    )


def _retrieved_at(payload: Payload) -> datetime | None:
    return payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None


def _unresolved_parse_result(
    payload: Payload,
    station_id: str,
    product_id: ProductId,
    *,
    spec: ItArpaeProductSpec,
    known_series: tuple[SourceSeries, ...],
    reason: str,
) -> ParsedSeries:
    all_known = (*known_series, *payload.known_series)
    definition = _reuse_series(source_series(station_id, str(product_id), origin="response"), all_known)
    facts = definition.facts[0]
    window = _payload_window(payload)
    retrieved = _retrieved_at(payload)
    acq_id = payload.acquisition_id
    scope = payload.scope or SeriesScope(
        provider_ids=("it_arpae",),
        station_ids=(station_id,),
        product_ids=(str(product_id),),
    )
    outcome = RetrievalOutcome(
        outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "unresolved"),
        series_id=definition.series_id,
        station_id=station_id,
        product_id=str(product_id),
        window=window,
        status=OutcomeStatus.FAILED,
        facts_ids=(facts.facts_id,),
        reason=reason,
        retrieved_at=retrieved,
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(acq_id, station_id, str(product_id), "unresolved-inventory"),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (facts.facts_id,)),),
        completeness=InventoryCompleteness.INCOMPLETE,
        access=f"ARPAE-SIMC it_arpae {spec.stream} response",
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(f"it_arpae:{spec.stream}:{acq_id}",),
        reason=reason,
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=reason,
        details={"station_id": station_id, "product_id": str(product_id), "outcome_id": outcome.outcome_id},
        provider_id=_PROVIDER_ID,
    )
    return ParsedSeries(
        rows=pl.DataFrame(schema=RowsSchema.polars_schema),
        series=(definition,),
        inventories=(inventory,),
        outcomes=(outcome,),
        issues=(issue,),
    )


def _append_disjoint_unresolved_bounds(
    outcomes: list[RetrievalOutcome],
    *,
    acq_id: str,
    definition: SourceSeries,
    facts_id: str,
    station_id: str,
    product_id: ProductId,
    requested_window: SeriesWindow,
    covered_start: datetime,
    covered_end: datetime,
    clipping_axis: ClippingAxis,
    retrieved: datetime | None,
    stream: str,
) -> None:
    if clipping_axis is ClippingAxis.CALENDAR_DATE:
        gap_before_boundary = datetime(covered_start.year, covered_start.month, covered_start.day, 0, 0, 0)
        gap_after_boundary = datetime(covered_end.year, covered_end.month, covered_end.day, 23, 59, 59, 999999)
    else:
        gap_before_boundary = covered_start
        gap_after_boundary = covered_end
    if requested_window.start < gap_before_boundary:
        pre_end = min(requested_window.end, gap_before_boundary - _ONE_US)
        if requested_window.start <= pre_end:
            gap = SeriesWindow(start=requested_window.start, end=pre_end, axis=requested_window.axis)
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "pre-gap"),
                    series_id=definition.series_id,
                    station_id=station_id,
                    product_id=str(product_id),
                    window=gap,
                    status=OutcomeStatus.UNRESOLVED,
                    facts_ids=(facts_id,),
                    reason=f"it_arpae rolling {stream} snapshot does not establish coverage before {covered_start.isoformat()}",
                    retrieved_at=retrieved,
                )
            )
    if requested_window.end > gap_after_boundary:
        post_start = max(requested_window.start, gap_after_boundary + _ONE_US)
        if post_start <= requested_window.end:
            gap = SeriesWindow(start=post_start, end=requested_window.end, axis=requested_window.axis)
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "post-gap"),
                    series_id=definition.series_id,
                    station_id=station_id,
                    product_id=str(product_id),
                    window=gap,
                    status=OutcomeStatus.UNRESOLVED,
                    facts_ids=(facts_id,),
                    reason=f"it_arpae rolling {stream} snapshot does not establish coverage after {covered_end.isoformat()}",
                    retrieved_at=retrieved,
                )
            )


def _finalize_parsed_series(
    *,
    station_id: str,
    product_id: ProductId,
    spec: ItArpaeProductSpec,
    times: list[datetime],
    values: list[float | None],
    payload: Payload,
    known_series: tuple[SourceSeries, ...],
    station_entry: ItArpaeStationCodeEntry | None,
    completeness: InventoryCompleteness,
) -> ParsedSeries:
    all_known = (*known_series, *payload.known_series)
    definition = _reuse_series(
        source_series(station_id, str(product_id), origin="response"),
        all_known,
    )
    facts = definition.facts[0]
    row_count = len(times)
    if row_count:
        if len(set(times)) != row_count:
            raise UnsupportedSourceStructureError(
                f"it_arpae {spec.product_id} response contains duplicate timestamps for station {station_id!r}"
            )
        rows = pl.DataFrame(
            {
                "station_id": [station_id] * row_count,
                "product_id": [str(product_id)] * row_count,
                "time": times,
                "value": values,
                "time_zone": [_UTC_ZONE] * row_count,
                "series_id": [definition.series_id] * row_count,
                "facts_id": [facts.facts_id] * row_count,
                "source_unit": [spec.source_unit] * row_count,
            },
            schema=RowsSchema.polars_schema,
        ).sort("time")
    else:
        rows = pl.DataFrame(schema=RowsSchema.polars_schema)

    validate_series_rows(rows, (definition,))

    window = _payload_window(payload)
    scope = payload.scope or SeriesScope(
        provider_ids=("it_arpae",),
        station_ids=(station_id,),
        product_ids=(str(product_id),),
    )
    retrieved = _retrieved_at(payload)
    acq_id = payload.acquisition_id
    evidence_str = f"it_arpae:{spec.stream}:{acq_id}"
    inventory_reason = (
        "Rolling real-time snapshot does not establish complete historical coverage"
        if completeness is InventoryCompleteness.INCOMPLETE
        else None
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(acq_id, station_id, str(product_id), "inventory"),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (facts.facts_id,)),),
        completeness=completeness,
        access=f"ARPAE-SIMC it_arpae {spec.stream} response",
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(evidence_str,),
        reason=inventory_reason,
    )
    outcomes: list[RetrievalOutcome] = []
    if spec.stream in ("portata_istantanea", "rt_data"):
        if rows.height:
            obs_times = rows["time"].to_list()
            covered_start = obs_times[0]
            covered_end = obs_times[-1]
            covered_window = SeriesWindow(start=covered_start, end=covered_end, axis=window.axis)
            obs_keys = tuple((facts.facts_id, ts, _UTC_ZONE) for ts in obs_times)
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "outcome"),
                    series_id=definition.series_id,
                    station_id=station_id,
                    product_id=str(product_id),
                    window=covered_window,
                    status=OutcomeStatus.SUCCESS,
                    facts_ids=(facts.facts_id,),
                    reason=None,
                    retrieved_at=retrieved,
                    coverage="observations",
                    observation_keys=obs_keys,
                )
            )
            _append_disjoint_unresolved_bounds(
                outcomes,
                acq_id=acq_id,
                definition=definition,
                facts_id=facts.facts_id,
                station_id=station_id,
                product_id=product_id,
                requested_window=window,
                covered_start=covered_start,
                covered_end=covered_end,
                clipping_axis=facts.clipping_axis,
                retrieved=retrieved,
                stream=spec.stream,
            )
        else:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "outcome"),
                    series_id=definition.series_id,
                    station_id=station_id,
                    product_id=str(product_id),
                    window=window,
                    status=OutcomeStatus.UNRESOLVED,
                    facts_ids=(facts.facts_id,),
                    reason=f"No observations returned in rolling it_arpae {spec.stream} snapshot",
                    retrieved_at=retrieved,
                )
            )
    else:
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(acq_id, station_id, str(product_id), definition.series_id, "outcome"),
                series_id=definition.series_id,
                station_id=station_id,
                product_id=str(product_id),
                window=window,
                status=OutcomeStatus.SUCCESS if rows.height else OutcomeStatus.EMPTY,
                facts_ids=(facts.facts_id,),
                reason=None if rows.height else "No observations returned in source response",
                retrieved_at=retrieved,
            )
        )
    annotations = _build_series_annotations(definition, spec, station_entry)
    return ParsedSeries(
        rows=rows,
        series=(definition,),
        inventories=(inventory,),
        outcomes=tuple(outcomes),
        issues=(),
        annotations=annotations,
    )


def decode_eve_page_with_meta(body: bytes) -> tuple[list[dict[str, object]], int | None]:
    """Decode one ``apps.arpae.it/REST/`` Python-Eve JSON page into ``(_items, meta_max_results)``."""
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UnsupportedSourceStructureError("it_arpae Eve response is not valid UTF-8 JSON") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("_items"), list):
        raise UnsupportedSourceStructureError("it_arpae Eve response lacks '_items' list")
    items = doc["_items"]
    for item in items:
        if not isinstance(item, dict):
            raise UnsupportedSourceStructureError("it_arpae Eve '_items' entry must be a JSON object")
    meta = doc.get("_meta")
    meta_max_results: int | None = None
    if isinstance(meta, dict):
        raw_max = meta.get("max_results")
        if type(raw_max) is int and raw_max > 0:
            meta_max_results = raw_max
    return items, meta_max_results


def decode_eve_page(body: bytes) -> list[dict[str, object]]:
    """Decode one ``apps.arpae.it/REST/`` Python-Eve JSON response page into ``_items``."""
    items, _ = decode_eve_page_with_meta(body)
    return items


def parse_eve_items(
    items: list[dict[str, object]],
    *,
    station_id: str,
    product_id: ProductId,
    payload: Payload,
    known_series: tuple[SourceSeries, ...],
    station_entry: ItArpaeStationCodeEntry | None,
) -> ParsedSeries:
    """Convert decoded Eve ``_items`` into ``ParsedSeries`` for one ``(station_id, product_id)``."""
    spec = SPECS_BY_PRODUCT_ID[str(product_id)]
    times: list[datetime] = []
    values: list[float | None] = []
    for item in items:
        item_station = item.get("station_id")
        if item_station is not None and str(item_station) != station_id:
            raise UnsupportedSourceStructureError(
                f"it_arpae Eve item station_id {item_station!r} disagrees with requested {station_id!r}"
            )
        times.append(_parse_rfc1123_utc(item.get("reftime")))
        values.append(_parse_numeric_or_null(item.get("value")))
    return _finalize_parsed_series(
        station_id=station_id,
        product_id=product_id,
        spec=spec,
        times=times,
        values=values,
        payload=payload,
        known_series=known_series,
        station_entry=station_entry,
        completeness=InventoryCompleteness.COMPLETE,
    )


def _decode_portata_istantanea_ndjson(
    body: bytes,
) -> dict[tuple[str, int, int], tuple[list[datetime], list[float | None]]]:
    """Decode ``portata_istantanea.json`` NDJSON once, keyed by ``(network, lon_e5, lat_e5)``."""
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UnsupportedSourceStructureError("it_arpae portata_istantanea.json is not valid UTF-8") from exc
    buckets: dict[tuple[str, int, int], tuple[list[datetime], list[float | None]]] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise UnsupportedSourceStructureError(
                "it_arpae portata_istantanea.json contains invalid JSON line"
            ) from exc
        if not isinstance(obj, dict):
            raise UnsupportedSourceStructureError("it_arpae portata_istantanea.json line must be a JSON object")
        network = obj.get("network")
        lon = obj.get("lon")
        lat = obj.get("lat")
        raw_date = obj.get("date")
        data_blocks = obj.get("data")
        if (
            not isinstance(network, str)
            or type(lon) is not int
            or type(lat) is not int
            or not isinstance(data_blocks, list)
        ):
            raise UnsupportedSourceStructureError("it_arpae portata_istantanea.json line missing required keys")
        if raw_date is None:
            continue
        obs_time = _parse_iso_utc(raw_date)
        for block in data_blocks:
            if not isinstance(block, dict):
                continue
            vars_map = block.get("vars")
            if not isinstance(vars_map, dict) or "B13226" not in vars_map:
                continue
            var_obj = vars_map["B13226"]
            if not isinstance(var_obj, dict) or "v" not in var_obj:
                raise UnsupportedSourceStructureError("it_arpae B13226 variable block lacks 'v'")
            val = _parse_numeric_or_null(var_obj["v"])
            key = (network, lon, lat)
            if key not in buckets:
                buckets[key] = ([], [])
            buckets[key][0].append(obs_time)
            buckets[key][1].append(val)
    return buckets


def _parse_rt_data_body(
    body: bytes,
    *,
    station_id: str,
    product_id: ProductId,
    payload: Payload,
    known_series: tuple[SourceSeries, ...],
    station_entry: ItArpaeStationCodeEntry | None,
) -> ParsedSeries:
    try:
        items = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UnsupportedSourceStructureError("it_arpae rt_data response is not valid UTF-8 JSON") from exc
    if not isinstance(items, list):
        raise UnsupportedSourceStructureError("it_arpae rt_data response must be a JSON list")
    spec = SPECS_BY_PRODUCT_ID[str(product_id)]
    times: list[datetime] = []
    values: list[float | None] = []
    for item in items:
        if not isinstance(item, dict) or "t" not in item or "v" not in item:
            raise UnsupportedSourceStructureError("it_arpae rt_data item must contain 't' and 'v'")
        times.append(_parse_iso_utc(item["t"]))
        values.append(_parse_numeric_or_null(item["v"]))
    return _finalize_parsed_series(
        station_id=station_id,
        product_id=product_id,
        spec=spec,
        times=times,
        values=values,
        payload=payload,
        known_series=known_series,
        station_entry=station_entry,
        completeness=InventoryCompleteness.INCOMPLETE,
    )


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
    *,
    known_series: tuple[SourceSeries, ...] = (),
    station_codes: Mapping[str, ItArpaeStationCodeEntry] = MappingProxyType({}),
) -> Mapping[tuple[str, ProductId], ParsedSeries]:
    """Decode a shared ``portata_istantanea.json`` payload once for all requested Po stations."""
    coords = payload.source_coordinates.value
    if not isinstance(coords, ItArpaePortataIstantaneaCoordinates):
        return {
            pair: parse(
                pair_payload,
                config,
                known_series=known_series,
                station_codes=station_codes,
            )
            for pair, pair_payload in pair_payloads.items()
        }
    validated_pairs: list[tuple[str, ProductId, Payload, str, ItArpaeStationCodeEntry | None]] = []
    for (station_id, product_id), pair_payload in pair_payloads.items():
        clean_station = validate_station_id(station_id)
        entry = station_codes.get(clean_station)
        if entry is None and "/" not in clean_station:
            raise FatalContractError(
                f"it_arpae portata_istantanea route lacks packaged station code for {clean_station!r}"
            )
        validated_pairs.append((station_id, product_id, pair_payload, clean_station, entry))
    try:
        buckets = _decode_portata_istantanea_ndjson(payload.content)
    except UnsupportedSourceStructureError as exc:
        return {
            (station_id, product_id): _unresolved_parse_result(
                pair_payload,
                clean_station,
                product_id,
                spec=SPECS_BY_PRODUCT_ID[str(product_id)],
                known_series=known_series,
                reason=str(exc),
            )
            for station_id, product_id, pair_payload, clean_station, _ in validated_pairs
        }

    results: dict[tuple[str, ProductId], ParsedSeries] = {}
    try:
        for station_id, product_id, pair_payload, clean_station, entry in validated_pairs:
            spec = SPECS_BY_PRODUCT_ID[str(product_id)]
            if entry is not None:
                net = entry.portata_istantanea_network or entry.dballe_network
                times, values = buckets.pop((net, entry.lon_e5, entry.lat_e5), ([], []))
            else:
                _, coord_part, net = clean_station.split("/")
                lon_s, lat_s = coord_part.split(",")
                times, values = buckets.pop((net, int(lon_s), int(lat_s)), ([], []))
            try:
                results[(station_id, product_id)] = _finalize_parsed_series(
                    station_id=clean_station,
                    product_id=product_id,
                    spec=spec,
                    times=times,
                    values=values,
                    payload=pair_payload,
                    known_series=known_series,
                    station_entry=entry,
                    completeness=InventoryCompleteness.INCOMPLETE,
                )
            except UnsupportedSourceStructureError as exc:
                results[(station_id, product_id)] = _unresolved_parse_result(
                    pair_payload,
                    clean_station,
                    product_id,
                    spec=spec,
                    known_series=known_series,
                    reason=str(exc),
                )
    finally:
        buckets.clear()
    return results


def parse(
    payload: Payload,
    config: ProviderConfig,
    *,
    known_series: tuple[SourceSeries, ...] = (),
    station_codes: Mapping[str, ItArpaeStationCodeEntry] = MappingProxyType({}),
) -> ParsedSeries:
    """Parse one ``it_arpae`` observation payload into native ``ParsedSeries``."""
    if len(payload.station_products) != 1:
        raise FatalContractError(
            f"it_arpae parse expects a single (station, product) pair; got {payload.station_products!r}"
        )
    raw_station, product_id = payload.station_products[0]
    station_id = validate_station_id(raw_station)
    coords = payload.source_coordinates.value
    entry = station_codes.get(station_id)
    spec = SPECS_BY_PRODUCT_ID[str(product_id)]
    if isinstance(coords, ItArpaeEveCoordinates):
        try:
            items = decode_eve_page(payload.content)
            return parse_eve_items(
                items,
                station_id=station_id,
                product_id=product_id,
                payload=payload,
                known_series=known_series,
                station_entry=entry,
            )
        except UnsupportedSourceStructureError as exc:
            return _unresolved_parse_result(
                payload,
                station_id,
                product_id,
                spec=spec,
                known_series=known_series,
                reason=str(exc),
            )
    if isinstance(coords, ItArpaeRtDataCoordinates):
        try:
            return _parse_rt_data_body(
                payload.content,
                station_id=station_id,
                product_id=product_id,
                payload=payload,
                known_series=known_series,
                station_entry=entry,
            )
        except UnsupportedSourceStructureError as exc:
            return _unresolved_parse_result(
                payload,
                station_id,
                product_id,
                spec=spec,
                known_series=known_series,
                reason=str(exc),
            )
    if isinstance(coords, ItArpaePortataIstantaneaCoordinates):
        narrowed = narrow_payload_for_pair(payload, station_id, product_id)
        grouped = parse_group(
            payload,
            {(station_id, product_id): narrowed},
            config,
            known_series=known_series,
            station_codes=station_codes,
        )
        return grouped[(station_id, product_id)]
    raise FatalContractError(f"Unsupported it_arpae coordinates in parse: {coords!r}")


__all__ = [
    "ItArpaeStationCodeEntry",
    "decode_eve_page",
    "decode_eve_page_with_meta",
    "parse",
    "parse_eve_items",
    "parse_group",
]
