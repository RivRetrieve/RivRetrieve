"""Public discovery and retrieval of Ireland EPA HydroNet (`ie_epa`) through authored files."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.providers.ie_epa.annotations import IE_EPA_OBSERVATION_SCHEMA, IE_EPA_STATION_DATUM_SCHEMA
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)
from tests.test_ie_epa_parse import daily_row, hosted

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

BASE = "https://epawebapp.epa.ie/Hydronet/output/internet/stations"


class Files:
    """Serve authored HydroNet files by URL, stamped with a settable download time."""

    retrieved_at = datetime(2026, 12, 1, 12, 30, tzinfo=UTC)
    files: dict[str, bytes] = {}
    urls: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        Files.urls.append(request.url)
        content = Files.files.get(request.url)
        if content is None:
            failed = TransportResponse(
                content=b"<html>404</html>",
                status_code=404,
                retrieved_at=Files.retrieved_at,
                content_type="text/html",
                url=request.url,
                request_parameters={},
            )
            raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=404, response=failed)
        return TransportResponse(
            content=content,
            status_code=200,
            retrieved_at=Files.retrieved_at,
            content_type="application/zip",
            url=request.url,
            request_parameters={},
        )


@pytest.fixture
def files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> type[Files]:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", Files)
    Files.files = {}
    Files.urls = []
    Files.retrieved_at = datetime(2026, 12, 1, 12, 30, tzinfo=UTC)
    return Files


def _select(station: str, product: str) -> rr.Selection:
    selected = rr.find(provider="ie_epa", station=station)
    series_ids = rr.as_frame(selected).filter(pl.col("product_id") == product)["series_id"].to_list()
    assert series_ids
    return rr.pick(selected, series_id=series_ids)


def _days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def test_stage_15min_returns_both_variants_with_annotations(files: type[Files]) -> None:
    files.files[f"{BASE}/DUB/10048/S/complete_15min.zip"] = hosted(
        "10048",
        "S",
        "complete_15min",
        [
            "2020-07-01 00:00:00;0.5;10.5;Good",
            "2020-07-01 00:15:00;;;",
            "2020-07-01 00:30:00;0.7;10.7;Unchecked",
        ],
        datum="m OD Malin (OSGM15)",
    )
    selection = _select("10048", "stage_15min")
    result = rr.fetch(selection, start="2020-07-01", end="2020-07-01", cache="bypass")
    assert [issue.code for issue in result.issues if issue.severity != "info"] == []
    assert len(files.urls) == 1
    variants = dict(rr.series(selection).select("series_id", "variant").iter_rows())
    data = result.data.with_columns(pl.col("series_id").replace_strict(variants).alias("variant"))
    assert data.select("variant", "time", "value", "time_zone").sort("variant", "time").rows() == [
        ("absolute", datetime(2020, 7, 1, 0, 0), 10.5, "+01:00"),
        ("absolute", datetime(2020, 7, 1, 0, 30), 10.7, "+01:00"),
        ("relative", datetime(2020, 7, 1, 0, 0), 0.5, "+01:00"),
        ("relative", datetime(2020, 7, 1, 0, 30), 0.7, "+01:00"),
    ]
    codes = rr.annotations(result, schema=IE_EPA_OBSERVATION_SCHEMA.schema_id)
    assert sorted(codes["quality_code_name"].to_list()) == ["", "", "Good", "Good", "Unchecked", "Unchecked"]
    datum = rr.annotations(result, schema=IE_EPA_STATION_DATUM_SCHEMA.schema_id)
    assert datum["station_gauge_datum_unit"].to_list() == ["m OD Malin (OSGM15)"]


def test_failed_file_is_isolated_from_other_products(files: type[Files]) -> None:
    files.files[f"{BASE}/CAS/34031/Q/complete_daymean.zip"] = hosted(
        "34031", "Q", "complete_daymean", [daily_row(date(2020, 1, 1), "1.25")]
    )
    files.files[f"{BASE}/CAS/34031/S/complete_daymean.zip"] = hosted(
        "34031", "S", "complete_daymean", [daily_row(date(2020, 1, 1), "1.25", "S"), ""]
    )
    selected = rr.find(provider="ie_epa", station="34031")
    ids = rr.as_frame(selected).filter(pl.col("product_id").is_in(["discharge_daily", "stage_daily"]))["series_id"]
    result = rr.fetch(
        rr.pick(selected, series_id=ids.to_list()),
        start="2020-01-01",
        end="2020-01-01",
        cache="bypass",
        on_issue="ignore",
    )
    assert result.data["value"].to_list() == [1.25]
    assert result.data["product_id"].to_list() == ["discharge_daily"]
    assert {issue.code for issue in result.issues} >= {"source.row_count_mismatch"}


def test_recent_daily_dates_are_never_returned_or_stored(files: type[Files]) -> None:
    url = f"{BASE}/CAS/34031/Q/complete_daymean.zip"
    files.files[url] = hosted(
        "34031", "Q", "complete_daymean", [daily_row(day, "0.7") for day in _days(date(2026, 11, 1), date(2026, 12, 1))]
    )
    selection = _select("34031", "discharge_daily")

    first = rr.fetch(selection, start="2026-11-25", end="2026-12-01", cache="reuse", on_issue="ignore")
    assert first.data["time"].dt.date().to_list() == _days(date(2026, 11, 25), date(2026, 11, 29))
    assert len(files.urls) == 1

    # Dates before the cut, including the newest covered date, come from the store.
    stored = rr.fetch(selection, start="2026-11-25", end="2026-11-29", cache="reuse")
    assert stored.data["time"].dt.date().to_list() == _days(date(2026, 11, 25), date(2026, 11, 29))
    assert len(files.urls) == 1

    # A request reaching the cut downloads again; with the source unavailable the store holds no
    # row on those dates to return.
    files.files.pop(url)
    again = rr.fetch(selection, start="2026-11-28", end="2026-12-01", cache="reuse", on_issue="ignore")
    assert len(files.urls) == 2
    assert again.data["time"].dt.date().to_list() == [date(2026, 11, 28), date(2026, 11, 29)]

    # The next day's download covers 2026-11-30 and returns its regenerated value.
    files.retrieved_at = datetime(2026, 12, 2, 12, 30, tzinfo=UTC)
    files.files[url] = hosted(
        "34031",
        "Q",
        "complete_daymean",
        [daily_row(day, "0.7") for day in _days(date(2026, 11, 1), date(2026, 11, 29))]
        + [
            daily_row(date(2026, 11, 30), "0.671"),
            daily_row(date(2026, 12, 1), "0.5"),
            daily_row(date(2026, 12, 2), None),
        ],
    )
    later = rr.fetch(selection, start="2026-11-28", end="2026-12-02", cache="reuse", on_issue="ignore")
    assert len(files.urls) == 3
    assert later.data.select(pl.col("time").dt.date(), "value").rows() == [
        (date(2026, 11, 28), 0.7),
        (date(2026, 11, 29), 0.7),
        (date(2026, 11, 30), 0.671),
    ]


def test_daily_rows_past_a_stopped_files_last_row_are_requested_again(files: type[Files]) -> None:
    url = f"{BASE}/CAS/34031/Q/complete_daymean.zip"
    files.files[url] = hosted(
        "34031",
        "Q",
        "complete_daymean",
        [daily_row(day, "1.0") for day in _days(date(2026, 11, 1), date(2026, 11, 10))],
    )
    selection = _select("34031", "discharge_daily")
    first = rr.fetch(selection, start="2026-11-05", end="2026-11-20", cache="reuse", on_issue="ignore")
    assert first.data["time"].dt.date().max() == date(2026, 11, 10)
    rr.fetch(selection, start="2026-11-05", end="2026-11-10", cache="reuse")
    assert len(files.urls) == 1
    rr.fetch(selection, start="2026-11-05", end="2026-11-11", cache="reuse", on_issue="ignore")
    assert len(files.urls) == 2


def test_invalid_file_fails_without_values_and_is_never_stored(files: type[Files]) -> None:
    url = f"{BASE}/CAS/34031/Q/complete_daymean.zip"
    # A blank line after the declared row is an extra row, so ``#Rows`` no longer matches.
    files.files[url] = hosted("34031", "Q", "complete_daymean", [daily_row(date(2020, 1, 1), "1.25"), ""])
    selection = _select("34031", "discharge_daily")

    for attempt in (1, 2):
        result = rr.fetch(selection, start="2020-01-01", end="2020-01-01", cache="reuse", on_issue="ignore")
        assert result.data.is_empty()
        assert {issue.code for issue in result.issues if issue.severity == "error"} == {"source.row_count_mismatch"}
        assert {outcome.status.value for outcome in result.outcomes} == {"failed"}
        # Nothing was stored, so the next request downloads the file again.
        assert len(files.urls) == attempt
        status = rr.cache_status("ie_epa")
        assert not status.coverage
        assert sum(status.partition_row_counts.values()) == 0

    files.files[url] = hosted("34031", "Q", "complete_daymean", [daily_row(date(2020, 1, 1), "1.25")])
    repaired = rr.fetch(selection, start="2020-01-01", end="2020-01-01", cache="reuse")
    assert repaired.data["value"].to_list() == [1.25]
    assert len(files.urls) == 3
