"""Synthetic controls for official retrieval; source certification is separate."""

import json
from datetime import UTC, datetime

from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId


def test_archive_parser_preserves_parallel_variants_nulls_and_labels():
    from rivretrieve._internal.providers.ch_foen.official_config import OfficialRoute, config
    from rivretrieve._internal.providers.ch_foen.official_parse import parse

    route = OfficialRoute("data_1month_mean", "Q")
    records = [
        {
            "station": {"no": "station"},
            "parameterName": "Q",
            "tsName": name,
            "unitSymbol": "m3/s",
            "timestamp": "2025-01-31T23:00:00Z",
            "value": value,
            "releaseState": status,
        }
        for name, value, status in [("Variant", 12.0, "3"), ("Variant_01", None, None)]
    ]
    window = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2025, 1, 31)),
        WindowEndpoint.from_datetime(datetime(2025, 2, 28, 23, 59, 59)),
    )
    payload = Payload(
        SourceCoordinates(route),
        (("station", ProductId("discharge_1month_mean")),),
        window,
        json.dumps({"data": {"water": {"observations": {route.route: records}}}}).encode(),
        SourceCallOrigin(
            "https://example.test",
            {},
            200,
            datetime(2026, 1, 1, tzinfo=UTC),
            "application/json",
            UnknownOriginFact(),
            UnknownOriginFact(),
        ),
        (),
    )
    parsed = parse(payload, config())
    assert [(item.variant, item.product_id) for item in parsed.series] == [
        ("Variant", "discharge_1month_mean"),
        ("Variant_01", "discharge_1month_mean"),
    ]
    assert parsed.rows.select("time", "value").rows() == [
        (datetime(2025, 1, 31, 23), 12.0),
        (datetime(2025, 1, 31, 23), None),
    ]
    assert all(item.status.value == "success" for item in parsed.outcomes)


def test_official_fetch_splits_only_documented_overflow_and_keeps_sibling_success():
    from datetime import timedelta

    from rivretrieve._internal.engine import RenderedWindow
    from rivretrieve._internal.providers.ch_foen.official_config import config
    from rivretrieve._internal.providers.ch_foen.official_fetch import ChFoenRequestPlanner
    from rivretrieve._internal.transport import TransportResponse
    from tests._planner_helpers import execute_planner_fetch

    product = ProductId("discharge_10min_mean")
    window = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2025, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2025, 1, 1, 0, 0, 3, 999999)),
    )
    rendered = RenderedWindow("2025-01-01T00:00:00Z", "2025-01-01T00:00:04Z", window)
    requests = []

    class Transport:
        def send(self, request):
            requests.append(request)
            if len(requests) == 1:
                document = {
                    "data": None,
                    "errors": [
                        {
                            "errorType": "ValidationError",
                            "message": "Query returned more than 10000 rows. Please narrow your query using filters or specify a limit.",
                            "path": ["water", "observations", "data_10min_mean"],
                        }
                    ],
                }
            elif len(requests) == 2:
                document = {"data": {"water": {"observations": {"data_10min_mean": []}}}}
            else:
                document = {"data": None, "errors": [{"errorType": "ValidationError", "message": "unrelated"}]}
            return TransportResponse(
                json.dumps(document).encode(),
                200,
                datetime(2026, 1, 1, tzinfo=UTC),
                "application/json",
                request.url,
                {},
            )

    acquired = execute_planner_fetch(
        ChFoenRequestPlanner(timestamp_precision=timedelta(seconds=1)),
        "ch_foen",
        ("station",),
        (product,),
        {product: (rendered,)},
        window,
        config(),
        Transport(),
    )
    assert len(requests) == 3
    assert len(acquired.value) == 1
    assert len(acquired.calls) == 2
    assert len(acquired.outcomes) == 1
    assert acquired.outcomes[0].status.value == "failed"
    assert acquired.outcomes[0].window.start == datetime(2025, 1, 1, 0, 0, 2)
    queries = [json.loads(request.body)["query"] for request in requests]
    assert all("limit" not in query and "tsName:" not in query for query in queries)
    assert '"2025-01-01T00:00:02Z"' in queries[1]
    assert '"2025-01-01T00:00:02Z"' in queries[2]


