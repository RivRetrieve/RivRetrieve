"""Germany (Baden-Württemberg) LUBW UDO 4.0 (``de_bw``) runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("de_bw")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.udo"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import DeBwRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        """LUBW UDO 4.0 live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DeBwRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_UDO_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://umweltdaten.lubw.baden-wuerttemberg.de",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        timeout_seconds=60.0,
        reason="Conservative RivRetrieve operating recommendation for LUBW UDO 4.0 EXPORTVIEWS requests.",
    ),
    notes=(
        "LUBW publishes no numeric rate limit for umweltdaten.lubw.baden-wuerttemberg.de/w/ "
        "(robots.txt returns HTTP 404); UIS-Nutzungsvereinbarung notes interfaces may change without guarantee."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("DEU",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_UDO_POLICY,),
)
