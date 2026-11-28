"""provider declaration : PackagedCatalogue × LiveStages → DeclaredProvider."""

from pathlib import Path

from rivretrieve._internal.providers.fr_hubeau.config import config, window_declarations
from rivretrieve._internal.providers.fr_hubeau.fetch import FrHubeauRequestPlanner
from rivretrieve._internal.providers.fr_hubeau.parse import parse
from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import ConstraintBasis, OperatingRecommendation, PublisherServicePolicy


class _Stages:
    """Hub’Eau live observation stages consumed by the shared engine."""

    observation_source = "live"
    config = config()
    window_declarations = window_declarations()
    request_planner = FrHubeauRequestPlanner()
    parse = staticmethod(parse)


_HUBEAU_POLICY = PublisherServicePolicy(
    service_id="fr_hubeau.api",
    host_origins=("https://hubeau.eaufrance.fr",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.2,
        max_in_flight=4,
        batch_size=50,
        page_size=2500,
        reason="Conservative Hub'Eau API operating recommendation with bounded batching and page size.",
    ),
    max_page_size_restriction=(
        20_000,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "Hub'Eau REST endpoints enforce a hard 20,000-row pagination depth and size limit.",
        ("https://hubeau.eaufrance.fr/page/apis",),
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages=_Stages),
    required_credentials=(),
    service_policies=(_HUBEAU_POLICY,),
)
