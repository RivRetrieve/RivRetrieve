"""Offline unit, planner, policy, and replay tests for Italy (Lombardy) ``it_lombardia`` Socrata retrieval."""

from __future__ import annotations

from datetime import timedelta

import pytest

import rivretrieve as rr
from rivretrieve._internal.engine import (
    StopConvention,
    Unit,
    UnknownTemporalSupport,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.request_policy import (
    AuthTier,
    ConstraintBasis,
    PolicyViolationError,
    QuotaAccountingKind,
    QuotaDimension,
    RequestPolicy,
    ServicePolicyOverride,
)


def test_config_and_window_declarations_cover_all_four_products() -> None:
    from rivretrieve._internal.providers.it_lombardia.config import (
        WINDOW_SIZE_DAYS,
        ItLombardiaArchiveCoordinates,
        ItLombardiaLiveCoordinates,
        config,
        window_declarations,
    )

    cfg = config()
    assert cfg.zone == ZoneValue("+01:00")
    assert cfg.cache is None
    assert set(cfg.products) == {
        ProductId("stage_validated"),
        ProductId("stage_live"),
        ProductId("discharge_validated"),
        ProductId("discharge_live"),
    }

    assert cfg.products[ProductId("stage_validated")].unit is Unit.CM
    assert cfg.products[ProductId("stage_live")].unit is Unit.CM
    assert cfg.products[ProductId("discharge_validated")].unit is Unit.M3_S
    assert cfg.products[ProductId("discharge_live")].unit is Unit.M3_S
    for product_cfg in cfg.products.values():
        assert isinstance(product_cfg.semantics, UnknownTemporalSupport)

    stage_arch = cfg.products[ProductId("stage_validated")].coordinates.value
    assert isinstance(stage_arch, ItLombardiaArchiveCoordinates)
    assert stage_arch.quantity == "stage"
    assert stage_arch.view_pre_2011 == "xubc-puka"
    assert stage_arch.view_2011_2020 == "gsyu-uxt3"
    assert stage_arch.view_from_2021 == "3e8b-w7ay"

    q_arch = cfg.products[ProductId("discharge_validated")].coordinates.value
    assert isinstance(q_arch, ItLombardiaArchiveCoordinates)
    assert q_arch.quantity == "discharge"
    assert q_arch.view_pre_2011 == "3iu8-z7xf"
    assert q_arch.view_2011_2020 == "rdbp-83r6"
    assert q_arch.view_from_2021 == "ujnt-2rtf"

    stage_live = cfg.products[ProductId("stage_live")].coordinates.value
    assert isinstance(stage_live, ItLombardiaLiveCoordinates)
    assert stage_live.quantity == "stage"
    assert stage_live.view_id == "647i-nhxk"

    q_live = cfg.products[ProductId("discharge_live")].coordinates.value
    assert isinstance(q_live, ItLombardiaLiveCoordinates)
    assert q_live.quantity == "discharge"
    assert q_live.view_id == "647i-nhxk"

    decls = window_declarations().products
    assert WINDOW_SIZE_DAYS == 180
    assert set(decls) == set(cfg.products)
    for decl in decls.values():
        assert decl.granularity == WindowGranularity("capped-span")
        assert decl.rendering is WindowRenderingVocabulary.DATE
        assert decl.stop_convention is StopConvention.INCLUSIVE
        assert decl.size == 180
        assert decl.fetch_padding == timedelta(0)


def test_two_tier_service_policy_and_crawl_delay_floor() -> None:
    from rivretrieve._internal.providers.it_lombardia.plugin import PLUGIN, SOCRATA_SERVICE_ID
    from rivretrieve._internal.providers.registration import LiveStages

    assert isinstance(PLUGIN.observations, LiveStages)
    assert SOCRATA_SERVICE_ID == "it_lombardia.socrata"

    anon = rr.policy("it_lombardia", auth_tier=AuthTier.ANONYMOUS)
    assert len(anon.services) == 1
    svc_anon = anon.services[0]
    assert svc_anon.service_id == "it_lombardia.socrata"
    assert svc_anon.host_origins == ("https://www.dati.lombardia.it",)
    assert svc_anon.operations == ("observations", "catalogue_capture")
    assert svc_anon.minimum_interval_seconds == pytest.approx(1.15)
    assert svc_anon.max_in_flight == 1
    assert svc_anon.batch_size == 25
    assert svc_anon.page_size == 50_000
    assert any(
        q.rule_id == "anonymous_ip_pool"
        and q.dimension is QuotaDimension.IP
        and q.accounting is QuotaAccountingKind.UNKNOWN
        and q.basis is ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION
        for q in svc_anon.quotas
    )

    keyed = rr.policy("it_lombardia", auth_tier=AuthTier.KEYED)
    assert len(keyed.services) == 1
    svc_keyed = keyed.services[0]
    assert svc_keyed.minimum_interval_seconds == pytest.approx(1.0)
    assert svc_keyed.max_in_flight == 2
    assert svc_keyed.batch_size == 25
    assert svc_keyed.page_size == 50_000
    assert any(
        q.rule_id == "keyed_app_pool"
        and q.dimension is QuotaDimension.ACCOUNT
        and q.accounting is QuotaAccountingKind.UNKNOWN
        and q.basis is ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION
        for q in svc_keyed.quotas
    )

    # Crawl-delay: 1 hard floor rejects weakening below 1.0 s on both auth tiers.
    for tier in (AuthTier.ANONYMOUS, AuthTier.KEYED):
        with pytest.raises(PolicyViolationError):
            rr.policy(
                "it_lombardia",
                auth_tier=tier,
                policy=RequestPolicy(
                    services={SOCRATA_SERVICE_ID: ServicePolicyOverride(minimum_interval_seconds=0.5)}
                ),
            )


def _make_payload(
    *,
    content: bytes,
    station_products: tuple[tuple[str, ProductId], ...],
    view_id: str,
    is_live: bool,
    sensor_ids: tuple[str, ...],
    start: tuple[int, int, int] = (2024, 1, 1),
    end: tuple[int, int, int] = (2024, 1, 1),
    params: dict[str, str] | None = None,
    acquisition_id: str = "acq-1",
):
    from datetime import UTC, datetime

    from rivretrieve._internal.engine import (
        Payload,
        SourceCallOrigin,
        SourceCoordinates,
        UnknownOriginFact,
        UnknownOriginReason,
        WindowEndpoint,
        _make_fetch_window,
    )
    from rivretrieve._internal.providers.it_lombardia.config import ItLombardiaRequestCoordinates
    from rivretrieve._internal.time_axis import TimeAxis

    fw = _make_fetch_window(
        WindowEndpoint(start[0], start[1], start[2], 0, 0, 0, 0),
        WindowEndpoint(end[0], end[1], end[2], 23, 59, 59, 999999),
    )
    not_applicable = UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE)
    origin = SourceCallOrigin(
        url=f"https://www.dati.lombardia.it/resource/{view_id}.json",
        request_parameters=params or {"$where": "idsensore = '8394'", "$limit": "50000"},
        status_code=200,
        retrieved_at=datetime(2026, 12, 31, 8, 0, 0, tzinfo=UTC),
        content_type="application/json",
        source_path=not_applicable,
        query=not_applicable,
    )
    return Payload(
        acquisition_id=acquisition_id,
        station_products=station_products,
        source_coordinates=SourceCoordinates(
            ItLombardiaRequestCoordinates(view_id=view_id, is_live=is_live, sensor_ids=sensor_ids)  # type: ignore[arg-type]
        ),
        fetch_window=fw,
        acquisition_axis=TimeAxis.NATIVE,
        content=content,
        origin=origin,
        prerequisite_calls=(),
    )


