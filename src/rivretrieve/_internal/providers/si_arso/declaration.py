"""Slovenia ARSO provider declaration combining packaged catalogue and live stages."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.si_arso.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.si_arso.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.si_arso.fetch import SiArsoRequestPlanner
    from rivretrieve._internal.providers.si_arso.parse import parse as _parse
    from rivretrieve._internal.providers.si_arso.parse import parse_group as _parse_group

    class _Stages:
        """Slovenia ARSO live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = SiArsoRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_HIDARHIV_POLICY = PublisherServicePolicy(
    service_id="si_arso.hidarhiv",
    host_origins=("https://vode.arso.gov.si",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ARSO archive CSV downloads.",
    ),
)

_AMP_POLICY = PublisherServicePolicy(
    service_id="si_arso.amp",
    host_origins=("https://www.arso.gov.si",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ARSO operational amp pages.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_HIDARHIV_POLICY, _AMP_POLICY),
)
