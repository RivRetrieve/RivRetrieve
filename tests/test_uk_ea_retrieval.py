"""Source-independent tests of Environment Agency Hydrology API (``uk_ea``) acquisition (#586)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from rivretrieve._internal.engine import (
    FetchWindow,
    RenderedWindow,
    SourceAcquisition,
    StopConvention,
    Unit,
    UnknownTemporalSupport,
    WindowEndpoint,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.uk_ea.config import (
    MEASURE_NAMESPACE,
    UkEaReadingsCoordinates,
    config,
    window_declarations,
)
from rivretrieve._internal.providers.uk_ea.fetch import UkEaRequestPlanner, measure_url
from rivretrieve._internal.providers.uk_ea.series import PRODUCT_FACTS, physical_facts
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    OutcomeStatus,
    RetrievalOutcome,
    SourceIdentity,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.transport import TransportRequest, TransportResponse
from rivretrieve._internal.window_planning import plan_windows
from tests._planner_helpers import execute_planner_fetch

HOST = "https://environment.data.gov.uk/hydrology/id/measures/"
IDENTITY = "http://environment.data.gov.uk/hydrology/id/measures/"
FELSTED = "bf679fd0-8d8f-4815-a569-ec798d81f324"
FLOW_15 = ProductId("discharge_15min_instantaneous")
FLOW_MAX = ProductId("discharge_daily_max")
RETRIEVED = datetime(2026, 12, 20, 12, tzinfo=UTC)


def _measure(station: str, product: str) -> str:
    return f"{IDENTITY}{station}-{product}"


def _known(station: str, product: str) -> SourceSeries:
    measure = _measure(station, product)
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


def _fetch_window(start: datetime, end: datetime) -> FetchWindow:
    return _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end))


def _response(request: TransportRequest, status: int, body: object) -> TransportResponse:
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return TransportResponse(
        status_code=status,
        content=content,
        url=request.url,
        request_parameters=request.params or {},
        retrieved_at=RETRIEVED,
        content_type="application/json",
    )


def _measure_body(measure: str) -> dict[str, object]:
    return {"meta": {}, "items": [{"@id": measure, "period": 900}]}


def _readings(measure: str, rows: list[dict[str, object]], limit: int = 100_000) -> dict[str, object]:
    return {"meta": {"limit": limit}, "items": [{"measure": {"@id": measure}, **row} for row in rows]}


NOT_FOUND = {"meta": {}, "error": "Not Found", "message": "No results found"}


class _Source:
    """Answer measure and readings routes from per-measure handlers, recording every request."""

    def __init__(
        self,
        readings: Callable[[str, TransportRequest], TransportResponse],
        measures: Callable[[str, TransportRequest], TransportResponse] | None = None,
    ) -> None:
        self.readings = readings
        self.measures = measures
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        assert request.url.startswith(HOST)
        notation = request.url.removeprefix(HOST)
        if notation.endswith("/readings.json"):
            return self.readings(IDENTITY + notation.removesuffix("/readings.json"), request)
        measure = IDENTITY + notation.removesuffix(".json")
        if self.measures is not None:
            return self.measures(measure, request)
        return _response(request, 200, _measure_body(measure))


def _fetch(
    source: _Source,
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    start: datetime,
    end: datetime,
    *,
    known: tuple[SourceSeries, ...] | None = None,
) -> SourceAcquisition:
    window = _fetch_window(start, end)
    rendered = {product: plan_windows(window, window_declarations().products[product]) for product in products}
    if known is None:
        known = tuple(_known(station, str(product)) for station in stations for product in products)
    return execute_planner_fetch(
        UkEaRequestPlanner(), "uk_ea", stations, products, rendered, window, config(), source, known_series=known
    )


def _outcomes(acquired: SourceAcquisition) -> list[RetrievalOutcome]:
    return [*acquired.outcomes, *(o for item in acquired.interpretations for o in item.parsed.outcomes)]


def _rows(acquired: SourceAcquisition) -> pl.DataFrame:
    return pl.concat([item.parsed.rows for item in acquired.interpretations])


def _readings_requests(source: _Source) -> list[TransportRequest]:
    return [request for request in source.requests if request.url.endswith("/readings.json")]


def test_config_covers_the_eleven_products_in_gmt() -> None:
    cfg = config()
    assert cfg.zone == ZoneValue("+00:00")
    assert cfg.cache is None
    assert set(cfg.products) == set(PRODUCT_FACTS)
    for product, facts in PRODUCT_FACTS.items():
        product_config = cfg.products[ProductId(product)]
        assert product_config.coordinates.value == UkEaReadingsCoordinates(product)
        assert product_config.unit is {"m3/s": Unit.M3_S, "m": Unit.M, "degC": Unit.DEG_C}[facts.normalized_unit]
        assert product_config.semantics == UnknownTemporalSupport()


def test_windows_are_exclusive_utc_spans_sized_for_each_frequency() -> None:
    declarations = window_declarations().products
    assert set(declarations) == set(PRODUCT_FACTS)
    for product, facts in PRODUCT_FACTS.items():
        declaration = declarations[ProductId(product)]
        assert declaration.granularity == WindowGranularity("capped-span")
        assert declaration.rendering is WindowRenderingVocabulary.ISO_INSTANT
        assert declaration.stop_convention is StopConvention.EXCLUSIVE
        assert declaration.size == {"PT15M": 365, "P1D": 3653}[facts.frequency]
        assert declaration.fetch_padding is None


def test_measure_identity_is_requested_over_https_only() -> None:
    assert measure_url(IDENTITY + "loudsmill-hmin") == HOST + "loudsmill-hmin"
    for identity in (
        "https://environment.data.gov.uk/hydrology/id/measures/x",
        "http://environment.data.gov.uk/hydrology/id/stations/x",
        IDENTITY,
        IDENTITY + "x/readings",
    ):
        with pytest.raises(FatalContractError):
            measure_url(identity)


def test_each_span_reads_one_measure_after_checking_it_exists() -> None:
    def readings(measure: str, request: TransportRequest) -> TransportResponse:
        return _response(request, 200, _readings(measure, []))

    source = _Source(readings)
    acquired = _fetch(source, (FELSTED,), (FLOW_15, FLOW_MAX), datetime(2025, 1, 1), datetime(2026, 2, 3, 23, 59))

    assert [request.url for request in source.requests[:2]] == [
        f"{HOST}{FELSTED}-{FLOW_15}.json",
        f"{HOST}{FELSTED}-{FLOW_MAX}.json",
    ]
    params = [(request.url.removeprefix(HOST), request.params) for request in _readings_requests(source)]
    full = {"_limit": "100000", "_view": "full"}
    assert params == [
        (
            f"{FELSTED}-{FLOW_15}/readings.json",
            {"mineq-dateTime": "2025-01-01T00:00:00Z", "max-dateTime": "2026-01-01T00:00:00Z", **full},
        ),
        (
            f"{FELSTED}-{FLOW_15}/readings.json",
            {"mineq-dateTime": "2026-01-01T00:00:00Z", "max-dateTime": "2026-02-04T00:00:00Z", **full},
        ),
        (
            f"{FELSTED}-{FLOW_MAX}/readings.json",
            {"mineq-dateTime": "2025-01-01T00:00:00Z", "max-dateTime": "2026-02-04T00:00:00Z", **full},
        ),
    ]
    lookup_ids = {call.acquisition_id for call in acquired.calls}
    assert len(lookup_ids) == 2
    assert all(set(payload.prerequisite_acquisition_ids) <= lookup_ids for payload in acquired.value)
    assert {outcome.status for outcome in _outcomes(acquired)} == {OutcomeStatus.EMPTY}


def test_a_missing_reading_stays_a_null_row_with_its_annotations() -> None:
    rows = [
        {"date": "2026-11-01", "dateTime": "2026-11-01T22:00:00", "value": 0.218, "quality": "Good",
         "completeness": "Complete", "valid": "10000", "invalid": "0", "missing": "0"},
        {"date": "2026-11-02", "dateTime": "2026-11-02T23:59:59", "quality": "Missing"},
        {"date": "2026-11-03", "dateTime": "2026-11-03T00:00:00", "value": 3, "quality": "Unchecked",
         "qcode": "ExtrapolateUpperPart", "valid": 9270, "missing": 729},
    ]  # fmt: skip

    def readings(measure: str, request: TransportRequest) -> TransportResponse:
        return _response(request, 200, _readings(measure, rows))

    acquired = _fetch(_Source(readings), (FELSTED,), (FLOW_MAX,), datetime(2026, 11, 1), datetime(2026, 11, 3, 23))

    [interpreted] = acquired.interpretations
    parsed = interpreted.parsed
    known = _known(FELSTED, str(FLOW_MAX))
    [definition] = parsed.series
    assert (definition.series_id, definition.identity.published_id, definition.identity.origin) == (
        known.series_id,
        known.identity.published_id,
        "response",
    )
    assert definition.facts == known.facts
    assert parsed.rows.select("time", "value", "time_zone", "series_id", "source_unit").to_dicts() == [
        {"time": datetime(2026, 11, 1, 22), "value": 0.218, "time_zone": "+00:00", "series_id": known.series_id,
         "source_unit": "m3/s"},
        {"time": datetime(2026, 11, 2, 23, 59, 59), "value": None, "time_zone": "+00:00",
         "series_id": known.series_id, "source_unit": "m3/s"},
        {"time": datetime(2026, 11, 3), "value": 3.0, "time_zone": "+00:00", "series_id": known.series_id,
         "source_unit": "m3/s"},
    ]  # fmt: skip
    annotations = parsed.annotations.observation_tables["uk_ea.readings"].rows
    assert annotations.select("date", "quality", "qcode", "valid", "missing").to_dicts() == [
        {"date": "2026-11-01", "quality": "Good", "qcode": None, "valid": "10000", "missing": "0"},
        {"date": "2026-11-02", "quality": "Missing", "qcode": None, "valid": None, "missing": None},
        {"date": "2026-11-03", "quality": "Unchecked", "qcode": "ExtrapolateUpperPart", "valid": "9270",
         "missing": "729"},
    ]  # fmt: skip
    [outcome] = parsed.outcomes
    assert (outcome.status, outcome.series_id, outcome.coverage) == (
        OutcomeStatus.SUCCESS,
        known.series_id,
        "interval",
    )
    assert parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE
    assert parsed.issues == ()


def test_an_empty_window_unknown_measure_and_failed_requests_stay_distinct() -> None:
    a, b, c, d, e = "a-station", "b-station", "c-station", "d-station", "e-station"

    def measures(measure: str, request: TransportRequest) -> TransportResponse:
        if measure.startswith(IDENTITY + b):
            return _response(request, 404, NOT_FOUND)
        if measure.startswith(IDENTITY + c):
            return _response(request, 404, b"<html>Not Found</html>")
        if measure.startswith(IDENTITY + e):
            return _response(request, 404, {"error": "Not Found", "message": "Gateway route missing"})
        return _response(request, 200, _measure_body(measure))

    def readings(measure: str, request: TransportRequest) -> TransportResponse:
        if measure.startswith(IDENTITY + d):
            return _response(request, 503, b"busy")
        return _response(request, 200, _readings(measure, []))

    source = _Source(readings, measures)
    acquired = _fetch(source, (a, b, c, d, e), (FLOW_MAX,), datetime(2030, 1, 1), datetime(2030, 1, 2))

    by_station = {outcome.station_id: outcome for outcome in _outcomes(acquired)}
    assert by_station[a].status is OutcomeStatus.EMPTY
    assert by_station[b].status is OutcomeStatus.NO_MATCH
    assert "No results found" in (by_station[b].reason or "")
    assert c not in by_station and d not in by_station and e not in by_station
    failed = {item.series.station_id: item for item in acquired.failed_requests}
    assert set(failed) == {c, d, e}
    assert failed[c].request.url == f"{HOST}{c}-{FLOW_MAX}.json"
    assert failed[d].request.url == f"{HOST}{d}-{FLOW_MAX}/readings.json"
    assert {issue.code for issue in acquired.issues} >= {"source.no_match"}
    no_match_inventory = next(item for item in acquired.inventories if item.scope.station_ids == (b,))
    assert (no_match_inventory.members, no_match_inventory.completeness) == ((), InventoryCompleteness.COMPLETE)
    assert {request.url for request in _readings_requests(source)} == {
        f"{HOST}{a}-{FLOW_MAX}/readings.json",
        f"{HOST}{d}-{FLOW_MAX}/readings.json",
    }


def test_a_response_at_its_limit_is_split_and_never_reported_complete() -> None:
    # 2026-11-02T00:00:00 sits exactly on the split point: it must come back once, from the second half.
    stamps = ["2026-11-01T00:00:00", "2026-11-01T15:00:00", "2026-11-02T00:00:00", "2026-11-02T15:00:00"]

    def readings(measure: str, request: TransportRequest) -> TransportResponse:
        start = datetime.fromisoformat(str(request.params["mineq-dateTime"]).removesuffix("Z"))
        stop = datetime.fromisoformat(str(request.params["max-dateTime"]).removesuffix("Z"))
        inside = [stamp for stamp in stamps if start <= datetime.fromisoformat(stamp) < stop]
        # The source cuts the answer off at its limit of three rows.
        return _response(request, 200, _readings(measure, [{"dateTime": s, "value": 1.0} for s in inside[:3]], 3))

    source = _Source(readings)
    acquired = _fetch(source, (FELSTED,), (FLOW_MAX,), datetime(2026, 11, 1), datetime(2026, 11, 2, 23))

    windows = [(r.params["mineq-dateTime"], r.params["max-dateTime"]) for r in _readings_requests(source)]
    assert windows == [
        ("2026-11-01T00:00:00Z", "2026-11-03T00:00:00Z"),
        ("2026-11-01T00:00:00Z", "2026-11-02T00:00:00Z"),
        ("2026-11-02T00:00:00Z", "2026-11-03T00:00:00Z"),
    ]
    assert _rows(acquired)["time"].dt.strftime("%Y-%m-%dT%H:%M:%S").to_list() == stamps
    assert [outcome.status for outcome in _outcomes(acquired)] == [OutcomeStatus.SUCCESS] * 2
    assert len(acquired.calls) == 2  # the measure check and the parent that reached its limit


def test_a_one_second_window_at_its_limit_fails() -> None:
    def readings(measure: str, request: TransportRequest) -> TransportResponse:
        return _response(request, 200, _readings(measure, [{"dateTime": "2026-11-01T00:00:00", "value": 1.0}], 1))

    window = RenderedWindow(
        "2026-11-01T00:00:00Z",
        "2026-11-01T00:00:01Z",
        _fetch_window(datetime(2026, 11, 1), datetime(2026, 11, 1, 0, 0, 0, 999999)),
    )
    source = _Source(readings)
    acquired = execute_planner_fetch(
        UkEaRequestPlanner(),
        "uk_ea",
        (FELSTED,),
        (FLOW_15,),
        {FLOW_15: (window,)},
        window.bounds,
        config(),
        source,
        known_series=(_known(FELSTED, str(FLOW_15)),),
    )
    [outcome] = _outcomes(acquired)
    assert outcome.status is OutcomeStatus.FAILED
    assert "limit of 1 rows" in (outcome.reason or "")
    assert [issue.code for issue in acquired.issues] == ["source.acquisition_incomplete"]
    assert acquired.interpretations == ()


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"not json", "not valid JSON"),
        ([], "not a JSON object"),
        ({"items": []}, "meta.limit"),
        ({"meta": {"limit": "100000"}, "items": []}, "meta.limit"),
        ({"meta": {"limit": 10}, "items": {}}, "items list"),
        ({"meta": {"limit": 10}, "items": ["x"]}, "not a JSON object"),
        ({"meta": {"limit": 10}, "items": [{"measure": {"@id": "other"}, "dateTime": "2026-11-01T00:00:00"}]},
         "does not belong"),
        ("row", {"dateTime": "2026-11-01T00:00:00Z"}),
        ("row", {"dateTime": "2026-11-01"}),
        ("row", {"dateTime": "2026-02-30T00:00:00"}),
        ("row", {"dateTime": "2026-11-03T00:00:00"}),
        ("row", {"dateTime": "2026-10-31T23:59:59"}),
        ("row", {"dateTime": "2026-11-01T00:00:00", "value": "0.2"}),
        ("row", {"dateTime": "2026-11-01T00:00:00", "value": True}),
        ("row", {"dateTime": "2026-11-01T00:00:00", "value": float("nan")}),
        ("row", {"dateTime": "2026-11-01T00:00:00", "value": float("inf")}),
        ("row", {"dateTime": "2026-11-01T00:00:00", "value": float("-inf")}),
        ("row", {"dateTime": "2026-11-01T00:00:00", "valid": 92.7}),
    ],
)  # fmt: skip
def test_a_malformed_readings_response_fails_as_unsupported_structure(body: object, reason: object) -> None:
    def readings(measure: str, request: TransportRequest) -> TransportResponse:
        if body == "row":
            assert isinstance(reason, dict)
            return _response(request, 200, _readings(measure, [reason]))
        return _response(request, 200, body)

    acquired = _fetch(_Source(readings), (FELSTED,), (FLOW_MAX,), datetime(2026, 11, 1), datetime(2026, 11, 2, 23))

    [outcome] = _outcomes(acquired)
    assert outcome.status is OutcomeStatus.FAILED
    if isinstance(reason, str):
        assert reason in (outcome.reason or "")
    assert [issue.code for issue in acquired.issues] == ["source.unsupported_structure"]
    assert acquired.interpretations == ()


@pytest.mark.parametrize(
    "body",
    [b"{", {"items": []}, {"items": [{"@id": IDENTITY + "other"}]}, {"items": [{}, {}]}],
)
def test_a_malformed_measure_response_fails_without_reading(body: object) -> None:
    def readings(measure: str, request: TransportRequest) -> TransportResponse:
        raise AssertionError("readings must not be requested")

    def measures(measure: str, request: TransportRequest) -> TransportResponse:
        return _response(request, 200, body)

    acquired = _fetch(
        _Source(readings, measures), (FELSTED,), (FLOW_MAX,), datetime(2026, 11, 1), datetime(2026, 11, 2)
    )
    [outcome] = _outcomes(acquired)
    assert outcome.status is OutcomeStatus.FAILED
    assert [issue.code for issue in acquired.issues] == ["source.unsupported_structure"]


def test_a_station_product_without_one_known_measure_is_a_contract_error() -> None:
    source = _Source(lambda measure, request: _response(request, 200, _readings(measure, [])))
    with pytest.raises(FatalContractError, match="known measure identity"):
        _fetch(source, (FELSTED,), (FLOW_MAX,), datetime(2026, 11, 1), datetime(2026, 11, 2), known=())
    other = _known(FELSTED, str(FLOW_MAX)).model_copy(
        update={"identity": SourceIdentity(namespace=MEASURE_NAMESPACE, published_id=IDENTITY + "x", origin="catalogue",
                                           evidence=("e",))}
    )  # fmt: skip
    with pytest.raises(FatalContractError, match="known measure identity"):
        _fetch(
            source,
            (FELSTED,),
            (FLOW_MAX,),
            datetime(2026, 11, 1),
            datetime(2026, 11, 2),
            known=(_known(FELSTED, str(FLOW_MAX)), other),
        )
    assert source.requests == []


def test_parse_reports_a_payload_at_its_limit_as_failed() -> None:
    from rivretrieve._internal.engine import Payload, SourceCallOrigin, SourceCoordinates, UnknownOriginFact
    from rivretrieve._internal.providers.uk_ea.parse import parse

    measure = _measure(FELSTED, str(FLOW_MAX))
    rows = [{"dateTime": "2026-11-01T00:00:00", "value": 1.0}, {"dateTime": "2026-11-01T01:00:00", "value": 2.0}]
    payload = Payload(
        SourceCoordinates(UkEaReadingsCoordinates(str(FLOW_MAX), measure)),
        ((FELSTED, FLOW_MAX),),
        _fetch_window(datetime(2026, 11, 1), datetime(2026, 11, 1) + timedelta(days=1, microseconds=-1)),
        json.dumps(_readings(measure, rows, 2)).encode(),
        SourceCallOrigin("u", {}, 200, RETRIEVED, "application/json", UnknownOriginFact(), UnknownOriginFact()),
        (),
    )
    parsed = parse(payload, config())
    assert [outcome.status for outcome in parsed.outcomes] == [OutcomeStatus.FAILED]
    assert parsed.outcomes[0].calls == (payload.acquisition_id,)
    assert [issue.code for issue in parsed.issues] == ["source.acquisition_incomplete"]
    assert parsed.rows.is_empty()
    unlimited = parse(replace(payload, content=json.dumps(_readings(measure, rows, 3)).encode()), config())
    assert [outcome.status for outcome in unlimited.outcomes] == [OutcomeStatus.SUCCESS]
    assert unlimited.rows.height == 2


def test_parse_rejects_unplanned_coordinates() -> None:
    from rivretrieve._internal.engine import Payload, SourceCallOrigin, SourceCoordinates, UnknownOriginFact
    from rivretrieve._internal.providers.uk_ea.parse import parse

    origin = SourceCallOrigin("u", {}, 200, RETRIEVED, "application/json", UnknownOriginFact(), UnknownOriginFact())
    window = _fetch_window(datetime(2026, 11, 1), datetime(2026, 11, 2))
    for coordinates in (UkEaReadingsCoordinates(str(FLOW_MAX)), UkEaReadingsCoordinates(str(FLOW_15), "m")):
        payload = Payload(SourceCoordinates(coordinates), ((FELSTED, FLOW_MAX),), window, b"{}", origin, ())
        with pytest.raises(FatalContractError):
            parse(payload, config())
