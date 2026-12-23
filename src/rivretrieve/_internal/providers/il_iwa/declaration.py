"""Provider declaration for Israel Water Authority (``il_iwa``) with lazy live stage loading."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _load_stages() -> type:
    from rivretrieve._internal.providers.il_iwa.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.il_iwa.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.il_iwa.fetch import IlIwaRequestPlanner
    from rivretrieve._internal.providers.il_iwa.parse import parse as _parse
    from rivretrieve._internal.providers.il_iwa.parse import parse_group as _parse_group

    class _Stages:
        """Israel Water Authority live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = IlIwaRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_DATA_GOV_IL_POLICY = PublisherServicePolicy(
    service_id="il_iwa.data_gov_il",
    host_origins=("https://data.gov.il",),
    operations=("observations", "lookup", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        timeout_seconds=60.0,
        page_size=10_000,
        batch_size=25,
        reason="Conservative RivRetrieve operating recommendation for data.gov.il CKAN Action API requests.",
    ),
    notes=(
        "data.gov.il publishes no numeric rate limit for /api/3/action/; direct CSV downloads on e.data.gov.il "
        "and portal HTML pages return CloudFront HTTP 403 to automated HTTP clients."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_DATA_GOV_IL_POLICY,),
)
