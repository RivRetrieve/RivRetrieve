"""Public replay of retained South Africa (Inkomati-Usuthu) IUCMA Water DSS (`za_iucma`) captures."""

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
from rivretrieve._internal.providers.plugin import load_all_provider_plugins
from rivretrieve._internal.providers.za_iucma.series import PRODUCT_SPECS, physical_facts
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

_SCOPE = "maintenance/observations/za_iucma/retrieval"
_RETRIEVAL_WEB = Path(_SCOPE) / "web"
_PROVIDER = ProviderId("za_iucma")
_DECLARED = load_all_provider_plugins((_PROVIDER,))

_SLUGS: tuple[str, ...] = (
    "za-iucma-verif-x3h001-daily-20200101-20200106",
    "za-iucma-verif-x2h006-dws-20261115",
    "za-iucma-verif-x2h006-zednet-20261115",
    "za-iucma-verif-x1h001-dws-null-20250601",
    "za-iucma-verif-x2h006-dws-empty-20200101",
    "za-iucma-verif-x2h006-daily-19900101",
)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _envelope_from_capture(retained_evidence_root: Path, slug: str) -> RecordingEnvelope:
    web = retained_evidence_root / _RETRIEVAL_WEB
    body = (web / f"{slug}.body").read_bytes()
    receipt = json.loads((web / f"{slug}.receipt.json").read_text(encoding="utf-8"))
    hop = receipt["hops"][0]
    url = str(hop["requested_url"])
    parts = urlsplit(url)
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    ordinary_headers = {
        "Accept": "application/json",
        "User-Agent": TRANSPORT_POLICY.user_agent,
    }
    resp_headers = hop.get("headers") or {}
    content_type = resp_headers.get("content-type") if isinstance(resp_headers, dict) else None
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            f"{parts.scheme}://{parts.netloc}{parts.path}",
            params,
            ordinary_headers=ordinary_headers,
        ),
        content=body,
        status_code=int(hop["status"]),
        retrieved_at=datetime.fromisoformat(str(hop["body_received_at"]).replace("Z", "+00:00")),
        content_type=str(content_type) if content_type else "application/json",
    )


