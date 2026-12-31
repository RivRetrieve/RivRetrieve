"""Unit tests for Germany (Berlin) Wasserportal Berlin (``de_berlin``) Step 4 config and request planning."""

from __future__ import annotations

from datetime import datetime

import pytest

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    RenderedWindow,
    WindowEndpoint,
    WindowGranularity,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_berlin.config import (
    DeBerlinRoute,
    config,
    station_routing_metadata,
    window_declarations,
)
from rivretrieve._internal.providers.de_berlin.fetch import (
    BASE_URL,
    EW_MAX_SDATUM_SPAN_DAYS,
    DeBerlinRequestPlanner,
    resolve_thema,
    select_sdatum,
)
from rivretrieve._internal.providers.de_berlin.plugin import PLUGIN, SERVICE_ID
from rivretrieve._internal.providers.de_berlin.series import PRODUCT_SPECS
from rivretrieve._internal.request_planning import ConsumerNeed
from rivretrieve._internal.source_series import SeriesScope, SeriesWindow
from rivretrieve._internal.transport import HttpMethod, ReplaySafety


def _fw(start: tuple[int, int, int], end: tuple[int, int, int]):
    s = datetime(*start)
    e = datetime(*end)
    return _make_fetch_window(
        WindowEndpoint(s.year, s.month, s.day, 0, 0, 0, 0),
        WindowEndpoint(e.year, e.month, e.day, 23, 59, 59, 0),
    )


def _need(station: str, product: str, start: tuple[int, int, int], end: tuple[int, int, int]) -> ConsumerNeed:
    fw = _fw(start, end)
    s_dt = datetime(*start)
    e_dt = datetime(*end, 23, 59, 59)
    return ConsumerNeed(
        station=station,
        product=ProductId(product),
        scope=SeriesScope(
            station_ids=(station,),
            product_ids=(product,),
            series_ids=(),
        ),
        known_series=(),
        interval=RequestedInterval(start=s_dt, end=e_dt),
        window=SeriesWindow(start=s_dt, end=e_dt),
        fetch_window=fw,
        rendered=(),
    )


def test_config_and_window_declarations_cover_all_15_products() -> None:
    """All 15 products are configured with unwindowed declarations and exact DeBerlinRoute coordinates."""
    cfg = config()
    decls = window_declarations()
    expected_ids = {ProductId(spec.product_id) for spec in PRODUCT_SPECS}
    assert set(cfg.products) == expected_ids
    assert set(decls.products) == expected_ids
    assert cfg.zone.value == "unknown"
    for pid, decl in decls.products.items():
        assert decl.granularity == WindowGranularity("none")
        route = cfg.products[pid].coordinates.value
        assert isinstance(route, DeBerlinRoute)

    # Invalid stage CSV route (tw must use smode="x") is rejected
    with pytest.raises(FatalContractError, match="Unsupported de_berlin route"):
        DeBerlinRoute(quantity="stage", sreihe="tw", smode="c", statistic="mean")

    # Service policy registration matches SERVICE_ID
    assert {policy.service_id for policy in PLUGIN.service_policies} == {SERVICE_ID}


def test_station_routing_metadata_and_thema_resolution() -> None:
    """Offline station_metadata.parquet maps all 118 stations to operator thema and stage Pegelnullpunkt."""
    meta = station_routing_metadata()
    assert len(meta) == 118

    # Land Berlin ows gauge 5870400 (PNP=28.85)
    assert meta["5870400"].betreiber == "Land Berlin"
    assert meta["5870400"].pegelnullpunkt_m == pytest.approx(28.85)
    assert resolve_thema("5870400", "stage") == "ows"
    assert resolve_thema("5870400", "discharge") == "odf"
    assert resolve_thema("5870400", "temperature") == "owt"

    # Land Berlin owq station 141 (water temp only, PNP=None)
    assert meta["141"].betreiber == "Land Berlin"
    assert meta["141"].pegelnullpunkt_m is None
    assert resolve_thema("141", "temperature") == "owt"

    # WSV gauge 582720 (PNP=28.00) and Land MV gauge 5811000 (PNP=60.00)
    assert meta["582720"].betreiber == "WSV"
    assert meta["582720"].pegelnullpunkt_m == pytest.approx(28.0)
    assert resolve_thema("582720", "stage") == "wws"
    assert resolve_thema("582720", "discharge") == "wdf"

    assert meta["5811000"].betreiber == "Land Mecklenburg-Vorpommern"
    assert meta["5811000"].pegelnullpunkt_m == pytest.approx(60.0)
    assert resolve_thema("5811000", "stage") == "wws"
    assert resolve_thema("5811000", "discharge") == "wdf"

    with pytest.raises(FatalContractError, match="unknown station"):
        resolve_thema("9999999", "stage")

    # WSV and Land MV do not support water temperature (owt)
    with pytest.raises(FatalContractError, match="water temperature"):
        resolve_thema("582720", "temperature")
    with pytest.raises(FatalContractError, match="water temperature"):
        resolve_thema("5811000", "temperature")

    # Cached metadata mapping is immutable
    with pytest.raises(TypeError):
        meta["9999999"] = meta["5870400"]  # type: ignore[index]


