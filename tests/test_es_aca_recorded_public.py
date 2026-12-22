"""Public replay of retained Spain (Catalonia) ACA (``es_aca``) captures via find/pick/fetch and boundary probes."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit  # noqa: TID251 - URL parsing for retained receipt replay only

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.boundary_probes import (
    FIRST_WALL_CLOCK_TIME,
    LAST_WALL_CLOCK_TIME,
    READING_COUNT,
    LiveBoundaryProbe,
    WallClockExpectation,
    run_manifest_boundary_probes,
)
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.es_aca.series import PRODUCT_SPECS, physical_facts, response_series
from rivretrieve._internal.providers.registration import load_manifest
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
from rivretrieve._internal.transport import TRANSPORT_POLICY, HttpMethod

_SCOPE = "maintenance/observations/es_aca/retrieval"
_RETRIEVAL_WEB = Path(_SCOPE) / "web"
_PROVIDER = ProviderId("es_aca")
_DECLARED = load_manifest((_PROVIDER,))

_SLUGS: tuple[str, ...] = (
    "es-aca-hprm-EA089-qh-20180515-20180520",
    "es-aca-hprm-EA004-qh-20000101-20000110",
    "es-aca-hprm-EA012-h-20180515-20180516",
    "es-aca-mmzz-EA089-qh-20091231",
    "es-aca-9evs-EA089-qh-20100101",
    "es-aca-mmzz-EA013-qh-19960101-19960102",
    "es-aca-mmzz-EA101-q-20080515",
    "es-aca-9evs-EA026-h-20181028",
    "es-aca-9evs-EA089-q-20220101-20231231-empty",
)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _envelope_from_capture(retained_evidence_root: Path, slug: str) -> RecordingEnvelope:
    web = retained_evidence_root / _RETRIEVAL_WEB
    body = (web / f"{slug}.body").read_bytes()
    receipt = json.loads((web / f"{slug}.receipt.json").read_text(encoding="utf-8"))
    url = str(receipt["requested_url"])
    parts = urlsplit(url)
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    ordinary_headers = {
        "Accept": "application/json",
        "User-Agent": TRANSPORT_POLICY.user_agent,
    }
    resp_headers = receipt.get("response_headers") or {}
    content_type = resp_headers.get("Content-Type") if isinstance(resp_headers, dict) else None
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            f"{parts.scheme}://{parts.netloc}{parts.path}",
            params,
            ordinary_headers=ordinary_headers,
        ),
        content=body,
        status_code=int(receipt["status_code"]),
        retrieved_at=datetime.fromisoformat(str(receipt["acquired_at_utc"]).replace("Z", "+00:00")),
        content_type=str(content_type) if content_type else "application/json",
    )


def _assert_anchor_points(frame: pl.DataFrame, expected: tuple[tuple[datetime, float], ...]) -> None:
    by_time = dict(frame.select("time", "value").iter_rows())
    for ts, val in expected:
        assert ts in by_time, ts
        assert by_time[ts] == pytest.approx(val, abs=1e-6)


@pytest.mark.recorded(_SCOPE)
def test_es_aca_recorded_public_manifest_boundary_probes(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    env_daily = _envelope_from_capture(retained_evidence_root, "es-aca-hprm-EA089-qh-20180515-20180520")
    env_mmzz = _envelope_from_capture(retained_evidence_root, "es-aca-mmzz-EA089-qh-20091231")
    env_9evs = _envelope_from_capture(retained_evidence_root, "es-aca-9evs-EA089-qh-20100101")

    def _make_daily_probe(product_id: str) -> LiveBoundaryProbe:
        def _run(replay: ReplayTransport) -> pl.DataFrame:
            monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
            sel = rr.find(provider="es_aca", station="EA089", frequency="P1D")
            res = rr.fetch(sel, start="2018-05-15", end="2018-05-20", cache="bypass")
            return res.data.filter(pl.col("product_id") == product_id)

        return LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId(product_id),
            recordings=(env_daily,),
            assertions={
                READING_COUNT: 6,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("2018-05-15T00:00:00", "unknown"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("2018-05-20T00:00:00", "unknown"),
            },
            run=_run,
        )

    def _make_5min_probe(product_id: str) -> LiveBoundaryProbe:
        def _run(replay: ReplayTransport) -> pl.DataFrame:
            monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
            sel = rr.find(provider="es_aca", station="EA089", frequency="PT5M")
            res = rr.fetch(sel, start="2009-12-31", end="2010-01-01", cache="bypass")
            return res.data.filter(pl.col("product_id") == product_id)

        return LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId(product_id),
            recordings=(env_mmzz, env_9evs),
            assertions={
                READING_COUNT: 576,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("2009-12-31T00:00:00", "unknown"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("2010-01-01T23:55:00", "unknown"),
            },
            run=_run,
        )

    probes = (
        _make_daily_probe("daily_discharge"),
        _make_daily_probe("daily_stage"),
        _make_5min_probe("5min_discharge"),
        _make_5min_probe("5min_stage"),
    )
    results = run_manifest_boundary_probes(_DECLARED, probes)
    assert len(results) == len(PRODUCT_SPECS) == 4


@pytest.mark.recorded(_SCOPE)
def test_es_aca_recorded_public_all_routes_historical_reach_annotations_and_cache(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = ReplayTransport(tuple(_envelope_from_capture(retained_evidence_root, slug) for slug in _SLUGS))
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    # 1. Modern daily joint Q+H on hprm-xuw7 (EA089, 2018-05-15..2018-05-20) + annotations + cache="reuse"
    sel_ea089_daily = rr.find(provider="es_aca", station="EA089", frequency="P1D")
    daily = rr.fetch(sel_ea089_daily, start="2018-05-15", end="2018-05-20", cache="reuse", receipts=True)
    assert daily.data.height == 12
    assert daily.data["time_zone"].unique().to_list() == ["unknown"]
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in daily.inventories)
    assert daily.receipts is not None and len(daily.receipts.entries) == 1

    q_daily = daily.data.filter(pl.col("product_id") == "daily_discharge")
    h_daily = daily.data.filter(pl.col("product_id") == "daily_stage")
    assert q_daily["unit"].unique().to_list() == ["m3/s"]
    assert h_daily["unit"].unique().to_list() == ["m"]
    assert q_daily["facts_id"].unique().to_list() == [physical_facts("daily_discharge").facts_id]
    assert h_daily["facts_id"].unique().to_list() == [physical_facts("daily_stage").facts_id]
    assert q_daily["series_id"].unique().to_list() == [
        response_series(
            station_id="EA089",
            product_id="daily_discharge",
            codi_variable="4343824",
            descripcio_variable=None,
        ).series_id
    ]
    assert h_daily["series_id"].unique().to_list() == [
        response_series(
            station_id="EA089",
            product_id="daily_stage",
            codi_variable="4294917",
            descripcio_variable=None,
        ).series_id
    ]
    _assert_anchor_points(q_daily, ((datetime(2018, 5, 15), 8.846), (datetime(2018, 5, 20), 4.672)))
    _assert_anchor_points(h_daily, ((datetime(2018, 5, 15), 0.551), (datetime(2018, 5, 20), 0.408)))

    ann_cat = rr.annotations(daily)
    assert ann_cat.select("schema", "scope", "name").rows() == [("es_aca.quality", "observation", "nivell_qualitat")]
    daily_ann = daily.to_polars(annotations=True)
    assert daily_ann["nivell_qualitat"].unique().to_list() == ["NQ_REV1"]

    # Cache round-trip reuses stored rows and annotations with zero replay calls.
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(()))
    cached = rr.fetch(sel_ea089_daily, start="2018-05-15", end="2018-05-20", cache="reuse")
    assert cached.data.height == 12
    assert cached.to_polars(annotations=True)["nivell_qualitat"].unique().to_list() == ["NQ_REV1"]
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    # 2. Earliest daily historical reach (2000-01-01 at EA004)
    sel_ea004 = rr.find(provider="es_aca", station="EA004", frequency="P1D")
    daily_2000 = rr.fetch(sel_ea004, start="2000-01-01", end="2000-01-10", cache="bypass")
    assert daily_2000.data.height == 20
    _assert_anchor_points(
        daily_2000.data.filter(pl.col("product_id") == "daily_discharge"),
        ((datetime(2000, 1, 1), 0.283), (datetime(2000, 1, 10), 1.692)),
    )
    _assert_anchor_points(
        daily_2000.data.filter(pl.col("product_id") == "daily_stage"),
        ((datetime(2000, 1, 1), 0.166), (datetime(2000, 1, 10), 0.255)),
    )
    assert daily_2000.to_polars(annotations=True)["nivell_qualitat"].unique().to_list() == ["NQ_REV0"]

    # 3. Parallel 1:N daily_stage at EA012 (4140593 main channel vs 4140594 fish ladder)
    sel_ea012 = rr.find(provider="es_aca", station="EA012", quantity="stage", frequency="P1D")
    stage_1n = rr.fetch(sel_ea012, start="2018-05-15", end="2018-05-16", cache="bypass")
    assert stage_1n.data.height == 4
    ea012_series = rr.series(stage_1n)
    assert set(ea012_series["variant"].to_list()) == {"4140593", "4140594"}
    sid_4140593 = response_series(
        station_id="EA012", product_id="daily_stage", codi_variable="4140593", descripcio_variable=None
    ).series_id
    sid_4140594 = response_series(
        station_id="EA012", product_id="daily_stage", codi_variable="4140594", descripcio_variable=None
    ).series_id
    _assert_anchor_points(
        stage_1n.data.filter(pl.col("series_id") == sid_4140593),
        ((datetime(2018, 5, 15), 0.116), (datetime(2018, 5, 16), 0.112)),
    )
    _assert_anchor_points(
        stage_1n.data.filter(pl.col("series_id") == sid_4140594),
        ((datetime(2018, 5, 15), 0.129), (datetime(2018, 5, 16), 0.128)),
    )

    # 4. Cross-boundary 5-min joint Q+H (EA089, 2009-12-31..2010-01-01 across mmzz-keb8 + 9evs-b5nk)
    sel_ea089_5m = rr.find(provider="es_aca", station="EA089", frequency="PT5M")
    cross = rr.fetch(sel_ea089_5m, start="2009-12-31", end="2010-01-01", cache="bypass")
    assert cross.data.height == 1152
    q_5m = cross.data.filter(pl.col("product_id") == "5min_discharge")
    h_5m = cross.data.filter(pl.col("product_id") == "5min_stage")
    assert q_5m["series_id"].n_unique() == 1
    assert h_5m["series_id"].n_unique() == 1
    assert q_5m["facts_id"].unique().to_list() == [physical_facts("5min_discharge").facts_id]
    assert h_5m["facts_id"].unique().to_list() == [physical_facts("5min_stage").facts_id]
    _assert_anchor_points(
        q_5m,
        (
            (datetime(2009, 12, 31, 0, 0), 1.068),
            (datetime(2009, 12, 31, 23, 55), 0.992),
            (datetime(2010, 1, 1, 0, 0), 0.992),
            (datetime(2010, 1, 1, 23, 55), 0.898),
        ),
    )
    _assert_anchor_points(
        h_5m,
        (
            (datetime(2009, 12, 31, 0, 0), 0.161),
            (datetime(2010, 1, 1, 0, 0), 0.154),
            (datetime(2010, 1, 1, 23, 55), 0.138),
        ),
    )
    assert sorted(cross.to_polars(annotations=True)["nivell_qualitat"].unique().to_list()) == ["NQ_REV0", "NQ_REV1"]

    # 5. Earliest 5-min historical reach (1996-01-01 at EA013 on mmzz-keb8)
    sel_ea013 = rr.find(provider="es_aca", station="EA013", frequency="PT5M")
    early_1996 = rr.fetch(sel_ea013, start="1996-01-01", end="1996-01-02", cache="bypass")
    assert early_1996.data.height == 1152
    _assert_anchor_points(
        early_1996.data.filter(pl.col("product_id") == "5min_discharge"),
        ((datetime(1996, 1, 1, 0, 0), 1.505), (datetime(1996, 1, 2, 23, 55), 1.568)),
    )
    _assert_anchor_points(
        early_1996.data.filter(pl.col("product_id") == "5min_stage"),
        ((datetime(1996, 1, 1, 0, 0), 0.136), (datetime(1996, 1, 2, 23, 55), 0.141)),
    )

    # 6. EA101 clock-jittered 5-min discharge (288 readings/day starting 00:01)
    sel_ea101 = rr.find(provider="es_aca", station="EA101", quantity="discharge", frequency="PT5M")
    jitter = rr.fetch(sel_ea101, start="2008-05-15", end="2008-05-15", cache="bypass")
    assert jitter.data.height == 288
    _assert_anchor_points(
        jitter.data,
        ((datetime(2008, 5, 15, 0, 1), 1.285), (datetime(2008, 5, 15, 23, 55), 1.001)),
    )

    # 7. EA026 co-published conflicting NQ_REV0/NQ_REV1 duplicates preserved verbatim
    sel_ea026 = rr.find(provider="es_aca", station="EA026", quantity="stage", frequency="PT5M")
    dups = rr.fetch(sel_ea026, start="2018-10-28", end="2018-10-28", cache="bypass")
    assert dups.data.height == 192
    assert dups.data["time"].n_unique() == 96
    dups_ann = dups.to_polars(annotations=True)
    at_1045 = dups_ann.filter(pl.col("time") == datetime(2018, 10, 28, 10, 45)).sort("value")
    assert at_1045["value"].to_list() == pytest.approx([0.181, 1.810])
    assert at_1045["nivell_qualitat"].to_list() == ["NQ_REV1", "NQ_REV0"]

    # 8. Post-2019 collapsed out-of-range tail -> single-probe NO_MATCH
    sel_ea089_5m_q = rr.find(provider="es_aca", station="EA089", quantity="discharge", frequency="PT5M")
    tail = rr.fetch(sel_ea089_5m_q, start="2022-01-01", end="2023-12-31", cache="bypass", receipts=True)
    assert tail.data.height == 0
    assert [o.status for o in tail.outcomes] == [OutcomeStatus.NO_MATCH]
    assert tail.receipts is not None and len(tail.receipts.entries) == 1
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in tail.inventories)
