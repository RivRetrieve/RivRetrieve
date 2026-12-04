"""Public replay of retained GKD Bayern (``de_bayern``) HTTP captures through find/pick/fetch/to_utc/cache."""

from __future__ import annotations

import json
from datetime import datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit  # noqa: TID251 - URL parsing for retained receipt replay only
from zipfile import ZipFile

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.transport import TransportRequest, TransportResponse

_SCOPE = "maintenance/observations/de_bayern/retrieval"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _load_capture(root: Path, group: str, name: str) -> tuple[bytes, dict[str, object]]:
    base = root / _SCOPE / group / name
    return base.with_suffix(".body").read_bytes(), json.loads(base.with_suffix(".receipt.json").read_bytes())


class _ExactPublicReplay:
    """Replay genuine retained GKD Bayern HTML captures matched strictly by URL path and query parameters."""

    def __init__(self, root: Path, captures: tuple[tuple[str, str], ...]) -> None:
        self._root = root
        self._by_key: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[str, str]] = {}
        for group, cap_name in captures:
            _, rcpt = _load_capture(root, group, cap_name)
            parsed = urlsplit(str(rcpt["url"]))
            params = {k: vals[0] for k, vals in parse_qs(parsed.query, keep_blank_values=True).items()}
            key = (f"{parsed.scheme}://{parsed.netloc}{parsed.path}", tuple(sorted(params.items())))
            assert key not in self._by_key, f"Duplicate replay key: {key!r}"
            self._by_key[key] = (group, cap_name)
        self.calls: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        params = {str(k): str(v) for k, v in (request.params or {}).items() if v is not None}
        key = (request.url, tuple(sorted(params.items())))
        assert key in self._by_key, f"Unmatched public request: {key!r}"
        group, cap_name = self._by_key[key]
        content, receipt = _load_capture(self._root, group, cap_name)
        source = urlsplit(str(receipt["url"]))
        headers = receipt.get("response_headers")
        content_type = headers.get("content-type") if isinstance(headers, dict) else receipt.get("content_type")
        status_code = int(str(receipt.get("http_status", 200)))
        retrieved_at = datetime.fromisoformat(str(receipt["retrieved_at"]).replace("Z", "+00:00"))
        self.calls.append(cap_name)
        return TransportResponse(
            content=content,
            status_code=status_code,
            retrieved_at=retrieved_at,
            content_type=str(content_type) if content_type is not None else "text/html; charset=UTF-8",
            url=f"{source.scheme}://{source.netloc}{source.path}",
            request_parameters=params,
        )


