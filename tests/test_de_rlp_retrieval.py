"""Tests for Germany (Rhineland-Palatinate) LfU RLP (``de_rlp``) Step 4 retrieval behavior."""

from __future__ import annotations

from datetime import datetime

import pytest

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    RenderedWindow,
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
from rivretrieve._internal.providers.de_rlp.series import source_series
from rivretrieve._internal.request_planning import ConsumerNeed
from rivretrieve._internal.source_acquisition import SourceResponseMeaning
from rivretrieve._internal.source_series import SeriesScope, SeriesWindow
from rivretrieve._internal.transport import HttpMethod, ReplaySafety


def _need(
    station: str,
    product: str,
    *,
    start: datetime = datetime(2026, 12, 1),
    end: datetime = datetime(2026, 12, 18, 23, 59, 59, 999999),
    pnp_datum: str | None = "DHHN2016",
    rendered: tuple[RenderedWindow, ...] = (),
) -> ConsumerNeed:
    ws = WindowEndpoint.from_datetime(start)
    we = WindowEndpoint.from_datetime(end)
    series = source_series(station, product, pnp_datum=pnp_datum)
    return ConsumerNeed(
        station=station,
        product=ProductId(product),
        scope=SeriesScope(provider_ids=("de_rlp",), station_ids=(station,), product_ids=(product,)),
        known_series=(series,),
        interval=RequestedInterval(start=start, end=end),
        window=SeriesWindow(start=start, end=end),
        fetch_window=_make_fetch_window(ws, we),
        rendered=rendered,
    )


def test_config_and_window_declarations_match_step4_contract() -> None:
    from rivretrieve._internal.providers.de_rlp.config import (
        DeRlpSeriesRoute,
        config,
        window_declarations,
    )

    cfg = config()
    assert cfg.zone == ZoneValue("unknown")
    assert set(cfg.products) == {ProductId("P15_Q"), ProductId("P15_W"), ProductId("PTM_Q"), ProductId("PTM_W")}

    expected = {
        "P15_Q": (DeRlpSeriesRoute("P15", "Q"), Unit.M3_S),
        "P15_W": (DeRlpSeriesRoute("P15", "W"), Unit.CM),
        "PTM_Q": (DeRlpSeriesRoute("PTM", "Q"), Unit.M3_S),
        "PTM_W": (DeRlpSeriesRoute("PTM", "W"), Unit.CM),
    }
    for pid, (route, unit) in expected.items():
        pcfg = cfg.products[ProductId(pid)]
        assert pcfg.coordinates.value == route
        assert pcfg.unit is unit
        assert isinstance(pcfg.semantics, UnknownTemporalSupport)

    with pytest.raises(FatalContractError):
        DeRlpSeriesRoute("P15", "WT")  # ty: ignore[invalid-argument-type]
    with pytest.raises(FatalContractError):
        DeRlpSeriesRoute("P1H", "Q")  # ty: ignore[invalid-argument-type]

    windows = window_declarations()
    assert set(windows.products) == set(cfg.products)
    for decl in windows.products.values():
        assert decl.granularity == WindowGranularity("none")
        assert decl.rendering is WindowRenderingVocabulary.NONE
        assert decl.stop_convention is StopConvention.INCLUSIVE


def test_request_planner_emits_per_station_clock_free_requests() -> None:
    from rivretrieve._internal.providers.de_rlp.config import DeRlpSeriesRoute, config
    from rivretrieve._internal.providers.de_rlp.fetch import (
        DE_RLP_SERVICE_ID,
        DeRlpRequestPlanner,
    )
    from rivretrieve._internal.providers.de_rlp.parse import parse

    planner = DeRlpRequestPlanner()
    cfg = config()
    needs = (
        _need("2718040300", "PTM_Q"),
        _need("2541057900", "PTM_W"),
        _need("2718040300", "P15_Q"),
        _need("2541057900", "P15_W"),
    )

    assert planner.plan_lookups(needs, cfg) == ()

    plan = planner.plan_observations(needs, {}, cfg)
    assert len(plan.requests) == 4

    expected_urls = [
        ("https://restdienste.rlp-umwelt.de/webservices/lfu/v01/PTM/Q/2718040300", DeRlpSeriesRoute("PTM", "Q")),
        ("https://restdienste.rlp-umwelt.de/webservices/lfu/v01/PTM/W/2541057900", DeRlpSeriesRoute("PTM", "W")),
        ("https://restdienste.rlp-umwelt.de/webservices/lfu/v01/P15/Q/2718040300", DeRlpSeriesRoute("P15", "Q")),
        ("https://restdienste.rlp-umwelt.de/webservices/lfu/v01/P15/W/2541057900", DeRlpSeriesRoute("P15", "W")),
    ]
    for planned, (url, route), need in zip(plan.requests, expected_urls, needs, strict=True):
        assert planned.consumers == (need,)
        assert planned.request.method is HttpMethod.GET
        assert planned.request.url == url
        assert planned.request.params is None
        assert dict(planned.request.headers) == {"Accept": "application/json"}
        assert planned.request.replay_safety is ReplaySafety.SAFE
        assert planned.source_coordinates.value == route
        assert planned.fetch_window == need.fetch_window
        assert planned.service_id == DE_RLP_SERVICE_ID == "de_rlp.restdienste"
        assert planned.response_meanings == {404: SourceResponseMeaning.NO_OBSERVATIONS}
        assert planned.interpret_payload is parse
        assert planned.pagination is None
        assert planned.subdivision is None


