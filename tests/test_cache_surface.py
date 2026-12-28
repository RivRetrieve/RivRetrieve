"""cache location and consent : PublicCacheInputs → ResolvedStoreEffects."""

from dataclasses import replace
from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.engine import (
    CacheConfig,
    Instant,
    ObservationStoreConfig,
    ProductConfig,
    ProviderConfig,
    SourceCoordinates,
    Unit,
    ZoneValue,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers import plugin as plugin_module
from rivretrieve._internal.providers import registration
from rivretrieve._internal.providers.registration import (
    BulkStore,
    ProviderDeclaration,
    register_lazy_manifest,
    register_manifest,
)
from rivretrieve._internal.registry import ProviderRegistry, _registry
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.store.lifecycle import StoreLifecycleError
from rivretrieve._internal.store.reader import StoreReader
from rivretrieve._internal.store.remote import RemoteStoreRoot
from tests._synthetic import (
    SyntheticProviderFixture,
    build_bulk_plugin,
    bulk_stage_spec,
    compile_synthetic_store,
    default_bulk_stage_rows,
    live_hydro_spec,
)


def test_dotenv_relocates_live_and_compiled_store_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_live"))
    bulk = synthetic_provider.mount_bulk(bulk_stage_spec("zz_bulk"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RIVRETRIEVE_CACHE_DIR", raising=False)
    cache = tmp_path / "held"
    (tmp_path / ".env").write_text(f"RIVRETRIEVE_CACHE_DIR={cache}\n")
    for provider in (str(live.provider_id), str(bulk.provider_id)):
        status = rr.cache_status(provider)
        assert status.store == cache / provider / "store"
        assert not status.exists
    assert not cache.exists()


def test_environment_overrides_dotenv_and_can_change_after_registration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    bulk = synthetic_provider.mount_bulk(bulk_stage_spec("zz_bulk"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("RIVRETRIEVE_CACHE_DIR=from-file\n")
    rr.providers()
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "first"))
    assert rr.cache_status(str(bulk.provider_id)).store == tmp_path / "first" / str(bulk.provider_id) / "store"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "second"))
    assert rr.cache_status(str(bulk.provider_id)).store == tmp_path / "second" / str(bulk.provider_id) / "store"


def test_explicit_registered_store_remains_default_without_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RIVRETRIEVE_CACHE_DIR", raising=False)
    registered = StoreRoot(tmp_path / "registered" / "store")
    assert discovery._resolve_store_root("zz_bulk", registered) == registered


def test_clear_live_cache_removes_only_provider_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_live"))
    provider_id = str(live.provider_id)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path))
    store = tmp_path / provider_id / "store"
    store.mkdir(parents=True)
    (store / "manifest.json").write_bytes(b"incompatible cache deliberately awaiting clear")
    sibling = store.parent / "user-notes.txt"
    sibling.write_text("keep")
    result = rr.clear_cache(provider_id)
    assert result.removed_paths == (store,)
    assert result.bytes_freed == len(b"incompatible cache deliberately awaiting clear")
    assert sibling.read_text() == "keep"
    assert not rr.cache_status(provider_id).exists


def test_refresh_bulk_refuses_before_store_or_transport(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    bulk = synthetic_provider.mount_bulk(bulk_stage_spec("zz_bulk"))
    cache_dir = tmp_path / "fresh_cache"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_dir))
    selection = rr.find(
        provider=str(bulk.provider_id),
        station="B1",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    with pytest.raises(FatalContractError, match=r'rivretrieve.download\("zz_bulk"\)'):
        rr.fetch(selection, start="2020-01-01", end="2020-01-02", cache="refresh")
    assert not cache_dir.exists()


@pytest.mark.parametrize("mode", (True, None, "automatic", [], 1))
def test_invalid_cache_mode_is_refused_before_retrieval(
    mode: object,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_live"))
    selection = rr.find(provider=str(live.provider_id), station="S1")
    with pytest.raises(ValueError, match="cache must be"):
        rr.fetch(selection, start="2020-01-01", cache=mode)  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]


def test_multi_provider_refresh_refuses_before_live_provider_transfer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_live"))
    bulk = synthetic_provider.mount_bulk(bulk_stage_spec("zz_bulk"))
    cache_dir = tmp_path / "fresh_cache"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_dir))
    selection = rr.find(
        provider=(str(live.provider_id), str(bulk.provider_id)),
        station=("S1", "B1"),
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )

    def no_transport(*args: object) -> None:
        pytest.fail("bulk refresh must be refused before constructing a live transport")

    monkeypatch.setattr(discovery, "_credentialed_transport", no_transport)
    with pytest.raises(FatalContractError, match=r'rivretrieve.download\("zz_bulk"\)'):
        rr.fetch_by_provider(selection, start="2020-01-01", end="2020-01-02", cache="refresh")
    assert not cache_dir.exists()