def test_parse_group_partitions_mixed_live_and_settles_unseen_consumers_empty() -> None:
    import json

    from rivretrieve._internal.engine import narrow_payload_for_pair
    from rivretrieve._internal.providers.it_lombardia.config import config
    from rivretrieve._internal.providers.it_lombardia.parse import parse_group
    from rivretrieve._internal.providers.it_lombardia.series import LIVE_OBSERVATION_SCHEMA, source_series
    from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus

    raw = json.dumps(
        [
            {
                ":id": "row-1",
                "idsensore": "8383",
                "data": "2026-12-29T00:00:00.000",
                "valore": "121",
                "stato": "VA",
                "idoperatore": "1",
            },
            {
                ":id": "row-2",
                "idsensore": "8383",
                "data": "2026-12-29T00:10:00.000",
                "valore": "-999",
                "stato": "NA",
                "idoperatore": "1",
            },
        ]
    ).encode("utf-8")

    pairs = (
        ("871", ProductId("stage_live")),
        ("871", ProductId("discharge_live")),
    )
    payload = _make_payload(
        content=raw,
        station_products=pairs,
        view_id="647i-nhxk",
        is_live=True,
        sensor_ids=("8383", "10805"),
        start=(2026, 12, 29),
        end=(2026, 12, 29),
    )
    pair_payloads = {pair: narrow_payload_for_pair(payload, pair[0], pair[1]) for pair in pairs}
    sensor_map = {"871": {"stage": "8383", "discharge": "10805"}}

    parsed = parse_group(payload, pair_payloads, config(), sensor_ids=sensor_map)
    assert set(parsed) == set(pairs)

    stage_res = parsed[("871", ProductId("stage_live"))]
    assert stage_res.rows.height == 1
    assert stage_res.rows["value"].to_list() == [121.0]
    assert stage_res.outcomes[0].status is OutcomeStatus.SUCCESS
    assert stage_res.inventories[0].completeness is InventoryCompleteness.COMPLETE
    ann = stage_res.annotations.observation_tables[LIVE_OBSERVATION_SCHEMA.schema_id]
    assert ann.rows["measured"].to_list() == [True, False]
    assert ann.rows["stato"].to_list() == ["VA", "NA"]

    # Unseen discharge_live consumer settles deterministically as EMPTY with COMPLETE inventory.
    q_res = parsed[("871", ProductId("discharge_live"))]
    assert q_res.rows.is_empty()
    assert q_res.series == (source_series("871", "discharge_live"),)
    assert q_res.outcomes[0].status is OutcomeStatus.EMPTY
    assert q_res.outcomes[0].series_id == source_series("871", "discharge_live").series_id
    assert q_res.inventories[0].completeness is InventoryCompleteness.COMPLETE


