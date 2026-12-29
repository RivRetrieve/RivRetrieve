"""Colombia IDEAM runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("co_ideam")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.s3_csv"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import CoIdeamRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = CoIdeamRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_IDEAM_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://datos.ideam.gov.co",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.1,
        max_in_flight=4,
        reason="Conservative RivRetrieve operating recommendation for IDEAM static S3 historical CSVs.",
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("COL",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_IDEAM_POLICY,),
)
