"""Belgium (Flanders) Waterinfo HIC (``be_hic``) runtime provider plugin descriptor.

Registers the packaged Format v4 station catalogue as ``CatalogueOnly`` until
Step 5 promotes the provider to ``LiveStages``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import CatalogueOnly

PROVIDER_ID: Final[ProviderId] = ProviderId("be_hic")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.kiwis"

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("BEL", "NLD"),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(),
)