def test_parse_all_unmeasured_slots_preserves_annotations_and_fails_closed_on_bad_structure() -> None:
    import json

    from rivretrieve._internal.providers.it_lombardia.config import config
    from rivretrieve._internal.providers.it_lombardia.parse import parse
    from rivretrieve._internal.providers.it_lombardia.series import VALIDATED_OBSERVATION_SCHEMA
    from rivretrieve._internal.source_series import OutcomeStatus

    sensor_map = {"916": {"stage": "8394"}}
    unmeasured_only = json.dumps(
        [
            {
                ":id": "row-1",
                "idsensore": "8394",
                "data": "2024-01-01T00:00:00.000",
                "valore": "0",
                "stato": "160",
            }
        ]
    ).encode("utf-8")
    payload = _make_payload(
        content=unmeasured_only,
        station_products=(("916", ProductId("stage_validated")),),
        view_id="3e8b-w7ay",
        is_live=False,
        sensor_ids=("8394",),
    )
    res = parse(payload, config(), sensor_ids=sensor_map)
    assert res.rows.is_empty()
    assert res.outcomes[0].status is OutcomeStatus.SUCCESS
    ann = res.annotations.observation_tables[VALIDATED_OBSERVATION_SCHEMA.schema_id]
    assert ann.rows["measured"].to_list() == [False]
    assert ann.rows["stato"].to_list() == ["160"]

    # Unexpected idsensore outside requested batch fails closed.
    unexpected_sensor = json.dumps(
        [{"idsensore": "99999", "data": "2024-01-01T00:00:00.000", "valore": "10", "stato": "1"}]
    ).encode("utf-8")
    bad_payload = _make_payload(
        content=unexpected_sensor,
        station_products=(("916", ProductId("stage_validated")),),
        view_id="3e8b-w7ay",
        is_live=False,
        sensor_ids=("8394",),
    )
    failed = parse(bad_payload, config(), sensor_ids=sensor_map)
    assert failed.rows.is_empty()
    assert failed.outcomes[0].status is OutcomeStatus.FAILED
    assert failed.issues[0].code == "source.unsupported_structure"

    # Non-array JSON fails closed.
    non_array = _make_payload(
        content=b'{"error": true}',
        station_products=(("916", ProductId("stage_validated")),),
        view_id="3e8b-w7ay",
        is_live=False,
        sensor_ids=("8394",),
    )
    failed_json = parse(non_array, config(), sensor_ids=sensor_map)
    assert failed_json.outcomes[0].status is OutcomeStatus.FAILED
    assert failed_json.issues[0].code == "source.unsupported_structure"


def _make_need(
    station: str,
    product: str,
    start: tuple[int, int, int],
    end: tuple[int, int, int],
    *,
    window_days: int | None = None,
):
    from datetime import datetime

    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.engine import WindowEndpoint, _make_fetch_window
    from rivretrieve._internal.providers.it_lombardia.config import window_declarations
    from rivretrieve._internal.request_planning import ConsumerNeed
    from rivretrieve._internal.source_series import SeriesScope, SeriesWindow
    from rivretrieve._internal.window_planning import plan_windows

    start_dt = datetime(start[0], start[1], start[2], 0, 0, 0)
    end_dt = datetime(end[0], end[1], end[2], 23, 59, 59, 999999)
    fw = _make_fetch_window(
        WindowEndpoint(start[0], start[1], start[2], 0, 0, 0, 0),
        WindowEndpoint(end[0], end[1], end[2], 23, 59, 59, 999999),
    )
    decl = window_declarations().products[ProductId(product)]
    if window_days is not None:
        from dataclasses import replace

        decl = replace(decl, size=window_days)
    rendered = plan_windows(fw, decl)
    return ConsumerNeed(
        station=station,
        product=ProductId(product),
        scope=SeriesScope(provider_ids=("it_lombardia",), station_ids=(station,), product_ids=(product,)),
        known_series=(),
        interval=RequestedInterval(start=start_dt, end=end_dt),
        window=SeriesWindow(start=start_dt, end=end_dt),
        fetch_window=fw,
        rendered=rendered,
    )


