"""Synthetic offline public-API tests for Israel Water Authority (``il_iwa``)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.il_iwa.series import (
    SPECS_BY_PRODUCT_ID,
    level_discharge_ld1_physical_facts,
    physical_facts,
)
from rivretrieve._internal.request_policy import RequestPolicy, ServicePolicyOverride
from rivretrieve._internal.selection import UnknownStationError
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

_RETRIEVED_AT = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

_LD_PKG = json.dumps(
    {
        "success": True,
        "result": {
            "resources": [
                {"id": "ld1", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_1960 עד 1980", "datastore_active": True},
                {"id": "ld6", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_2015 עד 2020", "datastore_active": True},
                {"id": "ld7", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_2020 ואילך", "datastore_active": True},
            ]
        },
    },
    ensure_ascii=False,
).encode("utf-8")

_HG_PKG = json.dumps(
    {
        "success": True,
        "result": {
            "resources": [
                {"id": "hg0", "name": "הידרוגרף עד סוף שנה הידרולוגית 1999/2000", "datastore_active": True},
                {"id": "hg3", "name": "הידרוגרף משנה הידרולוגית 2019/2020 ואילך", "datastore_active": True},
            ]
        },
    },
    ensure_ascii=False,
).encode("utf-8")

_MX_PKG = json.dumps(
    {
        "success": True,
        "result": {
            "resources": [
                {"id": "mx0", "name": "נפחים שנתיים וספיקות מקסימליות בתחנות", "datastore_active": True},
            ]
        },
    },
    ensure_ascii=False,
).encode("utf-8")

_LD1_FIELDS = [
    "_id",
    "זיהוי תחנה הידרומטרית",
    "תאריך",
    "נפח יומי (מטר קוב)",
    "ספיקה יומית ממוצעת (מטר קוב/שניה)",
    "שנה הידרולוגית",
]
_LD_STD_FIELDS = [
    "_id",
    "זיהוי תחנה הידרומטרית",
    "תאריך",
    "נפח יומי (מ''ק)",
    "ספיקה יומית ממוצעת (מ''ק/שניה)",
    "שנה הידרולוגית",
]
_HG_FIELDS = [
    "_id",
    "זיהוי תחנה",
    "שנה הידרולוגית",
    "זמן מדידת ספיקה",
    "רום המים (מ')",
    "ספיקה (מ''ק/שנייה)",
    "סוג נתון",
    "סוג זרימה",
    "סוג רשומה",
]
_MX_FIELDS = [
    "_id",
    "זיהוי תחנה",
    "שנה הידרולוגית",
    "נפח שנתי (מלמ''ק)",
    "ספיקה מקסימלית (מ''ק/שניה)",
    "תאריך המדידה",
    "שעת המדידה",
    "רום המים (מ')",
    "הערות",
]


def _ckan(records: list[dict[str, object]], fields: list[str], *, total: int | None = None) -> bytes:
    return json.dumps(
        {
            "success": True,
            "result": {
                "total": len(records) if total is None else total,
                "total_was_estimated": False,
                "fields": [{"id": name, "type": "text"} for name in fields],
                "records": records,
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")


def _ok(req: TransportRequest, body: bytes) -> TransportResponse:
    return TransportResponse(
        content=body,
        status_code=200,
        retrieved_at=_RETRIEVED_AT,
        content_type="application/json; charset=utf-8",
        url=req.url,
        request_parameters=dict(req.params or {}),
    )


def _install_client(monkeypatch: pytest.MonkeyPatch, handler) -> list[TransportRequest]:
    seen: list[TransportRequest] = []

    class _StubClient:
        def send(self, req: TransportRequest) -> TransportResponse:
            seen.append(req)
            return handler(req)

    monkeypatch.setattr(discovery, "HttpClient", lambda: _StubClient())
    return seen


def _select(station: str | list[str], *products: str) -> rr.Selection:
    sel = rr.find(provider="il_iwa", station=station)
    sids = rr.series(sel).filter(pl.col("product_id").is_in(products))["series_id"].to_list()
    assert sids
    return rr.pick(sel, series_id=sids)


def test_il_iwa_discovery_and_policy_keep_live_stages_lazy() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root / "src")
    script = (
        "import sys, rivretrieve as rr\n"
        "import rivretrieve._internal.providers.il_iwa.declaration\n"
        "rr.providers()\n"
        "rr.find(provider='il_iwa', station='2105')\n"
        "rr.policy('il_iwa')\n"
        "forbidden = (\n"
        "    'rivretrieve._internal.providers.il_iwa.config',\n"
        "    'rivretrieve._internal.providers.il_iwa.fetch',\n"
        "    'rivretrieve._internal.providers.il_iwa.parse',\n"
        "    'rivretrieve._internal.providers.il_iwa.series',\n"
        ")\n"
        "loaded = [name for name in forbidden if name in sys.modules]\n"
        "assert not loaded, f'Eagerly imported: {loaded}'\n"
    )
    proc = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_public_level_discharge_dual_facts_annotations_cache_reuse_isolation_and_to_utc(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fail_ld7 = False

    def handler(req: TransportRequest) -> TransportResponse:
        params = req.params or {}
        if req.url.endswith("/package_show"):
            return _ok(req, _LD_PKG)
        rid = str(params["resource_id"])
        if rid == "ld1":
            return _ok(
                req,
                _ckan(
                    [
                        {
                            "_id": 1,
                            "זיהוי תחנה הידרומטרית": 2105,
                            "תאריך": "01/10/1979",
                            "נפח יומי (מטר קוב)": 86400.0,
                            "ספיקה יומית ממוצעת (מטר קוב/שניה)": 1.0,
                            "שנה הידרולוגית": "1979/1980",
                        }
                    ],
                    _LD1_FIELDS,
                ),
            )
        if rid == "ld6":
            return _ok(
                req,
                _ckan(
                    [
                        {
                            "_id": 2,
                            "זיהוי תחנה הידרומטרית": 2105,
                            "תאריך": "30/09/2020",
                            "נפח יומי (מ''ק)": 43200.0,
                            "ספיקה יומית ממוצעת (מ''ק/שניה)": 0.5,
                            "שנה הידרולוגית": "2019/2020",
                        }
                    ],
                    _LD_STD_FIELDS,
                ),
            )
        if rid == "ld7":
            if fail_ld7:
                raise TransportFailure(
                    req,
                    TransportFailureReason.HTTP_STATUS,
                    1,
                    status_code=502,
                    category=TransportFailureCategory.HTTP_STATUS,
                )
            return _ok(
                req,
                _ckan(
                    [
                        {
                            "_id": 3,
                            "זיהוי תחנה הידרומטרית": 2105,
                            "תאריך": "01/10/2020",
                            "נפח יומי (מ''ק)": None,
                            "ספיקה יומית ממוצעת (מ''ק/שניה)": None,
                            "שנה הידרולוגית": "2020/2021",
                        },
                        {
                            "_id": 4,
                            "זיהוי תחנה הידרומטרית": 2105,
                            "תאריך": "02/10/2020",
                            "נפח יומי (מ''ק)": 25920.0,
                            "ספיקה יומית ממוצעת (מ''ק/שניה)": 0.3,
                            "שנה הידרולוגית": "2020/2021",
                        },
                    ],
                    _LD_STD_FIELDS,
                ),
            )
        raise AssertionError(f"Unexpected resource {rid}")

    seen = _install_client(monkeypatch, handler)
    picked = _select("2105", "level_discharge_daily_discharge")
    cat_sid = rr.series(picked)["series_id"].item()
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "il_iwa_cache"))

    # 1. Dual-facts across LD[1] + LD[6] under ONE series_id + observation annotations
    res_dual = rr.fetch(picked, start="1979-10-01", end="2020-09-30", cache="reuse")
    assert res_dual.data.height == 2
    assert res_dual.data["series_id"].unique().to_list() == [cat_sid]
    assert set(res_dual.data["facts_id"].unique().to_list()) == {
        level_discharge_ld1_physical_facts().facts_id,
        physical_facts(SPECS_BY_PRODUCT_ID["level_discharge_daily_discharge"]).facts_id,
    }
    ann_df = res_dual.to_polars(annotations=True).sort("time")
    assert ann_df["daily_volume_m3"].to_list() == [pytest.approx(86400.0), pytest.approx(43200.0)]
    assert ann_df["hydrological_year"].to_list() == ["1979/1980", "2019/2020"]

    # 2. rr.to_utc refuses SOURCE_SILENT time_zone="unknown" with FatalContractError
    with pytest.raises(FatalContractError, match="il_iwa"):
        rr.to_utc(res_dual)

    # 3. Closed LD[6] served offline from cache="reuse" with 0 HTTP calls
    seen.clear()
    res_cached = rr.fetch(picked, start="2019-10-01", end="2020-09-30", cache="reuse")
    assert len(seen) == 0
    assert res_cached.data["value"].to_list() == [pytest.approx(0.5)]

    # 4. Open-ended LD[7] preserves unmeasured null annotation slot and re-fetches on repeat cache="reuse"
    seen.clear()
    res_open = rr.fetch(picked, start="2020-10-01", end="2020-10-05", cache="reuse")
    assert res_open.data["value"].to_list() == [pytest.approx(0.3)]
    open_ann_cat = rr.annotations(res_open)
    assert open_ann_cat["schema"].unique().to_list() == ["il_iwa.level_discharge"]
    assert open_ann_cat["unmeasured_count"].unique().to_list() == [1]
    seen.clear()
    rr.fetch(picked, start="2020-10-01", end="2020-10-05", cache="reuse")
    assert len(seen) >= 1

    # 5. Sibling-resource failure isolation: LD[6] survives when LD[7] fails with HTTP 502 (bypass & refresh)
    fail_ld7 = True
    seen.clear()
    res_iso = rr.fetch(picked, start="2019-10-01", end="2020-10-05", cache="bypass", on_issue="ignore")
    assert res_iso.data["value"].to_list() == [pytest.approx(0.5)]
    statuses = {o.status for o in res_iso.outcomes}
    assert OutcomeStatus.SUCCESS in statuses
    assert OutcomeStatus.FAILED in statuses

    # 6. Unknown station raises UnknownStationError
    with pytest.raises(UnknownStationError):
        rr.find(provider="il_iwa", station="999999999")


def test_public_hidrograph_shared_pagination_annotations_negative_stage_and_policy_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(req: TransportRequest) -> TransportResponse:
        params = req.params or {}
        if req.url.endswith("/package_show"):
            if params.get("id") == "hidrograph":
                return _ok(req, _HG_PKG)
            return _ok(req, _MX_PKG)
        rid = str(params["resource_id"])
        filters = json.loads(str(params["filters"]))
        if rid == "hg0":
            return _ok(
                req,
                _ckan(
                    [
                        {
                            "_id": 1,
                            "זיהוי תחנה": 31198,
                            "שנה הידרולוגית": "1988/1989",
                            "זמן מדידת ספיקה": "15/01/1989 10:00:00",
                            "רום המים (מ')": -212.85,
                            "ספיקה (מ''ק/שנייה)": 4.2,
                            "סוג נתון": "מדודים",
                            "סוג זרימה": "תקין",
                            "סוג רשומה": "נקודה פנימית",
                        }
                    ],
                    _HG_FIELDS,
                ),
            )
        if rid == "hg3":
            offset = int(str(params.get("offset", 0)))
            limit = int(str(params["limit"]))
            all_rows = [
                {
                    "_id": 1,
                    "זיהוי תחנה": 30131,
                    "שנה הידרולוגית": "2022/2023",
                    "זמן מדידת ספיקה": "06/07/2023 12:00:00",
                    "רום המים (מ')": 10.1,
                    "ספיקה (מ''ק/שנייה)": 5.0,
                    "סוג נתון": "משוחזרים",
                    "סוג זרימה": "תקין",
                    "סוג רשומה": "נקודה פנימית",
                },
                {
                    "_id": 2,
                    "זיהוי תחנה": 30131,
                    "שנה הידרולוגית": "2022/2023",
                    "זמן מדידת ספיקה": "06/07/2023 12:40:00",
                    "רום המים (מ')": 10.14,
                    "ספיקה (מ''ק/שנייה)": 5.078,
                    "סוג נתון": "משוחזרים",
                    "סוג זרימה": "תקין",
                    "סוג רשומה": "סיום קטע",
                },
                {
                    "_id": 3,
                    "זיהוי תחנה": 30131,
                    "שנה הידרולוגית": "2022/2023",
                    "זמן מדידת ספיקה": "06/07/2023 12:40:00",
                    "רום המים (מ')": 10.09,
                    "ספיקה (מ''ק/שנייה)": 4.694,
                    "סוג נתון": "מדודים",
                    "סוג זרימה": "תקין",
                    "סוג רשומה": "התחלת קטע",
                },
            ]
            return _ok(req, _ckan(all_rows[offset : offset + limit], _HG_FIELDS, total=len(all_rows)))
        if rid == "mx0":
            raw_st = filters["זיהוי תחנה"]
            st_ids = raw_st if isinstance(raw_st, list) else [raw_st]
            rows = [
                {
                    "_id": idx + 1,
                    "זיהוי תחנה": int(sid),
                    "שנה הידרולוגית": "2022/2023",
                    "נפח שנתי (מלמ''ק)": 0.0 if int(sid) == 31198 else 5.0,
                    "ספיקה מקסימלית (מ''ק/שניה)": 0.0 if int(sid) == 31198 else 12.3,
                    "תאריך המדידה": None if int(sid) == 31198 else "15/01/2023",
                    "שעת המדידה": None if int(sid) == 31198 else "09:30:00",
                    "רום המים (מ')": -212.5 if int(sid) == 31198 else 1.25,
                    "הערות": "שנה יבשה" if int(sid) == 31198 else None,
                }
                for idx, sid in enumerate(st_ids)
            ]
            return _ok(req, _ckan(rows, _MX_FIELDS))
        raise AssertionError(f"Unexpected resource {rid}")

    seen = _install_client(monkeypatch, handler)

    # 1. page_size=2 override forces 2-page shared Q+H pagination preserving segment-boundary jump verbatim
    picked_hg = _select("30131", "hidrograph_event_discharge", "hidrograph_event_stage")
    res_hg = rr.fetch(
        picked_hg,
        start="2023-07-06",
        end="2023-07-06",
        cache="bypass",
        policy=RequestPolicy(services={"il_iwa.data_gov_il": ServicePolicyOverride(page_size=2)}),
    )
    ds_calls = [r for r in seen if r.url.endswith("/datastore_search")]
    assert len(ds_calls) == 2
    assert [int(str((r.params or {})["limit"])) for r in ds_calls] == [2, 2]
    assert [int(str((r.params or {})["offset"])) for r in ds_calls] == [0, 2]
    q_vals = sorted(res_hg.data.filter(pl.col("product_id") == "hidrograph_event_discharge")["value"].to_list())
    assert q_vals == [pytest.approx(4.694), pytest.approx(5.0), pytest.approx(5.078)]
    hg_ann = res_hg.to_polars(annotations=True).filter(pl.col("product_id") == "hidrograph_event_discharge")
    assert set(zip(hg_ann["value"].to_list(), hg_ann["record_type"].to_list(), strict=True)) == {
        (5.0, "נקודה פנימית"),
        (5.078, "סיום קטע"),
        (4.694, "התחלת קטע"),
    }
    assert set(hg_ann["data_type"].to_list()) == {"משוחזרים", "מדודים"}

    # 2. Below-sea-level negative stage preserved through rr.fetch
    picked_neg = _select("31198", "hidrograph_event_stage")
    res_neg = rr.fetch(picked_neg, start="1988-10-01", end="1989-09-30", cache="bypass")
    assert res_neg.data["value"].to_list() == [pytest.approx(-212.85)]

    # 3. maxdischarge_yearlyvolume: batch_size=30 (> 25!) packs 26 stations into ONE datastore_search call
    mx_sel = rr.find(provider="il_iwa")
    mx_stations = (
        rr.series(mx_sel)
        .filter(pl.col("product_id") == "maxdischarge_annual_peak_discharge")["station_id"]
        .unique()
        .sort()
        .to_list()[:26]
    )
    assert len(mx_stations) == 26
    picked_26 = _select(mx_stations, "maxdischarge_annual_peak_discharge")
    seen.clear()
    res_26 = rr.fetch(
        picked_26,
        start="2022-10-01",
        end="2023-09-30",
        cache="bypass",
        policy=RequestPolicy(services={"il_iwa.data_gov_il": ServicePolicyOverride(batch_size=30)}),
    )
    mx_ds = [r for r in seen if r.url.endswith("/datastore_search")]
    assert len(mx_ds) == 1
    assert res_26.data.height == 26

    # 4. maxdischarge shared Q+H + undated dry-year anchoring + annotations
    picked_mx = _select(["2105", "31198"], "maxdischarge_annual_peak_discharge", "maxdischarge_annual_peak_stage")
    seen.clear()
    res_mx = rr.fetch(picked_mx, start="2022-10-01", end="2023-09-30", cache="bypass")
    assert len(seen) == 2  # 1 package_show + 1 batched datastore_search across 2 stations × 2 products
    mx_ann = res_mx.to_polars(annotations=True)
    dry_q = mx_ann.filter(
        (pl.col("station_id") == "31198") & (pl.col("product_id") == "maxdischarge_annual_peak_discharge")
    )
    assert dry_q["time"].to_list() == [datetime(2022, 10, 1, 0, 0)]
    assert dry_q["value"].to_list() == [0.0]
    assert dry_q["notes"].to_list() == ["שנה יבשה"]
    assert dry_q["peak_date"].to_list() == [None]
