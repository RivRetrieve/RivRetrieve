"""Source-independent public API integration tests for Italy (Lombardy) ARPA Lombardia (``it_lombardia``)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.request_policy import AuthTier, PolicyViolationError, RequestPolicy, ServicePolicyOverride
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.store.integrity import inspect_integrity
from rivretrieve._internal.transport import (
    HttpClient,
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


class _StubHttpClient:
    """Offline Transport stub injected via ``discovery.HttpClient`` (zero network calls)."""

    def __init__(self, handler: Callable[[TransportRequest, int], TransportResponse | Exception]) -> None:
        self._handler = handler
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        outcome = self._handler(request, len(self.requests))
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def close(self) -> None:
        return None


def _json_response(request: TransportRequest, body: object, *, status_code: int = 200) -> TransportResponse:
    return TransportResponse(
        content=json.dumps(body).encode("utf-8"),
        status_code=status_code,
        retrieved_at=datetime(2026, 12, 31, 9, 0, 0, tzinfo=UTC),
        content_type="application/json",
        url=request.url,
        request_parameters=dict(request.params or {}),
        attempts=1,
    )


def test_public_discovery_policy_and_lazy_import_boundary(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("IT_LOMBARDIA_APP_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)

    providers = rr.providers()
    row = providers.filter(providers["provider_id"] == "it_lombardia")
    assert row.height == 1
    assert row["required_credentials"].to_list() == [[]]
    assert row["optional_credentials"].to_list() == [["IT_LOMBARDIA_APP_TOKEN"]]
    assert row["access"].to_list() == ["open (anonymous)"]

    monkeypatch.setenv("IT_LOMBARDIA_APP_TOKEN", "test-lombardia-token")
    keyed_row = rr.providers().filter(pl.col("provider_id") == "it_lombardia")
    assert keyed_row["access"].to_list() == ["open (keyed)"]
    monkeypatch.delenv("IT_LOMBARDIA_APP_TOKEN", raising=False)

    products = rr.products(provider="it_lombardia")
    assert set(products) == {
        "stage_validated",
        "stage_live",
        "discharge_validated",
        "discharge_live",
    }

    selection = rr.find(provider="it_lombardia")
    frame = rr.as_frame(selection)
    assert frame["station_id"].n_unique() == 80
    assert frame.height == 230

    meta = rr.metadata(selection, extra=True)
    assert meta.height == 80
    assert {"station_name", "provincia", "quota"} <= set(meta.columns)

    anon_policy = rr.policy("it_lombardia", auth_tier=AuthTier.ANONYMOUS)
    assert len(anon_policy.services) == 1
    svc_anon = anon_policy.services[0]
    assert svc_anon.service_id == "it_lombardia.socrata"
    assert svc_anon.minimum_interval_seconds == pytest.approx(1.15)
    assert svc_anon.max_in_flight == 1

    keyed_policy = rr.policy("it_lombardia", auth_tier=AuthTier.KEYED)
    assert len(keyed_policy.services) == 1
    svc_keyed = keyed_policy.services[0]
    assert svc_keyed.minimum_interval_seconds == pytest.approx(1.0)
    assert svc_keyed.max_in_flight == 2

    for tier in (AuthTier.ANONYMOUS, AuthTier.KEYED):
        with pytest.raises(PolicyViolationError):
            rr.policy(
                "it_lombardia",
                auth_tier=tier,
                policy=RequestPolicy(
                    services={"it_lombardia.socrata": ServicePolicyOverride(minimum_interval_seconds=0.5)}
                ),
            )

    src_root = Path(__file__).resolve().parents[1] / "src"
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing_pythonpath}" if existing_pythonpath else str(src_root)
    script = f"""
from pathlib import Path
import sys
import rivretrieve as rr

