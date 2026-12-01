"""Recorded replay tests for Bulgaria NIMH (``bg_nimh``) against retained source captures."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import TRANSPORT_POLICY, HttpMethod

RETRIEVAL_WEB = Path("maintenance/observations/bg_nimh/retrieval/web")

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _envelope_from_capture(retained_evidence_root: Path, slug: str) -> RecordingEnvelope:
    web = retained_evidence_root / RETRIEVAL_WEB
    body = (web / f"{slug}.body").read_bytes()
    receipt = json.loads((web / f"{slug}.receipt.json").read_text())
    url = str(receipt["url"])
    parts = urlsplit(url)
    req_headers = dict(receipt.get("request_headers") or {})
    ordinary_headers = {
        **req_headers,
        "Accept": "text/csv, text/plain;q=0.9, */*;q=0.1",
        "User-Agent": TRANSPORT_POLICY.user_agent,
    }
    media = receipt.get("media_type")
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            f"{parts.scheme}://{parts.netloc}{parts.path}",
            None,
            ordinary_headers=ordinary_headers,
        ),
        content=body,
        status_code=int(receipt["http_status"]),
        retrieved_at=datetime.fromisoformat(str(receipt["retrieved_at"]).replace("Z", "+00:00")),
        content_type=str(media) if media else None,
    )


@pytest.mark.recorded("maintenance/observations/bg_nimh/retrieval")
def test_bg_nimh_recorded_replay_coalescing_annotations_and_retention_boundary(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    envelopes = (
        _envelope_from_capture(retained_evidence_root, "web-stations-hydro-20261128.csv"),
        _envelope_from_capture(retained_evidence_root, "web-stations-hydro-20261129.csv"),
        _envelope_from_capture(retained_evidence_root, "web-stations-hydro-20261130.csv"),
        _envelope_from_capture(retained_evidence_root, "web-stations-hydro-20260731.csv"),
        _envelope_from_capture(retained_evidence_root, "web-stations-hydro-20260801.csv"),
    )

    # 1. Replay 2026-11-28..2026-11-30 across 16850, 51880 (negative H), 51371/71801 (canals), 18560 (n.a.)
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(envelopes))
    sel = rr.find(provider="bg_nimh", station=("16850", "51880", "51371", "71801", "18560"))
    res = rr.fetch(
        sel,
        start="2026-11-28",
        end="2026-11-30",
        cache="bypass",
        receipts=True,
        on_issue="ignore",
    )

    # Coalesced across 5 stations x 2 products -> 3 calendar-day HTTP calls
    assert len(res.receipts.entries) == 3
    assert len(res.provenance.calls_made) == 3

    q_16850 = res.data.filter(
        (res.data["station_id"] == "16850") & (res.data["product_id"] == "discharge_daily_instantaneous")
    ).sort("time")
    assert q_16850["value"].to_list() == pytest.approx([9.717, 11.738, 10.297])
    assert q_16850["time"].to_list() == [
        datetime(2026, 11, 28, 8, 0),
        datetime(2026, 11, 29, 8, 0),
        datetime(2026, 11, 30, 8, 0),
    ]
    assert q_16850["time_zone"].unique().to_list() == ["Europe/Sofia"]

    h_51880 = res.data.filter(
        (res.data["station_id"] == "51880") & (res.data["product_id"] == "stage_daily_instantaneous")
    ).sort("time")
    assert h_51880["value"].to_list() == pytest.approx([-1.06, -0.80, -0.84])
    assert h_51880["unit"].unique().to_list() == ["m"]

    series_df = rr.series(res, annotations=True)
    row_51880_q = series_df.filter(
        (series_df["station_id"] == "51880") & (series_df["product_id"] == "discharge_daily_instantaneous")
    )
    assert row_51880_q["provisional_rating_curve"].to_list() == [True]
    assert row_51880_q["sediment_unreliable_flag"].to_list() == [True]

    annotated = res.to_polars(annotations=True)
    for canal in ("51371", "71801"):
        canal_rows = annotated.filter(
            (annotated["station_id"] == canal) & (annotated["product_id"] == "discharge_daily_instantaneous")
        )
        assert canal_rows["flow_threshold_code"].unique().to_list() == [""]

    # Station 18560 has 'n.a.' on 2026-11-29 and 2026-11-30: absent from res.data, measured=False in annotations
    rows_18560_late = res.data.filter(
        (res.data["station_id"] == "18560") & (res.data["time"] >= datetime(2026, 11, 29, 0, 0))
    )
    assert rows_18560_late.is_empty()
    assert any(o.station_id == "18560" and o.status is OutcomeStatus.EMPTY for o in res.outcomes)
    obs_ann = rr.annotations(res, schema="bg_nimh.daily_csv")
    row_18560_29 = obs_ann.filter(
        (obs_ann["station_id"] == "18560")
        & (obs_ann["product_id"] == "stage_daily_instantaneous")
        & (obs_ann["time"] == datetime(2026, 11, 29, 8, 0))
    )
    assert row_18560_29["measured"].to_list() == [False]

    # 2. Retention boundary witness: 2026-07-31 (HTTP 404) + 2026-08-01 (HTTP 200)
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(envelopes))
    boundary = rr.fetch(
        rr.find(provider="bg_nimh", station="16850"),
        start="2026-07-31",
        end="2026-08-01",
        cache="bypass",
        on_issue="ignore",
    )
    assert any(issue.code == "source.http_not_found" and issue.severity == "warning" for issue in boundary.issues)
    assert any(o.status is OutcomeStatus.FAILED for o in boundary.outcomes)
    aug_rows = boundary.data.sort("product_id")
    assert aug_rows["product_id"].to_list() == ["discharge_daily_instantaneous", "stage_daily_instantaneous"]
    assert aug_rows["value"].to_list() == pytest.approx([10.297, 0.58])