def test_planner_decade_routing_pre_1998_collapse_and_open_ended_post_2021() -> None:
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.it_lombardia.config import config
    from rivretrieve._internal.providers.it_lombardia.fetch import ItLombardiaRequestPlanner, load_sensor_ids

    sensor_ids = load_sensor_ids()
    assert len(sensor_ids) == 80
    planner = ItLombardiaRequestPlanner(sensor_ids=sensor_ids)
    cfg = config()

    # Span across 1995-2026 covers pre-1998 tail collapse + all 3 disjoint stage decade tables.
    need = _make_need("818", "stage_validated", (1995, 1, 1), (2026, 6, 30))
    plan = planner.plan_observations((need,), {}, cfg)

    views = [req.source_coordinates.value.view_id for req in plan.requests]
    assert "xubc-puka" in views
    assert "gsyu-uxt3" in views
    assert "3e8b-w7ay" in views

    # Pre-1998 tail (1995-01-01..1997-12-31, ~6 chunks) collapses into exactly ONE query against xubc-puka.
    pre_1998_reqs = [req for req in plan.requests if req.fetch_window.end.year < 1998]
    assert len(pre_1998_reqs) == 1
    assert pre_1998_reqs[0].source_coordinates.value.view_id == "xubc-puka"
    assert pre_1998_reqs[0].fetch_window.start.year == 1995
    assert (
        pre_1998_reqs[0].fetch_window.end.year,
        pre_1998_reqs[0].fetch_window.end.month,
        pre_1998_reqs[0].fetch_window.end.day,
    ) == (1997, 12, 31)

    # Exact decade boundaries stay strictly disjoint (no overlap across 2010/2011 or 2020/2021).
    for req in plan.requests:
        vid = req.source_coordinates.value.view_id
        if vid == "xubc-puka":
            assert req.fetch_window.end.year <= 2010
        elif vid == "gsyu-uxt3":
            assert req.fetch_window.start.year >= 2011
            assert req.fetch_window.end.year <= 2020
        elif vid == "3e8b-w7ay":
            assert req.fetch_window.start.year >= 2021

    # Post-2021 remains open-ended (2026 included without collapsing).
    assert any(
        req.source_coordinates.value.view_id == "3e8b-w7ay" and req.fetch_window.end.year == 2026
        for req in plan.requests
    )

    # Discharge validated routes across 3iu8-z7xf, rdbp-83r6, ujnt-2rtf in chronological order.
    q_need = _make_need("871", "discharge_validated", (2010, 12, 20), (2021, 1, 10))
    q_plan = planner.plan_observations((q_need,), {}, cfg)
    assert list(dict.fromkeys(req.source_coordinates.value.view_id for req in q_plan.requests)) == [
        "3iu8-z7xf",
        "rdbp-83r6",
        "ujnt-2rtf",
    ]
    # Verify exact SoQL boundary strings on 2010/2011 and 2020/2021 splits.
    assert "data <= '2010-12-31T23:59:59.999'" in (q_plan.requests[0].request.params or {})["$where"]
    assert "data >= '2011-01-01T00:00:00.000'" in (q_plan.requests[1].request.params or {})["$where"]
    assert "data <= '2020-12-31T23:59:59.999'" in (q_plan.requests[-2].request.params or {})["$where"]
    assert "data >= '2021-01-01T00:00:00.000'" in (q_plan.requests[-1].request.params or {})["$where"]

    # Missing discharge sensor on a stage-only station fails fast with FatalContractError.
    stage_only_q = _make_need("1", "discharge_validated", (2024, 1, 1), (2024, 1, 2))
    with pytest.raises(FatalContractError):
        planner.plan_observations((stage_only_q,), {}, cfg)


def test_planner_row_budgeted_batching_and_live_cross_product_sharing() -> None:
    from rivretrieve._internal.providers.it_lombardia.config import config
    from rivretrieve._internal.providers.it_lombardia.fetch import ItLombardiaRequestPlanner, load_sensor_ids
    from rivretrieve._internal.providers.it_lombardia.plugin import SOCRATA_SERVICE_ID
    from rivretrieve._internal.request_planning import _ACTIVE_SERVICE_POLICIES

    sensor_ids = load_sensor_ids()
    planner = ItLombardiaRequestPlanner(sensor_ids=sensor_ids)
    cfg = config()

    # Short 1-day live pull for stage_live + discharge_live on multiple stations packs into ONE 647i-nhxk request!
    live_needs = (
        _make_need("871", "stage_live", (2026, 12, 29), (2026, 12, 29)),
        _make_need("871", "discharge_live", (2026, 12, 29), (2026, 12, 29)),
        _make_need("916", "stage_live", (2026, 12, 29), (2026, 12, 29)),
    )
    live_plan = planner.plan_observations(live_needs, {}, cfg)
    assert len(live_plan.requests) == 1
    req = live_plan.requests[0]
    assert req.service_id == SOCRATA_SERVICE_ID
    assert req.source_coordinates.value.view_id == "647i-nhxk"
    assert req.source_coordinates.value.is_live is True
    params = req.request.params or {}
    assert params["$select"] == ":id,idsensore,data,valore,stato,idoperatore"
    assert params["$order"] == ":id"
    assert params["$limit"] == "50000"
    assert "idoperatore = '1'" in params["$where"]
    assert "idsensore IN ('8383','10805','8394')" in params["$where"]

    # Long 180-day window (>138 days * 288 = 51,840 > 40,000 budget) reverts to 1 sensor per request.
    long_needs = (
        _make_need("916", "stage_validated", (2024, 1, 1), (2024, 6, 28)),
        _make_need("887", "stage_validated", (2024, 1, 1), (2024, 6, 28)),
    )
    long_plan = planner.plan_observations(long_needs, {}, cfg)
    assert len(long_plan.requests) == 2
    assert all(len(r.consumers) == 1 for r in long_plan.requests)
    assert all("idsensore = '" in (r.request.params or {})["$where"] for r in long_plan.requests)
    assert all("idoperatore" not in (r.request.params or {})["$where"] for r in long_plan.requests)

    # Active service policy overrides (batch_size=2, page_size=1000) are honored.
    effective = rr.policy(
        "it_lombardia",
        policy=RequestPolicy(services={SOCRATA_SERVICE_ID: ServicePolicyOverride(batch_size=2, page_size=1000)}),
    ).services[0]
    token = _ACTIVE_SERVICE_POLICIES.set({SOCRATA_SERVICE_ID: effective})
    try:
        capped_plan = planner.plan_observations(live_needs, {}, cfg)
        assert len(capped_plan.requests) == 2
        assert all((r.request.params or {})["$limit"] == "1000" for r in capped_plan.requests)
    finally:
        _ACTIVE_SERVICE_POLICIES.reset(token)


