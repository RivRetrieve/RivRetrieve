"""Germany LfU RLP Wasserportal runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("de_rlp")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.restdienste"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import DeRlpRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        """LfU RLP REST v01 live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DeRlpRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_RESTDIENSTE_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://restdienste.rlp-umwelt.de",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        timeout_seconds=60.0,
        reason="Conservative RivRetrieve operating recommendation for LfU RLP REST v01 requests.",
    ),
    notes=(
        "LfU RLP publishes no numeric rate limit for restdienste.rlp-umwelt.de/webservices/lfu/v01/; "
        "docs state a general polite-use note plus a 500,000-row and 120-second per-request cap."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("DEU",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_RESTDIENSTE_POLICY,),
)
