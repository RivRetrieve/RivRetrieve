"""Source-independent public API tests of the Environment Agency Hydrology API (``uk_ea``) (#596)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.discovery import EmptySelectionError
from rivretrieve._internal.issues import IssuePolicyError
from rivretrieve._internal.transport import HttpClient, SenderResponse, _ExecutableTransportRequest

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

_ROUTE = "https://environment.data.gov.uk/hydrology/id/measures/"
_IDENTITY = "http://environment.data.gov.uk/hydrology/id/measures/"
_NOT_FOUND = {"meta": {}, "error": "Not Found", "message": "No results found"}

# A station whose catalogue lists all 11 products.
STATION = "fe43947f-a0e9-49fe-9a11-5ef97f102fbd"
FELSTED = "bf679fd0-8d8f-4815-a569-ec798d81f324"

# Published measure suffix, normalized unit and quantity of each product.
_PRODUCTS = {
    "discharge_15min_instantaneous": ("flow-i-900-m3s-qualified", "m3/s", "discharge"),
    "discharge_daily_max": ("flow-max-86400-m3s-qualified", "m3/s", "discharge"),
    "discharge_daily_mean": ("flow-m-86400-m3s-qualified", "m3/s", "discharge"),
    "discharge_daily_min": ("flow-min-86400-m3s-qualified", "m3/s", "discharge"),
    "stage_15min_instantaneous": ("level-i-900-m-qualified", "m", "stage"),
    "stage_daily_max": ("level-max-86400-m-qualified", "m", "stage"),
    "stage_daily_min": ("level-min-86400-m-qualified", "m", "stage"),
    "water_temperature_15min_instantaneous": ("temp-i-900-C-qualified", "degC", "temperature"),
    "water_temperature_daily_max": ("temp-max-86400-C-qualified", "degC", "temperature"),
    "water_temperature_daily_mean": ("temp-m-86400-C-qualified", "degC", "temperature"),
    "water_temperature_daily_min": ("temp-min-86400-C-qualified", "degC", "temperature"),
}


def _measure(product: str, station: str = STATION) -> str:
    return f"{_IDENTITY}{station}-{_PRODUCTS[product][0]}"


def _json(body: object, status: int = 200) -> SenderResponse:
    return SenderResponse(json.dumps(body).encode(), status, "application/json")


def _readings(measure: str, rows: list[dict[str, object]], limit: int = 100_000) -> SenderResponse:
    return _json({"meta": {"limit": limit}, "items": [{"measure": {"@id": measure}, **row} for row in rows]})


def _row(stamp: str, value: float | None = None, quality: str = "Good", **fields: object) -> dict[str, object]:
    published = {} if value is None else {"value": value}
    return {"date": stamp[:10], "dateTime": stamp, **published, "quality": quality, **fields}


def _inside(rows: list[dict[str, object]], params: Mapping[str, str]) -> list[dict[str, object]]:
    """Apply the source's own ``[mineq-dateTime, max-dateTime)`` filter."""
    start, stop = (params[name].removesuffix("Z") for name in ("mineq-dateTime", "max-dateTime"))
    return [row for row in rows if start <= str(row["dateTime"]) < stop]


class _Source:
    """Synthetic Hydrology API answering the measure and readings routes, recording each request."""

    def __init__(
        self,
        readings: Callable[[str, Mapping[str, str]], SenderResponse],
        measure: Callable[[str], SenderResponse] = lambda measure: _json({"items": [{"@id": measure}]}),
    ) -> None:
        self.readings = readings
        self.measure = measure
        self.measures: list[str] = []
        self.windows: list[tuple[str, str]] = []
        self._client = HttpClient(sender=self._answer, sleeper=lambda _: None)

    def _answer(self, request: _ExecutableTransportRequest, timeout_seconds: float) -> SenderResponse:
        del timeout_seconds
        assert request.url.startswith(_ROUTE)
        notation = request.url.removeprefix(_ROUTE)
        if notation.endswith("/readings.json"):
            params = {key: str(value) for key, value in (request.params or {}).items()}
            self.windows.append((params["mineq-dateTime"], params["max-dateTime"]))
            return self.readings(_IDENTITY + notation.removesuffix("/readings.json"), params)
        measure = _IDENTITY + notation.removesuffix(".json")
        self.measures.append(measure)
        return self.measure(measure)

    def send(self, request: _ExecutableTransportRequest):
        return self._client.send(request)


