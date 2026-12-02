"""cache lifecycle : ProviderId × CacheRoot → StoreStatus ⊎ CacheClearResult; download : BulkProvider × CacheRoot → ValidatedStore.

This composition root owns consent, paths, disk admission and the download/compile
sequence. Provider modules retain only publisher-specific transfer and decoding.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

from rivretrieve._internal.discovery import _ensure_default_providers_registered, _resolve_store_root
from rivretrieve._internal.engine import ObservationStoreConfig, ProviderConfig
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.registration import (
    BulkCompileRequest,
    BulkDownloadRequest,
    BulkStore,
)
from rivretrieve._internal.quota import CumulativeWaitBudget, process_quota_coordinator
from rivretrieve._internal.registry import UnknownProviderError, _ProviderHandle, _registry
from rivretrieve._internal.request_policy import (
    AuthTier,
    PublisherServicePolicy,
    RequestPolicy,
    default_service_policy_for_provider,
    resolve_dotenv,
    resolve_policy_env,
    resolve_service_policy,
)
from rivretrieve._internal.store import StoreRoot, StoreStatus, ValidatedStore, store_status
from rivretrieve._internal.store.integrity import inspect_integrity, verify_files
from rivretrieve._internal.store.lifecycle import clear_store, managed_paths, store_lease, store_transaction
from rivretrieve._internal.store.resources import FreeSpaceProbe as FreeSpaceProbe
from rivretrieve._internal.store.validation import ObservationStoreRefusedError, StoreManifest, validate_store
from rivretrieve._internal.transport import (
    AuthenticatedTransport,
    HttpClient,
    HttpMethod,
    Transport,
    TransportRequest,
    close_transport,
)
from rivretrieve._internal.transport import (
    HttpClient as _RealHttpClient,
)


class BulkOperationsUnavailableError(FatalContractError):
    """Raised when a bulk-only verb is applied to a publisher-payload provider."""


class BulkArtifactCleanupRefusedError(FatalContractError):
    """Raised when the pending-download namespace contains an unsafe entry."""


class InsufficientDiskSpaceError(FatalContractError):
    """A pre-download refusal carrying both sides of the space comparison."""

    def __init__(self, provider_id: ProviderId, required_bytes: int, available_bytes: int) -> None:
        self.provider_id = provider_id
        self.required_bytes = required_bytes
        self.available_bytes = available_bytes
        super().__init__(
            f"Cannot download {provider_id}: compile requires {required_bytes} bytes free, "
            f"but only {available_bytes} bytes are available. No download was started."
        )


@dataclass(frozen=True, slots=True)
class CacheClearResult:
    """The paths and bytes removed by explicit cache deletion.

    Attributes
    ----------
    provider_id : ProviderId
        Provider whose cache was cleared.
    path : pathlib.Path
        Resolved observation-store path.
    existed : bool
        True if any recognized store or recovery path existed.
    bytes_freed : int
        Sum of removed file and symlink sizes, in bytes.
    removed_paths : tuple[pathlib.Path, ...]
        Store and recognized recovery inputs removed by the call.
    """

    provider_id: ProviderId
    path: Path
    existed: bool
    bytes_freed: int
    removed_paths: tuple[Path, ...]


ClientFactory = Callable[[], Transport]


def download(
    provider: str,
    *,
    max_quota_wait: float | None = None,
    policy: RequestPolicy | None = None,
) -> ValidatedStore:
    """Explicitly download and compile one bulk provider's publisher artifact."""
    return _download(
        provider,
        free_space_probe=_available_bytes,
        client_factory=HttpClient,
        today=date.today(),
        max_quota_wait=max_quota_wait,
        policy=policy,
    )


def cache_status(provider: str) -> StoreStatus:
    """Report committed data, interrupted work and ownership without scanning observations."""
    provider_id, root = _cache_registration(provider)
    return store_status(root, provider_id)


def clear_cache(provider: str) -> CacheClearResult:
    """Delete prepared bulk data or a live cache and its recognized unfinished work.

    Active or ambiguous ownership refuses deletion. The permanent ownership file
    remains. Managed symlinks are removed without following their targets.
    Unrelated siblings and external direct-compiler inputs are not removed.
    """
    from rivretrieve._internal.store.remote import RemoteStoreRoot, clear_remote_store

    provider_id, root = _cache_registration(provider)
    if isinstance(root, RemoteStoreRoot):
        removed_paths, bytes_freed = clear_remote_store(root)
        return CacheClearResult(provider_id, root, bool(removed_paths), bytes_freed, removed_paths)
    path = Path(root).absolute()
    if path.parent.is_symlink():
        raise BulkArtifactCleanupRefusedError(f'Cannot clear symlinked pending-download namespace: "{path.parent}"')
    path = path.parent.resolve() / path.name
    with store_lease(path, recovery=True) as lease:
        pending = _pending_download_paths(path.parent)
        candidates = (*managed_paths(path), *pending)
        sizes = {item: _tree_size(item) for item in candidates if item.exists() or item.is_symlink()}
        removed_paths = clear_store(path, extra_paths=pending, lease=lease)
        bytes_freed = sum(sizes.get(item, 0) for item in removed_paths)
    return CacheClearResult(provider_id, path, bool(removed_paths), bytes_freed, removed_paths)


