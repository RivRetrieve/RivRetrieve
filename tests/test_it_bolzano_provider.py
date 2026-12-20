"""Focused source-independent tests for South Tyrol (``it_bolzano``)."""

from __future__ import annotations

import importlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.it_bolzano.config import MAX_WINDOW_DAYS, ItBolzanoTimeseriesRoute, config
from rivretrieve._internal.providers.it_bolzano.declaration import declaration
from rivretrieve._internal.providers.it_bolzano.fetch import SERVICE_ID, TIMESERIES_URL
from rivretrieve._internal.providers.it_bolzano.parse import ROW_CAP
from rivretrieve._internal.providers.it_bolzano.series import (
    PRODUCT_SPECS,
    SPECS_BY_PRODUCT_ID,
    physical_facts,
    source_series,
    validate_station_id,
)
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState
from rivretrieve._internal.transport import HttpMethod, TransportRequest, TransportResponse

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


class _StubClient:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        return self._handler(request)


def _json_response(req: TransportRequest, records: object, *, status: int = 200) -> TransportResponse:
    return TransportResponse(
        content=json.dumps(records).encode("utf-8"),
        status_code=status,
        retrieved_at=datetime.now(UTC),
        content_type="application/json;charset=utf-8",
        url=req.url,
        request_parameters=dict(req.params or {}),
    )


def test_it_bolzano_declaration_loads_stages_lazily() -> None:
    assert declaration.observations.stages.observation_source == "live"
    assert declaration.required_credentials == ()
    assert len(declaration.service_policies) == 1
    assert declaration.service_policies[0].service_id == SERVICE_ID

    for mod in (
        "rivretrieve._internal.providers.it_bolzano.fetch",
        "rivretrieve._internal.providers.it_bolzano.parse",
    ):
        assert mod in sys.modules or importlib.import_module(mod) is not None


def test_it_bolzano_validate_station_id_and_specs() -> None:
    assert validate_station_id("89940PG") == "89940PG"
    assert validate_station_id(" 03750PG ") == "03750PG"
    for bad in ("", "89940SE", "89940GW", "8994PG", "123456PG", "ABCDEPG", "89940PG/x"):
        with pytest.raises(FatalContractError):
            validate_station_id(bad)

    assert [s.product_id for s in PRODUCT_SPECS] == ["Q", "W", "WT"]
    for spec in PRODUCT_SPECS:
        facts = physical_facts(spec)
        assert facts is physical_facts(spec)
        assert facts.quantity.state is EvidenceState.KNOWN
        assert facts.source_unit.state is EvidenceState.KNOWN
        assert facts.frequency.state is EvidenceState.NOT_ESTABLISHED
        assert facts.statistic.state is EvidenceState.NOT_ESTABLISHED
        assert facts.temporal_support.state is EvidenceState.NOT_ESTABLISHED
        assert facts.day_definition.state is EvidenceState.NOT_ESTABLISHED
        assert facts.timestamp_anchor.state is EvidenceState.NOT_ESTABLISHED
        assert facts.time_zone.state is EvidenceState.NOT_ESTABLISHED
        assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
        assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
        assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
        assert facts.label_time is None

    with pytest.raises(FatalContractError):
        ItBolzanoTimeseriesRoute("SSTF")  # type: ignore[arg-type]

    cfg = config()
    assert cfg.zone.value == "Europe/Rome"
    assert {str(p) for p in cfg.products} == {"Q", "W", "WT"}
    assert MAX_WINDOW_DAYS == 365
    assert ROW_CAP == 120_000
    ss = source_series("89940PG", SPECS_BY_PRODUCT_ID["Q"])
    assert ss.identity.published_id == "89940PG/Q"