@pytest.fixture
def install(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[_Source], _Source]:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path))

    def _install(source: _Source) -> _Source:
        monkeypatch.setattr(discovery, "HttpClient", lambda: source)
        return source

    return _install


def test_packaged_station_metadata_keeps_every_published_value() -> None:
    selection = rr.find(provider="uk_ea")
    metadata = rr.metadata(selection, extra=True)
    # (stations with a value, stations with several) in the 19 December 2026 listing.
    expected = {
        "label": (2984, 1),
        "riverName": (2759, 83),
        "dateOpened": (2983, 0),
        "dateClosed": (47, 1),
        "stationGuid": (2984, 1),
        "wiskiID": (2984, 2),
        "stationReference": (2238, 0),
        "RLOIid": (1805, 52),
        "nrfaStationID": (850, 0),
        "colocatedStation": (217, 45),
        "status": (2984, 59),
        "statusReason": (105, 0),
        "dataQualityMessage": (17, 0),
    }
    assert metadata.height == 2984
    counts = {
        field: (
            metadata[field].drop_nulls().len(),
            metadata.filter(pl.col(field).list.len() > 1).height if metadata.schema[field] == pl.List else 0,
        )
        for field in expected
    }
    assert counts == expected
    assert metadata["drainage_area_km2"].drop_nulls().len() == 731
    assert metadata["elevation_m"].null_count() == metadata.height

    def station(station_id: str) -> dict[str, object]:
        return metadata.row(by_predicate=pl.col("station_id") == station_id, named=True)

    two_labels = station("fcdd7420-c000-4db7-99fa-3835a65372fe")
    assert two_labels["label"] == ["Beach's Mill", "Beach'S Mill"]
    assert two_labels["station_name"] is None
    two_rivers = station("0147a8fb-fb06-4f3e-bdcd-01ed17d6af3f")
    assert two_rivers["riverName"] == ["Hampshire Avon", "River Avon"]
    assert (two_rivers["station_name"], two_rivers["water_body_name"]) == ("Knapp Mill", None)
    assert two_rivers["status"] == ["Closed"]


def test_all_eleven_products_keep_identity_time_value_unit_and_annotations(install) -> None:
    values = {_measure(product): float(index) + 0.25 for index, product in enumerate(_PRODUCTS)}

    def readings(measure: str, params: Mapping[str, str]) -> SenderResponse:
        row = _row("2024-05-02T09:00:00", values[measure], completeness="Complete", valid="9166", missing="833",
                   qcode="ExtrapolateUpperPart")  # fmt: skip
        return _readings(measure, [row])

    install(_Source(readings))
    selection = rr.find(provider="uk_ea", station=STATION)
    result = rr.fetch(selection, start="2024-05-01", end="2024-05-03", on_issue="raise")

    observed = result.data.select("station_id", "product_id", "time", "time_zone", "value", "unit", "quantity")
    expected = [
        (STATION, product, datetime(2024, 5, 2, 9), "+00:00", values[_measure(product)], unit, quantity)
        for product, (_, unit, quantity) in _PRODUCTS.items()
    ]
    assert sorted(observed.rows()) == expected
    series = rr.series(result)
    assert dict(series.select("product_id", "published_id").rows()) == {p: _measure(p) for p in _PRODUCTS}
    assert dict(series.select("product_id", "series_id").rows()) == dict(
        rr.series(selection).select("product_id", "series_id").rows()
    )
    annotations = rr.annotations(result, schema="uk_ea.readings")
    fields = ("date", "quality", "completeness", "qcode", "valid", "invalid", "missing")
    assert annotations.height == 11
    assert annotations.select(fields).unique().rows() == [
        ("2024-05-02", "Good", "Complete", "ExtrapolateUpperPart", "9166", None, "833")
    ]