def test_request_planner_rejects_invalid_station_or_rendered_windows() -> None:
    from rivretrieve._internal.providers.de_rlp.config import config
    from rivretrieve._internal.providers.de_rlp.fetch import DeRlpRequestPlanner

    planner = DeRlpRequestPlanner()
    cfg = config()

    ws = WindowEndpoint.from_datetime(datetime(2026, 12, 1))
    we = WindowEndpoint.from_datetime(datetime(2026, 12, 10))
    bad_station = ConsumerNeed(
        station="not-a-station",
        product=ProductId("PTM_Q"),
        scope=SeriesScope(provider_ids=("de_rlp",), station_ids=("not-a-station",), product_ids=("PTM_Q",)),
        known_series=(),
        interval=RequestedInterval(start=datetime(2026, 12, 1), end=datetime(2026, 12, 10)),
        window=SeriesWindow(start=datetime(2026, 12, 1), end=datetime(2026, 12, 10)),
        fetch_window=_make_fetch_window(ws, we),
        rendered=(),
    )
    with pytest.raises(FatalContractError):
        planner.plan_observations((bad_station,), {}, cfg)

    unexpected_window = _need(
        "2718040300",
        "PTM_Q",
        rendered=(RenderedWindow(start="2026-12-01", stop="2026-12-10", bounds=_make_fetch_window(ws, we)),),
    )
    with pytest.raises(FatalContractError):
        planner.plan_observations((unexpected_window,), {}, cfg)


def _payload(
    station: str,
    product: str,
    body: bytes,
    *,
    start: datetime = datetime(2026, 12, 1),
    end: datetime = datetime(2026, 12, 18, 23, 59, 59, 999999),
    retrieved_at: datetime | None = None,
    pnp_datum: str | None = "DHHN2016",
    known_series: tuple | None = None,
):
    from rivretrieve._internal.engine import (
        Payload,
        SourceCallOrigin,
        SourceCoordinates,
        UnknownOriginFact,
    )
    from rivretrieve._internal.providers.de_rlp.config import DeRlpSeriesRoute, config

    cfg = config()
    coords = cfg.products[ProductId(product)].coordinates.value
    assert isinstance(coords, DeRlpSeriesRoute)
    ws = WindowEndpoint.from_datetime(start)
    we = WindowEndpoint.from_datetime(end)
    series_tuple = (source_series(station, product, pnp_datum=pnp_datum),) if known_series is None else known_series
    origin = SourceCallOrigin(
        url=f"https://restdienste.rlp-umwelt.de/webservices/lfu/v01/{coords.native_id}/{station}",
        request_parameters={},
        status_code=200,
        retrieved_at=retrieved_at if retrieved_at is not None else UnknownOriginFact(),
        content_type="application/json",
        source_path=UnknownOriginFact(),
        query=UnknownOriginFact(),
    )
    return Payload(
        source_coordinates=SourceCoordinates(coords),
        station_products=((station, ProductId(product)),),
        fetch_window=_make_fetch_window(ws, we),
        content=body,
        origin=origin,
        prerequisite_calls=(),
        scope=SeriesScope(provider_ids=("de_rlp",), station_ids=(station,), product_ids=(product,)),
        known_series=series_tuple,
    )


