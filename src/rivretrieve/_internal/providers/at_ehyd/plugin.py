"""Austria eHYD runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("at_ehyd")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.ehyd"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import AtEhydRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = AtEhydRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_EHYD_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://ehyd.gv.at",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ehyd.gv.at.",
    ),
    notes="Upstream portal publishes legal terms against high-volume automated scraping; no numeric rate limit published.",
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("AUT",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_EHYD_POLICY,),
)
