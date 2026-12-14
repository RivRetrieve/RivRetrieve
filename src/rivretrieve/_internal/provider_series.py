"""Attach explicit provider mapping evidence at native parser boundaries."""

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import lru_cache
from typing import Literal

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema, WithIssues
from rivretrieve._internal.frequency import DAILY, canonicalize_frequency
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    AnnotationSchema,
    ObservationAnnotationTable,
)
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceIdentity,
    SourceSeries,
    SourceUnitCodeDefinition,
    stable_id,
)

NATIVE_SCHEMA = {k: v for k, v in RowsSchema.polars_schema.items() if k not in ("series_id", "facts_id", "source_unit")}


def _string_column(name: str, value: str | None | Sequence[str | None] | pl.Series, n: int) -> pl.Series:
    if value is None or isinstance(value, str):
        return pl.repeat(value, n, dtype=pl.String, eager=True).alias(name)
    if isinstance(value, pl.Series):
        return (value if value.dtype == pl.String else value.cast(pl.String)).alias(name)
    return pl.Series(name, value, dtype=pl.String)


def build_native_frame(
    *,
    station_id: str | Sequence[str] | pl.Series,
    product_id: str | Sequence[str] | pl.Series,
    times: Sequence[datetime] | pl.Series,
    values: Sequence[float | None] | pl.Series,
    time_zone: str | Sequence[str] | pl.Series,
) -> pl.DataFrame:
    n = times.len() if isinstance(times, pl.Series) else len(times)
    if n == 0:
        return pl.DataFrame(schema=NATIVE_SCHEMA)
    time_col = (
        times.alias("time") if isinstance(times, pl.Series) else pl.Series("time", times, dtype=pl.Datetime("us"))
    )
    val_col = values.alias("value") if isinstance(values, pl.Series) else pl.Series("value", values, dtype=pl.Float64)
    return pl.DataFrame(
        {
            "station_id": _string_column("station_id", station_id, n),
            "product_id": _string_column("product_id", product_id, n),
            "time": time_col,
            "value": val_col,
            "time_zone": _string_column("time_zone", time_zone, n),
        },
        schema=NATIVE_SCHEMA,
    )


def build_rows_frame(
    *,
    station_id: str | Sequence[str] | pl.Series,
    product_id: str | Sequence[str] | pl.Series,
    times: Sequence[datetime] | pl.Series,
    values: Sequence[float | None] | pl.Series,
    time_zone: str | Sequence[str] | pl.Series,
    series_id: str | Sequence[str] | pl.Series,
    facts_id: str | Sequence[str] | pl.Series,
    source_unit: str | None | Sequence[str | None] | pl.Series,
) -> pl.DataFrame:
    n = times.len() if isinstance(times, pl.Series) else len(times)
    if n == 0:
        return pl.DataFrame(schema=RowsSchema.polars_schema)
    time_col = (
        times.alias("time") if isinstance(times, pl.Series) else pl.Series("time", times, dtype=pl.Datetime("us"))
    )
    val_col = values.alias("value") if isinstance(values, pl.Series) else pl.Series("value", values, dtype=pl.Float64)
    return pl.DataFrame(
        {
            "station_id": _string_column("station_id", station_id, n),
            "product_id": _string_column("product_id", product_id, n),
            "time": time_col,
            "value": val_col,
            "time_zone": _string_column("time_zone", time_zone, n),
            "series_id": _string_column("series_id", series_id, n),
            "facts_id": _string_column("facts_id", facts_id, n),
            "source_unit": _string_column("source_unit", source_unit, n),
        },
        schema=RowsSchema.polars_schema,
    )


class UnsupportedSourceStructureError(ValueError):
    """Publisher bytes do not satisfy the supported source structure.

    Mapped parsers convert this error into ``OutcomeStatus.FAILED`` with an
    error issue carrying code ``source.unsupported_structure``.
    """


@dataclass(frozen=True, slots=True)
class MappedAnnotationColumns:
    """Provider-specific observation annotation columns aligned 1:1 with a native frame."""

    schema: AnnotationSchema
    columns: Mapping[str, pl.Series | Sequence[object]] | pl.DataFrame


@dataclass(frozen=True, slots=True)
class MappedNativeSeries:
    """Native observation rows plus optional 1:1 observation annotations."""

    rows: pl.DataFrame
    annotations: MappedAnnotationColumns | None = None


type MappedNativeValue = pl.DataFrame | MappedNativeSeries
type MappedNativeResult = WithIssues[pl.DataFrame] | WithIssues[MappedNativeSeries] | WithIssues[MappedNativeValue]


