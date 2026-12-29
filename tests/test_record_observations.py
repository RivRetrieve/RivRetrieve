"""record_observations credential path : CredentialHeader × fake sender → secret-free recording."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rivretrieve._internal import record_observations as recorder
from rivretrieve._internal.authentication import ExchangeSpec
from rivretrieve._internal.issues import FatalContractError, IssuePolicyError
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import (
    CredentialExchangeBinding,
    CredentialHeaderBinding,
    LiveStages,
)
from rivretrieve._internal.record_observations import credential_value, record_observations
from rivretrieve._internal.recordings import RecordingTransport, read_recording
from rivretrieve._internal.request_planning import ObservationPlan, PlannedLookup, ResolvedLookup
from rivretrieve._internal.request_policy import AuthTier, OperatingRecommendation, PublisherServicePolicy
from rivretrieve._internal.source_series import RestrictionKind
from rivretrieve._internal.transport import (
    AuthenticatedTransport,
    CredentialHeader,
    HttpClient,
    HttpMethod,
    TransportRequest,
)
from tests._synthetic import (
    SyntheticCatalogueSpec,
    SyntheticRequestPlanner,
    SyntheticSeriesSpec,
    SyntheticStationSpec,
    build_live_stages,
    daily_stage_product,
    default_service_policy,
    synthetic_json_document,
    synthetic_series_payload,
)

_SECRET = "SENTINEL-NOT-A-REAL-KEY"
_ORIGIN = "https://api.example.test"
_PROVIDER_ID = "zz_rec"
_EMPTY_SERIES = json.dumps(
    synthetic_json_document(
        [
            synthetic_series_payload(
                station_id="S1",
                product_id="stage_daily_mean",
                published_id="1",
                variant="1",
                observations=(),
            )
        ]
    ),
    separators=(",", ":"),
).encode("utf-8")
_SERIES_METADATA = json.dumps({"itemCount": 1, "data": [{"station_id": "S1", "version": "1"}]}).encode("utf-8")


class _RecordingClock:
    def __init__(self) -> None:
        self.elapsed = 0.0

    def monotonic(self) -> float:
        return self.elapsed

    def utcnow(self) -> datetime:
        return datetime(2026, 9, 25, tzinfo=UTC) + timedelta(seconds=self.elapsed)

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.elapsed += seconds


def _client(sender) -> HttpClient:
    clock = _RecordingClock()
    return HttpClient(sender=sender, clock=clock, sleeper=clock.sleep)


def _recorder_spec() -> SyntheticCatalogueSpec:
    product = daily_stage_product(
        source_unit="m",
        time_zone="+00:00",
        namespace=f"{_PROVIDER_ID}.version",
        published_id="1",
    )
    return SyntheticCatalogueSpec(
        provider_id=_PROVIDER_ID,
        name="Synthetic Recorder Agency",
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
        products=(product,),
        series=(
            SyntheticSeriesSpec(
                station_id="S1",
                product_id="stage_daily_mean",
                published_id="1",
                variant="1",
                namespace=f"{_PROVIDER_ID}.version",
                origin="catalogue",
            ),
        ),
    )


class _LookupAndVersionPlanner(SyntheticRequestPlanner):
    def __init__(self, spec: SyntheticCatalogueSpec) -> None:
        super().__init__(spec, service_id=f"{spec.provider_id}.api", base_url=f"{_ORIGIN}/api/v1/Observations")

    def plan_lookups(self, needs, config):
        lookups: list[PlannedLookup] = []
        for need in needs:
            if need.scope.restriction is RestrictionKind.EXPLICIT:
                continue

            def _on_response(response, consumers, acquisition_id, cfg):
                del consumers, cfg
                versions: list[str] = []
                if response.status_code == 200:
                    try:
                        parsed = json.loads(response.content.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        parsed = {}
                    for entry in parsed.get("data", ()) if isinstance(parsed, dict) else ():
                        if isinstance(entry, dict) and isinstance(entry.get("version"), str):
                            versions.append(entry["version"])
                return ResolvedLookup(value=tuple(versions), acquisition_id=acquisition_id)

            lookups.append(
                PlannedLookup(
                    key=("series", need.station, need.product),
                    consumers=(need,),
                    request=TransportRequest(
                        HttpMethod.GET,
                        f"{_ORIGIN}/api/v1/Series",
                        {"station_id": need.station, "product_id": str(need.product)},
                    ),
                    source_coordinates=config.products[need.product].coordinates,
                    fetch_window=need.fetch_window,
                    service_id=self._service_id,
                    on_response=_on_response,
                )
            )
        return tuple(lookups)

    def plan_observations(self, needs, lookups, config):
        expanded = []
        for need in needs:
            if need.scope.restriction is RestrictionKind.EXPLICIT:
                expanded.append(need)
                continue
            lookup = lookups.get((("series", need.station, need.product), need.station, need.product))
            discovered = tuple(lookup.value) if isinstance(lookup, ResolvedLookup) else ()
            known = tuple(item.variant for item in need.known_series if item.variant is not None)
            versions = tuple(dict.fromkeys((*discovered, *known)))
            for version in versions:
                expanded.append(
                    replace(
                        need,
                        scope=need.scope.model_copy(
                            update={
                                "restriction": RestrictionKind.EXPLICIT,
                                "variants": (version,),
                                "series_ids": (),
                            }
                        ),
                    )
                )
        if not expanded:
            return ObservationPlan()
        return super().plan_observations(tuple(expanded), lookups, config)


def _install_declared_provider(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider,
    *,
    required_credentials: tuple[str, ...] = (),
    optional_credentials: tuple[str, ...] = (),
    credential_headers: tuple[CredentialHeaderBinding, ...] = (),
    credential_exchange: CredentialExchangeBinding | None = None,
    service_policies: tuple[PublisherServicePolicy, ...] | None = None,
) -> ProviderPlugin:
    spec = _recorder_spec()
    cat_dir = synthetic_provider.catalogue_dir(spec)
    base_stages = build_live_stages(spec, base_url=f"{_ORIGIN}/api/v1/Observations")
    stages = replace(base_stages, request_planner=_LookupAndVersionPlanner(spec))
    plugin = ProviderPlugin(
        provider_id=_PROVIDER_ID,
        countries=("ZZZ",),
        catalogue=cat_dir,
        observations=LiveStages(stages_loader=lambda: stages),
        required_credentials=required_credentials,
        optional_credentials=optional_credentials,
        credential_headers=credential_headers,
        credential_exchange=credential_exchange,
        service_policies=(
            (default_service_policy(f"{_PROVIDER_ID}.api", origin=_ORIGIN),)
            if service_policies is None
            else service_policies
        ),
    )
    monkeypatch.setattr(recorder, "load_provider_plugin", lambda _pid, **_kw: plugin)
    return plugin


def _source_response(request: TransportRequest, observation_body: bytes = _EMPTY_SERIES):
    if request.url == f"{_ORIGIN}/api/v1/Series":
        assert dict(request.params or {}) == {"station_id": "S1", "product_id": "stage_daily_mean"}
        return _SERIES_METADATA, 200, "application/json; charset=utf-8"
    assert request.url == f"{_ORIGIN}/api/v1/Observations"
    assert dict(request.params or {}) == {
        "station_id": "S1",
        "product_id": "stage_daily_mean",
        "start": "1900-01-01",
        "end": "1900-01-07",
        "variant": "1",
    }
    return observation_body, 200, "application/json; charset=utf-8"


def test_credential_value_prefers_environment_then_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text('OTHER=1\nSYNTH_API_KEY="from-file"\n', encoding="utf-8")

    assert credential_value("SYNTH_API_KEY", {"SYNTH_API_KEY": "from-env"}, env_file) == "from-env"
    assert credential_value("SYNTH_API_KEY", {}, env_file) == "from-file"
    with pytest.raises(FatalContractError, match="SYNTH_API_KEY"):
        credential_value("SYNTH_API_KEY", {"SYNTH_API_KEY": "  "}, env_file)
    with pytest.raises(FatalContractError, match="SYNTH_API_KEY"):
        credential_value("SYNTH_API_KEY", {}, tmp_path / "absent")


def test_recording_transport_reports_the_wrapped_credential_scope() -> None:
    credentialed = AuthenticatedTransport(HttpClient(), (CredentialHeader("X-API-Key", _SECRET, (_ORIGIN,)),))

    assert RecordingTransport(credentialed).can_authenticate(f"{_ORIGIN}/api/v1/Observations") is True
    assert RecordingTransport(credentialed).can_authenticate("https://other.invalid/") is False
    assert RecordingTransport(HttpClient()).can_authenticate(f"{_ORIGIN}/api/v1/Observations") is False


def test_credentialed_recording_keeps_the_header_name_and_never_the_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider,
) -> None:
    _install_declared_provider(monkeypatch, synthetic_provider)
    seen_headers: list[dict[str, str]] = []

    def sender(request, timeout_seconds):
        del timeout_seconds
        seen_headers.append(dict(request.headers))
        return _source_response(request)

    written = record_observations(
        _PROVIDER_ID,
        ("S1",),
        ("stage_daily_mean",),
        "1900-01-03T00:00:00",
        "1900-01-05T00:00:00",
        tmp_path,
        "synth_probe",
        credentials=(CredentialHeader("X-API-Key", _SECRET, (_ORIGIN,)),),
        transport=_client(sender),
    )

    assert len(written) == len(seen_headers) == 2
    for path, headers in zip(written, seen_headers, strict=True):
        assert headers["X-API-Key"] == _SECRET
        text = path.read_text(encoding="utf-8")
        assert _SECRET not in text
        document = json.loads(text)
        assert document["request"]["credential_header_names"] == ["X-API-Key"]
        assert "X-API-Key" not in document["request"]["ordinary_headers"]
    metadata, observation = map(read_recording, written)
    assert metadata.request.url == f"{_ORIGIN}/api/v1/Series"
    assert metadata.content == _SERIES_METADATA
    assert observation.content == _EMPTY_SERIES
    assert observation.request.parameters["variant"] == "1"
    assert observation.request.parameters["start"] == "1900-01-01"
    assert observation.request.parameters["end"] == "1900-01-07"


def test_recording_main_resolves_declared_exchange_below_recorder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider,
) -> None:
    spec = ExchangeSpec(
        "https://auth.example.test/token",
        ("token",),
        "Bearer",
        3600,
        3300,
        _ORIGIN,
    )
    _install_declared_provider(
        monkeypatch,
        synthetic_provider,
        required_credentials=("TEST_IDENTIFIER", "TEST_PASSWORD"),
        credential_exchange=CredentialExchangeBinding(
            spec,
            (
                CredentialHeaderBinding("TEST_IDENTIFIER", "identifier", ("https://auth.example.test",)),
                CredentialHeaderBinding("TEST_PASSWORD", "password", ("https://auth.example.test",)),
            ),
        ),
    )
    monkeypatch.setenv("TEST_IDENTIFIER", "TEST-IDENTIFIER-SENTINEL")
    monkeypatch.setenv("TEST_PASSWORD", "TEST-PASSWORD-SENTINEL")
    token = "TEST-TOKEN-SENTINEL"
    seen: list[TransportRequest] = []
    payload = _EMPTY_SERIES

    def sender(request, timeout_seconds):
        del timeout_seconds
        seen.append(request)
        if request.url == spec.exchange_url:
            assert dict(request.headers)["identifier"] == "TEST-IDENTIFIER-SENTINEL"
            assert dict(request.headers)["password"] == "TEST-PASSWORD-SENTINEL"
            return json.dumps({"token": token}).encode(), 200, "application/json"
        assert dict(request.headers)["Authorization"] == f"Bearer {token}"
        return _source_response(request, payload)

    monkeypatch.setattr(recorder, "HttpClient", lambda: _client(sender))
    assert (
        recorder.main(
            [
                "--provider",
                _PROVIDER_ID,
                "--station",
                "S1",
                "--product",
                "stage_daily_mean",
                "--start",
                "1900-01-03T00:00:00",
                "--end",
                "1900-01-05T00:00:00",
                "--out-dir",
                str(tmp_path),
                "--name",
                "declared_exchange",
            ]
        )
        == 0
    )
    assert [request.url for request in seen] == [
        spec.exchange_url,
        f"{_ORIGIN}/api/v1/Series",
        f"{_ORIGIN}/api/v1/Observations",
    ]
    written = sorted(tmp_path.glob("*.recording.json"))
    assert len(written) == 2
    assert read_recording(written[1]).content == payload
    for path in written:
        recording = read_recording(path)
        assert recording.request.url != spec.exchange_url
        assert recording.request.credential_header_names == ("Authorization",)
        assert "Authorization" not in recording.request.ordinary_headers
        for secret in ("TEST-IDENTIFIER-SENTINEL", "TEST-PASSWORD-SENTINEL", token):
            assert secret not in path.read_text()


@pytest.mark.parametrize("mode", ["direct", "exchange"])
def test_recording_main_preflights_declared_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    synthetic_provider,
) -> None:
    binding = CredentialHeaderBinding("TEST_MISSING", "X-Token", (_ORIGIN,))
    if mode == "exchange":
        spec = ExchangeSpec(f"{_ORIGIN}/token", ("token",), "Bearer", 3600, 3300, _ORIGIN)
        _install_declared_provider(
            monkeypatch,
            synthetic_provider,
            required_credentials=("TEST_MISSING",),
            credential_exchange=CredentialExchangeBinding(spec, (binding,)),
        )
    else:
        _install_declared_provider(
            monkeypatch,
            synthetic_provider,
            required_credentials=("TEST_MISSING",),
            credential_headers=(binding,),
        )
    monkeypatch.delenv("TEST_MISSING", raising=False)
    monkeypatch.setattr(
        recorder, "HttpClient", lambda: pytest.fail("transport constructed before credential preflight")
    )
    out_dir = tmp_path / "recordings"
    with pytest.raises(FatalContractError, match="TEST_MISSING"):
        recorder.main(
            [
                "--provider",
                _PROVIDER_ID,
                "--station",
                "S1",
                "--product",
                "stage_daily_mean",
                "--start",
                "1900-01-03",
                "--end",
                "1900-01-05",
                "--out-dir",
                str(out_dir),
                "--name",
                "missing",
            ]
        )
    assert not out_dir.exists()


@pytest.mark.parametrize("stations", [("S1",), ("S-unknown", "S1")])
def test_recording_main_reports_rejected_exchange_and_preserves_safe_partial_recordings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stations: tuple[str, ...],
    synthetic_provider,
) -> None:
    spec = ExchangeSpec(f"{_ORIGIN}/token", ("token",), "Bearer", 3600, 3300, _ORIGIN)
    _install_declared_provider(
        monkeypatch,
        synthetic_provider,
        required_credentials=("TEST_PASSWORD",),
        credential_exchange=CredentialExchangeBinding(
            spec, (CredentialHeaderBinding("TEST_PASSWORD", "Password", (_ORIGIN,)),)
        ),
    )
    monkeypatch.setenv("TEST_PASSWORD", "REJECTED-PASSWORD-SENTINEL")
    calls: list[str] = []

    def sender(request, timeout_seconds):
        del timeout_seconds
        calls.append(request.url)
        if len(calls) == 1:
            return b"REJECTED-PASSWORD-SENTINEL", 401, "text/plain"
        if request.url == spec.exchange_url:
            return b'{"token":"ACQUIRED-TOKEN-SENTINEL"}', 200, "application/json"
        return _EMPTY_SERIES, 200, "application/json"

    monkeypatch.setattr(recorder, "HttpClient", lambda: _client(sender))
    args = [
        "--provider",
        _PROVIDER_ID,
        "--product",
        "stage_daily_mean",
        "--variant",
        "1",
        "--start",
        "1900-01-03",
        "--end",
        "1900-01-05",
        "--out-dir",
        str(tmp_path),
        "--name",
        "rejection",
    ]
    for station in stations:
        args.extend(("--station", station))
    assert recorder.main(args) == 1
    captured = capsys.readouterr()
    assert "TEST_PASSWORD" in captured.err
    assert "HTTP 401" in captured.err
    assert "recording failed" in captured.err
    recordings = tuple(tmp_path.glob("*.recording.json"))
    assert len(recordings) == len(stations) - 1
    assert len(calls) == (1 if len(stations) == 1 else 3)
    retained = captured.out + captured.err + "".join(path.read_text() for path in recordings)
    for secret in ("REJECTED-PASSWORD-SENTINEL", "ACQUIRED-TOKEN-SENTINEL"):
        assert secret not in retained
    assert "no source exchange was issued" not in captured.out


def test_recording_main_retains_not_found_response_without_error_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider,
) -> None:
    _install_declared_provider(
        monkeypatch,
        synthetic_provider,
        required_credentials=("SYNTH_API_KEY",),
        credential_headers=(CredentialHeaderBinding("SYNTH_API_KEY", "X-API-Key", (_ORIGIN,)),),
    )
    monkeypatch.setenv("SYNTH_API_KEY", _SECRET)
    not_found_body = b'{"error":"not found"}'

    def sender(request, timeout_seconds):
        del request, timeout_seconds
        return not_found_body, 404, "application/json"

    monkeypatch.setattr(recorder, "HttpClient", lambda: _client(sender))
    assert (
        recorder.main(
            [
                "--provider",
                _PROVIDER_ID,
                "--station",
                "S1",
                "--product",
                "stage_daily_mean",
                "--variant",
                "1",
                "--start",
                "2025-07-10",
                "--end",
                "2025-07-12",
                "--out-dir",
                str(tmp_path),
                "--name",
                "not_found",
            ]
        )
        == 0
    )
    (written,) = tuple(tmp_path.glob("*.recording.json"))
    retained = read_recording(written)
    assert retained.status_code == 404
    assert retained.content == not_found_body
    assert _SECRET not in written.read_text()


@pytest.mark.parametrize("current_inventory", ["published", "empty"])
def test_recorder_routes_catalogue_owned_versions_through_real_provider_fetch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    current_inventory: str,
    synthetic_provider,
) -> None:
    """The recorder must compose source inventory before the versioned fetch stage."""
    _install_declared_provider(monkeypatch, synthetic_provider)
    sent: list[TransportRequest] = []

    def sender(request, timeout_seconds):
        del timeout_seconds
        sent.append(request)
        response = _source_response(request)
        if request.url.endswith("/Series") and current_inventory == "empty":
            return b'{"itemCount":0,"data":[]}', 200, "application/json"
        return response

    paths = record_observations(
        _PROVIDER_ID,
        ("S1",),
        ("stage_daily_mean",),
        "1900-01-03T00:00:00",
        "1900-01-05T00:00:00",
        tmp_path,
        "catalogue_version",
        transport=_client(sender),
    )
    assert [request.url for request in sent] == [f"{_ORIGIN}/api/v1/Series", f"{_ORIGIN}/api/v1/Observations"]
    assert (sent[1].params or {})["variant"] == "1"
    assert len(paths) == 2
    captured = read_recording(paths[1])
    assert read_recording(paths[0]).request.parameters == {"station_id": "S1", "product_id": "stage_daily_mean"}
    assert captured.request.parameters["variant"] == "1"
    assert captured.content == _EMPTY_SERIES
    assert captured.status_code == 200


def test_recorder_explicit_unknown_version_is_sent_without_catalogue_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider,
) -> None:
    _install_declared_provider(monkeypatch, synthetic_provider)
    sent: list[TransportRequest] = []
    body = b"source reports no such version"

    def sender(request, timeout_seconds):
        del timeout_seconds
        sent.append(request)
        return body, 404, "text/plain"

    (written,) = record_observations(
        _PROVIDER_ID,
        ("S1",),
        ("stage_daily_mean",),
        "1900-01-03",
        "1900-01-05",
        tmp_path,
        "explicit_version",
        transport=_client(sender),
        variants=("99999",),
    )
    assert len(sent) == 1
    assert (sent[0].params or {})["variant"] == "99999"
    captured = read_recording(written)
    assert captured.request.parameters["variant"] == "99999"
    assert captured.status_code == 404
    assert captured.content == body


@pytest.mark.parametrize(
    "body,status",
    [
        (b'{"itemCount":0,"data":[]}', 200),
        (b'{"itemCount":1,"data":[{}]}', 200),
        (b"source reports no such station", 404),
    ],
)
def test_recorder_without_established_or_explicit_version_never_invents_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    body: bytes,
    status: int,
    synthetic_provider,
) -> None:
    """Authored absent/malformed inventory controls permit discovery, never a preferred version."""
    _install_declared_provider(monkeypatch, synthetic_provider)
    sent: list[TransportRequest] = []

    def inventory_only(request, timeout_seconds):
        del timeout_seconds
        sent.append(request)
        assert request.url == f"{_ORIGIN}/api/v1/Series"
        assert dict(request.params or {}) == {"station_id": "S-unknown", "product_id": "stage_daily_mean"}
        return body, status, "application/json" if status == 200 else "text/plain"

    (written,) = record_observations(
        _PROVIDER_ID,
        ("S-unknown",),
        ("stage_daily_mean",),
        "1900-01-03",
        "1900-01-05",
        tmp_path,
        "no_version",
        transport=_client(inventory_only),
    )
    assert len(sent) == 1
    assert tuple(tmp_path.glob("*.recording.json")) == (written,)
    captured = read_recording(written)
    assert captured.content == body
    assert captured.status_code == status
    assert "variant" not in captured.request.parameters


def _dual_tier_policy() -> PublisherServicePolicy:
    return PublisherServicePolicy(
        service_id=f"{_PROVIDER_ID}.api",
        host_origins=(_ORIGIN,),
        operations=("observations",),
        recommendations=OperatingRecommendation(0.1, 4),
        anonymous_recommendations=OperatingRecommendation(0.5, 1),
    )


@pytest.mark.parametrize(
    ("env_value", "file_value", "expected_header", "expected_tier"),
    [
        (None, None, None, AuthTier.ANONYMOUS),
        ("", "file-key-sentinel", None, AuthTier.ANONYMOUS),
        (None, "file-key-sentinel", "file-key-sentinel", AuthTier.KEYED),
        ("env-key-sentinel", "file-key-sentinel", "env-key-sentinel", AuthTier.KEYED),
    ],
)
def test_recording_main_optional_credential_resolution_and_tier(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider,
    env_value: str | None,
    file_value: str | None,
    expected_header: str | None,
    expected_tier: AuthTier,
) -> None:
    _install_declared_provider(
        monkeypatch,
        synthetic_provider,
        optional_credentials=("SYNTH_OPT_KEY",),
        credential_headers=(CredentialHeaderBinding("SYNTH_OPT_KEY", "X-Api-Key", (_ORIGIN,)),),
        service_policies=(_dual_tier_policy(),),
    )
    monkeypatch.delenv("SYNTH_OPT_KEY", raising=False)
    if env_value is not None:
        monkeypatch.setenv("SYNTH_OPT_KEY", env_value)
    env_file = tmp_path / ".env"
    if file_value is not None:
        env_file.write_text(f"SYNTH_OPT_KEY={file_value}\n", encoding="utf-8")

    observed_tiers: list[AuthTier] = []
    original_resolve = recorder.resolve_service_policy

    def tracking_resolve(*args, **kwargs):
        observed_tiers.append(kwargs["auth_tier"])
        return original_resolve(*args, **kwargs)

    monkeypatch.setattr(recorder, "resolve_service_policy", tracking_resolve)

    seen_headers: list[dict[str, str]] = []

    def sender(request, timeout_seconds):
        del timeout_seconds
        seen_headers.append(dict(request.headers))
        return _source_response(request)

    monkeypatch.setattr(recorder, "HttpClient", lambda: _client(sender))
    out_dir = tmp_path / "recordings"
    args = [
        "--provider",
        _PROVIDER_ID,
        "--station",
        "S1",
        "--product",
        "stage_daily_mean",
        "--variant",
        "1",
        "--start",
        "1900-01-03",
        "--end",
        "1900-01-05",
        "--out-dir",
        str(out_dir),
        "--name",
        "optional_probe",
    ]
    if file_value is not None:
        args.extend(("--env-file", str(env_file)))

    assert recorder.main(args) == 0
    assert observed_tiers
    assert all(tier is expected_tier for tier in observed_tiers)
    assert len(seen_headers) == 1
    assert seen_headers[0].get("X-Api-Key") == expected_header
    (written,) = tuple(out_dir.glob("*.recording.json"))
    raw = written.read_text(encoding="utf-8")
    for secret in ("file-key-sentinel", "env-key-sentinel"):
        assert secret not in raw


@pytest.mark.parametrize("status_code", [401, 403])
@pytest.mark.parametrize("with_key", [True, False])
def test_recording_main_optional_credential_auth_failure_diagnostics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    synthetic_provider,
    status_code: int,
    with_key: bool,
) -> None:
    _install_declared_provider(
        monkeypatch,
        synthetic_provider,
        optional_credentials=("SYNTH_OPT_KEY",),
        credential_headers=(CredentialHeaderBinding("SYNTH_OPT_KEY", "X-Api-Key", (_ORIGIN,)),),
        service_policies=(_dual_tier_policy(),),
    )
    monkeypatch.delenv("SYNTH_OPT_KEY", raising=False)
    if with_key:
        monkeypatch.setenv("SYNTH_OPT_KEY", _SECRET)

    def sender(request, timeout_seconds):
        del request, timeout_seconds
        return f"denied {_SECRET}".encode(), status_code, "text/plain"

    monkeypatch.setattr(recorder, "HttpClient", lambda: _client(sender))
    exit_code = recorder.main(
        [
            "--provider",
            _PROVIDER_ID,
            "--station",
            "S1",
            "--product",
            "stage_daily_mean",
            "--variant",
            "1",
            "--start",
            "1900-01-03",
            "--end",
            "1900-01-05",
            "--out-dir",
            str(tmp_path),
            "--name",
            "optional_denied",
        ]
    )
    assert exit_code == 1
    captured = capsys.readouterr()
    assert f"HTTP {status_code}" in captured.err
    assert _SECRET not in captured.err
    if with_key:
        assert "rejected the credential" in captured.err
        assert "SYNTH_OPT_KEY" in captured.err
    else:
        assert "rejected the credential" not in captured.err
        assert "SYNTH_OPT_KEY" not in captured.err


@pytest.mark.parametrize("with_credentials", [True, False])
def test_record_observations_direct_optional_credential_tier_and_diagnostics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider,
    with_credentials: bool,
) -> None:
    _install_declared_provider(
        monkeypatch,
        synthetic_provider,
        optional_credentials=("SYNTH_OPT_KEY",),
        credential_headers=(CredentialHeaderBinding("SYNTH_OPT_KEY", "X-Api-Key", (_ORIGIN,)),),
        service_policies=(_dual_tier_policy(),),
    )
    observed_tiers: list[AuthTier] = []
    original_resolve = recorder.resolve_service_policy

    def tracking_resolve(*args, **kwargs):
        observed_tiers.append(kwargs["auth_tier"])
        return original_resolve(*args, **kwargs)

    monkeypatch.setattr(recorder, "resolve_service_policy", tracking_resolve)

    def sender(request, timeout_seconds):
        del request, timeout_seconds
        return b"forbidden", 403, "text/plain"

    creds = (CredentialHeader("X-Api-Key", _SECRET, (_ORIGIN,)),) if with_credentials else ()
    with pytest.raises(IssuePolicyError) as raised:
        record_observations(
            _PROVIDER_ID,
            ("S1",),
            ("stage_daily_mean",),
            "1900-01-03",
            "1900-01-05",
            tmp_path,
            "direct_optional",
            credentials=creds,
            transport=_client(sender),
            variants=("1",),
        )
    expected_tier = AuthTier.KEYED if with_credentials else AuthTier.ANONYMOUS
    assert observed_tiers == [expected_tier]
    (issue,) = raised.value.issues
    assert _SECRET not in repr(issue)
    if with_credentials:
        assert "rejected the credential" in issue.message
        assert "SYNTH_OPT_KEY" in issue.message
        assert issue.details.get("credential_variables") == ["SYNTH_OPT_KEY"]
    else:
        assert "rejected the credential" not in issue.message
        assert "SYNTH_OPT_KEY" not in issue.message
        assert "credential_variables" not in issue.details


def test_recording_main_mixed_required_and_optional_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider,
) -> None:
    _install_declared_provider(
        monkeypatch,
        synthetic_provider,
        required_credentials=("SYNTH_REQ_KEY",),
        optional_credentials=("SYNTH_OPT_KEY",),
        credential_headers=(
            CredentialHeaderBinding("SYNTH_REQ_KEY", "X-Req-Key", (_ORIGIN,)),
            CredentialHeaderBinding("SYNTH_OPT_KEY", "X-Opt-Key", (_ORIGIN,)),
        ),
    )
    monkeypatch.delenv("SYNTH_REQ_KEY", raising=False)
    monkeypatch.setenv("SYNTH_OPT_KEY", "opt-present")
    monkeypatch.setattr(
        recorder, "HttpClient", lambda: pytest.fail("transport constructed before required credential preflight")
    )
    out_dir = tmp_path / "recordings"
    base_args = [
        "--provider",
        _PROVIDER_ID,
        "--station",
        "S1",
        "--product",
        "stage_daily_mean",
        "--variant",
        "1",
        "--start",
        "1900-01-03",
        "--end",
        "1900-01-05",
        "--out-dir",
        str(out_dir),
        "--name",
        "mixed",
    ]
    with pytest.raises(FatalContractError, match="SYNTH_REQ_KEY"):
        recorder.main(base_args)

    monkeypatch.setenv("SYNTH_REQ_KEY", "req-present")
    monkeypatch.delenv("SYNTH_OPT_KEY", raising=False)
    seen_headers: list[dict[str, str]] = []

    def sender(request, timeout_seconds):
        del timeout_seconds
        seen_headers.append(dict(request.headers))
        return _source_response(request)

    monkeypatch.setattr(recorder, "HttpClient", lambda: _client(sender))
    assert recorder.main(base_args) == 0
    assert seen_headers[0]["X-Req-Key"] == "req-present"
    assert "X-Opt-Key" not in seen_headers[0]


def test_recording_main_explicit_cli_credential_override_diagnostics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    synthetic_provider,
) -> None:
    _install_declared_provider(monkeypatch, synthetic_provider)
    monkeypatch.setenv("CUSTOM_CLI_KEY", _SECRET)

    def sender(request, timeout_seconds):
        del request, timeout_seconds
        return b"denied", 403, "text/plain"

    monkeypatch.setattr(recorder, "HttpClient", lambda: _client(sender))
    exit_code = recorder.main(
        [
            "--provider",
            _PROVIDER_ID,
            "--station",
            "S1",
            "--product",
            "stage_daily_mean",
            "--variant",
            "1",
            "--start",
            "1900-01-03",
            "--end",
            "1900-01-05",
            "--credential-header",
            "X-Custom-Key",
            "--credential-env",
            "CUSTOM_CLI_KEY",
            "--credential-origin",
            _ORIGIN,
            "--out-dir",
            str(tmp_path),
            "--name",
            "explicit_cli",
        ]
    )
    assert exit_code == 1
    captured = capsys.readouterr()
    assert "rejected the credential" in captured.err
    assert "CUSTOM_CLI_KEY" in captured.err
    assert _SECRET not in captured.err
