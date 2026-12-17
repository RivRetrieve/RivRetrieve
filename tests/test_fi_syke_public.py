"""Public SYKE discovery and retrieval through rr.find/rr.pick/rr.fetch."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

_RETRIEVED_AT = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
_STAGE_STATION = "1721"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _page(rows: list[dict[str, object]]) -> bytes:
    return json.dumps({"odata.metadata": "x", "value": rows}).encode("utf-8")


def _row(paikka_id: int, day: int, value: object, *, flag: int | None = None) -> dict[str, object]:
    return {
        "Paikka_Id": paikka_id,
        "Aika": f"2026-09-{day:02d}T00:00:00",
        "Arvo": value,
        "ArvoMin": None,
        "ArvoMax": None,
        "Lippu_id": flag,
        "huomautus": None,
    }


def _select_stage(station: str) -> rr.Selection:
    return rr.find(provider="fi_syke", station=station, quantity="stage")


def test_public_discovery_is_network_free() -> None:
    selected = rr.find(provider="fi_syke", station=_STAGE_STATION)
    frame = rr.as_frame(selected)
    assert "stage_reported" in frame["product_id"].to_list()


@pytest.mark.parametrize(
    ("quantity", "product_id", "unit"),
    [
        ("discharge", "discharge_reported", "m3/s"),
        ("stage", "stage_reported", "m"),
        ("temperature", "water_temperature_reported", "degC"),
    ],
)
def test_public_discovery_filters_all_three_quantities(quantity: str, product_id: str, unit: str) -> None:
    selected = rr.find(provider="fi_syke", station=_STAGE_STATION, quantity=quantity)
    assert selected.empty_reason is None
    frame = rr.series(selected)
    assert frame["product_id"].to_list() == [product_id]
    assert frame["quantity"].to_list() == [quantity]
    assert frame["unit"].to_list() == [unit]
    assert frame["admission"].to_list() == ["supported"]


def test_public_fetch_converts_native_cm_to_canonical_m(monkeypatch: pytest.MonkeyPatch) -> None:
    content = _page([_row(1721, 1, 11017)])

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            return TransportResponse(
                content, 200, _RETRIEVED_AT, "application/json", request.url, dict(request.params or {})
            )

    monkeypatch.setattr(discovery, "HttpClient", _Transport)
    selection = _select_stage(_STAGE_STATION)
    result = rr.fetch(selection, start="2026-09-01", end="2026-09-01", cache="bypass")

    assert result.data["unit"].to_list() == ["m"]
    assert result.data["value"].to_list() == [pytest.approx(110.17)]


def test_public_fetch_surfaces_lippu_flag_without_dropping_the_value(monkeypatch: pytest.MonkeyPatch) -> None:
    content = _page([_row(1721, 1, 11017, flag=1)])

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            return TransportResponse(
                content, 200, _RETRIEVED_AT, "application/json", request.url, dict(request.params or {})
            )

    monkeypatch.setattr(discovery, "HttpClient", _Transport)
    selection = _select_stage(_STAGE_STATION)
    result = rr.fetch(selection, start="2026-09-01", end="2026-09-01", cache="bypass", on_issue="ignore")

    assert result.data["value"].to_list() == [pytest.approx(110.17)]
    assert result.issues == ()
    assert result.to_polars(annotations=True)["Lippu_id"].to_list() == [1]


def test_public_fetch_an_empty_range_is_an_empty_outcome(monkeypatch: pytest.MonkeyPatch) -> None:
    content = _page([])

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            return TransportResponse(
                content, 200, _RETRIEVED_AT, "application/json", request.url, dict(request.params or {})
            )

    monkeypatch.setattr(discovery, "HttpClient", _Transport)
    selection = _select_stage(_STAGE_STATION)
    result = rr.fetch(selection, start="2026-09-01", end="2026-09-01", cache="bypass", on_issue="ignore")

    assert result.data.is_empty()
    assert any(outcome.status is OutcomeStatus.EMPTY for outcome in result.outcomes)


def test_public_fetch_reports_a_transport_failure_as_an_issue(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            raise TransportFailure(
                request,
                TransportFailureReason.HTTP_STATUS,
                1,
                status_code=503,
                category=TransportFailureCategory.HTTP_STATUS,
            )

    monkeypatch.setattr(discovery, "HttpClient", _Transport)
    selection = _select_stage(_STAGE_STATION)
    result = rr.fetch(selection, start="2026-09-01", end="2026-09-01", cache="bypass", on_issue="ignore")

    assert result.data.is_empty()
    assert any(issue.severity == "error" for issue in result.issues)


@pytest.mark.parametrize(
    ("station", "quantity", "raw_value", "expected_value", "expected_unit"),
    [
        ("894", "discharge", 17.5, 17.5, "m3/s"),
        ("1721", "stage", 11017, 110.17, "m"),
        ("1685", "temperature", 14.2, 14.2, "degC"),
    ],
)
def test_public_fetch_picked_by_catalogue_series_id_returns_matching_rows(
    monkeypatch: pytest.MonkeyPatch,
    station: str,
    quantity: str,
    raw_value: float,
    expected_value: float,
    expected_unit: str,
) -> None:
    row = (
        {"Paikka_Id": int(station), "Aika": "2026-09-01T00:00:00", "Arvo": raw_value}
        if quantity == "temperature"
        else _row(int(station), 1, raw_value)
    )
    content = _page([row])

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            return TransportResponse(
                content, 200, _RETRIEVED_AT, "application/json", request.url, dict(request.params or {})
            )

    monkeypatch.setattr(discovery, "HttpClient", _Transport)
    selection = rr.find(provider="fi_syke", station=station, quantity=quantity)
    cat_frame = rr.series(selection)
    assert cat_frame.height == 1
    cat_series_id = cat_frame["series_id"][0]
    cat_facts_id = cat_frame["facts_id"][0]

    unpicked = rr.fetch(selection, start="2026-09-01", end="2026-09-01", cache="bypass")
    assert unpicked.issues == ()
    assert unpicked.data["series_id"].to_list() == [cat_series_id]
    assert unpicked.data["facts_id"].to_list() == [cat_facts_id]

    picked = rr.pick(selection, series_id=[cat_series_id])
    result = rr.fetch(picked, start="2026-09-01", end="2026-09-01", cache="bypass")

    assert result.issues == ()
    assert result.data.height == 1
    assert result.data["series_id"].to_list() == [cat_series_id]
    assert result.data["facts_id"].to_list() == [cat_facts_id]
    assert result.data["unit"].to_list() == [expected_unit]
    assert result.data["value"].to_list() == [pytest.approx(expected_value)]
    assert [outcome.status for outcome in result.outcomes] == [OutcomeStatus.SUCCESS]
    assert rr.series(result)["series_id"].to_list() == [cat_series_id]
    assert rr.series(result)["facts_id"].to_list() == [cat_facts_id]


def test_public_fetch_picked_by_catalogue_series_id_reuses_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    content = _page([_row(894, 1, 17.5)])
    calls = 0

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            nonlocal calls
            calls += 1
            return TransportResponse(
                content, 200, _RETRIEVED_AT, "application/json", request.url, dict(request.params or {})
            )

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", _Transport)

    selection = rr.find(provider="fi_syke", station="894", quantity="discharge")
    cat_series_id = rr.series(selection)["series_id"][0]
    cat_facts_id = rr.series(selection)["facts_id"][0]
    picked = rr.pick(selection, series_id=[cat_series_id])

    first = rr.fetch(picked, start="2026-09-01", end="2026-09-01", cache="reuse")
    reused = rr.fetch(picked, start="2026-09-01", end="2026-09-01", cache="reuse")

    assert calls == 1
    assert first.issues == ()
    assert reused.issues == ()
    assert reused.data["series_id"].to_list() == [cat_series_id]
    assert reused.data["facts_id"].to_list() == [cat_facts_id]
    assert reused.data["value"].to_list() == [pytest.approx(17.5)]


def test_public_fetch_water_temperature_preserves_non_midnight_and_clips_by_timestamp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        {"Paikka_Id": 1664, "Aika": "2014-10-24T00:00:00", "Arvo": "3.0"},
        {"Paikka_Id": 1664, "Aika": "2014-10-25T00:00:00", "Arvo": "4.4"},
        {"Paikka_Id": 1664, "Aika": "2014-10-26T00:00:00", "Arvo": "2.5"},
        {"Paikka_Id": 1664, "Aika": "2014-10-26T07:00:00", "Arvo": "2.6"},
        {"Paikka_Id": 1664, "Aika": "2014-10-26T08:00:00", "Arvo": "2.4"},
        {"Paikka_Id": 1664, "Aika": "2014-11-01T07:00:00", "Arvo": "3.7"},
        {"Paikka_Id": 1664, "Aika": "2014-11-01T08:00:00", "Arvo": "3.6"},
        {"Paikka_Id": 1664, "Aika": "2014-11-02T07:00:00", "Arvo": "3.2"},
    ]
    content = _page(rows)

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            return TransportResponse(
                content, 200, _RETRIEVED_AT, "application/json", request.url, dict(request.params or {})
            )

    monkeypatch.setattr(discovery, "HttpClient", _Transport)
    selection = rr.find(provider="fi_syke", station="1664", quantity="temperature")

    date_only = rr.fetch(selection, start="2014-10-25", end="2014-11-01", cache="bypass")
    assert date_only.issues == ()
    sorted_date_only = date_only.data.sort("time")
    assert sorted_date_only["unit"].unique().to_list() == ["degC"]
    assert sorted_date_only["time_zone"].unique().to_list() == ["unknown"]
    assert list(zip(sorted_date_only["time"].to_list(), sorted_date_only["value"].to_list(), strict=True)) == [
        (datetime(2014, 10, 25, 0, 0), 4.4),
        (datetime(2014, 10, 26, 0, 0), 2.5),
        (datetime(2014, 10, 26, 7, 0), 2.6),
        (datetime(2014, 10, 26, 8, 0), 2.4),
        (datetime(2014, 11, 1, 7, 0), 3.7),
        (datetime(2014, 11, 1, 8, 0), 3.6),
    ]

    sub_day = rr.fetch(selection, start="2014-10-26T07:30:00", end="2014-10-26T08:30:00", cache="bypass")
    assert sub_day.issues == ()
    assert list(zip(sub_day.data["time"].to_list(), sub_day.data["value"].to_list(), strict=True)) == [
        (datetime(2014, 10, 26, 8, 0), 2.4),
    ]


def test_public_discovery_frequency_filter_excludes_water_temperature() -> None:
    daily = rr.find(provider="fi_syke", station="1664", frequency="P1D")
    assert sorted(rr.series(daily)["product_id"].to_list()) == ["discharge_reported", "stage_reported"]

    temp = rr.find(provider="fi_syke", station="1664", quantity="temperature")
    temp_series = rr.series(temp)
    assert temp_series["product_id"].to_list() == ["water_temperature_reported"]
    assert temp_series["frequency"].to_list() == [None]
    assert temp_series["frequency_state"].to_list() == ["source_silent"]
