"""Offline end-to-end public API integration tests for Germany BfG/LAWA NIWIS (``de_niwis``)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.issues import IssuePolicyError
from rivretrieve._internal.observations import ObservationResult
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


class _StubNiwisTransport:
    """Offline stub transport for ``https://niwis-online.de/api/daten/{abfluss|wasserstand}``."""

    def __init__(self, handler: Callable[[TransportRequest], object]) -> None:
        self._handler = handler
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        outcome = self._handler(request)
        if isinstance(outcome, int):
            raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=outcome)
        content = outcome if isinstance(outcome, bytes) else json.dumps(outcome, ensure_ascii=False).encode("utf-8")
        return TransportResponse(
            content=content,
            status_code=200,
            retrieved_at=datetime(2026, 12, 20, 22, 30, tzinfo=UTC),
            content_type="application/json",
            url=request.url,
            request_parameters=dict(request.params or {}),
            attempts=1,
        )


def _patch_http(monkeypatch: pytest.MonkeyPatch, transport: _StubNiwisTransport) -> None:
    monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: transport)


def test_fetch_end_to_end_discharge_stage_conversion_and_slot_annotations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handle(req: TransportRequest) -> object:
        assert req.params is not None
        station = req.params["messstelleNr"]
        if req.url.endswith("/abfluss") and station == "DESM_DEMV04803.5":
            return [
                {
                    "messstelleNr": station,
                    "datum": "2026-12-12",
                    "messwert": -777.0,
                    "einheit": "m³/s",
                    "flag": "Fehlwert",
                },
                {"messstelleNr": station, "datum": "2026-12-11", "messwert": 3.975, "einheit": "m³/s", "flag": None},
                {"messstelleNr": station, "datum": "2026-12-10", "messwert": 4.12, "einheit": "m³/s", "flag": None},
            ]
        if req.url.endswith("/wasserstand") and station == "DESM_DERP2375010200":
            return [
                {
                    "messstelleNr": station,
                    "datum": "2026-12-12",
                    "messwert": -777.0,
                    "einheit": "cm",
                    "flag": "BfGUnplausibel",
                },
                {"messstelleNr": station, "datum": "2026-12-11", "messwert": -15.0, "einheit": "cm", "flag": None},
                {"messstelleNr": station, "datum": "2026-12-10", "messwert": 125.0, "einheit": "cm", "flag": None},
            ]
        raise AssertionError(f"Unexpected request: {req.url} {req.params}")

    transport = _StubNiwisTransport(handle)
    _patch_http(monkeypatch, transport)

    # 1. Discharge on dotted Mecklenburg-Vorpommern gauge (m³/s -> m3/s, x1.0).
    sel_q = rr.find(provider="de_niwis", station="DESM_DEMV04803.5", quantity="discharge")
    res_q = rr.fetch(sel_q, start="2026-12-10", end="2026-12-12", on_issue="raise")

    assert res_q.data.height == 2
    assert res_q.data["time"].to_list() == [datetime(2026, 12, 10), datetime(2026, 12, 11)]
    assert res_q.data["value"].to_list() == pytest.approx([4.12, 3.975])
    assert res_q.data["unit"].to_list() == ["m3/s", "m3/s"]
    assert res_q.data["source_unit"].to_list() == ["m³/s", "m³/s"]
    assert res_q.data["time_zone"].to_list() == ["unknown", "unknown"]

    cat_q = rr.annotations(res_q)
    assert cat_q.height == 1
    assert cat_q.row(0, named=True)["schema"] == "de_niwis.daily_observations"
    assert cat_q.row(0, named=True)["name"] == "flag"
    assert cat_q.row(0, named=True)["row_count"] == 3
    assert cat_q.row(0, named=True)["unmeasured_count"] == 1

    ann_q = rr.annotations(res_q, schema="de_niwis.daily_observations")
    assert ann_q.height == 3
    assert ann_q["measured"].to_list() == [True, True, False]
    assert ann_q["flag"].to_list() == [None, None, "Fehlwert"]

    # 2. Stage on DERP gauge (cm -> m, x0.01, preserving negative stage and hoehensystem vertical_datum).
    sel_w = rr.find(provider="de_niwis", station="DESM_DERP2375010200", quantity="stage")
    res_w = rr.fetch(sel_w, start="2026-12-10", end="2026-12-12", on_issue="raise")

    assert res_w.data.height == 2
    assert res_w.data["value"].to_list() == pytest.approx([1.25, -0.15])
    assert res_w.data["unit"].to_list() == ["m", "m"]
    assert res_w.data["source_unit"].to_list() == ["cm", "cm"]
    assert res_w.source_series[0].facts[0].vertical_reference.value == "gauge_zero"
    assert res_w.source_series[0].facts[0].vertical_datum.value is not None

    joined = res_w.to_polars(annotations=True)
    assert "flag" in joined.columns
    assert joined.height == 2  # to_polars aligns measured rows without adding unmeasured rows
    assert joined["flag"].to_list() == [None, None]
    ann_w = rr.annotations(res_w, schema="de_niwis.daily_observations")
    assert ann_w.height == 3
    assert ann_w["flag"].to_list() == [None, None, "BfGUnplausibel"]


