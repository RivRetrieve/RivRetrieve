"""Pytest-native factory fixtures for mounting synthetic providers via scoped_plugin."""

from __future__ import annotations

from collections.abc import Generator, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import pytest

from rivretrieve._internal import bulk as bulk_module
from rivretrieve._internal import discovery
from rivretrieve._internal.assembly import _AssemblyResult
from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import (
    ObservationRequest,
    ProviderConfig,
    RequestedWindow,
    WindowEndpoint,
)
from rivretrieve._internal.observations import ObservationProvenance, ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin, scoped_plugin
from rivretrieve._internal.providers.registration import (
    BulkCompile,
    BulkDownload,
    CatalogueOnly,
    CredentialExchangeBinding,
    CredentialHeaderBinding,
)
from rivretrieve._internal.registry import ProviderRegistry, _ProviderHandle, _registry
from rivretrieve._internal.request_policy import PublisherServicePolicy
from rivretrieve._internal.source_annotations import AnnotationSchema
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.transport import Transport
from tests._synthetic.bulk import (
    BulkStoreTemplateCache,
    SyntheticBulkRow,
    build_bulk_plugin,
)
from tests._synthetic.catalogue import CatalogueTemplateCache
from tests._synthetic.live import (
    AcquisitionFinalizeHook,
    ParseHook,
    SyntheticLiveStages,
    build_live_plugin,
    build_live_stages,
)
from tests._synthetic.presets import (
    bulk_stage_spec,
    catalogue_only_spec,
    live_hydro_spec,
)
from tests._synthetic.specs import SyntheticCatalogueSpec
from tests._synthetic.transport import ScriptedTransport


@dataclass(frozen=True, slots=True)
class MountedLiveProvider:
    """Mounted synthetic LiveStages provider registered through scoped_plugin."""

    provider_id: ProviderId
    spec: SyntheticCatalogueSpec
    plugin: ProviderPlugin
    handle: _ProviderHandle
    catalogue_dir: Path
    cache_root: Path
    store_root: StoreRoot
    stages: SyntheticLiveStages | object
    transport: Transport | None
    service_id: str | None = None
    base_url: str = "https://example.test/observations"
    zone: str = "unknown"
    annotation_schema: AnnotationSchema | None = None

    def drive(
        self,
        *,
        stations: tuple[str, ...] | None = None,
        products: tuple[ProductId, ...] | None = None,
        start: datetime,
        end: datetime,
        transport: Transport | None = None,
        cache: Literal["bypass", "reuse", "refresh"] = "reuse",
        store: Path | StoreRoot | None = None,
        receipts: ReceiptMode = ReceiptMode.INCLUDE,
        parse_hook: ParseHook | None = None,
        acquisition_finalize_hook: AcquisitionFinalizeHook | None = None,
        stages: SyntheticLiveStages | object | None = None,
    ) -> _AssemblyResult:
        """Invoke the real engine driver directly against this synthetic live provider."""
        resolved_stations = stations if stations is not None else (self.spec.stations[0].station_id,)
        resolved_products = products if products is not None else (ProductId(self.spec.products[0].product_id),)
        resolved_transport = transport if transport is not None else self.transport
        if resolved_transport is None:
            raise ValueError("MountedLiveProvider.drive requires a transport")
        if stages is not None:
            active_stages = stages
        elif parse_hook is not None or acquisition_finalize_hook is not None:
            active_stages = build_live_stages(
                self.spec,
                service_id=self.service_id,
                base_url=self.base_url,
                zone=self.zone,
                parse_hook=parse_hook,
                acquisition_finalize_hook=acquisition_finalize_hook,
                annotation_schema=self.annotation_schema,
            )
        else:
            active_stages = self.stages
        resolved_store = StoreRoot(store) if store is not None else self.store_root
        return drive(
            ObservationRequest(
                self.provider_id,
                resolved_stations,
                resolved_products,
                RequestedWindow(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end)),
            ),
            active_stages,  # type: ignore[arg-type]
            provenance=ObservationProvenance(source=self.spec.name, provider_id=self.provider_id),
            transport=resolved_transport,
            cache=cache,
            store=resolved_store,
            receipts=receipts,
        )


@dataclass(frozen=True, slots=True)
class MountedBulkProvider:
    """Mounted synthetic BulkStore provider registered through scoped_plugin."""

    provider_id: ProviderId
    spec: SyntheticCatalogueSpec
    plugin: ProviderPlugin
    handle: _ProviderHandle
    catalogue_dir: Path
    cache_root: Path
    store_root: StoreRoot
    transport: Transport | None


