"""Recorded public-API replay verification for Germany (Schleswig-Holstein) LfU SH Pegel (``de_sh``)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.observations import ObservationResult
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.plugin import load_all_provider_plugins
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TRANSPORT_POLICY,
    HttpMethod,
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)
from tests._boundary_probes import (
    FIRST_WALL_CLOCK_TIME,
    LAST_WALL_CLOCK_TIME,
    READING_COUNT,
    LiveBoundaryProbe,
    WallClockExpectation,
    run_manifest_boundary_probes,
)

_SCOPE = "maintenance/observations/de_sh/retrieval"
_PROVIDER = ProviderId("de_sh")
_DECLARED = load_all_provider_plugins((_PROVIDER,))

pytestmark = [
    pytest.mark.usefixtures("reuse_packaged_catalogues"),
    pytest.mark.recorded(_SCOPE),
]

# (slug, station_id, measured_rows, unmeasured_slots, earliest_date, latest_date)
_VERIFICATION_COHORT: tuple[tuple[str, str, int, int, datetime, datetime], ...] = (
    ("de-sh-ver-114324-q", "114324", 12_419, 1, datetime(1991, 1, 1), datetime(2024, 12, 31)),
    ("de-sh-ver-114453-q", "114453", 8_426, 1, datetime(2001, 12, 7), datetime(2024, 12, 31)),
    ("de-sh-ver-114532-q", "114532", 7_433, 1, datetime(2003, 9, 26), datetime(2024, 1, 31)),
    ("de-sh-ver-114026-q", "114026", 11_412, 1, datetime(1984, 11, 2), datetime(2024, 1, 31)),
    ("de-sh-ver-114034-q", "114034", 13_448, 1, datetime(1984, 11, 2), datetime(2021, 9, 30)),
    ("de-sh-ver-114153-q", "114153", 12_616, 3, datetime(1984, 11, 2), datetime(2025, 2, 28)),
    ("de-sh-ver-114145-q", "114145", 13_170, 1, datetime(1984, 11, 2), datetime(2020, 11, 22)),
    ("de-sh-ver-114185-q", "114185", 13_847, 2, datetime(1984, 11, 2), datetime(2024, 1, 31)),
    ("de-sh-ver-114348-q", "114348", 10_865, 1, datetime(1994, 11, 2), datetime(2024, 7, 31)),
    ("de-sh-ver-114597-q", "114597", 3_005, 3, datetime(2009, 6, 12), datetime(2017, 10, 31)),
)


def _load_capture(root: Path, subdir: str, slug: str) -> tuple[bytes, dict[str, object]]:
    base = root / _SCOPE / subdir / slug
    body = base.with_suffix(".body").read_bytes()
    receipt = json.loads(base.with_suffix(".receipt.json").read_text(encoding="utf-8"))
    expected_sha = str(receipt.get("sha256") or receipt.get("body_sha256"))
    expected_size = int(str(receipt.get("byte_size") if "byte_size" in receipt else receipt["body_byte_size"]))
    assert hashlib.sha256(body).hexdigest() == expected_sha
    assert len(body) == expected_size
    return body, receipt


def _receipt_url(receipt: dict[str, object]) -> str:
    return str(receipt.get("request_url") or receipt["url"])


def _receipt_status(receipt: dict[str, object]) -> int:
    return int(str(receipt.get("status_code") if "status_code" in receipt else receipt["status"]))


def _receipt_time(receipt: dict[str, object]) -> datetime:
    raw = str(receipt.get("acquired_at") or receipt.get("retrieved_at"))
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(UTC)


def _expected_csv_rows(
    body: bytes,
    *,
    value_scale: float,
    start: datetime,
    end: datetime,
    variant: str | None = None,
) -> list[tuple[datetime, float]]:
    """Independently decode raw LfU SH CSV bytes into expected canonical ``(time, value)`` pairs."""
    out: list[tuple[datetime, float]] = []
    for line in body.decode("iso-8859-1").splitlines()[1:]:
        ts_str, raw_val, _status, vtype = line.split(";")
        if raw_val == "null":
            continue
        if variant is not None and vtype != variant:
            continue
        ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
        if start <= ts <= end:
            out.append((ts, float(raw_val) * value_scale))
    out.sort(key=lambda pair: pair[0])
    return out


def _assert_exact_time_value_parity(frame: pl.DataFrame, expected: list[tuple[datetime, float]]) -> None:
    actual = frame.sort("time")
    assert actual.height == len(expected)
    assert actual["time"].to_list() == [ts for ts, _ in expected]
    assert actual["value"].to_list() == pytest.approx([val for _, val in expected], rel=1e-12, abs=1e-12)


def _envelope_from_capture(root: Path, subdir: str, slug: str) -> RecordingEnvelope:
    body, receipt = _load_capture(root, subdir, slug)
    status = _receipt_status(receipt)
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            _receipt_url(receipt),
            None,
            ordinary_headers={
                "Accept": "text/csv,*/*",
                "User-Agent": TRANSPORT_POLICY.user_agent,
            },
        ),
        content=body,
        status_code=status,
        retrieved_at=_receipt_time(receipt),
        content_type=str(receipt.get("content_type") or "text/csv"),
    )


class _RecordedDeShHttpClient:
    """Offline Transport replaying retained LfU SH HTTP captures and verifying Accept headers."""

    def __init__(self, entries: dict[str, tuple[bytes, int, datetime, str]]) -> None:
        self._entries = entries
        self.requested_urls: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        assert request.headers.get("Accept") == "text/csv,*/*"
        assert not request.params
        self.requested_urls.append(request.url)
        body, status, retrieved_at, content_type = self._entries[request.url]
        resp = TransportResponse(
            content=body,
            status_code=status,
            retrieved_at=retrieved_at,
            content_type=content_type,
            url=request.url,
            request_parameters={},
        )
        if status >= 400:
            raise TransportFailure(
                request,
                TransportFailureReason.HTTP_STATUS,
                attempts=1,
                status_code=status,
                category=TransportFailureCategory.HTTP_STATUS,
                response=resp,
            )
        return resp

    def close(self) -> None:
        return None


def _build_client(root: Path, specs: list[tuple[str, str]]) -> tuple[_RecordedDeShHttpClient, dict[str, bytes]]:
    entries: dict[str, tuple[bytes, int, datetime, str]] = {}
    bodies: dict[str, bytes] = {}
    for subdir, slug in specs:
        body, rcpt = _load_capture(root, subdir, slug)
        status = _receipt_status(rcpt)
        ctype = str(rcpt.get("content_type") or ("text/html; charset=iso-8859-1" if status >= 400 else "text/csv"))
        entries[_receipt_url(rcpt)] = (body, status, _receipt_time(rcpt), ctype)
        bodies[slug] = body
    return _RecordedDeShHttpClient(entries), bodies


def test_recorded_public_manifest_boundary_probes(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Exercise both declared de_sh products end to end via shared manifest boundary probes."""
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    env_q = _envelope_from_capture(retained_evidence_root, "access_web", "de-sh-114069-q-csv")
    env_w = _envelope_from_capture(retained_evidence_root, "access_web", "de-sh-114396-w-csv")

    def _run_abfluss(replay: ReplayTransport) -> pl.DataFrame:
        monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
        sel = rr.find(provider="de_sh", station="114069", quantity="discharge")
        return rr.fetch(sel, start="2020-01-01", end="2020-01-10", cache="bypass").data

    def _run_wasserstand(replay: ReplayTransport) -> pl.DataFrame:
        monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
        sel = rr.find(provider="de_sh", station="114396", quantity="stage")
        return rr.fetch(sel, start="1996-06-01", end="1996-06-05", cache="bypass").data

    probes = (
        LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId("abfluss"),
            recordings=(env_q,),
            assertions={
                READING_COUNT: 10,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("2020-01-01T00:00:00", "unknown"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("2020-01-10T00:00:00", "unknown"),
            },
            run=_run_abfluss,
        ),
        LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId("wasserstand"),
            recordings=(env_w,),
            assertions={
                READING_COUNT: 5,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("1996-06-01T00:00:00", "+01:00"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("1996-06-05T00:00:00", "+01:00"),
            },
            run=_run_wasserstand,
        ),
    )
    results = run_manifest_boundary_probes(_DECLARED, probes)
    assert len(results) == 2


