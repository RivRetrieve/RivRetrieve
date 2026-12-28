"""provider registration inputs : Manifest × ProviderDeclarations → RegistryEntries."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from importlib import import_module
from pathlib import Path
from typing import Any, cast

from platformdirs import user_cache_dir

from rivretrieve._internal.authentication import ExchangeSpec
from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact, load_packaged_catalogue_artifact
from rivretrieve._internal.engine import ProviderConfig
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.registry import EngineProviderModule, ProviderRegistry
from rivretrieve._internal.request_planning import SourceRequestPlanner
from rivretrieve._internal.request_policy import EffectiveServicePolicy, PublisherServicePolicy
from rivretrieve._internal.store import StoreRoot, ValidatedStore
from rivretrieve._internal.store.lifecycle import StoreTransaction
from rivretrieve._internal.store.resources import FreeSpaceProbe, available_bytes
from rivretrieve._internal.transport import CredentialHeader, _request_origin

_UNSET: Any = object()


@dataclass(frozen=True, slots=True)
class CatalogueOnly:
    """Declare a provider with a packaged catalogue and no observation stages."""


@dataclass(frozen=True, slots=True)
class LiveStages:
    """Declare a provider whose observations are fetched through engine stages."""

    _stages: EngineProviderModule | None = field(init=False, repr=False)
    _stages_loader: Callable[[], object] | None = field(init=False, repr=False)
    _resolved: list[object] = field(default_factory=list, init=False, repr=False, compare=False)
    _lock: threading.RLock = field(init=False, repr=False, compare=False)

    def __init__(
        self,
        stages: Any = _UNSET,
        *,
        stages_loader: Callable[[], object] | None = None,
    ) -> None:
        has_stages = stages is not _UNSET
        if has_stages == (stages_loader is not None):
            raise TypeError("LiveStages requires exactly one of stages or stages_loader")
        object.__setattr__(self, "_stages", stages if has_stages else None)
        object.__setattr__(self, "_stages_loader", stages_loader)
        object.__setattr__(self, "_resolved", [])
        object.__setattr__(self, "_lock", threading.RLock())

    @property
    def stages(self) -> EngineProviderModule:
        if self._stages_loader is None:
            assert self._stages is not None
            return self._stages
        if not self._resolved:
            with self._lock:
                if not self._resolved:
                    self._resolved.append(self._stages_loader())
        return cast("EngineProviderModule", self._resolved[0])


BulkProbe = Callable[[str], int]
BulkTransfer = Callable[[str, Path], None]


@dataclass(frozen=True, slots=True)
class BulkDownloadRequest:
    """Engine-owned inputs for one provider-declared publisher download."""

    destination: Path
    today: date
    probe: BulkProbe
    transfer: BulkTransfer
    previous_source_vintage: date | None = None
    max_in_flight: int = 1
    service_policies: Mapping[str, EffectiveServicePolicy] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DownloadedBulkArtifact:
    """Publisher artifact identity returned by a bulk download operation."""

    path: Path
    url: str
    source_vintage: date | None

    def __post_init__(self) -> None:
        if self.source_vintage is not None and (
            not isinstance(self.source_vintage, date) or isinstance(self.source_vintage, datetime)
        ):
            raise TypeError("downloaded bulk artifact source_vintage must be a datetime.date or None")


@dataclass(frozen=True, slots=True)
class BulkCompileRequest:
    """Engine-owned inputs for one atomic store compilation from downloaded artifacts."""

    publisher_artifacts: tuple[DownloadedBulkArtifact, ...]
    destination: StoreRoot
    built_at: datetime
    compiler_version: str
    transaction: StoreTransaction | None = None
    free_space_probe: FreeSpaceProbe = available_bytes

    def __post_init__(self) -> None:
        if not self.publisher_artifacts:
            raise ValueError("bulk compile requires at least one publisher artifact")
        dated = [item for item in self.publisher_artifacts if item.source_vintage is not None]
        if 0 < len(dated) < len(self.publisher_artifacts):
            raise ValueError("bulk compile artifacts cannot mix dated and undated source_vintage values")

    @property
    def publisher_artifact(self) -> Path:
        return self.publisher_artifacts[0].path

    @property
    def publisher_url(self) -> str:
        return self.publisher_artifacts[0].url

    @property
    def source_vintage(self) -> date | None:
        vintages = [item.source_vintage for item in self.publisher_artifacts if item.source_vintage is not None]
        if not vintages:
            return None
        return max(vintages)


BulkDownload = Callable[[BulkDownloadRequest], tuple[DownloadedBulkArtifact, ...]]
BulkCompile = Callable[[BulkCompileRequest], ValidatedStore]


@dataclass(frozen=True, slots=True)
class BulkStore:
    """Declare a provider whose observations are read from a compiled local store."""

    _config: ProviderConfig | None = field(init=False, repr=False)
    _config_loader: Callable[[], ProviderConfig] | None = field(init=False, repr=False)
    _resolved: list[ProviderConfig] = field(default_factory=list, init=False, repr=False, compare=False)
    _lock: threading.RLock = field(init=False, repr=False, compare=False)
    download: BulkDownload
    compile: BulkCompile

    def __init__(
        self,
        config: Any = _UNSET,
        download: BulkDownload | None = None,
        compile: BulkCompile | None = None,
        *,
        config_loader: Callable[[], ProviderConfig] | None = None,
    ) -> None:
        has_config = config is not _UNSET
        if has_config == (config_loader is not None):
            raise TypeError("BulkStore requires exactly one of config or config_loader")
        object.__setattr__(self, "_config", config if has_config else None)
        object.__setattr__(self, "_config_loader", config_loader)
        object.__setattr__(self, "_resolved", [])
        object.__setattr__(self, "_lock", threading.RLock())
        object.__setattr__(self, "download", download)
        object.__setattr__(self, "compile", compile)

    @property
    def config(self) -> ProviderConfig:
        if self._config_loader is None:
            assert self._config is not None
            return self._config
        if not self._resolved:
            with self._lock:
                if not self._resolved:
                    self._resolved.append(self._config_loader())
        return self._resolved[0]


type ProviderKind = CatalogueOnly | LiveStages | BulkStore


@dataclass(frozen=True, slots=True)
class CredentialHeaderBinding:
    """Bind one declared credential variable to one source-scoped HTTP header."""

    variable: str
    header: str
    origins: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CredentialExchangeBinding:
    """Bind declared credential variables to one source credential exchange."""

    spec: ExchangeSpec
    credential_headers: tuple[CredentialHeaderBinding, ...]


@dataclass(frozen=True, slots=True)
class PublicArchiveAccess:
    """Shared source credential for an archive beyond a UTC-labelled recent horizon.

    This is published source access data, not a caller credential requirement.
    Public composition owns clock resolution and the comparison with engine bounds.
    """

    credential: CredentialHeader
    endpoint: str
    recent_horizon: timedelta

    def __post_init__(self) -> None:
        if not isinstance(self.credential, CredentialHeader) or len(self.credential.origins) != 1:
            raise TypeError("public archive access requires one origin-scoped credential")
        if _request_origin(self.endpoint) != self.credential.origins[0]:
            raise ValueError("public archive endpoint must match its credential origin")
        if not isinstance(self.recent_horizon, timedelta) or self.recent_horizon <= timedelta(0):
            raise ValueError("public archive recent horizon must be positive")


@dataclass(frozen=True, slots=True)
class ProviderDeclaration:
    """State one provider's packaged catalogue, observation kind, and credentials."""

    catalogue: Path
    observations: ProviderKind
    required_credentials: tuple[str, ...] = ()
    optional_credentials: tuple[str, ...] = ()
    credential_headers: tuple[CredentialHeaderBinding, ...] = ()
    credential_exchange: CredentialExchangeBinding | None = None
    public_archive_access: PublicArchiveAccess | None = None
    service_policies: tuple[PublisherServicePolicy, ...] = ()


