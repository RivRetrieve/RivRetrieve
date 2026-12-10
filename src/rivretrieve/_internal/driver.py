"""drive : ObservationRequest × PlannedAcquisitionProvider × ObservationProvenance × ReceiptMode × Transport × CredentialVariableNames × CacheMode × StoreRoot → _AssemblyResult × StoreEffects; route_window_declarations : PlannedAcquisitionProvider × Transport → ProductWindowDeclarations."""

from __future__ import annotations

import calendar
import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, time, timedelta
from types import MappingProxyType
from typing import Protocol, cast, runtime_checkable

import polars as pl

from rivretrieve._internal.acquisition_dependencies import validate_acquisition_dependencies
from rivretrieve._internal.assembly import _AssemblyResult, assemble
from rivretrieve._internal.authentication import CredentialExchangeError
from rivretrieve._internal.catalogues.schemas import validate_catalogue
from rivretrieve._internal.conversion import (
    WindowFactPreparation,
    convert,
    convert_with_annotations,
    filter_annotations_for_window,
    validate_native_rows,
)
from rivretrieve._internal.coverage import (
    CoverageInterval,
    RequestedInterval,
    interval_envelope,
    remainder,
    served_coverage,
)
from rivretrieve._internal.engine import (
    CanonicalRows,
    CanonicalRowsSchema,
    Daily,
    FetchWindow,
    Hourly,
    Instant,
    InterpretationContext,
    InterpretedPayload,
    ObservationRequest,
    Payload,
    ProductWindowDeclarations,
    ProviderConfig,
    RenderedWindow,
    RequestedWindow,
    Rows,
    RowsSchema,
    SourceAcquisition,
    SourceCallOrigin,
    SourceQuery,
    UnknownOriginFact,
    UnknownTemporalSupport,
    WindowDeclaration,
    WindowEndpoint,
    WindowGranularity,
    WithIssues,
    _clamp_fetch_window,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.observations import (
    ObservationProvenance,
    ReceiptAuthorship,
    ReceiptEntry,
    ReceiptMode,
    Receipts,
)
from rivretrieve._internal.physical_window import native_window_envelope
from rivretrieve._internal.primitives import CacheMode, ProductId, ProviderId
from rivretrieve._internal.quota import CumulativeWaitBudget, QuotaCoordinator
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    SourceRequestPlanner,
    execute_planned_acquisition,
)
from rivretrieve._internal.request_policy import EffectiveServicePolicy
from rivretrieve._internal.source_acquisition import FailedSourceRequest, SourceResponseMeaning
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    anti_join_native_with_annotations,
    concat_native_with_annotations,
    filter_native_with_annotations_by_expr,
    filter_native_with_annotations_by_mask,
    merge_series_tables,
    validate_bundle_for_result,
)
from rivretrieve._internal.source_series import (
    ClippingAxis,
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RequestedSelector,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    admission,
    stable_id,
    validate_series_rows,
)
from rivretrieve._internal.store import StoreQuery, StoreReader, StoreRoot
from rivretrieve._internal.store.accumulation import (
    StoreUpdate,
    SuccessfulReplacement,
    accumulate,
    evict_expired_retention,
    manifest_has_expired_retention,
)
from rivretrieve._internal.store.authority import CurrentEvidence, project_evidence
from rivretrieve._internal.store.provenance import encode_source_call
from rivretrieve._internal.store.receipts import encode_store_excerpt
from rivretrieve._internal.store.validation import (
    AccumulatedStoreManifest,
    ObservationStoreRefusedError,
    StoreManifest,
    StoreRefusal,
    StoreRefusalKind,
)
from rivretrieve._internal.time_axis import TimeAxis, axis_time_expression
from rivretrieve._internal.transport import (
    AuthenticationCapability,
    HttpClient,
    SecretCallTrace,
    Transport,
    TransportAttempt,
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)
from rivretrieve._internal.window_planning import plan_windows

_REAL_EXECUTE_PLANNED_ACQUISITION = execute_planned_acquisition
_FETCH_WINDOW_PADDING = timedelta(days=2)
_DEFAULT_CONVERT = convert


def _require_fetch_window_contains_requested(
    fetch_window: FetchWindow,
    requested_window: RequestedWindow,
) -> None:
    if fetch_window.start <= requested_window.start and fetch_window.end >= requested_window.end:
        return
    raise FatalContractError(
        "Engine-created FetchWindow does not contain RequestedWindow: "
        f"fetch_start={fetch_window.start.isoformat()}, fetch_end={fetch_window.end.isoformat()}, "
        f"requested_start={requested_window.start.isoformat()}, "
        f"requested_end={requested_window.end.isoformat()}. This is an internal engine contract "
        "breach before provider fetch; please report it with these four endpoints."
    )


def _require_canonical_rows_within_requested(
    rows: CanonicalRows,
    series: tuple[SourceSeries, ...],
    requested_window: RequestedWindow,
) -> None:
    """Validate converted output against admitted facts and the caller's physical window."""
    validate_catalogue(rows, CanonicalRowsSchema, on_issue="raise")
    validate_series_rows(rows, series)
    if rows.is_empty():
        return
    prep = WindowFactPreparation.for_request(requested_window, series)
    combos = list(rows.select("facts_id", "quantity", "unit").unique().iter_rows())
    prep.prepare_admissions([fid for fid, _, _ in combos])
    for fid, quantity, unit in combos:
        fact = prep.facts_by_id[fid]
        decision = prep.admissions[fid]
        if quantity != fact.quantity.value or unit != decision.target_unit:
            raise FatalContractError("Canonical row contradicts its admitted physical facts")
    if not bool(prep.window_keep_mask(rows, unknown_facts="raise").all()):
        raise FatalContractError("CanonicalRows contain observations outside the RequestedWindow physical axis")


def _unknown_origin_value(value: UnknownOriginFact) -> dict[str, object]:
    return {"status": "unknown", "reason": value.reason.value}


def _copy_origin_mapping(value: Mapping[str, object]) -> dict[str, object]:
    return {str(key): _origin_value(item) for key, item in value.items()}


def _origin_value(value: object) -> object:
    if isinstance(value, UnknownOriginFact):
        return _unknown_origin_value(value)
    if isinstance(value, bytes):
        import base64

        return {"encoding": "base64", "value": base64.b64encode(value).decode("ascii")}
    if isinstance(value, Mapping):
        return {str(key): _origin_value(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return tuple(_origin_value(item) for item in value)
    return value


def _query_value(value: SourceQuery | UnknownOriginFact) -> dict[str, object]:
    if isinstance(value, UnknownOriginFact):
        return _unknown_origin_value(value)
    return {"statement": value.statement, "parameters": tuple(_origin_value(item) for item in value.parameters)}


def _secret_call(call: SecretCallTrace) -> dict[str, object]:
    return {
        "method": call.method.value,
        "url": call.url,
        "request_parameters": None if call.request_parameters is None else dict(call.request_parameters),
        "request_body_shape": call.request_body_shape.value,
        "credential_header_names": call.credential_header_names,
        "status_code": call.status_code,
        "retrieved_at": call.retrieved_at,
        "content_type": call.content_type,
        "response_disposition": call.response_disposition.value,
    }


def _origin_call(origin: SourceCallOrigin) -> dict[str, object]:
    return {
        "url": _origin_value(origin.url),
        "request_parameters": _origin_value(origin.request_parameters),
        "status_code": _origin_value(origin.status_code),
        "retrieved_at": _origin_value(origin.retrieved_at),
        "content_type": _origin_value(origin.content_type),
        "source_path": _origin_value(origin.source_path),
        "query": _query_value(origin.query),
        **({"attempts": origin.attempts} if origin.attempts is not None else {}),
        **(
            {"attempt_traces": tuple(_attempt_call(attempt) for attempt in origin.attempt_traces)}
            if origin.attempt_traces
            else {}
        ),
    }


def _attempt_call(attempt: TransportAttempt) -> dict[str, object]:
    """Retain facts observed at one sender invocation, not an inferred retry history."""
    return {
        "call_id": attempt.attempt_id,
        "url": attempt.url,
        "request_parameters": dict(attempt.request_parameters),
        "status_code": attempt.status_code,
        "retrieved_at": attempt.retrieved_at,
        "content_type": attempt.content_type or _origin_value(UnknownOriginFact()),
        "failure_reason": attempt.failure_category.value if attempt.failure_category is not None else None,
        "failure_category": attempt.failure_category.value if attempt.failure_category is not None else None,
    }


@dataclass(frozen=True, slots=True)
class _PayloadProvenance:
    """Payload metadata retained for provenance after body bytes are released."""

    origin: SourceCallOrigin
    acquisition_id: str
    prerequisite_acquisition_ids: tuple[str, ...]
    prerequisite_calls: tuple[SecretCallTrace, ...]
    attempt_traces: tuple[TransportAttempt, ...]
    station_products: tuple[tuple[str, ProductId], ...]

    @classmethod
    def from_payload(cls, payload: Payload) -> _PayloadProvenance:
        return cls(
            origin=payload.origin,
            acquisition_id=payload.acquisition_id,
            prerequisite_acquisition_ids=payload.prerequisite_acquisition_ids,
            prerequisite_calls=payload.prerequisite_calls,
            attempt_traces=payload.attempt_traces,
            station_products=payload.station_products,
        )


def _payload_calls(payload: Payload | _PayloadProvenance) -> tuple[dict[str, object], ...]:
    if not payload.attempt_traces:
        return (
            {
                **_origin_call(payload.origin),
                "call_id": payload.acquisition_id,
                "prerequisite_acquisition_ids": payload.prerequisite_acquisition_ids,
            },
        )
    acquisition_id = payload.acquisition_id
    return tuple(
        {
            **(_origin_call(payload.origin) if index == len(payload.attempt_traces) else {}),
            **_attempt_call(attempt),
            "acquisition_id": acquisition_id,
            "prerequisite_acquisition_ids": payload.prerequisite_acquisition_ids,
            "attempt": index,
            "attempts": len(payload.attempt_traces),
        }
        for index, attempt in enumerate(payload.attempt_traces, 1)
    )


def _provenance_with_payload_origins(
    provenance: ObservationProvenance,
    payloads: tuple[Payload | _PayloadProvenance, ...],
    *,
    source_series_by_payload: tuple[tuple[str, ...], ...] = (),
) -> ObservationProvenance:
    """Bind ordered prerequisite event(s), then one payload-origin event per payload, independent of receipts."""
    if (
        provenance.calls_made
        or provenance.endpoints
        or provenance.retrieved_at is not None
        or provenance.query is not None
    ):
        raise FatalContractError(
            "Driver payload-origin enrichment requires empty call-derived base provenance; "
            "pre-populated calls, endpoints, retrieval time, or query would be ambiguous."
        )
    if not payloads:
        return provenance
    if source_series_by_payload and len(source_series_by_payload) != len(payloads):
        raise FatalContractError("Source-call identity context does not match its acquired payloads")
    contexts = tuple(
        {
            "station_products": payload.station_products,
            **({"series_ids": source_series_by_payload[index]} if source_series_by_payload else {}),
        }
        for index, payload in enumerate(payloads)
    )
    calls = tuple(
        call
        for index, payload in enumerate(payloads)
        for call in (
            *(
                {**_secret_call(item), "acquisition_id": payload.acquisition_id, **contexts[index]}
                for item in payload.prerequisite_calls
            ),
            *({**item, **contexts[index]} for item in _payload_calls(payload)),
        )
    )
    return _provenance_with_calls(provenance, calls)


class _SourceResponseTransport:
    """source response transport : TransportRequest × Transport → TransportResponse ∪ TransportFailure."""

    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def can_authenticate(self, url: str) -> bool:
        return isinstance(self._transport, AuthenticationCapability) and self._transport.can_authenticate(url)

    def send(self, request: TransportRequest) -> TransportResponse:
        response = self._transport.send(request)
        if 200 <= response.status_code < 300:
            return response
        raise TransportFailure(
            request,
            TransportFailureReason.HTTP_STATUS,
            response.attempts,
            status_code=response.status_code,
            category=TransportFailureCategory.HTTP_STATUS,
            response=response,
            attempt_traces=response.attempt_traces,
        )


def _provenance_with_calls(
    provenance: ObservationProvenance, calls: tuple[dict[str, object], ...]
) -> ObservationProvenance:
    """Describe original acquisitions, including held calls, without dating reuse."""
    if not calls and not provenance.calls_made:
        return provenance
    endpoints = tuple(dict.fromkeys(call["url"] for call in calls if isinstance(call.get("url"), str)))
    instants = tuple(retrieved_at for call in calls if isinstance(retrieved_at := call.get("retrieved_at"), datetime))
    queries: list[dict[str, object]] = []
    for call in calls:
        query = call.get("query")
        if isinstance(query, dict) and "statement" in query and query not in queries:
            queries.append(cast(dict[str, object], query))
    return provenance.model_copy(
        update={
            "calls_made": calls,
            "endpoints": endpoints,
            "retrieved_at": max(instants) if instants else None,
            "query": None if not queries else queries[0] if len(queries) == 1 else {"calls": tuple(queries)},
        }
    )


def _source_failure_issue(
    provider_id: ProviderId,
    station_id: str,
    product_id: ProductId,
    failure: TransportFailure | CredentialExchangeError,
    credential_names: tuple[str, ...],
) -> Issue:
    """source failure classification : Series × (TransportFailure | CredentialExchangeError) × CredentialNames → Issue."""
    details: dict[str, object] = {
        "station_id": station_id,
        "product_id": str(product_id),
        "failure_reason": failure.reason.value,
        "attempts": failure.attempts,
        "status_code": failure.status_code,
    }
    if failure.category is not None:
        details["failure_category"] = failure.category.value
    details["request_url"] = failure.request.url
    if isinstance(failure, CredentialExchangeError) and failure.transport_reason is not None:
        details["transport_failure_reason"] = failure.transport_reason.value
    if failure.quota_diagnostics is not None:
        diag = failure.quota_diagnostics
        details["service_id"] = diag.service_id
        details["scope_label"] = diag.scope_label
        details["required_wait_seconds"] = diag.required_wait_seconds
        details["remaining_wait_seconds"] = diag.remaining_wait_seconds
        details["quota_wait_limit_seconds"] = diag.quota_wait_limit_seconds
        details["reset_timing_known"] = diag.reset_timing_known
    if failure.status_code == 404 and not isinstance(failure, CredentialExchangeError):
        return Issue(
            severity="warning",
            code="source.http_not_found",
            message=(
                f"Provider {provider_id} source returned HTTP 404 for station {station_id}, product {product_id}."
            ),
            details=details,
            provider_id=provider_id,
        )
    if failure.status_code in (401, 403) and credential_names:
        names = ", ".join(credential_names)
        details["credential_variables"] = list(credential_names)
        message = (
            f"Provider {provider_id} rejected the credential for station {station_id}, product {product_id}: "
            f"HTTP {failure.status_code}; check {names}."
        )
    elif isinstance(failure, CredentialExchangeError):
        extra = f" {failure.quota_diagnostics.reason}" if failure.quota_diagnostics is not None else ""
        message = (
            f"Provider {provider_id} authentication failed for station {station_id}, product {product_id}: "
            f"{failure.reason.value}.{extra}"
        )
    elif failure.reason is TransportFailureReason.HTTP_STATUS:
        message = (
            f"Provider {provider_id} failed for station {station_id}, product {product_id}: HTTP {failure.status_code}."
        )
    else:
        reason_text = {
            TransportFailureReason.RETRY_EXHAUSTED: (
                "transport retries were exhausted after a timeout, connection interruption, or retryable response"
            ),
            TransportFailureReason.TERMINAL_SENDER_FAILURE: "the transport sender failed terminally",
            TransportFailureReason.REPLAY_UNSAFE: "the failed request could not safely be repeated",
            TransportFailureReason.RETRY_DELAY_EXCEEDED: "the server retry delay exceeded the bounded waiting policy",
            TransportFailureReason.REDIRECT_REFUSED: "a credentialed redirect was refused",
            TransportFailureReason.RETAINED_METADATA_UNSAFE: (
                "the response could not be retained without exposing a credential"
            ),
            TransportFailureReason.QUOTA_WAIT_EXCEEDED: "the required quota wait exceeded the configured max_quota_wait allowance",
            TransportFailureReason.QUOTA_EXHAUSTED: "the publisher quota was exhausted",
            TransportFailureReason.HTTP_STATUS: "the source returned a non-success HTTP status",
        }[failure.reason]
        status = f" with HTTP status {failure.status_code}" if failure.status_code is not None else ""
        extra = f" {failure.quota_diagnostics.reason}" if failure.quota_diagnostics is not None else ""
        message = (
            f"Provider {provider_id} failed for station {station_id}, product {product_id}: "
            f"{reason_text}{status} ({failure.category.value}).{extra}"
        )
    return Issue(
        severity="error",
        code="source.request_failed",
        message=message,
        details=details,
        provider_id=provider_id,
    )


@runtime_checkable
class SharedParseProvider(Protocol):
    """Decode a multi-product payload once into per-pair ``ParsedSeries`` results."""

    @staticmethod
    def parse_group(
        payload: Payload,
        pair_payloads: Mapping[tuple[str, ProductId], Payload],
        config: ProviderConfig,
    ) -> Mapping[tuple[str, ProductId], ParsedSeries]: ...


@runtime_checkable
class PlannedAcquisitionProvider(Protocol):
    """Declare whole-selection request planning with single-pair parse fallback."""

    config: ProviderConfig
    window_declarations: ProductWindowDeclarations

    @property
    def request_planner(self) -> SourceRequestPlanner: ...

    @staticmethod
    def parse(
        payload: Payload,
        config: ProviderConfig,
    ) -> ParsedSeries: ...


@runtime_checkable
class TransportWindowDeclarationProvider(Protocol):
    """Select source window semantics from an engine-supplied transport capability."""

    @staticmethod
    def window_declarations_for_transport(transport: Transport) -> ProductWindowDeclarations: ...


def _requested_interval(
    window: RequestedWindow,
    semantics: Instant | Daily | Hourly | UnknownTemporalSupport | None,
    *,
    facts: tuple[PhysicalFacts, ...] = (),
) -> RequestedInterval:
    start = datetime.fromisoformat(window.start.isoformat())
    end = datetime.fromisoformat(window.end.isoformat())
    if facts:
        return native_window_envelope(start, end, facts)
    if isinstance(semantics, Daily):
        start = datetime.combine(start.date(), time.min)
        end = datetime.combine(end.date(), time.max)
    return RequestedInterval(start, end)


def _padded_interval(interval: RequestedInterval, *, padding: timedelta | None = None) -> FetchWindow:
    resolved = _FETCH_WINDOW_PADDING if padding is None else padding
    return _make_fetch_window(
        WindowEndpoint.from_datetime(interval.start - resolved),
        WindowEndpoint.from_datetime(interval.end + resolved),
    )


def _scope_for_pair(scope: SeriesScope, provider: str, station: str, product: str) -> SeriesScope:
    return scope.model_copy(update={"provider_ids": (provider,), "station_ids": (station,), "product_ids": (product,)})


_IDENTITY_ORIGIN_RANK = {"mapping": 0, "catalogue": 1, "response": 2}


def _merge_definitions(definitions: dict[str, SourceSeries], additions: tuple[SourceSeries, ...]) -> None:
    for item in additions:
        previous = definitions.get(item.series_id)
        if previous is None:
            definitions[item.series_id] = item
            continue
        if (
            previous.provider_id,
            previous.station_id,
            previous.product_id,
            previous.identity.namespace,
            previous.identity.published_id,
        ) != (item.provider_id, item.station_id, item.product_id, item.identity.namespace, item.identity.published_id):
            raise FatalContractError("A source-series identifier changed its source identity")
        facts = {fact.facts_id: fact for fact in previous.facts}
        for fact in item.facts:
            if fact.facts_id in facts and facts[fact.facts_id] != fact:
                raise FatalContractError("A physical-facts identifier changed its meaning")
            facts[fact.facts_id] = fact
        base = (
            previous
            if _IDENTITY_ORIGIN_RANK.get(previous.identity.origin, -1)
            > _IDENTITY_ORIGIN_RANK.get(item.identity.origin, -1)
            else item
        )
        definitions[item.series_id] = base.model_copy(update={"facts": tuple(facts.values())})


def _validate_parsed_series(parsed: ParsedSeries) -> None:
    """Reject ambiguous coverage claims within one payload, without deduplicating source rows."""
    identities: set[str] = set()
    windows: dict[tuple[str, str], list[RetrievalOutcome]] = {}
    for outcome in parsed.outcomes:
        if outcome.outcome_id in identities:
            raise FatalContractError(f"ParsedSeries contains duplicate outcome_id {outcome.outcome_id!r}")
        identities.add(outcome.outcome_id)
        if outcome.series_id is None:
            continue
        for facts_id in dict.fromkeys(outcome.facts_ids):
            windows.setdefault((outcome.series_id, facts_id), []).append(outcome)
    for (series_id, facts_id), outcomes in windows.items():
        positive: RetrievalOutcome | None = None
        unsuccessful: RetrievalOutcome | None = None
        for outcome in sorted(outcomes, key=lambda item: item.window.start):
            is_positive = outcome.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
            conflicts = (positive, unsuccessful) if is_positive else (positive,)
            for previous in conflicts:
                if previous is not None and outcome.window.axis is not previous.window.axis:
                    raise FatalContractError("One source series cannot mix acquisition time axes")
                if previous is not None and outcome.window.start <= previous.window.end:
                    raise FatalContractError(
                        "ParsedSeries positive outcome coverage overlaps for "
                        f"series_id={series_id!r}, facts_id={facts_id!r}: "
                        f"outcome_id={previous.outcome_id!r} ({previous.status.value}) and "
                        f"outcome_id={outcome.outcome_id!r} ({outcome.status.value})"
                    )
            if is_positive:
                if positive is None or outcome.window.end > positive.window.end:
                    positive = outcome
            elif unsuccessful is None or outcome.window.end > unsuccessful.window.end:
                unsuccessful = outcome


def _narrow_series_tables(bundle: AnnotationBundle, allowed_series_ids: set[str]) -> AnnotationBundle:
    if not bundle.series_tables:
        return bundle
    ser = {
        schema_id: narrowed
        for schema_id, table in bundle.series_tables.items()
        if (narrowed := table.narrow(allowed_series_ids)).row_count > 0
    }
    return AnnotationBundle(observation_tables=bundle.observation_tables, series_tables=ser)


def _clip_native_with_annotations(
    rows: Rows,
    bundle: AnnotationBundle,
    series: tuple[SourceSeries, ...],
    window: RequestedWindow,
    *,
    preparation: WindowFactPreparation | None = None,
) -> tuple[Rows, AnnotationBundle]:
    prep = preparation or WindowFactPreparation.for_request(window, ())
    prep.register_series(series)
    allowed_facts = {fact.facts_id for item in series for fact in item.facts}
    keep_mask = prep.window_keep_mask(rows, allowed_facts=allowed_facts, unknown_facts="raise")
    return filter_native_with_annotations_by_mask(
        rows,
        bundle,
        keep_mask,
        unmeasured_mask_fn=lambda df: prep.window_keep_mask(df, allowed_facts=allowed_facts, unknown_facts="raise"),
    )


def _clip_native(rows: Rows, series: tuple[SourceSeries, ...], window: RequestedWindow) -> Rows:
    return _clip_native_with_annotations(rows, AnnotationBundle.empty(), series, window)[0]


def _exclude_intervals_keep_expr(
    series: tuple[SourceSeries, ...], intervals: tuple[tuple[str, tuple[str, ...], RequestedInterval], ...]
) -> pl.Expr:
    daily_facts = tuple(
        facts.facts_id for item in series for facts in item.facts if facts.clipping_axis is ClippingAxis.CALENDAR_DATE
    )
    monthly_facts = tuple(
        facts.facts_id for item in series for facts in item.facts if facts.clipping_axis is ClippingAxis.CALENDAR_MONTH
    )
    daily = pl.col("facts_id").is_in(daily_facts)
    monthly = pl.col("facts_id").is_in(monthly_facts)
    keep = pl.lit(True)
    for series_id, facts_ids, interval in intervals:
        month_start = interval.start.date().replace(day=1)
        month_end = interval.end.date().replace(day=calendar.monthrange(interval.end.year, interval.end.month)[1])
        inside = (
            axis_time_expression(interval.axis).is_between(interval.start, interval.end, closed="both")
            if interval.axis is TimeAxis.UTC
            else (
                daily & pl.col("time").dt.date().is_between(interval.start.date(), interval.end.date(), closed="both")
            )
            | (monthly & pl.col("time").dt.date().is_between(month_start, month_end, closed="both"))
            | (~daily & ~monthly & pl.col("time").is_between(interval.start, interval.end, closed="both"))
        )
        keep = keep & ~((pl.col("series_id") == series_id) & pl.col("facts_id").is_in(facts_ids) & inside)
    return keep


def _exclude_native_intervals_with_annotations(
    rows: Rows,
    bundle: AnnotationBundle,
    series: tuple[SourceSeries, ...],
    intervals: tuple[tuple[str, tuple[str, ...], RequestedInterval], ...],
) -> tuple[Rows, AnnotationBundle]:
    """Exclude concrete source intervals on each physical fact's clipping axis."""
    if not intervals or (rows.is_empty() and bundle.is_empty):
        return rows, bundle
    return filter_native_with_annotations_by_expr(rows, bundle, _exclude_intervals_keep_expr(series, intervals))


def _exclude_native_intervals(
    rows: Rows, series: tuple[SourceSeries, ...], intervals: tuple[tuple[str, tuple[str, ...], RequestedInterval], ...]
) -> Rows:
    """Exclude concrete source intervals on each physical fact's clipping axis."""
    return _exclude_native_intervals_with_annotations(rows, AnnotationBundle.empty(), series, intervals)[0]


def _complete_inventory(snapshot: InventorySnapshot, inventories: tuple[InventorySnapshot, ...]) -> bool:
    """A completeness claim cannot outrun its required inventory dependencies."""
    by_id = {item.snapshot_id: item for item in inventories}

    def established(item: InventorySnapshot, visiting: frozenset[str]) -> bool:
        if item.completeness is not InventoryCompleteness.COMPLETE or item.snapshot_id in visiting:
            return False
        dependencies = tuple(
            reference.removeprefix("source-inventory:")
            for reference in item.evidence
            if reference.startswith("source-inventory:")
        )
        return all(key in by_id and established(by_id[key], visiting | {item.snapshot_id}) for key in dependencies)

    return established(snapshot, frozenset())


def _snapshot_matches(snapshot: InventorySnapshot, scope: SeriesScope, window: SeriesWindow) -> bool:
    held = snapshot.scope
    if snapshot.window is not None and snapshot.window.axis is not window.axis:
        converted = interval_envelope(
            RequestedInterval(window.start, window.end, axis=window.axis), snapshot.window.axis
        )
        window = SeriesWindow(start=converted.start, end=converted.end, axis=converted.axis)
    if snapshot.origin == "catalogue":
        return False
    if snapshot.window is not None and (snapshot.window.start > window.start or snapshot.window.end < window.end):
        return False
    if (
        held.provider_ids != scope.provider_ids
        or held.station_ids != scope.station_ids
        or held.product_ids != scope.product_ids
        or not set(held.predicates).issubset(scope.predicates)
    ):
        return False
    if scope.restriction is RestrictionKind.ALL:
        return held.restriction is RestrictionKind.ALL and snapshot.completeness is InventoryCompleteness.COMPLETE
    if held == scope:
        return snapshot.completeness is InventoryCompleteness.COMPLETE
    return held.restriction is RestrictionKind.ALL and snapshot.completeness is InventoryCompleteness.COMPLETE


@dataclass(frozen=True, slots=True)
class _ReusePlan:
    inventories: tuple[InventorySnapshot, ...]
    series: tuple[SourceSeries, ...]


def _remap_issue_evidence(issue: Issue, outcome_ids: Mapping[str, str], inventory_ids: Mapping[str, str]) -> Issue:
    if not issue.details:
        return issue
    details = dict(issue.details)
    for detail_key, identities in (("outcome_id", outcome_ids), ("snapshot_id", inventory_ids)):
        key = details.get(detail_key)
        if isinstance(key, str) and key in identities:
            details[detail_key] = identities[key]
    return issue.model_copy(update={"details": details})


def _bind_acquisition_evidence(
    outcomes: tuple[RetrievalOutcome, ...],
    inventories: tuple[InventorySnapshot, ...],
    issues: tuple[Issue, ...],
    calls: tuple[str, ...],
) -> tuple[tuple[RetrievalOutcome, ...], tuple[InventorySnapshot, ...], tuple[Issue, ...]]:
    """Bind derived evidence to the actual acquisition without changing source facts."""
    # Check raw identities before projections can give contradictory records
    # different IDs merely because their windows or facts differ.
    for records, key in ((outcomes, "outcome_id"), (inventories, "snapshot_id")):
        held: dict[str, object] = {}
        for item in records:
            identity = getattr(item, key)
            if identity in held and held[identity] != item:
                raise FatalContractError(f"Acquisition contradicts existing {key}")
            held[identity] = item
    outcome_ids = {item.outcome_id: stable_id(item.outcome_id, "acquisition", *calls) for item in outcomes}
    inventory_ids = {item.snapshot_id: stable_id(item.snapshot_id, "acquisition", *calls) for item in inventories}

    def reference(value: str) -> str:
        for prefix, identities in (("retrieval-outcome:", outcome_ids), ("source-inventory:", inventory_ids)):
            if value.startswith(prefix):
                key = value.removeprefix(prefix)
                return prefix + identities.get(key, key)
        return value

    return (
        tuple(
            item.model_copy(
                update={
                    "outcome_id": outcome_ids[item.outcome_id],
                    "calls": tuple(dict.fromkeys((*item.calls, *calls))),
                }
            )
            for item in outcomes
        ),
        tuple(
            item.model_copy(
                update={
                    "snapshot_id": inventory_ids[item.snapshot_id],
                    "evidence": tuple(
                        dict.fromkeys((*map(reference, item.evidence), *(f"source-call:{key}" for key in calls)))
                    ),
                }
            )
            for item in inventories
        ),
        tuple(_remap_issue_evidence(item, outcome_ids, inventory_ids) for item in issues),
    )


def _reconcile_acquired_inventories(
    acquired: SourceAcquisition,
    parsed_results: tuple[ParsedSeries, ...],
    scope: SeriesScope,
    window: SeriesWindow,
    *,
    durable_outcomes: tuple[RetrievalOutcome, ...] | None = None,
    declared_series: Mapping[str, SourceSeries] | None = None,
    candidate_inventories: tuple[InventorySnapshot, ...] | None = None,
    candidate_failed_requests: tuple[FailedSourceRequest, ...] | None = None,
    parsed_inventories: tuple[InventorySnapshot, ...] = (),
) -> tuple[InventorySnapshot, ...]:
    """Keep current inventory knowledge separate from transaction-bounded retrieval proof."""
    target_inventories = acquired.inventories if candidate_inventories is None else candidate_inventories
    if not target_inventories and not parsed_inventories:
        return ()
    declared = declared_series if declared_series is not None else {item.series_id: item for item in acquired.series}
    outcomes = (
        durable_outcomes
        if durable_outcomes is not None
        else (*acquired.outcomes, *(item for parsed in parsed_results for item in parsed.outcomes))
    )
    target_failed_requests = (
        acquired.failed_requests if candidate_failed_requests is None else candidate_failed_requests
    )
    reconciled = []
    for snapshot in target_inventories:
        compared = interval_envelope(
            RequestedInterval(window.start, window.end, axis=window.axis),
            snapshot.window.axis if snapshot.window is not None else window.axis,
        )
        snapshot_window = (
            SeriesWindow(start=compared.start, end=compared.end, axis=compared.axis)
            if snapshot.window is None
            else SeriesWindow(
                start=max(compared.start, snapshot.window.start),
                end=min(compared.end, snapshot.window.end),
                axis=compared.axis,
            )
            if snapshot.window.start <= compared.end and snapshot.window.end >= compared.start
            else None
        )
        if snapshot_window is None or not _snapshot_matches(snapshot, scope, snapshot_window):
            continue
        scoped_outcomes = tuple(
            item
            for item in outcomes
            if item.window.axis is snapshot_window.axis
            and item.window.start <= snapshot_window.end
            and item.window.end >= snapshot_window.start
        )
        reasons: list[str] = []
        members = set(snapshot.members)
        declared_facts = dict(snapshot.member_facts)
        scoped_observed = tuple(
            definition
            for parsed in parsed_results
            if any(
                item.window.axis is snapshot_window.axis
                and item.window.start <= snapshot_window.end
                and item.window.end >= snapshot_window.start
                for item in parsed.outcomes
            )
            for definition in parsed.series
        )
        if not members.issubset(declared):
            reasons.append("Acquisition inventory members lack declared physical definitions")
        for item in scoped_observed:
            definition = declared.get(item.series_id)
            if item.series_id not in members or definition is None:
                reasons.append("An observation response identifies a member outside the acquired inventory")
                continue
            if any(
                fact not in definition.facts
                or (item.series_id in declared_facts and fact.facts_id not in declared_facts[item.series_id])
                for fact in item.facts
            ):
                reasons.append("Observation physical facts differ from the acquired inventory facts")
        if any(
            event.window.axis is snapshot_window.axis
            and event.window.start <= snapshot_window.end
            and event.window.end >= snapshot_window.start
            and (not scope.station_ids or event.series.station_id in scope.station_ids)
            and (not scope.product_ids or event.series.product_id in scope.product_ids)
            for event in target_failed_requests
        ) or any(
            outcome.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED)
            and (
                outcome.series_id is None
                or not outcome.facts_ids
                or not set(outcome.facts_ids).issubset(declared_facts.get(outcome.series_id, ()))
            )
            for outcome in scoped_outcomes
        ):
            reasons.append("This acquisition has failed, unsupported or unresolved observation outcomes")
        for key in snapshot.members:
            definition = declared.get(key)
            if definition is None or not scope.matches(definition):
                continue
            for fact in definition.facts:
                if key in declared_facts and fact.facts_id not in declared_facts[key]:
                    continue
                if not scope.matches_facts(fact) or admission(fact).status != "supported":
                    continue
                observed_definition = any(item.series_id == key and fact in item.facts for item in scoped_observed)
                acquired_empty = any(
                    item.series_id == key and fact.facts_id in item.facts_ids and item.status is OutcomeStatus.EMPTY
                    for item in scoped_outcomes
                )
                identified_failure = any(
                    item.series_id == key
                    and fact.facts_id in item.facts_ids
                    and set(item.facts_ids).issubset(declared_facts.get(key, ()))
                    and _observation_failure(item)
                    for item in scoped_outcomes
                )
                if not observed_definition and not acquired_empty and not identified_failure:
                    reasons.append("A matching admitted member lacks a concrete response definition")
                coverage = tuple(
                    RequestedInterval(outcome.window.start, outcome.window.end, axis=outcome.window.axis)
                    for outcome in scoped_outcomes
                    if outcome.series_id == key
                    and fact.facts_id in outcome.facts_ids
                    and outcome.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
                )
                if not identified_failure and remainder(
                    RequestedInterval(snapshot_window.start, snapshot_window.end, axis=snapshot_window.axis), coverage
                ):
                    reasons.append("A matching admitted member lacks successful coverage in this acquisition")
        reason = "; ".join(dict.fromkeys(reasons)) if reasons else None
        evidence = (
            *snapshot.evidence,
            f"source-inventory:{snapshot.snapshot_id}",
            *(f"retrieval-outcome:{outcome.outcome_id}" for outcome in scoped_outcomes),
        )
        instants = tuple(
            instant
            for instant in (snapshot.acquired_at, *(outcome.retrieved_at for outcome in scoped_outcomes))
            if instant is not None
        )
        reconciled.append(
            InventorySnapshot(
                snapshot_id=stable_id(
                    snapshot.snapshot_id, scope.model_dump_json(), snapshot_window.model_dump_json(), *evidence, reason
                ),
                scope=scope,
                members=snapshot.members,
                member_facts=tuple(
                    (
                        key,
                        tuple(
                            fact.facts_id
                            for fact in declared[key].facts
                            if key not in declared_facts or fact.facts_id in declared_facts[key]
                        ),
                    )
                    for key in snapshot.members
                    if key in declared
                ),
                completeness=InventoryCompleteness.INCOMPLETE if reasons else InventoryCompleteness.COMPLETE,
                access=f"{snapshot.access}; reconciled against this retrieval's concrete outcomes",
                origin="response",
                acquired_at=max(instants) if instants else None,
                window=snapshot_window,
                evidence=evidence,
                reason=reason,
            )
        )
    for axis in TimeAxis:
        requested = interval_envelope(RequestedInterval(window.start, window.end, axis=window.axis), axis)
        if any(
            event.window.axis is axis
            and event.window.start <= requested.end
            and event.window.end >= requested.start
            and (not scope.station_ids or event.series.station_id in scope.station_ids)
            and (not scope.product_ids or event.series.product_id in scope.product_ids)
            for event in target_failed_requests
        ) or any(
            outcome.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED)
            and outcome.series_id is None
            and outcome.window.axis is axis
            and outcome.window.start <= requested.end
            and outcome.window.end >= requested.start
            for outcome in outcomes
        ):
            continue
        reconciled_complete = tuple(
            item
            for item in reconciled
            if item.completeness is InventoryCompleteness.COMPLETE
            and item.window is not None
            and item.window.axis is axis
        )
        has_incomplete_reconciled = any(
            item.completeness is not InventoryCompleteness.COMPLETE
            and item.window is not None
            and item.window.axis is axis
            and item.window.start <= requested.end
            and item.window.end >= requested.start
            for item in reconciled
        )
        parsed_complete = (
            tuple(
                item
                for item in parsed_inventories
                if item.completeness is InventoryCompleteness.COMPLETE
                and item.window is not None
                and item.window.axis is axis
                and _snapshot_matches(item, scope, item.window)
            )
            if not reconciled_complete and not has_incomplete_reconciled
            else ()
        )
        complete = reconciled_complete if reconciled_complete else parsed_complete
        intervals = tuple(
            RequestedInterval(item.window.start, item.window.end, axis=axis)
            for item in complete
            if item.window is not None
        )
        if (
            len(complete) < 2
            or any(not remainder(requested, (interval,)) for interval in intervals)
            or remainder(requested, intervals)
        ):
            continue
        members = tuple(dict.fromkeys(key for item in complete for key in item.members))
        member_facts = tuple(
            (
                key,
                tuple(
                    dict.fromkeys(
                        fact
                        for item in complete
                        for member, facts in item.member_facts
                        if member == key
                        for fact in facts
                    )
                ),
            )
            for key in members
        )
        member_facts_map = dict(member_facts)
        if not reconciled_complete and any(
            outcome.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED)
            and outcome.window.axis is axis
            and outcome.window.start <= requested.end
            and outcome.window.end >= requested.start
            and (
                outcome.series_id is None
                or not outcome.facts_ids
                or not set(outcome.facts_ids).issubset(member_facts_map.get(outcome.series_id, ()))
            )
            for outcome in outcomes
        ):
            continue
        instants = tuple(item.acquired_at for item in complete if item.acquired_at is not None)
        reconciled.append(
            InventorySnapshot(
                snapshot_id=stable_id("complete-acquisition-inventory", *(item.snapshot_id for item in complete)),
                scope=scope,
                members=members,
                member_facts=member_facts,
                completeness=InventoryCompleteness.COMPLETE,
                access="Complete independently bounded source acquisitions",
                origin="response",
                acquired_at=max(instants) if instants else None,
                window=SeriesWindow(start=requested.start, end=requested.end, axis=axis),
                evidence=tuple(f"source-inventory:{item.snapshot_id}" for item in complete),
            )
        )
    return tuple(reconciled)


