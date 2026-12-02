"""Pooled connections, quota-aware transport, auth-refresh accounting, and streaming bulk transfers."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from rivretrieve._internal.authentication import (
    AuthenticationFailureReason,
    CredentialExchangeError,
    CredentialExchangeTransport,
    ExchangeSpec,
    ExchangeTokenCache,
)
from rivretrieve._internal.quota import CumulativeWaitBudget, ProcessQuotaCoordinator
from rivretrieve._internal.request_policy import (
    AuthTier,
    ConstraintBasis,
    OperatingRecommendation,
    PublisherServicePolicy,
    QuotaAccountingKind,
    QuotaDimension,
    QuotaRule,
    resolve_service_policy,
)
from rivretrieve._internal.transport import (
    AuthenticatedTransport,
    CredentialHeader,
    HttpClient,
    HttpMethod,
    SenderResponse,
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
)


class _Clock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def utcnow(self) -> datetime:
        return datetime(2026, 11, 28, 12, 0, tzinfo=UTC) + timedelta(seconds=self.now)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _quota_policy(
    *,
    max_attempts: int = 3,
    period_seconds: float = 30.0,
    max_quota_wait_seconds: float = 10.0,
    minimum_interval_seconds: float = 0.0,
) -> Any:
    decl = PublisherServicePolicy(
        service_id="transport.test",
        host_origins=("https://example.test",),
        operations=("observations",),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=minimum_interval_seconds,
            max_in_flight=2,
            max_quota_wait_seconds=max_quota_wait_seconds,
            reason="Test transport policy.",
        ),
        quotas=(
            QuotaRule(
                rule_id="acct_quota",
                dimension=QuotaDimension.ACCOUNT,
                max_attempts=max_attempts,
                period_seconds=period_seconds,
                accounting=QuotaAccountingKind.ROLLING_WINDOW,
                basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
                reason=f"{max_attempts} requests per {period_seconds:g}s.",
                auth_tier=AuthTier.KEYED,
            ),
        ),
    )
    return resolve_service_policy(decl, provider_ids=("test",), auth_tier=AuthTier.KEYED)


def test_http_client_reuses_persistent_tcp_connections_on_loopback() -> None:
    connections = 0
    lock = threading.Lock()

    class KeepAliveHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self) -> None:
            nonlocal connections
            super().setup()
            with lock:
                connections += 1

        def do_GET(self) -> None:
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), KeepAliveHandler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        clock = _Clock()
        policy = resolve_service_policy(
            PublisherServicePolicy(
                service_id="loopback.keepalive",
                host_origins=(origin,),
                operations=("observations",),
                recommendations=OperatingRecommendation(minimum_interval_seconds=0.0, max_in_flight=2),
            ),
            provider_ids=("loopback",),
        )
        coord = ProcessQuotaCoordinator(clock=clock)
        budget = CumulativeWaitBudget(limit_seconds=10.0, clock=clock)
        with HttpClient(
            clock=clock, sleeper=clock.sleep, service_policy=policy, coordinator=coord, wait_budget=budget
        ) as client:
            for i in range(4):
                resp = client.send(TransportRequest(HttpMethod.GET, f"{origin}/{i}"))
                assert resp.status_code == 200
        assert connections == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_http_client_tracks_429_wait_exceeded_and_preserves_403_status() -> None:
    clock = _Clock()
    coord = ProcessQuotaCoordinator(clock=clock)
    policy = _quota_policy(max_attempts=10, period_seconds=60.0, max_quota_wait_seconds=15.0)
    budget = CumulativeWaitBudget(limit_seconds=15.0, clock=clock)

    actions = iter(
        [
            SenderResponse(b"forbidden", 403, "application/json", rate_limit_headers={}),
            SenderResponse(b"slow down", 429, "text/plain", retry_after="40", rate_limit_headers={}),
        ]
    )
    client = HttpClient(
        sender=lambda req, timeout: next(actions),
        clock=clock,
        sleeper=clock.sleep,
        service_policy=policy,
        coordinator=coord,
        wait_budget=budget,
        account_key="k1",
    )

    # HTTP 403 returns normally (source-layer / caller issue interpretation, never blind quota classification)
    r403 = client.send(TransportRequest(HttpMethod.GET, "https://example.test/data"))
    assert r403.status_code == 403

    # HTTP 429 with Retry-After=40 exceeds max_quota_wait=15s -> raises QUOTA_WAIT_EXCEEDED with diagnostics
    with pytest.raises(TransportFailure) as exc:
        client.send(TransportRequest(HttpMethod.GET, "https://example.test/data"))
    assert exc.value.reason is TransportFailureReason.QUOTA_WAIT_EXCEEDED
    assert exc.value.status_code == 429
    assert exc.value.quota_diagnostics is not None
    assert exc.value.quota_diagnostics.remaining_wait_seconds == pytest.approx(15.0)
    assert clock.sleeps == []


def test_token_refresh_counts_against_shared_quota_and_never_resets_it() -> None:
    clock = _Clock()
    coord = ProcessQuotaCoordinator(clock=clock)
    # Only 2 total attempts per 60s allowed (shared across OAuth token exchanges + data calls!)
    policy = _quota_policy(max_attempts=2, period_seconds=60.0, max_quota_wait_seconds=0.0)
    calls: list[str] = []
    tokens = iter(["tok-1", "tok-2"])

    def sender(req: Any, timeout: float) -> SenderResponse:
        calls.append(req.url)
        if req.url.endswith("/oauth"):
            return SenderResponse(
                f'{{"items": {{"tokenautenticacao": "{next(tokens)}"}}}}'.encode(),
                200,
                "application/json",
            )
        return SenderResponse(b"ok", 200, "text/plain")

    spec = ExchangeSpec(
        exchange_url="https://example.test/oauth",
        token_json_path=("items", "tokenautenticacao"),
        output_scheme="Bearer",
        lifetime_seconds=30.0,
        refresh_after_seconds=5.0,
        allowed_data_origin="https://example.test",
    )
    budget = CumulativeWaitBudget(limit_seconds=0.0, clock=clock)
    client = HttpClient(
        sender=sender,
        clock=clock,
        sleeper=clock.sleep,
        service_policy=policy,
        coordinator=coord,
        wait_budget=budget,
        account_key="secret-pair",
    )
    cache = ExchangeTokenCache()
    auth_transport = CredentialExchangeTransport(
        client,
        (CredentialHeader("Identificador", "SENTINEL-IDENT", ("https://example.test",)),),
        spec,
        clock,
        cache,
    )

    # Call 1 triggers OAuth exchange (attempt 1) + data GET (attempt 2) -> succeeds, 2/2 quota consumed!
    resp = auth_transport.send(TransportRequest(HttpMethod.GET, "https://example.test/data"))
    assert resp.content == b"ok"
    assert len(calls) == 2

    # Advance past token refresh_after (6s < 60s quota window); next send tries OAuth refresh -> hits quota limit!
    clock.advance(6.0)
    with pytest.raises(CredentialExchangeError) as exc:
        auth_transport.send(TransportRequest(HttpMethod.GET, "https://example.test/data"))
    assert exc.value.reason is AuthenticationFailureReason.EXCHANGE_SEND_FAILED
    assert exc.value.transport_reason is TransportFailureReason.QUOTA_WAIT_EXCEEDED
    assert exc.value.quota_diagnostics is not None
    assert "secret-pair" not in str(exc.value.quota_diagnostics)


def test_stream_to_file_atomic_replace_and_truncation_cleanup(tmp_path: Path) -> None:
    calls = 0

    class StreamingHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal calls
            calls += 1
            if self.path == "/fail":
                self.send_response(500)
                self.send_header("Content-Length", "4")
                self.end_headers()
                self.wfile.write(b"oops")
                return
            payload = b"0123456789ABCDEF" * 64
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if calls == 1:
                self.wfile.write(payload[:100])
                self.close_connection = True
                return
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), StreamingHandler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        clock = _Clock()
        policy = resolve_service_policy(
            PublisherServicePolicy(
                service_id="bulk.stream",
                host_origins=(origin,),
                operations=("bulk_transfer",),
                recommendations=OperatingRecommendation(
                    minimum_interval_seconds=0.0,
                    max_in_flight=1,
                    backoff_seconds=(0.01, 0.01),
                    stream_chunk_bytes=64,
                ),
            ),
            provider_ids=("bulk_test",),
        )
        coord = ProcessQuotaCoordinator(clock=clock)
        budget = CumulativeWaitBudget(limit_seconds=10.0, clock=clock)
        dest = tmp_path / "artifact.bin"
        dest.write_bytes(b"existing-valid-data")

        with HttpClient(
            clock=clock, sleeper=clock.sleep, service_policy=policy, coordinator=coord, wait_budget=budget
        ) as client:
            # 1) Failing download must NOT clobber existing file or leave temp files
            with pytest.raises(TransportFailure):
                client.stream_to_file(TransportRequest(HttpMethod.GET, f"{origin}/fail"), dest)
            assert dest.read_bytes() == b"existing-valid-data"
            assert set(tmp_path.iterdir()) == {dest}

            # 2) First attempt truncates (IncompleteRead), retries and atomically replaces destination
            calls = 0
            resp = client.stream_to_file(TransportRequest(HttpMethod.GET, f"{origin}/good"), dest)
            assert resp.status_code == 200
            assert resp.content == b""
            assert resp.attempts == 2
            assert dest.read_bytes() == b"0123456789ABCDEF" * 64
            assert set(tmp_path.iterdir()) == {dest}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_pregranted_lease_handoff_gzip_stream_auth_stream_and_close_transport(tmp_path: Path) -> None:
    import gzip

    from rivretrieve._internal.quota import take_pregranted_lease, use_pregranted_lease
    from rivretrieve._internal.transport import close_transport

    clock = _Clock()
    coord = ProcessQuotaCoordinator(clock=clock)
    policy = _quota_policy(max_attempts=1, period_seconds=30.0, max_quota_wait_seconds=1.0)
    budget = CumulativeWaitBudget(limit_seconds=1.0, clock=clock)
    sent: list[str] = []

    def sender(req: Any, timeout: float) -> SenderResponse:
        sent.append(req.url)
        return SenderResponse(b"ok", 200, "text/plain")

    # 1) Pre-granted lease consumed on attempt 1 so max_attempts=1 allows 1 request, not blocked as 2nd!
    grant = coord.acquire(policy, budget=budget, account_key="acct-z", sleeper=clock.sleep)
    with HttpClient(
        sender=sender,
        clock=clock,
        sleeper=clock.sleep,
        service_policy=policy,
        coordinator=coord,
        wait_budget=budget,
        account_key="acct-z",
    ) as client:
        with use_pregranted_lease(grant) as holder:
            resp = client.send(TransportRequest(HttpMethod.GET, "https://example.test/one"))
            assert resp.content == b"ok"
            assert holder.consumed is True
        assert take_pregranted_lease(policy.service_id) is None

        # Next request hits the 1/30s quota cleanly (would fail immediately if previous consumed 2)
        with pytest.raises(TransportFailure) as exc:
            client.send(TransportRequest(HttpMethod.GET, "https://example.test/two"))
        assert exc.value.reason is TransportFailureReason.QUOTA_WAIT_EXCEEDED

    # 2) Gzip compressed stream with Content-Length < decompressed length succeeds!
    raw_body = b"rivretrieve-compressed-payload-" * 30
    gz_body = gzip.compress(raw_body)
    assert len(gz_body) < len(raw_body)

    class GzipHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(gz_body)))
            self.end_headers()
            self.wfile.write(gz_body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), GzipHandler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        gz_dest = tmp_path / "gz.bin"
        client2 = HttpClient()
        resp = client2.stream_to_file(TransportRequest(HttpMethod.GET, f"{origin}/gz"), gz_dest)
        assert resp.status_code == 200
        assert gz_dest.read_bytes() == raw_body
        auth = AuthenticatedTransport(client2, (CredentialHeader("X-Key", "SECRET-KEY-XYZ", (origin,)),))
        # Ordinary header containing secret credential value is refused as terminal sender failure
        with pytest.raises(TransportFailure) as err_secret:
            auth.stream_to_file(
                TransportRequest(HttpMethod.GET, f"{origin}/gz", headers={"Accept": "SECRET-KEY-XYZ"}),
                tmp_path / "bad.bin",
            )
        assert err_secret.value.reason is TransportFailureReason.TERMINAL_SENDER_FAILURE
        # Duplicate credential header name collision is refused with ValueError
        auth_collision = AuthenticatedTransport(client2, (CredentialHeader("Accept", "application/json", (origin,)),))
        with pytest.raises(ValueError, match="credential header"):
            auth_collision.stream_to_file(
                TransportRequest(HttpMethod.GET, f"{origin}/gz", headers={"Accept": "text/plain"}),
                tmp_path / "bad.bin",
            )
        # Safe credentialed stream + close_transport closes underlying HttpClient
        dest_auth = tmp_path / "auth.bin"
        resp_auth = auth.stream_to_file(TransportRequest(HttpMethod.GET, f"{origin}/gz"), dest_auth)
        assert resp_auth.applied_credential_header_names == ("X-Key",)
        close_transport(auth)
        assert client2._closed is True
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_http_client_closed_session_refusal_interruptible_backoff_and_chunked_retry(tmp_path: Path) -> None:
    import time as time_mod
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    # 1. Calling send/stream_to_file on the SAME thread after close() must raise RuntimeError
    client = HttpClient(sender=lambda req, timeout: SenderResponse(b"ok", 200, "text/plain"))
    # Force session creation on this thread, then close
    client._session()
    client.close()
    with pytest.raises(RuntimeError, match="HttpClient is closed"):
        client._session()

    # 2. Interruptible retry backoff when cancel_event is set during wait
    cancel = threading.Event()
    calls = 0

    def always_503(req: Any, timeout: float) -> SenderResponse:
        nonlocal calls
        calls += 1
        return SenderResponse(b"busy", 503, "text/plain")

    pol_retry = resolve_service_policy(
        PublisherServicePolicy(
            service_id="retry.cancel",
            host_origins=("https://example.test",),
            operations=("observations",),
            recommendations=OperatingRecommendation(
                minimum_interval_seconds=0.0,
                max_in_flight=1,
                backoff_seconds=(10.0,),
            ),
        ),
        provider_ids=("retry_test",),
    )
    cancel_client = HttpClient(
        sender=always_503,
        service_policy=pol_retry,
        cancel_event=cancel,
    )
    timer = threading.Timer(0.05, cancel.set)
    timer.start()
    started = time_mod.monotonic()
    try:
        with pytest.raises(KeyboardInterrupt):
            cancel_client.send(TransportRequest(HttpMethod.GET, "https://example.test/503"))
    finally:
        timer.cancel()
    elapsed = time_mod.monotonic() - started
    assert elapsed < 1.0
    assert calls == 1

    # 3. 503 -> 200 recovery + chunked truncation without Content-Length on stream_to_file
    attempt_num = 0

    class ChunkedHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal attempt_num
            attempt_num += 1
            if self.path == "/retry":
                if attempt_num == 1:
                    self.send_response(503)
                    self.send_header("Content-Length", "4")
                    self.end_headers()
                    self.wfile.write(b"busy")
                    return
                body = b"recovered-payload"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/chunked-trunc":
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                # Write chunk header claiming 20 bytes, send only 5 bytes and drop connection
                self.wfile.write(b"14\r\nhello")
                self.close_connection = True
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), ChunkedHandler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        clock = _Clock()
        stream_pol = resolve_service_policy(
            PublisherServicePolicy(
                service_id="chunk.stream",
                host_origins=(origin,),
                operations=("bulk_transfer",),
                recommendations=OperatingRecommendation(
                    minimum_interval_seconds=0.0,
                    max_in_flight=1,
                    backoff_seconds=(0.01,),
                ),
            ),
            provider_ids=("chunk_test",),
        )
        c_stream = HttpClient(clock=clock, sleeper=clock.sleep, service_policy=stream_pol)
        try:
            dest_ok = tmp_path / "retry.bin"
            r_ok = c_stream.stream_to_file(TransportRequest(HttpMethod.GET, f"{origin}/retry"), dest_ok)
            assert r_ok.status_code == 200
            assert r_ok.attempts == 2
            assert dest_ok.read_bytes() == b"recovered-payload"

            dest_trunc = tmp_path / "trunc.bin"
            with pytest.raises(TransportFailure):
                c_stream.stream_to_file(TransportRequest(HttpMethod.GET, f"{origin}/chunked-trunc"), dest_trunc)
            assert not dest_trunc.exists()
        finally:
            c_stream.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_http_client_and_build_publisher_transport_default_unbounded_429_vs_503_and_unknown_reset(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from rivretrieve._internal.request_policy import RateLimitFeedbackSpec
    from rivretrieve._internal.transport import build_publisher_transport

    clock = _Clock()
    coord = ProcessQuotaCoordinator(clock=clock)
    unbounded_pol = resolve_service_policy(
        PublisherServicePolicy(
            service_id="transport.unbounded",
            host_origins=("https://example.test",),
            operations=("observations",),
            recommendations=OperatingRecommendation(
                minimum_interval_seconds=0.0,
                max_in_flight=2,
                max_retry_delay_seconds=60.0,
                backoff_seconds=(1.0, 2.0),
            ),
        ),
        provider_ids=("t_provider",),
    )
    assert unbounded_pol.max_quota_wait_seconds is None

    # Default HttpClient & build_publisher_transport resolve unbounded wait budget
    default_client = HttpClient(clock=clock, sleeper=clock.sleep, service_policy=unbounded_pol, coordinator=coord)
    assert default_client._wait_budget is not None
    assert default_client._wait_budget.limit_seconds is None

    built = build_publisher_transport(unbounded_pol, coordinator=coord, clock=clock, sleeper=clock.sleep)
    assert built._wait_budget is not None
    assert built._wait_budget.limit_seconds is None

    # 1) HTTP 429 with Retry-After=120 (> max_retry_delay_seconds=60) waits and succeeds under unbounded default.
    responses_429 = iter(
        [
            SenderResponse(b"rate limited", 429, "text/plain", retry_after="120"),
            SenderResponse(b"ok", 200, "text/plain"),
        ]
    )
    c429 = HttpClient(
        sender=lambda req, timeout: next(responses_429),
        clock=clock,
        sleeper=clock.sleep,
        service_policy=unbounded_pol,
        coordinator=coord,
    )
    with caplog.at_level(logging.WARNING, logger="rivretrieve"):
        r429 = c429.send(TransportRequest(HttpMethod.GET, "https://example.test/429"))
    assert r429.status_code == 200
    assert r429.content == b"ok"
    assert clock.sleeps == [pytest.approx(120.0)]
    notices = [r for r in caplog.records if r.name == "rivretrieve.quota"]
    assert len(notices) == 1
    assert "transport.unbounded" in notices[0].getMessage()
    assert "Retry-After=120s" in notices[0].getMessage()

    # 2) Non-429 HTTP 503 with Retry-After=120 STILL fails with RETRY_DELAY_EXCEEDED under unbounded default.
    c503 = HttpClient(
        sender=lambda req, timeout: SenderResponse(b"unavailable", 503, "text/plain", retry_after="120"),
        clock=clock,
        sleeper=clock.sleep,
        service_policy=unbounded_pol,
        coordinator=coord,
    )
    with pytest.raises(TransportFailure) as exc_503:
        c503.send(TransportRequest(HttpMethod.GET, "https://example.test/503"))
    assert exc_503.value.reason is TransportFailureReason.RETRY_DELAY_EXCEEDED

    # 3) HTTP 429 without Retry-After on unknown-reset service still fails fast with QUOTA_EXHAUSTED and None fields.
    unknown_pol = resolve_service_policy(
        PublisherServicePolicy(
            service_id="transport.unknown_reset",
            host_origins=("https://example.test",),
            operations=("observations",),
            recommendations=OperatingRecommendation(
                minimum_interval_seconds=0.0,
                max_in_flight=1,
                max_retry_delay_seconds=60.0,
                backoff_seconds=(1.0,),
            ),
            rate_limit_feedback=RateLimitFeedbackSpec(
                auth_tiers=(AuthTier.ALL,),
                reset_timing_known=False,
            ),
        ),
        provider_ids=("t_unknown",),
    )
    c_unk = HttpClient(
        sender=lambda req, timeout: SenderResponse(b"exhausted", 429, "text/plain"),
        clock=clock,
        sleeper=clock.sleep,
        service_policy=unknown_pol,
        coordinator=coord,
    )
    with pytest.raises(TransportFailure) as exc_unk:
        c_unk.send(TransportRequest(HttpMethod.GET, "https://example.test/unknown429"))
    assert exc_unk.value.reason is TransportFailureReason.QUOTA_EXHAUSTED
    assert exc_unk.value.quota_diagnostics is not None
    assert exc_unk.value.quota_diagnostics.quota_wait_limit_seconds is None
    assert exc_unk.value.quota_diagnostics.remaining_wait_seconds is None

    # 4) Finite max_quota_wait=15.0 refusal on 429 Retry-After=40 names max_quota_wait in diagnostics.
    finite_pol = _quota_policy(max_attempts=10, period_seconds=60.0, max_quota_wait_seconds=15.0)
    c_fin = HttpClient(
        sender=lambda req, timeout: SenderResponse(b"slow", 429, "text/plain", retry_after="40"),
        clock=clock,
        sleeper=clock.sleep,
        service_policy=finite_pol,
        coordinator=coord,
    )
    with pytest.raises(TransportFailure) as exc_fin:
        c_fin.send(TransportRequest(HttpMethod.GET, "https://example.test/fin429"))
    assert exc_fin.value.reason is TransportFailureReason.QUOTA_WAIT_EXCEEDED
    assert exc_fin.value.quota_diagnostics is not None
    assert "max_quota_wait" in exc_fin.value.quota_diagnostics.reason

    # 5) Overflowing HTTP 429 Retry-After (>308 digits -> math.inf) fails fast with RETRY_DELAY_EXCEEDED
    #    under both unbounded default and finite caps without poisoning coordinator cooldowns.
    overflow_coord = ProcessQuotaCoordinator(clock=clock)
    for pol in (unbounded_pol, finite_pol):
        overflow_client = HttpClient(
            sender=lambda req, timeout: SenderResponse(b"busy", 429, "text/plain", retry_after="9" * 10000),
            clock=clock,
            sleeper=clock.sleep,
            service_policy=pol,
            coordinator=overflow_coord,
        )
        with pytest.raises(TransportFailure) as exc_inf:
            overflow_client.send(TransportRequest(HttpMethod.GET, "https://example.test/inf429"))
        assert exc_inf.value.reason is TransportFailureReason.RETRY_DELAY_EXCEEDED

    # Subsequent request on the same coordinated service is NOT poisoned by an infinite cooldown.
    ok_after_overflow = HttpClient(
        sender=lambda req, timeout: SenderResponse(b"ok", 200, "text/plain"),
        clock=clock,
        sleeper=clock.sleep,
        service_policy=unbounded_pol,
        coordinator=overflow_coord,
    )
    assert ok_after_overflow.send(TransportRequest(HttpMethod.GET, "https://example.test/ok")).status_code == 200