@dataclass(frozen=True, slots=True)
class DeclaredProvider:
    """Bind a manifest provider id to its declaration."""

    provider_id: str
    declaration: ProviderDeclaration


type DeclarationLoader = Callable[[str], object]
type ArtifactLoader = Callable[[Path], PackagedCatalogArtifact]


def _validate_shared_runtime_fields(
    provider_id: str,
    *,
    observations: object,
    required_credentials: tuple[str, ...],
    optional_credentials: tuple[str, ...],
    credential_headers: tuple[CredentialHeaderBinding, ...],
    credential_exchange: CredentialExchangeBinding | None,
    service_policies: tuple[PublisherServicePolicy, ...],
    public_archive_access: PublicArchiveAccess | None = None,
) -> None:
    if not isinstance(observations, CatalogueOnly | LiveStages | BulkStore):
        raise FatalContractError(f"Provider {provider_id} has unrecognised observation kind: {observations!r}")
    for kind, credentials in (("required", required_credentials), ("optional", optional_credentials)):
        if (
            not isinstance(credentials, tuple)
            or any(not isinstance(name, str) or re.fullmatch(r"[A-Z][A-Z0-9_]*", name) is None for name in credentials)
            or len(credentials) != len(set(credentials))
        ):
            raise FatalContractError(f"Provider {provider_id} has malformed {kind} credentials: {credentials!r}")
    if set(required_credentials) & set(optional_credentials):
        raise FatalContractError(f"Provider {provider_id} required and optional credentials overlap")
    credentials = (*required_credentials, *optional_credentials)
    if public_archive_access is not None:
        if not isinstance(public_archive_access, PublicArchiveAccess) or not isinstance(observations, LiveStages):
            raise FatalContractError(f"Provider {provider_id} public archive access requires LiveStages")
        if credentials or credential_headers or credential_exchange is not None:
            raise FatalContractError(f"Provider {provider_id} cannot mix public archive and caller credentials")
    if credential_exchange is not None:
        if not isinstance(credential_exchange, CredentialExchangeBinding) or not isinstance(
            credential_exchange.spec, ExchangeSpec
        ):
            raise FatalContractError(f"Provider {provider_id} has malformed credential exchange")
        if not isinstance(observations, LiveStages):
            raise FatalContractError(f"Provider {provider_id} credential exchange requires LiveStages")
        if credential_headers != ():
            raise FatalContractError(f"Provider {provider_id} cannot mix direct and exchange credential bindings")
    bindings = credential_headers if credential_exchange is None else credential_exchange.credential_headers
    if not isinstance(bindings, tuple) or any(not isinstance(item, CredentialHeaderBinding) for item in bindings):
        raise FatalContractError(f"Provider {provider_id} has malformed credential header bindings: {bindings!r}")
    for binding in bindings:
        if binding.variable not in credentials:
            raise FatalContractError(
                f"Provider {provider_id} credential header references undeclared variable {binding.variable!r}"
            )
        try:
            header = CredentialHeader(binding.header, "declaration-validation", binding.origins)
            if credential_exchange is not None and header.origins != (
                _request_origin(credential_exchange.spec.exchange_url),
            ):
                raise ValueError("exchange credential scope must contain only the exact exchange origin")
        except (TypeError, ValueError) as exc:
            raise FatalContractError(
                f"Provider {provider_id} has malformed credential header binding for {binding.variable}: {exc}"
            ) from exc
    if credential_exchange is not None:
        names = tuple(binding.header.casefold() for binding in bindings)
        if not names or len(names) != len(set(names)):
            raise FatalContractError(f"Provider {provider_id} exchange credential headers must be nonempty and unique")
    if isinstance(observations, LiveStages):
        bound_variables = tuple(binding.variable for binding in bindings)
        if set(bound_variables) != set(credentials) or len(bound_variables) != len(set(bound_variables)):
            raise FatalContractError(
                f"Provider {provider_id} live credential bindings do not match declared credentials"
            )
        if observations._stages_loader is None:
            _validate_live_stages_contract(
                provider_id,
                observations.stages,
                public_archive_access=public_archive_access,
            )
    if isinstance(observations, BulkStore):
        non_callable_operations = tuple(
            operation for operation in ("download", "compile") if not callable(getattr(observations, operation))
        )
        if non_callable_operations:
            operations = ", ".join(non_callable_operations)
            raise FatalContractError(
                f"Provider {provider_id} has malformed BulkStore declaration: operations must be callable: {operations}"
            )
    if not isinstance(service_policies, tuple) or any(
        not isinstance(sp, PublisherServicePolicy) for sp in service_policies
    ):
        raise FatalContractError(f"Provider {provider_id} has malformed service_policies declaration")
    if isinstance(observations, LiveStages | BulkStore) and not service_policies:
        raise FatalContractError(f"Provider {provider_id} must declare at least one service policy")
    policy_ids = [sp.service_id for sp in service_policies]
    if len(policy_ids) != len(set(policy_ids)):
        raise FatalContractError(f"Provider {provider_id} declares duplicate service_id values")