def _covered_facts(
    manifest: AccumulatedStoreManifest,
    definition: SourceSeries,
    scope: SeriesScope,
    window: SeriesWindow,
    inventories: tuple[InventorySnapshot, ...] = (),
    requested: RequestedWindow | None = None,
) -> bool:
    interval = RequestedInterval(window.start, window.end, axis=window.axis)
    return all(
        any(
            not remainder(
                interval_envelope(
                    _requested_interval(requested, None, facts=(fact,)) if requested is not None else interval, axis
                ),
                (
                    *(
                        item.interval
                        for item in manifest.coverage
                        if item.series_id == definition.series_id
                        and fact.facts_id in item.facts_ids
                        and item.interval.axis is axis
                    ),
                    *(
                        RequestedInterval(item.window.start, item.window.end, axis=axis)
                        for item in inventories
                        if item.completeness is InventoryCompleteness.COMPLETE
                        and item.origin != "catalogue"
                        and item.window is not None
                        and _snapshot_matches(item, scope, item.window)
                        and item.window.axis is axis
                        and (
                            definition.series_id not in item.members
                            or (
                                definition.series_id in dict(item.member_facts)
                                and fact.facts_id not in dict(item.member_facts)[definition.series_id]
                            )
                        )
                    ),
                ),
            )
            for axis in TimeAxis
        )
        for fact in definition.facts
        if scope.matches_facts(fact) and admission(fact).status == "supported"
    )


def _explicit_reuse(
    manifest: AccumulatedStoreManifest,
    scope: SeriesScope,
    window: SeriesWindow,
    requested: RequestedWindow | None = None,
) -> _ReusePlan | None:
    """A closed identity scope may use independently acquired member inventories."""
    identity_scope = scope.model_copy(update={"predicates": ()})
    members = []
    snapshots: dict[str, InventorySnapshot] = {}
    for definition in manifest.series:
        if not identity_scope.matches(definition):
            continue
        observed = None
        for snapshot in reversed(manifest.inventories):
            held = snapshot.scope
            if snapshot.origin == "catalogue" or (held.provider_ids, held.station_ids, held.product_ids) != (
                scope.provider_ids,
                scope.station_ids,
                scope.product_ids,
            ):
                continue
            compared = interval_envelope(
                RequestedInterval(window.start, window.end, axis=window.axis),
                snapshot.window.axis if snapshot.window else window.axis,
            )
            if snapshot.window is not None and (
                snapshot.window.start > compared.end or snapshot.window.end < compared.start
            ):
                continue
            if definition.series_id in snapshot.members:
                facts = dict(snapshot.member_facts).get(definition.series_id)
                observed = (
                    definition
                    if facts is None
                    else definition.model_copy(
                        update={"facts": tuple(fact for fact in definition.facts if fact.facts_id in facts)}
                    )
                )
                if scope.matches(observed):
                    snapshots[snapshot.snapshot_id] = snapshot
                break
            if snapshot.completeness is InventoryCompleteness.COMPLETE and _snapshot_matches(snapshot, scope, window):
                break
        if observed is None or not scope.matches(observed):
            continue
        contributors = tuple(
            item for item in manifest.inventories if f"source-inventory:{item.snapshot_id}" in snapshot.evidence
        )
        if not _covered_facts(manifest, observed, scope, window, contributors, requested):
            return None
        members.append(observed)
    ids = {item.series_id for item in members}
    variants = {value for item in members for value in (item.variant, item.identity.published_id) if value is not None}
    if not members or not set(scope.series_ids).issubset(ids) or not set(scope.variants).issubset(variants):
        return None
    if not any(
        scope.matches_facts(fact) and admission(fact).status == "supported" for item in members for fact in item.facts
    ):
        return None
    return _ReusePlan(tuple(snapshots.values()), tuple(members))


def _reusable_snapshot(
    manifest: AccumulatedStoreManifest,
    scope: SeriesScope,
    window: SeriesWindow,
    requested: RequestedWindow | None = None,
) -> _ReusePlan | None:
    if scope.restriction is RestrictionKind.EXPLICIT:
        return _explicit_reuse(manifest, scope, window, requested)
    definitions = {item.series_id: item for item in manifest.series}
    newer_overlaps: list[InventorySnapshot] = []
    for snapshot in reversed(manifest.inventories):
        held = snapshot.scope
        if snapshot.origin == "catalogue":
            continue
        compared = interval_envelope(
            RequestedInterval(window.start, window.end, axis=window.axis),
            snapshot.window.axis if snapshot.window else window.axis,
        )
        if (held.provider_ids, held.station_ids, held.product_ids) != (
            scope.provider_ids,
            scope.station_ids,
            scope.product_ids,
        ):
            continue
        if any(
            left.field == right.field and left.value != right.value
            for left in held.predicates
            for right in scope.predicates
        ):
            continue
        if held.restriction is RestrictionKind.EXPLICIT and scope.restriction is RestrictionKind.EXPLICIT:
            if held.series_ids and scope.series_ids and not set(held.series_ids).intersection(scope.series_ids):
                continue
            if held.variants and scope.variants and not set(held.variants).intersection(scope.variants):
                continue
        if snapshot.window is not None and (
            snapshot.window.start > compared.start or snapshot.window.end < compared.end
        ):
            if snapshot.window.start <= compared.end and snapshot.window.end >= compared.start:
                newer_overlaps.append(snapshot)
            continue
        # New narrower source knowledge can invalidate an older broad identity
        # proof even when the old interval still has successfully cached rows.
        if any(
            (
                item.scope.restriction is RestrictionKind.ALL
                and (
                    item.completeness is not InventoryCompleteness.COMPLETE
                    or set(item.members) != set(snapshot.members)
                    or (item.member_facts and dict(item.member_facts) != dict(snapshot.member_facts))
                )
            )
            or not set(item.members).issubset(snapshot.members)
            or any(
                not set(facts).issubset(dict(snapshot.member_facts).get(member, ()))
                for member, facts in item.member_facts
            )
            for item in newer_overlaps
        ):
            return None
        # A newer applicable observation cannot be hidden by an older inventory.
        if scope.restriction is RestrictionKind.ALL and not _snapshot_matches(snapshot, scope, window):
            return None
        if not _complete_inventory(snapshot, manifest.inventories):
            return None
        acquired_facts = dict(snapshot.member_facts)
        observed_members = tuple(
            definitions[key].model_copy(
                update={
                    "facts": tuple(
                        fact
                        for fact in definitions[key].facts
                        if key not in acquired_facts or fact.facts_id in acquired_facts[key]
                    )
                }
            )
            for key in snapshot.members
            if key in definitions
        )
        members = tuple(item for item in observed_members if scope.matches(item))
        if scope.restriction is RestrictionKind.EXPLICIT:
            ids = {item.series_id for item in members}
            variants = {
                value for item in members for value in (item.variant, item.identity.published_id) if value is not None
            }
            if not members or not set(scope.series_ids).issubset(ids) or not set(scope.variants).issubset(variants):
                return None
        if members and not any(
            scope.matches_facts(fact) and admission(fact).status == "supported"
            for definition in members
            for fact in definition.facts
        ):
            return None
        contributors = tuple(
            item for item in manifest.inventories if f"source-inventory:{item.snapshot_id}" in snapshot.evidence
        )
        if all(_covered_facts(manifest, definition, scope, window, contributors, requested) for definition in members):
            return _ReusePlan((snapshot,), members)
        return None
    return None


