"""Provider declaration for Italy (Tuscany) Regione Toscana SIR (``it_sir``).

Step 2 registers ``it_sir`` as ``CatalogueOnly`` with its packaged Format v4
station catalogue supporting offline discovery. Observation retrieval stages
are deferred to Steps 3–5.
"""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_SIR_PORTAL_POLICY = PublisherServicePolicy(
    service_id="it_sir.portal",
    host_origins=("https://www.sir.toscana.it",),
    operations=("catalogue_capture",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.25,
        max_in_flight=1,
        reason=(
            "Conservative RivRetrieve operating recommendation for Regione Toscana SIR portal "
            "and archive endpoints (no publisher numeric rate limit stated on sir.toscana.it/licenze)."
        ),
    ),
)

_SIR_GEOSERVER_POLICY = PublisherServicePolicy(
    service_id="it_sir.geoserver",
    host_origins=("https://geo.sir.toscana.it",),
    operations=("catalogue_capture",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.25,
        max_in_flight=1,
        reason="Conservative RivRetrieve operating recommendation for Regione Toscana SIR GeoServer WFS.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_SIR_PORTAL_POLICY, _SIR_GEOSERVER_POLICY),
)