def _validate_declaration_metadata(provider_id: str, value: object) -> ProviderDeclaration:
    if not isinstance(value, ProviderDeclaration):
        raise FatalContractError(f"Provider {provider_id} has a malformed declaration: {value!r}")
    _validate_shared_runtime_fields(
        provider_id,
        observations=value.observations,
        required_credentials=value.required_credentials,
        optional_credentials=value.optional_credentials,
        credential_headers=value.credential_headers,
        credential_exchange=value.credential_exchange,
        service_policies=value.service_policies,
        public_archive_access=value.public_archive_access,
    )
    return value


def _validate_live_stages_contract(
    provider_id: str,
    stages_obj: Any,
    *,
    public_archive_access: PublicArchiveAccess | None = None,
) -> None:
    required_stage_members = ("config", "window_declarations", "observation_source", "request_planner", "parse")
    missing_stage_members = tuple(member for member in required_stage_members if not hasattr(stages_obj, member))
    if missing_stage_members:
        missing = ", ".join(missing_stage_members)
        raise FatalContractError(
            f"Provider {provider_id} has malformed LiveStages declaration: stages missing required members: {missing}"
        )
    if hasattr(stages_obj, "fetch"):
        raise FatalContractError(
            f"Provider {provider_id} has malformed LiveStages declaration: legacy stages.fetch is not allowed"
        )
    if not isinstance(stages_obj.request_planner, SourceRequestPlanner):
        raise FatalContractError(
            f"Provider {provider_id} has malformed LiveStages declaration: "
            "stages.request_planner must implement SourceRequestPlanner"
        )
    if public_archive_access is not None and stages_obj.config.zone.value != "+00:00":
        raise FatalContractError(f"Provider {provider_id} public archive horizon requires UTC source labels")
    stages_cache = getattr(getattr(stages_obj, "config", None), "cache", None)
    if stages_cache is not None and stages_cache.store is not None:
        raise FatalContractError(
            f"Provider {provider_id} has malformed LiveStages declaration: LiveStages cannot declare a compiled store"
        )


