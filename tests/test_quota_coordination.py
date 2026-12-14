"""Process-local quota coordination, cumulative wait budgets, and server feedback contracts."""

from __future__ import annotations

import logging
import math
import threading
from datetime import UTC, datetime, timedelta

import pytest

from rivretrieve._internal.quota import (
    CumulativeWaitBudget,
    ProcessQuotaCoordinator,
    QuotaCoordinator,
    QuotaDiagnostics,
    QuotaExceededError,
    QuotaRefused,
    WaitDecisionKind,
    WaitDirective,
)
from rivretrieve._internal.request_policy import (
    AuthTier,
    ConstraintBasis,
    OperatingRecommendation,
    PublisherServicePolicy,
    QuotaAccountingKind,
    QuotaDimension,
    QuotaRule,
    RateLimitFeedbackSpec,
    RequestPolicy,
    resolve_service_policy,
)


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self._lock = threading.Lock()
        self.now = start

    def monotonic(self) -> float:
        with self._lock:
            return self.now

    def utcnow(self) -> datetime:
        with self._lock:
            return datetime(2026, 11, 28, 12, 0, tzinfo=UTC) + timedelta(seconds=self.now)

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds


class FakeSleeper:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.sleeps: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.clock.advance(seconds)


def _rolling_policy(
    *,
    service_id: str = "quota.service",
    quotas: tuple[QuotaRule, ...],
    minimum_interval_seconds: float = 0.0,
    max_in_flight: int = 4,
    max_quota_wait_seconds: float = 30.0,
    feedback: RateLimitFeedbackSpec | None = None,
    caller_policy: RequestPolicy | None = None,
) -> object:
    decl = PublisherServicePolicy(
        service_id=service_id,
        host_origins=("https://quota.example",),
        operations=("observations",),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=minimum_interval_seconds,
            max_in_flight=max_in_flight,
            max_quota_wait_seconds=max_quota_wait_seconds,
            reason="Test quota declaration.",
        ),
        quotas=quotas,
        rate_limit_feedback=feedback,
    )
    return resolve_service_policy(
        decl,
        provider_ids=("test_provider",),
        auth_tier=AuthTier.KEYED,
        caller_policy=caller_policy,
    )


def test_cross_call_accounting_persists_across_policy_changes_and_never_resets() -> None:
    clock = FakeClock(0.0)
    sleeper = FakeSleeper(clock)
    coord = ProcessQuotaCoordinator(clock=clock)
    assert isinstance(coord, QuotaCoordinator)

    rule = QuotaRule(
        rule_id="burst",
        dimension=QuotaDimension.IP,
        max_attempts=2,
        period_seconds=10.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="2 attempts per 10 seconds.",
    )
    p1 = _rolling_policy(quotas=(rule,), max_quota_wait_seconds=15.0)
    p2 = _rolling_policy(quotas=(rule,), max_quota_wait_seconds=15.0, caller_policy=RequestPolicy(max_in_flight=1))

    b1 = CumulativeWaitBudget(limit_seconds=15.0, clock=clock)
    g1 = coord.acquire(p1, budget=b1, sleeper=sleeper)
    coord.record_attempt_completed(g1, status_code=200)
    coord.release(g1)

    clock.advance(1.0)
    b2 = CumulativeWaitBudget(limit_seconds=15.0, clock=clock)
    g2 = coord.acquire(p2, budget=b2, sleeper=sleeper)
    coord.record_attempt_completed(g2, status_code=200)
    coord.release(g2)

    # Third call even with another client/budget/policy must wait until oldest (t=0.0) + 10.0 = 10.0
    clock.advance(1.0)  # now = 2.0
    b3 = CumulativeWaitBudget(limit_seconds=15.0, clock=clock)
    g3 = coord.acquire(p1, budget=b3, sleeper=sleeper)
    assert clock.monotonic() == pytest.approx(10.0)
    assert sleeper.sleeps == [pytest.approx(8.0)]
    coord.release(g3)


def test_multiple_simultaneous_quota_windows_and_redirect_hops_are_enforced() -> None:
    clock = FakeClock(0.0)
    sleeper = FakeSleeper(clock)
    coord = ProcessQuotaCoordinator(clock=clock)

    short = QuotaRule(
        rule_id="short",
        dimension=QuotaDimension.IP,
        max_attempts=2,
        period_seconds=5.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="2 attempts per 5 s.",
    )
    long = QuotaRule(
        rule_id="long",
        dimension=QuotaDimension.IP,
        max_attempts=3,
        period_seconds=60.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="3 attempts per 60 s.",
    )
    policy = _rolling_policy(quotas=(short, long), max_quota_wait_seconds=100.0)
    budget = CumulativeWaitBudget(limit_seconds=100.0, clock=clock)

    # One attempt that followed 2 redirects consumes 3 attempts in total!
    g1 = coord.acquire(policy, budget=budget, sleeper=sleeper)
    coord.record_attempt_completed(g1, status_code=200, redirect_hops=2)
    coord.release(g1)

    # Both short (2/5s) and long (3/60s) are now exhausted; long dominates wait -> 60s
    decision = coord.try_acquire(policy, budget=budget)
    assert isinstance(decision, WaitDirective)
    assert decision.kind is WaitDecisionKind.QUOTA
    assert decision.delay_seconds == pytest.approx(60.0)


