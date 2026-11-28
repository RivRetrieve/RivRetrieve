"""NRFA catalogue and live observation stages registration."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.providers.uk_nrfa.config import (
    config,
    window_declarations,
)
from rivretrieve._internal.providers.uk_nrfa.fetch import UK_NRFA_SERVICE_ID, UkNrfaRequestPlanner
from rivretrieve._internal.providers.uk_nrfa.parse import parse
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


class _Stages:
    """NRFA live observation stages consumed by the shared engine."""

    observation_source = "live"
    config = config()
    window_declarations = window_declarations()
    request_planner = UkNrfaRequestPlanner()
    parse = staticmethod(parse)


_NRFA_POLICY = PublisherServicePolicy(
    service_id=UK_NRFA_SERVICE_ID,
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
    observations=LiveStages(stages=_Stages),
    required_credentials=(),
    service_policies=(_NRFA_POLICY,),
)