def test_official_assembled_refresh_keeps_successful_sibling_and_held_failed_interval(tmp_path):
    from datetime import timedelta

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.providers.ch_foen.official_config import config, window_declarations
    from rivretrieve._internal.providers.ch_foen.official_fetch import ChFoenRequestPlanner
    from rivretrieve._internal.providers.ch_foen.official_parse import parse
    from rivretrieve._internal.providers.ch_foen.official_series import source_series
    from rivretrieve._internal.source_series import RestrictionKind, SeriesScope
    from rivretrieve._internal.store import StoreRoot
    from rivretrieve._internal.transport import TransportResponse
    from tests.test_internal_driver import _provenance

    definition = source_series(
        "station",
        "data_10min_mean",
        "Q",
        "Variant",
        units=("m3/s",),
        evidence="synthetic:unit",
        temporal_evidence="synthetic:time",
        origin="catalogue",
    )
    request = ObservationRequest(
        provider_id=ProviderId("ch_foen"),
        stations=("station",),
        products=(ProductId(definition.product_id),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2025, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2025, 1, 1, 0, 0, 3)),
        ),
        known_series=(definition,),
        scope=SeriesScope(restriction=RestrictionKind.EXPLICIT, series_ids=(definition.series_id,)),
    )

    class Provider:
        pass

    Provider.config = config()
    Provider.window_declarations = window_declarations()
    Provider.request_planner = ChFoenRequestPlanner(timestamp_precision=timedelta(seconds=1))
    Provider.parse = staticmethod(parse)

    class Transport:
        refreshing = False
        calls = 0

        def send(self, request):
            self.calls += 1
            query = json.loads(request.body)["query"]
            import re

            start, end = [
                datetime.fromisoformat(item).replace(tzinfo=None)
                for item in re.findall(r'_(?:gte|lt): "([^"]+)"', query)
            ]
            if self.refreshing and (end - start) > timedelta(days=3):
                document = {
                    "data": None,
                    "errors": [
                        {
                            "errorType": "ValidationError",
                            "message": "Query returned more than 10000 rows. Please narrow your query using filters or specify a limit.",
                            "path": ["water", "observations", "data_10min_mean"],
                        }
                    ],
                }
            elif self.refreshing and start >= datetime(2025, 1, 1, 0, 0, 1):
                document = {"data": None, "errors": [{"message": "source unavailable"}]}
            else:
                rows = [
                    {
                        "station": {"no": "station"},
                        "parameterName": "Q",
                        "tsName": "Variant",
                        "unitSymbol": "m3/s",
                        "timestamp": stamp.isoformat() + "Z",
                        "value": value,
                        "releaseState": None,
                    }
                    for stamp, value in [
                        (datetime(2025, 1, 1), 20.0 if self.refreshing else 10.0),
                        (datetime(2025, 1, 1, 0, 0, 2), 12.0),
                    ]
                    if start <= stamp < end
                ]
                document = {"data": {"water": {"observations": {"data_10min_mean": rows}}}}
            return TransportResponse(
                json.dumps(document).encode(),
                200,
                datetime(2026, 1, 1, tzinfo=UTC),
                "application/json",
                request.url,
                {},
            )

    transport = Transport()
    store = StoreRoot(tmp_path / "store")
    first = drive(
        request, Provider(), provenance=_provenance(request), transport=transport, cache="refresh", store=store
    )
    assert first.canonical_rows["value"].to_list() == [10.0, 12.0]
    transport.refreshing = True
    refreshed = drive(
        request, Provider(), provenance=_provenance(request), transport=transport, cache="refresh", store=store
    )
    assert refreshed.canonical_rows.sort("time")["value"].to_list() == [20.0, 12.0]
    failures = [item for item in refreshed.outcomes if item.status.value == "failed"]
    assert len(failures) == 1
    assert failures[0].window.start == datetime(2025, 1, 1, 0, 0, 1)
    assert json.loads(failures[0].reason.removeprefix("Source GraphQL errors: ")) == [{"message": "source unavailable"}]


