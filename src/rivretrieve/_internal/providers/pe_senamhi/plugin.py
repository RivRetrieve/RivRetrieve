"""Peru SENAMHI runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import ConstraintBasis, OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("pe_senamhi")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.api"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import PeSenamhiRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = PeSenamhiRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_SENAMHI_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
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

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("PER",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_SENAMHI_POLICY,),
)
