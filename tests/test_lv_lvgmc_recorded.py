"""Recorded replay verification for Latvia LVĢMC (``lv_lvgmc``) across 10 genuine HTTP captures."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.lv_lvgmc.declaration import declaration
from rivretrieve._internal.providers.lv_lvgmc.series import source_series
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.recordings import ReplayTransport
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus, SeriesScope
from tests.test_internal_driver import _provenance

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

_REC_BOTH = "tests/test_data/lv_lvgmc_hd073548_both_2026_12_10_11.recording.json"
_REC_STAGE = "tests/test_data/lv_lvgmc_hd073548_stage_2026_12_10.recording.json"
_REC_TEMP = "tests/test_data/lv_lvgmc_hd073052_temp_2026_07_01_02.recording.json"
_REC_DST_SPRING = "tests/test_data/lv_lvgmc_hd073141_stage_2026_03_29.recording.json"
_REC_DST_AUTUMN = "tests/test_data/lv_lvgmc_hd073613_stage_2026_10_25.recording.json"
_REC_STAGE_ONLY = "tests/test_data/lv_lvgmc_hd072689_both_2026_12_10.recording.json"
_REC_EXPIRED = "tests/test_data/lv_lvgmc_hd073548_stage_expired_2020.recording.json"
_REC_FUTURE = "tests/test_data/lv_lvgmc_hd073548_stage_future_2027.recording.json"
_REC_EARLIEST = "tests/test_data/lv_lvgmc_hd073548_stage_earliest_2025_12_18.recording.json"
_REC_RECENT = "tests/test_data/lv_lvgmc_hd073548_stage_recent_2026_12_16_18.recording.json"

_STAGE_FACTS_ID = "4af81d4c11fa9773d7d04d3eb364ba37b7e2a2e6e473bdad69649bdb9431e208"
_TEMP_FACTS_ID = "030ddc6f84ac11b493232ac49cb931e41bdfd93e8ed60678a49ba7b2489f5477"


@pytest.mark.recorded(_REC_BOTH)
def test_recorded_coalesced_both_products(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = ReplayTransport([retained_evidence_root / _REC_BOTH])
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    sel = rr.find(provider="lv_lvgmc", station="HD073548")
    res = rr.fetch(sel, start="2026-12-10", end="2026-12-11", cache="bypass", receipts=True)

    assert [(i.severity, i.code) for i in res.issues] == [("info", "provenance.citation_not_established")]
    assert res.receipts is not None and len(res.receipts.entries) == 1
    assert res.data.height == 96
    assert res.data["time_zone"].unique().to_list() == ["+00:00"]

    stage = res.data.filter(res.data["product_id"] == "stage_hourly_mean").sort("time")
    assert stage.height == 48
    assert stage["series_id"].unique().to_list() == ["02f1f62031a0e5f2c707a80880b8e254639d763b90d587c390c8aafa458bbdd0"]
    assert stage["facts_id"].unique().to_list() == [_STAGE_FACTS_ID]
    assert stage["unit"].unique().to_list() == ["m"]
    assert stage["time"][0] == datetime(2026, 12, 10, 0, 0)
    assert stage["value"][0] == pytest.approx(1.08)
    assert stage["time"][-1] == datetime(2026, 12, 11, 23, 0)
    assert stage["value"][-1] == pytest.approx(1.10)

    temp = res.data.filter(res.data["product_id"] == "water_temperature_hourly_mean").sort("time")
    assert temp.height == 48
    assert temp["series_id"].unique().to_list() == ["33e0cbb6bdc918a991ea03b20722970a1e7a80599527c34f146b62197b27a37b"]
    assert temp["facts_id"].unique().to_list() == [_TEMP_FACTS_ID]
    assert temp["unit"].unique().to_list() == ["degC"]
    assert temp["time"][0] == datetime(2026, 12, 10, 0, 0)
    assert temp["value"][0] == pytest.approx(1.2)
    assert temp["time"][-1] == datetime(2026, 12, 11, 23, 0)
    assert temp["value"][-1] == pytest.approx(1.0)
    assert sorted(o.status for o in res.outcomes) == [OutcomeStatus.SUCCESS, OutcomeStatus.SUCCESS]


@pytest.mark.recorded(_REC_STAGE, _REC_TEMP, _REC_DST_SPRING, _REC_DST_AUTUMN)
def test_recorded_single_products_and_utc_dst_transitions(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = ReplayTransport(
        [
            retained_evidence_root / _REC_STAGE,
            retained_evidence_root / _REC_TEMP,
            retained_evidence_root / _REC_DST_SPRING,
            retained_evidence_root / _REC_DST_AUTUMN,
        ]
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    cases = [
        (
            "HD073548",
            "stage",
            "2026-12-10",
            "2026-12-10",
            24,
            "m",
            (datetime(2026, 12, 10, 0, 0), 1.08),
            (datetime(2026, 12, 10, 23, 0), 1.10),
        ),
        (
            "HD073052",
            "temperature",
            "2026-07-01",
            "2026-07-02",
            48,
            "degC",
            (datetime(2026, 7, 1, 0, 0), 23.4),
            (datetime(2026, 7, 2, 23, 0), 22.1),
        ),
        (
            "HD073141",
            "stage",
            "2026-03-29",
            "2026-03-29",
            24,
            "m",
            (datetime(2026, 3, 29, 0, 0), 3.87),
            (datetime(2026, 3, 29, 23, 0), 3.84),
        ),
        (
            "HD073613",
            "stage",
            "2026-10-25",
            "2026-10-25",
            24,
            "m",
            (datetime(2026, 10, 25, 0, 0), 0.59),
            (datetime(2026, 10, 25, 23, 0), 0.58),
        ),
    ]
    for station, quantity, start, end, count, unit, first, last in cases:
        sel = rr.find(provider="lv_lvgmc", station=station, quantity=quantity)
        res = rr.fetch(sel, start=start, end=end, cache="bypass")
        rows = res.data.sort("time")
        assert rows.height == count, (station, start)
        assert rows["unit"].unique().to_list() == [unit]
        assert rows["time_zone"].unique().to_list() == ["+00:00"]
        assert rows["time"][0] == first[0]
        assert rows["value"][0] == pytest.approx(first[1])
        assert rows["time"][-1] == last[0]
        assert rows["value"][-1] == pytest.approx(last[1])
        assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS]


@pytest.mark.recorded(_REC_STAGE_ONLY)
def test_recorded_stage_only_station_partial_availability(retained_evidence_root: Path) -> None:
    assert isinstance(declaration.observations, LiveStages)
    stage_pid = ProductId("stage_hourly_mean")
    temp_pid = ProductId("water_temperature_hourly_mean")
    request = ObservationRequest(
        provider_id=ProviderId("lv_lvgmc"),
        stations=("HD072689",),
        products=(stage_pid, temp_pid),
        window=RequestedWindow(
            start=WindowEndpoint.from_datetime(datetime(2026, 12, 10, 0, 0)),
            end=WindowEndpoint.from_datetime(datetime(2026, 12, 10, 23, 59, 59, 999999)),
        ),
        scope=SeriesScope(
            provider_ids=("lv_lvgmc",),
            station_ids=("HD072689",),
            product_ids=(str(stage_pid), str(temp_pid)),
        ),
        known_series=(source_series("HD072689", str(stage_pid)), source_series("HD072689", str(temp_pid))),
    )
    replay = ReplayTransport([retained_evidence_root / _REC_STAGE_ONLY])
    res = drive(request, declaration.observations.stages, provenance=_provenance(request), transport=replay)

    by_product = {o.product_id: o.status for o in res.outcomes}
    assert by_product == {stage_pid: OutcomeStatus.SUCCESS, temp_pid: OutcomeStatus.UNRESOLVED}
    assert res.canonical_rows.height == 24
    rows = res.canonical_rows.sort("time")
    assert rows["series_id"].unique().to_list() == ["50a2a78b4804c6d416eb4bc8cdd30f4c318877904d6b6a218572f528e235b986"]
    assert rows["facts_id"].unique().to_list() == [_STAGE_FACTS_ID]
    assert rows["unit"].unique().to_list() == ["m"]
    assert rows["time_zone"].unique().to_list() == ["+00:00"]
    assert rows["time"][0] == datetime(2026, 12, 10, 0, 0)
    assert rows["value"][0] == pytest.approx(2.22)
    assert rows["time"][-1] == datetime(2026, 12, 10, 23, 0)
    assert rows["value"][-1] == pytest.approx(2.21)
    temp_inv = [inv for inv in res.inventories if str(temp_pid) in inv.scope.product_ids]
    assert temp_inv and temp_inv[0].completeness is InventoryCompleteness.INCOMPLETE


@pytest.mark.recorded(_REC_EXPIRED, _REC_FUTURE, _REC_EARLIEST, _REC_RECENT)
def test_recorded_rolling_window_empties_edges_and_cache_safety(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    sel = rr.find(provider="lv_lvgmc", station="HD073548", quantity="stage")

    # Empty expired and future windows remain UNRESOLVED and do not poison cache="reuse"
    for rec, start, end in (
        (_REC_EXPIRED, "2020-01-01", "2020-01-02"),
        (_REC_FUTURE, "2027-06-01", "2027-06-02"),
    ):
        for _ in range(2):
            replay = ReplayTransport([retained_evidence_root / rec])
            monkeypatch.setattr(discovery, "HttpClient", lambda r=replay: r)
            res = rr.fetch(sel, start=start, end=end, cache="reuse", receipts=True)
            assert res.data.height == 0
            assert [o.status for o in res.outcomes] == [OutcomeStatus.UNRESOLVED]
            assert res.receipts is not None and len(res.receipts.entries) == 1

    # Earliest retention edge: 2025-12-15..17 UNRESOLVED, 2025-12-18..19 SUCCESS (48 rows)
    replay_earliest = ReplayTransport([retained_evidence_root / _REC_EARLIEST])
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay_earliest)
    earliest = rr.fetch(sel, start="2025-12-15", end="2025-12-19", cache="bypass")
    assert earliest.data.height == 48
    e_rows = earliest.data.sort("time")
    assert e_rows["time"][0] == datetime(2025, 12, 18, 0, 0)
    assert e_rows["value"][0] == pytest.approx(1.45)
    assert e_rows["time"][-1] == datetime(2025, 12, 19, 23, 0)
    assert e_rows["value"][-1] == pytest.approx(1.48)
    assert sorted((o.window.start, o.status) for o in earliest.outcomes) == [
        (datetime(2025, 12, 15, 0, 0), OutcomeStatus.UNRESOLVED),
        (datetime(2025, 12, 18, 0, 0), OutcomeStatus.SUCCESS),
    ]

    # Trailing refresh edge: 2026-12-16..17T22:00 SUCCESS (47 rows), remainder UNRESOLVED
    replay_recent = ReplayTransport([retained_evidence_root / _REC_RECENT])
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay_recent)
    recent = rr.fetch(sel, start="2026-12-16", end="2026-12-18", cache="bypass")
    assert recent.data.height == 47
    r_rows = recent.data.sort("time")
    assert r_rows["time"][0] == datetime(2026, 12, 16, 0, 0)
    assert r_rows["value"][0] == pytest.approx(1.05)
    assert r_rows["time"][-1] == datetime(2026, 12, 17, 22, 0)
    assert r_rows["value"][-1] == pytest.approx(1.11)
    assert sorted((o.window.start, o.status) for o in recent.outcomes) == [
        (datetime(2026, 12, 16, 0, 0), OutcomeStatus.SUCCESS),
        (datetime(2026, 12, 17, 22, 0, 0, 1), OutcomeStatus.UNRESOLVED),
    ]