def _pending_download_paths(work: Path) -> tuple[Path, ...]:
    if work.is_symlink():
        raise BulkArtifactCleanupRefusedError(f'Cannot clear symlinked pending-download namespace: "{work}"')
    if not work.is_dir():
        return ()
    base_name = "publisher-artifact.download"
    candidates = tuple(
        sorted(
            (item for item in work.iterdir() if item.name == base_name or item.name.startswith(f"{base_name}-")),
            key=lambda item: item.name.encode("utf-8"),
        )
    )
    for item in candidates:
        if item.is_symlink() or item.is_file():
            continue
        kind = "unexpected directory" if item.is_dir() else "unexpected filesystem entry"
        raise BulkArtifactCleanupRefusedError(f'Cannot clear {kind} in pending-download namespace: "{item}"')
    return candidates


def _download(
    provider: str,
    *,
    free_space_probe: FreeSpaceProbe,
    client_factory: ClientFactory,
    today: date,
    max_quota_wait: float | None = None,
    policy: RequestPolicy | None = None,
) -> ValidatedStore:
    import tempfile
    from typing import cast

    from rivretrieve._internal.store.lifecycle import StoreTransaction
    from rivretrieve._internal.store.remote import (
        RemoteStoreRoot,
        inspect_remote_integrity,
        inspect_remote_lifecycle,
        remote_store_transaction,
        verify_remote_files,
    )

    provider_id, store_config, root, operations = _bulk_registration(provider)
    service_policies: tuple[PublisherServicePolicy, ...] = ()
    with suppress(UnknownProviderError, KeyError):
        service_policies = _registry.get(provider).service_policies
    dotenv = resolve_dotenv()
    policy_env = resolve_policy_env(os.environ)
    raw_decls = service_policies or (default_service_policy_for_provider(str(provider_id)),)
    resolved_policies = {
        decl.service_id: resolve_service_policy(
            decl,
            provider_ids=(str(provider_id),),
            auth_tier=AuthTier.PUBLIC,
            caller_policy=policy,
            max_quota_wait=max_quota_wait,
            env=policy_env,
            dotenv=dotenv,
        )
        for decl in raw_decls
    }
    primary_policy = resolved_policies[raw_decls[0].service_id]
    budget_limit = (
        max_quota_wait
        if max_quota_wait is not None
        else max(
            (pol.max_quota_wait_seconds for pol in resolved_policies.values()),
            default=primary_policy.max_quota_wait_seconds,
        )
    )
    wait_budget = CumulativeWaitBudget(limit_seconds=budget_limit)

    def _build_client() -> Transport:
        if client_factory is _RealHttpClient:
            return _RealHttpClient(
                service_policy=primary_policy,
                coordinator=process_quota_coordinator(),
                wait_budget=wait_budget,
            )
        return client_factory()

    if isinstance(root, RemoteStoreRoot):
        probe_path = _nearest_existing_parent(Path(tempfile.gettempdir()))
        available = free_space_probe(probe_path)
        required = store_config.required_free_bytes
        if available < required:
            raise InsufficientDiskSpaceError(provider_id, required, available)
        with remote_store_transaction(root) as remote_tx:
            previous_source_vintage = None
            if inspect_remote_lifecycle(root).committed_path == root:
                try:
                    sealed = inspect_remote_integrity(root, provider_id)
                    verify_remote_files(sealed, tuple(sealed.store.all_partition_files))
                except ObservationStoreRefusedError:
                    pass
                else:
                    if isinstance(sealed.store.manifest, StoreManifest):
                        previous_source_vintage = sealed.store.manifest.source_vintage
            remote_tx.workspace.mkdir(exist_ok=True)
            artifact = remote_tx.workspace / "publisher-artifact.download"
            client = _build_client()
            try:
                downloaded_value = operations.download(
                    BulkDownloadRequest(
                        destination=artifact,
                        today=today,
                        probe=lambda url: client.send(TransportRequest(HttpMethod.HEAD, url)).status_code,
                        transfer=lambda url, destination: _transfer(client, url, destination),
                        previous_source_vintage=previous_source_vintage,
                        max_in_flight=primary_policy.max_in_flight,
                        service_policies=resolved_policies,
                    )
                )
            finally:
                close_transport(client)
            downloaded = downloaded_value if isinstance(downloaded_value, tuple) else (downloaded_value,)
            from rivretrieve import __version__

            return operations.compile(
                BulkCompileRequest(
                    publisher_artifacts=downloaded,
                    destination=root,
                    built_at=datetime.now(UTC),
                    compiler_version=__version__,
                    transaction=cast(StoreTransaction, remote_tx),
                    free_space_probe=free_space_probe,
                )
            )

    # This is deliberately the first effectful operation. In particular the cache
    # directory and HTTP client do not exist until admission succeeds.
    probe_path = _nearest_existing_parent(Path(root))
    available = free_space_probe(probe_path)
    required = store_config.required_free_bytes
    if available < required:
        raise InsufficientDiskSpaceError(provider_id, required, available)

    with store_transaction(Path(root)) as transaction:
        pending = _pending_download_paths(Path(root).parent)
        if pending:
            raise FileExistsError(f'publisher artifact destination already exists: "{pending[0]}"')
        previous_source_vintage = None
        if Path(root).exists():
            try:
                previous = validate_store(root, provider_id)
                sealed = inspect_integrity(root, provider_id, lease=transaction.lease)
                verify_files(sealed, tuple(previous.all_partition_files))
            except ObservationStoreRefusedError:
                # Only an unambiguously selected valid snapshot establishes a floor.
                # Explicit download remains the rebuild path for refused data.
                pass
            else:
                if isinstance(previous.manifest, StoreManifest):
                    previous_source_vintage = previous.manifest.source_vintage

        transaction.workspace.mkdir(exist_ok=True)
        artifact = transaction.workspace / "publisher-artifact.download"
        client = _build_client()
        try:
            downloaded_value = operations.download(
                BulkDownloadRequest(
                    destination=artifact,
                    today=today,
                    probe=lambda url: client.send(TransportRequest(HttpMethod.HEAD, url)).status_code,
                    transfer=lambda url, destination: _transfer(client, url, destination),
                    previous_source_vintage=previous_source_vintage,
                    max_in_flight=primary_policy.max_in_flight,
                    service_policies=resolved_policies,
                )
            )
        finally:
            close_transport(client)
        downloaded = downloaded_value if isinstance(downloaded_value, tuple) else (downloaded_value,)
        from rivretrieve import __version__

        return operations.compile(
            BulkCompileRequest(
                publisher_artifacts=downloaded,
                destination=root,
                built_at=datetime.now(UTC),
                compiler_version=__version__,
                transaction=transaction,
                free_space_probe=free_space_probe,
            )
        )


