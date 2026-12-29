"""Slovenia ARSO runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("si_arso")
HIDARHIV_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.hidarhiv"
AMP_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.amp"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import SiArsoRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        """Slovenia ARSO live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = SiArsoRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_HIDARHIV_POLICY = PublisherServicePolicy(
    service_id=HIDARHIV_SERVICE_ID,
    host_origins=("https://vode.arso.gov.si",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ARSO archive CSV downloads.",
    ),
)

_AMP_POLICY = PublisherServicePolicy(
    service_id=AMP_SERVICE_ID,
    host_origins=("https://www.arso.gov.si",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ARSO operational amp pages.",
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("SVN",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_HIDARHIV_POLICY, _AMP_POLICY),
)
