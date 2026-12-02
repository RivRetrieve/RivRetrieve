"""Three-layer publisher request policy resolution, enforcement, and inspection contracts."""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal.request_policy import (
    AccountQuotaAllowance,
    AuthTier,
    ConstraintBasis,
    EffectivePolicy,
    EffectiveServicePolicy,
    OperatingRecommendation,
    PolicyViolationError,
    PublisherServicePolicy,
    QuotaAccountingKind,
    QuotaDimension,
    QuotaRule,
    RateLimitFeedbackSpec,
    RequestPolicy,
    ServicePolicyOverride,
    resolve_service_policy,
)


def _sample_service_policy() -> PublisherServicePolicy:
    return PublisherServicePolicy(
        service_id="sample.api",
        host_origins=("https://api.sample.example",),
        operations=("observations", "metadata"),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=0.5,
            max_in_flight=4,
            max_quota_wait_seconds=30.0,
            timeout_seconds=45.0,
            stream_read_timeout_seconds=60.0,
            backoff_seconds=(1.0, 2.0),
            max_retry_delay_seconds=60.0,
            max_pending_results=8,
            batch_size=25,
            page_size=2500,
            request_window_days=365,
            reason=" RivRetrieve default balanced throughput for sampled API.",
        ),
        anonymous_recommendations=OperatingRecommendation(
            minimum_interval_seconds=1.0,
            max_in_flight=1,
            max_quota_wait_seconds=20.0,
            timeout_seconds=45.0,
            stream_read_timeout_seconds=60.0,
            backoff_seconds=(1.0, 2.0),
            max_retry_delay_seconds=60.0,
            max_pending_results=4,
            batch_size=10,
            page_size=1000,
            request_window_days=90,
            reason="Conservative unauthenticated default because anonymous limits are unknown.",
        ),
        quotas=(
            QuotaRule(
                rule_id="ip_burst",
                dimension=QuotaDimension.IP,
                max_attempts=180,
                period_seconds=60.0,
                accounting=QuotaAccountingKind.ROLLING_WINDOW,
                basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
                reason="Publisher blocks IP addresses exceeding 180 requests per minute.",
                evidence=("https://api.sample.example/docs/limits",),
                auth_tier=AuthTier.ALL,
                allow_account_allowance=False,
            ),
            QuotaRule(
                rule_id="account_hourly",
                dimension=QuotaDimension.ACCOUNT,
                max_attempts=1000,
                period_seconds=3600.0,
                accounting=QuotaAccountingKind.SERVER_HEADER_GUIDED,
                basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
                reason="Default API key tier permits 1,000 requests per hour.",
                evidence=("https://api.sample.example/docs/key-tier",),
                auth_tier=AuthTier.KEYED,
                allow_account_allowance=True,
            ),
        ),
        min_interval_restriction=(
            0.25,
            ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            "Publisher guidance requires at least 0.25 s between starts.",
            ("https://api.sample.example/docs/pacing",),
        ),
        max_in_flight_restriction=(
            6,
            ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            "Publisher allows at most 6 concurrent connections.",
            ("https://api.sample.example/docs/concurrency",),
        ),
        max_batch_size_restriction=(
            50,
            ConstraintBasis.CORRECTNESS_BOUND,
            "Batching above 50 IDs triggers truncated responses.",
            ("https://api.sample.example/docs/batch",),
        ),
        max_page_size_restriction=(
            5000,
            ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            "Upstream endpoint rejects page sizes above 5,000 rows.",
            ("https://api.sample.example/docs/paging",),
        ),
        rate_limit_feedback=RateLimitFeedbackSpec(
            limit_header="X-RateLimit-Limit",
            remaining_header="X-RateLimit-Remaining",
            reset_timing_known=False,
            edge_tolerance=2,
            notes="API returns hourly limit and remaining count without reset timestamps.",
        ),
        notes="Sample publisher declaration for contract testing.",
    )


