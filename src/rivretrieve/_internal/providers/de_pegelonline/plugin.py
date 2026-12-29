"""Germany PEGELONLINE runtime provider plugin descriptor.

Each of the five products (`W`, `Q`, `WT`, `TRM`, `TRM_WT`) is an independent
per-station x product x window acquisition on PEGELONLINE REST API v2.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("de_pegelonline")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.rest_v2"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import PegelOnlineRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = PegelOnlineRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_PEGELONLINE_REST_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://www.pegelonline.wsv.de",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for WSV/ITZBund PEGELONLINE REST API v2.",
    ),
    notes=(
        "WSV/ITZBund publishes no numeric rate limit for PEGELONLINE REST API v2; "
        "REST API v2 exposes a rolling ~31-day retention window."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("DEU",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_PEGELONLINE_REST_POLICY,),
)
