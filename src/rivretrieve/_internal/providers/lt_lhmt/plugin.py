"""Lithuania LHMT runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import (
    ConstraintBasis,
    OperatingRecommendation,
    PublisherServicePolicy,
    QuotaAccountingKind,
    QuotaDimension,
    QuotaRule,
)

PROVIDER_ID: Final[ProviderId] = ProviderId("lt_lhmt")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.meteo_lt"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import LtLhmtRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        """Meteo.lt live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = LtLhmtRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_METEO_LT_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://api.meteo.lt",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.35,
        max_in_flight=2,
        reason="Conservative Meteo.lt operating recommendation keeping request cadence safely inside 180 req/min.",
    ),
    quotas=(
        QuotaRule(
            rule_id="ip_minute",
            dimension=QuotaDimension.IP,
            max_attempts=180,
            period_seconds=60.0,
            accounting=QuotaAccountingKind.ROLLING_WINDOW,
            basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            reason="Meteo.lt enforces a 180 requests per minute limit per IP address.",
            evidence=("https://api.meteo.lt/",),
        ),
        QuotaRule(
            rule_id="ip_day",
            dimension=QuotaDimension.IP,
            max_attempts=20_000,
            period_seconds=86_400.0,
            accounting=QuotaAccountingKind.ROLLING_WINDOW,
            basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            reason="Meteo.lt enforces a 20,000 requests per day limit per IP address.",
            evidence=("https://api.meteo.lt/",),
        ),
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("LTU",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_METEO_LT_POLICY,),
)
