"""bulk dispatch : RegisteredBulkDeclaration × EngineInputs → ValidatedStore."""

from __future__ import annotations

from datetime import date
from typing import cast

from rivretrieve._internal import bulk
from rivretrieve._internal.providers.registration import (
    BulkCompileRequest,
    BulkDownloadRequest,
    DownloadedBulkArtifact,
)
from rivretrieve._internal.store import ValidatedStore
from tests._synthetic import SyntheticProviderFixture, bulk_stage_spec


def test_registered_bulk_declaration_drives_download_without_central_id_wiring(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    provider_id = "xx_bulk"
    compiled = cast(ValidatedStore, object())
    calls: list[str] = []

    def declared_download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
        calls.append("download")
        request.transfer("https://publisher.example/archive", request.destination)
        return (DownloadedBulkArtifact(request.destination, "https://publisher.example/archive", request.today),)

    def declared_compile(request: BulkCompileRequest) -> ValidatedStore:
        calls.append("compile")
        assert request.publisher_artifact.read_bytes() == b"publisher"
        assert request.destination == mounted.store_root
        return compiled

    mounted = synthetic_provider.mount_bulk(
        bulk_stage_spec(provider_id),
        download=declared_download,
        compile=declared_compile,
    )

    class FakeClient:
        def send(self, request):
            assert request.url == "https://publisher.example/archive"
            return type("Response", (), {"status_code": 200, "content": b"publisher"})()

    result = bulk._download(
        provider_id,
        free_space_probe=lambda path: 10_000_000_000,
        client_factory=FakeClient,
        today=date(2026, 8, 19),
    )

    assert result is compiled
    assert calls == ["download", "compile"]