def test_cumulative_wait_budget_counts_overlapping_waits_once_and_excludes_pacing() -> None:
    clock = FakeClock(10.0)
    budget = CumulativeWaitBudget(limit_seconds=10.0, clock=clock)

    # Two overlapping quota waits from [10, 14] and [11, 15] -> union duration = 5s, not 4+4=8s!
    budget.begin_wait(10.0)
    budget.begin_wait(11.0)
    budget.end_wait(14.0)
    budget.end_wait(15.0)
    assert budget.used_seconds(15.0) == pytest.approx(5.0)
    assert budget.remaining(15.0) == pytest.approx(5.0)

    # Disjoint wait [20, 22] adds 2s -> total 7s used, 3s remaining.
    budget.begin_wait(20.0)
    budget.end_wait(22.0)
    assert budget.used_seconds(22.0) == pytest.approx(7.0)
    assert budget.remaining(22.0) == pytest.approx(3.0)

    # Normal pacing waits do NOT touch CumulativeWaitBudget
    sleeper = FakeSleeper(clock)
    coord = ProcessQuotaCoordinator(clock=clock)
    paced = _rolling_policy(quotas=(), minimum_interval_seconds=2.0, max_quota_wait_seconds=1.0)
    g1 = coord.acquire(paced, budget=budget, sleeper=sleeper)
    coord.release(g1)
    g2 = coord.acquire(paced, budget=budget, sleeper=sleeper)
    coord.release(g2)
    assert budget.used_seconds(clock.monotonic()) == pytest.approx(7.0)


def test_quota_exhaustion_discloses_unknown_reset_without_inventing_clock_boundary() -> None:
    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    feedback = RateLimitFeedbackSpec(
        limit_header="X-Ratelimit-Limit",
        remaining_header="X-Ratelimit-Remaining",
        auth_tiers=(AuthTier.KEYED,),
        reset_timing_known=False,
        edge_tolerance=1,
        notes="USGS reports remaining count without reset timestamps.",
    )
    policy = _rolling_policy(
        quotas=(
            QuotaRule(
                rule_id="hourly",
                dimension=QuotaDimension.ACCOUNT,
                max_attempts=1000,
                period_seconds=3600.0,
                accounting=QuotaAccountingKind.SERVER_HEADER_GUIDED,
                basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
                reason="1,000 requests/hour API key limit.",
                auth_tier=AuthTier.KEYED,
            ),
        ),
        feedback=feedback,
    )
    budget = CumulativeWaitBudget(limit_seconds=30.0, clock=clock)
    secret_account = "SUPER-SECRET-API-KEY-DO-NOT-PRINT"

    grant = coord.acquire(policy, budget=budget, account_key=secret_account, sleeper=FakeSleeper(clock))
    # Server says remaining=1 (at edge_tolerance=1 -> conservatively exhausted!) and no reset timestamp
    coord.record_attempt_completed(
        grant,
        status_code=200,
        rate_limit_headers={"X-Ratelimit-Limit": "1000", "X-Ratelimit-Remaining": "1"},
    )
    coord.release(grant)

    next_attempt = coord.try_acquire(policy, budget=budget, account_key=secret_account)
    assert isinstance(next_attempt, QuotaRefused)
    assert isinstance(next_attempt.diagnostics, QuotaDiagnostics)
    assert next_attempt.diagnostics.reset_timing_known is False
    assert "unknown" in next_attempt.diagnostics.reason.lower()
    assert secret_account not in repr(next_attempt)
    assert secret_account not in str(next_attempt)


