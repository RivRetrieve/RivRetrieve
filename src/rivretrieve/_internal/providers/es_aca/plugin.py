"""Spain (Catalonia) Agència Catalana de l'Aigua runtime provider plugin descriptor.

Combines the packaged Format v4 offline station catalogue with lazy
``LiveStages`` loading for Socrata SODA 2.1 observation retrieval so discovery
and import paths load only catalogue artifacts and policy headers.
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

PROVIDER_ID: Final[ProviderId] = ProviderId("es_aca")
SOCRATA_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.socrata"
SIG_WFS_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.sig_wfs"


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import EsAcaRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    class _Stages:
        """Spain (Catalonia) ACA live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = EsAcaRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_ACA_SOCRATA_POLICY = PublisherServicePolicy(
    service_id=SOCRATA_SERVICE_ID,
    host_origins=("https://analisi.transparenciacatalunya.cat",),
    operations=("observations", "catalogue_capture"),
    min_interval_restriction=(
        1.0,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "analisi.transparenciacatalunya.cat/robots.txt declares Crawl-delay: 1 for User-agent: *.",
        ("https://analisi.transparenciacatalunya.cat/robots.txt",),
    ),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.15,
        max_in_flight=1,
        reason=(
            "Conservative RivRetrieve operating recommendation for Generalitat de Catalunya "
            "Socrata Open Data portal honoring robots.txt Crawl-delay: 1."
        ),
    ),
)

_ACA_SIG_WFS_POLICY = PublisherServicePolicy(
    service_id=SIG_WFS_SERVICE_ID,
    host_origins=("https://sig.gencat.cat",),
    operations=("catalogue_capture",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.15,
        max_in_flight=1,
        reason=(
            "Conservative RivRetrieve operating recommendation for Generalitat de Catalunya "
            "SIG OGC WFS (sig.gencat.cat/robots.txt permits RivRetrieve with no stated crawl delay)."
        ),
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ESP",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_ACA_SOCRATA_POLICY, _ACA_SIG_WFS_POLICY),
)
