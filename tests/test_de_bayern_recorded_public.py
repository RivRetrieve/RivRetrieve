"""Public replay of retained Germany (Bavaria) LfU GKD Bayern (``de_bayern``) captures via find/pick/fetch."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit  # noqa: TID251 - URL parsing for retained receipt replay only

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import TRANSPORT_POLICY, HttpMethod, TransportRequest, TransportResponse

_SCOPE = "maintenance/observations/de_bayern/retrieval"
_GKD_ACCEPT = "text/html,application/xhtml+xml,*/*"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _load_capture(root: Path, group: str, slug: str) -> tuple[bytes, dict[str, object]]:
    base = root / _SCOPE / group / slug
    return base.with_suffix(".body").read_bytes(), json.loads(base.with_suffix(".receipt.json").read_text("utf-8"))


def _envelope_from_capture(root: Path, group: str, slug: str) -> RecordingEnvelope:
    """Construct an exact ReplayTransport envelope from a retained capture and HTTP receipt."""
    body, receipt = _load_capture(root, group, slug)
    parts = urlsplit(str(receipt["url"]))
    params = {k: vals[0] for k, vals in parse_qs(parts.query, keep_blank_values=True).items()} if parts.query else None
    retrieved_raw = str(receipt["retrieved_at"]).replace("Z", "+00:00")
    media_type = str(receipt.get("media_type") or "text/html; charset=utf-8")
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            f"{parts.scheme}://{parts.netloc}{parts.path}",
            params,
            ordinary_headers={"Accept": _GKD_ACCEPT, "User-Agent": TRANSPORT_POLICY.user_agent},
        ),
        content=body,
        status_code=int(str(receipt["http_status"])),
        retrieved_at=datetime.fromisoformat(retrieved_raw),
        content_type=media_type,
    )


def _install_planned_replay(
    monkeypatch: pytest.MonkeyPatch,
    root: Path,
    group: str,
    slug: str,
    *,
    expected_params: dict[str, str],
    expected_url: str | None = None,
    status_override: int | None = None,
) -> list[TransportRequest]:
    """Replay a Step 1 capture while asserting the planner's exact target URL and query parameters."""
    body, receipt = _load_capture(root, group, slug)
    source = urlsplit(str(receipt["url"]))
    source_base_url = expected_url if expected_url is not None else f"{source.scheme}://{source.netloc}{source.path}"
    status = status_override if status_override is not None else int(str(receipt["http_status"]))
    retrieved_at = datetime.fromisoformat(str(receipt["retrieved_at"]).replace("Z", "+00:00"))
    media_type = str(receipt.get("media_type") or "text/html; charset=utf-8")
    seen: list[TransportRequest] = []

    class _PlannedReplayClient:
        def send(self, request: TransportRequest) -> TransportResponse:
            assert request.url == source_base_url
            assert dict(request.params or {}) == expected_params
            assert dict(request.headers).get("Accept") == _GKD_ACCEPT
            seen.append(request)
            return TransportResponse(
                content=body,
                status_code=status,
                retrieved_at=retrieved_at,
                content_type=media_type,
                url=request.url,
                request_parameters=dict(request.params or {}),
            )

    monkeypatch.setattr(discovery, "HttpClient", _PlannedReplayClient)
    return seen