def test_select_sdatum_rules_including_1800_day_ew_cap_avoidance() -> None:
    """tw uses start date; mw snaps to day 01; ew omits sdatum when span >= 1800 days to avoid 1825-day cap."""
    assert EW_MAX_SDATUM_SPAN_DAYS == 1800
    assert select_sdatum("tw", _fw((2025, 3, 15), (2026, 12, 31))) == "15.03.2025"
    assert select_sdatum("mw", _fw((2024, 5, 19), (2026, 12, 31))) == "01.05.2024"
    assert select_sdatum("tw", None) is None
    assert select_sdatum("mw", None) is None
    assert select_sdatum("ew", None) is None

    # Bounded ew strictly below 1800 days passes sdatum
    assert select_sdatum("ew", _fw((2025, 10, 25), (2026, 12, 31))) == "25.10.2025"
    # Span == 1799 days passes sdatum; exact boundary span == 1800 days omits sdatum
    assert select_sdatum("ew", _fw((2022, 1, 27), (2026, 12, 31))) == "27.01.2022"
    assert select_sdatum("ew", _fw((2022, 1, 26), (2026, 12, 31))) is None
    assert select_sdatum("ew", _fw((2022, 1, 1), (2026, 12, 31))) is None
    assert select_sdatum("ew", _fw((2020, 1, 1), (2026, 12, 31))) is None


def test_planner_coalesces_multi_column_products_and_separates_operators() -> None:
    """Daily owt min/mean/max coalesce into 1 request; monthly odf min/mean/max coalesce; WSV uses wws/wdf."""
    single_cb = object()
    group_cb = object()
    planner = DeBerlinRequestPlanner(
        interpret_payload=single_cb,  # type: ignore[arg-type]
        interpret_group=group_cb,  # type: ignore[arg-type]
    )
    cfg = config()
    assert planner.plan_lookups((), cfg) == ()

    needs = (
        _need("5870400", "water_temperature_daily_min", (2025, 1, 1), (2025, 12, 31)),
        _need("5870400", "water_temperature_daily_mean", (2025, 3, 1), (2026, 6, 30)),
        _need("5870400", "water_temperature_daily_max", (2025, 2, 1), (2025, 12, 31)),
        _need("5870400", "discharge_monthly_min", (2024, 5, 15), (2026, 12, 31)),
        _need("5870400", "discharge_monthly_max", (2024, 7, 1), (2026, 12, 31)),
        _need("582720", "stage_daily_mean", (2025, 1, 1), (2026, 12, 31)),
        _need("5870400", "stage_15min", (2020, 1, 1), (2026, 12, 31)),
    )
    plan = planner.plan_observations(needs, {}, cfg)
    assert len(plan.requests) == 4

    by_key = {
        (r.request.params["station"], r.request.params["thema"], r.request.params["sreihe"]): r for r in plan.requests
    }

    # 1. Coalesced daily owt (3 consumers -> 1 CSV GET, merged start 2025-01-01, interpret_group attached)
    owt_req = by_key[("5870400", "owt", "tw")]
    assert len(owt_req.consumers) == 3
    assert owt_req.request.url == BASE_URL
    assert owt_req.request.method == HttpMethod.GET
    assert owt_req.request.replay_safety == ReplaySafety.SAFE
    assert owt_req.request.params["smode"] == "c"
    assert owt_req.request.params["sdatum"] == "01.01.2025"
    assert owt_req.service_id == SERVICE_ID
    assert owt_req.interpret_payload is None
    assert owt_req.interpret_group is group_cb
    assert {(t.station_id, str(t.product_id)) for t in owt_req.failure_targets} == {
        ("5870400", "water_temperature_daily_min"),
        ("5870400", "water_temperature_daily_mean"),
        ("5870400", "water_temperature_daily_max"),
    }

    # 2. Coalesced monthly odf (2 consumers -> 1 CSV GET, first-of-month sdatum 01.05.2024)
    odf_mw_req = by_key[("5870400", "odf", "mw")]
    assert len(odf_mw_req.consumers) == 2
    assert odf_mw_req.request.params["smode"] == "c"
    assert odf_mw_req.request.params["sdatum"] == "01.05.2024"
    assert odf_mw_req.interpret_group is group_cb
    assert {(t.station_id, str(t.product_id)) for t in odf_mw_req.failure_targets} == {
        ("5870400", "discharge_monthly_min"),
        ("5870400", "discharge_monthly_max"),
    }

    # 3. WSV daily stage -> thema=wws, smode=x (WaterML XML at 0.01 m, interpret_payload attached)
    wsv_stage_req = by_key[("582720", "wws", "tw")]
    assert len(wsv_stage_req.consumers) == 1
    assert wsv_stage_req.request.params["smode"] == "x"
    assert wsv_stage_req.request.params["sdatum"] == "01.01.2025"
    assert wsv_stage_req.interpret_payload is single_cb
    assert wsv_stage_req.interpret_group is None

    # 4. Long-span ew (2020..2026 >= 1800 days) omits sdatum completely
    ew_req = by_key[("5870400", "ows", "ew")]
    assert ew_req.request.params["smode"] == "c"
    assert "sdatum" not in ew_req.request.params


def test_planner_rejects_unknown_product_and_unexpected_rendered_windows() -> None:
    """Planner fails closed on unsupported products or unexpected engine-rendered windows."""
    planner = DeBerlinRequestPlanner()
    cfg = config()

    bad_product = _need("5870400", "stage_monthly_min", (2025, 1, 1), (2025, 12, 31))
    with pytest.raises(FatalContractError, match="Unsupported de_berlin product"):
        planner.plan_observations((bad_product,), {}, cfg)

    fw = _fw((2025, 1, 1), (2025, 12, 31))
    bad_rendered = ConsumerNeed(
        station="5870400",
        product=ProductId("stage_daily_mean"),
        scope=SeriesScope(station_ids=("5870400",), product_ids=("stage_daily_mean",), series_ids=()),
        known_series=(),
        interval=bad_product.interval,
        window=bad_product.window,
        fetch_window=fw,
        rendered=(RenderedWindow(start="2025-01-01", stop="2025-12-31", bounds=fw),),
    )
    with pytest.raises(FatalContractError, match="unexpected rendered window"):
        planner.plan_observations((bad_rendered,), {}, cfg)