@dataclass(frozen=True)
class SeriesMapping:
    """Published access identity and independently established physical facts."""

    namespace: str
    quantity: str
    source_unit: str
    normalized_unit: str
    frequency: str | None = None
    statistic: str | None = None
    published_id: str | None = None
    time_zone: str | None = None
    source_unit_definition: SourceUnitCodeDefinition | None = None
    evidence: tuple[str, ...] = field(default=(), kw_only=True)
    identity_evidence: tuple[str, ...] = field(default=(), kw_only=True)
    temporal_support: str | None = field(default=None, kw_only=True)
    day_definition: str | None = field(default=None, kw_only=True)
    timestamp_anchor: str | None = field(default=None, kw_only=True)
    vertical_reference: str | None = field(default=None, kw_only=True)
    vertical_datum: str | None = field(default=None, kw_only=True)
    label_time: str | None = field(default=None, kw_only=True)
    clipping_axis: ClippingAxis | None = field(default=None, kw_only=True)
    variant: str | None = field(default=None, kw_only=True)

    def physical_facts(self) -> PhysicalFacts:
        """Use the same publisher-backed facts in discovery and observation parsing."""
        return _cached_physical_facts(self)

    def source_series(self, provider: str, station: str, product: str) -> SourceSeries:
        """Resolve a mapped source identity without requiring observation bytes."""
        return SourceSeries(
            series_id=stable_id(provider, station, self.namespace, self.published_id),
            provider_id=provider,
            station_id=station,
            product_id=product,
            identity=self.identity(),
            variant=self.variant,
            facts=(self.physical_facts(),),
        )

    def identity(self) -> SourceIdentity:
        """Describe the published selector without manufacturing a variant label."""
        return _cached_identity(self)


@lru_cache(maxsize=1024)
def _cached_physical_facts(mapping: SeriesMapping) -> PhysicalFacts:
    if not mapping.evidence or any(not value for value in mapping.evidence):
        raise FatalContractError(f"Source mapping {mapping.namespace!r} requires publisher evidence")

    def fact(value: str | None) -> EvidenceFact:
        return (
            EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=mapping.evidence)
            if value is not None
            else EvidenceFact()
        )

    canonical_frequency = canonicalize_frequency(mapping.frequency) if mapping.frequency is not None else None
    unit_evidence = () if mapping.source_unit_definition is None else mapping.source_unit_definition.evidence
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=fact(mapping.quantity),
        source_unit=EvidenceFact(
            value=mapping.source_unit, state=EvidenceState.KNOWN, evidence=(*mapping.evidence, *unit_evidence)
        ),
        normalized_unit=mapping.normalized_unit,
        source_unit_definition=mapping.source_unit_definition,
        frequency=fact(canonical_frequency),
        statistic=fact(mapping.statistic),
        temporal_support=fact(mapping.temporal_support),
        day_definition=fact(mapping.day_definition),
        timestamp_anchor=fact(mapping.timestamp_anchor),
        time_zone=fact(mapping.time_zone),
        vertical_reference=fact(mapping.vertical_reference),
        vertical_datum=fact(mapping.vertical_datum),
        clipping_axis=(
            mapping.clipping_axis
            if mapping.clipping_axis is not None
            else (
                ClippingAxis.CALENDAR_DATE if canonical_frequency == DAILY.canonical else ClippingAxis.SOURCE_TIMESTAMP
            )
        ),
        label_time=mapping.label_time,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


@lru_cache(maxsize=1024)
def _cached_identity(mapping: SeriesMapping) -> SourceIdentity:
    return SourceIdentity(
        namespace=mapping.namespace,
        published_id=mapping.published_id,
        origin="mapping",
        evidence=mapping.identity_evidence or mapping.evidence,
    )


