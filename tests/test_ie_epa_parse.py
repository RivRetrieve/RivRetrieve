"""Synthetic checks of Ireland EPA HydroNet (`ie_epa`) parsing and coverage outcomes.

Cases follow real files described in the private research record; the files
here are authored. Ranges in case names are half-open; outcome windows are
closed.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import polars as pl
import pytest

from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.ie_epa.annotations import IE_EPA_OBSERVATION_SCHEMA, IE_EPA_STATION_DATUM_SCHEMA
from rivretrieve._internal.providers.ie_epa.config import config
from rivretrieve._internal.providers.ie_epa.parse import parse
from rivretrieve._internal.providers.ie_epa.series import SERIES_DEFINITIONS
from rivretrieve._internal.source_series import OutcomeStatus, ParsedSeries, SeriesWindow
from rivretrieve._internal.transport import TransportResponse

LONDON = ZoneInfo("Europe/London")
END_OF_DAY = time.max
US = timedelta(microseconds=1)

_LAYOUTS = {
    ("Q", "complete_daymean"): ("Day.Mean", "#Timestamp;Value;Quality Code Name"),
    ("S", "complete_daymean"): (
        "Day.Mean.Abs",
        "#Timestamp;Value;Quality Code Name;Absolute Value;AV Quality Code Name",
    ),
    ("Q", "complete_15min"): ("Cmd.Base", "#Timestamp;Value;Quality Code Name"),
    ("S", "complete_15min"): ("Cmd.Base", "#Timestamp;Value;Absolute Value;Quality Code Name"),
}
_PRODUCTS = {
    ("Q", "complete_daymean"): "discharge_daily",
    ("S", "complete_daymean"): "stage_daily",
    ("Q", "complete_15min"): "discharge_15min",
    ("S", "complete_15min"): "stage_15min",
}


def daily_label(day: date) -> str:
    """The export label of the GMT day ``day``: its UTC start in UK clock time."""
    local = datetime.combine(day, time(), tzinfo=UTC).astimezone(LONDON)
    return local.strftime("%Y-%m-%d %H:%M:%S")


def daily_row(day: date, value: str | None, parameter: str = "Q") -> str:
    cells = [daily_label(day), value or "", "Good" if value else ""]
    if parameter == "S":
        cells += ["", ""]
    return ";".join(cells)


def hosted(
    station: str,
    parameter: str,
    file: str,
    rows: list[str],
    *,
    datum: str = "m OD Malin (OSGM15)",
    unit: str | None = None,
    timeseries: str | None = None,
) -> bytes:
    name, columns = _LAYOUTS[(parameter, file)]
    header = [
        "#Station Name;EXAMPLE",
        f"#Station Number;{station}",
        f"#Station Parameter Name;{'Stage' if parameter == 'S' else 'River Discharge'}",
        f"#Timeseries Name;{timeseries or name}",
        f"#Unit Symbol;{unit or ('m' if parameter == 'S' else 'm³/s')}",
    ]
    if parameter == "S":
        header.append(f"#station_gauge_datum_unit;{datum}")
    header += [f"#Rows;{len(rows)}", columns]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{file}.csv", "\n".join([*header, *rows]).encode())
    return buffer.getvalue()


def payload(
    station: str,
    parameter: str,
    file: str,
    content: bytes,
    start: datetime,
    end: datetime,
    *,
    retrieved_at: datetime | None = datetime(2026, 12, 1, 14, 0, tzinfo=UTC),
) -> Payload:
    product = ProductId(_PRODUCTS[(parameter, file)])
    response = TransportResponse(
        content=content,
        status_code=200,
        retrieved_at=retrieved_at or datetime(2026, 12, 1, tzinfo=UTC),
        content_type="application/zip",
        url=f"https://example.invalid/{station}/{parameter}/{file}.zip",
        request_parameters={},
    )
    origin = SourceCallOrigin.from_response(response)
    if retrieved_at is None:
        origin = replace(origin, retrieved_at=UnknownOriginFact())
    return Payload(
        source_coordinates=config().products[product].coordinates,
        station_products=((station, product),),
        fetch_window=_make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end)),
        content=content,
        origin=origin,
        prerequisite_calls=(),
    )


def zones(parsed: ParsedSeries) -> dict[str, str]:
    return {fact.facts_id: fact.time_zone.value or "" for series in parsed.series for fact in series.facts}


def windows(parsed: ParsedSeries, status: OutcomeStatus, zone: str = "+00:00") -> list[tuple[datetime, datetime]]:
    """Distinct windows of one status in one clock-offset segment (labels equal UTC at ``+00:00``)."""
    by_fact = zones(parsed)
    return sorted(
        {
            (o.window.start, o.window.end)
            for o in parsed.outcomes
            if o.status is status and (not o.facts_ids or by_fact[o.facts_ids[0]] == zone)
        }
    )


def eod(day: date) -> datetime:
    return datetime.combine(day, END_OF_DAY)


def covered(parsed: ParsedSeries, zone: str = "+00:00") -> list[tuple[datetime, datetime]]:
    return windows(parsed, OutcomeStatus.SUCCESS, zone) + windows(parsed, OutcomeStatus.EMPTY, zone)


def unresolved(parsed: ParsedSeries, zone: str = "+00:00") -> list[tuple[datetime, datetime]]:
    return windows(parsed, OutcomeStatus.UNRESOLVED, zone)


def _days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=offset) for offset in range((last - first).days + 1)]


# --- Coverage cases (vision table) ---------------------------------------------------------


def test_daily_last_row_with_a_value_is_covered() -> None:
    rows = [daily_row(day, "1.5") for day in _days(date(2023, 11, 1), date(2023, 12, 21))]
    parsed = parse(
        payload(
            "14114",
            "Q",
            "complete_daymean",
            hosted("14114", "Q", "complete_daymean", rows),
            datetime(2023, 12, 1),
            datetime(2024, 1, 31, 23, 59, 59),
        ),
        config(),
    )
    assert covered(parsed) == [(datetime(2023, 12, 1), eod(date(2023, 12, 21)))]
    assert unresolved(parsed) == [(eod(date(2023, 12, 21)) + US, datetime(2024, 1, 31, 23, 59, 59))]
    assert parsed.rows["time"].max() == datetime(2023, 12, 21)
    assert parsed.issues == ()


def test_daily_last_row_without_a_value_is_covered_as_unmeasured() -> None:
    rows = [daily_row(date(1980, 4, 18), "0.3")] + [
        daily_row(day, None) for day in _days(date(1980, 4, 19), date(2022, 11, 2))
    ]
    parsed = parse(
        payload(
            "32004",
            "Q",
            "complete_daymean",
            hosted("32004", "Q", "complete_daymean", rows),
            datetime(2022, 1, 1),
            datetime(2022, 12, 31, 23, 59, 59),
        ),
        config(),
    )
    assert windows(parsed, OutcomeStatus.EMPTY) == [(datetime(2022, 1, 1), eod(date(2022, 11, 2)))]
    assert windows(parsed, OutcomeStatus.SUCCESS) == []
    assert unresolved(parsed) == [(eod(date(2022, 11, 2)) + US, datetime(2022, 12, 31, 23, 59, 59))]
    slots = parsed.annotations.observation_tables[IE_EPA_OBSERVATION_SCHEMA.schema_id].rows
    assert slots.filter(~pl.col("measured"))["time"].max() == datetime(2022, 11, 2, 0, 0)


def test_recent_days_cut_leaves_the_newest_row_unresolved() -> None:
    """``34031`` Q, last row 2026-11-28, retrieved 2026-11-29, window [2026-11-28, 2026-11-29)."""
    rows = [daily_row(day, "0.7") for day in _days(date(2026, 11, 1), date(2026, 11, 28))]
    parsed = parse(
        payload(
            "34031",
            "Q",
            "complete_daymean",
            hosted("34031", "Q", "complete_daymean", rows),
            datetime(2026, 11, 28),
            eod(date(2026, 11, 28)),
            retrieved_at=datetime(2026, 11, 29, 11, 3, tzinfo=UTC),
        ),
        config(),
    )
    assert covered(parsed) == []
    assert unresolved(parsed) == [(datetime(2026, 11, 28), eod(date(2026, 11, 28)))]
    # Other segments cover only labels before their 2026-11-28 GMT-day start, with no rows there.
    assert OutcomeStatus.SUCCESS not in {o.status for o in parsed.outcomes}
    unresolved_outcomes = [o for o in parsed.outcomes if o.status is OutcomeStatus.UNRESOLVED]
    assert all("incomplete until the next exports" in (o.reason or "") for o in unresolved_outcomes)


@pytest.mark.parametrize("parameter", ["Q", "S"])
@pytest.mark.parametrize("last_offset", [1, 0], ids=["before-regeneration", "after-regeneration"])
def test_recent_days_cut_on_both_parameters(parameter: str, last_offset: int) -> None:
    retrieved = datetime(2026, 12, 1, 12, 30, tzinfo=UTC)
    last = retrieved.date() - timedelta(days=last_offset)
    station = "34031" if parameter == "Q" else "14114"
    rows = [daily_row(day, "0.7", parameter) for day in _days(date(2026, 11, 20), last)]
    parsed = parse(
        payload(
            station,
            parameter,
            "complete_daymean",
            hosted(station, parameter, "complete_daymean", rows),
            datetime(2026, 11, 25),
            eod(date(2026, 12, 2)),
            retrieved_at=retrieved,
        ),
        config(),
    )
    assert covered(parsed) == [(datetime(2026, 11, 25), eod(date(2026, 11, 29)))]
    assert unresolved(parsed) == [(datetime(2026, 11, 30), eod(date(2026, 12, 2)))]
    assert all("incomplete" in (o.reason or "") for o in parsed.outcomes if o.status is OutcomeStatus.UNRESOLVED)


def test_window_after_the_last_row_is_unresolved() -> None:
    rows = [daily_row(day, None) for day in _days(date(2022, 10, 1), date(2022, 11, 2))]
    parsed = parse(
        payload(
            "32004",
            "Q",
            "complete_daymean",
            hosted("32004", "Q", "complete_daymean", rows),
            datetime(2024, 1, 1),
            eod(date(2024, 12, 31)),
        ),
        config(),
    )
    assert covered(parsed) == []
    assert unresolved(parsed) == [(datetime(2024, 1, 1), eod(date(2024, 12, 31)))]


def test_window_before_the_first_row_is_covered_without_observations() -> None:
    rows = [daily_row(day, "2.0") for day in _days(date(1950, 6, 14), date(1950, 7, 1))]
    parsed = parse(
        payload(
            "32004",
            "Q",
            "complete_daymean",
            hosted("32004", "Q", "complete_daymean", rows),
            datetime(1940, 1, 1),
            eod(date(1949, 12, 31)),
        ),
        config(),
    )
    assert windows(parsed, OutcomeStatus.EMPTY) == [(datetime(1940, 1, 1), eod(date(1949, 12, 31)))]
    assert unresolved(parsed) == []


def test_file_without_rows_covers_nothing() -> None:
    parsed = parse(
        payload(
            "37016",
            "Q",
            "complete_daymean",
            hosted("37016", "Q", "complete_daymean", []),
            datetime(2000, 1, 1),
            eod(date(2000, 12, 31)),
        ),
        config(),
    )
    assert {o.status for o in parsed.outcomes} == {OutcomeStatus.UNRESOLVED}
    assert unresolved(parsed) == [(datetime(2000, 1, 1), eod(date(2000, 12, 31)))]
    assert parsed.rows.is_empty() and parsed.issues == ()


def test_window_ending_before_the_cut_is_wholly_covered() -> None:
    retrieved = datetime(2026, 12, 1, 12, 30, tzinfo=UTC)
    rows = [daily_row(day, "0.25", "S") for day in _days(date(2026, 11, 1), date(2026, 11, 30))]
    parsed = parse(
        payload(
            "14114",
            "S",
            "complete_daymean",
            hosted("14114", "S", "complete_daymean", rows),
            datetime(2026, 11, 1),
            eod(date(2026, 11, 29)),
            retrieved_at=retrieved,
        ),
        config(),
    )
    assert covered(parsed) == [(datetime(2026, 11, 1), eod(date(2026, 11, 29)))]
    assert unresolved(parsed) == []


def test_15min_last_row_is_covered_for_both_variants() -> None:
    rows = [
        "2026-11-28 11:30:00;0.512;10.112;Good",
        "2026-11-28 11:45:00;0.513;10.113;Unchecked",
        "2026-11-28 12:00:00;;;",
    ]
    parsed = parse(
        payload(
            "10048",
            "S",
            "complete_15min",
            hosted("10048", "S", "complete_15min", rows),
            datetime(2026, 11, 28),
            eod(date(2026, 12, 30)),
        ),
        config(),
    )
    last = datetime(2026, 11, 28, 12, 0)
    by_variant = {s.series_id: s.variant for s in parsed.series}
    assert sorted(by_variant.values()) == ["absolute", "relative"]
    by_fact = zones(parsed)
    for series_id in by_variant:
        own = [o for o in parsed.outcomes if o.series_id == series_id and by_fact[o.facts_ids[0]] == "+00:00"]
        assert [(o.status, o.window.start, o.window.end) for o in own] == [
            (OutcomeStatus.SUCCESS, datetime(2026, 11, 28), last),
            (OutcomeStatus.UNRESOLVED, last + US, eod(date(2026, 12, 30))),
        ]


def test_15min_has_no_recent_days_cut() -> None:
    rows = ["2026-12-01 11:45:00;3.2;Good"]
    parsed = parse(
        payload(
            "10048",
            "Q",
            "complete_15min",
            hosted("10048", "Q", "complete_15min", rows),
            datetime(2026, 11, 30),
            datetime(2026, 12, 1, 11, 45),
            retrieved_at=datetime(2026, 12, 1, 12, 33, tzinfo=UTC),
        ),
        config(),
    )
    assert covered(parsed) == [(datetime(2026, 11, 30), datetime(2026, 12, 1, 11, 45))]
    assert unresolved(parsed) == []


def test_unknown_download_date_leaves_daily_coverage_unresolved() -> None:
    rows = [daily_row(day, "1.0") for day in _days(date(2020, 1, 1), date(2020, 1, 31))]
    parsed = parse(
        payload(
            "14114",
            "Q",
            "complete_daymean",
            hosted("14114", "Q", "complete_daymean", rows),
            datetime(2020, 1, 1),
            eod(date(2020, 1, 10)),
            retrieved_at=None,
        ),
        config(),
    )
    assert covered(parsed) == []
    assert unresolved(parsed) == [(datetime(2020, 1, 1), eod(date(2020, 1, 10)))]


# --- Rows, segments and annotations --------------------------------------------------------


def test_rows_take_time_zone_and_facts_from_one_offset_result() -> None:
    rows = [daily_row(day, "1.0") for day in (date(2020, 1, 15), date(2020, 7, 15), date(1944, 7, 15))]
    rows = sorted(rows)
    parsed = parse(
        payload(
            "14114",
            "Q",
            "complete_daymean",
            hosted("14114", "Q", "complete_daymean", rows),
            datetime(1940, 1, 1),
            eod(date(2020, 12, 31)),
        ),
        config(),
    )
    (series,) = parsed.series
    facts = {fact.facts_id: fact.time_zone.value for fact in series.facts}
    got = parsed.rows.select("time", "time_zone", "facts_id").rows()
    assert [(t, z) for t, z, _ in got] == [
        (datetime(1944, 7, 15, 2), "+02:00"),
        (datetime(2020, 1, 15, 0), "+00:00"),
        (datetime(2020, 7, 15, 1), "+01:00"),
    ]
    assert all(facts[f] == z for _, z, f in got)
    covered_facts = {o.facts_ids for o in parsed.outcomes if o.status is OutcomeStatus.SUCCESS}
    assert covered_facts == {(fact,) for fact in facts}


def test_repeated_autumn_hour_is_resolved_by_file_order() -> None:
    rows = [
        "2016-10-30 01:00:00;0.246;Good",
        "2016-10-30 01:45:00;0.247;Good",
        "2016-10-30 01:00:00;0.247;Good",
        "2016-10-30 02:00:00;0.247;Good",
    ]
    parsed = parse(
        payload(
            "10048",
            "Q",
            "complete_15min",
            hosted("10048", "Q", "complete_15min", rows),
            datetime(2016, 10, 30),
            datetime(2016, 10, 30, 2),
        ),
        config(),
    )
    assert parsed.rows["time_zone"].to_list() == ["+01:00", "+01:00", "+00:00", "+00:00"]


def test_quality_codes_and_unmeasured_slots_are_annotations() -> None:
    rows = [
        "2020-01-01 00:00:00;0.5;1.5;Good",
        "2020-01-01 00:15:00;0.6;;Suspect",
        "2020-01-01 00:30:00;;;",
    ]
    parsed = parse(
        payload(
            "10048",
            "S",
            "complete_15min",
            hosted("10048", "S", "complete_15min", rows, datum="m (TBM)"),
            datetime(2020, 1, 1),
            datetime(2020, 1, 1, 1),
        ),
        config(),
    )
    variant = {s.series_id: s.variant for s in parsed.series}
    observed = parsed.rows.with_columns(pl.col("series_id").replace_strict(variant).alias("variant"))
    assert observed.select("variant", "time", "value").sort("variant", "time").rows() == [
        ("absolute", datetime(2020, 1, 1, 0, 0), 1.5),
        ("relative", datetime(2020, 1, 1, 0, 0), 0.5),
        ("relative", datetime(2020, 1, 1, 0, 15), 0.6),
    ]
    table = parsed.annotations.observation_tables[IE_EPA_OBSERVATION_SCHEMA.schema_id].rows
    table = table.with_columns(pl.col("series_id").replace_strict(variant).alias("variant"))
    assert table.select("variant", "time", "measured", "quality_code_name").sort("variant", "time").rows() == [
        ("absolute", datetime(2020, 1, 1, 0, 0), True, "Good"),
        ("absolute", datetime(2020, 1, 1, 0, 15), False, "Suspect"),
        ("absolute", datetime(2020, 1, 1, 0, 30), False, ""),
        ("relative", datetime(2020, 1, 1, 0, 0), True, "Good"),
        ("relative", datetime(2020, 1, 1, 0, 15), True, "Suspect"),
        ("relative", datetime(2020, 1, 1, 0, 30), False, ""),
    ]
    datum = parsed.annotations.series_tables[IE_EPA_STATION_DATUM_SCHEMA.schema_id].rows
    absolute = next(s for s, v in variant.items() if v == "absolute")
    assert datum.rows() == [(absolute, "m (TBM)")]


def test_daily_stage_carries_the_station_datum() -> None:
    rows = [daily_row(date(2020, 1, 1), "12.345", "S")]
    parsed = parse(
        payload(
            "14114",
            "S",
            "complete_daymean",
            hosted("14114", "S", "complete_daymean", rows, datum="---"),
            datetime(2020, 1, 1),
            eod(date(2020, 1, 1)),
        ),
        config(),
    )
    (series,) = parsed.series
    datum = parsed.annotations.series_tables[IE_EPA_STATION_DATUM_SCHEMA.schema_id].rows
    assert datum.rows() == [(series.series_id, "---")]
    assert parsed.rows["value"].to_list() == [12.345]


def test_series_ids_match_the_catalogue_definitions() -> None:
    from rivretrieve._internal.source_series import stable_id

    parsed = parse(
        payload(
            "10048",
            "S",
            "complete_15min",
            hosted("10048", "S", "complete_15min", []),
            datetime(2020, 1, 1),
            datetime(2020, 1, 2),
        ),
        config(),
    )
    expected = {
        stable_id("ie_epa", "10048", d.identity().namespace, d.identity().published_id)
        for d in SERIES_DEFINITIONS
        if d.product_id == "stage_15min"
    }
    assert {s.series_id for s in parsed.series} == expected


# --- Unsupported structures fail every series of the file ----------------------------------


@pytest.mark.parametrize(
    ("rows", "kwargs"),
    [
        pytest.param(["", "2020-01-01 00:00:00;1.0;Good"], {}, id="empty-data-line"),
        pytest.param(["2020-01-01 00:00:00;1.0"], {}, id="missing-field"),
        pytest.param(["2020-01-01T00:00:00;1.0;Good"], {}, id="timestamp-format"),
        pytest.param(["2020-1-01 00:00:00;1.0;Good"], {}, id="timestamp-digits"),
        pytest.param(["2020-01-01 00:00:00;1.0;Good\r"], {}, id="carriage-return"),
        pytest.param(["2020-01-01 00:00:00;1e3;Good"], {}, id="exponent"),
        pytest.param(["2020-01-01 00:00:00;abc;Good"], {}, id="non-numeric"),
        pytest.param(["2020-01-01 00:00:00;nan;Good"], {}, id="non-finite"),
        pytest.param(["2020-01-01 00:00:00;" + "9" * 401 + ";Good"], {}, id="overflows-float"),
        pytest.param(["2020-01-01 00:15:00;1.0;Good", "2020-01-01 00:00:00;1.0;Good"], {}, id="out-of-order"),
        pytest.param(["2020-01-01 00:00:00;1.0;Good"], {"unit": "l/s"}, id="unit"),
        pytest.param(["2020-01-01 00:00:00;1.0;Good"], {"timeseries": "Cmd.RC"}, id="layout"),
    ],
)
def test_unsupported_structure_fails_the_file(rows: list[str], kwargs: dict[str, str]) -> None:
    parsed = parse(
        payload(
            "10048",
            "Q",
            "complete_15min",
            hosted("10048", "Q", "complete_15min", rows, **kwargs),
            datetime(2020, 1, 1),
            datetime(2020, 1, 2),
        ),
        config(),
    )
    assert [o.status for o in parsed.outcomes] == [OutcomeStatus.FAILED]
    assert [i.code for i in parsed.issues] == ["source.unsupported_structure"]
    assert parsed.rows.is_empty()


def test_daily_label_off_the_gmt_day_start_is_unsupported() -> None:
    rows = ["2020-07-15 00:00:00;1.0;Good"]  # summer-time day starts at 01:00
    parsed = parse(
        payload(
            "14114",
            "Q",
            "complete_daymean",
            hosted("14114", "Q", "complete_daymean", rows),
            datetime(2020, 7, 1),
            eod(date(2020, 7, 31)),
        ),
        config(),
    )
    assert [i.code for i in parsed.issues] == ["source.unsupported_structure"]


def test_values_in_the_daily_stage_absolute_columns_are_unsupported() -> None:
    rows = [f"{daily_label(date(2020, 1, 1))};1.0;Good;2.0;Good"]
    parsed = parse(
        payload(
            "14114",
            "S",
            "complete_daymean",
            hosted("14114", "S", "complete_daymean", rows),
            datetime(2020, 1, 1),
            eod(date(2020, 1, 1)),
        ),
        config(),
    )
    assert [o.status for o in parsed.outcomes] == [OutcomeStatus.FAILED]


def test_stage_file_without_its_datum_header_fails_both_variants() -> None:
    content = hosted("10048", "S", "complete_15min", ["2020-01-01 00:00:00;0.5;1.5;Good"])
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        text = archive.read("complete_15min.csv").decode()
    text = "\n".join(line for line in text.split("\n") if not line.startswith("#station_gauge_datum_unit"))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("complete_15min.csv", text)
    parsed = parse(
        payload("10048", "S", "complete_15min", buffer.getvalue(), datetime(2020, 1, 1), datetime(2020, 1, 2)),
        config(),
    )
    assert [o.status for o in parsed.outcomes] == [OutcomeStatus.FAILED, OutcomeStatus.FAILED]


def test_outcome_windows_never_overlap_within_a_series() -> None:
    rows = [daily_row(day, "0.7") for day in _days(date(2026, 11, 1), date(2026, 12, 1))]
    parsed = parse(
        payload(
            "34031",
            "Q",
            "complete_daymean",
            hosted("34031", "Q", "complete_daymean", rows),
            datetime(2026, 11, 1),
            eod(date(2026, 12, 5)),
        ),
        config(),
    )
    for fact in zones(parsed):
        spans = sorted((o.window.start, o.window.end) for o in parsed.outcomes if o.facts_ids == (fact,))
        assert len(spans) == 2
        assert spans[0][1] + US == spans[1][0]
        assert SeriesWindow(start=spans[0][0], end=spans[-1][1]).end == eod(date(2026, 12, 5))


def test_daily_segments_are_covered_through_the_same_gmt_day() -> None:
    """The +01:00 and +02:00 segments label the same GMT day one and two hours later."""
    rows = [daily_row(day, "1.0") for day in _days(date(2026, 11, 1), date(2026, 11, 10))]
    parsed = parse(
        payload(
            "34031",
            "Q",
            "complete_daymean",
            hosted("34031", "Q", "complete_daymean", rows),
            datetime(2026, 11, 3),
            datetime(2026, 11, 13, 1, 59, 59, 999999),
        ),
        config(),
    )
    for zone, hours in (("+00:00", 0), ("+01:00", 1), ("+02:00", 2)):
        end = eod(date(2026, 11, 10)) + timedelta(hours=hours)
        assert covered(parsed, zone) == [(datetime(2026, 11, 3), end)]
        assert unresolved(parsed, zone) == [(end + US, datetime(2026, 11, 13, 1, 59, 59, 999999))]


def test_15min_file_ending_in_the_repeated_hour_covers_its_earlier_rows() -> None:
    rows = [
        "2016-10-30 01:00:00;0.246;Good",
        "2016-10-30 01:45:00;0.247;Good",
        "2016-10-30 01:00:00;0.247;Good",
    ]
    parsed = parse(
        payload(
            "10048",
            "Q",
            "complete_15min",
            hosted("10048", "Q", "complete_15min", rows),
            datetime(2016, 10, 30),
            datetime(2016, 10, 30, 3),
        ),
        config(),
    )
    # The last row is 01:00 UTC: 01:00 at +00:00 and 02:00 at +01:00, so 01:45 +01:00 is covered.
    assert covered(parsed, "+00:00") == [(datetime(2016, 10, 30), datetime(2016, 10, 30, 1))]
    assert covered(parsed, "+01:00") == [(datetime(2016, 10, 30), datetime(2016, 10, 30, 2))]
