"""Germany (Bavaria) LfU GKD Bayern runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("de_bayern")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.gkd"
_CATALOGUE_DIR: Final[Path] = Path(__file__).with_name("catalogue")


def _load_stages() -> type:
    from .config import config as _config
    from .config import load_station_codes as _load_station_codes
    from .config import window_declarations as _window_declarations
    from .fetch import DeBayernRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    codes = _load_station_codes(_CATALOGUE_DIR)

    def _bound_parse(payload, cfg, *, known_series=()):
        return _parse(payload, cfg, known_series=known_series, station_codes=codes)

    def _bound_parse_group(payload, pair_payloads, cfg, *, known_series=()):
        return _parse_group(payload, pair_payloads, cfg, known_series=known_series, station_codes=codes)

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DeBayernRequestPlanner(station_codes=codes)
        parse = staticmethod(_bound_parse)
        parse_group = staticmethod(_bound_parse_group)

    return _Stages


_GKD_BAYERN_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://www.gkd.bayern.de",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason="Conservative RivRetrieve operating recommendation for GKD Bayern HTML observation and catalogue pages.",
    ),
    notes=(
        "GKD Bayern publishes no numeric rate limit, but serves traffic behind an F5 BIG-IP WAF that can return "
        "HTTP 200 'Request Rejected' on aggressive or automated bursts; keep single-flight polite pacing."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("DEU",),
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_GKD_BAYERN_POLICY,),
)
