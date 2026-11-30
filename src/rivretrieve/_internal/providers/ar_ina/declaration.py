"""INA Alerta5 live observation stages and packaged discovery catalogue."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.ar_ina.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.ar_ina.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.ar_ina.fetch import ArInaRequestPlanner
    from rivretrieve._internal.providers.ar_ina.parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ArInaRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_ALERTA5_POLICY = PublisherServicePolicy(
    service_id="ar_ina.alerta5",
    host_origins=("https://alerta.ina.gob.ar",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for INA Alerta5 punctual endpoints.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_ALERTA5_POLICY,),
)
