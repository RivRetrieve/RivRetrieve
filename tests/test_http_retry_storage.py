"""Real HTTP interruptions preserve acquisition and compiled-store boundaries."""

from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from threading import Thread
from zipfile import ZipFile

import pytest

from rivretrieve._internal import bulk
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.registration import BulkStore, DownloadedBulkArtifact
from rivretrieve._internal.store import StoreRoot, validate_store
from rivretrieve._internal.transport import (
    HttpClient,
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
)
from tests._synthetic import (
    build_bulk_config,
    bulk_stage_spec,
    compile_synthetic_store,
    default_bulk_stage_rows,
)

_PROVIDER_ID = ProviderId("zz_bulk_http")
_BASE_URL = "https://example.test/hydro/daily"


class AcquisitionClock:
    def __init__(self, check_artifacts: Callable[[], None]) -> None:
        self.elapsed = 0.0
        self.check_artifacts = check_artifacts

    def monotonic(self) -> float:
        return self.elapsed

    def utcnow(self) -> datetime:
        return datetime(2026, 9, 25, tzinfo=UTC) + timedelta(seconds=self.elapsed)

    def sleep(self, seconds: float) -> None:
        self.check_artifacts()
        self.elapsed += seconds


def _archive(year: int) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(
            f"daily_{year}.csv",
            f"B1;Bulk Station;{year};03;01;12.500\n".encode(),
        )
    return buffer.getvalue()


@contextmanager
def _publisher(framing: str, *, recover: bool) -> Iterator[tuple[str, Counter[str], dict[str, bytes]]]:
    bodies = {f"daily_{year}.zip": _archive(year) for year in (2023, 2024)}

    def directory(suffix: str, names: tuple[str, ...]) -> bytes:
        identity = f"Index of /hydro/daily{suffix}".rstrip("/")
        links = "".join(f'<tr><td><a href="{name}">{name}</a></td></tr>' for name in names)
        return (
            f"<html><head><title>{identity}</title></head><body><h1>{identity}</h1><table>{links}</table></body></html>"
        ).encode()

    indices = {"/": directory("", ("2023/", "2024/"))}
    indices.update({f"/{year}/": directory(f"/{year}", (f"daily_{year}.zip",)) for year in (2023, 2024)})
    calls: Counter[str] = Counter()

    class ArchiveEndpoint(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            name = self.path if self.path.endswith("/") else self.path.rsplit("/", 1)[-1]
            calls[name] += 1
            body = indices[name] if name in indices else bodies[name]
            interrupted = name == "daily_2024.zip" and (not recover or calls[name] == 1)
            self.send_response(200)
            self.send_header("Connection", "close")
            if interrupted and framing == "chunked":
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(b"100\r\npartial-attempt")
            else:
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(b"partial-attempt" if interrupted else body)
            self.wfile.flush()
            self.close_connection = True

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), ArchiveEndpoint)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", calls, bodies
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        assert not thread.is_alive()


def _download_two_archives(
    destination: Path,
    *,
    transfer: Callable[[str, Path], None],
) -> tuple[DownloadedBulkArtifact, ...]:
    created: list[Path] = []
    try:
        index_target = destination.with_name(destination.name + "-index.html")
        transfer(f"{_BASE_URL}/", index_target)
        index_target.unlink()
        artifacts: list[DownloadedBulkArtifact] = []
        for year in (2023, 2024):
            year_target = destination.with_name(destination.name + f"-{year}.html")
            transfer(f"{_BASE_URL}/{year}/", year_target)
            year_target.unlink()
            filename = f"daily_{year}.zip"
            target = destination.with_name(destination.name + f"-{filename}")
            url = f"{_BASE_URL}/{year}/{filename}"
            transfer(url, target)
            created.append(target)
            artifacts.append(DownloadedBulkArtifact(target, url, date(year, 10, 31)))
        return tuple(artifacts)
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise


@pytest.mark.parametrize("framing", ["fixed", "chunked"])
def test_recovered_archive_keeps_earlier_success_and_writes_only_complete_bytes(tmp_path: Path, framing: str) -> None:
    destination = tmp_path / "publisher-artifact.download"
    first = destination.with_name(destination.name + "-daily_2023.zip")
    second = destination.with_name(destination.name + "-daily_2024.zip")
    checks = []
    with _publisher(framing, recover=True) as (origin, calls, bodies):

        def check_artifacts() -> None:
            if calls["daily_2024.zip"]:
                assert first.read_bytes() == bodies["daily_2023.zip"]
                assert not second.exists()
                checks.append(True)

        clock = AcquisitionClock(check_artifacts)
        client = HttpClient(clock=clock, sleeper=clock.sleep)
        downloaded = _download_two_archives(
            destination,
            transfer=lambda url, target: bulk._transfer(client, origin + url.removeprefix(_BASE_URL), target),
        )

    assert checks
    assert calls == {"/": 1, "/2023/": 1, "/2024/": 1, "daily_2023.zip": 1, "daily_2024.zip": 2}
    assert [item.path for item in downloaded] == [first, second]
    assert first.read_bytes() == bodies["daily_2023.zip"]
    assert second.read_bytes() == bodies["daily_2024.zip"]
    assert set(tmp_path.iterdir()) == {first, second}


@pytest.mark.parametrize("framing", ["fixed", "chunked"])
def test_exhausted_acquisition_rolls_back_artifacts_without_replacing_valid_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, framing: str
) -> None:
    spec = bulk_stage_spec(str(_PROVIDER_ID))
    config = build_bulk_config(spec)
    root = StoreRoot(tmp_path / "store")
    previous = compile_synthetic_store(
        root,
        spec,
        default_bulk_stage_rows(),
        publisher_url=f"{_BASE_URL}/2023/daily_2023.zip",
        publisher_bytes=_archive(2023),
        source_vintage=date(2023, 10, 31),
        built_at=datetime(2026, 9, 24, tzinfo=UTC),
        compiler_version="0.1.49",
    )
    before = {p.relative_to(root): p.read_bytes() for p in Path(root).rglob("*") if p.is_file()}
    assert before
    unrelated = tmp_path / "unrelated.zip"
    unrelated.write_bytes(b"unrelated publisher input")
    destination = tmp_path / "publisher-artifact.download"
    first = destination.with_name(destination.name + "-daily_2023.zip")
    second = destination.with_name(destination.name + "-daily_2024.zip")
    checks = []

    with _publisher(framing, recover=False) as (origin, calls, bodies):

        def check_artifacts() -> None:
            if calls["daily_2024.zip"]:
                assert first.read_bytes() == bodies["daily_2023.zip"]
                assert not second.exists()
                checks.append(True)

        def acquire(request):
            nonlocal first, second
            first = request.destination.with_name(request.destination.name + "-daily_2023.zip")
            second = request.destination.with_name(request.destination.name + "-daily_2024.zip")
            return _download_two_archives(
                request.destination,
                transfer=lambda url, target: request.transfer(origin + url.removeprefix(_BASE_URL), target),
            )

        def refuse_compilation(request):
            pytest.fail("Exhausted acquisition must not begin compilation")

        operations = BulkStore(config=config, download=acquire, compile=refuse_compilation)
        assert config.cache is not None and config.cache.store is not None
        monkeypatch.setattr(
            bulk, "_bulk_registration", lambda provider: (_PROVIDER_ID, config.cache.store, root, operations)
        )
        clock = AcquisitionClock(check_artifacts)
        with pytest.raises(TransportFailure) as caught:
            bulk._download(
                str(_PROVIDER_ID),
                free_space_probe=lambda path: 10**15,
                client_factory=lambda: HttpClient(clock=clock, sleeper=clock.sleep),
                today=date(2025, 1, 1),
            )

    assert checks
    assert caught.value.reason is TransportFailureReason.RETRY_EXHAUSTED
    assert caught.value.attempts == 3
    assert caught.value.category is TransportFailureCategory.INCOMPLETE_RESPONSE
    assert caught.value.status_code is None
    assert caught.value.request.url == f"{origin}/2024/daily_2024.zip"
    assert calls == {"/": 1, "/2023/": 1, "/2024/": 1, "daily_2023.zip": 1, "daily_2024.zip": 3}
    assert not list(tmp_path.glob(".store.workspace-*/publisher-artifact.download*"))
    assert not first.exists()
    assert not second.exists()
    assert set(tmp_path.iterdir()) == {Path(root), unrelated, tmp_path / ".store.owner"}
    assert unrelated.read_bytes() == b"unrelated publisher input"
    assert {p.relative_to(root): p.read_bytes() for p in Path(root).rglob("*") if p.is_file()} == before
    assert validate_store(root, _PROVIDER_ID).manifest == previous.manifest
