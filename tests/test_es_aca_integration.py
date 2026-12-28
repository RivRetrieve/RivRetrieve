"""Source-independent public API integration tests for Spain (Catalonia) ACA (``es_aca``)."""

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
from rivretrieve._internal.providers.es_aca.series import response_series
from rivretrieve._internal.request_policy import PolicyViolationError, RequestPolicy, ServicePolicyOverride
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus, RequestedSelector
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.store.integrity import inspect_integrity
from rivretrieve._internal.transport import (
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
        retrieved_at=datetime(2026, 12, 22, 18, 0, 0, tzinfo=UTC),
        content_type="application/json",
        url=request.url,
        request_parameters=dict(request.params or {}),
        attempts=1,
    )


def test_public_discovery_policy_and_lazy_import_boundary() -> None:
    providers = rr.providers()
    row = providers.filter(providers["provider_id"] == "es_aca")
    assert row.height == 1
    assert row["required_credentials"].to_list() == [[]]
    assert row["optional_credentials"].to_list() == [[]]
    assert row["access"].to_list() == ["open"]

    products = rr.products(provider="es_aca")
    assert set(products) == {
        "daily_discharge",
        "daily_stage",
        "5min_discharge",
        "5min_stage",
    }

    selection = rr.find(provider="es_aca")
    frame = rr.as_frame(selection)
    assert frame["station_id"].n_unique() == 91
    assert frame.height == 310
    meta = rr.metadata(selection, extra=True)
    assert meta.height == 91

    policy = rr.policy("es_aca")
    by_svc = {svc.service_id: svc for svc in policy.services}
    assert set(by_svc) == {"es_aca.socrata", "es_aca.sig_wfs"}
    socrata = by_svc["es_aca.socrata"]
    assert socrata.operations == ("observations", "catalogue_capture")
    assert socrata.minimum_interval_seconds == pytest.approx(1.15)
    assert socrata.max_in_flight == 1
    assert by_svc["es_aca.sig_wfs"].operations == ("catalogue_capture",)

    with pytest.raises(PolicyViolationError):
        rr.policy(
            "es_aca",
            policy=RequestPolicy(services={"es_aca.socrata": ServicePolicyOverride(minimum_interval_seconds=0.5)}),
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
sel = rr.find(provider="es_aca")
assert rr.as_frame(sel).height == 310
assert "rivretrieve._internal.providers.es_aca.declaration" in sys.modules
for mod in (
    "rivretrieve._internal.providers.es_aca.config",
    "rivretrieve._internal.providers.es_aca.fetch",
    "rivretrieve._internal.providers.es_aca.parse",
    "rivretrieve._internal.providers.es_aca.series",
    "rivretrieve._internal.providers.es_aca.annotations",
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


def test_public_fetch_daily_joint_parallel_1n_duplicates_annotations_and_cache_reuse(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    def _handler(request: TransportRequest, _n: int) -> TransportResponse:
        assert request.url.endswith("/hprm-xuw7.json")
        where = str((request.params or {}).get("$where", ""))
        rows: list[dict[str, object]] = []
        if "EA089" in where and "Cabal riu" in where:
            rows.extend(
                [
                    {
                        ":id": "d-1",
                        "dia": "2018-05-15T00:00:00.000",
                        "codi_estacio": "EA089",
                        "tipus_variable": "Cabal riu",
                        "codi_variable": "4343824",
                        "descripcio_variable": "EA089_Cabal riu Tordera",
                        "nivell_qualitat": "NQ_REV1",
                        "valor": "8.846",
                        "unitat_mesura": "m³/s",
                    },
                    {
                        ":id": "d-2",
                        "dia": "2018-05-15T00:00:00.000",
                        "codi_estacio": "EA089",
                        "tipus_variable": "Cabal riu",
                        "codi_variable": "4343824",
                        "descripcio_variable": "EA089_Cabal riu Tordera",
                        "nivell_qualitat": "NQ_REV1",
                        "valor": "8.846",
                        "unitat_mesura": "m³/s",
                    },
                ]
            )
        if "EA089" in where and "Nivell riu" in where:
            rows.append(
                {
                    ":id": "d-3",
                    "dia": "2018-05-15T00:00:00.000",
                    "codi_estacio": "EA089",
                    "tipus_variable": "Nivell riu",
                    "codi_variable": "4343825",
                    "descripcio_variable": "EA089_Nivell riu Tordera",
                    "nivell_qualitat": "NQ_REV0",
                    "valor": "0.551",
                    "unitat_mesura": "m",
                }
            )
        if "EA012" in where and "Cabal riu" in where:
            rows.append(
                {
                    ":id": "d-3b",
                    "dia": "2018-05-15T00:00:00.000",
                    "codi_estacio": "EA012",
                    "tipus_variable": "Cabal riu",
                    "codi_variable": "4140592",
                    "descripcio_variable": "EA012_Cabal riu Muga",
                    "nivell_qualitat": "NQ_REV1",
                    "valor": "1.250",
                    "unitat_mesura": "m³/s",
                }
            )
        if "EA012" in where and "Nivell riu" in where:
            rows.extend(
                [
                    {
                        ":id": "d-4",
                        "dia": "2018-05-15T00:00:00.000",
                        "codi_estacio": "EA012",
                        "tipus_variable": "Nivell riu",
                        "codi_variable": "4140593",
                        "descripcio_variable": "EA012_Nivell riu Muga",
                        "nivell_qualitat": "NQ_REV1",
                        "valor": "0.312",
                        "unitat_mesura": "m",
                    },
                    {
                        ":id": "d-5",
                        "dia": "2018-05-15T00:00:00.000",
                        "codi_estacio": "EA012",
                        "tipus_variable": "Nivell riu",
                        "codi_variable": "4140594",
                        "descripcio_variable": "EA012_Nivell escala peixos",
                        "nivell_qualitat": None,
                        "valor": "0.145",
                        "unitat_mesura": "m",
                    },
                ]
            )
        return _json_response(request, rows)

    stub = _StubHttpClient(_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: stub)

    sel = rr.pick(rr.find(provider="es_aca", frequency="P1D"), station=["EA089", "EA012"])
    result = rr.fetch(sel, start="2018-05-15", end="2018-05-15", cache="reuse")

    assert len(stub.requests) == 1
    assert result.data.height == 6
    assert result.data["time_zone"].unique().to_list() == ["unknown"]
    assert set(result.data["unit"].unique().to_list()) == {"m3/s", "m"}

    ea089_q = result.data.filter((pl.col("station_id") == "EA089") & (pl.col("product_id") == "daily_discharge"))
    assert ea089_q.height == 2
    assert ea089_q["value"].to_list() == pytest.approx([8.846, 8.846])

    series_df = rr.series(result)
    ea012_stage = series_df.filter((pl.col("station_id") == "EA012") & (pl.col("product_id") == "daily_stage"))
    assert set(ea012_stage["variant"].to_list()) == {"4140593", "4140594"}

    ann_catalog = rr.annotations(result)
    assert ann_catalog.select("schema", "scope", "name").rows() == [
        ("es_aca.quality", "observation", "nivell_qualitat")
    ]
    annotated = result.to_polars(annotations=True)
    assert "nivell_qualitat" in annotated.columns
    ea012_ann = annotated.filter((pl.col("station_id") == "EA012") & (pl.col("product_id") == "daily_stage")).sort(
        "value"
    )
    assert ea012_ann["nivell_qualitat"].to_list() == [None, "NQ_REV1"]

    offline_stub = _StubHttpClient(lambda req, _n: AssertionError(f"Expected cache hit without HTTP call: {req}"))
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: offline_stub)
    cached = rr.fetch(sel, start="2018-05-15", end="2018-05-15", cache="reuse")
    assert len(offline_stub.requests) == 0
    assert cached.data.height == 6
    cached_ann = cached.to_polars(annotations=True)
    assert "nivell_qualitat" in cached_ann.columns
    cached_ea012_ann = cached_ann.filter(
        (pl.col("station_id") == "EA012") & (pl.col("product_id") == "daily_stage")
    ).sort("value")
    assert cached_ea012_ann["nivell_qualitat"].to_list() == [None, "NQ_REV1"]


def test_public_fetch_5min_cross_epoch_stitching_and_partial_failure_isolation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    def _epoch_handler(request: TransportRequest, _n: int) -> TransportResponse:
        if request.url.endswith("/mmzz-keb8.json"):
            return _json_response(
                request,
                [
                    {
                        ":id": "m-1",
                        "dia": "2009-12-31T00:00:00.000",
                        "hora": "23:55",
                        "codi_estacio": "EA089",
                        "tipus_variable": "Cabal riu",
                        "codi_variable": "4652827",
                        "descripcio_variable": "EA089_Cabal riu_BDX",
                        "nivell_qualitat": "NQ_REV1",
                        "valor": "1.200",
                        "unitat_mesura": "m³/s",
                    },
                    {
                        ":id": "m-2",
                        "dia": "2009-12-31T00:00:00.000",
                        "hora": "23:55",
                        "codi_estacio": "EA089",
                        "tipus_variable": "Nivell riu",
                        "codi_variable": "4652828",
                        "descripcio_variable": "EA089_Nivell riu_BDX",
                        "nivell_qualitat": "NQ_REV1",
                        "valor": "0.310",
                        "unitat_mesura": "m",
                    },
                ],
            )
        if request.url.endswith("/9evs-b5nk.json"):
            return _json_response(
                request,
                [
                    {
                        ":id": "n-1",
                        "dia": "2010-01-01T00:00:00.000",
                        "hora": "00:00",
                        "codi_estacio": "EA089",
                        "tipus_variable": "Cabal riu",
                        "codi_variable": "4652827",
                        "descripcio_variable": "EA089_Cabal riu_BDX",
                        "nivell_qualitat": "NQ_REV1",
                        "valor": "1.250",
                        "unitat_mesura": "m³/s",
                    },
                    {
                        ":id": "n-2",
                        "dia": "2010-01-01T00:00:00.000",
                        "hora": "00:00",
                        "codi_estacio": "EA089",
                        "tipus_variable": "Nivell riu",
                        "codi_variable": "4652828",
                        "descripcio_variable": "EA089_Nivell riu_BDX",
                        "nivell_qualitat": "NQ_REV1",
                        "valor": "0.320",
                        "unitat_mesura": "m",
                    },
                ],
            )
        raise AssertionError(f"Unexpected URL: {request.url}")

    epoch_stub = _StubHttpClient(_epoch_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: epoch_stub)
    sel_5min = rr.find(provider="es_aca", station="EA089", frequency="PT5M")
    res_5min = rr.fetch(sel_5min, start="2009-12-31", end="2010-01-01", cache="bypass")

    assert len(epoch_stub.requests) == 2
    assert res_5min.data.height == 4
    assert res_5min.data["time_zone"].unique().to_list() == ["unknown"]
    assert set(res_5min.data["unit"].unique().to_list()) == {"m3/s", "m"}
    q_5min = res_5min.data.filter(pl.col("product_id") == "5min_discharge").sort("time")
    assert q_5min["time"].to_list() == [datetime(2009, 12, 31, 23, 55), datetime(2010, 1, 1, 0, 0)]
    assert q_5min["series_id"].n_unique() == 1
    h_5min = res_5min.data.filter(pl.col("product_id") == "5min_stage").sort("time")
    assert h_5min["time"].to_list() == [datetime(2009, 12, 31, 23, 55), datetime(2010, 1, 1, 0, 0)]
    assert h_5min["series_id"].n_unique() == 1
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in res_5min.inventories)

    def _partial_handler(request: TransportRequest, _n: int) -> TransportResponse | Exception:
        where = str((request.params or {}).get("$where", ""))
        if "EA004" in where:
            return TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=503)
        return _json_response(
            request,
            [
                {
                    ":id": "p-1",
                    "dia": "2018-05-15T00:00:00.000",
                    "hora": "12:00",
                    "codi_estacio": "EA089",
                    "tipus_variable": "Cabal riu",
                    "codi_variable": "4652827",
                    "descripcio_variable": "EA089_Cabal riu_BDX",
                    "nivell_qualitat": "NQ_REV1",
                    "valor": "8.500",
                    "unitat_mesura": "m³/s",
                }
            ],
        )

    partial_stub = _StubHttpClient(_partial_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: partial_stub)
    sel_partial = rr.pick(
        rr.find(provider="es_aca", quantity="discharge", frequency="PT5M"),
        station=["EA004", "EA089"],
    )
    res_partial = rr.fetch(sel_partial, start="2018-05-15", end="2018-05-15", cache="bypass", on_issue="ignore")
    assert res_partial.data["station_id"].to_list() == ["EA089"]
    assert res_partial.data["value"].to_list() == pytest.approx([8.5])
    by_station = {o.station_id: o.status for o in res_partial.outcomes}
    assert by_station["EA089"] is OutcomeStatus.SUCCESS
    assert by_station["EA004"] is OutcomeStatus.FAILED
    assert any(issue.severity == "error" and issue.code == "source.request_failed" for issue in res_partial.issues)


