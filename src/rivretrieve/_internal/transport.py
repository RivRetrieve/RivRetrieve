"""HTTP transport = execute : TransportRequest × TransportPolicy → TransportResponse | TransportFailure

credential application : CredentialHeader* × TransportRequest → TransportResponse | sanitized TransportFailure.

The trust boundary is this package's `_internal` namespace plus static provider-import tests. The private request seal prevents accidental construction and ordinary `object.__new__` forgery; it is not cryptographic isolation from hostile same-process reflection.
"""

from __future__ import annotations

import http.client
import math
import os
import re
import ssl
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from requests.adapters import DEFAULT_CA_BUNDLE_PATH, HTTPAdapter
from requests.auth import AuthBase
from urllib3 import exceptions as urllib3_exceptions

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.quota import (
    CumulativeWaitBudget,
    ProcessQuotaCoordinator,
    QuotaCoordinator,
    QuotaDiagnostics,
    QuotaExceededError,
    _format_wait_allowance,
    opaque_account_slot,
    process_quota_coordinator,
    take_pregranted_lease,
)
from rivretrieve._internal.request_policy import DEFAULT_SERVICE_POLICY, EffectiveServicePolicy, resolve_service_policy

if TYPE_CHECKING:
    from rivretrieve._internal.authentication import ExchangeSpec
    from rivretrieve._internal.providers.registration import CredentialHeaderBinding


class HttpMethod(StrEnum):
    GET = "GET"
    HEAD = "HEAD"
    POST = "POST"


RequestParameter = str | int | float | None


class ReplaySafety(StrEnum):
    METHOD_DEFAULT = "method_default"
    SAFE = "safe"


class RedirectPolicy(StrEnum):
    METHOD_DEFAULT = "method_default"
    REFUSE = "refuse"


_EMPTY_HEADERS: Mapping[str, str] = MappingProxyType({})


@dataclass(frozen=True, repr=False, init=False)
class TransportRequest:
    method: HttpMethod
    url: str
    params: Mapping[str, RequestParameter] | None = None
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes | str | None = None
    redirect_policy: RedirectPolicy = RedirectPolicy.METHOD_DEFAULT
    replay_safety: ReplaySafety = ReplaySafety.METHOD_DEFAULT

    def __init__(
        self,
        method: HttpMethod,
        url: str,
        params: Mapping[str, RequestParameter] | None = None,
        headers: Mapping[str, str] = _EMPTY_HEADERS,
        body: bytes | str | None = None,
        redirect_policy: RedirectPolicy = RedirectPolicy.METHOD_DEFAULT,
        replay_safety: ReplaySafety = ReplaySafety.METHOD_DEFAULT,
    ) -> None:
        if not isinstance(replay_safety, ReplaySafety):
            raise TypeError("replay safety must be ReplaySafety")
        validated, error = _validated_public_headers(headers)
        object.__setattr__(self, "method", method)
        object.__setattr__(self, "url", url)
        object.__setattr__(self, "params", params)
        object.__setattr__(self, "headers", MappingProxyType(validated))
        object.__setattr__(self, "body", body)
        object.__setattr__(self, "redirect_policy", redirect_policy)
        object.__setattr__(self, "replay_safety", replay_safety)
        if error is not None:
            if isinstance(headers, dict):
                headers.clear()
            headers = _EMPTY_HEADERS
            validated = {}
            raise ValueError(error) from None

    def __repr__(self) -> str:
        headers = {
            name: value if name.casefold() in _SAFE_ORDINARY_HEADER_NAMES else "[REDACTED]"
            for name, value in self.headers.items()
        }
        return (
            f"TransportRequest(method={self.method!r}, url={self.url!r}, params={self.params!r}, "
            f"headers={headers!r}, body={self.body!r}, redirect_policy={self.redirect_policy!r}, "
            f"replay_safety={self.replay_safety!r})"
        )


@dataclass(frozen=True, slots=True, init=False, repr=False)
class _CredentialTransportRequest:
    method: HttpMethod
    url: str
    params: Mapping[str, RequestParameter] | None
    headers: Mapping[str, str]
    body: bytes | str | None
    redirect_policy: RedirectPolicy
    replay_safety: ReplaySafety
    credential_header_names: tuple[str, ...]
    _authority_seal: object

    def __repr__(self) -> str:
        return (
            f"_CredentialTransportRequest(method={self.method!r}, url={self.url!r}, "
            f"params={self.params!r}, headers={tuple(self.headers)!r}, values=[REDACTED], "
            f"body={self.body!r}, redirect_policy={self.redirect_policy!r}, replay_safety={self.replay_safety!r}, "
            f"credential_header_names={self.credential_header_names!r})"
        )


def _credential_request_authority():
    seal = object()

    def make(
        request: TransportRequest,
        headers: Mapping[str, str],
        credential_header_names: tuple[str, ...],
        *,
        redirect_policy: RedirectPolicy,
    ) -> _CredentialTransportRequest:
        value = object.__new__(_CredentialTransportRequest)
        object.__setattr__(value, "method", request.method)
        object.__setattr__(value, "url", request.url)
        object.__setattr__(value, "params", request.params)
        object.__setattr__(value, "headers", MappingProxyType(dict(headers)))
        object.__setattr__(value, "body", request.body)
        object.__setattr__(value, "redirect_policy", redirect_policy)
        object.__setattr__(value, "replay_safety", request.replay_safety)
        object.__setattr__(
            value, "credential_header_names", _validated_header_names(credential_header_names, kind="credential")
        )
        object.__setattr__(value, "_authority_seal", seal)
        return value

    def is_authorized(value: object) -> bool:
        return isinstance(value, _CredentialTransportRequest) and getattr(value, "_authority_seal", None) is seal

    return make, is_authorized


_make_credential_transport_request, _is_authorized_credential_request = _credential_request_authority()
del _credential_request_authority


type _ExecutableTransportRequest = TransportRequest | _CredentialTransportRequest

_HTTP_FIELD_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
_SAFE_ORDINARY_HEADER_NAMES = frozenset({"accept", "accept-profile", "content-type", "user-agent"})


class SecretResponseDisposition(StrEnum):
    SECRET_RESPONSE_WITHHELD = "secret_response_withheld"


class RequestBodyShape(StrEnum):
    NONE = "none"


@dataclass(frozen=True, slots=True)
class ExecutedRequestEvidence:
    """Executed request evidence = safe ordinary headers × typed credential names."""

    ordinary_headers: Mapping[str, str]
    credential_header_names: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "ordinary_headers", MappingProxyType(_safe_ordinary_headers(self.ordinary_headers)))
        names = _validated_header_names(self.credential_header_names, kind="credential")
        if {name.casefold() for name in names} & {name.casefold() for name in self.ordinary_headers}:
            raise ValueError("ordinary and credential header names must not collide")
        object.__setattr__(self, "credential_header_names", names)


@dataclass(frozen=True, slots=True)
class SecretCallTrace:
    """SecretCallTrace ≔ ordered non-secret facts about one withheld-response call."""

    method: HttpMethod
    url: str
    ordinary_headers: Mapping[str, str]
    request_parameters: Mapping[str, RequestParameter] | None
    request_body_shape: RequestBodyShape
    credential_header_names: tuple[str, ...]
    status_code: int
    retrieved_at: datetime
    content_type: str | None
    response_disposition: SecretResponseDisposition = SecretResponseDisposition.SECRET_RESPONSE_WITHHELD

    def __post_init__(self) -> None:
        if not isinstance(self.method, HttpMethod) or not isinstance(self.url, str) or not self.url:
            raise TypeError("secret call method and URL must be typed and non-empty")
        split = urlsplit(self.url)
        _request_origin(self.url)
        if split.query or split.fragment:
            raise ValueError("secret call URL must not contain query or fragment data")
        evidence = ExecutedRequestEvidence(self.ordinary_headers, self.credential_header_names)
        object.__setattr__(self, "ordinary_headers", evidence.ordinary_headers)
        object.__setattr__(self, "credential_header_names", evidence.credential_header_names)
        if self.request_parameters is not None:
            raise ValueError("secret call traces currently support no request parameters")
        if not isinstance(self.request_body_shape, RequestBodyShape):
            raise TypeError("secret call body shape must be RequestBodyShape")
        if type(self.status_code) is not int or not 100 <= self.status_code <= 599:
            raise ValueError("secret call status must be an HTTP status integer")
        if (
            not isinstance(self.retrieved_at, datetime)
            or self.retrieved_at.tzinfo is None
            or self.retrieved_at.utcoffset() != timedelta(0)
        ):
            raise ValueError("secret call retrieval instant must be timezone-aware UTC")
        if self.content_type is not None and (
            not isinstance(self.content_type, str)
            or not self.content_type
            or len(self.content_type) > 256
            or re.fullmatch(r"[\x20-\x7e]+", self.content_type) is None
        ):
            raise TypeError("secret call content type must be safe visible ASCII or None")
        if self.response_disposition is not SecretResponseDisposition.SECRET_RESPONSE_WITHHELD:
            raise ValueError("secret call response must be withheld")


