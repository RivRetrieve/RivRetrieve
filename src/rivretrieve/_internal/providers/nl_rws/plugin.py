"""Netherlands Rijkswaterstaat DDAPI 2.0 runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("nl_rws")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.ddapi20"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import NlRwsRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        """Rijkswaterstaat DDAPI 2.0 live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = NlRwsRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_DDAPI_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://ddapi20-waterwebservices.rijkswaterstaat.nl",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason="Conservative RivRetrieve operating recommendation for Rijkswaterstaat DDAPI 2.0 sequential access.",
    ),
    notes=(
        "Rijkswaterstaat publishes no numeric rate limit for Waterwebservices DDAPI 2.0; "
        "per-product request spans are declared on the windows (90 days for NVT, 3,650 days for GEM24H)."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("NLD",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_DDAPI_POLICY,),
)
