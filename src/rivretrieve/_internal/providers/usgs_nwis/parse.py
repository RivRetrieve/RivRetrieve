"""Decode modern USGS features without conflating record and series identities.

Contributed by: Thiago von Däniken
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from functools import lru_cache
from typing import Any

import polars as pl
from pydantic import ValidationError

from rivretrieve._internal.engine import Payload, ProviderConfig, ZoneValue
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import build_rows_frame
from rivretrieve._internal.providers.usgs_nwis.annotations import (
    USGS_NWIS_CONTINUOUS_SCHEMA,
    USGS_NWIS_DAILY_SCHEMA,
)
from rivretrieve._internal.providers.usgs_nwis.config import UsgsNwisBatchCoordinates, UsgsNwisSourceCoordinates
from rivretrieve._internal.providers.usgs_nwis.metadata import NAMESPACE, source_series
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    AnnotationSchema,
    ObservationAnnotationTable,
)
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesWindow,
    SourceSeries,
    stable_id,
)

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIMESTAMP = re.compile(
    r"(?P<wall>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?)(?P<zone>Z|[+-][0-9]{2}:[0-9]{2})"
)
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
_MISSING = object()


@dataclass(frozen=True, slots=True)
class UsgsPageInterpretation:
    """Single-pass decoded USGS page together with acquisition pagination details."""

    parsed: ParsedSeries
    observation_keys: frozenset[tuple[str, datetime]]
    next_href: str | None = None
    document_error: str | None = None
    links_error: str | None = None


@dataclass(frozen=True, slots=True)
class UsgsBatchPageInterpretation:
    """Single-pass decoded multi-station USGS page keyed by ``(station, product)``."""

    interpretations: dict[tuple[str, ProductId], ParsedSeries]
    observation_keys_by_pair: dict[tuple[str, ProductId], frozenset[tuple[str, datetime]]]
    next_href: str | None = None
    document_error: str | None = None
    links_error: str | None = None
    unattributable_error: bool = False


@lru_cache(maxsize=64)
def _validated_offset(raw_zone: str) -> str:
    return ZoneValue("+00:00" if raw_zone == "Z" else raw_zone).value


@lru_cache(maxsize=64)
def _zone_tzinfo(zone: str) -> tzinfo:
    tz = datetime.fromisoformat(f"2000-01-01T00:00:00{zone}").tzinfo
    assert tz is not None
    return tz


def parse_time_label(value: object, daily: bool) -> tuple[datetime, str]:
    if not isinstance(value, str):
        raise ValueError("Observation time must be a string")
    if daily:
        if _DATE.fullmatch(value) is None:
            raise ValueError("Daily observation must publish a date-only label")
        return datetime.fromisoformat(value), "unknown"
    match = _TIMESTAMP.fullmatch(value)
    if match is None:
        raise ValueError("Continuous observation must publish an offset-bearing timestamp")
    zone = _validated_offset(match["zone"])
    return datetime.fromisoformat(match["wall"]), zone


def _value(properties: Mapping[str, object]) -> float | None:
    if "value" not in properties:
        raise ValueError("Missing mandatory observation value")
    value = properties["value"]
    if value is None:
        return None
    if not isinstance(value, str) or _NUMBER.fullmatch(value) is None:
        raise ValueError("Observation value must be a decimal string or present null")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Observation value is outside the finite numeric range")
    return number


def _next_href_from_document(document: Mapping[str, Any]) -> str | None:
    links = document.get("links")
    if not isinstance(links, list) or any(
        not isinstance(link, dict) or not isinstance(link.get("rel"), str) for link in links
    ):
        raise ValueError("USGS observation page has malformed links")
    following = [link for link in links if link["rel"] == "next"]
    if not following:
        return None
    if len(following) != 1 or not isinstance(following[0].get("href"), str):
        raise ValueError("USGS observation page requires one valid next link")
    return following[0]["href"]


@dataclass(slots=True)
class _PairAccum:
    station: str
    product: ProductId
    coordinates: UsgsNwisSourceCoordinates
    location: str
    payload: Payload
    window: SeriesWindow
    acquired: datetime | None
    capture: str
    daily: bool
    schema: AnnotationSchema
    known: dict[str, SourceSeries]
    identity_scope: Any
    definitions: dict[str, SourceSeries] = field(default_factory=dict)
    key_to_index: dict[tuple[str, datetime], int] = field(default_factory=dict)
    times: list[datetime] = field(default_factory=list)
    values: list[float | None] = field(default_factory=list)
    time_zones: list[str] = field(default_factory=list)
    series_ids: list[str] = field(default_factory=list)
    facts_ids: list[str] = field(default_factory=list)
    source_units: list[str | None] = field(default_factory=list)
    approvals: list[str | None] = field(default_factory=list)
    qualifiers: list[list[str] | None] = field(default_factory=list)
    method_categories: list[str | None] = field(default_factory=list)
    failures: dict[str | None, list[str]] = field(default_factory=dict)
    raw_id_to_sid: dict[str, str] = field(default_factory=dict)
    series_cache: dict[tuple[object, ...], SourceSeries] = field(default_factory=dict)
    facts_cache: dict[tuple[str, str | None, str, bool], PhysicalFacts] = field(default_factory=dict)
    seen_series_facts: dict[str, dict[str, PhysicalFacts]] = field(default_factory=dict)
    scope_matched: set[str] = field(default_factory=set)
    observation_keys: set[tuple[str, datetime]] = field(default_factory=set)

    @classmethod
    def create(
        cls,
        station: str,
        product: ProductId,
        coordinates: UsgsNwisSourceCoordinates,
        payload: Payload,
        content_hash: str,
    ) -> _PairAccum:
        location = coordinates.monitoring_location_id
        if not location:
            raise FatalContractError("USGS payload lacks its resolved source monitoring location")
        window = SeriesWindow(
            start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
            end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
            axis=payload.acquisition_axis,
        )
        acquired = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
        capture = stable_id(
            payload.acquisition_id,
            content_hash,
            acquired.isoformat() if acquired is not None else None,
            window.model_dump_json(),
        )
        daily = coordinates.endpoint == "daily"
        schema = USGS_NWIS_DAILY_SCHEMA if daily else USGS_NWIS_CONTINUOUS_SCHEMA
        known: dict[str, SourceSeries] = {}
        for item in payload.known_series:
            known.setdefault(item.series_id, item)
        identity_scope = payload.scope.model_copy(update={"predicates": ()}) if payload.scope is not None else None
        return cls(
            station=station,
            product=product,
            coordinates=coordinates,
            location=location,
            payload=payload,
            window=window,
            acquired=acquired,
            capture=capture,
            daily=daily,
            schema=schema,
            known=known,
            identity_scope=identity_scope,
        )


def _decode_feature_into_accum(
    feature: Any,
    acc: _PairAccum,
    *,
    collect_acquisition_details: bool,
) -> None:
    sid = None
    recorded_key = False
    try:
        if (
            not isinstance(feature, dict)
            or feature.get("type") != "Feature"
            or not isinstance(feature.get("properties"), dict)
        ):
            raise ValueError("Expected a GeoJSON Feature with properties")
        properties = feature["properties"]
        raw_identifier = properties.get("time_series_id")
        if isinstance(raw_identifier, str) and raw_identifier.strip():
            sid = acc.raw_id_to_sid.get(raw_identifier)
            if sid is None:
                sid = stable_id("usgs_nwis", acc.station, NAMESPACE, raw_identifier)
                acc.raw_id_to_sid[raw_identifier] = sid

        raw_loc = properties.get("monitoring_location_id")
        raw_param = properties.get("parameter_code")
        raw_stat = properties.get("statistic_id", _MISSING)
        raw_unit = properties.get("unit_of_measure")
        cache_key: tuple[object, ...] | None = None
        if (
            isinstance(raw_identifier, str)
            and isinstance(raw_loc, str)
            and isinstance(raw_param, str)
            and (raw_stat is _MISSING or isinstance(raw_stat, str) or raw_stat is None)
            and isinstance(raw_unit, str)
        ):
            cache_key = (raw_identifier, raw_loc, raw_param, raw_stat, raw_unit)

        series = acc.series_cache.get(cache_key) if cache_key is not None else None
        if series is None:
            series = source_series(
                properties,
                acc.station,
                acc.product,
                acc.coordinates,
                metadata=False,
                monitoring_location_id=acc.location,
                known_series=acc.payload.known_series,
                known_by_id=acc.known,
                facts_cache=acc.facts_cache,
            )
            if cache_key is not None:
                acc.series_cache[cache_key] = series

        sid = series.series_id
        current_facts = series.facts[0]
        prior = acc.definitions.get(sid)
        if prior is None:
            acc.definitions[sid] = series
            acc.seen_series_facts[sid] = {current_facts.facts_id: current_facts}
        else:
            facts_map = acc.seen_series_facts.setdefault(sid, {f.facts_id: f for f in prior.facts})
            existing_fact = facts_map.get(current_facts.facts_id)
            if existing_fact is None:
                facts_map[current_facts.facts_id] = current_facts
                acc.definitions[sid] = prior.model_copy(update={"facts": (*prior.facts, current_facts)})
            elif existing_fact != current_facts:
                raise FatalContractError("USGS fact identity reinterprets physical facts")

        if acc.identity_scope is not None and sid not in acc.scope_matched:
            if not acc.identity_scope.matches(acc.definitions[sid]):
                raise ValueError("Returned series identity contradicts the requested selector")
            acc.scope_matched.add(sid)

        stamp, zone = parse_time_label(properties.get("time"), acc.daily)
        identity_time = stamp if zone == "unknown" else stamp.replace(tzinfo=_zone_tzinfo(zone))
        if collect_acquisition_details and isinstance(raw_identifier, str) and raw_identifier:
            acc.observation_keys.add((raw_identifier, identity_time))
            recorded_key = True

        number = _value(properties)
        qualifier = properties.get("qualifier")
        if qualifier is None:
            norm_qualifier: list[str] | None = None
        elif isinstance(qualifier, str):
            norm_qualifier = [qualifier]
        elif isinstance(qualifier, list) and all(isinstance(item, str) for item in qualifier):
            norm_qualifier = qualifier
        else:
            raise ValueError("Qualifier must be a source string, string array or null")
        approval = properties.get("approval_status")
        if approval is not None and not isinstance(approval, str):
            raise ValueError("Approval status must be a source string or null")
        method_category: str | None = None
        if not acc.daily:
            raw_method = properties.get("method_category")
            if raw_method is not None and not isinstance(raw_method, str):
                raise ValueError("Method category must be a source string or null")
            method_category = raw_method
        facts_id = current_facts.facts_id
        source_unit = current_facts.source_unit.value
        key = (sid, identity_time)
        existing_idx = acc.key_to_index.get(key)
        if existing_idx is not None:
            if (
                acc.times[existing_idx] != stamp
                or acc.values[existing_idx] != number
                or acc.time_zones[existing_idx] != zone
                or acc.facts_ids[existing_idx] != facts_id
                or acc.source_units[existing_idx] != source_unit
                or acc.approvals[existing_idx] != approval
                or acc.qualifiers[existing_idx] != norm_qualifier
                or (not acc.daily and acc.method_categories[existing_idx] != method_category)
            ):
                raise ValueError("Conflicting observations for the same series and time")
        else:
            acc.key_to_index[key] = len(acc.times)
            acc.times.append(stamp)
            acc.values.append(number)
            acc.time_zones.append(zone)
            acc.series_ids.append(sid)
            acc.facts_ids.append(facts_id)
            acc.source_units.append(source_unit)
            acc.approvals.append(approval)
            acc.qualifiers.append(norm_qualifier)
            if not acc.daily:
                acc.method_categories.append(method_category)
    except ValidationError as error:
        raise FatalContractError("Invalid internal USGS source-series definition") from error
    except (KeyError, TypeError, ValueError) as error:
        if (
            collect_acquisition_details
            and not recorded_key
            and isinstance(feature, dict)
            and isinstance(feature.get("properties"), dict)
        ):
            err_props = feature["properties"]
            err_id = err_props.get("time_series_id")
            if isinstance(err_id, str) and err_id:
                try:
                    err_stamp, err_zone = parse_time_label(err_props.get("time"), acc.daily)
                except ValueError:
                    pass
                else:
                    acc.observation_keys.add(
                        (
                            err_id,
                            err_stamp if err_zone == "unknown" else err_stamp.replace(tzinfo=_zone_tzinfo(err_zone)),
                        )
                    )
        if sid is not None and sid in acc.known:
            acc.definitions.setdefault(sid, acc.known[sid])
        acc.failures.setdefault(sid, []).append(str(error))


def _finalize_accum(acc: _PairAccum) -> ParsedSeries:
    outcomes = []
    issues = []
    for sid in dict.fromkeys((*acc.definitions, *acc.failures)):
        definition = acc.definitions.get(sid) if sid is not None else None
        reasons = acc.failures.get(sid)
        status = OutcomeStatus.UNSUPPORTED if reasons else OutcomeStatus.SUCCESS
        reason = "; ".join(sorted(set(reasons))) if reasons else None
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(acc.capture, sid, status, reason),
                series_id=sid,
                station_id=acc.station,
                product_id=acc.product,
                window=acc.window,
                status=status,
                facts_ids=tuple(f.facts_id for f in definition.facts) if definition else (),
                reason=reason,
                retrieved_at=acc.acquired,
                calls=tuple(item.attempt_id for item in acc.payload.attempt_traces) or (acc.payload.acquisition_id,),
            )
        )
        if reason:
            issues.append(
                Issue(
                    severity="warning",
                    code="unsupported_source_series",
                    message=reason,
                    provider_id=ProviderId("usgs_nwis"),
                    details={"station_id": acc.station, "product_id": acc.product, "series_id": sid},
                )
            )
    failed_sids = {k for k in acc.failures if k is not None}
    if not failed_sids:
        times = acc.times
        values = acc.values
        time_zones: str | list[str] = "unknown" if acc.daily else acc.time_zones
        series_ids = acc.series_ids
        facts_ids = acc.facts_ids
        source_units = acc.source_units
        approvals = acc.approvals
        qualifiers = acc.qualifiers
        method_categories = acc.method_categories
    else:
        keep = [i for i, sid in enumerate(acc.series_ids) if sid not in failed_sids]
        times = [acc.times[i] for i in keep]
        values = [acc.values[i] for i in keep]
        time_zones = "unknown" if acc.daily else [acc.time_zones[i] for i in keep]
        series_ids = [acc.series_ids[i] for i in keep]
        facts_ids = [acc.facts_ids[i] for i in keep]
        source_units = [acc.source_units[i] for i in keep]
        approvals = [acc.approvals[i] for i in keep]
        qualifiers = [acc.qualifiers[i] for i in keep]
        method_categories = [acc.method_categories[i] for i in keep] if not acc.daily else []
    frame = build_rows_frame(
        station_id=acc.station,
        product_id=acc.product,
        times=times,
        values=values,
        time_zone=time_zones,
        series_id=series_ids,
        facts_id=facts_ids,
        source_unit=source_units,
    )
    if frame.height > 0:
        ann_columns: dict[str, pl.Series] = {
            "approval_status": pl.Series("approval_status", approvals, dtype=pl.String),
            "qualifier": pl.Series("qualifier", qualifiers, dtype=pl.List(pl.String)),
        }
        if not acc.daily:
            ann_columns["method_category"] = pl.Series("method_category", method_categories, dtype=pl.String)
        ann_table = ObservationAnnotationTable.from_measured_rows(
            schema=acc.schema,
            rows=frame,
            columns=ann_columns,
        )
        annotations = AnnotationBundle(observation_tables={acc.schema.schema_id: ann_table})
    else:
        annotations = AnnotationBundle.empty()
    return ParsedSeries(
        frame, tuple(acc.definitions.values()), (), tuple(outcomes), tuple(issues), annotations=annotations
    )


def _decode_document(
    content: bytes,
    *,
    collect_acquisition_details: bool,
) -> tuple[list[Any], str | None, str | None, str | None, str | None]:
    next_href: str | None = None
    document_error: str | None = None
    links_error: str | None = None
    failure_msg: str | None = None
    features: list[Any] = []
    try:
        document = json.loads(content)
    except (ValueError, UnicodeDecodeError) as error:
        failure_msg = f"Unreadable modern USGS response: {error}"
        if collect_acquisition_details:
            document_error = "USGS observation response is not valid JSON"
    else:
        if (
            not isinstance(document, dict)
            or document.get("type") != "FeatureCollection"
            or not isinstance(document.get("features"), list)
        ):
            failure_msg = "Unreadable modern USGS response: Expected a GeoJSON FeatureCollection with a features array"
            if collect_acquisition_details:
                document_error = "USGS observation response must be a FeatureCollection"
        else:
            features = document["features"]
            if collect_acquisition_details:
                try:
                    next_href = _next_href_from_document(document)
                except ValueError as error:
                    links_error = str(error)
    return features, failure_msg, next_href, document_error, links_error


def _validated_product_route(
    product: ProductId,
    coordinates: UsgsNwisSourceCoordinates | UsgsNwisBatchCoordinates,
    provider_config: ProviderConfig,
) -> None:
    try:
        configured = provider_config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"USGS product is absent from provider configuration: {product}") from error
    if not isinstance(configured, UsgsNwisSourceCoordinates):
        raise FatalContractError("USGS payload has invalid source coordinates")
    if (coordinates.endpoint, coordinates.parameter_code, coordinates.statistic_code) != (
        configured.endpoint,
        configured.parameter_code,
        configured.statistic_code,
    ):
        raise FatalContractError("USGS payload coordinates contradict the configured route")


def interpret_page(
    payload: Payload,
    provider_config: ProviderConfig,
    *,
    collect_acquisition_details: bool = True,
) -> UsgsPageInterpretation:
    """Parse one exact publisher page once, optionally extracting pagination details."""
    if len(payload.station_products) != 1:
        raise FatalContractError("USGS payload requires exactly one station-product pair")
    station, product = payload.station_products[0]
    coordinates = payload.source_coordinates.value
    if not isinstance(coordinates, UsgsNwisSourceCoordinates):
        raise FatalContractError("USGS payload has invalid source coordinates")
    _validated_product_route(product, coordinates, provider_config)
    content_hash = hashlib.sha256(payload.content).hexdigest()
    acc = _PairAccum.create(station, product, coordinates, payload, content_hash)

    features, failure_msg, next_href, document_error, links_error = _decode_document(
        payload.content, collect_acquisition_details=collect_acquisition_details
    )
    if failure_msg is not None:
        acc.failures[None] = [failure_msg]
    for feature in features:
        _decode_feature_into_accum(feature, acc, collect_acquisition_details=collect_acquisition_details)

    return UsgsPageInterpretation(
        parsed=_finalize_accum(acc),
        observation_keys=frozenset(acc.observation_keys),
        next_href=next_href,
        document_error=document_error,
        links_error=links_error,
    )


def interpret_batch_page(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    provider_config: ProviderConfig,
    *,
    collect_acquisition_details: bool = True,
) -> UsgsBatchPageInterpretation:
    """Decode one multi-station USGS GeoJSON page in a single pass keyed by pair."""
    coordinates = payload.source_coordinates.value
    if not isinstance(coordinates, UsgsNwisBatchCoordinates):
        raise FatalContractError("USGS batched page requires UsgsNwisBatchCoordinates")
    station_to_location = dict(coordinates.monitoring_locations)
    batch_locations = set(station_to_location.values())
    content_hash = hashlib.sha256(payload.content).hexdigest()

    accums: dict[tuple[str, ProductId], _PairAccum] = {}
    accums_by_location: dict[str, _PairAccum] = {}
    for pair_key, pair_payload in pair_payloads.items():
        station, product = pair_key
        _validated_product_route(product, coordinates, provider_config)
        location = station_to_location.get(station)
        if not location:
            raise FatalContractError("USGS payload lacks its resolved source monitoring location")
        pair_coords = UsgsNwisSourceCoordinates(
            endpoint=coordinates.endpoint,
            parameter_code=coordinates.parameter_code,
            statistic_code=coordinates.statistic_code,
            monitoring_location_id=location,
        )
        acc = _PairAccum.create(station, product, pair_coords, pair_payload, content_hash)
        accums[pair_key] = acc
        accums_by_location[location] = acc

    features, failure_msg, next_href, document_error, links_error = _decode_document(
        payload.content, collect_acquisition_details=collect_acquisition_details
    )
    if failure_msg is not None:
        for acc in accums.values():
            acc.failures[None] = [failure_msg]

    unattributable_error = False
    for feature in features:
        if (
            not isinstance(feature, dict)
            or feature.get("type") != "Feature"
            or not isinstance(feature.get("properties"), dict)
        ):
            unattributable_error = True
            for acc in accums.values():
                acc.failures.setdefault(None, []).append("Expected a GeoJSON Feature with properties")
            continue
        raw_loc = feature["properties"].get("monitoring_location_id")
        if isinstance(raw_loc, str) and raw_loc in accums_by_location:
            _decode_feature_into_accum(
                feature, accums_by_location[raw_loc], collect_acquisition_details=collect_acquisition_details
            )
        elif isinstance(raw_loc, str) and raw_loc in batch_locations:
            # Narrowed single-pair fallback skips sibling batch stations' features cleanly.
            continue
        else:
            unattributable_error = True
            for acc in accums.values():
                acc.failures.setdefault(None, []).append(
                    "Returned feature lacks an expected batch monitoring_location_id"
                )

    interpretations = {pair_key: _finalize_accum(acc) for pair_key, acc in accums.items()}
    observation_keys_by_pair = {pair_key: frozenset(acc.observation_keys) for pair_key, acc in accums.items()}
    return UsgsBatchPageInterpretation(
        interpretations=interpretations,
        observation_keys_by_pair=observation_keys_by_pair,
        next_href=next_href,
        document_error=document_error,
        links_error=links_error,
        unattributable_error=unattributable_error,
    )


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Parse one exact publisher page; acquisition establishes chain completeness."""
    if isinstance(payload.source_coordinates.value, UsgsNwisBatchCoordinates):
        if len(payload.station_products) != 1:
            raise FatalContractError("USGS parse requires a narrowed single station-product payload")
        pair_key = payload.station_products[0]
        return interpret_batch_page(
            payload,
            {pair_key: payload},
            provider_config,
            collect_acquisition_details=False,
        ).interpretations[pair_key]
    return interpret_page(payload, provider_config, collect_acquisition_details=False).parsed
