"""Provider declaration for Bavaria LfU GKD Bayern (``de_bayern``) Step 2 catalogue-only discovery."""

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_GKD_BAYERN_CATALOGUE_POLICY = PublisherServicePolicy(
    service_id="de_bayern.gkd_catalogue",
    host_origins=("https://www.gkd.bayern.de",),
    operations=("catalogue_capture",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        timeout_seconds=120.0,
        reason="Conservative RivRetrieve operating recommendation for GKD Bayern station catalogue capture.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_GKD_BAYERN_CATALOGUE_POLICY,),
)
