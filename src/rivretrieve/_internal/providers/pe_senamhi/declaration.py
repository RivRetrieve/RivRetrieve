"""SENAMHI live observation stages and packaged discovery catalogue."""

from pathlib import Path

from rivretrieve._internal.providers.pe_senamhi.config import config, window_declarations
from rivretrieve._internal.providers.pe_senamhi.fetch import PeSenamhiRequestPlanner
from rivretrieve._internal.providers.pe_senamhi.parse import parse, parse_group
from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import ConstraintBasis, OperatingRecommendation, PublisherServicePolicy


class _Stages:
    observation_source = "live"
    config = config()
    window_declarations = window_declarations()
    request_planner = PeSenamhiRequestPlanner()
    parse = staticmethod(parse)
    parse_group = staticmethod(parse_group)


_SENAMHI_POLICY = PublisherServicePolicy(
    service_id="pe_senamhi.api",
    host_origins=("https://servicios.senamhi.gob.pe",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason="Respects SENAMHI's strict 1 request per second serial access restriction.",
    ),
    min_interval_restriction=(
        1.0,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "SENAMHI requires a minimum 1.0 second interval between requests.",
        ("https://servicios.senamhi.gob.pe/api",),
    ),
    max_in_flight_restriction=(
        1,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "SENAMHI prohibits concurrent requests against servicios.senamhi.gob.pe.",
        ("https://servicios.senamhi.gob.pe/api",),
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages=_Stages),
    required_credentials=(),
    service_policies=(_SENAMHI_POLICY,),
)