def test_public_fetch_ignores_response_origin_catalogue_placeholders(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    sel = rr.find(provider="es_aca", station="EA089", quantity="discharge", frequency="P1D")
    assert len(sel.series) == 1
    placeholder = sel.series[0]
    assert placeholder.identity.origin == "response"
    assert placeholder.identity.published_id is None

    obs_stub = _StubHttpClient(
        lambda req, _n: _json_response(
            req,
            [
                {
                    ":id": "d-1",
                    "dia": "2018-05-15T00:00:00.000",
                    "codi_estacio": "EA089",
                    "tipus_variable": "Cabal riu",
                    "codi_variable": "4343824",
                    "descripcio_variable": "EA089_Cabal riu Tordera",
                    "nivell_qualitat": "NQ_REV1",
                    "valor": "8.846",
                    "unitat_mesura": "m³/s",
                }
            ],
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: obs_stub)
    res_obs = rr.fetch(sel, start="2018-05-15", end="2018-05-15", cache="bypass")
    assert res_obs.data.height == 1
    assert [o.status for o in res_obs.outcomes] == [OutcomeStatus.SUCCESS]
    assert len(res_obs.source_series) == 1
    assert res_obs.source_series[0].identity.published_id == "4343824"
    assert placeholder.series_id not in {s.series_id for s in res_obs.source_series}

    empty_stub = _StubHttpClient(lambda req, _n: _json_response(req, []))
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: empty_stub)
    res_empty = rr.fetch(sel, start="1999-01-01", end="1999-01-05", cache="bypass")
    assert res_empty.data.height == 0
    assert [o.status for o in res_empty.outcomes] == [OutcomeStatus.NO_MATCH]
    assert res_empty.outcomes[0].series_id is None
    assert res_empty.source_series == ()


@pytest.mark.parametrize("selector_kind", ["series_id", "variant"])
@pytest.mark.parametrize("cache_mode", ["bypass", "reuse"])
@pytest.mark.parametrize("receipts", [False, True])
def test_public_fetch_picked_response_series_single_chunk_empty(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    selector_kind: str,
    cache_mode: str,
    receipts: bool,
) -> None:
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_dir))

    concrete = response_series(
        station_id="EA089",
        product_id="daily_discharge",
        codi_variable="4343824",
        descripcio_variable="EA089_Cabal riu Tordera",
    )
    sel = rr.find(provider="es_aca", station="EA089", quantity="discharge", frequency="P1D", on_issue="ignore")
    if selector_kind == "series_id":
        picked = rr.pick(sel, station="EA089", series_id=[concrete.series_id], on_issue="ignore")
        expected_selector = RequestedSelector(kind="series_id", value=concrete.series_id)
    else:
        picked = rr.pick(sel, station="EA089", variant=["4343824"], on_issue="ignore")
        expected_selector = RequestedSelector(kind="variant", value="4343824")

    stub = _StubHttpClient(lambda req, _n: _json_response(req, []))
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: stub)

    res = rr.fetch(
        picked,
        start="1990-01-01",
        end="1990-01-05",
        cache=cache_mode,
        receipts=receipts,
        on_issue="ignore",
    )

    assert len(stub.requests) == 1
    assert res.data.height == 0
    assert len(res.outcomes) == 1
    assert res.outcomes[0].status is OutcomeStatus.NO_MATCH
    assert res.outcomes[0].requested_selector == expected_selector
    assert res.supporting_outcomes == ()
    warning_codes = [issue.code for issue in res.issues if issue.severity != "info"]
    assert warning_codes == ["source.no_match"]
    assert len(res.provenance.calls_made) == 1
    if cache_mode == "reuse":
        sealed = inspect_integrity(StoreRoot(cache_dir / "es_aca" / "store"), ProviderId("es_aca"))
        assert len(sealed.store.manifest.outcomes) == 1
        assert sealed.store.manifest.outcomes[0].status is OutcomeStatus.NO_MATCH
        assert sealed.supporting_outcomes == ()


