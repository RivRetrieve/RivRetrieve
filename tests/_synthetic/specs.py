"""Declarative specifications for synthetic test providers and catalogues."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    Hourly,
    Instant,
    ProductConfig,
    SourceCoordinates,
    StopConvention,
    Unit,
    UnknownTemporalSupport,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
)
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.time_axis import TimeAxis

_UNIT_BY_NAME: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "ft3/s": Unit.FT3_S,
    "l/s": Unit.L_S,
    "m": Unit.M,
    "cm": Unit.CM,
    "mm": Unit.MM,
    "ft": Unit.FT,
    "degC": Unit.DEG_C,
}


def unit_from_source_name(source_unit: str) -> Unit:
    """Resolve an engine Unit enum from a source unit label."""
    return _UNIT_BY_NAME[source_unit]


def _evidence_fact(value: str | None, evidence: tuple[str, ...]) -> EvidenceFact:
    if value is None:
        return EvidenceFact()
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


@dataclass(frozen=True, slots=True)
class SyntheticProductSpec:
    """Specification for one synthetic observation product."""

    product_id: str
    quantity: str = "discharge"
    frequency: str | None = "P1D"
    statistic: str | None = "mean"
    temporal_support: str | None = "interval"
    time_zone: str | None = "+00:00"
    source_unit: str = "m3/s"
    normalized_unit: str | None = None
    native_coordinate: str = "Q"
    namespace: str | None = None
    published_id: str | None = "Q"
    variant: str | None = None
    label_time: str | None = "00:00"
    day_definition: str | None = None
    timestamp_anchor: str | None = None
    clipping_axis: ClippingAxis | None = None
    engine_unit: Unit | None = None
    semantics: Instant | Daily | Hourly | UnknownTemporalSupport | None = None
    window: WindowDeclaration | None = None
    acquisition_axis: TimeAxis | None = None
    evidence: tuple[str, ...] = ("https://example.test/docs",)

    def resolved_namespace(self, provider_id: str) -> str:
        return self.namespace if self.namespace is not None else f"{provider_id}.{self.native_coordinate}"

    def resolved_unit(self) -> Unit:
        return self.engine_unit if self.engine_unit is not None else unit_from_source_name(self.source_unit)

    def resolved_semantics(self) -> Instant | Daily | Hourly | UnknownTemporalSupport:
        if self.semantics is not None:
            return self.semantics
        if self.temporal_support == "instantaneous" or self.statistic == "instantaneous":
            return Instant()
        if self.frequency == "P1D":
            return Daily(
                DayDefinition(self.day_definition or "unknown"),
                DailyLabelTime(self.label_time or "00:00"),
            )
        if self.frequency == "PT1H":
            return Hourly()
        return UnknownTemporalSupport()

    def resolved_window(self) -> WindowDeclaration:
        if self.window is not None:
            return self.window
        if isinstance(self.resolved_semantics(), Instant):
            return WindowDeclaration(
                granularity=WindowGranularity("capped-span"),
                size=365,
                rendering=WindowRenderingVocabulary.ISO_INSTANT,
                stop_convention=StopConvention.INCLUSIVE,
            )
        return WindowDeclaration(
            granularity=WindowGranularity("date"),
            rendering=WindowRenderingVocabulary.DATE,
            stop_convention=StopConvention.INCLUSIVE,
        )

    def resolved_axis(self) -> TimeAxis:
        if self.acquisition_axis is not None:
            return self.acquisition_axis
        return TimeAxis.UTC if isinstance(self.resolved_semantics(), Instant) else TimeAxis.NATIVE

    def resolved_clipping_axis(self) -> ClippingAxis:
        if self.clipping_axis is not None:
            return self.clipping_axis
        if self.frequency == "P1D" and self.temporal_support != "instantaneous":
            return ClippingAxis.CALENDAR_DATE
        return ClippingAxis.SOURCE_TIMESTAMP

    def product_config(self) -> ProductConfig:
        return ProductConfig(
            coordinates=SourceCoordinates(self.native_coordinate),
            unit=self.resolved_unit(),
            semantics=self.resolved_semantics(),
        )

    def physical_facts(self, *, time_zone_override: str | None = None) -> PhysicalFacts:
        resolved_tz = self.time_zone if time_zone_override is None else time_zone_override
        raw = PhysicalFacts(
            facts_id="unidentified",
            quantity=_evidence_fact(self.quantity, self.evidence),
            frequency=_evidence_fact(self.frequency, self.evidence),
            statistic=_evidence_fact(self.statistic, self.evidence),
            temporal_support=_evidence_fact(self.temporal_support, self.evidence),
            day_definition=_evidence_fact(self.day_definition, self.evidence),
            timestamp_anchor=_evidence_fact(self.timestamp_anchor, self.evidence),
            time_zone=_evidence_fact(resolved_tz, self.evidence),
            source_unit=_evidence_fact(self.source_unit, self.evidence),
            normalized_unit=self.normalized_unit if self.normalized_unit is not None else self.source_unit,
            clipping_axis=self.resolved_clipping_axis(),
            label_time=self.label_time if self.resolved_clipping_axis() is ClippingAxis.CALENDAR_DATE else None,
        )
        return raw.model_copy(update={"facts_id": stable_id(raw.model_dump_json(exclude={"facts_id"}))})


@dataclass(frozen=True, slots=True)
class SyntheticStationSpec:
    """Specification for one station in a synthetic catalogue."""

    station_id: str
    station_name: str = "Alpha"
    latitude: float | None = 54.7
    longitude: float | None = 25.3
    crs: str = "EPSG:4326"
    extra_metadata: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SyntheticSeriesSpec:
    """Explicit station-product series entry for multi-variant or custom catalogues."""

    station_id: str
    product_id: str
    published_id: str | None = None
    variant: str | None = None
    namespace: str | None = None
    origin: Literal["mapping", "catalogue", "response"] = "mapping"
    facts: PhysicalFacts | None = None
    availability: Literal["available", "unavailable", "unknown"] = "available"
    availability_reason: str | None = "Synthetic test availability"
    published_record_start_date: date | None = None
    published_record_end_date: date | None = None
    evidence: tuple[str, ...] = ("https://example.test/docs",)

    def identity(self, provider_id: str, product: SyntheticProductSpec) -> SourceIdentity:
        return SourceIdentity(
            namespace=self.namespace if self.namespace is not None else product.resolved_namespace(provider_id),
            published_id=self.published_id,
            origin=self.origin,
            evidence=self.evidence,
        )

    def source_series(self, provider_id: str, product: SyntheticProductSpec) -> SourceSeries:
        ident = self.identity(provider_id, product)
        facts = self.facts if self.facts is not None else product.physical_facts()
        sid = stable_id(provider_id, self.station_id, ident.namespace, ident.published_id)
        return SourceSeries(
            series_id=sid,
            provider_id=provider_id,
            station_id=self.station_id,
            product_id=self.product_id,
            identity=ident,
            variant=self.variant,
            facts=(facts,),
        )


@dataclass(frozen=True, slots=True)
class SyntheticCatalogueSpec:
    """Full specification for building a format-v4 synthetic packaged catalogue."""

    provider_id: str
    stations: tuple[SyntheticStationSpec, ...]
    products: tuple[SyntheticProductSpec, ...]
    series: tuple[SyntheticSeriesSpec, ...] = ()
    name: str = "Synthetic Hydrology Agency"
    countries: tuple[str, ...] = ("LTU",)
    catalogue_version: str = "2026-01-01"
    bulk_observations: str = "none"
    metadata_fields: tuple[StationMetadataField, ...] | None = None
    station_metadata_notice: str | None = None
    license_text: str | None = None
    citation_text: str | None = None
    extra_files: Mapping[str, bytes] | None = None
    row_availability_locators: bool = False
    last_catalogue_check: date = date(2026, 1, 1)

    def product_by_id(self, product_id: str) -> SyntheticProductSpec:
        for item in self.products:
            if item.product_id == product_id:
                return item
        raise KeyError(f"Unknown synthetic product {product_id!r} for {self.provider_id!r}")

    def resolved_series(self) -> tuple[SyntheticSeriesSpec, ...]:
        if self.series:
            return self.series
        return tuple(
            SyntheticSeriesSpec(
                station_id=station.station_id,
                product_id=product.product_id,
                published_id=product.published_id,
                variant=product.variant,
                namespace=product.resolved_namespace(self.provider_id),
                origin="mapping",
                evidence=product.evidence,
            )
            for station in self.stations
            for product in self.products
        )

    def cache_fingerprint(self) -> str:
        """Compute a stable cache key for session-scoped v4 catalogue reuse."""
        parts: list[object] = [
            self.provider_id,
            self.name,
            self.countries,
            self.catalogue_version,
            self.bulk_observations,
            self.station_metadata_notice,
            self.license_text,
            self.citation_text,
            self.row_availability_locators,
            self.last_catalogue_check.isoformat(),
            tuple(
                (
                    s.station_id,
                    s.station_name,
                    s.latitude,
                    s.longitude,
                    s.crs,
                    tuple(sorted((str(k), repr(v)) for k, v in s.extra_metadata.items())),
                )
                for s in self.stations
            ),
            tuple(
                (
                    p.product_id,
                    p.quantity,
                    p.frequency,
                    p.statistic,
                    p.temporal_support,
                    p.time_zone,
                    p.source_unit,
                    p.normalized_unit,
                    p.native_coordinate,
                    p.namespace,
                    p.published_id,
                    p.variant,
                    p.label_time,
                    p.day_definition,
                    p.timestamp_anchor,
                    p.resolved_clipping_axis().value,
                    p.evidence,
                )
                for p in self.products
            ),
            tuple(
                (
                    item.station_id,
                    item.product_id,
                    item.published_id,
                    item.variant,
                    item.namespace,
                    item.origin,
                    item.facts.model_dump_json() if item.facts is not None else None,
                    item.availability,
                    item.availability_reason,
                    item.published_record_start_date.isoformat() if item.published_record_start_date else None,
                    item.published_record_end_date.isoformat() if item.published_record_end_date else None,
                    item.evidence,
                )
                for item in self.resolved_series()
            ),
            tuple(
                (f.source_field, f.dtype, f.core_column, f.source_unit, f.datum_field, f.source_facts)
                for f in (self.metadata_fields or ())
            ),
            tuple(sorted((k, v.hex()) for k, v in (self.extra_files or {}).items())),
        ]
        return stable_id(*(repr(part) for part in parts))
