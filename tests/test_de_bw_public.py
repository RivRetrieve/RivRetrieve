"""Public API integration tests for Germany (Baden-Württemberg) LUBW UDO 4.0 (``de_bw``)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_bw.plugin import PLUGIN
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

BASE_URL = "https://umweltdaten.lubw.baden-wuerttemberg.de/w"


def _daily_bytes(station_int: int, rows: list[tuple[str, str]], *, dimension: str = "m³/s") -> bytes:
    return json.dumps(
        {
            "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
            "values": [[station_int, ts, val, dimension] for ts, val in rows],
        },
        ensure_ascii=False,
    ).encode("utf-8")


def _subdaily_bytes(
    station_int: int,
    rows: list[tuple[str, str]],
    *,
    dimension: str = "m³/s",
    parameter: str = "Abfluss Q",
) -> bytes:
    return json.dumps(
        {
            "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension", "parameter"],
            "values": [[station_int, ts, val, dimension, parameter] for ts, val in rows],
        },
        ensure_ascii=False,
    ).encode("utf-8")


class _StubHttpClient:
    """Deterministic in-memory ``HttpClient`` keyed by ``(url, station_id, parameter_id)``."""

    def __init__(self, handler) -> None:
        self._handler = handler
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        params = dict(request.params or {})
        key = (request.url, str(params.get("filter.messstellen-id", "")), str(params.get("filter.parameter-id", "")))
        status, body, retrieved_at = self._handler(key, len(self.requests))
        if status != 200:
            raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=status)
        return TransportResponse(
            status_code=status,
            content=body,
            content_type="application/json",
            url=request.url,
            request_parameters=params,
            retrieved_at=retrieved_at,
        )

    def close(self) -> None:
        return None


def _pick(selection: discovery._Selection, series_ids: list[str]) -> discovery._Selection:
    picked = rr.pick(selection, series_id=series_ids)
    assert isinstance(picked, discovery._Selection)
    return picked


def test_public_providers_policy_and_live_plugin_declaration() -> None:
    providers = rr.providers().filter(pl.col("provider_id") == "de_bw")
    assert providers.height == 1
    assert providers.row(0, named=True) == {
        "provider_id": "de_bw",
        "required_credentials": [],
        "optional_credentials": [],
        "access": "open",
    }
    assert isinstance(PLUGIN.observations, LiveStages)

    effective = rr.policy("de_bw")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "de_bw.udo"
    assert svc.host_origins == ("https://umweltdaten.lubw.baden-wuerttemberg.de",)
    assert svc.operations == ("observations", "catalogue_capture")
    assert svc.minimum_interval_seconds == 1.0
    assert svc.max_in_flight == 1
    assert svc.timeout_seconds == 60.0


def test_public_fetch_all_four_products_conversion_sentinels_negatives_to_utc_and_cache_reuse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    retrieved_at = datetime(2026, 12, 30, 14, 28, 0, tzinfo=UTC)
    today_q = {"val": "7,30", "ret": retrieved_at}

    def _handler(key: tuple[str, str, str], _call_no: int) -> tuple[int, bytes, datetime]:
        url, sid, pid = key
        if url == f"{BASE_URL}/landespegel-bw-tagesmittelwert" and sid == "105" and pid == "1":
            return (
                200,
                _daily_bytes(
                    105,
                    [
                        ("25.12.2026 00:00", "1080"),
                        ("26.12.2026 00:00", "-999"),
                        ("27.12.2026 00:00", " 0,946"),
                        ("28.12.2026 00:00", "7,10"),
                        ("30.12.2026 00:00", today_q["val"]),
                    ],
                ),
                today_q["ret"],
            )
        if url == f"{BASE_URL}/landespegel-bw-tagesmittelwert" and sid == "1137" and pid == "2":
            return (
                200,
                _daily_bytes(
                    1137,
                    [
                        ("25.12.2026 00:00", "-3,79"),
                        ("26.12.2026 00:00", "- 0,823"),
                        ("27.12.2026 00:00", "-999"),
                        ("28.12.2026 00:00", "12,4"),
                    ],
                    dimension="cm",
                ),
                retrieved_at,
            )
        if url == f"{BASE_URL}/landespegel-bw-tagesaktuelle-werte" and sid == "105" and pid == "1":
            return (
                200,
                _subdaily_bytes(
                    105,
                    [
                        ("26.12.2026 00:00", "7,33"),
                        ("26.12.2026 00:15", "-999"),
                        ("26.12.2026 00:30", "7,22"),
                        ("26.12.2026 00:45", "- 0,006"),
                    ],
                ),
                retrieved_at,
            )
        if url == f"{BASE_URL}/landespegel-bw-tagesaktuelle-werte" and sid == "1137" and pid == "2":
            return (
                200,
                _subdaily_bytes(
                    1137,
                    [
                        ("26.12.2026 00:00", "-13,6"),
                        ("26.12.2026 00:15", "- 0,700"),
                    ],
                    dimension="cm",
                    parameter="Wasserstand W",
                ),
                retrieved_at,
            )
        raise AssertionError(f"Unexpected request key: {key!r}")

    transport = _StubHttpClient(_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    # 1. Inspect metadata/series and fetch all four products across 105 (Q) and 1137 (W)
    sel_105 = rr.find(provider="de_bw", station="105", quantity="discharge")
    sel_1137 = rr.find(provider="de_bw", station="1137", quantity="stage")
    meta_105 = rr.metadata(sel_105)
    assert meta_105["station_id"].to_list() == ["105"]
    assert meta_105["station_name"].to_list() == ["Kirchen-Hausen"]
    series_105 = rr.series(sel_105).sort("product_id")
    assert series_105["product_id"].to_list() == ["15min_discharge", "daily_discharge"]
    assert series_105["time_zone_state"].unique().to_list() == ["source_silent"]
    assert series_105["vertical_datum_state"].unique().to_list() == ["not_established"]
    series_1137 = rr.series(sel_1137).sort("product_id")
    assert series_1137["product_id"].to_list() == ["15min_stage", "daily_stage"]
    assert series_1137["time_zone_state"].unique().to_list() == ["source_silent"]
    assert series_1137["vertical_datum_state"].unique().to_list() == ["source_silent"]

    res_105 = rr.fetch(sel_105, start="2026-12-25", end="2026-12-30", cache="reuse")
    res_1137 = rr.fetch(sel_1137, start="2026-12-25", end="2026-12-28", cache="reuse")

    # Only expected info issue: provenance.license_not_established (license=None, verbatim citation)
    for res in (res_105, res_1137):
        assert all(issue.severity == "info" for issue in res.issues)
        assert "provenance.license_not_established" in [issue.code for issue in res.issues]
        assert res.data["time_zone"].unique().to_list() == ["unknown"]
        with pytest.raises(FatalContractError):
            rr.to_utc(res)

    dq = res_105.data.filter(pl.col("product_id") == "daily_discharge").sort("time")
    assert dq["unit"].unique().to_list() == ["m3/s"]
    assert dq["time"].to_list() == [
        datetime(2026, 12, 25, 0, 0),
        datetime(2026, 12, 26, 0, 0),
        datetime(2026, 12, 27, 0, 0),
        datetime(2026, 12, 28, 0, 0),
        datetime(2026, 12, 30, 0, 0),
    ]
    dq_vals = dq["value"].to_list()
    assert dq_vals[0] == pytest.approx(1080.0)
    assert dq_vals[1] is None  # -999 sentinel preserved on timestamp
    assert dq_vals[2] == pytest.approx(0.946)
    assert dq_vals[3] == pytest.approx(7.10)
    assert dq_vals[4] == pytest.approx(7.30)

    q15 = res_105.data.filter(pl.col("product_id") == "15min_discharge").sort("time")
    assert q15["unit"].unique().to_list() == ["m3/s"]
    assert q15["time"].to_list() == [
        datetime(2026, 12, 26, 0, 0),
        datetime(2026, 12, 26, 0, 15),
        datetime(2026, 12, 26, 0, 30),
        datetime(2026, 12, 26, 0, 45),
    ]
    q15_vals = q15["value"].to_list()
    assert q15_vals[0] == pytest.approx(7.33)
    assert q15_vals[1] is None
    assert q15_vals[2] == pytest.approx(7.22)
    assert q15_vals[3] == pytest.approx(-0.006)  # valid negative discharge preserved verbatim

    dw = res_1137.data.filter(pl.col("product_id") == "daily_stage").sort("time")
    assert dw["unit"].unique().to_list() == ["m"]
    assert dw["time"].to_list() == [
        datetime(2026, 12, 25, 0, 0),
        datetime(2026, 12, 26, 0, 0),
        datetime(2026, 12, 27, 0, 0),
        datetime(2026, 12, 28, 0, 0),
    ]
    dw_vals = dw["value"].to_list()
    assert dw_vals[0] == pytest.approx(-0.0379)  # -3.79 cm -> -0.0379 m
    assert dw_vals[1] == pytest.approx(-0.00823)  # -0.823 cm -> -0.00823 m
    assert dw_vals[2] is None
    assert dw_vals[3] == pytest.approx(0.124)

    w15 = res_1137.data.filter(pl.col("product_id") == "15min_stage").sort("time")
    assert w15["unit"].unique().to_list() == ["m"]
    assert w15["time"].to_list() == [
        datetime(2026, 12, 26, 0, 0),
        datetime(2026, 12, 26, 0, 15),
    ]
    assert w15["value"].to_list() == pytest.approx([-0.136, -0.007])

    # 2. Historical-only daily cache reuse via rr.pick() -> identical rows with 0 outbound HTTP requests
    transport.requests.clear()
    daily_q_series_id = series_105.filter(pl.col("product_id") == "daily_discharge")["series_id"].to_list()
    sel_105_daily = _pick(sel_105, daily_q_series_id)
    res_hist = rr.fetch(sel_105_daily, start="2026-12-25", end="2026-12-28", cache="reuse")
    assert transport.requests == []
    expected_hist = dq.filter(pl.col("time") <= datetime(2026, 12, 28, 0, 0))
    assert res_hist.data.sort("time").equals(expected_hist)

    # 3. Mutating intraday today daily mean refreshes and replaces stale 7.30 with 7.27
    today_q["val"] = "7,27"
    today_q["ret"] = datetime(2026, 12, 30, 17, 23, 0, tzinfo=UTC)
    res_mut = rr.fetch(sel_105_daily, start="2026-12-25", end="2026-12-30", cache="reuse")
    assert len(transport.requests) == 1
    mut_by_ts = dict(zip(res_mut.data["time"].to_list(), res_mut.data["value"].to_list(), strict=True))
    assert mut_by_ts[datetime(2026, 12, 30, 0, 0)] == pytest.approx(7.27)


def test_public_fetch_rolling_15min_retention_empty_non_caching_and_partial_failure_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    sub_calls = {"n": 0}
    empty_calls = {"n": 0}

    def _handler(key: tuple[str, str, str], _call_no: int) -> tuple[int, bytes, datetime]:
        url, sid, pid = key
        # 1. Rolling 15min_stage on 105: Dec 26 ages out on second call
        if url == f"{BASE_URL}/landespegel-bw-tagesaktuelle-werte" and sid == "105" and pid == "2":
            sub_calls["n"] += 1
            if sub_calls["n"] == 1:
                return (
                    200,
                    _subdaily_bytes(
                        105,
                        [("26.12.2026 00:00", "79,0"), ("27.12.2026 00:00", "80,0")],
                        dimension="cm",
                        parameter="Wasserstand W",
                    ),
                    datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC),
                )
            return (
                200,
                _subdaily_bytes(
                    105,
                    [("27.12.2026 00:00", "81,0"), ("31.12.2026 00:00", "82,0")],
                    dimension="cm",
                    parameter="Wasserstand W",
                ),
                datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC),
            )
        # 2. Empty HTTP 200 values: [] on 76167 daily_stage -> UNRESOLVED, never cached as EMPTY
        if url == f"{BASE_URL}/landespegel-bw-tagesmittelwert" and sid == "76167" and pid == "2":
            empty_calls["n"] += 1
            return (200, _daily_bytes(76167, [], dimension="cm"), datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC))
        # 3. Partial-failure isolation: 105 daily_discharge succeeds while 3329 returns HTTP 500 and 1137 returns HTTP 400
        if url == f"{BASE_URL}/landespegel-bw-tagesmittelwert" and sid == "105" and pid == "1":
            return (
                200,
                _daily_bytes(105, [("25.12.2026 00:00", "7,00")]),
                datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC),
            )
        if url == f"{BASE_URL}/landespegel-bw-tagesmittelwert" and sid == "3329" and pid == "1":
            return (500, b"Internal Server Error", datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC))
        if url == f"{BASE_URL}/landespegel-bw-tagesmittelwert" and sid == "1137" and pid == "1":
            return (400, b"Bad Request", datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC))
        raise AssertionError(f"Unexpected request key: {key!r}")

    transport = _StubHttpClient(_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    # A. Rolling 15-min retention across refresh
    sel_15w = rr.find(provider="de_bw", station="105", quantity="stage", frequency="PT15M")
    r1 = rr.fetch(sel_15w, start="2026-12-26", end="2026-12-31", cache="reuse")
    assert r1.data.height == 2
    r2 = rr.fetch(sel_15w, start="2026-12-26", end="2026-12-31", cache="reuse")
    assert sub_calls["n"] == 2
    by_ts = dict(zip(r2.data["time"].to_list(), r2.data["value"].to_list(), strict=True))
    assert by_ts[datetime(2026, 12, 26, 0, 0)] == pytest.approx(0.79)
    assert by_ts[datetime(2026, 12, 27, 0, 0)] == pytest.approx(0.81)
    assert by_ts[datetime(2026, 12, 31, 0, 0)] == pytest.approx(0.82)

    # B. Empty HTTP 200 values: [] stays UNRESOLVED and re-queries on subsequent cache="reuse"
    sel_empty = rr.find(provider="de_bw", station="76167", quantity="stage", frequency="P1D")
    e1 = rr.fetch(sel_empty, start="2026-12-20", end="2026-12-25", cache="reuse")
    e2 = rr.fetch(sel_empty, start="2026-12-20", end="2026-12-25", cache="reuse")
    assert empty_calls["n"] == 2
    assert e1.data.is_empty() and e2.data.is_empty()
    assert all(o.status is OutcomeStatus.UNRESOLVED for o in e1.outcomes)
    assert all(o.status is OutcomeStatus.UNRESOLVED for o in e2.outcomes)

    # C. HTTP 400/500 on 1137/3329 isolate while sibling 105 succeeds cleanly
    sel_trio = rr.find(provider="de_bw", station=["105", "1137", "3329"], quantity="discharge", frequency="P1D")
    res_trio = rr.fetch(sel_trio, start="2026-12-25", end="2026-12-25", cache="bypass", on_issue="ignore")
    assert res_trio.data["station_id"].to_list() == ["105"]
    assert res_trio.data["time"].to_list() == [datetime(2026, 12, 25, 0, 0)]
    assert res_trio.data["value"].to_list() == pytest.approx([7.0])
    by_station_status = {o.station_id: o.status for o in res_trio.outcomes}
    assert by_station_status == {
        "105": OutcomeStatus.SUCCESS,
        "1137": OutcomeStatus.FAILED,
        "3329": OutcomeStatus.FAILED,
    }
    error_issues = [issue for issue in res_trio.issues if issue.severity == "error"]
    assert len(error_issues) == 2
    assert all(issue.code == "source.request_failed" for issue in error_issues)