def test_recent_empty_does_not_claim_retention_or_erase_null_observation():
    from dataclasses import replace

    from rivretrieve._internal.providers.ch_foen.official_config import OfficialRoute, config
    from rivretrieve._internal.providers.ch_foen.official_parse import parse
    from rivretrieve._internal.providers.ch_foen.official_series import source_series

    definition = source_series(
        "station",
        "data_live",
        "Q",
        None,
        units=("l/s",),
        evidence="synthetic:station-unit",
        temporal_evidence="synthetic:time",
        origin="catalogue",
    )
    window = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2025, 1, 1)), WindowEndpoint.from_datetime(datetime(2025, 1, 2))
    )
    record = {
        "stationNo": "station",
        "parameterName": "Q",
        "timestamp": "2025-01-01T00:00:00Z",
        "value": None,
        "releaseStatus": 0,
    }
    payload = Payload(
        SourceCoordinates(OfficialRoute("data_live", "Q")),
        (("station", ProductId("discharge_recent")),),
        window,
        json.dumps({"data": {"water": {"observations": {"data_live": [record]}}}}).encode(),
        SourceCallOrigin(
            "https://example.test",
            {},
            200,
            datetime(2026, 1, 1, tzinfo=UTC),
            "application/json",
            UnknownOriginFact(),
            UnknownOriginFact(),
        ),
        (),
        known_series=(definition,),
    )
    parsed = parse(payload, config())
    assert parsed.rows["value"].to_list() == [None]
    assert parsed.rows["source_unit"].to_list() == ["l/s"]
    assert parsed.outcomes[0].status.value == "success"
    assert parsed.outcomes[0].coverage == "observations"
    empty = parse(replace(payload, content=b'{"data":{"water":{"observations":{"data_live":[]}}}}'), config())
    assert empty.rows.is_empty()
    assert empty.outcomes[0].status.value == "unresolved"
    assert "retention" in empty.outcomes[0].reason


def test_official_assembled_calendar_labels_survive_cache(tmp_path):
    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.providers.ch_foen.official_config import config, window_declarations
    from rivretrieve._internal.providers.ch_foen.official_fetch import ChFoenRequestPlanner
    from rivretrieve._internal.providers.ch_foen.official_parse import parse
    from rivretrieve._internal.providers.ch_foen.official_series import source_series
    from rivretrieve._internal.source_series import RestrictionKind, SeriesScope
    from rivretrieve._internal.store import StoreRoot
    from rivretrieve._internal.transport import TransportResponse
    from tests.test_internal_driver import _provenance

    definition = source_series(
        "station",
        "data_1month_mean",
        "Q",
        "Variant",
        units=("m3/s",),
        evidence="synthetic:unit",
        temporal_evidence="synthetic:calendar",
        origin="catalogue",
    )

    class Provider:
        pass

    Provider.config = config()
    Provider.window_declarations = window_declarations()
    Provider.request_planner = ChFoenRequestPlanner()
    Provider.parse = staticmethod(parse)

    class Transport:
        calls = 0

        def send(self, request):
            self.calls += 1
            rows = [
                {
                    "station": {"no": "station"},
                    "parameterName": "Q",
                    "tsName": "Variant",
                    "unitSymbol": "m3/s",
                    "timestamp": stamp,
                    "value": value,
                    "releaseState": None,
                }
                for stamp, value in [("2025-01-31T23:00:00Z", 12.0), ("2025-02-28T23:00:00Z", 15.0)]
            ]
            return TransportResponse(
                json.dumps({"data": {"water": {"observations": {"data_1month_mean": rows}}}}).encode(),
                200,
                datetime(2026, 1, 1, tzinfo=UTC),
                "application/json",
                request.url,
                {},
            )

    request = ObservationRequest(
        provider_id=ProviderId("ch_foen"),
        stations=("station",),
        products=(ProductId(definition.product_id),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2025, 2, 1)),
            WindowEndpoint.from_datetime(datetime(2025, 2, 28, 23, 59, 59, 999999)),
        ),
        known_series=(definition,),
        scope=SeriesScope(restriction=RestrictionKind.EXPLICIT, series_ids=(definition.series_id,)),
    )
    store = StoreRoot(tmp_path / "store")
    transport = Transport()
    first = drive(
        request, Provider(), provenance=_provenance(request), transport=transport, cache="refresh", store=store
    )
    cached = drive(
        request, Provider(), provenance=_provenance(request), transport=transport, cache="reuse", store=store
    )
    assert transport.calls == 1
    assert first.canonical_rows.select("time", "value").rows() == [(datetime(2025, 1, 31, 23), 12.0)]
    assert cached.canonical_rows.select("time", "value").rows() == [(datetime(2025, 1, 31, 23), 12.0)]