def test_parse_valid_ptm_w_preserves_negatives_unknown_tz_and_full_day_coverage() -> None:
    import json
    from datetime import UTC

    from rivretrieve._internal.conversion import validate_native_rows
    from rivretrieve._internal.providers.de_rlp.config import config
    from rivretrieve._internal.providers.de_rlp.parse import parse
    from rivretrieve._internal.source_annotations import AnnotationBundle
    from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus

    body = json.dumps(
        [
            {"id": 101, "Station": "2541057900", "Timestamp": "2026-12-17 00:00:00", "Parameter": "W", "Value": -189.0},
            {"id": 102, "Station": "2541057900", "Timestamp": "2026-12-18 00:00:00", "Parameter": "W", "Value": 42.5},
        ]
    ).encode("utf-8")
    payload = _payload(
        "2541057900",
        "PTM_W",
        body,
        start=datetime(2026, 12, 17, 0, 0, 0),
        end=datetime(2026, 12, 18, 23, 59, 59, 999999),
        retrieved_at=datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC),
        pnp_datum="DHHN2016",
    )
    cfg = config()
    parsed = parse(payload, cfg)

    assert parsed.issues == ()
    assert parsed.annotations == AnnotationBundle.empty()
    assert parsed.rows.height == 2
    assert parsed.rows["value"].to_list() == [-189.0, 42.5]
    assert parsed.rows["time_zone"].to_list() == ["unknown", "unknown"]
    assert parsed.rows["source_unit"].to_list() == ["cm", "cm"]
    validate_native_rows(parsed.rows, cfg.products, series=parsed.series)

    assert len(parsed.inventories) == 1
    assert parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE
    assert len(parsed.outcomes) == 1
    outcome = parsed.outcomes[0]
    assert outcome.status is OutcomeStatus.SUCCESS
    assert outcome.coverage == "interval"
    assert outcome.window == SeriesWindow(
        start=datetime(2026, 12, 17, 0, 0, 0),
        end=datetime(2026, 12, 18, 23, 59, 59, 999999),
    )


def test_parse_valid_p15_q_preserves_explicit_json_nulls() -> None:
    import json
    from datetime import UTC

    from rivretrieve._internal.conversion import validate_native_rows
    from rivretrieve._internal.providers.de_rlp.config import config
    from rivretrieve._internal.providers.de_rlp.parse import parse
    from rivretrieve._internal.source_series import OutcomeStatus

    body = json.dumps(
        [
            {"id": 1, "Station": "2541057900", "Timestamp": "2026-12-18 10:00:00", "Parameter": "Q", "Value": 1.5},
            {"id": 2, "Station": "2541057900", "Timestamp": "2026-12-18 10:15:00", "Parameter": "Q", "Value": None},
            {"id": 3, "Station": "2541057900", "Timestamp": "2026-12-18 10:30:00", "Parameter": "Q", "Value": 1.6},
        ]
    ).encode("utf-8")
    payload = _payload(
        "2541057900",
        "P15_Q",
        body,
        start=datetime(2026, 12, 18, 10, 0, 0),
        end=datetime(2026, 12, 18, 10, 30, 0),
        retrieved_at=datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC),
    )
    cfg = config()
    parsed = parse(payload, cfg)

    assert parsed.issues == ()
    assert parsed.rows.height == 3
    assert parsed.rows["value"].to_list() == [1.5, None, 1.6]
    assert parsed.rows["time_zone"].to_list() == ["unknown", "unknown", "unknown"]
    assert parsed.rows["source_unit"].to_list() == ["m³/s", "m³/s", "m³/s"]
    validate_native_rows(parsed.rows, cfg.products, series=parsed.series)
    assert len(parsed.outcomes) == 1
    assert parsed.outcomes[0].status is OutcomeStatus.SUCCESS


