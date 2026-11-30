"""Bulgaria NIMH provider declaration combining packaged catalogue and lazy live stages."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.bg_nimh.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.bg_nimh.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.bg_nimh.fetch import BgNimhRequestPlanner
    from rivretrieve._internal.providers.bg_nimh.parse import parse as _parse
    from rivretrieve._internal.providers.bg_nimh.parse import parse_group as _parse_group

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
    service_id="bg_nimh.opendata",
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

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_NIMH_OPENDATA_POLICY,),
)
