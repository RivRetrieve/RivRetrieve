"""Evidence, identity, inventory and outcomes for source observation series.

These values describe independent responsibilities. Inventory is not coverage,
and a published identifier is not a physical classification.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from functools import lru_cache
from typing import Literal

import polars as pl
from pydantic import BaseModel, ConfigDict, SerializerFunctionWrapHandler, model_serializer, model_validator

from rivretrieve._internal.frequency import DAILY, MONTHLY, canonicalize_frequency
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.source_annotations import AnnotationBundle
from rivretrieve._internal.time_axis import TimeAxis


class EvidenceState(StrEnum):
    """Whether a physical fact is known, absent from the source, or not established here."""

    KNOWN = "known"
    SOURCE_SILENT = "source_silent"
    NOT_ESTABLISHED = "not_established"


class EvidenceFact(BaseModel):
    """One independently established physical fact and its evidence.

    ``known`` requires a nonempty value and evidence. ``source_silent`` means
    the source does not state the fact; ``not_established`` means it has not
    been established here. Both unknown states retain a null value."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    value: str | None = None
    state: EvidenceState = EvidenceState.NOT_ESTABLISHED
    evidence: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check(self) -> EvidenceFact:
        if (self.state is EvidenceState.KNOWN) != (self.value is not None):
            raise ValueError("Only established facts carry a value")
        if self.value == "":
            raise ValueError("A known physical fact cannot be empty")
        if self.state is EvidenceState.KNOWN and not self.evidence:
            raise ValueError("An established fact requires evidence")
        return self


def known(value: str, evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=(evidence,))


class ClippingAxis(StrEnum):
    """Whether a request clips calendar dates, calendar months, or source wall-clock timestamps."""

    CALENDAR_DATE = "calendar_date"
    CALENDAR_MONTH = "calendar_month"
    SOURCE_TIMESTAMP = "source_timestamp"


class SourceUnitCodeDefinition(BaseModel):
    """Published meaning of a unit code for one provider access namespace."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    provider_id: str
    namespace: str
    code: str
    unit: str
    evidence: tuple[str, ...]

    @model_validator(mode="after")
    def check(self) -> SourceUnitCodeDefinition:
        if not all((self.provider_id, self.namespace, self.code, self.unit)):
            raise ValueError("A source-unit code definition requires nonempty context, code, and unit")
        if not self.evidence or any(not item for item in self.evidence):
            raise ValueError("A source-unit code definition requires nonempty evidence")
        return self


class PhysicalFacts(BaseModel):
    """Physical meaning for one fact segment within a source series.

    Each EvidenceFact retains its own knowledge state. Frequency and statistic
    describe observations, not how often the service updates. Temporal support
    describes the interval represented by a value. Day definition, timestamp
    anchor and time zone remain independent facts; none is inferred from another.
    ``normalized_unit`` preserves the source unit scale and zero. Conversion
    to the output unit is described by Admission, not by unit normalization.
    ``facts_id`` joins this segment to observation rows and retrieval outcomes."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    facts_id: str
    quantity: EvidenceFact = EvidenceFact()
    source_unit: EvidenceFact = EvidenceFact()
    normalized_unit: str | None = None
    source_unit_definition: SourceUnitCodeDefinition | None = None
    frequency: EvidenceFact = EvidenceFact()
    statistic: EvidenceFact = EvidenceFact()
    temporal_support: EvidenceFact = EvidenceFact()
    day_definition: EvidenceFact = EvidenceFact()
    timestamp_anchor: EvidenceFact = EvidenceFact()
    time_zone: EvidenceFact = EvidenceFact()
    vertical_reference: EvidenceFact = EvidenceFact()
    vertical_datum: EvidenceFact = EvidenceFact()
    clipping_axis: ClippingAxis = ClippingAxis.SOURCE_TIMESTAMP
    label_time: str | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        values: dict[str, object] = handler(self)
        if self.source_unit_definition is None:
            values.pop("source_unit_definition", None)
        return values

    @model_validator(mode="after")
    def check(self) -> PhysicalFacts:
        if not self.facts_id:
            raise ValueError("facts_id is required")
        if self.normalized_unit is not None and self.source_unit.state is not EvidenceState.KNOWN:
            raise ValueError("A normalized unit requires an established source unit")
        if self.source_unit_definition is not None and (
            self.source_unit.state is not EvidenceState.KNOWN
            or self.source_unit_definition.code != self.source_unit.value
        ):
            raise ValueError("Source-unit code definition must match the known published source-unit code")
        defect = _normalization_defect(
            self.source_unit.value, self.normalized_unit, self.source_unit.evidence, self.source_unit_definition
        )
        if defect is not None:
            raise ValueError(defect)
        if self.frequency.state is EvidenceState.KNOWN:
            if self.frequency.value is None:  # pragma: no cover - rejected by EvidenceFact
                raise ValueError("Known frequency requires a value")
            canonical = canonicalize_frequency(self.frequency.value)
            if canonical != self.frequency.value:
                object.__setattr__(
                    self,
                    "frequency",
                    EvidenceFact(value=canonical, state=EvidenceState.KNOWN, evidence=self.frequency.evidence),
                )
        if self.clipping_axis is ClippingAxis.CALENDAR_DATE and self.frequency.value != DAILY.canonical:
            raise ValueError(f"Calendar-date clipping requires established {DAILY.canonical} frequency")
        if self.clipping_axis is ClippingAxis.CALENDAR_MONTH and self.frequency.value != MONTHLY.canonical:
            raise ValueError(f"Calendar-month clipping requires established {MONTHLY.canonical} frequency")
        return self