def _validate_bulk_store_contract(config: Any) -> None:
    cache = getattr(config, "cache", None)
    if not isinstance(config, ProviderConfig) or cache is None or cache.store is None:
        raise FatalContractError("Bulk provider config must declare an observation store")


def _default_declaration_loader(provider_id: str) -> object:
    from rivretrieve._internal.provider_discovery import discover_providers

    discovered = {item.provider_id: item.kind for item in discover_providers()}
    kind = discovered.get(provider_id)
    if kind == "plugin":
        from rivretrieve._internal.providers.plugin import load_native_plugin

        plugin = load_native_plugin(provider_id)
        return ProviderDeclaration(
            catalogue=plugin.catalogue,
            observations=plugin.observations,
            required_credentials=plugin.required_credentials,
            optional_credentials=plugin.optional_credentials,
            credential_headers=plugin.credential_headers,
            credential_exchange=plugin.credential_exchange,
            service_policies=plugin.service_policies,
        )
    return import_module(f"rivretrieve._internal.providers.{provider_id}.declaration").declaration


def _load_declared_providers(
    provider_ids: Sequence[str],
    declaration_loader: DeclarationLoader,
    *,
    eager_stages: bool,
) -> tuple[DeclaredProvider, ...]:
    duplicates = sorted(provider_id for provider_id in set(provider_ids) if provider_ids.count(provider_id) > 1)
    if duplicates:
        raise FatalContractError(f"Built-in provider manifest contains duplicate provider id: {duplicates[0]}")

    declared: list[DeclaredProvider] = []
    for provider_id in provider_ids:
        try:
            raw_value = declaration_loader(provider_id)
        except (ImportError, AttributeError) as exc:
            raise FatalContractError(f"Cannot load declaration for provider {provider_id}") from exc
        value = _validate_declaration_metadata(provider_id, raw_value)
        if isinstance(value.observations, BulkStore) and value.observations._config_loader is None:
            _validate_bulk_store_contract(value.observations.config)
        if eager_stages:
            if isinstance(value.observations, LiveStages) and value.observations._stages_loader is not None:
                _validate_live_stages_contract(
                    provider_id,
                    value.observations.stages,
                    public_archive_access=value.public_archive_access,
                )
            elif isinstance(value.observations, BulkStore) and value.observations._config_loader is not None:
                _validate_bulk_store_contract(value.observations.config)
        declared.append(DeclaredProvider(provider_id, value))
    return tuple(declared)


