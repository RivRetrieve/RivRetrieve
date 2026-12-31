"""Public replay of retained Germany (Baden-Württemberg) LUBW UDO 4.0 (`de_bw`) captures via find/pick/fetch."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.discovery import _Selection
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    HttpMethod,
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

_SCOPE = "maintenance/observations/de_bw/retrieval"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _select_products(station: str, *products: str) -> _Selection:
    selected = rr.find(provider="de_bw", station=station)
    series_ids = rr.as_frame(selected).filter(pl.col("product_id").is_in(products))["series_id"].to_list()
    assert len(series_ids) == len(products)
    picked = rr.pick(selected, series_id=series_ids)
    assert isinstance(picked, _Selection)
    return picked


def _load_capture(root: Path, group: str, slug: str) -> tuple[bytes, dict[str, object]]:
    base = root / _SCOPE / group / slug
    body = base.with_suffix(".body").read_bytes()
    receipt = json.loads(base.with_suffix(".receipt.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(body).hexdigest() == receipt["sha256"]
    assert len(body) == int(receipt["byte_size"])
    return body, receipt


def _receipt_url(receipt: dict[str, object]) -> str:
    url = receipt.get("url")
    if isinstance(url, str) and url:
        return url
    return str(receipt["request_url"])


def _receipt_timestamp(receipt: dict[str, object]) -> datetime:
    raw = str(receipt.get("acquired_at") or receipt.get("retrieved_at") or receipt.get("acquired_at_utc"))
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(UTC)


def _request_key(url: str, params: dict[str, str]) -> tuple[str, tuple[tuple[str, str], ...]]:
    return (url, tuple(sorted(params.items())))


def _receipt_key(receipt: dict[str, object]) -> tuple[str, tuple[tuple[str, str], ...]]:
    parts = urlsplit(_receipt_url(receipt))
    base_url = f"{parts.scheme}://{parts.netloc}{parts.path}"
    params = {k: vals[0] for k, vals in parse_qs(parts.query, keep_blank_values=True).items()}
    return _request_key(base_url, params)


def _decode_udo_slice(
    body: bytes,
    *,
    scale: float,
    start: datetime,
    end: datetime,
) -> list[tuple[datetime, float | None]]:
    """Independently decode retained UDO 4.0 JSON rows inside [start, end]."""
    payload = json.loads(body)
    assert isinstance(payload, dict)
    raw_rows = payload["values"]
    assert isinstance(raw_rows, list)
    decoded: list[tuple[datetime, float | None]] = []
    for row in raw_rows:
        ts = datetime.strptime(str(row[1]), "%d.%m.%Y %H:%M")
        if start <= ts <= end:
            raw_num = float(str(row[2]).replace(" ", "").replace("\t", "").replace(",", "."))
            val = None if raw_num == -999.0 else raw_num * scale
            decoded.append((ts, val))
    decoded.sort(key=lambda item: item[0])
    return decoded


def _assert_matches_capture(
    data: pl.DataFrame,
    *,
    product_id: str,
    body: bytes,
    scale: float,
    start: datetime,
    end: datetime,
    expected_unit: str,
    expected_source_unit: str,
    station_id: str | None = None,
) -> pl.DataFrame:
    """Assert exact timestamp, canonical value, null-position, and unit parity against raw UDO JSON."""
    expected = _decode_udo_slice(body, scale=scale, start=start, end=end)
    sub = data.filter(pl.col("product_id") == product_id)
    if station_id is not None:
        sub = sub.filter(pl.col("station_id") == station_id)
    sub = sub.sort("time")
    assert sub.height == len(expected)
    assert sub["unit"].unique().to_list() == [expected_unit]
    assert sub["source_unit"].unique().to_list() == [expected_source_unit]
    assert sub["time"].to_list() == [ts for ts, _ in expected]

    actual_vals = sub["value"].to_list()
    expected_vals = [val for _, val in expected]
    assert [v is None for v in actual_vals] == [v is None for v in expected_vals]
    actual_non_null = [float(v) for v in actual_vals if v is not None]
    expected_non_null = [float(v) for v in expected_vals if v is not None]
    assert actual_non_null == pytest.approx(expected_non_null, rel=0.0, abs=1e-12)
    return sub


class _ExactCaptureTransport:
    """Replay genuine retained LUBW UDO captures matched strictly on method, URL, params, and Accept header."""

    def __init__(
        self, captures: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[bytes, dict[str, object]]]
    ) -> None:
        self._captures = captures
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        assert request.method is HttpMethod.GET
        assert dict(request.headers) == {"Accept": "application/json"}
        params = {str(k): str(v) for k, v in (request.params or {}).items()}
        key = _request_key(request.url, params)
        assert key in self._captures, f"unexpected UDO request: {key!r}"
        body, receipt = self._captures[key]
        status_code = int(str(receipt["status_code"]))
        content_type = str(receipt.get("content_type") or "application/json;charset=UTF-8")
        response = TransportResponse(
            status_code=status_code,
            content=body,
            content_type=content_type,
            url=request.url,
            request_parameters=params,
            retrieved_at=_receipt_timestamp(receipt),
        )
        if status_code >= 400:
            raise TransportFailure(
                request,
                TransportFailureReason.HTTP_STATUS,
                1,
                status_code=status_code,
                category=TransportFailureCategory.HTTP_STATUS,
                response=response,
            )
        return response

    def close(self) -> None:
        return None


class _ForbidSendTransport:
    def send(self, request: TransportRequest) -> TransportResponse:
        raise AssertionError(f"cache reuse must not send HTTP requests: {request.url} params={request.params!r}")

    def close(self) -> None:
        return None


def _build_capture_map(
    root: Path,
    specs: tuple[tuple[str, str], ...],
) -> dict[tuple[str, tuple[tuple[str, str], ...]], tuple[bytes, dict[str, object]]]:
    captures: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[bytes, dict[str, object]]] = {}
    for group, slug in specs:
        body, receipt = _load_capture(root, group, slug)
        key = _receipt_key(receipt)
        assert key not in captures, f"duplicate capture key {key!r}"
        captures[key] = (body, receipt)
    return captures


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_all_4_products_1922_depth_and_cache_reuse(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    specs = (
        ("daily_discharge", "access_web", "de-bw-export-tagesmittelwert-105-q", 1.0, "m3/s", "m³/s"),
        ("daily_stage", "access_web", "de-bw-export-tagesmittelwert-105-w", 0.01, "m", "cm"),
        ("15min_discharge", "access_web", "de-bw-export-tagesaktuelle-105-q", 1.0, "m3/s", "m³/s"),
        ("15min_stage", "access_web", "de-bw-export-tagesaktuelle-105-w", 0.01, "m", "cm"),
    )
    bodies = {prod: _load_capture(retained_evidence_root, grp, slug)[0] for prod, grp, slug, *_ in specs}
    transport = _ExactCaptureTransport(
        _build_capture_map(retained_evidence_root, tuple((grp, slug) for _, grp, slug, *_ in specs))
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    sel = rr.find(provider="de_bw", station="105")
    meta = rr.metadata(sel)
    assert meta["station_name"].to_list() == ["Kirchen-Hausen"]
    assert meta["water_body_name"].to_list() == ["Donau"]
    cat_df = rr.series(sel)
    assert cat_df.height == 4

    # 1. Fetch across all 4 products including 2026-12-20..2026-12-30 (daily + rolling 5-day 15-min)
    win_start = datetime(2026, 12, 20, 0, 0)
    win_end = datetime(2026, 12, 30, 23, 59, 59, 999999)
    res = rr.fetch(sel, start="2026-12-20", end="2026-12-30", cache="reuse", receipts=True)
    assert len(transport.requests) == 4
    assert res.receipts is not None and len(res.receipts.entries) == 4
    assert all(i.severity == "info" for i in res.issues)
    assert "provenance.license_not_established" in [i.code for i in res.issues]

    # Exact series_id / facts_id identity parity between catalogue and observations.
    res_series = res.data.select("product_id", "series_id", "facts_id").unique().sort("product_id")
    expected_series = cat_df.select("product_id", "series_id", "facts_id").sort("product_id")
    assert_frame_equal(res_series, expected_series)

    for prod, _, _, scale, unit, src_unit in specs:
        sub = _assert_matches_capture(
            res.data,
            product_id=prod,
            body=bodies[prod],
            scale=scale,
            start=win_start,
            end=win_end,
            expected_unit=unit,
            expected_source_unit=src_unit,
        )
        if prod.startswith("daily_"):
            assert sub.height == 11
        else:
            assert sub.height == 429
            # Rolling 5-day 15-min queries before 2026-12-26 emit UNRESOLVED alongside SUCCESS.
            prod_statuses = [o.status for o in res.outcomes if o.product_id == prod]
            assert OutcomeStatus.SUCCESS in prod_statuses
            assert OutcomeStatus.UNRESOLVED in prod_statuses

    assert res.data["time_zone"].unique().to_list() == ["unknown"]
    with pytest.raises(FatalContractError):
        rr.to_utc(res)

    # 2. Historical-only daily cache reuse (2026-12-20..2026-12-27 <= stable_end) -> 0 HTTP requests.
    monkeypatch.setattr(discovery, "HttpClient", _ForbidSendTransport)
    sel_daily = _select_products("105", "daily_discharge", "daily_stage")
    hist_start = datetime(2026, 12, 20, 0, 0)
    hist_end = datetime(2026, 12, 27, 23, 59, 59, 999999)
    reused = rr.fetch(sel_daily, start="2026-12-20", end="2026-12-27", cache="reuse")
    assert [(i.severity, i.code) for i in reused.issues] == [("info", "provenance.license_not_established")]
    assert [o.status for o in reused.outcomes] == [OutcomeStatus.SUCCESS, OutcomeStatus.SUCCESS]
    expected_hist = res.data.filter(
        pl.col("product_id").is_in(["daily_discharge", "daily_stage"])
        & (pl.col("time") >= hist_start)
        & (pl.col("time") <= hist_end)
    )
    assert_frame_equal(reused.data.sort(["product_id", "time"]), expected_hist.sort(["product_id", "time"]))

    # 3. Century-scale historical depth (1922-11-01..1922-12-31): fetches cleanly and caches for repeat reuse.
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)
    sel_105_q = _select_products("105", "daily_discharge")
    res_1922 = rr.fetch(sel_105_q, start="1922-11-01", end="1922-12-31", cache="reuse")
    assert [o.status for o in res_1922.outcomes] == [OutcomeStatus.SUCCESS]
    sub_1922 = _assert_matches_capture(
        res_1922.data,
        product_id="daily_discharge",
        body=bodies["daily_discharge"],
        scale=1.0,
        start=datetime(1922, 11, 1),
        end=datetime(1922, 12, 31, 23, 59, 59, 999999),
        expected_unit="m3/s",
        expected_source_unit="m³/s",
    )
    assert sub_1922.height == 61
    assert sub_1922["time"][0] == datetime(1922, 11, 1, 0, 0)
    assert sub_1922["value"][0] == pytest.approx(12.2)

    monkeypatch.setattr(discovery, "HttpClient", _ForbidSendTransport)
    res_1922_cached = rr.fetch(sel_105_q, start="1922-11-01", end="1922-12-31", cache="reuse")
    assert_frame_equal(res_1922_cached.data.sort("time"), res_1922.data.sort("time"))


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_edge_cases_negatives_sentinels_ge1000_add_and_empty_non_caching(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    specs = (
        ("series_web", "de-bw-series-daily-1137-w"),
        ("series_web", "de-bw-series-15min-1137-w"),
        ("series_web", "de-bw-series-daily-76170-q"),
        ("series_web", "de-bw-series-daily-3329-q"),
        ("series_web", "de-bw-series-daily-76191-q"),
        ("access_web", "de-bw-export-tagesmittelwert-76167-q"),
        ("access_web", "de-bw-export-tagesmittelwert-76167-w-empty"),
        ("access_web", "de-bw-export-tagesaktuelle-76167-q-empty"),
    )
    bodies = {slug: _load_capture(retained_evidence_root, grp, slug)[0] for grp, slug in specs}
    transport = _ExactCaptureTransport(_build_capture_map(retained_evidence_root, specs))
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    # 1. Station 1137 (Lontal / Lone): valid negative daily & 15-min stages (cm -> m) + "- 0,..." strings.
    res_1137 = rr.fetch(
        _select_products("1137", "daily_stage", "15min_stage"),
        start="1977-01-01",
        end="2026-12-30",
        cache="reuse",
    )
    dw_1137 = _assert_matches_capture(
        res_1137.data,
        product_id="daily_stage",
        body=bodies["de-bw-series-daily-1137-w"],
        scale=0.01,
        start=datetime(1977, 1, 1),
        end=datetime(2026, 12, 30, 23, 59, 59, 999999),
        expected_unit="m",
        expected_source_unit="cm",
    )
    assert dw_1137.height == 17_988
    assert dw_1137.filter(pl.col("value") < 0.0).height == 638
    assert dw_1137["value"].min() == pytest.approx(-0.272)

    w15_1137 = _assert_matches_capture(
        res_1137.data,
        product_id="15min_stage",
        body=bodies["de-bw-series-15min-1137-w"],
        scale=0.01,
        start=datetime(2026, 12, 26),
        end=datetime(2026, 12, 30, 23, 59, 59, 999999),
        expected_unit="m",
        expected_source_unit="cm",
    )
    assert w15_1137.height == 445
    assert w15_1137.filter(pl.col("value") < 0.0).height == 333
    assert w15_1137["value"].min() == pytest.approx(-0.136)

    # 2. Station 76170 (Calmbach-Mitte / Große Enz): "-999" sentinels -> None alongside valid negative Q.
    res_76170 = rr.fetch(
        _select_products("76170", "daily_discharge"),
        start="2001-01-01",
        end="2026-12-30",
        cache="reuse",
    )
    dq_76170 = _assert_matches_capture(
        res_76170.data,
        product_id="daily_discharge",
        body=bodies["de-bw-series-daily-76170-q"],
        scale=1.0,
        start=datetime(2001, 1, 1),
        end=datetime(2026, 12, 30, 23, 59, 59, 999999),
        expected_unit="m3/s",
        expected_source_unit="m³/s",
    )
    assert dq_76170.height == 9_326
    assert dq_76170["value"].null_count() == 3
    assert dq_76170.filter(pl.col("value") < 0.0).height == 33
    assert dq_76170["value"].min() == pytest.approx(-171.0)

    # 3. Stations 3329 (Konstanz) & 76191 (Hauenstein): >= 1,000 m³/s without thousands dots + "-999" nulls.
    for sid, slug, exp_rows, exp_nulls, exp_ge1000 in (
        ("3329", "de-bw-series-daily-3329-q", 15_400, 1, 25),
        ("76191", "de-bw-series-daily-76191-q", 8_095, 10, 2_740),
    ):
        res_rhine = rr.fetch(
            _select_products(sid, "daily_discharge"),
            start="1984-01-01",
            end="2026-12-30",
            cache="reuse",
        )
        dq_rhine = _assert_matches_capture(
            res_rhine.data,
            product_id="daily_discharge",
            body=bodies[slug],
            scale=1.0,
            start=datetime(1984, 1, 1),
            end=datetime(2026, 12, 30, 23, 59, 59, 999999),
            expected_unit="m3/s",
            expected_source_unit="m³/s",
        )
        assert dq_rhine.height == exp_rows
        assert dq_rhine["value"].null_count() == exp_nulls
        assert dq_rhine.filter(pl.col("value") >= 1000.0).height == exp_ge1000

    # 4. Station 76167 (Bleibach-WKA (Add.)): verbatim "(Add.)" name + empty HTTP 200 values:[] stays UNRESOLVED.
    sel_76167_meta = rr.find(provider="de_bw", station="76167")
    assert rr.metadata(sel_76167_meta)["station_name"].to_list() == ["Bleibach-WKA (Add.)"]

    res_76167_q = rr.fetch(
        _select_products("76167", "daily_discharge"),
        start="2023-03-17",
        end="2023-03-27",
        cache="reuse",
    )
    dq_76167 = _assert_matches_capture(
        res_76167_q.data,
        product_id="daily_discharge",
        body=bodies["de-bw-export-tagesmittelwert-76167-q"],
        scale=1.0,
        start=datetime(2023, 3, 17),
        end=datetime(2023, 3, 27, 23, 59, 59, 999999),
        expected_unit="m3/s",
        expected_source_unit="m³/s",
    )
    assert dq_76167.height == 11

    sel_76167_empty = _select_products("76167", "daily_stage", "15min_discharge")
    transport.requests.clear()
    empty_1 = rr.fetch(sel_76167_empty, start="2026-12-20", end="2026-12-27", cache="reuse")
    assert len(transport.requests) == 2
    assert empty_1.data.is_empty()
    assert [o.status for o in empty_1.outcomes] == [OutcomeStatus.UNRESOLVED, OutcomeStatus.UNRESOLVED]

    # Empty HTTP 200 values:[] must NOT cache as EMPTY; second cache="reuse" re-queries both products.
    empty_2 = rr.fetch(sel_76167_empty, start="2026-12-20", end="2026-12-27", cache="reuse")
    assert len(transport.requests) == 4
    assert empty_2.data.is_empty()
    assert [o.status for o in empty_2.outcomes] == [OutcomeStatus.UNRESOLVED, OutcomeStatus.UNRESOLVED]


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_step6_verification_captures_and_cache_reuse(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    specs = (
        ("311", "verification_web", "de-bw-ver-daily-311-q", 11_384, 4_834, datetime(1995, 11, 1)),
        ("1122", "verification_web", "de-bw-ver-daily-1122-q", 17_381, 0, datetime(1979, 6, 1)),
        ("45213", "verification_web", "de-bw-ver-daily-45213-q", 12_845, 0, datetime(1991, 11, 1)),
        ("105", "verification_web", "de-bw-ver-daily-105-q", 38_047, 1_407, datetime(1922, 11, 1)),
    )
    bodies = {sid: _load_capture(retained_evidence_root, grp, slug)[0] for sid, grp, slug, *_ in specs}
    transport = _ExactCaptureTransport(
        _build_capture_map(retained_evidence_root, tuple((grp, slug) for _, grp, slug, *_ in specs))
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    sel = rr.find(provider="de_bw", station=["311", "1122", "45213", "105"], quantity="discharge", frequency="P1D")
    res = rr.fetch(sel, start="1922-11-01", end="2026-12-31", cache="reuse")
    assert len(transport.requests) == 4
    assert all(i.severity == "info" for i in res.issues)
    assert res.data["time_zone"].unique().to_list() == ["unknown"]

    for sid, _, _, exp_rows, exp_nulls, exp_earliest in specs:
        sub = _assert_matches_capture(
            res.data,
            product_id="daily_discharge",
            body=bodies[sid],
            scale=1.0,
            start=datetime(1922, 11, 1),
            end=datetime(2026, 12, 31, 23, 59, 59, 999999),
            expected_unit="m3/s",
            expected_source_unit="m³/s",
            station_id=sid,
        )
        assert sub.height == exp_rows
        assert sub["value"].null_count() == exp_nulls
        assert sub.filter(pl.col("value").is_not_null())["time"][0] == exp_earliest

    # Historical 2013-2022 comparison slice across all 4 gauges hits cache with 0 outbound HTTP calls.
    monkeypatch.setattr(discovery, "HttpClient", _ForbidSendTransport)
    reused = rr.fetch(sel, start="2013-01-01", end="2022-12-31", cache="reuse")
    expected_2013_2022 = res.data.filter(
        (pl.col("time") >= datetime(2013, 1, 1)) & (pl.col("time") <= datetime(2022, 12, 31, 23, 59, 59, 999999))
    )
    assert_frame_equal(reused.data.sort(["station_id", "time"]), expected_2013_2022.sort(["station_id", "time"]))