# Conversion factors and affine offsets are dimensional mappings, not source-series classifications.
_UNIT_DIMENSIONS: dict[str, tuple[str, float, float]] = {
    "m3/s": ("discharge", 1.0, 0.0),
    "m3/d": ("discharge", 1.0 / 86400.0, 0.0),
    "ft3/s": ("discharge", 0.028316846592, 0.0),
    "l/s": ("discharge", 0.001, 0.0),
    "m": ("stage", 1.0, 0.0),
    "cm": ("stage", 0.01, 0.0),
    "mm": ("stage", 0.001, 0.0),
    "ft": ("stage", 0.3048, 0.0),
    "degC": ("temperature", 1.0, 0.0),
    "K": ("temperature", 1.0, -273.15),
}
_TARGET_UNITS = {"discharge": "m3/s", "stage": "m", "temperature": "degC"}

# These are spelling equivalences, never physical conversions. Kelvin is kept
# distinct from Celsius so normalization never shifts zero; K -> degC happens
# through Admission affine conversion.
_UNIT_SPELLINGS = {unit: unit for unit in _UNIT_DIMENSIONS} | {
    "m³/s": "m3/s",
    "m^3/s": "m3/s",
    "ft³/s": "ft3/s",
    "ft^3/s": "ft3/s",
    "L/s": "l/s",
    "M3_S": "m3/s",
    "CM": "cm",
    "0C": "degC",
    "oC": "degC",
    "°C": "degC",
    # Litres are a volume here, never an unqualified rate alias.
    "l": "l",
    "L": "l",
}


def _normalization_defect(
    source_unit: str | None,
    normalized_unit: str | None,
    evidence: tuple[str, ...],
    definition: SourceUnitCodeDefinition | None = None,
) -> str | None:
    """Normalization must preserve unit identity, including scale and zero."""
    if normalized_unit is None:
        return None
    if not evidence:
        return "unit normalization requires source-unit evidence"
    if definition is not None and definition.code != source_unit:
        return "source-unit code definition does not match the published code"
    source_identity = _UNIT_SPELLINGS.get(definition.unit if definition is not None else source_unit or "")
    normalized_identity = _UNIT_SPELLINGS.get(normalized_unit)
    # A publisher can use a documented source-specific code rather than a unit
    # spelling. Its explicit normalized meaning is supplied at that source
    # boundary; an unrecognized spelling alone cannot establish a contradiction.
    # Unknown units still lack a normalized meaning or a KNOWN source-unit fact.
    if source_identity is None or normalized_identity is None:
        return None
    if source_identity != normalized_identity:
        return "unit normalization changes the published scale, offset, or physical dimension"
    return None


