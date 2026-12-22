"""Provider declaration for Spain (Catalonia) Agència Catalana de l'Aigua (``es_aca``).

Step 2 registers ``es_aca`` as ``CatalogueOnly`` with its packaged Format v4
station catalogue supporting offline discovery. Observation retrieval stages
are deferred to Steps 3–5.
"""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import (
    ConstraintBasis,
    OperatingRecommendation,
    PublisherServicePolicy,
)

_ACA_SOCRATA_POLICY = PublisherServicePolicy(
    service_id="es_aca.socrata",
    host_origins=("https://analisi.transparenciacatalunya.cat",),
    operations=("catalogue_capture",),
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
    service_id="es_aca.sig_wfs",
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

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_ACA_SOCRATA_POLICY, _ACA_SIG_WFS_POLICY),
)