def test_clear_recovers_interrupted_accumulated_publication(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_live"))
    provider_id = str(live.provider_id)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path))
    provider = tmp_path / provider_id
    backup = provider / ".store.backup-interrupted"
    backup.mkdir(parents=True)
    (backup / "manifest.json").write_bytes(b"held")
    pending = provider / ".store.pending-interrupted"
    pending.mkdir()
    (pending / "manifest.json").write_bytes(b"candidate")
    unrelated = provider / "notes"
    unrelated.write_bytes(b"keep")
    result = rr.clear_cache(provider_id)
    assert set(result.removed_paths) == {backup, pending}
    assert result.bytes_freed == len(b"heldcandidate")
    assert unrelated.read_bytes() == b"keep"
    assert not rr.cache_status(provider_id).exists


def test_resolve_store_root_canonicalises_registered_paths_and_keeps_remote_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RIVRETRIEVE_CACHE_DIR", raising=False)
    real_cache = (tmp_path / "real_cache").resolve()
    real_cache.mkdir()
    cache_link = tmp_path / "cache_link"
    cache_link.symlink_to(real_cache, target_is_directory=True)

    linked_registered = StoreRoot(cache_link / "zz_bulk" / "store")
    expected = StoreRoot(real_cache / "zz_bulk" / "store")
    assert discovery._resolve_store_root("zz_bulk", linked_registered) == expected

    relative_registered = StoreRoot(Path("real_cache/zz_bulk/store"))
    assert discovery._resolve_store_root("zz_bulk", relative_registered) == expected

    remote = StoreRoot(RemoteStoreRoot("bucket", "prefix/zz_bulk/store"))
    assert discovery._resolve_store_root("zz_bulk", remote) is remote


def test_register_manifests_resolve_cache_root_without_following_managed_entries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stub_packaged_catalogue_artifact,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    real_cache = (tmp_path / "real_cache").resolve()
    real_cache.mkdir()
    cache_link = tmp_path / "cache_link"
    cache_link.symlink_to(real_cache, target_is_directory=True)
    spec = bulk_stage_spec("zz_bulk")
    cat_dir = synthetic_provider.catalogue_dir(spec)
    plugin = build_bulk_plugin(spec, cat_dir)
    expected = StoreRoot(real_cache / "zz_bulk" / "store")

    bulk_decl = ProviderDeclaration(
        catalogue=plugin.catalogue,
        observations=plugin.observations,
        service_policies=plugin.service_policies,
    )
    assert isinstance(bulk_decl.observations, BulkStore)

    lazy_reg = ProviderRegistry()
    register_lazy_manifest(lazy_reg, ("zz_bulk",), declaration_loader=lambda _: bulk_decl, cache_root=cache_link)
    assert lazy_reg.get("zz_bulk")._store_root == expected

    eager_reg = ProviderRegistry()
    register_manifest(
        eager_reg,
        ("zz_bulk",),
        declaration_loader=lambda _: bulk_decl,
        artifact_loader=lambda _: stub_packaged_catalogue_artifact("zz_bulk"),
        cache_root=cache_link,
    )
    assert eager_reg.get("zz_bulk")._store_root == expected

    monkeypatch.setattr(registration, "user_cache_dir", lambda *args, **kwargs: str(cache_link))
    default_lazy = ProviderRegistry()
    register_lazy_manifest(default_lazy, ("zz_bulk",), declaration_loader=lambda _: bulk_decl)
    assert default_lazy.get("zz_bulk")._store_root == expected

    default_eager = ProviderRegistry()
    register_manifest(
        default_eager,
        ("zz_bulk",),
        declaration_loader=lambda _: replace(bulk_decl),
        artifact_loader=lambda _: stub_packaged_catalogue_artifact("zz_bulk"),
    )
    assert default_eager.get("zz_bulk")._store_root == expected