def test_keyset_pagination_replay_cycle_guard_and_conversion() -> None:
    import json

    from rivretrieve._internal.conversion import convert_with_annotations
    from rivretrieve._internal.engine import RequestedWindow, RowsSchema, WindowEndpoint
    from rivretrieve._internal.providers.it_lombardia.config import config
    from rivretrieve._internal.providers.it_lombardia.fetch import ItLombardiaRequestPlanner, load_sensor_ids
    from rivretrieve._internal.providers.it_lombardia.plugin import SOCRATA_SERVICE_ID
    from rivretrieve._internal.providers.it_lombardia.series import VALIDATED_OBSERVATION_SCHEMA
    from rivretrieve._internal.request_planning import execute_planned_acquisition
    from rivretrieve._internal.source_annotations import concat_native_with_annotations
    from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
    from rivretrieve._internal.transport import HttpClient, TransportRequest

    sensor_ids = load_sensor_ids()
    planner = ItLombardiaRequestPlanner(sensor_ids=sensor_ids)
    cfg = config()

    # 1. Single-sensor 2-page :id keyset replay (page_size=2) with convert_with_annotations cm -> m + stato slots.
    page1_rows = [
        {":id": "row-aaa", "idsensore": "8394", "data": "2024-01-01T00:00:00.000", "valore": "-51", "stato": "1"},
        {":id": "row-bbb", "idsensore": "8394", "data": "2024-01-01T00:10:00.000", "valore": "0", "stato": "160"},
    ]
    page2_rows = [
        {":id": "row-ccc", "idsensore": "8394", "data": "2024-01-01T00:20:00.000", "valore": "0", "stato": "7"},
    ]
    seen_requests: list[TransportRequest] = []

    def _replay_sender(request: TransportRequest, timeout: float) -> tuple[bytes, int, str]:
        del timeout
        seen_requests.append(request)
        where = (request.params or {}).get("$where", "")
        body = json.dumps(page2_rows if ":id > 'row-bbb'" in where else page1_rows).encode("utf-8")
        return body, 200, "application/json"

    need_916 = _make_need("916", "stage_validated", (2024, 1, 1), (2024, 1, 1))
    need_887 = _make_need("887", "stage_validated", (2024, 1, 1), (2024, 1, 1))
    small_page_policy = rr.policy(
        "it_lombardia",
        policy=RequestPolicy(services={SOCRATA_SERVICE_ID: ServicePolicyOverride(page_size=2)}),
    ).services[0]
    acq = execute_planned_acquisition(
        planner,
        (need_916,),
        cfg,
        HttpClient(sender=_replay_sender, sleeper=lambda _: None),
        service_policies={SOCRATA_SERVICE_ID: small_page_policy},
        default_service_id=SOCRATA_SERVICE_ID,
    )

    assert len(seen_requests) == 2
    assert ":id > 'row-bbb'" in (seen_requests[1].params or {})["$where"]
    assert not acq.issues

    parsed_916 = [
        interp.parsed
        for interp in acq.interpretations
        if ("916", ProductId("stage_validated")) in interp.context.station_products
    ]
    rows_916, merged_ann = concat_native_with_annotations(
        [(p.rows, p.annotations) for p in parsed_916],
        empty_schema=RowsSchema.polars_schema,
    )
    assert rows_916["value"].to_list() == [-51.0, 0.0]

    # Convert through shared engine convert_with_annotations -> cm to m (-0.51, 0.0) and preserved stato slots.
    req_win = RequestedWindow(
        start=WindowEndpoint(2024, 1, 1, 0, 0, 0, 0),
        end=WindowEndpoint(2024, 1, 1, 23, 59, 59, 999999),
    )
    converted, filtered_ann = convert_with_annotations(
        rows_916,
        merged_ann,
        cfg,
        req_win,
        series=acq.series,
    )
    assert converted.value["value"].to_list() == pytest.approx([-0.51, 0.0])
    assert converted.value["unit"].to_list() == ["m", "m"]
    ann_df = filtered_ann.observation_tables[VALIDATED_OBSERVATION_SCHEMA.schema_id].rows
    assert ann_df["measured"].to_list() == [True, False, True]
    assert ann_df["stato"].to_list() == ["1", "160", "7"]

    # 2. Multi-sensor batched replay (default page_size=50,000): sensor 8394 observed, sensor 8158 unseen -> EMPTY.
    batch_requests: list[TransportRequest] = []

    def _batch_sender(request: TransportRequest, timeout: float) -> tuple[bytes, int, str]:
        del timeout
        batch_requests.append(request)
        return json.dumps(page1_rows + page2_rows).encode("utf-8"), 200, "application/json"

    batch_acq = execute_planned_acquisition(
        planner,
        (need_916, need_887),
        cfg,
        HttpClient(sender=_batch_sender, sleeper=lambda _: None),
        default_service_id=SOCRATA_SERVICE_ID,
    )
    assert len(batch_requests) == 1
    assert "idsensore IN ('8394','8158')" in (batch_requests[0].params or {})["$where"]
    outcomes_887 = [o for o in batch_acq.outcomes if o.station_id == "887"]
    assert len(outcomes_887) == 1
    assert outcomes_887[0].status is OutcomeStatus.EMPTY
    invs_887 = [inv for inv in batch_acq.inventories if inv.scope.station_ids == ("887",)]
    assert len(invs_887) == 1
    assert invs_887[0].completeness is InventoryCompleteness.COMPLETE

    # 3. Repeated :id cursor triggers on_cycle and SANITIZE_AND_UNRESOLVED (no partial rows survive).
    def _cycle_sender(request: TransportRequest, timeout: float) -> tuple[bytes, int, str]:
        del request, timeout
        return json.dumps(page1_rows).encode("utf-8"), 200, "application/json"

    cycle_acq = execute_planned_acquisition(
        planner,
        (need_916,),
        cfg,
        HttpClient(sender=_cycle_sender, sleeper=lambda _: None),
        service_policies={SOCRATA_SERVICE_ID: small_page_policy},
        default_service_id=SOCRATA_SERVICE_ID,
    )

    assert any(issue.code == "source.acquisition_incomplete" for issue in cycle_acq.issues)
    assert all(interp.parsed.rows.is_empty() for interp in cycle_acq.interpretations)
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in cycle_acq.outcomes)


