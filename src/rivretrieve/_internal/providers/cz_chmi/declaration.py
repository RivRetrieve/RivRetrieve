"""provider declaration : PackagedCatalogue × LiveStages → DeclaredProvider."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.cz_chmi.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.cz_chmi.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.cz_chmi.fetch import CzChmiRequestPlanner
    from rivretrieve._internal.providers.cz_chmi.parse import parse as _parse
    from rivretrieve._internal.providers.cz_chmi.parse import parse_group as _parse_group

    class _Stages:
        """CHMI live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = CzChmiRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_CHMI_POLICY = PublisherServicePolicy(
    service_id="cz_chmi.opendata",
    host_origins=("https://opendata.chmi.cz",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.1,
        max_in_flight=4,
        reason="Conservative RivRetrieve operating recommendation for CHMI open-data JSON files.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_CHMI_POLICY,),
)