def _overlaps(outcome: RetrievalOutcome, interval: RequestedInterval) -> bool:
    compared = interval_envelope(interval, outcome.window.axis)
    return outcome.window.start <= compared.end and outcome.window.end >= compared.start


def _issue_in_scope(
    issue: Issue,
    station: str,
    product: str,
    series_ids: tuple[str, ...],
    *,
    interval: RequestedInterval,
    outcomes: tuple[RetrievalOutcome, ...],
    resolved_scope: SeriesScope | None = None,
    facts_ids: tuple[str, ...] = (),
) -> bool:
    details = issue.details or {}
    explicit = details.get("outcome_id")
    if explicit is not None:
        associated = tuple(item for item in outcomes if item.outcome_id == explicit)
        if not any(
            item.station_id == station
            and item.product_id == product
            and (item.series_id is None or item.series_id in series_ids)
            and (not facts_ids or not item.facts_ids or set(item.facts_ids).intersection(facts_ids))
            and _overlaps(item, interval)
            for item in associated
        ):
            return False
    if facts_ids:
        if details.get("facts_id") is not None and details["facts_id"] not in facts_ids:
            return False
        declared = details.get("facts_ids")
        if isinstance(declared, (tuple, list)) and declared and not set(declared).intersection(facts_ids):
            return False
    inventory_scope = details.get("inventory_scope")
    if (
        issue.code == "source.inventory_unresolved"
        and not any(
            details.get(key) is not None
            for key in ("series_id", "series_ids", "variant", "variants", "facts_id", "facts_ids")
        )
        and resolved_scope is not None
        and resolved_scope.restriction is RestrictionKind.EXPLICIT
        and inventory_scope is not None
    ):
        try:
            assessed_scope = SeriesScope.model_validate(inventory_scope)
        except (ValueError, TypeError) as error:
            raise FatalContractError("Stored inventory diagnostic scope is malformed") from error
        if assessed_scope.restriction is RestrictionKind.ALL:
            return False
    if not all(
        details.get(key) is None or details[key] in allowed
        for key, allowed in (
            ("station_id", (station,)),
            ("product_id", (product,)),
            ("series_id", series_ids),
        )
    ):
        return False
    references = details.get("acquisition_ids")
    if references is not None:
        if not isinstance(references, (list, tuple)) or not all(isinstance(key, str) for key in references):
            raise FatalContractError("Stored issue acquisition references are malformed")
        return any(
            set(item.calls).intersection(references)
            and item.station_id == station
            and item.product_id == product
            and (item.series_id is None or item.series_id in series_ids)
            and _overlaps(item, interval)
            for item in outcomes
        )
    assessments = tuple(
        item
        for item in outcomes
        if item.station_id == station
        and item.product_id == product
        and (item.series_id is None or item.series_id in series_ids)
        and (details.get("series_id") is None or item.series_id == details["series_id"])
        and item.reason == issue.message
    )
    return not assessments or any(_overlaps(item, interval) for item in assessments)


def _held_outcomes(
    manifest: AccumulatedStoreManifest,
    station: str,
    product: str,
    series_ids: tuple[str, ...],
    facts_ids: tuple[str, ...],
    interval: RequestedInterval,
) -> tuple[RetrievalOutcome, ...]:
    """Keep original applicable acquisitions rather than manufacture read-time ones."""
    compared = {axis: interval_envelope(interval, axis) for axis in TimeAxis}
    supported = {
        record.outcome_id
        for record in manifest.coverage
        if (not facts_ids or set(record.facts_ids).intersection(facts_ids))
        and record.interval.start <= compared[record.interval.axis].end
        and record.interval.end >= compared[record.interval.axis].start
    }
    retained = []
    for item in manifest.outcomes:
        if (
            item.station_id != station
            or item.product_id != product
            or (item.series_id is not None and item.series_id not in series_ids)
            or (item.facts_ids and facts_ids and not set(item.facts_ids).intersection(facts_ids))
        ):
            continue
        if item.coverage == "observations" and item.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
            native = interval_envelope(interval, TimeAxis.NATIVE)
            keys = tuple(
                key
                for key in item.observation_keys
                if (not facts_ids or key[0] in facts_ids) and native.start <= key[1] <= native.end
            )
            if keys:
                retained.append(item)
            continue
        if not _overlaps(item, interval):
            continue
        if item.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY) and item.outcome_id not in supported:
            continue
        retained.append(item)
    return tuple(retained)


def _inventory_in_request(
    snapshot: InventorySnapshot,
    scope: SeriesScope,
    request: ObservationRequest,
    definitions: Mapping[str, SourceSeries],
) -> bool:
    """Select applicable inventory claims without rewriting their source scope."""
    requested = scope.model_copy(update={"station_ids": request.stations, "product_ids": tuple(request.products)})
    allowed_stations = set(snapshot.scope.station_ids) if snapshot.scope.station_ids else set(request.stations)
    allowed_products = (
        {ProductId(item) for item in snapshot.scope.product_ids}
        if snapshot.scope.product_ids
        else set(request.products)
    )
    if not any(station in allowed_stations and product in allowed_products for station, product in request.pairs):
        return False
    for scope_field in ("provider_ids", "series_ids", "variants"):
        left, right = getattr(snapshot.scope, scope_field), getattr(requested, scope_field)
        if left and right and not set(left).intersection(right):
            return False
    for left in snapshot.scope.predicates:
        if any(right.field == left.field and right.value != left.value for right in requested.predicates):
            return False
    if snapshot.window is not None:
        interval = _requested_interval(
            request.window,
            None,
            facts=tuple(
                fact
                for key in snapshot.members
                if key in definitions
                for fact in definitions[key].facts
                if scope.matches_facts(fact)
            ),
        )
        compared = interval_envelope(interval, snapshot.window.axis)
        if snapshot.window.start > compared.end or snapshot.window.end < compared.start:
            return False
    return True


def _held_issues(
    evidence: CurrentEvidence,
    request: ObservationRequest,
    scope: SeriesScope,
    definitions: dict[str, SourceSeries],
) -> tuple[Issue, ...]:
    """Select source issue scopes before acquisition-reference projection."""
    start = datetime.fromisoformat(request.window.start.isoformat())
    end = datetime.fromisoformat(request.window.end.isoformat())
    identity_scope = scope.model_copy(update={"predicates": ()})
    pairs = []
    for station, product in request.pairs:
        members = tuple(
            item
            for item in definitions.values()
            if item.station_id == station and item.product_id == product and identity_scope.matches(item)
        )
        facts = tuple(fact for item in members for fact in item.facts if scope.matches_facts(fact))
        interval = native_window_envelope(start, end, facts)
        pairs.append(
            (
                station,
                product,
                tuple(item.series_id for item in members),
                tuple(fact.facts_id for fact in facts),
                interval,
            )
        )
    return tuple(
        issue
        for issue in evidence.issues
        if any(
            _issue_in_scope(
                issue,
                station,
                str(product),
                identities,
                facts_ids=facts,
                interval=interval,
                outcomes=evidence.outcomes,
                resolved_scope=scope,
            )
            for station, product, identities, facts, interval in pairs
        )
    )


def _project_returned_evidence(
    request: ObservationRequest,
    scope: SeriesScope,
    definitions: dict[str, SourceSeries],
    inventories: tuple[InventorySnapshot, ...],
    outcomes: tuple[RetrievalOutcome, ...],
    issues: tuple[Issue, ...],
    calls: tuple[dict[str, object], ...],
    *,
    held: CurrentEvidence | None = None,
    supporting_outcomes: tuple[RetrievalOutcome, ...] = (),
) -> tuple[CurrentEvidence, tuple[SourceSeries, ...]]:
    """Close request evidence over intact inventories and acquisition identities."""
    original_issues = _held_issues(held, request, scope, definitions) if held is not None else ()
    # Do not collapse equal notes from independent fresh acquisitions. Only
    # avoid adding a held record already carried by the current result path.
    issues = (*tuple(item for item in original_issues if item not in issues), *issues)
    evidence = project_evidence(
        CurrentEvidence(
            (*outcomes, *(held.outcomes if held is not None else ())),
            (*inventories, *(held.inventories if held is not None else ())),
            issues,
            _unique_calls((*(held.source_calls if held is not None else ()), *calls)),
            (*supporting_outcomes, *(held.supporting_outcomes if held is not None else ())),
        ),
        outcome_ids=frozenset(item.outcome_id for item in outcomes),
        inventory_ids=frozenset(
            item.snapshot_id for item in inventories if _inventory_in_request(item, scope, request, definitions)
        ),
    )
    needed = {
        item.series_id for item in (*evidence.outcomes, *evidence.supporting_outcomes) if item.series_id is not None
    }
    needed.update(key for item in evidence.inventories for key in item.members)
    requested_pairs = frozenset(request.pairs)
    needed.update(
        item.series_id
        for item in definitions.values()
        if (item.station_id, ProductId(item.product_id)) in requested_pairs and scope.matches(item)
    )
    return evidence, tuple(item for key, item in definitions.items() if key in needed)


def _finite_selector_assessments(
    provider_id: ProviderId,
    assessments: list[tuple[SeriesScope, SeriesWindow]],
    definitions: dict[str, SourceSeries],
    inventories: list[InventorySnapshot],
    outcomes: list[RetrievalOutcome],
    issues: list[Issue],
) -> tuple[RetrievalOutcome, ...]:
    """Account for each finite caller member without inventing a source identity."""
    previous = {item.outcome_id for item in outcomes if item.requested_selector is not None}
    outcomes[:] = [item for item in outcomes if item.requested_selector is None]
    issues[:] = [item for item in issues if (item.details or {}).get("outcome_id") not in previous]
    generated = []
    for scope, window in assessments:
        if scope.restriction is not RestrictionKind.EXPLICIT:
            continue
        station, product = scope.station_ids[0], scope.product_ids[0]
        selectors = (
            *(RequestedSelector(kind="variant", value=value) for value in scope.variants),
            *(RequestedSelector(kind="series_id", value=value) for value in scope.series_ids),
        )
        for selector in selectors:
            narrowed = scope.model_copy(
                update={"variants" if selector.kind == "variant" else "series_ids": (selector.value,)}
            )
            identity_scope = narrowed.model_copy(update={"predicates": ()})
            represented = False
            for outcome in outcomes:
                definition = definitions.get(outcome.series_id) if outcome.series_id is not None else None
                if definition is None or not identity_scope.matches(definition):
                    continue
                if not _overlaps(outcome, RequestedInterval(window.start, window.end, axis=window.axis)):
                    continue
                if outcome.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                    represented = True
                    break
                if any(
                    fact.facts_id in outcome.facts_ids and narrowed.matches_facts(fact) for fact in definition.facts
                ):
                    represented = True
                    break
            if represented:
                continue
            relevant = [
                item
                for item in inventories
                if item.origin != "catalogue"
                and (not item.scope.provider_ids or set(narrowed.provider_ids).issubset(item.scope.provider_ids))
                and (not item.scope.station_ids or set(narrowed.station_ids).issubset(item.scope.station_ids))
                and (not item.scope.product_ids or set(narrowed.product_ids).issubset(item.scope.product_ids))
                and set(item.scope.predicates).issubset(narrowed.predicates)
                and (
                    item.window is None
                    or (
                        item.window.start
                        <= interval_envelope(
                            RequestedInterval(window.start, window.end, axis=window.axis), item.window.axis
                        ).start
                        and item.window.end
                        >= interval_envelope(
                            RequestedInterval(window.start, window.end, axis=window.axis), item.window.axis
                        ).end
                    )
                )
                and (
                    not item.scope.series_ids
                    or (bool(narrowed.series_ids) and set(narrowed.series_ids).issubset(item.scope.series_ids))
                )
                and (
                    not item.scope.variants
                    or (bool(narrowed.variants) and set(narrowed.variants).issubset(item.scope.variants))
                )
            ]
            settled = bool(relevant) and relevant[-1].completeness is InventoryCompleteness.COMPLETE
            reason = (
                f"No source series matches requested {selector.kind} {selector.value!r} in the acquired scoped inventory"
                if settled
                else f"The acquired evidence cannot settle requested {selector.kind} {selector.value!r}"
            )
            outcome = RetrievalOutcome(
                outcome_id=stable_id(
                    "requested-selector",
                    str(provider_id),
                    station,
                    product,
                    narrowed.model_dump_json(),
                    window.model_dump_json(),
                    *(item.snapshot_id for item in relevant),
                    reason,
                ),
                series_id=None,
                station_id=station,
                product_id=product,
                window=window,
                status=OutcomeStatus.NO_MATCH if settled else OutcomeStatus.UNRESOLVED,
                reason=reason,
                requested_selector=selector,
            )
            generated.append(outcome)
            issues.append(
                Issue(
                    severity="warning",
                    code="source.no_match" if settled else "source.inventory_unresolved",
                    message=reason,
                    details={
                        "station_id": station,
                        "product_id": product,
                        "outcome_id": outcome.outcome_id,
                        "requested_selector": selector.model_dump(mode="json"),
                        "inventory_scope": scope.model_dump(mode="json"),
                    },
                    provider_id=provider_id,
                )
            )
    outcomes.extend(generated)
    return tuple(generated)


def _result_metadata(
    scope: SeriesScope,
    definitions: dict[str, SourceSeries],
    inventories: list[InventorySnapshot],
    outcomes: list[RetrievalOutcome],
    *,
    requested_pairs: frozenset[tuple[str, ProductId]] | None = None,
) -> tuple[tuple[SourceSeries, ...], tuple[InventorySnapshot, ...], tuple[RetrievalOutcome, ...]]:
    selected_ids = {
        item.series_id
        for item in definitions.values()
        if scope.matches(item)
        and (requested_pairs is None or (item.station_id, ProductId(item.product_id)) in requested_pairs)
    }
    identity_scope = scope.model_copy(update={"predicates": ()})
    requested_ids = {
        item.series_id
        for item in definitions.values()
        if identity_scope.matches(item)
        and (requested_pairs is None or (item.station_id, ProductId(item.product_id)) in requested_pairs)
    }
    retained_outcomes = tuple(
        item
        for item in outcomes
        if (
            (
                item.series_id is None
                and (requested_pairs is None or (item.station_id, ProductId(item.product_id)) in requested_pairs)
            )
            or item.series_id in selected_ids
            or (item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY) and item.series_id in requested_ids)
        )
    )
    return (
        tuple(definitions.values()),
        tuple({item.snapshot_id: item for item in inventories}.values()),
        tuple({item.outcome_id: item for item in retained_outcomes}.values()),
    )


def _observation_failure(outcome: RetrievalOutcome) -> bool:
    return outcome.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED) or (
        outcome.status is OutcomeStatus.UNRESOLVED and outcome.series_id is not None
    )


def _failed_interval_scopes(
    series: tuple[SourceSeries, ...], failures: tuple[RetrievalOutcome, ...]
) -> tuple[tuple[str, tuple[str, ...], RequestedInterval], ...]:
    return tuple(
        (
            definition.series_id,
            (fact.facts_id,),
            RequestedInterval(item.window.start, item.window.end, axis=item.window.axis),
        )
        for item in failures
        for definition in series
        for fact in definition.facts
        if _failure_affects(item, definition.series_id, definition.station_id, definition.product_id, fact.facts_id)
    )


def _exclude_failed_rows_with_annotations(
    rows: Rows, bundle: AnnotationBundle, series: tuple[SourceSeries, ...], failures: tuple[RetrievalOutcome, ...]
) -> tuple[Rows, AnnotationBundle]:
    return _exclude_native_intervals_with_annotations(rows, bundle, series, _failed_interval_scopes(series, failures))


def _exclude_failed_rows(rows: Rows, series: tuple[SourceSeries, ...], failures: tuple[RetrievalOutcome, ...]) -> Rows:
    return _exclude_native_intervals(rows, series, _failed_interval_scopes(series, failures))


def _failure_affects(
    failure: RetrievalOutcome, series_id: str, station_id: str, product_id: str, facts_id: str
) -> bool:
    """Keep unknown fact scope conservative, but inventory uncertainty independent."""
    if failure.status not in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED):
        return False
    if failure.series_id is None:
        return (
            failure.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED)
            and failure.station_id == station_id
            and failure.product_id == product_id
        )
    return failure.series_id == series_id and (not failure.facts_ids or facts_id in failure.facts_ids)


def _authorize_fact_retirement(
    replacements: list[SuccessfulReplacement],
    definitions: tuple[SourceSeries, ...],
    inventories: list[InventorySnapshot],
    outcomes: list[RetrievalOutcome],
) -> list[SuccessfulReplacement]:
    """Retire absent facts only with complete acquired membership for this interval."""
    by_series = {item.series_id: item for item in definitions}
    by_outcome = {item.outcome_id: item for item in outcomes}
    authorized = []
    for replacement in replacements:
        coverage = replacement.coverage
        outcome = by_outcome[coverage.outcome_id]
        definition = by_series[coverage.series_id]
        retired = []
        if outcome.coverage == "interval":
            for fact in definition.facts:
                if fact.facts_id in coverage.facts_ids:
                    continue
                if any(
                    _failure_affects(
                        item, definition.series_id, definition.station_id, definition.product_id, fact.facts_id
                    )
                    and (
                        item.window.axis is not coverage.interval.axis
                        or (item.window.start <= coverage.interval.end and item.window.end >= coverage.interval.start)
                    )
                    for item in outcomes
                ):
                    continue
                latest = next(
                    (
                        snapshot
                        for snapshot in reversed(inventories)
                        if snapshot.origin == "response"
                        and snapshot.window is not None
                        and snapshot.window.axis is coverage.interval.axis
                        and snapshot.window.start <= coverage.interval.start
                        and snapshot.window.end >= coverage.interval.end
                        and snapshot.scope.matches(definition)
                        and snapshot.scope.matches_facts(fact)
                    ),
                    None,
                )
                if (
                    latest is not None
                    and _complete_inventory(latest, tuple(inventories))
                    and definition.series_id in dict(latest.member_facts)
                    and fact.facts_id not in dict(latest.member_facts)[definition.series_id]
                    and set(coverage.facts_ids).issubset(dict(latest.member_facts)[definition.series_id])
                ):
                    retired.append(fact.facts_id)
        authorized.append(replace(replacement, replaced_facts_ids=(*coverage.facts_ids, *retired)))
    return authorized


@dataclass(frozen=True, slots=True)
class _BypassContribution:
    """Outcome, observation-key and lazy split state for ``cache='bypass'`` composition."""

    coverage: CoverageInterval
    has_rows: bool
    observation_keys: tuple[tuple[str, datetime, str], ...] = ()
    source_rows: pl.DataFrame | None = None
    source_filter: pl.Expr | None = None
    replaced_facts_ids: tuple[str, ...] = ()

    def materialize_split(self, expr: pl.Expr, *, track_keys: bool) -> _BypassContribution:
        if self.source_rows is None or self.source_rows.is_empty():
            return _BypassContribution(
                coverage=self.coverage,
                has_rows=False,
                observation_keys=(),
                source_rows=None,
                source_filter=None,
                replaced_facts_ids=self.replaced_facts_ids,
            )
        combined_expr = expr if self.source_filter is None else (self.source_filter & expr)
        if track_keys:
            matched = self.source_rows.filter(combined_expr)
            return _BypassContribution(
                coverage=self.coverage,
                has_rows=not matched.is_empty(),
                observation_keys=tuple(dict.fromkeys(matched.select("facts_id", "time", "time_zone").iter_rows())),
                source_rows=matched,
                source_filter=None,
                replaced_facts_ids=self.replaced_facts_ids,
            )
        has_rows = bool(self.source_rows.select(combined_expr.any()).item())
        return _BypassContribution(
            coverage=self.coverage,
            has_rows=has_rows,
            observation_keys=(),
            source_rows=self.source_rows if has_rows else None,
            source_filter=combined_expr if has_rows else None,
            replaced_facts_ids=self.replaced_facts_ids,
        )


def _split_contribution[T: (SuccessfulReplacement, _BypassContribution)](
    part: T,
    *,
    series_id: str,
    expr: pl.Expr,
    interval: RequestedInterval,
    outcome: RetrievalOutcome,
    facts_ids: tuple[str, ...],
) -> T:
    if isinstance(part, _BypassContribution):
        split_bypass = part.materialize_split(expr, track_keys=outcome.coverage == "observations")
        return cast(
            "T",
            replace(
                split_bypass,
                coverage=replace(
                    part.coverage,
                    interval=interval,
                    outcome_id=outcome.outcome_id,
                    facts_ids=facts_ids,
                ),
                replaced_facts_ids=facts_ids,
            ),
        )
    native, split_ann = filter_native_with_annotations_by_expr(
        part.rows,
        part.annotations,
        expr,
        allowed_series_ids={series_id},
    )
    return cast(
        "T",
        replace(
            part,
            rows=native,
            annotations=split_ann,
            coverage=replace(part.coverage, interval=interval, outcome_id=outcome.outcome_id, facts_ids=facts_ids),
            replaced_facts_ids=facts_ids,
        ),
    )


def _contribution_snapshot_keys(
    part: SuccessfulReplacement | _BypassContribution, series_id: str
) -> set[tuple[str, str, datetime, str]]:
    if isinstance(part, _BypassContribution):
        return {(series_id, *key) for key in part.observation_keys}
    return {(series_id, *key) for key in part.rows.select("facts_id", "time", "time_zone").iter_rows()}


def _contribution_empty(part: SuccessfulReplacement | _BypassContribution) -> bool:
    if isinstance(part, _BypassContribution):
        return not part.has_rows
    return part.rows.is_empty()


