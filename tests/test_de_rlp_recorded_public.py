"""Public replay of retained Germany (Rhineland-Palatinate) LfU RLP (`de_rlp`) captures via find/pick/fetch."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.discovery import _Selection
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import OutcomeStatus, SeriesWindow
from rivretrieve._internal.transport import (
    HttpMethod,
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

_SCOPE = "maintenance/observations/de_rlp/retrieval"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _select_products(station: str, *products: str) -> _Selection:
    selected = rr.find(provider="de_rlp", station=station)
    series_ids = rr.as_frame(selected).filter(pl.col("product_id").is_in(products))["series_id"].to_list()
    assert len(series_ids) == len(products)
    picked = rr.pick(selected, series_id=series_ids)
    assert isinstance(picked, _Selection)
    return picked


def _load_capture(root: Path, group: str, slug: str) -> tuple[bytes, dict[str, object]]:
    base = root / _SCOPE / group / slug
    body = base.with_suffix(".body").read_bytes()
    receipt = json.loads(base.with_suffix(".receipt.json").read_text("utf-8"))
    assert hashlib.sha256(body).hexdigest() == receipt["sha256"]
    assert len(body) == int(receipt["byte_size"])
    return body, receipt


def _receipt_url(receipt: dict[str, object]) -> str:
    return str(receipt.get("request_url") or receipt["url"])


def _decode_json_slice(
    body: bytes,
    *,
    scale: float,
    start: datetime,
    end: datetime,
) -> list[tuple[datetime, float | None]]:
    """Independently decode retained REST v01 JSON rows inside [start, end]."""
    raw_rows = json.loads(body)
    assert isinstance(raw_rows, list)
    decoded: list[tuple[datetime, float | None]] = []
    for row in raw_rows:
        ts = datetime.strptime(str(row["Timestamp"]), "%Y-%m-%d %H:%M:%S")
        if start <= ts <= end:
            raw_val = row["Value"]
            decoded.append((ts, None if raw_val is None else float(raw_val) * scale))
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
) -> pl.DataFrame:
    """Assert exact timestamp, value, null-position, and unit parity against raw JSON."""
    expected = _decode_json_slice(body, scale=scale, start=start, end=end)
    sub = data.filter(pl.col("product_id") == product_id).sort("time")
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
    """Replay genuine retained captures matched strictly on method, URL, headers, and empty params."""

    def __init__(self, captures: dict[str, tuple[bytes, dict[str, object]]]) -> None:
        self._captures = captures
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        assert request.method is HttpMethod.GET
        assert request.params is None
        assert dict(request.headers) == {"Accept": "application/json"}
        assert request.url in self._captures, f"unexpected URL requested: {request.url}"
        body, receipt = self._captures[request.url]
        assert _receipt_url(receipt) == request.url
        status_code = int(str(receipt["status_code"]))
        retrieved_at = datetime.fromisoformat(str(receipt["acquired_at"]).replace("Z", "+00:00")).astimezone(UTC)
        response = TransportResponse(
            status_code=status_code,
            content=body,
            content_type=str(receipt["content_type"]),
            url=request.url,
            request_parameters={},
            retrieved_at=retrieved_at,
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
        raise AssertionError(f"cache reuse must not send HTTP requests: {request.url}")

    def close(self) -> None:
        return None


def _build_capture_map(root: Path, specs: tuple[tuple[str, str], ...]) -> dict[str, tuple[bytes, dict[str, object]]]:
    captures: dict[str, tuple[bytes, dict[str, object]]] = {}
    for group, slug in specs:
        body, receipt = _load_capture(root, group, slug)
        captures[_receipt_url(receipt)] = (body, receipt)
    return captures


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_all_4_products_identities_rolling_bounds_and_cache_reuse(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    specs = (
        ("PTM_Q", "retrieval_web", "de-rlp-ret-ptm-q-2718040300", 1.0, "m3/s", "m³/s"),
        ("PTM_W", "retrieval_web", "de-rlp-ret-ptm-w-2718040300", 0.01, "m", "cm"),
        ("P15_Q", "retrieval_web", "de-rlp-ret-p15-q-2718040300", 1.0, "m3/s", "m³/s"),
        ("P15_W", "retrieval_web", "de-rlp-ret-p15-w-2718040300", 0.01, "m", "cm"),
    )
    bodies = {prod: _load_capture(retained_evidence_root, grp, slug)[0] for prod, grp, slug, *_ in specs}
    transport = _ExactCaptureTransport(
        _build_capture_map(retained_evidence_root, tuple((grp, slug) for _, grp, slug, *_ in specs))
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    sel = rr.find(provider="de_rlp", station="2718040300")
    cat_df = rr.series(sel)
    assert cat_df.height == 4

    # Wide query spanning before rolling retention and past latest reading verifies pre-gap and post-gap UNRESOLVED.
    wide_start = datetime(2024, 1, 1)
    wide_end = datetime(2026, 12, 25, 23, 59, 59, 999999)
    wide = rr.fetch(sel, start="2024-01-01", end="2026-12-25", cache="reuse", receipts=True)
    assert len(transport.requests) == 4
    assert wide.receipts is not None and len(wide.receipts.entries) == 4
    assert all(i.severity == "info" for i in wide.issues)
    assert "provenance.citation_not_established" in [i.code for i in wide.issues]

    # Exact identity parity between catalogue and fetched observations across all 4 products.
    res_series = wide.data.select("product_id", "series_id", "facts_id").unique().sort("product_id")
    expected_series = cat_df.select("product_id", "series_id", "facts_id").sort("product_id")
    assert_frame_equal(res_series, expected_series)

    # Independently verify every timestamp, canonical value (including cm -> m), null slot, and unit against raw JSON.
    for prod, _, _, scale, unit, src_unit in specs:
        sub = _assert_matches_capture(
            wide.data,
            product_id=prod,
            body=bodies[prod],
            scale=scale,
            start=wide_start,
            end=wide_end,
            expected_unit=unit,
            expected_source_unit=src_unit,
        )
        expected_rows = 729 if prod.startswith("PTM_") else 8736
        expected_nulls = 0 if prod.startswith("PTM_") else 2
        assert sub.height == expected_rows
        assert sub["value"].null_count() == expected_nulls

        prod_outcomes = [o for o in wide.outcomes if o.product_id == prod]
        assert [o.status for o in prod_outcomes] == [
            OutcomeStatus.SUCCESS,
            OutcomeStatus.UNRESOLVED,
            OutcomeStatus.UNRESOLVED,
        ]
        if prod.startswith("PTM_"):
            assert prod_outcomes[0].window == SeriesWindow(
                start=datetime(2024, 12, 20, 0, 0, 0),
                end=datetime(2026, 12, 18, 23, 59, 59, 999999),
            )
            assert prod_outcomes[1].window == SeriesWindow(
                start=wide_start,
                end=datetime(2024, 12, 19, 23, 59, 59, 999999),
            )
            assert prod_outcomes[2].window == SeriesWindow(
                start=datetime(2026, 12, 19, 0, 0, 0),
                end=wide_end,
            )
        else:
            min_ts = sub["time"].min()
            max_ts = sub["time"].max()
            assert isinstance(min_ts, datetime) and isinstance(max_ts, datetime)
            assert prod_outcomes[0].window == SeriesWindow(start=min_ts, end=max_ts)
            assert prod_outcomes[1].window == SeriesWindow(start=wide_start, end=min_ts - timedelta(microseconds=1))
            assert prod_outcomes[2].window == SeriesWindow(start=max_ts + timedelta(microseconds=1), end=wide_end)

    assert wide.data["time_zone"].unique().to_list() == ["unknown"]
    with pytest.raises(FatalContractError):
        rr.to_utc(wide)

    # Repeat query strictly inside already-covered bounds hits cache with 0 outbound HTTP calls.
    monkeypatch.setattr(discovery, "HttpClient", _ForbidSendTransport)
    reuse_start = datetime(2026, 10, 1)
    reuse_end = datetime(2026, 12, 15, 23, 59, 59, 999999)
    reused = rr.fetch(sel, start="2026-10-01", end="2026-12-15", cache="reuse")
    assert [(i.severity, i.code) for i in reused.issues] == [("info", "provenance.citation_not_established")]
    assert [o.status for o in reused.outcomes] == [OutcomeStatus.SUCCESS] * 4
    expected_slice = wide.data.filter((pl.col("time") >= reuse_start) & (pl.col("time") <= reuse_end))
    assert_frame_equal(reused.data, expected_slice)
    for prod, _, _, scale, unit, src_unit in specs:
        _assert_matches_capture(
            reused.data,
            product_id=prod,
            body=bodies[prod],
            scale=scale,
            start=reuse_start,
            end=reuse_end,
            expected_unit=unit,
            expected_source_unit=src_unit,
        )


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_edge_cases_negative_stage_nulls_source_silent_and_404_non_caching(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    specs = (
        ("retrieval_web", "de-rlp-ret-ptm-w-2541057900-neg"),
        ("retrieval_web", "de-rlp-ret-p15-q-2541057900-nulls"),
        ("verification_web", "de-rlp-ver-ptm-w-2544070800"),
        ("verification_web", "de-rlp-ver-p15-w-2544070800"),
        ("verification_web", "de-rlp-ver-ptm-q-2372060000"),
        ("verification_web", "de-rlp-ver-ptm-w-2392060000"),
        ("verification_web", "de-rlp-ver-ptm-q-2718090200"),
        ("verification_web", "de-rlp-ver-p15-w-2718090200"),
    )
    bodies_by_slug = {slug: _load_capture(retained_evidence_root, grp, slug)[0] for grp, slug in specs}
    transport = _ExactCaptureTransport(_build_capture_map(retained_evidence_root, specs))
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    # 1. Negative stage (cm -> m) and explicit JSON nulls on 2541057900 (Idar).
    idar_start = datetime(2024, 12, 20)
    idar_end = datetime(2026, 12, 18, 23, 59, 59, 999999)
    idar = rr.fetch(
        _select_products("2541057900", "PTM_W", "P15_Q"),
        start="2024-12-20",
        end="2026-12-18",
        cache="reuse",
    )
    assert [(i.severity, i.code) for i in idar.issues] == [("info", "provenance.citation_not_established")]
    ptm_w_idar = _assert_matches_capture(
        idar.data,
        product_id="PTM_W",
        body=bodies_by_slug["de-rlp-ret-ptm-w-2541057900-neg"],
        scale=0.01,
        start=idar_start,
        end=idar_end,
        expected_unit="m",
        expected_source_unit="cm",
    )
    assert ptm_w_idar.height == 729
    assert ptm_w_idar.filter(pl.col("value") < 0).height == 20
    assert ptm_w_idar["value"].min() == pytest.approx(-1.89)
    p15_q_idar = _assert_matches_capture(
        idar.data,
        product_id="P15_Q",
        body=bodies_by_slug["de-rlp-ret-p15-q-2541057900-nulls"],
        scale=1.0,
        start=idar_start,
        end=idar_end,
        expected_unit="m3/s",
        expected_source_unit="m³/s",
    )
    assert p15_q_idar.height == 3892
    assert p15_q_idar["value"].null_count() == 747

    # 2. Active SOURCE_SILENT stage vertical_datum gauge 2544070800 (Mengerschied B2).
    sel_ss = _select_products("2544070800", "PTM_W", "P15_W")
    ser_ss = rr.series(sel_ss)
    assert ser_ss["vertical_datum"].to_list() == [None, None]
    assert ser_ss["vertical_datum_state"].unique().to_list() == ["source_silent"]
    res_ss = rr.fetch(sel_ss, start="2024-12-20", end="2026-12-18", cache="reuse")
    assert [(i.severity, i.code) for i in res_ss.issues] == [("info", "provenance.citation_not_established")]
    ptm_w_ss = _assert_matches_capture(
        res_ss.data,
        product_id="PTM_W",
        body=bodies_by_slug["de-rlp-ver-ptm-w-2544070800"],
        scale=0.01,
        start=idar_start,
        end=idar_end,
        expected_unit="m",
        expected_source_unit="cm",
    )
    assert ptm_w_ss["value"].min() == pytest.approx(-0.03)
    _assert_matches_capture(
        res_ss.data,
        product_id="P15_W",
        body=bodies_by_slug["de-rlp-ver-p15-w-2544070800"],
        scale=0.01,
        start=idar_start,
        end=idar_end,
        expected_unit="m",
        expected_source_unit="cm",
    )

    # 3. Genuine parameterless HTTP 404 on 2372060000 (PTM_Q) classifies as source.http_not_found and never caches.
    sel_404 = _select_products("2372060000", "PTM_Q")
    transport.requests.clear()
    res_404_a = rr.fetch(sel_404, start="2026-12-01", end="2026-12-18", cache="reuse", on_issue="ignore")
    assert len(transport.requests) == 1
    assert res_404_a.data.is_empty()
    assert [o.status for o in res_404_a.outcomes] == [OutcomeStatus.FAILED]
    assert any(i.code == "source.http_not_found" and i.severity == "warning" for i in res_404_a.issues)

    res_404_b = rr.fetch(sel_404, start="2026-12-01", end="2026-12-18", cache="reuse", on_issue="ignore")
    assert len(transport.requests) == 2
    assert res_404_b.data.is_empty()
    assert [o.status for o in res_404_b.outcomes] == [OutcomeStatus.FAILED]
    assert any(i.code == "source.http_not_found" and i.severity == "warning" for i in res_404_b.issues)

    # 4. Zero-product DHHN92 gauge 2392060000 (Monsheim): DHHN92 metadata + parameterless HTTP 404.
    sel_d92 = _select_products("2392060000", "PTM_W")
    ser_d92 = rr.series(sel_d92)
    assert ser_d92["vertical_datum"].to_list() == ["DHHN92"]
    assert ser_d92["vertical_datum_state"].to_list() == ["known"]
    assert rr.metadata(sel_d92)["elevation_datum"][0].to_list() == ["DHHN92"]
    transport.requests.clear()
    res_d92 = rr.fetch(sel_d92, start="2026-12-01", end="2026-12-18", cache="reuse", on_issue="ignore")
    assert len(transport.requests) == 1
    assert res_d92.data.is_empty()
    assert [o.status for o in res_d92.outcomes] == [OutcomeStatus.FAILED]
    assert any(i.code == "source.http_not_found" and i.severity == "warning" for i in res_d92.issues)

    # 5. Partial-outage gauge 2718090200 (Kreuzberg): PTM_Q ended 2026-10-22 while P15_W continued.
    #    Querying 2026-11-01..2026-11-15 reuses P15_W from cache (0 HTTP) and re-checks post-latest PTM_Q (1 HTTP).
    sel_krz = _select_products("2718090200", "PTM_Q", "P15_W")
    transport.requests.clear()
    _ = rr.fetch(sel_krz, start="2024-01-01", end="2026-12-18", cache="reuse")
    assert len(transport.requests) == 2
    transport.requests.clear()
    krz_start = datetime(2026, 11, 1)
    krz_end = datetime(2026, 11, 15, 23, 59, 59, 999999)
    recheck = rr.fetch(sel_krz, start="2026-11-01", end="2026-11-15", cache="reuse")
    assert [req.url for req in transport.requests] == [
        "https://restdienste.rlp-umwelt.de/webservices/lfu/v01/PTM/Q/2718090200"
    ]
    assert [(i.severity, i.code) for i in recheck.issues] == [("info", "provenance.citation_not_established")]
    assert [o.status for o in recheck.outcomes if o.product_id == "PTM_Q"] == [OutcomeStatus.UNRESOLVED]
    assert [o.status for o in recheck.outcomes if o.product_id == "P15_W"] == [OutcomeStatus.SUCCESS]
    assert recheck.data.filter(pl.col("product_id") == "PTM_Q").is_empty()
    _assert_matches_capture(
        recheck.data,
        product_id="P15_W",
        body=bodies_by_slug["de-rlp-ver-p15-w-2718090200"],
        scale=0.01,
        start=krz_start,
        end=krz_end,
        expected_unit="m",
        expected_source_unit="cm",
    )