def _mapped_pair_outcome_and_rows(
    payload: Payload,
    *,
    provider: str,
    station: str,
    product: str,
    mapping: SeriesMapping,
    series: SourceSeries,
    fact_id: str,
    window: SeriesWindow,
    acquired: datetime | None,
    response_hash: str,
    result: MappedNativeResult | UnsupportedSourceStructureError,
    coverage: Literal["interval", "observations"] = "interval",
) -> tuple[pl.DataFrame | None, RetrievalOutcome, tuple[Issue, ...], AnnotationBundle]:
    annotations = AnnotationBundle.empty()
    if isinstance(result, UnsupportedSourceStructureError):
        status = OutcomeStatus.FAILED
        reason: str | None = str(result)
        row_frame: pl.DataFrame | None = None
        pair_issues: tuple[Issue, ...] = (
            Issue(
                severity="error",
                code="source.unsupported_structure",
                message=reason,
                provider_id=ProviderId(provider),
                details={"station_id": station, "product_id": product, "series_id": series.series_id},
            ),
        )
    else:
        pair_issues = tuple(result.issues)
        if isinstance(result.value, MappedNativeSeries):
            native_frame = result.value.rows
            native_annotations = result.value.annotations
        else:
            native_frame = result.value
            native_annotations = None
        failures = [item for item in result.issues if item.severity == "error"]
        if failures:
            status = OutcomeStatus.FAILED
            reason = "; ".join(item.message for item in failures)
            row_frame = None
        else:
            status = OutcomeStatus.EMPTY if native_frame.is_empty() else OutcomeStatus.SUCCESS
            reason = None
            row_frame = native_frame.with_columns(
                pl.lit(series.series_id).alias("series_id"),
                pl.lit(fact_id).alias("facts_id"),
                pl.lit(mapping.source_unit).alias("source_unit"),
            )
            if native_annotations is not None and not row_frame.is_empty():
                ann_table = ObservationAnnotationTable.from_measured_rows(
                    schema=native_annotations.schema,
                    rows=row_frame,
                    columns=native_annotations.columns,
                )
                annotations = AnnotationBundle(observation_tables={native_annotations.schema.schema_id: ann_table})
    outcome = RetrievalOutcome(
        outcome_id=stable_id(
            payload.acquisition_id,
            series.series_id,
            window.model_dump_json(),
            status,
            response_hash,
            str(acquired),
        ),
        series_id=series.series_id,
        station_id=station,
        product_id=product,
        window=window,
        status=status,
        facts_ids=(fact_id,),
        reason=reason,
        retrieved_at=acquired,
        calls=tuple(item.attempt_id for item in payload.attempt_traces) or (payload.acquisition_id,),
        coverage=coverage,
    )
    return row_frame, outcome, pair_issues, annotations


def _mapped_inventory(
    payload: Payload,
    *,
    provider: str,
    scope: SeriesScope,
    members: tuple[str, ...],
    window: SeriesWindow,
    acquired: datetime | None,
    response_hash: str,
) -> InventorySnapshot:
    return InventorySnapshot(
        snapshot_id=stable_id(
            payload.acquisition_id,
            provider,
            scope.model_dump_json(),
            window.model_dump_json(),
            response_hash,
            str(acquired),
        ),
        scope=scope,
        members=members,
        completeness=InventoryCompleteness.INCOMPLETE,
        access=f"{provider} supported source mapping",
        origin="response",
        acquired_at=acquired,
        window=window,
        evidence=(f"{provider} parsed payload",),
        reason="Supported access does not establish exhaustive source-series inventory",
    )


def _run_native_group(
    payload: Payload,
    matched_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
    native_parse_group: Callable[
        [Payload, Mapping[tuple[str, ProductId], Payload], ProviderConfig],
        Mapping[tuple[str, ProductId], MappedNativeResult | UnsupportedSourceStructureError],
    ],
) -> tuple[
    Mapping[tuple[str, ProductId], MappedNativeResult | UnsupportedSourceStructureError],
    UnsupportedSourceStructureError | None,
]:
    if not matched_payloads:
        return {}, None
    try:
        native_results = native_parse_group(payload, matched_payloads, config)
    except UnsupportedSourceStructureError as error:
        return {}, error
    if not isinstance(native_results, Mapping):
        raise FatalContractError("Mapped native_parse_group must return a mapping")
    if set(native_results.keys()) != set(matched_payloads.keys()):
        raise FatalContractError("Mapped native_parse_group keys must match its matched pair payloads")
    for item in native_results.values():
        if not isinstance(item, UnsupportedSourceStructureError) and not (
            isinstance(item, WithIssues) and isinstance(item.value, (pl.DataFrame, MappedNativeSeries))
        ):
            raise FatalContractError(
                "Mapped native_parse_group values must be WithIssues[DataFrame | MappedNativeSeries] "
                "or UnsupportedSourceStructureError"
            )
    return native_results, None


