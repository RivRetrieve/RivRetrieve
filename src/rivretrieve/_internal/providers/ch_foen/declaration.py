"""Official Swiss catalogue and anonymous observation access."""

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
    from rivretrieve._internal.providers.ch_foen.official_config import (
        config as _config,
    )
    from rivretrieve._internal.providers.ch_foen.official_config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.ch_foen.official_fetch import ChFoenRequestPlanner
    from rivretrieve._internal.providers.ch_foen.official_parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ChFoenRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_BAFU_GRAPHQL_POLICY = PublisherServicePolicy(
    service_id="ch_foen.bafu_graphql",
    host_origins=("https://data.bafu.admin.ch",),
    operations=("observations", "catalogue_capture"),
    quotas=(
        QuotaRule(
            rule_id="ip_5min",
            dimension=QuotaDimension.IP,
            max_attempts=500,
            period_seconds=300.0,
            accounting=QuotaAccountingKind.ROLLING_WINDOW,
            basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            reason="BAFU GraphQL API enforces 500 requests per 5-minute window per IP address.",
            evidence=("https://data.bafu.admin.ch/api",),
        ),
    ),
    max_page_size_restriction=(
        10_000,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "BAFU GraphQL API enforces an omitted-limit 10,000-row response cap.",
        ("https://data.bafu.admin.ch/api",),
    ),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.1,
        max_in_flight=4,
        reason="Conservative RivRetrieve operating recommendation within BAFU's 500 requests/5-minute IP quota.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_BAFU_GRAPHQL_POLICY,),
)