def test_server_remaining_accounts_for_in_flight_and_out_of_order_responses() -> None:
    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    feedback = RateLimitFeedbackSpec(
        limit_header="X-RateLimit-Limit",
        remaining_header="X-RateLimit-Remaining",
        auth_tiers=(AuthTier.KEYED,),
        reset_timing_known=False,
        edge_tolerance=0,
    )
    policy = _rolling_policy(
        quotas=(
            QuotaRule(
                rule_id="hourly",
                dimension=QuotaDimension.ACCOUNT,
                max_attempts=100,
                period_seconds=3600.0,
                accounting=QuotaAccountingKind.SERVER_HEADER_GUIDED,
                basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
                reason="100 req/hr.",
                auth_tier=AuthTier.KEYED,
            ),
        ),
        feedback=feedback,
    )
    budget = CumulativeWaitBudget(limit_seconds=30.0, clock=clock)
    sleeper = FakeSleeper(clock)

    # Start g1 and g2 concurrently
    g1 = coord.acquire(policy, budget=budget, account_key="acct-1", sleeper=sleeper)
    clock.advance(0.1)
    g2 = coord.acquire(policy, budget=budget, account_key="acct-1", sleeper=sleeper)
    clock.advance(0.1)

    # Newer response (g2) completes FIRST saying remaining=2
    coord.record_attempt_completed(
        g2,
        status_code=200,
        rate_limit_headers={"X-RateLimit-Limit": "100", "X-RateLimit-Remaining": "2"},
    )
    coord.release(g2)

    # Older response (g1) completes SECOND with stale higher remaining=50 -> must NOT overwrite g2!
    coord.record_attempt_completed(
        g1,
        status_code=200,
        rate_limit_headers={"X-RateLimit-Limit": "100", "X-RateLimit-Remaining": "50"},
    )
    coord.release(g1)

    # Launch two more requests; server remaining was 2 from g2's snapshot, and 2 starts are in flight
    g3 = coord.acquire(policy, budget=budget, account_key="acct-1", sleeper=sleeper)
    g4 = coord.acquire(policy, budget=budget, account_key="acct-1", sleeper=sleeper)
    # Before g3/g4 respond, effective remaining is 2 - 2(in_flight) = 0 -> waits for in-flight completion.
    waiting = coord.try_acquire(policy, budget=budget, account_key="acct-1")
    assert isinstance(waiting, WaitDirective)
    assert waiting.kind is WaitDecisionKind.CONCURRENCY
    coord.record_attempt_completed(
        g3,
        status_code=200,
        rate_limit_headers={"X-RateLimit-Limit": "100", "X-RateLimit-Remaining": "0"},
    )
    coord.release(g3)
    coord.release(g4)
    blocked = coord.try_acquire(policy, budget=budget, account_key="acct-1")
    assert isinstance(blocked, QuotaRefused)


def test_quota_wait_budget_exceeded_and_cancellation() -> None:
    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    rule = QuotaRule(
        rule_id="burst",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=20.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 attempt per 20s.",
    )
    policy = _rolling_policy(quotas=(rule,), max_quota_wait_seconds=5.0)
    budget = CumulativeWaitBudget(limit_seconds=5.0, clock=clock)
    sleeper = FakeSleeper(clock)

    g1 = coord.acquire(policy, budget=budget, sleeper=sleeper)
    coord.record_attempt_completed(g1, status_code=200)
    coord.release(g1)

    with pytest.raises(QuotaExceededError) as exc_info:
        coord.acquire(policy, budget=budget, sleeper=sleeper)
    assert exc_info.value.diagnostics.remaining_wait_seconds == pytest.approx(5.0)
    assert exc_info.value.diagnostics.required_wait_seconds == pytest.approx(20.0)

    # Interruptible wait
    cancel = threading.Event()
    cancel.set()
    long_budget = CumulativeWaitBudget(limit_seconds=60.0, clock=clock)
    with pytest.raises(KeyboardInterrupt):
        coord.acquire(policy, budget=long_budget, sleeper=sleeper, cancel_event=cancel)


def test_server_header_guided_waits_for_in_flight_before_refusing() -> None:

    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    feedback = RateLimitFeedbackSpec(
        limit_header="X-RateLimit-Limit",
        remaining_header="X-RateLimit-Remaining",
        auth_tiers=(AuthTier.KEYED,),
        reset_timing_known=False,
        edge_tolerance=0,
    )
    policy = _rolling_policy(
        quotas=(
            QuotaRule(
                rule_id="hourly",
                dimension=QuotaDimension.ACCOUNT,
                max_attempts=100,
                period_seconds=3600.0,
                accounting=QuotaAccountingKind.SERVER_HEADER_GUIDED,
                basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
                reason="100 req/hr.",
                auth_tier=AuthTier.KEYED,
            ),
        ),
        feedback=feedback,
    )
    budget = CumulativeWaitBudget(limit_seconds=30.0, clock=clock)
    sleeper = FakeSleeper(clock)

    g1 = coord.acquire(policy, budget=budget, account_key="acct-x", sleeper=sleeper)
    coord.record_attempt_completed(
        g1,
        status_code=200,
        rate_limit_headers={"X-RateLimit-Limit": "100", "X-RateLimit-Remaining": "1"},
    )
    coord.release(g1)

    # Start g2 while remaining=1: now 1 start is in flight, server_remaining=1 (> edge_tolerance=0).
    g2 = coord.acquire(policy, budget=budget, account_key="acct-x", sleeper=sleeper)
    waiting = coord.try_acquire(policy, budget=budget, account_key="acct-x")
    assert isinstance(waiting, WaitDirective)
    assert waiting.kind is WaitDecisionKind.CONCURRENCY

    # Server confirms remaining=0 -> hard QuotaRefused.
    coord.record_attempt_completed(
        g2,
        status_code=200,
        rate_limit_headers={"X-RateLimit-Limit": "100", "X-RateLimit-Remaining": "0"},
    )
    coord.release(g2)
    refused = coord.try_acquire(policy, budget=budget, account_key="acct-x")
    assert isinstance(refused, QuotaRefused)


