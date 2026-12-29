"""Shared provider registration value types and runtime field validators."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast

from rivretrieve._internal.authentication import ExchangeSpec
from rivretrieve._internal.engine import ProviderConfig
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.registry import EngineProviderModule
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


def _validate_shared_runtime_fields(
    provider_id: str,
    *,
    observations: object,
    required_credentials: tuple[str, ...],
    optional_credentials: tuple[str, ...],
    credential_headers: tuple[CredentialHeaderBinding, ...],
    credential_exchange: CredentialExchangeBinding | None,
    service_policies: tuple[PublisherServicePolicy, ...],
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
            _validate_live_stages_contract(provider_id, observations.stages)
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


def _validate_live_stages_contract(provider_id: str, stages_obj: Any) -> None:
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
    stages_cache = getattr(getattr(stages_obj, "config", None), "cache", None)
    if stages_cache is not None and stages_cache.store is not None:
        raise FatalContractError(
            f"Provider {provider_id} has malformed LiveStages declaration: LiveStages cannot declare a compiled store"
        )


def _validate_bulk_store_contract(config: Any) -> None:
    cache = getattr(config, "cache", None)
    if not isinstance(config, ProviderConfig) or cache is None or cache.store is None:
        raise FatalContractError("Bulk provider config must declare an observation store")