def test_policy_resolution_separates_three_layers_and_respects_precedence() -> None:
    declaration = _sample_service_policy()

    baseline = resolve_service_policy(
        declaration,
        provider_ids=("sample_provider",),
        auth_tier=AuthTier.KEYED,
    )
    assert isinstance(baseline, EffectiveServicePolicy)
    assert baseline.service_id == "sample.api"
    assert baseline.provider_ids == ("sample_provider",)
    assert baseline.host_origins == ("https://api.sample.example",)
    assert baseline.minimum_interval_seconds == 0.5
    assert baseline.max_in_flight == 4
    assert baseline.max_quota_wait_seconds == 30.0
    assert baseline.batch_size == 25
    assert baseline.page_size == 2500
    assert baseline.settings["minimum_interval_seconds"].basis is ConstraintBasis.OPERATING_RECOMMENDATION
    assert baseline.settings["minimum_interval_seconds"].unit == "s"
    assert baseline.settings["minimum_interval_seconds"].publisher_bound == 0.25
    assert (
        baseline.settings["max_batch_size" if "max_batch_size" in baseline.settings else "batch_size"].publisher_bound
        == 50
    )
    assert len(baseline.quotas) == 2

    # Precedence: recommendation < env < RequestPolicy globals < service override < max_quota_wait kwarg
    caller = RequestPolicy(
        max_quota_wait=120.0,
        max_in_flight=3,
        minimum_interval_seconds=0.8,
        batch_size=15,
        services={
            "sample.api": ServicePolicyOverride(
                max_quota_wait=240.0,
                max_in_flight=2,
                minimum_interval_seconds=1.2,
                page_size=1000,
            )
        },
    )
    resolved = resolve_service_policy(
        declaration,
        provider_ids=("sample_provider",),
        auth_tier=AuthTier.KEYED,
        caller_policy=caller,
        max_quota_wait=600.0,
        env={"RIVRETRIEVE_MAX_QUOTA_WAIT": "45", "RIVRETRIEVE_MAX_IN_FLIGHT": "5"},
    )
    assert resolved.max_quota_wait_seconds == 600.0
    assert resolved.max_in_flight == 2
    assert resolved.minimum_interval_seconds == 1.2
    assert resolved.batch_size == 15
    assert resolved.page_size == 1000
    assert resolved.settings["max_quota_wait_seconds"].basis is ConstraintBasis.CALLER_PREFERENCE
    assert resolved.settings["max_in_flight"].basis is ConstraintBasis.CALLER_PREFERENCE
    assert resolved.settings["max_in_flight"].recommended_value == 4

    env_only = resolve_service_policy(
        declaration,
        provider_ids=("sample_provider",),
        auth_tier=AuthTier.KEYED,
        env={"RIVRETRIEVE_MAX_QUOTA_WAIT": "75", "RIVRETRIEVE_MAX_IN_FLIGHT": "2"},
    )
    assert env_only.max_quota_wait_seconds == 75.0
    assert env_only.max_in_flight == 2


def test_policy_selects_conservative_anonymous_tier_and_filters_keyed_quotas() -> None:
    declaration = _sample_service_policy()

    anon = resolve_service_policy(
        declaration,
        provider_ids=("sample_provider",),
        auth_tier=AuthTier.ANONYMOUS,
    )
    assert anon.minimum_interval_seconds == 1.0
    assert anon.max_in_flight == 1
    assert anon.batch_size == 10
    assert [q.rule_id for q in anon.quotas] == ["ip_burst"]


def test_caller_cannot_bypass_publisher_restrictions_or_correctness_bounds() -> None:
    declaration = _sample_service_policy()

    with pytest.raises(PolicyViolationError, match="minimum_interval_seconds"):
        resolve_service_policy(
            declaration,
            provider_ids=("sample_provider",),
            auth_tier=AuthTier.KEYED,
            caller_policy=RequestPolicy(minimum_interval_seconds=0.1),
        )

    with pytest.raises(PolicyViolationError, match="max_in_flight"):
        resolve_service_policy(
            declaration,
            provider_ids=("sample_provider",),
            auth_tier=AuthTier.KEYED,
            caller_policy=RequestPolicy(max_in_flight=8),
        )

    with pytest.raises(PolicyViolationError, match="batch_size"):
        resolve_service_policy(
            declaration,
            provider_ids=("sample_provider",),
            auth_tier=AuthTier.KEYED,
            caller_policy=RequestPolicy(batch_size=100),
        )

    with pytest.raises(PolicyViolationError, match="page_size"):
        resolve_service_policy(
            declaration,
            provider_ids=("sample_provider",),
            auth_tier=AuthTier.KEYED,
            caller_policy=RequestPolicy(page_size=6000),
        )


def test_explicit_account_quota_allowance_requires_eligible_rule_and_active_key() -> None:
    declaration = _sample_service_policy()

    boosted = resolve_service_policy(
        declaration,
        provider_ids=("sample_provider",),
        auth_tier=AuthTier.KEYED,
        caller_policy=RequestPolicy(
            account_allowances=(
                AccountQuotaAllowance(
                    service_id="sample.api",
                    rule_id="account_hourly",
                    max_attempts=5000,
                    period_seconds=3600.0,
                    reason="USGS Research Program elevated API key agreement",
                ),
            )
        ),
    )
    account_rule = next(q for q in boosted.quotas if q.rule_id == "account_hourly")
    assert account_rule.max_attempts == 5000
    assert account_rule.account_allowance_applied is True
    assert account_rule.basis is ConstraintBasis.ACCOUNT_ALLOWANCE

    # Cannot elevate a hard IP burst restriction that does not allow account allowances
    with pytest.raises(PolicyViolationError, match="ip_burst"):
        resolve_service_policy(
            declaration,
            provider_ids=("sample_provider",),
            auth_tier=AuthTier.KEYED,
            caller_policy=RequestPolicy(
                account_allowances=(
                    AccountQuotaAllowance(
                        service_id="sample.api",
                        rule_id="ip_burst",
                        max_attempts=500,
                        period_seconds=60.0,
                        reason="Attempt to override IP limit",
                    ),
                )
            ),
        )

    # Cannot apply an account allowance on an unauthenticated request
    with pytest.raises(PolicyViolationError, match="authenticated"):
        resolve_service_policy(
            declaration,
            provider_ids=("sample_provider",),
            auth_tier=AuthTier.ANONYMOUS,
            caller_policy=RequestPolicy(
                account_allowances=(
                    AccountQuotaAllowance(
                        service_id="sample.api",
                        rule_id="account_hourly",
                        max_attempts=5000,
                        period_seconds=3600.0,
                        reason="Elevated key allowance",
                    ),
                )
            ),
        )


