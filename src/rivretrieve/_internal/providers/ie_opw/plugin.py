"""Ireland Office of Public Works (``ie_opw``) runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("ie_opw")
HYDRO_DATA_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.hydro_data"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import IeOpwRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = IeOpwRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_HYDRO_DATA_POLICY = PublisherServicePolicy(
    service_id=HYDRO_DATA_SERVICE_ID,
    host_origins=("https://waterlevel.ie",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason="Conservative RivRetrieve operating recommendation for OPW Hydro-Data sequential access.",
    ),
    notes=(
        "OPW's API page asks operators of automated systems reading Hydro-Data regularly to notify "
        "waterlevel@opw.ie of their intention, server IP address, and URL; no numeric rate limit is published."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("IRL",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_HYDRO_DATA_POLICY,),
)