@dataclass(frozen=True, slots=True)
class TransportAttempt:
    """Retained metadata for one actual sender outcome, without response bytes."""

    attempt_id: str
    url: str
    request_parameters: Mapping[str, RequestParameter]
    retrieved_at: datetime
    status_code: int | None = None
    content_type: str | None = None
    failure_category: TransportFailureCategory | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "request_parameters", MappingProxyType(dict(self.request_parameters)))


def _validate_attempt_traces(traces: tuple[TransportAttempt, ...]) -> None:
    if not isinstance(traces, tuple) or any(not isinstance(trace, TransportAttempt) for trace in traces):
        raise TypeError("attempt traces must be a tuple of TransportAttempt values")


@dataclass(frozen=True)
class TransportResponse:
    content: bytes
    status_code: int
    retrieved_at: datetime
    content_type: str | None
    url: str
    request_parameters: Mapping[str, RequestParameter]
    applied_credential_header_names: tuple[str, ...] = ()
    prerequisite_calls: tuple[SecretCallTrace, ...] = ()
    executed_request: ExecutedRequestEvidence | None = field(default=None, compare=False, repr=False)
    attempts: int = field(default=1, compare=False)
    attempt_traces: tuple[TransportAttempt, ...] = field(default=(), compare=False)

    def __post_init__(self) -> None:
        _validate_attempt_traces(self.attempt_traces)
        if type(self.attempts) is not int or self.attempts < 1:
            raise FatalContractError("response attempts must be a positive integer")
        object.__setattr__(self, "request_parameters", MappingProxyType(dict(self.request_parameters)))
        names = _validated_header_names(self.applied_credential_header_names, kind="applied credential")
        object.__setattr__(self, "applied_credential_header_names", names)
        if not isinstance(self.prerequisite_calls, tuple) or any(
            not isinstance(call, SecretCallTrace) for call in self.prerequisite_calls
        ):
            raise TypeError("prerequisite calls must be a tuple of SecretCallTrace values")
        if self.executed_request is not None and not isinstance(self.executed_request, ExecutedRequestEvidence):
            raise TypeError("executed request must be ExecutedRequestEvidence or None")


class TransportFailureReason(StrEnum):
    HTTP_STATUS = "http_status"
    TERMINAL_SENDER_FAILURE = "terminal_sender_failure"
    RETRY_EXHAUSTED = "retry_exhausted"
    REDIRECT_REFUSED = "redirect_refused"
    RETAINED_METADATA_UNSAFE = "retained_metadata_unsafe"
    REPLAY_UNSAFE = "replay_unsafe"
    RETRY_DELAY_EXCEEDED = "retry_delay_exceeded"
    QUOTA_WAIT_EXCEEDED = "quota_wait_exceeded"
    QUOTA_EXHAUSTED = "quota_exhausted"


class TransportFailureCategory(StrEnum):
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    INCOMPLETE_RESPONSE = "incomplete_response"
    TLS = "tls"
    INVALID_REQUEST = "invalid_request"
    DECODING = "decoding"
    PROTOCOL = "protocol"
    HTTP_STATUS = "http_status"
    UNKNOWN = "unknown"


class TransportFailure(Exception):  # noqa: N818 - exact transport-neutral contract name
    request: _ExecutableTransportRequest
    reason: TransportFailureReason
    attempts: int
    status_code: int | None
    response: TransportResponse | None
    attempt_traces: tuple[TransportAttempt, ...]
    quota_diagnostics: QuotaDiagnostics | None

    def __init__(
        self,
        request: _ExecutableTransportRequest,
        reason: TransportFailureReason,
        attempts: int,
        *,
        status_code: int | None = None,
        category: TransportFailureCategory = TransportFailureCategory.UNKNOWN,
        response: TransportResponse | None = None,
        attempt_traces: tuple[TransportAttempt, ...] = (),
        quota_diagnostics: QuotaDiagnostics | None = None,
    ) -> None:
        if response is not None and not isinstance(response, TransportResponse):
            raise TypeError("failure response must be a TransportResponse or None")
        _validate_attempt_traces(attempt_traces)
        self.attempt_traces = attempt_traces or (() if response is None else response.attempt_traces)
        self.response = response
        self.request = request
        self.reason = reason
        self.attempts = attempts
        self.status_code = status_code
        self.category = category
        self.quota_diagnostics = quota_diagnostics
        detail = f": {quota_diagnostics.reason}" if quota_diagnostics is not None else ""
        super().__init__(f"HTTP transport failed after {attempts} attempt(s): {reason}{detail}")


class Transport(Protocol):
    """Execute one fully rendered source request."""

    def send(self, request: TransportRequest) -> TransportResponse: ...


@dataclass(frozen=True, slots=True)
class SenderResponse:
    """Complete response bytes and scheduling metadata from the HTTP boundary."""

    content: bytes
    status_code: int
    content_type: str | None
    retry_after: str | None = None
    rate_limit_headers: Mapping[str, str] = field(default_factory=dict)
    redirect_hops: int = 0


_SAFE_RATE_LIMIT_HEADER_NAMES = frozenset(
    {
        "retry-after",
        "x-ratelimit-limit",
        "x-ratelimit-remaining",
        "x-ratelimit-reset",
        "ratelimit-limit",
        "ratelimit-remaining",
        "ratelimit-reset",
    }
)


def _extract_rate_limit_headers(headers: Mapping[str, str]) -> dict[str, str]:
    extracted: dict[str, str] = {}
    for name, value in headers.items():
        if name.casefold() in _SAFE_RATE_LIMIT_HEADER_NAMES and isinstance(value, str):
            extracted[name] = value
    return extracted


class Sender(Protocol):
    def __call__(
        self,
        request: _ExecutableTransportRequest,
        timeout_seconds: float,
    ) -> SenderResponse | tuple[bytes, int, str | None]: ...


class Clock(Protocol):
    def monotonic(self) -> float: ...

    def utcnow(self) -> datetime: ...


Sleeper = Callable[[float], None]


@dataclass(frozen=True)
class TransportPolicy:
    timeout_seconds: float
    user_agent: str
    retryable_status_codes: frozenset[int]
    backoff_seconds: tuple[float, ...]
    minimum_interval_seconds: float
    max_retry_delay_seconds: float = 60.0

    def __post_init__(self) -> None:
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("timeout must be finite and positive")
        if not math.isfinite(self.max_retry_delay_seconds) or self.max_retry_delay_seconds < 0:
            raise ValueError("retry delay limit must be finite and nonnegative")
        for delay in (*self.backoff_seconds, self.minimum_interval_seconds):
            if not math.isfinite(delay) or not 0 <= delay <= self.max_retry_delay_seconds:
                raise ValueError("retry and pacing delays must be finite and within the retry delay limit")

    @property
    def max_attempts(self) -> int:
        return len(self.backoff_seconds) + 1


TRANSPORT_POLICY = TransportPolicy(
    timeout_seconds=60.0,
    user_agent="RivRetrieve",
    retryable_status_codes=frozenset({408, 429, 500, 502, 503, 504}),
    backoff_seconds=(1.0, 2.0),
    minimum_interval_seconds=1.0,
)


class _SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def utcnow(self) -> datetime:
        return datetime.now(UTC)


class _ExplicitAuthentication(AuthBase):
    def __call__(self, r: requests.PreparedRequest) -> requests.PreparedRequest:
        # A truthy auth object prevents Requests from consulting netrc or URL userinfo.
        return r


class _HostTlsHttpAdapter(HTTPAdapter):
    """HTTPAdapter applying a publisher-declared TLS cipher list strictly to mounted HTTPS origins."""

    def __init__(
        self,
        tls_ciphers: str,
        *,
        pool_connections: int = 16,
        pool_maxsize: int = 32,
    ) -> None:
        context = ssl.create_default_context(cafile=DEFAULT_CA_BUNDLE_PATH)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.verify_mode = ssl.CERT_REQUIRED
        context.check_hostname = True
        context.set_ciphers(tls_ciphers)
        self._ssl_context = context
        super().__init__(pool_connections=pool_connections, pool_maxsize=pool_maxsize)

    def init_poolmanager(self, connections: int, maxsize: int, block: bool = False, **pool_kwargs: object) -> None:
        pool_kwargs["ssl_context"] = self._ssl_context
        super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)

    def proxy_manager_for(self, proxy: str, **proxy_kwargs: Any) -> Any:
        proxy_kwargs["ssl_context"] = self._ssl_context
        return super().proxy_manager_for(proxy, **proxy_kwargs)


class _RequestsSession(requests.Session):
    def __init__(self, *, service_policy: EffectiveServicePolicy | None = None) -> None:
        super().__init__()
        self.auth = _ExplicitAuthentication()
        adapter = HTTPAdapter(pool_connections=16, pool_maxsize=32)
        self.mount("https://", adapter)
        self.mount("http://", adapter)
        if service_policy is not None and service_policy.tls_ciphers is not None:
            tls_adapter = _HostTlsHttpAdapter(
                service_policy.tls_ciphers,
                pool_connections=16,
                pool_maxsize=32,
            )
            for origin in service_policy.host_origins:
                if origin.startswith("https://"):
                    self.mount(f"{origin}/", tls_adapter)

    def rebuild_auth(self, prepared_request: requests.PreparedRequest, response: requests.Response) -> None:
        # Keep Requests' cross-origin stripping, but never acquire ambient netrc auth.
        if "Authorization" in prepared_request.headers:
            assert response.request.url is not None and prepared_request.url is not None
            if self.should_strip_auth(response.request.url, prepared_request.url):
                del prepared_request.headers["Authorization"]