src_root = Path({str(src_root)!r}).resolve()
assert Path(rr.__file__).resolve().is_relative_to(src_root), f"Imported wrong checkout: {{rr.__file__}}"
rr.providers()
rr.policy("it_lombardia")
sel = rr.find(provider="it_lombardia")
assert rr.as_frame(sel).height == 230
rr.metadata(sel, extra=True)
rr.metadata_fields("it_lombardia")
rr.describe("it_lombardia")
rr.provenance("it_lombardia")
assert "rivretrieve._internal.providers.it_lombardia.plugin" in sys.modules
for mod in (
    "rivretrieve._internal.providers.it_lombardia.config",
    "rivretrieve._internal.providers.it_lombardia.fetch",
    "rivretrieve._internal.providers.it_lombardia.parse",
    "rivretrieve._internal.providers.it_lombardia.series",
    "rivretrieve._internal.providers.it_lombardia.origins",
    "rivretrieve._internal.providers.it_lombardia.catalogue_build",
    "rivretrieve._internal.providers.it_lombardia.generate_catalogue",
):
    assert mod not in sys.modules, f"Unexpected eager import: {{mod}}"
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        capture_output=True,
        check=False,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_public_fetch_validated_multidecade_annotations_and_cache_reuse(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_dir))

    # Station 818 (Gera Lario Fuentes): stage sensor 8112, discharge sensor 10797.
    def _handler(request: TransportRequest, _n: int) -> TransportResponse:
        url = request.url
        where = str((request.params or {}).get("$where", ""))
        rows: list[dict[str, object]] = []
        if url.endswith("/xubc-puka.json") and "2010-12-31" in where:
            rows.extend(
                [
                    {
                        ":id": "s-1",
                        "idsensore": "8112",
                        "data": "2010-12-31T23:50:00.000",
                        "valore": "107",
                        "stato": "1",
                    },
                    {
                        ":id": "s-2",
                        "idsensore": "8112",
                        "data": "2010-12-31T23:40:00.000",
                        "valore": "0",
                        "stato": "160",
                    },
                ]
            )
        elif url.endswith("/gsyu-uxt3.json") and "2011-01-01" in where:
            rows.append(
                {":id": "s-3", "idsensore": "8112", "data": "2011-01-01T00:00:00.000", "valore": "0", "stato": "7"}
            )
        elif url.endswith("/3e8b-w7ay.json") and "2021-01-01" in where:
            rows.append(
                {":id": "s-4", "idsensore": "8112", "data": "2021-01-01T00:00:00.000", "valore": "-64", "stato": "2"}
            )
        elif url.endswith("/3iu8-z7xf.json") and "2010-12-31" in where:
            rows.append(
                {":id": "q-1", "idsensore": "10797", "data": "2010-12-31T23:50:00.000", "valore": "150.5", "stato": "1"}
            )
        elif url.endswith("/rdbp-83r6.json") and "2011-01-01" in where:
            rows.append(
                {":id": "q-2", "idsensore": "10797", "data": "2011-01-01T00:00:00.000", "valore": "0", "stato": "201"}
            )
        elif url.endswith("/ujnt-2rtf.json") and "2021-01-01" in where:
            rows.append(
                {
                    ":id": "q-3",
                    "idsensore": "10797",
                    "data": "2021-01-01T00:00:00.000",
                    "valore": "125.654",
                    "stato": "1",
                }
            )
        return _json_response(request, rows)

    stub = _StubHttpClient(_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: stub)

    # Select stage_validated and discharge_validated separately so each product's explicit variant scope
    # stays single-product while both share the same on-disk store.
    sel_stage = rr.find(provider="it_lombardia", station="818", variant="stage_validated")
    sel_discharge = rr.find(provider="it_lombardia", station="818", variant="discharge_validated")
    res_stage = rr.fetch(sel_stage, start="2010-12-31", end="2021-01-01", cache="reuse")
    res_discharge = rr.fetch(sel_discharge, start="2010-12-31", end="2021-01-01", cache="reuse")

    seen_views = {req.url.rsplit("/", 1)[-1].removesuffix(".json") for req in stub.requests}
    assert seen_views == {"xubc-puka", "gsyu-uxt3", "3e8b-w7ay", "3iu8-z7xf", "rdbp-83r6", "ujnt-2rtf"}
    assert [issue for issue in res_stage.issues if issue.severity != "info"] == []
    assert [issue for issue in res_discharge.issues if issue.severity != "info"] == []

    stage_rows = res_stage.data.sort("time")
    assert stage_rows["value"].to_list() == pytest.approx([1.07, 0.0, -0.64])
    assert stage_rows["unit"].unique().to_list() == ["m"]
    assert stage_rows["time_zone"].unique().to_list() == ["+01:00"]

    q_rows = res_discharge.data.sort("time")
    assert q_rows["value"].to_list() == pytest.approx([150.5, 125.654])
    assert q_rows["unit"].unique().to_list() == ["m3/s"]
    assert q_rows["time_zone"].unique().to_list() == ["+01:00"]

    # Measured rows carry verbatim stato in to_polars(annotations=True) (unmeasured codes 160 & 201 excluded).
    stage_measured = res_stage.to_polars(annotations=True).sort("time")
    assert stage_measured.height == 3
    assert stage_measured["stato"].to_list() == ["1", "7", "2"]

    q_measured = res_discharge.to_polars(annotations=True).sort("time")
    assert q_measured.height == 2
    assert q_measured["stato"].to_list() == ["1", "1"]

    # rr.annotations(result) reports unmeasured_count=1 each; direct schema table preserves measured=False slots.
    assert rr.annotations(res_stage).filter(pl.col("schema") == "it_lombardia.validated_observation")[
        "unmeasured_count"
    ].to_list() == [1]
    assert rr.annotations(res_discharge).filter(pl.col("schema") == "it_lombardia.validated_observation")[
        "unmeasured_count"
    ].to_list() == [1]
    stage_slots = rr.annotations(res_stage, schema="it_lombardia.validated_observation")
    assert stage_slots.filter(~pl.col("measured"))["stato"].to_list() == ["160"]
    q_slots = rr.annotations(res_discharge, schema="it_lombardia.validated_observation")
    assert q_slots.filter(~pl.col("measured"))["stato"].to_list() == ["201"]

    # Store integrity + zero-HTTP cache="reuse" hit.
    inspect_integrity(StoreRoot(cache_dir / "it_lombardia" / "store"), ProviderId("it_lombardia"))

    offline_stub = _StubHttpClient(lambda req, _n: AssertionError(f"Expected cache hit without HTTP call: {req}"))
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: offline_stub)
    cached_stage = rr.fetch(sel_stage, start="2010-12-31", end="2021-01-01", cache="reuse")
    cached_q = rr.fetch(sel_discharge, start="2010-12-31", end="2021-01-01", cache="reuse")
    assert len(offline_stub.requests) == 0
    assert cached_stage.data.sort("time").equals(stage_rows)
    assert cached_q.data.sort("time").equals(q_rows)
    assert (
        rr.annotations(cached_stage, schema="it_lombardia.validated_observation")
        .sort("time")
        .equals(stage_slots.sort("time"))
    )
    assert (
        rr.annotations(cached_q, schema="it_lombardia.validated_observation").sort("time").equals(q_slots.sort("time"))
    )


