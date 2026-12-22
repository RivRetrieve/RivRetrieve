"""Public recorded replay of Sweden SMHI Step 6 verification captures."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.providers.se_smhi.annotations import SE_SMHI_QUALITY_SCHEMA
from rivretrieve._internal.providers.se_smhi.declaration import declaration
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
from rivretrieve._internal.transport import HttpMethod

_SCOPE = "maintenance/observations/se_smhi/verification"
_PINNED_NOW = datetime(2026, 12, 22, 10, 54, tzinfo=UTC)
_ESTREAMS_BENCHMARK_STATIONS = ("2444", "2482", "1166", "138", "2153", "1703", "2367", "1495", "1944", "2237")

assert isinstance(declaration.observations, LiveStages)
_STAGES = declaration.observations.stages

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _envelope(root: Path, name: str) -> RecordingEnvelope:
    base = root / _SCOPE / "web" / name
    body = base.with_suffix(".body").read_bytes()
    receipt = json.loads(base.with_suffix(".receipt.json").read_text(encoding="utf-8"))
    resp_headers = receipt.get("response_headers")
    content_type: str | None = None
    if isinstance(resp_headers, dict):
        for k, v in resp_headers.items():
            if str(k).casefold() == "content-type" and isinstance(v, str) and v:
                content_type = v
                break
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            str(receipt["request_url"]),
            None,
            ordinary_headers={"Accept": "text/plain,*/*", "User-Agent": "RivRetrieve"},
        ),
        content=body,
        status_code=int(cast("int", receipt["status"])),
        retrieved_at=datetime.fromisoformat(str(receipt["acquired_at"]).replace("Z", "+00:00")),
        content_type=content_type,
    )


@pytest.mark.recorded(_SCOPE)
def test_recorded_verification_ten_estreams_benchmark_gauges_replay_cleanly(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(_STAGES.request_planner, "_now_fn", lambda: _PINNED_NOW)

    envelopes = tuple(
        _envelope(retained_evidence_root, f"se-smhi-v6-p1-s{sid}-ca-csv") for sid in _ESTREAMS_BENCHMARK_STATIONS
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(envelopes))

    for sid in _ESTREAMS_BENCHMARK_STATIONS:
        sel = rr.find(provider="se_smhi", station=sid, frequency="P1D")
        res = rr.fetch(sel, start="2015-01-01", end="2019-12-31", cache="bypass")
        assert [i.code for i in res.issues] == ["provenance.citation_not_established"]
        assert res.data.height == 1826
        assert res.data["unit"].unique().to_list() == ["m3/s"]
        assert res.data["time"][0] == datetime(2015, 1, 1, 0, 0)
        assert res.data["time"][-1] == datetime(2019, 12, 31, 0, 0)
        ann = res.to_polars(annotations=True)
        assert ann["quality"].len() == 1826
        assert set(ann["quality"].to_list()) == {"G"}


@pytest.mark.recorded(_SCOPE)
def test_recorded_verification_historical_reach_dst_cache_and_rolling_merge(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(_STAGES.request_planner, "_now_fn", lambda: _PINNED_NOW)

    # 1. Earliest 1851 discharge_daily (p1/20039) & discharge_monthly (p10/20039) + 1946 water_temperature (p4/80025).
    replay_hist = ReplayTransport(
        (
            _envelope(retained_evidence_root, "se-smhi-v6-p1-s20039-ca-csv"),
            _envelope(retained_evidence_root, "se-smhi-v6-p10-s20039-ca-csv"),
            _envelope(retained_evidence_root, "se-smhi-v6-p4-s80025-ca-csv"),
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay_hist)

    res_p1 = rr.fetch(
        rr.find(provider="se_smhi", station="20039", frequency="P1D"),
        start="1851-01-01",
        end="1851-12-31",
        cache="bypass",
    )
    assert [i.code for i in res_p1.issues] == ["provenance.citation_not_established"]
    assert res_p1.data.height == 54
    assert res_p1.data["time"][0] == datetime(1851, 11, 8, 0, 0)
    assert res_p1.data["unit"].unique().to_list() == ["m3/s"]

    res_p10 = rr.fetch(
        rr.find(provider="se_smhi", station="20039", frequency="P1M"),
        start="1851-11-01",
        end="1852-12-31",
        cache="bypass",
    )
    assert [i.code for i in res_p10.issues] == ["provenance.citation_not_established"]
    assert res_p10.data.height == 13
    assert res_p10.data["time"][0] == datetime(1851, 12, 1, 0, 0)
    assert res_p10.data["unit"].unique().to_list() == ["m3/s"]

    res_p4 = rr.fetch(
        rr.find(provider="se_smhi", station="80025", quantity="temperature"),
        start="1946-03-31",
        end="1946-06-30",
        cache="bypass",
    )
    assert [i.code for i in res_p4.issues] == ["provenance.citation_not_established"]
    assert res_p4.data.height == 9
    assert res_p4.data["time"][0] == datetime(1946, 4, 1, 0, 0)
    assert res_p4.data["unit"].unique().to_list() == ["degC"]
    assert set(res_p4.to_polars(annotations=True)["quality"].to_list()) == {"O"}

    # 2. Header-only earliest-listed p2/1702 & p2/1969 -> honest UNRESOLVED + INCOMPLETE.
    replay_hdr = ReplayTransport(
        (
            _envelope(retained_evidence_root, "se-smhi-v6-p2-s1702-ca-csv"),
            _envelope(retained_evidence_root, "se-smhi-v6-p2-s1969-ca-csv"),
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay_hdr)
    for sid, start_s, end_s in (
        ("1702", "1951-01-01T00:00:00", "1951-01-31T23:45:00"),
        ("1969", "1967-03-12T00:00:00", "1967-03-31T23:45:00"),
    ):
        res_hdr = rr.fetch(
            rr.find(provider="se_smhi", station=sid, frequency="PT15M"),
            start=start_s,
            end=end_s,
            cache="bypass",
        )
        assert res_hdr.data.is_empty()
        assert [o.status for o in res_hdr.outcomes] == [OutcomeStatus.UNRESOLVED]
        assert [inv.completeness for inv in res_hdr.inventories] == [InventoryCompleteness.INCOMPLETE]

    # 3. Deep 1967 p2/364 (HILLARED): 1967 start + 2024 spring/autumn DST (96/96) + cache="reuse" + cache="refresh".
    sel_364 = rr.find(provider="se_smhi", station="364", frequency="PT15M")
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport((_envelope(retained_evidence_root, "se-smhi-v6-p2-s364-ca-csv"),)),
    )
    res_364_early = rr.fetch(sel_364, start="1967-03-27T00:00:00", end="1967-03-27T23:45:00", cache="bypass")
    assert res_364_early.data["time"][0] == datetime(1967, 3, 27, 6, 15)
    assert res_364_early.data.height == 71  # 06:15..23:45 inclusive

    # Warm local store across the 2024 DST transition span with 1 archive fetch, then verify offline cache="reuse".
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport((_envelope(retained_evidence_root, "se-smhi-v6-p2-s364-ca-csv"),)),
    )
    res_364_2024 = rr.fetch(sel_364, start="2024-03-31T00:00:00", end="2024-10-27T23:45:00", cache="reuse")
    assert len(res_364_2024.provenance.calls_made) == 1

    # Subsequent DST lookups inside the cached 2024 span hit local store offline (0 HTTP calls)!
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(()))
    res_dst_spring = rr.fetch(sel_364, start="2024-03-31T00:00:00", end="2024-03-31T23:45:00", cache="reuse")
    res_dst_autumn = rr.fetch(sel_364, start="2024-10-27T00:00:00", end="2024-10-27T23:45:00", cache="reuse")
    assert res_dst_spring.data.height == 96
    assert res_dst_autumn.data.height == 96
    assert res_dst_spring.data["time"].n_unique() == 96
    assert res_dst_autumn.data["time"].n_unique() == 96

    # cache="refresh" forces a fresh archive fetch against replay transport.
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport((_envelope(retained_evidence_root, "se-smhi-v6-p2-s364-ca-csv"),)),
    )
    res_364_refresh = rr.fetch(sel_364, start="2024-03-31T00:00:00", end="2024-03-31T01:00:00", cache="refresh")
    assert res_364_refresh.data.height == 5
    assert len(res_364_refresh.provenance.calls_made) == 1

    # 4. Active p2/2773 live 3-period merge on 2026-12-22.
    replay_2773 = ReplayTransport(
        (
            _envelope(retained_evidence_root, "se-smhi-v6-p2-s2773-ca-csv"),
            _envelope(retained_evidence_root, "se-smhi-v6-p2-s2773-latest-day-csv"),
            _envelope(retained_evidence_root, "se-smhi-v6-p2-s2773-latest-hour-csv"),
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay_2773)
    res_2773 = rr.fetch(
        rr.find(provider="se_smhi", station="2773", frequency="PT15M"),
        start="2026-12-21T00:00:00",
        end="2026-12-22T11:00:00",
        cache="bypass",
        receipts=True,
    )
    assert [i.code for i in res_2773.issues] == ["provenance.citation_not_established"]
    assert res_2773.data.height == 140
    assert res_2773.data["time"].n_unique() == 140
    assert res_2773.data["time"][0] == datetime(2026, 12, 21, 0, 0)
    assert res_2773.data["time"][-1] == datetime(2026, 12, 22, 10, 45)
    assert len(res_2773.provenance.calls_made) == 3
    assert rr.annotations(res_2773)["schema"].to_list() == [SE_SMHI_QUALITY_SCHEMA.schema_id]
    assert res_2773.to_polars(annotations=True).height == 140