@pytest.mark.parametrize(
    ("select", "products"),
    [
        pytest.param(lambda: rr.find(provider="uk_ea", station=STATION), tuple(_PRODUCTS), id="station"),
        pytest.param(
            lambda: rr.find(provider="uk_ea", station=STATION, quantity="discharge", frequency="P1D", statistic="mean"),
            ("discharge_daily_mean",),
            id="physical-filter",
        ),
        pytest.param(
            lambda: rr.find(
                series_id=rr.series(rr.find(provider="uk_ea", station=STATION, quantity="stage", statistic="max"))[
                    "series_id"
                ].item()
            ),
            ("stage_daily_max",),
            id="series-id",
        ),
        pytest.param(
            lambda: rr.pick(rr.find(provider="uk_ea", station=STATION), quantity="temperature", statistic="min"),
            ("water_temperature_daily_min",),
            id="pick",
        ),
        pytest.param(
            lambda: rr.from_bundle(rr.to_bundle(rr.find(provider="uk_ea", station=STATION, quantity="stage"))),
            ("stage_15min_instantaneous", "stage_daily_max", "stage_daily_min"),
            id="bundle",
        ),
    ],
)
def test_every_way_of_selecting_reaches_the_source_with_its_measure(install, select, products) -> None:
    source = install(_Source(lambda measure, params: _readings(measure, [_row("2024-05-02T00:00:00", 1.0)])))
    result = rr.fetch(select(), start="2024-05-01", end="2024-05-03", on_issue="raise")
    assert sorted(source.measures) == sorted(_measure(product) for product in products)
    assert sorted(result.data["product_id"].to_list()) == sorted(products)


def test_a_product_ea_does_not_publish_is_refused_before_any_request(install) -> None:
    source = install(_Source(lambda measure, params: _readings(measure, [])))
    with pytest.raises(EmptySelectionError, match="quantity='stage', frequency='P1D', statistic='mean'"):
        rr.fetch(
            rr.find(provider="uk_ea", station=STATION, quantity="stage", frequency="P1D", statistic="mean"),
            start="2024-05-01",
            end="2024-05-03",
            on_issue="ignore",
        )
    assert source.measures == [] and source.windows == []


def test_missing_empty_unknown_and_failed_stay_distinct_and_independent(install) -> None:
    null, empty, unknown, failed, malformed = (
        "discharge_daily_max",
        "discharge_daily_mean",
        "discharge_daily_min",
        "stage_daily_max",
        "stage_daily_min",
    )

    def measure(identity: str) -> SenderResponse:
        return _json(_NOT_FOUND, 404) if identity == _measure(unknown) else _json({"items": [{"@id": identity}]})

    def readings(identity: str, params: Mapping[str, str]) -> SenderResponse:
        if identity == _measure(null):
            return _readings(identity, [_row("2024-05-01T03:15:00", 2.5), _row("2024-05-02T22:00:00", None, "Missing")])
        if identity == _measure(failed):
            return SenderResponse(b"busy", 400, "text/plain")
        if identity == _measure(malformed):
            return SenderResponse(b"<html>", 200, "text/html")
        return _readings(identity, [])

    install(_Source(readings, measure))
    selection = rr.find(provider="uk_ea", station=STATION, frequency="P1D")
    result = rr.fetch(selection, start="2024-05-01", end="2024-05-03", on_issue="ignore")

    assert result.data.sort("time").select("product_id", "time", "value").rows() == [
        (null, datetime(2024, 5, 1, 3, 15), 2.5),
        (null, datetime(2024, 5, 2, 22), None),
    ]
    assert rr.annotations(result, schema="uk_ea.readings").sort("date")["quality"].to_list() == ["Good", "Missing"]
    statuses = {(outcome.product_id, outcome.status.value) for outcome in result.outcomes}
    assert statuses == {
        (null, "success"), (unknown, "no_match"), (failed, "failed"), (malformed, "failed"), (empty, "empty"),
        ("water_temperature_daily_max", "empty"), ("water_temperature_daily_mean", "empty"),
        ("water_temperature_daily_min", "empty"),
    }  # fmt: skip
    reasons = {outcome.product_id: outcome.reason or "" for outcome in result.outcomes}
    assert _measure(unknown) in reasons[unknown]
    assert "400" in reasons[failed]
    assert "not valid JSON" in reasons[malformed]
    codes = {issue.code for issue in result.issues}
    assert {"source.no_match", "source.request_failed", "source.unsupported_structure"} <= codes
    with pytest.raises(IssuePolicyError):
        rr.fetch(selection, start="2024-05-01", end="2024-05-03", on_issue="raise")


