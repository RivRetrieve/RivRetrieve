"""Netherlands Rijkswaterstaat DDAPI 2.0 live observation stages and packaged discovery catalogue."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.nl_rws.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.nl_rws.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.nl_rws.fetch import NlRwsRequestPlanner
    from rivretrieve._internal.providers.nl_rws.parse import (
        parse as _parse,
    )
    from rivretrieve._internal.providers.nl_rws.parse import (
        parse_group as _parse_group,
    )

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
    service_id="nl_rws.ddapi20",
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


declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_DDAPI_POLICY,),
)