def test_live_empty_retention_bad_cursor_bad_operator_and_http_400_failures() -> None:
    import json

    from rivretrieve._internal.providers.it_lombardia.config import config
    from rivretrieve._internal.providers.it_lombardia.fetch import ItLombardiaRequestPlanner, load_sensor_ids
    from rivretrieve._internal.providers.it_lombardia.plugin import SOCRATA_SERVICE_ID
    from rivretrieve._internal.request_planning import execute_planned_acquisition
    from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
    from rivretrieve._internal.transport import HttpClient, TransportRequest

    planner = ItLombardiaRequestPlanner(sensor_ids=load_sensor_ids())
    cfg = config()
    small_page_policy = rr.policy(
        "it_lombardia",
        policy=RequestPolicy(services={SOCRATA_SERVICE_ID: ServicePolicyOverride(page_size=2)}),
    ).services[0]

    # 1. Pre-retention 647i-nhxk query sends normal request (no hardcoded cutoff) and HTTP 200 [] settles EMPTY.
    def _empty_sender(request: TransportRequest, timeout: float) -> tuple[bytes, int, str]:
        del request, timeout
        return b"[]\n", 200, "application/json"

    old_live = _make_need("871", "stage_live", (2020, 1, 1), (2020, 1, 2))
    empty_acq = execute_planned_acquisition(
        planner,
        (old_live,),
        cfg,
        HttpClient(sender=_empty_sender, sleeper=lambda _: None),
        service_policies={SOCRATA_SERVICE_ID: small_page_policy},
        default_service_id=SOCRATA_SERVICE_ID,
    )
    assert not empty_acq.issues
    assert empty_acq.outcomes[0].status is OutcomeStatus.EMPTY
    assert empty_acq.inventories[0].completeness is InventoryCompleteness.COMPLETE

    # 2. Missing :id on full page stops with SANITIZE_AND_UNRESOLVED (no partial rows).
    bad_cursor_rows = [
        {
            ":id": "row-1",
            "idsensore": "8383",
            "data": "2026-12-29T00:00:00.000",
            "valore": "120",
            "stato": "VA",
            "idoperatore": "1",
        },
        {"idsensore": "8383", "data": "2026-12-29T00:10:00.000", "valore": "121", "stato": "VA", "idoperatore": "1"},
    ]

    def _bad_cursor_sender(request: TransportRequest, timeout: float) -> tuple[bytes, int, str]:
        del request, timeout
        return json.dumps(bad_cursor_rows).encode("utf-8"), 200, "application/json"

    live_need = _make_need("871", "stage_live", (2026, 12, 29), (2026, 12, 29))
    bad_cursor_acq = execute_planned_acquisition(
        planner,
        (live_need,),
        cfg,
        HttpClient(sender=_bad_cursor_sender, sleeper=lambda _: None),
        service_policies={SOCRATA_SERVICE_ID: small_page_policy},
        default_service_id=SOCRATA_SERVICE_ID,
    )
    assert any(i.code == "source.unsupported_structure" for i in bad_cursor_acq.issues)
    assert all(interp.parsed.rows.is_empty() for interp in bad_cursor_acq.interpretations)
    assert any(o.status is OutcomeStatus.FAILED for o in bad_cursor_acq.outcomes)
    assert all(o.status is not OutcomeStatus.UNRESOLVED for o in bad_cursor_acq.outcomes)

    # 3. Unexpected idoperatore='3' fails closed as defense in depth.
    bad_op_rows = [
        {
            ":id": "row-1",
            "idsensore": "8383",
            "data": "2026-12-29T00:00:00.000",
            "valore": "120",
            "stato": "VA",
            "idoperatore": "3",
        },
    ]

    def _bad_op_sender(request: TransportRequest, timeout: float) -> tuple[bytes, int, str]:
        del request, timeout
        return json.dumps(bad_op_rows).encode("utf-8"), 200, "application/json"

    bad_op_acq = execute_planned_acquisition(
        planner,
        (live_need,),
        cfg,
        HttpClient(sender=_bad_op_sender, sleeper=lambda _: None),
        service_policies={SOCRATA_SERVICE_ID: small_page_policy},
        default_service_id=SOCRATA_SERVICE_ID,
    )
    assert any(i.code == "source.unsupported_structure" for i in bad_op_acq.issues)
    assert any(o.status is OutcomeStatus.FAILED for o in bad_op_acq.outcomes)
    assert all(interp.parsed.rows.is_empty() for interp in bad_op_acq.interpretations)

    # 4. Malformed SoQL HTTP 400 fails non-retryably on a single attempt.
    attempts = 0

    def _http_400_sender(request: TransportRequest, timeout: float) -> tuple[bytes, int, str]:
        nonlocal attempts
        del request, timeout
        attempts += 1
        return b'{"message":"Query coordinator error: query.soql.no-such-column"}', 400, "application/json"

    err_acq = execute_planned_acquisition(
        planner,
        (live_need,),
        cfg,
        HttpClient(sender=_http_400_sender, sleeper=lambda _: None),
        service_policies={SOCRATA_SERVICE_ID: small_page_policy},
        default_service_id=SOCRATA_SERVICE_ID,
    )
    assert attempts == 1
    assert len(err_acq.failed_requests) == 1
    assert err_acq.failed_requests[0].failure.status_code == 400

    # 5. Undocumented live stato='XX' fails closed through the pagination pipeline.
    bad_stato_rows = [
        {
            ":id": "row-1",
            "idsensore": "8383",
            "data": "2026-12-29T00:00:00.000",
            "valore": "120",
            "stato": "XX",
            "idoperatore": "1",
        },
    ]

    def _bad_stato_sender(request: TransportRequest, timeout: float) -> tuple[bytes, int, str]:
        del request, timeout
        return json.dumps(bad_stato_rows).encode("utf-8"), 200, "application/json"

    bad_stato_acq = execute_planned_acquisition(
        planner,
        (live_need,),
        cfg,
        HttpClient(sender=_bad_stato_sender, sleeper=lambda _: None),
        service_policies={SOCRATA_SERVICE_ID: small_page_policy},
        default_service_id=SOCRATA_SERVICE_ID,
    )
    assert any(i.code == "source.unsupported_structure" for i in bad_stato_acq.issues)
    assert any(o.status is OutcomeStatus.FAILED for o in bad_stato_acq.outcomes)
    assert all(interp.parsed.rows.is_empty() for interp in bad_stato_acq.interpretations)