def parse_mapped_series(
    payload: Payload,
    config: ProviderConfig,
    *,
    provider: str,
    mappings: Mapping[str, SeriesMapping],
    native_parse: Callable[[Payload, ProviderConfig], MappedNativeResult] | None = None,
    narrow_payload: Callable[[Payload, str], Payload] | None = None,
    native_parse_group: Callable[
        [Payload, Mapping[tuple[str, ProductId], Payload], ProviderConfig],
        Mapping[tuple[str, ProductId], MappedNativeResult | UnsupportedSourceStructureError],
    ]
    | None = None,
    response_hash: str | None = None,
    coverage: Literal["interval", "observations"] = "interval",
) -> ParsedSeries:
    if not payload.station_products or len({s for s, _ in payload.station_products}) != 1:
        raise FatalContractError("Mapped payload must identify one station and at least one product")
    if native_parse is None and native_parse_group is None:
        raise FatalContractError("Mapped parse requires native_parse or native_parse_group")
    resolved_hash = response_hash if response_hash is not None else hashlib.sha256(payload.content).hexdigest()
    rows: list[pl.DataFrame] = []
    definitions: list[SourceSeries] = []
    outcomes: list[RetrievalOutcome] = []
    issues: list[Issue] = []
    part_bundles: list[AnnotationBundle] = []
    row_offsets: list[int] = []
    running_rows = 0
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        axis=payload.acquisition_axis,
    )
    acquired = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    scope = payload.scope or SeriesScope(
        provider_ids=(provider,),
        station_ids=tuple({s for s, _ in payload.station_products}),
        product_ids=tuple(p for _, p in payload.station_products),
    )
    matched_items: list[tuple[tuple[str, ProductId], SeriesMapping, SourceSeries, str, Payload]] = []
    for station, product in payload.station_products:
        if product not in mappings or product not in config.products:
            raise FatalContractError("Product has no explicit source-series mapping")
        mapping = mappings[product]
        series = mapping.source_series(provider, station, product)
        fact_id = series.facts[0].facts_id
        definitions.append(series)
        if not scope.matches(series):
            continue
        tagged = replace(payload, station_products=((station, product),))
        if narrow_payload is not None:
            tagged = narrow_payload(tagged, product)
        matched_items.append(((station, product), mapping, series, fact_id, tagged))

    native_results: Mapping[tuple[str, ProductId], MappedNativeResult | UnsupportedSourceStructureError] = {}
    shared_error: UnsupportedSourceStructureError | None = None
    if native_parse_group is not None and matched_items:
        matched_payloads = {key: tagged for key, _, _, _, tagged in matched_items}
        native_results, shared_error = _run_native_group(payload, matched_payloads, config, native_parse_group)

    for (station, product), mapping, series, fact_id, tagged in matched_items:
        if native_parse_group is not None:
            native_result = shared_error if shared_error is not None else native_results[(station, product)]
        else:
            assert native_parse is not None
            try:
                native_result = native_parse(tagged, config)
            except UnsupportedSourceStructureError as error:
                native_result = error
        row_frame, outcome, pair_issues, pair_annotations = _mapped_pair_outcome_and_rows(
            payload,
            provider=provider,
            station=station,
            product=product,
            mapping=mapping,
            series=series,
            fact_id=fact_id,
            window=window,
            acquired=acquired,
            response_hash=resolved_hash,
            result=native_result,
            coverage=coverage,
        )
        if row_frame is not None:
            if not pair_annotations.is_empty:
                part_bundles.append(pair_annotations)
                row_offsets.append(running_rows)
            running_rows += row_frame.height
            rows.append(row_frame)
        outcomes.append(outcome)
        issues.extend(pair_issues)
    inventory = _mapped_inventory(
        payload,
        provider=provider,
        scope=scope,
        members=tuple(s.series_id for s in definitions),
        window=window,
        acquired=acquired,
        response_hash=resolved_hash,
    )
    if not part_bundles:
        annotations = AnnotationBundle.empty()
    elif len(part_bundles) == 1 and row_offsets[0] == 0:
        annotations = part_bundles[0]
    else:
        annotations = AnnotationBundle.merge_sorted(
            part_bundles,
            row_offsets=row_offsets,
            old_to_new={index: index for index in range(running_rows)},
        )
    return ParsedSeries(
        pl.concat(rows) if rows else pl.DataFrame(schema=RowsSchema.polars_schema),
        tuple(definitions),
        (inventory,),
        tuple(outcomes),
        tuple(issues),
        annotations=annotations,
    )