def test_fetch_all_sentinel_and_cache_reuse_and_refresh(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    mode = {"value": 1.5}

    def handle(req: TransportRequest) -> object:
        assert req.params is not None
        station = req.params["messstelleNr"]
        if req.params["von"] == "2026-06-15":
            # Explicitly published all-sentinel span.
            return [
                {
                    "messstelleNr": station,
                    "datum": "2026-06-16",
                    "messwert": -777.0,
                    "einheit": "m³/s",
                    "flag": "BfGAdded",
                },
                {
                    "messstelleNr": station,
                    "datum": "2026-06-15",
                    "messwert": -777.0,
                    "einheit": "m³/s",
                    "flag": "Fehlwert",
                },
            ]
        if req.params["von"] == "2026-11-20":
            # Empty HTTP 200 [] (lagging station) -> UNRESOLVED, never cached as empty.
            return []
        return [
            {
                "messstelleNr": station,
                "datum": "2026-12-10",
                "messwert": mode["value"],
                "einheit": "m³/s",
                "flag": None,
            },
        ]

    transport = _StubNiwisTransport(handle)
    _patch_http(monkeypatch, transport)
    sel = rr.find(provider="de_niwis", station="DESM_DEBY24012203", quantity="discharge")

    # 1. Settled measured interval: fetched once, then served from cache="reuse".
    r1 = rr.fetch(sel, start="2026-12-10", end="2026-12-10", cache="reuse", on_issue="raise")
    assert r1.data["value"].to_list() == pytest.approx([1.5])
    assert len(transport.requests) == 1

    r2 = rr.fetch(sel, start="2026-12-10", end="2026-12-10", cache="reuse", on_issue="raise")
    assert r2.data["value"].to_list() == pytest.approx([1.5])
    assert len(transport.requests) == 1  # served from local cache

    # cache="refresh" re-fetches and replaces cached observation.
    mode["value"] = 2.75
    r3 = rr.fetch(sel, start="2026-12-10", end="2026-12-10", cache="refresh", on_issue="raise")
    assert r3.data["value"].to_list() == pytest.approx([2.75])
    assert len(transport.requests) == 2

    # 2. All-sentinel published span: EMPTY outcome + annotations preserved + cached under reuse.
    s1 = rr.fetch(sel, start="2026-06-15", end="2026-06-16", cache="reuse", on_issue="raise")
    assert s1.data.is_empty()
    assert [o.status for o in s1.outcomes] == [OutcomeStatus.EMPTY]
    assert rr.annotations(s1, schema="de_niwis.daily_observations")["flag"].to_list() == ["Fehlwert", "BfGAdded"]
    calls_after_sentinel = len(transport.requests)

    s2 = rr.fetch(sel, start="2026-06-15", end="2026-06-16", cache="reuse", on_issue="raise")
    assert s2.data.is_empty()
    assert rr.annotations(s2, schema="de_niwis.daily_observations")["flag"].to_list() == ["Fehlwert", "BfGAdded"]
    assert len(transport.requests) == calls_after_sentinel  # served from cache

    # 3. Completely empty HTTP 200 []: UNRESOLVED -> always re-fetched under cache="reuse".
    e1 = rr.fetch(sel, start="2026-11-20", end="2026-11-25", cache="reuse", on_issue="ignore")
    assert e1.data.is_empty()
    assert [o.status for o in e1.outcomes] == [OutcomeStatus.UNRESOLVED]
    calls_after_empty = len(transport.requests)

    e2 = rr.fetch(sel, start="2026-11-20", end="2026-11-25", cache="reuse", on_issue="ignore")
    assert e2.data.is_empty()
    assert len(transport.requests) == calls_after_empty + 1


def test_fetch_multi_chunk_span_and_partial_failure_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handle(req: TransportRequest) -> object:
        assert req.params is not None
        station = req.params["messstelleNr"]
        if station == "DESM_DETH252401":
            if req.params["von"] == "1980-01-01":
                return [
                    {"messstelleNr": station, "datum": "2018-04-30", "messwert": 5.0, "einheit": "m³/s", "flag": None},
                    {"messstelleNr": station, "datum": "1991-01-01", "messwert": 3.0, "einheit": "m³/s", "flag": None},
                ]
            return [
                {"messstelleNr": station, "datum": "2026-12-19", "messwert": 1.85, "einheit": "m³/s", "flag": None},
                {"messstelleNr": station, "datum": "2018-05-01", "messwert": 4.5, "einheit": "m³/s", "flag": None},
            ]
        if station == "DESM_DERP2375010200":
            return 500
        raise AssertionError(f"Unexpected station: {station}")

    transport = _StubNiwisTransport(handle)
    _patch_http(monkeypatch, transport)

    # 1. Multi-chunk >14,000-day span issues 2 requests and assembles cleanly.
    sel_wide = rr.find(provider="de_niwis", station="DESM_DETH252401", quantity="discharge")
    wide = rr.fetch(sel_wide, start="1980-01-01", end="2026-12-20", on_issue="ignore")
    assert len(transport.requests) == 2
    assert wide.data["time"].to_list() == [
        datetime(1991, 1, 1),
        datetime(2018, 4, 30),
        datetime(2018, 5, 1),
        datetime(2026, 12, 19),
    ]
    assert wide.data["value"].to_list() == pytest.approx([3.0, 5.0, 4.5, 1.85])

    # 2. Partial failure isolation: HTTP 500 on one station does not lose sibling station data.
    sel_both = rr.pick(
        rr.find(provider="de_niwis", quantity="discharge"),
        station=["DESM_DETH252401", "DESM_DERP2375010200"],
    )
    assert not isinstance(sel_both, ObservationResult)
    partial = rr.fetch(sel_both, start="2026-12-18", end="2026-12-19", on_issue="ignore")
    assert partial.data["station_id"].to_list() == ["DESM_DETH252401"]
    assert any(o.station_id == "DESM_DERP2375010200" and o.status is OutcomeStatus.FAILED for o in partial.outcomes)
    assert any(i.severity == "error" for i in partial.issues)

    with pytest.raises(IssuePolicyError):
        rr.fetch(sel_both, start="2026-12-18", end="2026-12-19", on_issue="raise")