def test_malformed_archive_unit_keeps_valid_sibling_payload(tmp_path):

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.providers.ch_foen.official_config import config, window_declarations
    from rivretrieve._internal.providers.ch_foen.official_parse import parse
    from rivretrieve._internal.request_planning import (
        ObservationPlan,
        PlannedObservationRequest,
        SubdivisionStep,
        WindowSubdivisionSpec,
    )
    from rivretrieve._internal.transport import HttpMethod, TransportRequest, TransportResponse
    from tests.test_internal_driver import _provenance

    product = ProductId("discharge_10min_mean")
    request = ObservationRequest(
        provider_id=ProviderId("ch_foen"),
        stations=("station",),
        products=(product,),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2025, 1, 1)), WindowEndpoint.from_datetime(datetime(2025, 1, 2))
        ),
    )
    from rivretrieve._internal.providers.ch_foen.official_config import OfficialRoute

    coordinates = SourceCoordinates(OfficialRoute("data_10min_mean", "Q"))
    origin = SourceCallOrigin(
        "https://example.test",
        {},
        200,
        datetime(2026, 1, 1, tzinfo=UTC),
        "application/json",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )

    def payload(start, stop, unit):
        row = {
            "station": {"no": "station"},
            "parameterName": "Q",
            "tsName": "Variant",
            "unitSymbol": unit,
            "timestamp": start.isoformat() + "Z",
            "value": 12.0,
        }
        return Payload(
            coordinates,
            (("station", product),),
            _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(stop)),
            json.dumps({"data": {"water": {"observations": {"data_10min_mean": [row]}}}}).encode(),
            origin,
            (),
        )

    valid = payload(datetime(2025, 1, 1), datetime(2025, 1, 1, 11, 59, 59, 999999), "m3/s")
    invalid = payload(datetime(2025, 1, 1, 12), datetime(2025, 1, 2), [])

    class _PrebakedPlanner:
        def plan_lookups(self, needs, cfg):
            del needs, cfg
            return ()

        def plan_observations(self, needs, lookups, cfg):
            del lookups, cfg
            need = needs[0]
            return ObservationPlan(
                requests=(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=TransportRequest(HttpMethod.GET, "https://example.test/data"),
                        source_coordinates=coordinates,
                        fetch_window=need.fetch_window,
                        subdivision=WindowSubdivisionSpec(
                            on_response=lambda resp, cons, acq_id, c: SubdivisionStep(
                                children=(),
                                payloads=(valid, invalid),
                                stop_parent=True,
                                record_parent_call=False,
                            )
                        ),
                    ),
                )
            )

    class _StubTransport:
        def send(self, req):
            return TransportResponse(b"{}", 200, datetime(2026, 1, 1, tzinfo=UTC), "application/json", req.url, {})

    class Provider:
        pass

    Provider.config = config()
    Provider.window_declarations = window_declarations()
    Provider.request_planner = _PrebakedPlanner()
    Provider.parse = staticmethod(parse)
    result = drive(request, Provider(), provenance=_provenance(request), transport=_StubTransport(), cache="bypass")
    assert result.canonical_rows.select("time", "value").rows() == [(datetime(2025, 1, 1), 12.0)]
    failures = [item for item in result.outcomes if item.status.value == "failed"]
    assert len(failures) == 1
    assert failures[0].window.start == datetime(2025, 1, 1, 12)
    assert "unit" in failures[0].reason
    assert any(issue.severity == "error" and issue.code == "source.unsupported_structure" for issue in result.issues)


