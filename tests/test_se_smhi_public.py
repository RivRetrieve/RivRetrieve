"""Public synthetic end-to-end retrieval, annotations, caching, and fault-isolation tests for ``se_smhi``."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn

import pytest
from polars.testing import assert_frame_equal

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import IssuePolicyError
from rivretrieve._internal.observations import ObservationResult
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.providers.se_smhi.annotations import SE_SMHI_QUALITY_SCHEMA
from rivretrieve._internal.providers.se_smhi.declaration import declaration
from rivretrieve._internal.providers.se_smhi.fetch import observation_csv_url
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

_RETRIEVED_AT = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _smhi_csv(
    *,
    station_name: str,
    station_id: str,
    param_name: str,
    unit: str,
    col0: str,
    rows: list[tuple[str, str, str]],
) -> bytes:
    lines = [
        "\ufeffStationsnamn;StationsId;Stationsnät;Stationens latitud;Stationens longitud",
        f"{station_name};{station_id};SMHIs stationsnät;68.1936;19.9859",
        "",
        "Parameternamn;Enhet",
        f"{param_name};{unit}",
        "",
        f"{col0};{param_name};Kvalitet;;",
    ]
    for idx, (t, v, q) in enumerate(rows):
        if idx == 0:
            lines.append(f"{t};{v};{q};;Tidsperiod (fr.o.m.) = 2020-01-01")
        else:
            lines.append(f"{t};{v};{q};")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _raise_http(request: TransportRequest, status_code: int, body: bytes = b"<html>error</html>") -> NoReturn:
    resp = TransportResponse(body, status_code, _RETRIEVED_AT, "text/html;charset=utf-8", request.url, {})
    raise TransportFailure(
        request,
        TransportFailureReason.HTTP_STATUS,
        1,
        status_code=status_code,
        category=TransportFailureCategory.HTTP_STATUS,
        response=resp,
    )


def _pin_now(monkeypatch: pytest.MonkeyPatch, now_utc: datetime) -> None:
    assert isinstance(declaration.observations, LiveStages)
    monkeypatch.setattr(declaration.observations.stages.request_planner, "_now_fn", lambda: now_utc)


def test_public_all_four_products_annotations_provenance_and_bundle_roundtrip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    _pin_now(monkeypatch, _RETRIEVED_AT)

    responses: dict[str, bytes] = {
        observation_csv_url("1", "2357", "corrected-archive"): _smhi_csv(
            station_name="ABISKO",
            station_id="2357",
            param_name="Vattenföring (Dygn)",
            unit="m³/s",
            col0="Datum (svensk sommartid)",
            rows=[("2024-01-01", "12.5", "G"), ("2024-01-02", "0.0", "Y")],
        ),
        observation_csv_url("2", "2773", "corrected-archive"): _smhi_csv(
            station_name="ÅKESTA KVARN 3",
            station_id="2773",
            param_name="Vattenföring (15 min)",
            unit="m³/s",
            col0="Datum Tid (UTC)",
            rows=[("2024-01-01 00:00:00", "3.4", "G"), ("2024-01-01 00:15:00", "3.5", "O")],
        ),
        observation_csv_url("10", "2357", "corrected-archive"): _smhi_csv(
            station_name="ABISKO",
            station_id="2357",
            param_name="Vattenföring (Månad)",
            unit="m³/s",
            col0="Månad",
            rows=[("2024-01", "14.2", "G"), ("2024-02", "11.8", "O")],
        ),
        observation_csv_url("4", "80057", "corrected-archive"): _smhi_csv(
            station_name="ALBY KRV TEMP",
            station_id="80057",
            param_name="Vattendragstemperatur",
            unit="°C",
            col0="Datum (svensk sommartid)",
            rows=[("1975-01-03", "-0.1", "O"), ("1975-01-04", "0.4", "O")],
        ),
    }

    class _Transport:
        def __init__(self) -> None:
            self.urls: list[str] = []

        def send(self, req: TransportRequest) -> TransportResponse:
            self.urls.append(req.url)
            assert req.params in (None, {})
            return TransportResponse(responses[req.url], 200, _RETRIEVED_AT, "text/plain;charset=UTF-8", req.url, {})

    transport = _Transport()
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    # Fetch discharge_daily, discharge_15min, discharge_monthly (historical 2024 -> 1 archive GET each).
    all_smhi = rr.find(provider="se_smhi")
    sel_q = rr.pick(
        all_smhi,
        series_id=[
            s.series_id
            for s in all_smhi.series
            if (s.station_id, s.product_id)
            in {("2357", "discharge_daily"), ("2773", "discharge_15min"), ("2357", "discharge_monthly")}
        ],
    )
    assert not isinstance(sel_q, ObservationResult)
    res_q = rr.fetch(sel_q, start="2024-01-01", end="2024-02-29", cache="bypass", receipts=True)
    assert len(transport.urls) == 3
    assert [i.code for i in res_q.issues] == ["provenance.citation_not_established"]
    assert res_q.receipts is not None and len(res_q.receipts.entries) == 3
    assert set(res_q.data["product_id"].unique().to_list()) == {
        "discharge_daily",
        "discharge_15min",
        "discharge_monthly",
    }
    assert set(res_q.data["unit"].to_list()) == {"m3/s"}
    assert res_q.data.height == 6

    # Check se_smhi.quality annotations through rr.annotations and result.to_polars(annotations=...).
    ann_catalog = rr.annotations(res_q)
    assert ann_catalog["schema"].to_list() == [SE_SMHI_QUALITY_SCHEMA.schema_id]
    with_ann = res_q.to_polars(annotations=True)
    qual_col = next(c for c in with_ann.columns if c == "quality" or c.endswith(".quality"))
    assert set(with_ann[qual_col].to_list()) == {"G", "Y", "O"}

    # Provenance carries verified CC BY 4.0 SE license.
    assert res_q.provenance.license == "Creative commons Erkännande 4.0 SE"

    # Lossless bundle roundtrip preserves data, series identities, and annotations.
    restored = rr.from_bundle(rr.to_bundle(res_q))
    assert_frame_equal(restored.data, res_q.data)
    assert_frame_equal(restored.to_polars(annotations=True), with_ann)

    # Water temperature (p4/80057) preserves degC and valid negative river temperatures.
    sel_t = rr.find(provider="se_smhi", station="80057", quantity="temperature")
    res_t = rr.fetch(sel_t, start="1975-01-03", end="1975-01-04", cache="bypass")
    assert [i.code for i in res_t.issues] == ["provenance.citation_not_established"]
    assert res_t.data["unit"].unique().to_list() == ["degC"]
    assert res_t.data["value"].to_list() == pytest.approx([-0.1, 0.4])
    assert res_t.to_polars(annotations=True)["quality"].to_list() == ["O", "O"]


def test_public_multi_period_dedup_rolling_404_cache_modes_and_failure_isolation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    _pin_now(monkeypatch, _RETRIEVED_AT)

    # 1. Recent discharge_15min (p2/2773): 3-period dedup with corrected-archive > latest-day > latest-hour precedence.
    ca_2773 = _smhi_csv(
        station_name="ÅKESTA KVARN 3",
        station_id="2773",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[
            ("2026-12-20 11:30:00", "2.0", "G"),
            ("2026-12-20 11:45:00", "2.1", "G"),
        ],
    )
    ld_2773 = _smhi_csv(
        station_name="ÅKESTA KVARN 3",
        station_id="2773",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[
            ("2026-12-20 11:45:00", "9.9", "O"),  # shadowed by archive
            ("2026-12-21 17:00:00", "2.5", "O"),
            ("2026-12-21 17:15:00", "2.6", "O"),
        ],
    )
    lh_2773 = _smhi_csv(
        station_name="ÅKESTA KVARN 3",
        station_id="2773",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[
            ("2026-12-21 17:15:00", "8.8", "O"),  # shadowed by latest-day
            ("2026-12-21 17:30:00", "2.7", "O"),
        ],
    )
    url_map: dict[str, tuple[int, bytes]] = {
        observation_csv_url("2", "2773", "corrected-archive"): (200, ca_2773),
        observation_csv_url("2", "2773", "latest-day"): (200, ld_2773),
        observation_csv_url("2", "2773", "latest-hour"): (200, lh_2773),
    }

    class _MapTransport:
        def __init__(self, table: dict[str, tuple[int, bytes]]) -> None:
            self.table = table
            self.urls: list[str] = []

        def send(self, req: TransportRequest) -> TransportResponse:
            self.urls.append(req.url)
            status, body = self.table[req.url]
            if status >= 400:
                _raise_http(req, status, body)
            return TransportResponse(body, status, _RETRIEVED_AT, "text/plain;charset=UTF-8", req.url, {})

    t1 = _MapTransport(url_map)
    monkeypatch.setattr(discovery, "HttpClient", lambda: t1)
    sel_2773 = rr.find(provider="se_smhi", station="2773", frequency="PT15M")
    res_recent = rr.fetch(
        sel_2773,
        start="2026-12-20T11:30:00",
        end="2026-12-21T17:30:00",
        cache="reuse",
    )
    assert len(t1.urls) == 3
    assert [i.code for i in res_recent.issues] == ["provenance.citation_not_established"]
    assert res_recent.data.sort("time")["value"].to_list() == pytest.approx([2.0, 2.1, 2.5, 2.6, 2.7])
    assert res_recent.to_polars(annotations=True).sort("time")["quality"].to_list() == ["G", "G", "O", "O", "O"]

    # Historical sub-window inside corrected-archive hits cache="reuse" offline with 0 HTTP calls!
    t_empty = _MapTransport({})
    monkeypatch.setattr(discovery, "HttpClient", lambda: t_empty)
    res_offline = rr.fetch(
        sel_2773,
        start="2026-12-20T11:30:00",
        end="2026-12-20T11:45:00",
        cache="reuse",
    )
    assert t_empty.urls == []
    assert res_offline.data.sort("time")["value"].to_list() == pytest.approx([2.0, 2.1])

    # Explicit cache="refresh" revises archived value and quality code in place.
    ca_2773_rev = _smhi_csv(
        station_name="ÅKESTA KVARN 3",
        station_id="2773",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[
            ("2026-12-20 11:30:00", "2.0", "G"),
            ("2026-12-20 11:45:00", "2.25", "Y"),
        ],
    )
    t_ref = _MapTransport(
        {
            observation_csv_url("2", "2773", "corrected-archive"): (200, ca_2773_rev),
            observation_csv_url("2", "2773", "latest-day"): (200, ld_2773),
            observation_csv_url("2", "2773", "latest-hour"): (200, lh_2773),
        }
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: t_ref)
    res_ref = rr.fetch(
        sel_2773,
        start="2026-12-20T11:30:00",
        end="2026-12-20T11:45:00",
        cache="refresh",
    )
    assert len(t_ref.urls) == 3
    assert res_ref.data.sort("time")["value"].to_list() == pytest.approx([2.0, 2.25])
    assert res_ref.to_polars(annotations=True).sort("time")["quality"].to_list() == ["G", "Y"]

    # 2. Inactive station rolling 404 is suppressed with provenance URL preserved, and sibling 404/malformed failures isolate cleanly.
    ca_10434 = _smhi_csv(
        station_name="BARLINGBO",
        station_id="10434",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2012-09-08", "1.2", "G"), ("2012-09-09", "1.3", "G")],
    )
    t_inact = _MapTransport(
        {
            observation_csv_url("1", "10434", "corrected-archive"): (200, ca_10434),
            observation_csv_url("1", "10434", "latest-day"): (404, b"<html>404</html>"),
        }
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: t_inact)
    sel_10434 = rr.find(provider="se_smhi", station="10434", frequency="P1D")
    res_inact = rr.fetch(sel_10434, start="2012-09-08", end="2026-12-21", cache="reuse")
    assert [i.code for i in res_inact.issues] == ["provenance.citation_not_established"]
    assert res_inact.data["value"].to_list() == pytest.approx([1.2, 1.3])
    assert any(inv.completeness is InventoryCompleteness.COMPLETE for inv in res_inact.inventories)
    assert any("period/latest-day/data.csv" in str(c.get("url", "")) for c in res_inact.provenance.calls_made)

    # 3. Multi-station failure isolation & on_issue="raise" vs "ignore": archive 404 and malformed CSV isolate from healthy sibling.
    ca_2357 = _smhi_csv(
        station_name="ABISKO",
        station_id="2357",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2024-01-01", "5.0", "G")],
    )
    t_mixed = _MapTransport(
        {
            observation_csv_url("1", "2357", "corrected-archive"): (200, ca_2357),
            observation_csv_url("1", "1069", "corrected-archive"): (404, b"<html>404</html>"),
            observation_csv_url("1", "10434", "corrected-archive"): (200, b"corrupt-csv-body"),
        }
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: t_mixed)
    sel_mixed = rr.pick(
        rr.find(provider="se_smhi", frequency="P1D"),
        station=["2357", "1069", "10434"],
    )
    assert not isinstance(sel_mixed, ObservationResult)
    res_mixed = rr.fetch(sel_mixed, start="2024-01-01", end="2024-01-01", cache="bypass", on_issue="ignore")
    assert res_mixed.data["station_id"].to_list() == ["2357"]
    assert res_mixed.data["value"].to_list() == pytest.approx([5.0])
    failed_stations = {o.station_id for o in res_mixed.outcomes if o.status is OutcomeStatus.FAILED}
    assert failed_stations == {"1069", "10434"}
    assert {"source.http_not_found", "source.unsupported_structure"} <= {i.code for i in res_mixed.issues}

    with pytest.raises(IssuePolicyError):
        rr.fetch(sel_mixed, start="2024-01-01", end="2024-01-01", cache="bypass", on_issue="raise")
