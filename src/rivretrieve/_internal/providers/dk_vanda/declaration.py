"""provider declaration : PackagedCatalogue × LiveStages → DeclaredProvider.

Terms of use and attribution are now established (Effort #800, step 5:
Danmarks Miljøportal's own open-data catalogue record states CC0 for this
exact dataset and API distribution; see
research/dk-vanda-source-access.md's "Terms and attribution: resolved
(2026-11-14)" section in the evidence repository), so the real packaged
catalogue now exists and `dk_vanda` is a `LiveStages` provider, registered in
`BUILTIN_PROVIDER_IDS`.
"""

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.dk_vanda.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.dk_vanda.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.dk_vanda.fetch import DkVandaRequestPlanner
    from rivretrieve._internal.providers.dk_vanda.parse import parse as _parse

    class _Stages:
        """VandA live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DkVandaRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_VANDA_POLICY = PublisherServicePolicy(
    service_id="dk_vanda.vanda",
    host_origins=("https://vandah.miljoeportal.dk",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for VandA REST endpoints.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_VANDA_POLICY,),
)
