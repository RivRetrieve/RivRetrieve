"""Public replay of retained Israel Water Authority (``il_iwa``) CKAN captures via find/pick/fetch."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.providers.il_iwa.parse import parse_package_resources
from rivretrieve._internal.providers.il_iwa.series import (
    SPECS_BY_PRODUCT_ID,
    level_discharge_ld1_physical_facts,
    physical_facts,
)
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

_SCOPE = "maintenance/observations/il_iwa/retrieval"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _load(root: Path, group: str, slug: str) -> tuple[bytes, dict[str, object]]:
    base = root / _SCOPE / group / slug
    return base.with_suffix(".body").read_bytes(), json.loads(base.with_suffix(".receipt.json").read_text("utf-8"))


def _receipt_dt(rcpt: dict[str, object]) -> datetime:
    raw = str(rcpt.get("retrieved_at") or rcpt.get("acquired_at_utc") or rcpt.get("acquired_at"))
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(UTC)


def _install_replay(monkeypatch: pytest.MonkeyPatch, resolver) -> list[TransportRequest]:
    seen: list[TransportRequest] = []

    class _ReplayClient:
        def send(self, req: TransportRequest) -> TransportResponse:
            seen.append(req)
            body, rcpt = resolver(req)
            status = int(str(rcpt.get("status_code", 200)))
            if status >= 400:
                raise TransportFailure(
                    req,
                    TransportFailureReason.HTTP_STATUS,
                    1,
                    status_code=status,
                    category=TransportFailureCategory.HTTP_STATUS,
                )
            return TransportResponse(
                content=body,
                status_code=status,
                retrieved_at=_receipt_dt(rcpt),
                content_type=str(rcpt.get("content_type") or "application/json; charset=utf-8"),
                url=req.url,
                request_parameters=dict(req.params or {}),
            )

    monkeypatch.setattr(discovery, "HttpClient", lambda: _ReplayClient())
    return seen


def _select(station: str | list[str], *products: str) -> rr.Selection:
    sel = rr.find(provider="il_iwa", station=station)
    sids = rr.series(sel).filter(pl.col("product_id").is_in(products))["series_id"].to_list()
    assert sids
    return rr.pick(sel, series_id=sids)


@pytest.mark.recorded(_SCOPE)
def test_public_recorded_il_iwa_replays_across_all_three_packages(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    ld_pkg = _load(retained_evidence_root, "access_web", "il-iwa-pkg-level-discharge")
    hg_pkg = _load(retained_evidence_root, "access_web", "il-iwa-pkg-hidrograph")
    mx_pkg = _load(retained_evidence_root, "access_web", "il-iwa-pkg-maxdischarge-yearlyvolume")

    ld_routes = parse_package_resources("level_discharge", ld_pkg[0])
    hg_routes = parse_package_resources("hidrograph", hg_pkg[0])

    # 1. level_discharge: LD[1] + LD[6] dual facts under one series_id, LD[6] offline reuse,
    #    LD[7] multi-station batch (1,095 measured + 365 unmeasured), 30131 (730 unmeasured), empty future HY.
    ld1_2105 = _load(retained_evidence_root, "series_meaning_web", "il-iwa-sm-ld-r1-2105-1966")
    ld6_2105 = _load(retained_evidence_root, "series_meaning_web", "il-iwa-sm-ld-r6-2105-2019")
    ld7_batch = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-ld-r7-multi-station-multi-hy")
    ld7_30131 = _load(retained_evidence_root, "series_meaning_web", "il-iwa-sm-ld-r7-30131")
    ld7_empty = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-ld-r7-empty-future-hy")

    def _ld_resolve(req: TransportRequest):
        params = req.params or {}
        if req.url.endswith("/package_show"):
            return ld_pkg
        rid = str(params["resource_id"])
        filters = json.loads(str(params["filters"]))
        if rid == ld_routes[1].resource_id:
            return ld1_2105
        if rid == ld_routes[6].resource_id:
            return ld6_2105
        if rid == ld_routes[7].resource_id:
            if filters.get("שנה הידרולוגית") == "2025/2026":
                return ld7_empty
            if isinstance(filters.get("זיהוי תחנה הידרומטרית"), list):
                return ld7_batch
            if filters.get("זיהוי תחנה הידרומטרית") == 30131:
                return ld7_30131
        raise AssertionError(f"Unexpected LD request: {req.url} {params}")

    seen = _install_replay(monkeypatch, _ld_resolve)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "public_cache"))

    picked_2105 = _select("2105", "level_discharge_daily_discharge")
    sid_2105 = rr.series(picked_2105)["series_id"].item()

    res_ld1 = rr.fetch(picked_2105, start="1966-10-01", end="1967-09-30", cache="reuse")
    assert res_ld1.data.height == 365
    assert res_ld1.data["series_id"].unique().to_list() == [sid_2105]
    assert res_ld1.data["facts_id"].unique().to_list() == [level_discharge_ld1_physical_facts().facts_id]

    res_ld6 = rr.fetch(picked_2105, start="2019-10-01", end="2020-09-30", cache="reuse")
    assert res_ld6.data.height == 366
    assert res_ld6.data["series_id"].unique().to_list() == [sid_2105]
    assert res_ld6.data["facts_id"].unique().to_list() == [
        physical_facts(SPECS_BY_PRODUCT_ID["level_discharge_daily_discharge"]).facts_id
    ]
    seen.clear()
    res_ld6_cached = rr.fetch(picked_2105, start="2019-10-01", end="2020-09-30", cache="reuse")
    assert len(seen) == 0
    assert res_ld6_cached.data.height == 366

    picked_ld_batch = _select(["2105", "30131"], "level_discharge_daily_discharge")
    seen.clear()
    res_ld7_batch = rr.fetch(picked_ld_batch, start="2021-10-01", end="2023-09-30", cache="refresh")
    assert len(seen) == 2
    assert res_ld7_batch.data.height == 1095
    ld7_ann_cat = rr.annotations(res_ld7_batch)
    assert ld7_ann_cat["schema"].unique().to_list() == ["il_iwa.level_discharge"]
    assert ld7_ann_cat["unmeasured_count"].unique().to_list() == [365]
    assert rr.annotations(res_ld7_batch, schema="il_iwa.level_discharge").height == 1460

    picked_30131_ld = _select("30131", "level_discharge_daily_discharge")
    res_ld7_30131 = rr.fetch(picked_30131_ld, start="2020-10-01", end="2024-09-30", cache="refresh")
    assert res_ld7_30131.data.height == 731
    assert rr.annotations(res_ld7_30131)["unmeasured_count"].unique().to_list() == [730]

    res_ld7_empty = rr.fetch(picked_2105, start="2025-10-01", end="2026-09-30", cache="bypass")
    assert res_ld7_empty.data.height == 0
    assert [o.status for o in res_ld7_empty.outcomes] == [OutcomeStatus.UNRESOLVED]

    # 2. hidrograph: 3-page 18131 pagination (29,925 raw rows), 30131 segment jump, 31198 negative stage, empty HY
    hg_p0 = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-hg-r3-18131-p0")
    hg_p1 = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-hg-r3-18131-p1")
    hg_p2 = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-hg-r3-18131-p2")
    hg_30131 = _load(retained_evidence_root, "series_meaning_web", "il-iwa-sm-hg-r3-30131")
    hg_31198 = _load(retained_evidence_root, "series_meaning_web", "il-iwa-sm-hg-r0-31198-1988")
    hg_empty = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-hg-r3-empty-future-hy")

    def _hg_resolve(req: TransportRequest):
        params = req.params or {}
        if req.url.endswith("/package_show"):
            return hg_pkg
        rid = str(params["resource_id"])
        filters = json.loads(str(params["filters"]))
        offset = int(str(params.get("offset", 0)))
        if rid == hg_routes[3].resource_id and filters.get("זיהוי תחנה") == 18131:
            return {0: hg_p0, 10000: hg_p1, 20000: hg_p2}[offset]
        if rid == hg_routes[3].resource_id and filters.get("זיהוי תחנה") == 30131:
            return hg_30131
        if rid == hg_routes[0].resource_id and filters.get("זיהוי תחנה") == 31198:
            return hg_31198
        if rid == hg_routes[3].resource_id and filters.get("שנה הידרולוגית") == "2025/2026":
            return hg_empty
        raise AssertionError(f"Unexpected HG request: {req.url} {params}")

    seen = _install_replay(monkeypatch, _hg_resolve)
    picked_18131 = _select("18131", "hidrograph_event_discharge", "hidrograph_event_stage")
    res_18131 = rr.fetch(picked_18131, start="2019-10-01", end="2024-09-30", cache="bypass")
    assert len(seen) == 4  # 1 package_show + 3 shared pages across Q and H
    assert [i.code for i in res_18131.issues] == ["provenance.license_not_established"]
    raw_hg = (
        json.loads(hg_p0[0])["result"]["records"]
        + json.loads(hg_p1[0])["result"]["records"]
        + json.loads(hg_p2[0])["result"]["records"]
    )
    assert len(raw_hg) == 29925
    exp_q = sum(1 for r in raw_hg if r.get("ספיקה (מ''ק/שנייה)") is not None)
    exp_h = sum(1 for r in raw_hg if r.get("רום המים (מ')") is not None)
    assert res_18131.data.filter(pl.col("product_id") == "hidrograph_event_discharge").height == exp_q
    assert res_18131.data.filter(pl.col("product_id") == "hidrograph_event_stage").height == exp_h

    picked_30131_hg = _select("30131", "hidrograph_event_discharge", "hidrograph_event_stage")
    res_jump = rr.fetch(picked_30131_hg, start="2023-07-06", end="2023-07-06", cache="bypass")
    jump_ann = res_jump.to_polars(annotations=True).filter(
        (pl.col("product_id") == "hidrograph_event_discharge") & (pl.col("time") == datetime(2023, 7, 6, 12, 40, 0))
    )
    assert set(zip(jump_ann["value"].to_list(), jump_ann["record_type"].to_list(), strict=True)) == {
        (5.078, "סיום קטע"),
        (4.694, "התחלת קטע"),
    }

    picked_31198_hg = _select("31198", "hidrograph_event_stage")
    res_neg = rr.fetch(picked_31198_hg, start="1988-10-01", end="1989-09-30", cache="bypass")
    assert res_neg.data["value"].min() == pytest.approx(-212.85)

    picked_2105_hg = _select("2105", "hidrograph_event_discharge")
    res_hg_empty = rr.fetch(picked_2105_hg, start="2025-10-01", end="2026-09-30", cache="bypass")
    assert res_hg_empty.data.height == 0
    assert [o.status for o in res_hg_empty.outcomes] == [OutcomeStatus.UNRESOLVED]

    # 3. maxdischarge_yearlyvolume: multi-station batch + HTTP 404 invalid-resource fail-closed
    mx_batch = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-mx-multi-station")
    err_404 = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-err-invalid-resource")

    seen = _install_replay(monkeypatch, lambda req: mx_pkg if req.url.endswith("/package_show") else mx_batch)
    picked_mx = _select(["2105", "30131"], "maxdischarge_annual_peak_discharge", "maxdischarge_annual_peak_stage")
    res_mx = rr.fetch(picked_mx, start="1940-10-01", end="2025-09-30", cache="bypass")
    assert len(seen) == 2
    assert [i.code for i in res_mx.issues] == ["provenance.license_not_established"]
    assert res_mx.data.height > 100
    assert set(res_mx.data["series_id"].unique().to_list()) == set(rr.series(picked_mx)["series_id"].to_list())

    _install_replay(monkeypatch, lambda req: mx_pkg if req.url.endswith("/package_show") else err_404)
    res_404 = rr.fetch(picked_mx, start="2020-10-01", end="2025-09-30", cache="bypass", on_issue="ignore")
    assert res_404.data.height == 0
    assert all(o.status is OutcomeStatus.FAILED for o in res_404.outcomes)


@pytest.mark.recorded(_SCOPE)
def test_public_recorded_il_iwa_step6_far_back_multi_regime_and_cache_reuse(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Replay Step 6 far-back, multi-regime, and cross-resource captures with cache reuse checks."""
    ld_pkg = _load(retained_evidence_root, "step6_web", "il-iwa-s6-ld0-earliest-7105-1943-pkg-01")
    hg_pkg = _load(retained_evidence_root, "step6_web", "il-iwa-s6-hg0-earliest-7105-1943-pkg-01")
    mx_pkg = _load(retained_evidence_root, "step6_web", "il-iwa-s6-karst-31198-mx-pkg-01")

    ld_routes = parse_package_resources("level_discharge", ld_pkg[0])
    hg_routes = parse_package_resources("hidrograph", hg_pkg[0])

    ld0_7105 = _load(retained_evidence_root, "step6_web", "il-iwa-s6-ld0-earliest-7105-1943-ds-02")
    ld6_60190 = _load(retained_evidence_root, "step6_web", "il-iwa-s6-arid-60190-ld-ds-02")
    ld7_60190 = _load(retained_evidence_root, "step6_web", "il-iwa-s6-arid-60190-ld-ds-03")
    ld6_17144 = _load(retained_evidence_root, "step6_web", "il-iwa-s6-caravan-17144-ds-02")
    ld7_17144 = _load(retained_evidence_root, "step6_web", "il-iwa-s6-caravan-17144-ds-03")

    hg0_7105 = _load(retained_evidence_root, "step6_web", "il-iwa-s6-hg0-earliest-7105-1943-ds-02")
    hg0_5110 = _load(retained_evidence_root, "step6_web", "il-iwa-s6-hg0-earliest-5110-1948-ds-02")
    hg3_60190 = _load(retained_evidence_root, "step6_web", "il-iwa-s6-arid-60190-hg-ds-02")

    mx_31198 = _load(retained_evidence_root, "step6_web", "il-iwa-s6-karst-31198-mx-ds-02")

    def _resolve(req: TransportRequest):
        params = req.params or {}
        if req.url.endswith("/package_show"):
            pkg_id = str(params["id"])
            return {"level_discharge": ld_pkg, "hidrograph": hg_pkg, "maxdischarge_yearlyvolume": mx_pkg}[pkg_id]
        rid = str(params["resource_id"])
        filters = json.loads(str(params["filters"]))
        if rid == ld_routes[0].resource_id and filters.get("זיהוי תחנה הידרומטרית") == 7105:
            return ld0_7105
        if rid == ld_routes[6].resource_id and filters.get("זיהוי תחנה הידרומטרית") == 60190:
            return ld6_60190
        if rid == ld_routes[7].resource_id and filters.get("זיהוי תחנה הידרומטרית") == 60190:
            return ld7_60190
        if rid == ld_routes[6].resource_id and filters.get("זיהוי תחנה הידרומטרית") == 17144:
            return ld6_17144
        if rid == ld_routes[7].resource_id and filters.get("זיהוי תחנה הידרומטרית") == 17144:
            return ld7_17144
        if rid == hg_routes[0].resource_id and filters.get("זיהוי תחנה") == 7105:
            return hg0_7105
        if rid == hg_routes[0].resource_id and filters.get("זיהוי תחנה") == 5110:
            return hg0_5110
        if rid == hg_routes[3].resource_id and filters.get("זיהוי תחנה") == 60190:
            return hg3_60190
        if filters.get("זיהוי תחנה") == 31198:
            return mx_31198
        raise AssertionError(f"Unexpected Step 6 replay request: {req.url} {params}")

    seen = _install_replay(monkeypatch, _resolve)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "step6_cache"))

    # 1. Far-back LD[0] 1943/1944 (station 7105): timestamps + values verified against raw JSON
    #    + closed-resource single-product cache="refresh" -> cache="reuse" (0 HTTP calls)
    picked_7105_ld = _select("7105", "level_discharge_daily_discharge")
    seen.clear()
    res_ld0 = rr.fetch(picked_7105_ld, start="1943-10-01", end="1944-09-30", cache="refresh")
    assert len(seen) == 2
    assert [i.code for i in res_ld0.issues] == ["provenance.license_not_established"]
    raw_ld0 = json.loads(ld0_7105[0])["result"]["records"]
    exp_ld0_pairs = sorted(
        (
            datetime.strptime(r["תאריך"], "%d/%m/%Y"),
            float(r["ספיקה יומית ממוצעת (מ''ק/שניה)"]),
        )
        for r in raw_ld0
        if r.get("ספיקה יומית ממוצעת (מ''ק/שניה)") is not None
    )
    got_ld0 = res_ld0.data.sort("time")
    assert got_ld0.height == len(exp_ld0_pairs) == 269
    assert got_ld0["time"].to_list() == [t for t, _ in exp_ld0_pairs]
    assert got_ld0["value"].to_list() == pytest.approx([v for _, v in exp_ld0_pairs])
    assert got_ld0["facts_id"].unique().to_list() == [
        physical_facts(SPECS_BY_PRODUCT_ID["level_discharge_daily_discharge"]).facts_id
    ]
    assert rr.annotations(res_ld0)["unmeasured_count"].unique().to_list() == [97]
    seen.clear()
    res_ld0_cached = rr.fetch(picked_7105_ld, start="1943-10-01", end="1944-09-30", cache="reuse")
    assert len(seen) == 0
    pl_testing.assert_frame_equal(got_ld0, res_ld0_cached.data.sort("time"))
    pl_testing.assert_frame_equal(
        rr.annotations(res_ld0, schema="il_iwa.level_discharge"),
        rr.annotations(res_ld0_cached, schema="il_iwa.level_discharge"),
    )

    # 2. Far-back HG[0] 1943/1944 (station 7105) and 1948/1949 (station 5110 discharge-only)
    #    + closed-resource co-acquired multi-product cache="refresh" -> cache="reuse" (0 HTTP calls)
    picked_7105_hg = _select("7105", "hidrograph_event_discharge", "hidrograph_event_stage")
    seen.clear()
    res_hg0_7105 = rr.fetch(picked_7105_hg, start="1943-10-01", end="1944-09-30", cache="refresh")
    assert len(seen) == 2
    assert res_hg0_7105.data.height == 122
    assert res_hg0_7105.data["time"].min() == datetime(1943, 10, 1, 0, 0, 0)
    assert res_hg0_7105.data["time"].max() == datetime(1944, 2, 12, 8, 0, 0)
    seen.clear()
    res_hg0_7105_cached = rr.fetch(picked_7105_hg, start="1943-10-01", end="1944-09-30", cache="reuse")
    assert len(seen) == 0
    pl_testing.assert_frame_equal(
        res_hg0_7105.data.sort(["product_id", "time", "value"]),
        res_hg0_7105_cached.data.sort(["product_id", "time", "value"]),
    )
    pl_testing.assert_frame_equal(
        rr.annotations(res_hg0_7105, schema="il_iwa.hidrograph"),
        rr.annotations(res_hg0_7105_cached, schema="il_iwa.hidrograph"),
    )

    picked_5110_hg = _select("5110", "hidrograph_event_discharge", "hidrograph_event_stage")
    res_hg0_5110 = rr.fetch(picked_5110_hg, start="1948-10-01", end="1949-09-30", cache="bypass")
    assert res_hg0_5110.data.height == 299
    assert res_hg0_5110.data["product_id"].unique().to_list() == ["hidrograph_event_discharge"]
    assert {o.product_id: o.status for o in res_hg0_5110.outcomes} == {
        "hidrograph_event_discharge": OutcomeStatus.SUCCESS,
        "hidrograph_event_stage": OutcomeStatus.EMPTY,
    }
    assert rr.annotations(res_hg0_5110)["unmeasured_count"].unique().to_list() == [299]

    # 3. Single-product LD[6] (closed) + LD[7] (open-ended) arid wadi (60190):
    #    closed LD[6] reuses offline (0 LD[6] calls), while open-ended LD[7] re-queries honestly
    picked_60190_ld = _select("60190", "level_discharge_daily_discharge")
    seen.clear()
    res_60190_ld_fresh = rr.fetch(picked_60190_ld, start="2019-10-01", end="2022-09-30", cache="refresh")
    assert len(seen) == 3  # 1 package_show + LD[6] + LD[7]
    assert res_60190_ld_fresh.data.height == 1096
    assert res_60190_ld_fresh.data.filter(pl.col("value") == 0.0).height == 1090
    assert res_60190_ld_fresh.data["value"].max() == pytest.approx(0.16)
    seen.clear()
    res_60190_ld6_only = rr.fetch(picked_60190_ld, start="2019-10-01", end="2020-09-30", cache="reuse")
    assert len(seen) == 0  # closed LD[6] served completely from cache
    assert res_60190_ld6_only.data.height == 366
    seen.clear()
    res_60190_ld_mixed = rr.fetch(picked_60190_ld, start="2019-10-01", end="2022-09-30", cache="reuse")
    assert len(seen) == 2  # package_show + open-ended LD[7] only (closed LD[6] reused!)
    assert [req.params.get("resource_id") for req in seen if req.params and "resource_id" in req.params] == [
        ld_routes[7].resource_id
    ]
    pl_testing.assert_frame_equal(res_60190_ld_fresh.data.sort("time"), res_60190_ld_mixed.data.sort("time"))
    pl_testing.assert_frame_equal(
        rr.annotations(res_60190_ld_fresh, schema="il_iwa.level_discharge"),
        rr.annotations(res_60190_ld_mixed, schema="il_iwa.level_discharge"),
    )

    # 4. Open-ended co-acquired hidrograph (60190 HG[3] Q+H): never silently treats open-ended cache as complete
    picked_60190_hg = _select("60190", "hidrograph_event_discharge", "hidrograph_event_stage")
    seen.clear()
    res_60190_hg_fresh = rr.fetch(picked_60190_hg, start="2019-10-01", end="2024-09-30", cache="refresh")
    assert len(seen) == 2
    assert res_60190_hg_fresh.data.height == 503
    assert rr.annotations(res_60190_hg_fresh)["unmeasured_count"].unique().to_list() == [3]
    seen.clear()
    res_60190_hg_reuse = rr.fetch(picked_60190_hg, start="2019-10-01", end="2024-09-30", cache="reuse")
    assert len(seen) == 2  # open-ended HG[3] re-queries honestly
    pl_testing.assert_frame_equal(
        res_60190_hg_fresh.data.sort(["product_id", "time", "value"]),
        res_60190_hg_reuse.data.sort(["product_id", "time", "value"]),
    )

    # 5. Open-ended co-acquired maxdischarge (31198 below-sea-level + 1921/1922 annual volume)
    picked_31198_mx = _select("31198", "maxdischarge_annual_peak_discharge", "maxdischarge_annual_peak_stage")
    seen.clear()
    res_31198_fresh = rr.fetch(picked_31198_mx, start="1921-10-01", end="2025-09-30", cache="refresh")
    assert len(seen) == 2
    assert res_31198_fresh.data.height == 46
    stage_31198 = res_31198_fresh.data.filter(pl.col("product_id") == "maxdischarge_annual_peak_stage")
    assert stage_31198["value"].min() == pytest.approx(-212.43)
    mx_ann = rr.annotations(res_31198_fresh, schema="il_iwa.maxdischarge_yearlyvolume")
    hy_1921 = mx_ann.filter(pl.col("hydrological_year") == "1921/1922")
    assert hy_1921.height >= 1
    assert hy_1921["annual_volume_mcm"].unique().to_list() == [pytest.approx(683.5)]
    seen.clear()
    res_31198_reuse = rr.fetch(picked_31198_mx, start="1921-10-01", end="2025-09-30", cache="reuse")
    assert len(seen) == 2  # open-ended maxdischarge re-queries honestly
    pl_testing.assert_frame_equal(
        res_31198_fresh.data.sort(["product_id", "time"]),
        res_31198_reuse.data.sort(["product_id", "time"]),
    )
    pl_testing.assert_frame_equal(mx_ann, rr.annotations(res_31198_reuse, schema="il_iwa.maxdischarge_yearlyvolume"))

    # 6. Cross-resource LD[6]+LD[7] Caravan-IL witness (17144): exact gap + value parity with raw JSON
    picked_17144_ld = _select("17144", "level_discharge_daily_discharge")
    res_17144 = rr.fetch(picked_17144_ld, start="2019-10-01", end="2022-09-30", cache="bypass")
    raw_17144 = json.loads(ld6_17144[0])["result"]["records"] + json.loads(ld7_17144[0])["result"]["records"]
    exp_17144_pairs = sorted(
        (
            datetime.strptime(r["תאריך"], "%d/%m/%Y"),
            float(r["ספיקה יומית ממוצעת (מ''ק/שניה)"]),
        )
        for r in raw_17144
        if r.get("ספיקה יומית ממוצעת (מ''ק/שניה)") is not None
        and datetime(2019, 10, 1) <= datetime.strptime(r["תאריך"], "%d/%m/%Y") <= datetime(2022, 9, 30)
    )
    got_17144 = res_17144.data.sort("time")
    assert got_17144.height == len(exp_17144_pairs) == 1041
    assert got_17144["time"].to_list() == [t for t, _ in exp_17144_pairs]
    assert got_17144["value"].to_list() == pytest.approx([v for _, v in exp_17144_pairs])
    assert got_17144["value"].max() == pytest.approx(45.13)
    assert rr.annotations(res_17144)["unmeasured_count"].unique().to_list() == [110]
