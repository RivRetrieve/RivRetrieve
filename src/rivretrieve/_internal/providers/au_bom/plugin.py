"""Australia BoM runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("au_bom")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.kiwis"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import AuBomRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_values_group as _parse_values_group

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = AuBomRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_values_group)

    return _Stages


_KIWIS_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://www.bom.gov.au",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        batch_size=20,
        reason="Conservative KiWIS operating recommendation with 20-series values batching.",
    ),
    notes="BoM KiWIS rejects an entire getTimeseriesValues batch when any included ts_id is invalid.",
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("AUS",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_KIWIS_POLICY,),
)
