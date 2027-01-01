"""Germany (Schleswig-Holstein) LfU SH Pegel (``de_sh``) series identity, physical facts, and pure CSV parser."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Final, Literal, cast

import polars as pl

from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_native_frame
from rivretrieve._internal.source_annotations import AnnotationBundle, ObservationAnnotationTable
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    known,
    reuse_known_series,
    stable_id,
)

from .annotations import build_observation_annotations
from .plugin import PROVIDER_ID

type ValueType = Literal["mw", "ew", "thw", "tlw"]

VALUE_TYPES: Final[tuple[ValueType, ...]] = ("mw", "ew", "thw", "tlw")
_VALUE_TYPE_SET: Final[frozenset[str]] = frozenset(VALUE_TYPES)
_VALUE_TYPE_ORDER: Final[dict[str, int]] = {vt: idx for idx, vt in enumerate(VALUE_TYPES)}
_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
_DECIMAL_VALUE_RE = re.compile(r"\A-?[0-9]+(?:\.[0-9]+)?\Z")

_LISTING_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.ckan_pegel_listings"
_SCHEMA_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.frictionless_schemas"


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """Verified physical and CSV schema contract for one LfU SH product."""

    product_id: Literal["abfluss", "wasserstand"]
    native_id: str
    quantity: Literal["discharge", "stage"]
    source_unit: str
    normalized_unit: str
    time_zone: str | None
    expected_header: str
    status_field: str


PRODUCT_SPECS: Final[Mapping[str, ProductSpec]] = {
    "abfluss": ProductSpec(
        product_id="abfluss",
        native_id="abfluss",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        time_zone=None,
        expected_header="Zeit;abfluss;abfluss_status;valueType",
        status_field="abfluss_status",
    ),
    "wasserstand": ProductSpec(
        product_id="wasserstand",
        native_id="wasserstand",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        time_zone="+01:00",
        expected_header="Zeit[MEZ];wasserstand;wasserstand_status;valueType",
        status_field="wasserstand_status",
    ),
}


@dataclass(frozen=True, slots=True)
class ParsedDeShStream:
    """One response-discovered ``valueType`` stream parsed from an LfU SH observation CSV."""

    series: SourceSeries
    native_frame: pl.DataFrame
    annotations: ObservationAnnotationTable


@dataclass(frozen=True, slots=True)
class ParsedDeShCsv:
    """All response-discovered ``valueType`` streams and merged slot annotations for one CSV."""

    streams: tuple[ParsedDeShStream, ...]
    annotations: AnnotationBundle


def _require_spec(product_id: str) -> ProductSpec:
    spec = PRODUCT_SPECS.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id: {product_id!r}")
    return spec


def _base_temporal_and_vertical(spec: ProductSpec) -> tuple[EvidenceFact, EvidenceFact, EvidenceFact]:
    silent_schema = EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=(_SCHEMA_EVIDENCE,))
    tz_fact = known(spec.time_zone, _SCHEMA_EVIDENCE) if spec.time_zone is not None else silent_schema
    if spec.quantity == "stage":
        vref = silent_schema
        vdatum = silent_schema
    else:
        vref = EvidenceFact()
        vdatum = EvidenceFact()
    return tz_fact, vref, vdatum


@lru_cache(maxsize=8)
def placeholder_physical_facts(product_id: str) -> PhysicalFacts:
    """Build offline catalogue placeholder ``PhysicalFacts`` before response ``valueType`` discovery."""
    spec = _require_spec(product_id)
    tz_fact, vref, vdatum = _base_temporal_and_vertical(spec)
    silent_schema = EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=(_SCHEMA_EVIDENCE,))
    unestablished = EvidenceFact(state=EvidenceState.NOT_ESTABLISHED, evidence=(_SCHEMA_EVIDENCE,))
    fact = PhysicalFacts(
        facts_id="unidentified",
        quantity=EvidenceFact(
            value=spec.quantity,
            state=EvidenceState.KNOWN,
            evidence=(_LISTING_EVIDENCE, _SCHEMA_EVIDENCE),
        ),
        source_unit=known(spec.source_unit, _SCHEMA_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=unestablished,
        statistic=unestablished,
        temporal_support=unestablished,
        day_definition=silent_schema,
        timestamp_anchor=silent_schema,
        time_zone=tz_fact,
        vertical_reference=vref,
        vertical_datum=vdatum,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        label_time=None,
    )
    return fact.model_copy(update={"facts_id": stable_id(fact.model_dump_json(exclude={"facts_id"}))})


@lru_cache(maxsize=16)
def physical_facts(product_id: str, value_type: ValueType) -> PhysicalFacts:
    """Build concrete ``PhysicalFacts`` for one ``(product_id, valueType)`` stream."""
    spec = _require_spec(product_id)
    if value_type not in _VALUE_TYPE_SET:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} valueType: {value_type!r}")
    tz_fact, vref, vdatum = _base_temporal_and_vertical(spec)
    silent_schema = EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=(_SCHEMA_EVIDENCE,))

    if value_type == "mw":
        frequency = known("P1D", _SCHEMA_EVIDENCE)
        statistic = known("mean", _SCHEMA_EVIDENCE)
        clipping_axis = ClippingAxis.CALENDAR_DATE
    elif value_type == "ew":
        frequency = silent_schema
        statistic = silent_schema
        clipping_axis = ClippingAxis.SOURCE_TIMESTAMP
    elif value_type == "thw":
        frequency = silent_schema
        statistic = known("max", _SCHEMA_EVIDENCE)
        clipping_axis = ClippingAxis.SOURCE_TIMESTAMP
    else:
        frequency = silent_schema
        statistic = known("min", _SCHEMA_EVIDENCE)
        clipping_axis = ClippingAxis.SOURCE_TIMESTAMP

    fact = PhysicalFacts(
        facts_id="unidentified",
        quantity=EvidenceFact(
            value=spec.quantity,
            state=EvidenceState.KNOWN,
            evidence=(_LISTING_EVIDENCE, _SCHEMA_EVIDENCE),
        ),
        source_unit=known(spec.source_unit, _SCHEMA_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=frequency,
        statistic=statistic,
        temporal_support=silent_schema,
        day_definition=silent_schema,
        timestamp_anchor=silent_schema,
        time_zone=tz_fact,
        vertical_reference=vref,
        vertical_datum=vdatum,
        clipping_axis=clipping_axis,
        label_time=None,
    )
    return fact.model_copy(update={"facts_id": stable_id(fact.model_dump_json(exclude={"facts_id"}))})


@lru_cache(maxsize=8)
def placeholder_identity(product_id: str) -> SourceIdentity:
    """Build offline catalogue response-origin placeholder ``SourceIdentity`` (``published_id=None``)."""
    spec = _require_spec(product_id)
    return SourceIdentity(
        namespace=f"{PROVIDER_ID}.{spec.product_id}",
        published_id=None,
        origin="response",
        evidence=(_LISTING_EVIDENCE, _SCHEMA_EVIDENCE),
    )


@lru_cache(maxsize=16)
def series_identity(product_id: str, value_type: ValueType) -> SourceIdentity:
    """Build concrete response-discovered ``SourceIdentity`` keyed by publisher ``valueType``."""
    spec = _require_spec(product_id)
    if value_type not in _VALUE_TYPE_SET:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} valueType: {value_type!r}")
    return SourceIdentity(
        namespace=f"{PROVIDER_ID}.{spec.product_id}",
        published_id=value_type,
        origin="response",
        evidence=(_SCHEMA_EVIDENCE,),
    )


def concrete_known_series(known_series: tuple[SourceSeries, ...]) -> tuple[SourceSeries, ...]:
    """Filter ``known_series`` to concrete response-discovered series, skipping offline placeholders."""
    return tuple(
        item for item in known_series if item.identity.origin == "response" and item.identity.published_id is not None
    )


def source_series(
    station_id: str,
    product_id: str,
    value_type: ValueType,
    *,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceSeries:
    """Build or reuse one concrete response-discovered ``SourceSeries`` for ``(station_id, product_id, value_type)``."""
    identity = series_identity(product_id, value_type)
    facts = physical_facts(product_id, value_type)
    definition = SourceSeries(
        series_id=stable_id(str(PROVIDER_ID), station_id, identity.namespace, identity.published_id),
        provider_id=str(PROVIDER_ID),
        station_id=station_id,
        product_id=product_id,
        identity=identity,
        variant=value_type,
        facts=(facts,),
    )
    concrete = concrete_known_series(known_series)
    return reuse_known_series(definition, concrete) if concrete else definition


def describe_catalogue_placeholders() -> SourceDescriptions:
    """Build offline response-origin product placeholders for ``source_series.parquet`` and ``physical_facts.parquet``."""
    descriptions = tuple(
        SourceDescription(
            product_id=product_id,
            native_coordinate=PRODUCT_SPECS[product_id].native_id,
            identity=placeholder_identity(product_id),
            variant=None,
            facts=(placeholder_physical_facts(product_id),),
        )
        for product_id in sorted(PRODUCT_SPECS)
    )
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=descriptions)


def parse_observation_csv(
    payload: bytes,
    *,
    station_id: str,
    product_id: str,
    known_series: tuple[SourceSeries, ...] = (),
) -> ParsedDeShCsv:
    """Parse one LfU SH ISO-8859-1 semicolon CSV fail-closed into per-``valueType`` streams and slot annotations."""
    spec = _require_spec(product_id)
    if not payload or not payload.strip():
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {product_id} CSV for station {station_id} is empty")
    text = payload.decode("iso-8859-1")
    normalized_text = text.replace("\r\n", "\n")
    if "\r" in normalized_text:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} CSV for station {station_id} contains stray carriage return"
        )
    lines = normalized_text.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {product_id} CSV for station {station_id} is empty")
    header = lines[0]
    if header != spec.expected_header:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} CSV for station {station_id} has unexpected header {header!r}, "
            f"expected {spec.expected_header!r}"
        )

    if len(lines) == 1:
        return ParsedDeShCsv(streams=(), annotations=AnnotationBundle())

    slots_by_vt: dict[ValueType, list[tuple[datetime, float | None, int]]] = {}
    seen_keys: dict[ValueType, set[datetime]] = {}

    for line_no, raw_line in enumerate(lines[1:], start=2):
        parts = raw_line.split(";")
        if len(parts) != 4:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {product_id} CSV station {station_id} line {line_no} expected 4 columns, got {len(parts)}"
            )
        raw_time, raw_val, raw_status, raw_vt = parts

        if _TIMESTAMP_RE.fullmatch(raw_time) is None:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {product_id} CSV station {station_id} line {line_no} has invalid timestamp {raw_time!r}"
            )
        try:
            obs_time = datetime.strptime(raw_time, "%Y-%m-%d %H:%M:%S")
        except ValueError as exc:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {product_id} CSV station {station_id} line {line_no} has invalid calendar timestamp {raw_time!r}"
            ) from exc

        if raw_vt not in _VALUE_TYPE_SET:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {product_id} CSV station {station_id} line {line_no} has unknown valueType {raw_vt!r}"
            )
        vt = cast("ValueType", raw_vt)
        if vt == "mw" and (obs_time.hour != 0 or obs_time.minute != 0 or obs_time.second != 0):
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {product_id} CSV station {station_id} line {line_no} mw row requires 00:00:00 time, got {raw_time!r}"
            )

        if raw_status == "0":
            status_val = 0
        elif raw_status == "1":
            status_val = 1
        else:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {product_id} CSV station {station_id} line {line_no} has invalid status {raw_status!r}"
            )

        if raw_val == "null":
            num_val: float | None = None
        else:
            if _DECIMAL_VALUE_RE.fullmatch(raw_val) is None:
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} {product_id} CSV station {station_id} line {line_no} has invalid numeric value {raw_val!r}"
                )
            try:
                parsed_float = float(raw_val)
            except ValueError as exc:
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} {product_id} CSV station {station_id} line {line_no} has invalid numeric value {raw_val!r}"
                ) from exc
            if not math.isfinite(parsed_float):
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} {product_id} CSV station {station_id} line {line_no} has non-finite numeric value {raw_val!r}"
                )
            num_val = parsed_float

        seen_vt = seen_keys.setdefault(vt, set())
        if obs_time in seen_vt:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {product_id} CSV station {station_id} line {line_no} has duplicate ({raw_time!r}, {vt!r}) entry"
            )
        seen_vt.add(obs_time)
        slots_by_vt.setdefault(vt, []).append((obs_time, num_val, status_val))

    row_tz = spec.time_zone if spec.time_zone is not None else "unknown"
    concrete_known = concrete_known_series(known_series)
    ordered_vts = sorted(slots_by_vt, key=lambda key: _VALUE_TYPE_ORDER[key])

    streams: list[ParsedDeShStream] = []
    stream_bundles: list[AnnotationBundle] = []
    row_offsets: list[int] = []
    total_measured = 0

    for vt in ordered_vts:
        slots = slots_by_vt[vt]
        slots.sort(key=lambda item: item[0])

        series_def = source_series(station_id, product_id, vt, known_series=concrete_known)
        facts_id = series_def.facts[0].facts_id

        slot_times: list[datetime] = []
        slot_measured: list[bool] = []
        slot_indices: list[int | None] = []
        slot_statuses: list[int] = []
        measured_times: list[datetime] = []
        measured_values: list[float] = []

        local_idx = 0
        for obs_time, num_val, status_val in slots:
            slot_times.append(obs_time)
            slot_statuses.append(status_val)
            if num_val is None:
                slot_measured.append(False)
                slot_indices.append(None)
            else:
                slot_measured.append(True)
                slot_indices.append(local_idx)
                measured_times.append(obs_time)
                measured_values.append(num_val)
                local_idx += 1

        native_frame = build_native_frame(
            station_id=station_id,
            product_id=product_id,
            times=measured_times,
            values=measured_values,
            time_zone=row_tz,
        )
        ann_table = build_observation_annotations(
            product_id,
            series_id=series_def.series_id,
            facts_id=facts_id,
            station_id=station_id,
            times=slot_times,
            measured=slot_measured,
            measurement_indices=slot_indices,
            statuses=slot_statuses,
        )
        streams.append(ParsedDeShStream(series=series_def, native_frame=native_frame, annotations=ann_table))
        stream_bundles.append(AnnotationBundle(observation_tables={ann_table.schema.schema_id: ann_table}))
        row_offsets.append(total_measured)
        total_measured += local_idx

    if len(stream_bundles) == 1:
        merged_annotations = stream_bundles[0]
    else:
        identity_map = {idx: idx for idx in range(total_measured)}
        merged_annotations = AnnotationBundle.merge_sorted(
            stream_bundles,
            row_offsets=row_offsets,
            old_to_new=identity_map,
        )
    return ParsedDeShCsv(streams=tuple(streams), annotations=merged_annotations)


__all__ = [
    "PRODUCT_SPECS",
    "VALUE_TYPES",
    "ParsedDeShCsv",
    "ParsedDeShStream",
    "ProductSpec",
    "ValueType",
    "concrete_known_series",
    "describe_catalogue_placeholders",
    "parse_observation_csv",
    "physical_facts",
    "placeholder_identity",
    "placeholder_physical_facts",
    "series_identity",
    "source_series",
]
