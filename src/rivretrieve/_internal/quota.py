"""Process-local publisher quota coordination and cumulative wait budgets."""

from __future__ import annotations

import hashlib
import logging
import math
import threading
import time
from collections import deque
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable
from uuid import uuid4

from rivretrieve._internal.request_policy import (
    EffectiveServicePolicy,
    QuotaAccountingKind,
    QuotaDimension,
    QuotaRuleView,
)


class _QuotaClock(Protocol):
    def monotonic(self) -> float: ...

    def utcnow(self) -> datetime: ...


class _SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def utcnow(self) -> datetime:
        return datetime.now(UTC)


Sleeper = Callable[[float], None]

QUOTA_WAIT_NOTICE_THRESHOLD_SECONDS = 5.0
_QUOTA_LOGGER = logging.getLogger("rivretrieve.quota")


def _format_wait_allowance(value: float | None) -> str:
    return "unbounded" if value is None else f"{value:.2f}s"


def _format_wait_duration(seconds: float) -> str:
    if seconds >= 60.0:
        total = round(seconds)
        hrs, rem = divmod(total, 3600)
        mins, secs = divmod(rem, 60)
        if hrs > 0:
            return f"{total}s ({hrs}h {mins}m {secs}s)"
        return f"{total}s ({mins}m {secs}s)"
    return f"{seconds:.1f}s"


@dataclass(frozen=True, slots=True)
class QuotaDiagnostics:
    """Secret-free explanation of a quota wait limit or exhaustion condition."""

    service_id: str
    scope_label: str
    reason: str
    required_wait_seconds: float | None
    remaining_wait_seconds: float | None
    quota_wait_limit_seconds: float | None
    reset_timing_known: bool
    wait_cause: str | None = None


class QuotaExceededError(Exception):
    """Raised when quota exhaustion or cumulative wait budget prevents further requests."""

    def __init__(self, diagnostics: QuotaDiagnostics, *, wait_budget_exceeded: bool) -> None:
        self.diagnostics = diagnostics
        self.wait_budget_exceeded = wait_budget_exceeded
        super().__init__(diagnostics.reason)


class CumulativeWaitBudget:
    """Thread-safe tracker counting overlapping cumulative quota waits once.

    Normal pacing delays, network transfers, and response parsing do not consume
    this allowance. Only quota-induced wait intervals enter the active-wait union.
    """

    def __init__(self, *, limit_seconds: float | None = None, clock: _QuotaClock | None = None) -> None:
        if limit_seconds is None:
            self.limit_seconds: float | None = None
        else:
            if isinstance(limit_seconds, bool) or not isinstance(limit_seconds, (int, float)):
                raise ValueError("max_quota_wait limit_seconds must be non-negative")
            numeric = float(limit_seconds)
            if math.isnan(numeric) or numeric < 0.0:
                raise ValueError("max_quota_wait limit_seconds must be non-negative")
            self.limit_seconds = None if math.isinf(numeric) else (0.0 if numeric == 0.0 else numeric)
        self._clock: _QuotaClock = _SystemClock() if clock is None else clock
        self._lock = threading.Lock()
        self._active_waiters = 0
        self._union_start: float | None = None
        self._accumulated_seconds = 0.0
        self._announced_episodes: dict[str, float] = {}

    def _elapsed_locked(self, now: float) -> float:
        extra = 0.0
        if self._active_waiters > 0 and self._union_start is not None and now > self._union_start:
            extra = now - self._union_start
        return self._accumulated_seconds + extra

    def used_seconds(self, now: float | None = None) -> float:
        current = self._clock.monotonic() if now is None else now
        with self._lock:
            return self._elapsed_locked(current)

    def remaining(self, now: float | None = None) -> float | None:
        if self.limit_seconds is None:
            return None
        current = self._clock.monotonic() if now is None else now
        with self._lock:
            return max(0.0, self.limit_seconds - self._elapsed_locked(current))

    def begin_wait(self, now: float | None = None) -> None:
        current = self._clock.monotonic() if now is None else now
        with self._lock:
            if self._active_waiters == 0:
                self._union_start = current
            self._active_waiters += 1

    def end_wait(self, now: float | None = None) -> None:
        current = self._clock.monotonic() if now is None else now
        with self._lock:
            if self._active_waiters <= 0:
                return
            self._active_waiters -= 1
            if self._active_waiters == 0 and self._union_start is not None:
                if current > self._union_start:
                    self._accumulated_seconds += current - self._union_start
                self._union_start = None

    def would_exceed(self, delay_seconds: float, now: float | None = None) -> bool:
        if not math.isfinite(delay_seconds) or delay_seconds < 0.0:
            return True
        if self.limit_seconds is None:
            return False
        current = self._clock.monotonic() if now is None else now
        with self._lock:
            # An already-active concurrent wait overlaps from `now`; at most remaining budget
            # can absorb the new wait from `now` forward.
            return delay_seconds > max(0.0, self.limit_seconds - self._elapsed_locked(current)) + 1e-12

    def notify_quota_wait(
        self,
        diagnostics: QuotaDiagnostics,
        *,
        delay_seconds: float,
        now: float | None = None,
    ) -> bool:
        """Emit at most one secret-free WARNING log per substantial pause episode per service."""
        if not math.isfinite(delay_seconds) or delay_seconds < QUOTA_WAIT_NOTICE_THRESHOLD_SECONDS:
            return False
        current = self._clock.monotonic() if now is None else now
        wake_at = current + delay_seconds
        with self._lock:
            prev_until = self._announced_episodes.get(diagnostics.service_id)
            if prev_until is not None and current < prev_until - 1e-6 and wake_at <= prev_until + 1.0:
                return False
            self._announced_episodes[diagnostics.service_id] = wake_at
            limit = self.limit_seconds
            remaining = None if limit is None else max(0.0, limit - self._elapsed_locked(current))
        cause = diagnostics.wait_cause or diagnostics.reason.rstrip(".")
        duration = _format_wait_duration(delay_seconds)
        if remaining is not None:
            message = f"Waiting {duration} for {diagnostics.service_id}: {cause} (remaining max_quota_wait: {remaining:.1f}s)."
        else:
            message = f"Waiting {duration} for {diagnostics.service_id}: {cause}."
        _QUOTA_LOGGER.warning("%s", message)
        return True


