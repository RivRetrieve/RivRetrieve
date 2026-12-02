"""provider declaration : PackagedCatalogue × LiveStages → DeclaredProvider."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import (
    ConstraintBasis,
    OperatingRecommendation,
    PublisherServicePolicy,
    QuotaAccountingKind,
    QuotaDimension,
    QuotaRule,
)


def _load_stages() -> type:
    from rivretrieve._internal.providers.lt_lhmt.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.lt_lhmt.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.lt_lhmt.fetch import LtLhmtRequestPlanner
    from rivretrieve._internal.providers.lt_lhmt.parse import parse as _parse
    from rivretrieve._internal.providers.lt_lhmt.parse import parse_group as _parse_group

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
    service_id="lt_lhmt.meteo_lt",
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

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_METEO_LT_POLICY,),
)
