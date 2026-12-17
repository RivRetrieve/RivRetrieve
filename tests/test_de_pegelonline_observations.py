"""`de_pegelonline` recorded observations exercise the real fetch, parse, and public `rr.fetch` paths.

Recordings come from `de_pegelonline-verification-2026-11-30-v1`
(`verification-evidence`), captured via `rivretrieve._internal.record_observations`
driving the live PEGELONLINE REST API v2 under `Europe/Berlin` wall-clock window
bounds with zero fetch padding.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.engine import RenderedWindow, WindowEndpoint, _make_fetch_window
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_pegelonline.config import config
from rivretrieve._internal.providers.de_pegelonline.fetch import PegelOnlineRequestPlanner
from rivretrieve._internal.providers.de_pegelonline.series import source_series
from rivretrieve._internal.recordings import ReplayTransport, read_recording
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus, admission
from tests._planner_helpers import execute_planner_fetch

_DATA = Path("tests/test_data")
_RECENT_START = "2026-11-27T00:00:00"
_RECENT_END = "2026-11-29T23:59:59.999999"


def _window(start: str, end: str) -> RenderedWindow:
    bounds = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime.fromisoformat(start)),
        WindowEndpoint.from_datetime(datetime.fromisoformat(end)),
    )
    return RenderedWindow("ignored-start", "ignored-stop", bounds)


def _format_offset(dt: datetime) -> str:
    offset = dt.utcoffset()
    assert offset is not None
    total_minutes = int(offset // timedelta(minutes=1))
    sign = "+" if total_minutes >= 0 else "-"
    hours, minutes = divmod(abs(total_minutes), 60)
    return f"{sign}{hours:02d}:{minutes:02d}"


def _raw_records(recording_path: Path) -> list[dict[str, object]]:
    envelope = read_recording(recording_path)
    payload = json.loads(envelope.content)
    assert isinstance(payload, list)
    return payload


def _assert_parsed_matches_raw_recording(
    rows: pl.DataFrame,
    recording_path: Path,
    *,
    expected_differences: pl.Series | None = None,
) -> None:
    raw = _raw_records(recording_path)
    parsed_sorted = rows.sort("time")
    raw_sorted = sorted(raw, key=lambda item: datetime.fromisoformat(str(item["timestamp"])).replace(tzinfo=None))

    expected_df = pl.DataFrame(
        {
            "time": [datetime.fromisoformat(str(item["timestamp"])).replace(tzinfo=None) for item in raw_sorted],
            "time_zone": [_format_offset(datetime.fromisoformat(str(item["timestamp"]))) for item in raw_sorted],
            "value": [None if item["value"] is None else float(item["value"]) for item in raw_sorted],
        },
        schema={"time": pl.Datetime("us"), "time_zone": pl.String, "value": pl.Float64},
    )
    pl_testing.assert_frame_equal(parsed_sorted.select("time", "time_zone", "value"), expected_df)
    if expected_differences is not None:
        expected_diffs = [None if item.get("difference") is None else float(item["difference"]) for item in raw_sorted]
        assert expected_differences.to_list() == expected_diffs


def _fetch_one(
    retained_evidence_root: Path,
    station: str,
    product: str,
    recording_name: str,
    *,
    unit: str,
    equidistance: int | None = None,
    gauge_zero_unit: str | None = None,
    start: str = _RECENT_START,
    end: str = _RECENT_END,
):
    product_id = ProductId(product)
    window = _window(start, end)
    series = source_series(station, product, unit=unit, equidistance=equidistance, gauge_zero_unit=gauge_zero_unit)
    recording_path = retained_evidence_root / _DATA / recording_name
    transport = ReplayTransport([recording_path])
    return (
        execute_planner_fetch(
            PegelOnlineRequestPlanner(),
            "de_pegelonline",
            (station,),
            (product_id,),
            {product_id: (window,)},
            window.bounds,
            config(),
            transport,
            known_series=(series,),
        ),
        series,
        recording_path,
    )


@pytest.mark.recorded("tests/test_data/de_pegelonline_hofkirchen_w_recent.recording.json")
def test_hofkirchen_stage_w_recording_admits_cm_to_m_end_to_end(
    retained_evidence_root, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        "W",
        "de_pegelonline_hofkirchen_w_recent.recording.json",
        unit="cm",
        equidistance=15,
        gauge_zero_unit="m. ü. NHN",
    )
    assert acquired.failed_requests == ()
    rows = acquired.interpretations[0].parsed.rows
    assert rows.height == 288
    assert rows["source_unit"].unique().to_list() == ["cm"]
    _assert_parsed_matches_raw_recording(rows, recording_path)
    outcome = acquired.interpretations[0].parsed.outcomes[0]
    assert outcome.status is OutcomeStatus.SUCCESS
    assert outcome.series_id == series.series_id
    fact = series.facts[0]
    assert admission(fact).factor == 0.01

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport([recording_path]))
    selection = rr.find(
        provider="de_pegelonline",
        station="616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        quantity="stage",
        variant="W",
    )
    result = rr.fetch(selection, start="2026-11-27", end="2026-11-29", cache="bypass")
    assert result.data.height == 288
    assert result.data["unit"].unique().to_list() == ["m"]
    assert result.data["source_unit"].unique().to_list() == ["cm"]
    raw = sorted(_raw_records(recording_path), key=lambda r: str(r["timestamp"]))
    expected_metres = [round(float(r["value"]) / 100.0, 10) for r in raw]
    actual_metres = [round(v, 10) for v in result.data.sort("time")["value"].to_list()]
    assert actual_metres == expected_metres


@pytest.mark.recorded("tests/test_data/de_pegelonline_waltrop_w_mnn_recent.recording.json")
def test_waltrop_stage_w_mnn_recording_keeps_metres_unscaled(
    retained_evidence_root, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "facc5c16-f700-4248-9893-a395bffaf2e4",
        "W",
        "de_pegelonline_waltrop_w_mnn_recent.recording.json",
        unit="m+NN",
        equidistance=1,
    )
    assert acquired.failed_requests == ()
    rows = acquired.interpretations[0].parsed.rows
    assert rows.height == 4320
    assert rows["source_unit"].unique().to_list() == ["m+NN"]
    _assert_parsed_matches_raw_recording(rows, recording_path)
    assert series.facts[0].vertical_reference.value == "above_sea_level"
    assert admission(series.facts[0]).factor == 1.0

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport([recording_path]))
    selection = rr.find(
        provider="de_pegelonline",
        station="facc5c16-f700-4248-9893-a395bffaf2e4",
        quantity="stage",
        variant="W",
    )
    result = rr.fetch(selection, start="2026-11-27", end="2026-11-29", cache="bypass")
    assert result.data.height == 4320
    assert result.data["unit"].unique().to_list() == ["m"]
    assert result.data["source_unit"].unique().to_list() == ["m+NN"]
    raw = sorted(_raw_records(recording_path), key=lambda r: str(r["timestamp"]))
    assert result.data.sort("time")["value"].to_list() == [float(r["value"]) for r in raw]


@pytest.mark.recorded("tests/test_data/de_pegelonline_diemeltalsperre_w_mpnp_recent.recording.json")
def test_diemeltalsperre_stage_w_mpnp_recording_keeps_metres_unscaled(
    retained_evidence_root, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "5cdc6555-87d7-4fcd-834d-cbbe24c9d08b",
        "W",
        "de_pegelonline_diemeltalsperre_w_mpnp_recent.recording.json",
        unit="m+PNP",
        equidistance=15,
        gauge_zero_unit="m. ü. NN",
    )
    assert acquired.failed_requests == ()
    rows = acquired.interpretations[0].parsed.rows
    assert rows.height == 288
    assert rows["source_unit"].unique().to_list() == ["m+PNP"]
    _assert_parsed_matches_raw_recording(rows, recording_path)
    assert series.facts[0].vertical_reference.value == "gauge_zero"
    assert admission(series.facts[0]).factor == 1.0

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport([recording_path]))
    selection = rr.find(
        provider="de_pegelonline",
        station="5cdc6555-87d7-4fcd-834d-cbbe24c9d08b",
        quantity="stage",
        variant="W",
    )
    result = rr.fetch(selection, start="2026-11-27", end="2026-11-29", cache="bypass")
    assert result.data.height == 288
    assert result.data["unit"].unique().to_list() == ["m"]
    assert result.data["source_unit"].unique().to_list() == ["m+PNP"]
    raw = sorted(_raw_records(recording_path), key=lambda r: str(r["timestamp"]))
    assert result.data.sort("time")["value"].to_list() == [float(r["value"]) for r in raw]


@pytest.mark.recorded("tests/test_data/de_pegelonline_hofkirchen_q_recent.recording.json")
def test_hofkirchen_discharge_q_recording(retained_evidence_root) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        "Q",
        "de_pegelonline_hofkirchen_q_recent.recording.json",
        unit="m³/s",
        equidistance=15,
    )
    rows = acquired.interpretations[0].parsed.rows
    assert rows.height == 288
    assert rows["source_unit"].unique().to_list() == ["m³/s"]
    _assert_parsed_matches_raw_recording(rows, recording_path)
    outcome = acquired.interpretations[0].parsed.outcomes[0]
    assert outcome.status is OutcomeStatus.SUCCESS
    assert outcome.series_id == series.series_id


@pytest.mark.recorded("tests/test_data/de_pegelonline_hofkirchen_wt_recent.recording.json")
def test_hofkirchen_water_temperature_wt_recording_is_unresolved_when_empty(retained_evidence_root) -> None:
    """HOFKIRCHEN WT returned no measurements in 2026-11-27..2026-11-29 and stays UNRESOLVED."""
    acquired, series, _ = _fetch_one(
        retained_evidence_root,
        "616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        "WT",
        "de_pegelonline_hofkirchen_wt_recent.recording.json",
        unit="°C",
        equidistance=60,
    )
    parsed = acquired.interpretations[0].parsed
    assert parsed.rows.is_empty()
    assert parsed.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert parsed.outcomes[0].series_id == series.series_id
    assert parsed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE


@pytest.mark.recorded("tests/test_data/de_pegelonline_hofkirchen_trm_recent.recording.json")
def test_hofkirchen_scheduled_stage_trm_recording_captures_difference_in_cm_while_value_converts_to_m(
    retained_evidence_root, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        "TRM",
        "de_pegelonline_hofkirchen_trm_recent.recording.json",
        unit="cm",
        gauge_zero_unit="m. ü. NHN",
    )
    parsed = acquired.interpretations[0].parsed
    assert parsed.rows.height == 12
    sorted_ann = parsed.annotations.observation_tables["de_pegelonline.trm"].rows.sort("time")
    _assert_parsed_matches_raw_recording(
        parsed.rows,
        recording_path,
        expected_differences=sorted_ann["difference"],
    )
    assert parsed.outcomes[0].status is OutcomeStatus.SUCCESS
    assert parsed.outcomes[0].series_id == series.series_id
    assert series.facts[0].frequency.value is None

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport([recording_path]))
    selection = rr.find(
        provider="de_pegelonline",
        station="616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        quantity="stage",
        variant="TRM",
    )
    result = rr.fetch(selection, start="2026-11-27", end="2026-11-29", cache="bypass")
    frame = result.to_polars(annotations="difference").sort("time")
    ann_table = rr.annotations(result)
    assert ann_table is not None
    assert "difference" in result.to_polars(annotations=True).columns
    raw = sorted(
        _raw_records(recording_path), key=lambda r: datetime.fromisoformat(str(r["timestamp"])).replace(tzinfo=None)
    )
    assert frame["time"].to_list() == [datetime.fromisoformat(str(r["timestamp"])).replace(tzinfo=None) for r in raw]
    assert frame["time_zone"].to_list() == [_format_offset(datetime.fromisoformat(str(r["timestamp"]))) for r in raw]
    assert [round(v, 10) for v in frame["value"].to_list()] == [round(float(r["value"]) / 100.0, 10) for r in raw]
    assert frame["difference"].to_list() == [float(r["difference"]) for r in raw]


@pytest.mark.recorded("tests/test_data/de_pegelonline_versen-trennspitze_w_recent.recording.json")
def test_versen_trennspitze_stage_w_recording_second_station(retained_evidence_root) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "0024cc40-d690-468d-84f9-4e9bf45d9108",
        "W",
        "de_pegelonline_versen-trennspitze_w_recent.recording.json",
        unit="cm",
        equidistance=15,
        gauge_zero_unit="m. ü. NHN",
    )
    rows = acquired.interpretations[0].parsed.rows
    assert rows.height == 288
    _assert_parsed_matches_raw_recording(rows, recording_path)
    assert acquired.interpretations[0].parsed.outcomes[0].series_id == series.series_id


@pytest.mark.recorded("tests/test_data/de_pegelonline_tyniste_q_recent.recording.json")
def test_tyniste_discharge_q_recording_second_station(retained_evidence_root) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "04cbc946-8ee9-4521-ac52-557642cad52c",
        "Q",
        "de_pegelonline_tyniste_q_recent.recording.json",
        unit="m³/s",
        equidistance=10,
    )
    rows = acquired.interpretations[0].parsed.rows
    assert rows.height == 421
    _assert_parsed_matches_raw_recording(rows, recording_path)
    assert acquired.interpretations[0].parsed.outcomes[0].series_id == series.series_id


@pytest.mark.recorded("tests/test_data/de_pegelonline_tonning_wt_recent.recording.json")
def test_tonning_water_temperature_wt_recording_second_station(retained_evidence_root) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "00e386ac-e35c-4a6e-80dd-f8cd8a9e7a62",
        "WT",
        "de_pegelonline_tonning_wt_recent.recording.json",
        unit="°C",
        equidistance=1,
    )
    rows = acquired.interpretations[0].parsed.rows
    assert rows.height == 4320
    _assert_parsed_matches_raw_recording(rows, recording_path)
    assert acquired.interpretations[0].parsed.outcomes[0].series_id == series.series_id


@pytest.mark.recorded("tests/test_data/de_pegelonline_rinteln_trm_recent.recording.json")
def test_rinteln_scheduled_stage_trm_recording_second_station_preserves_nulls(retained_evidence_root) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "005dfdae-efcc-410a-bf1c-24096e0c2866",
        "TRM",
        "de_pegelonline_rinteln_trm_recent.recording.json",
        unit="cm",
        gauge_zero_unit="m. ü. NN",
    )
    parsed = acquired.interpretations[0].parsed
    assert parsed.rows.height == 9
    sorted_ann = parsed.annotations.observation_tables["de_pegelonline.trm"].rows.sort("time")
    _assert_parsed_matches_raw_recording(
        parsed.rows,
        recording_path,
        expected_differences=sorted_ann["difference"],
    )
    assert parsed.rows.sort("time")["value"][0] is None
    assert parsed.rows.sort("time")["value"][3] == 157.0
    assert parsed.outcomes[0].status is OutcomeStatus.SUCCESS
    assert parsed.outcomes[0].series_id == series.series_id


@pytest.mark.recorded("tests/test_data/de_pegelonline_schwabelweis_trm-wt_recent.recording.json")
def test_schwabelweis_scheduled_water_temperature_trm_wt_recording_is_unresolved_when_empty(
    retained_evidence_root,
) -> None:
    acquired, series, _ = _fetch_one(
        retained_evidence_root,
        "7644f1d7-3198-4313-9340-abefd459a4f3",
        "TRM_WT",
        "de_pegelonline_schwabelweis_trm-wt_recent.recording.json",
        unit="°C",
    )
    assert acquired.failed_requests == ()
    parsed = acquired.interpretations[0].parsed
    assert parsed.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert parsed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert parsed.outcomes[0].series_id == series.series_id


@pytest.mark.recorded("tests/test_data/de_pegelonline_passau-donau_trm-wt_recent.recording.json")
def test_passau_donau_scheduled_water_temperature_trm_wt_recording_is_unresolved_when_empty(
    retained_evidence_root,
) -> None:
    acquired, series, _ = _fetch_one(
        retained_evidence_root,
        "9f12c405-35ac-4d90-9b7b-023be355867e",
        "TRM_WT",
        "de_pegelonline_passau-donau_trm-wt_recent.recording.json",
        unit="°C",
    )
    assert acquired.failed_requests == ()
    parsed = acquired.interpretations[0].parsed
    assert parsed.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert parsed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert parsed.outcomes[0].series_id == series.series_id


class _CountingTransport:
    """Wraps a transport to count real `send` calls."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.send_count = 0

    def send(self, request):
        self.send_count += 1
        return self._inner.send(request)

    def can_authenticate(self, url: str) -> bool:
        return self._inner.can_authenticate(url)