class Admission(BaseModel):
    """Whether established quantity and unit facts permit harmonised numeric rows.

    ``supported`` carries the target unit, multiplicative conversion factor, and
    additive offset (``value * factor + offset``).
    ``unsupported`` carries a reason. Admission does not rank source quality or
    require every temporal fact to be known."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    status: Literal["supported", "unsupported"]
    reason: str | None = None
    target_unit: str | None = None
    factor: float | None = None
    offset: float | None = None


@lru_cache(maxsize=4096)
def admission(facts: PhysicalFacts) -> Admission:
    if facts.quantity.state is not EvidenceState.KNOWN:
        return Admission(status="unsupported", reason="physical quantity is not established")
    if facts.source_unit.state is not EvidenceState.KNOWN:
        return Admission(status="unsupported", reason=f"source unit is {facts.source_unit.state.value}")
    defect = _normalization_defect(
        facts.source_unit.value, facts.normalized_unit, facts.source_unit.evidence, facts.source_unit_definition
    )
    if defect is not None:
        return Admission(status="unsupported", reason=defect)
    conversion = _UNIT_DIMENSIONS.get(_UNIT_SPELLINGS.get(facts.normalized_unit or "", ""))
    if conversion is None:
        return Admission(status="unsupported", reason=f"conversion is not established for {facts.source_unit.value!r}")
    quantity, factor, offset = conversion
    if quantity != facts.quantity.value:
        return Admission(
            status="unsupported", reason="source unit is dimensionally incompatible with physical quantity"
        )
    return Admission(status="supported", target_unit=_TARGET_UNITS[quantity], factor=factor, offset=offset)


class SourceIdentity(BaseModel):
    """Agency-published identity within a source namespace, with origin and evidence.

    ``published_id`` and description can be absent. Origin records whether the
    identity was acquired from a catalogue, response or established mapping.
    An identity is not a harmonised quality score."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    namespace: str
    published_id: str | None = None
    description: str | None = None
    origin: Literal["catalogue", "response", "mapping"]
    evidence: tuple[str, ...]

    @model_validator(mode="after")
    def check(self) -> SourceIdentity:
        if not self.namespace or not self.evidence:
            raise ValueError("Source identity requires a namespace and evidence")
        return self


_PLAIN_JSON_ASCII_FULLMATCH = re.compile(r"[ !#-\[\]-\x7f]*").fullmatch


def stable_id(*components: str | None | tuple[str, ...]) -> str:
    parts: list[str] = []
    for component in components:
        if component is None:
            parts.append("null")
        elif type(component) is str and _PLAIN_JSON_ASCII_FULLMATCH(component) is not None:
            parts.append(f'"{component}"')
        else:
            encoded = json.dumps(components, ensure_ascii=False, separators=(",", ":")).encode()
            return hashlib.sha256(encoded).hexdigest()
    return hashlib.sha256(f"[{','.join(parts)}]".encode("ascii")).hexdigest()