class WaitDecisionKind(str):
    PACING = "pacing"
    CONCURRENCY = "concurrency"
    QUOTA = "quota"


@dataclass(frozen=True, slots=True)
class LeaseGrant:
    """Reservation granting permission to start one publisher request attempt."""

    grant_id: str
    service_id: str
    started_at: float
    rule_seqs: Mapping[str, int]
    account_slot: str
    policy: EffectiveServicePolicy | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class WaitDirective:
    """Advisory to retry acquisition after ``delay_seconds`` without starving other work."""

    kind: str
    delay_seconds: float
    diagnostics: QuotaDiagnostics | None = None


@dataclass(frozen=True, slots=True)
class QuotaRefused:
    """Decision refusing the request due to unknown reset or exhausted wait budget."""

    diagnostics: QuotaDiagnostics
    wait_budget_exceeded: bool


AcquireDecision = LeaseGrant | WaitDirective | QuotaRefused


@runtime_checkable
class QuotaCoordinator(Protocol):
    """Mutable coordinator separating quota state from policy resolution and execution."""

    def try_acquire(
        self,
        policy: EffectiveServicePolicy,
        *,
        budget: CumulativeWaitBudget,
        account_key: str | None = None,
        now: float | None = None,
    ) -> AcquireDecision: ...

    def acquire(
        self,
        policy: EffectiveServicePolicy,
        *,
        budget: CumulativeWaitBudget,
        account_key: str | None = None,
        sleeper: Sleeper | None = None,
        cancel_event: threading.Event | None = None,
    ) -> LeaseGrant: ...

    def record_attempt_completed(
        self,
        grant: LeaseGrant,
        *,
        status_code: int | None,
        rate_limit_headers: Mapping[str, str] = ...,
        retry_after_seconds: float | None = None,
        redirect_hops: int = 0,
        policy: EffectiveServicePolicy | None = None,
        now: float | None = None,
    ) -> None: ...

    def release(self, grant: LeaseGrant) -> None: ...

    def clear(self) -> None: ...


