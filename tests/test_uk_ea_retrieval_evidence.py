"""Recorded genuine-source tests of Environment Agency Hydrology API (``uk_ea``) retrieval rules (#586).

Each test replays retained responses of 20 December 2026 through the request
planner, or reads them directly where a rule concerns the source alone.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

from rivretrieve._internal.engine import (
    FetchWindow,
    SourceAcquisition,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.uk_ea.config import MEASURE_NAMESPACE, config, window_declarations
from rivretrieve._internal.providers.uk_ea.fetch import UkEaRequestPlanner
from rivretrieve._internal.providers.uk_ea.parse import decode_readings
from rivretrieve._internal.providers.uk_ea.series import physical_facts
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    RetrievalOutcome,
    SourceIdentity,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.transport import TransportRequest, TransportResponse
from rivretrieve._internal.window_planning import plan_windows
from tests._planner_helpers import execute_planner_fetch

_SCOPE = "maintenance/observations/uk_ea/retrieval"
_IDENTITY = "http://environment.data.gov.uk/hydrology/id/measures/"
FELSTED = "bf679fd0-8d8f-4815-a569-ec798d81f324"
COSFORD = "d52d0eab-1e64-4d76-a1f2-e81c7948d2c0"
COMPOSITE = "a1041edf-26a8-46d1-a066-91900f494f49_2536"

pytestmark = pytest.mark.recorded(_SCOPE)


@pytest.fixture
def web(retained_evidence_root: Path) -> Path:
    return retained_evidence_root / _SCOPE / "retrieval_web"


def _document(web: Path, name: str) -> dict[str, object]:
    return json.loads((web / f"uk-ea-retrieval-{name}.body").read_bytes())


def _decode(web: Path, name: str, measure: str, start: datetime, stop: datetime):
    content = (web / f"uk-ea-retrieval-{name}.body").read_bytes()
    return decode_readings(content, measure=_IDENTITY + measure, start=start, end=stop - timedelta(microseconds=1))


def _stamps(web: Path, name: str) -> list[str]:
    items = _document(web, name)["items"]
    assert isinstance(items, list)
    return [item["dateTime"] for item in items]


class _Replay:
    """Answer a request only with the retained response for exactly its URL and parameters."""

    def __init__(self, web: Path) -> None:
        self._records: dict[tuple[str, frozenset[tuple[str, str]]], tuple[dict[str, object], bytes]] = {}
        for path in web.glob("*.receipt.json"):
            receipt = json.loads(path.read_bytes())
            parts = urlsplit(receipt["request_url"])
            url = f"{parts.scheme}://{parts.netloc}{parts.path}"
            params = frozenset(parse_qsl(parts.query, keep_blank_values=True))
            body = path.with_name(path.name.removesuffix(".receipt.json") + ".body").read_bytes()
            self._records[(url, params)] = (receipt, body)
        self.used: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        key = (request.url, frozenset((str(k), str(v)) for k, v in (request.params or {}).items()))
        receipt, body = self._records[key]
        self.used.append(str(receipt["acquisition_id"]))
        return TransportResponse(
            status_code=int(receipt["status_code"]),  # type: ignore[arg-type]
            content=body,
            url=request.url,
            request_parameters=dict(request.params or {}),
            retrieved_at=datetime.fromisoformat(str(receipt["acquired_at"])),
            content_type=str(receipt["response_headers"]["Content-Type"]),  # type: ignore[index]
        )


def _known(station: str, product: str, notation: str) -> SourceSeries:
    measure = _IDENTITY + notation
    return SourceSeries(
        series_id=stable_id("uk_ea", station, MEASURE_NAMESPACE, measure),
        provider_id="uk_ea",
        station_id=station,
        product_id=product,
        identity=SourceIdentity(
            namespace=MEASURE_NAMESPACE,
            published_id=measure,
            origin="catalogue",
            evidence=("catalogue:uk_ea:source.station.listing",),
        ),
        facts=(physical_facts(product),),
    )


def _window(start: datetime, stop: datetime) -> FetchWindow:
    return _make_fetch_window(
        WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(stop - timedelta(microseconds=1))
    )


def _replay(
    web: Path, station: str, product: str, notation: str, start: datetime, stop: datetime
) -> tuple[SourceAcquisition, _Replay]:
    window = _window(start, stop)
    rendered = plan_windows(window, window_declarations().products[ProductId(product)])
    replay = _Replay(web)
    acquired = execute_planner_fetch(
        UkEaRequestPlanner(),
        "uk_ea",
        (station,),
        (ProductId(product),),
        {ProductId(product): rendered},
        window,
        config(),
        replay,
        known_series=(_known(station, product, notation),),
    )
    return acquired, replay


def _outcomes(acquired: SourceAcquisition) -> list[RetrievalOutcome]:
    return [*acquired.outcomes, *(o for item in acquired.interpretations for o in item.parsed.outcomes)]


def test_an_unknown_measure_is_no_match_although_its_readings_route_answers_empty(web: Path) -> None:
    notation = f"{FELSTED}-level-m-86400-m-qualified"
    assert _document(web, "readings-felsted-level-mean-absent")["items"] == []

    acquired, replay = _replay(web, FELSTED, "stage_daily_min", notation, datetime(2026, 11, 1), datetime(2026, 11, 2))

    assert replay.used == ["uk-ea-retrieval-measure-felsted-level-mean-absent"]
    [outcome] = _outcomes(acquired)
    assert outcome.status is OutcomeStatus.NO_MATCH
    assert acquired.failed_requests == ()


def test_an_existing_measure_with_an_empty_window_is_empty(web: Path) -> None:
    acquired, replay = _replay(
        web,
        FELSTED,
        "discharge_15min_instantaneous",
        f"{FELSTED}-flow-i-900-m3s-qualified",
        datetime(2030, 1, 1),
        datetime(2030, 1, 2),
    )
    assert replay.used == [
        "uk-ea-retrieval-measure-felsted-flow-i-900",
        "uk-ea-retrieval-readings-felsted-flow-i-900-empty-window",
    ]
    assert [outcome.status for outcome in _outcomes(acquired)] == [OutcomeStatus.EMPTY]


def test_a_published_measure_without_readings_is_empty_over_a_whole_daily_span(web: Path) -> None:
    acquired, replay = _replay(
        web,
        COSFORD,
        "water_temperature_daily_mean",
        f"{COSFORD}-temp-m-86400-C-qualified",
        datetime(2016, 1, 1),
        datetime(2026, 1, 1),
    )
    assert replay.used == ["uk-ea-retrieval-measure-cosford-temp-m", "uk-ea-retrieval-readings-cosford-temp-m-span"]
    assert [outcome.status for outcome in _outcomes(acquired)] == [OutcomeStatus.EMPTY]


def test_missing_readings_stay_null_rows_with_their_quality(web: Path) -> None:
    acquired, replay = _replay(
        web,
        COMPOSITE,
        "water_temperature_15min_instantaneous",
        f"{COMPOSITE}-temp-i-900-C-qualified",
        datetime(2026, 3, 28),
        datetime(2026, 3, 31),
    )
    assert replay.used[-1] == "uk-ea-retrieval-readings-temp-i-900-composite-missing"
    [interpreted] = acquired.interpretations
    rows = interpreted.parsed.rows
    quality = interpreted.parsed.annotations.observation_tables["uk_ea.readings"].rows["quality"]
    assert rows.height == 288
    assert rows["value"].null_count() == 245
    assert (rows["value"].is_null() == (quality == "Missing")).all()
    assert [outcome.status for outcome in interpreted.parsed.outcomes] == [OutcomeStatus.SUCCESS]


def test_a_planned_year_of_15_minute_readings_stays_well_under_the_limit(web: Path) -> None:
    acquired, replay = _replay(
        web,
        FELSTED,
        "discharge_15min_instantaneous",
        f"{FELSTED}-flow-i-900-m3s-qualified",
        datetime(2025, 1, 1),
        datetime(2026, 1, 1),
    )
    assert replay.used[-1] == "uk-ea-retrieval-readings-felsted-flow-i-900-span-2025"
    [interpreted] = acquired.interpretations
    assert interpreted.parsed.rows.height == 35_040
    assert [outcome.status for outcome in interpreted.parsed.outcomes] == [OutcomeStatus.SUCCESS]


def test_daily_extremes_are_selected_by_their_own_stamps(web: Path) -> None:
    acquired, _ = _replay(
        web,
        FELSTED,
        "discharge_daily_max",
        f"{FELSTED}-flow-max-86400-m3s-qualified",
        datetime(2026, 10, 31),
        datetime(2026, 11, 10),
    )
    [interpreted] = acquired.interpretations
    times = interpreted.parsed.rows["time"].dt.strftime("%Y-%m-%dT%H:%M:%S").to_list()
    assert times == _stamps(web, "readings-felsted-flow-max-nov")
    assert times[:2] == ["2026-11-01T00:00:00", "2026-11-01T22:00:00"]
    # A stamp late in the day belongs to the window that contains it, and only that one.
    assert _stamps(web, "readings-felsted-flow-max-before-late-stamp") == ["2026-11-01T00:00:00"]
    assert _stamps(web, "readings-felsted-flow-max-from-late-stamp") == ["2026-11-01T22:00:00"]


def test_daily_means_keep_their_0900_stamps_and_published_percentages(web: Path) -> None:
    acquired, _ = _replay(
        web,
        FELSTED,
        "discharge_daily_mean",
        f"{FELSTED}-flow-m-86400-m3s-qualified",
        datetime(2026, 11, 1),
        datetime(2026, 11, 10),
    )
    [interpreted] = acquired.interpretations
    times = interpreted.parsed.rows["time"].to_list()
    assert len(times) == 9 and {time.strftime("%H:%M:%S") for time in times} == {"09:00:00"}
    valid = interpreted.parsed.annotations.observation_tables["uk_ea.readings"].rows["valid"].to_list()
    assert all(isinstance(value, str) for value in valid)


def test_utc_filters_select_published_gmt_stamps_while_offsets_shift_them(web: Path) -> None:
    assert _stamps(web, "readings-felsted-flow-i-900-bst-utc") == [
        "2026-07-01T00:30:00",
        "2026-07-01T00:45:00",
        "2026-07-01T01:00:00",
        "2026-07-01T01:15:00",
    ]
    assert _stamps(web, "readings-felsted-flow-i-900-bst-offset") == [
        "2026-06-30T23:30:00",
        "2026-06-30T23:45:00",
        "2026-07-01T00:00:00",
        "2026-07-01T00:15:00",
    ]


def test_split_windows_partition_a_day_exactly(web: Path) -> None:
    notation = f"{FELSTED}-flow-i-900-m3s-qualified"
    day = _decode(web, "readings-felsted-flow-i-900-day", notation, datetime(2026, 11, 1), datetime(2026, 11, 2))
    first = _decode(
        web, "readings-felsted-flow-i-900-day-first-half", notation, datetime(2026, 11, 1), datetime(2026, 11, 1, 12)
    )
    second = _decode(
        web, "readings-felsted-flow-i-900-day-second-half", notation, datetime(2026, 11, 1, 12), datetime(2026, 11, 2)
    )
    assert list(day.items) == [*first.items, *second.items]
    assert len(day.items) == 96 and not day.reached_limit


def test_a_response_at_its_limit_is_detected_and_the_limit_is_always_stated(web: Path) -> None:
    notation = f"{FELSTED}-flow-i-900-m3s-qualified"
    bounds = (datetime(2026, 11, 1), datetime(2026, 11, 2))
    limited = _decode(web, "readings-felsted-flow-i-900-day-limit-10", notation, *bounds)
    assert (len(limited.items), limited.limit, limited.reached_limit) == (10, 10, True)
    full = _decode(web, "readings-felsted-flow-i-900-day", notation, *bounds)
    assert list(limited.items) == list(full.items[:10])
    assert _decode(web, "readings-felsted-flow-i-900-day-default-limit", notation, *bounds).limit == 100_000
    assert _decode(web, "readings-felsted-flow-i-900-day-limit-over-hard", notation, *bounds).limit == 2_000_000