def test_public_fetch_live_cross_product_batching_sentinels_and_annotations(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # Station 871 (Olginate S.Maria Lavello): stage sensor 8383, discharge sensor 10805.
    live_rows = [
        # Genuine negative stage (-999 cm = -9.99 m) under VA is retained on stage_live.
        {
            ":id": "l-1",
            "idsensore": "8383",
            "data": "2026-12-29T00:00:00.000",
            "valore": "-999",
            "stato": "VA",
            "idoperatore": "1",
        },
        # Legend missing sentinel (-9999) masked on stage_live.
        {
            ":id": "l-2",
            "idsensore": "8383",
            "data": "2026-12-29T00:10:00.000",
            "valore": "-9999",
            "stato": "VA",
            "idoperatore": "1",
        },
        # NA status masked on stage_live.
        {
            ":id": "l-3",
            "idsensore": "8383",
            "data": "2026-12-29T00:20:00.000",
            "valore": "-999",
            "stato": "NA",
            "idoperatore": "1",
        },
        # Valid live discharge retained.
        {
            ":id": "l-4",
            "idsensore": "10805",
            "data": "2026-12-29T00:00:00.000",
            "valore": "142.3",
            "stato": "VA",
            "idoperatore": "1",
        },
        # -999 under VA masked on discharge_live ONLY.
        {
            ":id": "l-5",
            "idsensore": "10805",
            "data": "2026-12-29T00:10:00.000",
            "valore": "-999",
            "stato": "VA",
            "idoperatore": "1",
        },
    ]

    stub = _StubHttpClient(lambda req, _n: _json_response(req, live_rows))
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: stub)

    # Both live products (stage_live + discharge_live) share statistic="mean", so one selection fetches both cleanly.
    sel = rr.find(provider="it_lombardia", station="871", statistic="mean")
    result = rr.fetch(sel, start="2026-12-29", end="2026-12-29", cache="bypass")
    assert [issue for issue in result.issues if issue.severity != "info"] == []

    # Cross-product batching packs stage_live + discharge_live into ONE 647i-nhxk request with idoperatore = '1'.
    assert len(stub.requests) == 1
    req = stub.requests[0]
    assert req.url.endswith("/647i-nhxk.json")
    where = str((req.params or {}).get("$where", ""))
    assert "idoperatore = '1'" in where
    assert "8383" in where and "10805" in where

    stage_df = result.data.filter(pl.col("product_id") == "stage_live")
    assert stage_df["value"].to_list() == pytest.approx([-9.99])
    assert stage_df["unit"].to_list() == ["m"]

    q_df = result.data.filter(pl.col("product_id") == "discharge_live")
    assert q_df["value"].to_list() == pytest.approx([142.3])
    assert q_df["unit"].to_list() == ["m3/s"]

    series_df = rr.series(result)
    assert set(series_df["statistic"].to_list()) == {"mean"}

    measured_ann = result.to_polars(annotations=True)
    assert measured_ann.height == 2
    assert set(measured_ann["stato"].to_list()) == {"VA"}
    assert set(measured_ann["idoperatore"].to_list()) == {"1"}

    live_slots = rr.annotations(result, schema="it_lombardia.live_observation")
    assert live_slots.height == 5
    assert live_slots.filter(~pl.col("measured")).height == 3