def _compose_contributions[T: (SuccessfulReplacement, _BypassContribution)](
    contributions: list[T],
    fresh_outcomes: list[RetrievalOutcome],
    outcomes: list[RetrievalOutcome],
    *,
    persist: bool,
) -> list[T]:
    """Subtract failed facts and times before composing dependent contributions."""
    grouped: dict[tuple[str, RequestedInterval, tuple[str, ...]], list[T]] = {}
    by_id = {item.outcome_id: item for item in fresh_outcomes}
    failures = tuple(item for item in fresh_outcomes if item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY))
    acquisition_axes: dict[tuple[str, str], TimeAxis] = {}
    for replacement in contributions:
        original = by_id[replacement.coverage.outcome_id]
        fact_intervals: dict[RequestedInterval, list[str]] = {}
        for facts_id in replacement.coverage.facts_ids:
            key = replacement.coverage.series_id, facts_id
            previous_axis = acquisition_axes.setdefault(key, replacement.coverage.interval.axis)
            if previous_axis is not replacement.coverage.interval.axis:
                raise FatalContractError("One source series cannot mix acquisition time axes")
            excluded = tuple(
                RequestedInterval(item.window.start, item.window.end, axis=item.window.axis)
                for item in failures
                if _failure_affects(
                    item, replacement.coverage.series_id, original.station_id, original.product_id, facts_id
                )
            )
            if any(item.axis is not replacement.coverage.interval.axis for item in excluded):
                raise FatalContractError("One source series cannot mix acquisition time axes")
            for interval in remainder(replacement.coverage.interval, excluded):
                fact_intervals.setdefault(interval, []).append(facts_id)
        for interval, facts in fact_intervals.items():
            facts_ids = tuple(facts)
            part = replacement
            if interval != replacement.coverage.interval or facts_ids != replacement.coverage.facts_ids:
                split_expr = (
                    (pl.col("series_id") == replacement.coverage.series_id)
                    & pl.col("facts_id").is_in(facts_ids)
                    & axis_time_expression(interval.axis).is_between(interval.start, interval.end)
                )
                temp_id = stable_id(
                    original.outcome_id, interval.start.isoformat(), interval.end.isoformat(), *facts_ids
                )
                tentative_outcome = original.model_copy(
                    update={
                        "outcome_id": temp_id,
                        "window": SeriesWindow(start=interval.start, end=interval.end, axis=interval.axis),
                        "facts_ids": facts_ids,
                    }
                )
                part = _split_contribution(
                    replacement,
                    series_id=replacement.coverage.series_id,
                    expr=split_expr,
                    interval=interval,
                    outcome=tentative_outcome,
                    facts_ids=facts_ids,
                )
                part_empty = _contribution_empty(part)
                part_keys = (
                    part.observation_keys
                    if isinstance(part, _BypassContribution)
                    else tuple(dict.fromkeys(part.rows.select("facts_id", "time", "time_zone").iter_rows()))
                    if original.coverage == "observations"
                    else ()
                )
                outcome = tentative_outcome.model_copy(
                    update={
                        "status": OutcomeStatus.EMPTY if part_empty else OutcomeStatus.SUCCESS,
                        "observation_keys": part_keys if original.coverage == "observations" else (),
                    }
                )
                outcomes.append(outcome)
                fresh_outcomes.append(outcome)
                by_id[outcome.outcome_id] = outcome
            key = part.coverage.series_id, part.coverage.interval, part.coverage.facts_ids
            grouped.setdefault(key, []).append(part)
    # Partition partially shared fact sets by their actual contributors. This
    # keeps a multi-fact page and a same-window single-fact page composable without
    # making an unrelated fact inherit the second page's evidence.
    windows: dict[tuple[str, RequestedInterval], list[T]] = {}
    for (series_id, interval, _), parts in grouped.items():
        windows.setdefault((series_id, interval), []).extend(parts)
    grouped = {}
    for (series_id, interval), parts in windows.items():
        contributors = {
            fact: tuple(index for index, part in enumerate(parts) if fact in part.coverage.facts_ids)
            for part in parts
            for fact in part.coverage.facts_ids
        }
        for part in parts:
            cohorts: dict[tuple[int, ...], list[str]] = {}
            for fact in part.coverage.facts_ids:
                cohorts.setdefault(contributors[fact], []).append(fact)
            for facts in cohorts.values():
                facts_ids = tuple(facts)
                fragment = part
                if facts_ids != part.coverage.facts_ids:
                    cohort_expr = (pl.col("series_id") == part.coverage.series_id) & pl.col("facts_id").is_in(facts_ids)
                    original = by_id[part.coverage.outcome_id]
                    temp_id = stable_id(original.outcome_id, "contributing-facts", *facts_ids)
                    tentative_outcome = original.model_copy(
                        update={
                            "outcome_id": temp_id,
                            "facts_ids": facts_ids,
                        }
                    )
                    fragment = _split_contribution(
                        part,
                        series_id=part.coverage.series_id,
                        expr=cohort_expr,
                        interval=part.coverage.interval,
                        outcome=tentative_outcome,
                        facts_ids=facts_ids,
                    )
                    frag_empty = _contribution_empty(fragment)
                    frag_keys = (
                        fragment.observation_keys
                        if isinstance(fragment, _BypassContribution)
                        else tuple(dict.fromkeys(fragment.rows.select("facts_id", "time", "time_zone").iter_rows()))
                        if original.coverage == "observations"
                        else ()
                    )
                    outcome = tentative_outcome.model_copy(
                        update={
                            "status": OutcomeStatus.EMPTY if frag_empty else OutcomeStatus.SUCCESS,
                            "observation_keys": frag_keys if original.coverage == "observations" else (),
                        }
                    )
                    outcomes.append(outcome)
                    fresh_outcomes.append(outcome)
                    by_id[outcome.outcome_id] = outcome
                grouped.setdefault((series_id, interval, tuple(sorted(facts_ids))), []).append(fragment)
    combined: list[T] = []
    snapshot_keys: set[tuple[str, str, datetime, str]] = set()
    for (series_id, interval, _), parts in grouped.items():
        for part in parts:
            if by_id[part.coverage.outcome_id].coverage != "observations":
                continue
            keys = _contribution_snapshot_keys(part, series_id)
            if snapshot_keys.intersection(keys):
                raise FatalContractError("Independent snapshot acquisitions overlap observation keys")
            snapshot_keys.update(keys)
        if len(parts) == 1:
            if persist:
                combined.append(parts[0])
            continue
        if any(by_id[part.coverage.outcome_id].coverage == "observations" for part in parts):
            if not all(by_id[part.coverage.outcome_id].coverage == "observations" for part in parts):
                raise FatalContractError("A replacement window mixes interval and observation-only evidence")
            if persist:
                combined.extend(parts)
            continue
        # Equal fact windows can be dependent pages of one acquisition. Keep their
        # row multiplicity and established composition; disjoint facts never share
        # this attribution merely because a store writes them in one batch.
        contributors = tuple(by_id[item.coverage.outcome_id] for item in parts)
        instants = tuple(item.retrieved_at for item in contributors if item.retrieved_at is not None)
        merged_calls = tuple(dict.fromkeys(call for item in contributors for call in item.calls))
        merged_id = stable_id("combined", *(item.outcome_id for item in contributors))
        if persist:
            repl_parts = cast("list[SuccessfulReplacement]", parts)
            native, combined_part_ann = concat_native_with_annotations(
                [(item.rows, item.annotations) for item in repl_parts],
                empty_schema=RowsSchema.polars_schema,
                series_conflict="prefer_last",
            )
            outcome = contributors[0].model_copy(
                update={
                    "outcome_id": merged_id,
                    "status": OutcomeStatus.EMPTY if native.is_empty() else OutcomeStatus.SUCCESS,
                    "retrieved_at": max(instants) if instants else None,
                    "calls": merged_calls,
                }
            )
            outcomes.append(outcome)
            fresh_outcomes.append(outcome)
            combined.append(
                cast(
                    "T",
                    SuccessfulReplacement(
                        CoverageInterval(
                            series_id, interval, outcome.retrieved_at, outcome.outcome_id, outcome.facts_ids
                        ),
                        native,
                        annotations=combined_part_ann,
                        replaced_facts_ids=tuple(
                            dict.fromkeys(
                                fact
                                for item in repl_parts
                                for fact in (item.replaced_facts_ids or item.coverage.facts_ids)
                            )
                        ),
                    ),
                )
            )
        else:
            has_any_rows = any(not _contribution_empty(item) for item in parts)
            outcome = contributors[0].model_copy(
                update={
                    "outcome_id": merged_id,
                    "status": OutcomeStatus.EMPTY if not has_any_rows else OutcomeStatus.SUCCESS,
                    "retrieved_at": max(instants) if instants else None,
                    "calls": merged_calls,
                }
            )
            outcomes.append(outcome)
            fresh_outcomes.append(outcome)
    return combined


def _combine_replacements(
    replacements: list[SuccessfulReplacement],
    fresh_outcomes: list[RetrievalOutcome],
    outcomes: list[RetrievalOutcome],
) -> list[SuccessfulReplacement]:
    """Subtract failed facts and times before composing dependent contributions."""
    return _compose_contributions(replacements, fresh_outcomes, outcomes, persist=True)


def _combine_bypass_contributions(
    contributions: list[_BypassContribution],
    fresh_outcomes: list[RetrievalOutcome],
    outcomes: list[RetrievalOutcome],
) -> None:
    """Validate axes, snapshot overlaps and outcome composition for ``cache='bypass'``."""
    _compose_contributions(contributions, fresh_outcomes, outcomes, persist=False)


@dataclass(frozen=True, slots=True)
class _PairRetrieval:
    """Independent selection, cache proof and source bounds for one station product."""

    station: str
    product: ProductId
    scope: SeriesScope
    series: tuple[SourceSeries, ...]
    interval: RequestedInterval
    window: SeriesWindow
    reuse: _ReusePlan | None
    fetch_window: FetchWindow | None
    rendered: tuple[RenderedWindow, ...]


@dataclass(frozen=True, slots=True)
class _AcquisitionIndex:
    series_by_id: dict[str, SourceSeries] = field(default_factory=dict)
    non_empty_outcomes: tuple[RetrievalOutcome, ...] = ()
    non_empty_outcomes_by_pair: dict[tuple[str, str], tuple[RetrievalOutcome, ...]] = field(default_factory=dict)
    empty_outcomes_by_pair: dict[tuple[str, str], tuple[RetrievalOutcome, ...]] = field(default_factory=dict)
    failed_outcomes_by_pair: dict[tuple[str, str], tuple[RetrievalOutcome, ...]] = field(default_factory=dict)
    failure_outcomes_by_series_id: dict[str, tuple[RetrievalOutcome, ...]] = field(default_factory=dict)
    failed_requests_by_pair: dict[tuple[str, str], tuple[FailedSourceRequest, ...]] = field(default_factory=dict)
    evidence_pairs: frozenset[tuple[str, str]] = frozenset()
    inventories_by_pair: dict[tuple[str, str], tuple[InventorySnapshot, ...]] = field(default_factory=dict)
    global_inventories: tuple[InventorySnapshot, ...] = ()


def _index_source_acquisition(fetched: SourceAcquisition) -> _AcquisitionIndex:
    series_by_id = {item.series_id: item for item in fetched.series}
    non_empty_outcomes_list: list[RetrievalOutcome] = []
    non_empty_by_pair_mut: dict[tuple[str, str], list[RetrievalOutcome]] = {}
    empty_by_pair_mut: dict[tuple[str, str], list[RetrievalOutcome]] = {}
    failed_by_pair_mut: dict[tuple[str, str], list[RetrievalOutcome]] = {}
    failure_by_sid_mut: dict[str, list[RetrievalOutcome]] = {}
    evidence_pairs_mut: set[tuple[str, str]] = set()
    for item in fetched.outcomes:
        evidence_pairs_mut.add((item.station_id, item.product_id))
        if item.status is OutcomeStatus.EMPTY:
            definition = series_by_id.get(item.series_id) if item.series_id is not None else None
            if definition is None:
                raise FatalContractError("Acquired empty outcome lacks a concrete source definition")
            established_ids = {fact.facts_id for fact in definition.facts}
            if any(key not in established_ids for key in item.facts_ids):
                raise FatalContractError("Acquired empty outcome references unknown physical facts")
            empty_by_pair_mut.setdefault((definition.station_id, definition.product_id), []).append(item)
            continue
        non_empty_outcomes_list.append(item)
        non_empty_by_pair_mut.setdefault((item.station_id, item.product_id), []).append(item)
        if _observation_failure(item):
            failed_by_pair_mut.setdefault((item.station_id, item.product_id), []).append(item)
        if item.series_id is not None and item.status in (
            OutcomeStatus.FAILED,
            OutcomeStatus.UNSUPPORTED,
            OutcomeStatus.UNRESOLVED,
        ):
            failure_by_sid_mut.setdefault(item.series_id, []).append(item)
    failed_req_mut: dict[tuple[str, str], list[FailedSourceRequest]] = {}
    for event in fetched.failed_requests:
        pair_key = (event.series.station_id, event.series.product_id)
        evidence_pairs_mut.add(pair_key)
        failed_req_mut.setdefault(pair_key, []).append(event)
    inv_by_pair_mut: dict[tuple[str, str], list[InventorySnapshot]] = {}
    global_invs_list: list[InventorySnapshot] = []
    for snapshot in fetched.inventories:
        if len(snapshot.scope.station_ids) == 1 and len(snapshot.scope.product_ids) == 1:
            inv_by_pair_mut.setdefault((snapshot.scope.station_ids[0], snapshot.scope.product_ids[0]), []).append(
                snapshot
            )
        else:
            global_invs_list.append(snapshot)
    return _AcquisitionIndex(
        series_by_id=series_by_id,
        non_empty_outcomes=tuple(non_empty_outcomes_list),
        non_empty_outcomes_by_pair={k: tuple(v) for k, v in non_empty_by_pair_mut.items()},
        empty_outcomes_by_pair={k: tuple(v) for k, v in empty_by_pair_mut.items()},
        failed_outcomes_by_pair={k: tuple(v) for k, v in failed_by_pair_mut.items()},
        failure_outcomes_by_series_id={k: tuple(v) for k, v in failure_by_sid_mut.items()},
        failed_requests_by_pair={k: tuple(v) for k, v in failed_req_mut.items()},
        evidence_pairs=frozenset(evidence_pairs_mut),
        inventories_by_pair={k: tuple(v) for k, v in inv_by_pair_mut.items()},
        global_inventories=tuple(global_invs_list),
    )


def _snapshot_has_overlapping_failure(
    snapshot: InventorySnapshot,
    failure_outcomes_by_series_id: Mapping[str, tuple[RetrievalOutcome, ...] | list[RetrievalOutcome]],
    unidentified_failure_outcomes: tuple[RetrievalOutcome, ...] | list[RetrievalOutcome] = (),
) -> bool:
    snapshot_member_facts = dict(snapshot.member_facts)
    if any(
        (not item.facts_ids or not set(item.facts_ids).issubset(snapshot_member_facts.get(member_id, ())))
        and (snapshot.window is None or item.window.axis is snapshot.window.axis)
        and (
            snapshot.window is None
            or (item.window.start <= snapshot.window.end and item.window.end >= snapshot.window.start)
        )
        for member_id in snapshot.members
        for item in failure_outcomes_by_series_id.get(member_id, ())
    ):
        return True
    if snapshot.window is None or not unidentified_failure_outcomes:
        return False
    return any(
        item.window.axis is snapshot.window.axis
        and item.window.start <= snapshot.window.end
        and item.window.end >= snapshot.window.start
        and (not snapshot.scope.station_ids or item.station_id in snapshot.scope.station_ids)
        and (not snapshot.scope.product_ids or item.product_id in snapshot.scope.product_ids)
        for item in unidentified_failure_outcomes
    )


def _finalize_fetched_windowed_inventory(
    original_snapshot: InventorySnapshot,
    failure_outcomes_by_series_id: Mapping[str, tuple[RetrievalOutcome, ...] | list[RetrievalOutcome]],
    unidentified_failure_outcomes: tuple[RetrievalOutcome, ...] | list[RetrievalOutcome],
    remapped_ids: dict[str, str],
) -> InventorySnapshot:
    updated = original_snapshot
    if remapped_ids:
        remapped_evidence = tuple(
            "source-inventory:"
            + remapped_ids.get(reference.removeprefix("source-inventory:"), reference.removeprefix("source-inventory:"))
            if reference.startswith("source-inventory:")
            else reference
            for reference in updated.evidence
        )
        if remapped_evidence != updated.evidence:
            updated = updated.model_copy(update={"evidence": remapped_evidence})
    if (
        updated.window is not None
        and updated.completeness is InventoryCompleteness.COMPLETE
        and _snapshot_has_overlapping_failure(updated, failure_outcomes_by_series_id, unidentified_failure_outcomes)
    ):
        updated = updated.model_copy(
            update={
                "completeness": InventoryCompleteness.INCOMPLETE,
                "reason": "The source transaction has failed, unsupported or unresolved outcomes",
            }
        )
    if updated != original_snapshot:
        updated = updated.model_copy(
            update={
                "snapshot_id": stable_id(
                    original_snapshot.snapshot_id, updated.model_dump_json(exclude={"snapshot_id"})
                )
            }
        )
        remapped_ids[original_snapshot.snapshot_id] = updated.snapshot_id
    return updated


@dataclass(slots=True)
class _AcquiredGroup:
    """Acquired payload group releasing each ``Payload`` once all consumers parse it."""

    acquisition: WithIssues[tuple[Payload, ...]]
    payload_slots: list[Payload | None]
    interpretation_slots: list[dict[tuple[tuple[str, ProductId], ...], list[InterpretedPayload]]]
    pending_plans: list[dict[tuple[str, ProductId], _PairRetrieval]]
    remaining_consumers: list[int]
    slot_is_shared: list[bool]
    slot_indices_by_pair: dict[tuple[str, ProductId], tuple[int, ...]]
    pairs_with_payloads: frozenset[tuple[str, ProductId]]
    payload_acquisition_ids: tuple[str, ...]
    remaining_plans: int
    group_scope: SeriesScope
    fetched_index: _AcquisitionIndex = field(default_factory=_AcquisitionIndex)
    group_recorded: bool = False
    recorded_failed_call_ids: set[str] = field(default_factory=set)
    immediate_pair_inventories: dict[tuple[str, str], list[InventorySnapshot]] = field(default_factory=dict)
    immediate_global_inventories: list[InventorySnapshot] = field(default_factory=list)
    deferred_pair_inventories: dict[tuple[str, str], list[InventorySnapshot]] = field(default_factory=dict)
    deferred_global_inventories: list[InventorySnapshot] = field(default_factory=list)
    remapped_fetched_inventory_ids: dict[str, str] = field(default_factory=dict)
    group_failure_outcomes_by_series_id: dict[str, list[RetrievalOutcome]] = field(default_factory=dict)
    group_unidentified_failure_outcomes: list[RetrievalOutcome] = field(default_factory=list)
    fetched_issue_indices: list[int] = field(default_factory=list)
    parsed_issue_indices: list[int] = field(default_factory=list)
    recorded_inventory_ids: set[str] = field(default_factory=set)
    deferred_reconcile_contexts: list[
        tuple[
            SeriesScope,
            SeriesWindow,
            tuple[ParsedSeries, ...],
            tuple[RetrievalOutcome, ...],
            tuple[FailedSourceRequest, ...],
        ]
    ] = field(default_factory=list)
    deferred_empty_pair_checks: list[tuple[str, ProductId, SeriesScope, SeriesWindow]] = field(default_factory=list)


def _effective_pair_payload(
    received: Payload,
    plan: _PairRetrieval,
    *,
    shared: bool,
    multi_pair_group: bool = False,
) -> Payload:
    if shared:
        pair_known = tuple(
            item
            for item in received.known_series
            if item.station_id == plan.station and item.product_id == plan.product
        )
        return replace(
            received,
            station_products=((plan.station, plan.product),),
            fetch_window=_clamp_fetch_window(received.fetch_window, plan.fetch_window),
            scope=plan.scope,
            known_series=pair_known or plan.series,
        )
    return replace(
        received,
        scope=plan.scope if multi_pair_group else (received.scope or plan.scope),
        known_series=received.known_series or plan.series,
    )


def _all_plans_interpreted(
    received: Payload,
    plans: Mapping[tuple[str, ProductId], _PairRetrieval],
    slot_interpretations: Mapping[tuple[tuple[str, ProductId], ...], list[InterpretedPayload]],
    *,
    shared: bool,
    multi_pair_group: bool = False,
) -> bool:
    if not plans:
        return False
    used_indices: dict[tuple[tuple[str, ProductId], ...], set[int]] = {}
    for item in plans.values():
        context = InterpretationContext.from_payload(
            _effective_pair_payload(received, item, shared=shared, multi_pair_group=multi_pair_group)
        )
        bucket = slot_interpretations.get(context.station_products)
        if not bucket:
            return False
        used = used_indices.setdefault(context.station_products, set())
        matched_index = next(
            (idx for idx, entry in enumerate(bucket) if idx not in used and entry.context == context),
            None,
        )
        if matched_index is None:
            return False
        used.add(matched_index)
    return True


def _acquire_group(
    raw_fetched: WithIssues[tuple[Payload, ...]],
    group: tuple[_PairRetrieval, ...],
    *,
    retain_bytes: bool = True,
    group_scope: SeriesScope | None = None,
) -> _AcquiredGroup:
    dependencies: dict[str, tuple[str, ...]] = {}
    payload_ids_list: list[str] = []
    for payload in raw_fetched.value:
        if payload.acquisition_id in dependencies:
            raise FatalContractError("Duplicate payload acquisition identity")
        dependencies[payload.acquisition_id] = payload.prerequisite_acquisition_ids
        payload_ids_list.append(payload.acquisition_id)
    payload_ids = set(dependencies)
    if isinstance(raw_fetched, SourceAcquisition):
        for event in raw_fetched.failed_requests:
            identity = event.call_id or event.event_id
            if identity in payload_ids:
                raise FatalContractError("Failed request shares a successful payload acquisition identity")
            previous = dependencies.setdefault(identity, event.prerequisite_acquisition_ids)
            if previous != event.prerequisite_acquisition_ids:
                raise FatalContractError("Prerequisite declarations conflict for one acquisition")
        for origin in raw_fetched.calls:
            if origin.acquisition_id is not None:
                if origin.acquisition_id in dependencies:
                    raise FatalContractError("Duplicate auxiliary acquisition identity")
                dependencies[origin.acquisition_id] = origin.prerequisite_acquisition_ids
    validate_acquisition_dependencies(dependencies)

    slot_by_acquisition_id: dict[str, int] = {}
    remaining_consumers: list[int] = []
    slot_is_shared: list[bool] = []
    payload_slots: list[Payload | None] = []
    pending_plans: list[dict[tuple[str, ProductId], _PairRetrieval]] = []
    slot_indices_by_pair_mut: dict[tuple[str, ProductId], list[int]] = {}
    group_by_pair = {(item.station, item.product): item for item in group}
    group_size = len(group)
    for slot_index, received in enumerate(raw_fetched.value):
        slot_by_acquisition_id[received.acquisition_id] = slot_index
        if group_size == 1:
            slot_plans = [group[0]]
        else:
            slot_plans = [
                group_by_pair[pair] for pair in dict.fromkeys(received.station_products) if pair in group_by_pair
            ]
        for item in slot_plans:
            slot_indices_by_pair_mut.setdefault((item.station, item.product), []).append(slot_index)
        consumers = len(slot_plans)
        is_shared = consumers > 1 or len(received.station_products) > 1
        remaining_consumers.append(consumers)
        slot_is_shared.append(is_shared)
        pending_plans.append({(item.station, item.product): item for item in slot_plans})
        payload_slots.append(received if consumers > 0 else None)

    slot_indices_by_pair = {pair: tuple(indices) for pair, indices in slot_indices_by_pair_mut.items()}
    pairs_with_payloads = frozenset(slot_indices_by_pair)
    interpretation_slots: list[dict[tuple[tuple[str, ProductId], ...], list[InterpretedPayload]]] = [
        {} for _ in payload_slots
    ]
    if isinstance(raw_fetched, SourceAcquisition):
        if not isinstance(raw_fetched.interpretations, tuple) or any(
            not isinstance(item, InterpretedPayload) or not isinstance(item.parsed, ParsedSeries)
            for item in raw_fetched.interpretations
        ):
            raise FatalContractError("SourceAcquisition interpretations must be a tuple of InterpretedPayload values")
        for entry in raw_fetched.interpretations:
            slot_index = slot_by_acquisition_id.get(entry.context.acquisition_id)
            if slot_index is None:
                raise FatalContractError("Payload interpretation references an unknown acquisition")
            existing_bucket = interpretation_slots[slot_index].setdefault(entry.context.station_products, [])
            if any(existing.context == entry.context for existing in existing_bucket):
                raise FatalContractError("Duplicate payload interpretation for one acquisition context")
            existing_bucket.append(entry)
        for slot_index, consumers in enumerate(remaining_consumers):
            if consumers == 0:
                interpretation_slots[slot_index].clear()
            elif not retain_bytes:
                slot_payload = payload_slots[slot_index]
                if slot_payload is not None and _all_plans_interpreted(
                    slot_payload,
                    pending_plans[slot_index],
                    interpretation_slots[slot_index],
                    shared=slot_is_shared[slot_index],
                    multi_pair_group=group_size > 1,
                ):
                    payload_slots[slot_index] = replace(slot_payload, content=b"")
        fetched_index = _index_source_acquisition(raw_fetched)
        cleared_acquisition: WithIssues[tuple[Payload, ...]] = replace(raw_fetched, value=(), interpretations=())
    else:
        fetched_index = _AcquisitionIndex()
        cleared_acquisition = replace(raw_fetched, value=())

    resolved_group_scope = (
        group_scope
        if group_scope is not None
        else group[0].scope
        if len(group) == 1
        else group[0].scope.model_copy(
            update={
                "station_ids": tuple(dict.fromkeys(item.station for item in group)),
                "product_ids": tuple(dict.fromkeys(str(item.product) for item in group)),
                "series_ids": tuple(dict.fromkeys(key for item in group for key in item.scope.series_ids)),
            }
        )
    )
    return _AcquiredGroup(
        acquisition=cleared_acquisition,
        payload_slots=payload_slots,
        interpretation_slots=interpretation_slots,
        pending_plans=pending_plans,
        remaining_consumers=remaining_consumers,
        slot_is_shared=slot_is_shared,
        slot_indices_by_pair=slot_indices_by_pair,
        pairs_with_payloads=pairs_with_payloads,
        payload_acquisition_ids=tuple(payload_ids_list),
        remaining_plans=group_size,
        group_scope=resolved_group_scope,
        fetched_index=fetched_index,
    )


