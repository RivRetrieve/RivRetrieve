"""Provider declaration for Sweden SMHI Hydrological Observations (``se_smhi``).

Step 2 registers ``se_smhi`` as ``CatalogueOnly`` with its packaged Format v4
station catalogue supporting offline discovery. Observation retrieval stages
are deferred to Steps 3–5.
"""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_HYDROOBS_POLICY = PublisherServicePolicy(
    service_id="se_smhi.hydroobs",
    host_origins=("https://opendata-download-hydroobs.smhi.se",),
    operations=("catalogue_capture",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason=(
            "Conservative RivRetrieve operating recommendation for SMHI HydroObs REST API "
            "(SMHI villkor-for-anvandning advises avoiding unnecessary load and repeated downloads)."
        ),
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_HYDROOBS_POLICY,),
)