def test_ch_foen_planner_overflow_subdivision_parent_prereqs_and_sibling_outcomes():
    from datetime import timedelta

    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.engine import RenderedWindow, SourceQuery
    from rivretrieve._internal.providers.ch_foen.official_config import config
    from rivretrieve._internal.providers.ch_foen.official_fetch import ChFoenRequestPlanner
    from rivretrieve._internal.request_planning import ConsumerNeed, execute_planned_acquisition
    from rivretrieve._internal.source_series import SeriesScope, SeriesWindow, TimeAxis
    from rivretrieve._internal.transport import TransportResponse

    product = ProductId("discharge_10min_mean")
    window = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2025, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2025, 1, 1, 0, 0, 3, 999999)),
    )
    rendered = RenderedWindow("2025-01-01T00:00:00Z", "2025-01-01T00:00:04Z", window)
    need = ConsumerNeed(
        station="station",
        product=product,
        scope=SeriesScope(provider_ids=("ch_foen",), station_ids=("station",), product_ids=(str(product),)),
        known_series=(),
        interval=RequestedInterval(datetime(2025, 1, 1), datetime(2025, 1, 1, 0, 0, 3, 999999), axis=TimeAxis.NATIVE),
        window=SeriesWindow(start=datetime(2025, 1, 1), end=datetime(2025, 1, 1, 0, 0, 3, 999999)),
        fetch_window=window,
        rendered=(rendered,),
    )
    requests = []

    class Transport:
        def send(self, request):
            requests.append(request)
            if len(requests) == 1:
                document = {
                    "data": None,
                    "errors": [
                        {
                            "errorType": "ValidationError",
                            "message": (
                                "Query returned more than 10000 rows. Please narrow your query using filters or specify a limit."
                            ),
                            "path": ["water", "observations", "data_10min_mean"],
                        }
                    ],
                }
            elif len(requests) == 2:
                document = {"data": {"water": {"observations": {"data_10min_mean": []}}}}
            else:
                document = {"data": None, "errors": [{"errorType": "ValidationError", "message": "unrelated"}]}
            return TransportResponse(
                json.dumps(document).encode(),
                200,
                datetime(2026, 1, 1, tzinfo=UTC),
                "application/json",
                request.url,
                {},
            )

    acquired = execute_planned_acquisition(
        ChFoenRequestPlanner(timestamp_precision=timedelta(seconds=1)),
        (need,),
        config(),
        Transport(),
    )
    assert len(requests) == 3
    assert len(acquired.value) == 1
    assert len(acquired.calls) == 2
    assert isinstance(acquired.calls[0].query, SourceQuery)
    parent_acq_id = acquired.calls[0].acquisition_id
    assert parent_acq_id is not None
    assert parent_acq_id in acquired.value[0].prerequisite_acquisition_ids
    assert parent_acq_id in acquired.calls[1].prerequisite_acquisition_ids
    assert len(acquired.outcomes) == 1
    assert acquired.outcomes[0].status.value == "failed"
    assert acquired.outcomes[0].window.start == datetime(2025, 1, 1, 0, 0, 2)


