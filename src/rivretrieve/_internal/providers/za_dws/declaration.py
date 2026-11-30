"""provider declaration : PackagedCatalogue × CatalogueOnly → DeclaredProvider."""

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_DWS_CATALOGUE_POLICY = PublisherServicePolicy(
    service_id="za_dws.dws_catalogue",
    host_origins=("https://www.dws.gov.za",),
    operations=("catalogue_capture",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        timeout_seconds=120.0,
        reason="Conservative RivRetrieve operating recommendation for DWS station catalogue capture.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_DWS_CATALOGUE_POLICY,),
)
