"""Source-call provenance construction, call dependency ordering, and issue lineage."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from rivretrieve._internal.authentication import CredentialExchangeError
from rivretrieve._internal.engine import Payload, SourceCallOrigin, SourceQuery, UnknownOriginFact
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.observations import ObservationProvenance
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.transport import (
    AuthenticationCapability,
    SecretCallTrace,
    Transport,
    TransportAttempt,
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)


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
