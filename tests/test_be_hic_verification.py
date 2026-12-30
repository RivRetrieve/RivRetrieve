"""Recorded Step 6 public verification replay for Belgium (Flanders) Waterinfo HIC (``be_hic``)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.recordings import ReplayTransport
from rivretrieve._internal.selection import _Selection
from rivretrieve._internal.source_series import OutcomeStatus
from tests.test_be_hic_retrieval_recorded import _envelope_from_capture

_SCOPE = "maintenance/observations/be_hic/retrieval"

_GRDC_SPECS: tuple[tuple[str, str, int, int], ...] = (
    ("grdc-01-den12a-q-2000-2022", "den12a-1066", 8038, 17),
    ("grdc-02-bos05m-q-2000-2022", "bos05m-1066", 7790, 163),
    ("grdc-03-his-lei11a-q-2000-2022", "HIS_lei11a-1066", 8208, 89),
    ("grdc-04-lei11m-q-2000-2022", "lei11m-1066", 8401, 82),
    ("grdc-05-dem02a-q-2000-2022", "dem02a-1066", 8401, 0),
    ("grdc-06-dem04a-q-2000-2022", "dem04a-1066", 8401, 0),
    ("grdc-07-zen03a-q-2000-2022", "zen03a-1066", 8401, 4),
)

_DEEP_SPECS: tuple[tuple[str, str, str, str, str, int, int, datetime], ...] = (
    (
        "deep-01-dem02a-qdag-1968-1969",
        "dem02a-1066",
        "discharge_daily_mean",
        "1968-01-01",
        "1969-12-31",
        366,
        0,
        datetime(1968, 12, 31),
    ),
    (
        "deep-02-maa9999-qcalc-1911-1912",
        "maa-9999",
        "discharge_daily_mean",
        "1911-01-01",
        "1912-12-31",
        458,
        1,
        datetime(1911, 10, 1),
    ),
    (
        "deep-03-zes21a-hwlw-1888-1889",
        "zes21a-1066",
        "stage_tidal_high_low",
        "1888-01-01",
        "1889-12-31",
        2825,
        394,
        datetime(1888, 1, 1, 5, 0),
    ),
    (
        "deep-04-dem02a-hdag-1985-1986",
        "dem02a-1066",
        "stage_daily_mean",
        "1985-01-01",
        "1986-12-31",
        730,
        0,
        datetime(1985, 1, 1),
    ),
    (
        "deep-05-zes19a-wt-2001",
        "zes19a-SF-B-1066",
        "water_temperature_high_resolution",
        "2001-01-01",
        "2001-01-07T23:59:59",
        1007,
        11,
        datetime(2001, 1, 1, 0, 10),
    ),
)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _select(station: str, product_id: str) -> _Selection:
    sel = rr.find(provider="be_hic", station=station)
    sids = rr.as_frame(sel).filter(pl.col("product_id") == product_id)["series_id"].to_list()
    assert len(sids) == 1
    picked = rr.pick(sel, series_id=sids)
    assert isinstance(picked, _Selection)
    return picked


@pytest.mark.recorded(_SCOPE)
def test_recorded_step6_grdc_cohort_and_deep_historical_reach_replay_public(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    slugs = (*(row[0] for row in _GRDC_SPECS), *(row[0] for row in _DEEP_SPECS))
    replay = ReplayTransport(
        tuple(_envelope_from_capture(retained_evidence_root, slug, subdir="verification/web") for slug in slugs)
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    for _, station, expected_rows, expected_nulls in _GRDC_SPECS:
        res = rr.fetch(
            _select(station, "discharge_daily_mean"),
            start="2000-01-01",
            end="2022-12-31",
            cache="bypass",
        )
        assert res.data.height == expected_rows
        assert res.data["value"].null_count() == expected_nulls
        assert res.data["time_zone"].unique().to_list() == ["+01:00"]
        assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS]

    for _, station, pid, start, end, expected_rows, expected_nulls, first_ts in _DEEP_SPECS:
        res = rr.fetch(_select(station, pid), start=start, end=end, cache="bypass")
        assert res.data.height == expected_rows
        assert res.data["value"].null_count() == expected_nulls
        assert res.data.sort("time")["time"][0] == first_ts
        assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS]