def _assert_series_identity_parity(selection_series: pl.DataFrame, fetched: rr.FetchResult) -> None:
    fetched_series = rr.series(fetched).sort("product_id")
    expected_series = selection_series.sort("product_id")
    assert fetched_series["series_id"].to_list() == expected_series["series_id"].to_list()
    assert fetched_series["facts_id"].to_list() == expected_series["facts_id"].to_list()
    assert fetched_series["published_id"].to_list() == expected_series["published_id"].to_list()
    assert set(fetched.data["series_id"].unique().to_list()) == set(expected_series["series_id"].to_list())
    assert set(fetched.data["facts_id"].unique().to_list()) == set(expected_series["facts_id"].to_list())


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_all_12_admitted_products_and_cache_reuse(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = ReplayTransport(
        (
            _envelope_from_capture(retained_evidence_root, "access_web", "daily-q-11944004-2024"),
            _envelope_from_capture(retained_evidence_root, "access_web", "daily-w-11944004-2024"),
            _envelope_from_capture(retained_evidence_root, "access_web", "daily-wt-10091008-2024"),
            _envelope_from_capture(retained_evidence_root, "verification_web", "docs-subdaily-q-16005701-202406"),
            _envelope_from_capture(retained_evidence_root, "verification_web", "docs-subdaily-w-16005701-202406"),
            _envelope_from_capture(retained_evidence_root, "verification_web", "docs-subdaily-wt-16005701-202406"),
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
    exercised_products: set[str] = set()

    # 1. Co-fetched daily discharge (3 products in 1 GET) on 11944004
    q_sel = rr.find(provider="de_bayern", station="11944004", quantity="discharge", frequency="P1D")
    q_sel_series = rr.series(q_sel).sort("product_id")
    q_picked = rr.pick(q_sel, series_id=q_sel_series["series_id"].to_list())
    q_res = rr.fetch(q_picked, start="2024-01-01", end="2024-12-31", cache="reuse", receipts=True)
    assert q_res.issues == ()
    assert q_res.receipts is not None and len(q_res.receipts.entries) == 1
    assert all(out.status is OutcomeStatus.SUCCESS for out in q_res.outcomes)
    _assert_series_identity_parity(q_sel_series, q_res)
    for prod, first_val, last_val in (
        ("discharge_daily_mean", 2.67, 2.96),
        ("discharge_daily_max", 3.18, 3.13),
        ("discharge_daily_min", 2.32, 2.47),
    ):
        sub = q_res.data.filter(pl.col("product_id") == prod).sort("time")
        assert sub.height == 366
        assert sub["unit"].unique().to_list() == ["m3/s"]
        assert sub["time"][0] == datetime(2024, 1, 1)
        assert sub["value"][0] == pytest.approx(first_val)
        assert sub["time"][-1] == datetime(2024, 12, 31)
        assert sub["value"][-1] == pytest.approx(last_val)
        exercised_products.add(prod)
    q_ann = rr.annotations(q_res, schema="de_bayern.series")
    assert q_ann.height == 3
    assert q_ann["is_virtual_gauge"].unique().to_list() == [False]
    assert q_ann["operator"].unique().to_list() == ["Wasserwirtschaftsamt Donauwörth"]

    # 2. Co-fetched daily stage (3 products in 1 GET, cm -> m + vertical_datum) on 11944004
    w_sel = rr.find(provider="de_bayern", station="11944004", quantity="stage", frequency="P1D")
    w_sel_series = rr.series(w_sel).sort("product_id")
    w_picked = rr.pick(w_sel, series_id=w_sel_series["series_id"].to_list())
    w_res = rr.fetch(w_picked, start="2024-01-01", end="2024-12-31", cache="bypass", receipts=True)
    assert w_res.issues == ()
    assert w_res.receipts is not None and len(w_res.receipts.entries) == 1
    _assert_series_identity_parity(w_sel_series, w_res)
    assert rr.series(w_res)["vertical_datum"].unique().to_list() == ["m NHN (DHHN2016)"]
    for prod, first_val, last_val in (
        ("stage_daily_mean", 0.31, 0.29),
        ("stage_daily_max", 0.34, 0.29),
        ("stage_daily_min", 0.29, 0.26),
    ):
        sub = w_res.data.filter(pl.col("product_id") == prod).sort("time")
        assert sub.height == 366
        assert sub["source_unit"].unique().to_list() == ["cm"]
        assert sub["unit"].unique().to_list() == ["m"]
        assert sub["value"][0] == pytest.approx(first_val)
        assert sub["value"][-1] == pytest.approx(last_val)
        exercised_products.add(prod)

    # 3. Co-fetched daily water temperature (3 products in 1 GET) on 10091008
    wt_sel = rr.find(provider="de_bayern", station="10091008", quantity="temperature", frequency="P1D")
    wt_sel_series = rr.series(wt_sel).sort("product_id")
    wt_picked = rr.pick(wt_sel, series_id=wt_sel_series["series_id"].to_list())
    wt_res = rr.fetch(wt_picked, start="2024-01-01", end="2024-12-31", cache="bypass", receipts=True)
    assert wt_res.issues == ()
    assert wt_res.receipts is not None and len(wt_res.receipts.entries) == 1
    _assert_series_identity_parity(wt_sel_series, wt_res)
    for prod, first_val, last_val in (
        ("temperature_daily_mean", 6.2, 3.3),
        ("temperature_daily_max", 6.7, 3.9),
        ("temperature_daily_min", 5.8, 2.9),
    ):
        sub = wt_res.data.filter(pl.col("product_id") == prod).sort("time")
        assert sub.height == 366
        assert sub["unit"].unique().to_list() == ["degC"]
        assert sub["value"][0] == pytest.approx(first_val)
        assert sub["value"][-1] == pytest.approx(last_val)
        exercised_products.add(prod)
    wt_ann = rr.annotations(wt_res, schema="de_bayern.series")
    assert wt_ann.height == 3
    assert wt_ann["operator"].unique().to_list() == ["Wasserstraßen- und Schifffahrtsamt Donau MDK"]

    # 4. All 3 sub-daily products on 16005701 (exact start_extension 31.05.2024..08.06.2024 -> 768 clipped rows)
    muc_sel = rr.find(provider="de_bayern", station="16005701")
    muc_all_series = rr.series(muc_sel)
    w_sub_picked = None
    w_sub_first_res = None
    for prod, unit, first_val, last_val, expected_datum in (
        ("discharge_subdaily", "m3/s", 172.0, 241.0, None),
        ("stage_subdaily", "m", 1.81, 2.20, "m NN (DHHN12)"),
        ("temperature_subdaily", "degC", 12.2, 13.9, None),
    ):
        row_series = muc_all_series.filter(pl.col("product_id") == prod)
        picked = rr.pick(muc_sel, series_id=row_series["series_id"].to_list())
        cache_mode = "reuse" if prod == "stage_subdaily" else "bypass"
        res = rr.fetch(picked, start="2024-06-01", end="2024-06-08", cache=cache_mode, receipts=True)
        assert res.issues == ()
        assert res.receipts is not None and len(res.receipts.entries) == 1
        assert [out.status for out in res.outcomes] == [OutcomeStatus.SUCCESS]
        _assert_series_identity_parity(row_series, res)
        rows_sorted = res.data.sort("time")
        assert rows_sorted.height == 768
        assert rows_sorted["unit"].unique().to_list() == [unit]
        assert rows_sorted["time"][0] == datetime(2024, 6, 1, 0, 0)
        assert rows_sorted["time"][-1] == datetime(2024, 6, 8, 23, 45)
        assert rows_sorted["value"][0] == pytest.approx(first_val)
        assert rows_sorted["value"][-1] == pytest.approx(last_val)
        if expected_datum is not None:
            assert rr.series(res)["vertical_datum"].to_list() == [expected_datum]
            w_sub_picked = picked
            w_sub_first_res = res
        ann = rr.annotations(res, schema="de_bayern.series")
        assert ann.height == 1
        assert ann["is_virtual_gauge"].to_list() == [False]
        assert ann["operator"].to_list() == ["Wasserwirtschaftsamt München"]
        exercised_products.add(prod)

    assert len(exercised_products) == 12
    assert exercised_products == set(rr.products(provider="de_bayern"))

    # 5. Persistent cache reuse: empty ReplayTransport guarantees zero extra transport calls
    empty_replay = ReplayTransport(())
    monkeypatch.setattr(discovery, "HttpClient", lambda: empty_replay)

    q_cached = rr.fetch(q_picked, start="2024-01-01", end="2024-12-31", cache="reuse")
    assert q_cached.issues == ()
    _assert_series_identity_parity(q_sel_series, q_cached)
    assert q_cached.data.sort("product_id", "time").equals(q_res.data.sort("product_id", "time"))
    assert rr.annotations(q_cached, schema="de_bayern.series").sort("series_id").equals(q_ann.sort("series_id"))

    assert w_sub_picked is not None and w_sub_first_res is not None
    w_sub_cached = rr.fetch(w_sub_picked, start="2024-06-01", end="2024-06-08", cache="reuse")
    assert w_sub_cached.issues == ()
    assert w_sub_cached.data.sort("time").equals(w_sub_first_res.data.sort("time"))
    assert rr.series(w_sub_cached)["vertical_datum"].to_list() == ["m NN (DHHN12)"]
    assert rr.annotations(w_sub_cached, schema="de_bayern.series")["operator"].to_list() == [
        "Wasserwirtschaftsamt München"
    ]


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_deep_historical_reach_and_32day_subdaily_chunk(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = ReplayTransport(
        (
            _envelope_from_capture(retained_evidence_root, "step6_web", "hist-daily-q-24022003-1900-1904"),
            _envelope_from_capture(retained_evidence_root, "verification_web", "hist-daily-q-11402001-1901-1905"),
            _envelope_from_capture(retained_evidence_root, "access_web", "subdaily-q-11402001-1980"),
            _envelope_from_capture(retained_evidence_root, "step6_web", "subdaily-q-16005701-32day-202406"),
            _envelope_from_capture(retained_evidence_root, "step6_web", "estreams-daily-q-14107008-2012-2016"),
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    # 1. Live 1900-1904 deep historical reach on 24022003 (Schweinfurt Neuer Hafen / Main)
    h1900_sel = rr.find(
        provider="de_bayern", station="24022003", quantity="discharge", frequency="P1D", statistic="mean"
    )
    h1900_series = rr.series(h1900_sel)
    h1900 = rr.fetch(
        rr.pick(h1900_sel, series_id=h1900_series["series_id"].to_list()),
        start="1900-01-01",
        end="1904-12-31",
        cache="bypass",
    )
    assert h1900.issues == ()
    assert [out.status for out in h1900.outcomes] == [OutcomeStatus.SUCCESS]
    _assert_series_identity_parity(h1900_series, h1900)
    h1900_sorted = h1900.data.sort("time")
    assert h1900_sorted.height == 1826
    assert h1900_sorted["value"].null_count() == 0
    assert h1900_sorted["time"][0] == datetime(1900, 1, 1)
    assert h1900_sorted["value"][0] == pytest.approx(55.4)
    assert h1900_sorted["time"][-1] == datetime(1904, 12, 31)
    assert h1900_sorted["value"][-1] == pytest.approx(53.7)
    assert rr.annotations(h1900, schema="de_bayern.series")["operator"].to_list() == [
        "Wasserstraßen- und Schifffahrtsamt Main"
    ]

    # 2. Retained 1901-1905 daily Q and 1980 sub-daily Q on 11402001 (Kempten / Iller)
    k_sel = rr.find(provider="de_bayern", station="11402001", quantity="discharge")
    k_series = rr.series(k_sel)
    k_daily_id = k_series.filter(pl.col("product_id") == "discharge_daily_mean")["series_id"][0]
    k_daily = rr.fetch(rr.pick(k_sel, series_id=[k_daily_id]), start="1901-01-01", end="1905-12-31", cache="bypass")
    assert k_daily.issues == ()
    k_daily_sorted = k_daily.data.sort("time")
    assert k_daily_sorted.height == 1826
    assert k_daily_sorted["time"][0] == datetime(1901, 1, 1)
    assert k_daily_sorted["value"][0] == pytest.approx(14.6)
    assert k_daily_sorted["time"][-1] == datetime(1905, 12, 31)
    assert k_daily_sorted["value"][-1] == pytest.approx(20.5)

    k_sub_id = k_series.filter(pl.col("product_id") == "discharge_subdaily")["series_id"][0]
    k_1980 = rr.fetch(rr.pick(k_sel, series_id=[k_sub_id]), start="1980-01-02", end="1980-01-02", cache="bypass")
    assert k_1980.issues == ()
    k_1980_sorted = k_1980.data.sort("time")
    assert k_1980_sorted.height == 96
    assert k_1980_sorted["time"][0] == datetime(1980, 1, 2, 0, 0)
    assert k_1980_sorted["value"][0] == pytest.approx(19.7)
    assert k_1980_sorted["time"][-1] == datetime(1980, 1, 2, 23, 45)
    assert k_1980_sorted["value"][-1] == pytest.approx(19.9)

    # 3. Live 32-calendar-day sub-daily chunk continuity on 16005701 (wire 31.05.2024..01.07.2024 -> 2,976 rows)
    m_sel = rr.find(provider="de_bayern", station="16005701", quantity="discharge")
    m_sub_series = rr.series(m_sel).filter(pl.col("product_id") == "discharge_subdaily")
    s32 = rr.fetch(
        rr.pick(m_sel, series_id=m_sub_series["series_id"].to_list()),
        start="2024-06-01",
        end="2024-07-01",
        cache="bypass",
        receipts=True,
    )
    assert s32.issues == ()
    assert s32.receipts is not None and len(s32.receipts.entries) == 1
    _assert_series_identity_parity(m_sub_series, s32)
    s32_sorted = s32.data.sort("time")
    assert s32_sorted.height == 2976
    assert s32_sorted["time"][0] == datetime(2024, 6, 1, 0, 0)
    assert s32_sorted["time"][3] == datetime(2024, 6, 1, 0, 45)
    assert s32_sorted["time"][-1] == datetime(2024, 7, 1, 23, 45)
    assert s32_sorted["value"][0] == pytest.approx(172.0)
    assert s32_sorted["value"][-1] == pytest.approx(130.0)

    # 4. Step 6 E-STREAMS cohort witness (5-year chunk 2012-2016, 1,827 days)
    es_sel = rr.find(provider="de_bayern", station="14107008", quantity="discharge", frequency="P1D", statistic="mean")
    es_res = rr.fetch(es_sel, start="2012-01-01", end="2016-12-31", cache="bypass")
    assert es_res.issues == ()
    assert es_res.data.height == 1827
    assert es_res.data["value"].null_count() == 0


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_multiregion_dst_nulls_negative_stage_and_empty_vs_waf(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # 1. Multi-region spring-forward DST (01:45 -> 04:00 jump) and autumn-fallback DST (92 rows)
    for station_id, slug in (
        ("11944004", "subdaily-q-11944004-dst-spring-2024"),
        ("12327003", "stratified-subdaily-q-bayern-12327003-dst-spring-2024"),
        ("24118000", "stratified-subdaily-q-elbe-24118000-dst-spring-2024"),
    ):
        seen = _install_planned_replay(
            monkeypatch,
            retained_evidence_root,
            "access_web",
            slug,
            expected_params={"beginn": "30.03.2024", "ende": "31.03.2024"},
        )
        sel = rr.find(provider="de_bayern", station=station_id, quantity="discharge")
        sub_id = rr.series(sel).filter(pl.col("product_id") == "discharge_subdaily")["series_id"][0]
        res = rr.fetch(rr.pick(sel, series_id=[sub_id]), start="2024-03-31", end="2024-03-31", cache="bypass")
        assert len(seen) == 1
        assert res.issues == ()
        assert [out.status for out in res.outcomes] == [OutcomeStatus.SUCCESS]
        assert res.outcomes[0].coverage == "interval"
        ts_list = res.data.sort("time")["time"].to_list()
        assert datetime(2024, 3, 31, 1, 45) in ts_list
        assert datetime(2024, 3, 31, 4, 0) in ts_list
        assert all(ts.hour not in (2, 3) for ts in ts_list)

    autumn_seen = _install_planned_replay(
        monkeypatch,
        retained_evidence_root,
        "access_web",
        "subdaily-q-11944004-dst-autumn-2024",
        expected_params={"beginn": "26.10.2024", "ende": "27.10.2024"},
    )
    sel_119_q = rr.find(provider="de_bayern", station="11944004", quantity="discharge")
    sub_id_119 = rr.series(sel_119_q).filter(pl.col("product_id") == "discharge_subdaily")["series_id"][0]
    autumn_res = rr.fetch(
        rr.pick(sel_119_q, series_id=[sub_id_119]), start="2024-10-27", end="2024-10-27", cache="bypass"
    )
    assert len(autumn_seen) == 1
    assert autumn_res.issues == ()
    assert [out.status for out in autumn_res.outcomes] == [OutcomeStatus.SUCCESS]
    assert autumn_res.outcomes[0].coverage == "interval"
    assert autumn_res.data.height == 92

    # 2. "--" published nulls preserved on daily 1966 max/min and sub-daily water temperature
    _install_planned_replay(
        monkeypatch,
        retained_evidence_root,
        "access_web",
        "daily-q-11944004-1966",
        expected_params={"beginn": "01.01.1966", "ende": "31.12.1966"},
    )
    sel_119_daily = rr.find(provider="de_bayern", station="11944004", quantity="discharge", frequency="P1D")
    res_1966 = rr.fetch(sel_119_daily, start="1966-11-01", end="1966-12-31", cache="bypass")
    assert res_1966.issues == ()
    mean_66 = res_1966.data.filter(pl.col("product_id") == "discharge_daily_mean")
    max_66 = res_1966.data.filter(pl.col("product_id") == "discharge_daily_max")
    min_66 = res_1966.data.filter(pl.col("product_id") == "discharge_daily_min")
    assert mean_66.height == 61 and mean_66["value"].null_count() == 0
    assert max_66.height == 61 and max_66["value"].null_count() == 61
    assert min_66.height == 61 and min_66["value"].null_count() == 61

    _install_planned_replay(
        monkeypatch,
        retained_evidence_root,
        "access_web",
        "subdaily-wt-10091008-recent",
        expected_params={"beginn": "27.11.2026", "ende": "04.12.2026"},
    )
    wt_sel = rr.find(provider="de_bayern", station="10091008", quantity="temperature")
    wt_sub_id = rr.series(wt_sel).filter(pl.col("product_id") == "temperature_subdaily")["series_id"][0]
    wt_res = rr.fetch(rr.pick(wt_sel, series_id=[wt_sub_id]), start="2026-11-28", end="2026-12-04", cache="bypass")
    assert wt_res.issues == ()
    assert wt_res.data.height == 263
    assert wt_res.data["value"].null_count() == 11

    # 3. Negative stage converted cm -> m (-53 cm -> -0.53 m) with vertical_datum preserved
    _install_planned_replay(
        monkeypatch,
        retained_evidence_root,
        "access_web",
        "daily-w-10039802-neg-stage-2026",
        expected_params={"beginn": "01.01.2026", "ende": "31.12.2026"},
    )
    neg_sel = rr.find(provider="de_bayern", station="10039802", quantity="stage", frequency="P1D", statistic="min")
    neg_series = rr.series(neg_sel)
    neg_res = rr.fetch(
        rr.pick(neg_sel, series_id=neg_series["series_id"].to_list()),
        start="2026-11-25",
        end="2026-12-04",
        cache="bypass",
    )
    assert neg_res.issues == ()
    _assert_series_identity_parity(neg_series, neg_res)
    assert neg_res.data["unit"].unique().to_list() == ["m"]
    assert neg_res.data["value"].min() == pytest.approx(-0.53)
    assert rr.series(neg_res)["vertical_datum"].to_list() == ["m NN (DHHN12)"]

    # 4. Virtual gauge annotation (is_virtual_gauge=True on 16005703)
    _install_planned_replay(
        monkeypatch,
        retained_evidence_root,
        "access_web",
        "daily-q-16005703-virtuell-2024",
        expected_params={"beginn": "01.01.2024", "ende": "31.12.2024"},
    )
    virt_sel = rr.find(
        provider="de_bayern", station="16005703", quantity="discharge", frequency="P1D", statistic="mean"
    )
    virt_res = rr.fetch(virt_sel, start="2024-01-01", end="2024-01-10", cache="bypass")
    assert virt_res.issues == ()
    assert virt_res.data.height == 10
    assert rr.annotations(virt_res, schema="de_bayern.series")["is_virtual_gauge"].to_list() == [True]

    # 5. Affirmative EMPTY (both exact ReplayTransport 1901-1905 stage and 1850 discharge) vs WAF HTTP 200 FAILED
    empty_replay = ReplayTransport(
        (_envelope_from_capture(retained_evidence_root, "verification_web", "hist-daily-w-11402001-1901-1905"),)
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: empty_replay)
    empty_w_sel = rr.find(provider="de_bayern", station="11402001", quantity="stage", frequency="P1D", statistic="mean")
    empty_w = rr.fetch(empty_w_sel, start="1901-01-01", end="1905-12-31", cache="bypass")
    assert empty_w.data.is_empty()
    assert [out.status for out in empty_w.outcomes] == [OutcomeStatus.EMPTY]
    assert empty_w.issues == ()

    _install_planned_replay(
        monkeypatch,
        retained_evidence_root,
        "access_web",
        "daily-q-11944004-1850-empty",
        expected_params={"beginn": "01.01.1850", "ende": "31.12.1850"},
    )
    sel_119_mean = rr.find(
        provider="de_bayern", station="11944004", quantity="discharge", frequency="P1D", statistic="mean"
    )
    empty_1850 = rr.fetch(sel_119_mean, start="1850-01-01", end="1850-01-10", cache="bypass")
    assert empty_1850.data.is_empty()
    assert [out.status for out in empty_1850.outcomes] == [OutcomeStatus.EMPTY]
    assert empty_1850.issues == ()

    _install_planned_replay(
        monkeypatch,
        retained_evidence_root,
        "access_web",
        "error-missing-station-99999999",
        expected_url="https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/achsheim-11944004/jahreswerte/tabelle",
        expected_params={"beginn": "01.01.1850", "ende": "31.12.1850"},
        status_override=200,
    )
    waf_res = rr.fetch(sel_119_mean, start="1850-01-01", end="1850-01-10", cache="bypass", on_issue="ignore")
    assert waf_res.data.is_empty()
    assert [out.status for out in waf_res.outcomes] == [OutcomeStatus.FAILED]
    assert any(issue.code == "source.unsupported_structure" for issue in waf_res.issues)