def _allow_redirects(request: _ExecutableTransportRequest) -> bool:
    return (
        request.redirect_policy is not RedirectPolicy.REFUSE
        and request.method is not HttpMethod.HEAD
        and (request.method is HttpMethod.GET or request.replay_safety is ReplaySafety.SAFE)
    )


def _send_with_session(
    session: _RequestsSession,
    request: _ExecutableTransportRequest,
    timeout_seconds: float,
) -> SenderResponse:
    response = session.request(
        request.method.value,
        request.url,
        params=dict(request.params) if request.params is not None else None,
        headers=dict(request.headers),
        data=request.body if request.method is not HttpMethod.HEAD else None,
        timeout=timeout_seconds,
        allow_redirects=_allow_redirects(request),
    )
    return SenderResponse(
        response.content,
        response.status_code,
        response.headers.get("Content-Type"),
        response.headers.get("Retry-After"),
        _extract_rate_limit_headers(response.headers),
        len(response.history),
    )


def _send_with_requests(request: _ExecutableTransportRequest, timeout_seconds: float) -> SenderResponse:
    with _RequestsSession() as session:
        return _send_with_session(session, request, timeout_seconds)


def _exception_chain(exception: BaseException) -> tuple[BaseException, ...]:
    """Inspect explicit wrapped causes, not incidental exception contexts."""
    pending = [exception]
    found: list[BaseException] = []
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        found.append(current)
        pending.extend(value for value in current.args if isinstance(value, BaseException))
        cause = current.__cause__
        if cause is not None:
            pending.append(cause)
        reason = getattr(current, "reason", None)
        if isinstance(reason, BaseException):
            pending.append(reason)
    return tuple(found)


def _sender_failure_category(exception: BaseException) -> TransportFailureCategory:
    chain = _exception_chain(exception)
    if any(
        isinstance(item, (requests.exceptions.SSLError, ssl.SSLError, urllib3_exceptions.SSLError)) for item in chain
    ):
        return TransportFailureCategory.TLS
    if any(
        isinstance(item, (requests.exceptions.ContentDecodingError, urllib3_exceptions.DecodeError)) for item in chain
    ):
        return TransportFailureCategory.DECODING
    if any(
        isinstance(
            item,
            (
                requests.exceptions.InvalidURL,
                requests.exceptions.InvalidSchema,
                requests.exceptions.MissingSchema,
                requests.exceptions.InvalidHeader,
                requests.exceptions.URLRequired,
            ),
        )
        for item in chain
    ):
        return TransportFailureCategory.INVALID_REQUEST
    # InvalidChunkLength inherits IncompleteRead, but is malformed framing, not truncation.
    if any(
        isinstance(item, (urllib3_exceptions.InvalidChunkLength, http.client.BadStatusLine))
        and not isinstance(item, http.client.RemoteDisconnected)
        for item in chain
    ):
        return TransportFailureCategory.PROTOCOL
    if any(isinstance(item, (http.client.IncompleteRead, urllib3_exceptions.IncompleteRead)) for item in chain):
        return TransportFailureCategory.INCOMPLETE_RESPONSE
    # urllib3 emits this exact sentinel on EOF while awaiting the next chunk size.
    # Unlike invalid chunk lengths, it carries no typed IncompleteRead cause.
    if any(
        type(item) is urllib3_exceptions.ProtocolError and item.args == ("Response ended prematurely",)
        for item in chain
    ):
        return TransportFailureCategory.INCOMPLETE_RESPONSE
    # urllib3's connection-establishment errors inherit ConnectTimeoutError,
    # although refused connections and DNS failures are not timeouts.
    if any(isinstance(item, urllib3_exceptions.NewConnectionError) for item in chain):
        return TransportFailureCategory.CONNECTION
    if any(isinstance(item, (requests.Timeout, TimeoutError, urllib3_exceptions.TimeoutError)) for item in chain):
        return TransportFailureCategory.TIMEOUT
    if any(isinstance(item, (ConnectionError, http.client.RemoteDisconnected)) for item in chain):
        return TransportFailureCategory.CONNECTION
    if any(
        isinstance(item, (requests.exceptions.ChunkedEncodingError, urllib3_exceptions.ProtocolError)) for item in chain
    ):
        return TransportFailureCategory.PROTOCOL
    if isinstance(exception, requests.ConnectionError):
        return TransportFailureCategory.CONNECTION
    return TransportFailureCategory.UNKNOWN


def _is_retryable_sender_exception(exception: BaseException) -> bool:
    return _sender_failure_category(exception) in {
        TransportFailureCategory.TIMEOUT,
        TransportFailureCategory.CONNECTION,
        TransportFailureCategory.INCOMPLETE_RESPONSE,
    }


def _retry_after_seconds(value: str | None, now: datetime) -> float | None:
    if value is None:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value):
        # Avoid unbounded integer conversion, including Python's integer digit limit.
        digits = value.lstrip("0") or "0"
        if len(digits) > 308:
            return math.inf
        return float(digits)
    http_date = (
        r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), [0-9]{2} [A-Z][a-z]{2} [0-9]{4} "
        r"[0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
        r"|(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), "
        r"[0-9]{2}-[A-Z][a-z]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
        r"|(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) [A-Z][a-z]{2} [ 0-9][0-9] "
        r"[0-9]{2}:[0-9]{2}:[0-9]{2} [0-9]{4}"
    )
    if re.fullmatch(http_date, value) is None:
        return None
    try:
        instant = parsedate_to_datetime(value)
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=UTC)
        seconds = (instant - now).total_seconds()
    except (ValueError, TypeError, OverflowError):
        return None
    return seconds if seconds >= 0 else None


