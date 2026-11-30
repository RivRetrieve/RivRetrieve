"""SENAMHI live observation stages and packaged discovery catalogue."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import ConstraintBasis, OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.pe_senamhi.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.pe_senamhi.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.pe_senamhi.fetch import PeSenamhiRequestPlanner
    from rivretrieve._internal.providers.pe_senamhi.parse import parse as _parse
    from rivretrieve._internal.providers.pe_senamhi.parse import parse_group as _parse_group

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = PeSenamhiRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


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
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_SENAMHI_POLICY,),
)
