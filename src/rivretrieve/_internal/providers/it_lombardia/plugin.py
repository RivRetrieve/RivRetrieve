"""Italy (Lombardy) ARPA Lombardia runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import CatalogueOnly, CredentialHeaderBinding
from rivretrieve._internal.request_policy import (
    AuthTier,
    ConstraintBasis,
    OperatingRecommendation,
    PublisherServicePolicy,
    QuotaAccountingKind,
    QuotaDimension,
    QuotaRule,
    RateLimitFeedbackSpec,
)

PROVIDER_ID: Final[ProviderId] = ProviderId("it_lombardia")
SOCRATA_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.socrata"

_SOCRATA_POLICY = PublisherServicePolicy(
    service_id=SOCRATA_SERVICE_ID,
    host_origins=("https://www.dati.lombardia.it",),
    operations=("observations", "catalogue_capture"),
    min_interval_restriction=(
        1.0,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "www.dati.lombardia.it/robots.txt declares Crawl-delay: 1 for User-agent: *.",
        ("https://www.dati.lombardia.it/robots.txt",),
    ),
    quotas=(
        QuotaRule(
            rule_id="anonymous_ip_pool",
            dimension=QuotaDimension.IP,
            max_attempts=None,
            period_seconds=None,
            accounting=QuotaAccountingKind.UNKNOWN,
            basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            reason=(
                "Socrata SODA enforces unpublished shared per-IP throttling (HTTP 429) for requests "
                "without an X-App-Token header."
            ),
            evidence=("https://dev.socrata.com/docs/app-tokens.html",),
            auth_tier=AuthTier.ANONYMOUS,
        ),
        QuotaRule(
            rule_id="keyed_app_pool",
            dimension=QuotaDimension.ACCOUNT,
            max_attempts=None,
            period_seconds=None,
            accounting=QuotaAccountingKind.UNKNOWN,
            basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            reason=(
                "Socrata SODA shifts throttling to a dedicated application pool when X-App-Token "
                "(IT_LOMBARDIA_APP_TOKEN) is supplied, without a published numeric hourly cap."
            ),
            evidence=("https://dev.socrata.com/docs/app-tokens.html",),
            auth_tier=AuthTier.KEYED,
        ),
    ),
    rate_limit_feedback=RateLimitFeedbackSpec(
        limit_header=None,
        remaining_header=None,
        reset_header=None,
        retry_after_header="Retry-After",
        auth_tiers=(AuthTier.KEYED, AuthTier.ANONYMOUS),
        reset_timing_known=False,
        notes=(
            "dati.lombardia.it Socrata SODA 2.1 responses emit X-SODA2-* headers and no "
            "X-RateLimit-* headers; HTTP 429 Retry-After headers are respected when present."
        ),
    ),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=2,
        batch_size=25,
        page_size=50_000,
        reason=(
            "Keyed Socrata SODA 2.1 operating recommendation with IT_LOMBARDIA_APP_TOKEN "
            "(X-App-Token) honoring robots.txt Crawl-delay: 1."
        ),
    ),
    anonymous_recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.15,
        max_in_flight=1,
        batch_size=25,
        page_size=50_000,
        reason=(
            "Conservative keyless Socrata SODA 2.1 operating recommendation honoring "
            "robots.txt Crawl-delay: 1 and shared-IP throttling."
        ),
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ITA",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    optional_credentials=("IT_LOMBARDIA_APP_TOKEN",),
    credential_headers=(
        CredentialHeaderBinding(
            "IT_LOMBARDIA_APP_TOKEN",
            "X-App-Token",
            ("https://www.dati.lombardia.it",),
        ),
    ),
    service_policies=(_SOCRATA_POLICY,),
)