def test_http_429_without_reset_persists_with_empty_quotas_and_pregranted_handoff() -> None:
    from rivretrieve._internal.quota import take_pregranted_lease, use_pregranted_lease

    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    feedback = RateLimitFeedbackSpec(
        auth_tiers=(AuthTier.KEYED,),
        reset_timing_known=False,
    )
    policy = _rolling_policy(service_id="empty.quotas", quotas=(), feedback=feedback)
    budget = CumulativeWaitBudget(limit_seconds=30.0, clock=clock)
    sleeper = FakeSleeper(clock)

    g1 = coord.acquire(policy, budget=budget, sleeper=sleeper)
    with use_pregranted_lease(g1) as holder:
        taken = take_pregranted_lease("empty.quotas")
        assert taken == g1
        assert holder.consumed is True
        assert take_pregranted_lease("empty.quotas") is None

    coord.record_attempt_completed(g1, status_code=429, retry_after_seconds=None, policy=policy)
    coord.release(g1)

    decision = coord.try_acquire(policy, budget=budget)
    assert isinstance(decision, QuotaRefused)
    assert decision.wait_budget_exceeded is False
    assert decision.diagnostics.reset_timing_known is False


def test_server_header_guided_failure_without_header_and_429_with_retry_after() -> None:
    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    feedback = RateLimitFeedbackSpec(
        auth_tiers=(AuthTier.KEYED,),
        remaining_header="X-RateLimit-Remaining",
        limit_header="X-RateLimit-Limit",
        reset_timing_known=True,
    )
    rule = QuotaRule(
        rule_id="header_quota",
        dimension=QuotaDimension.ACCOUNT,
        max_attempts=None,
        period_seconds=None,
        accounting=QuotaAccountingKind.SERVER_HEADER_GUIDED,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="Header-guided server quota.",
    )
    policy = _rolling_policy(service_id="hdr.fail", quotas=(rule,), feedback=feedback)
    budget = CumulativeWaitBudget(limit_seconds=30.0, clock=clock)
    sleeper = FakeSleeper(clock)

    # 1. Establish snapshot: 1 remaining
    g1 = coord.acquire(policy, budget=budget, account_key="acct-h", sleeper=sleeper)
    coord.record_attempt_completed(
        g1,
        status_code=200,
        rate_limit_headers={"X-RateLimit-Remaining": "1"},
        policy=policy,
    )
    coord.release(g1)

    # 2. Next request fails (e.g. network timeout / status_code=None) without remaining headers.
    # Release must clear its seq from starts_since_snapshot so the next attempt does not livelock.
    g2 = coord.acquire(policy, budget=budget, account_key="acct-h", sleeper=sleeper)
    coord.record_attempt_completed(g2, status_code=None, policy=policy)
    coord.release(g2)

    g3 = coord.try_acquire(policy, budget=budget, account_key="acct-h")
    assert not isinstance(g3, (WaitDirective, QuotaRefused))

    # 3. Server returns HTTP 429 with BOTH X-RateLimit-Remaining: 0 and Retry-After: 5.
    # After 5s cooldown expires, subsequent acquisition must be admitted rather than stuck at remaining=0.
    coord.record_attempt_completed(
        g3,
        status_code=429,
        retry_after_seconds=5.0,
        rate_limit_headers={"X-RateLimit-Remaining": "0"},
        policy=policy,
    )
    coord.release(g3)

    waiting = coord.try_acquire(policy, budget=budget, account_key="acct-h")
    assert isinstance(waiting, WaitDirective)
    assert waiting.kind is WaitDecisionKind.QUOTA
    assert waiting.delay_seconds == pytest.approx(5.0)

    clock.advance(5.0)
    g4 = coord.try_acquire(policy, budget=budget, account_key="acct-h")
    assert not isinstance(g4, (WaitDirective, QuotaRefused))
    coord.release(g4)


