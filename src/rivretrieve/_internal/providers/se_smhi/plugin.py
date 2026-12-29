"""Sweden SMHI Hydrological Observations (``se_smhi``) runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("se_smhi")
HYDROOBS_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.hydroobs"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import SeSmhiRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        """Sweden SMHI live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = SeSmhiRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_HYDROOBS_POLICY = PublisherServicePolicy(
    service_id=HYDROOBS_SERVICE_ID,
    host_origins=("https://opendata-download-hydroobs.smhi.se",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason=(
            "Conservative sequential RivRetrieve operating recommendation for SMHI HydroObs "
            "REST CSV downloads (SMHI villkor-for-anvandning advises avoiding unnecessary load "
            "and mass downloads, and multi-decade 15-min CSVs can expand to ~59 MB)."
        ),
    ),
    notes=(
        "SMHI publishes no numeric rate limit for its HydroObs Open Data REST API; "
        "callers can adjust pacing via RequestPolicy, ServicePolicyOverride, or RIVRETRIEVE_MAX_IN_FLIGHT."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("SWE",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_HYDROOBS_POLICY,),
)