@dataclass(frozen=True, slots=True)
class MountedCatalogueProvider:
    """Mounted synthetic CatalogueOnly provider registered through scoped_plugin."""

    provider_id: ProviderId
    spec: SyntheticCatalogueSpec
    plugin: ProviderPlugin
    handle: _ProviderHandle
    catalogue_dir: Path
    cache_root: Path


class SyntheticProviderFixture:
    """Per-test fixture controller mounting isolated synthetic providers via scoped_plugin."""

    def __init__(
        self,
        *,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        catalogue_cache: CatalogueTemplateCache,
        bulk_store_cache: BulkStoreTemplateCache,
        stack: ExitStack,
    ) -> None:
        self._tmp_path = tmp_path
        self._monkeypatch = monkeypatch
        self._catalogue_cache = catalogue_cache
        self._bulk_store_cache = bulk_store_cache
        self._stack = stack
        self._cache_root = tmp_path / "cache"
        self._cache_configured = False
        self._isolated_default_registration = False

    def _configure_cache_root(self) -> Path:
        if not self._cache_configured:
            self._monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(self._cache_root))
            self._cache_configured = True
        return self._cache_root

    def _isolate_builtins(self, isolate: bool) -> None:
        if isolate and not self._isolated_default_registration:
            self._monkeypatch.setattr(discovery, "_DEFAULT_PROVIDER_REGISTRATION_ENABLED", False)
            self._isolated_default_registration = True

    def bind_transport(self, transport: Transport) -> None:
        """Bind discovery.HttpClient and bulk.HttpClient to a scripted transport."""
        self._monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: transport)
        self._monkeypatch.setattr(bulk_module, "HttpClient", lambda *args, **kwargs: transport)

    def catalogue_dir(self, spec: SyntheticCatalogueSpec) -> Path:
        """Materialize a session-cached format-v4 catalogue copy inside tmp_path."""
        return self._catalogue_cache.materialize(spec, self._tmp_path / "catalogues" / spec.provider_id / "catalogue")

    def mount_live(
        self,
        spec: SyntheticCatalogueSpec | None = None,
        *,
        transport: Transport | None = None,
        stages: object | None = None,
        parse_hook: ParseHook | None = None,
        acquisition_finalize_hook: AcquisitionFinalizeHook | None = None,
        annotation_schema: AnnotationSchema | None = None,
        zone: str = "unknown",
        base_url: str = "https://example.test/observations",
        service_id: str | None = None,
        service_policies: tuple[PublisherServicePolicy, ...] | None = None,
        required_credentials: tuple[str, ...] = (),
        optional_credentials: tuple[str, ...] = (),
        credential_headers: tuple[CredentialHeaderBinding, ...] = (),
        credential_exchange: CredentialExchangeBinding | None = None,
        isolate: bool = True,
        lazy: bool = True,
        registry: ProviderRegistry | None = None,
    ) -> MountedLiveProvider:
        """Mount a synthetic LiveStages provider into the registry via scoped_plugin."""
        resolved_spec = spec if spec is not None else live_hydro_spec()
        cache_root = self._configure_cache_root()
        target_registry = _registry if registry is None else registry
        if registry is None:
            self._isolate_builtins(isolate)
        cat_dir = self.catalogue_dir(resolved_spec)
        resolved_stages = (
            stages
            if stages is not None
            else build_live_stages(
                resolved_spec,
                service_id=service_id,
                base_url=base_url,
                zone=zone,
                parse_hook=parse_hook,
                acquisition_finalize_hook=acquisition_finalize_hook,
                annotation_schema=annotation_schema,
            )
        )
        plugin = build_live_plugin(
            resolved_spec,
            cat_dir,
            stages=resolved_stages,
            service_id=service_id,
            service_policies=service_policies,
            required_credentials=required_credentials,
            optional_credentials=optional_credentials,
            credential_headers=credential_headers,
            credential_exchange=credential_exchange,
        )
        handle = self._stack.enter_context(scoped_plugin(target_registry, plugin, cache_root=cache_root, lazy=lazy))
        if transport is not None and registry is None:
            self.bind_transport(transport)
        return MountedLiveProvider(
            provider_id=ProviderId(resolved_spec.provider_id),
            spec=resolved_spec,
            plugin=plugin,
            handle=handle,
            catalogue_dir=cat_dir,
            cache_root=cache_root,
            store_root=StoreRoot(cache_root / resolved_spec.provider_id / "store"),
            stages=resolved_stages,
            transport=transport,
            service_id=service_id,
            base_url=base_url,
            zone=zone,
            annotation_schema=annotation_schema,
        )

    def mount_bulk(
        self,
        spec: SyntheticCatalogueSpec | None = None,
        *,
        rows: Sequence[SyntheticBulkRow] = (),
        precompile: bool = False,
        config: ProviderConfig | None = None,
        download: BulkDownload | None = None,
        compile: BulkCompile | None = None,
        transport: Transport | None = None,
        archive_url: str = "https://example.test/archive.bin",
        archive_bytes: bytes = b"synthetic-publisher-archive",
        source_vintage: date | None = date(2026, 1, 1),
        service_id: str | None = None,
        service_policies: tuple[PublisherServicePolicy, ...] | None = None,
        required_free_bytes: int = 1024,
        isolate: bool = True,
        lazy: bool = True,
        registry: ProviderRegistry | None = None,
    ) -> MountedBulkProvider:
        """Mount a synthetic BulkStore provider into the registry via scoped_plugin."""
        resolved_spec = spec if spec is not None else bulk_stage_spec()
        cache_root = self._configure_cache_root()
        target_registry = _registry if registry is None else registry
        if registry is None:
            self._isolate_builtins(isolate)
        cat_dir = self.catalogue_dir(resolved_spec)
        store_path = cache_root / resolved_spec.provider_id / "store"
        if precompile:
            self._bulk_store_cache.materialize(
                resolved_spec,
                rows,
                store_path,
                source_vintage=source_vintage,
                publisher_url=archive_url,
                publisher_bytes=archive_bytes,
            )
        plugin = build_bulk_plugin(
            resolved_spec,
            cat_dir,
            rows=rows,
            config=config,
            download=download,
            compile=compile,
            archive_url=archive_url,
            archive_bytes=archive_bytes,
            source_vintage=source_vintage,
            service_id=service_id,
            service_policies=service_policies,
            required_free_bytes=required_free_bytes,
        )
        handle = self._stack.enter_context(scoped_plugin(target_registry, plugin, cache_root=cache_root, lazy=lazy))
        if transport is not None and registry is None:
            self.bind_transport(transport)
        return MountedBulkProvider(
            provider_id=ProviderId(resolved_spec.provider_id),
            spec=resolved_spec,
            plugin=plugin,
            handle=handle,
            catalogue_dir=cat_dir,
            cache_root=cache_root,
            store_root=StoreRoot(store_path),
            transport=transport,
        )

    def mount_catalogue_only(
        self,
        spec: SyntheticCatalogueSpec | None = None,
        *,
        isolate: bool = True,
        lazy: bool = True,
        registry: ProviderRegistry | None = None,
    ) -> MountedCatalogueProvider:
        """Mount a synthetic CatalogueOnly provider into the registry via scoped_plugin."""
        resolved_spec = spec if spec is not None else catalogue_only_spec()
        cache_root = self._configure_cache_root()
        target_registry = _registry if registry is None else registry
        if registry is None:
            self._isolate_builtins(isolate)
        cat_dir = self.catalogue_dir(resolved_spec)
        plugin = ProviderPlugin(
            provider_id=resolved_spec.provider_id,
            countries=resolved_spec.countries,
            catalogue=cat_dir,
            observations=CatalogueOnly(),
        )
        handle = self._stack.enter_context(scoped_plugin(target_registry, plugin, cache_root=cache_root, lazy=lazy))
        return MountedCatalogueProvider(
            provider_id=ProviderId(resolved_spec.provider_id),
            spec=resolved_spec,
            plugin=plugin,
            handle=handle,
            catalogue_dir=cat_dir,
            cache_root=cache_root,
        )


