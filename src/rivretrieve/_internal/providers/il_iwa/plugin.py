"""Israel Water Authority (``il_iwa``) runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("il_iwa")
DATA_GOV_IL_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.data_gov_il"
_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import IlIwaRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        """Israel Water Authority live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = IlIwaRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_DATA_GOV_IL_POLICY = PublisherServicePolicy(
    service_id=DATA_GOV_IL_SERVICE_ID,
    host_origins=("https://data.gov.il",),
    operations=("observations", "lookup", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        timeout_seconds=60.0,
        page_size=10_000,
        batch_size=25,
        reason="Conservative RivRetrieve operating recommendation for data.gov.il CKAN Action API requests.",
    ),
    notes=(
        "data.gov.il publishes no numeric rate limit for /api/3/action/; direct CSV downloads on e.data.gov.il "
        "and portal HTML pages return CloudFront HTTP 403 to automated HTTP clients."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ISR",),
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_DATA_GOV_IL_POLICY,),
)
