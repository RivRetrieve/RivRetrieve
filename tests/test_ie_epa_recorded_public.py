"""Public replay of genuine Ireland EPA HydroNet (``ie_epa``) files through ``rr.find`` and ``rr.fetch``.

The files are retained captures of 2026-12-01 in ``ie_epa-verification-2026-12-01-v1``. Expected
rows below were read from the captured CSV members by hand, not computed with the provider code.
Each download is served with the retrieval time its receipt records, so the recent-days cut is
fixed at that capture.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.providers.ie_epa.annotations import IE_EPA_OBSERVATION_SCHEMA, IE_EPA_STATION_DATUM_SCHEMA
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

SCOPE = "maintenance/observations/ie_epa/retrieval"
BASE = "https://epawebapp.epa.ie/Hydronet/output/internet/stations"
# Receipt time of every capture in the collection (all on 2026-12-01, 13:30-13:41 UTC).
CAPTURE_DAY = date(2026, 12, 1)

pytestmark = [pytest.mark.usefixtures("reuse_packaged_catalogues"), pytest.mark.recorded(SCOPE)]


class HydroNetReplay:
    """Serve retained HydroNet captures by URL; a ``404`` capture fails as the live transport does."""

    def __init__(self, root: Path) -> None:
        self.captures: dict[str, Path] = {}
        for receipt in (root / SCOPE / "web").rglob("*.receipt.json"):
            url = json.loads(receipt.read_text())["url"]
            assert url not in self.captures, url
            self.captures[url] = receipt
        self.urls: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        assert not request.params
        self.urls.append(request.url)
        receipt_path = self.captures[request.url]
        receipt = json.loads(receipt_path.read_text())
        response = TransportResponse(
            content=receipt_path.with_name(receipt["recording_id"] + ".body").read_bytes(),
            status_code=receipt["http_status"],
            retrieved_at=datetime.fromisoformat(receipt["retrieved_at"]).astimezone(UTC),
            content_type=receipt["media_type"],
            url=request.url,
            request_parameters={},
        )
        if response.status_code != 200:
            raise TransportFailure(
                request, TransportFailureReason.HTTP_STATUS, 1, status_code=response.status_code, response=response
            )
        return response


class ForbidSend:
    def send(self, request: TransportRequest) -> TransportResponse:
        raise AssertionError(f"store reuse must not download: {request.url}")


@pytest.fixture
def replay(retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> HydroNetReplay:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    transport = HydroNetReplay(retained_evidence_root)
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)
    return transport


def _select(station: str, product: str, variant: str | None = None) -> rr.Selection:
    selected = rr.find(provider="ie_epa", station=station)
    frame = rr.as_frame(selected).filter(pl.col("product_id") == product)
    if variant is not None:
        frame = frame.filter(pl.col("variant") == variant)
    series_ids = frame["series_id"].unique().to_list()
    assert len(series_ids) == 1
    return rr.pick(selected, series_id=series_ids)


def _rows(result) -> list[tuple]:
    return result.data.sort("time", "time_zone").select("time", "time_zone", "value").rows()


def _problems(result) -> list[str]:
    return [issue.code for issue in result.issues if issue.severity != "info"]


# --------------------------------------------------------------------------- identities, time and values


def test_daily_files_keep_values_with_each_rows_own_clock_offset(replay: HydroNetReplay) -> None:
    # DUB/10003 Laragh: UK double summer time (+02:00) in 1947, summer time and GMT around it.
    stage = _select("10003", "stage_daily")
    result = rr.fetch(stage, start="1947-04-12", end="1947-04-15", cache="bypass")
    assert _problems(result) == []
    assert _rows(result) == [
        (datetime(1947, 4, 12, 1), "+01:00", 127.800),
        (datetime(1947, 4, 13, 1), "+01:00", 127.728),
        (datetime(1947, 4, 14, 2), "+02:00", 127.672),
        (datetime(1947, 4, 15, 2), "+02:00", 127.636),
    ]
    assert replay.urls == [f"{BASE}/DUB/10003/S/complete_daymean.zip"]

    # The day definition is the GMT day: every label is midnight UTC (naive UTC after ``to_utc``).
    assert rr.to_utc(result).data["time"].to_list() == [datetime(1947, 4, d) for d in range(12, 16)]

    # One series, with one fact segment per clock offset.
    (series,) = result.source_series
    assert series.series_id == stage.series[0].series_id
    assert series.station_id == "10003" and series.product_id == "stage_daily"
    by_offset = {fact.time_zone.value: fact.facts_id for fact in series.facts}
    assert set(by_offset) == {"+00:00", "+01:00", "+02:00"}
    assert result.data.select("time_zone", "facts_id").unique().sort("time_zone").rows() == [
        ("+01:00", by_offset["+01:00"]),
        ("+02:00", by_offset["+02:00"]),
    ]
    assert result.data["unit"].unique().to_list() == ["m"]
    assert (
        rr.annotations(result, schema=IE_EPA_OBSERVATION_SCHEMA.schema_id)["quality_code_name"].to_list()
        == ["Good"] * 4
    )

    # Discharge across GMT in January 1946 and double summer time in August 1947.
    discharge = rr.fetch(_select("10003", "discharge_daily"), start="1946-01-05", end="1946-01-05", cache="bypass")
    assert _rows(discharge) == [(datetime(1946, 1, 5), "+00:00", 2.66)]
    assert discharge.data["unit"].unique().to_list() == ["m3/s"]
    summer = rr.fetch(_select("10003", "discharge_daily"), start="1947-08-10", end="1947-08-10", cache="bypass")
    assert _rows(summer) == [(datetime(1947, 8, 10, 2), "+02:00", 1.31)]


def test_stage_15min_repeated_autumn_hour_keeps_both_copies_and_both_variants(replay: HydroNetReplay) -> None:
    # KIK/16121 2026-10-25: labels 01:00-01:45 appear twice; the first copy is +01:00.
    found = rr.find(provider="ie_epa", station="16121")
    ids = rr.as_frame(found).filter(pl.col("product_id") == "stage_15min")["series_id"].unique().to_list()
    selection = rr.pick(found, series_id=ids)
    result = rr.fetch(selection, start="2026-10-25T00:45:00", end="2026-10-25T02:00:00", cache="bypass")
    assert _problems(result) == []
    assert len(replay.urls) == 1
    variants = dict(rr.series(selection).select("series_id", "variant").unique().iter_rows())
    frame = result.data.with_columns(pl.col("series_id").replace_strict(variants).alias("variant"))
    utc = rr.to_utc(result).data.with_columns(pl.col("series_id").replace_strict(variants).alias("variant"))

    relative = sorted(
        frame.filter(pl.col("variant") == "relative").select("time", "time_zone", "value").rows(),
        key=lambda row: row[0] - timedelta(hours=int(row[1][1:3])),
    )
    absolute_utc = utc.filter(pl.col("variant") == "absolute").sort("time").select("time", "value").rows()
    assert relative == [
        (datetime(2026, 10, 25, 0, 45), "+01:00", 1.414),
        (datetime(2026, 10, 25, 1, 0), "+01:00", 1.388),
        (datetime(2026, 10, 25, 1, 15), "+01:00", 1.361),
        (datetime(2026, 10, 25, 1, 30), "+01:00", 1.331),
        (datetime(2026, 10, 25, 1, 45), "+01:00", 1.299),
        (datetime(2026, 10, 25, 1, 0), "+00:00", 1.267),
        (datetime(2026, 10, 25, 1, 15), "+00:00", 1.238),
        (datetime(2026, 10, 25, 1, 30), "+00:00", 1.206),
        (datetime(2026, 10, 25, 1, 45), "+00:00", 1.178),
        (datetime(2026, 10, 25, 2, 0), "+00:00", 1.149),
    ]
    start = datetime(2026, 10, 24, 23, 45)
    absolute = (59.922, 59.896, 59.869, 59.839, 59.807, 59.775, 59.746, 59.714, 59.686, 59.657)
    assert absolute_utc == [(start + timedelta(minutes=15 * n), value) for n, value in enumerate(absolute)]

    codes = rr.annotations(result, schema=IE_EPA_OBSERVATION_SCHEMA.schema_id)
    assert codes["quality_code_name"].unique().to_list() == ["Unchecked"]
    assert codes.height == 20
    datum = rr.annotations(result, schema=IE_EPA_STATION_DATUM_SCHEMA.schema_id)
    assert datum["station_gauge_datum_unit"].to_list() == ["m OD Malin (OSGM15)"]


def test_discharge_15min_keeps_values_codes_and_both_copies_of_the_repeated_hour(replay: HydroNetReplay) -> None:
    # KIK/16121 Q/complete_15min (Cmd.Base: Value, Quality Code Name), read by hand from the file.
    selection = _select("16121", "discharge_15min")
    autumn = rr.fetch(selection, start="2026-10-25T00:45:00", end="2026-10-25T02:00:00", cache="bypass")
    summer = rr.fetch(selection, start="2026-09-20T10:00:00", end="2026-09-20T11:00:00", cache="bypass")
    assert _problems(autumn) == [] and _problems(summer) == []
    assert replay.urls == [f"{BASE}/KIK/16121/Q/complete_15min.zip"] * 2

    (series,) = autumn.source_series
    assert series.series_id == selection.series[0].series_id
    assert (series.station_id, series.product_id, series.variant) == ("16121", "discharge_15min", None)
    assert autumn.data["unit"].unique().to_list() == ["m3/s"]
    assert autumn.data["series_id"].unique().to_list() == [series.series_id]

    def rows_with_codes(result) -> list[tuple]:
        codes = rr.annotations(result, schema=IE_EPA_OBSERVATION_SCHEMA.schema_id).select(
            "time", "time_zone", "quality_code_name"
        )
        joined = result.data.join(codes, on=["time", "time_zone"], how="left", validate="1:1")
        return sorted(
            joined.select("time", "time_zone", "value", "quality_code_name").rows(),
            key=lambda row: row[0] - timedelta(hours=int(row[1][1:3])),
        )

    first, second = "+01:00", "+00:00"
    assert rows_with_codes(autumn) == [
        (datetime(2026, 10, 25, 0, 45), first, 5.49, "Unchecked"),
        (datetime(2026, 10, 25, 1, 0), first, 5.36, "Unchecked"),
        (datetime(2026, 10, 25, 1, 15), first, 5.22, "Unchecked"),
        (datetime(2026, 10, 25, 1, 30), first, 5.07, "Unchecked"),
        (datetime(2026, 10, 25, 1, 45), first, 4.91, "Unchecked"),
        (datetime(2026, 10, 25, 1, 0), second, 4.74, "Unchecked"),
        (datetime(2026, 10, 25, 1, 15), second, 4.59, "Unchecked"),
        (datetime(2026, 10, 25, 1, 30), second, 4.43, "Unchecked"),
        (datetime(2026, 10, 25, 1, 45), second, 4.29, "Unchecked"),
        (datetime(2026, 10, 25, 2, 0), second, 4.14, "Unchecked"),
    ]
    # Codes change row by row; each stays on its own reading.
    assert rows_with_codes(summer) == [
        (datetime(2026, 9, 20, 10, 0), first, 0.017, "Extrapolated"),
        (datetime(2026, 9, 20, 10, 15), first, 0.017, "Extrapolated"),
        (datetime(2026, 9, 20, 10, 30), first, 0.018, "Good"),
        (datetime(2026, 9, 20, 10, 45), first, 0.018, "Good"),
        (datetime(2026, 9, 20, 11, 0), first, 0.016, "Extrapolated"),
    ]


def test_spring_clock_change_skips_the_missing_hour(replay: HydroNetReplay) -> None:
    result = rr.fetch(
        _select("16121", "stage_15min", "absolute"), start="2026-03-29T00:30:00", end="2026-03-29T02:15:00"
    )
    # Labels 01:00-01:45 do not exist that night; 02:00 (+01:00) follows 00:45 (+00:00).
    assert rr.to_utc(result).data.sort("time").select("time", "value").rows() == [
        (datetime(2026, 3, 29, 0, 30), 58.945),
        (datetime(2026, 3, 29, 0, 45), 58.945),
        (datetime(2026, 3, 29, 1, 0), 58.945),
        (datetime(2026, 3, 29, 1, 15), 58.945),
    ]
    assert result.data.sort("time").select("time", "time_zone").rows() == [
        (datetime(2026, 3, 29, 0, 30), "+00:00"),
        (datetime(2026, 3, 29, 0, 45), "+00:00"),
        (datetime(2026, 3, 29, 2, 0), "+01:00"),
        (datetime(2026, 3, 29, 2, 15), "+01:00"),
    ]


# --------------------------------------------------------------------------- coverage outcomes


def test_recent_days_cut_uses_the_download_date(replay: HydroNetReplay) -> None:
    # CAS/32012 Q, downloaded 2026-12-01: rows for 2026-11-30 (19) and 2026-12-01 (22.4) are withheld.
    selection = _select("32012", "discharge_daily")
    result = rr.fetch(selection, start="2026-11-27", end="2026-12-01", cache="bypass", on_issue="ignore")
    assert _rows(result) == [
        (datetime(2026, 11, 27), "+00:00", 10.0),
        (datetime(2026, 11, 28), "+00:00", 8.85),
        (datetime(2026, 11, 29), "+00:00", 9.42),
    ]
    unresolved = [o for o in result.outcomes if o.status is OutcomeStatus.UNRESOLVED and o.window.start.year == 2026]
    assert unresolved and all(o.window.start.date() == date(2026, 11, 30) for o in unresolved)
    assert all("download date and the day before" in o.reason for o in unresolved)
    assert {o.retrieved_at.date() for o in result.outcomes} == {CAPTURE_DAY}


def test_empty_valueless_and_missing_files(replay: HydroNetReplay) -> None:
    # `#Rows;0` (MON/37016 Q): nothing covered, nothing returned.
    empty = rr.fetch(_select("37016", "discharge_daily"), start="2000-01-01", end="2000-12-31", on_issue="ignore")
    assert empty.data.is_empty()
    assert {o.status for o in empty.outcomes} == {OutcomeStatus.UNRESOLVED}
    assert all("no rows" in o.reason for o in empty.outcomes)

    # CAS/32004 Q: rows without values after 1980-04-18 are unmeasured slots in a covered window.
    valueless = rr.fetch(_select("32004", "discharge_daily"), start="2022-01-01", end="2022-12-31", on_issue="ignore")
    assert valueless.data.is_empty()
    # One covered-but-empty and one unresolved outcome per clock-offset segment; the covered part
    # ends with the last row's GMT day (2022-11-02) in each segment's own labels.
    outcomes = sorted((o.status.value, o.window.start, o.window.end) for o in valueless.outcomes)
    eod = timedelta(days=1, microseconds=-1)
    assert outcomes == sorted(
        [("empty", datetime(2022, 1, 1, h), datetime(2022, 11, 2, h) + eod) for h in (0, 1, 2)]
        + [("unresolved", datetime(2022, 11, 3, h), datetime(2022, 12, 31, h) + eod) for h in (0, 1, 2)]
    )
    slots = rr.annotations(valueless, schema=IE_EPA_OBSERVATION_SCHEMA.schema_id)
    assert slots.height == 306  # 2022-01-01 .. 2022-11-02, the last row
    assert not slots["measured"].any()
    assert slots["quality_code_name"].unique().to_list() == [""]

    # Before the first row (1950-06-14) is covered with no observations.
    before = rr.fetch(_select("32004", "discharge_daily"), start="1949-01-01", end="1949-12-31", on_issue="ignore")
    assert before.data.is_empty()
    assert {o.status for o in before.outcomes} == {OutcomeStatus.EMPTY}

    # An unlisted file (ATH/25046 lists no Q files) is a failed request, never an empty answer.
    missing = rr.fetch(_select("25046", "discharge_daily"), start="2020-01-01", end="2020-12-31", on_issue="ignore")
    assert missing.data.is_empty()
    assert {o.status for o in missing.outcomes} == {OutcomeStatus.FAILED}
    assert "source.http_not_found" in {issue.code for issue in missing.issues}


# --------------------------------------------------------------------------- store reuse


@pytest.mark.parametrize(
    ("station", "product", "variant", "start", "end", "rows"),
    [
        # Active file, newest covered date 2026-11-29 in the +00:00 segment.
        ("32012", "discharge_daily", None, "2026-11-20", "2026-11-29", 10),
        # Stopped daily file whose last row (2024-07-03 01:00) is in the +01:00 segment.
        ("24045", "discharge_daily", None, "2024-06-24", "2024-07-03", 10),
        # Stopped 15-minute file whose last row (2024-07-03 16:15 +01:00) is 15:15 UTC. A request
        # ending at 15:15 is covered in both segments; one ending at 16:15 is not, because the
        # +00:00 segment reads 15:15-16:15 as labels after the file's last instant.
        ("24045", "stage_15min", "relative", "2024-07-03T12:00:00", "2024-07-03T15:15:00", 14),
    ],
)
def test_store_answers_a_repeat_request_ending_on_the_last_covered_label(
    replay: HydroNetReplay,
    monkeypatch: pytest.MonkeyPatch,
    station: str,
    product: str,
    variant: str | None,
    start: str,
    end: str,
    rows: int,
) -> None:
    """A repeat request ending on the newest covered label is answered from the store.

    The two daily cases are the regression for the #1104 review: they download again if each
    offset segment's coverage does not end at its own label. The 15-minute case pins that a
    request ending at a stopped file's last instant is covered in both segments.
    """
    selection = _select(station, product, variant)
    first = rr.fetch(selection, start=start, end=end, cache="reuse", on_issue="ignore")
    assert first.data.height == rows
    assert len(replay.urls) == 1
    monkeypatch.setattr(discovery, "HttpClient", ForbidSend)
    again = rr.fetch(selection, start=start, end=end, cache="reuse")
    assert_frame_equal(again.data, first.data)
    assert again.provenance.served_intervals


def test_cache_status_audit_and_bundle_round_trip(replay: HydroNetReplay, monkeypatch, tmp_path) -> None:
    found = rr.find(provider="ie_epa", station="16121")
    ids = rr.as_frame(found).filter(pl.col("product_id").is_in(["stage_daily", "stage_15min"]))["series_id"]
    selection = rr.pick(found, series_id=ids.unique().to_list())
    fetched = rr.fetch(selection, start="2026-10-24", end="2026-10-26", cache="reuse", receipts=True)
    assert _problems(fetched) == []
    assert fetched.data["series_id"].n_unique() == 3
    assert len(replay.urls) == 2

    assert fetched.data.height == 587  # 3 daily rows, 2 x 292 fifteen-minute rows (one repeated hour)
    status = rr.cache_status("ie_epa")
    assert status.presence.value == "present"
    assert dict(status.partition_row_counts) == {
        "product=stage_15min/year=2026": 584,
        "product=stage_daily/year=2026": 3,
    }
    # One established interval per series and clock-offset segment, from this download only.
    assert len(status.coverage) == 9
    assert {(c.series_id, c.facts_ids) for c in status.coverage} == {
        (s.series_id, (f.facts_id,)) for s in fetched.source_series for f in s.facts
    }
    assert {c.retrieved_at.date() for c in status.coverage} == {CAPTURE_DAY}
    audit = rr.audit_cache("ie_epa")
    assert (audit.partitions_checked, audit.rows_checked) == (2, 587)

    monkeypatch.setattr(discovery, "HttpClient", ForbidSend)
    stored = rr.fetch(selection, start="2026-10-24", end="2026-10-26", cache="reuse", receipts=True)
    assert_frame_equal(stored.data, fetched.data)
    bundle = tmp_path / "ie_epa.rrbundle"
    bundle.write_bytes(rr.to_bundle(stored))
    restored = rr.from_bundle(bundle.read_bytes())
    assert_frame_equal(restored.data, stored.data)
    assert restored.source_series == stored.source_series
    assert restored.outcomes == stored.outcomes
    assert restored.inventories == stored.inventories
    assert_frame_equal(
        rr.annotations(restored, schema=IE_EPA_OBSERVATION_SCHEMA.schema_id),
        rr.annotations(stored, schema=IE_EPA_OBSERVATION_SCHEMA.schema_id),
    )
    # The datum label is an ie_epa series annotation that the shared enrolment (discharge) never carries.
    datum = rr.annotations(restored, schema=IE_EPA_STATION_DATUM_SCHEMA.schema_id)
    assert_frame_equal(datum, rr.annotations(stored, schema=IE_EPA_STATION_DATUM_SCHEMA.schema_id))
    assert datum["station_gauge_datum_unit"].to_list() == ["m OD Malin (OSGM15)"] * 2


# --------------------------------------------------------------------------- historical reach


def test_oldest_records_are_reachable(replay: HydroNetReplay) -> None:
    # COR/21001: relative 15-minute stage from 1942-10-10 12:00 (+01:00); the first row is empty.
    first = rr.fetch(
        _select("21001", "stage_15min", "relative"), start="1942-10-10", end="1942-10-10T12:30:00", cache="bypass"
    )
    assert _rows(first) == [
        (datetime(1942, 10, 10, 12, 0), "+01:00", 0.585),
        (datetime(1942, 10, 10, 12, 15), "+01:00", 0.585),
        (datetime(1942, 10, 10, 12, 30), "+01:00", 0.585),
    ]
    # Its daily stage file has rows from 1942 but no value before 1987-04-28.
    daily = rr.fetch(_select("21001", "stage_daily"), start="1942-10-10", end="1987-04-28", cache="bypass")
    assert _rows(daily) == [(datetime(1987, 4, 28, 1), "+01:00", 48.901)]

    # DUB/10003: the first daily discharge (1945-07-25) and the first daily stage (1945-07-26).
    discharge = rr.fetch(_select("10003", "discharge_daily"), start="1945-07-01", end="1945-07-25", cache="bypass")
    assert _rows(discharge) == [(datetime(1945, 7, 25, 1), "+01:00", 1.6)]
    stage = rr.fetch(_select("10003", "stage_daily"), start="1945-07-01", end="1945-07-27", cache="bypass")
    assert _rows(stage) == [
        (datetime(1945, 7, 26, 1), "+01:00", 127.437),
        (datetime(1945, 7, 27, 1), "+01:00", 127.392),
    ]


# --------------------------------------------------------------------------- 15-minute against daily


def _time_weighted_utc_days(result, series_id: str) -> dict[date, tuple[float, bool]]:
    """Linear time-weighted means over each 00:00-24:00 UTC day; empty rows break the line."""
    rows = rr.to_utc(result).data.filter(pl.col("series_id") == series_id)
    slots = rr.annotations(result, schema=IE_EPA_OBSERVATION_SCHEMA.schema_id).filter(
        (pl.col("series_id") == series_id) & ~pl.col("measured")
    )
    gaps = [label - timedelta(hours=int(zone[1:3])) for label, zone in slots.select("time", "time_zone").iter_rows()]
    events = sorted(
        [(t.replace(tzinfo=None), v) for t, v in rows.select("time", "value").iter_rows()] + [(t, None) for t in gaps],
        key=lambda item: (item[0], item[1] is None),
    )
    integral: dict[date, float] = defaultdict(float)
    covered: dict[date, float] = defaultdict(float)
    previous = None
    for instant, value in events:
        if value is None:
            previous = None
            continue
        if previous is not None:
            (t0, v0), t1 = previous, instant
            cursor = t0
            while cursor < t1:
                stop = min(t1, datetime.combine(cursor.date() + timedelta(days=1), datetime.min.time()))
                a, b = (cursor - t0) / (t1 - t0), (stop - t0) / (t1 - t0)
                seconds = (stop - cursor).total_seconds()
                integral[cursor.date()] += (v0 + (value - v0) * (a + b) / 2) * seconds
                covered[cursor.date()] += seconds
                cursor = stop
        previous = (instant, value)
    return {day: (integral[day] / covered[day], covered[day] == 86400) for day in covered}


@pytest.mark.parametrize(
    ("station", "compared", "matched"),
    [
        ("22007", 10037, 10037),  # 1945-2008, including 1946-47 double summer time
        ("10003", 12913, 12911),
        ("16121", 5493, 5031),
    ],
)
def test_published_daily_stage_is_the_utc_day_mean_of_15min_absolute_stage(
    replay: HydroNetReplay, station: str, compared: int, matched: int
) -> None:
    """A wrong clock offset on 15-minute rows would move readings into the wrong UTC day."""
    fifteen = rr.fetch(_select(station, "stage_15min", "absolute"), start="1940-01-01", end="2026-12-01")
    daily = rr.fetch(_select(station, "stage_daily"), start="1940-01-01", end="2026-12-01", on_issue="ignore")
    means = _time_weighted_utc_days(fifteen, fifteen.data["series_id"][0])
    published = rr.to_utc(daily).data.select(pl.col("time").dt.date(), "value").rows()
    full = [(means[day][0], value) for day, value in published if day in means and means[day][1]]
    assert len(full) == compared
    assert sum(abs(mean - value) <= 0.0005 + 1e-9 for mean, value in full) == matched