def test_parse_rolling_window_disjoint_unresolved_bounds_ptm_and_p15() -> None:
    import json
    from datetime import UTC

    from rivretrieve._internal.providers.de_rlp.config import config
    from rivretrieve._internal.providers.de_rlp.parse import parse
    from rivretrieve._internal.source_series import OutcomeStatus

    cfg = config()

    # 1. PTM spanning before retention and past latest day -> full-day aligned SUCCESS + pre-gap + post-gap
    ptm_body = json.dumps(
        [
            {"id": 1, "Station": "2718040300", "Timestamp": "2024-12-20 00:00:00", "Parameter": "Q", "Value": 5.0},
            {"id": 2, "Station": "2718040300", "Timestamp": "2026-12-18 00:00:00", "Parameter": "Q", "Value": 6.0},
        ]
    ).encode("utf-8")
    ptm_parsed = parse(
        _payload(
            "2718040300",
            "PTM_Q",
            ptm_body,
            start=datetime(2024, 1, 1, 0, 0, 0),
            end=datetime(2026, 12, 25, 23, 59, 59, 999999),
            retrieved_at=datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC),
        ),
        cfg,
    )
    assert [o.status for o in ptm_parsed.outcomes] == [
        OutcomeStatus.SUCCESS,
        OutcomeStatus.UNRESOLVED,
        OutcomeStatus.UNRESOLVED,
    ]
    assert ptm_parsed.outcomes[0].window == SeriesWindow(
        start=datetime(2024, 12, 20, 0, 0, 0),
        end=datetime(2026, 12, 18, 23, 59, 59, 999999),
    )
    assert ptm_parsed.outcomes[1].window == SeriesWindow(
        start=datetime(2024, 1, 1, 0, 0, 0),
        end=datetime(2024, 12, 19, 23, 59, 59, 999999),
    )
    assert ptm_parsed.outcomes[2].window == SeriesWindow(
        start=datetime(2026, 12, 19, 0, 0, 0),
        end=datetime(2026, 12, 25, 23, 59, 59, 999999),
    )

    # 2. PTM fully inside safe retention & past margin -> entire window SUCCESS with zero UNRESOLVED
    ptm_safe_body = json.dumps(
        [
            {"id": 1, "Station": "2718040300", "Timestamp": "2026-12-03 00:00:00", "Parameter": "Q", "Value": 5.0},
            {"id": 2, "Station": "2718040300", "Timestamp": "2026-12-08 00:00:00", "Parameter": "Q", "Value": 6.0},
        ]
    ).encode("utf-8")
    ptm_safe = parse(
        _payload(
            "2718040300",
            "PTM_Q",
            ptm_safe_body,
            start=datetime(2026, 12, 1, 0, 0, 0),
            end=datetime(2026, 12, 10, 23, 59, 59, 999999),
            retrieved_at=datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC),
        ),
        cfg,
    )
    assert len(ptm_safe.outcomes) == 1
    assert ptm_safe.outcomes[0].status is OutcomeStatus.SUCCESS
    assert ptm_safe.outcomes[0].window == SeriesWindow(
        start=datetime(2026, 12, 1, 0, 0, 0),
        end=datetime(2026, 12, 10, 23, 59, 59, 999999),
    )

    # 3. P15 spanning before ~91d retention and into future -> timestamp-level SUCCESS + pre-gap + post-gap
    p15_body = json.dumps(
        [
            {"id": 1, "Station": "2718040300", "Timestamp": "2026-09-19 11:00:00", "Parameter": "W", "Value": 70.0},
            {"id": 2, "Station": "2718040300", "Timestamp": "2026-12-19 10:45:00", "Parameter": "W", "Value": 75.0},
        ]
    ).encode("utf-8")
    p15_parsed = parse(
        _payload(
            "2718040300",
            "P15_W",
            p15_body,
            start=datetime(2026, 8, 1, 0, 0, 0),
            end=datetime(2026, 12, 19, 12, 0, 0),
            retrieved_at=datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC),
        ),
        cfg,
    )
    assert [o.status for o in p15_parsed.outcomes] == [
        OutcomeStatus.SUCCESS,
        OutcomeStatus.UNRESOLVED,
        OutcomeStatus.UNRESOLVED,
    ]
    assert p15_parsed.outcomes[0].window == SeriesWindow(
        start=datetime(2026, 9, 19, 11, 0, 0),
        end=datetime(2026, 12, 19, 10, 45, 0),
    )
    assert p15_parsed.outcomes[1].window == SeriesWindow(
        start=datetime(2026, 8, 1, 0, 0, 0),
        end=datetime(2026, 9, 19, 10, 59, 59, 999999),
    )
    assert p15_parsed.outcomes[2].window == SeriesWindow(
        start=datetime(2026, 12, 19, 10, 45, 0, 1),
        end=datetime(2026, 12, 19, 12, 0, 0),
    )

    # 4. Absent retrieved_at falls back to [min_time, max_time] (day-end aligned for PTM)
    ptm_no_ts = parse(
        _payload(
            "2718040300",
            "PTM_Q",
            ptm_safe_body,
            start=datetime(2026, 12, 1, 0, 0, 0),
            end=datetime(2026, 12, 10, 23, 59, 59, 999999),
            retrieved_at=None,
        ),
        cfg,
    )
    assert [o.status for o in ptm_no_ts.outcomes] == [
        OutcomeStatus.SUCCESS,
        OutcomeStatus.UNRESOLVED,
        OutcomeStatus.UNRESOLVED,
    ]
    assert ptm_no_ts.outcomes[0].window == SeriesWindow(
        start=datetime(2026, 12, 3, 0, 0, 0),
        end=datetime(2026, 12, 8, 23, 59, 59, 999999),
    )


