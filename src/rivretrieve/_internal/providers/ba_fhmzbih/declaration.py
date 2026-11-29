"""provider declaration : PackagedCatalogue × LiveStages → DeclaredProvider."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.ba_fhmzbih.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.ba_fhmzbih.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.ba_fhmzbih.fetch import BaFhmzbihRequestPlanner
    from rivretrieve._internal.providers.ba_fhmzbih.parse import parse as _parse

    class _Stages:
        """Bosnia live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = BaFhmzbihRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_VODOSTAJI_POLICY = PublisherServicePolicy(
    service_id="ba_fhmzbih.vodostaji",
    host_origins=("https://vodostaji.voda.ba",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=4,
        reason="Conservative RivRetrieve operating recommendation for static Sava/Bosnia workbooks.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_VODOSTAJI_POLICY,),
)
