from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from rivretrieve._internal import bulk
from tests._synthetic import SyntheticProviderFixture, bulk_stage_spec, catalogue_only_spec


def test_insufficient_space_refuses_before_http_client_or_cache_creation(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_bulk(bulk_stage_spec("zz_bulk_space"), required_free_bytes=1000)
    client_created = False

    def client_factory():
        nonlocal client_created
        client_created = True
        raise AssertionError("HTTP client must not be created")

    with pytest.raises(bulk.InsufficientDiskSpaceError) as exc_info:
        bulk._download(
            "zz_bulk_space",
            free_space_probe=lambda path: 999,
            client_factory=client_factory,
            today=date(2026, 1, 1),
        )

    assert exc_info.value.required_bytes == 1000
    assert exc_info.value.available_bytes == 999
    assert "1000 bytes" in str(exc_info.value)
    assert "999 bytes" in str(exc_info.value)
    assert client_created is False
    assert not mounted.cache_root.exists()


def test_download_refuses_non_bulk_provider(synthetic_provider: SyntheticProviderFixture) -> None:
    synthetic_provider.mount_catalogue_only(catalogue_only_spec("zz_non_bulk"))
    with pytest.raises(bulk.BulkOperationsUnavailableError, match="only for bulk providers"):
        bulk.download("zz_non_bulk")


def test_clear_cache_is_idempotent_and_confined_to_store(synthetic_provider: SyntheticProviderFixture) -> None:
    mounted = synthetic_provider.mount_bulk(bulk_stage_spec("zz_bulk_clear"))
    store = Path(mounted.store_root)
    store.mkdir(parents=True)
    (store / "partition.parquet").write_bytes(b"1234")
    neighbour = store.parent / "publisher.zip"
    neighbour.write_bytes(b"publisher")

    first = bulk.clear_cache("zz_bulk_clear")
    second = bulk.clear_cache("zz_bulk_clear")

    assert first.existed is True
    assert first.bytes_freed == 4
    assert second.existed is False
    assert neighbour.read_bytes() == b"publisher"


def test_clear_cache_removes_exact_pending_namespace_without_following_symlinks(
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_bulk(bulk_stage_spec("zz_bulk_pending"))
    store = Path(mounted.store_root)
    store.mkdir(parents=True)
    (store / "partition.parquet").write_bytes(b"1234")
    base = store.parent / "publisher-artifact.download"
    base.write_bytes(b"abc")
    monthly = store.parent / "publisher-artifact.download-codz_2022_01.zip"
    monthly.write_bytes(b"12345")
    outside = tmp_path / "outside.zip"
    outside.write_bytes(b"outside")
    link = store.parent / "publisher-artifact.download-codz_2022_02.zip"
    link.symlink_to(outside)
    unrelated = store.parent / "publisher.zip"
    unrelated.write_bytes(b"neighbour")
    expected_bytes = 4 + 3 + 5 + link.lstat().st_size

    result = bulk.clear_cache("zz_bulk_pending")

    assert result.existed is True
    assert result.bytes_freed == expected_bytes
    assert result.removed_paths == (store, base, monthly, link)
    assert outside.read_bytes() == b"outside"
    assert unrelated.read_bytes() == b"neighbour"
    assert not store.exists()
    assert not base.exists()
    assert not monthly.exists()
    assert not link.exists() and not link.is_symlink()


def test_clear_cache_refuses_unexpected_directory_before_deleting_any_evidence(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_bulk(bulk_stage_spec("zz_bulk_dir"))
    store = Path(mounted.store_root)
    store.mkdir(parents=True)
    sentinel = store / "previous.parquet"
    sentinel.write_bytes(b"prior")
    pending = store.parent / "publisher-artifact.download-codz_2022_01.zip"
    pending.write_bytes(b"artifact")
    unexpected = store.parent / "publisher-artifact.download-codz_2022_02.zip"
    unexpected.mkdir()

    with pytest.raises(bulk.BulkArtifactCleanupRefusedError, match="unexpected directory"):
        bulk.clear_cache("zz_bulk_dir")

    assert sentinel.read_bytes() == b"prior"
    assert pending.read_bytes() == b"artifact"
    assert unexpected.is_dir()


def test_clear_cache_refuses_symlinked_pending_namespace_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    evidence = outside / "publisher-artifact.download"
    evidence.write_bytes(b"external")
    provider_root = tmp_path / "zz_bulk_symlink"
    provider_root.symlink_to(outside, target_is_directory=True)
    store = provider_root / "store"
    monkeypatch.setattr(
        bulk,
        "_cache_registration",
        lambda provider: ("zz_bulk_symlink", store),
    )

    with pytest.raises(bulk.BulkArtifactCleanupRefusedError, match="symlinked pending-download namespace"):
        bulk.clear_cache("zz_bulk_symlink")

    assert evidence.read_bytes() == b"external"
    assert provider_root.is_symlink()