def test_unbounded_wait_budget_and_multiple_rolling_cycles() -> None:
    clock = FakeClock(0.0)
    sleeper = FakeSleeper(clock)
    coord = ProcessQuotaCoordinator(clock=clock)

    for bad_limit in (-1.0, -math.inf, math.nan, True, False):
        with pytest.raises(ValueError, match="max_quota_wait"):
            CumulativeWaitBudget(limit_seconds=bad_limit, clock=clock)  # type: ignore[arg-type]

    b_none = CumulativeWaitBudget(limit_seconds=None, clock=clock)
    b_inf = CumulativeWaitBudget(limit_seconds=math.inf, clock=clock)
    for b in (b_none, b_inf):
        assert b.limit_seconds is None
        assert b.remaining() is None
        assert b.would_exceed(10_000.0) is False

    rule = QuotaRule(
        rule_id="ip_cycle",
        dimension=QuotaDimension.IP,
        max_attempts=2,
        period_seconds=20.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="2 attempts per 20s.",
    )
    decl = PublisherServicePolicy(
        service_id="cycle.svc",
        host_origins=("https://cycle.example",),
        operations=("observations",),
        recommendations=OperatingRecommendation(minimum_interval_seconds=0.0, max_in_flight=4),
        quotas=(rule,),
    )
    policy = resolve_service_policy(decl, provider_ids=("cycle_provider",))
    assert policy.max_quota_wait_seconds is None

    # Execute 5 requests across 3 rolling cycles (2 + 2 + 1) -> two 20s waits, total 40s > old 30s default.
    for _ in range(5):
        grant = coord.acquire(policy, budget=b_none, sleeper=sleeper)
        coord.record_attempt_completed(grant, status_code=200)
        coord.release(grant)

    assert sleeper.sleeps == [pytest.approx(20.0), pytest.approx(20.0)]
    assert b_none.used_seconds() == pytest.approx(40.0)
    assert b_none.remaining() is None


def test_unbounded_unknown_reset_exhaustion_fails_fast_with_none_fields() -> None:
    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    feedback = RateLimitFeedbackSpec(
        limit_header="X-RateLimit-Limit",
        remaining_header="X-RateLimit-Remaining",
        auth_tiers=(AuthTier.KEYED,),
        reset_timing_known=False,
        edge_tolerance=1,
    )
    decl = PublisherServicePolicy(
        service_id="unknown.reset",
        host_origins=("https://unknown.example",),
        operations=("observations",),
        recommendations=OperatingRecommendation(minimum_interval_seconds=0.0, max_in_flight=2),
        quotas=(
            QuotaRule(
                rule_id="hourly",
                dimension=QuotaDimension.ACCOUNT,
                max_attempts=1000,
                period_seconds=3600.0,
                accounting=QuotaAccountingKind.SERVER_HEADER_GUIDED,
                basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
                reason="1,000 req/hr.",
                auth_tier=AuthTier.KEYED,
            ),
        ),
        rate_limit_feedback=feedback,
    )
    policy = resolve_service_policy(decl, provider_ids=("usgs_test",), auth_tier=AuthTier.KEYED)
    budget = CumulativeWaitBudget(limit_seconds=None, clock=clock)
    sleeper = FakeSleeper(clock)

    g1 = coord.acquire(policy, budget=budget, account_key="acct-u", sleeper=sleeper)
    coord.record_attempt_completed(
        g1,
        status_code=200,
        rate_limit_headers={"X-RateLimit-Remaining": "1"},
    )
    coord.release(g1)

    refused = coord.try_acquire(policy, budget=budget, account_key="acct-u")
    assert isinstance(refused, QuotaRefused)
    assert refused.wait_budget_exceeded is False
    assert refused.diagnostics.remaining_wait_seconds is None
    assert refused.diagnostics.quota_wait_limit_seconds is None

    # HTTP 429 without Retry-After on unknown-reset service also fails fast with None limit/remaining
    g2 = coord.acquire(policy, budget=budget, account_key="acct-other", sleeper=sleeper)
    coord.record_attempt_completed(g2, status_code=429, retry_after_seconds=None, policy=policy)
    coord.release(g2)

    refused_429 = coord.try_acquire(policy, budget=budget, account_key="acct-other")
    assert isinstance(refused_429, QuotaRefused)
    assert refused_429.wait_budget_exceeded is False
    assert refused_429.diagnostics.remaining_wait_seconds is None
    assert refused_429.diagnostics.quota_wait_limit_seconds is None
    assert "unbounded" in refused_429.diagnostics.reason


def test_finite_max_quota_wait_refusal_mentions_setting_name() -> None:
    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    rule = QuotaRule(
        rule_id="burst",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=20.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 attempt per 20s.",
    )
    policy = _rolling_policy(quotas=(rule,), max_quota_wait_seconds=5.0)
    budget = CumulativeWaitBudget(limit_seconds=5.0, clock=clock)
    sleeper = FakeSleeper(clock)

    g1 = coord.acquire(policy, budget=budget, sleeper=sleeper)
    coord.record_attempt_completed(g1, status_code=200)
    coord.release(g1)

    with pytest.raises(QuotaExceededError) as exc_info:
        coord.acquire(policy, budget=budget, sleeper=sleeper)
    assert exc_info.value.wait_budget_exceeded is True
    assert "max_quota_wait" in exc_info.value.diagnostics.reason


