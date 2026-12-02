"""Colombia IDEAM live S3 observation stages and packaged discovery catalogue."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.co_ideam.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.co_ideam.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.co_ideam.fetch import CoIdeamRequestPlanner
    from rivretrieve._internal.providers.co_ideam.parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = CoIdeamRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_IDEAM_POLICY = PublisherServicePolicy(
    service_id="co_ideam.s3_csv",
    host_origins=("https://datos.ideam.gov.co",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.1,
        max_in_flight=4,
        reason="Conservative RivRetrieve operating recommendation for IDEAM static S3 historical CSVs.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_IDEAM_POLICY,),
)