def test_parse_empty_and_outside_window_emit_unresolved_never_empty() -> None:
    import json
    from datetime import UTC

    from rivretrieve._internal.providers.de_rlp.config import config
    from rivretrieve._internal.providers.de_rlp.parse import parse
    from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus

    cfg = config()

    empty = parse(
        _payload(
            "2718040300",
            "PTM_Q",
            b"[]",
            retrieved_at=datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC),
        ),
        cfg,
    )
    assert empty.rows.is_empty()
    assert empty.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert empty.inventories[0].completeness is InventoryCompleteness.INCOMPLETE

    outside_body = json.dumps(
        [{"id": 1, "Station": "2718040300", "Timestamp": "2026-12-18 00:00:00", "Parameter": "Q", "Value": 5.0}]
    ).encode("utf-8")
    outside = parse(
        _payload(
            "2718040300",
            "PTM_Q",
            outside_body,
            start=datetime(2020, 1, 1),
            end=datetime(2020, 12, 31, 23, 59, 59, 999999),
            retrieved_at=datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC),
        ),
        cfg,
    )
    assert outside.rows.height == 1
    assert outside.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert outside.inventories[0].completeness is InventoryCompleteness.INCOMPLETE


def test_parse_known_series_resolution_and_unsupported_admission() -> None:
    import json

    from rivretrieve._internal.providers.de_rlp.config import config
    from rivretrieve._internal.providers.de_rlp.parse import parse
    from rivretrieve._internal.source_series import (
        EvidenceFact,
        InventoryCompleteness,
        OutcomeStatus,
        PhysicalFacts,
        SourceSeries,
    )

    cfg = config()
    body = json.dumps(
        [{"id": 1, "Station": "2718040300", "Timestamp": "2026-12-18 00:00:00", "Parameter": "Q", "Value": 5.0}]
    ).encode("utf-8")

    # 0 matches -> UNRESOLVED
    no_known = parse(_payload("2718040300", "PTM_Q", body, known_series=()), cfg)
    assert no_known.rows.is_empty()
    assert no_known.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert no_known.outcomes[0].series_id is None

    # >1 match -> FatalContractError
    s1 = source_series("2718040300", "PTM_Q")
    with pytest.raises(FatalContractError):
        parse(_payload("2718040300", "PTM_Q", body, known_series=(s1, s1)), cfg)

    # Unsupported admission -> OutcomeStatus.UNSUPPORTED + InventoryCompleteness.COMPLETE
    unsupported_fact = PhysicalFacts(
        facts_id="facts-unsupported",
        quantity=EvidenceFact(),
        source_unit=EvidenceFact(),
        normalized_unit=None,
    )
    unsupported_series = SourceSeries(
        series_id=s1.series_id,
        provider_id=s1.provider_id,
        station_id=s1.station_id,
        product_id=s1.product_id,
        identity=s1.identity,
        facts=(unsupported_fact,),
    )
    unsup = parse(_payload("2718040300", "PTM_Q", body, known_series=(unsupported_series,)), cfg)
    assert unsup.rows.is_empty()
    assert unsup.outcomes[0].status is OutcomeStatus.UNSUPPORTED
    assert unsup.inventories[0].completeness is InventoryCompleteness.COMPLETE


