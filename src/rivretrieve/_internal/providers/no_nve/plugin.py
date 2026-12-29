"""Norway NVE HydAPI runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import CredentialHeaderBinding, LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("no_nve")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.hydapi"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import NoNveRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_batch_group as _parse_batch_group

    class _Stages:
        """NVE HydAPI live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = NoNveRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_batch_group)

    return _Stages


_HYDAPI_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://hydapi.nve.no",),
    operations=("observations", "lookup", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        batch_size=25,
        reason="Conservative NVE HydAPI operating recommendation with 25-item POST observation batches.",
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("NOR",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=("NVE_API_KEY",),
    credential_headers=(CredentialHeaderBinding("NVE_API_KEY", "X-API-Key", ("https://hydapi.nve.no",)),),
    service_policies=(_HYDAPI_POLICY,),
)