class SourceSeries(BaseModel):
    """One concrete source identity at a provider, station and access route.

    ``series_id`` joins the definition to rows, inventories and outcomes.
    ``product_id`` is an internal access route, not a physical classification.
    ``variant`` preserves a selectable source alternative when established.
    ``facts`` contains independently identified physical-fact segments.
    Matching physical facts do not establish scientific interchangeability."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    series_id: str
    provider_id: str
    station_id: str
    product_id: str
    identity: SourceIdentity
    variant: str | None = None
    facts: tuple[PhysicalFacts, ...]

    @model_validator(mode="after")
    def check(self) -> SourceSeries:
        if not (self.series_id and self.provider_id and self.station_id and self.product_id):
            raise ValueError("Source series requires nonempty identifiers")
        facts = self.facts
        n_facts = len(facts)
        if n_facts == 0:
            raise ValueError("Source series requires unique physical-fact segments")
        if n_facts == 1:
            definition = facts[0].source_unit_definition
            if definition is not None and (
                definition.provider_id != self.provider_id or definition.namespace != self.identity.namespace
            ):
                raise ValueError("Source-unit code definition does not apply to this provider and source namespace")
            return self
        if len({fact.facts_id for fact in facts}) != n_facts:
            raise ValueError("Source series requires unique physical-fact segments")
        for fact in facts:
            definition = fact.source_unit_definition
            if definition is not None and (
                definition.provider_id != self.provider_id or definition.namespace != self.identity.namespace
            ):
                raise ValueError("Source-unit code definition does not apply to this provider and source namespace")
        return self


class PhysicalPredicate(BaseModel):
    """An exact filter on a known physical fact; unknown facts do not match."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    field: Literal[
        "quantity",
        "frequency",
        "statistic",
        "temporal_support",
        "day_definition",
        "timestamp_anchor",
        "time_zone",
        "vertical_reference",
        "vertical_datum",
    ]
    value: str

    @model_validator(mode="after")
    def check(self) -> PhysicalPredicate:
        if self.field == "frequency":
            canonical = canonicalize_frequency(self.value)
            if canonical != self.value:
                object.__setattr__(self, "value", canonical)
        return self


class RestrictionKind(StrEnum):
    """All matching identities, or an explicit variant or series-ID restriction."""

    ALL = "all"
    EXPLICIT = "explicit"


class ScopeState(StrEnum):
    """An active request scope or an empty intersection of filters."""

    ACTIVE = "active"
    EMPTY = "empty"


class SeriesScope(BaseModel):
    """Physical filters and source restrictions retained by a selection or result.

    Empty coordinate tuples impose no coordinate restriction. ``all`` includes
    matching identities discovered during retrieval, not only packaged members.
    ``explicit`` retains requested variants or series IDs without fallback to
    other identities. Variant matching accepts a variant or published source ID.
    All physical predicates must match known facts within a fact segment.
    An ``empty`` scope matches nothing."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    state: ScopeState = ScopeState.ACTIVE
    provider_ids: tuple[str, ...] = ()
    station_ids: tuple[str, ...] = ()
    product_ids: tuple[str, ...] = ()
    predicates: tuple[PhysicalPredicate, ...] = ()
    restriction: RestrictionKind = RestrictionKind.ALL
    variants: tuple[str, ...] = ()
    series_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check(self) -> SeriesScope:
        if self.restriction is RestrictionKind.ALL and (self.variants or self.series_ids):
            raise ValueError("An all-matching scope cannot carry explicit source restrictions")
        if (
            self.restriction is RestrictionKind.EXPLICIT
            and self.state is ScopeState.ACTIVE
            and not self.variants
            and not self.series_ids
        ):
            raise ValueError("An active explicit scope requires an identity restriction")
        return self

    def matches(self, series: SourceSeries) -> bool:
        if self.state is ScopeState.EMPTY:
            return False
        if self.provider_ids and series.provider_id not in self.provider_ids:
            return False
        if self.station_ids and series.station_id not in self.station_ids:
            return False
        if self.product_ids and series.product_id not in self.product_ids:
            return False
        if self.restriction is RestrictionKind.EXPLICIT:
            if self.series_ids and series.series_id not in self.series_ids:
                return False
            if (
                self.variants
                and series.variant not in self.variants
                and series.identity.published_id not in self.variants
            ):
                return False
        if not self.predicates:
            return bool(series.facts)
        return any(self.matches_facts(facts) for facts in series.facts)

    def matches_facts(self, facts: PhysicalFacts) -> bool:
        for predicate in self.predicates:
            fact = getattr(facts, predicate.field)
            if fact.state is not EvidenceState.KNOWN or fact.value != predicate.value:
                return False
        return True


class SeriesWindow(BaseModel):
    """Closed source interval on an explicit native-label or UTC-instant axis."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    start: datetime
    end: datetime
    axis: TimeAxis = TimeAxis.NATIVE

    @model_validator(mode="after")
    def check(self) -> SeriesWindow:
        if self.start.tzinfo is not None or self.end.tzinfo is not None or self.start > self.end:
            raise ValueError("Series window requires ordered naive wall-clock endpoints")
        return self


