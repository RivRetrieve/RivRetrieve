"""Provider declaration for Germany (Nationwide) BfG/LAWA NIWIS (``de_niwis``).

Combines the packaged Format v4 station catalogue with lazy ``LiveStages``
serving daily discharge (``abfluss``) and daily stage (``wasserstand``) from
``https://niwis-online.de/api/daten``.
"""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import (
    ConstraintBasis,
    OperatingRecommendation,
    PublisherServicePolicy,
)

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _load_stages() -> type:
    from rivretrieve._internal.providers.de_niwis.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.de_niwis.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.de_niwis.fetch import DeNiwisRequestPlanner
    from rivretrieve._internal.providers.de_niwis.parse import parse as _parse

    class _Stages:
        """BfG/LAWA NIWIS live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DeNiwisRequestPlanner(interpret_payload=_parse)
        parse = staticmethod(_parse)

    return _Stages


_NIWIS_API_POLICY = PublisherServicePolicy(
    service_id="de_niwis.api",
    host_origins=("https://niwis-online.de",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        request_window_days=14_000,
        reason=(
            "BfG/LAWA NIWIS publishes no numeric request rate limit for niwis-online.de/api/daten; "
            "polite RivRetrieve operating recommendation keeping 1991-present queries to one request "
            "and strictly below the 15,000-row response ceiling."
        ),
    ),
    max_window_days_restriction=(
        14_999,
        ConstraintBasis.CORRECTNESS_BOUND,
        (
            "NIWIS /api/daten caps responses at 15,000 rows sorted descending; restricting "
            "request_window_days to <= 14,999 prevents hitting silent server truncation or "
            "the parser's fail-closed 15,000-row guard."
        ),
        ("https://niwis-online.de/api/redaktion/215",),
    ),
    notes=(
        "BfG/LAWA NIWIS publishes no numeric request rate limit for niwis-online.de/api/daten; "
        "API documentation states a 15,000-row per-request cap sorted descending by date."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_NIWIS_API_POLICY,),
)
