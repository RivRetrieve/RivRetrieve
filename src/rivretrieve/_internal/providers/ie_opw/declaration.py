"""Provider declaration for Ireland Office of Public Works (`ie_opw`)."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.ie_opw.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.ie_opw.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.ie_opw.fetch import IeOpwRequestPlanner
    from rivretrieve._internal.providers.ie_opw.parse import (
        parse as _parse,
    )
    from rivretrieve._internal.providers.ie_opw.parse import (
        parse_group as _parse_group,
    )

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = IeOpwRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_HYDRO_DATA_POLICY = PublisherServicePolicy(
    service_id="ie_opw.hydro_data",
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

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_HYDRO_DATA_POLICY,),
)