@pytest.mark.parametrize(
    "bad_body",
    [
        b"not-json",
        b'{"error":"Keine Daten gefunden","code":-2}',
        b'["not-an-object"]',
        b'[{"Station":"2718040300","Timestamp":"2026-12-18 00:00:00","Parameter":"Q","Value":1.0}]',
        b'[{"id":true,"Station":"2718040300","Timestamp":"2026-12-18 00:00:00","Parameter":"Q","Value":1.0}]',
        b'[{"id":1,"Station":2718040300,"Timestamp":"2026-12-18 00:00:00","Parameter":"Q","Value":1.0}]',
        b'[{"id":1,"Station":"2541057900","Timestamp":"2026-12-18 00:00:00","Parameter":"Q","Value":1.0}]',
        b'[{"id":1,"Station":"2718040300","Timestamp":"2026-12-18 00:00:00","Parameter":"W","Value":1.0}]',
        b'[{"id":1,"Station":"2718040300","Timestamp":"2026-12-18 00:00:00+01:00","Parameter":"Q","Value":1.0}]',
        b'[{"id":1,"Station":"2718040300","Timestamp":"2026/12/18","Parameter":"Q","Value":1.0}]',
        b'[{"id":1,"Station":"2718040300","Timestamp":"2026-12-18 00:00:00","Parameter":"Q"}]',
        b'[{"id":1,"Station":"2718040300","Timestamp":"2026-12-18 00:00:00","Parameter":"Q","Value":true}]',
        b'[{"id":1,"Station":"2718040300","Timestamp":"2026-12-18 00:00:00","Parameter":"Q","Value":"1.0"}]',
        b'[{"id":1,"Station":"2718040300","Timestamp":"2026-12-18 00:00:00","Parameter":"Q","Value":NaN}]',
        b'[{"id":1,"Station":"2718040300","Timestamp":"2026-12-18 00:00:00","Parameter":"Q","Value":Infinity}]',
    ],
)
def test_parse_malformed_or_mismatched_payload_returns_bounded_failed(bad_body: bytes) -> None:
    from rivretrieve._internal.providers.de_rlp.config import config
    from rivretrieve._internal.providers.de_rlp.parse import parse
    from rivretrieve._internal.source_series import OutcomeStatus

    parsed = parse(_payload("2718040300", "PTM_Q", bad_body), config())
    assert parsed.rows.is_empty()
    assert len(parsed.outcomes) == 1
    assert parsed.outcomes[0].status is OutcomeStatus.FAILED
    assert len(parsed.issues) == 1
    assert parsed.issues[0].code == "source.unsupported_structure"


def test_planned_acquisition_stub_transport_handles_200_404_and_400() -> None:
    import json
    from datetime import UTC

    from rivretrieve._internal.providers.de_rlp.config import config
    from rivretrieve._internal.providers.de_rlp.declaration import declaration
    from rivretrieve._internal.providers.de_rlp.fetch import DeRlpRequestPlanner
    from rivretrieve._internal.providers.registration import CatalogueOnly
    from rivretrieve._internal.request_planning import execute_planned_acquisition
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.transport import (
        TransportFailure,
        TransportFailureReason,
        TransportResponse,
    )

    assert isinstance(declaration.observations, CatalogueOnly)

    ok_body = json.dumps(
        [{"id": 1, "Station": "2718040300", "Timestamp": "2026-12-18 00:00:00", "Parameter": "Q", "Value": 3.2}]
    ).encode("utf-8")

    class _StubTransport:
        def send(self, request):
            if request.url.endswith("/PTM/Q/2718040300"):
                return TransportResponse(
                    status_code=200,
                    content=ok_body,
                    content_type="application/json",
                    url=request.url,
                    request_parameters=request.params or {},
                    retrieved_at=datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC),
                )
            if request.url.endswith("/PTM/Q/2372060000"):
                raise TransportFailure(
                    request,
                    TransportFailureReason.HTTP_STATUS,
                    1,
                    status_code=404,
                )
            raise TransportFailure(
                request,
                TransportFailureReason.HTTP_STATUS,
                1,
                status_code=400,
            )

    planner = DeRlpRequestPlanner()
    cfg = config()
    needs = (
        _need("2718040300", "PTM_Q"),
        _need("2372060000", "PTM_Q"),
        _need("2541057900", "P15_W"),
    )
    acquisition = execute_planned_acquisition(planner, needs, cfg, _StubTransport())  # type: ignore[arg-type]

    assert len(acquisition.interpretations) == 1
    assert acquisition.interpretations[0].parsed.outcomes[0].status is OutcomeStatus.SUCCESS
    assert acquisition.interpretations[0].parsed.rows.height == 1

    failures = {fr.series.station_id: fr for fr in acquisition.failed_requests}
    assert set(failures) == {"2372060000", "2541057900"}
    assert failures["2372060000"].meaning is SourceResponseMeaning.NO_OBSERVATIONS
    assert failures["2541057900"].meaning is SourceResponseMeaning.UNSPECIFIED
