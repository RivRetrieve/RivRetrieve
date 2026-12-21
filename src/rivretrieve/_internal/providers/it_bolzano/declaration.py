"""South Tyrol (``it_bolzano``) provider declaration combining packaged catalogue and lazy live stages."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.it_bolzano.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.it_bolzano.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.it_bolzano.fetch import ItBolzanoRequestPlanner
    from rivretrieve._internal.providers.it_bolzano.parse import parse as _parse

    class _Stages:
        """South Tyrol live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ItBolzanoRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_METEO_V1_POLICY = PublisherServicePolicy(
    service_id="it_bolzano.meteo_v1",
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

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_METEO_V1_POLICY,),
)
