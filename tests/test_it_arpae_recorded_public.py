"""Public replay of retained Italy ARPAE-SIMC (`it_arpae`) captures via find/pick/fetch."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit  # noqa: TID251 - URL parsing for retained receipt replay only

import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import TRANSPORT_POLICY, HttpMethod, TransportRequest, TransportResponse

_SCOPE = "maintenance/observations/it_arpae/retrieval"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

_EXPECTED_POINTS: dict[str, tuple[tuple[datetime, float], ...]] = {
    "11255:discharge_daily_mean:2024": (
        (datetime(2024, 1, 1, 0, 0), 26.92),
        (datetime(2024, 12, 31, 0, 0), 9.92),
    ),
    "11281:discharge_daily_mean:1923": (
        (datetime(1923, 1, 2, 0, 0), 1474.0),
        (datetime(1923, 1, 10, 0, 0), 1184.0),
    ),
    "11255:stage_daily_noon:2023": (
        (datetime(2023, 1, 1, 11, 0), 0.74),
        (datetime(2023, 1, 10, 11, 0), 0.90),
    ),
    "11283:stage_daily_noon:2023": (
        (datetime(2023, 1, 1, 11, 0), -6.95),
        (datetime(2023, 1, 10, 11, 0), -6.23),
    ),
    "3028:stage_subdaily_telemetry:2026": (
        (datetime(2026, 11, 28, 0, 0), -0.2),
        (datetime(2026, 11, 29, 23, 45), -1.24),
    ),
    "11255:discharge_daily_mean_realtime:2026": (
        (datetime(2026, 11, 22, 0, 0), 18.36),
        (datetime(2026, 11, 28, 0, 0), 37.31),
    ),
    "3028:discharge_subdaily_realtime:2026": (
        (datetime(2026, 11, 20, 16, 30), 903.33),
        (datetime(2026, 11, 30, 15, 45), 915.92),
    ),
    "fidupo:discharge_subdaily_realtime:2026": (
        (datetime(2026, 11, 20, 16, 30), 715.45),
        (datetime(2026, 11, 30, 16, 0), 721.69),
    ),
    "5393:water_temperature_subdaily_realtime:2026": (
        (datetime(2026, 11, 22, 0, 0), 283.5 - 273.15),
        (datetime(2026, 11, 28, 23, 30), 283.0 - 273.15),
    ),
    "12479:water_temperature_subdaily_realtime:2026": (
        (datetime(2026, 11, 22, 0, 0), 283.3 - 273.15),
        (datetime(2026, 11, 28, 23, 45), 281.9 - 273.15),
    ),
}


def _response_matching_request(
    root: Path,
    slug: str,
    request: TransportRequest,
    *,
    group: str = "web",
) -> TransportResponse:
    """Replay one retained capture when the request URL and parameters match."""
    base = root / _SCOPE / group / slug
    content = base.with_suffix(".body").read_bytes()
    receipt = json.loads(base.with_suffix(".receipt.json").read_text())
    source = urlsplit(str(receipt["url"]))
    expected_params = {k: vals[0] for k, vals in parse_qs(source.query, keep_blank_values=True).items()}
    requested = urlsplit(request.url)
    assert (requested.scheme, requested.netloc, requested.path) == (source.scheme, source.netloc, source.path)
    actual_params = dict(request.params or {})
    assert actual_params == expected_params
    retrieved_raw = str(receipt.get("retrieved_at") or receipt.get("acquired_at")).replace("Z", "+00:00")
    media_type = receipt.get("media_type")
    return TransportResponse(
        content=content,
        status_code=int(str(receipt["http_status"])),
        retrieved_at=datetime.fromisoformat(retrieved_raw),
        content_type=str(media_type) if isinstance(media_type, str) and media_type else None,
        url=f"{source.scheme}://{source.netloc}{source.path}",
        request_parameters=actual_params,
    )


def _envelope_from_capture(root: Path, slug: str, *, group: str = "web") -> RecordingEnvelope:
    """Construct a replay RecordingEnvelope from a retained receipt and body."""
    base = root / _SCOPE / group / slug
    body = base.with_suffix(".body").read_bytes()
    receipt = json.loads(base.with_suffix(".receipt.json").read_text())
    url = str(receipt["url"])
    parts = urlsplit(url)
    params = {k: vals[0] for k, vals in parse_qs(parts.query, keep_blank_values=True).items()} if parts.query else None
    req_headers = dict(receipt.get("request_headers") or {})
    ordinary_headers = {**req_headers, "User-Agent": TRANSPORT_POLICY.user_agent}
    # portata_istantanea.json is NDJSON served as application/json; pass text/plain for RecordingEnvelope validation.
    media = "text/plain" if slug == "portata-istantanea-retrieval" else str(receipt["media_type"])
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            f"{parts.scheme}://{parts.netloc}{parts.path}",
            params,
            ordinary_headers=ordinary_headers,
        ),
        content=body,
        status_code=int(str(receipt["http_status"])),
        retrieved_at=datetime.fromisoformat(str(receipt["retrieved_at"]).replace("Z", "+00:00")),
        content_type=media,
    )


def _assert_expected_points(data, key: str) -> None:
    by_time = dict(data.select("time", "value").iter_rows())
    for ts, val in _EXPECTED_POINTS[key]:
        assert ts in by_time, (key, ts)
        assert by_time[ts] == pytest.approx(val, abs=1e-6)


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_eve_and_rt_data_products_replay_via_find_pick_fetch(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    slugs = (
        "eve-11255-q-daily-2024",
        "eve-11281-q-daily-1923",
        "eve-11255-stage-noon-2023-01",
        "eve-11283-stage-noon-2023-01",
        "eve-3028-stage-subdaily-2026-11",
        "eve-3028-stage-subdaily-empty",
        "rt-11255-q-daily-2026-11",
        "rt-5393-wt-2026-11",
        "rt-12479-wt-2026-11",
    )
    replay = ReplayTransport(tuple(_envelope_from_capture(retained_evidence_root, slug) for slug in slugs))
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    q24_sel = rr.pick(rr.find(provider="it_arpae", station="11255"), variant="discharge_daily_mean")
    q24 = rr.fetch(q24_sel, start="2024-01-01", end="2024-12-31", cache="bypass", receipts=True)
    assert q24.issues == ()
    assert [o.status for o in q24.outcomes] == [OutcomeStatus.SUCCESS]
    assert q24.data.height == 366
    assert q24.data["series_id"].unique().to_list() == [
        "778ae753369a33171272bc5f203838a04fe35aa751b05d9d2542fd13ddb3132b"
    ]
    assert q24.data["facts_id"].unique().to_list() == [
        "2ab7a4b11a2e5c66b7cffbbd6f3dcf2f32617b94972e9c4190c4ce06a2874e0d"
    ]
    assert q24.data["unit"].unique().to_list() == ["m3/s"]
    assert rr.series(q24)["published_id"].to_list() == ["meteo_opendata_stazioni_annali_portata_media_giornaliera"]
    ann_q24 = rr.annotations(q24, schema="it_arpae.series").row(0, named=True)
    assert ann_q24["validation_status"] == "annali_validated"
    assert ann_q24["dballe_network"] == "idrtl9"
    _assert_expected_points(q24.data, "11255:discharge_daily_mean:2024")

    q23_sel = rr.pick(rr.find(provider="it_arpae", station="11281"), variant="discharge_daily_mean")
    q23 = rr.fetch(q23_sel, start="1923-01-02", end="1923-01-10", cache="bypass")
    assert q23.data.height == 9
    _assert_expected_points(q23.data, "11281:discharge_daily_mean:1923")

    sn_pos_sel = rr.pick(rr.find(provider="it_arpae", station="11255"), variant="stage_daily_noon")
    sn_pos = rr.fetch(sn_pos_sel, start="2023-01-01", end="2023-01-10", cache="bypass")
    assert sn_pos.data.height == 10
    assert sn_pos.data["unit"].unique().to_list() == ["m"]
    _assert_expected_points(sn_pos.data, "11255:stage_daily_noon:2023")

    sn_neg_sel = rr.pick(rr.find(provider="it_arpae", station="11283"), variant="stage_daily_noon")
    sn_neg = rr.fetch(sn_neg_sel, start="2023-01-01", end="2023-01-10", cache="bypass")
    assert sn_neg.data.height == 10
    _assert_expected_points(sn_neg.data, "11283:stage_daily_noon:2023")

    st_sub_sel = rr.pick(rr.find(provider="it_arpae", station="3028"), variant="stage_subdaily_telemetry")
    st_sub = rr.fetch(st_sub_sel, start="2026-11-28", end="2026-11-29T23:59:59.999999", cache="bypass")
    assert st_sub.data.height == 192
    _assert_expected_points(st_sub.data, "3028:stage_subdaily_telemetry:2026")
    st_empty = rr.fetch(st_sub_sel, start="1900-01-01", end="1900-01-02T23:59:59.999999", cache="bypass")
    assert st_empty.data.is_empty()
    assert [o.status for o in st_empty.outcomes] == [OutcomeStatus.EMPTY]

    q_rt_sel = rr.pick(rr.find(provider="it_arpae", station="11255"), variant="discharge_daily_mean_realtime")
    q_rt = rr.fetch(q_rt_sel, start="2026-11-22", end="2026-11-28", cache="bypass", receipts=True)
    assert q_rt.issues == ()
    assert [o.status for o in q_rt.outcomes] == [OutcomeStatus.SUCCESS]
    assert q_rt.data.height == 7
    assert q_rt.data["series_id"].unique().to_list() == [
        "1ae89b5617016f6000d52af440e5e8d3649242f7114f27ca1027f587d16bf982"
    ]
    _assert_expected_points(q_rt.data, "11255:discharge_daily_mean_realtime:2026")

    wt_5393_sel = rr.pick(rr.find(provider="it_arpae", station="5393"), variant="water_temperature_subdaily_realtime")
    wt_5393 = rr.fetch(wt_5393_sel, start="2026-11-22", end="2026-11-28T23:59:59.999999", cache="bypass")
    assert wt_5393.data.height == 336
    assert wt_5393.data["source_unit"].unique().to_list() == ["K"]
    assert wt_5393.data["unit"].unique().to_list() == ["degC"]
    assert rr.annotations(wt_5393, schema="it_arpae.series")["dballe_network"].to_list() == ["simnpr"]
    _assert_expected_points(wt_5393.data, "5393:water_temperature_subdaily_realtime:2026")

    wt_12479_sel = rr.pick(rr.find(provider="it_arpae", station="12479"), variant="water_temperature_subdaily_realtime")
    wt_12479 = rr.fetch(wt_12479_sel, start="2026-11-22", end="2026-11-28T23:59:59.999999", cache="bypass")
    assert wt_12479.data.height == 672
    assert rr.annotations(wt_12479, schema="it_arpae.series")["dballe_network"].to_list() == ["simnbo"]
    _assert_expected_points(wt_12479.data, "12479:water_temperature_subdaily_realtime:2026")


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_portata_istantanea_shares_single_ndjson_fetch_across_networks(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = ReplayTransport((_envelope_from_capture(retained_evidence_root, "portata-istantanea-retrieval"),))
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    sel = rr.pick(
        rr.find(provider="it_arpae", station=["3028", "-/999503,4512860/fidupo"]),
        variant="discharge_subdaily_realtime",
    )
    res = rr.fetch(sel, start="2026-11-20T16:30:00", end="2026-11-30T16:00:00", cache="bypass", receipts=True)
    assert res.issues == ()
    assert res.receipts is not None and len(res.receipts.entries) == 1
    assert res.data.height == 958 + 480

    simnpr = res.data.filter(
        res.data["series_id"] == "0bcfcff200d57451f0eb3f94735aaed302714394f8571518ad4290f318666644"
    )
    fidupo = res.data.filter(
        res.data["series_id"] == "a4aee491845ad2c22e05baae814cb7de806db41deff3c7e39cfb507770620939"
    )
    assert simnpr.height == 958
    assert fidupo.height == 480
    _assert_expected_points(simnpr, "3028:discharge_subdaily_realtime:2026")
    _assert_expected_points(fidupo, "fidupo:discharge_subdaily_realtime:2026")
