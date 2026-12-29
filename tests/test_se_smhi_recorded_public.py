"""Public replay of retained Sweden SMHI HTTP captures and manifest boundary probes."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.plugin import load_all_provider_plugins
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.providers.se_smhi.annotations import SE_SMHI_QUALITY_SCHEMA
from rivretrieve._internal.providers.se_smhi.plugin import PLUGIN
from rivretrieve._internal.providers.se_smhi.series import source_series
from rivretrieve._internal.recordings import ReplayTransport
from rivretrieve._internal.selection import UnknownStationError
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
from rivretrieve._internal.store import StoreRoot
from tests._boundary_probes import (
    FIRST_WALL_CLOCK_TIME,
    LAST_WALL_CLOCK_TIME,
    READING_COUNT,
    LiveBoundaryProbe,
    WallClockExpectation,
    run_manifest_boundary_probes,
)
from tests.test_internal_driver import _provenance
from tests.test_se_smhi_retrieval_recorded import _envelope_from_capture

_SCOPE = "maintenance/observations/se_smhi/retrieval"
_PROVIDER = ProviderId("se_smhi")
_DECLARED = load_all_provider_plugins((_PROVIDER,))
_PINNED_NOW = datetime(2026, 12, 21, 21, 0, tzinfo=UTC)

assert isinstance(PLUGIN.observations, LiveStages)
_STAGES = PLUGIN.observations.stages

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


@pytest.mark.recorded(_SCOPE)
def test_manifest_boundary_probes_cover_all_four_se_smhi_products(retained_evidence_root: Path, tmp_path: Path) -> None:
    specs: tuple[tuple[str, str, str, str, datetime, datetime, int, str, str, str], ...] = (
        (
            "discharge_daily",
            "2357",
            "access",
            "se-smhi-p1-s2357-ca-csv",
            datetime(2024, 1, 1),
            datetime(2024, 1, 10),
            10,
            "2024-01-01T00:00:00",
            "2024-01-10T00:00:00",
            "+02:00",
        ),
        (
            "discharge_15min",
            "2773",
            "access",
            "se-smhi-p2-s2773-ca-csv",
            datetime(2024, 1, 1, 0, 0),
            datetime(2024, 1, 1, 23, 45),
            96,
            "2024-01-01T00:00:00",
            "2024-01-01T23:45:00",
            "+00:00",
        ),
        (
            "discharge_monthly",
            "2357",
            "access",
            "se-smhi-p10-s2357-ca-csv",
            datetime(2024, 1, 1),
            datetime(2024, 12, 31),
            12,
            "2024-01-01T00:00:00",
            "2024-12-01T00:00:00",
            "unknown",
        ),
        (
            "water_temperature",
            "80057",
            "access",
            "se-smhi-p4-s80057-ca-csv",
            datetime(1975, 1, 3),
            datetime(1975, 1, 10),
            8,
            "1975-01-03T00:00:00",
            "1975-01-10T00:00:00",
            "+02:00",
        ),
    )

    def _run_probe(
        station: str,
        product_id: str,
        start_dt: datetime,
        end_dt: datetime,
        replay: ReplayTransport,
    ) -> pl.DataFrame:
        req = ObservationRequest(
            provider_id=_PROVIDER,
            stations=(station,),
            products=(ProductId(product_id),),
            window=RequestedWindow(
                WindowEndpoint.from_datetime(start_dt),
                WindowEndpoint.from_datetime(end_dt),
            ),
            known_series=(source_series(station, product_id),),
        )
        res = drive(
            req,
            _STAGES,
            provenance=_provenance(req),
            transport=replay,
            cache="bypass",
            store=StoreRoot(tmp_path / f"probe_{product_id}_{station}"),
        )
        return res.canonical_rows

    probes = tuple(
        LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId(product_id),
            recordings=(_envelope_from_capture(retained_evidence_root, group, name),),
            assertions={
                READING_COUNT: count,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation(first_ts, tz),
                LAST_WALL_CLOCK_TIME: WallClockExpectation(last_ts, tz),
            },
            run=lambda replay, st=station, pid=product_id, s_dt=start_dt, e_dt=end_dt: _run_probe(
                st, pid, s_dt, e_dt, replay
            ),
        )
        for product_id, station, group, name, start_dt, end_dt, count, first_ts, last_ts, tz in specs
    )
    results = run_manifest_boundary_probes(_DECLARED, probes)
    assert len(results) == 4


@pytest.mark.recorded(_SCOPE)
def test_public_recorded_all_four_products_p2_364_overlap_cache_and_edge_cases(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(_STAGES.request_planner, "_now_fn", lambda: _PINNED_NOW)

    # 1. All four products via public rr.find -> rr.fetch (historical & 3-period aligned).
    replay_four = ReplayTransport(
        (
            _envelope_from_capture(retained_evidence_root, "access", "se-smhi-p1-s2357-ca-csv"),
            _envelope_from_capture(retained_evidence_root, "access", "se-smhi-p2-s2773-ca-csv"),
            _envelope_from_capture(retained_evidence_root, "access", "se-smhi-p2-s2773-latest-day-csv"),
            _envelope_from_capture(retained_evidence_root, "access", "se-smhi-p2-s2773-latest-hour-csv"),
            _envelope_from_capture(retained_evidence_root, "access", "se-smhi-p10-s2357-ca-csv"),
            _envelope_from_capture(retained_evidence_root, "access", "se-smhi-p4-s80057-ca-csv"),
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay_four)

    res_p1 = rr.fetch(
        rr.find(provider="se_smhi", station="2357", frequency="P1D"),
        start="2024-01-01",
        end="2024-01-05",
        cache="bypass",
        receipts=True,
    )
    assert [i.code for i in res_p1.issues] == ["provenance.citation_not_established"]
    assert res_p1.data.height == 5
    assert res_p1.data["unit"].unique().to_list() == ["m3/s"]
    assert res_p1.receipts is not None and len(res_p1.receipts.entries) == 1
    assert res_p1.to_polars(annotations=True)["quality"].len() == 5

    res_p2 = rr.fetch(
        rr.find(provider="se_smhi", station="2773", frequency="PT15M"),
        start="2026-12-20T11:00:00",
        end="2026-12-21T11:45:00",
        cache="bypass",
    )
    assert [i.code for i in res_p2.issues] == ["provenance.citation_not_established"]
    p2_times = res_p2.data.sort("time")["time"].to_list()
    assert len(p2_times) == len(set(p2_times))
    assert p2_times[0] == datetime(2026, 12, 20, 11, 0)
    assert p2_times[-1] == datetime(2026, 12, 21, 11, 45)
    assert len(res_p2.provenance.calls_made) == 3

    res_p10 = rr.fetch(
        rr.find(provider="se_smhi", station="2357", frequency="P1M"),
        start="2026-01-01",
        end="2026-12-21",
        cache="bypass",
    )
    assert [i.code for i in res_p10.issues] == ["provenance.citation_not_established"]
    assert res_p10.data.height == 10  # Jan..Oct 2026

    res_p4 = rr.fetch(
        rr.find(provider="se_smhi", station="80057", quantity="temperature"),
        start="1975-01-03",
        end="1975-01-10",
        cache="bypass",
    )
    assert [i.code for i in res_p4.issues] == ["provenance.citation_not_established"]
    assert res_p4.data.height == 8
    assert res_p4.data["unit"].unique().to_list() == ["degC"]
    assert set(res_p4.to_polars(annotations=True)["quality"].to_list()) == {"O"}

    # 2. 59-year p2/364 (HILLARED) 3-period aligned replay + offline cache="reuse" + bundle roundtrip.
    replay_364 = ReplayTransport(
        (
            _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p2-s364-ca-csv"),
            _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p2-s364-latest-day-csv"),
            _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p2-s364-latest-hour-csv"),
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay_364)
    sel_364 = rr.find(provider="se_smhi", station="364", frequency="PT15M")
    res_364 = rr.fetch(
        sel_364,
        start="2026-12-20T10:00:00",
        end="2026-12-21T20:30:00",
        cache="reuse",
        receipts=True,
    )
    assert [i.code for i in res_364.issues] == ["provenance.citation_not_established"]
    assert res_364.data.height == 8 + 129 + 2
    assert rr.annotations(res_364)["schema"].to_list() == [SE_SMHI_QUALITY_SCHEMA.schema_id]
    assert res_364.to_polars(annotations=True).height == 139

    restored_364 = rr.from_bundle(rr.to_bundle(res_364))
    pl_testing.assert_frame_equal(restored_364.data, res_364.data)

    # Historical sub-window inside settled archive hits local store offline (0 HTTP calls).
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(()))
    res_364_hist = rr.fetch(
        sel_364,
        start="2026-12-20T10:00:00",
        end="2026-12-20T11:45:00",
        cache="reuse",
    )
    assert res_364_hist.data.height == 8

    # 3. Inactive rolling 404 (p1/10434 and p2/8) & header-only archive (p2/90038).
    replay_edges = ReplayTransport(
        (
            _envelope_from_capture(retained_evidence_root, "catalogue", "se-smhi-edge-p1-s10434-ca-csv"),
            _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p1-s10434-latest-day-csv"),
            _envelope_from_capture(retained_evidence_root, "catalogue", "se-smhi-edge-p2-s8-ca-csv"),
            _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p2-s8-latest-day-csv"),
            _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p2-s8-latest-hour-csv"),
            _envelope_from_capture(retained_evidence_root, "catalogue", "se-smhi-edge-p2-s90038-ca-csv"),
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay_edges)

    res_10434 = rr.fetch(
        rr.find(provider="se_smhi", station="10434", frequency="P1D"),
        start="2012-09-01",
        end="2026-12-21",
        cache="bypass",
    )
    assert not res_10434.data.is_empty()
    assert not any(o.status is OutcomeStatus.FAILED for o in res_10434.outcomes)

    res_p2_8 = rr.fetch(
        rr.find(provider="se_smhi", station="8", frequency="PT15M"),
        start="2015-06-01T00:00:00",
        end="2026-12-21T20:00:00",
        cache="bypass",
    )
    assert not res_p2_8.data.is_empty()
    assert not any(o.status is OutcomeStatus.FAILED for o in res_p2_8.outcomes)
    assert len(res_p2_8.provenance.calls_made) == 3

    res_90038 = rr.fetch(
        rr.find(provider="se_smhi", station="90038", frequency="PT15M"),
        start="2020-01-01T00:00:00",
        end="2020-01-02T00:00:00",
        cache="bypass",
    )
    assert res_90038.data.is_empty()
    assert [o.status for o in res_90038.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert [inv.completeness for inv in res_90038.inventories] == [InventoryCompleteness.INCOMPLETE]

    # 4. Unknown station rejected offline at selection.
    with pytest.raises(UnknownStationError):
        rr.find(provider="se_smhi", station="99999999")