def test_public_fetch_optional_app_token_header_and_policy_tier(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    sel = rr.find(provider="it_lombardia", station="916", variant="stage_validated")

    sample = [
        {":id": "r-1", "idsensore": "8394", "data": "2024-01-01T00:00:00.000", "valore": "-51", "stato": "1"},
    ]

    for token_value, expected_header, expected_interval, expected_in_flight in (
        (None, None, 1.15, 1),
        ("secret-socrata-app-token", "secret-socrata-app-token", 1.0, 2),
    ):
        monkeypatch.delenv("IT_LOMBARDIA_APP_TOKEN", raising=False)
        if token_value is not None:
            monkeypatch.setenv("IT_LOMBARDIA_APP_TOKEN", token_value)

        observed_headers: list[dict[str, str]] = []

        def _sender(request, timeout_seconds, _rows=sample, _headers=observed_headers):
            del timeout_seconds
            _headers.append(dict(request.headers))
            return json.dumps(_rows).encode("utf-8"), 200, "application/json"

        def _make_client(*args, _sender=_sender, **kwargs):
            del args
            return HttpClient(sender=_sender, sleeper=lambda _: None, **kwargs)

        monkeypatch.setattr(discovery, "HttpClient", _make_client)

        active_policy = rr.policy("it_lombardia").services[0]
        assert active_policy.minimum_interval_seconds == pytest.approx(expected_interval)
        assert active_policy.max_in_flight == expected_in_flight

        res = rr.fetch(sel, start="2024-01-01", end="2024-01-01", cache="bypass")
        assert res.data["value"].to_list() == pytest.approx([-0.51])
        assert len(observed_headers) == 1
        assert observed_headers[0].get("X-App-Token") == expected_header


def test_public_fetch_keyset_pagination_empty_windows_and_failure_isolation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # 1. Multi-page :id keyset pagination through public rr.fetch(...) with page_size=2.
    p1 = [
        {":id": "id-1", "idsensore": "8394", "data": "2024-01-01T00:00:00.000", "valore": "-51", "stato": "1"},
        {":id": "id-2", "idsensore": "8394", "data": "2024-01-01T00:10:00.000", "valore": "0", "stato": "160"},
    ]
    p2 = [
        {":id": "id-3", "idsensore": "8394", "data": "2024-01-01T00:20:00.000", "valore": "0", "stato": "7"},
    ]
    page_stub = _StubHttpClient(
        lambda req, _n: _json_response(req, p2 if ":id > 'id-2'" in str((req.params or {}).get("$where", "")) else p1)
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: page_stub)

    sel_916 = rr.find(provider="it_lombardia", station="916", variant="stage_validated")
    paged = rr.fetch(
        sel_916,
        start="2024-01-01",
        end="2024-01-01",
        cache="bypass",
        policy=RequestPolicy(services={"it_lombardia.socrata": ServicePolicyOverride(page_size=2)}),
    )
    assert len(page_stub.requests) == 2
    assert paged.data.sort("time")["value"].to_list() == pytest.approx([-0.51, 0.0])
    slots = rr.annotations(paged, schema="it_lombardia.validated_observation").sort("time")
    assert slots["measured"].to_list() == [True, False, True]
    assert slots["stato"].to_list() == ["1", "160", "7"]

    # 2. Pre-1998 collapsed archive query & pre-retention 647i-nhxk [] settle cleanly as EMPTY + COMPLETE.
    empty_stub = _StubHttpClient(lambda req, _n: _json_response(req, []))
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: empty_stub)

    sel_empty = rr.find(provider="it_lombardia", station="818", quantity="stage")
    empty_res = rr.fetch(sel_empty, start="1995-01-01", end="1997-12-31", cache="bypass")
    assert empty_res.data.is_empty()
    assert [issue for issue in empty_res.issues if issue.severity != "info"] == []
    assert {o.product_id: o.status for o in empty_res.outcomes} == {
        "stage_validated": OutcomeStatus.EMPTY,
        "stage_live": OutcomeStatus.EMPTY,
    }
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in empty_res.inventories)
    # Pre-1998 validated archive collapsed into 1 xubc-puka query.
    assert sum(1 for req in empty_stub.requests if req.url.endswith("/xubc-puka.json")) == 1

    # 3. Failure isolation: transport failure on one batch does not corrupt an independent successful batch.
    # Use batch_size=1 so station 916 (8394) and station 887 (8158) execute in separate requests.
    def _mixed_handler(request: TransportRequest, _n: int) -> TransportResponse | Exception:
        where = str((request.params or {}).get("$where", ""))
        if "'8158'" in where:
            return TransportFailure(
                request,
                TransportFailureReason.HTTP_STATUS,
                attempts=1,
                status_code=400,
            )
        return _json_response(
            request,
            [{":id": "ok-1", "idsensore": "8394", "data": "2024-01-01T00:00:00.000", "valore": "120", "stato": "1"}],
        )

    iso_stub = _StubHttpClient(_mixed_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: iso_stub)

    sel_two = rr.pick(
        rr.find(provider="it_lombardia", variant="stage_validated"),
        station=["916", "887"],
    )
    iso_res = rr.fetch(
        sel_two,
        start="2024-01-01",
        end="2024-01-01",
        cache="bypass",
        policy=RequestPolicy(services={"it_lombardia.socrata": ServicePolicyOverride(batch_size=1)}),
        on_issue="ignore",
    )
    assert iso_res.data["station_id"].to_list() == ["916"]
    assert iso_res.data["value"].to_list() == pytest.approx([1.2])
    by_station = {o.station_id: o.status for o in iso_res.outcomes}
    assert by_station["916"] is OutcomeStatus.SUCCESS
    assert by_station["887"] is OutcomeStatus.FAILED
    assert any(issue.severity == "error" for issue in iso_res.issues)

    # 4. Cursor cycle on one station leaves another independent station's observations intact (no partial rows leaked).
    def _cycle_iso_handler(request: TransportRequest, _n: int) -> TransportResponse:
        where = str((request.params or {}).get("$where", ""))
        if "'8158'" in where:
            return _json_response(
                request,
                [
                    {
                        ":id": "cyc-1",
                        "idsensore": "8158",
                        "data": "2024-01-01T00:00:00.000",
                        "valore": "10",
                        "stato": "1",
                    },
                    {
                        ":id": "cyc-2",
                        "idsensore": "8158",
                        "data": "2024-01-01T00:10:00.000",
                        "valore": "20",
                        "stato": "1",
                    },
                ],
            )
        return _json_response(
            request,
            [{":id": "ok-2", "idsensore": "8394", "data": "2024-01-01T00:00:00.000", "valore": "85", "stato": "1"}],
        )

    cyc_stub = _StubHttpClient(_cycle_iso_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: cyc_stub)

    cyc_res = rr.fetch(
        sel_two,
        start="2024-01-01",
        end="2024-01-01",
        cache="bypass",
        policy=RequestPolicy(services={"it_lombardia.socrata": ServicePolicyOverride(batch_size=1, page_size=2)}),
        on_issue="ignore",
    )
    assert cyc_res.data["station_id"].to_list() == ["916"]
    assert cyc_res.data["value"].to_list() == pytest.approx([0.85])
    cyc_status = {o.station_id: o.status for o in cyc_res.outcomes}
    assert cyc_status["916"] is OutcomeStatus.SUCCESS
    assert cyc_status["887"] is OutcomeStatus.UNRESOLVED
    assert any(issue.code == "source.acquisition_incomplete" for issue in cyc_res.issues)