def load_manifest(
    provider_ids: Sequence[str],
    *,
    declaration_loader: DeclarationLoader = _default_declaration_loader,
) -> tuple[DeclaredProvider, ...]:
    """Load and validate all provider declarations named by a manifest."""
    return _load_declared_providers(provider_ids, declaration_loader, eager_stages=True)


def register_lazy_manifest(
    registry: ProviderRegistry,
    provider_ids: Sequence[str],
    *,
    declaration_loader: DeclarationLoader | None = None,
    cache_root: Path | None = None,
) -> None:
    """Register manifest providers lazily without reading catalogues or heavy execution modules."""
    from rivretrieve._internal.provider_discovery import discover_providers
    from rivretrieve._internal.providers._legacy_shim import (
        load_legacy_declaration,
        register_legacy_declaration_lazy,
    )
    from rivretrieve._internal.providers.plugin import load_native_plugin, register_plugin

    root = (cache_root if cache_root is not None else Path(user_cache_dir("rivretrieve"))).resolve()
    registered = set(registry.list_provider_ids())
    if declaration_loader is None:
        duplicates = sorted(provider_id for provider_id in set(provider_ids) if provider_ids.count(provider_id) > 1)
        if duplicates:
            raise FatalContractError(f"Built-in provider manifest contains duplicate provider id: {duplicates[0]}")
        discovered = {item.provider_id: item.kind for item in discover_providers()}
        for provider_id in provider_ids:
            if provider_id in registered:
                continue
            if discovered.get(provider_id) == "plugin":
                plugin = load_native_plugin(provider_id, eager_stages=False)
                register_plugin(registry, plugin, cache_root=root, lazy=True)
            else:
                legacy_decl = load_legacy_declaration(provider_id)
                register_legacy_declaration_lazy(registry, provider_id, legacy_decl, cache_root=root)
        return

    declared = _load_declared_providers(provider_ids, declaration_loader, eager_stages=False)
    for item in declared:
        if item.provider_id in registered:
            continue
        register_legacy_declaration_lazy(registry, item.provider_id, item.declaration, cache_root=root)