class InventoryCompleteness(StrEnum):
    """Completeness of one scoped inventory: complete, incomplete or unresolved."""

    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    UNRESOLVED = "unresolved"


class CatalogueSeriesClaim(BaseModel):
    """A scoped publisher catalogue claim, not an alias for a response series."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    provider_id: str
    station_id: str
    product_id: str
    identity: SourceIdentity
    native_coordinates: tuple[tuple[str, str | None], ...] = ()


class InventorySnapshot(BaseModel):
    """What is known about source-series membership for a scope and access route.

    ``members`` holds concrete series IDs; ``member_facts`` can identify their
    fact segments. Catalogue claims retain separately published catalogue
    identities rather than pretending they are response series.
    Completeness applies only to this scope, access and optional window, not
    countrywide coverage or a full historical census. Incomplete and unresolved
    snapshots carry a reason. Acquisition time and catalogue check date record
    evidence timing, not continuous observation coverage."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot_id: str
    scope: SeriesScope
    members: tuple[str, ...]
    member_facts: tuple[tuple[str, tuple[str, ...]], ...] = ()
    completeness: InventoryCompleteness
    access: str
    origin: Literal["catalogue", "response", "compiled"]
    acquired_at: datetime | None = None
    catalogue_check_date: date | None = None
    catalogue_claims: tuple[CatalogueSeriesClaim, ...] = ()
    window: SeriesWindow | None = None
    evidence: tuple[str, ...]
    reason: str | None = None

    @model_validator(mode="after")
    def check(self) -> InventorySnapshot:
        if not (self.snapshot_id and self.access and self.evidence):
            raise ValueError("Inventory requires identity, supported access and evidence")
        members = self.members
        member_set: set[str] | None = None
        if len(members) > 1:
            member_set = set(members)
            if len(member_set) != len(members):
                raise ValueError("Inventory members must be unique")
        if self.member_facts:
            if member_set is None:
                member_set = set(members)
            keys = [key for key, _ in self.member_facts]
            if len(set(keys)) != len(keys) or any(key not in member_set for key in keys):
                raise ValueError("Inventory fact membership must reference unique inventory members")
            if any(
                not facts or len(set(facts)) != len(facts) or any(not fact for fact in facts)
                for _, facts in self.member_facts
            ):
                raise ValueError("Inventory fact membership requires unique nonempty physical fact identities")
        if self.completeness is not InventoryCompleteness.COMPLETE and not self.reason:
            raise ValueError("Incomplete inventory requires a reason")
        return self


class OutcomeStatus(StrEnum):
    """Result of one retrieval: success, empty, failed, unsupported, unresolved or no_match.

    ``success`` and ``empty`` retain a concrete series and fact IDs. ``empty``
    means no observation rows, rather than a row with a null value. ``failed``
    records a source request failure or a malformed or structurally unexpected
    source payload (reported with ``source.unsupported_structure``).
    ``unsupported`` is reserved for validly parsed source series whose physical
    facts, unit, vertical datum, or admission rules are not supported.
    ``unresolved`` means availability cannot be established. ``no_match`` means
    the available evidence establishes that nothing matches the request."""

    SUCCESS = "success"
    EMPTY = "empty"
    FAILED = "failed"
    UNSUPPORTED = "unsupported"
    UNRESOLVED = "unresolved"
    NO_MATCH = "no_match"


