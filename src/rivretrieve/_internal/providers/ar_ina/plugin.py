"""Argentina INA Alerta5 runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("ar_ina")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.alerta5"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import ArInaRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ArInaRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_ALERTA5_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://alerta.ina.gob.ar",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for INA Alerta5 punctual endpoints.",
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ARG",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_ALERTA5_POLICY,),
)