@dataclass(slots=True)
class _ServiceRuntimeState:
    in_flight: int = 0
    last_started_at: float | None = None
    last_committed_started_at: float | None = None
    active_grant_starts: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class _RuleBucketState:
    timestamps: deque[float] = field(default_factory=deque)
    next_seq: int = 1
    snapshot_seq: int = 0
    server_remaining: int | None = None
    server_reported_at: float | None = None
    edge_tolerance: int = 0
    starts_since_snapshot: int = 0
    in_flight_seqs: set[int] = field(default_factory=set)
    cooldown_until: float | None = None
    cooldown_reason: str = ""
    cooldown_reset_known: bool = True
    server_exhausted: bool = False
    server_exhausted_reason: str = ""


def opaque_account_slot(account_key: str | None) -> str:
    """Return a non-reversible digest identifying one account quota slot."""
    if not account_key:
        return "anonymous"
    if account_key.startswith("sha256:"):
        return account_key[7:]
    return hashlib.sha256(account_key.encode("utf-8")).hexdigest()


def _opaque_account_slot(account_key: str | None) -> str:
    return opaque_account_slot(account_key)


def _parse_non_neg_int_header(headers: Mapping[str, str], name: str | None) -> int | None:
    if name is None:
        return None
    for key, value in headers.items():
        if key.casefold() == name.casefold():
            stripped = value.strip()
            if stripped.isdigit():
                return int(stripped)
            return None
    return None


