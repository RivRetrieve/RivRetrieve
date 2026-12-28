"""Temporary compatibility shim wrapping unmigrated declaration.py providers."""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.registration import (
    BulkStore,
    CatalogueOnly,
    LiveStages,
    ProviderDeclaration,
    _validate_bulk_store_contract,
    _validate_declaration_metadata,
    _validate_live_stages_contract,
)
from rivretrieve._internal.store import StoreRoot

if TYPE_CHECKING:
    from rivretrieve._internal.providers.plugin import ProviderPlugin
    from rivretrieve._internal.registry import ProviderRegistry, _ProviderHandle


def load_legacy_declaration(provider_id: str) -> ProviderDeclaration:
    """Import and validate one unmigrated provider's declaration.py module."""
    try:
        raw_value = import_module(f"rivretrieve._internal.providers.{provider_id}.declaration").declaration
    except (ImportError, AttributeError) as exc:
        raise FatalContractError(f"Cannot load declaration for provider {provider_id}") from exc
    return _validate_declaration_metadata(provider_id, raw_value)


def load_legacy_plugin(provider_id: str, *, eager_stages: bool = False) -> ProviderPlugin:
    """Adapt one unmigrated declaration.py provider to a ProviderPlugin view."""
    from rivretrieve._internal.providers.plugin import ProviderPlugin

    declaration = load_legacy_declaration(provider_id)
    if isinstance(declaration.observations, BulkStore) and declaration.observations._config_loader is None:
        _validate_bulk_store_contract(declaration.observations.config)
    if eager_stages:
        if isinstance(declaration.observations, LiveStages) and declaration.observations._stages_loader is not None:
            _validate_live_stages_contract(
                provider_id,
                declaration.observations.stages,
                public_archive_access=declaration.public_archive_access,
            )
        elif isinstance(declaration.observations, BulkStore) and declaration.observations._config_loader is not None:
            _validate_bulk_store_contract(declaration.observations.config)
    return ProviderPlugin(
        provider_id=provider_id,
        countries=(),
        catalogue=declaration.catalogue,
        observations=declaration.observations,
        required_credentials=declaration.required_credentials,
        optional_credentials=declaration.optional_credentials,
        credential_headers=declaration.credential_headers,
        credential_exchange=declaration.credential_exchange,
        service_policies=declaration.service_policies,
    )


def register_legacy_declaration_lazy(
    registry: ProviderRegistry,
    provider_id: str,
    declaration: ProviderDeclaration,
    *,
    cache_root: Path,
) -> _ProviderHandle:
    """Register one legacy ProviderDeclaration lazily, preserving legacy PublicArchiveAccess."""
    from rivretrieve._internal.catalogues.store import DiskCatalogueStore

    kind = declaration.observations
    store = DiskCatalogueStore(provider_id, declaration.catalogue)
    if isinstance(kind, CatalogueOnly):
        return registry.register_lazy(
            provider_id,
            store,
            required_credentials=declaration.required_credentials,
            optional_credentials=declaration.optional_credentials,
            credential_headers=declaration.credential_headers,
            credential_exchange=declaration.credential_exchange,
            public_archive_access=declaration.public_archive_access,
            service_policies=declaration.service_policies,
        )
    if isinstance(kind, LiveStages):
        return registry.register_lazy(
            provider_id,
            store,
            live_spec=kind,
            required_credentials=declaration.required_credentials,
            optional_credentials=declaration.optional_credentials,
            credential_headers=declaration.credential_headers,
            credential_exchange=declaration.credential_exchange,
            public_archive_access=declaration.public_archive_access,
            service_policies=declaration.service_policies,
        )
    if isinstance(kind, BulkStore):
        return registry.register_lazy(
            provider_id,
            store,
            observation_store=StoreRoot(cache_root / provider_id / "store"),
            bulk_operations=kind,
            required_credentials=declaration.required_credentials,
            optional_credentials=declaration.optional_credentials,
            credential_headers=declaration.credential_headers,
            credential_exchange=declaration.credential_exchange,
            public_archive_access=declaration.public_archive_access,
            service_policies=declaration.service_policies,
        )
    raise AssertionError(f"unreachable provider kind for {provider_id}")
