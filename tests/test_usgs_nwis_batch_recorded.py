"""Recorded integration tests for genuine USGS multi-station GET batching and pagination."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
import rivretrieve._internal.providers.usgs_nwis.fetch as usgs_fetch
from rivretrieve._internal.source_series import OutcomeStatus
from tests.usgs_modern_recordings import ModernReplay, body

BATCH_DIRECTORY = "tests/test_data/usgs_modern_batch"
FT3_S_TO_M3_S = 0.028316846592
_EXPECTED_FRAME_SCHEMA = {"station_id": pl.String, "time": pl.Datetime("us"), "value": pl.Float64}


def _expected_daily_frame(
    evidence_root: Path,
    names: tuple[str, ...],
    *,
    start_date: str,
    end_date: str,
) -> pl.DataFrame:
    rows: list[dict[str, object]] = []
    for name in names:
        payload = json.loads(body(name, evidence_root=evidence_root, directory=BATCH_DIRECTORY))
        for feature in payload["features"]:
            props = feature["properties"]
            day = str(props["time"])
            if not (start_date <= day <= end_date):
                continue
            location = str(props["monitoring_location_id"])
            rows.append(
                {
                    "station_id": location.removeprefix("USGS-"),
                    "time": datetime.fromisoformat(day),
                    "value": float(Decimal(str(props["value"]))) * FT3_S_TO_M3_S,
                }
            )
    return pl.DataFrame(rows, schema=_EXPECTED_FRAME_SCHEMA).sort("station_id", "time")


def _expected_continuous_frame(
    evidence_root: Path,
    names: tuple[str, ...],
    *,
    start_dt: datetime,
    end_dt: datetime,
) -> pl.DataFrame:
    rows: list[dict[str, object]] = []
    for name in names:
        payload = json.loads(body(name, evidence_root=evidence_root, directory=BATCH_DIRECTORY))
        for feature in payload["features"]:
            props = feature["properties"]
            dt = datetime.fromisoformat(str(props["time"])).replace(tzinfo=None)
            if not (start_dt <= dt <= end_dt):
                continue
            location = str(props["monitoring_location_id"])
            rows.append(
                {
                    "station_id": location.removeprefix("USGS-"),
                    "time": dt,
                    "value": float(Decimal(str(props["value"]))) * FT3_S_TO_M3_S,
                }
            )
    return pl.DataFrame(rows, schema=_EXPECTED_FRAME_SCHEMA).sort("station_id", "time")


def _expected_station_variants(evidence_root: Path, names: tuple[str, ...]) -> dict[str, set[str]]:
    by_station: dict[str, set[str]] = {}
    for name in names:
        payload = json.loads(body(name, evidence_root=evidence_root, directory=BATCH_DIRECTORY))
        for feature in payload["features"]:
            props = feature["properties"]
            station = str(props["monitoring_location_id"]).removeprefix("USGS-")
            by_station.setdefault(station, set()).add(str(props["time_series_id"]))
    return by_station


def _assert_series_attribution(result: object, expected_variants: dict[str, set[str]]) -> None:
    series_df = rr.series(result)  # type: ignore[arg-type]
    data_df: pl.DataFrame = result.data  # type: ignore[attr-defined]
    active_series_ids = set(data_df["series_id"].to_list())
    actual_by_station: dict[str, set[str]] = {}
    variant_by_series_id: dict[str, str] = {}
    for row in series_df.iter_rows(named=True):
        sid = str(row["series_id"])
        variant_by_series_id[sid] = str(row["variant"])
        if sid in active_series_ids:
            actual_by_station.setdefault(str(row["station_id"]), set()).add(str(row["variant"]))
    assert actual_by_station == expected_variants
    for outcome in result.outcomes:  # type: ignore[attr-defined]
        if outcome.status == OutcomeStatus.SUCCESS:
            assert outcome.series_id in active_series_ids
            assert variant_by_series_id[outcome.series_id] in expected_variants[outcome.station_id]


@pytest.mark.recorded(BATCH_DIRECTORY)
def test_recorded_daily_batch_default_single_get_serves_active_and_absent_stations(
    monkeypatch: pytest.MonkeyPatch,
    retained_evidence_root: Path,
) -> None:
    replay = ModernReplay(
        "daily-batch-default-p00",
        evidence_root=retained_evidence_root,
        directory=BATCH_DIRECTORY,
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    selection = rr.pick(
        rr.find(provider="usgs_nwis", quantity="discharge", frequency="P1D", statistic="mean"),
        station=["01013500", "01022500", "01030500", "01010100"],
    )
    result = rr.fetch(selection, start="2023-06-01", end="2023-06-07", cache="bypass", on_issue="raise")

    assert len(replay.calls) == 1
    assert result.issues == ()
    assert result.data.height == 21
    by_station = {o.station_id: o.status for o in result.outcomes}
    assert by_station == {
        "01013500": OutcomeStatus.SUCCESS,
        "01022500": OutcomeStatus.SUCCESS,
        "01030500": OutcomeStatus.SUCCESS,
        "01010100": OutcomeStatus.EMPTY,
    }
    _assert_series_attribution(result, _expected_station_variants(retained_evidence_root, ("daily-batch-default-p00",)))
    actual = result.data.select("station_id", "time", "value").sort("station_id", "time")
    expected = _expected_daily_frame(
        retained_evidence_root,
        ("daily-batch-default-p00",),
        start_date="2023-06-01",
        end_date="2023-06-07",
    )
    pl_testing.assert_frame_equal(actual, expected)


@pytest.mark.recorded(BATCH_DIRECTORY)
def test_recorded_continuous_batch_multipage_handles_page_boundary_transition(
    monkeypatch: pytest.MonkeyPatch,
    retained_evidence_root: Path,
) -> None:
    names = (
        "continuous-batch-multipage-p00",
        "continuous-batch-multipage-p01",
        "continuous-batch-multipage-p02",
    )
    replay = ModernReplay(
        *names,
        evidence_root=retained_evidence_root,
        directory=BATCH_DIRECTORY,
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    selection = rr.pick(
        rr.find(provider="usgs_nwis", quantity="discharge", statistic="instantaneous"),
        station=["01467048", "01649500"],
    )
    result = rr.fetch(
        selection,
        start="2023-06-01T00:00:00",
        end="2023-06-01T23:59:59",
        policy=rr.RequestPolicy(services={"usgs_nwis.waterdata": rr.ServicePolicyOverride(page_size=1200)}),
        cache="bypass",
        on_issue="raise",
    )

    assert len(replay.calls) == 3
    assert result.issues == ()
    assert result.data.height == 576
    assert set(result.data["time_zone"].to_list()) == {"+00:00"}
    assert {o.station_id: o.status for o in result.outcomes} == {
        "01467048": OutcomeStatus.SUCCESS,
        "01649500": OutcomeStatus.SUCCESS,
    }
    _assert_series_attribution(result, _expected_station_variants(retained_evidence_root, names))
    actual = result.data.select("station_id", "time", "value").sort("station_id", "time")
    expected = _expected_continuous_frame(
        retained_evidence_root,
        names,
        start_dt=datetime(2023, 6, 1, 0, 0, 0),
        end_dt=datetime(2023, 6, 1, 23, 59, 59),
    )
    pl_testing.assert_frame_equal(actual, expected)


@pytest.mark.recorded(BATCH_DIRECTORY)
def test_recorded_daily_batch_multipage_interleaved_attribution_matches_raw_features(
    monkeypatch: pytest.MonkeyPatch,
    retained_evidence_root: Path,
) -> None:
    names = (
        "daily-batch-multipage-p00",
        "daily-batch-multipage-p01",
        "daily-batch-multipage-p02",
    )
    replay = ModernReplay(
        *names,
        evidence_root=retained_evidence_root,
        directory=BATCH_DIRECTORY,
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
    # Keep all 3 stations in one multi-page GET batch against small forced page_size=6 despite the 5-day padded window.
    monkeypatch.setattr(usgs_fetch, "_estimated_rows", lambda *_: 1)

    selection = rr.pick(
        rr.find(provider="usgs_nwis", quantity="discharge", frequency="P1D", statistic="mean"),
        station=["01013500", "01022500", "01030500"],
    )
    result = rr.fetch(
        selection,
        start="2023-06-01",
        end="2023-06-01",
        policy=rr.RequestPolicy(services={"usgs_nwis.waterdata": rr.ServicePolicyOverride(page_size=6)}),
        cache="bypass",
        on_issue="raise",
    )

    assert len(replay.calls) == 3
    assert result.issues == ()
    assert result.data.height == 3
    assert {o.station_id: o.status for o in result.outcomes} == {
        "01013500": OutcomeStatus.SUCCESS,
        "01022500": OutcomeStatus.SUCCESS,
        "01030500": OutcomeStatus.SUCCESS,
    }
    _assert_series_attribution(result, _expected_station_variants(retained_evidence_root, names))
    actual = result.data.select("station_id", "time", "value").sort("station_id", "time")
    expected = _expected_daily_frame(
        retained_evidence_root,
        names,
        start_date="2023-06-01",
        end_date="2023-06-01",
    )
    pl_testing.assert_frame_equal(actual, expected)


@pytest.mark.recorded(BATCH_DIRECTORY)
def test_recorded_daily_batch_with_absent_station_waits_for_full_page_chain(
    monkeypatch: pytest.MonkeyPatch,
    retained_evidence_root: Path,
) -> None:
    names = ("daily-batch-with-absent-p00", "daily-batch-with-absent-p01")
    replay = ModernReplay(
        *names,
        evidence_root=retained_evidence_root,
        directory=BATCH_DIRECTORY,
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
    # Keep both stations in one multi-page GET batch against forced page_size=3 despite the 5-day padded window.
    monkeypatch.setattr(usgs_fetch, "_estimated_rows", lambda *_: 1)

    selection = rr.pick(
        rr.find(provider="usgs_nwis", quantity="discharge", frequency="P1D", statistic="mean"),
        station=["01013500", "01010100"],
    )
    result = rr.fetch(
        selection,
        start="2023-06-01",
        end="2023-06-01",
        policy=rr.RequestPolicy(services={"usgs_nwis.waterdata": rr.ServicePolicyOverride(page_size=3)}),
        cache="bypass",
        on_issue="raise",
    )

    assert len(replay.calls) == 2
    assert result.issues == ()
    assert result.data.height == 1
    assert set(result.data["station_id"].to_list()) == {"01013500"}
    outcomes = {o.station_id: o for o in result.outcomes}
    assert outcomes["01013500"].status == OutcomeStatus.SUCCESS
    assert outcomes["01010100"].status == OutcomeStatus.EMPTY
    assert len(outcomes["01010100"].calls) == 2
    _assert_series_attribution(result, _expected_station_variants(retained_evidence_root, names))
    actual = result.data.select("station_id", "time", "value").sort("station_id", "time")
    expected = _expected_daily_frame(
        retained_evidence_root,
        names,
        start_date="2023-06-01",
        end_date="2023-06-01",
    )
    pl_testing.assert_frame_equal(actual, expected)
