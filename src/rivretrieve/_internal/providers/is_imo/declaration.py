"""Provider declaration for Iceland IMO WISKI Web X (``is_imo``)."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")

_WISKIWEB_POLICY = PublisherServicePolicy(
    service_id="is_imo.wiskiweb",
    host_origins=("https://vedurstofa.wiskiweb.kisters.cloud",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason="Conservative RivRetrieve operating recommendation for IMO WISKI Web X static portal requests.",
    ),
    notes=(
        "IMO publishes no numeric rate limit for vedurstofa.wiskiweb.kisters.cloud; "
        "conservative baseline pacing pending Step 4 operational retrieval verification."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=CatalogueOnly(),
    required_credentials=(),
    optional_credentials=(),
    service_policies=(_WISKIWEB_POLICY,),
)
