"""Three-layer publisher request policy declarations, resolution, and public inspection."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import cast
from urllib.parse import urlsplit  # noqa: TID251 - URL origin validation only; no network access

import polars as pl
from dotenv import dotenv_values

_COORDINATED_SCOPE_STATEMENT = (
    "Process-local coordination within one Python process. It coordinates attempts "
    "observed inside this process across live retrieval, bulk downloads, observation recording, "
    "and maintained capture commands. It does not persist usage across process restarts and cannot "
    "observe unrelated software or other processes or machines sharing an IP address or account. "
    "Local reservations do not guarantee that a publisher will accept a request."
)

_ENV_MAX_QUOTA_WAIT = "RIVRETRIEVE_MAX_QUOTA_WAIT"
_ENV_MAX_IN_FLIGHT = "RIVRETRIEVE_MAX_IN_FLIGHT"


class ConstraintBasis(StrEnum):
    """Reason and authority behind an effective policy value or quota limit."""

    ESTABLISHED_PUBLISHER_RESTRICTION = "established_publisher_restriction"
    CORRECTNESS_BOUND = "correctness_bound"
    OPERATING_RECOMMENDATION = "operating_recommendation"
    CALLER_PREFERENCE = "caller_preference"
    ACCOUNT_ALLOWANCE = "account_allowance"


class QuotaDimension(StrEnum):
    """Scope across which a publisher counts request attempts."""

    IP = "ip"
    ACCOUNT = "account"
    SERVICE = "service"
    UNKNOWN = "unknown"


class AuthTier(StrEnum):
    """Authentication tier to which a policy setting or quota rule applies."""

    ALL = "all"
    PUBLIC = "public"
    ANONYMOUS = "anonymous"
    KEYED = "keyed"


class QuotaAccountingKind(StrEnum):
    """How RivRetrieve models capacity for one publisher quota rule."""

    ROLLING_WINDOW = "rolling_window"
    FIXED_UNKNOWN_RESET = "fixed_unknown_reset"
    SERVER_HEADER_GUIDED = "server_header_guided"
    UNKNOWN = "unknown"


class PolicyViolationError(ValueError):
    """Raised when caller configuration attempts to bypass an established restriction or correctness bound."""


def _require_positive_finite(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= 0:
        raise ValueError(f"{label} must be a positive finite number")
    return float(value)


def _require_non_negative_finite(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value < 0:
        raise ValueError(f"{label} must be a non-negative finite number")
    return float(value)


def _require_non_negative_wait(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a non-negative number or math.inf")
    numeric = float(value)
    if math.isnan(numeric) or numeric < 0.0:
        raise ValueError(f"{label} must be a non-negative number or math.inf")
    return 0.0 if numeric == 0.0 else numeric


def _require_positive_int(value: object, label: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _validate_origin(origin: str) -> str:
    if not isinstance(origin, str) or not origin:
        raise ValueError("host origin must be a non-empty URL origin")
    split = urlsplit(origin)
    if (
        split.scheme.lower() not in {"http", "https"}
        or split.hostname is None
        or split.username is not None
        or split.password is not None
        or split.path not in {"", "/"}
        or split.query
        or split.fragment
    ):
        raise ValueError(f"host origin must contain only http/https scheme and host authority: {origin!r}")
    port = split.port
    default_port = 80 if split.scheme.lower() == "http" else 443
    host = f"[{split.hostname.lower()}]" if ":" in split.hostname else split.hostname.lower()
    authority = host if port is None or port == default_port else f"{host}:{port}"
    return f"{split.scheme.lower()}://{authority}"


_TLS_CIPHER_STRING_RE = re.compile(r"^[A-Za-z0-9:+!@.=_-]+$")


def _validate_tls_ciphers(value: object, host_origins: tuple[str, ...]) -> str:
    if not isinstance(value, str) or not value or _TLS_CIPHER_STRING_RE.fullmatch(value) is None:
        raise ValueError(f"tls_ciphers must be a non-empty ASCII cipher list without whitespace: {value!r}")
    lowered = value.casefold()
    if "@seclevel=0" in lowered or "@seclevel=1" in lowered:
        raise ValueError(f"tls_ciphers must not lower OpenSSL security level (@SECLEVEL=0/1): {value!r}")
    if not any(origin.startswith("https://") for origin in host_origins):
        raise ValueError("tls_ciphers requires at least one https:// host origin")
    return value


@dataclass(frozen=True, slots=True)
class QuotaRule:
    """One publisher quota or rate-window restriction attached to a service declaration."""

    rule_id: str
    dimension: QuotaDimension
    max_attempts: int | None
    period_seconds: float | None
    accounting: QuotaAccountingKind
    basis: ConstraintBasis
    reason: str
    evidence: tuple[str, ...] = ()
    auth_tier: AuthTier = AuthTier.ALL
    allow_account_allowance: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.rule_id, str) or not self.rule_id.strip():
            raise ValueError("quota rule_id must be non-empty")
        if not isinstance(self.dimension, QuotaDimension):
            raise TypeError("quota dimension must be QuotaDimension")
        if not isinstance(self.accounting, QuotaAccountingKind):
            raise TypeError("quota accounting must be QuotaAccountingKind")
        if not isinstance(self.basis, ConstraintBasis):
            raise TypeError("quota basis must be ConstraintBasis")
        if not isinstance(self.auth_tier, AuthTier):
            raise TypeError("quota auth_tier must be AuthTier")
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("quota rule requires a non-empty reason")
        if self.max_attempts is not None:
            _require_positive_int(self.max_attempts, f"quota {self.rule_id} max_attempts")
        if self.period_seconds is not None:
            object.__setattr__(
                self,
                "period_seconds",
                _require_positive_finite(self.period_seconds, f"quota {self.rule_id} period_seconds"),
            )
        if (self.max_attempts is None) != (self.period_seconds is None):
            raise ValueError("quota max_attempts and period_seconds must either both be known or both be None")
        if self.allow_account_allowance and self.dimension is not QuotaDimension.ACCOUNT:
            raise ValueError("account allowances are permitted only for account-scoped quota rules")


@dataclass(frozen=True, slots=True)
class RateLimitFeedbackSpec:
    """Declared meaning and reliability limits for server rate-limit HTTP headers."""

    limit_header: str | None = None
    remaining_header: str | None = None
    reset_header: str | None = None
    retry_after_header: str | None = "Retry-After"
    auth_tiers: tuple[AuthTier, ...] = (AuthTier.ALL,)
    reset_timing_known: bool = False
    edge_tolerance: int = 0
    notes: str = ""

    def __post_init__(self) -> None:
        if type(self.edge_tolerance) is not int or self.edge_tolerance < 0:
            raise ValueError("rate-limit edge_tolerance must be a non-negative integer")
        if not isinstance(self.auth_tiers, tuple) or not self.auth_tiers:
            raise ValueError("rate-limit auth_tiers must be a non-empty tuple")


@dataclass(frozen=True, slots=True)
class OperatingRecommendation:
    """RivRetrieve operating recommendations for a publisher service."""

    minimum_interval_seconds: float
    max_in_flight: int
    max_quota_wait_seconds: float | None = None
    timeout_seconds: float = 60.0
    stream_read_timeout_seconds: float = 60.0
    backoff_seconds: tuple[float, ...] = (1.0, 2.0)
    retryable_status_codes: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})
    max_retry_delay_seconds: float = 60.0
    max_pending_results: int = 8
    stream_chunk_bytes: int = 65_536
    batch_size: int | None = None
    page_size: int | None = None
    request_window_days: int | None = None
    request_window_years: int | None = None
    reason: str = "RivRetrieve conservative operating recommendation."

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "minimum_interval_seconds",
            _require_non_negative_finite(self.minimum_interval_seconds, "minimum_interval_seconds"),
        )
        _require_positive_int(self.max_in_flight, "max_in_flight")
        if self.max_quota_wait_seconds is not None:
            wait_seconds = _require_non_negative_wait(self.max_quota_wait_seconds, "max_quota_wait_seconds")
            object.__setattr__(
                self,
                "max_quota_wait_seconds",
                None if math.isinf(wait_seconds) else wait_seconds,
            )
        object.__setattr__(self, "timeout_seconds", _require_positive_finite(self.timeout_seconds, "timeout_seconds"))
        object.__setattr__(
            self,
            "stream_read_timeout_seconds",
            _require_positive_finite(self.stream_read_timeout_seconds, "stream_read_timeout_seconds"),
        )
        object.__setattr__(
            self,
            "max_retry_delay_seconds",
            _require_non_negative_finite(self.max_retry_delay_seconds, "max_retry_delay_seconds"),
        )
        _require_positive_int(self.max_pending_results, "max_pending_results")
        _require_positive_int(self.stream_chunk_bytes, "stream_chunk_bytes")
        for delay in self.backoff_seconds:
            normalized = _require_non_negative_finite(delay, "backoff_seconds entry")
            if normalized > self.max_retry_delay_seconds:
                raise ValueError("backoff delay cannot exceed max_retry_delay_seconds")
        if self.batch_size is not None:
            _require_positive_int(self.batch_size, "batch_size")
        if self.page_size is not None:
            _require_positive_int(self.page_size, "page_size")
        if self.request_window_days is not None:
            _require_positive_int(self.request_window_days, "request_window_days")
        if self.request_window_years is not None:
            _require_positive_int(self.request_window_years, "request_window_years")
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("operating recommendation requires a non-empty reason")


type _RestrictionSpec[T] = tuple[T, ConstraintBasis, str, tuple[str, ...]]


def _validate_restriction_spec[T](spec: _RestrictionSpec[T] | None, label: str, *, is_int: bool) -> None:
    if spec is None:
        return
    bound, basis, reason, evidence = spec
    if is_int:
        _require_positive_int(bound, label)
    else:
        _require_non_negative_finite(bound, label)
    if basis not in (ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION, ConstraintBasis.CORRECTNESS_BOUND):
        raise ValueError(
            f"{label} hard restriction basis must be established_publisher_restriction or correctness_bound"
        )
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(f"{label} restriction requires a non-empty reason")
    if not isinstance(evidence, tuple):
        raise TypeError(f"{label} evidence must be a tuple of strings")


@dataclass(frozen=True, slots=True)
class PublisherServicePolicy:
    """Provider declaration pairing established service limits with operating recommendations."""

    service_id: str
    host_origins: tuple[str, ...]
    operations: tuple[str, ...]
    recommendations: OperatingRecommendation
    anonymous_recommendations: OperatingRecommendation | None = None
    quotas: tuple[QuotaRule, ...] = ()
    min_interval_restriction: _RestrictionSpec[float] | None = None
    max_in_flight_restriction: _RestrictionSpec[int] | None = None
    max_batch_size_restriction: _RestrictionSpec[int] | None = None
    max_page_size_restriction: _RestrictionSpec[int] | None = None
    max_window_days_restriction: _RestrictionSpec[int] | None = None
    rate_limit_feedback: RateLimitFeedbackSpec | None = None
    tls_ciphers: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.service_id, str) or not re.fullmatch(r"[a-z0-9_]+(?:\.[a-z0-9_]+)*", self.service_id):
            raise ValueError(f"invalid service_id: {self.service_id!r}")
        if not isinstance(self.host_origins, tuple) or not self.host_origins:
            raise ValueError("service policy requires at least one host origin")
        object.__setattr__(self, "host_origins", tuple(_validate_origin(origin) for origin in self.host_origins))
        if self.tls_ciphers is not None:
            object.__setattr__(self, "tls_ciphers", _validate_tls_ciphers(self.tls_ciphers, self.host_origins))
        if not isinstance(self.operations, tuple) or not self.operations:
            raise ValueError("service policy requires at least one operation")
        if any(not isinstance(op, str) or not op for op in self.operations):
            raise ValueError("service operations must be non-empty strings")
        rule_ids = [rule.rule_id for rule in self.quotas]
        if len(rule_ids) != len(set(rule_ids)):
            raise ValueError(f"service {self.service_id} declares duplicate quota rule_ids")
        _validate_restriction_spec(self.min_interval_restriction, "minimum_interval_seconds", is_int=False)
        _validate_restriction_spec(self.max_in_flight_restriction, "max_in_flight", is_int=True)
        _validate_restriction_spec(self.max_batch_size_restriction, "batch_size", is_int=True)
        _validate_restriction_spec(self.max_page_size_restriction, "page_size", is_int=True)
        _validate_restriction_spec(self.max_window_days_restriction, "request_window_days", is_int=True)
        tiers = [self.recommendations]
        if self.anonymous_recommendations is not None:
            tiers.append(self.anonymous_recommendations)
        for rec in tiers:
            if (
                self.min_interval_restriction is not None
                and rec.minimum_interval_seconds < self.min_interval_restriction[0]
            ):
                raise ValueError("recommended minimum_interval_seconds cannot undercut hard publisher restriction")
            if self.max_in_flight_restriction is not None and rec.max_in_flight > self.max_in_flight_restriction[0]:
                raise ValueError("recommended max_in_flight cannot exceed hard restriction")
            if (
                self.max_batch_size_restriction is not None
                and rec.batch_size is not None
                and rec.batch_size > self.max_batch_size_restriction[0]
            ):
                raise ValueError("recommended batch_size cannot exceed hard restriction")
            if (
                self.max_page_size_restriction is not None
                and rec.page_size is not None
                and rec.page_size > self.max_page_size_restriction[0]
            ):
                raise ValueError("recommended page_size cannot exceed hard restriction")
            if (
                self.max_window_days_restriction is not None
                and rec.request_window_days is not None
                and rec.request_window_days > self.max_window_days_restriction[0]
            ):
                raise ValueError("recommended request_window_days cannot exceed hard restriction")


@dataclass(frozen=True, slots=True)
class AccountQuotaAllowance:
    """Explicit agency-granted higher quota allowance for a keyed service account.

    Inspect valid ``service_id`` and ``rule_id`` values with ``rivretrieve.policy()``.
    """

    service_id: str
    rule_id: str
    max_attempts: int
    period_seconds: float
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.service_id, str) or not self.service_id.strip():
            raise ValueError("account allowance service_id must be non-empty")
        if not isinstance(self.rule_id, str) or not self.rule_id.strip():
            raise ValueError("account allowance rule_id must be non-empty")
        _require_positive_int(self.max_attempts, "account allowance max_attempts")
        object.__setattr__(
            self,
            "period_seconds",
            _require_positive_finite(self.period_seconds, "account allowance period_seconds"),
        )
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("account allowance requires a non-empty reason")


@dataclass(frozen=True, slots=True)
class ServicePolicyOverride:
    """Caller preferences targeting one declared publisher service.

    Parameters
    ----------
    max_quota_wait : float or None, optional
        Per-service cumulative quota wait allowance in seconds. ``None``
        inherits from ``RequestPolicy.max_quota_wait``, environment settings,
        or the service recommendation (unbounded by default). Pass a finite
        non-negative number to cap waiting, or ``math.inf`` to force unbounded
        waiting over a finite lower-precedence cap.
    max_in_flight : int or None, optional
        Preferred upper bound on concurrent requests for this service.
    minimum_interval_seconds : float or None, optional
        Preferred minimum delay between request starts in seconds.
    batch_size : int or None, optional
        Preferred maximum items per batch request.
    page_size : int or None, optional
        Preferred page row limit where configurable.
    timeout_seconds : float or None, optional
        Per-attempt HTTP connect/read timeout in seconds.
    max_attempts : int or None, optional
        Maximum total attempts per replay-safe request including retries.
    backoff_seconds : tuple[float, ...] or None, optional
        Explicit retry backoff delays in seconds between retry attempts.
    max_retry_delay_seconds : float or None, optional
        Maximum non-429 retry delay in seconds applied to ``Retry-After``
        headers and recommended retry backoffs.
    max_pending_results : int or None, optional
        Maximum completed-but-unconsumed worker responses buffered in memory.
    request_window_days : int or None, optional
        Preferred maximum duration per split window in days.
    """

    max_quota_wait: float | None = None
    max_in_flight: int | None = None
    minimum_interval_seconds: float | None = None
    batch_size: int | None = None
    page_size: int | None = None
    timeout_seconds: float | None = None
    max_attempts: int | None = None
    backoff_seconds: tuple[float, ...] | None = None
    max_retry_delay_seconds: float | None = None
    max_pending_results: int | None = None
    request_window_days: int | None = None

    def __post_init__(self) -> None:
        if self.max_quota_wait is not None:
            object.__setattr__(
                self, "max_quota_wait", _require_non_negative_wait(self.max_quota_wait, "max_quota_wait")
            )
        if self.max_in_flight is not None:
            _require_positive_int(self.max_in_flight, "max_in_flight")
        if self.minimum_interval_seconds is not None:
            object.__setattr__(
                self,
                "minimum_interval_seconds",
                _require_non_negative_finite(self.minimum_interval_seconds, "minimum_interval_seconds"),
            )
        if self.batch_size is not None:
            _require_positive_int(self.batch_size, "batch_size")
        if self.page_size is not None:
            _require_positive_int(self.page_size, "page_size")
        if self.timeout_seconds is not None:
            object.__setattr__(
                self, "timeout_seconds", _require_positive_finite(self.timeout_seconds, "timeout_seconds")
            )
        if self.max_attempts is not None:
            _require_positive_int(self.max_attempts, "max_attempts")
        if self.max_retry_delay_seconds is not None:
            object.__setattr__(
                self,
                "max_retry_delay_seconds",
                _require_non_negative_finite(self.max_retry_delay_seconds, "max_retry_delay_seconds"),
            )
        if self.backoff_seconds is not None:
            if not isinstance(self.backoff_seconds, tuple):
                raise TypeError("backoff_seconds must be a tuple of numbers")
            object.__setattr__(
                self,
                "backoff_seconds",
                tuple(_require_non_negative_finite(item, "backoff_seconds entry") for item in self.backoff_seconds),
            )
        if self.max_pending_results is not None:
            _require_positive_int(self.max_pending_results, "max_pending_results")
        if self.request_window_days is not None:
            _require_positive_int(self.request_window_days, "request_window_days")


@dataclass(frozen=True, slots=True)
class RequestPolicy:
    """Caller operational preferences across publisher acquisitions.

    Parameters
    ----------
    max_quota_wait : float or None, optional
        Cumulative quota wait allowance in seconds across an operation for
        known-reset quotas and HTTP 429 ``Retry-After`` cooldowns. ``None``
        inherits from environment settings or the service default (unbounded).
        Pass a non-negative finite cap to stop early on long waits, or
        ``math.inf`` to override a finite environment cap back to unbounded.
    max_in_flight : int or None, optional
        Preferred upper bound on concurrent requests per service.
    minimum_interval_seconds : float or None, optional
        Preferred minimum delay between request starts in seconds.
    batch_size : int or None, optional
        Preferred maximum items per multi-station or multi-series batch request.
    page_size : int or None, optional
        Preferred page row limit where a service supports configurable paging.
    timeout_seconds : float or None, optional
        Per-attempt HTTP connect/read timeout in seconds.
    max_attempts : int or None, optional
        Maximum total attempts per replay-safe request including retries.
    backoff_seconds : tuple[float, ...] or None, optional
        Explicit retry backoff delays in seconds between retry attempts.
    max_retry_delay_seconds : float or None, optional
        Maximum non-429 retry delay in seconds applied to server ``Retry-After``
        headers and recommended retry backoffs. HTTP 429 ``Retry-After``
        cooldowns follow ``max_quota_wait``.
    max_pending_results : int or None, optional
        Maximum completed-but-unconsumed worker responses buffered in memory.
    request_window_days : int or None, optional
        Preferred maximum duration per split window in days.
    services : Mapping[str, ServicePolicyOverride], optional
        Per-service overrides keyed by declared ``service_id``.
    account_allowances : tuple[AccountQuotaAllowance, ...], optional
        Explicit agency-granted higher quota allowances for authenticated accounts.
    """

    max_quota_wait: float | None = None
    max_in_flight: int | None = None
    minimum_interval_seconds: float | None = None
    batch_size: int | None = None
    page_size: int | None = None
    timeout_seconds: float | None = None
    max_attempts: int | None = None
    backoff_seconds: tuple[float, ...] | None = None
    max_retry_delay_seconds: float | None = None
    max_pending_results: int | None = None
    request_window_days: int | None = None
    services: Mapping[str, ServicePolicyOverride] = field(default_factory=dict)
    account_allowances: tuple[AccountQuotaAllowance, ...] = ()

    def __post_init__(self) -> None:
        if self.max_quota_wait is not None:
            object.__setattr__(
                self, "max_quota_wait", _require_non_negative_wait(self.max_quota_wait, "max_quota_wait")
            )
        if self.max_in_flight is not None:
            _require_positive_int(self.max_in_flight, "max_in_flight")
        if self.minimum_interval_seconds is not None:
            object.__setattr__(
                self,
                "minimum_interval_seconds",
                _require_non_negative_finite(self.minimum_interval_seconds, "minimum_interval_seconds"),
            )
        if self.batch_size is not None:
            _require_positive_int(self.batch_size, "batch_size")
        if self.page_size is not None:
            _require_positive_int(self.page_size, "page_size")
        if self.timeout_seconds is not None:
            object.__setattr__(
                self, "timeout_seconds", _require_positive_finite(self.timeout_seconds, "timeout_seconds")
            )
        if self.max_attempts is not None:
            _require_positive_int(self.max_attempts, "max_attempts")
        if self.max_retry_delay_seconds is not None:
            object.__setattr__(
                self,
                "max_retry_delay_seconds",
                _require_non_negative_finite(self.max_retry_delay_seconds, "max_retry_delay_seconds"),
            )
        if self.backoff_seconds is not None:
            if not isinstance(self.backoff_seconds, tuple):
                raise TypeError("backoff_seconds must be a tuple of numbers")
            object.__setattr__(
                self,
                "backoff_seconds",
                tuple(_require_non_negative_finite(item, "backoff_seconds entry") for item in self.backoff_seconds),
            )
        if self.max_pending_results is not None:
            _require_positive_int(self.max_pending_results, "max_pending_results")
        if self.request_window_days is not None:
            _require_positive_int(self.request_window_days, "request_window_days")
        if not isinstance(self.services, Mapping):
            raise TypeError("services must be a mapping of service_id to ServicePolicyOverride")
        for key, value in self.services.items():
            if not isinstance(key, str) or not key:
                raise TypeError("service override key must be a non-empty string")
            if not isinstance(value, ServicePolicyOverride):
                raise TypeError("service override value must be ServicePolicyOverride")
        object.__setattr__(self, "services", MappingProxyType(dict(self.services)))
        if not isinstance(self.account_allowances, tuple) or any(
            not isinstance(item, AccountQuotaAllowance) for item in self.account_allowances
        ):
            raise TypeError("account_allowances must be a tuple of AccountQuotaAllowance")


@dataclass(frozen=True, slots=True)
class PolicySetting:
    """Resolved policy setting with units, applicability scope, and authority basis."""

    name: str
    value: object
    unit: str
    scope: str
    basis: ConstraintBasis
    reason: str
    evidence: tuple[str, ...] = ()
    publisher_bound: object | None = None
    recommended_value: object | None = None


@dataclass(frozen=True, slots=True)
class QuotaRuleView:
    """Effective view of one quota rule applicable to the resolved service tier."""

    rule_id: str
    scope: str
    dimension: QuotaDimension
    auth_tier: AuthTier
    max_attempts: int | None
    period_seconds: float | None
    accounting: QuotaAccountingKind
    basis: ConstraintBasis
    reason: str
    evidence: tuple[str, ...]
    remaining_known: bool
    reset_timing_known: bool
    account_allowance_applied: bool = False


@dataclass(frozen=True, slots=True)
class EffectiveServicePolicy:
    """Resolved effective operational policy for one publisher service.

    ``max_quota_wait_seconds`` is ``None`` when cumulative waiting on known-reset
    quotas is unbounded, or a finite non-negative float in seconds when capped.
    """

    service_id: str
    provider_ids: tuple[str, ...]
    host_origins: tuple[str, ...]
    operations: tuple[str, ...]
    auth_tier: AuthTier
    settings: Mapping[str, PolicySetting]
    quotas: tuple[QuotaRuleView, ...]
    server_feedback: str
    rate_limit_feedback: RateLimitFeedbackSpec | None = None
    user_agent: str = "RivRetrieve"
    retryable_status_codes: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})
    tls_ciphers: str | None = None
    notes: str = ""

    @property
    def minimum_interval_seconds(self) -> float:
        return cast("float", self.settings["minimum_interval_seconds"].value)

    @property
    def max_in_flight(self) -> int:
        return cast("int", self.settings["max_in_flight"].value)

    @property
    def max_quota_wait_seconds(self) -> float | None:
        """Resolved cumulative quota wait limit in seconds, or ``None`` when unbounded."""
        return cast("float | None", self.settings["max_quota_wait_seconds"].value)

    @property
    def timeout_seconds(self) -> float:
        return cast("float", self.settings["timeout_seconds"].value)

    @property
    def stream_read_timeout_seconds(self) -> float:
        return cast("float", self.settings["stream_read_timeout_seconds"].value)

    @property
    def backoff_seconds(self) -> tuple[float, ...]:
        return cast("tuple[float, ...]", self.settings["backoff_seconds"].value)

    @property
    def max_attempts(self) -> int:
        return len(self.backoff_seconds) + 1

    @property
    def max_retry_delay_seconds(self) -> float:
        return cast("float", self.settings["max_retry_delay_seconds"].value)

    @property
    def max_pending_results(self) -> int:
        return cast("int", self.settings["max_pending_results"].value)

    @property
    def stream_chunk_bytes(self) -> int:
        return cast("int", self.settings["stream_chunk_bytes"].value)

    @property
    def batch_size(self) -> int | None:
        setting = self.settings.get("batch_size")
        return cast("int | None", None if setting is None else setting.value)

    @property
    def page_size(self) -> int | None:
        setting = self.settings.get("page_size")
        return cast("int | None", None if setting is None else setting.value)

    @property
    def request_window_days(self) -> int | None:
        setting = self.settings.get("request_window_days")
        return cast("int | None", None if setting is None else setting.value)

    @property
    def request_window_years(self) -> int | None:
        setting = self.settings.get("request_window_years")
        return cast("int | None", None if setting is None else setting.value)


@dataclass(frozen=True, slots=True)
class EffectivePolicy:
    """Inspected effective policy across one or more publisher services."""

    services: tuple[EffectiveServicePolicy, ...]
    coordination_scope: str = _COORDINATED_SCOPE_STATEMENT

    def service(self, service_id: str) -> EffectiveServicePolicy:
        """Return the resolved policy for ``service_id``."""
        for item in self.services:
            if item.service_id == service_id:
                return item
        raise KeyError(f"service policy is not present: {service_id}")

    def to_polars(self) -> pl.DataFrame:
        """Return a flat Polars table of resolved settings and quota rules without secrets."""
        rows: list[dict[str, object]] = []
        for svc in self.services:
            providers_text = ",".join(svc.provider_ids)
            for setting in svc.settings.values():
                rows.append(
                    {
                        "service_id": svc.service_id,
                        "providers": providers_text,
                        "auth_tier": svc.auth_tier.value,
                        "kind": "setting",
                        "name": setting.name,
                        "value": (
                            "unbounded"
                            if setting.name == "max_quota_wait_seconds" and setting.value is None
                            else None
                            if setting.value is None
                            else str(setting.value)
                        ),
                        "unit": setting.unit,
                        "scope": setting.scope,
                        "basis": setting.basis.value,
                        "publisher_bound": None if setting.publisher_bound is None else str(setting.publisher_bound),
                        "recommended_value": (
                            "unbounded"
                            if setting.name == "max_quota_wait_seconds" and setting.recommended_value is None
                            else None
                            if setting.recommended_value is None
                            else str(setting.recommended_value)
                        ),
                        "reason": setting.reason,
                    }
                )
            for quota in svc.quotas:
                value_text = (
                    "unknown"
                    if quota.max_attempts is None or quota.period_seconds is None
                    else f"{quota.max_attempts}/{quota.period_seconds:g}s"
                )
                rows.append(
                    {
                        "service_id": svc.service_id,
                        "providers": providers_text,
                        "auth_tier": quota.auth_tier.value,
                        "kind": "quota",
                        "name": quota.rule_id,
                        "value": value_text,
                        "unit": "attempts/period",
                        "scope": quota.scope,
                        "basis": quota.basis.value,
                        "publisher_bound": None,
                        "recommended_value": None,
                        "reason": quota.reason,
                    }
                )
        schema = {
            "service_id": pl.String,
            "providers": pl.String,
            "auth_tier": pl.String,
            "kind": pl.String,
            "name": pl.String,
            "value": pl.String,
            "unit": pl.String,
            "scope": pl.String,
            "basis": pl.String,
            "publisher_bound": pl.String,
            "recommended_value": pl.String,
            "reason": pl.String,
        }
        return pl.DataFrame(rows, schema=schema)


DEFAULT_SERVICE_POLICY = PublisherServicePolicy(
    service_id="default.http",
    host_origins=("https://example.invalid",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        max_quota_wait_seconds=None,
        timeout_seconds=60.0,
        stream_read_timeout_seconds=60.0,
        backoff_seconds=(1.0, 2.0),
        max_retry_delay_seconds=60.0,
        max_pending_results=8,
        stream_chunk_bytes=65_536,
        reason="Default conservative RivRetrieve HTTP transport policy (1 s spacing, serial execution).",
    ),
)


def default_service_policy_for_provider(provider_id: str) -> PublisherServicePolicy:
    """Construct a fallback conservative service policy for an undeclared provider."""
    return PublisherServicePolicy(
        service_id=f"{provider_id}.default",
        host_origins=("https://example.invalid",),
        operations=("observations",),
        recommendations=DEFAULT_SERVICE_POLICY.recommendations,
        notes="Conservative fallback policy pending provider-specific declaration.",
    )


def _read_env_value(name: str, env: Mapping[str, str] | None, dotenv: Mapping[str, str] | None) -> str | None:
    if env is not None and name in env and env[name].strip():
        return env[name].strip()
    if dotenv is not None:
        raw = dotenv.get(name)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def _parse_env_quota_wait(name: str, env: Mapping[str, str] | None, dotenv: Mapping[str, str] | None) -> float | None:
    raw = _read_env_value(name, env, dotenv)
    if raw is None:
        return None
    if raw.casefold() in {"inf", "unbounded"}:
        return math.inf
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a non-negative number, 'inf', or 'unbounded', got {raw!r}") from exc
    return _require_non_negative_wait(value, name)


def _parse_env_int(name: str, env: Mapping[str, str] | None, dotenv: Mapping[str, str] | None) -> int | None:
    raw = _read_env_value(name, env, dotenv)
    if raw is None:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer, got {raw!r}") from exc
    return _require_positive_int(value, name)


def _pick_precedence[T](*candidates: tuple[T | None, str]) -> tuple[T | None, str | None]:
    """Return the last non-None candidate paired with its source label."""
    chosen: T | None = None
    source: str | None = None
    for value, label in candidates:
        if value is not None:
            chosen = value
            source = label
    return chosen, source


def resolve_dotenv(cwd: Path | None = None, *, env_file: Path | None = None) -> Mapping[str, str]:
    """Read safe operational preference values from a ``.env`` file if present."""
    path = env_file if env_file is not None else (Path.cwd() if cwd is None else cwd) / ".env"
    if not path.is_file():
        return {}
    raw = dotenv_values(path)
    return {k: v for k, v in raw.items() if k in {_ENV_MAX_QUOTA_WAIT, _ENV_MAX_IN_FLIGHT} and isinstance(v, str)}


def resolve_policy_env(env: Mapping[str, str] | None = None) -> Mapping[str, str]:
    """Extract only safe policy environment variables so unrelated secrets are never bound."""
    if env is None:
        return {}
    return {k: v for k, v in env.items() if k in {_ENV_MAX_QUOTA_WAIT, _ENV_MAX_IN_FLIGHT}}


def resolve_service_policy(
    declaration: PublisherServicePolicy,
    *,
    provider_ids: tuple[str, ...],
    auth_tier: AuthTier = AuthTier.ALL,
    caller_policy: RequestPolicy | None = None,
    max_quota_wait: float | None = None,
    env: Mapping[str, str] | None = None,
    dotenv: Mapping[str, str] | None = None,
) -> EffectiveServicePolicy:
    """Resolve one declared service policy against environment and caller preferences.

    Precedence order from lowest to highest:
    1. Provider operating recommendation (for the active ``auth_tier``)
    2. Process environment / ``.env`` (``RIVRETRIEVE_MAX_QUOTA_WAIT``, ``RIVRETRIEVE_MAX_IN_FLIGHT``)
    3. ``RequestPolicy`` global settings
    4. ``RequestPolicy.services[declaration.service_id]``
    5. Direct ``max_quota_wait`` argument

    Raises
    ------
    PolicyViolationError
        If a caller setting attempts to relax an established publisher restriction
        or correctness bound, or supplies an inapplicable ``AccountQuotaAllowance``.
    """
    rec = (
        declaration.anonymous_recommendations
        if auth_tier is AuthTier.ANONYMOUS and declaration.anonymous_recommendations is not None
        else declaration.recommendations
    )
    svc_override = caller_policy.services.get(declaration.service_id) if caller_policy is not None else None
    if max_quota_wait is not None:
        max_quota_wait = _require_non_negative_wait(max_quota_wait, "max_quota_wait")

    env_wait = _parse_env_quota_wait(_ENV_MAX_QUOTA_WAIT, env, dotenv)
    env_in_flight = _parse_env_int(_ENV_MAX_IN_FLIGHT, env, dotenv)

    # Resolve minimum_interval_seconds
    chosen_interval, interval_src = _pick_precedence(
        (rec.minimum_interval_seconds, "recommendation"),
        (caller_policy.minimum_interval_seconds if caller_policy else None, "request_policy"),
        (svc_override.minimum_interval_seconds if svc_override else None, "service_override"),
    )
    assert chosen_interval is not None
    if declaration.min_interval_restriction is not None:
        hard_min, hard_basis, hard_reason, hard_evidence = declaration.min_interval_restriction
        if chosen_interval < hard_min:
            raise PolicyViolationError(
                f"Service {declaration.service_id} minimum_interval_seconds={chosen_interval} violates "
                f"{hard_basis.value} lower bound {hard_min}s: {hard_reason}"
            )
    else:
        hard_min, hard_basis, hard_reason, hard_evidence = None, ConstraintBasis.OPERATING_RECOMMENDATION, "", ()

    # Resolve max_in_flight
    chosen_in_flight, in_flight_src = _pick_precedence(
        (rec.max_in_flight, "recommendation"),
        (env_in_flight, "env"),
        (caller_policy.max_in_flight if caller_policy else None, "request_policy"),
        (svc_override.max_in_flight if svc_override else None, "service_override"),
    )
    assert chosen_in_flight is not None
    if declaration.max_in_flight_restriction is not None:
        hard_flight, flight_basis, flight_reason, flight_evidence = declaration.max_in_flight_restriction
        if chosen_in_flight > hard_flight:
            raise PolicyViolationError(
                f"Service {declaration.service_id} max_in_flight={chosen_in_flight} violates "
                f"{flight_basis.value} upper bound {hard_flight}: {flight_reason}"
            )
    else:
        hard_flight, flight_basis, flight_reason, flight_evidence = (
            None,
            ConstraintBasis.OPERATING_RECOMMENDATION,
            "",
            (),
        )

    # Resolve max_quota_wait_seconds
    chosen_wait_raw, wait_src = _pick_precedence(
        (rec.max_quota_wait_seconds, "recommendation"),
        (env_wait, "env"),
        (caller_policy.max_quota_wait if caller_policy else None, "request_policy"),
        (svc_override.max_quota_wait if svc_override else None, "service_override"),
        (max_quota_wait, "call_argument"),
    )
    if wait_src is None:
        wait_src = "recommendation"
    chosen_wait: float | None = None if chosen_wait_raw is None or math.isinf(chosen_wait_raw) else chosen_wait_raw

    # Resolve timeout_seconds
    chosen_timeout, timeout_src = _pick_precedence(
        (rec.timeout_seconds, "recommendation"),
        (caller_policy.timeout_seconds if caller_policy else None, "request_policy"),
        (svc_override.timeout_seconds if svc_override else None, "service_override"),
    )
    assert chosen_timeout is not None

    # Resolve max_retry_delay_seconds & backoff_seconds
    chosen_retry_delay, retry_delay_src = _pick_precedence(
        (rec.max_retry_delay_seconds, "recommendation"),
        (caller_policy.max_retry_delay_seconds if caller_policy else None, "request_policy"),
        (svc_override.max_retry_delay_seconds if svc_override else None, "service_override"),
    )
    assert chosen_retry_delay is not None

    chosen_backoff, backoff_src = _pick_precedence(
        (rec.backoff_seconds, "recommendation"),
        (caller_policy.backoff_seconds if caller_policy else None, "request_policy"),
        (svc_override.backoff_seconds if svc_override else None, "service_override"),
    )
    assert chosen_backoff is not None
    explicit_backoff = backoff_src != "recommendation"
    if not explicit_backoff:
        chosen_backoff = tuple(min(delay, chosen_retry_delay) for delay in chosen_backoff)
    chosen_attempts, attempts_src = _pick_precedence(
        (caller_policy.max_attempts if caller_policy else None, "request_policy"),
        (svc_override.max_attempts if svc_override else None, "service_override"),
    )
    source_rank = {"recommendation": 0, "request_policy": 1, "service_override": 2}
    if chosen_attempts is not None and source_rank.get(attempts_src or "", 0) >= source_rank.get(backoff_src or "", 0):
        retries_needed = chosen_attempts - 1
        if retries_needed <= len(chosen_backoff):
            chosen_backoff = chosen_backoff[:retries_needed]
        else:
            last = min((chosen_backoff[-1] if chosen_backoff else 1.0), chosen_retry_delay)
            chosen_backoff = (*chosen_backoff, *(last for _ in range(retries_needed - len(chosen_backoff))))
    if explicit_backoff:
        for delay in chosen_backoff:
            if delay > chosen_retry_delay:
                raise ValueError("backoff delay cannot exceed effective max_retry_delay_seconds")

    # Resolve max_pending_results
    chosen_pending, pending_src = _pick_precedence(
        (rec.max_pending_results, "recommendation"),
        (caller_policy.max_pending_results if caller_policy else None, "request_policy"),
        (svc_override.max_pending_results if svc_override else None, "service_override"),
    )
    assert chosen_pending is not None

    # Resolve batch_size and page_size (only if supported or restricted)
    chosen_batch, batch_src = _pick_precedence(
        (rec.batch_size, "recommendation"),
        (caller_policy.batch_size if caller_policy else None, "request_policy"),
        (svc_override.batch_size if svc_override else None, "service_override"),
    )
    if declaration.max_batch_size_restriction is not None:
        hard_batch, batch_basis, batch_reason, batch_evidence = declaration.max_batch_size_restriction
        if chosen_batch is not None and chosen_batch > hard_batch:
            raise PolicyViolationError(
                f"Service {declaration.service_id} batch_size={chosen_batch} violates "
                f"{batch_basis.value} upper bound {hard_batch}: {batch_reason}"
            )
    else:
        hard_batch, batch_basis, batch_reason, batch_evidence = None, ConstraintBasis.OPERATING_RECOMMENDATION, "", ()

    chosen_page, page_src = _pick_precedence(
        (rec.page_size, "recommendation"),
        (caller_policy.page_size if caller_policy else None, "request_policy"),
        (svc_override.page_size if svc_override else None, "service_override"),
    )
    if declaration.max_page_size_restriction is not None:
        hard_page, page_basis, page_reason, page_evidence = declaration.max_page_size_restriction
        if chosen_page is not None and chosen_page > hard_page:
            raise PolicyViolationError(
                f"Service {declaration.service_id} page_size={chosen_page} violates "
                f"{page_basis.value} upper bound {hard_page}: {page_reason}"
            )
    else:
        hard_page, page_basis, page_reason, page_evidence = None, ConstraintBasis.OPERATING_RECOMMENDATION, "", ()

    # Resolve account quota allowances
    allowances_by_rule: dict[str, AccountQuotaAllowance] = {}
    if caller_policy is not None:
        for allowance in caller_policy.account_allowances:
            if allowance.service_id != declaration.service_id:
                continue
            if allowance.rule_id in allowances_by_rule:
                raise PolicyViolationError(
                    f"Duplicate account allowance for {declaration.service_id}:{allowance.rule_id}"
                )
            matching_rule = next((q for q in declaration.quotas if q.rule_id == allowance.rule_id), None)
            if matching_rule is None:
                raise PolicyViolationError(
                    f"Account allowance references unknown rule {allowance.rule_id!r} on {declaration.service_id}"
                )
            if not matching_rule.allow_account_allowance:
                raise PolicyViolationError(
                    f"Rule {allowance.rule_id!r} on {declaration.service_id} does not permit account-specific "
                    "allowance overrides"
                )
            if auth_tier is not AuthTier.KEYED:
                raise PolicyViolationError(
                    f"Account allowance for {declaration.service_id}:{allowance.rule_id} requires an authenticated "
                    "keyed request tier"
                )
            allowances_by_rule[allowance.rule_id] = allowance

    scope_label = f"service:{declaration.service_id}"
    settings: dict[str, PolicySetting] = {
        "minimum_interval_seconds": PolicySetting(
            name="minimum_interval_seconds",
            value=chosen_interval,
            unit="s",
            scope=scope_label,
            basis=ConstraintBasis.CALLER_PREFERENCE
            if interval_src != "recommendation"
            else hard_basis
            if hard_min is not None and chosen_interval == hard_min
            else ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=(
                f"Caller preference ({interval_src})."
                if interval_src != "recommendation"
                else (hard_reason or rec.reason)
            ),
            evidence=hard_evidence,
            publisher_bound=hard_min,
            recommended_value=rec.minimum_interval_seconds,
        ),
        "max_in_flight": PolicySetting(
            name="max_in_flight",
            value=chosen_in_flight,
            unit="requests",
            scope=scope_label,
            basis=ConstraintBasis.CALLER_PREFERENCE
            if in_flight_src != "recommendation"
            else flight_basis
            if hard_flight is not None and chosen_in_flight == hard_flight
            else ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=(
                f"Caller preference ({in_flight_src})."
                if in_flight_src != "recommendation"
                else (flight_reason or rec.reason)
            ),
            evidence=flight_evidence,
            publisher_bound=hard_flight,
            recommended_value=rec.max_in_flight,
        ),
        "max_quota_wait_seconds": PolicySetting(
            name="max_quota_wait_seconds",
            value=chosen_wait,
            unit="s",
            scope="operation",
            basis=ConstraintBasis.CALLER_PREFERENCE
            if wait_src != "recommendation"
            else ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=f"Caller preference ({wait_src})." if wait_src != "recommendation" else rec.reason,
            recommended_value=rec.max_quota_wait_seconds,
        ),
        "timeout_seconds": PolicySetting(
            name="timeout_seconds",
            value=chosen_timeout,
            unit="s",
            scope=scope_label,
            basis=ConstraintBasis.CALLER_PREFERENCE
            if timeout_src != "recommendation"
            else ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=f"Caller preference ({timeout_src})." if timeout_src != "recommendation" else rec.reason,
            recommended_value=rec.timeout_seconds,
        ),
        "stream_read_timeout_seconds": PolicySetting(
            name="stream_read_timeout_seconds",
            value=rec.stream_read_timeout_seconds,
            unit="s",
            scope=scope_label,
            basis=ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=rec.reason,
            recommended_value=rec.stream_read_timeout_seconds,
        ),
        "backoff_seconds": PolicySetting(
            name="backoff_seconds",
            value=chosen_backoff,
            unit="s",
            scope=scope_label,
            basis=ConstraintBasis.CALLER_PREFERENCE
            if backoff_src != "recommendation"
            else ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=f"Caller preference ({backoff_src})." if backoff_src != "recommendation" else rec.reason,
            recommended_value=rec.backoff_seconds,
        ),
        "max_retry_delay_seconds": PolicySetting(
            name="max_retry_delay_seconds",
            value=chosen_retry_delay,
            unit="s",
            scope=scope_label,
            basis=ConstraintBasis.CALLER_PREFERENCE
            if retry_delay_src != "recommendation"
            else ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=f"Caller preference ({retry_delay_src})." if retry_delay_src != "recommendation" else rec.reason,
            recommended_value=rec.max_retry_delay_seconds,
        ),
        "max_pending_results": PolicySetting(
            name="max_pending_results",
            value=chosen_pending,
            unit="responses",
            scope=scope_label,
            basis=ConstraintBasis.CALLER_PREFERENCE
            if pending_src != "recommendation"
            else ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=f"Caller preference ({pending_src})." if pending_src != "recommendation" else rec.reason,
            recommended_value=rec.max_pending_results,
        ),
        "stream_chunk_bytes": PolicySetting(
            name="stream_chunk_bytes",
            value=rec.stream_chunk_bytes,
            unit="bytes",
            scope=scope_label,
            basis=ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=rec.reason,
            recommended_value=rec.stream_chunk_bytes,
        ),
    }
    if chosen_batch is not None or hard_batch is not None:
        settings["batch_size"] = PolicySetting(
            name="batch_size",
            value=chosen_batch,
            unit="items",
            scope=scope_label,
            basis=ConstraintBasis.CALLER_PREFERENCE
            if batch_src != "recommendation"
            else batch_basis
            if hard_batch is not None and chosen_batch == hard_batch
            else ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=(
                f"Caller preference ({batch_src})." if batch_src != "recommendation" else (batch_reason or rec.reason)
            ),
            evidence=batch_evidence,
            publisher_bound=hard_batch,
            recommended_value=rec.batch_size,
        )
    if chosen_page is not None or hard_page is not None:
        settings["page_size"] = PolicySetting(
            name="page_size",
            value=chosen_page,
            unit="rows",
            scope=scope_label,
            basis=ConstraintBasis.CALLER_PREFERENCE
            if page_src != "recommendation"
            else page_basis
            if hard_page is not None and chosen_page == hard_page
            else ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=(
                f"Caller preference ({page_src})." if page_src != "recommendation" else (page_reason or rec.reason)
            ),
            evidence=page_evidence,
            publisher_bound=hard_page,
            recommended_value=rec.page_size,
        )
    chosen_win_days, win_days_src = _pick_precedence(
        (rec.request_window_days, "recommendation"),
        (caller_policy.request_window_days if caller_policy else None, "request_policy"),
        (svc_override.request_window_days if svc_override else None, "service_override"),
    )
    if declaration.max_window_days_restriction is not None:
        win_bound, win_basis, win_reason, win_evidence = declaration.max_window_days_restriction
        if chosen_win_days is not None and chosen_win_days > win_bound:
            raise PolicyViolationError(
                f"Service {declaration.service_id} request_window_days={chosen_win_days} violates "
                f"{win_basis.value} upper bound {win_bound}: {win_reason}"
            )
    else:
        win_bound, win_basis, win_reason, win_evidence = (
            None,
            ConstraintBasis.OPERATING_RECOMMENDATION,
            rec.reason,
            (),
        )
    if chosen_win_days is not None or win_bound is not None:
        settings["request_window_days"] = PolicySetting(
            name="request_window_days",
            value=chosen_win_days,
            unit="days",
            scope=scope_label,
            basis=ConstraintBasis.CALLER_PREFERENCE
            if win_days_src != "recommendation"
            else win_basis
            if win_bound is not None and chosen_win_days == win_bound
            else ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=(
                f"Caller preference ({win_days_src})."
                if win_days_src != "recommendation"
                else (win_reason or rec.reason)
            ),
            evidence=win_evidence,
            publisher_bound=win_bound,
            recommended_value=rec.request_window_days,
        )
    if rec.request_window_years is not None:
        settings["request_window_years"] = PolicySetting(
            name="request_window_years",
            value=rec.request_window_years,
            unit="years",
            scope=scope_label,
            basis=ConstraintBasis.OPERATING_RECOMMENDATION,
            reason=rec.reason,
            recommended_value=rec.request_window_years,
        )

    quota_views: list[QuotaRuleView] = []
    feedback = declaration.rate_limit_feedback
    feedback_applies = feedback is not None and (
        AuthTier.ALL in feedback.auth_tiers or auth_tier in feedback.auth_tiers
    )
    for rule in declaration.quotas:
        if rule.auth_tier is not AuthTier.ALL and auth_tier is not AuthTier.ALL and rule.auth_tier is not auth_tier:
            continue
        allowance = allowances_by_rule.get(rule.rule_id)
        if allowance is not None:
            quota_views.append(
                QuotaRuleView(
                    rule_id=rule.rule_id,
                    scope=f"{declaration.service_id}:{rule.dimension.value}",
                    dimension=rule.dimension,
                    auth_tier=rule.auth_tier,
                    max_attempts=allowance.max_attempts,
                    period_seconds=allowance.period_seconds,
                    accounting=QuotaAccountingKind.ROLLING_WINDOW,
                    basis=ConstraintBasis.ACCOUNT_ALLOWANCE,
                    reason=allowance.reason,
                    evidence=rule.evidence,
                    remaining_known=True,
                    reset_timing_known=bool(feedback_applies and feedback and feedback.reset_timing_known),
                    account_allowance_applied=True,
                )
            )
        else:
            quota_views.append(
                QuotaRuleView(
                    rule_id=rule.rule_id,
                    scope=f"{declaration.service_id}:{rule.dimension.value}",
                    dimension=rule.dimension,
                    auth_tier=rule.auth_tier,
                    max_attempts=rule.max_attempts,
                    period_seconds=rule.period_seconds,
                    accounting=rule.accounting,
                    basis=rule.basis,
                    reason=rule.reason,
                    evidence=rule.evidence,
                    remaining_known=rule.max_attempts is not None,
                    reset_timing_known=bool(feedback_applies and feedback and feedback.reset_timing_known),
                    account_allowance_applied=False,
                )
            )

    feedback_text = (
        feedback.notes
        if feedback_applies and feedback is not None and feedback.notes
        else "No publisher rate-limit header contract established."
    )
    return EffectiveServicePolicy(
        service_id=declaration.service_id,
        provider_ids=provider_ids,
        host_origins=declaration.host_origins,
        operations=declaration.operations,
        auth_tier=auth_tier,
        settings=MappingProxyType(settings),
        quotas=tuple(quota_views),
        server_feedback=feedback_text,
        rate_limit_feedback=feedback if feedback_applies else None,
        retryable_status_codes=rec.retryable_status_codes,
        tls_ciphers=declaration.tls_ciphers,
        notes=declaration.notes,
    )


def resolve_operation_quota_wait_limit(
    policies: Iterable[EffectiveServicePolicy],
    *,
    max_quota_wait: float | None = None,
) -> float | None:
    """Resolve the shared operation quota-wait ceiling in seconds, or ``None`` when unbounded."""
    if max_quota_wait is not None:
        validated = _require_non_negative_wait(max_quota_wait, "max_quota_wait")
        return None if math.isinf(validated) else validated
    limits = [policy.max_quota_wait_seconds for policy in policies]
    if not limits or any(limit is None for limit in limits):
        return None
    return max(cast("list[float]", limits))
