"""Provider declaration for Spain MITECO & CEDEX Anuario de Aforos (``es_cedex``) — Step 2 ``CatalogueOnly``."""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import CatalogueOnly, ProviderDeclaration
from rivretrieve._internal.request_policy import DEFAULT_SERVICE_POLICY, PublisherServicePolicy

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")

_CEDEX_PORTAL_POLICY = PublisherServicePolicy(
    service_id="es_cedex.cedex_portal",
    host_origins=("https://ceh.cedex.es",),
    operations=("catalogue_capture",),
    recommendations=DEFAULT_SERVICE_POLICY.recommendations,
    tls_ciphers="DEFAULT:AES256-GCM-SHA384",
    notes=(
        "MITECO and CEH-CEDEX publish no numeric request rate limit for ceh.cedex.es/anuarioaforos/; "
        "ceh.cedex.es negotiates static RSA TLSv1.2 (AES256-GCM-SHA384)."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_CEDEX_PORTAL_POLICY,),
)
