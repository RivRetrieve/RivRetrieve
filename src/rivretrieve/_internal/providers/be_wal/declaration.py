"""Provider declaration for Belgium - Wallonia (SPW Hydrométrie) (`be_wal`)."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.be_wal.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.be_wal.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.be_wal.fetch import BeWalRequestPlanner
    from rivretrieve._internal.providers.be_wal.parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = BeWalRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_KIWIS_POLICY = PublisherServicePolicy(
    service_id="be_wal.kiwis",
    host_origins=("https://hydrometrie.wallonie.be",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for SPW Hydrométrie KiWIS queryServices.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_KIWIS_POLICY,),
)
