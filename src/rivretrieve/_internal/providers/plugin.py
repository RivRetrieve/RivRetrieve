"""Runtime provider plugin descriptor, validation, discovery, and registration."""

from __future__ import annotations

import re
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

from platformdirs import user_cache_dir

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_discovery import (
    NATIVE_PLUGIN_MARKER as NATIVE_PLUGIN_MARKER,
)
from rivretrieve._internal.provider_discovery import (
    DiscoveredProvider as DiscoveredProvider,
)
from rivretrieve._internal.provider_discovery import (
    discover_provider_ids as discover_provider_ids,
)
from rivretrieve._internal.provider_discovery import (
    discover_providers as discover_providers,
)
from rivretrieve._internal.providers.registration import (
    BulkStore,
    CatalogueOnly,
    CredentialExchangeBinding,
    CredentialHeaderBinding,
    LiveStages,
    ProviderKind,
    _validate_bulk_store_contract,
    _validate_live_stages_contract,
    _validate_shared_runtime_fields,
)
from rivretrieve._internal.request_policy import PublisherServicePolicy
from rivretrieve._internal.store import StoreRoot

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
    from rivretrieve._internal.registry import ProviderRegistry, _ProviderHandle

_PROVIDER_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_COUNTRY_CODE_RE = re.compile(r"^[A-Z]{3}$")


@dataclass(frozen=True, slots=True)
class ProviderPlugin:
    """Lazy-by-default runtime descriptor exported as PLUGIN by each migrated provider."""

    provider_id: str
    countries: tuple[str, ...]
    catalogue: Path
    observations: ProviderKind
    required_credentials: tuple[str, ...] = ()
    optional_credentials: tuple[str, ...] = ()
    credential_headers: tuple[CredentialHeaderBinding, ...] = ()
    credential_exchange: CredentialExchangeBinding | None = None
    service_policies: tuple[PublisherServicePolicy, ...] = ()


def validate_provider_plugin(
    value: object,
    *,
    expected_provider_id: str | None = None,
    require_countries: bool = True,
    eager_stages: bool = False,
) -> ProviderPlugin:
    """Validate one runtime ProviderPlugin descriptor without forcing lazy loaders unless requested."""
    if not isinstance(value, ProviderPlugin):
        raise FatalContractError(f"Malformed ProviderPlugin declaration: {value!r}")
    if not isinstance(value.provider_id, str) or _PROVIDER_ID_RE.fullmatch(value.provider_id) is None:
        raise FatalContractError(f"Provider plugin has invalid provider_id: {value.provider_id!r}")
    if expected_provider_id is not None and value.provider_id != expected_provider_id:
        raise FatalContractError(
            f"Provider directory id {expected_provider_id} does not match plugin provider_id {value.provider_id}"
        )
    if (
        not isinstance(value.countries, tuple)
        or (require_countries and not value.countries)
        or any(not isinstance(code, str) or _COUNTRY_CODE_RE.fullmatch(code) is None for code in value.countries)
        or len(value.countries) != len(set(value.countries))
    ):
        raise FatalContractError(
            f"Provider {value.provider_id} has malformed countries declaration: {value.countries!r}"
        )
    if not isinstance(value.catalogue, Path):
        raise FatalContractError(f"Provider {value.provider_id} catalogue must be a Path")
    _validate_shared_runtime_fields(
        value.provider_id,
        observations=value.observations,
        required_credentials=value.required_credentials,
        optional_credentials=value.optional_credentials,
        credential_headers=value.credential_headers,
        credential_exchange=value.credential_exchange,
        service_policies=value.service_policies,
    )
    if isinstance(value.observations, BulkStore) and value.observations._config_loader is None:
        _validate_bulk_store_contract(value.observations.config)
    if eager_stages:
        if isinstance(value.observations, LiveStages) and value.observations._stages_loader is not None:
            _validate_live_stages_contract(value.provider_id, value.observations.stages)
        elif isinstance(value.observations, BulkStore) and value.observations._config_loader is not None:
            _validate_bulk_store_contract(value.observations.config)
    return value


