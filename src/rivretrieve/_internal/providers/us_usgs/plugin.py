"""US USGS Water Data runtime provider plugin descriptor."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Final

from rivretrieve._internal.catalogues.verified_json import load_verified_catalogue_json
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import CredentialHeaderBinding, LiveStages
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

PROVIDER_ID: Final[ProviderId] = ProviderId("us_usgs")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.waterdata"


def _load_monitoring_locations(catalogue: Path) -> Mapping[str, str]:
    """Resolve and validate the packaged source identities at provider composition."""
    locations = load_verified_catalogue_json(catalogue, "monitoring_locations.json", label="USGS monitoring-location")
    if any(
        not isinstance(station, str)
        or not station.strip()
        or not isinstance(location, str)
        or not location.strip()
        or station not in (location, location.partition("-")[2])
        for station, location in locations.items()
    ):
        raise FatalContractError(
            "Invalid packaged USGS monitoring-location identities: monitoring locations must map station strings to acquired agency-site identifiers"
        )
    return MappingProxyType({str(station): str(location) for station, location in locations.items()})


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import UsUsgsRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        """USGS live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = UsUsgsRequestPlanner(
            monitoring_locations=_load_monitoring_locations(Path(__file__).with_name("catalogue"))
        )
        parse = staticmethod(_parse)

    return _Stages


_WATERDATA_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://api.waterdata.usgs.gov",),
    operations=("observations", "catalogue_capture"),
    quotas=(
        QuotaRule(
            rule_id="keyed_hourly",
            dimension=QuotaDimension.ACCOUNT,
            max_attempts=1000,
            period_seconds=3600.0,
            accounting=QuotaAccountingKind.SERVER_HEADER_GUIDED,
            basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            reason="USGS Water Data API documents 1,000 requests per hour for standard API keys with X-RateLimit headers.",
            evidence=("https://api.waterdata.usgs.gov/ogcapi/v1/docs/",),
            auth_tier=AuthTier.KEYED,
            allow_account_allowance=True,
        ),
        QuotaRule(
            rule_id="anonymous_hourly",
            dimension=QuotaDimension.IP,
            max_attempts=None,
            period_seconds=None,
            accounting=QuotaAccountingKind.UNKNOWN,
            basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            reason="USGS Water Data API enforces stricter unpublished IP rate limits for keyless requests.",
            evidence=("https://api.waterdata.usgs.gov/ogcapi/v1/docs/",),
            auth_tier=AuthTier.ANONYMOUS,
        ),
    ),
    rate_limit_feedback=RateLimitFeedbackSpec(
        limit_header="X-RateLimit-Limit",
        remaining_header="X-RateLimit-Remaining",
        reset_header=None,
        retry_after_header="Retry-After",
        auth_tiers=(AuthTier.KEYED, AuthTier.ANONYMOUS),
        reset_timing_known=False,
        edge_tolerance=1,
        notes="USGS publishes X-RateLimit-Limit and X-RateLimit-Remaining without a reset timestamp.",
    ),
    max_page_size_restriction=(
        50_000,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "USGS OGC API enforces a maximum limit of 50,000 features per page.",
        ("https://api.waterdata.usgs.gov/ogcapi/v1/docs/",),
    ),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.1,
        max_in_flight=4,
        batch_size=50,
        page_size=50_000,
        reason="Row-budgeted multi-station batching within USGS 50,000-feature page limit and keyed hourly quota.",
    ),
    anonymous_recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=1,
        batch_size=50,
        page_size=50_000,
        reason=(
            "Conservative keyless multi-station batching within USGS 50,000-feature page limit "
            "and stricter anonymous IP rate limits."
        ),
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("USA",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    optional_credentials=("USGS_API_KEY",),
    credential_headers=(CredentialHeaderBinding("USGS_API_KEY", "X-Api-Key", ("https://api.waterdata.usgs.gov",)),),
    service_policies=(_WATERDATA_POLICY,),
)
