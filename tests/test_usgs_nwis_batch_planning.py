"""Test-first contract and batching suite for migrated USGS Water Data request planning."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest

from rivretrieve._internal import engine
from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.usgs_nwis.config import UsgsNwisSourceCoordinates, config
from rivretrieve._internal.providers.usgs_nwis.metadata import source_series
from rivretrieve._internal.request_planning import ConsumerNeed, execute_planned_acquisition
from rivretrieve._internal.request_policy import (
    ConstraintBasis,
    OperatingRecommendation,
    PublisherServicePolicy,
    resolve_service_policy,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    OutcomeStatus,
    RestrictionKind,
    SeriesScope,
    SeriesWindow,
    TimeAxis,
)
from rivretrieve._internal.transport import TransportFailure, TransportFailureReason, TransportResponse

DAILY_FLOW = ProductId("discharge_daily_mean")
DAILY_STAGE = ProductId("stage_daily_mean")
INST_FLOW = ProductId("discharge_instantaneous")

STATIONS = ("01010000", "01020000", "01030000")
LOCATIONS = {station: f"USGS-{station}" for station in STATIONS}


def _need(
    station: str,
    product: ProductId = DAILY_FLOW,
    *,
    start: datetime = datetime(2020, 1, 1),
    end: datetime = datetime(2020, 1, 10, 23, 59, 59, 999999),
    rendered: tuple[engine.RenderedWindow, ...] | None = None,
    scope: SeriesScope | None = None,
    known_series: tuple = (),
) -> ConsumerNeed:
    fetch_win = engine._make_fetch_window(
        engine.WindowEndpoint.from_datetime(start),
        engine.WindowEndpoint.from_datetime(end),
    )
    coords = config().products[product].coordinates.value
    assert isinstance(coords, UsgsNwisSourceCoordinates)
    axis = TimeAxis.UTC if coords.endpoint == "continuous" else TimeAxis.NATIVE
    if rendered is None:
        if coords.endpoint == "continuous":
            rendered = (
                engine.RenderedWindow(
                    start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    bounds=fetch_win,
                ),
            )
        else:
            rendered = (
                engine.RenderedWindow(
                    start.date().isoformat(),
                    end.date().isoformat(),
                    bounds=fetch_win,
                ),
            )
    return ConsumerNeed(
        station=station,
        product=product,
        scope=scope or SeriesScope(provider_ids=("usgs_nwis",), station_ids=(station,), product_ids=(str(product),)),
        known_series=known_series,
        interval=RequestedInterval(start, end, axis=axis),
        window=SeriesWindow(start=start, end=end, axis=axis),
        fetch_window=fetch_win,
        rendered=rendered,
    )


def _feature(station: str, ts_id: str, day: str = "2020-01-01", value: str = "10.5", **props_override):
    props = {
        "time_series_id": ts_id,
        "monitoring_location_id": f"USGS-{station}",
        "parameter_code": "00060",
        "statistic_id": "00003",
        "unit_of_measure": "ft^3/s",
        "time": day,
        "value": value,
        "approval_status": "Approved",
        "qualifier": None,
        **props_override,
    }
    return {"type": "Feature", "id": f"{station}-{ts_id}-{day}", "properties": props}


def _page(*features, next_url: str | None = None) -> bytes:
    return json.dumps(
        {
            "type": "FeatureCollection",
            "features": list(features),
            "links": [] if next_url is None else [{"rel": "next", "href": next_url}],
        }
    ).encode()


def _definition(station: str, ts_id: str):
    return source_series(
        _feature(station, ts_id)["properties"],
        station,
        str(DAILY_FLOW),
        UsgsNwisSourceCoordinates("daily", "00060", "00003"),
        metadata=False,
        monitoring_location_id=f"USGS-{station}",
    )


class _RecordingTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        if not self.responses:
            raise AssertionError("Unexpected request beyond scripted responses")
        item = self.responses.pop(0)
        if item == "fail-429":
            raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=429)
        return TransportResponse(
            item,
            200,
            datetime(2026, 9, 22, tzinfo=UTC),
            "application/geo+json",
            request.url,
            request.params or {},
        )


def _policy_override(*, batch_size: int | None = None, page_size: int | None = None):
    policy = resolve_service_policy(
        PublisherServicePolicy(
            service_id="usgs_nwis.waterdata",
            host_origins=("https://api.waterdata.usgs.gov",),
            operations=("observations",),
            recommendations=OperatingRecommendation(
                minimum_interval_seconds=0.0,
                max_in_flight=2,
                batch_size=batch_size,
                page_size=page_size,
            ),
        ),
        provider_ids=("usgs_nwis",),
    )
    return {"usgs_nwis.waterdata": policy}


def test_packs_compatible_all_stations_into_comma_separated_batch():
    from rivretrieve._internal.providers.usgs_nwis.config import UsgsNwisBatchCoordinates
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    needs = tuple(_need(st) for st in STATIONS)
    plan = planner.plan_observations(needs, {}, config())
    assert len(plan.requests) == 1
    req = plan.requests[0]
    assert req.service_id == "usgs_nwis.waterdata"
    assert isinstance(req.source_coordinates.value, UsgsNwisBatchCoordinates)
    assert req.source_coordinates.value.monitoring_locations == tuple((s, LOCATIONS[s]) for s in STATIONS)
    assert req.request.params["monitoring_location_id"] == "USGS-01010000,USGS-01020000,USGS-01030000"
    assert req.request.params["limit"] == 50_000


def test_row_budget_keeps_1yr_continuous_unbatched_while_short_daily_batches():
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    # 1 year of continuous 15-min data ~= 365 * 96 = 35,040 rows -> 2 stations exceed 40,000 budget
    long_cont_needs = tuple(
        _need(st, INST_FLOW, start=datetime(2020, 1, 1), end=datetime(2020, 12, 31, 23, 59, 59, 999999))
        for st in STATIONS
    )
    long_plan = planner.plan_observations(long_cont_needs, {}, config())
    assert len(long_plan.requests) == 3

    # 10-day daily (~15 rows/station) packs all 3 into 1 batch
    short_daily_needs = tuple(_need(st, DAILY_FLOW) for st in STATIONS)
    short_plan = planner.plan_observations(short_daily_needs, {}, config())
    assert len(short_plan.requests) == 1


def test_url_length_cap_splits_batches_deterministically():
    from urllib.parse import urlencode

    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    many_stations = tuple(f"0101{idx:04d}" for idx in range(150))
    locations = {st: f"USGS-{st}-VERY-LONG-MONITORING-LOCATION-ID" for st in many_stations}
    planner = UsgsNwisRequestPlanner(locations)
    needs = tuple(_need(st) for st in many_stations[:60])
    captured_requests: list[object] = []

    class _CountingTransport:
        def send(self, request):
            captured_requests.append(request)
            return TransportResponse(
                json.dumps({"type": "FeatureCollection", "features": []}).encode(),
                200,
                datetime(2026, 9, 22, tzinfo=UTC),
                "application/geo+json",
                request.url,
                request.params or {},
            )

    # Set batch_size=100 so URL length (<= 2000), not count cap, splits the 60 stations.
    execute_planned_acquisition(
        planner,
        needs,
        config(),
        _CountingTransport(),
        service_policies=_policy_override(batch_size=100),
    )
    assert len(captured_requests) > 1
    for request in captured_requests:
        full_url = f"{request.url}?{urlencode(request.params or {})}"
        assert len(full_url) <= 2000
    assert max(len(request.params["monitoring_location_id"].split(",")) for request in captured_requests) < 50


def test_never_combines_distinct_parameters_statistics_endpoints_or_windows():
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    needs = (
        _need("01010000", DAILY_FLOW, start=datetime(2020, 1, 1), end=datetime(2020, 1, 10)),
        _need("01020000", DAILY_STAGE, start=datetime(2020, 1, 1), end=datetime(2020, 1, 10)),
        _need("01030000", INST_FLOW, start=datetime(2020, 1, 1), end=datetime(2020, 1, 10)),
        _need("01010000", DAILY_FLOW, start=datetime(2020, 2, 1), end=datetime(2020, 2, 10)),
    )
    plan = planner.plan_observations(needs, {}, config())
    assert len(plan.requests) == 4


def test_explicit_selector_and_singleton_preserve_singleton_wire_format():
    from rivretrieve._internal.providers.usgs_nwis.config import UsgsNwisSourceCoordinates
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    single_plan = planner.plan_observations((_need("01010000"),), {}, config())
    assert len(single_plan.requests) == 1
    assert isinstance(single_plan.requests[0].source_coordinates.value, UsgsNwisSourceCoordinates)
    assert single_plan.requests[0].request.params["monitoring_location_id"] == "USGS-01010000"

    explicit_needs = tuple(
        _need(
            st,
            scope=SeriesScope(
                provider_ids=("usgs_nwis",),
                station_ids=(st,),
                product_ids=(str(DAILY_FLOW),),
                restriction=RestrictionKind.EXPLICIT,
                variants=("alpha",),
            ),
        )
        for st in STATIONS[:2]
    )
    explicit_plan = planner.plan_observations(explicit_needs, {}, config())
    assert len(explicit_plan.requests) == 2
    for req in explicit_plan.requests:
        assert isinstance(req.source_coordinates.value, UsgsNwisSourceCoordinates)
        assert req.request.params["time_series_id"] == "alpha"


def test_batched_interleaved_multipage_chain_tracks_empty_and_no_match():
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    ended = _definition("01010000", "ended")
    needs = (
        _need("01010000", known_series=(ended,)),
        _need("01020000"),
        _need("01030000"),
    )
    base_url = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items"
    next_href = (
        f"{base_url}?f=json&monitoring_location_id=USGS-01010000%2CUSGS-01020000%2CUSGS-01030000"
        "&parameter_code=00060&statistic_id=00003&datetime=2020-01-01%2F2020-01-10"
        "&limit=50000&skipGeometry=true&cursor=page2"
    )
    first_page = _page(
        _feature("01010000", "alpha", "2020-01-01", "11.0"),
        _feature("01020000", "beta", "2020-01-02", "22.0"),
        next_url=next_href,
    )
    second_page = _page(_feature("01010000", "alpha", "2020-01-03", "13.0"))
    transport = _RecordingTransport(first_page, second_page)

    acquired = execute_planned_acquisition(planner, needs, config(), transport)
    assert len(transport.requests) == 2
    assert len(acquired.value) == 2
    assert len(acquired.inventories) == 3
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in acquired.inventories)

    # Check EMPTY for unseen known series on 01010000 and NO_MATCH for 01030000
    by_station = {(o.station_id, o.series_id, o.status) for o in acquired.outcomes}
    assert ("01010000", ended.series_id, OutcomeStatus.EMPTY) in by_station
    assert ("01030000", None, OutcomeStatus.NO_MATCH) in by_station


def test_batched_cross_page_duplicate_stops_and_marks_unsupported_and_unresolved():
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    needs = (_need("01010000"), _need("01020000"))
    base_url = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items"
    next_href = (
        f"{base_url}?f=json&monitoring_location_id=USGS-01010000%2CUSGS-01020000"
        "&parameter_code=00060&statistic_id=00003&datetime=2020-01-01%2F2020-01-10"
        "&limit=50000&skipGeometry=true&cursor=page2"
    )
    page1 = _page(
        _feature("01010000", "alpha", "2020-01-01", "11.0"),
        _feature("01020000", "beta", "2020-01-01", "20.0"),
        next_url=next_href,
    )
    # 01010000 repeats 2020-01-01
    page2 = _page(_feature("01010000", "alpha", "2020-01-01", "11.0"))
    acquired = execute_planned_acquisition(planner, needs, config(), _RecordingTransport(page1, page2))
    assert len(acquired.value) == 2
    inv_by_station = {inv.scope.station_ids[0]: inv for inv in acquired.inventories}
    assert inv_by_station["01010000"].completeness is InventoryCompleteness.INCOMPLETE
    assert "repeats" in (inv_by_station["01010000"].reason or "")
    assert inv_by_station["01020000"].completeness is InventoryCompleteness.COMPLETE
    alpha = _definition("01010000", "alpha")
    beta = _definition("01020000", "beta")
    rows_by_station = {
        st: sum(
            ip.parsed.rows.height
            for ip in acquired.interpretations
            if ip.context.station_products == ((st, DAILY_FLOW),)
        )
        for st in ("01010000", "01020000")
    }
    assert rows_by_station["01010000"] == 0
    assert rows_by_station["01020000"] == 1
    all_outcomes = (*acquired.outcomes, *(o for ip in acquired.interpretations for o in ip.parsed.outcomes))
    statuses = {o.series_id: o.status for o in all_outcomes}
    assert statuses[alpha.series_id] is OutcomeStatus.UNSUPPORTED
    assert statuses[beta.series_id] is OutcomeStatus.SUCCESS


@pytest.mark.parametrize("late", ["fail-429", b"not json", _page(next_url="https://evil.example/items")])
def test_batched_late_failure_sanitizes_interpretations_and_marks_incomplete(late):
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    ended = _definition("01020000", "ended")
    needs = (_need("01010000"), _need("01020000", known_series=(ended,)))
    base_url = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items"
    next_href = (
        f"{base_url}?f=json&monitoring_location_id=USGS-01010000%2CUSGS-01020000"
        "&parameter_code=00060&statistic_id=00003&datetime=2020-01-01%2F2020-01-10"
        "&limit=50000&skipGeometry=true&cursor=page2"
    )
    page1 = _page(_feature("01010000", "alpha", "2020-01-01", "11.0"), next_url=next_href)
    acquired = execute_planned_acquisition(planner, needs, config(), _RecordingTransport(page1, late))
    assert acquired.value[0].content == page1
    assert len(acquired.value) == (1 if late == "fail-429" else 2)
    assert all(inv.completeness is InventoryCompleteness.INCOMPLETE for inv in acquired.inventories)
    assert not any(o.status is OutcomeStatus.EMPTY for o in acquired.outcomes)
    assert all(ip.parsed.rows.is_empty() for ip in acquired.interpretations)


def test_batched_per_series_malformed_feature_isolates_only_bad_series():
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    needs = (_need("01010000"), _need("01020000"))
    page1 = _page(
        _feature("01010000", "bad", "2020-01-01", "not-a-number"),
        _feature("01010000", "good1", "2020-01-01", "15.0"),
        _feature("01020000", "good2", "2020-01-01", "25.0"),
    )
    acquired = execute_planned_acquisition(planner, needs, config(), _RecordingTransport(page1))
    assert len(acquired.inventories) == 2
    by_station_inv = {inv.scope.station_ids[0]: inv.completeness for inv in acquired.inventories}
    assert by_station_inv == {
        "01010000": InventoryCompleteness.INCOMPLETE,
        "01020000": InventoryCompleteness.COMPLETE,
    }
    good_rows = {
        (ip.context.station_products[0][0], tuple(ip.parsed.rows["value"].to_list()))
        for ip in acquired.interpretations
        if not ip.parsed.rows.is_empty()
    }
    assert good_rows == {("01010000", (15.0,)), ("01020000", (25.0,))}


def test_parse_fallback_on_narrowed_batch_payload():
    from dataclasses import replace

    from rivretrieve._internal.engine import Payload, SourceCallOrigin, SourceCoordinates, UnknownOriginFact
    from rivretrieve._internal.providers.usgs_nwis.config import UsgsNwisBatchCoordinates
    from rivretrieve._internal.providers.usgs_nwis.parse import parse

    coords = UsgsNwisBatchCoordinates(
        endpoint="daily",
        parameter_code="00060",
        statistic_code="00003",
        monitoring_locations=(("01010000", "USGS-01010000"), ("01020000", "USGS-01020000")),
    )
    win = engine._make_fetch_window(
        engine.WindowEndpoint.from_datetime(datetime(2020, 1, 1)),
        engine.WindowEndpoint.from_datetime(datetime(2020, 1, 10, 23, 59, 59, 999999)),
    )
    narrowed = Payload(
        source_coordinates=SourceCoordinates(coords),
        station_products=(("01010000", DAILY_FLOW),),
        fetch_window=win,
        content=_page(
            _feature("01010000", "alpha", "2020-01-01", "10.5"),
            _feature("01020000", "beta", "2020-01-01", "20.5"),
        ),
        origin=SourceCallOrigin(
            "https://example.test",
            {},
            200,
            datetime(2026, 9, 22, tzinfo=UTC),
            "application/json",
            UnknownOriginFact(),
            UnknownOriginFact(),
        ),
        prerequisite_calls=(),
    )
    parsed = parse(narrowed, config())
    assert parsed.rows["station_id"].to_list() == ["01010000"]
    assert parsed.rows["value"].to_list() == [10.5]
    assert parsed.outcomes[0].status is OutcomeStatus.SUCCESS

    # Unknown location outside batch MUST still fail!
    bad_location_payload = replace(
        narrowed,
        content=_page(_feature("99999999", "rogue", "2020-01-01", "99.0")),
    )
    bad_parsed = parse(bad_location_payload, config())
    assert bad_parsed.rows.is_empty()
    assert bad_parsed.outcomes[0].status is OutcomeStatus.UNSUPPORTED


def test_policy_overrides_control_batch_size_and_capped_page_size():
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    needs = tuple(_need(st) for st in STATIONS)
    transport = _RecordingTransport(_page(), _page())
    acquired = execute_planned_acquisition(
        planner,
        needs,
        config(),
        transport,
        service_policies=_policy_override(batch_size=2, page_size=1000),
    )
    assert len(transport.requests) == 2
    assert [req.params["monitoring_location_id"] for req in transport.requests] == [
        "USGS-01010000,USGS-01020000",
        "USGS-01030000",
    ]
    assert all(req.params["limit"] == 1000 for req in transport.requests)
    assert len(acquired.inventories) == 3

    # page_size override above 50,000 is clamped at publisher max 50,000 (and blocked by policy validation)
    with pytest.raises(ValueError):
        resolve_service_policy(
            PublisherServicePolicy(
                service_id="usgs_nwis.waterdata",
                host_origins=("https://api.waterdata.usgs.gov",),
                operations=("observations",),
                recommendations=OperatingRecommendation(
                    minimum_interval_seconds=0.0, max_in_flight=1, page_size=60_000
                ),
                max_page_size_restriction=(
                    50_000,
                    ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
                    "50,000 cap",
                    ("https://api.waterdata.usgs.gov/ogcapi/v1/docs/",),
                ),
            ),
            provider_ids=("usgs_nwis",),
        )
    # Check urlsplit unused import check avoided if used
    assert urlsplit(transport.requests[0].url).path.endswith("/daily/items")
    assert parse_qs(f"limit={transport.requests[0].params['limit']}")["limit"] == ["1000"]


def _batch_next_url(cursor: str) -> str:
    return (
        "https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items"
        "?f=json&monitoring_location_id=USGS-01010000%2CUSGS-01020000"
        "&parameter_code=00060&statistic_id=00003"
        "&datetime=2020-01-01%2F2020-01-10"
        f"&limit=50000&skipGeometry=true&cursor={cursor}"
    )


def test_cross_page_duplicate_isolates_offending_station_and_sanitizes_earlier_pages():
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    needs = (_need("01010000"), _need("01020000"))
    p1 = _page(
        _feature("01010000", "ts-a", "2020-01-01", "1.0"),
        _feature("01020000", "ts-b", "2020-01-01", "2.0"),
        next_url=_batch_next_url("p2"),
    )
    p2 = _page(
        _feature("01010000", "ts-a", "2020-01-01", "1.0"),
        _feature("01020000", "ts-b", "2020-01-02", "2.5"),
        next_url=_batch_next_url("p3"),
    )
    p3 = _page(
        _feature("01020000", "ts-b", "2020-01-03", "3.0"),
        next_url=None,
    )
    transport = _RecordingTransport(p1, p2, p3)
    acquired = execute_planned_acquisition(planner, needs, config(), transport)

    assert len(transport.requests) == 3
    rows_by_station = {
        st: sum(
            ip.parsed.rows.height
            for ip in acquired.interpretations
            if ip.context.station_products == ((st, DAILY_FLOW),)
        )
        for st in ("01010000", "01020000")
    }
    assert rows_by_station["01020000"] == 3
    assert rows_by_station["01010000"] == 0

    all_outcomes = (*acquired.outcomes, *(o for ip in acquired.interpretations for o in ip.parsed.outcomes))
    st1_outcomes = [o for o in all_outcomes if o.station_id == "01010000"]
    st2_outcomes = [o for o in all_outcomes if o.station_id == "01020000"]
    assert all(o.status is not OutcomeStatus.SUCCESS for o in st1_outcomes)
    assert any(
        o.status in (OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED) and "repeats" in (o.reason or "")
        for o in st1_outcomes
    )
    assert any(o.status is OutcomeStatus.SUCCESS for o in st2_outcomes)
    inv_by_station = {inv.scope.station_ids[0]: inv for inv in acquired.inventories}
    assert inv_by_station["01010000"].completeness is InventoryCompleteness.INCOMPLETE
    assert inv_by_station["01020000"].completeness is InventoryCompleteness.COMPLETE


def test_transport_failure_does_not_emit_duplicate_unresolved_alongside_failed():
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    needs = (_need("01010000"), _need("01020000"))
    p1 = _page(
        _feature("01010000", "ts-a", "2020-01-01", "1.0"),
        _feature("01020000", "ts-b", "2020-01-01", "2.0"),
        next_url=_batch_next_url("p2"),
    )
    transport = _RecordingTransport(p1, "fail-429")
    acquired = execute_planned_acquisition(planner, needs, config(), transport)

    assert len(acquired.failed_requests) == 2
    all_outcomes = (*acquired.outcomes, *(o for ip in acquired.interpretations for o in ip.parsed.outcomes))
    assert not any(o.status is OutcomeStatus.UNRESOLVED for o in all_outcomes)
    assert not any(o.status is OutcomeStatus.SUCCESS for o in all_outcomes)
    assert all(ip.parsed.rows.is_empty() for ip in acquired.interpretations)
    assert all(inv.completeness is InventoryCompleteness.INCOMPLETE for inv in acquired.inventories)


def test_per_series_parse_error_avoids_duplicate_unresolved_and_sanitizes_earlier_page():
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    needs = (_need("01010000"), _need("01020000"))
    p1 = _page(
        _feature("01010000", "ts-a", "2020-01-01", "1.0"),
        _feature("01020000", "ts-b", "2020-01-01", "2.0"),
        next_url=_batch_next_url("p2"),
    )
    p2 = _page(
        _feature("01010000", "ts-a", "2020-01-02", "not-a-number"),
        _feature("01020000", "ts-b", "2020-01-02", "2.5"),
        next_url=None,
    )
    transport = _RecordingTransport(p1, p2)
    acquired = execute_planned_acquisition(planner, needs, config(), transport)

    rows_by_station = {
        st: sum(
            ip.parsed.rows.height
            for ip in acquired.interpretations
            if ip.context.station_products == ((st, DAILY_FLOW),)
        )
        for st in ("01010000", "01020000")
    }
    assert rows_by_station["01020000"] == 2
    assert rows_by_station["01010000"] == 0

    all_outcomes = (*acquired.outcomes, *(o for ip in acquired.interpretations for o in ip.parsed.outcomes))
    st1_outcomes = [o for o in all_outcomes if o.station_id == "01010000"]
    assert any(o.status is OutcomeStatus.UNSUPPORTED for o in st1_outcomes)
    assert not any(o.status is OutcomeStatus.UNRESOLVED for o in st1_outcomes)
    assert not any(o.status is OutcomeStatus.SUCCESS for o in st1_outcomes)


def test_unattributable_error_stops_paging_and_sanitizes_all_partial_pages():
    from rivretrieve._internal.providers.usgs_nwis.fetch import UsgsNwisRequestPlanner

    planner = UsgsNwisRequestPlanner(LOCATIONS)
    needs = (_need("01010000"), _need("01020000"))
    p1 = _page(
        _feature("01010000", "ts-a", "2020-01-01", "1.0"),
        _feature("01020000", "ts-b", "2020-01-01", "2.0"),
        next_url=_batch_next_url("p2"),
    )
    p2 = _page(
        _feature("99999999", "rogue", "2020-01-02", "9.9"),
        next_url=_batch_next_url("p3"),
    )
    p3 = _page(_feature("01020000", "ts-b", "2020-01-03", "3.0"), next_url=None)
    transport = _RecordingTransport(p1, p2, p3)
    acquired = execute_planned_acquisition(planner, needs, config(), transport)

    assert len(transport.requests) == 2
    assert all(ip.parsed.rows.is_empty() for ip in acquired.interpretations)
    all_outcomes = (*acquired.outcomes, *(o for ip in acquired.interpretations for o in ip.parsed.outcomes))
    assert not any(o.status is OutcomeStatus.SUCCESS for o in all_outcomes)
    assert all(inv.completeness is InventoryCompleteness.INCOMPLETE for inv in acquired.inventories)
