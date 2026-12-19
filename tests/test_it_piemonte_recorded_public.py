"""Public replay of retained Italy (Piedmont) ARPA Piemonte (`it_piemonte`) captures via find/pick/fetch."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit  # noqa: TID251 - URL parsing for retained receipt replay only

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import TransportRequest, TransportResponse

_SCOPE = "maintenance/observations/it_piemonte/retrieval"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _content_type(receipt: dict) -> str | None:
    hops = receipt.get("hops") or []
    if hops:
        headers = hops[0].get("headers") or {}
        for key, value in headers.items():
            if str(key).lower() == "content-type":
                return str(value)
    return None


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
    receipt = json.loads(base.with_suffix(".receipt.json").read_text(encoding="utf-8"))
    source = urlsplit(str(receipt["requested_url"]))
    expected_params = {k: vals[0] for k, vals in parse_qs(source.query, keep_blank_values=True).items()}
    requested = urlsplit(request.url)
    assert (requested.scheme, requested.netloc, requested.path) == (source.scheme, source.netloc, source.path)
    actual_params = {str(k): str(v) for k, v in (request.params or {}).items()}
    assert actual_params == expected_params
    retrieved_raw = str(receipt["body_received_at"]).replace("Z", "+00:00")
    return TransportResponse(
        content=content,
        status_code=int(receipt["status"]),
        retrieved_at=datetime.fromisoformat(retrieved_raw),
        content_type=_content_type(receipt),
        url=f"{source.scheme}://{source.netloc}{source.path}",
        request_parameters=actual_params,
    )


class _DirectoryReplay:
    """Match outgoing transport requests against retained receipt-backed witnesses."""

    def __init__(self, root: Path, *, group: str = "web") -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self._by_key: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[bytes, int, datetime, str | None]] = {}
        web = root / _SCOPE / group
        for rcpt_path in sorted(web.glob("*.receipt.json")):
            rcpt = json.loads(rcpt_path.read_text(encoding="utf-8"))
            body = rcpt_path.with_name(rcpt_path.name[: -len(".receipt.json")] + ".body").read_bytes()
            parsed = urlsplit(str(rcpt["requested_url"]))
            params = tuple(sorted((k, vs[0]) for k, vs in parse_qs(parsed.query, keep_blank_values=True).items()))
            key = (f"{parsed.scheme}://{parsed.netloc}{parsed.path}", params)
            dt = datetime.fromisoformat(str(rcpt["body_received_at"]).replace("Z", "+00:00"))
            self._by_key[key] = (body, int(rcpt["status"]), dt, _content_type(rcpt))

    def send(self, request: TransportRequest) -> TransportResponse:
        parsed = urlsplit(request.url)
        params_dict = {str(k): str(v) for k, v in (request.params or {}).items()}
        key = (f"{parsed.scheme}://{parsed.netloc}{parsed.path}", tuple(sorted(params_dict.items())))
        self.calls.append((key[0], params_dict))
        if key not in self._by_key:
            raise AssertionError(f"Unmatched it_piemonte replay request: {key!r}")
        body, status, dt, ct = self._by_key[key]
        return TransportResponse(
            content=body,
            status_code=status,
            retrieved_at=dt,
            content_type=ct,
            url=key[0],
            request_parameters=params_dict,
        )


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_daily_monthly_realtime_and_flora_replay(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = _DirectoryReplay(retained_evidence_root)
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    # 1. Carignano Po 2020 daily discharge + stage coalesced into one HTTP request.
    car_sel = rr.find(provider="it_piemonte", station="PIE-001058-900", frequency="P1D")
    car = rr.fetch(car_sel, start="2020-01-01", end="2020-12-31", cache="bypass", receipts=True)
    assert len(replay.calls) == 1
    assert car.issues == ()
    assert car.data.height == 732
    assert {o.status for o in car.outcomes} == {OutcomeStatus.SUCCESS}
    car_q = car.data.filter(pl.col("product_id") == "discharge_daily_mean").sort("time")
    assert car_q["series_id"].unique().to_list() == ["299583514158238edb7f8675b09432a1fa90def49cfad1303aa432f594509f26"]
    assert car_q["facts_id"].unique().to_list() == ["a2411d006a506fa63207dbbc724486d6eed578bd03838a6193744487c117dbf8"]
    assert car_q.row(0, named=True)["value"] == pytest.approx(82.254)
    assert car_q.row(-1, named=True)["value"] == pytest.approx(32.614)
    assert car_q["value"].max() == pytest.approx(502.944)
    assert car_q["time_zone"].unique().to_list() == ["unknown"]
    car_sann = rr.annotations(car, schema="it_piemonte.series").row(0, named=True)
    assert car_sann["station_code"] == "412"
    assert car_sann["gauge_zero_m"] == pytest.approx(221.65)
    assert car_sann["has_datum_shift_note"] is False

    # 2. Palestro Sesia diversion station: all 5 daily products coalesced into one request.
    replay.calls.clear()
    pal = rr.fetch(
        rr.find(provider="it_piemonte", station="PIE-018107-700", frequency="P1D"),
        start="2024-06-01",
        end="2024-06-10",
        cache="bypass",
    )
    assert len(replay.calls) == 1
    assert pal.issues == ()
    assert pal.data.height == 50
    pal_first = dict(pal.data.filter(pl.col("time") == datetime(2024, 6, 1)).select("product_id", "value").iter_rows())
    assert pal_first["discharge_daily_mean"] == pytest.approx(99.09)
    assert pal_first["discharge_canal_daily_mean"] == pytest.approx(19.2)
    assert pal_first["discharge_natural_daily_mean"] == pytest.approx(118.285)
    assert pal_first["stage_daily"] == pytest.approx(1.83)
    assert pal_first["stage_canal_daily"] == pytest.approx(1.16)
    pal_roles = set(rr.annotations(pal, schema="it_piemonte.series")["diversion_role"].to_list())
    assert pal_roles == {"river_net_of_diversion", "diversion_canal", "natural_reconstructed_sum", "standard"}

    # 3. Historical 1995 witness: published nulls preserved and reconstructed_without_stage flagged.
    replay.calls.clear()
    hist = rr.fetch(
        rr.find(provider="it_piemonte", station="PIE-006105-700", frequency="P1D"),
        start="1995-01-01",
        end="1995-12-31",
        cache="bypass",
    )
    assert hist.issues == ()
    assert hist.data.height == 730
    assert hist.data["value"].null_count() == 276
    hist_ann = rr.annotations(hist, schema="it_piemonte.daily_observations")
    assert hist_ann.filter(pl.col("reconstructed_without_stage") == True).height == 66  # noqa: E712

    # 4. Empty valid daily window -> OutcomeStatus.EMPTY, zero issues.
    replay.calls.clear()
    empty = rr.fetch(
        rr.find(provider="it_piemonte", station="PIE-006105-700", frequency="P1D"),
        start="2026-01-01",
        end="2026-01-10",
        cache="bypass",
    )
    assert empty.issues == ()
    assert empty.data.height == 0
    assert {o.status for o in empty.outcomes} == {OutcomeStatus.EMPTY}

    # 5. Monthly PORTATA vs PORT_FIU separation at PIE-006039-901 (and weir-backwater note).
    replay.calls.clear()
    mon = rr.fetch(
        rr.find(provider="it_piemonte", station="PIE-006039-901", frequency="P1M"),
        start="2019-01-01",
        end="2021-12-31",
        cache="bypass",
    )
    assert len(replay.calls) == 1
    assert mon.issues == ()
    assert set(mon.data["product_id"].unique().to_list()) == {
        "discharge_monthly_mean",
        "discharge_monthly_max",
        "discharge_monthly_min",
        "discharge_river_monthly_mean",
        "discharge_river_monthly_max",
        "discharge_river_monthly_min",
    }
    mon_sann = rr.annotations(mon, schema="it_piemonte.series")
    assert all("traversa mobile" in str(n) for n in mon_sann["weir_backwater_note"].to_list())

    # 6. Rolling real-time stage (standard + RT-only) with UTC zone and disjoint UNRESOLVED pre-bound.
    replay.calls.clear()
    rt = rr.fetch(
        rr.find(provider="it_piemonte", station="PIE-001034-700", frequency="PT1H"),
        start="2026-12-01",
        end="2026-12-18",
        cache="bypass",
    )
    assert len(replay.calls) == 1
    assert rt.data.height == 153
    assert rt.data["time_zone"].unique().to_list() == ["+00:00"]
    assert rt.data.sort("time").row(0, named=True)["value"] == pytest.approx(1.07)
    statuses = [o.status for o in rt.outcomes]
    assert OutcomeStatus.SUCCESS in statuses
    assert OutcomeStatus.UNRESOLVED in statuses

    rt_only = rr.fetch(
        rr.find(provider="it_piemonte", station="PIE-001292-900"),
        start="2026-12-12",
        end="2026-12-18",
        cache="bypass",
    )
    assert rt_only.data.height == 153
    assert rt_only.data.sort("time").row(0, named=True)["value"] == pytest.approx(0.62)

    # 7. FLORA annual peak discharge (Carignano 2020 = 680.0 != daily max 502.944) + FLORA-only station.
    replay.calls.clear()
    fl_car = rr.fetch(
        rr.pick(rr.find(provider="it_piemonte", station="PIE-001058-900"), variant="discharge_annual_peak"),
        start="2020-01-01",
        end="2020-12-31",
        cache="bypass",
    )
    assert fl_car.issues == ()
    assert fl_car.data.height == 1
    assert fl_car.data.row(0, named=True)["value"] == pytest.approx(680.0)
    assert fl_car.data.row(0, named=True)["time"] == datetime(2020, 1, 1, 0, 0)

    fl_only = rr.fetch(
        rr.find(provider="it_piemonte", station="PIE-006037-700"),
        start="1997-01-01",
        end="2021-12-31",
        cache="bypass",
    )
    assert fl_only.issues == ()
    assert fl_only.data.height == 25
