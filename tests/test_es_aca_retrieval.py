"""Source-independent tests for Spain (Catalonia) ACA (``es_aca``) Step 4 retrieval behavior."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    ObservationRequest,
    Payload,
    ProductWindowDeclarations,
    ProviderConfig,
    RequestedWindow,
    SourceCallOrigin,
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
from rivretrieve._internal.observations import ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.es_aca import config as es_aca_config
from rivretrieve._internal.providers.es_aca import fetch as es_aca_fetch
from rivretrieve._internal.providers.es_aca import parse as es_aca_parse
from rivretrieve._internal.providers.es_aca.series import (
    CATALOGUE_SERIES_IDENTITY_EVIDENCE,
    CATALOGUE_VIEWS_EVIDENCE,
    DAILY_NAMESPACE,
    physical_facts,
    response_series,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    OutcomeStatus,
    RequestedSelector,
    RestrictionKind,
    SeriesScope,
    SeriesWindow,
    SourceIdentity,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.store.integrity import inspect_integrity
from rivretrieve._internal.transport import (
    HttpMethod,
    ReplaySafety,
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)
from rivretrieve._internal.window_planning import plan_windows
from tests.test_internal_driver import _provenance


@dataclass(frozen=True)
class _EsAcaStages:
    """Explicit stage bundle exercising es_aca Step 4 modules through driver.drive()."""

    config: ProviderConfig = es_aca_config.config()
    window_declarations: ProductWindowDeclarations = es_aca_config.window_declarations()
    request_planner: es_aca_fetch.EsAcaRequestPlanner = es_aca_fetch.EsAcaRequestPlanner()
    parse = staticmethod(es_aca_parse.parse)
    parse_group = staticmethod(es_aca_parse.parse_group)


class _RecordingTransport:
    """Minimal synchronous in-memory Transport stub for testing SourceRequestPlanner chains."""

    def __init__(self, handler) -> None:
        self._handler = handler
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        result = self._handler(request, len(self.requests))
        if isinstance(result, Exception):
            raise result
        return result


def _json_response(request: TransportRequest, body: object, *, status_code: int = 200) -> TransportResponse:
    raw = json.dumps(body).encode("utf-8")
    return TransportResponse(
        content=raw,
        status_code=status_code,
        retrieved_at=datetime(2026, 12, 22, 18, 0, 0, tzinfo=UTC),
        content_type="application/json",
        url=request.url,
        request_parameters=dict(request.params or {}),
    )


def _need(
    station: str,
    product: str,
    start: datetime,
    end: datetime,
    *,
    known_series: tuple = (),
    scope: SeriesScope | None = None,
) -> ConsumerNeed:
    decls = es_aca_config.window_declarations()
    pid = ProductId(product)
    decl = decls.products[pid]
    fetch_window = _make_fetch_window(
        WindowEndpoint.from_datetime(start),
        WindowEndpoint.from_datetime(end),
    )
    rendered = plan_windows(fetch_window, decl)
    return ConsumerNeed(
        station=station,
        product=pid,
        scope=scope
        or SeriesScope(
            provider_ids=(ProviderId("es_aca"),),
            station_ids=(station,),
            product_ids=(product,),
        ),
        known_series=known_series,
        interval=RequestedInterval(start, end),
        window=SeriesWindow(start=start, end=end),
        fetch_window=fetch_window,
        rendered=rendered,
    )


def test_config_and_window_declarations_contract() -> None:
    cfg = es_aca_config.config()
    assert cfg.zone == ZoneValue("unknown")
    assert set(cfg.products) == {
        ProductId("daily_discharge"),
        ProductId("daily_stage"),
        ProductId("5min_discharge"),
        ProductId("5min_stage"),
    }
    assert cfg.products[ProductId("daily_discharge")].unit is Unit.M3_S
    assert cfg.products[ProductId("daily_stage")].unit is Unit.M
    assert cfg.products[ProductId("daily_discharge")].semantics == Daily(
        DayDefinition("unknown"), DailyLabelTime("00:00")
    )
    assert cfg.products[ProductId("5min_discharge")].semantics == UnknownTemporalSupport()
    assert cfg.products[ProductId("5min_stage")].semantics == UnknownTemporalSupport()

    decls = es_aca_config.window_declarations()
    for pid_str, expected_size in (
        ("daily_discharge", 3650),
        ("daily_stage", 3650),
        ("5min_discharge", 60),
        ("5min_stage", 60),
    ):
        decl = decls.products[ProductId(pid_str)]
        assert decl.granularity == WindowGranularity("capped-span")
        assert decl.size == expected_size
        assert decl.rendering is WindowRenderingVocabulary.DATE
        assert decl.stop_convention is StopConvention.INCLUSIVE
        assert decl.fetch_padding == timedelta(0)


def test_planner_batches_daily_10_stations_joint_q_and_h() -> None:
    planner = es_aca_fetch.EsAcaRequestPlanner()
    cfg = es_aca_config.config()
    stations = [f"EA{i:03d}" for i in range(1, 13)]
    needs = tuple(
        _need(sid, pid, datetime(2020, 1, 1), datetime(2025, 12, 31))
        for sid in stations
        for pid in ("daily_discharge", "daily_stage")
    )
    plan = planner.plan_observations(needs, {}, cfg)

    assert len(plan.requests) == 2
    assert len(plan.requests[0].consumers) == 20
    assert len(plan.requests[1].consumers) == 4
    for req in plan.requests:
        assert req.service_id == "es_aca.socrata"
        assert req.request.method is HttpMethod.GET
        assert req.request.replay_safety is ReplaySafety.SAFE
        assert req.request.url == "https://analisi.transparenciacatalunya.cat/resource/hprm-xuw7.json"
        params = dict(req.request.params or {})
        assert params["$select"] == es_aca_fetch.DAILY_SELECT_COLUMNS
        assert ":id,*" not in params["$select"]
        assert params["$order"] == ":id"
        assert params["$limit"] == "50000"
        assert "Cabal riu" in params["$where"] and "Nivell riu" in params["$where"]
        assert req.pagination is not None
    assert plan.requests[0].pagination == plan.requests[1].pagination


def test_planner_5min_epoch_split_and_single_probe_out_of_range_tails() -> None:
    planner = es_aca_fetch.EsAcaRequestPlanner()
    cfg = es_aca_config.config()

    cross_needs = (
        _need("EA089", "5min_discharge", datetime(2009, 12, 1), datetime(2010, 1, 29, 23, 59, 59, 999999)),
        _need("EA089", "5min_stage", datetime(2009, 12, 1), datetime(2010, 1, 29, 23, 59, 59, 999999)),
    )
    cross_plan = planner.plan_observations(cross_needs, {}, cfg)
    assert len(cross_plan.requests) == 2
    r_mmzz, r_9evs = cross_plan.requests
    assert r_mmzz.request.url.endswith("/mmzz-keb8.json")
    assert r_9evs.request.url.endswith("/9evs-b5nk.json")
    assert len(r_mmzz.consumers) == 2 and len(r_9evs.consumers) == 2
    assert r_mmzz.fetch_window.start == WindowEndpoint(2009, 12, 1, 0, 0, 0, 0)
    assert r_mmzz.fetch_window.end == WindowEndpoint(2009, 12, 31, 23, 59, 59, 999999)
    assert r_9evs.fetch_window.start == WindowEndpoint(2010, 1, 1, 0, 0, 0, 0)
    assert r_9evs.fetch_window.end == WindowEndpoint(2010, 1, 29, 23, 59, 59, 999999)
    assert r_mmzz.fetch_window.end < r_9evs.fetch_window.start

    tail_need = (_need("EA089", "5min_discharge", datetime(2020, 1, 1), datetime(2024, 12, 31, 23, 59, 59, 999999)),)
    tail_plan = planner.plan_observations(tail_need, {}, cfg)
    assert len(tail_plan.requests) == 1
    probe = tail_plan.requests[0]
    assert probe.request.url.endswith("/9evs-b5nk.json")
    assert probe.fetch_window.start == WindowEndpoint(2020, 1, 1, 0, 0, 0, 0)
    assert probe.fetch_window.end == WindowEndpoint(2024, 12, 31, 23, 59, 59, 999999)
    assert probe.pagination is not None

    pre_need = (_need("EA089", "5min_discharge", datetime(1990, 1, 1), datetime(1995, 12, 31, 23, 59, 59, 999999)),)
    pre_plan = planner.plan_observations(pre_need, {}, cfg)
    assert len(pre_plan.requests) == 1
    assert pre_plan.requests[0].request.url.endswith("/mmzz-keb8.json")
    assert pre_plan.requests[0].fetch_window.start == WindowEndpoint(1990, 1, 1, 0, 0, 0, 0)
    assert pre_plan.requests[0].fetch_window.end == WindowEndpoint(1995, 12, 31, 23, 59, 59, 999999)


def test_keyset_pagination_3_pages_unseen_settlement_and_descripcio_continuity(monkeypatch) -> None:
    monkeypatch.setattr(es_aca_fetch, "PAGE_SIZE", 2)
    planner = es_aca_fetch.EsAcaRequestPlanner()
    cfg = es_aca_config.config()

    known_ea004 = response_series(
        station_id="EA004",
        product_id="daily_discharge",
        codi_variable="4140001",
        descripcio_variable="EA004_Cabal riu",
    )
    needs = (
        _need("EA089", "daily_discharge", datetime(2018, 5, 1), datetime(2018, 5, 10)),
        _need("EA004", "daily_discharge", datetime(2018, 5, 1), datetime(2018, 5, 10), known_series=(known_ea004,)),
        _need("EA052", "daily_discharge", datetime(2018, 5, 1), datetime(2018, 5, 10)),
    )

    page1 = [
        {
            ":id": "row-0001",
            "dia": "2018-05-01T00:00:00.000",
            "codi_estacio": "EA089",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4343824",
            "descripcio_variable": "EA089_Cabal riu Tordera",
            "nivell_qualitat": "NQ_REV1",
            "valor": "2.989",
            "unitat_mesura": "m³/s",
        },
        {
            ":id": "row-0002",
            "dia": "2018-05-02T00:00:00.000",
            "codi_estacio": "EA089",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4343824",
            "descripcio_variable": "EA089_Cabal riu Tordera",
            "nivell_qualitat": "NQ_REV1",
            "valor": "3.001",
            "unitat_mesura": "m³/s",
        },
    ]
    page2 = [
        {
            ":id": "row-0003",
            "dia": "2018-05-03T00:00:00.000",
            "codi_estacio": "EA089",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4343824",
            "descripcio_variable": None,
            "nivell_qualitat": "NQ_REV0",
            "valor": "2.800",
            "unitat_mesura": "m³/s",
        },
        {
            ":id": "row-0004",
            "dia": "2018-05-04T00:00:00.000",
            "codi_estacio": "EA089",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4343824",
            "descripcio_variable": "EA089_Cabal riu Tordera",
            "nivell_qualitat": None,
            "valor": "2.700",
            "unitat_mesura": "m³/s",
        },
    ]
    page3 = [
        {
            ":id": "row-0005",
            "dia": "2018-05-05T00:00:00.000",
            "codi_estacio": "EA089",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4343824",
            "descripcio_variable": "EA089_Cabal riu Tordera",
            "nivell_qualitat": "NQ_REV1",
            "valor": "2.600",
            "unitat_mesura": "m³/s",
        },
    ]
    pages = {1: page1, 2: page2, 3: page3}
    transport = _RecordingTransport(lambda req, n: _json_response(req, pages[n]))

    acq = execute_planned_acquisition(planner, needs, cfg, transport)
    assert len(transport.requests) == 3
    w1 = dict(transport.requests[0].params or {})["$where"]
    w2 = dict(transport.requests[1].params or {})["$where"]
    w3 = dict(transport.requests[2].params or {})["$where"]
    assert ":id >" not in w1
    assert w2 == f"({w1}) AND :id > 'row-0002'"
    assert w3 == f"({w1}) AND :id > 'row-0004'"

    ea089_rows = sum(
        ip.parsed.rows.height for ip in acq.interpretations if ip.context.station_products[0][0] == "EA089"
    )
    assert ea089_rows == 5
    ea089_defs = [d for d in acq.series if d.station_id == "EA089"]
    assert len(ea089_defs) == 1
    assert ea089_defs[0].identity.description == "EA089_Cabal riu Tordera"

    ea089_page_outcomes = [o for ip in acq.interpretations for o in ip.parsed.outcomes if o.station_id == "EA089"]
    assert len(ea089_page_outcomes) == 3
    assert all(o.status is OutcomeStatus.SUCCESS for o in ea089_page_outcomes)
    by_station = {o.station_id: o for o in acq.outcomes}
    assert "EA089" not in by_station
    assert by_station["EA004"].status is OutcomeStatus.EMPTY
    assert by_station["EA004"].series_id == known_ea004.series_id
    assert by_station["EA052"].status is OutcomeStatus.NO_MATCH
    assert by_station["EA052"].series_id is None
    inv_by_station = {inv.scope.station_ids[0]: inv for inv in acq.inventories}
    assert inv_by_station["EA052"].completeness is InventoryCompleteness.COMPLETE
    assert inv_by_station["EA052"].members == ()


def test_pagination_sanitizes_on_failure_malformed_page_quoted_id_and_cycle(monkeypatch) -> None:
    monkeypatch.setattr(es_aca_fetch, "PAGE_SIZE", 2)
    planner = es_aca_fetch.EsAcaRequestPlanner()
    cfg = es_aca_config.config()
    needs = (_need("EA089", "daily_discharge", datetime(2018, 5, 1), datetime(2018, 5, 10)),)

    good_page = [
        {
            ":id": "row-0001",
            "dia": "2018-05-01T00:00:00.000",
            "codi_estacio": "EA089",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4343824",
            "descripcio_variable": "EA089_Cabal riu",
            "nivell_qualitat": "NQ_REV1",
            "valor": "2.989",
            "unitat_mesura": "m³/s",
        },
        {
            ":id": "row-0002",
            "dia": "2018-05-02T00:00:00.000",
            "codi_estacio": "EA089",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4343824",
            "descripcio_variable": "EA089_Cabal riu",
            "nivell_qualitat": "NQ_REV1",
            "valor": "3.001",
            "unitat_mesura": "m³/s",
        },
    ]

    def fail_page2(req: TransportRequest, n: int):
        if n == 1:
            return _json_response(req, good_page)
        return TransportFailure(req, TransportFailureReason.HTTP_STATUS, 1, status_code=503)

    acq_fail = execute_planned_acquisition(planner, needs, cfg, _RecordingTransport(fail_page2))
    assert sum(ip.parsed.rows.height for ip in acq_fail.interpretations) == 0
    assert len(acq_fail.failed_requests) == 1

    def bad_json_page2(req: TransportRequest, n: int):
        if n == 1:
            return _json_response(req, good_page)
        return _json_response(req, {"error": "not a list"})

    acq_bad = execute_planned_acquisition(planner, needs, cfg, _RecordingTransport(bad_json_page2))
    assert sum(ip.parsed.rows.height for ip in acq_bad.interpretations) == 0
    assert [o.status for o in acq_bad.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert any(i.code == "source.unsupported_structure" for i in acq_bad.issues)

    quoted_page = [good_page[0], {**good_page[1], ":id": "row-bad'quote"}]
    acq_quoted = execute_planned_acquisition(
        planner, needs, cfg, _RecordingTransport(lambda req, _n: _json_response(req, quoted_page))
    )
    assert sum(ip.parsed.rows.height for ip in acq_quoted.interpretations) == 0
    assert [o.status for o in acq_quoted.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert any(i.code == "source.unsupported_structure" for i in acq_quoted.issues)

    acq_cycle = execute_planned_acquisition(
        planner, needs, cfg, _RecordingTransport(lambda req, _n: _json_response(req, good_page))
    )
    assert sum(ip.parsed.rows.height for ip in acq_cycle.interpretations) == 0
    assert [o.status for o in acq_cycle.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert any(i.code == "source.acquisition_incomplete" for i in acq_cycle.issues)


def test_parse_group_and_parse_direct_contracts() -> None:
    cfg = es_aca_config.config()
    window = _make_fetch_window(
        WindowEndpoint(2018, 10, 28, 0, 0, 0, 0),
        WindowEndpoint(2018, 10, 28, 23, 59, 59, 999999),
    )
    origin = SourceCallOrigin(
        url="https://analisi.transparenciacatalunya.cat/resource/9evs-b5nk.json",
        request_parameters={"$limit": "50000"},
        status_code=200,
        retrieved_at=datetime(2026, 12, 22, 18, 0, 0, tzinfo=UTC),
        content_type="application/json",
        source_path=UnknownOriginFact(),
        query=UnknownOriginFact(),
        attempts=1,
    )
    body = json.dumps(
        [
            {
                ":id": "row-1",
                "dia": "2018-10-28T00:00:00.000",
                "hora": "10:45",
                "codi_estacio": "EA026",
                "tipus_variable": "Nivell riu",
                "codi_variable": "4652809",
                "descripcio_variable": "EA026_Nivell riu_BDX",
                "nivell_qualitat": "NQ_REV1",
                "valor": "0.181",
                "unitat_mesura": "m",
            },
            {
                ":id": "row-2",
                "dia": "2018-10-28T00:00:00.000",
                "hora": "10:45",
                "codi_estacio": "EA026",
                "tipus_variable": "Nivell riu",
                "codi_variable": "4652809",
                "descripcio_variable": "EA026_Nivell riu_BDX",
                "nivell_qualitat": "NQ_REV0",
                "valor": "1.810",
                "unitat_mesura": "m",
            },
        ]
    ).encode("utf-8")

    p_stage = Payload(
        source_coordinates=cfg.products[ProductId("5min_stage")].coordinates,
        station_products=(("EA026", ProductId("5min_stage")),),
        fetch_window=window,
        content=body,
        origin=origin,
        prerequisite_calls=(),
    )
    p_disch = Payload(
        source_coordinates=cfg.products[ProductId("5min_discharge")].coordinates,
        station_products=(("EA026", ProductId("5min_discharge")),),
        fetch_window=window,
        content=body,
        origin=origin,
        prerequisite_calls=(),
    )

    grouped = es_aca_parse.parse_group(
        p_stage,
        {("EA026", ProductId("5min_stage")): p_stage, ("EA026", ProductId("5min_discharge")): p_disch},
        cfg,
    )
    stage_res = grouped[("EA026", ProductId("5min_stage"))]
    disch_res = grouped[("EA026", ProductId("5min_discharge"))]
    assert stage_res.rows.height == 2
    assert stage_res.rows["value"].to_list() == pytest.approx([0.181, 1.810])
    assert stage_res.outcomes[0].status is OutcomeStatus.SUCCESS
    assert disch_res.rows.height == 0
    assert disch_res.outcomes[0].status is OutcomeStatus.NO_MATCH
    assert disch_res.inventories[0].completeness is InventoryCompleteness.COMPLETE

    bad_payload = Payload(
        source_coordinates=cfg.products[ProductId("5min_stage")].coordinates,
        station_products=(("EA026", ProductId("5min_stage")),),
        fetch_window=window,
        content=json.dumps(
            [
                {
                    ":id": "row-x",
                    "dia": "2018-10-28T00:00:00.000",
                    "hora": "10:45",
                    "codi_estacio": "EA999",
                    "tipus_variable": "Nivell riu",
                    "codi_variable": "4652809",
                    "descripcio_variable": "EA999_Nivell",
                    "nivell_qualitat": "NQ_REV1",
                    "valor": "0.5",
                    "unitat_mesura": "m",
                }
            ]
        ).encode("utf-8"),
        origin=origin,
        prerequisite_calls=(),
    )
    failed = es_aca_parse.parse(bad_payload, cfg)
    assert failed.rows.height == 0
    assert failed.outcomes[0].status is OutcomeStatus.FAILED
    assert any(i.code == "source.unsupported_structure" for i in failed.issues)


def test_parse_parallel_codi_variable_ea101_jitter_and_explicit_selector_no_match(monkeypatch) -> None:
    planner = es_aca_fetch.EsAcaRequestPlanner()
    cfg = es_aca_config.config()

    ea101_need = _need("EA101", "5min_stage", datetime(2008, 5, 15, 0, 0), datetime(2008, 5, 15, 23, 59, 59, 999999))
    ea012_explicit = _need(
        "EA012",
        "daily_stage",
        datetime(2018, 5, 1),
        datetime(2018, 5, 2),
        scope=SeriesScope(
            provider_ids=(ProviderId("es_aca"),),
            station_ids=("EA012",),
            product_ids=("daily_stage",),
            restriction=RestrictionKind.EXPLICIT,
            variants=("9999999",),
        ),
    )

    def _handler(req: TransportRequest, _n: int) -> TransportResponse:
        if req.url.endswith("/mmzz-keb8.json"):
            return _json_response(
                req,
                [
                    {
                        ":id": "j-1",
                        "dia": "2008-05-15T00:00:00.000",
                        "hora": "00:01",
                        "codi_estacio": "EA101",
                        "tipus_variable": "Nivell riu",
                        "codi_variable": "4652001",
                        "descripcio_variable": "EA101_Nivell riu_BDX",
                        "nivell_qualitat": "NQ_REV1",
                        "valor": "0.412",
                        "unitat_mesura": "m",
                    },
                    {
                        ":id": "j-2",
                        "dia": "2008-05-15T00:00:00.000",
                        "hora": "00:07",
                        "codi_estacio": "EA101",
                        "tipus_variable": "Nivell riu",
                        "codi_variable": "4652002",
                        "descripcio_variable": "EA101_Nivell escala_BDX",
                        "nivell_qualitat": "NQ_REV1",
                        "valor": "0.105",
                        "unitat_mesura": "m",
                    },
                ],
            )
        return _json_response(req, [])

    monkeypatch.setattr(es_aca_fetch, "PAGE_SIZE", 5)
    acq = execute_planned_acquisition(planner, (ea101_need, ea012_explicit), cfg, _RecordingTransport(_handler))
    ea101_series = [s for s in acq.series if s.station_id == "EA101"]
    assert {s.identity.published_id for s in ea101_series} == {"4652001", "4652002"}
    ea101_times = [
        t
        for ip in acq.interpretations
        if ip.context.station_products[0][0] == "EA101"
        for t in ip.parsed.rows["time"].to_list()
    ]
    assert ea101_times == [datetime(2008, 5, 15, 0, 1), datetime(2008, 5, 15, 0, 7)]

    ea012_outcomes = [o for o in acq.outcomes if o.station_id == "EA012"]
    assert len(ea012_outcomes) == 1
    assert ea012_outcomes[0].status is OutcomeStatus.NO_MATCH
    assert ea012_outcomes[0].requested_selector == RequestedSelector(kind="variant", value="9999999")

    monkeypatch.setattr(es_aca_fetch, "PAGE_SIZE", 1)
    conflict_need = (_need("EA089", "daily_discharge", datetime(2018, 5, 1), datetime(2018, 5, 5)),)
    conflict_pages = {
        1: [
            {
                ":id": "c-1",
                "dia": "2018-05-01T00:00:00.000",
                "codi_estacio": "EA089",
                "tipus_variable": "Cabal riu",
                "codi_variable": "4343824",
                "descripcio_variable": "Desc A",
                "nivell_qualitat": "NQ_REV1",
                "valor": "1.0",
                "unitat_mesura": "m³/s",
            }
        ],
        2: [
            {
                ":id": "c-2",
                "dia": "2018-05-02T00:00:00.000",
                "codi_estacio": "EA089",
                "tipus_variable": "Cabal riu",
                "codi_variable": "4343824",
                "descripcio_variable": "Desc B",
                "nivell_qualitat": "NQ_REV1",
                "valor": "2.0",
                "unitat_mesura": "m³/s",
            }
        ],
    }
    acq_conflict = execute_planned_acquisition(
        planner, conflict_need, cfg, _RecordingTransport(lambda req, n: _json_response(req, conflict_pages[n]))
    )
    assert sum(ip.parsed.rows.height for ip in acq_conflict.interpretations) == 0
    assert [o.status for o in acq_conflict.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert any(i.code == "source.unsupported_structure" for i in acq_conflict.issues)


def test_planner_heterogeneous_daily_batching_avoids_cartesian_product_leakage() -> None:
    planner = es_aca_fetch.EsAcaRequestPlanner()
    cfg = es_aca_config.config()
    needs = (
        _need("EA001", "daily_discharge", datetime(2020, 1, 1), datetime(2020, 1, 5)),
        _need("EA002", "daily_stage", datetime(2020, 1, 1), datetime(2020, 1, 5)),
        _need("EA003", "daily_discharge", datetime(2020, 1, 1), datetime(2020, 1, 5)),
        _need("EA003", "daily_stage", datetime(2020, 1, 1), datetime(2020, 1, 5)),
    )
    plan = planner.plan_observations(needs, {}, cfg)
    assert len(plan.requests) == 3
    by_where = {dict(req.request.params or {})["$where"]: req for req in plan.requests}
    assert any("EA001" in w and "Cabal riu" in w and "Nivell riu" not in w for w in by_where)
    assert any("EA002" in w and "Nivell riu" in w and "Cabal riu" not in w for w in by_where)
    assert any("EA003" in w and "Cabal riu" in w and "Nivell riu" in w for w in by_where)

    combined = (_need("EA089", "5min_discharge", datetime(2019, 12, 1), datetime(2022, 12, 31, 23, 59, 59, 999999)),)
    combined_plan = planner.plan_observations(combined, {}, cfg)
    assert len(combined_plan.requests) == 2
    r_in, r_tail = combined_plan.requests
    assert r_in.fetch_window.start == WindowEndpoint(2019, 12, 1, 0, 0, 0, 0)
    assert r_in.fetch_window.end == WindowEndpoint(2019, 12, 31, 23, 59, 59, 999999)
    assert r_tail.fetch_window.start == WindowEndpoint(2020, 1, 1, 0, 0, 0, 0)
    assert r_tail.fetch_window.end == WindowEndpoint(2022, 12, 31, 23, 59, 59, 999999)
    assert r_in.fetch_window.end < r_tail.fetch_window.start


def test_driver_drive_multipage_cache_reuse_subday_clipping_empty_pages_and_explicit_selector(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(es_aca_fetch, "PAGE_SIZE", 2)
    store = StoreRoot(tmp_path / "store")

    pages_daily = {
        1: [
            {
                ":id": "d-1",
                "dia": "2018-05-01T00:00:00.000",
                "codi_estacio": "EA089",
                "tipus_variable": "Cabal riu",
                "codi_variable": "4343824",
                "descripcio_variable": "EA089_Cabal riu Tordera",
                "nivell_qualitat": "NQ_REV1",
                "valor": "2.500",
                "unitat_mesura": "m³/s",
            },
            {
                ":id": "d-2",
                "dia": "2018-05-02T00:00:00.000",
                "codi_estacio": "EA089",
                "tipus_variable": "Cabal riu",
                "codi_variable": "4343824",
                "descripcio_variable": "EA089_Cabal riu Tordera",
                "nivell_qualitat": "NQ_REV0",
                "valor": "3.100",
                "unitat_mesura": "m³/s",
            },
        ],
        2: [],
    }
    t_daily = _RecordingTransport(lambda req, n: _json_response(req, pages_daily[n]))
    req_daily = ObservationRequest(
        provider_id=ProviderId("es_aca"),
        stations=("EA089",),
        products=(ProductId("daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2018, 5, 1)),
            WindowEndpoint.from_datetime(datetime(2018, 5, 5)),
        ),
    )
    first = drive(
        req_daily, _EsAcaStages(), provenance=_provenance(req_daily), transport=t_daily, cache="reuse", store=store
    )
    assert len(t_daily.requests) == 2
    assert first.canonical_rows["value"].to_list() == pytest.approx([2.5, 3.1])
    assert [o.status for o in first.outcomes] == [OutcomeStatus.SUCCESS]
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in first.inventories)
    assert all(o.status is not OutcomeStatus.NO_MATCH for o in first.outcomes)

    t_offline = _RecordingTransport(lambda req, _n: (_ for _ in ()).throw(AssertionError(f"Unexpected call: {req}")))
    reused = drive(
        req_daily, _EsAcaStages(), provenance=_provenance(req_daily), transport=t_offline, cache="reuse", store=store
    )
    assert len(t_offline.requests) == 0
    assert reused.canonical_rows["value"].to_list() == pytest.approx([2.5, 3.1])
    assert [o.status for o in reused.outcomes] == [OutcomeStatus.SUCCESS]

    monkeypatch.setattr(es_aca_fetch, "PAGE_SIZE", 10)
    t_subday = _RecordingTransport(
        lambda req, _n: _json_response(
            req,
            [
                {
                    ":id": "f-1",
                    "dia": "2018-05-02T00:00:00.000",
                    "hora": "08:00",
                    "codi_estacio": "EA089",
                    "tipus_variable": "Cabal riu",
                    "codi_variable": "4652827",
                    "descripcio_variable": "EA089_Cabal riu_BDX",
                    "nivell_qualitat": "NQ_REV1",
                    "valor": "4.200",
                    "unitat_mesura": "m³/s",
                }
            ],
        )
    )
    req_subday = ObservationRequest(
        provider_id=ProviderId("es_aca"),
        stations=("EA089",),
        products=(ProductId("5min_discharge"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2018, 5, 2, 12, 0)),
            WindowEndpoint.from_datetime(datetime(2018, 5, 2, 13, 0)),
        ),
    )
    subday_res = drive(req_subday, _EsAcaStages(), provenance=_provenance(req_subday), transport=t_subday)
    assert subday_res.canonical_rows.height == 0
    assert [o.status for o in subday_res.outcomes] == [OutcomeStatus.EMPTY]
    assert subday_res.outcomes[0].window.start == datetime(2018, 5, 2, 12, 0)
    assert subday_res.outcomes[0].window.end == datetime(2018, 5, 2, 13, 0)

    t_empty = _RecordingTransport(lambda req, _n: _json_response(req, []))
    req_tail = ObservationRequest(
        provider_id=ProviderId("es_aca"),
        stations=("EA089",),
        products=(ProductId("5min_discharge"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2022, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2023, 12, 31, 23, 59, 59)),
        ),
    )
    tail_res = drive(req_tail, _EsAcaStages(), provenance=_provenance(req_tail), transport=t_empty)
    assert len(t_empty.requests) == 1
    assert [o.status for o in tail_res.outcomes] == [OutcomeStatus.NO_MATCH]
    assert len([inv for inv in tail_res.inventories if all(e.startswith("source-call:") for e in inv.evidence)]) == 1
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in tail_res.inventories)

    t_explicit = _RecordingTransport(lambda req, _n: _json_response(req, [pages_daily[1][0]]))
    req_explicit = ObservationRequest(
        provider_id=ProviderId("es_aca"),
        stations=("EA089",),
        products=(ProductId("daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2018, 5, 1)),
            WindowEndpoint.from_datetime(datetime(2018, 5, 5)),
        ),
        scope=SeriesScope(
            provider_ids=(ProviderId("es_aca"),),
            station_ids=("EA089",),
            product_ids=("daily_discharge",),
            restriction=RestrictionKind.EXPLICIT,
            variants=("9999999",),
        ),
    )
    explicit_res = drive(req_explicit, _EsAcaStages(), provenance=_provenance(req_explicit), transport=t_explicit)
    assert explicit_res.canonical_rows.height == 0
    assert [o.status for o in explicit_res.outcomes] == [OutcomeStatus.NO_MATCH]
    assert explicit_res.outcomes[0].requested_selector == RequestedSelector(kind="variant", value="9999999")
    raw_explicit_invs = [
        inv for inv in explicit_res.inventories if all(e.startswith("source-call:") for e in inv.evidence)
    ]
    assert len(raw_explicit_invs) == 1
    assert raw_explicit_invs[0].scope.restriction is RestrictionKind.ALL
    assert len(raw_explicit_invs[0].members) == 1
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in explicit_res.inventories)


def test_concrete_known_series_and_settlement_exclude_response_origin_placeholders() -> None:
    facts = physical_facts("daily_discharge")
    response_placeholder = SourceSeries(
        series_id=stable_id("es_aca", "EA089", "daily_discharge", DAILY_NAMESPACE, "placeholder"),
        provider_id="es_aca",
        station_id="EA089",
        product_id="daily_discharge",
        identity=SourceIdentity(
            namespace=DAILY_NAMESPACE,
            published_id=None,
            description="ACA daily mean river discharge (Cabal riu) from Socrata view hprm-xuw7",
            origin="response",
            evidence=(CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_IDENTITY_EVIDENCE),
        ),
        variant=None,
        facts=(facts,),
    )
    catalogue_placeholder = response_placeholder.model_copy(
        update={
            "series_id": stable_id("es_aca", "EA089", "daily_discharge", DAILY_NAMESPACE, "catalogue-placeholder"),
            "identity": response_placeholder.identity.model_copy(update={"origin": "catalogue"}),
        }
    )
    concrete = response_series(
        station_id="EA089",
        product_id="daily_discharge",
        codi_variable="4343824",
        descripcio_variable="EA089_Cabal riu Tordera",
    )

    selected = es_aca_parse.concrete_known_series(
        (response_placeholder, catalogue_placeholder, concrete),
        station="EA089",
        product=ProductId("daily_discharge"),
        scope=None,
    )
    assert selected == (concrete,)

    window = SeriesWindow(start=datetime(2018, 5, 1), end=datetime(2018, 5, 5))
    settled_empty, _, outcomes_empty = es_aca_parse.build_consumer_settlement(
        station="EA089",
        product=ProductId("daily_discharge"),
        window=window,
        scope=None,
        observed_series=(),
        known_series=(response_placeholder,),
        acquisition_id="acq-empty",
        calls=("acq-empty",),
        retrieved_at=datetime(2026, 12, 22, 18, 0, 0, tzinfo=UTC),
    )
    assert settled_empty == ()
    assert [o.status for o in outcomes_empty] == [OutcomeStatus.NO_MATCH]
    assert outcomes_empty[0].series_id is None

    settled_obs, _, outcomes_obs = es_aca_parse.build_consumer_settlement(
        station="EA089",
        product=ProductId("daily_discharge"),
        window=window,
        scope=None,
        observed_series=(concrete,),
        known_series=(response_placeholder,),
        acquisition_id="acq-obs",
        calls=("acq-obs",),
        retrieved_at=datetime(2026, 12, 22, 18, 0, 0, tzinfo=UTC),
    )
    assert settled_obs == (concrete,)
    assert [o.status for o in outcomes_obs] == [OutcomeStatus.SUCCESS]
    assert outcomes_obs[0].series_id == concrete.series_id


@pytest.mark.parametrize("selector_kind", ["series_id", "variant"])
@pytest.mark.parametrize("cache_mode", ["bypass", "reuse"])
@pytest.mark.parametrize("receipt_mode", [ReceiptMode.OMIT, ReceiptMode.INCLUDE])
def test_driver_drive_es_aca_single_chunk_empty_explicit_selector(
    tmp_path: Path,
    selector_kind: str,
    cache_mode: str,
    receipt_mode: ReceiptMode,
) -> None:
    concrete = response_series(
        station_id="EA089",
        product_id="daily_discharge",
        codi_variable="4343824",
        descripcio_variable="EA089_Cabal riu Tordera",
    )
    selector_value = concrete.series_id if selector_kind == "series_id" else "4343824"
    scope = SeriesScope(
        provider_ids=(ProviderId("es_aca"),),
        station_ids=("EA089",),
        product_ids=("daily_discharge",),
        restriction=RestrictionKind.EXPLICIT,
        series_ids=(concrete.series_id,) if selector_kind == "series_id" else (),
        variants=("4343824",) if selector_kind == "variant" else (),
    )
    req = ObservationRequest(
        provider_id=ProviderId("es_aca"),
        stations=("EA089",),
        products=(ProductId("daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(1990, 1, 1)),
            WindowEndpoint.from_datetime(datetime(1990, 1, 5)),
        ),
        scope=scope,
    )
    transport = _RecordingTransport(lambda r, _n: _json_response(r, []))
    store = StoreRoot(tmp_path / "store")

    res = drive(
        req,
        _EsAcaStages(),
        provenance=_provenance(req),
        receipts=receipt_mode,
        transport=transport,
        cache=cache_mode,
        store=store,
    )

    assert len(transport.requests) == 1
    assert res.canonical_rows.height == 0
    assert len(res.outcomes) == 1
    assert res.outcomes[0].status is OutcomeStatus.NO_MATCH
    assert res.outcomes[0].requested_selector == RequestedSelector(kind=selector_kind, value=selector_value)
    assert res.supporting_outcomes == ()
    assert [issue.code for issue in res.issues] == ["source.no_match"]
    assert len(res.provenance.calls_made) == 1
    if cache_mode == "reuse":
        sealed = inspect_integrity(store, ProviderId("es_aca"))
        assert len(sealed.store.manifest.outcomes) == 1
        assert sealed.store.manifest.outcomes[0].status is OutcomeStatus.NO_MATCH
        assert sealed.supporting_outcomes == ()


@pytest.mark.parametrize("empty_first", [False, True])
@pytest.mark.parametrize("cache_mode", ["bypass", "reuse"])
@pytest.mark.parametrize("receipt_mode", [ReceiptMode.OMIT, ReceiptMode.INCLUDE])
def test_driver_drive_es_aca_multichunk_partial_empty_explicit_series_id(
    tmp_path: Path,
    empty_first: bool,
    cache_mode: str,
    receipt_mode: ReceiptMode,
) -> None:
    concrete = response_series(
        station_id="EA089",
        product_id="daily_discharge",
        codi_variable="4343824",
        descripcio_variable="EA089_Cabal riu Tordera",
    )
    early_row = {
        ":id": "d-early",
        "dia": "2015-06-01T00:00:00.000",
        "codi_estacio": "EA089",
        "tipus_variable": "Cabal riu",
        "codi_variable": "4343824",
        "descripcio_variable": "EA089_Cabal riu Tordera",
        "nivell_qualitat": "NQ_REV1",
        "valor": "2.400",
        "unitat_mesura": "m³/s",
    }
    late_row = {
        ":id": "d-late",
        "dia": "2024-06-01T00:00:00.000",
        "codi_estacio": "EA089",
        "tipus_variable": "Cabal riu",
        "codi_variable": "4343824",
        "descripcio_variable": "EA089_Cabal riu Tordera",
        "nivell_qualitat": "NQ_REV1",
        "valor": "4.800",
        "unitat_mesura": "m³/s",
    }

    def _handler(request: TransportRequest, _n: int) -> TransportResponse:
        where = str((request.params or {}).get("$where", ""))
        is_first_chunk = "2014-01-01" in where
        if empty_first:
            return _json_response(request, [] if is_first_chunk else [late_row])
        return _json_response(request, [early_row] if is_first_chunk else [])

    scope = SeriesScope(
        provider_ids=(ProviderId("es_aca"),),
        station_ids=("EA089",),
        product_ids=("daily_discharge",),
        restriction=RestrictionKind.EXPLICIT,
        series_ids=(concrete.series_id,),
    )
    req = ObservationRequest(
        provider_id=ProviderId("es_aca"),
        stations=("EA089",),
        products=(ProductId("daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2014, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2025, 12, 31)),
        ),
        scope=scope,
    )
    transport = _RecordingTransport(_handler)
    store = StoreRoot(tmp_path / "store")

    res = drive(
        req,
        _EsAcaStages(),
        provenance=_provenance(req),
        receipts=receipt_mode,
        transport=transport,
        cache=cache_mode,
        store=store,
    )

    expected_value = 4.8 if empty_first else 2.4
    assert len(transport.requests) == 2
    assert res.canonical_rows["value"].to_list() == pytest.approx([expected_value])
    assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS]
    assert res.outcomes[0].series_id == concrete.series_id
    assert res.supporting_outcomes == ()
    assert res.issues == ()

    if cache_mode == "reuse":
        sealed = inspect_integrity(store, ProviderId("es_aca"))
        assert [o.status for o in sealed.store.manifest.outcomes] == [OutcomeStatus.SUCCESS]
        assert sealed.supporting_outcomes == ()
        offline = _RecordingTransport(lambda r, _n: (_ for _ in ()).throw(AssertionError(f"Unexpected call: {r}")))
        warm = drive(
            req,
            _EsAcaStages(),
            provenance=_provenance(req),
            receipts=receipt_mode,
            transport=offline,
            cache="reuse",
            store=store,
        )
        assert len(offline.requests) == 0
        assert warm.canonical_rows["value"].to_list() == pytest.approx([expected_value])
        assert [o.status for o in warm.outcomes] == [OutcomeStatus.SUCCESS]
        assert warm.supporting_outcomes == ()
        assert warm.issues == ()