def test_recorded_public_multi_office_products_variants_utc_annotations_and_404_isolation(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    client, bodies = _build_client(
        retained_evidence_root,
        [
            # LKN, Husum
            ("access_web", "de-sh-114069-q-csv"),
            ("series_web", "de-sh-114535-q-csv"),
            # LKN, Kiel
            ("series_web", "de-sh-114105-w-csv"),
            # LKN, Itzehoe
            ("access_web", "de-sh-114396-w-csv"),
            ("series_web", "de-sh-114546-w-csv"),
            # LKN, Flintbek
            ("series_web", "de-sh-114488-w-csv"),
            # Full-name LKN.SH
            ("series_web", "de-sh-110046-w-csv"),
            # Null-Island coordinate station
            ("retrieval_web", "de-sh-114511-w-csv"),
        ],
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    # 1. Abfluss (LKN, Husum 114069): exact (time, value) in m3/s, unknown TZ, to_utc refuses, annotations & cache
    q_sel = rr.find(provider="de_sh", station="114069", quantity="discharge")
    q_res = rr.fetch(q_sel, start="2020-01-01", end="2020-01-10", cache="refresh", receipts=True)
    _assert_exact_time_value_parity(
        q_res.data,
        _expected_csv_rows(
            bodies["de-sh-114069-q-csv"],
            value_scale=1.0,
            start=datetime(2020, 1, 1),
            end=datetime(2020, 1, 10, 23, 59, 59),
            variant="mw",
        ),
    )
    assert q_res.data["unit"].unique().to_list() == ["m3/s"]
    assert q_res.data["time_zone"].unique().to_list() == ["unknown"]
    assert [s.variant for s in q_res.source_series] == ["mw"]
    with pytest.raises(FatalContractError):
        rr.to_utc(q_res)

    q_ann = q_res.to_polars(annotations=["abfluss_status"])
    assert q_ann.height == 10
    assert set(q_ann["abfluss_status"].to_list()).issubset({0, 1})

    restored = rr.from_bundle(rr.to_bundle(q_res))
    pl_testing.assert_frame_equal(restored.data, q_res.data)
    assert restored.source_series == q_res.source_series

    # Persistent cache reuse issues zero additional HTTP requests and preserves slot annotations
    calls_before = len(client.requested_urls)
    q_cached = rr.fetch(q_sel, start="2020-01-01", end="2020-01-10", cache="reuse", receipts=True)
    assert len(client.requested_urls) == calls_before
    pl_testing.assert_frame_equal(q_cached.data, q_res.data)
    pl_testing.assert_frame_equal(q_cached.to_polars(annotations=["abfluss_status"]), q_ann)

    # Genuine 0.0 discharge preserved (retired lake outlet 114535) with exact (time, value) parity
    q0_res = rr.fetch(
        rr.find(provider="de_sh", station="114535", quantity="discharge"),
        start="1984-01-01",
        end="2026-12-31",
        cache="bypass",
    )
    _assert_exact_time_value_parity(
        q0_res.data,
        _expected_csv_rows(
            bodies["de-sh-114535-q-csv"],
            value_scale=1.0,
            start=datetime(1984, 1, 1),
            end=datetime(2026, 12, 31, 23, 59, 59),
            variant="mw",
        ),
    )
    assert 0.0 in q0_res.data["value"].to_list()

    # 2. Wasserstand mixed ew + mw (LKN, Flintbek 114488): exact cm -> m scaling, +01:00, unmeasured "null" slots
    w_flintbek = rr.fetch(
        rr.find(provider="de_sh", station="114488", quantity="stage"),
        start="1994-01-01",
        end="2026-12-31",
        cache="bypass",
    )
    assert {s.variant for s in w_flintbek.source_series} == {"ew", "mw"}
    assert w_flintbek.data["unit"].unique().to_list() == ["m"]
    assert w_flintbek.data["time_zone"].unique().to_list() == ["+01:00"]
    w_ann_cat = rr.annotations(w_flintbek)
    assert w_ann_cat["schema"].to_list() == ["de_sh.wasserstand_observations"]
    assert w_ann_cat["unmeasured_count"].to_list() == [1_548]

    mw_picked = rr.pick(w_flintbek, variant="mw")
    assert isinstance(mw_picked, ObservationResult)
    _assert_exact_time_value_parity(
        mw_picked.data,
        _expected_csv_rows(
            bodies["de-sh-114488-w-csv"],
            value_scale=0.01,
            start=datetime(1994, 1, 1),
            end=datetime(2026, 12, 31, 23, 59, 59),
            variant="mw",
        ),
    )
    ew_picked = rr.pick(w_flintbek, variant="ew")
    assert isinstance(ew_picked, ObservationResult)
    _assert_exact_time_value_parity(
        ew_picked.data,
        _expected_csv_rows(
            bodies["de-sh-114488-w-csv"],
            value_scale=0.01,
            start=datetime(1994, 1, 1),
            end=datetime(2026, 12, 31, 23, 59, 59),
            variant="ew",
        ),
    )

    # 3. Multi-station stage via fetch_by_provider: LKN, Kiel (114105) & high-datum LKN, Itzehoe (114396 ~26.75 m)
    w_sel_multi = rr.pick(rr.find(provider="de_sh", quantity="stage"), station=("114105", "114396"))
    assert isinstance(w_sel_multi, discovery._Selection)
    by_prov = rr.fetch_by_provider(w_sel_multi, start="1996-06-01", end="1996-06-05", cache="bypass")
    assert list(by_prov) == ["de_sh"]
    multi_res = by_prov["de_sh"]

    w_114105 = multi_res.data.filter(pl.col("station_id") == "114105")
    _assert_exact_time_value_parity(
        w_114105,
        _expected_csv_rows(
            bodies["de-sh-114105-w-csv"],
            value_scale=0.01,
            start=datetime(1996, 6, 1),
            end=datetime(1996, 6, 5, 23, 59, 59),
            variant="mw",
        ),
    )
    assert any(o.station_id == "114105" and o.status is OutcomeStatus.SUCCESS for o in multi_res.outcomes)

    w_114396 = multi_res.data.filter(pl.col("station_id") == "114396")
    _assert_exact_time_value_parity(
        w_114396,
        _expected_csv_rows(
            bodies["de-sh-114396-w-csv"],
            value_scale=0.01,
            start=datetime(1996, 6, 1),
            end=datetime(1996, 6, 5, 23, 59, 59),
            variant="mw",
        ),
    )
    assert w_114396.sort("time")["value"][0] == pytest.approx(26.75)

    w_utc = rr.to_utc(multi_res)
    assert w_utc.data["time_zone"].unique().to_list() == ["+00:00"]

    # 4. Estuarine tidal thw + tlw (full-name LKN.SH 110046 & LKN, Itzehoe 114546 with March 02:05 MEZ)
    w_114546 = rr.fetch(
        rr.find(provider="de_sh", station="114546", quantity="stage"),
        start="2020-03-28",
        end="2020-03-30",
        cache="bypass",
    )
    assert {s.variant for s in w_114546.source_series} == {"thw", "tlw"}
    _assert_exact_time_value_parity(
        w_114546.data,
        _expected_csv_rows(
            bodies["de-sh-114546-w-csv"],
            value_scale=0.01,
            start=datetime(2020, 3, 28),
            end=datetime(2020, 3, 30, 23, 59, 59),
        ),
    )
    assert datetime(2020, 3, 29, 2, 5) in w_114546.data["time"].to_list()
    w_114546_utc = rr.to_utc(w_114546)
    assert datetime(2020, 3, 29, 1, 5) in w_114546_utc.data["time"].to_list()

    w_110046 = rr.fetch(
        rr.find(provider="de_sh", station="110046", quantity="stage"),
        start="1984-01-01",
        end="2026-12-31",
        cache="bypass",
    )
    assert {s.variant for s in w_110046.source_series} == {"thw", "tlw"}
    _assert_exact_time_value_parity(
        w_110046.data,
        _expected_csv_rows(
            bodies["de-sh-110046-w-csv"],
            value_scale=0.01,
            start=datetime(1984, 1, 1),
            end=datetime(2026, 12, 31, 23, 59, 59),
        ),
    )

    # 5. Null-Island station 114511 parses cleanly as ew stage with exact cm -> m scaling
    w_114511 = rr.fetch(
        rr.find(provider="de_sh", station="114511", quantity="stage"),
        start="2000-01-01",
        end="2001-12-31",
        cache="bypass",
    )
    assert [s.variant for s in w_114511.source_series] == ["ew"]
    _assert_exact_time_value_parity(
        w_114511.data,
        _expected_csv_rows(
            bodies["de-sh-114511-w-csv"],
            value_scale=0.01,
            start=datetime(2000, 1, 1),
            end=datetime(2001, 12, 31, 23, 59, 59),
            variant="ew",
        ),
    )

    # 6. HTTP 404 HTML failure isolation through rr.fetch: real retained 272 B Apache 404 HTML on a
    #    sibling discharge station stays FAILED (source.http_not_found) without leaking offline placeholder.
    body_404, rcpt_404 = _load_capture(retained_evidence_root, "retrieval_web", "de-sh-114551-q-404")
    assert _receipt_status(rcpt_404) == 404
    assert len(body_404) == 272
    client._entries["https://hsi-sh.de/pegel/download/114200_q_messwerte.csv"] = (
        body_404,
        404,
        _receipt_time(rcpt_404),
        "text/html; charset=iso-8859-1",
    )
    sel_404 = rr.pick(rr.find(provider="de_sh", quantity="discharge"), station=("114069", "114200"))
    assert isinstance(sel_404, discovery._Selection)
    res_404 = rr.fetch(sel_404, start="2020-01-01", end="2020-01-02", cache="bypass", on_issue="ignore")
    assert res_404.data["station_id"].unique().to_list() == ["114069"]
    assert res_404.data.height == 2
    outcomes_114200 = [o for o in res_404.outcomes if o.station_id == "114200"]
    assert len(outcomes_114200) == 1
    assert outcomes_114200[0].status is OutcomeStatus.FAILED
    assert any(i.code == "source.http_not_found" for i in res_404.issues)
    assert all(s.identity.published_id is not None for s in res_404.source_series)


def test_recorded_public_step6_estreams_cohort_and_1984_historical_reach(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    client, bodies = _build_client(
        retained_evidence_root,
        [("verification_web", slug) for slug, *_rest in _VERIFICATION_COHORT],
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    # 1. Replay all 10 Step 6 E-STREAMS cohort captures via public rr.fetch with exact (time, value) parity
    for (
        slug,
        station_id,
        expected_rows,
        expected_unmeasured,
        expected_earliest,
        expected_latest,
    ) in _VERIFICATION_COHORT:
        sel = rr.find(provider="de_sh", station=station_id, quantity="discharge")
        res = rr.fetch(sel, start="1984-01-01", end="2026-12-31", cache="bypass")
        expected_pairs = _expected_csv_rows(
            bodies[slug],
            value_scale=1.0,
            start=datetime(1984, 1, 1),
            end=datetime(2026, 12, 31, 23, 59, 59),
            variant="mw",
        )
        assert len(expected_pairs) == expected_rows
        _assert_exact_time_value_parity(res.data, expected_pairs)
        assert res.data["unit"].unique().to_list() == ["m3/s"]
        assert res.data["time_zone"].unique().to_list() == ["unknown"]
        assert [s.variant for s in res.source_series] == ["mw"]
        assert expected_pairs[0][0] == expected_earliest
        assert expected_pairs[-1][0] == expected_latest
        ann_cat = rr.annotations(res)
        assert ann_cat["schema"].to_list() == ["de_sh.abfluss_observations"]
        assert ann_cat["unmeasured_count"].to_list() == [expected_unmeasured]

    # 2. Explicit 1984-11-01..1984-12-31 historical reach probe on 114026 (Esperstoftfeld)
    reach_sel = rr.find(provider="de_sh", station="114026", quantity="discharge")
    reach_res = rr.fetch(reach_sel, start="1984-11-01", end="1984-12-31", cache="bypass")
    reach_sorted = reach_res.data.sort("time")
    assert reach_sorted.height == 60
    assert reach_sorted["time"][0] == datetime(1984, 11, 2)
    assert reach_sorted["value"][0] == pytest.approx(1.486)
    assert reach_sorted["time"][-1] == datetime(1984, 12, 31)
    assert reach_sorted["value"][-1] == pytest.approx(2.014)
