"""Italy (Umbria) Regione Umbria Servizio Idrografico (``it_umbria``) provider plugin descriptor.

Registers the packaged Format v4 station catalogue as ``CatalogueOnly`` until
observation retrieval is added.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import CatalogueOnly

PROVIDER_ID: Final[ProviderId] = ProviderId("it_umbria")

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ITA",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(),
)
