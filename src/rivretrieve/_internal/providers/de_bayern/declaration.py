"""Provider declaration for Germany (Bavaria) LfU GKD Bayern (``de_bayern``) with lazy stage loading."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _load_stages() -> type:
    from rivretrieve._internal.providers.de_bayern.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.de_bayern.config import (
        load_station_codes as _load_station_codes,
    )
    from rivretrieve._internal.providers.de_bayern.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.de_bayern.fetch import DeBayernRequestPlanner
    from rivretrieve._internal.providers.de_bayern.parse import parse as _parse
    from rivretrieve._internal.providers.de_bayern.parse import parse_group as _parse_group

    codes = _load_station_codes(_CATALOGUE_DIR)

    def _bound_parse(payload, cfg, *, known_series=()):
        return _parse(payload, cfg, known_series=known_series, station_codes=codes)

    def _bound_parse_group(payload, pair_payloads, cfg, *, known_series=()):
        return _parse_group(payload, pair_payloads, cfg, known_series=known_series, station_codes=codes)

    class _Stages:
        """GKD Bayern live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DeBayernRequestPlanner(station_codes=codes)
        parse = staticmethod(_bound_parse)
        parse_group = staticmethod(_bound_parse_group)

    return _Stages


_GKD_BAYERN_POLICY = PublisherServicePolicy(
    service_id="de_bayern.gkd",
    host_origins=("https://www.gkd.bayern.de",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        timeout_seconds=120.0,
        reason="Conservative RivRetrieve operating recommendation for GKD Bayern HTML observation and catalogue pages.",
    ),
    notes=(
        "GKD Bayern publishes no numeric rate limit, but serves traffic behind an F5 BIG-IP WAF that can return "
        "HTTP 200 'Request Rejected' on aggressive or automated bursts; keep single-flight polite pacing."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_GKD_BAYERN_POLICY,),
)