@pytest.mark.recorded("tests/test_data/de_pegelonline_hofkirchen_q_future-empty.recording.json")
def test_future_window_is_unresolved_and_does_not_poison_cache(
    retained_evidence_root, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        "Q",
        "de_pegelonline_hofkirchen_q_future-empty.recording.json",
        unit="m³/s",
        equidistance=15,
        start="2027-06-01T00:00:00",
        end="2027-06-02T23:59:59.999999",
    )
    assert acquired.failed_requests == ()
    parsed = acquired.interpretations[0].parsed
    assert parsed.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert parsed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert parsed.outcomes[0].series_id == series.series_id

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    counting = _CountingTransport(ReplayTransport([recording_path]))
    monkeypatch.setattr(discovery, "HttpClient", lambda: counting)
    selection = rr.find(provider="de_pegelonline", station="616dd98e-816d-4e17-b8cd-57b163dbc8a2", quantity="discharge")

    first = rr.fetch(selection, start="2027-06-01", end="2027-06-02", cache="reuse")
    assert counting.send_count == 1
    assert first.data.is_empty()

    second = rr.fetch(selection, start="2027-06-01", end="2027-06-02", cache="reuse")
    assert counting.send_count == 2
    assert second.data.is_empty()


@pytest.mark.recorded("tests/test_data/de_pegelonline_hofkirchen_q_expired-empty.recording.json")
def test_expired_window_is_unresolved_and_does_not_poison_cache(
    retained_evidence_root, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    acquired, series, recording_path = _fetch_one(
        retained_evidence_root,
        "616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        "Q",
        "de_pegelonline_hofkirchen_q_expired-empty.recording.json",
        unit="m³/s",
        equidistance=15,
        start="2020-01-01T00:00:00",
        end="2020-01-02T23:59:59.999999",
    )
    assert acquired.failed_requests == ()
    parsed = acquired.interpretations[0].parsed
    assert parsed.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert parsed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert parsed.outcomes[0].series_id == series.series_id

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    counting = _CountingTransport(ReplayTransport([recording_path]))
    monkeypatch.setattr(discovery, "HttpClient", lambda: counting)
    selection = rr.find(provider="de_pegelonline", station="616dd98e-816d-4e17-b8cd-57b163dbc8a2", quantity="discharge")

    first = rr.fetch(selection, start="2020-01-01", end="2020-01-02", cache="reuse")
    assert counting.send_count == 1
    assert first.data.is_empty()

    second = rr.fetch(selection, start="2020-01-01", end="2020-01-02", cache="reuse")
    assert counting.send_count == 2
    assert second.data.is_empty()


@pytest.mark.recorded("tests/test_data/de_pegelonline_hofkirchen_q_recent.recording.json")
def test_covered_observation_store_reuses_cache_without_refetching(
    retained_evidence_root, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`cache="refresh"` populates the observation store so `cache="reuse"` serves with zero HTTP calls."""
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    recording = retained_evidence_root / _DATA / "de_pegelonline_hofkirchen_q_recent.recording.json"
    transport = _CountingTransport(ReplayTransport([recording]))
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    selection = rr.find(provider="de_pegelonline", station="616dd98e-816d-4e17-b8cd-57b163dbc8a2", quantity="discharge")

    first = rr.fetch(selection, start="2026-11-27", end="2026-11-29", cache="refresh")
    assert transport.send_count == 1
    assert first.data.height == 288

    second = rr.fetch(selection, start="2026-11-27", end="2026-11-29", cache="reuse")
    assert transport.send_count == 1
    pl_testing.assert_frame_equal(second.data, first.data)
