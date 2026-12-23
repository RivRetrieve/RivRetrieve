"""Unit and assembled driver/store tests for Sweden SMHI (``se_smhi``) Step 4 retrieval."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    StopConvention,
    UnknownOriginFact,
    UnknownOriginReason,
    WindowEndpoint,
    WindowGranularity,
    WindowRenderingVocabulary,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.se_smhi.annotations import SE_SMHI_QUALITY_SCHEMA
from rivretrieve._internal.providers.se_smhi.config import SmhiPeriod
from rivretrieve._internal.providers.se_smhi.series import source_series
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    OutcomeStatus,
    SeriesScope,
    TimeAxis,
)


def _smhi_csv(
    *,
    station_name: str,
    station_id: str,
    param_name: str,
    unit: str,
    col0: str,
    rows: list[tuple[str, str, str]],
    from_note: str = "2020-01-01",
    to_note: str = "2020-01-05",
) -> bytes:
    lines = [
        "\ufeffStationsnamn;StationsId;Stationsnät;Stationens latitud;Stationens longitud",
        f"{station_name};{station_id};SMHIs stationsnät;68.1936;19.9859",
        "",
        "Parameternamn;Enhet",
        f"{param_name};{unit}",
        "",
        f"{col0};{param_name};Kvalitet;;",
    ]
    if not rows:
        lines.append(f";;;;;Tidsperiod (fr.o.m.) = {from_note}")
        lines.append(f";;;;;Tidsperiod (t.o.m.) = {to_note}")
    else:
        for idx, (ts, val, qual) in enumerate(rows):
            if idx == 0:
                lines.append(f"{ts};{val};{qual};;;Tidsperiod (fr.o.m.) = {from_note}")
            elif idx == 1:
                lines.append(f"{ts};{val};{qual};;;Tidsperiod (t.o.m.) = {to_note}")
            else:
                lines.append(f"{ts};{val};{qual};")
        if len(rows) == 1:
            lines.append(f";;;;;Tidsperiod (t.o.m.) = {to_note}")
    lines.append(";;;;;Orsaker till saknade data:")
    lines.append(";;;;;  stationen eller givaren har varit ur funktion.")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _make_payload(
    *,
    station: str,
    product: str,
    period: SmhiPeriod,
    content: bytes,
    start: datetime,
    end: datetime,
    acq_id: str = "acq-1",
    url: str | None = None,
) -> Payload:
    from rivretrieve._internal.providers.se_smhi.config import SeSmhiRouteCoordinates
    from rivretrieve._internal.providers.se_smhi.series import SERIES_SPECS_BY_PRODUCT

    spec = SERIES_SPECS_BY_PRODUCT[product]
    coords = SeSmhiRouteCoordinates(
        product_id=spec.product_id,
        parameter_id=spec.parameter_id,
        period=period,
    )
    resolved_url = (
        url
        or f"https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/{spec.parameter_id}/station/{station}/period/{period}/data.csv"
    )
    return Payload(
        acquisition_id=acq_id,
        station_products=((station, ProductId(product)),),
        source_coordinates=SourceCoordinates(coords),
        fetch_window=_make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end)),
        content=content,
        prerequisite_calls=(),
        origin=SourceCallOrigin(
            url=resolved_url,
            request_parameters={},
            status_code=200,
            retrieved_at=datetime(2026, 12, 21, 18, 0, tzinfo=UTC),
            content_type="text/plain;charset=UTF-8",
            source_path=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            query=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
        ),
        known_series=(source_series(station, product),),
        scope=SeriesScope(provider_ids=("se_smhi",), station_ids=(station,), product_ids=(product,)),
    )


def test_se_smhi_config_and_window_declarations() -> None:
    from rivretrieve._internal.providers.se_smhi.config import (
        SERVICE_ID,
        SeSmhiRouteCoordinates,
        config,
        window_declarations,
    )

    cfg = config()
    decls = window_declarations()
    assert SERVICE_ID == "se_smhi.hydroobs"
    assert set(cfg.products) == {
        ProductId("discharge_daily"),
        ProductId("discharge_15min"),
        ProductId("discharge_monthly"),
        ProductId("water_temperature"),
    }
    for pid, decl in decls.products.items():
        assert decl.granularity == WindowGranularity("none")
        assert decl.rendering is WindowRenderingVocabulary.NONE
        assert decl.stop_convention is StopConvention.INCLUSIVE
        assert decl.fetch_padding == timedelta(0)
        coords = cfg.products[pid].coordinates.value
        assert isinstance(coords, SeSmhiRouteCoordinates)
        assert coords.period == "corrected-archive"


def test_parse_all_four_products_values_timestamps_annotations_and_coverage() -> None:
    from rivretrieve._internal.providers.se_smhi.config import config
    from rivretrieve._internal.providers.se_smhi.parse import parse

    cfg = config()

    # 1. discharge_daily: fixed +02:00, covered_start = min(window.start, first_obs), post-covered_end UNRESOLVED
    daily_csv = _smhi_csv(
        station_name="ABISKO",
        station_id="2357",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("1984-08-17", "0.0", "G"), ("1984-08-18", "12.5", "Y"), ("1984-08-19", "14.0", "O")],
        from_note="1983-12-31",
        to_note="1984-08-18",  # deliberately 1 day behind actual data like real SMHI!
    )
    p_daily = _make_payload(
        station="2357",
        product="discharge_daily",
        period="corrected-archive",
        content=daily_csv,
        start=datetime(1980, 1, 1),
        end=datetime(1984, 8, 25, 23, 59, 59, 999999),
    )
    res_daily = parse(p_daily, cfg)
    assert res_daily.issues == ()
    assert res_daily.rows["time"].to_list() == [
        datetime(1984, 8, 17, 0, 0),
        datetime(1984, 8, 18, 0, 0),
        datetime(1984, 8, 19, 0, 0),
    ]
    assert res_daily.rows["value"].to_list() == pytest.approx([0.0, 12.5, 14.0])
    assert set(res_daily.rows["time_zone"].to_list()) == {"+02:00"}
    ann_daily = res_daily.annotations.observation_tables[SE_SMHI_QUALITY_SCHEMA.schema_id]
    assert ann_daily.rows["quality"].to_list() == ["G", "Y", "O"]

    pos_daily = next(o for o in res_daily.outcomes if o.status is OutcomeStatus.SUCCESS)
    assert pos_daily.coverage == "interval"
    assert pos_daily.window.axis is TimeAxis.NATIVE
    assert pos_daily.window.start == datetime(1980, 1, 1, 0, 0)
    assert pos_daily.window.end == datetime(1984, 8, 19, 23, 59, 59, 999999)
    post_daily = next(o for o in res_daily.outcomes if o.status is OutcomeStatus.UNRESOLVED)
    assert post_daily.window.start == datetime(1984, 8, 20, 0, 0)
    assert post_daily.window.end == datetime(1984, 8, 25, 23, 59, 59, 999999)
    assert res_daily.inventories[0].completeness is InventoryCompleteness.COMPLETE

    # 2. discharge_15min: UTC +00:00, TimeAxis.NATIVE, exact SOURCE_TIMESTAMP upper bound
    q15_csv = _smhi_csv(
        station_name="ÅKESTA KVARN 3",
        station_id="2773",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[("2026-12-20 11:30:00", "3.30", "G"), ("2026-12-20 11:45:00", "3.34", "O")],
    )
    res_q15 = parse(
        _make_payload(
            station="2773",
            product="discharge_15min",
            period="corrected-archive",
            content=q15_csv,
            start=datetime(2026, 12, 20, 0, 0),
            end=datetime(2026, 12, 20, 12, 0),
        ),
        cfg,
    )
    assert res_q15.rows["time"].to_list() == [datetime(2026, 12, 20, 11, 30), datetime(2026, 12, 20, 11, 45)]
    assert set(res_q15.rows["time_zone"].to_list()) == {"+00:00"}
    pos_q15 = next(o for o in res_q15.outcomes if o.status is OutcomeStatus.SUCCESS)
    assert pos_q15.window.axis is TimeAxis.NATIVE
    assert pos_q15.window.start == datetime(2026, 12, 20, 0, 0)
    assert pos_q15.window.end == datetime(2026, 12, 20, 11, 45)
    post_q15 = next(o for o in res_q15.outcomes if o.status is OutcomeStatus.UNRESOLVED)
    assert post_q15.window.start == datetime(2026, 12, 20, 11, 45, 0, 1)

    # 3. discharge_monthly: YYYY-MM -> day 1 00:00, time_zone="unknown", covered_end = end of last month
    mon_csv = _smhi_csv(
        station_name="ABISKO",
        station_id="2357",
        param_name="Vattenföring (Månad)",
        unit="m³/s",
        col0="Månad",
        rows=[("2024-02", "8.2", "G"), ("2024-03", "9.1", "O")],
    )
    res_mon = parse(
        _make_payload(
            station="2357",
            product="discharge_monthly",
            period="corrected-archive",
            content=mon_csv,
            start=datetime(2024, 1, 1),
            end=datetime(2024, 4, 30, 23, 59, 59, 999999),
        ),
        cfg,
    )
    assert res_mon.rows["time"].to_list() == [datetime(2024, 2, 1, 0, 0), datetime(2024, 3, 1, 0, 0)]
    assert set(res_mon.rows["time_zone"].to_list()) == {"unknown"}
    pos_mon = next(o for o in res_mon.outcomes if o.status is OutcomeStatus.SUCCESS)
    assert pos_mon.window.end == datetime(2024, 3, 31, 23, 59, 59, 999999)
    post_mon = next(o for o in res_mon.outcomes if o.status is OutcomeStatus.UNRESOLVED)
    assert post_mon.window.start == datetime(2024, 4, 1, 0, 0)

    # 4. water_temperature: preserves valid negative temperature (-0.1 °C), +02:00
    wt_csv = _smhi_csv(
        station_name="ALBY KRV TEMP",
        station_id="80057",
        param_name="Vattendragstemperatur",
        unit="°C",
        col0="Datum (svensk sommartid)",
        rows=[("1975-01-03", "-0.1", "O"), ("1975-01-04", "0.0", "O")],
    )
    res_wt = parse(
        _make_payload(
            station="80057",
            product="water_temperature",
            period="corrected-archive",
            content=wt_csv,
            start=datetime(1975, 1, 1),
            end=datetime(1975, 1, 4, 23, 59, 59, 999999),
        ),
        cfg,
    )
    assert res_wt.rows["value"].to_list() == pytest.approx([-0.1, 0.0])
    assert set(res_wt.rows["time_zone"].to_list()) == {"+02:00"}


def test_parse_archive_edge_cases_prerecord_empty_postrecord_unresolved_header_only_and_malformed() -> None:
    from rivretrieve._internal.providers.se_smhi.config import config
    from rivretrieve._internal.providers.se_smhi.parse import parse

    cfg = config()
    daily_csv = _smhi_csv(
        station_name="ABISKO",
        station_id="2357",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("1984-08-17", "10.0", "G"), ("1984-08-19", "12.0", "G")],
    )

    # Pre-record query (1960..1970 < first_obs 1984-08-17): EMPTY + coverage="interval" + COMPLETE
    res_pre = parse(
        _make_payload(
            station="2357",
            product="discharge_daily",
            period="corrected-archive",
            content=daily_csv,
            start=datetime(1960, 1, 1),
            end=datetime(1970, 12, 31, 23, 59, 59, 999999),
        ),
        cfg,
    )
    assert res_pre.rows.is_empty()
    assert len(res_pre.outcomes) == 1
    assert res_pre.outcomes[0].status is OutcomeStatus.EMPTY
    assert res_pre.outcomes[0].coverage == "interval"
    assert res_pre.inventories[0].completeness is InventoryCompleteness.COMPLETE

    # Interior-gap query (1984-08-18 omitted between 17 and 19): EMPTY + coverage="interval" + COMPLETE
    res_gap = parse(
        _make_payload(
            station="2357",
            product="discharge_daily",
            period="corrected-archive",
            content=daily_csv,
            start=datetime(1984, 8, 18, 0, 0),
            end=datetime(1984, 8, 18, 23, 59, 59, 999999),
        ),
        cfg,
    )
    assert res_gap.rows.is_empty()
    assert len(res_gap.outcomes) == 1
    assert res_gap.outcomes[0].status is OutcomeStatus.EMPTY
    assert res_gap.outcomes[0].coverage == "interval"

    # Post-record query (2020..2026 > covered_end 1984-08-19): UNRESOLVED only (no unadmitted interval)
    res_post = parse(
        _make_payload(
            station="2357",
            product="discharge_daily",
            period="corrected-archive",
            content=daily_csv,
            start=datetime(2020, 1, 1),
            end=datetime(2026, 12, 21),
        ),
        cfg,
    )
    assert res_post.rows.is_empty()
    assert len(res_post.outcomes) == 1
    assert res_post.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert res_post.outcomes[0].window.start == datetime(2020, 1, 1)
    assert res_post.outcomes[0].window.end == datetime(2026, 12, 21)

    # Header-only 0-row archive CSV (like p2/90038): UNRESOLVED + INCOMPLETE (never EMPTY)
    empty_csv = _smhi_csv(
        station_name="Hörnefors VM",
        station_id="90038",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[],
    )
    res_hdr = parse(
        _make_payload(
            station="90038",
            product="discharge_15min",
            period="corrected-archive",
            content=empty_csv,
            start=datetime(2012, 1, 1),
            end=datetime(2012, 1, 5),
        ),
        cfg,
    )
    assert res_hdr.rows.is_empty()
    assert [o.status for o in res_hdr.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert res_hdr.inventories[0].completeness is InventoryCompleteness.INCOMPLETE

    # Malformed / preamble mismatch / invalid quality / blank value / duplicate timestamp -> FAILED + source.unsupported_structure
    bad_payloads = [
        b"",
        b"\xff\xfe",
        _smhi_csv(
            station_name="WRONG",
            station_id="9999",
            param_name="Vattenföring (Dygn)",
            unit="m³/s",
            col0="Datum (svensk sommartid)",
            rows=[("2020-01-01", "1.0", "G")],
        ),
        _smhi_csv(
            station_name="ABISKO",
            station_id="2357",
            param_name="Vattenföring (Dygn)",
            unit="cm",
            col0="Datum (svensk sommartid)",
            rows=[("2020-01-01", "1.0", "G")],
        ),
        _smhi_csv(
            station_name="ABISKO",
            station_id="2357",
            param_name="Vattenföring (Dygn)",
            unit="m³/s",
            col0="Datum (svensk sommartid)",
            rows=[("2020-01-01", "", "G")],
        ),
        _smhi_csv(
            station_name="ABISKO",
            station_id="2357",
            param_name="Vattenföring (Dygn)",
            unit="m³/s",
            col0="Datum (svensk sommartid)",
            rows=[("2020-01-01", "1.0", "R")],
        ),
        _smhi_csv(
            station_name="ABISKO",
            station_id="2357",
            param_name="Vattenföring (Dygn)",
            unit="m³/s",
            col0="Datum (svensk sommartid)",
            rows=[("2020-01-01", "1.0", "G"), ("2020-01-01", "2.0", "G")],
        ),
    ]
    for bad in bad_payloads:
        res_bad = parse(
            _make_payload(
                station="2357",
                product="discharge_daily",
                period="corrected-archive",
                content=bad,
                start=datetime(2020, 1, 1),
                end=datetime(2020, 1, 2),
            ),
            cfg,
        )
        assert res_bad.rows.is_empty()
        assert [o.status for o in res_bad.outcomes] == [OutcomeStatus.FAILED]
        assert any(i.code == "source.unsupported_structure" for i in res_bad.issues)


def test_parse_handles_varying_trailing_columns_and_rejects_truncated_rows() -> None:
    from rivretrieve._internal.providers.se_smhi.config import config
    from rivretrieve._internal.providers.se_smhi.parse import parse

    cfg = config()
    preamble = "\n".join(
        [
            "\ufeffStationsnamn;StationsId;Stationsnät;Stationens latitud;Stationens longitud",
            "BARLINGBO;10434;SMHIs stationsnät;57.5608;18.4631",
            "",
            "Parameternamn;Enhet",
            "Vattenföring (Dygn);m³/s",
            "",
            "Datum (svensk sommartid);Vattenföring (Dygn);Kvalitet;;",
        ]
    )

    mixed_width_csv = (
        preamble
        + "\n"
        + "\n".join(
            [
                "2025-11-01;1.25;G;;;Tidsperiod (fr.o.m.) = 2025-11-01",
                "2025-11-02;1.50;Y;;;;extra-trailing-column",
                "2025-11-03;1.75;O",
                ";;;;;Orsaker till saknade data:",
            ]
        )
        + "\n"
    ).encode("utf-8")
    res_mixed = parse(
        _make_payload(
            station="10434",
            product="discharge_daily",
            period="corrected-archive",
            content=mixed_width_csv,
            start=datetime(2025, 11, 1),
            end=datetime(2025, 11, 3, 23, 59, 59, 999999),
        ),
        cfg,
    )
    assert res_mixed.issues == ()
    assert res_mixed.rows["time"].to_list() == [
        datetime(2025, 11, 1, 0, 0),
        datetime(2025, 11, 2, 0, 0),
        datetime(2025, 11, 3, 0, 0),
    ]
    assert res_mixed.rows["value"].to_list() == pytest.approx([1.25, 1.50, 1.75])
    ann = res_mixed.annotations.observation_tables[SE_SMHI_QUALITY_SCHEMA.schema_id]
    assert ann.rows["quality"].to_list() == ["G", "Y", "O"]

    for truncated_body in (
        "2025-11-01;1.25\n",
        "2025-11-01;1.25;G;;;Tidsperiod (fr.o.m.) = 2025-11-01\n2025-11-02;1.50\n",
    ):
        res_trunc = parse(
            _make_payload(
                station="10434",
                product="discharge_daily",
                period="corrected-archive",
                content=(preamble + "\n" + truncated_body).encode("utf-8"),
                start=datetime(2025, 11, 1),
                end=datetime(2025, 11, 3, 23, 59, 59, 999999),
            ),
            cfg,
        )
        assert res_trunc.rows.is_empty()
        assert [o.status for o in res_trunc.outcomes] == [OutcomeStatus.FAILED]
        assert any(i.code == "source.unsupported_structure" for i in res_trunc.issues)


class _ScriptedSmhiTransport:
    """Deterministic fake Transport mapping SMHI URLs to scripted bytes/status responses."""

    def __init__(self, responses: dict[str, tuple[int, bytes]]) -> None:
        self.responses = dict(responses)
        self.requested_urls: list[str] = []

    def send(self, request):
        from rivretrieve._internal.transport import (
            TransportFailure,
            TransportFailureCategory,
            TransportFailureReason,
            TransportResponse,
        )

        self.requested_urls.append(request.url)
        status, body = self.responses[request.url]
        now = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
        resp = TransportResponse(
            status_code=status,
            content=body,
            url=request.url,
            request_parameters={},
            content_type="text/plain;charset=UTF-8" if status == 200 else "text/html;charset=UTF-8",
            retrieved_at=now,
        )
        if status == 200:
            return resp
        reason = TransportFailureReason.HTTP_STATUS
        category = TransportFailureCategory.HTTP_STATUS
        raise TransportFailure(
            request,
            reason,
            attempts=1,
            status_code=status,
            category=category,
            response=resp,
        )


def _stages(now_utc: datetime):
    from dataclasses import dataclass

    from rivretrieve._internal.engine import ProductWindowDeclarations, ProviderConfig
    from rivretrieve._internal.providers.se_smhi.config import config as load_config
    from rivretrieve._internal.providers.se_smhi.config import window_declarations as load_decls
    from rivretrieve._internal.providers.se_smhi.fetch import SeSmhiRequestPlanner
    from rivretrieve._internal.providers.se_smhi.parse import parse as parse_smhi

    @dataclass(frozen=True)
    class _SeSmhiStages:
        config: ProviderConfig = load_config()
        window_declarations: ProductWindowDeclarations = load_decls()
        request_planner: SeSmhiRequestPlanner = SeSmhiRequestPlanner(now_fn=lambda: now_utc)
        parse = staticmethod(parse_smhi)

    return _SeSmhiStages()


def test_planner_adaptive_period_selection_and_native_axis() -> None:
    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.providers.se_smhi.config import SERVICE_ID, SeSmhiRouteCoordinates, config
    from rivretrieve._internal.providers.se_smhi.fetch import SeSmhiRequestPlanner
    from rivretrieve._internal.request_planning import ConsumerNeed
    from rivretrieve._internal.source_series import SeriesWindow

    now = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
    planner = SeSmhiRequestPlanner(now_fn=lambda: now)
    cfg = config()

    def _need(station: str, prod: str, start: datetime, end: datetime) -> ConsumerNeed:
        return ConsumerNeed(
            station=station,
            product=ProductId(prod),
            scope=SeriesScope(provider_ids=("se_smhi",), station_ids=(station,), product_ids=(prod,)),
            known_series=(source_series(station, prod),),
            interval=RequestedInterval(start, end),
            window=SeriesWindow(start=start, end=end),
            fetch_window=_make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end)),
            rendered=(),
        )

    # Historical query (end = 2020-12-31 << now - 3d): 1 GET per product (corrected-archive only)
    hist_plan = planner.plan_observations(
        (
            _need("2357", "discharge_daily", datetime(2020, 1, 1), datetime(2020, 12, 31)),
            _need("2773", "discharge_15min", datetime(2020, 1, 1), datetime(2020, 12, 31)),
            _need("2357", "discharge_monthly", datetime(2020, 1, 1), datetime(2020, 12, 31)),
            _need("80057", "water_temperature", datetime(1975, 1, 1), datetime(1975, 12, 31)),
        ),
        {},
        cfg,
    )
    assert len(hist_plan.requests) == 4
    for req in hist_plan.requests:
        coords = req.source_coordinates.value
        assert isinstance(coords, SeSmhiRouteCoordinates)
        assert coords.period == "corrected-archive"
        assert req.acquisition_axis is TimeAxis.NATIVE
        assert req.service_id == SERVICE_ID
        assert req.request.headers is not None
        assert req.request.headers["Accept"] == "text/plain,*/*"

    # Recent query (end = 2026-12-21 >= now - 3d): p1 gets 2 GETs, p2 gets 3 GETs, p10/p4 still get 1 GET
    recent_plan = planner.plan_observations(
        (
            _need("2357", "discharge_daily", datetime(2026, 12, 1), datetime(2026, 12, 21, 23, 59, 59)),
            _need("2773", "discharge_15min", datetime(2026, 12, 1), datetime(2026, 12, 21, 18, 0)),
            _need("2357", "discharge_monthly", datetime(2026, 1, 1), datetime(2026, 12, 21)),
            _need("80057", "water_temperature", datetime(2026, 1, 1), datetime(2026, 12, 21)),
        ),
        {},
        cfg,
    )
    periods_by_prod: dict[str, list[str]] = {}
    for req in recent_plan.requests:
        coords = req.source_coordinates.value
        assert isinstance(coords, SeSmhiRouteCoordinates)
        assert req.acquisition_axis is TimeAxis.NATIVE
        periods_by_prod.setdefault(coords.product_id, []).append(coords.period)
    assert periods_by_prod == {
        "discharge_daily": ["corrected-archive", "latest-day"],
        "discharge_15min": ["corrected-archive", "latest-day", "latest-hour"],
        "discharge_monthly": ["corrected-archive"],
        "water_temperature": ["corrected-archive"],
    }


def test_driver_p2_three_period_dedup_archive_precedence_and_no_inventory_shadowing(tmp_path) -> None:
    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.store import StoreRoot
    from tests.test_internal_driver import _provenance

    now = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
    base = "https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/2/station/2773/period"
    ca_csv = _smhi_csv(
        station_name="ÅKESTA KVARN 3",
        station_id="2773",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[
            ("2026-12-20 11:15:00", "3.10", "G"),
            ("2026-12-20 11:30:00", "3.20", "G"),
            ("2026-12-20 11:45:00", "3.30", "O"),
        ],
    )
    ld_csv = _smhi_csv(
        station_name="ÅKESTA KVARN 3",
        station_id="2773",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[
            ("2026-12-20 11:30:00", "9.99", "O"),  # conflicts with archive -> archive 3.20/G MUST win
            ("2026-12-20 11:45:00", "3.30", "O"),
            ("2026-12-20 12:00:00", "3.40", "O"),
            ("2026-12-20 12:15:00", "3.50", "O"),
        ],
    )
    lh_csv = _smhi_csv(
        station_name="ÅKESTA KVARN 3",
        station_id="2773",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[
            ("2026-12-20 12:15:00", "8.88", "O"),  # conflicts with latest-day -> latest-day 3.50 MUST win
            ("2026-12-20 12:30:00", "3.60", "O"),
        ],
    )
    transport = _ScriptedSmhiTransport(
        {
            f"{base}/corrected-archive/data.csv": (200, ca_csv),
            f"{base}/latest-day/data.csv": (200, ld_csv),
            f"{base}/latest-hour/data.csv": (200, lh_csv),
        }
    )
    store = StoreRoot(tmp_path / "p2_store")
    known = source_series("2773", "discharge_15min")
    scope = SeriesScope(provider_ids=("se_smhi",), station_ids=("2773",), product_ids=("discharge_15min",))
    req = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2773",),
        products=(ProductId("discharge_15min"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 20, 11, 15)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 20, 13, 0)),
        ),
        known_series=(known,),
        scope=scope,
    )
    res = drive(req, _stages(now), provenance=_provenance(req), transport=transport, cache="reuse", store=store)
    assert res.issues == ()
    assert len(transport.requested_urls) == 3
    assert res.canonical_rows["time"].to_list() == [
        datetime(2026, 12, 20, 11, 15),
        datetime(2026, 12, 20, 11, 30),
        datetime(2026, 12, 20, 11, 45),
        datetime(2026, 12, 20, 12, 0),
        datetime(2026, 12, 20, 12, 15),
        datetime(2026, 12, 20, 12, 30),
    ]
    assert res.canonical_rows["value"].to_list() == pytest.approx([3.10, 3.20, 3.30, 3.40, 3.50, 3.60])
    ann = res.annotations.observation_tables[SE_SMHI_QUALITY_SCHEMA.schema_id]
    assert ann.rows.sort("time")["quality"].to_list() == ["G", "G", "O", "O", "O", "O"]

    # Historical sub-window inside corrected-archive [11:15..11:45] must hit cache="reuse" offline (0 new calls)!
    req_hist = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2773",),
        products=(ProductId("discharge_15min"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 20, 11, 15)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 20, 11, 45)),
        ),
        known_series=(known,),
        scope=scope,
    )
    reused = drive(
        req_hist, _stages(now), provenance=_provenance(req_hist), transport=transport, cache="reuse", store=store
    )
    assert len(transport.requested_urls) == 3
    assert reused.canonical_rows["value"].to_list() == pytest.approx([3.10, 3.20, 3.30])


def test_driver_p1_daily_100pct_overlap_and_newer_calendar_day_rolling(tmp_path) -> None:
    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.store import StoreRoot
    from tests.test_internal_driver import _provenance

    now = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
    base = "https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1/station/1069/period"
    ca_csv = _smhi_csv(
        station_name="MÖCKELN",
        station_id="1069",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2026-12-19", "10.0", "G"), ("2026-12-20", "11.0", "O")],
    )

    # Subcase A: 100% overlap (latest-day only has 2026-12-20 -> 0 surviving rolling rows, no FatalContractError)
    ld_same = _smhi_csv(
        station_name="MÖCKELN",
        station_id="1069",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2026-12-20", "11.0", "O")],
    )
    req_a = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("1069",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 19)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21)),
        ),
        known_series=(source_series("1069", "discharge_daily"),),
    )
    res_a = drive(
        req_a,
        _stages(now),
        provenance=_provenance(req_a),
        transport=_ScriptedSmhiTransport(
            {f"{base}/corrected-archive/data.csv": (200, ca_csv), f"{base}/latest-day/data.csv": (200, ld_same)}
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "p1_same"),
    )
    assert res_a.canonical_rows["time"].to_list() == [datetime(2026, 12, 19), datetime(2026, 12, 20)]
    assert res_a.canonical_rows["value"].to_list() == pytest.approx([10.0, 11.0])

    # Subcase B: latest-day adds 2026-12-21 while window ends 2026-12-22 -> 2026-12-21 survives calendar-day UNRESOLVED!
    ld_newer = _smhi_csv(
        station_name="MÖCKELN",
        station_id="1069",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2026-12-20", "99.0", "O"), ("2026-12-21", "12.5", "O")],
    )
    req_b = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("1069",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 19)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 22)),
        ),
        known_series=(source_series("1069", "discharge_daily"),),
    )
    res_b = drive(
        req_b,
        _stages(now),
        provenance=_provenance(req_b),
        transport=_ScriptedSmhiTransport(
            {f"{base}/corrected-archive/data.csv": (200, ca_csv), f"{base}/latest-day/data.csv": (200, ld_newer)}
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "p1_newer"),
    )
    assert res_b.canonical_rows["time"].to_list() == [
        datetime(2026, 12, 19),
        datetime(2026, 12, 20),
        datetime(2026, 12, 21),
    ]
    assert res_b.canonical_rows["value"].to_list() == pytest.approx([10.0, 11.0, 12.5])
    unresolved = [o for o in res_b.outcomes if o.status is OutcomeStatus.UNRESOLVED]
    assert len(unresolved) == 1
    assert unresolved[0].window.start == datetime(2026, 12, 22, 0, 0)


def test_driver_cache_reuse_requested_start_prerecord_empty_and_refresh_revision(tmp_path) -> None:
    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.store import StoreRoot
    from tests.test_internal_driver import _provenance

    now = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
    url = "https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1/station/2357/period/corrected-archive/data.csv"
    v1_csv = _smhi_csv(
        station_name="ABISKO",
        station_id="2357",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("1984-08-17", "10.0", "G"), ("1984-08-18", "12.0", "O")],
    )
    v2_csv = _smhi_csv(
        station_name="ABISKO",
        station_id="2357",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("1984-08-17", "10.0", "G"), ("1984-08-18", "12.5", "G"), ("1984-08-19", "14.0", "O")],
    )
    transport = _ScriptedSmhiTransport({url: (200, v1_csv)})
    store = StoreRoot(tmp_path / "reuse_store")
    known = source_series("2357", "discharge_daily")
    scope = SeriesScope(provider_ids=("se_smhi",), station_ids=("2357",), product_ids=("discharge_daily",))

    # 1. Request starting before first_obs (1980-01-01..1984-08-18) -> 1 GET on first call, 0 GETs on second!
    req_wide = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2357",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(1980, 1, 1)),
            WindowEndpoint.from_datetime(datetime(1984, 8, 18)),
        ),
        known_series=(known,),
        scope=scope,
    )
    r1 = drive(
        req_wide, _stages(now), provenance=_provenance(req_wide), transport=transport, cache="reuse", store=store
    )
    assert len(transport.requested_urls) == 1
    assert r1.canonical_rows["value"].to_list() == pytest.approx([10.0, 12.0])

    r2 = drive(
        req_wide, _stages(now), provenance=_provenance(req_wide), transport=transport, cache="reuse", store=store
    )
    assert len(transport.requested_urls) == 1
    assert r2.canonical_rows["value"].to_list() == pytest.approx([10.0, 12.0])

    # 2. Pre-record sub-window (1980..1982) also hits cache offline (0 new calls, EMPTY)!
    req_pre = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2357",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(1980, 1, 1)),
            WindowEndpoint.from_datetime(datetime(1982, 12, 31)),
        ),
        known_series=(known,),
        scope=scope,
    )
    r_pre = drive(
        req_pre, _stages(now), provenance=_provenance(req_pre), transport=transport, cache="reuse", store=store
    )
    assert len(transport.requested_urls) == 1
    assert r_pre.canonical_rows.is_empty()

    # 3. Extending to 1984-08-19 triggers re-fetch -> revises 1984-08-18 (12.0/O -> 12.5/G) & appends 1984-08-19!
    transport.responses[url] = (200, v2_csv)
    req_ext = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2357",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(1984, 8, 17)),
            WindowEndpoint.from_datetime(datetime(1984, 8, 19)),
        ),
        known_series=(known,),
        scope=scope,
    )
    r3 = drive(req_ext, _stages(now), provenance=_provenance(req_ext), transport=transport, cache="reuse", store=store)
    assert len(transport.requested_urls) == 2
    assert r3.canonical_rows["value"].to_list() == pytest.approx([10.0, 12.5, 14.0])


def test_driver_finalize_failure_modes_rolling_404_500_archive_404_and_header_only_archive(tmp_path) -> None:
    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.store import StoreRoot
    from tests.test_internal_driver import _provenance

    now = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
    base_p1 = "https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1/station/10434/period"
    ca_inactive = _smhi_csv(
        station_name="BARLINGBO",
        station_id="10434",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2012-09-08", "1.2", "G"), ("2012-09-09", "1.3", "G")],
    )

    # 1. Rolling HTTP 404 on inactive station when corrected-archive succeeds -> non-fatal skip, URL preserved in provenance!
    req_inact = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("10434",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2012, 9, 8)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21)),
        ),
        known_series=(source_series("10434", "discharge_daily"),),
    )
    res_404_roll = drive(
        req_inact,
        _stages(now),
        provenance=_provenance(req_inact),
        transport=_ScriptedSmhiTransport(
            {
                f"{base_p1}/corrected-archive/data.csv": (200, ca_inactive),
                f"{base_p1}/latest-day/data.csv": (404, b"<html>404</html>"),
            }
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "roll_404"),
    )
    assert res_404_roll.canonical_rows["value"].to_list() == pytest.approx([1.2, 1.3])
    assert not any(o.status is OutcomeStatus.FAILED for o in res_404_roll.outcomes)
    call_urls = {c.get("url") for c in res_404_roll.provenance.calls_made}
    assert f"{base_p1}/latest-day/data.csv" in call_urls

    # 2. Rolling HTTP 500 when corrected-archive succeeds -> narrowed to post-archive tail so archive survives COMPLETE!
    res_500_roll = drive(
        req_inact,
        _stages(now),
        provenance=_provenance(req_inact),
        transport=_ScriptedSmhiTransport(
            {
                f"{base_p1}/corrected-archive/data.csv": (200, ca_inactive),
                f"{base_p1}/latest-day/data.csv": (500, b"error"),
            }
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "roll_500"),
    )
    assert res_500_roll.canonical_rows["value"].to_list() == pytest.approx([1.2, 1.3])
    failed_500 = [o for o in res_500_roll.outcomes if o.status is OutcomeStatus.FAILED]
    assert len(failed_500) == 1
    assert failed_500[0].window.start == datetime(2012, 9, 10, 0, 0)

    # 3. Archive HTTP 404 while rolling succeeds -> rolling sanitized, pair FAILED (source.http_not_found), cached rows retained!
    store_held = StoreRoot(tmp_path / "held_store")
    req_held = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("10434",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2012, 9, 8)),
            WindowEndpoint.from_datetime(datetime(2012, 9, 9)),
        ),
        known_series=(source_series("10434", "discharge_daily"),),
        scope=SeriesScope(provider_ids=("se_smhi",), station_ids=("10434",), product_ids=("discharge_daily",)),
    )
    drive(
        req_held,
        _stages(now),
        provenance=_provenance(req_held),
        transport=_ScriptedSmhiTransport({f"{base_p1}/corrected-archive/data.csv": (200, ca_inactive)}),
        cache="reuse",
        store=store_held,
    )
    ld_valid = _smhi_csv(
        station_name="BARLINGBO",
        station_id="10434",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2026-12-20", "2.0", "O")],
    )
    req_refresh_fail = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("10434",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2012, 9, 8)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21)),
        ),
        known_series=(source_series("10434", "discharge_daily"),),
        scope=SeriesScope(provider_ids=("se_smhi",), station_ids=("10434",), product_ids=("discharge_daily",)),
    )
    res_held = drive(
        req_refresh_fail,
        _stages(now),
        provenance=_provenance(req_refresh_fail),
        transport=_ScriptedSmhiTransport(
            {
                f"{base_p1}/corrected-archive/data.csv": (404, b"<html>404</html>"),
                f"{base_p1}/latest-day/data.csv": (200, ld_valid),
            }
        ),
        cache="refresh",
        store=store_held,
    )
    # Cached 2012-09-08..09 rows retained; phantom rolling 2026-12-20 sanitized!
    assert res_held.canonical_rows["value"].to_list() == pytest.approx([1.2, 1.3])
    assert any(i.code == "source.http_not_found" for i in res_held.issues)

    # 4. Header-only 0-row corrected-archive (HTTP 200) paired with non-empty rolling CSV -> rolling rows survive!
    base_p2 = "https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/2/station/90038/period"
    ca_empty = _smhi_csv(
        station_name="Hörnefors VM",
        station_id="90038",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[],
    )
    ld_p2 = _smhi_csv(
        station_name="Hörnefors VM",
        station_id="90038",
        param_name="Vattenföring (15 min)",
        unit="m³/s",
        col0="Datum Tid (UTC)",
        rows=[("2026-12-21 10:00:00", "4.5", "O"), ("2026-12-21 10:15:00", "4.6", "O")],
    )
    req_hdr_roll = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("90038",),
        products=(ProductId("discharge_15min"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 20, 0, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21, 12, 0)),
        ),
        known_series=(source_series("90038", "discharge_15min"),),
    )
    res_hdr_roll = drive(
        req_hdr_roll,
        _stages(now),
        provenance=_provenance(req_hdr_roll),
        transport=_ScriptedSmhiTransport(
            {
                f"{base_p2}/corrected-archive/data.csv": (200, ca_empty),
                f"{base_p2}/latest-day/data.csv": (200, ld_p2),
                f"{base_p2}/latest-hour/data.csv": (404, b"<html>404</html>"),
            }
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "hdr_roll"),
    )
    assert res_hdr_roll.canonical_rows["value"].to_list() == pytest.approx([4.5, 4.6])
    unresolved_hdr = [o for o in res_hdr_roll.outcomes if o.status is OutcomeStatus.UNRESOLVED]
    assert len(unresolved_hdr) == 2


def test_driver_batch_isolation_malformed_rolling_cache_refresh_and_3day_tz_boundary(tmp_path) -> None:
    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.providers.se_smhi.annotations import SE_SMHI_QUALITY_SCHEMA
    from rivretrieve._internal.providers.se_smhi.config import SeSmhiRouteCoordinates, config
    from rivretrieve._internal.providers.se_smhi.fetch import SeSmhiRequestPlanner
    from rivretrieve._internal.request_planning import ConsumerNeed
    from rivretrieve._internal.source_series import SeriesWindow
    from rivretrieve._internal.store import StoreRoot
    from tests.test_internal_driver import _provenance

    now = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
    cfg = config()

    # 1. Exact 3-day rolling horizon boundary across +02:00 (discharge_daily) vs +00:00 (discharge_15min):
    # now_utc = 2026-12-21 18:00Z -> cutoff = 2026-12-18 18:00Z.
    # Naive 2026-12-18 19:00 is 17:00Z in +02:00 (< cutoff -> archive only), but 19:00Z in +00:00 (>= cutoff -> +rolling).
    planner = SeSmhiRequestPlanner(now_fn=lambda: now)
    b_start = datetime(2026, 12, 18, 0, 0)
    b_end = datetime(2026, 12, 18, 19, 0)
    boundary_fw = _make_fetch_window(
        WindowEndpoint.from_datetime(b_start),
        WindowEndpoint.from_datetime(b_end),
    )
    need_p1 = ConsumerNeed(
        station="2357",
        product=ProductId("discharge_daily"),
        scope=SeriesScope(provider_ids=("se_smhi",), station_ids=("2357",), product_ids=("discharge_daily",)),
        known_series=(),
        interval=RequestedInterval(b_start, b_end),
        window=SeriesWindow(start=b_start, end=b_end),
        fetch_window=boundary_fw,
        rendered=(),
    )
    need_p2 = ConsumerNeed(
        station="2773",
        product=ProductId("discharge_15min"),
        scope=SeriesScope(provider_ids=("se_smhi",), station_ids=("2773",), product_ids=("discharge_15min",)),
        known_series=(),
        interval=RequestedInterval(b_start, b_end),
        window=SeriesWindow(start=b_start, end=b_end),
        fetch_window=boundary_fw,
        rendered=(),
    )
    plan_p1 = planner.plan_observations((need_p1,), {}, cfg)
    plan_p2 = planner.plan_observations((need_p2,), {}, cfg)
    p1_periods = [
        r.source_coordinates.value.period
        for r in plan_p1.requests
        if isinstance(r.source_coordinates.value, SeSmhiRouteCoordinates)
    ]
    p2_periods = [
        r.source_coordinates.value.period
        for r in plan_p2.requests
        if isinstance(r.source_coordinates.value, SeSmhiRouteCoordinates)
    ]
    assert p1_periods == ["corrected-archive"]
    assert p2_periods == ["corrected-archive", "latest-day", "latest-hour"]

    # 2. Multi-station batch isolation: invalid station 404 does not corrupt sibling station observations.
    base_good = "https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1/station/2357/period"
    base_bad = "https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1/station/99999999/period"
    ca_good = _smhi_csv(
        station_name="ABISKO",
        station_id="2357",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2024-01-01", "10.0", "G"), ("2024-01-02", "11.0", "G")],
    )
    req_multi = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2357", "99999999"),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2024, 1, 2)),
        ),
        known_series=(source_series("2357", "discharge_daily"),),
    )
    res_multi = drive(
        req_multi,
        _stages(now),
        provenance=_provenance(req_multi),
        transport=_ScriptedSmhiTransport(
            {
                f"{base_good}/corrected-archive/data.csv": (200, ca_good),
                f"{base_bad}/corrected-archive/data.csv": (404, b"<html>404</html>"),
            }
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "multi_iso"),
    )
    assert res_multi.canonical_rows["station_id"].to_list() == ["2357", "2357"]
    assert res_multi.canonical_rows["value"].to_list() == pytest.approx([10.0, 11.0])
    assert any(o.station_id == "99999999" and o.status is OutcomeStatus.FAILED for o in res_multi.outcomes)

    # 3. Rolling 404 under cache="reuse": persists COMPLETE archive inventory and serializes suppressed 404 origin cleanly.
    store_404 = StoreRoot(tmp_path / "reuse_404")
    base_inact = "https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1/station/10434/period"
    ca_inact = _smhi_csv(
        station_name="BARLINGBO",
        station_id="10434",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2012-09-08", "1.2", "G"), ("2012-09-09", "1.3", "G")],
    )
    known_10434 = source_series("10434", "discharge_daily")
    scope_10434 = SeriesScope(provider_ids=("se_smhi",), station_ids=("10434",), product_ids=("discharge_daily",))
    req_inact_recent = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("10434",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2012, 9, 8)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21)),
        ),
        known_series=(known_10434,),
        scope=scope_10434,
    )
    res_reuse_404 = drive(
        req_inact_recent,
        _stages(now),
        provenance=_provenance(req_inact_recent),
        transport=_ScriptedSmhiTransport(
            {
                f"{base_inact}/corrected-archive/data.csv": (200, ca_inact),
                f"{base_inact}/latest-day/data.csv": (404, b"<html>404</html>"),
            }
        ),
        cache="reuse",
        store=store_404,
    )
    assert res_reuse_404.canonical_rows["value"].to_list() == pytest.approx([1.2, 1.3])
    assert any(inv.completeness is InventoryCompleteness.COMPLETE for inv in res_reuse_404.inventories)
    req_inact_hist = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("10434",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2012, 9, 8)),
            WindowEndpoint.from_datetime(datetime(2012, 9, 9)),
        ),
        known_series=(known_10434,),
        scope=scope_10434,
    )
    offline_hist = drive(
        req_inact_hist,
        _stages(now),
        provenance=_provenance(req_inact_hist),
        transport=_ScriptedSmhiTransport({}),
        cache="reuse",
        store=store_404,
    )
    assert offline_hist.canonical_rows["value"].to_list() == pytest.approx([1.2, 1.3])

    # 4. Malformed rolling CSV when corrected-archive succeeds: archive survives COMPLETE, failure narrowed to post-archive tail.
    res_mal_roll = drive(
        req_inact_recent,
        _stages(now),
        provenance=_provenance(req_inact_recent),
        transport=_ScriptedSmhiTransport(
            {
                f"{base_inact}/corrected-archive/data.csv": (200, ca_inact),
                f"{base_inact}/latest-day/data.csv": (200, b"corrupt-not-smhi-csv"),
            }
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "mal_roll"),
    )
    assert res_mal_roll.canonical_rows["value"].to_list() == pytest.approx([1.2, 1.3])
    failed_mal = [o for o in res_mal_roll.outcomes if o.status is OutcomeStatus.FAILED]
    assert len(failed_mal) == 1
    assert failed_mal[0].window.start == datetime(2012, 9, 10, 0, 0)

    # 5. Explicit cache="refresh" on an already-covered window revises both value and se_smhi.quality ("O" -> "G").
    store_ref = StoreRoot(tmp_path / "explicit_refresh")
    ca_o = _smhi_csv(
        station_name="ABISKO",
        station_id="2357",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2024-01-01", "10.0", "O"), ("2024-01-02", "11.0", "O")],
    )
    ca_g = _smhi_csv(
        station_name="ABISKO",
        station_id="2357",
        param_name="Vattenföring (Dygn)",
        unit="m³/s",
        col0="Datum (svensk sommartid)",
        rows=[("2024-01-01", "10.0", "G"), ("2024-01-02", "11.5", "G")],
    )
    req_ref = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2357",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2024, 1, 2)),
        ),
        known_series=(source_series("2357", "discharge_daily"),),
        scope=SeriesScope(provider_ids=("se_smhi",), station_ids=("2357",), product_ids=("discharge_daily",)),
    )
    r_init = drive(
        req_ref,
        _stages(now),
        provenance=_provenance(req_ref),
        transport=_ScriptedSmhiTransport({f"{base_good}/corrected-archive/data.csv": (200, ca_o)}),
        cache="reuse",
        store=store_ref,
    )
    assert r_init.annotations.observation_tables[SE_SMHI_QUALITY_SCHEMA.schema_id].rows["quality"].to_list() == [
        "O",
        "O",
    ]
    r_ref = drive(
        req_ref,
        _stages(now),
        provenance=_provenance(req_ref),
        transport=_ScriptedSmhiTransport({f"{base_good}/corrected-archive/data.csv": (200, ca_g)}),
        cache="refresh",
        store=store_ref,
    )
    assert r_ref.canonical_rows["value"].to_list() == pytest.approx([10.0, 11.5])
    assert r_ref.annotations.observation_tables[SE_SMHI_QUALITY_SCHEMA.schema_id].rows["quality"].to_list() == [
        "G",
        "G",
    ]
