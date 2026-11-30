"""Germany PEGELONLINE (`de_pegelonline`) live-stage provider declaration.

Each of the five products (`W`, `Q`, `WT`, `TRM`, `TRM_WT`) is an independent
per-station x product x window acquisition on PEGELONLINE REST API v2.
"""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.de_pegelonline.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.de_pegelonline.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.de_pegelonline.fetch import PegelOnlineRequestPlanner
    from rivretrieve._internal.providers.de_pegelonline.parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = PegelOnlineRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_PEGELONLINE_REST_POLICY = PublisherServicePolicy(
    service_id="de_pegelonline.rest_v2",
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

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_PEGELONLINE_REST_POLICY,),
)