def _issue_with_acquisition_references(issue: Issue, references: tuple[str, ...]) -> Issue:
    """Attach storage lineage without overwriting publisher issue context."""
    details = dict(issue.details or {})
    if "_source_details_state" in details and (
        details["_source_details_state"] != "none" or "acquisition_ids" not in details
    ):
        raise FatalContractError("Parsed issue context conflicts with storage-only context state")
    if issue.details is None:
        details["_source_details_state"] = "none"
    if "acquisition_ids" in details:
        existing = details["acquisition_ids"]
        if not isinstance(existing, (tuple, list)) or tuple(existing) != references:
            raise FatalContractError("Parsed issue acquisition references contradict its supporting payloads")
    else:
        details["acquisition_ids"] = references
    return issue.model_copy(update={"details": details})


def _public_issues(issues: tuple[Issue, ...]) -> tuple[Issue, ...]:
    """Keep storage lineage internal without changing original issue context."""
    projected = []
    for issue in issues:
        if issue.details is None or "acquisition_ids" not in issue.details:
            projected.append(issue)
            continue
        details = dict(issue.details)
        details.pop("acquisition_ids")
        state = details.pop("_source_details_state", None)
        if state not in (None, "none"):
            raise FatalContractError("Stored issue context state is malformed")
        projected.append(issue.model_copy(update={"details": None if state == "none" and not details else details}))
    return tuple(projected)


def _acquisition_issue_scope(
    issue: Issue,
    fetched: WithIssues[tuple[Payload, ...]],
    group: tuple[_PairRetrieval, ...],
    group_scope: SeriesScope,
) -> SeriesScope:
    """Resolve the acquisition scope attributable to one source-acquisition issue."""
    if len(group) == 1:
        return group[0].scope
    pair_scopes = {(item.station, str(item.product)): item.scope for item in group}
    details = issue.details or {}
    station_id = details.get("station_id")
    product_id = details.get("product_id")
    if isinstance(station_id, str) and isinstance(product_id, str) and (station_id, product_id) in pair_scopes:
        return pair_scopes[(station_id, product_id)]
    if isinstance(fetched, SourceAcquisition):
        outcome_id = details.get("outcome_id")
        if isinstance(outcome_id, str):
            for outcome in fetched.outcomes:
                if outcome.outcome_id == outcome_id:
                    pair = (outcome.station_id, outcome.product_id)
                    if pair in pair_scopes:
                        return pair_scopes[pair]
                    break
        series_id = details.get("series_id")
        if isinstance(series_id, str):
            for item in group:
                for known in item.series:
                    if known.series_id == series_id:
                        return item.scope
            for known in fetched.series:
                if known.series_id == series_id:
                    pair = (known.station_id, known.product_id)
                    if pair in pair_scopes:
                        return pair_scopes[pair]
    return group_scope


def _call_identity(call: Mapping[str, object]) -> object:
    return call.get("acquisition_id", call.get("call_id"))


def _group_dependencies(group: list[dict[str, object]]) -> tuple[str, ...]:
    dependencies = next(
        (call["prerequisite_acquisition_ids"] for call in group if "prerequisite_acquisition_ids" in call), ()
    )
    assert isinstance(dependencies, tuple)
    return cast(tuple[str, ...], dependencies)


def _insert_dependent_call_groups(
    calls: list[dict[str, object]],
    dependent_groups: list[tuple[list[dict[str, object]], tuple[str, ...]]],
    *,
    missing_message: str,
) -> tuple[dict[str, object], ...]:
    """Place dependent call groups after all of their prerequisite support calls."""
    pending = list(dependent_groups)
    while pending:
        present = {identity for call in calls if (identity := _call_identity(call)) is not None}
        ready: list[tuple[list[dict[str, object]], tuple[str, ...]]] = []
        deferred: list[tuple[list[dict[str, object]], tuple[str, ...]]] = []
        for entry in pending:
            if all(dep in present for dep in entry[1]):
                ready.append(entry)
            else:
                deferred.append(entry)
        if not ready:
            raise FatalContractError(missing_message)
        # Inserting later siblings first keeps the original order when groups share
        # the same prerequisite position. Calls within each group stay unchanged.
        for group, dependencies in reversed(ready):
            positions = [index for index, call in enumerate(calls) if _call_identity(call) in dependencies]
            calls[max(positions) + 1 : max(positions) + 1] = group
        pending = deferred
    return tuple(calls)


def _order_support_calls(
    non_payload_calls: tuple[dict[str, object], ...],
    payload_calls: tuple[dict[str, object], ...],
) -> tuple[dict[str, object], ...]:
    """Keep independent auxiliary calls ahead of payloads and defer payload-dependent ones."""
    if not non_payload_calls:
        return payload_calls
    groups: dict[object, list[dict[str, object]]] = {}
    for index, call in enumerate(non_payload_calls):
        identity = _call_identity(call)
        groups.setdefault(("id", identity) if identity is not None else ("pos", index), []).append(call)
    leading: list[dict[str, object]] = []
    leading_ids: set[object] = set()
    deferred: list[tuple[list[dict[str, object]], tuple[str, ...]]] = []
    for group in groups.values():
        dependencies = _group_dependencies(group)
        if not dependencies or all(dep in leading_ids for dep in dependencies):
            leading.extend(group)
            leading_ids.update(identity for call in group if (identity := _call_identity(call)) is not None)
        else:
            deferred.append((group, dependencies))
    return _insert_dependent_call_groups(
        [*leading, *payload_calls],
        deferred,
        missing_message="Auxiliary acquisition lacks its prerequisite call evidence",
    )


def _calls_with_failed_acquisitions(
    payload_calls: tuple[dict[str, object], ...], failed_calls: tuple[dict[str, object], ...]
) -> tuple[dict[str, object], ...]:
    """Place failed acquisitions after their explicit support, preserving call groups."""
    groups: dict[object, list[dict[str, object]]] = {}
    for call in failed_calls:
        groups.setdefault(_call_identity(call), []).append(call)
    independent: list[dict[str, object]] = []
    dependent: list[tuple[list[dict[str, object]], tuple[str, ...]]] = []
    for group in groups.values():
        dependencies = _group_dependencies(group)
        if not dependencies:
            independent.extend(group)
        else:
            dependent.append((group, dependencies))
    return _insert_dependent_call_groups(
        [*independent, *payload_calls],
        dependent,
        missing_message="Failed acquisition lacks its prerequisite call evidence",
    )


def _unique_calls(calls: tuple[dict[str, object], ...]) -> tuple[dict[str, object], ...]:
    """Retain distinct attempts, including legacy evidence without an attempt ID."""
    seen: dict[str, dict[str, object]] = {}
    result = []
    for call in calls:
        identity = call.get("call_id")
        if isinstance(identity, str):
            if identity in seen:
                if seen[identity] != call:
                    raise FatalContractError("Conflicting source-call identities")
                continue
            seen[identity] = call
        elif call.get("acquisition_id") is not None and call in result:
            continue
        result.append(call)
    return tuple(result)


def _effective_window_declaration(
    declaration: WindowDeclaration,
    service_policies: Mapping[str, EffectiveServicePolicy] | None,
    default_service_id: str | None,
) -> WindowDeclaration:
    if not service_policies or declaration.size is None:
        return declaration
    selected = (
        (service_policies[default_service_id],)
        if default_service_id is not None and default_service_id in service_policies
        else tuple(service_policies.values())
    )
    if declaration.granularity == WindowGranularity("capped-span"):
        day_caps = [policy.request_window_days for policy in selected if policy.request_window_days is not None]
        if day_caps:
            effective_days = min(day_caps)
            if effective_days < declaration.size:
                return replace(declaration, size=effective_days)
    elif declaration.granularity == WindowGranularity("n-year-chunk"):
        year_caps = [policy.request_window_years for policy in selected if policy.request_window_years is not None]
        if year_caps:
            effective_years = min(year_caps)
            if effective_years < declaration.size:
                return replace(declaration, size=effective_years)
    return declaration