def test_public_policy_inspection_exposes_scope_without_credentials(monkeypatch) -> None:
    secret_sentinel = "SECRET-NVE-SENTINEL-DO-NOT-LEAK"
    monkeypatch.setenv("NVE_API_KEY", secret_sentinel)

    inspected = rr.policy(provider="usgs_nwis")
    assert isinstance(inspected, EffectivePolicy)
    assert "process" in inspected.coordination_scope.lower()
    assert "restart" in inspected.coordination_scope.lower()
    assert inspected.services
    frame = inspected.to_polars()
    assert isinstance(frame, pl.DataFrame)
    assert "service_id" in frame.columns
    assert "basis" in frame.columns

    # No credential values anywhere in inspected output or repr
    rendered = f"{inspected!r} {frame}"
    assert secret_sentinel not in rendered
    for svc in inspected.services:
        for f in fields(svc):
            assert secret_sentinel not in str(getattr(svc, f.name))


def test_request_window_days_and_years_and_backoff_clamping() -> None:
    decl = PublisherServicePolicy(
        service_id="window.api",
        host_origins=("https://window.example",),
        operations=("observations",),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=0.5,
            max_in_flight=2,
            backoff_seconds=(2.0, 5.0),
            max_retry_delay_seconds=10.0,
            request_window_days=365,
            request_window_years=1,
            reason="Default window bounds.",
        ),
        max_window_days_restriction=(
            365,
            ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            "Publisher limits requests to 365 days per call.",
            ("https://window.example/docs",),
        ),
    )
    tightened = resolve_service_policy(
        decl,
        provider_ids=("window_provider",),
        caller_policy=RequestPolicy(
            request_window_days=90,
            max_retry_delay_seconds=1.0,
            services={"window.api": ServicePolicyOverride(request_window_days=30)},
        ),
    )
    assert tightened.request_window_days == 30
    assert tightened.request_window_years == 1
    assert tightened.settings["request_window_years"].value == 1
    assert tightened.settings["request_window_years"].unit == "years"
    assert tightened.max_retry_delay_seconds == 1.0
    assert tightened.backoff_seconds == (1.0, 1.0)

    # max_attempts without explicit backoff_seconds clamps recommendation backoffs instead of raising ValueError
    with_attempts = resolve_service_policy(
        decl,
        provider_ids=("window_provider",),
        caller_policy=RequestPolicy(max_attempts=4, max_retry_delay_seconds=1.0),
    )
    assert with_attempts.backoff_seconds == (1.0, 1.0, 1.0)

    # Higher-precedence ServicePolicyOverride.backoff_seconds is not truncated by global RequestPolicy.max_attempts=1
    override_wins = resolve_service_policy(
        decl,
        provider_ids=("window_provider",),
        caller_policy=RequestPolicy(
            max_attempts=1,
            services={"window.api": ServicePolicyOverride(backoff_seconds=(0.5, 1.5))},
        ),
    )
    assert override_wins.backoff_seconds == (0.5, 1.5)

    with pytest.raises(PolicyViolationError, match="request_window_days"):
        resolve_service_policy(
            decl,
            provider_ids=("window_provider",),
            caller_policy=RequestPolicy(request_window_days=400),
        )

    with pytest.raises(ValueError, match="max_retry_delay_seconds"):
        resolve_service_policy(
            decl,
            provider_ids=("window_provider",),
            caller_policy=RequestPolicy(backoff_seconds=(3.0,), max_retry_delay_seconds=1.0),
        )


def test_resolve_dotenv_and_policy_env_filter_unrelated_secrets(tmp_path: Path) -> None:
    from rivretrieve._internal.request_policy import resolve_dotenv, resolve_policy_env

    env_file = tmp_path / ".env"
    env_file.write_text(
        "NVE_API_KEY=super-secret-dotenv-value\nRIVRETRIEVE_MAX_QUOTA_WAIT=42\nRIVRETRIEVE_MAX_IN_FLIGHT=2\n",
        encoding="utf-8",
    )
    dotenv = resolve_dotenv(tmp_path)
    assert dotenv == {"RIVRETRIEVE_MAX_QUOTA_WAIT": "42", "RIVRETRIEVE_MAX_IN_FLIGHT": "2"}
    assert "NVE_API_KEY" not in dotenv

    filtered_env = resolve_policy_env({"SECRET_TOKEN": "hidden-env-secret", "RIVRETRIEVE_MAX_QUOTA_WAIT": "15"})
    assert filtered_env == {"RIVRETRIEVE_MAX_QUOTA_WAIT": "15"}
    assert "SECRET_TOKEN" not in filtered_env
