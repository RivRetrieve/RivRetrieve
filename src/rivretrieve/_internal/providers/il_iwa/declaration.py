"""Provider declaration for Israel Water Authority (``il_iwa``) — Step 2 ``CatalogueOnly``."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")

_DATA_GOV_IL_POLICY = PublisherServicePolicy(
    service_id="il_iwa.data_gov_il",
    host_origins=("https://data.gov.il",),
    operations=("catalogue_capture",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason="Conservative RivRetrieve operating recommendation for data.gov.il CKAN Action API requests.",
    ),
    notes=(
        "data.gov.il publishes no numeric rate limit for /api/3/action/; direct CSV downloads on e.data.gov.il "
        "and portal HTML pages return CloudFront HTTP 403 to automated HTTP clients."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_DATA_GOV_IL_POLICY,),
)