def drive(
    request: ObservationRequest,
    provider: PlannedAcquisitionProvider,
    *,
    provenance: ObservationProvenance,
    receipts: ReceiptMode = ReceiptMode.OMIT,
    transport: Transport | None = None,
    credential_names: tuple[str, ...] = (),
    cache: CacheMode = "bypass",
    store: StoreRoot | None = None,
    reader: StoreReader | None = None,
    service_policies: Mapping[str, EffectiveServicePolicy] | None = None,
    service_transports: Mapping[str, Transport] | None = None,
    default_service_id: str | None = None,
    coordinator: QuotaCoordinator | None = None,
    wait_budget: CumulativeWaitBudget | None = None,
    account_keys: Mapping[str, str] | None = None,
    cancel_event: threading.Event | None = None,
) -> _AssemblyResult:
    if not isinstance(receipts, ReceiptMode):
        raise TypeError("receipts must be ReceiptMode")
    if cache not in ("bypass", "reuse", "refresh"):
        raise ValueError("cache must be bypass, reuse, or refresh")
    if cache != "bypass" and store is None:
        raise FatalContractError("Caching requires a resolved store path")
    scope = request.scope or SeriesScope(
        provider_ids=(str(request.provider_id),), station_ids=request.stations, product_ids=tuple(request.products)
    )
    config = provider.config
    # Catalogue route candidates guide acquisition; only response/store definitions
    # describe the acquired result. A route placeholder is not an extra method.
    definitions: dict[str, SourceSeries] = {}
    definitions_by_pair: dict[tuple[str, str], dict[str, SourceSeries]] = {}
    requested_pairs = frozenset(request.pairs)
    inventories: list[InventorySnapshot] = []
    inventories_by_pair: dict[tuple[str, str], list[InventorySnapshot]] = {}
    global_inventories: list[InventorySnapshot] = []
    outcomes: list[RetrievalOutcome] = []
    outcomes_by_pair: dict[tuple[str, str], list[RetrievalOutcome]] = {}
    all_issues: list[Issue] = []
    result_parts: list[tuple[Rows, AnnotationBundle]] = [
        (pl.DataFrame(schema=RowsSchema.polars_schema), AnnotationBundle.empty())
    ]
    receipt_entries: list[ReceiptEntry] = []
    payload_provenance: list[_PayloadProvenance] = []
    source_series_by_payload: list[tuple[str, ...]] = []
    non_payload_calls: list[dict[str, object]] = []
    failed_calls: list[dict[str, object]] = []
    served: list[CoverageInterval] = []
    pending: list[SuccessfulReplacement] = []
    bypass_pending: list[_BypassContribution] = []
    request_prep = WindowFactPreparation.for_request(request.window, ())
    fresh_definitions: dict[str, SourceSeries] = {}
    fresh_inventories: list[InventorySnapshot] = []
    fresh_outcomes: list[RetrievalOutcome] = []

    def _record_definitions(additions: tuple[SourceSeries, ...], *, fresh: bool = False) -> None:
        if not additions:
            return
        _merge_definitions(definitions, additions)
        for item in additions:
            definitions_by_pair.setdefault((item.station_id, item.product_id), {})[item.series_id] = definitions[
                item.series_id
            ]
        if fresh:
            _merge_definitions(fresh_definitions, additions)

    def _record_outcome(item: RetrievalOutcome, *, fresh: bool = False) -> None:
        outcomes.append(item)
        outcomes_by_pair.setdefault((item.station_id, item.product_id), []).append(item)
        if fresh:
            fresh_outcomes.append(item)

    def _record_outcomes(items: tuple[RetrievalOutcome, ...] | list[RetrievalOutcome], *, fresh: bool = False) -> None:
        if not items:
            return
        outcomes.extend(items)
        for item in items:
            outcomes_by_pair.setdefault((item.station_id, item.product_id), []).append(item)
        if fresh:
            fresh_outcomes.extend(items)

    def _index_inventory_snapshot(item: InventorySnapshot, *, prepend: bool = False) -> None:
        if len(item.scope.station_ids) == 1 and len(item.scope.product_ids) == 1:
            target = inventories_by_pair.setdefault((item.scope.station_ids[0], item.scope.product_ids[0]), [])
        else:
            target = global_inventories
        if prepend:
            target.insert(0, item)
        else:
            target.append(item)

    def _record_inventories(
        items: tuple[InventorySnapshot, ...] | list[InventorySnapshot],
        *,
        prepend: bool = False,
        fresh: bool = False,
    ) -> None:
        if not items:
            return
        if prepend:
            inventories[:0] = list(items)
            for item in reversed(items):
                _index_inventory_snapshot(item, prepend=True)
        else:
            inventories.extend(items)
            for item in items:
                _index_inventory_snapshot(item, prepend=False)
        if fresh:
            fresh_inventories.extend(items)

    def _remap_inventory_evidence(
        items: list[InventorySnapshot],
        remapped_ids: Mapping[str, str],
        allowed_snapshot_ids: set[str],
    ) -> None:
        if not remapped_ids or not allowed_snapshot_ids:
            return
        for idx, snapshot in enumerate(items):
            if snapshot.snapshot_id not in allowed_snapshot_ids:
                continue
            remapped_evidence = tuple(
                "source-inventory:"
                + remapped_ids.get(
                    reference.removeprefix("source-inventory:"), reference.removeprefix("source-inventory:")
                )
                if reference.startswith("source-inventory:")
                else reference
                for reference in snapshot.evidence
            )
            if remapped_evidence != snapshot.evidence:
                items[idx] = snapshot.model_copy(update={"evidence": remapped_evidence})

    def _record_empty_pair_settlement(
        st: str,
        pr: ProductId,
        p_scope: SeriesScope,
        p_window: SeriesWindow,
    ) -> None:
        settled = any(
            _snapshot_matches(item, p_scope, p_window)
            for item in (*inventories_by_pair.get((st, str(pr)), ()), *global_inventories)
        )
        status = OutcomeStatus.NO_MATCH if settled else OutcomeStatus.UNRESOLVED
        reason = (
            "The acquired source inventory contains no matching series"
            if settled
            else "The acquired inventory cannot settle the requested source scope"
        )
        outcome = RetrievalOutcome(
            outcome_id=stable_id(
                str(request.provider_id),
                st,
                str(pr),
                p_scope.model_dump_json(),
                p_window.model_dump_json(),
                str(provenance.requested_at),
            ),
            series_id=None,
            station_id=st,
            product_id=str(pr),
            window=p_window,
            status=status,
            reason=reason,
        )
        _record_outcome(outcome, fresh=True)
        all_issues.append(
            Issue(
                severity="warning",
                code="source.no_match" if settled else "source.inventory_unresolved",
                message=reason,
                details={"station_id": st, "product_id": str(pr)},
                provider_id=request.provider_id,
            )
        )

    _record_inventories(
        tuple(
            item
            for item in request.inventories
            if item.catalogue_claims
            and (not item.scope.provider_ids or str(request.provider_id) in item.scope.provider_ids)
            and any(
                (not item.scope.station_ids or station in item.scope.station_ids)
                and (not item.scope.product_ids or str(product) in item.scope.product_ids)
                for station, product in requested_pairs
            )
        ),
        fresh=True,
    )
    supporting_outcomes: list[RetrievalOutcome] = []
    unadmitted_outcome_ids: set[str] = set()
    issue_acquisitions: dict[int, tuple[str, ...]] = {}
    manifest: AccumulatedStoreManifest | None = None
    held_evidence: CurrentEvidence | None = None
    resolved_reader = reader or StoreReader()
    retention_cutoff: datetime | None = None
    if cache != "bypass" and config.cache is not None and config.cache.max_retention is not None:
        reference_now = provenance.requested_at
        if reference_now is None:
            from rivretrieve._internal.transport import _SystemClock

            reference_now = _SystemClock().utcnow()
        if reference_now.tzinfo is None:
            raise FatalContractError("Retention evaluation requires a timezone-aware requested_at instant")
        retention_cutoff = reference_now.astimezone(UTC) - config.cache.max_retention
    if cache != "bypass":
        assert store is not None
        from rivretrieve._internal.store.reader import require_readable_store

        require_readable_store(store)
        held = resolved_reader.status(store, request.provider_id).manifest
        if held is not None:
            if not isinstance(held, AccumulatedStoreManifest):
                raise FatalContractError("Live retrieval requires an accumulated store")
            if retention_cutoff is not None and manifest_has_expired_retention(held, retention_cutoff):
                evict_expired_retention(store, request.provider_id, cutoff=retention_cutoff)
                resolved_reader.invalidate()
                held = resolved_reader.status(store, request.provider_id).manifest
                assert isinstance(held, AccumulatedStoreManifest)
            manifest = held
            held_evidence = resolved_reader.evidence(store, request.provider_id)
    resolved_transport = HttpClient() if transport is None else transport
    declarations = (
        provider.window_declarations_for_transport(resolved_transport)
        if isinstance(provider, TransportWindowDeclarationProvider)
        else provider.window_declarations
    )
    known_by_pair: dict[tuple[str, ProductId], list[SourceSeries]] = {}
    known_identities: dict[str, SourceSeries] = {}
    for item in request.known_series:
        known_identities[item.series_id] = item
        known_by_pair.setdefault((item.station_id, ProductId(item.product_id)), []).append(item)
    manifest_series_by_pair: dict[tuple[str, ProductId], list[SourceSeries]] = {}
    if manifest is not None:
        for item in manifest.series:
            known_identities[item.series_id] = item
            manifest_series_by_pair.setdefault((item.station_id, ProductId(item.product_id)), []).append(item)
    series_ids_by_pair: dict[tuple[str, ProductId], list[str]] = {}
    unknown_scope_series_ids: list[str] = []
    if scope.series_ids:
        for key in scope.series_ids:
            known_item = known_identities.get(key)
            if known_item is None:
                unknown_scope_series_ids.append(key)
            else:
                series_ids_by_pair.setdefault((known_item.station_id, ProductId(known_item.product_id)), []).append(key)

    finite_assessments: list[tuple[SeriesScope, SeriesWindow]] = []
    plans: list[_PairRetrieval] = []
    for station, product in request.pairs:
        pair_scope = _scope_for_pair(scope, str(request.provider_id), station, str(product))
        if scope.series_ids:
            pair_known_ids = series_ids_by_pair.get((station, product), ())
            if unknown_scope_series_ids or pair_known_ids:
                known_set = set(pair_known_ids)
                unknown_set = set(unknown_scope_series_ids)
                local_ids = tuple(key for key in scope.series_ids if key in known_set or key in unknown_set)
            else:
                local_ids = ()
            if not local_ids:
                continue
            pair_scope = pair_scope.model_copy(update={"series_ids": local_ids})
        pair_series = tuple(known_by_pair.get((station, product), ()))
        acquired_series = manifest_series_by_pair.get((station, product))
        if acquired_series:
            candidates = {item.series_id: item for item in pair_series}
            _merge_definitions(candidates, tuple(acquired_series))
            pair_series = tuple(candidates.values())
        interval = _requested_interval(
            request.window,
            config.products[product].semantics,
            facts=tuple(
                fact
                for item in pair_series
                if pair_scope.matches(item)
                for fact in item.facts
                if pair_scope.matches_facts(fact)
            ),
        )
        window = SeriesWindow(start=interval.start, end=interval.end)
        finite_assessments.append((pair_scope, window))
        reuse = (
            _reusable_snapshot(manifest, pair_scope, window, request.window) if cache == "reuse" and manifest else None
        )
        fetch_window = None
        rendered = ()
        if reuse is None:
            if product not in declarations.products:
                raise FatalContractError(f"Missing window declaration for {product}")
            declaration = _effective_window_declaration(
                declarations.products[product],
                service_policies,
                default_service_id,
            )
            fetch_window = _padded_interval(interval, padding=declaration.fetch_padding)
            _require_fetch_window_contains_requested(fetch_window, request.window)
            rendered = plan_windows(fetch_window, declaration)
        plans.append(
            _PairRetrieval(station, product, pair_scope, pair_series, interval, window, reuse, fetch_window, rendered)
        )
    uncached_plans = tuple(plan for plan in plans if plan.reuse is None)
    groups = (uncached_plans,) if uncached_plans else ()
    group_for_pair = {(plan.station, plan.product): index for index, group in enumerate(groups) for plan in group}
    acquired: dict[int, _AcquiredGroup | TransportFailure | CredentialExchangeError] = {}
    payload_indices: dict[tuple[int, int], int] = {}
    for plan in plans:
        station, product = plan.station, plan.product
        pair_scope, pair_series = plan.scope, plan.series
        interval, window, reuse = plan.interval, plan.window, plan.reuse
        if reuse is not None:
            assert manifest is not None
            members = reuse.series
            referenced = {key for item in reuse.inventories for key in item.members}
            acquired_members = tuple(item for item in manifest.series if item.series_id in referenced)
            _record_definitions(acquired_members)
            _record_inventories(reuse.inventories)
            snapshot = reuse.inventories[0]
            ids = tuple(item.series_id for item in members)
            matching_facts = tuple(
                fact.facts_id for item in members for fact in item.facts if pair_scope.matches_facts(fact)
            )
            if not ids:
                reason = "The retained source inventory contains no matching series"
                _record_outcome(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            snapshot.snapshot_id, pair_scope.model_dump_json(), window.model_dump_json(), "no_match"
                        ),
                        series_id=None,
                        station_id=station,
                        product_id=str(product),
                        window=window,
                        status=OutcomeStatus.NO_MATCH,
                        reason=reason,
                    )
                )
                all_issues.append(
                    Issue(
                        severity="warning",
                        code="source.no_match",
                        message=reason,
                        details={"station_id": station, "product_id": str(product)},
                        provider_id=request.provider_id,
                    )
                )
            _record_outcomes(_held_outcomes(manifest, station, str(product), ids, matching_facts, interval))
            all_issues.extend(
                issue
                for issue in manifest.issues
                if _issue_in_scope(
                    issue,
                    station,
                    str(product),
                    ids,
                    interval=interval,
                    outcomes=manifest.outcomes,
                    resolved_scope=pair_scope,
                    facts_ids=matching_facts,
                )
            )
            for key in ids:
                served.extend(
                    replace(item, facts_ids=tuple(fact for fact in item.facts_ids if fact in matching_facts))
                    for axis in TimeAxis
                    for item in served_coverage(manifest.coverage, key, interval_envelope(interval, axis))
                    if set(item.facts_ids).intersection(matching_facts)
                )
            if ids:
                assert store is not None
                rows_read = resolved_reader.query(
                    StoreQuery(
                        store,
                        request.provider_id,
                        (station,),
                        (product,),
                        interval.start,
                        interval.end,
                        series_ids=ids,
                        facts_ids=matching_facts,
                    )
                )
                result_parts.append((rows_read.rows, rows_read.annotations))
                if receipts is ReceiptMode.INCLUDE:
                    receipt_entries.append(encode_store_excerpt(rows_read))
            continue

        def retain_held_successes(
            target_ids: tuple[str, ...] = (),
            *,
            held_scope: SeriesScope = pair_scope,
            held_interval: RequestedInterval = interval,
            held_station: str = station,
            held_product: ProductId = product,
            failed_facts: tuple[str, ...] = (),
        ) -> None:
            if cache == "bypass" or manifest is None or store is None:
                return
            held_series = tuple(
                item
                for item in manifest.series
                if held_scope.matches(item) and (not target_ids or item.series_id in target_ids)
            )
            ids = tuple(item.series_id for item in held_series)
            fact_ids = tuple(
                fact.facts_id
                for item in held_series
                for fact in item.facts
                if held_scope.matches_facts(fact) and (not failed_facts or fact.facts_id in failed_facts)
            )
            coverage = tuple(
                replace(item, interval=remaining, facts_ids=(fact_id,))
                for key in ids
                for axis in TimeAxis
                for item in served_coverage(manifest.coverage, key, interval_envelope(held_interval, axis))
                for fact_id in item.facts_ids
                if fact_id in fact_ids
                for remaining in remainder(
                    item.interval,
                    tuple(
                        previous.interval
                        for previous in served
                        if previous.series_id == item.series_id
                        and fact_id in previous.facts_ids
                        and previous.interval.axis is item.interval.axis
                    ),
                )
            )
            if not coverage:
                return
            held_read = resolved_reader.query(
                StoreQuery(
                    store,
                    request.provider_id,
                    (held_station,),
                    (held_product,),
                    interval_envelope(held_interval, TimeAxis.NATIVE).start,
                    interval_envelope(held_interval, TimeAxis.NATIVE).end,
                    series_ids=ids,
                    facts_ids=fact_ids,
                )
            )
            held_rows, held_ann = filter_native_with_annotations_by_expr(
                held_read.rows,
                held_read.annotations,
                axis_time_expression(held_interval.axis).is_between(held_interval.start, held_interval.end),
                allowed_series_ids=set(ids),
            )
            held_rows, held_ann = _exclude_native_intervals_with_annotations(
                held_rows,
                held_ann,
                held_series,
                tuple((item.series_id, item.facts_ids, item.interval) for item in served),
            )
            held_rows, held_ann = _clip_native_with_annotations(
                held_rows, held_ann, held_series, request.window, preparation=request_prep
            )
            result_parts.append((held_rows, held_ann))
            _record_definitions(held_series)
            selected_snapshots = tuple(item for item in manifest.inventories if set(item.members).intersection(ids))
            referenced_ids = {key for item in selected_snapshots for key in item.members}
            _record_definitions(tuple(item for item in manifest.series if item.series_id in referenced_ids))
            _record_inventories(selected_snapshots, prepend=True)
            _record_outcomes(_held_outcomes(manifest, held_station, str(held_product), ids, fact_ids, held_interval))
            served.extend(coverage)
            all_issues.extend(
                issue
                for issue in manifest.issues
                if _issue_in_scope(
                    issue,
                    held_station,
                    str(held_product),
                    ids,
                    interval=held_interval,
                    outcomes=manifest.outcomes,
                    resolved_scope=held_scope,
                    facts_ids=fact_ids,
                )
            )
            if receipts is ReceiptMode.INCLUDE:
                receipt_entries.append(encode_store_excerpt(held_read))

        group_index = group_for_pair[(station, product)]
        group = groups[group_index]
        if group_index not in acquired:
            group_series_ids = {key for item in group for key in item.scope.series_ids}
            group_scope = pair_scope.model_copy(
                update={
                    "station_ids": tuple(dict.fromkeys(item.station for item in group)),
                    "product_ids": tuple(dict.fromkeys(str(item.product) for item in group)),
                    "series_ids": tuple(key for key in scope.series_ids if key in group_series_ids),
                }
            )
            try:
                needs = tuple(
                    ConsumerNeed(
                        station=item.station,
                        product=item.product,
                        scope=item.scope,
                        known_series=item.series,
                        interval=item.interval,
                        window=item.window,
                        fetch_window=cast("FetchWindow", item.fetch_window),
                        rendered=item.rendered,
                    )
                    for item in group
                )
                wrapped_service_transports = (
                    {sid: _SourceResponseTransport(tr) for sid, tr in service_transports.items()}
                    if service_transports is not None
                    else None
                )
                source_transport = _SourceResponseTransport(resolved_transport)
                if execute_planned_acquisition is _REAL_EXECUTE_PLANNED_ACQUISITION:
                    acquisition_result = execute_planned_acquisition(
                        provider.request_planner,
                        needs,
                        config,
                        source_transport,
                        retain_bytes=True,
                        service_policies=service_policies,
                        service_transports=wrapped_service_transports,
                        default_service_id=default_service_id,
                        coordinator=coordinator,
                        wait_budget=wait_budget,
                        account_keys=account_keys,
                        cancel_event=cancel_event,
                    )
                else:
                    extra_kwargs: dict[str, object] = {}
                    if service_policies is not None:
                        extra_kwargs["service_policies"] = service_policies
                    if wrapped_service_transports is not None:
                        extra_kwargs["service_transports"] = wrapped_service_transports
                    if default_service_id is not None:
                        extra_kwargs["default_service_id"] = default_service_id
                    if coordinator is not None:
                        extra_kwargs["coordinator"] = coordinator
                    if wait_budget is not None:
                        extra_kwargs["wait_budget"] = wait_budget
                    if account_keys is not None:
                        extra_kwargs["account_keys"] = account_keys
                    if cancel_event is not None:
                        extra_kwargs["cancel_event"] = cancel_event
                    acquisition_result = execute_planned_acquisition(
                        provider.request_planner,
                        needs,
                        config,
                        source_transport,
                        **extra_kwargs,
                    )
                acquired[group_index] = _acquire_group(
                    acquisition_result,
                    group,
                    retain_bytes=receipts is ReceiptMode.INCLUDE,
                    group_scope=group_scope,
                )
                del acquisition_result
            except (TransportFailure, CredentialExchangeError) as failure:
                acquired[group_index] = failure
        result = acquired[group_index]
        if isinstance(result, (TransportFailure, CredentialExchangeError)):
            failure = result
            issue = _source_failure_issue(request.provider_id, station, product, failure, credential_names)
            issue = issue.model_copy(
                update={"details": {**(issue.details or {}), "inventory_scope": pair_scope.model_dump(mode="json")}}
            )
            all_issues.append(issue)
            retain_held_successes()
            known_members = {
                key
                for snapshot in (*request.inventories, *(manifest.inventories if manifest is not None else ()))
                for key in snapshot.members
            }
            targets = tuple(
                item for item in pair_series if pair_scope.matches(item) and item.series_id in known_members
            )
            _record_definitions(targets, fresh=True)
            for target in targets or (None,):
                outcome = RetrievalOutcome(
                    outcome_id=stable_id(
                        "failure",
                        str(request.provider_id),
                        station,
                        str(product),
                        window.model_dump_json(),
                        str(len(fresh_outcomes)),
                        provenance.requested_at.isoformat() if provenance.requested_at else None,
                    ),
                    series_id=target.series_id if target else None,
                    station_id=station,
                    product_id=str(product),
                    window=window,
                    status=OutcomeStatus.FAILED,
                    reason=issue.message,
                )
                _record_outcome(outcome, fresh=True)
            continue
        group_state = result
        if not group_state.group_recorded:
            group_state.group_recorded = True
            fetched = group_state.acquisition
            if isinstance(fetched, SourceAcquisition) and fetched.calls:
                group_station_products = tuple((item.station, str(item.product)) for item in group)
                call_pairs_by_id = dict(fetched.call_station_products)
                # These origins support this acquired inventory. Give the existing
                # evidence records content identities so compaction can retain their
                # dependencies without storing unlimited anonymous call history.
                auxiliary_calls = tuple(
                    {
                        **(record := _origin_call(origin)),
                        "prerequisite_acquisition_ids": origin.prerequisite_acquisition_ids,
                        "call_id": origin.acquisition_id
                        or stable_id(
                            "source-call-origin",
                            tuple(snapshot.snapshot_id for snapshot in fetched.inventories)
                            or tuple(outcome.outcome_id for outcome in fetched.outcomes)
                            or group_state.payload_acquisition_ids,
                            json.dumps(encode_source_call(record), sort_keys=True),
                        ),
                        "station_products": (
                            tuple((st, str(pr)) for st, pr in call_pairs_by_id.get(origin.acquisition_id or "", ()))
                            or group_station_products
                        ),
                    }
                    for origin in fetched.calls
                )
                references = tuple(
                    str(call["call_id"])
                    for call, origin in zip(auxiliary_calls, fetched.calls, strict=True)
                    if origin.acquisition_id is None
                )
                bound_outcomes, bound_inventories, bound_issues = _bind_acquisition_evidence(
                    fetched.outcomes, fetched.inventories, fetched.issues, references
                )
                fetched = replace(fetched, outcomes=bound_outcomes, inventories=bound_inventories, issues=bound_issues)
                group_state.acquisition = fetched
                group_state.fetched_index = _index_source_acquisition(fetched)
                non_payload_calls.extend(auxiliary_calls)
            fetched_issue_start = len(all_issues)
            all_issues.extend(
                issue.model_copy(
                    update={
                        "details": {
                            **(issue.details or {}),
                            "inventory_scope": _acquisition_issue_scope(
                                issue, fetched, group, group_state.group_scope
                            ).model_dump(mode="json"),
                        }
                    }
                )
                if issue.code in {"source.inventory_unresolved", "source.request_failed"}
                else issue
                for issue in fetched.issues
            )
            group_state.fetched_issue_indices.extend(range(fetched_issue_start, len(all_issues)))
            if isinstance(fetched, SourceAcquisition):
                _record_definitions(fetched.series, fresh=True)
                for sid, items in group_state.fetched_index.failure_outcomes_by_series_id.items():
                    group_state.group_failure_outcomes_by_series_id.setdefault(sid, []).extend(items)
                for item in fetched.outcomes:
                    if item.series_id is None and item.status in (
                        OutcomeStatus.FAILED,
                        OutcomeStatus.UNSUPPORTED,
                        OutcomeStatus.UNRESOLVED,
                    ):
                        group_state.group_unidentified_failure_outcomes.append(item)
                deferred_ids = {
                    snapshot.snapshot_id
                    for snapshot in fetched.inventories
                    if snapshot.window is not None and snapshot.completeness is InventoryCompleteness.COMPLETE
                }
                if deferred_ids:
                    changed = True
                    while changed:
                        changed = False
                        for snapshot in fetched.inventories:
                            if snapshot.snapshot_id in deferred_ids:
                                continue
                            if any(
                                reference.removeprefix("source-inventory:") in deferred_ids
                                for reference in snapshot.evidence
                                if reference.startswith("source-inventory:")
                            ):
                                deferred_ids.add(snapshot.snapshot_id)
                                changed = True
                immediate_fetched_inventories: list[InventorySnapshot] = []
                for snapshot in fetched.inventories:
                    is_pair_scoped = len(snapshot.scope.station_ids) == 1 and len(snapshot.scope.product_ids) == 1
                    pair_key = (
                        (snapshot.scope.station_ids[0], snapshot.scope.product_ids[0]) if is_pair_scoped else None
                    )
                    if snapshot.snapshot_id in deferred_ids:
                        if (
                            pair_key is not None
                            and snapshot.window is not None
                            and snapshot.completeness is InventoryCompleteness.COMPLETE
                            and not any(
                                reference.removeprefix("source-inventory:") in deferred_ids
                                for reference in snapshot.evidence
                                if reference.startswith("source-inventory:")
                            )
                        ):
                            group_state.deferred_pair_inventories.setdefault(pair_key, []).append(snapshot)
                        else:
                            group_state.deferred_global_inventories.append(snapshot)
                    else:
                        immediate_fetched_inventories.append(snapshot)
                        if pair_key is not None:
                            group_state.immediate_pair_inventories.setdefault(pair_key, []).append(snapshot)
                        else:
                            group_state.immediate_global_inventories.append(snapshot)
                _record_inventories(immediate_fetched_inventories, fresh=True)
                group_state.recorded_inventory_ids.update(item.snapshot_id for item in immediate_fetched_inventories)
                _record_outcomes(group_state.fetched_index.non_empty_outcomes, fresh=True)
        fetched = group_state.acquisition
        f_idx = group_state.fetched_index
        acquisition_outcome_start = len(fresh_outcomes)
        if isinstance(fetched, SourceAcquisition):
            # Transaction-level failures are known before any individual page is
            # assembled. Restore held concrete successes first, so later partial
            # page rows cannot overlap them. Inventory-only unknown failures do
            # not override independently successful concrete requests.
            for failed_outcome in f_idx.failed_outcomes_by_pair.get((station, str(product)), ()):
                requested_failure_axis = interval_envelope(interval, failed_outcome.window.axis)
                failed_start = max(requested_failure_axis.start, failed_outcome.window.start)
                failed_end = min(requested_failure_axis.end, failed_outcome.window.end)
                if failed_start <= failed_end:
                    retain_held_successes(
                        (failed_outcome.series_id,) if failed_outcome.series_id is not None else (),
                        held_interval=RequestedInterval(failed_start, failed_end, axis=failed_outcome.window.axis),
                        failed_facts=failed_outcome.facts_ids if failed_outcome.series_id is not None else (),
                    )
            # A fully exhausted source transaction can establish an empty answer
            # for a known concrete member even when no page contains its rows.
            for original in f_idx.empty_outcomes_by_pair.get((station, str(product)), ()):
                definition = f_idx.series_by_id[cast("str", original.series_id)]
                established = {fact.facts_id: fact for fact in definition.facts}
                matching_facts = tuple(
                    key
                    for key in original.facts_ids
                    if pair_scope.matches_facts(established[key]) and admission(established[key]).status == "supported"
                )
                if not pair_scope.matches(definition) or not matching_facts:
                    continue
                physical = _requested_interval(
                    request.window,
                    None,
                    facts=tuple(established[key] for key in matching_facts),
                )
                start, end = (
                    (original.window.start, original.window.end)
                    if original.window.axis is TimeAxis.UTC
                    else (max(physical.start, original.window.start), min(physical.end, original.window.end))
                )
                if start > end:
                    continue
                empty_outcome = original.model_copy(
                    update={
                        "window": SeriesWindow(start=start, end=end, axis=original.window.axis),
                        "facts_ids": matching_facts,
                        "outcome_id": stable_id(
                            original.outcome_id, start.isoformat(), end.isoformat(), *matching_facts
                        ),
                    }
                )
                _record_outcome(empty_outcome, fresh=True)
                empty_coverage = CoverageInterval(
                    definition.series_id,
                    RequestedInterval(start, end, axis=original.window.axis),
                    empty_outcome.retrieved_at,
                    empty_outcome.outcome_id,
                    matching_facts,
                )
                if cache == "bypass":
                    bypass_pending.append(
                        _BypassContribution(
                            coverage=empty_coverage,
                            has_rows=False,
                            replaced_facts_ids=matching_facts,
                        )
                    )
                else:
                    pending.append(
                        SuccessfulReplacement(
                            empty_coverage,
                            pl.DataFrame(schema=RowsSchema.polars_schema),
                            replaced_facts_ids=matching_facts,
                        )
                    )
            pair_failed_requests = (
                fetched.failed_requests
                if len(group) == 1
                else f_idx.failed_requests_by_pair.get((station, str(product)), ())
            )
            for event in pair_failed_requests:
                target = event.series
                call_identity = event.call_id or event.event_id
                response = event.failure.response if isinstance(event.failure, TransportFailure) else None
                attempt_traces = event.failure.attempt_traces if isinstance(event.failure, TransportFailure) else ()
                if attempt_traces:
                    call_ids = tuple(attempt.attempt_id for attempt in attempt_traces)
                else:
                    call_ids = (call_identity,)
                if call_identity not in group_state.recorded_failed_call_ids:
                    group_state.recorded_failed_call_ids.add(call_identity)
                    matching_failed = tuple(
                        item for item in fetched.failed_requests if (item.call_id or item.event_id) == call_identity
                    )
                    call_station_products = tuple(
                        dict.fromkeys((item.series.station_id, item.series.product_id) for item in matching_failed)
                    )
                    call_series_ids = tuple(
                        dict.fromkeys(
                            item.series.series_id for item in matching_failed if item.series.series_id is not None
                        )
                    )
                    call = {
                        "call_id": call_identity,
                        "prerequisite_acquisition_ids": event.prerequisite_acquisition_ids,
                        **(
                            {
                                "station_id": target.station_id,
                                "product_id": target.product_id,
                                "series_id": target.series_id,
                            }
                            if len(matching_failed) == 1
                            else {}
                        ),
                        "station_products": call_station_products,
                        "series_ids": call_series_ids,
                        "url": event.request.url,
                        "request_parameters": dict(event.request.params or {}),
                        "status_code": event.failure.status_code,
                        "retrieved_at": _origin_value(UnknownOriginFact()),
                        "content_type": _origin_value(UnknownOriginFact()),
                        "window": event.window.model_dump(mode="json"),
                        "failure_reason": event.failure.reason.value,
                        "attempts": event.failure.attempts,
                        "response_meaning": event.meaning.value,
                    }
                    if response is not None:
                        call.update(
                            url=response.url,
                            request_parameters=dict(response.request_parameters),
                            retrieved_at=response.retrieved_at,
                            content_type=response.content_type or _origin_value(UnknownOriginFact()),
                        )
                        failed_calls.extend(
                            {**_secret_call(item), "acquisition_id": call_identity}
                            for item in response.prerequisite_calls
                        )
                    if attempt_traces:
                        failed_calls.extend(
                            {
                                **call,
                                **_attempt_call(attempt),
                                "acquisition_id": call_identity,
                                "acquisition_failure_reason": event.failure.reason.value,
                                "attempt": index,
                                "response_meaning": (
                                    event.meaning.value
                                    if index == len(attempt_traces)
                                    else SourceResponseMeaning.UNSPECIFIED.value
                                ),
                            }
                            for index, attempt in enumerate(attempt_traces, 1)
                        )
                    else:
                        failed_calls.append(call)
                requested_failure_axis = interval_envelope(interval, event.window.axis)
                overlap_start = max(requested_failure_axis.start, event.window.start)
                overlap_end = min(requested_failure_axis.end, event.window.end)
                outside = overlap_start > overlap_end
                if (
                    outside
                    and event.meaning is SourceResponseMeaning.NO_OBSERVATIONS
                    and isinstance(event.failure, TransportFailure)
                    and event.failure.reason is TransportFailureReason.HTTP_STATUS
                    and event.failure.status_code == 404
                ):
                    continue
                if isinstance(target, SourceSeries):
                    _record_definitions((target,), fresh=True)
                failed_window = (
                    event.window
                    if outside
                    else SeriesWindow(start=overlap_start, end=overlap_end, axis=event.window.axis)
                )
                if not outside:
                    retain_held_successes(
                        (target.series_id,) if target.series_id is not None else (),
                        held_interval=RequestedInterval(overlap_start, overlap_end, axis=event.window.axis),
                    )
                issue = _source_failure_issue(
                    request.provider_id,
                    target.station_id,
                    ProductId(target.product_id),
                    event.failure,
                    credential_names,
                )
                issue = issue.model_copy(
                    update={
                        "details": {
                            **(issue.details or {}),
                            "series_id": target.series_id,
                            "variant": target.variant,
                            "window": event.window.model_dump(mode="json"),
                            "outcome_id": event.event_id,
                            "inventory_scope": pair_scope.model_dump(mode="json"),
                        },
                        "message": issue.message
                        + (f" Source variant: {target.variant}." if target.variant is not None else "")
                        + f" Source interval: {event.window.start.isoformat()}..{event.window.end.isoformat()}.",
                    }
                )
                all_issues.append(issue)
                outcome = RetrievalOutcome(
                    outcome_id=event.event_id,
                    series_id=target.series_id,
                    station_id=target.station_id,
                    product_id=target.product_id,
                    window=failed_window,
                    status=OutcomeStatus.FAILED,
                    reason=issue.message,
                    calls=call_ids,
                )
                _record_outcome(outcome, fresh=True)
                if outcome.series_id is not None:
                    group_state.group_failure_outcomes_by_series_id.setdefault(outcome.series_id, []).append(outcome)
                else:
                    group_state.group_unidentified_failure_outcomes.append(outcome)
        has_pair_payload = (station, product) in group_state.pairs_with_payloads
        has_pair_evidence = isinstance(fetched, SourceAcquisition) and ((station, str(product)) in f_idx.evidence_pairs)
        if not has_pair_payload and not has_pair_evidence:
            reason = "Source acquisition returned no response; successful coverage is not established"
            outcome = RetrievalOutcome(
                outcome_id=stable_id(
                    "no-response", station, str(product), window.model_dump_json(), str(provenance.requested_at)
                ),
                series_id=None,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.UNRESOLVED,
                reason=reason,
            )
            _record_outcome(outcome, fresh=True)
            group_state.group_unidentified_failure_outcomes.append(outcome)
            all_issues.append(
                Issue(
                    severity="warning",
                    code="source.inventory_unresolved",
                    message=reason,
                    details={"station_id": station, "product_id": str(product)},
                    provider_id=request.provider_id,
                )
            )
        transaction_parsed: list[ParsedSeries] = []
        parsed_payloads: list[tuple[int, ParsedSeries]] = []
        for received_index in group_state.slot_indices_by_pair.get((station, product), ()):
            received = group_state.payload_slots[received_index]
            if received is None:
                continue
            slot_shared = group_state.slot_is_shared[received_index]
            multi_pair_group = len(group) > 1
            payload = _effective_pair_payload(received, plan, shared=slot_shared, multi_pair_group=multi_pair_group)
            # Pair-local parsing must not multiply the acquired bytes or call evidence.
            # Identity is the acquisition and payload position, never URL/content equality.
            payload_key = (group_index, received_index)
            if payload_key not in payload_indices:
                payload_indices[payload_key] = len(payload_provenance)
                payload_provenance.append(_PayloadProvenance.from_payload(received))
                source_series_by_payload.append(())
                if receipts is ReceiptMode.INCLUDE:
                    receipt_entries.append(
                        ReceiptEntry(received.content, received.origin, ReceiptAuthorship.PUBLISHER_PAYLOAD)
                    )
            payload_index = payload_indices[payload_key]
            acq_id = payload.acquisition_id
            acq_axis = payload.acquisition_axis
            fw_start = datetime.fromisoformat(payload.fetch_window.start.isoformat())
            fw_end = datetime.fromisoformat(payload.fetch_window.end.isoformat())
            effective_context = InterpretationContext.from_payload(payload)
            reused_parsed: ParsedSeries | None = None
            slot_interpretations = group_state.interpretation_slots[received_index]
            interp_bucket = slot_interpretations.get(effective_context.station_products)
            if interp_bucket:
                for interp_index, entry in enumerate(interp_bucket):
                    if entry.context == effective_context:
                        reused_parsed = interp_bucket.pop(interp_index).parsed
                        if not interp_bucket:
                            slot_interpretations.pop(effective_context.station_products, None)
                        break
            slot_pending = group_state.pending_plans[received_index]
            slot_pending.pop((station, product), None)
            if reused_parsed is not None:
                parsed = reused_parsed
            elif isinstance(provider, SharedParseProvider):
                used_sibling_indices: dict[tuple[tuple[str, ProductId], ...], set[int]] = {}
                unparsed_pairs: dict[tuple[str, ProductId], Payload] = {(station, product): payload}
                for sibling_key, sibling_plan in slot_pending.items():
                    sibling_payload = _effective_pair_payload(
                        received, sibling_plan, shared=slot_shared, multi_pair_group=multi_pair_group
                    )
                    sibling_context = InterpretationContext.from_payload(sibling_payload)
                    sibling_bucket = slot_interpretations.get(sibling_context.station_products, ())
                    used = used_sibling_indices.setdefault(sibling_context.station_products, set())
                    matched_idx = next(
                        (
                            idx
                            for idx, existing in enumerate(sibling_bucket)
                            if idx not in used and existing.context == sibling_context
                        ),
                        None,
                    )
                    if matched_idx is not None:
                        used.add(matched_idx)
                    else:
                        unparsed_pairs[sibling_key] = sibling_payload
                if len(unparsed_pairs) >= 2:
                    grouped_parsed = provider.parse_group(received, MappingProxyType(unparsed_pairs), config)
                    if not isinstance(grouped_parsed, Mapping):
                        raise FatalContractError("Provider parse_group must return a mapping")
                    if set(grouped_parsed.keys()) != set(unparsed_pairs.keys()):
                        raise FatalContractError("Provider parse_group keys must match its requested pair payloads")
                    for pair_parsed in grouped_parsed.values():
                        if not isinstance(pair_parsed, ParsedSeries):
                            raise FatalContractError("Provider parse_group values must be ParsedSeries")
                    for pair_key, pair_parsed in grouped_parsed.items():
                        if pair_key != (station, product):
                            interp_entry = InterpretedPayload.from_payload(unparsed_pairs[pair_key], pair_parsed)
                            slot_interpretations.setdefault(interp_entry.context.station_products, []).append(
                                interp_entry
                            )
                    parsed = grouped_parsed[(station, product)]
                else:
                    parsed = provider.parse(payload, config)
                if receipts is ReceiptMode.OMIT and _all_plans_interpreted(
                    received, slot_pending, slot_interpretations, shared=slot_shared, multi_pair_group=multi_pair_group
                ):
                    group_state.payload_slots[received_index] = replace(received, content=b"")
            else:
                parsed = provider.parse(payload, config)
            group_state.remaining_consumers[received_index] -= 1
            if group_state.remaining_consumers[received_index] == 0:
                group_state.payload_slots[received_index] = None
                group_state.interpretation_slots[received_index].clear()
                group_state.pending_plans[received_index].clear()
            del payload, received, effective_context, reused_parsed, slot_interpretations, slot_pending
            if not isinstance(parsed, ParsedSeries):
                raise FatalContractError("Provider parse must return ParsedSeries")
            _validate_parsed_series(parsed)
            # The shared engine knows which immutable payload was parsed even
            # when a provider supplies no separate source-call identifier.
            bound_outcomes, bound_inventories, bound_issues = _bind_acquisition_evidence(
                parsed.outcomes, parsed.inventories, parsed.issues, (acq_id,)
            )
            parsed = replace(parsed, outcomes=bound_outcomes, inventories=bound_inventories, issues=bound_issues)
            validate_native_rows(parsed.rows, config.products, series=parsed.series)
            validate_bundle_for_result(parsed.annotations, parsed.rows, parsed.series)
            # A source response may include revised rows owned by another partition.
            # Apply acquisition bounds before combining snapshots; retain duplicates
            # inside the owned interval and leave receipt bytes unchanged.
            owned_expr = axis_time_expression(acq_axis).is_between(fw_start, fw_end, closed="both")
            owned_rows, owned_ann = filter_native_with_annotations_by_expr(parsed.rows, parsed.annotations, owned_expr)
            parsed = replace(parsed, rows=owned_rows, annotations=owned_ann)
            transaction_parsed.append(parsed)
            parsed_payloads.append((payload_index, parsed))
        # Resolve held fallback for the entire acquisition before admitting fresh
        # rows. A late incomplete page has the same effect as an early one.
        for _, parsed in parsed_payloads:
            for failed_outcome in parsed.outcomes:
                if not _observation_failure(failed_outcome) or (
                    failed_outcome.station_id,
                    failed_outcome.product_id,
                ) != (station, str(product)):
                    continue
                requested_failure_axis = interval_envelope(interval, failed_outcome.window.axis)
                failed_start = max(requested_failure_axis.start, failed_outcome.window.start)
                failed_end = min(requested_failure_axis.end, failed_outcome.window.end)
                if failed_start <= failed_end:
                    retain_held_successes(
                        (failed_outcome.series_id,) if failed_outcome.series_id is not None else (),
                        held_interval=RequestedInterval(failed_start, failed_end, axis=failed_outcome.window.axis),
                        failed_facts=failed_outcome.facts_ids if failed_outcome.series_id is not None else (),
                    )
        parsed_failure_outcomes_by_series_id: dict[str, list[RetrievalOutcome]] = {}
        for _, parsed in parsed_payloads:
            for item in parsed.outcomes:
                if item.status in (
                    OutcomeStatus.FAILED,
                    OutcomeStatus.UNSUPPORTED,
                    OutcomeStatus.UNRESOLVED,
                ):
                    if item.series_id is not None:
                        parsed_failure_outcomes_by_series_id.setdefault(item.series_id, []).append(item)
                        group_state.group_failure_outcomes_by_series_id.setdefault(item.series_id, []).append(item)
                    else:
                        group_state.group_unidentified_failure_outcomes.append(item)
        finalized_pair_fetched_inventories: list[InventorySnapshot] = []
        if isinstance(fetched, SourceAcquisition):
            deferred_for_pair = group_state.deferred_pair_inventories.pop((station, str(product)), ())
            for original_fetched_snapshot in deferred_for_pair:
                finalized_pair_fetched_inventories.append(
                    _finalize_fetched_windowed_inventory(
                        original_fetched_snapshot,
                        group_state.group_failure_outcomes_by_series_id,
                        group_state.group_unidentified_failure_outcomes,
                        group_state.remapped_fetched_inventory_ids,
                    )
                )
            _record_inventories(finalized_pair_fetched_inventories, fresh=True)
            group_state.recorded_inventory_ids.update(item.snapshot_id for item in finalized_pair_fetched_inventories)
        pair_admitted_parsed_inventories: list[InventorySnapshot] = []
        for payload_index, parsed in parsed_payloads:
            parsed_outcome_start = len(fresh_outcomes)
            source_series_by_payload[payload_index] = tuple(
                dict.fromkeys((*source_series_by_payload[payload_index], *(item.series_id for item in parsed.series)))
            )
            _record_definitions(parsed.series, fresh=True)
            acquired_facts = {item.series_id: tuple(fact.facts_id for fact in item.facts) for item in parsed.series}
            acquired_snapshots = []
            for original_snapshot in parsed.inventories:
                combined_member_failures = {
                    member_id: (
                        *f_idx.failure_outcomes_by_series_id.get(member_id, ()),
                        *parsed_failure_outcomes_by_series_id.get(member_id, ()),
                    )
                    for member_id in original_snapshot.members
                }
                if _snapshot_has_overlapping_failure(original_snapshot, combined_member_failures):
                    original_snapshot = original_snapshot.model_copy(
                        update={
                            "completeness": InventoryCompleteness.INCOMPLETE,
                            "reason": "The source transaction has failed, unsupported or unresolved outcomes",
                        }
                    )
                snapshot = original_snapshot.model_copy(
                    update={
                        "member_facts": tuple(
                            (key, dict(original_snapshot.member_facts).get(key, acquired_facts[key]))
                            for key in original_snapshot.members
                            if key in acquired_facts
                        ),
                    }
                )
                acquired_snapshots.append(
                    snapshot.model_copy(
                        update={
                            "snapshot_id": stable_id(
                                original_snapshot.snapshot_id, snapshot.model_dump_json(exclude={"snapshot_id"})
                            ),
                        }
                    )
                )
            admitted_outcome_ids: dict[str, str] = {}
            native, native_ann = _clip_native_with_annotations(
                parsed.rows, parsed.annotations, parsed.series, request.window, preparation=request_prep
            )
            selected_ids = {item.series_id for item in parsed.series if pair_scope.matches(item)}
            selected_facts = {
                fact.facts_id for item in parsed.series for fact in item.facts if pair_scope.matches_facts(fact)
            }
            scope_expr = pl.col("series_id").is_in(selected_ids) & pl.col("facts_id").is_in(selected_facts)
            native, native_ann = filter_native_with_annotations_by_expr(
                native, native_ann, scope_expr, allowed_series_ids=selected_ids
            )
            # Coverage/outcome evidence describes the current source page even
            # when reuse serves held values instead of overlapping partial rows.
            if any(item.window.axis is TimeAxis.UTC for item in parsed.outcomes):
                if cache == "bypass":
                    coverage_native = parsed.rows.filter(scope_expr.fill_null(False))
                    coverage_ann = AnnotationBundle.empty()
                else:
                    coverage_native, coverage_ann = filter_native_with_annotations_by_expr(
                        parsed.rows, parsed.annotations, scope_expr, allowed_series_ids=selected_ids
                    )
            else:
                coverage_native, coverage_ann = native, native_ann
            failures = (
                *(fetched.outcomes if isinstance(fetched, SourceAcquisition) else ()),
                *(item for result in transaction_parsed for item in result.outcomes),
                *fresh_outcomes[acquisition_outcome_start:],
            )
            native, native_ann = _exclude_failed_rows_with_annotations(native, native_ann, parsed.series, failures)
            positive_parsed_ids = {
                item.series_id
                for item in parsed.outcomes
                if item.series_id is not None and item.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
            } | set(native["series_id"].unique().to_list())
            # A prerequisite payload (e.g. a series lookup) can identify a series and publish
            # a series-scope annotation for it while carrying no outcome of its own; the child
            # payload that fetches observations owns that outcome. Keep such a payload's own
            # published series annotations instead of discarding them for lacking an outcome
            # this payload never claims to have -- but still drop them when this same payload
            # does claim a negative outcome (failed, unsupported, unresolved or no_match) for
            # that series, since a bad outcome is exactly what the per-payload gate exists to
            # exclude.
            unresolved_ids = {
                item.series_id
                for item in parsed.outcomes
                if item.series_id is not None and item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
            }
            self_published_ids = (
                {item.series_id for item in parsed.series}
                & {sid for table in native_ann.series_tables.values() for sid in table.rows["series_id"].to_list()}
            ) - unresolved_ids
            native_ann = _narrow_series_tables(native_ann, selected_ids & (positive_parsed_ids | self_published_ids))
            result_parts.append((native, native_ann))
            identity_scope = pair_scope.model_copy(update={"predicates": ()})
            requested_ids = {item.series_id for item in parsed.series if identity_scope.matches(item)}
            for original in parsed.outcomes:
                # Failure facts describe the source limitation, not admitted observations.
                # Keep that context without relaxing physical filtering of successful rows.
                failed = original.status in (
                    OutcomeStatus.FAILED,
                    OutcomeStatus.UNSUPPORTED,
                    OutcomeStatus.UNRESOLVED,
                )
                eligible_ids = requested_ids if failed else selected_ids
                if original.series_id is not None and original.series_id not in eligible_ids:
                    continue
                matching_outcome_facts = (
                    original.facts_ids if failed else tuple(key for key in original.facts_ids if key in selected_facts)
                )
                if original.facts_ids and not matching_outcome_facts:
                    continue
                physical = (
                    _requested_interval(
                        request.window,
                        None,
                        facts=tuple(
                            fact
                            for definition in parsed.series
                            if definition.series_id == original.series_id
                            for fact in definition.facts
                            if fact.facts_id in matching_outcome_facts
                        ),
                    )
                    if original.series_id is not None
                    else interval
                )
                overlap_start = (
                    original.window.start
                    if original.window.axis is TimeAxis.UTC
                    else max(physical.start, original.window.start)
                )
                overlap_end = (
                    original.window.end
                    if original.window.axis is TimeAxis.UTC
                    else min(physical.end, original.window.end)
                )
                if overlap_start > overlap_end:
                    continue
                observed_window = SeriesWindow(start=overlap_start, end=overlap_end, axis=original.window.axis)
                observed_interval = RequestedInterval(overlap_start, overlap_end, axis=original.window.axis)
                if original.window.axis is TimeAxis.UTC and original.status in (
                    OutcomeStatus.SUCCESS,
                    OutcomeStatus.EMPTY,
                ):
                    candidate = coverage_native.filter(
                        (pl.col("series_id") == original.series_id) & pl.col("facts_id").is_in(original.facts_ids)
                    )
                    if candidate.select(axis_time_expression(TimeAxis.UTC).is_null().any()).item():
                        raise FatalContractError("UTC acquisition rows require published fixed offsets")
                updates: dict[str, object] = {
                    "window": observed_window,
                    "outcome_id": stable_id(
                        original.outcome_id, observed_window.model_dump_json(), *matching_outcome_facts
                    ),
                    "facts_ids": matching_outcome_facts,
                }
                track_keys = original.coverage == "observations"
                if cache == "bypass":
                    has_concrete = False
                    obs_keys: tuple[tuple[str, datetime, str], ...] = ()
                    concrete_expr: pl.Expr | None = None
                    if original.series_id and not coverage_native.is_empty():
                        concrete_expr = (
                            (pl.col("series_id") == original.series_id)
                            & pl.col("facts_id").is_in(original.facts_ids)
                            & axis_time_expression(original.window.axis).is_between(
                                overlap_start, overlap_end, closed="both"
                            )
                        )
                        row_mask = coverage_native.select(concrete_expr.alias("_k"))["_k"]
                        has_concrete = bool(row_mask.any())
                        if track_keys and has_concrete:
                            obs_keys = tuple(
                                dict.fromkeys(
                                    coverage_native.filter(row_mask).select("facts_id", "time", "time_zone").iter_rows()
                                )
                            )
                    if original.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                        updates["status"] = OutcomeStatus.SUCCESS if has_concrete else OutcomeStatus.EMPTY
                    if track_keys:
                        updates["observation_keys"] = obs_keys
                    outcome = original.model_copy(update=updates)
                    admitted_outcome_ids[original.outcome_id] = outcome.outcome_id
                    _record_outcome(outcome, fresh=True)
                    if outcome.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                        assert outcome.series_id is not None
                        bypass_pending.append(
                            _BypassContribution(
                                coverage=CoverageInterval(
                                    outcome.series_id,
                                    observed_interval,
                                    outcome.retrieved_at,
                                    outcome.outcome_id,
                                    outcome.facts_ids,
                                ),
                                has_rows=has_concrete,
                                observation_keys=obs_keys,
                                source_rows=coverage_native if has_concrete else None,
                                source_filter=concrete_expr if has_concrete else None,
                                replaced_facts_ids=outcome.facts_ids,
                            )
                        )
                else:
                    if original.series_id:
                        concrete_expr = (
                            (pl.col("series_id") == original.series_id)
                            & pl.col("facts_id").is_in(original.facts_ids)
                            & axis_time_expression(original.window.axis).is_between(
                                overlap_start, overlap_end, closed="both"
                            )
                        )
                        concrete, concrete_ann = filter_native_with_annotations_by_expr(
                            coverage_native,
                            coverage_ann,
                            concrete_expr,
                            allowed_series_ids={original.series_id},
                        )
                    else:
                        concrete = pl.DataFrame(schema=RowsSchema.polars_schema)
                        concrete_ann = AnnotationBundle.empty()
                    if original.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                        updates["status"] = OutcomeStatus.EMPTY if concrete.is_empty() else OutcomeStatus.SUCCESS
                    if track_keys:
                        updates["observation_keys"] = tuple(
                            dict.fromkeys(concrete.select("facts_id", "time", "time_zone").iter_rows())
                        )
                    outcome = original.model_copy(update=updates)
                    admitted_outcome_ids[original.outcome_id] = outcome.outcome_id
                    _record_outcome(outcome, fresh=True)
                    if outcome.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                        assert outcome.series_id is not None
                        pending.append(
                            SuccessfulReplacement(
                                CoverageInterval(
                                    outcome.series_id,
                                    observed_interval,
                                    outcome.retrieved_at,
                                    outcome.outcome_id,
                                    outcome.facts_ids,
                                ),
                                concrete,
                                annotations=concrete_ann,
                                replaced_facts_ids=outcome.facts_ids,
                            )
                        )
            admitted_snapshots = []
            admitted_snapshot_ids = {}
            # Unadmitted source evidence can still justify an inventory. Keep it
            # separate from active outcomes and from successful row coverage.
            unadmitted_outcome_ids.update(
                item.outcome_id for item in parsed.outcomes if item.outcome_id not in admitted_outcome_ids
            )
            inventory_outcome_ids = {
                reference.removeprefix("retrieval-outcome:")
                for snapshot in acquired_snapshots
                for reference in snapshot.evidence
                if reference.startswith("retrieval-outcome:")
            }
            supporting_outcomes.extend(
                item
                for item in parsed.outcomes
                if item.outcome_id not in admitted_outcome_ids and item.outcome_id in inventory_outcome_ids
            )
            for original_snapshot, snapshot in zip(parsed.inventories, acquired_snapshots, strict=True):
                evidence = tuple(
                    "retrieval-outcome:"
                    + admitted_outcome_ids.get(
                        reference.removeprefix("retrieval-outcome:"), reference.removeprefix("retrieval-outcome:")
                    )
                    if reference.startswith("retrieval-outcome:")
                    else reference
                    for reference in snapshot.evidence
                )
                snapshot_id = stable_id(snapshot.snapshot_id, *evidence)
                admitted_snapshot_ids[original_snapshot.snapshot_id] = snapshot_id
                admitted_snapshot_ids[snapshot.snapshot_id] = snapshot_id
                admitted_snapshots.append(
                    snapshot.model_copy(update={"snapshot_id": snapshot_id, "evidence": evidence})
                )
            snapshot_id_map = {**group_state.remapped_fetched_inventory_ids, **admitted_snapshot_ids}
            admitted_snapshots = [
                snapshot.model_copy(
                    update={
                        "evidence": tuple(
                            "source-inventory:"
                            + snapshot_id_map.get(
                                reference.removeprefix("source-inventory:"), reference.removeprefix("source-inventory:")
                            )
                            if reference.startswith("source-inventory:")
                            else reference
                            for reference in snapshot.evidence
                        )
                    }
                )
                for snapshot in admitted_snapshots
            ]
            _record_inventories(admitted_snapshots, fresh=True)
            pair_admitted_parsed_inventories.extend(admitted_snapshots)
            group_state.recorded_inventory_ids.update(item.snapshot_id for item in admitted_snapshots)
            admitted_issues = tuple(
                _remap_issue_evidence(issue, admitted_outcome_ids, snapshot_id_map) for issue in parsed.issues
            )
            parsed_issue_start = len(all_issues)
            all_issues.extend(admitted_issues)
            if group_state.deferred_global_inventories or group_state.deferred_pair_inventories:
                group_state.parsed_issue_indices.extend(range(parsed_issue_start, len(all_issues)))
            if len(fresh_outcomes) > parsed_outcome_start:
                for issue in admitted_issues:
                    if (issue.details or {}).get("outcome_id") is None:
                        issue_acquisitions[id(issue)] = tuple(
                            dict.fromkeys(
                                (
                                    *issue_acquisitions.get(id(issue), ()),
                                    payload_provenance[payload_index].acquisition_id,
                                )
                            )
                        )
        if isinstance(fetched, SourceAcquisition):
            pair_fetched_outcomes = (
                f_idx.non_empty_outcomes
                if len(group) == 1
                else f_idx.non_empty_outcomes_by_pair.get((station, str(product)), ())
            )
            pair_durable_outcomes = (*pair_fetched_outcomes, *fresh_outcomes[acquisition_outcome_start:])
            pair_failed_requests = (
                fetched.failed_requests
                if len(group) == 1
                else f_idx.failed_requests_by_pair.get((station, str(product)), ())
            )
            reconciled = _reconcile_acquired_inventories(
                fetched,
                tuple(transaction_parsed),
                pair_scope,
                window,
                durable_outcomes=pair_durable_outcomes,
                declared_series=f_idx.series_by_id,
                candidate_inventories=(
                    *group_state.immediate_pair_inventories.get((station, str(product)), ()),
                    *finalized_pair_fetched_inventories,
                    *group_state.immediate_global_inventories,
                ),
                candidate_failed_requests=pair_failed_requests,
                parsed_inventories=tuple(pair_admitted_parsed_inventories),
            )
            _record_inventories(reconciled, fresh=True)
            group_state.recorded_inventory_ids.update(item.snapshot_id for item in reconciled)
            if group_state.deferred_global_inventories:
                group_state.deferred_reconcile_contexts.append(
                    (
                        pair_scope,
                        window,
                        tuple(transaction_parsed),
                        pair_durable_outcomes,
                        pair_failed_requests,
                    )
                )
        pair_definitions = tuple(
            item for item in definitions_by_pair.get((station, str(product)), {}).values() if pair_scope.matches(item)
        )
        pair_outcomes = tuple(outcomes_by_pair.get((station, str(product)), ()))
        if pair_scope.restriction is RestrictionKind.ALL and not pair_definitions and not pair_outcomes:
            if group_state.deferred_global_inventories:
                group_state.deferred_empty_pair_checks.append((station, product, pair_scope, window))
            else:
                _record_empty_pair_settlement(station, product, pair_scope, window)
        group_state.remaining_plans -= 1
        if group_state.remaining_plans == 0:
            if isinstance(fetched, SourceAcquisition):
                remaining_deferred: list[InventorySnapshot] = []
                for deferred_items in group_state.deferred_pair_inventories.values():
                    remaining_deferred.extend(deferred_items)
                group_state.deferred_pair_inventories.clear()
                remaining_deferred.extend(group_state.deferred_global_inventories)
                group_state.deferred_global_inventories.clear()
                finalized_remaining: list[InventorySnapshot] = []
                if remaining_deferred:
                    finalized_remaining = [
                        _finalize_fetched_windowed_inventory(
                            item,
                            group_state.group_failure_outcomes_by_series_id,
                            group_state.group_unidentified_failure_outcomes,
                            group_state.remapped_fetched_inventory_ids,
                        )
                        for item in remaining_deferred
                    ]
                    _record_inventories(finalized_remaining, fresh=True)
                    group_state.recorded_inventory_ids.update(item.snapshot_id for item in finalized_remaining)
                if group_state.remapped_fetched_inventory_ids:
                    _remap_inventory_evidence(
                        inventories, group_state.remapped_fetched_inventory_ids, group_state.recorded_inventory_ids
                    )
                    _remap_inventory_evidence(
                        fresh_inventories,
                        group_state.remapped_fetched_inventory_ids,
                        group_state.recorded_inventory_ids,
                    )
                    _remap_inventory_evidence(
                        global_inventories,
                        group_state.remapped_fetched_inventory_ids,
                        group_state.recorded_inventory_ids,
                    )
                    for pair_list in inventories_by_pair.values():
                        _remap_inventory_evidence(
                            pair_list, group_state.remapped_fetched_inventory_ids, group_state.recorded_inventory_ids
                        )
                    for issue_idx in (*group_state.fetched_issue_indices, *group_state.parsed_issue_indices):
                        old_issue = all_issues[issue_idx]
                        remapped_issue = _remap_issue_evidence(
                            old_issue, {}, group_state.remapped_fetched_inventory_ids
                        )
                        all_issues[issue_idx] = remapped_issue
                        if id(old_issue) in issue_acquisitions and remapped_issue is not old_issue:
                            issue_acquisitions[id(remapped_issue)] = issue_acquisitions.pop(id(old_issue))
                if finalized_remaining and group_state.deferred_reconcile_contexts:
                    for (
                        ctx_scope,
                        ctx_window,
                        ctx_parsed,
                        ctx_outcomes,
                        ctx_failed,
                    ) in group_state.deferred_reconcile_contexts:
                        reconciled_global = _reconcile_acquired_inventories(
                            fetched,
                            ctx_parsed,
                            ctx_scope,
                            ctx_window,
                            durable_outcomes=ctx_outcomes,
                            declared_series=f_idx.series_by_id,
                            candidate_inventories=tuple(finalized_remaining),
                            candidate_failed_requests=ctx_failed,
                        )
                        _record_inventories(reconciled_global, fresh=True)
                for (
                    deferred_station,
                    deferred_product,
                    deferred_scope,
                    deferred_window,
                ) in group_state.deferred_empty_pair_checks:
                    _record_empty_pair_settlement(deferred_station, deferred_product, deferred_scope, deferred_window)
            acquired.pop(group_index, None)
        del group_state
    fresh_outcomes.extend(
        _finite_selector_assessments(
            request.provider_id, finite_assessments, definitions, inventories, outcomes, all_issues
        )
    )
    if cache == "bypass":
        _combine_bypass_contributions(bypass_pending, fresh_outcomes, outcomes)
        bypass_pending.clear()
    else:
        pending = _combine_replacements(pending, fresh_outcomes, outcomes)
        retirement_definitions = {item.series_id: item for item in (manifest.series if manifest is not None else ())}
        _merge_definitions(retirement_definitions, tuple(definitions.values()))
        pending = _authorize_fact_retirement(
            pending, tuple(retirement_definitions.values()), fresh_inventories, fresh_outcomes
        )
    combined, combined_ann = concat_native_with_annotations(
        result_parts,
        empty_schema=RowsSchema.polars_schema,
        series_conflict="prefer_last",
    )
    # A rolling publication establishes only its explicit observation keys.
    # Preserve older snapshot rows absent from the new publication, without
    # presenting their dates as reusable interval coverage.
    if manifest is not None and store is not None:
        snapshot_ids = {
            item.series_id
            for item in manifest.outcomes
            if item.coverage == "observations" and item.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
        }
        held_series = tuple(
            item
            for item in manifest.series
            if item.series_id in snapshot_ids
            and (item.station_id, ProductId(item.product_id)) in requested_pairs
            and scope.matches(item)
        )
        if held_series:
            _record_definitions(held_series)
            held_facts = tuple(fact for item in held_series for fact in item.facts if scope.matches_facts(fact))
            held_scan = native_window_envelope(
                datetime.fromisoformat(request.window.start.isoformat()),
                datetime.fromisoformat(request.window.end.isoformat()),
                held_facts,
            )
            held_read = resolved_reader.query(
                StoreQuery(
                    store,
                    request.provider_id,
                    request.stations,
                    request.products,
                    held_scan.start - _FETCH_WINDOW_PADDING,
                    held_scan.end + _FETCH_WINDOW_PADDING,
                    series_ids=tuple(item.series_id for item in held_series),
                    facts_ids=tuple(dict.fromkeys(fact.facts_id for fact in held_facts)),
                )
            )
            held_rows, held_ann = _clip_native_with_annotations(
                held_read.rows, held_read.annotations, held_series, request.window, preparation=request_prep
            )
            held_rows, held_ann = anti_join_native_with_annotations(held_rows, held_ann, combined)
            combined, combined_ann = concat_native_with_annotations(
                [(combined, combined_ann), (held_rows, held_ann)],
                empty_schema=RowsSchema.polars_schema,
                series_conflict="prefer_last",
            )
            held_keys = set(held_rows.select("series_id", "facts_id", "time", "time_zone").iter_rows())
            # Outcomes remain immutable acquisition evidence in the store. The
            # last acquired reference owns a currently held observation key.
            attributed: set[tuple[str, str, datetime, str]] = set()
            for item in reversed(manifest.outcomes):
                if item.series_id is None or item.coverage != "observations":
                    continue
                keys = tuple(
                    key
                    for key in item.observation_keys
                    if (item.series_id, *key) in held_keys and (item.series_id, *key) not in attributed
                )
                if not keys:
                    continue
                attributed.update((item.series_id, *key) for key in keys)
                _record_outcome(item)
            if receipts is ReceiptMode.INCLUDE and not held_rows.is_empty():
                receipt_entries.append(encode_store_excerpt(held_read))
    selected, retained_inventories, retained_outcomes = _result_metadata(
        scope, definitions, inventories, outcomes, requested_pairs=requested_pairs
    )
    series_defs = tuple(definitions.values())
    if convert is _DEFAULT_CONVERT:
        converted, filtered_annotations = convert_with_annotations(
            combined,
            combined_ann,
            config,
            request.window,
            series=series_defs,
            preparation=request_prep,
        )
    else:
        converted = convert(combined, config, request.window, series=series_defs)
        filtered_annotations = filter_annotations_for_window(
            combined,
            combined_ann,
            request.window,
            series=series_defs,
            preparation=request_prep,
        )
    _require_canonical_rows_within_requested(converted.value, series_defs, request.window)
    enriched = _provenance_with_payload_origins(
        provenance, tuple(payload_provenance), source_series_by_payload=tuple(source_series_by_payload)
    )
    acquired_calls = _unique_calls(
        _calls_with_failed_acquisitions(
            _order_support_calls(tuple(non_payload_calls), enriched.calls_made),
            tuple(failed_calls),
        )
    )
    available_definitions = dict(definitions)
    if manifest is not None:
        _merge_definitions(available_definitions, manifest.series)
    if cache != "bypass" and (
        fresh_outcomes or fresh_definitions or any(item.origin != "catalogue" for item in fresh_inventories)
    ):
        assert store is not None
        published = accumulate(
            store,
            request.provider_id,
            StoreUpdate(
                tuple(fresh_definitions.values()),
                tuple(fresh_inventories),
                tuple(fresh_outcomes),
                tuple(pending),
                tuple(
                    _issue_with_acquisition_references(issue, issue_acquisitions[id(issue)])
                    if id(issue) in issue_acquisitions
                    else issue
                    for issue in all_issues
                    # Public source diagnostics remain intact. Only admitted
                    # outcomes can authorize a stored active diagnostic.
                    if (issue.details or {}).get("outcome_id") not in unadmitted_outcome_ids
                ),
                acquired_calls,
                supporting_outcomes=tuple(supporting_outcomes),
                series_annotations=tuple(
                    merge_series_tables(
                        [table for item in pending for table in item.annotations.series_tables.values()],
                        conflict="prefer_last",
                    ).values()
                ),
            ),
        )
        resolved_reader.invalidate()
        if retention_cutoff is not None and manifest_has_expired_retention(published, retention_cutoff):
            evicted = evict_expired_retention(store, request.provider_id, cutoff=retention_cutoff)
            if evicted is not None:
                published = evicted
            resolved_reader.invalidate()
        prior_diagnostics = (
            {
                item.outcome_id
                for item in held_evidence.outcomes
                if item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
            }
            if held_evidence is not None
            else set()
        )
        if prior_diagnostics:
            assert held_evidence is not None
            # Publication owns successful supersession. A rolling acquisition
            # does not settle an earlier failed interval merely by returning keys.
            # Inspect the new generation rather than reproduce that authority.
            current = resolved_reader.evidence(store, request.provider_id)
            selected_successes = {
                item.outcome_id
                for item in retained_outcomes
                if item.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
            }
            original_notes = tuple(
                issue
                for issue in held_evidence.issues
                if (issue.details or {}).get("outcome_id") in selected_successes
                and any(
                    (note.details or {}).get("original_outcome_id")
                    == (issue.details or {}).get("original_outcome_id", (issue.details or {}).get("outcome_id"))
                    and (note.provider_id, note.code, note.severity, note.message)
                    == (issue.provider_id, issue.code, issue.severity, issue.message)
                    and all(
                        (note.details or {}).get(key) == value
                        for key, value in (issue.details or {}).items()
                        if key not in {"outcome_id", "original_outcome_id", "window", "facts_ids"}
                    )
                    for note in current.issues
                )
            )
            # Current authority retires diagnoses. Explicit fragment lineage can
            # still support the unchanged note on a selected original acquisition.
            held_evidence = replace(held_evidence, issues=(*current.issues, *original_notes))
            _merge_definitions(available_definitions, published.series)
            current_scopes = tuple(
                (
                    plan,
                    tuple(definition.series_id for definition in published.series if plan.scope.matches(definition)),
                    tuple(
                        fact.facts_id
                        for definition in published.series
                        if plan.scope.matches(definition)
                        for fact in definition.facts
                        if plan.scope.matches_facts(fact)
                    ),
                )
                for plan in plans
            )
            applicable = tuple(
                item
                for plan, identities, facts in current_scopes
                for item in _held_outcomes(published, plan.station, str(plan.product), identities, facts, plan.interval)
                if item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
            )
            retained_outcomes = tuple(item for item in retained_outcomes if item.outcome_id not in prior_diagnostics)
            retained_outcomes = (*retained_outcomes, *applicable)
            all_issues = [
                issue
                for issue in current.issues
                if any(
                    _issue_in_scope(
                        issue,
                        plan.station,
                        str(plan.product),
                        identities,
                        interval=plan.interval,
                        outcomes=current.outcomes,
                        resolved_scope=plan.scope,
                        facts_ids=facts,
                    )
                    for plan, identities, facts in current_scopes
                )
            ] + [issue for issue in all_issues if (issue.details or {}).get("outcome_id") in unadmitted_outcome_ids]
    evidence, selected = _project_returned_evidence(
        request,
        scope,
        available_definitions,
        retained_inventories,
        retained_outcomes,
        tuple(issue for issue in all_issues if (issue.details or {}).get("outcome_id") not in unadmitted_outcome_ids)
        + converted.issues,
        acquired_calls,
        held=held_evidence,
        supporting_outcomes=tuple(supporting_outcomes),
    )
    # Current invocation attempts are evidence even when padding establishes no
    # admitted outcome. Only held acquisition history is request-projected.
    held_calls = tuple(call for call in evidence.source_calls if call not in acquired_calls)
    enriched = _provenance_with_calls(enriched, _unique_calls((*held_calls, *acquired_calls)))
    if served:
        enriched = enriched.model_copy(update={"served_intervals": tuple(served)})
    result_annotations = _narrow_series_tables(filtered_annotations, {item.series_id for item in selected})
    return assemble(
        converted.value,
        enriched,
        _public_issues(
            (
                *evidence.issues,
                *(issue for issue in all_issues if (issue.details or {}).get("outcome_id") in unadmitted_outcome_ids),
            )
        ),
        Receipts(request.provider_id, tuple(receipt_entries)),
        source_series=selected,
        inventories=evidence.inventories,
        outcomes=evidence.outcomes,
        supporting_outcomes=evidence.supporting_outcomes,
        scope=scope,
        annotations=result_annotations,
    )


