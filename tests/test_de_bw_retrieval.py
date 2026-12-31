"""Offline unit, planner, parser, and accumulated-store tests for ``de_bw`` Step 4 retrieval behavior."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import (
    ObservationRequest,
    Payload,
    RenderedWindow,
    RequestedWindow,
    SourceCallOrigin,
    SourceCoordinates,
    StopConvention,
    Unit,
    UnknownOriginFact,
    UnknownTemporalSupport,
    WindowEndpoint,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_bw.plugin import PLUGIN, PROVIDER_ID
from rivretrieve._internal.providers.de_bw.series import source_series
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_planning import ConsumerNeed, execute_planned_acquisition
from rivretrieve._internal.source_acquisition import SourceResponseMeaning
from rivretrieve._internal.source_series import (
    EvidenceFact,
    InventoryCompleteness,
    OutcomeStatus,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
)
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.time_axis import TimeAxis
from rivretrieve._internal.transport import (
    HttpMethod,
    ReplaySafety,
    TransportFailure,
    TransportFailureReason,
    TransportResponse,
)


def _encode(payload: object) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _daily_body(
    station_int: int,
    rows: list[tuple[str, str]],
    *,
    dimension: str = "m³/s",
) -> bytes:
    return _encode(
        {
            "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
            "values": [[station_int, ts, val, dimension] for ts, val in rows],
        }
    )


def _subdaily_body(
    station_int: int,
    rows: list[tuple[str, str]],
    *,
    dimension: str = "m³/s",
    parameter: str = "Abfluss Q",
) -> bytes:
    return _encode(
        {
            "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension", "parameter"],
            "values": [[station_int, ts, val, dimension, parameter] for ts, val in rows],
        }
    )


def _need(
    station: str,
    product: str,
    *,
    start: datetime = datetime(2026, 12, 1),
    end: datetime = datetime(2026, 12, 30, 23, 59, 59, 999999),
    rendered: tuple[RenderedWindow, ...] = (),
) -> ConsumerNeed:
    ws = WindowEndpoint.from_datetime(start)
    we = WindowEndpoint.from_datetime(end)
    series = source_series(station, product)
    return ConsumerNeed(
        station=station,
        product=ProductId(product),
        scope=SeriesScope(provider_ids=("de_bw",), station_ids=(station,), product_ids=(product,)),
        known_series=(series,),
        interval=RequestedInterval(start=start, end=end),
        window=SeriesWindow(start=start, end=end),
        fetch_window=_make_fetch_window(ws, we),
        rendered=rendered,
    )


def _payload(
    station: str,
    product: str,
    body: bytes,
    *,
    start: datetime = datetime(2026, 12, 20, 0, 0),
    end: datetime = datetime(2026, 12, 30, 23, 59, 59, 999999),
    retrieved_at: datetime | None = datetime(2026, 12, 30, 17, 23, 0, tzinfo=UTC),
    known_series: tuple[SourceSeries, ...] | None = None,
    acquisition_id: str = "acq-1",
    axis: TimeAxis = TimeAxis.NATIVE,
) -> Payload:
    from rivretrieve._internal.providers.de_bw.config import config

    cfg = config()
    pid = ProductId(product)
    coords = cfg.products[pid].coordinates
    ws = WindowEndpoint.from_datetime(start)
    we = WindowEndpoint.from_datetime(end)
    origin = SourceCallOrigin(
        url="https://umweltdaten.lubw.baden-wuerttemberg.de/w/test",
        request_parameters={},
        status_code=200,
        retrieved_at=retrieved_at if retrieved_at is not None else UnknownOriginFact(),
        content_type="application/json",
        source_path=UnknownOriginFact(),
        query=UnknownOriginFact(),
    )
    resolved_known = (source_series(station, product),) if known_series is None else known_series
    return Payload(
        acquisition_id=acquisition_id,
        station_products=((station, pid),),
        source_coordinates=coords,
        fetch_window=_make_fetch_window(ws, we),
        content=body,
        origin=origin,
        prerequisite_calls=(),
        known_series=resolved_known,
        scope=SeriesScope(provider_ids=("de_bw",), station_ids=(station,), product_ids=(product,)),
        acquisition_axis=axis,
    )


def _provenance(req: ObservationRequest, *, requested_at: datetime | None = None):
    from tests.test_internal_driver import _provenance as _driver_provenance

    prov = _driver_provenance(req)
    if requested_at is not None:
        return prov.model_copy(update={"requested_at": requested_at})
    return prov


def test_plugin_registers_live_stages_and_udo_service_policy() -> None:
    from rivretrieve._internal.providers.de_bw.plugin import SERVICE_ID

    assert isinstance(PLUGIN.observations, LiveStages)
    assert len(PLUGIN.service_policies) == 1
    assert PLUGIN.service_policies[0].service_id == SERVICE_ID == "de_bw.udo"


@pytest.mark.parametrize("valid_id", ["1", "105", "1137", "3329", "76191"])
def test_validate_station_id_accepts_canonical_positive_ascii_integers(valid_id: str) -> None:
    from rivretrieve._internal.providers.de_bw.series import validate_station_id

    assert validate_station_id(valid_id) == valid_id


@pytest.mark.parametrize(
    "bad_id",
    ["", "0", "0105", "-1", "+105", " 105", "105 ", "105\n", "abc", "١٠٥", None, 105, True],
)
def test_validate_station_id_rejects_non_canonical_values(bad_id: object) -> None:
    from rivretrieve._internal.providers.de_bw.series import validate_station_id

    with pytest.raises(FatalContractError):
        validate_station_id(bad_id)  # type: ignore[arg-type]


def test_config_and_window_declarations_match_step4_contract() -> None:
    from rivretrieve._internal.providers.de_bw.config import (
        DeBwSeriesRoute,
        config,
        window_declarations,
    )

    cfg = config()
    assert cfg.zone == ZoneValue("unknown")
    assert cfg.cache is None
    assert set(cfg.products) == {
        ProductId("daily_discharge"),
        ProductId("daily_stage"),
        ProductId("15min_discharge"),
        ProductId("15min_stage"),
    }

    expected = {
        "daily_discharge": (DeBwSeriesRoute("landespegel-bw-tagesmittelwert", 1), Unit.M3_S),
        "daily_stage": (DeBwSeriesRoute("landespegel-bw-tagesmittelwert", 2), Unit.CM),
        "15min_discharge": (DeBwSeriesRoute("landespegel-bw-tagesaktuelle-werte", 1), Unit.M3_S),
        "15min_stage": (DeBwSeriesRoute("landespegel-bw-tagesaktuelle-werte", 2), Unit.CM),
    }
    for pid, (route, unit) in expected.items():
        pcfg = cfg.products[ProductId(pid)]
        assert pcfg.coordinates.value == route
        assert pcfg.unit is unit
        assert isinstance(pcfg.semantics, UnknownTemporalSupport)

    with pytest.raises(FatalContractError):
        DeBwSeriesRoute("landespegel-bw-niwis", 1)  # type: ignore[arg-type]
    with pytest.raises(FatalContractError):
        DeBwSeriesRoute("landespegel-bw-tagesmittelwert", 99)  # type: ignore[arg-type]

    windows = window_declarations()
    assert set(windows.products) == set(cfg.products)
    for decl in windows.products.values():
        assert decl.granularity == WindowGranularity("none")
        assert decl.rendering is WindowRenderingVocabulary.NONE
        assert decl.stop_convention is StopConvention.INCLUSIVE


def test_request_planner_emits_per_station_clock_free_gets_without_response_meanings() -> None:
    from rivretrieve._internal.providers.de_bw.config import DeBwSeriesRoute, config
    from rivretrieve._internal.providers.de_bw.fetch import BASE_URL, DeBwRequestPlanner
    from rivretrieve._internal.providers.de_bw.parse import parse

    planner = DeBwRequestPlanner()
    cfg = config()
    needs = (
        _need("105", "daily_discharge"),
        _need("1137", "daily_stage"),
        _need("105", "15min_discharge"),
        _need("1137", "15min_stage"),
    )
    assert planner.plan_lookups(needs, cfg) == ()

    plan = planner.plan_observations(needs, {}, cfg)
    assert len(plan.requests) == 4

    expected = [
        (
            f"{BASE_URL}/landespegel-bw-tagesmittelwert",
            {"filter.messstellen-id": "105", "filter.parameter-id": "1", "dataType": "json"},
            DeBwSeriesRoute("landespegel-bw-tagesmittelwert", 1),
        ),
        (
            f"{BASE_URL}/landespegel-bw-tagesmittelwert",
            {"filter.messstellen-id": "1137", "filter.parameter-id": "2", "dataType": "json"},
            DeBwSeriesRoute("landespegel-bw-tagesmittelwert", 2),
        ),
        (
            f"{BASE_URL}/landespegel-bw-tagesaktuelle-werte",
            {"filter.messstellen-id": "105", "filter.parameter-id": "1", "dataType": "json"},
            DeBwSeriesRoute("landespegel-bw-tagesaktuelle-werte", 1),
        ),
        (
            f"{BASE_URL}/landespegel-bw-tagesaktuelle-werte",
            {"filter.messstellen-id": "1137", "filter.parameter-id": "2", "dataType": "json"},
            DeBwSeriesRoute("landespegel-bw-tagesaktuelle-werte", 2),
        ),
    ]
    for planned, (url, params, route), need in zip(plan.requests, expected, needs, strict=True):
        assert planned.consumers == (need,)
        assert planned.request.method is HttpMethod.GET
        assert planned.request.url == url
        assert dict(planned.request.params or {}) == params
        assert dict(planned.request.headers) == {"Accept": "application/json"}
        assert planned.request.replay_safety is ReplaySafety.SAFE
        assert planned.source_coordinates.value == route
        assert planned.fetch_window == need.fetch_window
        assert planned.service_id == "de_bw.udo"
        assert planned.response_meanings is None
        assert planned.interpret_payload is parse
        assert planned.pagination is None
        assert planned.subdivision is None


def test_request_planner_rejects_bad_station_or_rendered_window() -> None:
    from rivretrieve._internal.providers.de_bw.config import config
    from rivretrieve._internal.providers.de_bw.fetch import DeBwRequestPlanner

    planner = DeBwRequestPlanner()
    cfg = config()
    ws = WindowEndpoint.from_datetime(datetime(2026, 12, 1))
    we = WindowEndpoint.from_datetime(datetime(2026, 12, 10))

    bad_station = ConsumerNeed(
        station="0105",
        product=ProductId("daily_discharge"),
        scope=SeriesScope(provider_ids=("de_bw",), station_ids=("0105",), product_ids=("daily_discharge",)),
        known_series=(),
        interval=RequestedInterval(start=datetime(2026, 12, 1), end=datetime(2026, 12, 10)),
        window=SeriesWindow(start=datetime(2026, 12, 1), end=datetime(2026, 12, 10)),
        fetch_window=_make_fetch_window(ws, we),
        rendered=(),
    )
    with pytest.raises(FatalContractError):
        planner.plan_observations((bad_station,), {}, cfg)

    with_rendered = _need(
        "105",
        "daily_discharge",
        rendered=(RenderedWindow(start="2026-12-01", stop="2026-12-10", bounds=_make_fetch_window(ws, we)),),
    )
    with pytest.raises(FatalContractError):
        planner.plan_observations((with_rendered,), {}, cfg)


def test_parse_daily_splits_historical_interval_and_recent_mutating_tail_plus_unsorted_and_sentinels() -> None:
    from rivretrieve._internal.providers.de_bw.config import config
    from rivretrieve._internal.providers.de_bw.parse import parse

    # Unsorted daily rows spanning 2026-12-25..2026-12-30, retrieved at 2026-12-30T17:23Z
    # 2-day past-safe cutoff: stable_end = 2026-12-28 23:59:59.999999
    # Request window: 2026-12-24..2026-12-31 -> pre-gap UNRESOLVED, hist [25..28] interval, tail [29..30] observations, post-gap UNRESOLVED
    body = _daily_body(
        1137,
        [
            ("30.12.2026 00:00", "- 0,823"),
            ("26.12.2026 00:00", "-999"),
            ("25.12.2026 00:00", "-3,79"),
            ("29.12.2026 00:00", "12,4"),
            ("28.12.2026 00:00", " 0,946"),
        ],
        dimension="cm",
    )
    parsed = parse(
        _payload(
            "1137",
            "daily_stage",
            body,
            start=datetime(2026, 12, 24, 0, 0),
            end=datetime(2026, 12, 31, 23, 59, 59, 999999),
            retrieved_at=datetime(2026, 12, 30, 17, 23, 0, tzinfo=UTC),
        ),
        config(),
    )
    assert parsed.issues == ()
    assert parsed.rows.height == 5
    assert parsed.rows["time_zone"].unique().to_list() == ["unknown"]
    assert parsed.rows["source_unit"].unique().to_list() == ["cm"]
    by_ts = dict(zip(parsed.rows["time"].to_list(), parsed.rows["value"].to_list(), strict=True))
    assert by_ts[datetime(2026, 12, 25, 0, 0)] == pytest.approx(-3.79)
    assert by_ts[datetime(2026, 12, 26, 0, 0)] is None
    assert by_ts[datetime(2026, 12, 28, 0, 0)] == pytest.approx(0.946)
    assert by_ts[datetime(2026, 12, 29, 0, 0)] == pytest.approx(12.4)
    assert by_ts[datetime(2026, 12, 30, 0, 0)] == pytest.approx(-0.823)

    hist = [o for o in parsed.outcomes if o.status is OutcomeStatus.SUCCESS and o.coverage == "interval"]
    tail = [o for o in parsed.outcomes if o.status is OutcomeStatus.SUCCESS and o.coverage == "observations"]
    unres = [o for o in parsed.outcomes if o.status is OutcomeStatus.UNRESOLVED]
    assert len(hist) == 1
    assert hist[0].window.start == datetime(2026, 12, 25, 0, 0)
    assert hist[0].window.end == datetime(2026, 12, 28, 23, 59, 59, 999999)
    assert hist[0].observation_keys == ()

    assert len(tail) == 1
    assert tail[0].window.start == datetime(2026, 12, 29, 0, 0)
    assert tail[0].window.end == datetime(2026, 12, 30, 23, 59, 59, 999999)
    fid = parsed.series[0].facts[0].facts_id
    assert set(tail[0].observation_keys) == {
        (fid, datetime(2026, 12, 29, 0, 0), "unknown"),
        (fid, datetime(2026, 12, 30, 0, 0), "unknown"),
    }

    assert len(unres) == 2
    assert {(u.window.start, u.window.end) for u in unres} == {
        (datetime(2026, 12, 24, 0, 0), datetime(2026, 12, 24, 23, 59, 59, 999999)),
        (datetime(2026, 12, 31, 0, 0), datetime(2026, 12, 31, 23, 59, 59, 999999)),
    }
    assert len(parsed.inventories) == 1
    assert parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE
    assert parsed.inventories[0].window == SeriesWindow(
        start=datetime(2026, 12, 25, 0, 0),
        end=datetime(2026, 12, 30, 23, 59, 59, 999999),
    )


def test_parse_daily_historical_only_tail_only_and_internal_gaps() -> None:
    from rivretrieve._internal.providers.de_bw.config import config
    from rivretrieve._internal.providers.de_bw.parse import parse

    cfg = config()
    # Rows exist on Dec 20 and Dec 30 only (gap Dec 21..Dec 29)
    body = _daily_body(
        105,
        [
            ("20.12.2026 00:00", "7,10"),
            ("30.12.2026 00:00", "7,30"),
        ],
    )

    # 1. Historical-only internal gap [Dec 22..Dec 25] -> EMPTY (coverage="interval"), COMPLETE inventory
    hist_gap = parse(
        _payload(
            "105",
            "daily_discharge",
            body,
            start=datetime(2026, 12, 22, 0, 0),
            end=datetime(2026, 12, 25, 23, 59, 59, 999999),
            retrieved_at=datetime(2026, 12, 30, 17, 23, 0, tzinfo=UTC),
        ),
        cfg,
    )
    assert len(hist_gap.outcomes) == 1
    assert hist_gap.outcomes[0].status is OutcomeStatus.EMPTY
    assert hist_gap.outcomes[0].coverage == "interval"
    assert hist_gap.inventories[0].completeness is InventoryCompleteness.COMPLETE

    # 2. Tail-only internal gap [Dec 29..Dec 29] -> UNRESOLVED (never SUCCESS with empty observation_keys!)
    tail_gap = parse(
        _payload(
            "105",
            "daily_discharge",
            body,
            start=datetime(2026, 12, 29, 0, 0),
            end=datetime(2026, 12, 29, 23, 59, 59, 999999),
            retrieved_at=datetime(2026, 12, 30, 17, 23, 0, tzinfo=UTC),
        ),
        cfg,
    )
    assert len(tail_gap.outcomes) == 1
    assert tail_gap.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert tail_gap.inventories[0].completeness is InventoryCompleteness.INCOMPLETE

    # 3. Tail-only populated [Dec 30..Dec 30] -> single SUCCESS (coverage="observations")
    tail_ok = parse(
        _payload(
            "105",
            "daily_discharge",
            body,
            start=datetime(2026, 12, 30, 0, 0),
            end=datetime(2026, 12, 30, 23, 59, 59, 999999),
            retrieved_at=datetime(2026, 12, 30, 17, 23, 0, tzinfo=UTC),
        ),
        cfg,
    )
    assert len(tail_ok.outcomes) == 1
    assert tail_ok.outcomes[0].status is OutcomeStatus.SUCCESS
    assert tail_ok.outcomes[0].coverage == "observations"
    assert len(tail_ok.outcomes[0].observation_keys) == 1
    assert tail_ok.inventories[0].completeness is InventoryCompleteness.COMPLETE

    # 4. No retrieved_at -> entire observed span treated as historical coverage="interval"
    no_ret = parse(
        _payload(
            "105",
            "daily_discharge",
            body,
            start=datetime(2026, 12, 20, 0, 0),
            end=datetime(2026, 12, 30, 23, 59, 59, 999999),
            retrieved_at=None,
        ),
        cfg,
    )
    assert len(no_ret.outcomes) == 1
    assert no_ret.outcomes[0].status is OutcomeStatus.SUCCESS
    assert no_ret.outcomes[0].coverage == "interval"


def test_parse_15min_rolling_observations_internal_gap_and_disjoint_unresolved() -> None:
    from rivretrieve._internal.providers.de_bw.config import config
    from rivretrieve._internal.providers.de_bw.parse import parse

    cfg = config()
    body = _subdaily_body(
        105,
        [
            ("26.12.2026 00:00", "7,33"),
            ("26.12.2026 00:15", "-999"),
            ("30.12.2026 15:00", "7,22"),
        ],
    )

    # Active window overlapping 15-min rows -> SUCCESS (coverage="observations") + pre/post UNRESOLVED
    parsed = parse(
        _payload(
            "105",
            "15min_discharge",
            body,
            start=datetime(2026, 12, 25, 0, 0),
            end=datetime(2026, 12, 30, 18, 0),
        ),
        cfg,
    )
    assert parsed.rows.height == 3
    assert parsed.rows["source_unit"].unique().to_list() == ["m³/s"]
    succ = [o for o in parsed.outcomes if o.status is OutcomeStatus.SUCCESS]
    unres = [o for o in parsed.outcomes if o.status is OutcomeStatus.UNRESOLVED]
    assert len(succ) == 1
    assert succ[0].coverage == "observations"
    assert len(succ[0].observation_keys) == 3
    assert len(unres) == 2
    assert parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE

    # Internal telemetry gap [Dec 27..Dec 28] with 0 rows inside window -> UNRESOLVED + INCOMPLETE
    gap = parse(
        _payload(
            "105",
            "15min_discharge",
            body,
            start=datetime(2026, 12, 27, 0, 0),
            end=datetime(2026, 12, 28, 0, 0),
        ),
        cfg,
    )
    assert len(gap.outcomes) == 1
    assert gap.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert gap.inventories[0].completeness is InventoryCompleteness.INCOMPLETE


def test_parse_empty_non_overlapping_unknown_series_unsupported_and_malformed() -> None:
    from rivretrieve._internal.providers.de_bw.config import config
    from rivretrieve._internal.providers.de_bw.parse import parse

    cfg = config()

    # 1. Empty HTTP 200 values: [] -> UNRESOLVED + INCOMPLETE (never EMPTY/COMPLETE)
    empty_daily = parse(_payload("76167", "daily_stage", _daily_body(76167, [], dimension="cm")), cfg)
    assert empty_daily.rows.is_empty()
    assert len(empty_daily.outcomes) == 1
    assert empty_daily.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert empty_daily.inventories[0].completeness is InventoryCompleteness.INCOMPLETE

    # 2. Non-overlapping rows -> UNRESOLVED + INCOMPLETE
    outside = parse(
        _payload(
            "105",
            "daily_discharge",
            _daily_body(105, [("01.01.2020 00:00", "5,0")]),
            start=datetime(2026, 12, 1, 0, 0),
            end=datetime(2026, 12, 30, 23, 59, 59, 999999),
        ),
        cfg,
    )
    assert len(outside.outcomes) == 1
    assert outside.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert outside.inventories[0].completeness is InventoryCompleteness.INCOMPLETE

    # 3. Missing known_series -> UNRESOLVED
    no_known = parse(
        _payload("105", "daily_discharge", _daily_body(105, [("30.12.2026 00:00", "7,3")]), known_series=()),
        cfg,
    )
    assert no_known.rows.is_empty()
    assert no_known.outcomes[0].status is OutcomeStatus.UNRESOLVED

    # 4. Unsupported admission() -> UNSUPPORTED + COMPLETE
    s = source_series("105", "daily_discharge")
    bad_fact = s.facts[0].model_copy(
        update={"quantity": EvidenceFact(), "source_unit": EvidenceFact(), "normalized_unit": None}
    )
    unsup_series = SourceSeries(
        series_id=s.series_id,
        provider_id=s.provider_id,
        station_id=s.station_id,
        product_id=s.product_id,
        identity=s.identity,
        facts=(bad_fact,),
    )
    unsup = parse(
        _payload("105", "daily_discharge", _daily_body(105, []), known_series=(unsup_series,)),
        cfg,
    )
    assert unsup.rows.is_empty()
    assert unsup.outcomes[0].status is OutcomeStatus.UNSUPPORTED
    assert unsup.inventories[0].completeness is InventoryCompleteness.COMPLETE

    # 5. Structural violation -> bounded FAILED + source.unsupported_structure
    for bad_body in (
        b"{not-json",
        _daily_body(105, [("30.12.2026 00:00", "1.080")]),
        _daily_body(105, [("30.12.2026 00:15", "7,30")]),
        _daily_body(3329, [("30.12.2026 00:00", "7,30")]),
    ):
        failed = parse(_payload("105", "daily_discharge", bad_body), cfg)
        assert failed.rows.is_empty()
        assert len(failed.outcomes) == 1
        assert failed.outcomes[0].status is OutcomeStatus.FAILED
        assert len(failed.issues) == 1
        assert failed.issues[0].code == "source.unsupported_structure"

    # 6. Coordinate contradiction -> FatalContractError
    bad_payload = _payload("105", "daily_discharge", _daily_body(105, []))
    bad_payload = Payload(
        acquisition_id=bad_payload.acquisition_id,
        station_products=bad_payload.station_products,
        source_coordinates=SourceCoordinates(cfg.products[ProductId("daily_stage")].coordinates.value),
        fetch_window=bad_payload.fetch_window,
        content=bad_payload.content,
        origin=bad_payload.origin,
        prerequisite_calls=(),
        known_series=bad_payload.known_series,
        scope=bad_payload.scope,
    )
    with pytest.raises(FatalContractError):
        parse(bad_payload, cfg)


def test_planned_acquisition_stub_transport_handles_200_empty_and_400() -> None:
    from rivretrieve._internal.providers.de_bw.config import config
    from rivretrieve._internal.providers.de_bw.fetch import DeBwRequestPlanner

    ok_body = _daily_body(105, [("25.12.2026 00:00", "7,30")])
    empty_body = _daily_body(76167, [], dimension="cm")

    class _StubTransport:
        def send(self, request):
            sid = (request.params or {}).get("filter.messstellen-id")
            if sid == "105":
                return TransportResponse(
                    status_code=200,
                    content=ok_body,
                    content_type="application/json",
                    url=request.url,
                    request_parameters=request.params or {},
                    retrieved_at=datetime(2026, 12, 30, 17, 23, 0, tzinfo=UTC),
                )
            if sid == "76167":
                return TransportResponse(
                    status_code=200,
                    content=empty_body,
                    content_type="application/json",
                    url=request.url,
                    request_parameters=request.params or {},
                    retrieved_at=datetime(2026, 12, 30, 17, 23, 0, tzinfo=UTC),
                )
            raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=400)

    acq = execute_planned_acquisition(
        DeBwRequestPlanner(),
        (_need("105", "daily_discharge"), _need("76167", "daily_stage"), _need("3329", "15min_discharge")),
        config(),
        _StubTransport(),  # type: ignore[arg-type]
    )
    assert len(acq.interpretations) == 2
    by_sid = {item.parsed.outcomes[0].station_id: item.parsed for item in acq.interpretations}
    assert any(o.status is OutcomeStatus.SUCCESS for o in by_sid["105"].outcomes)
    assert by_sid["76167"].outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert len(acq.failed_requests) == 1
    assert acq.failed_requests[0].series.station_id == "3329"
    assert acq.failed_requests[0].meaning is SourceResponseMeaning.UNSPECIFIED


def test_accumulated_store_daily_reuse_mutating_today_replacement_and_15min_rolling_retention(
    tmp_path: Path,
) -> None:
    from rivretrieve._internal.providers.de_bw.config import config as _config
    from rivretrieve._internal.providers.de_bw.config import window_declarations as _window_declarations
    from rivretrieve._internal.providers.de_bw.fetch import DeBwRequestPlanner
    from rivretrieve._internal.providers.de_bw.parse import parse as _parse

    class _DeBwStages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DeBwRequestPlanner()
        parse = staticmethod(_parse)

    # --- Part A: Daily historical reuse + mutating today replacement + promotion after 2 days ---
    daily_store = StoreRoot(tmp_path / "daily_store")
    daily_known = source_series("105", "daily_discharge")
    daily_scope = SeriesScope(provider_ids=("de_bw",), station_ids=("105",), product_ids=("daily_discharge",))

    class _DailyTransport:
        def __init__(self) -> None:
            self.calls = 0
            self.today_value = "7,30"
            self.retrieved_at = datetime(2026, 12, 30, 14, 28, 0, tzinfo=UTC)

        def send(self, request):
            self.calls += 1
            body = _daily_body(
                105,
                [
                    ("25.12.2026 00:00", "6,80"),
                    ("26.12.2026 00:00", "6,90"),
                    ("27.12.2026 00:00", "7,00"),
                    ("28.12.2026 00:00", "7,10"),
                    ("29.12.2026 00:00", "7,20"),
                    ("30.12.2026 00:00", self.today_value),
                ],
            )
            return TransportResponse(
                status_code=200,
                content=body,
                content_type="application/json",
                url=request.url,
                request_parameters=request.params or {},
                retrieved_at=self.retrieved_at,
            )

    daily_transport = _DailyTransport()

    # 1. Fetch Dec 25..Dec 30 at 14:28Z -> gets "7,30" for Dec 30; Dec 25..28 cached as interval
    req_full = ObservationRequest(
        provider_id=PROVIDER_ID,
        stations=("105",),
        products=(ProductId("daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 25)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 30, 23, 59, 59)),
        ),
        known_series=(daily_known,),
        scope=daily_scope,
    )
    res1 = drive(
        req_full,
        _DeBwStages(),
        provenance=_provenance(req_full, requested_at=daily_transport.retrieved_at),
        transport=daily_transport,
        cache="reuse",
        store=daily_store,
    )
    assert daily_transport.calls == 1
    vals1 = dict(zip(res1.canonical_rows["time"].to_list(), res1.canonical_rows["value"].to_list(), strict=True))
    assert vals1[datetime(2026, 12, 30, 0, 0)] == pytest.approx(7.30)

    # 2. Historical-only query [Dec 25..Dec 28] reuses cache with 0 network calls!
    req_hist = ObservationRequest(
        provider_id=PROVIDER_ID,
        stations=("105",),
        products=(ProductId("daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 25)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 28, 23, 59, 59)),
        ),
        known_series=(daily_known,),
        scope=daily_scope,
    )
    res_hist = drive(
        req_hist,
        _DeBwStages(),
        provenance=_provenance(req_hist, requested_at=daily_transport.retrieved_at),
        transport=daily_transport,
        cache="reuse",
        store=daily_store,
    )
    assert daily_transport.calls == 1
    assert res_hist.canonical_rows.height == 4

    # 3. Same-day re-fetch at 17:23Z sees mutated "7,27" on Dec 30 and replaces stale "7,30"
    daily_transport.today_value = "7,27"
    daily_transport.retrieved_at = datetime(2026, 12, 30, 17, 23, 0, tzinfo=UTC)
    res2 = drive(
        req_full,
        _DeBwStages(),
        provenance=_provenance(req_full, requested_at=daily_transport.retrieved_at),
        transport=daily_transport,
        cache="reuse",
        store=daily_store,
    )
    assert daily_transport.calls == 2
    vals2 = dict(zip(res2.canonical_rows["time"].to_list(), res2.canonical_rows["value"].to_list(), strict=True))
    assert vals2[datetime(2026, 12, 30, 0, 0)] == pytest.approx(7.27)

    # 4. Two days later (2027-01-02), Dec 30 passes the 2-day cutoff -> promoted to interval & cached!
    daily_transport.retrieved_at = datetime(2027, 1, 2, 10, 0, 0, tzinfo=UTC)
    res3 = drive(
        req_full,
        _DeBwStages(),
        provenance=_provenance(req_full, requested_at=daily_transport.retrieved_at),
        transport=daily_transport,
        cache="reuse",
        store=daily_store,
    )
    assert daily_transport.calls == 3
    assert res3.canonical_rows.height == 6
    # Now re-querying Dec 25..Dec 30 reuses cache with 0 additional HTTP calls!
    res4 = drive(
        req_full,
        _DeBwStages(),
        provenance=_provenance(req_full, requested_at=daily_transport.retrieved_at),
        transport=daily_transport,
        cache="reuse",
        store=daily_store,
    )
    assert daily_transport.calls == 3
    assert res4.canonical_rows.height == 6

    # --- Part B: Rolling 5-day 15-min snapshot preserves aged-out rows while refreshing active window ---
    sub_store = StoreRoot(tmp_path / "subdaily_store")
    sub_known = source_series("105", "15min_stage")
    sub_scope = SeriesScope(provider_ids=("de_bw",), station_ids=("105",), product_ids=("15min_stage",))

    class _SubdailyTransport:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, request):
            self.calls += 1
            if self.calls == 1:
                body = _subdaily_body(
                    105,
                    [("26.12.2026 00:00", "79,0"), ("27.12.2026 00:00", "80,0")],
                    dimension="cm",
                    parameter="Wasserstand W",
                )
                ret = datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC)
            else:
                # Dec 26 rolled off the 5-day buffer; Dec 27 updated and Dec 31 arrived
                body = _subdaily_body(
                    105,
                    [("27.12.2026 00:00", "81,0"), ("31.12.2026 00:00", "82,0")],
                    dimension="cm",
                    parameter="Wasserstand W",
                )
                ret = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)
            return TransportResponse(
                status_code=200,
                content=body,
                content_type="application/json",
                url=request.url,
                request_parameters=request.params or {},
                retrieved_at=ret,
            )

    sub_transport = _SubdailyTransport()
    req_sub = ObservationRequest(
        provider_id=PROVIDER_ID,
        stations=("105",),
        products=(ProductId("15min_stage"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 26, 0, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 31, 12, 0)),
        ),
        known_series=(sub_known,),
        scope=sub_scope,
    )
    s1 = drive(
        req_sub,
        _DeBwStages(),
        provenance=_provenance(req_sub, requested_at=datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC)),
        transport=sub_transport,
        cache="reuse",
        store=sub_store,
    )
    assert sub_transport.calls == 1
    assert s1.canonical_rows.height == 2  # cm -> m converted: 0.79, 0.80

    # Second call refreshes active rolling buffer AND preserves aged-out Dec 26 row from store!
    s2 = drive(
        req_sub,
        _DeBwStages(),
        provenance=_provenance(req_sub, requested_at=datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)),
        transport=sub_transport,
        cache="reuse",
        store=sub_store,
    )
    assert sub_transport.calls == 2
    s2_vals = dict(zip(s2.canonical_rows["time"].to_list(), s2.canonical_rows["value"].to_list(), strict=True))
    assert s2_vals[datetime(2026, 12, 26, 0, 0)] == pytest.approx(0.79)
    assert s2_vals[datetime(2026, 12, 27, 0, 0)] == pytest.approx(0.81)
    assert s2_vals[datetime(2026, 12, 31, 0, 0)] == pytest.approx(0.82)

    # Third call targeting strictly aged-out Dec 26 window (new response starts Dec 27 -> UNRESOLVED):
    # previously cached Dec 26 row must still be served alongside the unresolved outcome!
    req_aged_out = ObservationRequest(
        provider_id=PROVIDER_ID,
        stations=("105",),
        products=(ProductId("15min_stage"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 26, 0, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 26, 23, 59, 59, 999999)),
        ),
        known_series=(sub_known,),
        scope=sub_scope,
    )
    s3 = drive(
        req_aged_out,
        _DeBwStages(),
        provenance=_provenance(req_aged_out, requested_at=datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)),
        transport=sub_transport,
        cache="reuse",
        store=sub_store,
    )
    assert sub_transport.calls == 3
    s3_vals = dict(zip(s3.canonical_rows["time"].to_list(), s3.canonical_rows["value"].to_list(), strict=True))
    assert s3_vals == {datetime(2026, 12, 26, 0, 0): pytest.approx(0.79)}
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in s3.outcomes)


def test_fetch_15min_duplicate_dst_fallback_timestamps_fail_closed() -> None:
    from rivretrieve._internal.providers.de_bw.config import config as _config
    from rivretrieve._internal.providers.de_bw.config import window_declarations as _window_declarations
    from rivretrieve._internal.providers.de_bw.fetch import DeBwRequestPlanner
    from rivretrieve._internal.providers.de_bw.parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DeBwRequestPlanner()
        parse = staticmethod(_parse)

    payload_bytes = _subdaily_body(
        105,
        [
            ("25.10.2026 01:45", "7,50"),
            ("25.10.2026 02:00", "7,40"),
            ("25.10.2026 02:00", "7,35"),
            ("25.10.2026 02:15", "7,30"),
        ],
    )

    class _DuplicateDstTransport:
        def send(self, request):
            return TransportResponse(
                status_code=200,
                content=payload_bytes,
                content_type="application/json",
                url=request.url,
                request_parameters=request.params or {},
                retrieved_at=datetime(2026, 10, 26, 12, 0, 0, tzinfo=UTC),
            )

    known = source_series("105", "15min_discharge")
    scope = SeriesScope(
        provider_ids=("de_bw",),
        station_ids=("105",),
        product_ids=("15min_discharge",),
    )
    req = ObservationRequest(
        provider_id=PROVIDER_ID,
        stations=("105",),
        products=(ProductId("15min_discharge"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 10, 25, 0, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 10, 25, 23, 59, 59, 999999)),
        ),
        known_series=(known,),
        scope=scope,
    )
    result = drive(
        req,
        _Stages(),
        provenance=_provenance(req, requested_at=datetime(2026, 10, 26, 12, 0, 0, tzinfo=UTC)),
        transport=_DuplicateDstTransport(),
        cache="bypass",
    )
    assert result.canonical_rows.is_empty()
    assert any(o.status is OutcomeStatus.FAILED for o in result.outcomes)
    assert any(i.code == "source.unsupported_structure" for i in result.issues)