def _transfer(client: Transport, url: str, destination: Path) -> None:
    request = TransportRequest(HttpMethod.GET, url)
    if isinstance(client, (_RealHttpClient, AuthenticatedTransport)):
        response = client.stream_to_file(request, destination)
        if not 200 <= response.status_code < 300:
            with suppress(OSError):
                destination.unlink(missing_ok=True)
            raise FatalContractError(f"Publisher download returned HTTP {response.status_code}: {url}")
        return
    response = client.send(request)
    if not 200 <= response.status_code < 300:
        raise FatalContractError(f"Publisher download returned HTTP {response.status_code}: {url}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_path = destination.parent / f".part-{uuid4().hex}-{destination.name}"
    try:
        temp_path.write_bytes(response.content)
        os.replace(temp_path, destination)
    finally:
        with suppress(OSError):
            temp_path.unlink(missing_ok=True)


def _cache_registration(provider: str) -> tuple[ProviderId, StoreRoot]:
    if not isinstance(provider, str) or not provider:
        raise TypeError("provider must be a non-empty provider id")
    _ensure_default_providers_registered()
    handle = _registry.get(provider)
    return handle.provider_id, _resolve_store_root(provider, handle._store_root)


def _bulk_registration(provider: str) -> tuple[ProviderId, ObservationStoreConfig, StoreRoot, BulkStore]:
    if not isinstance(provider, str) or not provider:
        raise TypeError("provider must be a non-empty provider id")
    _ensure_default_providers_registered()
    handle: _ProviderHandle = _registry.get(provider)
    operations = handle._bulk_operations
    root = _resolve_store_root(provider, handle._store_root)
    if operations is None:
        raise BulkOperationsUnavailableError(
            f"Provider {provider} does not publish bulk observations; download() is available only for bulk providers."
        )
    config: ProviderConfig | None = handle._store_config
    if config is None or config.cache is None or config.cache.store is None:
        raise BulkOperationsUnavailableError(
            f"Provider {provider} does not publish bulk observations; download() is available only for bulk providers."
        )
    return handle.provider_id, config.cache.store, root, operations


def _available_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def _nearest_existing_parent(path: Path) -> Path:
    candidate = path
    while not candidate.exists():
        parent = candidate.parent
        if parent == candidate:
            raise FileNotFoundError(f"no existing parent for cache path {path}")
        candidate = parent
    return candidate


def _tree_size(path: Path) -> int:
    if path.is_symlink() or path.is_file():
        return path.lstat().st_size
    return sum(item.lstat().st_size for item in path.rglob("*") if item.is_file() or item.is_symlink())