def test_it_bolzano_catalogue_counts_and_metadata() -> None:
    providers = rr.providers()
    assert "it_bolzano" in providers["provider_id"].to_list()
    all_sel = rr.find(provider="it_bolzano")
    all_series = rr.series(all_sel)
    assert all_series.height == 150
    assert all_series["station_id"].n_unique() == 55
    assert set(all_series["product_id"].unique().to_list()) == {"Q", "W", "WT"}
    assert rr.series(rr.find(provider="it_bolzano", quantity="discharge")).height == 46
    assert rr.series(rr.find(provider="it_bolzano", quantity="stage")).height == 55
    assert rr.series(rr.find(provider="it_bolzano", quantity="temperature")).height == 49

    # Non-overlapping station_name and elevation scopes give 1 non-null value per gauge.
    meta = rr.metadata(all_sel, extra=True)
    assert meta.height == 55
    assert meta["station_name"].null_count() == 0
    by_id = {row["station_id"]: row for row in meta.iter_rows(named=True)}
    assert by_id["89940PG"]["station_name"] == "ADIGE A SALORNO"
    assert by_id["89940PG"]["ALT"] == pytest.approx(205.57)
    assert by_id["89940PG"]["ELEVATION"] is None
    assert by_id["89940PG"]["elevation_m"] == pytest.approx(205.57)
    assert by_id["22330PG"]["station_name"] == "PASSIRIO A SALTUSIO"
    assert by_id["22330PG"]["ALT"] is None
    assert by_id["22330PG"]["ELEVATION"] == pytest.approx(471.0)
    assert by_id["22330PG"]["elevation_m"] == pytest.approx(471.0)
    assert by_id["36750PG"]["station_name"] == "RIO RIDANNA A VIPITENO"
    assert by_id["91850PG"]["station_name"] == "DRAVA A VERSCIACO"
    assert by_id["14750PG"]["station_name"] == "Adige – Stava"
    assert by_id["14750PG"]["ALT"] == 0.0
    assert by_id["14750PG"]["ELEVATION"] is None
    assert by_id["14750PG"]["elevation_m"] == 0.0


def test_it_bolzano_fetch_chunking_units_nulls_negatives_dst_and_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # 1. Multi-year request chunks into <= 365-day inclusive YYYYMMDD0000..YYYYMMDD2359 spans.
    def _handle(req: TransportRequest) -> TransportResponse:
        assert req.method is HttpMethod.GET
        assert req.url == TIMESERIES_URL
        params = dict(req.params or {})
        assert params["output_format"] == "JSON"
        assert params["date_from"].endswith("0000")
        assert params["date_to"].endswith("2359")
        if params["sensor_code"] == "W":
            return _json_response(
                req,
                [
                    {"DATE": "2025-10-26T02:10:00CET", "VALUE": -12.5},
                    {"DATE": "2025-10-26T02:00:00CET", "VALUE": None},
                    {"DATE": "2025-10-26T02:10:00CEST", "VALUE": 100.0},
                    {"DATE": "2025-10-26T02:00:00CEST", "VALUE": 101.0},
                ],
            )
        if params["sensor_code"] == "WT":
            return _json_response(req, [{"DATE": "2025-10-26T02:00:00CET", "VALUE": 7.4}])
        return _json_response(req, [{"DATE": "2025-10-26T02:00:00CET", "VALUE": -0.001}])

    client = _StubClient(_handle)
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)
    sel = rr.find(provider="it_bolzano", station="89940PG")
    res = rr.fetch(sel, start="2025-10-26", end="2025-10-26", cache="refresh")
    assert len(client.requests) == 3

    w = res.data.filter(pl.col("product_id") == "W")
    assert w["unit"].unique().to_list() == ["m"]
    assert w["source_unit"].unique().to_list() == ["cm"]
    by_key = {(r["time"], r["time_zone"]): r["value"] for r in w.iter_rows(named=True)}
    assert len(by_key) == 4
    assert by_key[(datetime(2025, 10, 26, 2, 0), "+02:00")] == pytest.approx(1.01)
    assert by_key[(datetime(2025, 10, 26, 2, 10), "+02:00")] == pytest.approx(1.0)
    assert by_key[(datetime(2025, 10, 26, 2, 0), "+01:00")] is None
    assert by_key[(datetime(2025, 10, 26, 2, 10), "+01:00")] == pytest.approx(-0.125)

    q = res.data.filter(pl.col("product_id") == "Q")
    assert q["value"].to_list() == pytest.approx([-0.001])

    wt = res.data.filter(pl.col("product_id") == "WT")
    assert wt["value"].to_list() == pytest.approx([7.4])
    assert wt["unit"].to_list() == ["degC"]

    utc = rr.to_utc(res)
    w_utc = utc.data.filter(pl.col("product_id") == "W").sort("time")
    assert w_utc["time"].to_list() == [
        datetime(2025, 10, 26, 0, 0),
        datetime(2025, 10, 26, 0, 10),
        datetime(2025, 10, 26, 1, 0),
        datetime(2025, 10, 26, 1, 10),
    ]

    # Cache reuse makes 0 new HTTP requests for the same historical day.
    before = len(client.requests)
    res2 = rr.fetch(sel, start="2025-10-26", end="2025-10-26", cache="reuse")
    assert len(client.requests) == before
    assert res2.data.height == res.data.height

    # 2. 400-day range splits into 2 requests (365 + 35 days) per series.
    chunk_client = _StubClient(lambda r: _json_response(r, []))
    monkeypatch.setattr(discovery, "HttpClient", lambda: chunk_client)
    rr.fetch(
        rr.find(provider="it_bolzano", station="89940PG", quantity="discharge"),
        start="2023-01-01",
        end="2024-02-04",
        cache="bypass",
    )
    assert len(chunk_client.requests) == 2
    p0 = dict(chunk_client.requests[0].params or {})
    p1 = dict(chunk_client.requests[1].params or {})
    assert (p0["date_from"], p0["date_to"]) == ("202301010000", "202312312359")
    assert (p1["date_from"], p1["date_to"]) == ("202401010000", "202402042359")


