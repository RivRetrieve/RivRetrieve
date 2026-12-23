"""Recorded replay tests for Germany BfG/LAWA NIWIS (``de_niwis``) against retained source captures."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import TRANSPORT_POLICY, HttpMethod

RETRIEVAL_ROOT = Path("maintenance/observations/de_niwis/retrieval")

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _envelope_from_capture(retained_evidence_root: Path, group: str, slug: str) -> RecordingEnvelope:
    web = retained_evidence_root / RETRIEVAL_ROOT / group
    body = (web / f"{slug}.body").read_bytes()
    receipt = json.loads((web / f"{slug}.receipt.json").read_text("utf-8"))
    url = str(receipt["request_url"])
    parts = urlsplit(url)
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    ts = str(receipt.get("retrieved_at") or receipt.get("acquired_at")).replace("Z", "+00:00")
    content_type = str(receipt.get("content_type") or "application/json")
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            f"{parts.scheme}://{parts.netloc}{parts.path}",
            params,
            ordinary_headers={
                "Accept": "application/json",
                "User-Agent": TRANSPORT_POLICY.user_agent,
            },
        ),
        content=body,
        status_code=int(receipt["status_code"]),
        retrieved_at=datetime.fromisoformat(ts),
        content_type=content_type,
    )


@pytest.mark.recorded("maintenance/observations/de_niwis/retrieval")
def test_de_niwis_recorded_negative_stage_to_utc_refusal_and_cache_reuse(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = ReplayTransport(
        (_envelope_from_capture(retained_evidence_root, "verification_web", "edge-neg-stage-debb-5873301-w-202208"),)
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
    sel = rr.find(provider="de_niwis", station="DESM_DEBB5873301", quantity="stage")
    res = rr.fetch(sel, start="2022-08-15", end="2022-08-25", cache="reuse")
    assert res.data.height == 11
    assert res.data["unit"].unique().to_list() == ["m"]
    assert res.data["time_zone"].unique().to_list() == ["unknown"]
    assert res.data["value"].min() == pytest.approx(-0.15)
    assert rr.series(res)["vertical_reference"].to_list() == ["gauge_zero"]
    assert rr.series(res)["vertical_datum"].to_list() == ["DHHN2016"]
    assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS]

    with pytest.raises(FatalContractError):
        rr.to_utc(res)

    class _NoNetworkClient:
        def send(self, req):
            raise AssertionError(f"Unexpected network call during cache='reuse': {req.url}")

        def close(self) -> None:
            pass

    monkeypatch.setattr(discovery, "HttpClient", _NoNetworkClient)
    cached = rr.fetch(sel, start="2022-08-15", end="2022-08-25", cache="reuse")
    assert cached.data.equals(res.data)


@pytest.mark.recorded("maintenance/observations/de_niwis/retrieval")
def test_de_niwis_recorded_sentinel_flags_and_all_sentinel_empty(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # BfGUnplausibel on stage + DHHN12 (HS130) datum
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport(
            (
                _envelope_from_capture(
                    retained_evidence_root, "verification_web", "edge-flag-bfgunplausibel-debw-1140-w-202612"
                ),
            )
        ),
    )
    res_unp = rr.fetch(
        rr.find(provider="de_niwis", station="DESM_DEBW1140", quantity="stage"),
        start="2026-12-01",
        end="2026-12-15",
        cache="bypass",
    )
    assert res_unp.data.height == 7
    assert rr.series(res_unp)["vertical_datum"].to_list() == ["DHHN12 (HS130)"]
    ann_unp = rr.annotations(res_unp, schema="de_niwis.daily_observations")
    assert ann_unp.height == 15
    assert ann_unp.filter(~pl.col("measured"))["flag"].unique().to_list() == ["BfGUnplausibel"]

    # Fehlwert + BfGAdded on discharge
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport(
            (
                _envelope_from_capture(
                    retained_evidence_root, "verification_web", "edge-flag-fehlwert-bfgadded-debb-5860101-q-202612"
                ),
            )
        ),
    )
    res_mix = rr.fetch(
        rr.find(provider="de_niwis", station="DESM_DEBB5860101", quantity="discharge"),
        start="2026-12-10",
        end="2026-12-19",
        cache="bypass",
    )
    assert res_mix.data.height == 5
    ann_mix = rr.annotations(res_mix, schema="de_niwis.daily_observations")
    assert ann_mix.height == 10
    assert sorted(ann_mix.filter(~pl.col("measured"))["flag"].unique().to_list()) == ["BfGAdded", "Fehlwert"]
    joined = res_mix.to_polars(annotations=True)
    assert joined.height == 5
    assert joined["flag"].null_count() == 5

    # All-sentinel span -> OutcomeStatus.EMPTY with preserved flag annotations
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport(
            (
                _envelope_from_capture(
                    retained_evidence_root, "verification_web", "edge-all-sentinel-deby-24012203-q-202606"
                ),
            )
        ),
    )
    res_empty = rr.fetch(
        rr.find(provider="de_niwis", station="DESM_DEBY24012203", quantity="discharge"),
        start="2026-06-10",
        end="2026-06-16",
        cache="bypass",
    )
    assert res_empty.data.is_empty()
    assert [o.status for o in res_empty.outcomes] == [OutcomeStatus.EMPTY]
    ann_empty = rr.annotations(res_empty, schema="de_niwis.daily_observations")
    assert ann_empty.height == 7
    assert ann_empty["measured"].to_list() == [False] * 7
    assert ann_empty["flag"].unique().to_list() == ["BfGAdded"]


@pytest.mark.recorded("maintenance/observations/de_niwis/retrieval")
def test_de_niwis_recorded_dotted_mv_1991_reach_and_lagging_tail(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # Dotted MV station ID + SNN76 vertical datum
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "verification_web", "state-demv-04803-5-w-202412"),)
        ),
    )
    res_mv = rr.fetch(
        rr.find(provider="de_niwis", station="DESM_DEMV04803.5", quantity="stage"),
        start="2024-12-01",
        end="2024-12-19",
        cache="bypass",
    )
    assert res_mv.data.height == 19
    assert rr.series(res_mv)["vertical_datum"].to_list() == ["SNN76"]

    # Earliest 1991-01-01..1995-12-31 reach (1,826 days including leap year 1992)
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "verification_web", "hist-1991-dexx-2790010-q-1991-1995"),)
        ),
    )
    res_91 = rr.fetch(
        rr.find(provider="de_niwis", station="DESM_DEXX2790010", quantity="discharge"),
        start="1991-01-01",
        end="1995-12-31",
        cache="bypass",
    )
    assert res_91.data.height == 1826
    sorted_91 = res_91.data.sort("time")
    assert sorted_91["time"][0] == datetime(1991, 1, 1)
    assert sorted_91["time"][-1] == datetime(1995, 12, 31)
    assert sorted_91["value"].max() == pytest.approx(11300.0)

    # Lagging tail stays UNRESOLVED (never falsely cached as empty)
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "retrieval_web", "de-niwis-ret-lagging-deby-abfluss"),)
        ),
    )
    res_lag = rr.fetch(
        rr.find(provider="de_niwis", station="DESM_DEBY24012203", quantity="discharge"),
        start="2026-06-10",
        end="2026-06-25",
        cache="bypass",
    )
    assert res_lag.data.is_empty()
    assert {o.status for o in res_lag.outcomes} == {OutcomeStatus.EMPTY, OutcomeStatus.UNRESOLVED}
