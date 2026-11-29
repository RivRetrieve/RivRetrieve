"""NRFA catalogue and live observation stages registration."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.uk_nrfa.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.uk_nrfa.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.uk_nrfa.fetch import UkNrfaRequestPlanner
    from rivretrieve._internal.providers.uk_nrfa.parse import parse as _parse

    class _Stages:
        """NRFA live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = UkNrfaRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_NRFA_POLICY = PublisherServicePolicy(
    service_id="uk_nrfa.ws",
    host_origins=("https://nrfaapps.ceh.ac.uk",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for NRFA web service endpoints.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_NRFA_POLICY,),
)
