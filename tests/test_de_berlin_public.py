"""Public API integration tests for Germany (Berlin) Wasserportal Berlin (``de_berlin``)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_berlin.plugin import PLUGIN
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

BASE_URL = "https://wasserportal.berlin.de/station.php"


class _StubHttpClient:
    """Deterministic in-memory ``HttpClient`` keyed by ``(station, thema, sreihe, smode)``."""

    def __init__(self, handler) -> None:
        self._handler = handler
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        params = dict(request.params or {})
        key = (
            str(params.get("station", "")),
            str(params.get("thema", "")),
            str(params.get("sreihe", "")),
            str(params.get("smode", "")),
        )
        status, body, content_type, retrieved_at = self._handler(key, params)
        if status != 200:
            raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=status)
        return TransportResponse(
            status_code=status,
            content=body,
            content_type=content_type,
            url=request.url,
            request_parameters=params,
            retrieved_at=retrieved_at,
        )

    def close(self) -> None:
        return None


def _xml_stage(points: list[tuple[str, str]]) -> bytes:
    pts = "\n".join(
        f"<wml2:point><wml2:MeasurementTVP><wml2:time>{t}</wml2:time><wml2:value>{v}</wml2:value></wml2:MeasurementTVP></wml2:point>"
        for t, v in points
    )
    return (
        "<?xml version='1.0' encoding='UTF-8'?>\n"
        "<wml2:MeasurementTimeseries xmlns:wml2='http://www.opengis.net/waterml/2.0' "
        "xmlns:xlink='http://www.w3.org/1999/xlink'>"
        "<wml2:defaultPointMetadata><wml2:DefaultTVPMeasurementMetadata>"
        "<wml2:uom uom='m+NHN'/>"
        "</wml2:DefaultTVPMeasurementMetadata></wml2:defaultPointMetadata>"
        f"{pts}"
        "</wml2:MeasurementTimeseries>"
    ).encode("iso-8859-15")


def test_public_providers_policy_and_live_plugin_declaration() -> None:
    """de_berlin is registered as an open LiveStages provider with its Wasserportal policy."""
    providers = rr.providers().filter(pl.col("provider_id") == "de_berlin")
    assert providers.height == 1
    assert providers.row(0, named=True) == {
        "provider_id": "de_berlin",
        "required_credentials": [],
        "optional_credentials": [],
        "access": "open",
    }
    assert isinstance(PLUGIN.observations, LiveStages)

    effective = rr.policy("de_berlin")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "de_berlin.wasserportal_berlin"
    assert svc.host_origins == ("https://wasserportal.berlin.de",)
    assert svc.minimum_interval_seconds == 1.0
    assert svc.max_in_flight == 1


def test_public_fetch_coalescing_annotations_all_operators_and_partial_failure_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end rr.fetch covers Land Berlin, WSV, Land MV, 1-request owt coalescing, annotations, UNSUPPORTED, and HTTP 500 isolation."""
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    retrieved_at = datetime(2026, 12, 31, 18, 0, 0, tzinfo=UTC)

    owt_tw_csv = (
        'Datum;Tagesminimum;"Zeitpunkt Minimum";Tagesmittelwert;Tagesmaximum;"Zeitpunkt Maximum";'
        '"Stationsnummer: 141";"Stationsname: MS Mühlendammschleuse";"Gewässer: Spree";'
        '"Wasssertemperatur in °C";"Fehlwerte: -777"\n'
        '01.01.2025;3,71;"01.01.2025 09:15";3,76;3,82;"01.01.2025 01:00"\n'
        '02.01.2025;3,78;"02.01.2025 23:45";3,87;3,93;"02.01.2025 07:30"\n'
    ).encode("iso-8859-15")
    mv_stage_xml = _xml_stage(
        [
            ("2025-01-01T00:00:00+00:00", "62.05"),
            ("2025-01-02T00:00:00+00:00", "52.23"),  # 60.00 - 7.77 sentinel
        ]
    )
    wsv_daily_ew_csv = (
        'Datum;Einzelwert;"Stationsnummer: 582720";"Stationsname: Berlin-Mühlendamm OP";'
        '"Gewässer: Spree-Oder-Wasserstrasse";"Durchfluss in m³/s";"Fehlwerte: -777"\n'
        '"01.01.2025 00:00";21,80\n'
        '"02.01.2025 00:00";21,30\n'
    ).encode("iso-8859-15")

    def _handler(key: tuple[str, str, str, str], _params: dict[str, object]):
        if key == ("141", "owt", "tw", "c"):
            return 200, owt_tw_csv, "text/csv; charset=utf-8", retrieved_at
        if key == ("5811000", "wws", "tw", "x"):
            return 200, mv_stage_xml, "text/xml; charset=utf-8", retrieved_at
        if key == ("582720", "wdf", "ew", "c"):
            return 200, wsv_daily_ew_csv, "text/csv; charset=utf-8", retrieved_at
        if key == ("5870100", "odf", "tw", "c"):
            return 500, b"Internal Server Error", "text/plain", retrieved_at
        raise AssertionError(f"Unexpected request key: {key}")

    client = _StubHttpClient(_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    sel = rr.find(
        provider="de_berlin",
        station=["141", "5811000", "582720", "5870100"],
    )
    # Pick exact 6 station-product pairs across the 4 stations
    rows = rr.series(sel)
    wanted = {
        ("141", "water_temperature_daily_min"),
        ("141", "water_temperature_daily_mean"),
        ("141", "water_temperature_daily_max"),
        ("5811000", "stage_daily_mean"),
        ("582720", "discharge_15min"),
        ("5870100", "discharge_daily_mean"),
    }
    series_ids = [r["series_id"] for r in rows.iter_rows(named=True) if (r["station_id"], r["product_id"]) in wanted]
    assert len(series_ids) == 6
    picked = rr.pick(sel, series_id=series_ids)
    assert isinstance(picked, discovery._Selection)

    result = rr.fetch(picked, start="2025-01-01", end="2025-01-02", cache="reuse", on_issue="ignore")

    # 3 owt products on 141 coalesced into 1 HTTP request -> 4 HTTP requests total (not 6!)
    assert len(client.requests) == 4
    assert sum(1 for r in client.requests if r.params and r.params.get("station") == "141") == 1

    # Timezone is unknown -> rr.to_utc raises FatalContractError
    assert result.data["time_zone"].unique().to_list() == ["unknown"]
    with pytest.raises(FatalContractError):
        rr.to_utc(result)

    # Annotations exposed via result.to_polars(annotations=True)
    df = result.to_polars(annotations=True)
    assert "occurrence_timestamp" in df.columns

    t_min = df.filter((pl.col("station_id") == "141") & (pl.col("product_id") == "water_temperature_daily_min")).sort(
        "time"
    )
    t_mean = df.filter((pl.col("station_id") == "141") & (pl.col("product_id") == "water_temperature_daily_mean")).sort(
        "time"
    )
    t_max = df.filter((pl.col("station_id") == "141") & (pl.col("product_id") == "water_temperature_daily_max")).sort(
        "time"
    )
    assert t_min["value"].to_list() == pytest.approx([3.71, 3.78])
    assert t_mean["value"].to_list() == pytest.approx([3.76, 3.87])
    assert t_max["value"].to_list() == pytest.approx([3.82, 3.93])
    assert t_min["occurrence_timestamp"].to_list() == ["01.01.2025 09:15", "02.01.2025 23:45"]
    assert t_max["occurrence_timestamp"].to_list() == ["01.01.2025 01:00", "02.01.2025 07:30"]
    assert t_mean["occurrence_timestamp"].to_list() == [None, None]

    # Land MV 5811000 stage: 62.05 kept, 52.23 (PNP-7.77) preserved as published None null
    mv_df = df.filter(pl.col("station_id") == "5811000").sort("time")
    assert mv_df["time"].to_list() == [datetime(2025, 1, 1), datetime(2025, 1, 2)]
    assert mv_df["value"].to_list()[0] == pytest.approx(62.05)
    assert mv_df["value"].to_list()[1] is None

    # WSV 582720 discharge_15min -> UNSUPPORTED; 5870100 HTTP 500 -> FAILED (isolated!)
    outcomes = {o.station_id: o.status for o in result.outcomes if o.station_id in {"582720", "5870100"}}
    assert outcomes["582720"] == OutcomeStatus.UNSUPPORTED
    assert outcomes["5870100"] == OutcomeStatus.FAILED

    # Cache reuse on station 141 daily water temperature makes 0 HTTP requests and preserves annotations
    client.requests.clear()
    owt_ids = [
        r["series_id"]
        for r in rows.iter_rows(named=True)
        if r["station_id"] == "141"
        and r["product_id"]
        in {"water_temperature_daily_min", "water_temperature_daily_mean", "water_temperature_daily_max"}
    ]
    sel_141 = rr.pick(sel, series_id=owt_ids)
    assert isinstance(sel_141, discovery._Selection)
    cached = rr.fetch(sel_141, start="2025-01-01", end="2025-01-02", cache="reuse")
    assert client.requests == []
    cached_df = cached.to_polars(annotations=True)
    cached_min = cached_df.filter(pl.col("product_id") == "water_temperature_daily_min").sort("time")
    assert cached_min["occurrence_timestamp"].to_list() == ["01.01.2025 09:15", "02.01.2025 23:45"]


def test_public_fetch_long_span_15min_omits_sdatum(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Long-span (>= 1800 days) 15-min fetch omits sdatum to avoid Wasserportal's silent 1,825-day cap."""
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    retrieved_at = datetime(2026, 12, 31, 18, 0, 0, tzinfo=UTC)
    ew_csv = (
        'Datum;Einzelwert;"Stationsnummer: 5870400";"Stationsname: Alsenbrücke";'
        '"Gewässer: Griebnitzkanal";"Wasserstand in m+NHN";"Fehlwerte: -777"\n'
        '"26.12.2026 21:00";29,34\n'
        '"26.12.2026 21:15";29,35\n'
    ).encode("iso-8859-15")

    def _handler(key: tuple[str, str, str, str], _params: dict[str, object]):
        if key == ("5870400", "ows", "ew", "c"):
            return 200, ew_csv, "text/csv; charset=utf-8", retrieved_at
        raise AssertionError(f"Unexpected request key: {key}")

    client = _StubHttpClient(_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    sel = rr.find(provider="de_berlin", station="5870400", quantity="stage", frequency="PT15M")
    res = rr.fetch(sel, start="2020-01-01", end="2026-12-31", cache="reuse", on_issue="ignore")
    assert len(client.requests) == 1
    params = dict(client.requests[0].params or {})
    assert "sdatum" not in params
    assert res.data["value"].to_list() == pytest.approx([29.34, 29.35])

    # Pre-retention sub-window (2020..2021) must NOT be cached as EMPTY -> triggers refetch instead of stale empty hit
    client.requests.clear()
    res_pre = rr.fetch(sel, start="2020-01-01", end="2021-01-01", cache="reuse", on_issue="ignore")
    assert len(client.requests) == 1
    assert res_pre.data.is_empty()
    assert all(o.status == OutcomeStatus.UNRESOLVED for o in res_pre.outcomes)


def test_public_fetch_future_window_does_not_poison_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fetching a future daily window with cache='reuse' leaves it UNRESOLVED so later fetches retrieve published data."""
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    hdr_only = (
        'Datum;Tagesmittelwert;"Stationsnummer: 5870100";"Stationsname: Lichterfelde";'
        '"Gewässer: Teltowkanal";"Durchfluss in m³/s";"Fehlwerte: -777"\n'
    ).encode("iso-8859-15")
    published = hdr_only + b"02.01.2027;1,45\n"
    call_count = 0

    def _handler(key: tuple[str, str, str, str], _params: dict[str, object]):
        nonlocal call_count
        assert key == ("5870100", "odf", "tw", "c")
        call_count += 1
        if call_count == 1:
            return 200, hdr_only, "text/csv; charset=utf-8", datetime(2026, 12, 31, 18, 0, 0, tzinfo=UTC)
        return 200, published, "text/csv; charset=utf-8", datetime(2027, 1, 10, 18, 0, 0, tzinfo=UTC)

    client = _StubHttpClient(_handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    sel = rr.find(provider="de_berlin", station="5870100", quantity="discharge", frequency="P1D")
    first = rr.fetch(sel, start="2027-01-01", end="2027-01-05", cache="reuse", on_issue="ignore")
    assert first.data.is_empty()
    assert all(o.status == OutcomeStatus.UNRESOLVED for o in first.outcomes)

    second = rr.fetch(sel, start="2027-01-01", end="2027-01-05", cache="reuse", on_issue="ignore")
    assert call_count == 2
    assert second.data["value"].to_list() == pytest.approx([1.45])