def register_manifest(
    registry: ProviderRegistry,
    provider_ids: Sequence[str],
    *,
    declaration_loader: DeclarationLoader = _default_declaration_loader,
    artifact_loader: ArtifactLoader = lambda path: load_packaged_catalogue_artifact(path, on_issue="raise"),
    cache_root: Path | None = None,
) -> None:
    """Load every manifest catalogue, then register the complete valid batch.

    Loading the whole batch before its first registry mutation makes a missing or
    corrupt catalogue refuse the manifest rather than exposing a partial catalogue.

    Parameters
    ----------
    registry
        Registry that receives the validated built-in providers.
    provider_ids
        Provider directory ids in manifest order.
    declaration_loader
        Resolver from a provider directory id to its declaration value.
    artifact_loader
        Loader for one declared packaged catalogue path.
    cache_root
        Engine-owned cache root, or the platform default when omitted.

    Raises
    ------
    FatalContractError
        If the manifest, a declaration, or any packaged catalogue is invalid.
    """
    declared = load_manifest(provider_ids, declaration_loader=declaration_loader)
    loaded_artifacts: list[PackagedCatalogArtifact] = []
    for item in declared:
        try:
            loaded_artifacts.append(artifact_loader(item.declaration.catalogue))
        except FatalContractError as exc:
            raise FatalContractError(
                f"Provider {item.provider_id} catalogue {item.declaration.catalogue} cannot be loaded: {exc}"
            ) from exc
    artifacts = tuple(loaded_artifacts)

    for item, artifact in zip(declared, artifacts, strict=True):
        provider_id = item.provider_id
        artifact_provider_id = artifact.provider_info["provider_id"]
        if artifact_provider_id != provider_id:
            raise FatalContractError(
                f"Provider directory id {provider_id} does not match packaged catalogue provider_id {artifact_provider_id}"
            )

    registered = set(registry.list_provider_ids())
    root = (cache_root if cache_root is not None else Path(user_cache_dir("rivretrieve"))).resolve()
    for item, artifact in zip(declared, artifacts, strict=True):
        if item.provider_id in registered:
            continue
        declaration = item.declaration
        kind = declaration.observations
        if isinstance(kind, CatalogueOnly):
            registry.register(
                item.provider_id,
                artifact,
                required_credentials=declaration.required_credentials,
                optional_credentials=declaration.optional_credentials,
                credential_headers=declaration.credential_headers,
                credential_exchange=declaration.credential_exchange,
                public_archive_access=declaration.public_archive_access,
                service_policies=declaration.service_policies,
            )
        elif isinstance(kind, LiveStages):
            registry.register(
                item.provider_id,
                artifact,
                engine_provider_module=kind.stages,
                required_credentials=declaration.required_credentials,
                optional_credentials=declaration.optional_credentials,
                credential_headers=declaration.credential_headers,
                credential_exchange=declaration.credential_exchange,
                public_archive_access=declaration.public_archive_access,
                service_policies=declaration.service_policies,
            )
        elif isinstance(kind, BulkStore):
            registry.register(
                item.provider_id,
                artifact,
                bulk_config=kind.config,
                observation_store=StoreRoot(root / item.provider_id / "store"),
                bulk_operations=kind,
                required_credentials=declaration.required_credentials,
                optional_credentials=declaration.optional_credentials,
                credential_headers=declaration.credential_headers,
                credential_exchange=declaration.credential_exchange,
                public_archive_access=declaration.public_archive_access,
                service_policies=declaration.service_policies,
            )
        else:  # load_manifest closes this union before any catalogue is loaded.
            raise AssertionError(f"unreachable provider kind for {item.provider_id}")
