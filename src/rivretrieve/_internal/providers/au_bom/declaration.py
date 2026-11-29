"""BoM live observation stages and packaged discovery catalogue."""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.au_bom.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.au_bom.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.au_bom.fetch import AuBomRequestPlanner
    from rivretrieve._internal.providers.au_bom.parse import (
        parse as _parse,
    )
    from rivretrieve._internal.providers.au_bom.parse import (
        parse_values_group as _parse_values_group,
    )

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = AuBomRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_values_group)

    return _Stages


_KIWIS_POLICY = PublisherServicePolicy(
    service_id="au_bom.kiwis",
    host_origins=("https://www.bom.gov.au",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        batch_size=20,
        reason="Conservative KiWIS operating recommendation with 20-series values batching.",
    ),
    notes="BoM KiWIS rejects an entire getTimeseriesValues batch when any included ts_id is invalid.",
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_KIWIS_POLICY,),
)