def test_cache_status_recover_and_clear_under_symlinked_default_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    real_cache = (tmp_path / "real_cache").resolve()
    real_cache.mkdir()
    cache_link = tmp_path / "cache_link"
    cache_link.symlink_to(real_cache, target_is_directory=True)

    spec = bulk_stage_spec("zz_bulk")
    provider = spec.provider_id
    canonical_store = real_cache / provider / "store"
    canonical_store.parent.mkdir(parents=True, exist_ok=True)
    compile_synthetic_store(StoreRoot(canonical_store), spec, default_bulk_stage_rows())

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RIVRETRIEVE_CACHE_DIR", raising=False)
    monkeypatch.setattr(registration, "user_cache_dir", lambda *args, **kwargs: str(cache_link))
    monkeypatch.setattr(plugin_module, "user_cache_dir", lambda *args, **kwargs: str(cache_link))
    monkeypatch.setattr(discovery, "user_cache_dir", lambda *args, **kwargs: str(cache_link))
    monkeypatch.setattr(discovery, "_DEFAULT_PROVIDER_REGISTRATION_ENABLED", False)

    cat_dir = synthetic_provider.catalogue_dir(spec)
    plugin = build_bulk_plugin(spec, cat_dir, rows=default_bulk_stage_rows())
    plugin_module.register_plugin(_registry, plugin, lazy=True)

    status = rr.cache_status(provider)
    assert status.store == canonical_store
    assert status.committed_path == canonical_store

    tx_new = canonical_store.parent / ".store.transaction.new"
    tx_new.write_text('{"id": "0123456789abcdef0123456789abcdef", "phase": "preparing"}', encoding="utf-8")
    recovery = rr.recover_cache(provider)
    assert recovery.path == canonical_store
    assert recovery.status.store == canonical_store
    assert recovery.status.committed_path == canonical_store
    assert str(tx_new) in recovery.actions[0]
    assert str(cache_link) not in " ".join(recovery.actions)

    pending = canonical_store.parent / "publisher-artifact.download"
    pending_payload = b"x" * 123
    pending.write_bytes(pending_payload)
    expected_store_bytes = sum(p.lstat().st_size for p in canonical_store.rglob("*") if p.is_file() or p.is_symlink())
    cleared = rr.clear_cache(provider)
    assert cleared.path == canonical_store
    assert canonical_store in cleared.removed_paths
    assert pending in cleared.removed_paths
    assert cleared.bytes_freed == expected_store_bytes + len(pending_payload)


def test_symlink_safety_invariants_for_provider_and_terminal_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stub_packaged_catalogue_artifact,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    bulk = synthetic_provider.mount_bulk(bulk_stage_spec("zz_bulk"))
    provider_id = str(bulk.provider_id)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RIVRETRIEVE_CACHE_DIR", raising=False)

    outside = tmp_path / "outside"
    outside.mkdir()
    outside_marker = outside / "keep.txt"
    outside_marker.write_text("preserved", encoding="utf-8")

    cache_root = (tmp_path / "cache_with_linked_provider").resolve()
    cache_root.mkdir()
    linked_provider = cache_root / provider_id
    linked_provider.symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_root))

    with pytest.raises(FatalContractError, match="symlink"):
        discovery._resolve_store_root(provider_id, None)
    with pytest.raises(FatalContractError, match="symlink"):
        discovery._resolve_store_root(provider_id, StoreRoot(linked_provider / "store"))
    with pytest.raises(FatalContractError, match="symlink"):
        rr.cache_status(provider_id)
    with pytest.raises(FatalContractError, match="symlink"):
        rr.clear_cache(provider_id)
    with pytest.raises(FatalContractError, match="symlink"):
        rr.recover_cache(provider_id)
    selection = rr.find(provider=provider_id, station="B1", quantity="discharge", frequency="P1D", statistic="mean")
    with pytest.raises(FatalContractError, match="symlink"):
        rr.fetch(selection, start="2020-01-01", end="2020-01-02")
    assert outside_marker.read_text(encoding="utf-8") == "preserved"

    cache_root_2 = (tmp_path / "cache_with_linked_store").resolve()
    provider_dir = cache_root_2 / provider_id
    provider_dir.mkdir(parents=True)
    store_link = provider_dir / "store"
    store_link.symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_root_2))

    assert discovery._resolve_store_root(provider_id, None) == StoreRoot(store_link)
    with pytest.raises(StoreLifecycleError, match="symlink"):
        rr.cache_status(provider_id)
    with pytest.raises(StoreLifecycleError, match="symlink"):
        StoreReader().status(StoreRoot(store_link), ProviderId(provider_id))
    with pytest.raises(StoreLifecycleError, match="symlink"):
        rr.fetch(selection, start="2020-01-01", end="2020-01-02")

    cleared = rr.clear_cache(provider_id)
    assert cleared.removed_paths == (store_link,)
    assert not store_link.is_symlink()
    assert outside_marker.read_text(encoding="utf-8") == "preserved"

    config = ProviderConfig(
        zone=ZoneValue("unknown"),
        products={ProductId("discharge"): ProductConfig(SourceCoordinates({}), Unit.M3_S, Instant())},
        cache=CacheConfig(ObservationStoreConfig(format_version=12)),
    )
    handle = _registry.register(
        "fixture_bulk",
        stub_packaged_catalogue_artifact("fixture_bulk"),
        bulk_config=config,
        observation_store=StoreRoot(linked_provider / "store"),
    )
    with pytest.raises(StoreLifecycleError, match="symlink"):
        handle.observations(
            stations=("B1",),
            products=("discharge",),
            start="2020-01-01",
            end="2020-01-02",
        )
