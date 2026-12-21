"""Provider declaration for Sweden SMHI Hydrological Observations (``se_smhi``).

Step 2 registers ``se_smhi`` as ``CatalogueOnly`` with its packaged Format v4
station catalogue supporting offline discovery. Observation retrieval stages
are deferred to Steps 3–5.
"""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def provider_declaration() -> ProviderDeclaration:
    """Return the Step 2 ``CatalogueOnly`` provider declaration for ``se_smhi``."""
    return ProviderDeclaration(
        provider_id="se_smhi",
        catalogue=_CATALOGUE_DIR,
        runtime=CatalogueOnly(),
        required_credentials=(),
        optional_credentials=(),
    )
