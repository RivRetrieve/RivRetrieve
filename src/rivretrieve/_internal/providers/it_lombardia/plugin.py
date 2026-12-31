"""Italy (Lombardy) ARPA Lombardia runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import CatalogueOnly, CredentialHeaderBinding

PROVIDER_ID: Final[ProviderId] = ProviderId("it_lombardia")

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ITA",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    optional_credentials=("IT_LOMBARDIA_APP_TOKEN",),
    credential_headers=(
        CredentialHeaderBinding(
            "IT_LOMBARDIA_APP_TOKEN",
            "X-App-Token",
            ("https://www.dati.lombardia.it",),
        ),
    ),
    service_policies=(),
)
