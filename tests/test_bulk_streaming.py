"""Bulk download streaming, atomic publication safety, policy admission, and S3 rate-control exclusion."""

from __future__ import annotations

import math
import threading
from collections.abc import Callable
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

import pytest

import rivretrieve as rr
from rivretrieve._internal import bulk
from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.providers.ca_eccc.config import config as ca_config
from rivretrieve._internal.providers.registration import (
    BulkCompileRequest,
    BulkDownloadRequest,
    BulkStore,
    DownloadedBulkArtifact,
)
from rivretrieve._internal.quota import process_quota_coordinator
from rivretrieve._internal.registry import ProviderRegistry
from rivretrieve._internal.request_policy import (
    ConstraintBasis,
    OperatingRecommendation,
    PolicyViolationError,
    PublisherServicePolicy,
    RequestPolicy,
)
from rivretrieve._internal.store import StoreRoot, ValidatedStore
from rivretrieve._internal.transport import TransportFailure


def _bulk_service_policy(origin: str) -> PublisherServicePolicy:
    return PublisherServicePolicy(
        service_id="bulk.test",
        host_origins=(origin,),
        operations=("bulk_listing", "bulk_transfer"),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=0.0,
            max_in_flight=2,
            max_quota_wait_seconds=10.0,
            backoff_seconds=(0.01,),
            stream_chunk_bytes=64,
            reason="Test bulk policy.",
        ),
        max_in_flight_restriction=(
            3,
            ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
            "At most 3 concurrent transfers.",
            (),
        ),
    )


