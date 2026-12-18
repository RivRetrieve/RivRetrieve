"""Recorded replay and boundary-probe tests for Argentina SSRH SNIH (``ar_snih``)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.boundary_probes import (
    FIRST_WALL_CLOCK_TIME,
    LAST_WALL_CLOCK_TIME,
    READING_COUNT,
    BoundaryProbe,
    BoundaryProbeHarness,
    WallClockExpectation,
)
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import TRANSPORT_POLICY, HttpMethod

RETRIEVAL_WEB = Path("maintenance/observations/ar_snih/retrieval/web")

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
        "Accept": "application/json",
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": TRANSPORT_POLICY.user_agent,
    }
    raw_body_text = receipt.get("request_body_text")
    if isinstance(raw_body_text, str):
        req_body = raw_body_text.encode("utf-8")
    else:
        req_body = json.dumps(receipt["request_body"], separators=(",", ":")).encode("utf-8")
    media = (
        receipt.get("media_type")
        or str((receipt.get("response_headers") or {}).get("content-type", "")).split(";")[0].strip()
    )
    retrieved_raw = str(receipt.get("retrieved_at") or receipt["retrieved_at_utc"])
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.POST,
            f"{parts.scheme}://{parts.netloc}{parts.path}",
            None,
            body=req_body,
            ordinary_headers=ordinary_headers,
        ),
        content=body,
        status_code=int(receipt.get("http_status") or receipt["status_code"]),
        retrieved_at=datetime.fromisoformat(retrieved_raw.replace("Z", "+00:00")),
        content_type=str(media) if media else None,
    )


@pytest.mark.recorded("maintenance/observations/ar_snih/retrieval")
def test_ar_snih_recorded_replay_all_products_and_edge_cases(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    def _fetch_one(slugs: tuple[str, ...], sel, start: str, end: str, *, cache: str = "bypass"):
        envs = tuple(_envelope_from_capture(retained_evidence_root, s) for s in slugs)
        monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(envs))
        return rr.fetch(sel, start=start, end=end, cache=cache, receipts=True, on_issue="ignore")  # type: ignore[arg-type]

    # 1. Negative stage on 13050 (gauge_zero) + series annotations
    neg = _fetch_one(
        ("13050-stage-neg-202107",),
        rr.find(provider="ar_snih", station="13050", quantity="stage", variant="1_historical"),
        "2021-07-01",
        "2021-07-10",
    )
    assert neg.data.height == 233
    assert neg.data["value"].min() == pytest.approx(-0.04)
    assert neg.data["unit"].unique().to_list() == ["m"]
    ser_df = rr.series(neg, annotations=True)
    assert ser_df["red_id"].to_list() == [1]
    assert ser_df["validation_tier"].to_list() == ["historical"]

    # 2. Red=6 (INA) validados=false returns mixed True/False observation annotations
    red6 = _fetch_one(
        ("60149-stage-red6-20220531-0602",),
        rr.find(provider="ar_snih", station="60149", quantity="stage", variant="1_historical"),
        "2022-05-31",
        "2022-06-02",
    )
    assert red6.data.height == 48
    obs6 = rr.annotations(red6, schema="ar_snih.historical")
    assert obs6.filter(pl.col("validado")).height == 45
    assert obs6.filter(~pl.col("validado")).height == 3

    # 3. 1905 historical reach at 12:00Z + cache reuse
    sel_1905 = rr.find(provider="ar_snih", station="13050", quantity="discharge", variant="101")
    h1905 = _fetch_one(("13050-qmd-1905",), sel_1905, "1905-01-01", "1905-01-05", cache="reuse")
    assert h1905.data.height == 5
    assert h1905.data["time"].dt.hour().unique().to_list() == [12]
    assert h1905.data.sort("time")["value"].to_list()[0] == pytest.approx(19507.6)

    # Reuse hits local store with 0 network calls (empty ReplayTransport) while preserving original call provenance
    h1905_cached = _fetch_one((), sel_1905, "1905-01-01", "1905-01-05", cache="reuse")
    assert h1905_cached.data.height == 5
    assert h1905_cached.data.equals(h1905.data)
    assert len(h1905_cached.provenance.calls_made) == 1

    # 4. Pre-2009 DST shifts in Entre Rios (03:00Z <-> 02:00Z) and Mendoza (15:00Z -> 14:00Z)
    dst08 = _fetch_one(("13050-qmd-dst2008",), sel_1905, "2008-10-17", "2008-10-22")
    assert sorted(dst08.data["time"].dt.hour().unique().to_list()) == [2, 3]
    dst09 = _fetch_one(("13050-qmd-dst2009",), sel_1905, "2009-03-13", "2009-03-18")
    assert sorted(dst09.data["time"].dt.hour().unique().to_list()) == [2, 3]
    mza08 = _fetch_one(
        ("11403-qmd-mza-dst2008",),
        rr.find(provider="ar_snih", station="11403", quantity="discharge", variant="101"),
        "2008-10-17",
        "2008-10-22",
    )
    assert sorted(mza08.data["time"].dt.hour().unique().to_list()) == [14, 15]

    # 5. Raw telemetry (RHN + CIRHBAS)
    cirhbas = _fetch_one(
        ("272457-stage-ur-cirhbas-20261210-11",),
        rr.find(provider="ar_snih", station="272457", quantity="stage", variant="1_telemetry_raw"),
        "2026-12-10",
        "2026-12-11",
    )
    assert cirhbas.data.height == 6

    # 6. COMIP water temperature (ºC -> degC)
    comip = _fetch_one(
        ("249210-wtemp-comip-2015-2016",),
        rr.find(provider="ar_snih", station="249210", quantity="temperature"),
        "2015-01-01",
        "2016-12-31",
    )
    assert comip.data.sort("time")["value"].to_list() == pytest.approx([26.9, 20.2])
    assert comip.data["unit"].unique().to_list() == ["degC"]

    # 7. Empty historical-lag window
    empty = _fetch_one(
        ("13050-stage-empty-20261201-05",),
        rr.find(provider="ar_snih", station="13050", quantity="stage", variant="1_historical"),
        "2026-12-01",
        "2026-12-05",
    )
    assert empty.data.is_empty()
    assert [o.status for o in empty.outcomes] == [OutcomeStatus.EMPTY]

    # 8. Two-chunk 365-day seam: 370 days * 3/day = 1,110 rows, 2 HTTP calls, zero dropped readings
    two_chunk = _fetch_one(
        ("10604-stage-2chunk-2022-20230105", "10604-stage-2chunk-2022-20230105-part2"),
        rr.find(provider="ar_snih", station="10604", quantity="stage", variant="1_historical"),
        "2022-01-01",
        "2023-01-05",
    )
    assert two_chunk.data.height == 1110
    assert len(two_chunk.receipts.entries) == 2


@pytest.mark.recorded("maintenance/observations/ar_snih/retrieval")
def test_ar_snih_boundary_probes_all_nine_products(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    provider = ProviderId("ar_snih")

    specs = (
        (
            "stage",
            "1_historical",
            "stage",
            "10604",
            "2023-01-01",
            "2023-01-05",
            "10604-stage-20230101-05",
            15,
            "2023-01-01T00:00:00",
            "2023-01-05T18:00:00",
        ),
        (
            "stage_telemetry_raw",
            "1_telemetry_raw",
            "stage",
            "13050",
            "2026-12-10",
            "2026-12-11",
            "13050-stage-ur-20261210-11",
            48,
            "2026-12-10T00:00:00",
            "2026-12-11T23:00:00",
        ),
        (
            "discharge_daily_mean",
            "101",
            "discharge",
            "10604",
            "2023-01-01",
            "2023-01-10",
            "10604-qmd-20230101-10",
            10,
            "2023-01-01T03:00:00",
            "2023-01-10T03:00:00",
        ),
        (
            "discharge_monthly_mean",
            "102",
            "discharge",
            "10604",
            "2022-01-01",
            "2022-12-31",
            "10604-qmm-2022",
            12,
            "2022-01-01T03:00:00",
            "2022-12-01T03:00:00",
        ),
        (
            "discharge_daily_max_instantaneous",
            "103",
            "discharge",
            "10604",
            "2023-01-01",
            "2023-01-10",
            "10604-qmaxinst-20230101-10",
            10,
            "2023-01-01T03:00:00",
            "2023-01-10T03:00:00",
        ),
        (
            "discharge_daily_min_instantaneous",
            "104",
            "discharge",
            "10604",
            "2023-01-01",
            "2023-01-10",
            "10604-qmininst-20230101-10",
            10,
            "2023-01-01T03:00:00",
            "2023-01-10T03:00:00",
        ),
        (
            "discharge_annual_max_daily_mean",
            "105",
            "discharge",
            "10604",
            "2020-01-01",
            "2024-12-31",
            "10604-qmdmax-2020-2024",
            5,
            "2020-09-01T03:00:00",
            "2024-09-01T03:00:00",
        ),
        (
            "discharge_annual_min_daily_mean",
            "106",
            "discharge",
            "10604",
            "2020-01-01",
            "2024-12-31",
            "10604-qmdmin-2020-2024",
            5,
            "2020-09-01T03:00:00",
            "2024-09-01T03:00:00",
        ),
        (
            "water_temperature",
            "206",
            "temperature",
            "10604",
            "2022-01-01",
            "2024-12-31",
            "10604-wtemp-2022-2024",
            8,
            "2022-02-19T16:15:00",
            "2024-05-20T13:36:00",
        ),
    )
    obligations = tuple((provider, ProductId(pid)) for pid, *_ in specs)
    harness = BoundaryProbeHarness(obligations)

    for pid, variant, qty, stn, start_s, end_s, slug, count, first_t, last_t in specs:
        env = _envelope_from_capture(retained_evidence_root, slug)

        def _run(replay: ReplayTransport, *, _qty=qty, _stn=stn, _var=variant, _s=start_s, _e=end_s) -> pl.DataFrame:
            monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
            sel = rr.find(provider="ar_snih", station=_stn, quantity=_qty, variant=_var)
            return rr.fetch(sel, start=_s, end=_e, cache="bypass", on_issue="ignore").data

        harness.register(
            BoundaryProbe(
                provider,
                ProductId(pid),
                (env,),
                {
                    READING_COUNT: count,
                    FIRST_WALL_CLOCK_TIME: WallClockExpectation(first_t, "+00:00"),
                    LAST_WALL_CLOCK_TIME: WallClockExpectation(last_t, "+00:00"),
                },
                _run,
            )
        )

    harness.run()
