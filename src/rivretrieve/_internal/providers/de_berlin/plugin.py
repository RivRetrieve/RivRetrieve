"""Germany (Berlin) Wasserportal Berlin (``de_berlin``) runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("de_berlin")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.wasserportal_berlin"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import DeBerlinRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        """Wasserportal Berlin live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DeBerlinRequestPlanner(
            interpret_payload=_parse,
            interpret_group=_parse_group,
        )
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_WASSERPORTAL_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://wasserportal.berlin.de",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        timeout_seconds=60.0,
        reason=(
            "Conservative RivRetrieve operating recommendation for Wasserportal Berlin station.php "
            "and HTML endpoints (robots.txt returns HTTP 404; no numeric rate limit is published)."
        ),
    ),
    notes=(
        "Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU) publishes "
        "Wasserportal Berlin under Datenlizenz Deutschland – Namensnennung – Version 2.0 "
        "(dl-de/by-2-0); attribution: 'Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]'."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("DEU",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_WASSERPORTAL_POLICY,),
)