def test_bulk_download_streams_atomically_enforces_policy_before_disk_and_leaves_committed_store_intact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    payload = b"BULK-ARCHIVE-PAYLOAD-" * 40
    mode = "truncate"
    calls = 0

    class BulkHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal calls
            calls += 1
            if mode == "truncate":
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload[:50])
                self.close_connection = True
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), BulkHandler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        provider_id = "xx_bulk_stream"
        store_dir = tmp_path / "cache" / provider_id / "store"
        store_dir.mkdir(parents=True)
        existing_file = store_dir / "committed.marker"
        existing_file.write_bytes(b"valid-committed-store")
        seen_max_in_flight: list[int] = []
        compiled_payloads: list[bytes] = []
        compiled_marker = cast(ValidatedStore, object())

        def declared_download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
            seen_max_in_flight.append(request.max_in_flight)
            assert "bulk.test" in request.service_policies
            request.transfer(f"{origin}/archive.zip", request.destination)
            return (DownloadedBulkArtifact(request.destination, f"{origin}/archive.zip", request.today),)

        def declared_compile(request: BulkCompileRequest) -> ValidatedStore:
            compiled_payloads.append(request.publisher_artifact.read_bytes())
            return compiled_marker

        ops = BulkStore(config=ca_config, download=declared_download, compile=declared_compile)
        registry = ProviderRegistry()
        registry.register(
            provider_id,
            stub_packaged_catalogue_artifact(provider_id),
            bulk_config=ca_config,
            observation_store=StoreRoot(store_dir),
            bulk_operations=ops,
            service_policies=(_bulk_service_policy(origin),),
        )
        monkeypatch.setattr(bulk, "_ensure_default_providers_registered", lambda: None)
        monkeypatch.setattr(bulk, "_registry", registry)

        # 1) Policy violation must fail BEFORE disk probe or network call
        with pytest.raises(PolicyViolationError, match="max_in_flight"):
            bulk._download(
                provider_id,
                free_space_probe=lambda _: (_ for _ in ()).throw(AssertionError("disk probed before policy check")),
                client_factory=bulk.HttpClient,
                today=date(2026, 11, 28),
                policy=RequestPolicy(max_in_flight=5),
            )
        assert calls == 0
        assert existing_file.read_bytes() == b"valid-committed-store"

        # 2) Mid-stream truncation cleans temp artifacts and preserves committed store
        with pytest.raises(TransportFailure):
            bulk.download(provider_id, max_quota_wait=2.0)
        assert existing_file.read_bytes() == b"valid-committed-store"
        assert not list((tmp_path / "cache" / provider_id).glob("*.part-*"))

        # 3) Clean download succeeds atomically and passes max_in_flight & service_policies
        mode = "ok"
        calls = 0
        res = rr.download(provider_id, max_quota_wait=5.0)
        assert res is compiled_marker
        assert compiled_payloads == [payload]
        assert seen_max_in_flight == [2, 2]
        assert "bulk.test" in process_quota_coordinator()._services

        # 4) Default unbounded download (no max_quota_wait) and max_quota_wait=math.inf over finite env
        captured_limits: list[float | None] = []
        RealBudget = bulk.CumulativeWaitBudget

        def _capture_budget(*, limit_seconds: float | None = None, **kw: object):
            budget = RealBudget(limit_seconds=limit_seconds, **kw)  # type: ignore[arg-type]
            captured_limits.append(budget.limit_seconds)
            return budget

        monkeypatch.setattr(bulk, "CumulativeWaitBudget", _capture_budget)
        monkeypatch.setenv("RIVRETRIEVE_MAX_QUOTA_WAIT", "5")
        rr.download(provider_id, max_quota_wait=math.inf)
        assert captured_limits == [None]

        # With default unbounded policy and no env override, budget is also None
        monkeypatch.delenv("RIVRETRIEVE_MAX_QUOTA_WAIT", raising=False)
        registry_unbounded = ProviderRegistry()
        unbounded_pol = PublisherServicePolicy(
            service_id="bulk.test",
            host_origins=(origin,),
            operations=("bulk_listing", "bulk_transfer"),
            recommendations=OperatingRecommendation(minimum_interval_seconds=0.0, max_in_flight=2),
        )
        registry_unbounded.register(
            provider_id,
            stub_packaged_catalogue_artifact(provider_id),
            bulk_config=ca_config,
            observation_store=StoreRoot(store_dir),
            bulk_operations=ops,
            service_policies=(unbounded_pol,),
        )
        monkeypatch.setattr(bulk, "_registry", registry_unbounded)
        captured_limits.clear()
        rr.download(provider_id)
        assert captured_limits == [None]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_bulk_download_s3_destination_stays_outside_publisher_rate_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    from contextlib import contextmanager
    from types import SimpleNamespace

    import rivretrieve._internal.store.remote as remote_mod
    from rivretrieve._internal.quota import clear_process_quota_coordinator
    from rivretrieve._internal.store.remote import RemoteStoreRoot, S3StoreConfig

    clear_process_quota_coordinator()
    payload = b"S3-BOUND-PUBLISHER-BYTES"

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        provider_id = "xx_bulk_s3"
        remote_root = RemoteStoreRoot(
            "user-owned-bucket",
            "prefix/xx_bulk_s3/store",
            config=S3StoreConfig(
                bucket="user-owned-bucket",
                prefix="prefix/xx_bulk_s3/store",
                endpoint_url="https://user-owned-s3.example",
                region="fsn1",
                access_key_id="s3-key",
                secret_access_key="s3-secret",
            ),
        )
        ws = tmp_path / "remote_ws"
        ws.mkdir()

        class _FakeRemoteTx:
            workspace = ws

        @contextmanager
        def _fake_remote_tx(_root):
            yield _FakeRemoteTx()

        compiled_marker = cast(ValidatedStore, object())

        def declared_download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
            request.transfer(f"{origin}/archive.zip", request.destination)
            return (DownloadedBulkArtifact(request.destination, f"{origin}/archive.zip", request.today),)

        ops = BulkStore(config=ca_config, download=declared_download, compile=lambda req: compiled_marker)
        registry = ProviderRegistry()
        registry.register(
            provider_id,
            stub_packaged_catalogue_artifact(provider_id),
            bulk_config=ca_config,
            observation_store=remote_root,
            bulk_operations=ops,
            service_policies=(_bulk_service_policy(origin),),
        )
        monkeypatch.setattr(bulk, "_ensure_default_providers_registered", lambda: None)
        monkeypatch.setattr(bulk, "_registry", registry)
        monkeypatch.setattr(remote_mod, "remote_store_transaction", _fake_remote_tx)
        monkeypatch.setattr(
            remote_mod,
            "inspect_remote_lifecycle",
            lambda _root: SimpleNamespace(committed_path=None),
        )

        res = bulk.download(provider_id, max_quota_wait=5.0)
        assert res is compiled_marker
        assert set(process_quota_coordinator()._services.keys()) == {"bulk.test"}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
