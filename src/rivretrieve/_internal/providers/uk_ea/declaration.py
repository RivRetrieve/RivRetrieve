"""Provider declaration for the Environment Agency Hydrology API (``uk_ea``)."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")

_HYDROLOGY_POLICY = PublisherServicePolicy(
    service_id="uk_ea.hydrology",
    host_origins=("https://environment.data.gov.uk",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason=(
            "The Environment Agency asks automated bulk users to keep, ideally, one non-batch "
            "Hydrology API request in flight at a time."
        ),
    ),
    notes=(
        "No numeric rate limit is published; the minimum interval is a conservative RivRetrieve "
        "baseline until the provider integration sets the retrieval policy."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=CatalogueOnly(),
    required_credentials=(),
    optional_credentials=(),
    service_policies=(_HYDROLOGY_POLICY,),
)