def load_native_plugin(provider_id: str, *, eager_stages: bool = False) -> ProviderPlugin:
    """Import and validate one migrated provider's plugin.py module."""
    try:
        raw_value = import_module(f"rivretrieve._internal.providers.{provider_id}.plugin").PLUGIN
    except (ImportError, AttributeError) as exc:
        raise FatalContractError(f"Cannot load plugin for provider {provider_id}") from exc
    return validate_provider_plugin(
        raw_value,
        expected_provider_id=provider_id,
        require_countries=True,
        eager_stages=eager_stages,
    )


def load_provider_plugin(
    provider_id: str,
    *,
    eager_stages: bool = False,
) -> ProviderPlugin:
    """Load one built-in provider's ProviderPlugin from plugin.py."""
    return load_native_plugin(provider_id, eager_stages=eager_stages)


def load_all_provider_plugins(
    provider_ids: Sequence[str] | None = None,
    *,
    eager_stages: bool = False,
    plugin_loader: Callable[[str], object] | None = None,
) -> tuple[ProviderPlugin, ...]:
    """Load all discovered (or explicitly listed) providers as ProviderPlugin objects."""
    target_ids = discover_provider_ids() if provider_ids is None else tuple(provider_ids)
    duplicates = sorted(pid for pid in set(target_ids) if target_ids.count(pid) > 1)
    if duplicates:
        raise FatalContractError(f"Provider plugin list contains duplicate provider id: {duplicates[0]}")
    if plugin_loader is None:
        return tuple(load_native_plugin(pid, eager_stages=eager_stages) for pid in target_ids)
    loaded: list[ProviderPlugin] = []
    for pid in target_ids:
        try:
            raw_value = plugin_loader(pid)
        except (ImportError, AttributeError) as exc:
            raise FatalContractError(f"Cannot load plugin for provider {pid}") from exc
        loaded.append(
            validate_provider_plugin(
                raw_value,
                expected_provider_id=pid,
                require_countries=True,
                eager_stages=eager_stages,
            )
        )
    return tuple(loaded)


def register_lazy_plugins(
    registry: ProviderRegistry,
    provider_ids: Sequence[str] | None = None,
    *,
    plugin_loader: Callable[[str], object] | None = None,
    cache_root: Path | None = None,
) -> None:
    """Register providers lazily from ProviderPlugin descriptors without reading catalogues."""
    root = (cache_root if cache_root is not None else Path(user_cache_dir("rivretrieve"))).resolve()
    registered = set(registry.list_provider_ids())
    plugins = load_all_provider_plugins(provider_ids, eager_stages=False, plugin_loader=plugin_loader)
    for plugin in plugins:
        if plugin.provider_id in registered:
            continue
        register_plugin(registry, plugin, cache_root=root, lazy=True)


def register_plugins(
    registry: ProviderRegistry,
    provider_ids: Sequence[str] | None = None,
    *,
    plugin_loader: Callable[[str], object] | None = None,
    artifact_loader: Callable[[Path], PackagedCatalogArtifact] | None = None,
    cache_root: Path | None = None,
) -> None:
    """Load every provider catalogue, then register the complete valid batch."""
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact

    plugins = load_all_provider_plugins(provider_ids, eager_stages=True, plugin_loader=plugin_loader)
    loader = (
        artifact_loader
        if artifact_loader is not None
        else lambda path: load_packaged_catalogue_artifact(path, on_issue="raise")
    )
    loaded_artifacts: list[PackagedCatalogArtifact] = []
    for plugin in plugins:
        try:
            loaded_artifacts.append(loader(plugin.catalogue))
        except FatalContractError as exc:
            raise FatalContractError(
                f"Provider {plugin.provider_id} catalogue {plugin.catalogue} cannot be loaded: {exc}"
            ) from exc

    for plugin, artifact in zip(plugins, loaded_artifacts, strict=True):
        artifact_provider_id = artifact.provider_info["provider_id"]
        if artifact_provider_id != plugin.provider_id:
            raise FatalContractError(
                f"Provider directory id {plugin.provider_id} does not match packaged catalogue provider_id {artifact_provider_id}"
            )

    registered = set(registry.list_provider_ids())
    root = (cache_root if cache_root is not None else Path(user_cache_dir("rivretrieve"))).resolve()
    for plugin, artifact in zip(plugins, loaded_artifacts, strict=True):
        if plugin.provider_id in registered:
            continue
        register_plugin(registry, plugin, cache_root=root, lazy=False, artifact=artifact)