def test_ch_foen_planner_out_of_order_concurrent_children_preserve_order():
    import threading
    from datetime import timedelta

    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.engine import RenderedWindow
    from rivretrieve._internal.providers.ch_foen.official_config import config
    from rivretrieve._internal.providers.ch_foen.official_fetch import ChFoenRequestPlanner
    from rivretrieve._internal.request_planning import ConsumerNeed, execute_planned_acquisition
    from rivretrieve._internal.request_policy import (
        OperatingRecommendation,
        PublisherServicePolicy,
        resolve_service_policy,
    )
    from rivretrieve._internal.source_series import SeriesScope, SeriesWindow, TimeAxis
    from rivretrieve._internal.transport import TransportResponse

    product = ProductId("discharge_10min_mean")
    window = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2025, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2025, 1, 1, 0, 0, 3, 999999)),
    )
    rendered = RenderedWindow("2025-01-01T00:00:00Z", "2025-01-01T00:00:04Z", window)
    need = ConsumerNeed(
        station="station",
        product=product,
        scope=SeriesScope(provider_ids=("ch_foen",), station_ids=("station",), product_ids=(str(product),)),
        known_series=(),
        interval=RequestedInterval(datetime(2025, 1, 1), datetime(2025, 1, 1, 0, 0, 3, 999999), axis=TimeAxis.NATIVE),
        window=SeriesWindow(start=datetime(2025, 1, 1), end=datetime(2025, 1, 1, 0, 0, 3, 999999)),
        fetch_window=window,
        rendered=(rendered,),
    )
    second_child_done = threading.Event()

    def _row(stamp_str: str, val: float):
        return {
            "station": {"no": "station"},
            "parameterName": "Q",
            "tsName": "Variant",
            "unitSymbol": "m3/s",
            "timestamp": stamp_str,
            "value": val,
            "releaseState": "3",
        }

    class ConcurrentTransport:
        def send(self, request):
            query = json.loads(request.body)["query"]
            if '"2025-01-01T00:00:00Z"' in query and '"2025-01-01T00:00:04Z"' in query:
                doc = {
                    "data": None,
                    "errors": [
                        {
                            "errorType": "ValidationError",
                            "message": (
                                "Query returned more than 10000 rows. Please narrow your query using filters or specify a limit."
                            ),
                            "path": ["water", "observations", "data_10min_mean"],
                        }
                    ],
                }
            elif '"2025-01-01T00:00:00Z"' in query:
                assert second_child_done.wait(timeout=5.0)
                doc = {"data": {"water": {"observations": {"data_10min_mean": [_row("2025-01-01T00:00:00Z", 1.0)]}}}}
            else:
                doc = {"data": {"water": {"observations": {"data_10min_mean": [_row("2025-01-01T00:00:02Z", 2.0)]}}}}
                second_child_done.set()
            return TransportResponse(
                json.dumps(doc).encode(),
                200,
                datetime(2026, 1, 1, tzinfo=UTC),
                "application/json",
                request.url,
                {},
            )

    policy = resolve_service_policy(
        PublisherServicePolicy(
            service_id="ch_foen.bafu_graphql",
            host_origins=("https://data.bafu.admin.ch",),
            operations=("observations",),
            recommendations=OperatingRecommendation(minimum_interval_seconds=0.0, max_in_flight=2),
        ),
        provider_ids=("ch_foen",),
    )
    acquired = execute_planned_acquisition(
        ChFoenRequestPlanner(timestamp_precision=timedelta(seconds=1)),
        (need,),
        config(),
        ConcurrentTransport(),
        service_policies={"ch_foen.bafu_graphql": policy},
    )
    assert len(acquired.value) == 2
    assert [p.fetch_window.start.isoformat() for p in acquired.value] == [
        "2025-01-01T00:00:00",
        "2025-01-01T00:00:02",
    ]
    assert [ip.parsed.rows["value"].to_list() for ip in acquired.interpretations] == [[1.0], [2.0]]


