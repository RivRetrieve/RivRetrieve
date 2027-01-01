"""Public replay of retained Germany (Berlin) Wasserportal Berlin (``de_berlin``) captures via find/pick/fetch."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import xml.etree.ElementTree as ET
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
    TransportRequest,
    TransportResponse,
)

_SCOPE = "maintenance/observations/de_berlin/verification"
_XML_DECL_RE = re.compile(r"^(<\?xml[^>]*encoding\s*=\s*['\"])([^'\"]+)(['\"][^>]*\?>)", re.IGNORECASE)
_WML2_NS = {"w": "http://www.opengis.net/waterml/2.0"}

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _load_capture(root: Path, slug: str) -> tuple[bytes, dict[str, object]]:
    base = root / _SCOPE / "web" / slug
    body = base.with_suffix(".body").read_bytes()
    receipt = json.loads(base.with_suffix(".receipt.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(body).hexdigest() == receipt["sha256"]
    assert len(body) == int(receipt["byte_size"])
    assert int(receipt["status_code"]) == 200
    return body, receipt


def _independent_csv_rows(raw: bytes, *, col_idx: int = 1) -> list[tuple[str, float | None]]:
    text = raw.decode("iso-8859-15").lstrip(" \t\r\n")
    rows = list(csv.reader(io.StringIO(text), delimiter=";"))
    seen: set[str] = set()
    out: list[tuple[str, float | None]] = []
    for row in rows[1:]:
        if not row or len(row) <= col_idx or not row[0].strip():
            continue
        key = row[0].strip()
        if key in seen:
            continue
        seen.add(key)
        val = float(row[col_idx].strip().replace(",", "."))
        out.append((key, None if abs(val + 777.0) <= 1e-6 else val))
    return out


def _independent_xml_rows(raw: bytes, *, pnp_m: float) -> list[tuple[str, float | None]]:
    text = raw.decode("iso-8859-15").lstrip(" \t\r\n")
    text = _XML_DECL_RE.sub(r"\1UTF-8\3", text, count=1)
    root = ET.fromstring(text)
    sentinel = round(pnp_m - 7.77, 2)
    by_day: dict[str, float | None] = {}
    for tvp in root.findall(".//w:MeasurementTVP", _WML2_NS):
        t_el = tvp.find("w:time", _WML2_NS)
        v_el = tvp.find("w:value", _WML2_NS)
        assert t_el is not None and t_el.text is not None
        assert v_el is not None and v_el.text is not None
        day = t_el.text.strip()[:10]
        val = float(v_el.text.strip().replace(",", "."))
        masked: float | None = None if (abs(val + 777.0) <= 1e-6 or abs(val - sentinel) <= 1e-6) else val
        if day in by_day:
            prev = by_day[day]
            assert (prev is None and masked is None) or (
                prev is not None and masked is not None and abs(prev - masked) <= 1e-9
            )
        by_day[day] = masked
    return sorted(by_day.items())


class _ExactCaptureTransport:
    def __init__(self, captures: dict[tuple[str, str, str, str], tuple[bytes, dict[str, object]]]) -> None:
        self._captures = captures
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        assert request.method is HttpMethod.GET
        params = {str(k): str(v) for k, v in (request.params or {}).items()}
        key = (params["station"], params["thema"], params["sreihe"], params["smode"])
        assert key in self._captures, f"unexpected de_berlin request: {key!r}"
        body, receipt = self._captures[key]
        resp_headers = receipt["response_headers"]
        assert isinstance(resp_headers, dict)
        content_type = str(resp_headers.get("content-type", "text/csv; charset=utf-8"))
        retrieved_at = datetime.fromisoformat(str(receipt["acquired_at"]).replace("Z", "+00:00")).astimezone(UTC)
        return TransportResponse(
            status_code=200,
            content=body,
            content_type=content_type,
            url=request.url,
            request_parameters=params,
            retrieved_at=retrieved_at,
        )

    def close(self) -> None:
        return None


class _ForbidSendTransport:
    def send(self, request: TransportRequest) -> TransportResponse:
        raise AssertionError(f"cache reuse must not send HTTP requests: {request.url} params={request.params!r}")

    def close(self) -> None:
        return None


def _build_capture_map(
    root: Path,
    slugs: tuple[str, ...],
) -> tuple[dict[tuple[str, str, str, str], tuple[bytes, dict[str, object]]], dict[str, bytes]]:
    captures: dict[tuple[str, str, str, str], tuple[bytes, dict[str, object]]] = {}
    bodies: dict[str, bytes] = {}
    for slug in slugs:
        body, receipt = _load_capture(root, slug)
        bodies[slug] = body
        q = {k: v[0] for k, v in parse_qs(urlsplit(str(receipt["url"])).query).items()}
        key = (q["station"], q["thema"], q["sreihe"], q["smode"])
        assert key not in captures
        captures[key] = (body, receipt)
    return captures, bodies


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_historical_reach_coalescing_annotations_and_cache_reuse(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    slugs = (
        "de-berlin-ver-5827700-odf-tw-1960",
        "de-berlin-ver-5827700-ows-tw-xml",
        "de-berlin-ver-141-owt-tw-csv",
    )
    captures, bodies = _build_capture_map(retained_evidence_root, slugs)
    transport = _ExactCaptureTransport(captures)
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    # 1. Historical 1960 daily discharge reach + series_id / facts_id parity + to_utc refusal
    sel_q = rr.find(provider="de_berlin", station="5827700", quantity="discharge", frequency="P1D")
    cat_q = rr.series(sel_q)
    assert cat_q.height == 1
    picked_q = rr.pick(sel_q, series_id=cat_q["series_id"].to_list())
    assert isinstance(picked_q, _Selection)

    res_q = rr.fetch(picked_q, start="1960-11-01", end="2025-12-31", cache="reuse")
    assert len(transport.requests) == 1
    assert [o.status for o in res_q.outcomes] == [OutcomeStatus.SUCCESS]
    assert res_q.data["time"].min() == datetime(1960, 11, 1)
    assert res_q.data["unit"].unique().to_list() == ["m3/s"]
    assert res_q.data["time_zone"].unique().to_list() == ["unknown"]
    assert_frame_equal(
        res_q.data.select("product_id", "series_id", "facts_id").unique(),
        cat_q.select("product_id", "series_id", "facts_id"),
    )
    with pytest.raises(FatalContractError):
        rr.to_utc(res_q)

    # 2. Multi-column coalescing (3 daily water temperature products in 1 HTTP call) + annotations + 0-HTTP reuse
    transport.requests.clear()
    sel_141 = rr.find(provider="de_berlin", station="141", quantity="temperature", frequency="P1D")
    res_141 = rr.fetch(sel_141, start="2025-01-01", end="2025-12-31", cache="reuse")
    assert len(transport.requests) == 1
    ann_df = res_141.to_polars(annotations=True)
    t_min = ann_df.filter(pl.col("product_id") == "water_temperature_daily_min").sort("time")
    assert t_min["value"][0] == pytest.approx(3.71)
    assert t_min["occurrence_timestamp"][0] == "01.01.2025 09:15"

    monkeypatch.setattr(discovery, "HttpClient", _ForbidSendTransport)
    reused_141 = rr.fetch(sel_141, start="2025-01-01", end="2025-12-31", cache="reuse")
    assert_frame_equal(
        reused_141.to_polars(annotations=True).sort(["product_id", "time"]),
        ann_df.sort(["product_id", "time"]),
    )


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_multi_operator_sentinels_as_nulls_and_wsv_unsupported(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    slugs = (
        "de-berlin-ver-580430-wws-tw-xml",
        "de-berlin-ver-580430-wdf-ew-csv",
        "de-berlin-ver-582720-wdf-ew-csv",
        "de-berlin-ver-5811000-wws-tw-xml",
        "de-berlin-ver-5811000-wws-mw-xml",
    )
    captures, bodies = _build_capture_map(retained_evidence_root, slugs)
    transport = _ExactCaptureTransport(captures)
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    sel = rr.find(provider="de_berlin", station=["580430", "582720", "5811000"])
    wanted = {
        ("580430", "stage_daily_mean"),
        ("580430", "discharge_15min"),
        ("582720", "discharge_15min"),
        ("5811000", "stage_daily_mean"),
        ("5811000", "stage_monthly_mean"),
    }
    picked_ids = [
        r["series_id"] for r in rr.series(sel).iter_rows(named=True) if (r["station_id"], r["product_id"]) in wanted
    ]
    picked = rr.pick(sel, series_id=picked_ids)
    assert isinstance(picked, _Selection)

    res = rr.fetch(picked, start="2025-01-01", end="2026-12-28", cache="bypass", on_issue="ignore")
    statuses_by_pair: dict[tuple[str, str], set[OutcomeStatus]] = {}
    for o in res.outcomes:
        statuses_by_pair.setdefault((o.station_id, str(o.product_id)), set()).add(o.status)

    assert statuses_by_pair[("582720", "discharge_15min")] == {OutcomeStatus.UNSUPPORTED}
    assert OutcomeStatus.EMPTY in statuses_by_pair[("5811000", "stage_monthly_mean")]
    assert OutcomeStatus.SUCCESS in statuses_by_pair[("580430", "stage_daily_mean")]
    assert OutcomeStatus.SUCCESS in statuses_by_pair[("5811000", "stage_daily_mean")]
    assert OutcomeStatus.SUCCESS in statuses_by_pair[("580430", "discharge_15min")]

    # Verify PNP-7.77 stage sentinels are preserved as published value=None rows on both WSV (580430) and Land MV (5811000)
    for sid, slug in (
        ("580430", "de-berlin-ver-580430-wws-tw-xml"),
        ("5811000", "de-berlin-ver-5811000-wws-tw-xml"),
    ):
        pnp = float(rr.metadata(rr.find(provider="de_berlin", station=sid))["elevation_m"].item())
        exp_rows = [
            (d, v) for d, v in _independent_xml_rows(bodies[slug], pnp_m=pnp) if "2025-01-01" <= d <= "2026-12-28"
        ]
        got = res.data.filter((pl.col("station_id") == sid) & (pl.col("product_id") == "stage_daily_mean")).sort("time")
        assert got.height == len(exp_rows)
        assert [v is None for v in got["value"].to_list()] == [v is None for _, v in exp_rows]
        assert [v for v in got["value"].to_list() if v is not None] == pytest.approx(
            [v for _, v in exp_rows if v is not None]
        )

    exp_580430_ew = _independent_csv_rows(bodies["de-berlin-ver-580430-wdf-ew-csv"])
    assert len(exp_580430_ew) > 2000
    assert (
        res.data.filter((pl.col("station_id") == "580430") & (pl.col("product_id") == "discharge_15min")).height > 2000
    )
    assert res.data.filter((pl.col("station_id") == "582720") & (pl.col("product_id") == "discharge_15min")).height == 0