def test_quota_wait_notices_threshold_debounce_muting_and_cancellation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    root_pkg_logger = logging.getLogger("rivretrieve")
    quota_logger = logging.getLogger("rivretrieve.quota")
    assert not any(isinstance(h, logging.NullHandler) for h in root_pkg_logger.handlers)
    assert not any(isinstance(h, logging.NullHandler) for h in quota_logger.handlers)

    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    secret_key = "SUPER-SECRET-TOKEN-NOTICE"

    # 1) Brief sub-threshold quota waits (< 5.0s, e.g. 0.1s and 4.9s) stay silent.
    short_rule = QuotaRule(
        rule_id="short_burst",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=4.9,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 per 4.9s.",
    )
    short_policy = _rolling_policy(service_id="short.svc", quotas=(short_rule,), max_quota_wait_seconds=30.0)
    short_budget = CumulativeWaitBudget(limit_seconds=None, clock=clock)
    sleeper = FakeSleeper(clock)

    with caplog.at_level(logging.WARNING, logger="rivretrieve"):
        g = coord.acquire(short_policy, budget=short_budget, account_key=secret_key, sleeper=sleeper)
        coord.record_attempt_completed(g, status_code=200)
        coord.release(g)
        g2 = coord.acquire(short_policy, budget=short_budget, account_key=secret_key, sleeper=sleeper)
        coord.record_attempt_completed(g2, status_code=200)
        coord.release(g2)
    assert [r for r in caplog.records if r.name == "rivretrieve.quota"] == []

    # 2) Substantial wait (>= 5.0s) emits ONE WARNING notice per pause episode per service,
    #    even across repeated 0.25s cancel-event wait slices, and a SECOND notice on the next cycle.
    caplog.clear()
    long_rule = QuotaRule(
        rule_id="ip_5min",
        dimension=QuotaDimension.ACCOUNT,
        max_attempts=1,
        period_seconds=10.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 per 10s.",
    )
    long_decl = PublisherServicePolicy(
        service_id="notice.svc",
        host_origins=("https://notice.example",),
        operations=("observations",),
        recommendations=OperatingRecommendation(minimum_interval_seconds=0.0, max_in_flight=2),
        quotas=(long_rule,),
    )
    long_policy = resolve_service_policy(long_decl, provider_ids=("notice_p",))
    long_budget = CumulativeWaitBudget(limit_seconds=None, clock=clock)
    cancel = threading.Event()

    def sliced_sleeper(delay: float) -> None:
        # Simulate short 0.25s polling slices like cancel-aware waiting
        step = min(delay, 0.25)
        clock.advance(step)

    with caplog.at_level(logging.WARNING, logger="rivretrieve"):
        a1 = coord.acquire(long_policy, budget=long_budget, account_key=secret_key, sleeper=sliced_sleeper)
        coord.record_attempt_completed(a1, status_code=200)
        coord.release(a1)
        a2 = coord.acquire(
            long_policy,
            budget=long_budget,
            account_key=secret_key,
            sleeper=sliced_sleeper,
            cancel_event=cancel,
        )
        coord.record_attempt_completed(a2, status_code=200)
        coord.release(a2)
        # Second distinct pause episode
        a3 = coord.acquire(
            long_policy,
            budget=long_budget,
            account_key=secret_key,
            sleeper=sliced_sleeper,
            cancel_event=cancel,
        )
        coord.record_attempt_completed(a3, status_code=200)
        coord.release(a3)

    notices = [r for r in caplog.records if r.name == "rivretrieve.quota"]
    assert len(notices) == 2
    for rec in notices:
        assert rec.levelno == logging.WARNING
        msg = rec.getMessage()
        assert "notice.svc" in msg
        assert "ip_5min" in msg
        assert "10.0s" in msg
        assert secret_key not in msg
        assert "max_quota_wait" not in msg  # omitted when unbounded

    # 3) Finite cap includes remaining max_quota_wait in the notice; muting suppresses it.
    caplog.clear()
    finite_budget = CumulativeWaitBudget(limit_seconds=25.0, clock=clock)
    clock.advance(10.0)
    b1 = coord.acquire(long_policy, budget=finite_budget, sleeper=sleeper)
    coord.record_attempt_completed(b1, status_code=200)
    coord.release(b1)
    with caplog.at_level(logging.WARNING, logger="rivretrieve"):
        b2 = coord.acquire(long_policy, budget=finite_budget, sleeper=sleeper)
        coord.record_attempt_completed(b2, status_code=200)
        coord.release(b2)
    finite_notices = [r for r in caplog.records if r.name == "rivretrieve.quota"]
    assert len(finite_notices) == 1
    assert "remaining max_quota_wait: 25.0s" in finite_notices[0].getMessage()

    captured: list[logging.LogRecord] = []

    class _ListHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record)

    handler = _ListHandler()
    prev_level = root_pkg_logger.level
    root_pkg_logger.addHandler(handler)
    try:
        root_pkg_logger.setLevel(logging.ERROR)
        muted_budget = CumulativeWaitBudget(limit_seconds=None, clock=clock)
        clock.advance(10.0)
        m1 = coord.acquire(long_policy, budget=muted_budget, sleeper=sleeper)
        coord.record_attempt_completed(m1, status_code=200)
        coord.release(m1)
        m2 = coord.acquire(long_policy, budget=muted_budget, sleeper=sleeper)
        coord.record_attempt_completed(m2, status_code=200)
        coord.release(m2)
        assert captured == []
    finally:
        root_pkg_logger.removeHandler(handler)
        root_pkg_logger.setLevel(prev_level)

    # 4) KeyboardInterrupt cancels a long unbounded quota wait promptly.
    cancel_now = threading.Event()
    b3 = coord.acquire(long_policy, budget=long_budget, sleeper=sleeper)
    coord.record_attempt_completed(b3, status_code=200)
    coord.release(b3)
    cancel_now.set()
    with pytest.raises(KeyboardInterrupt):
        coord.acquire(long_policy, budget=long_budget, sleeper=sleeper, cancel_event=cancel_now)