def test_ch_foen_planner_non_subdividable_overflow_keeps_terminal_failure():
    from datetime import timedelta

    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.engine import RenderedWindow, SourceQuery
    from rivretrieve._internal.providers.ch_foen.official_config import config
    from rivretrieve._internal.providers.ch_foen.official_fetch import ChFoenRequestPlanner
    from rivretrieve._internal.request_planning import ConsumerNeed, execute_planned_acquisition
    from rivretrieve._internal.source_series import SeriesScope, SeriesWindow, TimeAxis
    from rivretrieve._internal.transport import TransportResponse

    product = ProductId("discharge_10min_mean")
    window = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2025, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2025, 1, 1, 0, 0, 0, 999999)),
    )
    rendered = RenderedWindow("2025-01-01T00:00:00Z", "2025-01-01T00:00:01Z", window)
    need = ConsumerNeed(
        station="station",
        product=product,
        scope=SeriesScope(provider_ids=("ch_foen",), station_ids=("station",), product_ids=(str(product),)),
        known_series=(),
        interval=RequestedInterval(datetime(2025, 1, 1), datetime(2025, 1, 1, 0, 0, 0, 999999), axis=TimeAxis.NATIVE),
        window=SeriesWindow(start=datetime(2025, 1, 1), end=datetime(2025, 1, 1, 0, 0, 0, 999999)),
        fetch_window=window,
        rendered=(rendered,),
    )

    class OverflowTransport:
        def send(self, request):
            doc = {
                "data": None,
                "errors": [
                    {
                        "errorType": "ValidationError",
                        "message": (
                            "Query returned more than 10000 rows. Please narrow your query using filters or specify a limit."
                        ),
                        "path": ["water", "observations", "data_10min_mean"],
                    }
                ],
            }
            return TransportResponse(
                json.dumps(doc).encode(),
                200,
                datetime(2026, 1, 1, tzinfo=UTC),
                "application/json",
                request.url,
                {},
            )

    acquired = execute_planned_acquisition(
        ChFoenRequestPlanner(timestamp_precision=timedelta(seconds=1)),
        (need,),
        config(),
        OverflowTransport(),
    )
    assert acquired.value == ()
    assert len(acquired.calls) == 1
    assert isinstance(acquired.calls[0].query, SourceQuery)
    assert len(acquired.outcomes) == 1
    assert acquired.outcomes[0].status.value == "failed"
    assert "row limit" in acquired.outcomes[0].reason