def register_plugin(
    registry: ProviderRegistry,
    plugin: ProviderPlugin,
    *,
    cache_root: Path | None = None,
    lazy: bool = True,
    artifact: PackagedCatalogArtifact | None = None,
    require_countries: bool = True,
) -> _ProviderHandle:
    """Validate and register one ProviderPlugin into a ProviderRegistry."""
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.catalogues.store import DiskCatalogueStore

    validated = validate_provider_plugin(
        plugin,
        require_countries=require_countries,
        eager_stages=not lazy or artifact is not None,
    )
    root = (cache_root if cache_root is not None else Path(user_cache_dir("rivretrieve"))).resolve()
    kind = validated.observations
    if lazy and artifact is None:
        store = DiskCatalogueStore(validated.provider_id, validated.catalogue)
        if isinstance(kind, CatalogueOnly):
            return registry.register_lazy(
                validated.provider_id,
                store,
                countries=validated.countries,
                required_credentials=validated.required_credentials,
                optional_credentials=validated.optional_credentials,
                credential_headers=validated.credential_headers,
                credential_exchange=validated.credential_exchange,
                service_policies=validated.service_policies,
            )
        if isinstance(kind, LiveStages):
            return registry.register_lazy(
                validated.provider_id,
                store,
                live_spec=kind,
                countries=validated.countries,
                required_credentials=validated.required_credentials,
                optional_credentials=validated.optional_credentials,
                credential_headers=validated.credential_headers,
                credential_exchange=validated.credential_exchange,
                service_policies=validated.service_policies,
            )
        if isinstance(kind, BulkStore):
            return registry.register_lazy(
                validated.provider_id,
                store,
                observation_store=StoreRoot(root / validated.provider_id / "store"),
                bulk_operations=kind,
                countries=validated.countries,
                required_credentials=validated.required_credentials,
                optional_credentials=validated.optional_credentials,
                credential_headers=validated.credential_headers,
                credential_exchange=validated.credential_exchange,
                service_policies=validated.service_policies,
            )
        raise AssertionError(f"unreachable provider kind for {validated.provider_id}")

    loaded = (
        artifact if artifact is not None else load_packaged_catalogue_artifact(validated.catalogue, on_issue="raise")
    )
    if isinstance(kind, CatalogueOnly):
        return registry.register(
            validated.provider_id,
            loaded,
            countries=validated.countries,
            required_credentials=validated.required_credentials,
            optional_credentials=validated.optional_credentials,
            credential_headers=validated.credential_headers,
            credential_exchange=validated.credential_exchange,
            service_policies=validated.service_policies,
        )
    if isinstance(kind, LiveStages):
        return registry.register(
            validated.provider_id,
            loaded,
            engine_provider_module=kind.stages,
            countries=validated.countries,
            required_credentials=validated.required_credentials,
            optional_credentials=validated.optional_credentials,
            credential_headers=validated.credential_headers,
            credential_exchange=validated.credential_exchange,
            service_policies=validated.service_policies,
        )
    if isinstance(kind, BulkStore):
        return registry.register(
            validated.provider_id,
            loaded,
            bulk_config=kind.config,
            observation_store=StoreRoot(root / validated.provider_id / "store"),
            bulk_operations=kind,
            countries=validated.countries,
            required_credentials=validated.required_credentials,
            optional_credentials=validated.optional_credentials,
            credential_headers=validated.credential_headers,
            credential_exchange=validated.credential_exchange,
            service_policies=validated.service_policies,
        )
    raise AssertionError(f"unreachable provider kind for {validated.provider_id}")


@contextmanager
def scoped_plugin(
    registry: ProviderRegistry,
    plugin: ProviderPlugin,
    *,
    cache_root: Path | None = None,
    lazy: bool = True,
    artifact: PackagedCatalogArtifact | None = None,
    require_countries: bool = True,
) -> Generator[_ProviderHandle]:
    """Register a ProviderPlugin for the duration of a context block and unregister it on exit."""
    handle = register_plugin(
        registry,
        plugin,
        cache_root=cache_root,
        lazy=lazy,
        artifact=artifact,
        require_countries=require_countries,
    )
    try:
        yield handle
    finally:
        if plugin.provider_id in registry.list_provider_ids():
            registry.unregister(plugin.provider_id)