class ProcessQuotaCoordinator:
    """Thread-safe process-local quota coordinator across RivRetrieve entry points."""

    def __init__(self, *, clock: _QuotaClock | None = None) -> None:
        self._clock: _QuotaClock = _SystemClock() if clock is None else clock
        self._cond = threading.Condition()
        self._services: dict[str, _ServiceRuntimeState] = {}
        self._buckets: dict[tuple[str, str, str], _RuleBucketState] = {}
        self._active_grants: dict[str, LeaseGrant] = {}
        self._completed_grant_ids: set[str] = set()

    def clear(self) -> None:
        with self._cond:
            self._services.clear()
            self._buckets.clear()
            self._active_grants.clear()
            self._completed_grant_ids.clear()
            self._cond.notify_all()

    @staticmethod
    def _recompute_last_started_at(svc: _ServiceRuntimeState) -> None:
        latest = svc.last_committed_started_at
        for started_at in svc.active_grant_starts.values():
            if latest is None or started_at > latest:
                latest = started_at
        svc.last_started_at = latest

    @staticmethod
    def _remove_timestamp(timestamps: deque[float], target: float) -> None:
        with suppress(ValueError):
            timestamps.remove(target)

    def _service_state(self, service_id: str) -> _ServiceRuntimeState:
        state = self._services.get(service_id)
        if state is None:
            state = _ServiceRuntimeState()
            self._services[service_id] = state
        return state

    @staticmethod
    def _bucket_key(service_id: str, rule: QuotaRuleView, account_slot: str) -> tuple[str, str, str]:
        if rule.dimension is QuotaDimension.ACCOUNT:
            return (service_id, rule.rule_id, f"acct:{account_slot}")
        return (service_id, rule.rule_id, "shared")

    @staticmethod
    def _cooldown_bucket_key(policy: EffectiveServicePolicy, account_slot: str) -> tuple[str, str, str]:
        has_account_rule = any(rule.dimension is QuotaDimension.ACCOUNT for rule in policy.quotas)
        scope_part = f"acct:{account_slot}" if has_account_rule else "shared"
        return (policy.service_id, "__cooldown__", scope_part)

    def _bucket(self, key: tuple[str, str, str]) -> _RuleBucketState:
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = _RuleBucketState()
            self._buckets[key] = bucket
        return bucket

    @staticmethod
    def _prune(bucket: _RuleBucketState, period_seconds: float | None, now: float) -> None:
        if period_seconds is None:
            return
        cutoff = now - period_seconds
        while bucket.timestamps and bucket.timestamps[0] <= cutoff + 1e-12:
            bucket.timestamps.popleft()

    def _evaluate_locked(
        self,
        policy: EffectiveServicePolicy,
        *,
        budget: CumulativeWaitBudget,
        account_slot: str,
        now: float,
    ) -> AcquireDecision:
        svc = self._service_state(policy.service_id)

        # 1. Check cooldown / server exhaustion first (quota wait or refusal).
        cooldown_bucket = self._bucket(self._cooldown_bucket_key(policy, account_slot))
        if cooldown_bucket.server_exhausted:
            rem = budget.remaining(now)
            diag = QuotaDiagnostics(
                service_id=policy.service_id,
                scope_label=f"service:{policy.service_id}",
                reason=(
                    f"{cooldown_bucket.server_exhausted_reason} Publisher reset timing is unknown; "
                    f"remaining max_quota_wait allowance is {_format_wait_allowance(rem)}."
                ),
                required_wait_seconds=None,
                remaining_wait_seconds=rem,
                quota_wait_limit_seconds=budget.limit_seconds,
                reset_timing_known=False,
            )
            return QuotaRefused(diagnostics=diag, wait_budget_exceeded=False)
        if cooldown_bucket.cooldown_until is not None and cooldown_bucket.cooldown_until > now + 1e-12:
            delay = cooldown_bucket.cooldown_until - now
            remaining = budget.remaining(now)
            diag = QuotaDiagnostics(
                service_id=policy.service_id,
                scope_label=f"service:{policy.service_id}",
                reason=(
                    f"{cooldown_bucket.cooldown_reason} Required quota wait {delay:.2f}s "
                    f"(remaining max_quota_wait allowance: {_format_wait_allowance(remaining)})."
                ),
                required_wait_seconds=delay,
                remaining_wait_seconds=remaining,
                quota_wait_limit_seconds=budget.limit_seconds,
                reset_timing_known=cooldown_bucket.cooldown_reset_known,
                wait_cause=cooldown_bucket.cooldown_reason.rstrip("."),
            )
            if budget.would_exceed(delay, now):
                return QuotaRefused(diagnostics=diag, wait_budget_exceeded=True)
            return WaitDirective(kind=WaitDecisionKind.QUOTA, delay_seconds=delay, diagnostics=diag)
        if cooldown_bucket.cooldown_until is not None:
            expired_until = cooldown_bucket.cooldown_until
            cooldown_bucket.cooldown_until = None
            for rule in policy.quotas:
                bkey = self._bucket_key(policy.service_id, rule, account_slot)
                bucket = self._buckets.get(bkey)
                if (
                    bucket is not None
                    and rule.accounting is QuotaAccountingKind.SERVER_HEADER_GUIDED
                    and bucket.server_remaining is not None
                    and bucket.server_remaining - bucket.edge_tolerance <= 0
                    and (bucket.server_reported_at is None or bucket.server_reported_at <= expired_until + 1e-12)
                ):
                    bucket.server_remaining = None
                    bucket.snapshot_seq = 0
                    bucket.starts_since_snapshot = 0

        # 2. Check every applicable quota rule (server exhaustion or rolling window).
        quota_wait_delay = 0.0
        quota_wait_diag: QuotaDiagnostics | None = None
        for rule in policy.quotas:
            bkey = self._bucket_key(policy.service_id, rule, account_slot)
            bucket = self._bucket(bkey)
            if bucket.server_exhausted:
                rem = budget.remaining(now)
                diag = QuotaDiagnostics(
                    service_id=policy.service_id,
                    scope_label=rule.scope,
                    reason=(
                        f"{bucket.server_exhausted_reason} Publisher reset timing is unknown; "
                        f"remaining max_quota_wait allowance is {_format_wait_allowance(rem)}."
                    ),
                    required_wait_seconds=None,
                    remaining_wait_seconds=rem,
                    quota_wait_limit_seconds=budget.limit_seconds,
                    reset_timing_known=False,
                )
                return QuotaRefused(diagnostics=diag, wait_budget_exceeded=False)

            if rule.accounting is QuotaAccountingKind.SERVER_HEADER_GUIDED and bucket.server_remaining is not None:
                if bucket.server_remaining - bucket.edge_tolerance <= 0:
                    reset_known = bool(policy.rate_limit_feedback and policy.rate_limit_feedback.reset_timing_known)
                    diag = QuotaDiagnostics(
                        service_id=policy.service_id,
                        scope_label=rule.scope,
                        reason=(
                            f"Service {policy.service_id} ({rule.scope}) reported {bucket.server_remaining} "
                            f"remaining attempts (safety margin {bucket.edge_tolerance}); replenishment reset "
                            "timing is unknown."
                        ),
                        required_wait_seconds=None,
                        remaining_wait_seconds=budget.remaining(now),
                        quota_wait_limit_seconds=budget.limit_seconds,
                        reset_timing_known=reset_known,
                    )
                    return QuotaRefused(diagnostics=diag, wait_budget_exceeded=False)
                if bucket.server_remaining - bucket.starts_since_snapshot - bucket.edge_tolerance <= 0:
                    return WaitDirective(kind=WaitDecisionKind.CONCURRENCY, delay_seconds=0.05)

            if rule.max_attempts is not None and rule.period_seconds is not None:
                self._prune(bucket, rule.period_seconds, now)
                if len(bucket.timestamps) >= rule.max_attempts:
                    earliest = bucket.timestamps[0]
                    delay = max(0.0, (earliest + rule.period_seconds) - now)
                    if delay > quota_wait_delay:
                        remaining = budget.remaining(now)
                        quota_wait_delay = delay
                        quota_wait_diag = QuotaDiagnostics(
                            service_id=policy.service_id,
                            scope_label=rule.scope,
                            reason=(
                                f"Quota rule '{rule.rule_id}' ({rule.max_attempts}/{rule.period_seconds:g}s) "
                                f"reached on {rule.scope}. Required wait {delay:.2f}s; "
                                f"remaining max_quota_wait allowance {_format_wait_allowance(remaining)}."
                            ),
                            required_wait_seconds=delay,
                            remaining_wait_seconds=remaining,
                            quota_wait_limit_seconds=budget.limit_seconds,
                            reset_timing_known=True,
                            wait_cause=f"quota rule '{rule.rule_id}' ({rule.max_attempts}/{rule.period_seconds:g}s)",
                        )

        if quota_wait_delay > 0.0:
            assert quota_wait_diag is not None
            if budget.would_exceed(quota_wait_delay, now):
                return QuotaRefused(diagnostics=quota_wait_diag, wait_budget_exceeded=True)
            return WaitDirective(
                kind=WaitDecisionKind.QUOTA, delay_seconds=quota_wait_delay, diagnostics=quota_wait_diag
            )

        # 3. Check concurrency cap (non-quota wait).
        if svc.in_flight >= policy.max_in_flight:
            return WaitDirective(kind=WaitDecisionKind.CONCURRENCY, delay_seconds=0.02)

        # 4. Check start-interval pacing (non-quota wait).
        if svc.last_started_at is not None and policy.minimum_interval_seconds > 0:
            elapsed = now - svc.last_started_at
            remaining_pace = policy.minimum_interval_seconds - elapsed
            if remaining_pace > 1e-12:
                return WaitDirective(kind=WaitDecisionKind.PACING, delay_seconds=remaining_pace)

        # 5. Reserve slot and quota timestamps atomically.
        grant_id = uuid4().hex
        svc.in_flight += 1
        svc.active_grant_starts[grant_id] = now
        if svc.last_started_at is None or now > svc.last_started_at:
            svc.last_started_at = now
        rule_seqs: dict[str, int] = {}
        for rule in policy.quotas:
            bkey = self._bucket_key(policy.service_id, rule, account_slot)
            bucket = self._bucket(bkey)
            seq = bucket.next_seq
            bucket.next_seq += 1
            rule_seqs[rule.rule_id] = seq
            bucket.in_flight_seqs.add(seq)
            if rule.accounting is QuotaAccountingKind.SERVER_HEADER_GUIDED and bucket.snapshot_seq > 0:
                bucket.starts_since_snapshot += 1
            if rule.max_attempts is not None and rule.period_seconds is not None:
                bucket.timestamps.append(now)
        if policy.rate_limit_feedback is not None:
            for rule in policy.quotas:
                bkey = self._bucket_key(policy.service_id, rule, account_slot)
                self._bucket(bkey).edge_tolerance = policy.rate_limit_feedback.edge_tolerance

        grant = LeaseGrant(
            grant_id=grant_id,
            service_id=policy.service_id,
            started_at=now,
            rule_seqs=rule_seqs,
            account_slot=account_slot,
            policy=policy,
        )
        self._active_grants[grant.grant_id] = grant
        return grant

    def try_acquire(
        self,
        policy: EffectiveServicePolicy,
        *,
        budget: CumulativeWaitBudget,
        account_key: str | None = None,
        now: float | None = None,
    ) -> AcquireDecision:
        account_slot = _opaque_account_slot(account_key)
        with self._cond:
            current = self._clock.monotonic() if now is None else now
            return self._evaluate_locked(policy, budget=budget, account_slot=account_slot, now=current)

    def acquire(
        self,
        policy: EffectiveServicePolicy,
        *,
        budget: CumulativeWaitBudget,
        account_key: str | None = None,
        sleeper: Sleeper | None = None,
        cancel_event: threading.Event | None = None,
    ) -> LeaseGrant:
        account_slot = _opaque_account_slot(account_key)
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
            with self._cond:
                now = self._clock.monotonic()
                decision = self._evaluate_locked(policy, budget=budget, account_slot=account_slot, now=now)
                if isinstance(decision, LeaseGrant):
                    return decision
                if isinstance(decision, QuotaRefused):
                    raise QuotaExceededError(decision.diagnostics, wait_budget_exceeded=decision.wait_budget_exceeded)

            # Perform wait outside the coordinator lock.
            if decision.kind is WaitDecisionKind.QUOTA:
                if decision.diagnostics is not None:
                    budget.notify_quota_wait(decision.diagnostics, delay_seconds=decision.delay_seconds, now=now)
                budget.begin_wait(now)
            try:
                self._wait_slice(decision.delay_seconds, sleeper=sleeper, cancel_event=cancel_event)
            finally:
                if decision.kind is WaitDecisionKind.QUOTA:
                    budget.end_wait(self._clock.monotonic())

    def _wait_slice(
        self,
        delay_seconds: float,
        *,
        sleeper: Sleeper | None,
        cancel_event: threading.Event | None,
    ) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt
        if sleeper is not None:
            sleeper(max(0.0, delay_seconds))
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
            return
        if cancel_event is not None:
            step = min(max(0.0, delay_seconds), 0.25)
            with self._cond:
                self._cond.wait(timeout=step)
            if cancel_event.is_set():
                raise KeyboardInterrupt
            return
        step = min(max(0.0, delay_seconds), 0.25)
        with self._cond:
            self._cond.wait(timeout=step)

    def record_attempt_completed(
        self,
        grant: LeaseGrant,
        *,
        status_code: int | None,
        rate_limit_headers: Mapping[str, str] = {},
        retry_after_seconds: float | None = None,
        redirect_hops: int = 0,
        policy: EffectiveServicePolicy | None = None,
        now: float | None = None,
    ) -> None:
        resolved_policy = policy if policy is not None else grant.policy
        with self._cond:
            if grant.grant_id in self._active_grants:
                self._completed_grant_ids.add(grant.grant_id)
            current = self._clock.monotonic() if now is None else now
            if resolved_policy is not None:
                feedback = resolved_policy.rate_limit_feedback
                rem = (
                    _parse_non_neg_int_header(rate_limit_headers, feedback.remaining_header)
                    if feedback is not None
                    else None
                )
                for rule in resolved_policy.quotas:
                    bkey = self._bucket_key(resolved_policy.service_id, rule, grant.account_slot)
                    bucket = self._bucket(bkey)
                    seq = grant.rule_seqs.get(rule.rule_id)
                    if redirect_hops > 0 and rule.max_attempts is not None and rule.period_seconds is not None:
                        for _ in range(redirect_hops):
                            bucket.timestamps.append(current)
                        if bucket.snapshot_seq > 0 and seq is not None and seq > bucket.snapshot_seq:
                            bucket.starts_since_snapshot += redirect_hops
                    if feedback is not None and rem is not None and seq is not None and seq >= bucket.snapshot_seq:
                        bucket.snapshot_seq = seq
                        bucket.server_remaining = rem
                        bucket.server_reported_at = current
                        # Count starts whose seq is strictly newer than this response's start seq.
                        bucket.starts_since_snapshot = sum(
                            1 for active_seq in bucket.in_flight_seqs if active_seq > seq
                        )
                if status_code == 429:
                    cb_key = self._cooldown_bucket_key(resolved_policy, grant.account_slot)
                    cb = self._bucket(cb_key)
                    if (
                        retry_after_seconds is not None
                        and math.isfinite(retry_after_seconds)
                        and retry_after_seconds >= 0
                    ):
                        cb.cooldown_until = current + retry_after_seconds
                        cb.cooldown_reason = f"Publisher HTTP 429 Retry-After={retry_after_seconds:g}s."
                        cb.cooldown_reset_known = True
                    elif feedback is not None and not feedback.reset_timing_known:
                        cb.server_exhausted = True
                        cb.server_exhausted_reason = "Publisher returned HTTP 429 without Retry-After or reset time."
                        for rule in resolved_policy.quotas:
                            b = self._bucket(self._bucket_key(resolved_policy.service_id, rule, grant.account_slot))
                            b.server_exhausted = True
                            b.server_exhausted_reason = "Publisher returned HTTP 429 without Retry-After or reset time."

    def _release_locked(self, grant: LeaseGrant, *, rollback_unused: bool) -> None:
        completed = grant.grant_id in self._completed_grant_ids
        if self._active_grants.pop(grant.grant_id, None) is None:
            return
        self._completed_grant_ids.discard(grant.grant_id)
        should_rollback = rollback_unused and not completed
        svc = self._services.get(grant.service_id)
        if svc is not None:
            if svc.in_flight > 0:
                svc.in_flight -= 1
            started = svc.active_grant_starts.pop(grant.grant_id, None)
            if (
                not should_rollback
                and started is not None
                and (svc.last_committed_started_at is None or started > svc.last_committed_started_at)
            ):
                svc.last_committed_started_at = started
            self._recompute_last_started_at(svc)
        for rule_id, seq in grant.rule_seqs.items():
            for prefix in ("shared", f"acct:{grant.account_slot}"):
                bucket = self._buckets.get((grant.service_id, rule_id, prefix))
                if bucket is None:
                    continue
                was_in_flight = seq in bucket.in_flight_seqs
                bucket.in_flight_seqs.discard(seq)
                if should_rollback and was_in_flight:
                    self._remove_timestamp(bucket.timestamps, grant.started_at)
                if bucket.snapshot_seq > 0:
                    bucket.starts_since_snapshot = sum(
                        1 for active_seq in bucket.in_flight_seqs if active_seq > bucket.snapshot_seq
                    )
        self._cond.notify_all()

    def release(self, grant: LeaseGrant) -> None:
        with self._cond:
            self._release_locked(grant, rollback_unused=False)

    def release_unused(self, grant: LeaseGrant) -> None:
        """Release an unused lease and undo its attempt, sequence, and pacing reservations."""
        with self._cond:
            self._release_locked(grant, rollback_unused=True)


