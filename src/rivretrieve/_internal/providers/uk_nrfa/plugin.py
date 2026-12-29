"""UK NRFA runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("uk_nrfa")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.ws"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import UkNrfaRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        """NRFA live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = UkNrfaRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_NRFA_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://nrfaapps.ceh.ac.uk",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for NRFA web service endpoints.",
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("GBR",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_NRFA_POLICY,),
)
