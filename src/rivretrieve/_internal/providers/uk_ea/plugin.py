"""England Environment Agency Hydrology API (``uk_ea``) runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("uk_ea")
HYDROLOGY_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.hydrology"
_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import UkEaRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        """Hydrology API observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = UkEaRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_HYDROLOGY_POLICY = PublisherServicePolicy(
    service_id=HYDROLOGY_SERVICE_ID,
    host_origins=("https://environment.data.gov.uk",),
    operations=("observations", "lookup", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason=(
            "The Environment Agency asks automated bulk users to keep, ideally, one non-batch "
            "Hydrology API request in flight at a time."
        ),
    ),
    notes=(
        "No numeric rate limit is published; the minimum interval between request starts is a "
        "conservative RivRetrieve choice."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("GBR",),
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    optional_credentials=(),
    service_policies=(_HYDROLOGY_POLICY,),
)