_PROCESS_QUOTA_COORDINATOR = ProcessQuotaCoordinator()


def process_quota_coordinator() -> ProcessQuotaCoordinator:
    """Return the shared process-local quota coordinator."""
    return _PROCESS_QUOTA_COORDINATOR


def clear_process_quota_coordinator() -> None:
    """Reset all process-local quota reservations and history."""
    _PROCESS_QUOTA_COORDINATOR.clear()


@dataclass(slots=True)
class _PregrantedLeaseHolder:
    """Single-use thread-local handoff box for a scheduler-granted attempt lease."""

    grant: LeaseGrant
    coordinator: QuotaCoordinator | None = None
    consumed: bool = False


_PREGRANTED_LOCAL = threading.local()


@contextmanager
def use_pregranted_lease(
    grant: LeaseGrant,
    *,
    coordinator: QuotaCoordinator | None = None,
) -> Generator[_PregrantedLeaseHolder]:
    """Bind one scheduler-acquired ``LeaseGrant`` to the current worker thread for one attempt."""
    previous = getattr(_PREGRANTED_LOCAL, "holder", None)
    holder = _PregrantedLeaseHolder(grant=grant, coordinator=coordinator)
    _PREGRANTED_LOCAL.holder = holder
    try:
        yield holder
    finally:
        _PREGRANTED_LOCAL.holder = previous


def take_pregranted_lease(service_id: str) -> LeaseGrant | None:
    """Consume a pre-granted lease matching ``service_id`` once on the current worker thread."""
    holder = getattr(_PREGRANTED_LOCAL, "holder", None)
    if holder is None or holder.consumed or holder.grant.service_id != service_id:
        return None
    holder.consumed = True
    return holder.grant


def release_pregranted_lease() -> bool:
    """Release any unconsumed pre-granted lease bound to the current worker thread."""
    holder = getattr(_PREGRANTED_LOCAL, "holder", None)
    if holder is None or holder.consumed:
        return False
    holder.consumed = True
    coordinator = holder.coordinator
    if coordinator is None:
        return True
    if isinstance(coordinator, ProcessQuotaCoordinator):
        coordinator.release_unused(holder.grant)
    else:
        release_unused = getattr(coordinator, "release_unused", None)
        if callable(release_unused):
            release_unused(holder.grant)
        else:
            coordinator.release(holder.grant)
    return True