@pytest.fixture(scope="session")
def synthetic_catalogue_cache(tmp_path_factory: pytest.TempPathFactory) -> CatalogueTemplateCache:
    """Provide a worker-isolated session cache of published v4 synthetic catalogues."""
    return CatalogueTemplateCache(tmp_path_factory.mktemp("synthetic-catalogues"))


@pytest.fixture(scope="session")
def synthetic_bulk_store_cache(tmp_path_factory: pytest.TempPathFactory) -> BulkStoreTemplateCache:
    """Provide a worker-isolated session cache of compiled synthetic bulk stores."""
    return BulkStoreTemplateCache(tmp_path_factory.mktemp("synthetic-bulk-stores"))


@pytest.fixture
def synthetic_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_catalogue_cache: CatalogueTemplateCache,
    synthetic_bulk_store_cache: BulkStoreTemplateCache,
) -> Generator[SyntheticProviderFixture]:
    """Pytest factory fixture for mounting isolated synthetic providers via scoped_plugin."""
    with ExitStack() as stack:
        yield SyntheticProviderFixture(
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            catalogue_cache=synthetic_catalogue_cache,
            bulk_store_cache=synthetic_bulk_store_cache,
            stack=stack,
        )


@pytest.fixture
def scripted_transport() -> type[ScriptedTransport]:
    """Expose ScriptedTransport as a pytest fixture for concise test signatures."""
    return ScriptedTransport