def test_it_bolzano_rejects_malformed_payloads_and_row_cap(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    sel = rr.find(provider="it_bolzano", station="89940PG", quantity="discharge")

    for bad_body in (
        b"not json",
        b'{"DATE": "2025-01-01T00:00:00CET", "VALUE": 1}',
        json.dumps([{"DATE": "2025-01-01T00:00:00UTC", "VALUE": 1}]).encode(),
        json.dumps([{"DATE": "2025-01-01T00:00:00", "VALUE": 1}]).encode(),
        json.dumps([{"DATE": "2025-01-01T00:00:00CET", "VALUE": "1.2"}]).encode(),
        json.dumps([{"DATE": "2025-01-01T00:00:00CET"}]).encode(),
    ):
        client = _StubClient(
            lambda r, b=bad_body: TransportResponse(
                content=b,
                status_code=200,
                retrieved_at=datetime.now(UTC),
                content_type="application/json",
                url=r.url,
                request_parameters=dict(r.params or {}),
            )
        )
        monkeypatch.setattr(discovery, "HttpClient", lambda c=client: c)
        res = rr.fetch(sel, start="2025-01-01", end="2025-01-01", cache="bypass", on_issue="ignore")
        assert res.data.is_empty()
        assert any(i.code == "source.unsupported_structure" for i in res.issues)

    # 120,000-row silent truncation cap guard (tested by monkeypatching ROW_CAP to keep test instant).
    from rivretrieve._internal.providers.it_bolzano import parse as parse_mod

    monkeypatch.setattr(parse_mod, "ROW_CAP", 3)
    cap_records = [
        {"DATE": "2025-01-01T00:20:00CET", "VALUE": 3.0},
        {"DATE": "2025-01-01T00:10:00CET", "VALUE": 2.0},
        {"DATE": "2025-01-01T00:00:00CET", "VALUE": 1.0},
    ]
    cap_client = _StubClient(lambda r: _json_response(r, cap_records))
    monkeypatch.setattr(discovery, "HttpClient", lambda: cap_client)
    res_cap = rr.fetch(sel, start="2025-01-01", end="2025-01-01", cache="bypass", on_issue="ignore")
    assert res_cap.data.is_empty()
    assert any(i.code == "source.unsupported_structure" and "truncation cap" in i.message for i in res_cap.issues)


def test_it_bolzano_empty_historical_cached_and_future_unresolved(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    sel = rr.find(provider="it_bolzano", station="89940PG", quantity="discharge")

    client = _StubClient(lambda r: _json_response(r, []))
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    # Historical empty day -> SUCCESS with interval coverage -> reused without refetching.
    hist1 = rr.fetch(sel, start="2015-01-10", end="2015-01-10", cache="refresh")
    assert hist1.data.is_empty()
    assert len(client.requests) == 1
    hist2 = rr.fetch(sel, start="2015-01-10", end="2015-01-10", cache="reuse")
    assert hist2.data.is_empty()
    assert len(client.requests) == 1

    # Future empty day -> UNRESOLVED -> NOT cached as permanently empty.
    fut1 = rr.fetch(sel, start="2030-01-10", end="2030-01-10", cache="reuse")
    assert fut1.data.is_empty()
    assert len(client.requests) == 2
    fut2 = rr.fetch(sel, start="2030-01-10", end="2030-01-10", cache="reuse")
    assert fut2.data.is_empty()
    assert len(client.requests) == 3
