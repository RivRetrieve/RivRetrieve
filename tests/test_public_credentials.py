"""public credential boundary : Selection × CredentialSources × ProviderPlugin → ObservationResult."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest
import requests

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.authentication import ExchangeSpec
from rivretrieve._internal.issues import MissingCredentialError
from rivretrieve._internal.providers.plugin import load_provider_plugin, register_plugin
from rivretrieve._internal.providers.registration import (
    CredentialExchangeBinding,
    CredentialHeaderBinding,
)
from rivretrieve._internal.recordings import RecordingTransport
from rivretrieve._internal.registry import _registry
from rivretrieve._internal.transport import (
    AuthenticatedTransport,
    HttpClient,
    HttpMethod,
    TransportRequest,
    TransportResponse,
)
from tests._synthetic import (
    ScriptedTransport,
    SyntheticCatalogueSpec,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    SyntheticStationSpec,
    daily_discharge_product,
    default_service_policy,
    synthetic_json_document,
    synthetic_series_payload,
)

_PROVIDER = "zz_cred"
_STATION = "S1"
_PRODUCT = "discharge_daily_mean"
_SECRET = "credential-secret-sentinel"
_KEY_VAR = "SYNTH_API_KEY"
_EXCHANGE_ORIGIN = "https://auth.example.test"


def _cred_spec(
    provider_id: str = _PROVIDER,
    *,
    stations: tuple[str, ...] = (_STATION,),
) -> SyntheticCatalogueSpec:
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        stations=tuple(SyntheticStationSpec(station_id=st, station_name=f"Station {st}") for st in stations),
        products=(
            daily_discharge_product(
                source_unit="m3/s",
                time_zone="+00:00",
                published_id="2",
                native_coordinate="Q_daily",
            ),
        ),
    )


def _obs_body(
    station_id: str = _STATION,
    *,
    provider_id: str = _PROVIDER,
    value: float = 12.5,
) -> bytes:
    return json.dumps(
        synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id=station_id,
                    product_id=_PRODUCT,
                    published_id="2",
                    namespace=f"{provider_id}.Q_daily",
                    observations=[SyntheticObservationRow(datetime(2024, 1, 2, 0, 0), value, "+00:00")],
                )
            ]
        )
    ).encode("utf-8")


def _mount_header_provider(
    synthetic_provider: SyntheticProviderFixture,
    *,
    provider_id: str = _PROVIDER,
    key_var: str = _KEY_VAR,
    origin: str = "https://example.test",
):
    synthetic_provider.mount_live(
        _cred_spec(provider_id),
        base_url=f"{origin}/observations",
        required_credentials=(key_var,),
        credential_headers=(CredentialHeaderBinding(key_var, "X-API-Key", (origin,)),),
        service_policies=(default_service_policy(f"{provider_id}.api", origin=origin),),
    )
    return rr.find(provider=provider_id, station=_STATION, quantity="discharge", frequency="P1D", statistic="mean")


def _mount_exchange_provider(
    synthetic_provider: SyntheticProviderFixture,
    *,
    provider_id: str = _PROVIDER,
    stations: tuple[str, ...] = (_STATION,),
    exchange_origin: str = _EXCHANGE_ORIGIN,
    data_origin: str | None = None,
):
    resolved_data_origin = data_origin if data_origin is not None else exchange_origin
    spec = ExchangeSpec(f"{exchange_origin}/token", ("token",), "Bearer", 3600, 3300, exchange_origin)
    synthetic_provider.mount_live(
        _cred_spec(provider_id, stations=stations),
        base_url=f"{resolved_data_origin}/data",
        required_credentials=("EXCHANGE_ID", "EXCHANGE_PASSWORD"),
        credential_exchange=CredentialExchangeBinding(
            spec,
            (
                CredentialHeaderBinding("EXCHANGE_ID", "Identifier", (exchange_origin,)),
                CredentialHeaderBinding("EXCHANGE_PASSWORD", "Password", (exchange_origin,)),
            ),
        ),
        service_policies=(default_service_policy(f"{provider_id}.api", origin=resolved_data_origin),),
    )
    return rr.find(provider=provider_id)


class _ForbiddenTransport:
    calls = 0

    def send(self, request: TransportRequest) -> TransportResponse:
        del request
        self.calls += 1
        raise AssertionError("credential preflight must prevent every source request")


def test_missing_credential_fails_before_transport_construction_or_request(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(_KEY_VAR, raising=False)
    selection = _mount_header_provider(synthetic_provider)
    constructions = 0

    def forbidden_client():
        nonlocal constructions
        constructions += 1
        return _ForbiddenTransport()

    monkeypatch.setattr(discovery, "HttpClient", forbidden_client)

    with pytest.raises(MissingCredentialError) as raised:
        rr.fetch(selection, start="2024-01-02", end="2024-01-02")

    assert raised.value.missing_by_provider == {_PROVIDER: (_KEY_VAR,)}
    assert all(
        text in str(raised.value) for text in (_PROVIDER, _KEY_VAR, "process environment", "./.env", ".env.example")
    )
    assert constructions == 0
    assert _ForbiddenTransport.calls == 0


def test_dotenv_credential_reaches_header_and_never_reaches_result(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(_KEY_VAR, raising=False)
    (tmp_path / ".env").write_text(f"{_KEY_VAR}={_SECRET}\n", encoding="utf-8")
    selection = _mount_header_provider(synthetic_provider)
    headers: list[dict[str, str]] = []

    def sender(request, timeout_seconds):
        headers.append(dict(request.headers))
        return _obs_body(), 200, "application/json"

    recordings: list[RecordingTransport] = []

    def recorded_authentication(base, credentials):
        recording = RecordingTransport(AuthenticatedTransport(base, credentials))
        recordings.append(recording)
        return recording

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender))
    monkeypatch.setattr(discovery, "AuthenticatedTransport", recorded_authentication)

    result = rr.fetch(
        selection,
        start="2024-01-02",
        end="2024-01-02",
        receipts=True,
        on_issue="ignore",
    )

    assert headers[0]["X-API-Key"] == _SECRET
    assert _KEY_VAR not in os.environ
    assert result.data.height == 1
    assert _SECRET not in repr(result)
    assert len(recordings) == 1
    assert _SECRET not in repr(recordings[0].recordings)
    assert recordings[0].recordings[0].request.credential_header_names == ("X-API-Key",)
    assert _SECRET.encode() not in b"".join(entry.content for entry in result.receipts.entries)


def test_process_environment_wins_over_dotenv(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(_KEY_VAR, "environment-value")
    (tmp_path / ".env").write_text(f"{_KEY_VAR}=file-value\n", encoding="utf-8")
    selection = _mount_header_provider(synthetic_provider)
    headers: list[dict[str, str]] = []

    def _handle(request: TransportRequest) -> bytes:
        headers.append(dict(request.headers))
        return _obs_body()

    monkeypatch.setattr(discovery, "HttpClient", lambda: ScriptedTransport(_handle))

    rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")

    assert headers[0]["X-API-Key"] == "environment-value"
    assert "file-value" not in repr(headers)


def test_blank_process_environment_shadows_dotenv_and_remains_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(_KEY_VAR, "")
    (tmp_path / ".env").write_text(f"{_KEY_VAR}=file-value\n", encoding="utf-8")
    selection = _mount_header_provider(synthetic_provider)
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: (_ for _ in ()).throw(AssertionError("transport must not be constructed")),
    )

    providers = rr.providers()
    assert providers.filter(pl.col("provider_id") == _PROVIDER).item(0, "access") == f"missing {_KEY_VAR}"
    with pytest.raises(MissingCredentialError):
        rr.fetch(selection, start="2024-01-02", end="2024-01-02")


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_committed_environment_template_stays_unresolved_when_copied_unchanged(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in ("NVE_API_KEY", "ANA_IDENTIFICADOR", "ANA_SENHA", "USGS_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    template = Path(__file__).parents[1] / ".env.example"
    (tmp_path / ".env").write_bytes(template.read_bytes())

    access = dict(rr.providers().select("provider_id", "access").iter_rows())
    assert access["no_nve"] == "missing NVE_API_KEY"
    assert access["br_ana"] == "missing ANA_IDENTIFICADOR, ANA_SENHA"
    assert access["us_usgs"] == "open (anonymous)"

    _registry.clear()
    selection = _mount_header_provider(synthetic_provider, key_var="NVE_API_KEY")
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: (_ for _ in ()).throw(AssertionError("transport must not be constructed")),
    )
    with pytest.raises(MissingCredentialError):
        rr.fetch(selection, start="2024-01-02", end="2024-01-02")


@pytest.mark.parametrize(
    ("status_code", "severity", "expected_code", "names_credential"),
    [
        (403, "error", "source.request_failed", True),
        (404, "warning", "source.http_not_found", False),
    ],
)
def test_credential_echo_preserves_safe_status_and_exposes_no_secret(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    status_code: int,
    severity: str,
    expected_code: str,
    names_credential: bool,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(_KEY_VAR, _SECRET)
    selection = _mount_header_provider(synthetic_provider)

    class CredentialEchoResponse:
        def send(self, request: TransportRequest) -> TransportResponse:
            return TransportResponse(
                content=f"source echoed {_SECRET}".encode(),
                status_code=status_code,
                retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
                content_type="text/plain",
                url=request.url,
                request_parameters={} if request.params is None else request.params,
            )

    monkeypatch.setattr(discovery, "HttpClient", CredentialEchoResponse)

    with pytest.warns(RuntimeWarning) as captured:
        result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", receipts=True)

    assert result.data.is_empty()
    source_issues = tuple(issue for issue in result.issues if issue.code.startswith("source."))
    assert len(source_issues) == 1
    assert len(captured) == 1
    assert source_issues[0].severity == severity
    assert source_issues[0].code == expected_code
    assert f"HTTP {status_code}" in source_issues[0].message
    assert (_KEY_VAR in source_issues[0].message) is names_credential
    public_text = repr((result, tuple(str(item.message) for item in captured)))
    assert _SECRET not in public_text
    assert result.receipts.entries == ()


def test_providers_reloads_the_working_dotenv_each_call(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in ("SYNTH_KEY_ONE", "SYNTH_ID_TWO", "SYNTH_PASS_TWO"):
        monkeypatch.delenv(name, raising=False)
    synthetic_provider.mount_live(
        _cred_spec("zz_key_one"),
        required_credentials=("SYNTH_KEY_ONE",),
        credential_headers=(CredentialHeaderBinding("SYNTH_KEY_ONE", "X-Key", ("https://example.test",)),),
    )
    synthetic_provider.mount_live(
        _cred_spec("zz_key_two"),
        required_credentials=("SYNTH_ID_TWO", "SYNTH_PASS_TWO"),
        credential_headers=(
            CredentialHeaderBinding("SYNTH_ID_TWO", "X-Id", ("https://example.test",)),
            CredentialHeaderBinding("SYNTH_PASS_TWO", "X-Pass", ("https://example.test",)),
        ),
    )
    env_file = tmp_path / ".env"
    env_file.write_text("SYNTH_KEY_ONE=first\n", encoding="utf-8")

    first = rr.providers()
    env_file.write_text("SYNTH_ID_TWO=id\nSYNTH_PASS_TWO=password\n", encoding="utf-8")
    second = rr.providers()

    first_access = dict(first.select("provider_id", "access").iter_rows())
    second_access = dict(second.select("provider_id", "access").iter_rows())
    assert first_access["zz_key_one"] == "ready"
    assert first_access["zz_key_two"] == "missing SYNTH_ID_TWO, SYNTH_PASS_TWO"
    assert second_access["zz_key_one"] == "missing SYNTH_KEY_ONE"
    assert second_access["zz_key_two"] == "ready"


def test_import_and_open_provider_discovery_need_no_credentials(tmp_path: Path) -> None:
    environment = os.environ.copy()
    for name in ("NVE_API_KEY", "ANA_IDENTIFICADOR", "ANA_SENHA"):
        environment.pop(name, None)
    root = Path(__file__).parents[1]
    environment["PYTHONPATH"] = str(root / "src")
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import rivretrieve as rr; "
                "selection = rr.find(provider='lt_lhmt', quantity='discharge', frequency='P1D', statistic='mean'); "
                "assert selection.series"
            ),
        ],
        cwd=tmp_path,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_fetch_by_provider_preflights_every_selected_provider_before_any_request(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in ("FIRST_TOKEN", "SECOND_USER", "SECOND_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    synthetic_provider.mount_live(
        _cred_spec("first_provider"),
        required_credentials=("FIRST_TOKEN",),
        credential_headers=(CredentialHeaderBinding("FIRST_TOKEN", "X-Token", ("https://example.test",)),),
    )
    synthetic_provider.mount_live(
        _cred_spec("second_provider"),
        required_credentials=("SECOND_USER", "SECOND_PASSWORD"),
        credential_headers=(
            CredentialHeaderBinding("SECOND_USER", "X-User", ("https://example.test",)),
            CredentialHeaderBinding("SECOND_PASSWORD", "X-Pass", ("https://example.test",)),
        ),
    )
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: (_ for _ in ()).throw(AssertionError("transport must not be constructed")),
    )

    with pytest.raises(MissingCredentialError) as raised:
        rr.fetch_by_provider(rr.find(quantity="discharge"), start="2025-01-01", end="2025-01-02")

    assert raised.value.missing_by_provider == {
        "first_provider": ("FIRST_TOKEN",),
        "second_provider": ("SECOND_USER", "SECOND_PASSWORD"),
    }


@pytest.mark.parametrize("status", [401, 403, 404, 302])
def test_rejected_exchange_is_isolated_by_public_fetch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    status: int,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXCHANGE_ID", _SECRET)
    monkeypatch.setenv("EXCHANGE_PASSWORD", "password-sentinel")
    selection = _mount_exchange_provider(synthetic_provider)
    calls = []

    def sender(request, timeout_seconds):
        calls.append(request.url)
        return b"rejected", status, "text/plain"

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender))
    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", receipts=True, on_issue="ignore")
    assert calls == [f"{_EXCHANGE_ORIGIN}/token"]
    assert result.data.columns == [
        "time",
        "time_zone",
        "station_id",
        "product_id",
        "series_id",
        "facts_id",
        "quantity",
        "source_unit",
        "unit",
        "value",
    ]
    assert result.data.is_empty()
    assert result.receipts.entries == ()
    issues = [issue for issue in result.issues if issue.code == "source.request_failed"]
    assert len(issues) == 1
    assert issues[0].severity == "error"
    if status in (401, 403):
        assert "EXCHANGE_ID" in issues[0].message
    assert _SECRET not in repr(result)


def test_public_declared_exchange_composes_and_sanitizes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXCHANGE_ID", "protocol-identifier-sentinel")
    monkeypatch.setenv("EXCHANGE_PASSWORD", "protocol-password-sentinel")
    selection = _mount_exchange_provider(synthetic_provider)
    calls = []

    def sender(request, timeout_seconds):
        calls.append((request.url, dict(request.headers)))
        if request.url.endswith("/token"):
            return b'{"token":"protocol-bearer-sentinel"}', 200, "application/json"
        return _obs_body(), 200, "application/json"

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender, sleeper=lambda seconds: None))
    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", receipts=True, on_issue="ignore")
    assert len(calls) == 2
    assert calls[0][1]["Identifier"] == "protocol-identifier-sentinel"
    assert calls[0][1]["Password"] == "protocol-password-sentinel"
    assert calls[1][1]["Authorization"] == "Bearer protocol-bearer-sentinel"
    assert result.data.height == 1
    for secret in ("protocol-identifier-sentinel", "protocol-password-sentinel", "protocol-bearer-sentinel"):
        assert secret not in repr(result)
        assert secret.encode() not in b"".join(entry.content for entry in result.receipts.entries)


class _ExchangeClock:
    value = 100.0

    def monotonic(self):
        return self.value

    def utcnow(self):
        return datetime(2026, 1, 1, tzinfo=UTC)


def _exchange_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXCHANGE_ID", "protocol-identifier-sentinel")
    monkeypatch.setenv("EXCHANGE_PASSWORD", "protocol-password-sentinel")


@pytest.mark.parametrize("elapsed, exchanges", [(3299, 1), (3300, 2), (3601, 2)])
def test_public_exchange_reuses_and_refreshes_across_stations(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    elapsed: int,
    exchanges: int,
) -> None:
    from rivretrieve._internal.authentication import CredentialExchangeTransport

    _exchange_environment(monkeypatch, tmp_path)
    selection = _mount_exchange_provider(synthetic_provider, stations=("S1", "S2"))
    clock = _ExchangeClock()
    calls = []
    captures = []

    def sender(request, timeout_seconds):
        calls.append(request)
        if request.url.endswith("/token"):
            return b'{"token":"protocol-bearer-sentinel"}', 200, "application/json"
        station = request.params["station_id"]
        clock.value = 100.0 + elapsed
        if station == "S1":
            return _obs_body("S1"), 200, "application/json"
        return b"not found", 404, "text/plain"

    def recorded_exchange(*args):
        capture = RecordingTransport(CredentialExchangeTransport(*args))
        captures.append(capture)
        return capture

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender, clock=clock, sleeper=lambda _: None))
    monkeypatch.setattr(discovery, "_SystemClock", lambda: clock)
    monkeypatch.setattr(discovery, "CredentialExchangeTransport", recorded_exchange)
    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", receipts=True, on_issue="ignore")
    assert sum(request.url.endswith("/token") for request in calls) == exchanges
    assert len(calls) == 2 + exchanges
    assert result.data["station_id"].unique().to_list() == ["S1"]
    assert any(issue.code == "source.http_not_found" for issue in result.issues)
    assert len(captures) == 1
    recordings = captures[0].recordings
    assert len(recordings) == 2
    assert sum(len(recording.prerequisite_calls) for recording in recordings) == exchanges
    assert all(recording.request.credential_header_names == ("Authorization",) for recording in recordings)
    for secret in ("protocol-identifier-sentinel", "protocol-password-sentinel", "protocol-bearer-sentinel"):
        assert secret not in repr((result, recordings, captures))


def test_public_exchange_failure_does_not_cancel_independent_station(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    _exchange_environment(monkeypatch, tmp_path)
    selection = _mount_exchange_provider(synthetic_provider, stations=("S0", "S1"))
    calls = []

    def sender(request, timeout_seconds):
        calls.append(request.url)
        if len(calls) == 1:
            return b"denied", 401, "text/plain"
        if request.url.endswith("/token"):
            return b'{"token":"protocol-bearer-sentinel"}', 200, "application/json"
        return _obs_body("S1"), 200, "application/json"

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender, sleeper=lambda _: None))
    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")
    assert len(calls) == 3
    assert result.data["station_id"].unique().to_list() == ["S1"]
    assert len([issue for issue in result.issues if issue.code == "source.request_failed"]) == 1


@pytest.mark.parametrize("identifier", [None, "", "environment-identifier"])
def test_public_exchange_environment_precedence_and_preflight(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    identifier: str | None,
) -> None:
    _exchange_environment(monkeypatch, tmp_path)
    (tmp_path / ".env").write_text("EXCHANGE_ID=file-identifier\nEXCHANGE_PASSWORD=file-password\n")
    if identifier is None:
        monkeypatch.delenv("EXCHANGE_ID")
    else:
        monkeypatch.setenv("EXCHANGE_ID", identifier)
    selection = _mount_exchange_provider(synthetic_provider)
    calls = []

    def sender(request, timeout_seconds):
        calls.append(request)
        return b"denied", 401, "text/plain"

    def client():
        assert identifier != "", "missing credential must precede construction"
        return HttpClient(sender=sender)

    monkeypatch.setattr(discovery, "HttpClient", client)
    if identifier == "":
        with pytest.raises(MissingCredentialError) as raised:
            rr.fetch(selection, start="2024-01-02", end="2024-01-02")
        assert raised.value.missing_by_provider == {_PROVIDER: ("EXCHANGE_ID",)}
        assert not calls
    else:
        rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")
        assert calls[0].headers["Identifier"] == (identifier or "file-identifier")
        assert calls[0].headers["Password"] == "protocol-password-sentinel"


@pytest.mark.parametrize("unsafe_call", ["exchange", "data"])
def test_public_exchange_secret_echo_is_not_retained(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    unsafe_call: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from rivretrieve._internal.authentication import CredentialExchangeTransport

    _exchange_environment(monkeypatch, tmp_path)
    selection = _mount_exchange_provider(synthetic_provider)
    captures = []

    def sender(request, timeout_seconds):
        if request.url.endswith("/token"):
            if unsafe_call == "exchange":
                raise requests.RequestException("protocol-identifier-sentinel protocol-password-sentinel")
            return b'{"token":"protocol-bearer-sentinel"}', 200, "application/json"
        return b"protocol-bearer-sentinel protocol-password-sentinel", 200, "text/plain"

    def recorded_exchange(*args):
        capture = RecordingTransport(CredentialExchangeTransport(*args))
        captures.append(capture)
        return capture

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender, sleeper=lambda _: None))
    monkeypatch.setattr(discovery, "CredentialExchangeTransport", recorded_exchange)
    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", receipts=True, on_issue="ignore")
    assert result.data.is_empty()
    assert result.receipts.entries == ()
    assert captures[0].recordings == ()
    for secret in ("protocol-identifier-sentinel", "protocol-password-sentinel", "protocol-bearer-sentinel"):
        assert secret not in repr((result, captures)) + caplog.text


@pytest.mark.parametrize(
    "origin",
    ["http://auth.example.test", "https://auth.example.test:444", "https://sub.auth.example.test"],
)
def test_public_exchange_exact_origin_never_forwards_credentials(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    origin: str,
) -> None:
    _exchange_environment(monkeypatch, tmp_path)
    selection = _mount_exchange_provider(
        synthetic_provider,
        exchange_origin=origin,
        data_origin=_EXCHANGE_ORIGIN,
    )
    calls = []

    def sender(request, timeout_seconds):
        calls.append(request)
        return _obs_body(), 200, "application/json"

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender))
    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")
    assert result.data.height == 1
    assert len(calls) == 1
    assert set(calls[0].headers) == {"User-Agent"}


@pytest.mark.parametrize("redirected_call", ["exchange", "data"])
def test_public_exchange_real_redirect_refusal(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    redirected_call: str,
) -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    _exchange_environment(monkeypatch, tmp_path)
    targets = []

    class Target(BaseHTTPRequestHandler):
        disable_nagle_algorithm = True

        def do_GET(self):
            targets.append(dict(self.headers))
            self.send_response(200)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    target = ThreadingHTTPServer(("127.0.0.1", 0), Target)
    target_thread = Thread(target=target.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    target_thread.start()

    class Source(BaseHTTPRequestHandler):
        disable_nagle_algorithm = True

        def do_GET(self):
            if (redirected_call == "exchange" and self.path == "/token") or (
                redirected_call == "data" and self.path.startswith("/data")
            ):
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{target.server_port}/target")
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"token":"protocol-bearer-sentinel"}')

        def log_message(self, format, *args):
            pass

    source = ThreadingHTTPServer(("127.0.0.1", 0), Source)
    source_thread = Thread(target=source.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    source_thread.start()
    origin = f"http://127.0.0.1:{source.server_port}"
    try:
        selection = _mount_exchange_provider(synthetic_provider, exchange_origin=origin)
        result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", receipts=True, on_issue="ignore")
        assert result.data.is_empty()
        assert result.receipts.entries == ()
        assert targets == []
        assert any(
            issue.details is not None and issue.details["failure_reason"] == f"{redirected_call}_redirect_refused"
            for issue in result.issues
            if issue.code == "source.request_failed"
        )
    finally:
        source.shutdown()
        target.shutdown()
        source.server_close()
        target.server_close()
        source_thread.join()
        target_thread.join()


def test_public_exchange_issue_exception_is_sanitized(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import traceback

    from rivretrieve._internal.issues import IssuePolicyError

    _exchange_environment(monkeypatch, tmp_path)
    selection = _mount_exchange_provider(synthetic_provider)

    def sender(request, timeout_seconds):
        raise requests.RequestException("protocol-password-sentinel")

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender))
    with pytest.raises(IssuePolicyError) as raised:
        rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="raise")
    rendered = "".join(traceback.TracebackException.from_exception(raised.value, capture_locals=True).format())
    assert "protocol-password-sentinel" not in rendered + repr(raised.value) + caplog.text
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


@pytest.mark.parametrize("on_issue", ["ignore", "warn", "raise"])
@pytest.mark.parametrize("stage", ["exchange", "data"])
@pytest.mark.parametrize("fetch", [rr.fetch, rr.fetch_by_provider])
def test_public_exchange_programming_error_is_fatal_and_sanitized(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    caplog: pytest.LogCaptureFixture,
    on_issue: str,
    stage: str,
    fetch,
) -> None:
    import traceback

    from rivretrieve._internal.issues import FatalContractError

    _exchange_environment(monkeypatch, tmp_path)
    selection = _mount_exchange_provider(synthetic_provider)

    def sender(request, timeout_seconds):
        if stage == "data" and request.url.endswith("/token"):
            return b'{"token":"protocol-bearer-sentinel"}', 200, "application/json"
        raise RuntimeError("protocol-password-sentinel")

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender, sleeper=lambda _: None))
    with pytest.raises(FatalContractError) as raised:
        fetch(selection, start="2024-01-02", end="2024-01-02", on_issue=on_issue)
    rendered = "".join(traceback.TracebackException.from_exception(raised.value, capture_locals=True).format())
    for secret in ("protocol-identifier-sentinel", "protocol-password-sentinel", "protocol-bearer-sentinel"):
        assert secret not in rendered + repr(raised.value) + caplog.text
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


def test_public_exchange_cache_contains_only_observations(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from polars.testing import assert_frame_equal

    _exchange_environment(monkeypatch, tmp_path)
    selection = _mount_exchange_provider(synthetic_provider)
    calls = []

    def sender(request, timeout_seconds):
        calls.append(request.url)
        if request.url.endswith("/token"):
            return b'{"token":"protocol-bearer-sentinel"}', 200, "application/json"
        return _obs_body(), 200, "application/json"

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender, sleeper=lambda _: None))
    refreshed = rr.fetch(selection, start="2024-01-02", end="2024-01-02", cache="refresh", on_issue="ignore")
    reused = rr.fetch(selection, start="2024-01-02", end="2024-01-02", cache="reuse", receipts=True, on_issue="ignore")

    assert_frame_equal(refreshed.data, reused.data)
    assert len(calls) == 2
    cache_files = tuple(path for path in (tmp_path / "cache").rglob("*") if path.is_file())
    assert cache_files
    retained = b"".join(path.read_bytes() for path in cache_files) + repr((refreshed, reused)).encode()
    for secret in (b"protocol-identifier-sentinel", b"protocol-password-sentinel", b"protocol-bearer-sentinel"):
        assert secret not in retained


def test_public_exchange_missing_both_credentials_prevents_network(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in ("EXCHANGE_ID", "EXCHANGE_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    selection = _mount_exchange_provider(synthetic_provider)
    monkeypatch.setattr(discovery, "HttpClient", lambda: pytest.fail("transport constructed before preflight"))
    with pytest.raises(MissingCredentialError) as raised:
        rr.fetch(selection, start="2024-01-02", end="2024-01-02")
    assert raised.value.missing_by_provider == {_PROVIDER: ("EXCHANGE_ID", "EXCHANGE_PASSWORD")}


@pytest.mark.parametrize(
    "environment,file_value,expected",
    [
        (None, None, None),
        (None, "file-key", "file-key"),
        ("environment-key", "file-key", "environment-key"),
        ("", "file-key", None),
    ],
)
def test_usgs_optional_key_resolution_and_origin_isolation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    environment: str | None,
    file_value: str | None,
    expected: str | None,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(discovery, "_DEFAULT_PROVIDER_REGISTRATION_ENABLED", False)
    monkeypatch.delenv("USGS_API_KEY", raising=False)
    if environment is not None:
        monkeypatch.setenv("USGS_API_KEY", environment)
    if file_value is not None:
        (tmp_path / ".env").write_text(f"USGS_API_KEY={file_value}\n")
    plugin = load_provider_plugin("us_usgs")
    register_plugin(_registry, plugin, cache_root=tmp_path / "cache", lazy=True, require_countries=False)
    handle = _registry.get("us_usgs")
    assert handle.required_credentials == ()
    assert handle.optional_credentials == ("USGS_API_KEY",)
    assert rr.providers().row(0, named=True) == {
        "provider_id": "us_usgs",
        "required_credentials": [],
        "optional_credentials": ["USGS_API_KEY"],
        "access": "open (anonymous)" if expected is None else "open (keyed)",
    }
    values = discovery._resolve_credentials(("us_usgs",), require_all=True)["us_usgs"]
    assert values == ({} if expected is None else {"USGS_API_KEY": expected})
    calls = []

    def sender(request, timeout_seconds):
        calls.append(request)
        return b"{}", 200, "application/json"

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender))
    transport = discovery._credentialed_transport("us_usgs", values)
    for origin in (
        "https://api.waterdata.usgs.gov",
        "http://api.waterdata.usgs.gov",
        "https://api.waterdata.usgs.gov:444",
        "https://other.test",
        "https://waterservices.usgs.gov",
        "https://sub.api.waterdata.usgs.gov",
    ):
        transport.send(TransportRequest(method=HttpMethod.GET, url=f"{origin}/ogcapi/v1/collections/daily/items"))
    assert calls[0].headers.get("X-Api-Key") == expected
    assert all("X-Api-Key" not in call.headers for call in calls[1:])


@pytest.mark.parametrize("credentials", [["TOKEN"], ("",), ("lowercase",), ("TOKEN", "TOKEN"), (1,)])
def test_malformed_optional_credentials_are_refused(tmp_path, credentials):
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.plugin import ProviderPlugin, load_all_provider_plugins
    from rivretrieve._internal.providers.registration import CatalogueOnly

    plugin = ProviderPlugin(
        provider_id="xx_test",
        countries=("ZZZ",),
        catalogue=tmp_path,
        observations=CatalogueOnly(),
        optional_credentials=credentials,
    )
    with pytest.raises(FatalContractError, match="malformed optional credentials"):
        load_all_provider_plugins(("xx_test",), plugin_loader=lambda _: plugin)


def test_required_and_optional_credentials_cannot_overlap(tmp_path):
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.plugin import ProviderPlugin, load_all_provider_plugins
    from rivretrieve._internal.providers.registration import CatalogueOnly

    plugin = ProviderPlugin(
        provider_id="xx_test",
        countries=("ZZZ",),
        catalogue=tmp_path,
        observations=CatalogueOnly(),
        required_credentials=("TOKEN",),
        optional_credentials=("TOKEN",),
    )
    with pytest.raises(FatalContractError, match="required and optional credentials overlap"):
        load_all_provider_plugins(("xx_test",), plugin_loader=lambda _: plugin)


def test_optional_key_does_not_satisfy_or_block_required_credentials(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("REQUIRED_KEY", raising=False)
    monkeypatch.setenv("OPTIONAL_KEY", "optional-value")
    synthetic_provider.mount_live(
        _cred_spec("credential_test"),
        required_credentials=("REQUIRED_KEY",),
        optional_credentials=("OPTIONAL_KEY",),
        credential_headers=(
            CredentialHeaderBinding("REQUIRED_KEY", "X-Required", ("https://example.test",)),
            CredentialHeaderBinding("OPTIONAL_KEY", "X-Optional", ("https://example.test",)),
        ),
    )
    with pytest.raises(MissingCredentialError) as raised:
        discovery._resolve_credentials(("credential_test",), require_all=True)
    assert raised.value.missing_by_provider == {"credential_test": ("REQUIRED_KEY",)}
    assert rr.providers().filter(pl.col("provider_id") == "credential_test").row(0, named=True) == {
        "provider_id": "credential_test",
        "required_credentials": ["REQUIRED_KEY"],
        "optional_credentials": ["OPTIONAL_KEY"],
        "access": "missing REQUIRED_KEY",
    }
    monkeypatch.setenv("REQUIRED_KEY", "required-value")
    monkeypatch.delenv("OPTIONAL_KEY")
    assert rr.providers().filter(pl.col("provider_id") == "credential_test").row(0, named=True) == {
        "provider_id": "credential_test",
        "required_credentials": ["REQUIRED_KEY"],
        "optional_credentials": ["OPTIONAL_KEY"],
        "access": "ready",
    }
    assert discovery._resolve_credentials(("credential_test",), require_all=True) == {
        "credential_test": {"REQUIRED_KEY": "required-value"},
    }
    monkeypatch.setenv("OPTIONAL_KEY", "optional-value")
    assert rr.providers().filter(pl.col("provider_id") == "credential_test").row(0, named=True) == {
        "provider_id": "credential_test",
        "required_credentials": ["REQUIRED_KEY"],
        "optional_credentials": ["OPTIONAL_KEY"],
        "access": "ready",
    }


@pytest.mark.parametrize("status_code", [401, 403])
@pytest.mark.parametrize("with_key", [True, False])
@pytest.mark.parametrize("via_by_provider", [False, True])
def test_optional_credential_auth_failure_diagnostics(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    status_code: int,
    with_key: bool,
    via_by_provider: bool,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SYNTH_OPT_KEY", raising=False)
    if with_key:
        monkeypatch.setenv("SYNTH_OPT_KEY", _SECRET)
    origin = "https://optional.example.test"
    synthetic_provider.mount_live(
        _cred_spec("zz_optional"),
        base_url=f"{origin}/observations",
        optional_credentials=("SYNTH_OPT_KEY",),
        credential_headers=(CredentialHeaderBinding("SYNTH_OPT_KEY", "X-Api-Key", (origin,)),),
        service_policies=(default_service_policy("zz_optional.api", origin=origin),),
    )
    selection = rr.find(
        provider="zz_optional", station=_STATION, quantity="discharge", frequency="P1D", statistic="mean"
    )

    class AuthFailureResponse:
        def send(self, request: TransportRequest) -> TransportResponse:
            return TransportResponse(
                content=f"denied {_SECRET}".encode(),
                status_code=status_code,
                retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
                content_type="text/plain",
                url=request.url,
                request_parameters={} if request.params is None else request.params,
            )

    monkeypatch.setattr(discovery, "HttpClient", AuthFailureResponse)

    if via_by_provider:
        result = rr.fetch_by_provider(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")["zz_optional"]
    else:
        result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")

    source_issues = tuple(issue for issue in result.issues if issue.code == "source.request_failed")
    assert len(source_issues) == 1
    issue = source_issues[0]
    assert f"HTTP {status_code}" in issue.message
    assert _SECRET not in repr(result)
    if with_key:
        assert "rejected the credential" in issue.message
        assert "SYNTH_OPT_KEY" in issue.message
        assert issue.details.get("credential_variables") == ["SYNTH_OPT_KEY"]
    else:
        assert "rejected the credential" not in issue.message
        assert "SYNTH_OPT_KEY" not in issue.message
        assert "credential_variables" not in issue.details


@pytest.mark.parametrize("with_optional", [True, False])
def test_mixed_required_and_optional_credential_diagnostics(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
    with_optional: bool,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SYNTH_REQ_KEY", "req-secret-sentinel")
    monkeypatch.delenv("SYNTH_OPT_KEY", raising=False)
    if with_optional:
        monkeypatch.setenv("SYNTH_OPT_KEY", "opt-secret-sentinel")
    origin = "https://mixed.example.test"
    synthetic_provider.mount_live(
        _cred_spec("zz_mixed"),
        base_url=f"{origin}/observations",
        required_credentials=("SYNTH_REQ_KEY",),
        optional_credentials=("SYNTH_OPT_KEY",),
        credential_headers=(
            CredentialHeaderBinding("SYNTH_REQ_KEY", "X-Req-Key", (origin,)),
            CredentialHeaderBinding("SYNTH_OPT_KEY", "X-Opt-Key", (origin,)),
        ),
        service_policies=(default_service_policy("zz_mixed.api", origin=origin),),
    )
    selection = rr.find(provider="zz_mixed", station=_STATION, quantity="discharge", frequency="P1D", statistic="mean")

    class AuthFailureResponse:
        def send(self, request: TransportRequest) -> TransportResponse:
            return TransportResponse(
                content=b"forbidden",
                status_code=403,
                retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
                content_type="text/plain",
                url=request.url,
                request_parameters={} if request.params is None else request.params,
            )

    monkeypatch.setattr(discovery, "HttpClient", AuthFailureResponse)

    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")
    (issue,) = (item for item in result.issues if item.code == "source.request_failed")
    expected_vars = ["SYNTH_REQ_KEY", "SYNTH_OPT_KEY"] if with_optional else ["SYNTH_REQ_KEY"]
    assert issue.details.get("credential_variables") == expected_vars
    assert ", ".join(expected_vars) in issue.message
    if not with_optional:
        assert "SYNTH_OPT_KEY" not in issue.message


def test_public_exchange_token_cache_shares_refreshes_rotates_and_recovers_across_fetches(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    _exchange_environment(monkeypatch, tmp_path)
    selection = _mount_exchange_provider(synthetic_provider)
    clock = _ExchangeClock()
    lock = threading.Lock()
    token_seq = 0
    force_401_once = False
    exchange_requests: list[TransportRequest] = []
    data_requests: list[TransportRequest] = []

    def sender(request, timeout_seconds):
        nonlocal token_seq, force_401_once
        with lock:
            if request.url.endswith("/token"):
                exchange_requests.append(request)
                token_seq += 1
                token = f"protocol-bearer-{token_seq}"
                return f'{{"token":"{token}"}}'.encode(), 200, "application/json"
            data_requests.append(request)
            if force_401_once:
                force_401_once = False
                return b"Unauthorized", 401, "text/plain"
        return b'{"series":[],"completeness":"complete"}', 200, "application/json"

    monkeypatch.setattr(discovery, "HttpClient", lambda: HttpClient(sender=sender, clock=clock, sleeper=lambda _: None))
    monkeypatch.setattr(discovery, "_SystemClock", lambda: clock)

    rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")
    rr.fetch(selection, start="2024-01-03", end="2024-01-03", on_issue="ignore")
    assert len(exchange_requests) == 1
    assert len(data_requests) == 2
    assert [req.headers["Authorization"] for req in data_requests] == ["Bearer protocol-bearer-1"] * 2

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(rr.fetch, selection, start="2024-01-04", end="2024-01-04", on_issue="ignore") for _ in range(4)
        ]
        for future in futures:
            future.result()
    assert len(exchange_requests) == 1
    assert len(data_requests) == 6

    force_401_once = True
    rr.fetch(selection, start="2024-01-05", end="2024-01-05", on_issue="ignore")
    assert len(exchange_requests) == 2
    assert data_requests[-2].headers["Authorization"] == "Bearer protocol-bearer-1"
    assert data_requests[-1].headers["Authorization"] == "Bearer protocol-bearer-2"

    clock.value += 3300.0
    rr.fetch(selection, start="2024-01-06", end="2024-01-06", on_issue="ignore")
    assert len(exchange_requests) == 3
    assert data_requests[-1].headers["Authorization"] == "Bearer protocol-bearer-3"

    monkeypatch.setenv("EXCHANGE_PASSWORD", "rotated-password-sentinel")
    rr.fetch(selection, start="2024-01-07", end="2024-01-07", on_issue="ignore")
    assert len(exchange_requests) == 4
    assert exchange_requests[-1].headers["Password"] == "rotated-password-sentinel"
    assert data_requests[-1].headers["Authorization"] == "Bearer protocol-bearer-4"