class HttpClient:
    """Thread-safe pooled HTTP client with optional policy and process-local quota coordination."""

    def __init__(
        self,
        *,
        sender: Sender = _send_with_requests,
        clock: Clock | None = None,
        sleeper: Sleeper = time.sleep,
        service_policy: EffectiveServicePolicy | None = None,
        coordinator: QuotaCoordinator | None = None,
        wait_budget: CumulativeWaitBudget | None = None,
        account_key: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._sender = sender
        self._uses_default_sender = sender is _send_with_requests
        self._clock = clock if clock is not None else _SystemClock()
        self._sleeper = sleeper
        self._service_policy = service_policy
        self._coordinator = (
            process_quota_coordinator() if coordinator is None and service_policy is not None else coordinator
        )
        if wait_budget is not None:
            self._wait_budget: CumulativeWaitBudget | None = wait_budget
        elif service_policy is not None:
            self._wait_budget = CumulativeWaitBudget(
                limit_seconds=service_policy.max_quota_wait_seconds,
                clock=self._clock,
            )
        else:
            self._wait_budget = None
        self._account_key = None if account_key is None else f"sha256:{opaque_account_slot(account_key)}"
        self._cancel_event = cancel_event
        self._last_attempt_started_at: float | None = None
        self._local = threading.local()
        self._sessions_lock = threading.Lock()
        self._sessions: list[_RequestsSession] = []
        self._closed = False

    def __enter__(self) -> HttpClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        """Close all pooled thread-local HTTP sessions owned by this client."""
        with self._sessions_lock:
            if self._closed:
                return
            self._closed = True
            sessions = list(self._sessions)
            self._sessions.clear()
        for session in sessions:
            with suppress(Exception):
                session.close()

    def _session(self) -> _RequestsSession:
        with self._sessions_lock:
            if self._closed:
                if hasattr(self._local, "session"):
                    delattr(self._local, "session")
                raise RuntimeError("HttpClient is closed")
            session = getattr(self._local, "session", None)
            if session is not None:
                return session
            session = _RequestsSession(service_policy=self._service_policy)
            self._sessions.append(session)
            self._local.session = session
            return session

    def _sleep_interruptibly(self, delay: float) -> None:
        if delay <= 0.0:
            return
        if self._cancel_event is None:
            self._sleeper(delay)
            return
        if self._cancel_event.is_set():
            raise KeyboardInterrupt
        if self._sleeper is time.sleep:
            if self._cancel_event.wait(timeout=delay):
                raise KeyboardInterrupt
            return
        self._sleeper(delay)
        if self._cancel_event.is_set():
            raise KeyboardInterrupt

    def send(self, request: _ExecutableTransportRequest) -> TransportResponse:
        return self._execute(request, destination=None, chunk_size=None)

    def stream_to_file(
        self,
        request: _ExecutableTransportRequest,
        destination: Path,
        *,
        chunk_size: int | None = None,
    ) -> TransportResponse:
        """Stream a successful response body through a hidden temporary file with atomic replace."""
        return self._execute(request, destination=destination, chunk_size=chunk_size)

    def _stream_attempt_with_session(
        self,
        prepared_request: _ExecutableTransportRequest,
        destination: Path,
        *,
        connect_timeout: float,
        read_timeout: float,
        chunk_bytes: int,
    ) -> SenderResponse:
        session = self._session()
        temp_path = destination.parent / f".part-{uuid4().hex}-{destination.name}"
        destination.parent.mkdir(parents=True, exist_ok=True)
        succeeded_2xx = False
        try:
            with session.request(
                prepared_request.method.value,
                prepared_request.url,
                params=dict(prepared_request.params) if prepared_request.params is not None else None,
                headers=dict(prepared_request.headers),
                data=prepared_request.body if prepared_request.method is not HttpMethod.HEAD else None,
                timeout=(connect_timeout, read_timeout),
                allow_redirects=_allow_redirects(prepared_request),
                stream=True,
            ) as response:
                status_code = response.status_code
                content_type = response.headers.get("Content-Type")
                retry_after = response.headers.get("Retry-After")
                rl_headers = _extract_rate_limit_headers(response.headers)
                redirect_hops = len(response.history)
                if not 200 <= status_code < 300:
                    return SenderResponse(
                        b"",
                        status_code,
                        content_type,
                        retry_after,
                        rl_headers,
                        redirect_hops,
                    )
                expected_length: int | None = None
                raw_cl = response.headers.get("Content-Length")
                if raw_cl is not None and raw_cl.strip().isdigit():
                    expected_length = int(raw_cl.strip())
                bytes_written = 0
                with temp_path.open("wb") as handle:
                    for chunk in response.iter_content(chunk_size=chunk_bytes):
                        if self._cancel_event is not None and self._cancel_event.is_set():
                            raise KeyboardInterrupt
                        if chunk:
                            handle.write(chunk)
                            bytes_written += len(chunk)
                content_encoding = response.headers.get("Content-Encoding", "").strip().casefold()
                if (
                    content_encoding in {"", "identity"}
                    and expected_length is not None
                    and bytes_written < expected_length
                ):
                    raise requests.exceptions.ChunkedEncodingError(
                        urllib3_exceptions.ProtocolError(
                            "Response ended prematurely",
                            http.client.IncompleteRead(b"", expected_length - bytes_written),
                        )
                    )
                os.replace(temp_path, destination)
                succeeded_2xx = True
                return SenderResponse(
                    b"",
                    status_code,
                    content_type,
                    retry_after,
                    rl_headers,
                    redirect_hops,
                )
        finally:
            if not succeeded_2xx:
                with suppress(OSError):
                    temp_path.unlink(missing_ok=True)

    def _stream_fallback_with_sender(
        self,
        prepared_request: _ExecutableTransportRequest,
        destination: Path,
        timeout_seconds: float,
    ) -> SenderResponse:
        sent = self._sender(prepared_request, timeout_seconds)
        response = sent if isinstance(sent, SenderResponse) else SenderResponse(*sent)
        if 200 <= response.status_code < 300:
            temp_path = destination.parent / f".part-{uuid4().hex}-{destination.name}"
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                temp_path.write_bytes(response.content)
                os.replace(temp_path, destination)
            finally:
                with suppress(OSError):
                    temp_path.unlink(missing_ok=True)
        return SenderResponse(
            b"",
            response.status_code,
            response.content_type,
            response.retry_after,
            response.rate_limit_headers,
            response.redirect_hops,
        )

    def _execute(
        self,
        request: _ExecutableTransportRequest,
        *,
        destination: Path | None,
        chunk_size: int | None,
    ) -> TransportResponse:
        if isinstance(request, _CredentialTransportRequest) and not _is_authorized_credential_request(request):
            raise TypeError("credential request lacks internal transport authority")
        prepared_request = self._with_policy_headers(request)
        credential_header_names = _request_credential_header_names(prepared_request)
        credential_names = {item.casefold() for item in credential_header_names}
        executed_request = ExecutedRequestEvidence(
            {
                name: value
                for name, value in prepared_request.headers.items()
                if name.casefold() not in credential_names
            },
            credential_header_names,
        )
        replay_safe = request.method in {HttpMethod.GET, HttpMethod.HEAD} or request.replay_safety is ReplaySafety.SAFE

        policy = self._service_policy
        if policy is None and self._coordinator is not None:
            policy = resolve_service_policy(DEFAULT_SERVICE_POLICY, provider_ids=())
        coordinator = self._coordinator
        wait_budget = self._wait_budget
        if coordinator is not None and wait_budget is None and policy is not None:
            wait_budget = CumulativeWaitBudget(limit_seconds=policy.max_quota_wait_seconds, clock=self._clock)

        max_attempts = policy.max_attempts if policy is not None else TRANSPORT_POLICY.max_attempts
        backoff_seconds = policy.backoff_seconds if policy is not None else TRANSPORT_POLICY.backoff_seconds
        timeout_seconds = policy.timeout_seconds if policy is not None else TRANSPORT_POLICY.timeout_seconds
        stream_read_timeout = policy.stream_read_timeout_seconds if policy is not None else timeout_seconds
        retryable_codes = (
            policy.retryable_status_codes if policy is not None else TRANSPORT_POLICY.retryable_status_codes
        )
        max_retry_delay = (
            policy.max_retry_delay_seconds if policy is not None else TRANSPORT_POLICY.max_retry_delay_seconds
        )
        chunk_bytes = (
            chunk_size if chunk_size is not None else (policy.stream_chunk_bytes if policy is not None else 65_536)
        )

        retry_delay = 0.0
        attempt_traces: list[TransportAttempt] = []
        for attempt in range(1, max_attempts + 1):
            if attempt > 1 and retry_delay > 0.0:
                self._sleep_interruptibly(retry_delay)
            retry_delay = backoff_seconds[attempt - 1] if attempt < max_attempts else 0.0

            grant = None
            if coordinator is not None and policy is not None and wait_budget is not None:
                if attempt == 1:
                    grant = take_pregranted_lease(policy.service_id)
                if grant is None:
                    try:
                        grant = coordinator.acquire(
                            policy,
                            budget=wait_budget,
                            account_key=self._account_key,
                            sleeper=None if self._sleeper is time.sleep else self._sleeper,
                            cancel_event=self._cancel_event,
                        )
                    except QuotaExceededError as error:
                        reason = (
                            TransportFailureReason.QUOTA_WAIT_EXCEEDED
                            if error.wait_budget_exceeded
                            else TransportFailureReason.QUOTA_EXHAUSTED
                        )
                        raise TransportFailure(
                            request,
                            reason,
                            attempt - 1,
                            category=TransportFailureCategory.HTTP_STATUS,
                            attempt_traces=tuple(attempt_traces),
                            quota_diagnostics=error.diagnostics,
                        ) from None
            else:
                self._wait_for_rate_limit()

            try:
                try:
                    if destination is not None:
                        if self._uses_default_sender:
                            response = self._stream_attempt_with_session(
                                prepared_request,
                                destination,
                                connect_timeout=timeout_seconds,
                                read_timeout=stream_read_timeout,
                                chunk_bytes=chunk_bytes,
                            )
                        else:
                            response = self._stream_fallback_with_sender(
                                prepared_request,
                                destination,
                                timeout_seconds,
                            )
                    elif self._uses_default_sender:
                        response = _send_with_session(self._session(), prepared_request, timeout_seconds)
                    else:
                        sent = self._sender(prepared_request, timeout_seconds)
                        response = sent if isinstance(sent, SenderResponse) else SenderResponse(*sent)
                except (requests.RequestException, TimeoutError, ConnectionError) as exception:
                    if grant is not None and coordinator is not None:
                        coordinator.record_attempt_completed(
                            grant, status_code=None, policy=policy, now=self._clock.monotonic()
                        )
                    category = _sender_failure_category(exception)
                    attempt_traces.append(
                        TransportAttempt(
                            str(uuid4()),
                            request.url,
                            request.params or {},
                            self._clock.utcnow(),
                            failure_category=category,
                        )
                    )
                    if not _is_retryable_sender_exception(exception):
                        reason = TransportFailureReason.TERMINAL_SENDER_FAILURE
                    elif not replay_safe:
                        reason = TransportFailureReason.REPLAY_UNSAFE
                    elif attempt == max_attempts:
                        reason = TransportFailureReason.RETRY_EXHAUSTED
                    else:
                        continue
                    raise TransportFailure(
                        request, reason, attempt, category=category, attempt_traces=tuple(attempt_traces)
                    ) from exception

                content, status_code, content_type = response.content, response.status_code, response.content_type
                retrieved_at = self._clock.utcnow()
                guidance = _retry_after_seconds(response.retry_after, retrieved_at)
                if grant is not None and coordinator is not None:
                    coordinator.record_attempt_completed(
                        grant,
                        status_code=status_code,
                        rate_limit_headers=response.rate_limit_headers,
                        retry_after_seconds=(
                            guidance
                            if (status_code == 429 and guidance is not None and math.isfinite(guidance))
                            else None
                        ),
                        redirect_hops=response.redirect_hops,
                        policy=policy,
                        now=self._clock.monotonic(),
                    )
            finally:
                if grant is not None and coordinator is not None:
                    coordinator.release(grant)

            attempt_traces.append(
                TransportAttempt(
                    str(uuid4()),
                    request.url,
                    request.params or {},
                    retrieved_at,
                    status_code=status_code,
                    content_type=content_type,
                    failure_category=TransportFailureCategory.HTTP_STATUS if status_code >= 400 else None,
                )
            )
            received = TransportResponse(
                content=content,
                status_code=status_code,
                retrieved_at=retrieved_at,
                content_type=content_type,
                url=request.url,
                request_parameters={} if request.params is None else request.params,
                applied_credential_header_names=credential_header_names,
                executed_request=executed_request,
                attempts=attempt,
                attempt_traces=tuple(attempt_traces),
            )
            if status_code not in retryable_codes:
                return received
            if not replay_safe or attempt == max_attempts:
                if status_code == 429 and guidance is None and policy is not None:
                    fb = policy.rate_limit_feedback
                    if fb is not None and not fb.reset_timing_known and wait_budget is not None:
                        diag = QuotaDiagnostics(
                            service_id=policy.service_id,
                            scope_label=f"service:{policy.service_id}",
                            reason="Publisher returned HTTP 429 without Retry-After and reset timing is unknown.",
                            required_wait_seconds=None,
                            remaining_wait_seconds=wait_budget.remaining(self._clock.monotonic()),
                            quota_wait_limit_seconds=wait_budget.limit_seconds,
                            reset_timing_known=False,
                        )
                        raise TransportFailure(
                            request,
                            TransportFailureReason.QUOTA_EXHAUSTED,
                            attempt,
                            status_code=status_code,
                            category=TransportFailureCategory.HTTP_STATUS,
                            response=received,
                            quota_diagnostics=diag,
                        )
                raise TransportFailure(
                    request,
                    TransportFailureReason.RETRY_EXHAUSTED if replay_safe else TransportFailureReason.REPLAY_UNSAFE,
                    attempt,
                    status_code=status_code,
                    category=TransportFailureCategory.HTTP_STATUS,
                    response=received,
                )
            if status_code == 429 and coordinator is not None and wait_budget is not None and policy is not None:
                if guidance is not None:
                    if not math.isfinite(guidance):
                        raise TransportFailure(
                            request,
                            TransportFailureReason.RETRY_DELAY_EXCEEDED,
                            attempt,
                            status_code=status_code,
                            category=TransportFailureCategory.HTTP_STATUS,
                            response=received,
                        )
                    now = self._clock.monotonic()
                    if wait_budget.would_exceed(guidance, now):
                        rem = wait_budget.remaining(now)
                        diag = QuotaDiagnostics(
                            service_id=policy.service_id,
                            scope_label=f"service:{policy.service_id}",
                            reason=(
                                f"Publisher HTTP 429 Retry-After={guidance:g}s exceeds remaining max_quota_wait "
                                f"allowance ({_format_wait_allowance(rem)})."
                            ),
                            required_wait_seconds=guidance,
                            remaining_wait_seconds=rem,
                            quota_wait_limit_seconds=wait_budget.limit_seconds,
                            reset_timing_known=True,
                            wait_cause=f"Publisher HTTP 429 Retry-After={guidance:g}s",
                        )
                        raise TransportFailure(
                            request,
                            TransportFailureReason.QUOTA_WAIT_EXCEEDED,
                            attempt,
                            status_code=status_code,
                            category=TransportFailureCategory.HTTP_STATUS,
                            response=received,
                            quota_diagnostics=diag,
                        )
                    retry_delay = 0.0
                else:
                    fb = policy.rate_limit_feedback
                    if fb is not None and not fb.reset_timing_known:
                        rem = wait_budget.remaining(self._clock.monotonic())
                        diag = QuotaDiagnostics(
                            service_id=policy.service_id,
                            scope_label=f"service:{policy.service_id}",
                            reason="Publisher returned HTTP 429 without Retry-After and reset timing is unknown.",
                            required_wait_seconds=None,
                            remaining_wait_seconds=rem,
                            quota_wait_limit_seconds=wait_budget.limit_seconds,
                            reset_timing_known=False,
                        )
                        raise TransportFailure(
                            request,
                            TransportFailureReason.QUOTA_EXHAUSTED,
                            attempt,
                            status_code=status_code,
                            category=TransportFailureCategory.HTTP_STATUS,
                            response=received,
                            quota_diagnostics=diag,
                        )
            elif guidance is not None:
                if guidance > max_retry_delay:
                    raise TransportFailure(
                        request,
                        TransportFailureReason.RETRY_DELAY_EXCEEDED,
                        attempt,
                        status_code=status_code,
                        category=TransportFailureCategory.HTTP_STATUS,
                        response=received,
                    )
                retry_delay = max(retry_delay, guidance)

        raise AssertionError("retry loop exhausted without a terminal result")

    @staticmethod
    def _with_policy_headers(request: _ExecutableTransportRequest) -> _ExecutableTransportRequest:
        headers = dict(request.headers)
        if any(name.lower() == "user-agent" for name in headers):
            raise ValueError("Source request must not provide a User-Agent header")
        headers["User-Agent"] = TRANSPORT_POLICY.user_agent
        if isinstance(request, _CredentialTransportRequest):
            public = TransportRequest(
                request.method, request.url, request.params, {}, request.body, replay_safety=request.replay_safety
            )
            return _make_credential_transport_request(
                public,
                headers,
                request.credential_header_names,
                redirect_policy=request.redirect_policy,
            )
        return TransportRequest(
            request.method,
            request.url,
            request.params,
            headers,
            request.body,
            request.redirect_policy,
            request.replay_safety,
        )

    def _wait_for_rate_limit(self) -> None:
        now = self._clock.monotonic()
        if self._last_attempt_started_at is not None:
            elapsed = now - self._last_attempt_started_at
            remaining = TRANSPORT_POLICY.minimum_interval_seconds - elapsed
            if remaining > 0:
                self._sleeper(remaining)
                now = self._clock.monotonic()
        self._last_attempt_started_at = now


@runtime_checkable
class AuthenticationCapability(Protocol):
    """Report whether credentials are scoped to one exact request origin."""

    def can_authenticate(self, url: str) -> bool: ...


@dataclass(frozen=True, slots=True, repr=False)
class CredentialHeader:
    """One redacted credential header scoped to exact HTTP origins."""

    name: str
    _value: str
    origins: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or re.fullmatch(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+", self.name) is None:
            raise TypeError("credential header name must use the HTTP field-name token grammar")
        if not isinstance(self._value, str) or re.fullmatch(r"[\x20-\x7e]+", self._value) is None:
            raise TypeError("credential header value must contain only visible ASCII or spaces")
        if not isinstance(self.origins, tuple) or not self.origins:
            raise TypeError("credential origins must be a non-empty tuple")
        normalized = tuple(_credential_origin(value) for value in self.origins)
        if len(normalized) != len(set(normalized)):
            raise ValueError("credential origins must be unique")
        object.__setattr__(self, "origins", normalized)

    def __repr__(self) -> str:
        return f"CredentialHeader(name={self.name!r}, value=[REDACTED], origins={self.origins!r})"


@dataclass(frozen=True, slots=True)
class _CredentialSendFailure:
    reason: TransportFailureReason
    attempts: int
    status_code: int | None
    category: TransportFailureCategory = TransportFailureCategory.UNKNOWN
    response: TransportResponse | None = None
    attempt_traces: tuple[TransportAttempt, ...] = ()
    quota_diagnostics: QuotaDiagnostics | None = None


class _CredentialContractFailure(StrEnum):
    FATAL = "fatal"


@dataclass(frozen=True, slots=True, repr=False)
class AuthenticatedTransport:
    """Apply credentials only to requests matching their exact origin scope."""

    transport: Transport
    credentials: tuple[CredentialHeader, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.credentials, tuple) or not self.credentials:
            raise TypeError("credentials must be a non-empty tuple of CredentialHeader values")
        if not all(isinstance(value, CredentialHeader) for value in self.credentials):
            raise TypeError("credentials must contain only CredentialHeader values")
        for index, credential in enumerate(self.credentials):
            for other in self.credentials[index + 1 :]:
                if credential.name.lower() == other.name.lower() and set(credential.origins) & set(other.origins):
                    raise ValueError("credential header names must be unique within each origin scope")

    def __repr__(self) -> str:
        names = tuple(value.name for value in self.credentials)
        return f"AuthenticatedTransport(transport=[REDACTED], credential_headers={names!r}, values=[REDACTED])"

    def can_authenticate(self, url: str) -> bool:
        origin = _request_origin(url)
        return any(origin in credential.origins for credential in self.credentials)

    def close(self) -> None:
        close_transport(self.transport)

    def send(self, request: TransportRequest) -> TransportResponse:
        sanitized_request = _sanitize_if_request_contains_credentials(request, self.credentials)
        if sanitized_request is not None:
            request = sanitized_request
            raise TransportFailure(request, TransportFailureReason.TERMINAL_SENDER_FAILURE, 1) from None
        origin = _transport_request_origin(request)
        applicable = tuple(credential for credential in self.credentials if origin in credential.origins)
        if not applicable:
            failure = None
            try:
                result = self.transport.send(request)
            except TransportFailure as error:
                failure = _CredentialSendFailure(
                    error.reason,
                    error.attempts,
                    error.status_code,
                    error.category,
                    error.response,
                    error.attempt_traces,
                    error.quota_diagnostics,
                )
                result = error.response
            if result is not None and _response_contains_credentials(result, self.credentials):
                status_code = result.status_code
                attempts = result.attempts
                result = None
                failure = None
                request = _sanitized_request_for_credentials(request, self.credentials)
                raise TransportFailure(
                    request,
                    TransportFailureReason.RETAINED_METADATA_UNSAFE,
                    attempts,
                    status_code=status_code,
                ) from None
            if failure is not None:
                if _attempts_contain_credentials(failure.attempt_traces, self.credentials):
                    raise TransportFailure(
                        request,
                        TransportFailureReason.RETAINED_METADATA_UNSAFE,
                        failure.attempts,
                        status_code=failure.status_code,
                    ) from None
                raise TransportFailure(
                    request,
                    failure.reason,
                    failure.attempts,
                    status_code=failure.status_code,
                    category=failure.category,
                    response=result,
                    attempt_traces=failure.attempt_traces,
                    quota_diagnostics=failure.quota_diagnostics,
                ) from None
            assert result is not None
            return result
        existing = {name.lower() for name in request.headers}
        names = tuple(value.name.lower() for value in applicable)
        if len(names) != len(set(names)):
            raise ValueError("applicable credential header names must be unique case-insensitively")
        collisions = tuple(value.name for value in applicable if value.name.lower() in existing)
        if collisions:
            request = _sanitized_source_request(
                request,
                remove_names=tuple(value.name for value in applicable),
                forbidden_values=_credential_redaction_values(applicable),
            )
            raise ValueError(f"source request already provides credential header: {collisions[0]}") from None
        if _request_contains_values(request, _credential_redaction_values(applicable)):
            request = _sanitized_source_request(
                request,
                forbidden_values=_credential_redaction_values(applicable),
            )
            raise ValueError("source request ordinary header contains a credential value") from None
        result = _send_with_credentials(self.transport, request, applicable)
        if result is _CredentialContractFailure.FATAL:
            raise FatalContractError("Authenticated transport contract failed") from None
        failure = result if isinstance(result, _CredentialSendFailure) else None
        if failure is not None and _attempts_contain_credentials(failure.attempt_traces, self.credentials):
            attempts, status_code = failure.attempts, failure.status_code
            result = None
            failure = None
            raise TransportFailure(
                request, TransportFailureReason.RETAINED_METADATA_UNSAFE, attempts, status_code=status_code
            ) from None
        if failure is not None and failure.response is not None:
            result = failure.response
        if isinstance(result, TransportResponse):
            names = tuple(value.name for value in applicable)
            evidence = result.executed_request or ExecutedRequestEvidence(request.headers, names)
            unsafe = _response_contains_credentials(result, self.credentials)
            if unsafe:
                status_code = result.status_code
                attempts = result.attempts
                result = None
                failure = None
                evidence = ExecutedRequestEvidence({}, names)
                request = _sanitized_request_for_credentials(request, applicable)
                raise TransportFailure(
                    request,
                    TransportFailureReason.RETAINED_METADATA_UNSAFE,
                    attempts,
                    status_code=status_code,
                ) from None
            if evidence.credential_header_names != tuple(sorted(names, key=lambda name: (name.casefold(), name))):
                attempts = result.attempts
                result = None
                failure = None
                evidence = ExecutedRequestEvidence({}, names)
                request = _sanitized_request_for_credentials(request, applicable)
                raise TransportFailure(
                    request,
                    TransportFailureReason.TERMINAL_SENDER_FAILURE,
                    attempts,
                ) from None
            retained = replace(
                result,
                applied_credential_header_names=names,
                executed_request=evidence,
            )
            if failure is None:
                return retained
            result = replace(failure, response=retained)
        request = _sanitized_source_request(
            request,
            forbidden_values=_credential_redaction_values(applicable),
        )
        raise TransportFailure(
            request,
            result.reason,
            result.attempts,
            status_code=result.status_code,
            category=result.category,
            response=result.response,
            attempt_traces=result.attempt_traces,
            quota_diagnostics=result.quota_diagnostics,
        ) from None

    def stream_to_file(
        self,
        request: TransportRequest,
        destination: Path,
        *,
        chunk_size: int | None = None,
    ) -> TransportResponse:
        sanitized_request = _sanitize_if_request_contains_credentials(request, self.credentials)
        if sanitized_request is not None:
            request = sanitized_request
            raise TransportFailure(request, TransportFailureReason.TERMINAL_SENDER_FAILURE, 1) from None
        origin = _transport_request_origin(request)
        applicable = tuple(credential for credential in self.credentials if origin in credential.origins)
        if not applicable:
            failure: _CredentialSendFailure | None = None
            try:
                if isinstance(self.transport, HttpClient):
                    result = self.transport.stream_to_file(request, destination, chunk_size=chunk_size)
                else:
                    sent = self.transport.send(request)
                    if 200 <= sent.status_code < 300:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        temp = destination.parent / f".part-{uuid4().hex}-{destination.name}"
                        try:
                            temp.write_bytes(sent.content)
                            os.replace(temp, destination)
                        finally:
                            with suppress(OSError):
                                temp.unlink(missing_ok=True)
                    result = replace(sent, content=b"")
            except TransportFailure as error:
                failure = _CredentialSendFailure(
                    error.reason,
                    error.attempts,
                    error.status_code,
                    error.category,
                    error.response,
                    error.attempt_traces,
                    error.quota_diagnostics,
                )
                result = error.response
            if result is not None and _response_contains_credentials(result, self.credentials):
                with suppress(OSError):
                    destination.unlink(missing_ok=True)
                request = _sanitized_request_for_credentials(request, self.credentials)
                raise TransportFailure(
                    request,
                    TransportFailureReason.RETAINED_METADATA_UNSAFE,
                    result.attempts,
                    status_code=result.status_code,
                ) from None
            if failure is not None:
                if _attempts_contain_credentials(failure.attempt_traces, self.credentials):
                    with suppress(OSError):
                        destination.unlink(missing_ok=True)
                    raise TransportFailure(
                        request,
                        TransportFailureReason.RETAINED_METADATA_UNSAFE,
                        failure.attempts,
                        status_code=failure.status_code,
                    ) from None
                raise TransportFailure(
                    request,
                    failure.reason,
                    failure.attempts,
                    status_code=failure.status_code,
                    category=failure.category,
                    response=result,
                    attempt_traces=failure.attempt_traces,
                    quota_diagnostics=failure.quota_diagnostics,
                ) from None
            assert result is not None
            return result

        existing = {name.lower() for name in request.headers}
        names_lower = tuple(value.name.lower() for value in applicable)
        if len(names_lower) != len(set(names_lower)):
            raise ValueError("applicable credential header names must be unique case-insensitively")
        collisions = tuple(value.name for value in applicable if value.name.lower() in existing)
        if collisions:
            request = _sanitized_source_request(
                request,
                remove_names=tuple(value.name for value in applicable),
                forbidden_values=_credential_redaction_values(applicable),
            )
            raise ValueError(f"source request already provides credential header: {collisions[0]}") from None
        if _request_contains_values(request, _credential_redaction_values(applicable)):
            request = _sanitized_source_request(
                request,
                forbidden_values=_credential_redaction_values(applicable),
            )
            raise ValueError("source request ordinary header contains a credential value") from None
        headers = dict(request.headers)
        headers.update((value.name, value._value) for value in applicable)
        authenticated = _make_credential_transport_request(
            request,
            headers,
            tuple(value.name for value in applicable),
            redirect_policy=RedirectPolicy.REFUSE,
        )
        cred_failure: _CredentialSendFailure | None = None
        try:
            if isinstance(self.transport, HttpClient):
                result = self.transport.stream_to_file(authenticated, destination, chunk_size=chunk_size)
            else:
                sent = self.transport.send(authenticated)
                if 200 <= sent.status_code < 300:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    temp = destination.parent / f".part-{uuid4().hex}-{destination.name}"
                    try:
                        temp.write_bytes(sent.content)
                        os.replace(temp, destination)
                    finally:
                        with suppress(OSError):
                            temp.unlink(missing_ok=True)
                result = replace(sent, content=b"")
        except TransportFailure as error:
            cred_failure = _CredentialSendFailure(
                error.reason,
                error.attempts,
                error.status_code,
                error.category,
                error.response,
                error.attempt_traces,
                error.quota_diagnostics,
            )
            result = error.response
        if cred_failure is not None and _attempts_contain_credentials(cred_failure.attempt_traces, self.credentials):
            with suppress(OSError):
                destination.unlink(missing_ok=True)
            raise TransportFailure(
                request,
                TransportFailureReason.RETAINED_METADATA_UNSAFE,
                cred_failure.attempts,
                status_code=cred_failure.status_code,
            ) from None
        if result is not None:
            names = tuple(value.name for value in applicable)
            evidence = result.executed_request or ExecutedRequestEvidence(request.headers, names)
            if _response_contains_credentials(result, self.credentials):
                with suppress(OSError):
                    destination.unlink(missing_ok=True)
                request = _sanitized_request_for_credentials(request, applicable)
                raise TransportFailure(
                    request,
                    TransportFailureReason.RETAINED_METADATA_UNSAFE,
                    result.attempts,
                    status_code=result.status_code,
                ) from None
            if 300 <= result.status_code < 400:
                with suppress(OSError):
                    destination.unlink(missing_ok=True)
                raise TransportFailure(
                    request,
                    TransportFailureReason.REDIRECT_REFUSED,
                    result.attempts,
                    status_code=result.status_code,
                    category=TransportFailureCategory.HTTP_STATUS,
                    attempt_traces=result.attempt_traces,
                ) from None
            if evidence.credential_header_names != tuple(sorted(names, key=lambda name: (name.casefold(), name))):
                with suppress(OSError):
                    destination.unlink(missing_ok=True)
                request = _sanitized_request_for_credentials(request, applicable)
                raise TransportFailure(
                    request,
                    TransportFailureReason.TERMINAL_SENDER_FAILURE,
                    result.attempts,
                ) from None
            retained = replace(
                result,
                content=b"",
                applied_credential_header_names=names,
                executed_request=evidence,
            )
            if cred_failure is None:
                return retained
            cred_failure = replace(cred_failure, response=retained)
        assert cred_failure is not None
        request = _sanitized_source_request(
            request,
            forbidden_values=_credential_redaction_values(applicable),
        )
        raise TransportFailure(
            request,
            cred_failure.reason,
            cred_failure.attempts,
            status_code=cred_failure.status_code,
            category=cred_failure.category,
            response=cred_failure.response,
            attempt_traces=cred_failure.attempt_traces,
            quota_diagnostics=cred_failure.quota_diagnostics,
        ) from None


def _send_with_credentials(
    transport: Transport,
    request: TransportRequest,
    credentials: tuple[CredentialHeader, ...],
) -> TransportResponse | _CredentialSendFailure | _CredentialContractFailure:
    headers = dict(request.headers)
    headers.update((value.name, value._value) for value in credentials)
    authenticated = _make_credential_transport_request(
        request,
        headers,
        tuple(value.name for value in credentials),
        redirect_policy=RedirectPolicy.REFUSE,
    )
    try:
        response = transport.send(authenticated)
        if 300 <= response.status_code < 400:
            return _CredentialSendFailure(
                TransportFailureReason.REDIRECT_REFUSED,
                response.attempts,
                response.status_code,
                TransportFailureCategory.HTTP_STATUS,
                response,
                response.attempt_traces,
            )
        return response
    except TransportFailure as error:
        return _CredentialSendFailure(
            error.reason,
            error.attempts,
            error.status_code,
            error.category,
            error.response,
            error.attempt_traces,
            error.quota_diagnostics,
        )
    except Exception:
        return _CredentialContractFailure.FATAL


def _request_credential_header_names(request: _ExecutableTransportRequest) -> tuple[str, ...]:
    if isinstance(request, _CredentialTransportRequest):
        if not _is_authorized_credential_request(request):
            raise TypeError("credential request lacks internal transport authority")
        return request.credential_header_names
    return ()


def _validated_public_headers(headers: Mapping[str, str]) -> tuple[dict[str, str], str | None]:
    if not isinstance(headers, Mapping):
        return {}, "request headers must be a mapping"
    names = tuple(name for name in headers if isinstance(name, str))
    folded = tuple(name.casefold() for name in names)
    if len(folded) != len(set(folded)):
        return {}, "request header names must be unique case-insensitively"
    if "user-agent" in folded:
        for name, value in headers.items():
            if isinstance(name, str) and name.casefold() == "user-agent" and value != TRANSPORT_POLICY.user_agent:
                return {}, "Source request must not provide a User-Agent header"
    try:
        return _safe_ordinary_headers(headers), None
    except TypeError:
        return {}, "request headers must have HTTP-token string names and string values"
    except ValueError:
        if any(isinstance(value, str) and re.fullmatch(r"[\x20-\x7e]+", value) is None for value in headers.values()):
            return {}, "request header values must contain only visible ASCII or spaces"
        return {}, "request headers must be explicitly safe ordinary metadata"


def _credential_redaction_values(credentials: tuple[CredentialHeader, ...]) -> tuple[str, ...]:
    """Protect both a complete authentication header and its source token.

    Publishers can echo a token without its HTTP authentication scheme. Such an
    echo must not become observation bytes, retained metadata, or diagnostics.
    """
    values: list[str] = []
    for credential in credentials:
        values.append(credential._value)
        scheme, separator, token = credential._value.partition(" ")
        if (
            credential.name.casefold() == "authorization"
            and scheme.casefold() in {"token", "bearer"}
            and separator
            and token
        ):
            values.append(token)
    return tuple(dict.fromkeys(values))


def _response_contains_credentials(response: TransportResponse, credentials: tuple[CredentialHeader, ...]) -> bool:
    return _response_contains_values(response, _credential_redaction_values(credentials))


def _sanitized_request_for_credentials(
    request: TransportRequest, credentials: tuple[CredentialHeader, ...]
) -> TransportRequest:
    return _sanitized_source_request(request, forbidden_values=_credential_redaction_values(credentials))


_PERCENT_TRIPLET = re.compile(rb"%[0-9A-Fa-f]{2}")
_MALFORMED_PERCENT = re.compile(rb"%(?![0-9A-Fa-f]{2})")
_MAX_PERCENT_DECODE_DEPTH = 8


def _encoded_candidate_contains_values(
    candidate: str | bytes,
    values: tuple[str, ...],
    *,
    refuse_malformed: bool,
) -> bool:
    from urllib.parse import unquote_to_bytes

    current = candidate.encode("utf-8") if isinstance(candidate, str) else candidate
    secrets = tuple(value.encode("utf-8") for value in values if value)
    for _ in range(_MAX_PERCENT_DECODE_DEPTH):
        if any(secret in current for secret in secrets):
            return True
        if refuse_malformed and _MALFORMED_PERCENT.search(current):
            return True
        decoded = unquote_to_bytes(current.replace(b"+", b" "))
        if decoded == current:
            return False
        current = decoded
    return bool(_PERCENT_TRIPLET.search(current)) or any(secret in current for secret in secrets)


def _request_contains_values(request: TransportRequest, values: tuple[str, ...]) -> bool:
    strict_form_candidates: tuple[str | bytes, ...] = (
        request.url,
        *(str(name) for name in (request.params or {})),
        *(str(value) for value in (request.params or {}).values()),
    )
    content_type = next((value for name, value in request.headers.items() if name.casefold() == "content-type"), "")
    body_is_form = content_type.partition(";")[0].strip().casefold() == "application/x-www-form-urlencoded"
    metadata_candidates: tuple[str | bytes, ...] = (
        request.method.value,
        *request.headers.keys(),
        *request.headers.values(),
        *((request.body,) if request.body is not None and not body_is_form else ()),
    )
    if request.body is not None and body_is_form:
        strict_form_candidates = (*strict_form_candidates, request.body)
    return any(
        _encoded_candidate_contains_values(candidate, values, refuse_malformed=True)
        for candidate in strict_form_candidates
    ) or any(
        _encoded_candidate_contains_values(candidate, values, refuse_malformed=False)
        for candidate in metadata_candidates
    )


def _attempt_retained_text(trace: TransportAttempt) -> tuple[str, ...]:
    return (
        trace.url,
        trace.content_type or "",
        *(str(name) for name in trace.request_parameters),
        *(str(value) for value in trace.request_parameters.values()),
    )


def _attempts_contain_credentials(
    traces: tuple[TransportAttempt, ...], credentials: tuple[CredentialHeader, ...]
) -> bool:
    values = _credential_redaction_values(credentials)
    return any(
        _encoded_candidate_contains_values(candidate, values, refuse_malformed=False)
        for trace in traces
        for candidate in _attempt_retained_text(trace)
    )


def _response_contains_values(response: TransportResponse, values: tuple[str, ...]) -> bool:
    retained_text: list[str] = [
        response.url,
        response.content_type or "",
        *(str(name) for name in response.request_parameters),
        *(str(value) for value in response.request_parameters.values()),
        *response.applied_credential_header_names,
    ]
    if response.executed_request is not None:
        retained_text.extend(response.executed_request.ordinary_headers.keys())
        retained_text.extend(response.executed_request.ordinary_headers.values())
        retained_text.extend(response.executed_request.credential_header_names)
    for trace in response.attempt_traces:
        retained_text.extend(_attempt_retained_text(trace))
    for call in response.prerequisite_calls:
        retained_text.extend(
            (
                call.method.value,
                call.url,
                *call.ordinary_headers.keys(),
                *call.ordinary_headers.values(),
                *call.credential_header_names,
                *(str(name) for name in (call.request_parameters or {})),
                *(str(value) for value in (call.request_parameters or {}).values()),
                call.request_body_shape.value,
                str(call.status_code),
                call.retrieved_at.isoformat(),
                call.content_type or "",
                call.response_disposition.value,
            )
        )
    return any(
        _encoded_candidate_contains_values(candidate, values, refuse_malformed=False)
        for candidate in (*retained_text, response.content)
    )


def _sanitize_if_request_contains_credentials(
    request: TransportRequest, credentials: tuple[CredentialHeader, ...]
) -> TransportRequest | None:
    values = _credential_redaction_values(credentials)
    if not _request_contains_values(request, values):
        return None
    return _sanitized_source_request(request, forbidden_values=values)


def _sanitized_source_request(
    request: _ExecutableTransportRequest,
    *,
    remove_names: tuple[str, ...] = (),
    forbidden_values: tuple[str, ...] = (),
) -> TransportRequest:
    removed = {name.casefold() for name in (*remove_names, *_request_credential_header_names(request))}
    safe_url = (
        "https://redacted.invalid"
        if _encoded_candidate_contains_values(request.url, forbidden_values, refuse_malformed=True)
        else request.url
    )
    safe_params = {
        name: value
        for name, value in (request.params or {}).items()
        if not _encoded_candidate_contains_values(str(name), forbidden_values, refuse_malformed=True)
        and not _encoded_candidate_contains_values(str(value), forbidden_values, refuse_malformed=True)
    }
    safe_headers = {
        name: value
        for name, value in request.headers.items()
        if name.casefold() not in removed
        and not _encoded_candidate_contains_values(name, forbidden_values, refuse_malformed=False)
        and not _encoded_candidate_contains_values(value, forbidden_values, refuse_malformed=False)
    }
    content_type = next((value for name, value in request.headers.items() if name.casefold() == "content-type"), "")
    body_is_form = content_type.partition(";")[0].strip().casefold() == "application/x-www-form-urlencoded"
    safe_body = (
        None
        if request.body is not None
        and _encoded_candidate_contains_values(request.body, forbidden_values, refuse_malformed=body_is_form)
        else request.body
    )
    return TransportRequest(
        request.method,
        safe_url,
        safe_params or None,
        safe_headers,
        safe_body,
        request.redirect_policy,
        request.replay_safety,
    )


def _validated_header_names(names: tuple[str, ...], *, kind: str) -> tuple[str, ...]:
    if not isinstance(names, tuple) or any(
        not isinstance(name, str) or _HTTP_FIELD_NAME.fullmatch(name) is None for name in names
    ):
        raise TypeError(f"{kind} header names must be an HTTP-token tuple")
    ordered = tuple(sorted(names, key=lambda name: (name.casefold(), name)))
    if len({name.casefold() for name in ordered}) != len(ordered):
        raise ValueError(f"{kind} header names must be unique case-insensitively")
    return ordered


def _safe_ordinary_headers(headers: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(headers, Mapping):
        raise TypeError("ordinary request headers must be a mapping")
    result: dict[str, str] = {}
    seen: set[str] = set()
    for name, value in headers.items():
        if not isinstance(name, str) or _HTTP_FIELD_NAME.fullmatch(name) is None or not isinstance(value, str):
            raise TypeError("ordinary request headers must have HTTP-token string names and string values")
        folded = name.casefold()
        if folded in seen:
            raise ValueError("ordinary request header names must be unique case-insensitively")
        if folded not in _SAFE_ORDINARY_HEADER_NAMES:
            raise ValueError(f"request header is not explicitly safe ordinary metadata: {name}")
        if len(value) > 1024 or re.fullmatch(r"[\x20-\x7e]+", value) is None:
            raise ValueError("ordinary request header value is ambiguous or too large")
        if folded == "user-agent" and value != TRANSPORT_POLICY.user_agent:
            raise ValueError("only the engine User-Agent is safe ordinary metadata")
        result[name] = value
        seen.add(folded)
    return dict(sorted(result.items(), key=lambda item: (item[0].casefold(), item[0])))


def _credential_origin(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("credential origin must be a string")
    split = urlsplit(value)
    if split.scheme.lower() not in {"http", "https"} or split.hostname is None:
        raise ValueError("credential origin must use http or https with an authority")
    if (
        split.username is not None
        or split.password is not None
        or split.netloc.endswith(":")
        or not split.hostname.isascii()
        or split.query
        or split.fragment
        or split.path not in {"", "/"}
    ):
        raise ValueError("credential origin must contain only scheme and authority")
    try:
        port = split.port
    except ValueError as error:
        raise ValueError("credential origin has an invalid port") from error
    scheme = split.scheme.lower()
    default_port = 80 if scheme == "http" else 443
    normalized_port = None if port == default_port else port
    authority = _serialize_authority(split.hostname.lower(), normalized_port)
    return f"{scheme}://{authority}"


def _transport_request_origin(request: TransportRequest) -> str:
    origin = None
    with suppress(ValueError):
        origin = _request_origin(request.url)
    if origin is None:
        trace = TransportAttempt(
            str(uuid4()),
            request.url,
            request.params or {},
            datetime.now(UTC),
            failure_category=TransportFailureCategory.INVALID_REQUEST,
        )
        raise TransportFailure(
            request,
            TransportFailureReason.TERMINAL_SENDER_FAILURE,
            1,
            category=TransportFailureCategory.INVALID_REQUEST,
            attempt_traces=(trace,),
        ) from None
    return origin


def _request_origin(url: str) -> str:
    split = urlsplit(url)
    if (
        split.scheme.lower() not in {"http", "https"}
        or split.hostname is None
        or split.username is not None
        or split.password is not None
        or split.netloc.endswith(":")
        or not split.hostname.isascii()
    ):
        raise ValueError("request URL has no safe HTTP origin")
    try:
        port = split.port
    except ValueError as error:
        raise ValueError("request URL has an invalid port") from error
    scheme = split.scheme.lower()
    default_port = 80 if scheme == "http" else 443
    normalized_port = None if port == default_port else port
    authority = _serialize_authority(split.hostname.lower(), normalized_port)
    return f"{scheme}://{authority}"


def _serialize_authority(hostname: str, port: int | None) -> str:
    host = f"[{hostname}]" if ":" in hostname else hostname
    return host if port is None else f"{host}:{port}"


def build_publisher_transport(
    policy: EffectiveServicePolicy,
    *,
    credential_values: Mapping[str, str] = MappingProxyType({}),
    credential_bindings: tuple[CredentialHeaderBinding, ...] = (),
    exchange_spec: ExchangeSpec | None = None,
    exchange_bindings: tuple[CredentialHeaderBinding, ...] = (),
    coordinator: ProcessQuotaCoordinator | QuotaCoordinator | None = None,
    wait_budget: CumulativeWaitBudget | None = None,
    clock: Clock | None = None,
    sleeper: Sleeper = time.sleep,
    cancel_event: threading.Event | None = None,
) -> Transport:
    """Build a pooled, policy-bound, and optionally credentialed publisher transport."""
    resolved_coordinator = process_quota_coordinator() if coordinator is None else coordinator
    resolved_clock = _SystemClock() if clock is None else clock
    resolved_budget = (
        wait_budget
        if wait_budget is not None
        else CumulativeWaitBudget(limit_seconds=policy.max_quota_wait_seconds, clock=resolved_clock)
    )
    account_key: str | None = None
    if exchange_spec is not None and exchange_bindings:
        ex_pairs = sorted(
            (b.variable, credential_values[b.variable]) for b in exchange_bindings if b.variable in credential_values
        )
        if ex_pairs:
            account_key = f"sha256:{opaque_account_slot('\0'.join(f'{k}={v}' for k, v in ex_pairs))}"
    elif credential_bindings:
        hdr_pairs = sorted(
            (b.variable, credential_values[b.variable]) for b in credential_bindings if b.variable in credential_values
        )
        if hdr_pairs:
            account_key = f"sha256:{opaque_account_slot('\0'.join(f'{k}={v}' for k, v in hdr_pairs))}"

    base = HttpClient(
        clock=resolved_clock,
        sleeper=sleeper,
        service_policy=policy,
        coordinator=resolved_coordinator,
        wait_budget=resolved_budget,
        account_key=account_key,
        cancel_event=cancel_event,
    )
    if exchange_spec is not None and exchange_bindings:
        from rivretrieve._internal.authentication import CredentialExchangeTransport, process_token_cache

        headers = tuple(
            CredentialHeader(binding.header, credential_values[binding.variable], binding.origins)
            for binding in exchange_bindings
            if binding.variable in credential_values
        )
        if not headers:
            return base
        return CredentialExchangeTransport(
            base,
            headers,
            exchange_spec,
            resolved_clock,
            process_token_cache(),
        )
    bindings = tuple(binding for binding in credential_bindings if binding.variable in credential_values)
    if not bindings:
        return base
    return AuthenticatedTransport(
        base,
        tuple(
            CredentialHeader(binding.header, credential_values[binding.variable], binding.origins)
            for binding in bindings
        ),
    )


def close_transport(transport: object) -> None:
    """Release pooled resources owned by ``transport`` and any wrapped inner transports."""
    seen: set[int] = set()
    current: object | None = transport
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, HttpClient):
            current.close()
            return
        inner = getattr(current, "transport", None)
        if inner is None:
            inner = getattr(current, "_transport", None)
        if inner is None:
            close_fn = getattr(current, "close", None)
            if callable(close_fn):
                close_fn()
            return
        current = inner