def drive_store(
    request: ObservationRequest,
    config: ProviderConfig,
    store: StoreRoot,
    *,
    provenance: ObservationProvenance,
    receipts: ReceiptMode = ReceiptMode.OMIT,
    reader: StoreReader | None = None,
) -> _AssemblyResult:
    if not isinstance(receipts, ReceiptMode):
        raise TypeError("receipts must be ReceiptMode")
    scope = request.scope or SeriesScope(
        provider_ids=(str(request.provider_id),), station_ids=request.stations, product_ids=tuple(request.products)
    )
    from rivretrieve._internal.store.reader import require_readable_store

    require_readable_store(store)
    resolved = reader or StoreReader()
    status = resolved.status(store, request.provider_id)
    if not isinstance(status.manifest, StoreManifest):
        raise FatalContractError("Bulk retrieval requires a compiled store")
    manifest = status.manifest
    retired_products = sorted({item.product_id for item in manifest.series} - set(config.products))
    if retired_products:
        raise ObservationStoreRefusedError(
            StoreRefusal(
                StoreRefusalKind.INCOMPATIBLE,
                store,
                request.provider_id,
                f"compiled source products are no longer supported: {', '.join(retired_products)}",
            )
        )
    pair_order = {pair: idx for idx, pair in enumerate(request.pairs)}
    selected = tuple(
        sorted(
            (
                item
                for item in manifest.series
                if (item.station_id, ProductId(item.product_id)) in pair_order and scope.matches(item)
            ),
            key=lambda item: pair_order[(item.station_id, ProductId(item.product_id))],
        )
    )
    selected_facts = tuple(fact for definition in selected for fact in definition.facts if scope.matches_facts(fact))
    matching_facts = tuple(dict.fromkeys(fact.facts_id for fact in selected_facts))
    start = datetime.fromisoformat(request.window.start.isoformat())
    end = datetime.fromisoformat(request.window.end.isoformat())
    if selected:
        scan_window = native_window_envelope(start, end, selected_facts)
        read = resolved.query(
            StoreQuery(
                store,
                request.provider_id,
                request.stations,
                request.products,
                scan_window.start - _FETCH_WINDOW_PADDING,
                scan_window.end + _FETCH_WINDOW_PADDING,
                series_ids=tuple(item.series_id for item in selected),
                facts_ids=matching_facts,
            )
        )
        native = read.rows
        native_ann = read.annotations
        receipt_entries = () if receipts is ReceiptMode.OMIT else (encode_store_excerpt(read),)
    else:
        native = pl.DataFrame(schema=RowsSchema.polars_schema)
        native_ann = AnnotationBundle.empty()
        receipt_entries = ()
    if convert is _DEFAULT_CONVERT:
        converted, filtered_annotations = convert_with_annotations(
            native, native_ann, config, request.window, series=selected
        )
    else:
        converted = convert(native, config, request.window, series=selected)
        filtered_annotations = filter_annotations_for_window(native, native_ann, request.window, series=selected)
    _require_canonical_rows_within_requested(converted.value, selected, request.window)
    present_series_facts = (
        set(converted.value.select("series_id", "facts_id").unique().iter_rows())
        if not converted.value.is_empty()
        else set()
    )
    fact_admissions = {
        fact.facts_id: admission(fact)
        for definition in selected
        for fact in definition.facts
        if scope.matches_facts(fact)
    }
    # Compilation describes the artifact. These outcomes describe this local
    # query, not a new publisher call or a fresh publisher retrieval instant.
    outcomes: list[RetrievalOutcome] = []
    for definition in selected:
        for axis in ClippingAxis:
            facts = tuple(fact for fact in definition.facts if scope.matches_facts(fact) and fact.clipping_axis is axis)
            if not facts:
                continue
            physical = native_window_envelope(start, end, facts)
            window = SeriesWindow(start=physical.start, end=physical.end)
            supported = tuple(fact.facts_id for fact in facts if fact_admissions[fact.facts_id].status == "supported")
            if supported:
                has_rows = any((definition.series_id, fid) in present_series_facts for fid in supported)
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            "compiled-query",
                            str(manifest.publisher_artifact.sha256),
                            definition.series_id,
                            *supported,
                            window.model_dump_json(),
                        ),
                        series_id=definition.series_id,
                        station_id=definition.station_id,
                        product_id=definition.product_id,
                        window=window,
                        status=OutcomeStatus.EMPTY if not has_rows else OutcomeStatus.SUCCESS,
                        facts_ids=supported,
                    )
                )
            unsupported = tuple(fact for fact in facts if fact_admissions[fact.facts_id].status == "unsupported")
            if unsupported:
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            "compiled-query-unsupported",
                            str(manifest.publisher_artifact.sha256),
                            definition.series_id,
                            *(fact.facts_id for fact in unsupported),
                            window.model_dump_json(),
                        ),
                        series_id=definition.series_id,
                        station_id=definition.station_id,
                        product_id=definition.product_id,
                        window=window,
                        status=OutcomeStatus.UNSUPPORTED,
                        facts_ids=tuple(fact.facts_id for fact in unsupported),
                        reason="; ".join(
                            dict.fromkeys(
                                fact_admissions[fact.facts_id].reason or "Physical admission is not established"
                                for fact in unsupported
                            )
                        ),
                    )
                )
    query_issues: list[Issue] = []
    finite_assessments: list[tuple[SeriesScope, SeriesWindow]] = []
    known_identities = {item.series_id: item for item in manifest.series}
    for station, product in request.pairs:
        if scope.restriction is RestrictionKind.EXPLICIT:
            local_ids = tuple(
                key
                for key in scope.series_ids
                if key not in known_identities
                or (known_identities[key].station_id == station and known_identities[key].product_id == product)
            )
            if scope.series_ids and not local_ids:
                continue
            pair_scope = _scope_for_pair(scope, str(request.provider_id), station, str(product)).model_copy(
                update={"series_ids": local_ids}
            )
            interval = _requested_interval(
                request.window,
                config.products[product].semantics,
                facts=tuple(
                    fact
                    for definition in selected
                    if definition.station_id == station and definition.product_id == product
                    for fact in definition.facts
                    if scope.matches_facts(fact)
                ),
            )
            finite_assessments.append((pair_scope, SeriesWindow(start=interval.start, end=interval.end)))
            continue
        if any(item.station_id == station and item.product_id == product for item in selected):
            continue
        window = SeriesWindow(start=start, end=end)
        complete = any(
            inventory.origin == "compiled"
            and inventory.completeness is InventoryCompleteness.COMPLETE
            and inventory.scope.restriction is RestrictionKind.ALL
            and (not inventory.scope.provider_ids or str(request.provider_id) in inventory.scope.provider_ids)
            and (not inventory.scope.station_ids or station in inventory.scope.station_ids)
            and (not inventory.scope.product_ids or product in inventory.scope.product_ids)
            and set(inventory.scope.predicates).issubset(scope.predicates)
            and (inventory.window is None or inventory.window.start <= start and inventory.window.end >= end)
            for inventory in manifest.inventories
        )
        reason = (
            "The certified local artifact inventory contains no matching source series"
            if complete
            else "The local artifact inventory cannot settle the requested source scope"
        )
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(
                    "compiled-query-scope",
                    str(manifest.publisher_artifact.sha256),
                    station,
                    str(product),
                    scope.model_dump_json(),
                    window.model_dump_json(),
                ),
                series_id=None,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.NO_MATCH if complete else OutcomeStatus.UNRESOLVED,
                reason=reason,
            )
        )
        query_issues.append(
            Issue(
                severity="warning",
                code="source.no_match" if complete else "source.inventory_unresolved",
                message=reason,
                details={"station_id": station, "product_id": str(product)},
                provider_id=request.provider_id,
            )
        )
    _finite_selector_assessments(
        request.provider_id,
        finite_assessments,
        known_identities,
        list(manifest.inventories),
        outcomes,
        query_issues,
    )
    held_evidence = resolved.evidence(store, request.provider_id)
    selected_ids = {item.series_id for item in selected}
    # Compiled acquisitions support observations and empty answers independently
    # of inventory links. A local query assessment is not their replacement.
    outcomes.extend(
        item
        for item in manifest.outcomes
        if (item.station_id, ProductId(item.product_id)) in pair_order
        and (item.series_id is None or item.series_id in selected_ids)
        and (not item.facts_ids or not matching_facts or set(item.facts_ids).intersection(matching_facts))
        and _overlaps(
            item,
            _requested_interval(
                request.window,
                config.products[ProductId(item.product_id)].semantics,
                facts=tuple(
                    fact
                    for definition in selected
                    if definition.series_id == item.series_id
                    for fact in definition.facts
                    if scope.matches_facts(fact)
                ),
            ),
        )
    )
    evidence, returned_series = _project_returned_evidence(
        request,
        scope,
        known_identities,
        manifest.inventories,
        tuple(outcomes),
        converted.issues + tuple(query_issues),
        (),
        held=held_evidence,
    )
    provenance = _provenance_with_calls(provenance, evidence.source_calls)
    provenance = provenance.model_copy(
        update={
            "source_vintage": manifest.source_vintage,
            "publisher_artifact_checksum": str(manifest.publisher_artifact.sha256),
            "publisher_artifact_checksums": tuple(str(item.sha256) for item in manifest.publisher_artifacts),
            "publisher_artifact_urls": tuple(item.url for item in manifest.publisher_artifacts),
        }
    )
    result_annotations = _narrow_series_tables(filtered_annotations, {item.series_id for item in returned_series})
    return assemble(
        converted.value,
        provenance,
        _public_issues(evidence.issues),
        Receipts(request.provider_id, receipt_entries),
        source_series=returned_series,
        inventories=evidence.inventories,
        outcomes=evidence.outcomes,
        supporting_outcomes=evidence.supporting_outcomes,
        scope=scope,
        annotations=result_annotations,
    )