def _limited(rows: list[dict[str, object]], limit: int) -> _Source:
    """A source that silently cuts each answer off at ``limit`` rows, as EA does."""
    return _Source(lambda measure, params: _readings(measure, _inside(rows, params)[:limit], limit))


def test_a_response_at_its_row_limit_is_split_without_losing_or_repeating_readings(install) -> None:
    rows = [_row(f"2024-05-{day:02d}T{hour:02d}:00:00", day + hour / 100) for day in (1, 2, 3) for hour in (0, 9, 23)]
    source = install(_limited(rows, 4))
    selection = rr.find(provider="uk_ea", station=STATION, quantity="discharge", frequency="PT15M")
    result = rr.fetch(selection, start="2024-05-01", end="2024-05-03T23:59:59", on_issue="raise")

    assert len(source.windows) > 1 and len(source.measures) == 1
    assert result.data.sort("time")["time"].dt.strftime("%Y-%m-%dT%H:%M:%S").to_list() == [r["dateTime"] for r in rows]
    assert result.data.sort("time")["value"].to_list() == [row["value"] for row in rows]
    assert rr.annotations(result, schema="uk_ea.readings").height == len(rows)


def test_a_response_that_cannot_be_split_is_reported_as_incomplete(install) -> None:
    crowded = [_row("2024-05-02T09:00:00", 1.0), _row("2024-05-02T09:00:00", 2.0)]
    install(_limited([*crowded, _row("2024-05-03T09:00:00", 3.0)], 2))
    selection = rr.find(provider="uk_ea", station=STATION, quantity="discharge", frequency="PT15M")
    result = rr.fetch(selection, start="2024-05-01", end="2024-05-03T23:59:59", on_issue="ignore")

    assert result.data.select("time", "value").rows() == [(datetime(2024, 5, 3, 9), 3.0)]
    [failed] = [outcome for outcome in result.outcomes if outcome.status.value == "failed"]
    assert (failed.station_id, failed.product_id) == (STATION, "discharge_15min_instantaneous")
    assert "limit of 2 rows" in (failed.reason or "")
    assert "source.acquisition_incomplete" in {issue.code for issue in result.issues if issue.severity == "error"}


def test_cache_reuse_and_refresh_match_a_direct_fetch(install) -> None:
    rows = [_row("2024-05-01T09:00:00", 1.5, valid="10000"), _row("2024-05-02T09:00:00", None, "Missing")]
    source = install(_Source(lambda measure, params: _readings(measure, _inside(rows, params))))
    selection = rr.find(provider="uk_ea", station=FELSTED, quantity="discharge", frequency="P1D", statistic="mean")

    def fetch(cache: str):
        source.measures.clear()
        result = rr.fetch(selection, start="2024-05-01", end="2024-05-03", cache=cache, on_issue="raise")
        return result, list(source.measures)

    direct, _ = fetch("bypass")
    fetch("reuse")
    reused, reuse_requests = fetch("reuse")
    refreshed, refresh_requests = fetch("refresh")

    assert reuse_requests == []
    assert refresh_requests == [_measure("discharge_daily_mean", FELSTED)]
    assert direct.data["value"].to_list() == [1.5, None]
    for result in (reused, refreshed):
        pl_testing.assert_frame_equal(result.data, direct.data)
        pl_testing.assert_frame_equal(result.to_polars(annotations=True), direct.to_polars(annotations=True))
        assert [outcome.status.value for outcome in result.outcomes] == ["success"]