class RequestedSelector(BaseModel):
    """A caller restriction, not an assertion of published source identity."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Literal["variant", "series_id"]
    value: str

    @model_validator(mode="after")
    def check(self) -> RequestedSelector:
        if not self.value:
            raise ValueError("A requested selector requires a nonempty value")
        return self


class RetrievalOutcome(BaseModel):
    """Retrieval status for one source series over the interval in ``window``.

    An outcome can instead describe a requested station, access route or
    selector that has no concrete series identity. A series can have several
    outcomes for different intervals or fact segments.

    ``series_id`` can be absent when no concrete identity is established.
    ``requested_selector`` preserves the caller restriction without inventing
    a source identity. Unsuccessful outcomes retain a reason. ``calls`` links
    source-call evidence; ``retrieved_at`` records retrieval timing when known.
    Outcomes remain present even when there are no observation rows.
    ``coverage="observations"`` limits a successful result to its published row
    identities; it does not establish completeness over ``window``.
    ``observation_keys`` records admitted snapshot rows as tuples of physical-fact
    ID, native wall-clock timestamp and time zone. A key can identify several
    published rows with the same label; their values and multiplicity remain
    unchanged. Each key retains this outcome's calls and retrieval instant. Stored keys describe accepted row updates;
    returned held keys describe only the observations actually served."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    outcome_id: str
    series_id: str | None
    station_id: str
    product_id: str
    window: SeriesWindow
    status: OutcomeStatus
    facts_ids: tuple[str, ...] = ()
    reason: str | None = None
    retrieved_at: datetime | None = None
    calls: tuple[str, ...] = ()
    requested_selector: RequestedSelector | None = None
    coverage: Literal["interval", "observations"] = "interval"
    observation_keys: tuple[tuple[str, datetime, str], ...] = ()

    @model_validator(mode="after")
    def check(self) -> RetrievalOutcome:
        if self.observation_keys:
            if self.coverage != "observations" or self.status is not OutcomeStatus.SUCCESS:
                raise ValueError("Only successful observation-only outcomes can identify observation keys")
            if len(set(self.observation_keys)) != len(self.observation_keys):
                raise ValueError("Snapshot observation keys must be unique")
            if any(
                facts_id not in self.facts_ids
                or not zone
                or timestamp.tzinfo is not None
                or not self.window.start <= timestamp <= self.window.end
                for facts_id, timestamp, zone in self.observation_keys
            ):
                raise ValueError("Snapshot observation keys exceed their physical facts or source window")
        if self.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
            if self.series_id is None or not self.facts_ids:
                raise ValueError("A successful outcome requires a concrete series and physical facts")
        elif not self.reason:
            raise ValueError("An unsuccessful outcome requires a reason")
        return self


@dataclass(frozen=True, slots=True)
class ParsedSeries:
    rows: pl.DataFrame
    series: tuple[SourceSeries, ...]
    inventories: tuple[InventorySnapshot, ...]
    outcomes: tuple[RetrievalOutcome, ...]
    issues: tuple[Issue, ...] = ()
    annotations: AnnotationBundle = field(default_factory=AnnotationBundle.empty)


def validate_series_definitions(
    series: tuple[SourceSeries, ...],
) -> tuple[dict[str, SourceSeries], dict[str, dict[str, PhysicalFacts]]]:
    """Validate source-series definitions once and return lookup indices by series and fact id."""
    definitions = {item.series_id: item for item in series}
    if len(definitions) != len(series):
        raise FatalContractError("Duplicate concrete series definitions")
    facts_by_identity: dict[str, PhysicalFacts] = {}
    series_facts: dict[str, dict[str, PhysicalFacts]] = {}
    for definition in series:
        # Stage output may contain unchecked internal model_copy values. Rebuild
        # domain validation from data even when no numeric rows were returned.
        try:
            SourceSeries.model_validate(definition.model_dump(mode="python"))
        except ValueError as error:
            raise FatalContractError(
                f"Native series requires valid admitted physical facts and context: {error}"
            ) from error
        fact_map: dict[str, PhysicalFacts] = {}
        for facts in definition.facts:
            existing = facts_by_identity.get(facts.facts_id)
            if existing is not None and existing != facts:
                raise FatalContractError("Conflicting physical facts under one fact identity")
            facts_by_identity[facts.facts_id] = facts
            fact_map[facts.facts_id] = facts
        series_facts[definition.series_id] = fact_map
    return definitions, series_facts


