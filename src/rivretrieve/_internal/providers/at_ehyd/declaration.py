"""Austria eHYD live observation stages and packaged discovery catalogue."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.at_ehyd.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.at_ehyd.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.at_ehyd.fetch import AtEhydRequestPlanner
    from rivretrieve._internal.providers.at_ehyd.parse import parse as _parse
    from rivretrieve._internal.providers.at_ehyd.parse import parse_group as _parse_group

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = AtEhydRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_EHYD_POLICY = PublisherServicePolicy(
    service_id="at_ehyd.ehyd",
    host_origins=("https://ehyd.gv.at",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ehyd.gv.at.",
    ),
    notes="Upstream portal publishes legal terms against high-volume automated scraping; no numeric rate limit published.",
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_EHYD_POLICY,),
)