def test_batched_multipage_split_midchain_sanitization_and_url_length_cap() -> None:
    import json
    from urllib.parse import urlencode

    from rivretrieve._internal.providers.it_lombardia.config import config
    from rivretrieve._internal.providers.it_lombardia.fetch import (
        MAX_URL_LENGTH,
        ItLombardiaRequestPlanner,
        load_sensor_ids,
    )
    from rivretrieve._internal.providers.it_lombardia.plugin import SOCRATA_SERVICE_ID
    from rivretrieve._internal.request_planning import _ACTIVE_SERVICE_POLICIES, execute_planned_acquisition
    from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
    from rivretrieve._internal.transport import HttpClient, TransportRequest

    cfg = config()
    planner = ItLombardiaRequestPlanner(sensor_ids=load_sensor_ids())

    # 1. Batched 3-station 2-page pagination: station A on page 1, station B ONLY on page 2, station C unseen -> EMPTY.
    # page_size=1100 gives row_budget=880 >= 3 * 288 = 864 so all 3 sensors pack into one batch.
    batch_page_policy = rr.policy(
        "it_lombardia",
        policy=RequestPolicy(services={SOCRATA_SERVICE_ID: ServicePolicyOverride(page_size=1100)}),
    ).services[0]
    page1 = [
        {
            ":id": f"row-p1-{idx:04d}",
            "idsensore": "8394",
            "data": f"2024-01-01T{(idx // 60) % 24:02d}:{idx % 60:02d}:00.000",
            "valore": "-50",
            "stato": "1",
        }
        for idx in range(1100)
    ]
    page2 = [
        {
            ":id": "row-p2-0001",
            "idsensore": "8158",
            "data": "2024-01-01T00:10:00.000",
            "valore": "12",
            "stato": "1",
        }
    ]
    batch_needs = (
        _make_need("916", "stage_validated", (2024, 1, 1), (2024, 1, 1)),  # sensor 8394
        _make_need("887", "stage_validated", (2024, 1, 1), (2024, 1, 1)),  # sensor 8158
        _make_need("818", "stage_validated", (2024, 1, 1), (2024, 1, 1)),  # sensor 8112 (unseen)
    )
    batch_seen: list[TransportRequest] = []

    def _multipage_batch_sender(request: TransportRequest, timeout: float) -> tuple[bytes, int, str]:
        del timeout
        batch_seen.append(request)
        where = (request.params or {}).get("$where", "")
        rows = page2 if ":id > 'row-p1-1099'" in where else page1
        return json.dumps(rows).encode("utf-8"), 200, "application/json"

    acq = execute_planned_acquisition(
        planner,
        batch_needs,
        cfg,
        HttpClient(sender=_multipage_batch_sender, sleeper=lambda _: None),
        service_policies={SOCRATA_SERVICE_ID: batch_page_policy},
        default_service_id=SOCRATA_SERVICE_ID,
    )
    assert len(batch_seen) == 2
    assert not acq.issues
    all_outcomes = [*acq.outcomes, *(o for interp in acq.interpretations for o in interp.parsed.outcomes)]
    status_by_station = {
        o.station_id: [x.status for x in all_outcomes if x.station_id == o.station_id] for o in all_outcomes
    }
    assert status_by_station["916"] == [OutcomeStatus.SUCCESS]
    assert status_by_station["887"] == [OutcomeStatus.SUCCESS]
    assert status_by_station["818"] == [OutcomeStatus.EMPTY]
    assert all(inv.completeness is InventoryCompleteness.COMPLETE for inv in acq.inventories)

    # 2. Mid-chain failure on page 2 after valid page 1 sanitizes page 1's rows (SANITIZE_AND_UNRESOLVED).
    def _midchain_fail_sender(request: TransportRequest, timeout: float) -> tuple[bytes, int, str]:
        del timeout
        where = (request.params or {}).get("$where", "")
        if ":id > 'row-p1-1099'" in where:
            return b"{not-valid-json", 200, "application/json"
        return json.dumps(page1).encode("utf-8"), 200, "application/json"

    fail_acq = execute_planned_acquisition(
        planner,
        batch_needs,
        cfg,
        HttpClient(sender=_midchain_fail_sender, sleeper=lambda _: None),
        service_policies={SOCRATA_SERVICE_ID: batch_page_policy},
        default_service_id=SOCRATA_SERVICE_ID,
    )
    assert any(i.code == "source.unsupported_structure" for i in fail_acq.issues)
    assert all(interp.parsed.rows.is_empty() for interp in fail_acq.interpretations)
    assert {o.station_id for o in fail_acq.outcomes if o.status is OutcomeStatus.FAILED} == {"916", "887", "818"}
    assert all(o.status is not OutcomeStatus.UNRESOLVED for o in fail_acq.outcomes)

    # 3. MAX_URL_LENGTH=2000 splits batches even when batch_size and row budget are huge.
    many_sensors = {f"st{i:03d}": {"stage": f"sensor_{i:06d}"} for i in range(200)}
    big_planner = ItLombardiaRequestPlanner(sensor_ids=many_sensors)
    many_needs = tuple(_make_need(sid, "stage_validated", (2024, 1, 1), (2024, 1, 1)) for sid in many_sensors)
    huge_policy = rr.policy(
        "it_lombardia",
        policy=RequestPolicy(services={SOCRATA_SERVICE_ID: ServicePolicyOverride(batch_size=500, page_size=1_000_000)}),
    ).services[0]
    token = _ACTIVE_SERVICE_POLICIES.set({SOCRATA_SERVICE_ID: huge_policy})
    try:
        url_plan = big_planner.plan_observations(many_needs, {}, cfg)
    finally:
        _ACTIVE_SERVICE_POLICIES.reset(token)

    assert len(url_plan.requests) > 1
    assert sum(len(r.consumers) for r in url_plan.requests) == 200
    for req in url_plan.requests:
        full_url = f"{req.request.url}?{urlencode(req.request.params or {})}"
        assert len(full_url) <= MAX_URL_LENGTH
        base_where = (req.request.params or {})["$where"]
        page2_params = {**(req.request.params or {}), "$where": f"({base_where}) AND :id > 'row-0000-0000~0000'"}
        page2_url = f"{req.request.url}?{urlencode(page2_params)}"
        assert len(page2_url) <= MAX_URL_LENGTH
