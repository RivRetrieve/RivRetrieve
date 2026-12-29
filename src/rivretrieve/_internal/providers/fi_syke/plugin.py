"""Finland SYKE Hydrologiarajapinta runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import ConstraintBasis, OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("fi_syke")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.odata"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import FiSykeRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = FiSykeRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_SYKE_ODATA_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://rajapinnat.ymparisto.fi",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        page_size=500,
        reason="Conservative OData operating recommendation using server-driven 500-row $skip pagination.",
    ),
    max_page_size_restriction=(
        500,
        ConstraintBasis.CORRECTNESS_BOUND,
        "SYKE OData suppresses odata.nextLink when $top is sent; requests must rely on the server 500-row page size.",
        ("https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata",),
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("FIN",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_SYKE_ODATA_POLICY,),
)
