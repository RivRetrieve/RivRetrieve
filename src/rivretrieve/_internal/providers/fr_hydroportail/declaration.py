"""provider declaration : PackagedCatalogue × LiveStages → DeclaredProvider."""

from pathlib import Path

from rivretrieve._internal.providers.fr_hydroportail.config import config, window_declarations
from rivretrieve._internal.providers.fr_hydroportail.fetch import FrHydroportailRequestPlanner
from rivretrieve._internal.providers.fr_hydroportail.parse import parse
from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


class _Stages:
    """HydroPortail live observation stages consumed by the shared engine."""

    observation_source = "live"
    config = config()
    window_declarations = window_declarations()
    request_planner = FrHydroportailRequestPlanner()
    parse = staticmethod(parse)


_HYDROPORTAIL_POLICY = PublisherServicePolicy(
    service_id="fr_hydroportail.ajax",
    host_origins=("https://hydro.eaufrance.fr",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        request_window_days=1000,
        reason="Conservative operating recommendation limiting concurrent HydroPortail AJAX requests.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages=_Stages),
    required_credentials=(),
    service_policies=(_HYDROPORTAIL_POLICY,),
)
