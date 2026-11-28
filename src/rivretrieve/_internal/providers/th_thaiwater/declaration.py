"""provider declaration : PackagedCatalogue × LiveStages → DeclaredProvider."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.providers.th_thaiwater.config import config, window_declarations
from rivretrieve._internal.providers.th_thaiwater.fetch import ThThaiWaterRequestPlanner
from rivretrieve._internal.providers.th_thaiwater.parse import parse, parse_group
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


class _Stages:
    """ThaiWater live observation stages consumed by the shared engine."""

    observation_source = "live"
    config = config()
    window_declarations = window_declarations()
    request_planner = ThThaiWaterRequestPlanner()
    parse = staticmethod(parse)
    parse_group = staticmethod(parse_group)


_THAIWATER_POLICY = PublisherServicePolicy(
    service_id="th_thaiwater.api_v3",
    host_origins=("https://api-v3.thaiwater.net",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        request_window_days=365,
        reason="Conservative RivRetrieve operating recommendation for ThaiWater API v3 endpoints.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages=_Stages),
    required_credentials=(),
    service_policies=(_THAIWATER_POLICY,),
)
