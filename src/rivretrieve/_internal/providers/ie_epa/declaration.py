"""Provider declaration for Ireland Environmental Protection Agency HydroNet (`ie_epa`).

Observations come from live engine stages, loaded on first use. The request
planner needs each station's regional folder from the packaged
``station_sites.json``; the stages loader verifies and reads it, so importing
this module reads no catalogue file and imports no fetch, parse or config module.
"""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _load_stages() -> type:
    from rivretrieve._internal.providers.ie_epa.config import config as _config
    from rivretrieve._internal.providers.ie_epa.config import window_declarations as _window_declarations
    from rivretrieve._internal.providers.ie_epa.fetch import IeEpaRequestPlanner
    from rivretrieve._internal.providers.ie_epa.parse import parse as _parse
    from rivretrieve._internal.providers.ie_epa.station_sites import load_station_sites

    planner = IeEpaRequestPlanner(load_station_sites(_CATALOGUE_DIR))

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = planner
        parse = staticmethod(_parse)

    return _Stages


_HYDRONET_POLICY = PublisherServicePolicy(
    service_id="ie_epa.hydronet",
    host_origins=("https://epawebapp.epa.ie",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason="Conservative RivRetrieve operating recommendation for EPA HydroNet sequential file downloads.",
    ),
    notes="EPA HydroNet publishes no request rate limit.",
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_HYDRONET_POLICY,),
)
