"""Germany (Baden-Württemberg) LUBW UDO 4.0 (``de_bw``) provider plugin descriptor.

Registers the packaged Format v4 station catalogue as ``CatalogueOnly`` until
observation retrieval is integrated in Step 5.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import CatalogueOnly

PROVIDER_ID: Final[ProviderId] = ProviderId("de_bw")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.udo"

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("DEU",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(),
)
