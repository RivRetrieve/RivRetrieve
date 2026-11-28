"""Process-local quota coordination, cumulative wait budgets, and server feedback contracts."""

from __future__ import annotations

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
