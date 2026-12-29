"""Bulgaria NIMH runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("bg_nimh")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.opendata"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import BgNimhRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        """Bulgaria NIMH live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = BgNimhRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_NIMH_OPENDATA_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://info.meteo.bg",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason=(
            "NIMH publishes no numeric rate limit; polite RivRetrieve operating recommendation for "
            "Bulgaria NIMH's static Open Data CSV server (callers can adjust pacing via "
            "RequestPolicy, ServicePolicyOverride, or RIVRETRIEVE_MAX_IN_FLIGHT)."
        ),
    ),
    notes=(
        "NIMH publishes no numeric rate limit for its static Open Data CSV server; "
        "callers can adjust pacing via RequestPolicy, ServicePolicyOverride, or RIVRETRIEVE_MAX_IN_FLIGHT."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("BGR",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_NIMH_OPENDATA_POLICY,),
)
