"""Provider declaration for Germany (Nationwide) BfG/LAWA NIWIS (``de_niwis``) — Step 2 ``CatalogueOnly``."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import DEFAULT_SERVICE_POLICY, PublisherServicePolicy

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")

_NIWIS_API_POLICY = PublisherServicePolicy(
    service_id="de_niwis.api",
    host_origins=("https://niwis-online.de",),
    operations=("catalogue_capture",),
    recommendations=DEFAULT_SERVICE_POLICY.recommendations,
    notes=(
        "BfG/LAWA NIWIS publishes no numeric request rate limit for niwis-online.de/api/daten; "
        "API documentation states a 15,000-row per-request cap sorted descending by date."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_NIWIS_API_POLICY,),
)
