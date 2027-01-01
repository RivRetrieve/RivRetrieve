"""Public replay of retained Italy (Lombardy) ARPA Lombardia (``it_lombardia``) captures via find/pick/fetch and boundary probes."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit  # noqa: TID251 - URL parsing for retained receipt replay only

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.it_lombardia.series import (
    SERIES_SPECS_BY_PRODUCT,
    source_series,
)
from rivretrieve._internal.providers.plugin import load_all_provider_plugins
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
from rivretrieve._internal.transport import TRANSPORT_POLICY, HttpMethod
from tests._boundary_probes import (
    FIRST_WALL_CLOCK_TIME,
    LAST_WALL_CLOCK_TIME,
    READING_COUNT,
    LiveBoundaryProbe,
    WallClockExpectation,
    run_manifest_boundary_probes,
)

_SCOPE = "maintenance/observations/it_lombardia/retrieval"
_RETRIEVAL_WEB = Path(_SCOPE) / "web"
_PROVIDER = ProviderId("it_lombardia")
_DECLARED = load_all_provider_plugins((_PROVIDER,))

_SLUGS: tuple[str, ...] = (
    "it-lombardia-xubc-826-stage-19980101-19980102",
    "it-lombardia-3iu8-826-discharge-19980101-19980102",
    "it-lombardia-xubc-871-stage-20101231",
    "it-lombardia-gsyu-871-stage-20110101",
    "it-lombardia-3iu8-871-discharge-20101231",
    "it-lombardia-rdbp-871-discharge-20110101",
    "it-lombardia-gsyu-871-stage-20201231",
    "it-lombardia-3e8b-871-stage-20210101",
    "it-lombardia-rdbp-871-discharge-20201231",
    "it-lombardia-ujnt-871-discharge-20210101",
    "it-lombardia-647i-871-live-qh-20261228-20261229",
    "it-lombardia-3iu8-871-discharge-1995-1996-empty",
    "it-lombardia-647i-871-stage-20250101-empty",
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
def test_it_lombardia_recorded_public_manifest_boundary_probes(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("IT_LOMBARDIA_APP_TOKEN", raising=False)

    env_h_2020 = _envelope_from_capture(retained_evidence_root, "it-lombardia-gsyu-871-stage-20201231")
    env_h_2021 = _envelope_from_capture(retained_evidence_root, "it-lombardia-3e8b-871-stage-20210101")
    env_q_2020 = _envelope_from_capture(retained_evidence_root, "it-lombardia-rdbp-871-discharge-20201231")
    env_q_2021 = _envelope_from_capture(retained_evidence_root, "it-lombardia-ujnt-871-discharge-20210101")
    env_live = _envelope_from_capture(retained_evidence_root, "it-lombardia-647i-871-live-qh-20261228-20261229")

    def _make_validated_probe(
        product_id: str,
        recordings: tuple[RecordingEnvelope, ...],
    ) -> LiveBoundaryProbe:
        def _run(replay: ReplayTransport) -> pl.DataFrame:
            monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
            sel = rr.find(provider="it_lombardia", station="871", variant=product_id)
            res = rr.fetch(sel, start="2020-12-31", end="2021-01-01", cache="bypass")
            return res.data.filter(pl.col("product_id") == product_id)

        return LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId(product_id),
            recordings=recordings,
            assertions={
                READING_COUNT: 288,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("2020-12-31T00:00:00", "+01:00"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("2021-01-01T23:50:00", "+01:00"),
            },
            run=_run,
        )

    def _make_live_probe(product_id: str, expected_count: int) -> LiveBoundaryProbe:
        def _run(replay: ReplayTransport) -> pl.DataFrame:
            monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
            sel = rr.find(provider="it_lombardia", station="871", statistic="mean")
            res = rr.fetch(sel, start="2026-12-28", end="2026-12-29", cache="bypass")
            return res.data.filter(pl.col("product_id") == product_id)

        return LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId(product_id),
            recordings=(env_live,),
            assertions={
                READING_COUNT: expected_count,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("2026-12-28T00:00:00", "+01:00"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("2026-12-29T23:50:00", "+01:00"),
            },
            run=_run,
        )

    probes = (
        _make_validated_probe("stage_validated", (env_h_2020, env_h_2021)),
        _make_validated_probe("discharge_validated", (env_q_2020, env_q_2021)),
        _make_live_probe("stage_live", 288),
        _make_live_probe("discharge_live", 283),
    )
    results = run_manifest_boundary_probes(_DECLARED, probes)
    assert len(results) == len(SERIES_SPECS_BY_PRODUCT) == 4


@pytest.mark.recorded(_SCOPE)
def test_it_lombardia_recorded_public_all_routes_historical_reach_annotations_and_cache(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("IT_LOMBARDIA_APP_TOKEN", raising=False)
    replay = ReplayTransport(tuple(_envelope_from_capture(retained_evidence_root, slug) for slug in _SLUGS))
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    # 1. Earliest historical reach (1998-01-01..1998-01-02 on 826 Gavardo SP 116: xubc-puka & 3iu8-z7xf)
    sel_826_h = rr.pick(rr.find(provider="it_lombardia", station="826"), variant="stage_validated")
    assert isinstance(sel_826_h, discovery._Selection)
    h98 = rr.fetch(sel_826_h, start="1998-01-01", end="1998-01-02", cache="bypass", receipts=True)
    assert h98.data.height == 96
    assert h98.data["unit"].unique().to_list() == ["m"]
    assert h98.data["time_zone"].unique().to_list() == ["+01:00"]
    stage_series = source_series("826", "stage_validated")
    assert h98.data["facts_id"].unique().to_list() == [stage_series.facts[0].facts_id]
    assert h98.data["series_id"].unique().to_list() == [stage_series.series_id]
    assert h98.receipts is not None and len(h98.receipts.entries) == 1
    _assert_anchor_points(h98.data, ((datetime(1998, 1, 1, 0, 0), 0.75), (datetime(1998, 1, 2, 23, 30), 0.80)))
    assert sorted(h98.to_polars(annotations=True)["stato"].unique().to_list()) == ["1", "82"]

    sel_826_q = rr.find(provider="it_lombardia", station="826", variant="discharge_validated")
    q98 = rr.fetch(sel_826_q, start="1998-01-01", end="1998-01-02", cache="bypass", receipts=True)
    assert q98.data.height == 96
    assert q98.data["unit"].unique().to_list() == ["m3/s"]
    assert q98.data["time_zone"].unique().to_list() == ["+01:00"]
    discharge_series = source_series("826", "discharge_validated")
    assert q98.data["facts_id"].unique().to_list() == [discharge_series.facts[0].facts_id]
    assert q98.data["series_id"].unique().to_list() == [discharge_series.series_id]
    assert q98.receipts is not None and len(q98.receipts.entries) == 1
    _assert_anchor_points(q98.data, ((datetime(1998, 1, 1, 0, 0), 29.061), (datetime(1998, 1, 2, 23, 30), 34.366)))
    assert sorted(q98.to_polars(annotations=True)["stato"].unique().to_list()) == ["1", "82"]

    # 2. 2010/2011 decade handover (xubc-puka -> gsyu-uxt3 and 3iu8-z7xf -> rdbp-83r6 on 871)
    sel_871_h = rr.find(provider="it_lombardia", station="871", variant="stage_validated")
    h10 = rr.fetch(sel_871_h, start="2010-12-31", end="2011-01-01", cache="bypass", receipts=True)
    assert h10.data.height == 96
    assert h10.data["series_id"].unique().to_list() == [source_series("871", "stage_validated").series_id]
    assert h10.receipts is not None and len(h10.receipts.entries) == 2
    _assert_anchor_points(h10.data, ((datetime(2010, 12, 31, 0, 0), 1.78), (datetime(2011, 1, 1, 23, 30), 1.77)))

    sel_871_q = rr.find(provider="it_lombardia", station="871", variant="discharge_validated")
    q10 = rr.fetch(sel_871_q, start="2010-12-31", end="2011-01-01", cache="bypass", receipts=True)
    assert q10.data.height == 96
    assert q10.data["series_id"].unique().to_list() == [source_series("871", "discharge_validated").series_id]
    assert q10.receipts is not None and len(q10.receipts.entries) == 2
    _assert_anchor_points(q10.data, ((datetime(2010, 12, 31, 0, 0), 150.054), (datetime(2011, 1, 1, 23, 30), 148.677)))

    # 3. 2020/2021 decade handover + cache="reuse" zero-HTTP round-trip with annotation parity
    h20 = rr.fetch(sel_871_h, start="2020-12-31", end="2021-01-01", cache="reuse", receipts=True)
    assert h20.data.height == 288
    assert h20.data["series_id"].unique().to_list() == [source_series("871", "stage_validated").series_id]
    assert h20.receipts is not None and len(h20.receipts.entries) == 2
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in h20.inventories)
    _assert_anchor_points(h20.data, ((datetime(2020, 12, 31, 0, 0), 1.71), (datetime(2021, 1, 1, 23, 50), 1.72)))
    assert h20.to_polars(annotations=True)["stato"].unique().to_list() == ["1"]

    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(()))
    h20_cached = rr.fetch(sel_871_h, start="2020-12-31", end="2021-01-01", cache="reuse")
    assert h20_cached.data.height == 288
    assert h20_cached.to_polars(annotations=True)["stato"].unique().to_list() == ["1"]
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    q20 = rr.fetch(sel_871_q, start="2020-12-31", end="2021-01-01", cache="bypass", receipts=True)
    assert q20.data.height == 288
    assert q20.data["series_id"].unique().to_list() == [source_series("871", "discharge_validated").series_id]
    assert q20.receipts is not None and len(q20.receipts.entries) == 2
    _assert_anchor_points(q20.data, ((datetime(2020, 12, 31, 0, 0), 125.654), (datetime(2021, 1, 1, 23, 50), 126.934)))

    # 4. Rolling live 647i-nhxk cross-product batch (stage_live + discharge_live in 1 request)
    sel_871_live = rr.find(provider="it_lombardia", station="871", statistic="mean")
    live = rr.fetch(sel_871_live, start="2026-12-28", end="2026-12-29", cache="bypass", receipts=True)
    assert live.data.height == 571
    assert live.receipts is not None and len(live.receipts.entries) == 1
    assert live.data["time_zone"].unique().to_list() == ["+01:00"]
    live_h = live.data.filter(pl.col("product_id") == "stage_live")
    live_q = live.data.filter(pl.col("product_id") == "discharge_live")
    assert live_h.height == 288 and live_h["unit"].unique().to_list() == ["m"]
    assert live_q.height == 283 and live_q["unit"].unique().to_list() == ["m3/s"]
    _assert_anchor_points(live_h, ((datetime(2026, 12, 28, 0, 0), 1.21), (datetime(2026, 12, 29, 23, 50), 1.21)))
    _assert_anchor_points(live_q, ((datetime(2026, 12, 28, 0, 0), 70.389), (datetime(2026, 12, 29, 23, 50), 70.389)))
    live_ann = live.to_polars(annotations=True)
    assert live_ann["stato"].unique().to_list() == ["VA"]
    assert live_ann["idoperatore"].unique().to_list() == ["1"]

    # 5. Empty / out-of-range witnesses -> OutcomeStatus.EMPTY + COMPLETE inventory
    empty_arch = rr.fetch(sel_871_q, start="1995-01-01", end="1996-12-31", cache="bypass", receipts=True)
    assert empty_arch.data.height == 0
    assert [o.status for o in empty_arch.outcomes] == [OutcomeStatus.EMPTY]
    assert empty_arch.receipts is not None and len(empty_arch.receipts.entries) == 1
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in empty_arch.inventories)

    sel_871_live_h = rr.find(provider="it_lombardia", station="871", variant="stage_live")
    empty_live = rr.fetch(sel_871_live_h, start="2025-01-01", end="2025-01-02", cache="bypass", receipts=True)
    assert empty_live.data.height == 0
    assert [o.status for o in empty_live.outcomes] == [OutcomeStatus.EMPTY]
    assert empty_live.receipts is not None and len(empty_live.receipts.entries) == 1
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in empty_live.inventories)
