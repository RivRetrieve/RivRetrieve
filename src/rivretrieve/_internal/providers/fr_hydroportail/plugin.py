"""France HydroPortail runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("fr_hydroportail")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.ajax"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import FrHydroportailRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        """HydroPortail live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = FrHydroportailRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_HYDROPORTAIL_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://hydro.eaufrance.fr",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        request_window_days=1000,
        reason="Conservative operating recommendation limiting concurrent HydroPortail AJAX requests.",
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("FRA",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_HYDROPORTAIL_POLICY,),
)