def test_ch_foen_deduplicated_subdivision_spec_compares_equal_and_preserves_consumers():
    from datetime import timedelta

    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.engine import RenderedWindow
    from rivretrieve._internal.providers.ch_foen.official_config import config
    from rivretrieve._internal.providers.ch_foen.official_fetch import ChFoenRequestPlanner
    from rivretrieve._internal.request_planning import ConsumerNeed, execute_planned_acquisition
    from rivretrieve._internal.source_series import RestrictionKind, SeriesScope, SeriesWindow, TimeAxis
    from rivretrieve._internal.transport import TransportResponse

    product = ProductId("discharge_10min_mean")
    window = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2025, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2025, 1, 1, 0, 0, 3, 999999)),
    )
    rendered = RenderedWindow("2025-01-01T00:00:00Z", "2025-01-01T00:00:04Z", window)
    scope_a = SeriesScope(
        provider_ids=("ch_foen",),
        station_ids=("station",),
        product_ids=(str(product),),
        restriction=RestrictionKind.EXPLICIT,
        variants=("VariantA",),
    )
    scope_b = SeriesScope(
        provider_ids=("ch_foen",),
        station_ids=("station",),
        product_ids=(str(product),),
        restriction=RestrictionKind.EXPLICIT,
        variants=("VariantB",),
    )
    need_a = ConsumerNeed(
        station="station",
        product=product,
        scope=scope_a,
        known_series=(),
        interval=RequestedInterval(datetime(2025, 1, 1), datetime(2025, 1, 1, 0, 0, 3, 999999), axis=TimeAxis.NATIVE),
        window=SeriesWindow(start=datetime(2025, 1, 1), end=datetime(2025, 1, 1, 0, 0, 3, 999999)),
        fetch_window=window,
        rendered=(rendered,),
    )
    need_b = ConsumerNeed(
        station="station",
        product=product,
        scope=scope_b,
        known_series=(),
        interval=RequestedInterval(datetime(2025, 1, 1), datetime(2025, 1, 1, 0, 0, 3, 999999), axis=TimeAxis.NATIVE),
        window=SeriesWindow(start=datetime(2025, 1, 1), end=datetime(2025, 1, 1, 0, 0, 3, 999999)),
        fetch_window=window,
        rendered=(rendered,),
    )
    planner = ChFoenRequestPlanner(timestamp_precision=timedelta(seconds=1))
    plan = planner.plan_observations((need_a, need_b), {}, config())
    assert len(plan.requests) == 2
    assert plan.requests[0].identity == plan.requests[1].identity
    assert plan.requests[0].subdivision == plan.requests[1].subdivision

    def _row(ts_name: str, stamp_str: str, val: float) -> dict[str, object]:
        return {
            "station": {"no": "station"},
            "parameterName": "Q",
            "tsName": ts_name,
            "unitSymbol": "m3/s",
            "timestamp": stamp_str,
            "value": val,
            "releaseState": "3",
        }

    class _SuccessTransport:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, request):
            self.calls += 1
            doc = {
                "data": {
                    "water": {
                        "observations": {
                            "data_10min_mean": [
                                _row("VariantA", "2025-01-01T00:00:00Z", 1.0),
                                _row("VariantB", "2025-01-01T00:00:00Z", 2.0),
                            ]
                        }
                    }
                }
            }
            return TransportResponse(
                json.dumps(doc).encode(), 200, datetime(2026, 1, 1, tzinfo=UTC), "application/json", request.url, {}
            )

    success_transport = _SuccessTransport()
    success_acq = execute_planned_acquisition(planner, (need_a, need_b), config(), success_transport)
    assert success_transport.calls == 1
    assert len(success_acq.value) == 1
    assert len(success_acq.interpretations) == 1

    subdivision = plan.requests[0].subdivision
    assert subdivision is not None
    cfg = config()

    success_response = TransportResponse(
        json.dumps(
            {
                "data": {
                    "water": {
                        "observations": {
                            "data_10min_mean": [
                                _row("VariantA", "2025-01-01T00:00:00Z", 1.0),
                                _row("VariantB", "2025-01-01T00:00:00Z", 2.0),
                            ]
                        }
                    }
                }
            }
        ).encode(),
        200,
        datetime(2026, 1, 1, tzinfo=UTC),
        "application/json",
        "https://data.bafu.admin.ch/api",
        {},
    )
    success_step = subdivision.on_response(success_response, (need_a, need_b), "acq-success", cfg)
    assert success_step is not None
    assert len(success_step.payloads) == 2
    assert {p.scope for p in success_step.payloads} == {scope_a, scope_b}
    assert len({p.acquisition_id for p in success_step.payloads}) == 2
    assert len(success_step.interpretations) == 2

    overflow_response = TransportResponse(
        json.dumps(
            {
                "data": None,
                "errors": [
                    {
                        "errorType": "ValidationError",
                        "message": (
                            "Query returned more than 10000 rows. Please narrow your query using filters or specify a limit."
                        ),
                        "path": ["water", "observations", "data_10min_mean"],
                    }
                ],
            }
        ).encode(),
        200,
        datetime(2026, 1, 1, tzinfo=UTC),
        "application/json",
        "https://data.bafu.admin.ch/api",
        {},
    )
    overflow_step = subdivision.on_response(overflow_response, (need_a, need_b), "acq-overflow", cfg)
    assert overflow_step is not None
    assert len(overflow_step.children) == 2
    from rivretrieve._internal.source_acquisition import SourceRequestTarget

    for child in overflow_step.children:
        assert {c.scope for c in child.consumers} == {scope_a, scope_b}
        assert child.failure_targets == (SourceRequestTarget("station", str(product)),)

    error_response = TransportResponse(
        json.dumps({"data": None, "errors": [{"errorType": "InternalError", "message": "boom", "path": []}]}).encode(),
        200,
        datetime(2026, 1, 1, tzinfo=UTC),
        "application/json",
        "https://data.bafu.admin.ch/api",
        {},
    )
    error_step = subdivision.on_response(error_response, (need_a, need_b), "acq-error", cfg)
    assert error_step is not None
    assert len(error_step.outcomes) == 2
    assert len({outcome.outcome_id for outcome in error_step.outcomes}) == 2
    assert all(outcome.status.value == "failed" for outcome in error_step.outcomes)