def test_public_fetch_empty_window_hits_cache_reuse_with_zero_http_calls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_dir))

    first_stub = _StubHttpClient(lambda req, _n: _json_response(req, []))
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: first_stub)

    sel = rr.find(provider="it_lombardia", station="916", variant="stage_validated")
    first = rr.fetch(sel, start="2024-02-01", end="2024-02-01", cache="reuse")
    assert first.data.is_empty()
    assert [o.status for o in first.outcomes] == [OutcomeStatus.EMPTY]
    assert len(first_stub.requests) == 1

    inspect_integrity(StoreRoot(cache_dir / "it_lombardia" / "store"), ProviderId("it_lombardia"))

    offline_stub = _StubHttpClient(lambda req, _n: AssertionError(f"Expected empty-window cache hit: {req}"))
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: offline_stub)
    second = rr.fetch(sel, start="2024-02-01", end="2024-02-01", cache="reuse")
    assert len(offline_stub.requests) == 0
    assert second.data.is_empty()
    assert [o.status for o in second.outcomes] == [OutcomeStatus.EMPTY]


def test_public_fetch_live_batch_isolates_malformed_station_across_pages(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # Stations 916 (stage sensor 8394) and 887 (stage sensor 8158) pack into one batched 647i-nhxk
    # chain when page_size=1000 (row_budget=800 >= 2 * 288). Page 1 is full (1000 rows) and valid
    # for both; page 2 contains an undocumented live stato code for 887 only.
    page1 = [
        {
            ":id": f"row-{idx:04d}",
            "idsensore": "8394" if idx % 2 == 0 else "8158",
            "data": f"2026-12-29T{(idx // 60) % 24:02d}:{idx % 60:02d}:00.000",
            "valore": "100" if idx % 2 == 0 else "200",
            "stato": "VA",
            "idoperatore": "1",
        }
        for idx in range(1000)
    ]
    page2 = [
        {
            ":id": "row-1000",
            "idsensore": "8394",
            "data": "2026-12-29T23:50:00.000",
            "valore": "110",
            "stato": "VA",
            "idoperatore": "1",
        },
        {
            ":id": "row-1001",
            "idsensore": "8158",
            "data": "2026-12-29T23:50:00.000",
            "valore": "210",
            "stato": "ZZ",
            "idoperatore": "1",
        },
    ]

    def _handler(request: TransportRequest, _n: int) -> TransportResponse:
        where = str((request.params or {}).get("$where", ""))
        assert "'8158'" in where and "'8394'" in where
        return _json_response(request, page2 if ":id > 'row-0999'" in where else page1)

    stub = _StubHttpClient(_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: stub)

    sel = rr.pick(rr.find(provider="it_lombardia", variant="stage_live"), station=["916", "887"])
    res = rr.fetch(
        sel,
        start="2026-12-29",
        end="2026-12-29",
        cache="bypass",
        policy=RequestPolicy(services={"it_lombardia.socrata": ServicePolicyOverride(batch_size=25, page_size=1000)}),
        on_issue="ignore",
    )

    assert len(stub.requests) == 2
    assert res.data["station_id"].unique().to_list() == ["916"]
    assert res.data.height == 501
    assert res.data.sort("time")["value"][-1] == pytest.approx(1.1)
    outcomes_by_station = {sid: [o.status for o in res.outcomes if o.station_id == sid] for sid in ("916", "887")}
    assert outcomes_by_station["916"]
    assert all(status is OutcomeStatus.SUCCESS for status in outcomes_by_station["916"])
    assert outcomes_by_station["887"] == [OutcomeStatus.FAILED]
    assert any(issue.code == "source.unsupported_structure" for issue in res.issues)


def test_public_fetch_payload_level_malformed_json_reports_failed_without_inventory_unresolved(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    def _raw_handler(request: TransportRequest, _n: int) -> TransportResponse:
        return TransportResponse(
            content=b"{not json",
            status_code=200,
            retrieved_at=datetime(2026, 12, 31, 9, 0, 0, tzinfo=UTC),
            content_type="application/json",
            url=request.url,
            request_parameters=dict(request.params or {}),
            attempts=1,
        )

    stub = _StubHttpClient(_raw_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: stub)

    sel = rr.find(provider="it_lombardia", station="871", variant="stage_validated")
    res = rr.fetch(sel, start="2024-01-01", end="2024-01-02", cache="bypass", on_issue="ignore")

    assert res.data.is_empty()
    assert [o.status for o in res.outcomes] == [OutcomeStatus.FAILED]
    assert "not valid UTF-8 JSON" in (res.outcomes[0].reason or "")
    assert any(issue.code == "source.unsupported_structure" for issue in res.issues)
    assert all(issue.code != "source.inventory_unresolved" for issue in res.issues)