@pytest.mark.recorded(_SCOPE)
def test_public_recorded_de_bayern_all_12_products_coalescing_negative_stage_virtual_and_cache(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    captures = (
        ("verification_web", "docs-daily-q-16005701-202406"),
        ("verification_web", "docs-subdaily-q-16005701-202406"),
        ("verification_web", "docs-daily-w-16005701-202406"),
        ("verification_web", "docs-subdaily-w-16005701-202406"),
        ("verification_web", "docs-daily-wt-16005701-202406"),
        ("verification_web", "docs-subdaily-wt-16005701-202406"),
        ("verification_web", "hist-daily-q-11402001-1901-1905"),
        ("access_web", "daily-w-10039802-neg-stage-2026"),
        ("access_web", "daily-q-16005703-virtuell-2024"),
        ("access_web", "daily-q-11944004-1850-empty"),
    )
    replay = _ExactPublicReplay(retained_evidence_root, captures)
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    # 1. München (16005701): all 12 products fetched in only 6 HTTP requests (3 coalesced daily + 3 padded sub-daily)
    sel_muc = rr.find(provider="de_bayern", station="16005701")
    res_muc = rr.fetch(
        sel_muc,
        start="2024-06-01",
        end="2024-06-07",
        cache="reuse",
        receipts=True,
        on_issue="raise",
    )
    assert len(replay.calls) == 6
    assert res_muc.issues == ()
    assert res_muc.provenance.license == "Namensnennung 4.0 International (CC BY 4.0)"
    assert res_muc.provenance.citation == "Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de"

    df_muc = res_muc.data
    assert set(df_muc["product_id"].unique().to_list()) == {
        "discharge_daily_mean",
        "discharge_daily_max",
        "discharge_daily_min",
        "discharge_subdaily",
        "stage_daily_mean",
        "stage_daily_max",
        "stage_daily_min",
        "stage_subdaily",
        "temperature_daily_mean",
        "temperature_daily_max",
        "temperature_daily_min",
        "temperature_subdaily",
    }
    # Stage converted from cm (258 cm) -> m (2.58 m)
    w_mean_0601 = df_muc.filter(
        (pl.col("product_id") == "stage_daily_mean") & (pl.col("time") == datetime(2024, 6, 1))
    ).row(0, named=True)
    assert w_mean_0601["unit"] == "m"
    assert w_mean_0601["value"] == pytest.approx(2.58)

    # Cache hit on repeat call makes zero new HTTP requests, and audit_cache succeeds
    replay.calls.clear()
    res_cached = rr.fetch(sel_muc, start="2024-06-01", end="2024-06-07", cache="reuse", on_issue="raise")
    assert replay.calls == []
    assert res_cached.data.height == df_muc.height
    audit = rr.audit_cache("de_bayern")
    assert audit.partitions_checked == 12

    # Unestablished time_zone refuses rr.to_utc() explicitly
    with pytest.raises(FatalContractError, match="time_zone is 'unknown'"):
        rr.to_utc(res_muc)

    # 2. Genuine negative stage at Donauwörth (10039802): -53 cm -> -0.53 m preserved
    sel_neg = rr.find(provider="de_bayern", station="10039802", quantity="stage", frequency="P1D")
    res_neg = rr.fetch(sel_neg, start="2026-11-25", end="2026-12-04", cache="bypass", on_issue="raise")
    assert res_neg.data["value"].min() == pytest.approx(-0.53)

    # 3. Virtual gauge München (virtuell) (16005703): is_virtual_gauge=True in de_bayern.series
    sel_virt = rr.find(provider="de_bayern", station="16005703", quantity="discharge", frequency="P1D", statistic="mean")
    res_virt = rr.fetch(sel_virt, start="2024-01-01", end="2024-01-10", cache="bypass", on_issue="raise")
    ann_df = rr.annotations(res_virt, schema="de_bayern.series")
    assert ann_df.row(0, named=True)["is_virtual_gauge"] is True
    assert ann_df.row(0, named=True)["gauge_zero_raw"] is None

    # 4. Deep historical archive reach: Kempten (11402001) 1901-01-01..1905-12-31 (1,826 days)
    sel_hist = rr.find(provider="de_bayern", station="11402001", quantity="discharge", frequency="P1D", statistic="mean")
    res_hist = rr.fetch(sel_hist, start="1901-01-01", end="1905-12-31", cache="bypass", on_issue="raise")
    assert res_hist.data.height == 1_826
    assert res_hist.data["value"].min() == pytest.approx(4.18)

    # 5. Pre-record HTTP 200 empty table (Achsheim 1850) -> 0 rows, OutcomeStatus.UNRESOLVED, no error
    sel_empty = rr.find(provider="de_bayern", station="11944004", quantity="discharge", frequency="P1D", statistic="mean")
    res_empty = rr.fetch(sel_empty, start="1850-01-01", end="1850-01-10", cache="bypass", on_issue="raise")
    assert res_empty.data.height == 0
    assert res_empty.issues == ()
    with ZipFile(BytesIO(rr.to_bundle(res_empty))) as zf:
        empty_manifest = json.loads(zf.read("manifest.json"))
    assert empty_manifest["outcomes"][0]["status"] == "unresolved"

    # Bundle round-trip preserves rows and de_bayern.series annotations
    restored = rr.from_bundle(rr.to_bundle(res_muc))
    assert restored.data.height == df_muc.height
    assert rr.annotations(restored, schema="de_bayern.series").height == 12