@pytest.mark.recorded(_SCOPE)
def test_za_iucma_recorded_public_manifest_boundary_probes(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Exercise all three declared za_iucma products end-to-end via boundary probes."""
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    env_daily = _envelope_from_capture(retained_evidence_root, "za-iucma-verif-x3h001-daily-20200101-20200106")
    env_dws = _envelope_from_capture(retained_evidence_root, "za-iucma-verif-x2h006-dws-20261115")
    env_zednet = _envelope_from_capture(retained_evidence_root, "za-iucma-verif-x2h006-zednet-20261115")

    def _run_daily(replay: ReplayTransport) -> pl.DataFrame:
        monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
        sel = rr.find(provider="za_iucma", station="X3H001", variant="merged_daily")
        return rr.fetch(sel, start="2020-01-01", end="2020-01-06", cache="bypass").data

    def _run_12min(variant: str):
        def _run(replay: ReplayTransport) -> pl.DataFrame:
            monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
            sel = rr.find(provider="za_iucma", station="X2H006", variant=variant)
            return rr.fetch(sel, start="2026-11-15 02:00", end="2026-11-15 02:24", cache="bypass").data

        return _run

    probes = (
        LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId("discharge_daily_merged"),
            recordings=(env_daily,),
            assertions={
                READING_COUNT: 6,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("2020-01-01T00:00:00", "+02:00"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("2020-01-06T00:00:00", "+02:00"),
            },
            run=_run_daily,
        ),
        LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId("discharge_12min_dws"),
            recordings=(env_dws,),
            assertions={
                READING_COUNT: 3,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("2026-11-15T02:00:00", "+02:00"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("2026-11-15T02:24:00", "+02:00"),
            },
            run=_run_12min("dws_realtime"),
        ),
        LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId("discharge_12min_zednet"),
            recordings=(env_zednet,),
            assertions={
                READING_COUNT: 3,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("2026-11-15T02:00:00", "+02:00"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("2026-11-15T02:24:00", "+02:00"),
            },
            run=_run_12min("zednet_realtime"),
        ),
    )
    results = run_manifest_boundary_probes(_DECLARED, probes)
    assert len(results) == len(PRODUCT_SPECS) == 3


@pytest.mark.recorded(_SCOPE)
def test_za_iucma_recorded_public_values_parallel_variants_nulls_empty_and_cache(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Replay all 6 retained verification captures through rr.find/rr.fetch with cache reuse."""
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = ReplayTransport(tuple(_envelope_from_capture(retained_evidence_root, slug) for slug in _SLUGS))
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    # 1. Documentation example: X3H001 daily 2020-01-01..2020-01-06 + cache reuse
    sel_daily = rr.find(provider="za_iucma", station="X3H001", variant="merged_daily")
    daily = rr.fetch(sel_daily, start="2020-01-01", end="2020-01-06", cache="reuse", receipts=True)
    df_daily = daily.to_polars().sort("time")
    assert df_daily.height == 6
    assert df_daily["value"].to_list() == pytest.approx([1.257, 1.227, 1.217, 1.5, 1.577, 1.447])
    assert df_daily["time_zone"].unique().to_list() == ["+02:00"]
    assert df_daily["facts_id"].unique().to_list() == [physical_facts("discharge_daily_merged").facts_id]
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in daily.inventories)
    assert daily.receipts is not None and len(daily.receipts.entries) == 1

    # 2. Parallel 12-min divergence at X2H006 (dws_realtime vs zednet_realtime kept distinct)
    sel_par = rr.find(provider="za_iucma", station="X2H006", frequency="PT12M")
    par = rr.fetch(sel_par, start="2026-11-15 02:00", end="2026-11-15 02:24", cache="bypass")
    df_par = par.to_polars().sort("product_id", "time")
    dws_vals = df_par.filter(pl.col("product_id") == "discharge_12min_dws")["value"].to_list()
    zed_vals = df_par.filter(pl.col("product_id") == "discharge_12min_zednet")["value"].to_list()
    assert dws_vals == pytest.approx([9.475, 9.62, 9.65])
    assert zed_vals == pytest.approx([10.14, 10.3, 10.3])
    assert df_par["series_id"].n_unique() == 2

    # 3. Leading explicit null preserved verbatim at X1H001 (2025-06-01T00:00:00)
    sel_null = rr.find(provider="za_iucma", station="X1H001", variant="dws_realtime")
    res_null = rr.fetch(sel_null, start="2025-06-01 00:00", end="2025-06-01 02:00", cache="bypass")
    df_null = res_null.to_polars().sort("time")
    assert df_null["time"][0] == datetime(2025, 6, 1, 0, 0)
    assert df_null["value"][0] is None

    # 4. Pre-history empty window returns empty frame with COMPLETE inventory and EMPTY outcome
    sel_empty = rr.find(provider="za_iucma", station="X2H006", variant="dws_realtime")
    res_empty = rr.fetch(sel_empty, start="2020-01-01", end="2020-01-05", cache="bypass")
    assert res_empty.data.is_empty()
    assert [o.status for o in res_empty.outcomes] == [OutcomeStatus.EMPTY]
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in res_empty.inventories)

    # 5. Earliest archive reach at X2H006 (1990-01-01..1990-01-10)
    sel_1990 = rr.find(provider="za_iucma", station="X2H006", variant="merged_daily")
    res_1990 = rr.fetch(sel_1990, start="1990-01-01", end="1990-01-10", cache="bypass")
    df_1990 = res_1990.to_polars().sort("time")
    assert df_1990.height == 10
    assert df_1990["time"][0] == datetime(1990, 1, 1, 0, 0)
    assert df_1990["value"][0] == pytest.approx(24.076)

    # 6. Cache reuse serves X3H001 daily completely offline with zero transport calls
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(()))
    reused = rr.fetch(sel_daily, start="2020-01-01", end="2020-01-06", cache="reuse")
    assert reused.to_polars().sort("time")["value"].to_list() == pytest.approx([1.257, 1.227, 1.217, 1.5, 1.577, 1.447])
