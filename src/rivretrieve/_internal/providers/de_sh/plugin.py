"""Germany (Schleswig-Holstein) LfU SH Pegel open data runtime provider plugin descriptor.

Combines the packaged Format v4 offline station catalogue with lazy
``LiveStages`` loading for unwindowed ``hsi-sh.de`` static CSV observation
retrieval so discovery and import paths load only catalogue artifacts and
policy headers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import (
    ConstraintBasis,
    OperatingRecommendation,
    PublisherServicePolicy,
)

PROVIDER_ID: Final[ProviderId] = ProviderId("de_sh")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.hsi"
OPENDATA_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.opendata"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import DeShRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        """LfU SH Pegel live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DeShRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_HSI_SERVICE_POLICY: Final[PublisherServicePolicy] = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://hsi-sh.de",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        timeout_seconds=60.0,
        reason="Conservative RivRetrieve operating recommendation for hsi-sh.de static observation CSV downloads.",
    ),
    notes=(
        "hsi-sh.de returns HTTP 404 on /robots.txt and publishes no numeric rate limit; "
        "callers may adjust pacing via RequestPolicy, ServicePolicyOverride, or RIVRETRIEVE_MAX_IN_FLIGHT."
    ),
)

_OPENDATA_SERVICE_POLICY: Final[PublisherServicePolicy] = PublisherServicePolicy(
    service_id=OPENDATA_SERVICE_ID,
    host_origins=("https://opendata.schleswig-holstein.de",),
    operations=("catalogue_capture",),
    min_interval_restriction=(
        10.0,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "opendata.schleswig-holstein.de/robots.txt declares Crawl-delay: 10 for User-agent: *.",
        ("https://opendata.schleswig-holstein.de/robots.txt",),
    ),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=10.5,
        max_in_flight=1,
        reason=(
            "Conservative RivRetrieve operating recommendation for Schleswig-Holstein Open Data CKAN "
            "catalogue capture honoring robots.txt Crawl-delay: 10."
        ),
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("DEU",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    optional_credentials=(),
    service_policies=(_HSI_SERVICE_POLICY, _OPENDATA_SERVICE_POLICY),
)