def test_release_unused_rolls_back_in_flight_rolling_quota_and_phantom_pacing() -> None:
    from rivretrieve._internal.quota import (
        LeaseGrant,
        release_pregranted_lease,
        take_pregranted_lease,
        use_pregranted_lease,
    )

    clock = FakeClock(10.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    rule = QuotaRule(
        rule_id="one_per_minute",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=60.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 req / 60s.",
    )
    policy = _rolling_policy(
        service_id="unused.rollback",
        quotas=(rule,),
        minimum_interval_seconds=0.5,
        max_in_flight=1,
    )
    budget = CumulativeWaitBudget(limit_seconds=30.0, clock=clock)

    grant = coord.try_acquire(policy, budget=budget)
    assert isinstance(grant, LeaseGrant)
    assert coord._service_state("unused.rollback").in_flight == 1

    with use_pregranted_lease(grant, coordinator=coord) as holder:
        assert release_pregranted_lease() is True
        assert holder.consumed is True
        assert release_pregranted_lease() is False
        assert take_pregranted_lease("unused.rollback") is None

    svc = coord._service_state("unused.rollback")
    assert svc.in_flight == 0
    assert svc.last_started_at is None
    bucket = coord._buckets[("unused.rollback", "one_per_minute", "shared")]
    assert list(bucket.timestamps) == []

    second = coord.try_acquire(policy, budget=budget)
    assert isinstance(second, LeaseGrant)
    coord.release(second)


def test_release_unused_preserves_prior_pacing_and_handles_out_of_order_rollbacks() -> None:
    from rivretrieve._internal.quota import LeaseGrant

    clock = FakeClock(10.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    policy = _rolling_policy(
        service_id="unused.pacing",
        quotas=(),
        minimum_interval_seconds=1.0,
        max_in_flight=3,
    )
    budget = CumulativeWaitBudget(limit_seconds=30.0, clock=clock)

    g1 = coord.try_acquire(policy, budget=budget)
    assert isinstance(g1, LeaseGrant)
    coord.release(g1)

    clock.advance(1.0)
    g2 = coord.try_acquire(policy, budget=budget)
    assert isinstance(g2, LeaseGrant)

    clock.advance(1.0)
    g3 = coord.try_acquire(policy, budget=budget)
    assert isinstance(g3, LeaseGrant)

    coord.release_unused(g2)
    assert coord._service_state("unused.pacing").last_started_at == pytest.approx(12.0)

    coord.release_unused(g3)
    assert coord._service_state("unused.pacing").last_started_at == pytest.approx(10.0)
    assert coord._service_state("unused.pacing").in_flight == 0

    clock_inflight = FakeClock(10.0)
    coord_inflight = ProcessQuotaCoordinator(clock=clock_inflight)
    strict_policy = _rolling_policy(
        service_id="unused.pacing.inflight",
        quotas=(),
        minimum_interval_seconds=1.5,
        max_in_flight=3,
    )
    budget_inflight = CumulativeWaitBudget(limit_seconds=30.0, clock=clock_inflight)

    active_real = coord_inflight.try_acquire(strict_policy, budget=budget_inflight)
    assert isinstance(active_real, LeaseGrant)
    clock_inflight.advance(1.5)
    abandoned = coord_inflight.try_acquire(strict_policy, budget=budget_inflight)
    assert isinstance(abandoned, LeaseGrant)
    coord_inflight.release_unused(abandoned)
    assert coord_inflight._service_state("unused.pacing.inflight").last_started_at == pytest.approx(10.0)

    clock_inflight.now = 11.0
    pacing_wait = coord_inflight.try_acquire(strict_policy, budget=budget_inflight)
    assert isinstance(pacing_wait, WaitDirective)
    assert pacing_wait.kind == WaitDecisionKind.PACING
    assert pacing_wait.delay_seconds == pytest.approx(0.5)
    coord_inflight.release(active_real)


def test_release_unused_rolls_back_server_header_guided_starts_since_snapshot() -> None:
    from rivretrieve._internal.quota import LeaseGrant

    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    feedback = RateLimitFeedbackSpec(
        auth_tiers=(AuthTier.KEYED,),
        remaining_header="X-RateLimit-Remaining",
        limit_header="X-RateLimit-Limit",
        reset_timing_known=True,
        edge_tolerance=0,
    )
    rule = QuotaRule(
        rule_id="header_quota",
        dimension=QuotaDimension.ACCOUNT,
        max_attempts=None,
        period_seconds=None,
        accounting=QuotaAccountingKind.SERVER_HEADER_GUIDED,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="Header-guided quota.",
    )
    policy = _rolling_policy(service_id="unused.header", quotas=(rule,), max_in_flight=4, feedback=feedback)
    budget = CumulativeWaitBudget(limit_seconds=30.0, clock=clock)

    g1 = coord.try_acquire(policy, budget=budget, account_key="acct-1")
    assert isinstance(g1, LeaseGrant)
    coord.record_attempt_completed(
        g1,
        status_code=200,
        rate_limit_headers={"X-RateLimit-Remaining": "2", "X-RateLimit-Limit": "10"},
    )
    coord.release(g1)

    g2 = coord.try_acquire(policy, budget=budget, account_key="acct-1")
    assert isinstance(g2, LeaseGrant)
    g3 = coord.try_acquire(policy, budget=budget, account_key="acct-1")
    assert isinstance(g3, LeaseGrant)

    blocked = coord.try_acquire(policy, budget=budget, account_key="acct-1")
    assert isinstance(blocked, WaitDirective)
    assert blocked.kind == WaitDecisionKind.CONCURRENCY

    coord.release_unused(g3)
    bucket = coord._buckets[("unused.header", "header_quota", f"acct:{g3.account_slot}")]
    assert g3.rule_seqs["header_quota"] not in bucket.in_flight_seqs
    assert bucket.starts_since_snapshot == 1

    g4 = coord.try_acquire(policy, budget=budget, account_key="acct-1")
    assert isinstance(g4, LeaseGrant)
    coord.release(g2)
    coord.release(g4)


def test_release_pregranted_lease_no_double_release_and_custom_coordinator_fallback() -> None:
    from rivretrieve._internal.execution import RequestScheduler, ScheduledTask
    from rivretrieve._internal.quota import LeaseGrant, release_pregranted_lease

    clock = FakeClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    policy = _rolling_policy(service_id="unused.sched", quotas=(), max_in_flight=1)
    budget = CumulativeWaitBudget(limit_seconds=30.0, clock=clock)

    scheduler = RequestScheduler(
        service_policies={"unused.sched": policy},
        default_policy=policy,
        coordinator=coord,
        wait_budget=budget,
        clock=clock,
    )

    def drop_lease() -> bool:
        return release_pregranted_lease()

    outcomes = scheduler.run([ScheduledTask(task_id="t1", service_id="unused.sched", order_key=(0,), run=drop_lease)])
    assert outcomes[0].value is True
    assert outcomes[0].error is None
    assert coord._active_grants == {}
    assert coord._service_state("unused.sched").in_flight == 0

    class _MinimalCoordinator:
        def __init__(self) -> None:
            self.release_calls: list[str] = []
            self.completed_calls: list[str] = []

        def try_acquire(
            self,
            policy: object,
            *,
            budget: CumulativeWaitBudget,
            account_key: str | None = None,
            now: float | None = None,
        ) -> LeaseGrant:
            return LeaseGrant(
                grant_id="custom-1",
                service_id="unused.custom",
                started_at=0.0 if now is None else now,
                rule_seqs={},
                account_slot="anonymous",
            )

        def acquire(
            self,
            policy: object,
            *,
            budget: CumulativeWaitBudget,
            account_key: str | None = None,
            sleeper: object | None = None,
            cancel_event: threading.Event | None = None,
        ) -> LeaseGrant:
            return self.try_acquire(policy, budget=budget, account_key=account_key)

        def record_attempt_completed(
            self,
            grant: LeaseGrant,
            *,
            status_code: int | None,
            rate_limit_headers: object = {},
            retry_after_seconds: float | None = None,
            redirect_hops: int = 0,
            policy: object | None = None,
            now: float | None = None,
        ) -> None:
            self.completed_calls.append(grant.grant_id)

        def release(self, grant: LeaseGrant) -> None:
            self.release_calls.append(grant.grant_id)

        def clear(self) -> None:
            self.release_calls.clear()
            self.completed_calls.clear()

    custom = _MinimalCoordinator()
    assert isinstance(custom, QuotaCoordinator)
    custom_policy = _rolling_policy(service_id="unused.custom", quotas=(), max_in_flight=1)
    custom_scheduler = RequestScheduler(
        service_policies={"unused.custom": custom_policy},
        default_policy=custom_policy,
        coordinator=custom,
        wait_budget=CumulativeWaitBudget(limit_seconds=30.0, clock=clock),
        clock=clock,
    )
    custom_outcomes = custom_scheduler.run(
        [ScheduledTask(task_id="c1", service_id="unused.custom", order_key=(0,), run=drop_lease)]
    )
    assert custom_outcomes[0].value is True
    assert custom_outcomes[0].error is None
    assert custom.release_calls == ["custom-1"]
    assert custom.completed_calls == []
