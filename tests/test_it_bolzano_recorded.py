"""Recorded replay tests for South Tyrol (``it_bolzano``) against retained source captures."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.transport import TRANSPORT_POLICY, HttpMethod

RETRIEVAL_WEB = Path("maintenance/observations/it_bolzano/retrieval/web")

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _envelope_from_capture(retained_evidence_root: Path, slug: str) -> RecordingEnvelope:
    web = retained_evidence_root / RETRIEVAL_WEB
    body = (web / f"{slug}.body").read_bytes()
    receipt = json.loads((web / f"{slug}.receipt.json").read_text())
    url = str(receipt["requested_url"])
    parts = urlsplit(url)
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    ordinary_headers = {
        "Accept": "application/json",
        "User-Agent": TRANSPORT_POLICY.user_agent,
    }
    resp_headers = receipt.get("response_headers") or {}
    content_type = resp_headers.get("Content-Type") if isinstance(resp_headers, dict) else "application/json"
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


@pytest.mark.recorded("maintenance/observations/it_bolzano/retrieval")
def test_it_bolzano_recorded_active_q_w_wt_and_to_utc(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = ReplayTransport(
        (
            _envelope_from_capture(retained_evidence_root, "it-bolzano-ts-89940PG-Q-20250115"),
            _envelope_from_capture(retained_evidence_root, "it-bolzano-ts-89940PG-W-20250115"),
            _envelope_from_capture(retained_evidence_root, "it-bolzano-ts-89940PG-WT-20250115"),
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
    sel = rr.find(provider="it_bolzano", station="89940PG")
    assert rr.series(sel).height == 3
    res = rr.fetch(sel, start="2025-01-15", end="2025-01-15")
    assert res.data.height == 432
    for pid, unit in (("Q", "m3/s"), ("W", "m"), ("WT", "degC")):
        sub = res.data.filter(pl.col("product_id") == pid)
        assert sub.height == 144
        assert sub["unit"].unique().to_list() == [unit]
        assert sub["time_zone"].unique().to_list() == ["+01:00"]

    utc = rr.to_utc(res)
    assert utc.data["time_zone"].unique().to_list() == ["+00:00"]
    assert utc.data.filter(pl.col("product_id") == "Q")["time"].min() == datetime(2025, 1, 14, 23, 0)


@pytest.mark.recorded("maintenance/observations/it_bolzano/retrieval")
def test_it_bolzano_recorded_dst_transitions(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    sel = rr.find(provider="it_bolzano", station="89940PG", quantity="discharge")

    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "it-bolzano-ts-89940PG-Q-dst-spring"),)
        ),
    )
    spring = rr.fetch(sel, start="2025-03-30", end="2025-03-30", cache="bypass")
    assert spring.data.height == 138
    assert sorted(spring.data["time_zone"].unique().to_list()) == ["+01:00", "+02:00"]

    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport((_envelope_from_capture(retained_evidence_root, "it-bolzano-ts-89940PG-Q-dst-fall"),)),
    )
    fall = rr.fetch(sel, start="2025-10-26", end="2025-10-26", cache="bypass")
    assert fall.data.height == 150
    amb = fall.data.filter(pl.col("time") == datetime(2025, 10, 26, 2, 0))
    assert sorted(amb["time_zone"].to_list()) == ["+01:00", "+02:00"]
    fall_utc = rr.to_utc(fall)
    assert fall_utc.data["time"].n_unique() == 150


@pytest.mark.recorded("maintenance/observations/it_bolzano/retrieval")
def test_it_bolzano_recorded_retired_hidden_negative_and_future_empty(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # Active live hidden Q (15570PG)
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport((_envelope_from_capture(retained_evidence_root, "it-bolzano-ts-15570PG-Q-20261217"),)),
    )
    res_hidden = rr.fetch(
        rr.find(provider="it_bolzano", station="15570PG", quantity="discharge"), start="2026-12-17", end="2026-12-17"
    )
    assert res_hidden.data.height == 144

    # Historical hidden Q (36250PG)
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport((_envelope_from_capture(retained_evidence_root, "it-bolzano-ts-36250PG-Q-20160215"),)),
    )
    res_hist = rr.fetch(
        rr.find(provider="it_bolzano", station="36250PG", quantity="discharge"), start="2016-02-15", end="2016-02-15"
    )
    assert res_hist.data.height == 78

    # Negative raw Q (89357PG)
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "it-bolzano-ts-89357PG-Q-neg-20240205"),)
        ),
    )
    res_neg_q = rr.fetch(
        rr.find(provider="it_bolzano", station="89357PG", quantity="discharge"), start="2024-02-05", end="2024-02-05"
    )
    assert float(res_neg_q.data["value"].min()) < 0.0

    # Retired stations: 36750PG (earliest 2014-08-01), 91850PG (negative W cm -> m), 22330PG (Q & W)
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport((_envelope_from_capture(retained_evidence_root, "it-bolzano-ts-36750PG-Q-20140801"),)),
    )
    res_367 = rr.fetch(
        rr.find(provider="it_bolzano", station="36750PG", quantity="discharge"), start="2014-08-01", end="2014-08-01"
    )
    assert res_367.data.height == 123

    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "it-bolzano-ts-91850PG-W-neg-20210319"),)
        ),
    )
    res_918 = rr.fetch(
        rr.find(provider="it_bolzano", station="91850PG", quantity="stage"), start="2021-03-19", end="2021-03-20"
    )
    assert float(res_918.data["value"].min()) == pytest.approx(-0.255)

    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport((_envelope_from_capture(retained_evidence_root, "it-bolzano-ts-22330PG-W-20171225"),)),
    )
    res_223 = rr.fetch(
        rr.find(provider="it_bolzano", station="22330PG", quantity="stage"), start="2017-12-25", end="2017-12-28"
    )
    assert res_223.data.height == 437

    # Future empty stays unresolved (not cached as covered empty)
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: ReplayTransport((_envelope_from_capture(retained_evidence_root, "it-bolzano-ts-future-empty"),)),
    )
    res_fut = rr.fetch(
        rr.find(provider="it_bolzano", station="89940PG", quantity="discharge"), start="2027-01-01", end="2027-01-01"
    )
    assert res_fut.data.is_empty()
    series_tbl = rr.series(res_fut)
    assert any("unresolved" in str(v) for v in series_tbl["outcomes"].to_list())
