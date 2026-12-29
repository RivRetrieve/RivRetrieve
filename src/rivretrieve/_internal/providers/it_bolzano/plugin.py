"""South Tyrol (Provincia Autonoma di Bolzano) runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("it_bolzano")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.meteo_v1"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import ItBolzanoRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ItBolzanoRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_METEO_V1_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://geoservices.buergernetz.bz.it",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason=(
            "Provincia Autonoma di Bolzano publishes no numeric rate limit for Open Meteo Data v1; "
            "polite RivRetrieve operating recommendation for geoservices.buergernetz.bz.it."
        ),
    ),
    notes=(
        "Provincia Autonoma di Bolzano publishes no numeric rate limit for services/meteo/v1; "
        "callers can adjust pacing via RequestPolicy, ServicePolicyOverride, or RIVRETRIEVE_MAX_IN_FLIGHT."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ITA",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_METEO_V1_POLICY,),
)
