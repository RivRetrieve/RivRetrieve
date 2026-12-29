"""Latvia LVĢMC runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("lv_lvgmc")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.datagovlv_ckan"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import LvLvgmcRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        """LVĢMC CKAN DataStore SQL live observation stages."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = LvLvgmcRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_DATAGOVLV_CKAN_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://data.gov.lv",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for data.gov.lv CKAN DataStore SQL.",
    ),
    notes=(
        "LVĢMC and data.gov.lv publish no numeric rate limit for CKAN DataStore SQL; "
        "responses are silently capped at 32,000 rows and hidro_arhiva_dati holds a "
        "rolling 365-day window updated once daily."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("LVA",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_DATAGOVLV_CKAN_POLICY,),
)