def parse_mapped_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
    *,
    provider: str,
    mappings: Mapping[str, SeriesMapping],
    native_parse_group: Callable[
        [Payload, Mapping[tuple[str, ProductId], Payload], ProviderConfig],
        Mapping[tuple[str, ProductId], MappedNativeResult | UnsupportedSourceStructureError],
    ],
    response_hash: str | None = None,
    coverage: Literal["interval", "observations"] = "interval",
) -> dict[tuple[str, ProductId], ParsedSeries]:
    """Build per-pair ``ParsedSeries`` results from one shared mapped response decode.

    Parameters
    ----------
    payload:
        Shared response payload covering one or more stations and products.
    pair_payloads:
        Per-pair narrowed payloads keyed by ``(station_id, product_id)``.
    config:
        Provider product configuration.
    provider:
        Declared provider identifier.
    mappings:
        Explicit source-series mapping per product identifier.
    native_parse_group:
        Callable decoding ``payload`` once into per-pair native frames or
        ``UnsupportedSourceStructureError`` values. Raising
        ``UnsupportedSourceStructureError`` broadcasts ``OutcomeStatus.FAILED``
        with ``source.unsupported_structure`` to all matched pairs; any other
        exception propagates untouched.
    response_hash:
        Optional precomputed SHA-256 hex digest of ``payload.content``.

    Returns
    -------
    dict[tuple[str, ProductId], ParsedSeries]
        Independent ``ParsedSeries`` objects keyed identically to
        ``pair_payloads``.

    Raises
    ------
    FatalContractError
        If group inputs violate pair contracts, mappings are
        incomplete, or ``native_parse_group`` returns an invalid mapping.
    """
    if not pair_payloads:
        raise FatalContractError("Mapped group parse requires at least one pair payload")

    resolved_hash = response_hash if response_hash is not None else hashlib.sha256(payload.content).hexdigest()
    empty_rows = pl.DataFrame(schema=RowsSchema.polars_schema)
    prepared: dict[
        tuple[str, ProductId],
        tuple[Payload, SeriesMapping, SourceSeries, str, SeriesWindow, datetime | None, SeriesScope],
    ] = {}
    matched_payloads: dict[tuple[str, ProductId], Payload] = {}
    for key, pair_payload in pair_payloads.items():
        station, product = key
        if pair_payload.station_products != ((station, product),):
            raise FatalContractError("Pair payload station_products does not match its group key")
        if product not in mappings or product not in config.products:
            raise FatalContractError("Product has no explicit source-series mapping")
        mapping = mappings[product]
        series = mapping.source_series(provider, station, product)
        fact_id = series.facts[0].facts_id
        window = SeriesWindow(
            start=datetime.fromisoformat(pair_payload.fetch_window.start.isoformat()),
            end=datetime.fromisoformat(pair_payload.fetch_window.end.isoformat()),
            axis=pair_payload.acquisition_axis,
        )
        acquired = pair_payload.origin.retrieved_at if isinstance(pair_payload.origin.retrieved_at, datetime) else None
        pair_scope = pair_payload.scope or SeriesScope(
            provider_ids=(provider,),
            station_ids=(station,),
            product_ids=(str(product),),
        )
        prepared[key] = (pair_payload, mapping, series, fact_id, window, acquired, pair_scope)
        if pair_scope.matches(series):
            matched_payloads[key] = pair_payload

    native_results, shared_error = _run_native_group(payload, matched_payloads, config, native_parse_group)

    results: dict[tuple[str, ProductId], ParsedSeries] = {}
    for key, (pair_payload, mapping, series, fact_id, window, acquired, pair_scope) in prepared.items():
        station, product = key
        inventory = _mapped_inventory(
            pair_payload,
            provider=provider,
            scope=pair_scope,
            members=(series.series_id,),
            window=window,
            acquired=acquired,
            response_hash=resolved_hash,
        )
        if key not in matched_payloads:
            results[key] = ParsedSeries(empty_rows, (series,), (inventory,), (), ())
            continue
        native_result = shared_error if shared_error is not None else native_results[key]
        row_frame, outcome, pair_issues, pair_annotations = _mapped_pair_outcome_and_rows(
            pair_payload,
            provider=provider,
            station=station,
            product=str(product),
            mapping=mapping,
            series=series,
            fact_id=fact_id,
            window=window,
            acquired=acquired,
            response_hash=resolved_hash,
            result=native_result,
            coverage=coverage,
        )
        results[key] = ParsedSeries(
            row_frame if row_frame is not None else empty_rows,
            (series,),
            (inventory,),
            (outcome,),
            pair_issues,
            annotations=pair_annotations,
        )
    return results