@pytest.mark.parametrize("empty_first", [False, True])
@pytest.mark.parametrize("cache_mode", ["bypass", "reuse"])
@pytest.mark.parametrize("receipts", [False, True])
def test_public_fetch_picked_response_series_multichunk_partial_empty(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    empty_first: bool,
    cache_mode: str,
    receipts: bool,
) -> None:
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_dir))

    concrete = response_series(
        station_id="EA089",
        product_id="daily_discharge",
        codi_variable="4343824",
        descripcio_variable="EA089_Cabal riu Tordera",
    )
    early_row = {
        ":id": "d-early",
        "dia": "2015-06-01T00:00:00.000",
        "codi_estacio": "EA089",
        "tipus_variable": "Cabal riu",
        "codi_variable": "4343824",
        "descripcio_variable": "EA089_Cabal riu Tordera",
        "nivell_qualitat": "NQ_REV1",
        "valor": "3.250",
        "unitat_mesura": "m³/s",
    }
    late_row = {
        ":id": "d-late",
        "dia": "2024-06-01T00:00:00.000",
        "codi_estacio": "EA089",
        "tipus_variable": "Cabal riu",
        "codi_variable": "4343824",
        "descripcio_variable": "EA089_Cabal riu Tordera",
        "nivell_qualitat": "NQ_REV1",
        "valor": "6.750",
        "unitat_mesura": "m³/s",
    }

    def _handler(request: TransportRequest, _n: int) -> TransportResponse:
        where = str((request.params or {}).get("$where", ""))
        is_first_chunk = "2014-01-01" in where
        if empty_first:
            return _json_response(request, [] if is_first_chunk else [late_row])
        return _json_response(request, [early_row] if is_first_chunk else [])

    sel = rr.find(provider="es_aca", station="EA089", quantity="discharge", frequency="P1D", on_issue="ignore")
    picked = rr.pick(sel, station="EA089", series_id=[concrete.series_id], on_issue="ignore")

    stub = _StubHttpClient(_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: stub)

    res = rr.fetch(
        picked,
        start="2014-01-01",
        end="2025-12-31",
        cache=cache_mode,
        receipts=receipts,
        on_issue="raise",
    )

    expected_value = 6.75 if empty_first else 3.25
    assert len(stub.requests) == 2
    assert res.data["value"].to_list() == pytest.approx([expected_value])
    assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS]
    assert res.outcomes[0].series_id == concrete.series_id
    assert res.supporting_outcomes == ()
    assert [issue for issue in res.issues if issue.severity != "info"] == []

    if cache_mode == "reuse":
        sealed = inspect_integrity(StoreRoot(cache_dir / "es_aca" / "store"), ProviderId("es_aca"))
        assert [o.status for o in sealed.store.manifest.outcomes] == [OutcomeStatus.SUCCESS]
        assert sealed.supporting_outcomes == ()
        offline = _StubHttpClient(lambda req, _n: AssertionError(f"Unexpected HTTP call: {req}"))
        monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: offline)
        warm = rr.fetch(
            picked,
            start="2014-01-01",
            end="2025-12-31",
            cache="reuse",
            receipts=receipts,
            on_issue="raise",
        )
        assert len(offline.requests) == 0
        assert warm.data["value"].to_list() == pytest.approx([expected_value])
        assert [o.status for o in warm.outcomes] == [OutcomeStatus.SUCCESS]
        assert warm.supporting_outcomes == ()
        assert [issue for issue in warm.issues if issue.severity != "info"] == []