def validate_rows_against_definitions(
    rows: pl.DataFrame,
    definitions: Mapping[str, SourceSeries],
    series_facts: Mapping[str, Mapping[str, PhysicalFacts]],
) -> None:
    """Validate native observation rows against pre-validated series and physical-fact indices."""
    if rows.is_empty():
        return
    columns = set(rows.columns)
    if "series_id" not in columns:
        raise FatalContractError("Native row references an unknown source series")
    if "facts_id" not in columns:
        raise FatalContractError("Native row references unknown physical facts")
    if "station_id" not in columns or "product_id" not in columns:
        raise FatalContractError("Native row contradicts its source-series coordinates")
    if "source_unit" not in columns:
        raise FatalContractError("Native numeric rows require admitted, matching source-unit facts")
    admissions: dict[str, Admission] = {}
    for series_id, facts_id, station_id, product_id, source_unit in (
        rows.select("series_id", "facts_id", "station_id", "product_id", "source_unit")
        .unique(maintain_order=True)
        .iter_rows()
    ):
        definition = definitions.get(series_id)
        if definition is None:
            raise FatalContractError("Native row references an unknown source series")
        facts = series_facts[series_id].get(facts_id)
        if facts is None:
            raise FatalContractError("Native row references unknown physical facts")
        if station_id != definition.station_id or product_id != definition.product_id:
            raise FatalContractError("Native row contradicts its source-series coordinates")
        decision = admissions.get(facts_id)
        if decision is None:
            decision = admission(facts)
            admissions[facts_id] = decision
        if decision.status != "supported" or source_unit != facts.source_unit.value:
            raise FatalContractError("Native numeric rows require admitted, matching source-unit facts")


def validate_series_rows(rows: pl.DataFrame, series: tuple[SourceSeries, ...]) -> None:
    definitions, series_facts = validate_series_definitions(series)
    validate_rows_against_definitions(rows, definitions, series_facts)


_IDENTITY_ORIGIN_RANK: dict[str, int] = {"mapping": 0, "catalogue": 1, "response": 2}


def _physical_fact_signature(fact: PhysicalFacts) -> tuple[object, ...]:
    return (
        (fact.quantity.value, fact.quantity.state),
        (fact.source_unit.value, fact.source_unit.state),
        fact.normalized_unit,
        fact.source_unit_definition,
        (fact.frequency.value, fact.frequency.state),
        (fact.statistic.value, fact.statistic.state),
        (fact.temporal_support.value, fact.temporal_support.state),
        (fact.day_definition.value, fact.day_definition.state),
        (fact.timestamp_anchor.value, fact.timestamp_anchor.state),
        (fact.time_zone.value, fact.time_zone.state),
        (fact.vertical_reference.value, fact.vertical_reference.state),
        (fact.vertical_datum.value, fact.vertical_datum.state),
        fact.clipping_axis,
        fact.label_time,
    )


def reuse_known_series(definition: SourceSeries, known_series: tuple[SourceSeries, ...]) -> SourceSeries:
    """Preserve prior matching fact IDs and select the higher-ranked source identity and variant."""
    candidate = next((item for item in known_series if item.series_id == definition.series_id), None)
    if candidate is None:
        return definition
    candidate_rank = _IDENTITY_ORIGIN_RANK.get(candidate.identity.origin, -1)
    definition_rank = _IDENTITY_ORIGIN_RANK.get(definition.identity.origin, -1)
    if candidate_rank >= definition_rank:
        preferred, fallback = candidate, definition
    else:
        preferred, fallback = definition, candidate
    retained = {_physical_fact_signature(fact): fact for fact in candidate.facts}
    return definition.model_copy(
        update={
            "identity": preferred.identity,
            "variant": preferred.variant if preferred.variant is not None else fallback.variant,
            "facts": tuple(retained.get(_physical_fact_signature(fact), fact) for fact in definition.facts),
        }
    )
