"""Provider declaration for Germany (Rhineland-Palatinate) LfU RLP Wasserportal (``de_rlp``) — Step 2 ``CatalogueOnly``."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")

_RESTDIENSTE_POLICY = PublisherServicePolicy(
    service_id="de_rlp.restdienste",
    host_origins=("https://restdienste.rlp-umwelt.de",),
    operations=("catalogue_capture",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason="Conservative RivRetrieve operating recommendation for LfU RLP REST v01 requests.",
    ),
    notes=(
        "LfU RLP publishes no numeric rate limit for restdienste.rlp-umwelt.de/webservices/lfu/v01/; "
        "docs state a general polite-use note plus a 500,000-row and 120-second per-request cap."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_RESTDIENSTE_POLICY,),
)
