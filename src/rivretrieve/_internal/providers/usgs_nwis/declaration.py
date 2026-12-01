"""provider declaration : PackagedCatalogue × LiveStages → DeclaredProvider."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.registration import CredentialHeaderBinding, LiveStages, ProviderDeclaration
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


def _load_monitoring_locations(catalogue: Path) -> Mapping[str, str]:
    """Resolve and validate the packaged source identities at provider composition."""
    try:
        content = (catalogue / "monitoring_locations.json").read_bytes()
        descriptor = json.loads((catalogue / "croissant.json").read_bytes())
        entries = [
            entry for entry in descriptor["distribution"] if entry.get("contentUrl") == "monitoring_locations.json"
        ]
        if len(entries) != 1 or entries[0].get("sha256") != hashlib.sha256(content).hexdigest():
            raise ValueError("monitoring-location identity recording hash does not match the catalogue")
        locations = json.loads(content)
        if (
            not isinstance(locations, dict)
            or not locations
            or any(
                not isinstance(station, str)
                or not station.strip()
                or not isinstance(location, str)
                or not location.strip()
                or station not in (location, location.partition("-")[2])
                for station, location in locations.items()
            )
        ):
            raise ValueError("monitoring locations must map station strings to acquired agency-site identifiers")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise FatalContractError(f"Invalid packaged USGS monitoring-location identities: {error}") from error
    return MappingProxyType(locations)


def _load_stages() -> type:
    from rivretrieve._internal.providers.usgs_nwis.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.usgs_nwis.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner
    from rivretrieve._internal.providers.usgs_nwis.parse import parse as _parse

    class _Stages:
        """USGS live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = UsgsNwisRequestPlanner(
            monitoring_locations=_load_monitoring_locations(Path(__file__).with_name("catalogue"))
        )
        parse = staticmethod(_parse)

    return _Stages


_WATERDATA_POLICY = PublisherServicePolicy(
    service_id="usgs_nwis.waterdata",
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

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    optional_credentials=("USGS_API_KEY",),
    credential_headers=(CredentialHeaderBinding("USGS_API_KEY", "X-Api-Key", ("https://api.waterdata.usgs.gov",)),),
    service_policies=(_WATERDATA_POLICY,),
)
