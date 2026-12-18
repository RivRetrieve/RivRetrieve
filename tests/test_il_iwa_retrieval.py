"""Synthetic unit and assembled driver/store tests for Israel Water Authority (``il_iwa``) retrieval."""

from __future__ import annotations

from datetime import timedelta

import pytest

from rivretrieve._internal.engine import (
    Daily,
    Instant,
    StopConvention,
    Unit,
    UnknownTemporalSupport,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission


def test_series_ld1_physical_facts_and_ascii_station_id_validation() -> None:
    from rivretrieve._internal.providers.il_iwa.series import (
        SPECS_BY_PRODUCT_ID,
        level_discharge_ld1_physical_facts,
        physical_facts,
        source_series,
        source_series_for_facts,
        validate_station_id,
    )

    # Non-ASCII digits must raise FatalContractError rather than ValueError
    with pytest.raises(FatalContractError):
        validate_station_id("²")
    with pytest.raises(FatalContractError):
        validate_station_id("٢١٠٥")
    assert validate_station_id("2105") == "2105"

    primary = physical_facts(SPECS_BY_PRODUCT_ID["level_discharge_daily_discharge"])
    ld1 = level_discharge_ld1_physical_facts()
    assert ld1.source_unit.value == "מטר קוב/שניה"
    assert ld1.normalized_unit == "m3/s"
    assert ld1.source_unit_definition is not None
    assert ld1.source_unit_definition.code == "מטר קוב/שניה"
    assert ld1.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert ld1.facts_id != primary.facts_id
    assert ld1.time_zone.state is EvidenceState.SOURCE_SILENT
    assert admission(ld1).status == "supported"

    # Both primary and LD[1] facts share the exact same series_id
    s_primary = source_series("2105", "level_discharge_daily_discharge")
    s_ld1 = source_series_for_facts("2105", "level_discharge_daily_discharge", ld1, origin="response")
    assert s_ld1.series_id == s_primary.series_id
    assert s_ld1.facts == (ld1,)
    assert s_ld1.variant is None


def test_config_and_zero_padding_window_declarations_match_step4_contract() -> None:
    from rivretrieve._internal.providers.il_iwa.config import (
        IlIwaProductCoordinates,
        config,
        window_declarations,
    )
    from rivretrieve._internal.providers.il_iwa.declaration import declaration
    from rivretrieve._internal.providers.registration import CatalogueOnly

    # declaration.py must stay CatalogueOnly() during Step 4
    assert isinstance(declaration.observations, CatalogueOnly)

    cfg = config()
    assert cfg.zone == ZoneValue("unknown")
    assert set(cfg.products) == {
        ProductId("level_discharge_daily_discharge"),
        ProductId("hidrograph_event_discharge"),
        ProductId("hidrograph_event_stage"),
        ProductId("maxdischarge_annual_peak_discharge"),
        ProductId("maxdischarge_annual_peak_stage"),
    }
    assert cfg.products[ProductId("level_discharge_daily_discharge")].unit is Unit.M3_S
    assert isinstance(cfg.products[ProductId("level_discharge_daily_discharge")].semantics, Daily)
    assert isinstance(cfg.products[ProductId("hidrograph_event_discharge")].semantics, Instant)
    assert cfg.products[ProductId("hidrograph_event_stage")].unit is Unit.M
    assert isinstance(cfg.products[ProductId("hidrograph_event_stage")].semantics, Instant)
    assert isinstance(cfg.products[ProductId("maxdischarge_annual_peak_discharge")].semantics, UnknownTemporalSupport)
    assert cfg.products[ProductId("maxdischarge_annual_peak_stage")].unit is Unit.M
    assert isinstance(cfg.products[ProductId("maxdischarge_annual_peak_stage")].semantics, UnknownTemporalSupport)
    for prod_cfg in cfg.products.values():
        assert isinstance(prod_cfg.coordinates.value, IlIwaProductCoordinates)

    windows = window_declarations()
    assert set(windows.products) == set(cfg.products)
    for decl in windows.products.values():
        assert decl.granularity == WindowGranularity("none")
        assert decl.rendering is WindowRenderingVocabulary.NONE
        assert decl.stop_convention is StopConvention.INCLUSIVE
        assert decl.fetch_padding == timedelta(0)


def _ckan_bytes(records: list[dict[str, object]], fields: list[str]) -> bytes:
    import json

    return json.dumps(
        {
            "success": True,
            "result": {
                "total": len(records),
                "total_was_estimated": False,
                "fields": [{"id": f, "type": "text"} for f in fields],
                "records": records,
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")


def _payload(
    content: bytes,
    *,
    station: str,
    product: str,
    coords: object,
    start: tuple[int, int, int, int, int, int] = (2020, 1, 1, 0, 0, 0),
    end: tuple[int, int, int, int, int, int] = (2024, 9, 30, 23, 59, 59),
    end_us: int = 999999,
):
    from datetime import UTC, datetime

    from rivretrieve._internal.engine import (
        Payload,
        SourceCallOrigin,
        SourceCoordinates,
        UnknownOriginFact,
        WindowEndpoint,
        _make_fetch_window,
    )
    from rivretrieve._internal.source_series import SeriesScope

    s_dt = datetime(*start)
    e_dt = datetime(*end, end_us)
    fw = _make_fetch_window(WindowEndpoint.from_datetime(s_dt), WindowEndpoint.from_datetime(e_dt))
    return Payload(
        source_coordinates=SourceCoordinates(coords),
        station_products=((station, ProductId(product)),),
        fetch_window=fw,
        content=content,
        origin=SourceCallOrigin(
            url="https://data.gov.il/api/3/action/datastore_search",
            request_parameters={},
            status_code=200,
            retrieved_at=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
            content_type="application/json; charset=utf-8",
            source_path=UnknownOriginFact(),
            query=UnknownOriginFact(),
        ),
        prerequisite_calls=(),
        scope=SeriesScope(provider_ids=("il_iwa",), station_ids=(station,), product_ids=(product,)),
        acquisition_id="acq-test-1",
    )


def test_parse_package_resources_resolves_all_hebrew_periods_and_fails_closed() -> None:
    import json
    from datetime import datetime

    from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
    from rivretrieve._internal.providers.il_iwa.parse import parse_package_resources

    ld_pkg = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [
                    {"id": "r-inactive", "name": "ignored.pdf", "datastore_active": False},
                    {"id": "ld0", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_עד 1960", "datastore_active": True},
                    {"id": "ld1", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_1960 עד 1980", "datastore_active": True},
                    {"id": "ld6", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_2015 עד 2020", "datastore_active": True},
                    {"id": "ld7", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_2020 ואילך", "datastore_active": True},
                ]
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    ld_routes = parse_package_resources("level_discharge", ld_pkg)
    assert [r.resource_id for r in ld_routes] == ["ld0", "ld1", "ld6", "ld7"]
    assert ld_routes[0].period_start is None
    assert ld_routes[0].period_end == datetime(1960, 9, 30, 23, 59, 59, 999999)
    assert ld_routes[0].is_closed is True
    assert ld_routes[1].period_start == datetime(1960, 10, 1, 0, 0, 0)
    assert ld_routes[1].period_end == datetime(1980, 9, 30, 23, 59, 59, 999999)
    assert ld_routes[2].period_start == datetime(2015, 10, 1, 0, 0, 0)
    assert ld_routes[2].period_end == datetime(2020, 9, 30, 23, 59, 59, 999999)
    assert ld_routes[3].period_start == datetime(2020, 10, 1, 0, 0, 0)
    assert ld_routes[3].period_end is None
    assert ld_routes[3].is_closed is False

    hg_pkg = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [
                    {"id": "hg0", "name": "הידרוגרף עד סוף שנה הידרולוגית 1999/2000", "datastore_active": True},
                    {"id": "hg1", "name": "הידרוגרף משנה הידרולוגית 2000/2001 ועד 2009/2010", "datastore_active": True},
                    {"id": "hg2", "name": "הידרוגרף משנה הידרולוגית 2010/2011 ועד 2018/2019", "datastore_active": True},
                    {"id": "hg3", "name": "הידרוגרף משנה הידרולוגית 2019/2020 ואילך", "datastore_active": True},
                ]
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    hg_routes = parse_package_resources("hidrograph", hg_pkg)
    assert [r.resource_id for r in hg_routes] == ["hg0", "hg1", "hg2", "hg3"]
    assert hg_routes[0].period_end == datetime(2000, 9, 30, 23, 59, 59, 999999)
    assert hg_routes[1].period_start == datetime(2000, 10, 1, 0, 0, 0)
    assert hg_routes[1].period_end == datetime(2010, 9, 30, 23, 59, 59, 999999)
    assert hg_routes[2].period_start == datetime(2010, 10, 1, 0, 0, 0)
    assert hg_routes[2].period_end == datetime(2019, 9, 30, 23, 59, 59, 999999)
    assert hg_routes[3].period_start == datetime(2019, 10, 1, 0, 0, 0)
    assert hg_routes[3].period_end is None and hg_routes[3].is_closed is False

    mx_pkg = json.dumps(
        {"success": True, "result": {"resources": [{"id": "mx0", "name": "max", "datastore_active": True}]}},
    ).encode("utf-8")
    mx_routes = parse_package_resources("maxdischarge_yearlyvolume", mx_pkg)
    assert len(mx_routes) == 1 and mx_routes[0].resource_id == "mx0" and mx_routes[0].is_closed is False

    # Unrecognized Hebrew period label fails closed
    bad_pkg = json.dumps(
        {"success": True, "result": {"resources": [{"id": "x", "name": "unknown_period", "datastore_active": True}]}},
    ).encode("utf-8")
    with pytest.raises(UnsupportedSourceStructureError):
        parse_package_resources("level_discharge", bad_pkg)

    # Multiple active maxdischarge resources fails closed
    bad_mx = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [
                    {"id": "mx0", "name": "a", "datastore_active": True},
                    {"id": "mx1", "name": "b", "datastore_active": True},
                ]
            },
        },
    ).encode("utf-8")
    with pytest.raises(UnsupportedSourceStructureError):
        parse_package_resources("maxdischarge_yearlyvolume", bad_mx)


def test_parse_level_discharge_ld1_closed_and_ld7_open_ended_with_unmeasured_slots() -> None:
    from datetime import datetime

    from rivretrieve._internal.providers.il_iwa.config import IlIwaResourceRouteCoordinates, config
    from rivretrieve._internal.providers.il_iwa.parse import parse
    from rivretrieve._internal.providers.il_iwa.series import level_discharge_ld1_physical_facts
    from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus

    ld1_fields = [
        "_id",
        "זיהוי תחנה הידרומטרית",
        "תאריך",
        "נפח יומי (מטר קוב)",
        "ספיקה יומית ממוצעת (מטר קוב/שניה)",
        "שנה הידרולוגית",
    ]
    ld1_bytes = _ckan_bytes(
        [
            {
                "_id": 1,
                "זיהוי תחנה הידרומטרית": 2105,
                "תאריך": "01/10/1966",
                "נפח יומי (מטר קוב)": 12.96,
                "ספיקה יומית ממוצעת (מטר קוב/שניה)": 0,
                "שנה הידרולוגית": "1966/1967",
            },
            {
                "_id": 2,
                "זיהוי תחנה הידרומטרית": 2105,
                "תאריך": "02/10/1966",
                "נפח יומי (מטר קוב)": None,
                "ספיקה יומית ממוצעת (מטר קוב/שניה)": None,
                "שנה הידרולוגית": "1966/1967",
            },
        ],
        ld1_fields,
    )
    ld1_route = IlIwaResourceRouteCoordinates(
        package_name="level_discharge",
        resource_id="ld1",
        period_start=datetime(1960, 10, 1, 0, 0, 0),
        period_end=datetime(1980, 9, 30, 23, 59, 59, 999999),
        is_closed=True,
    )
    parsed = parse(
        _payload(
            ld1_bytes,
            station="2105",
            product="level_discharge_daily_discharge",
            coords=ld1_route,
            start=(1966, 10, 1, 0, 0, 0),
            end=(1966, 10, 31, 23, 59, 59),
        ),
        config(),
    )
    assert parsed.rows.height == 1
    assert parsed.rows["value"].to_list() == [0.0]
    assert parsed.rows["source_unit"].to_list() == ["מטר קוב/שניה"]
    assert parsed.rows["facts_id"].to_list() == [level_discharge_ld1_physical_facts().facts_id]
    assert parsed.outcomes[0].status is OutcomeStatus.SUCCESS
    assert parsed.outcomes[0].coverage == "interval"
    assert parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE
    assert parsed.inventories[0].member_facts == (
        (parsed.series[0].series_id, (level_discharge_ld1_physical_facts().facts_id,)),
    )
    ann_tbl = parsed.annotations.observation_tables["il_iwa.level_discharge"]
    assert ann_tbl.row_count == 2
    assert ann_tbl.unmeasured_count == 1
    assert ann_tbl.rows["daily_volume_m3"].to_list() == [pytest.approx(12.96), None]
    assert ann_tbl.rows["measured"].to_list() == [True, False]

    # Open-ended LD[7] clamps window disjointly from LD[6] and distinguishes empty vs null-only
    ld7_fields = [
        "_id",
        "זיהוי תחנה הידרומטרית",
        "תאריך",
        "נפח יומי (מ''ק)",
        "ספיקה יומית ממוצעת (מ''ק/שניה)",
        "שנה הידרולוגית",
    ]
    ld7_route = IlIwaResourceRouteCoordinates(
        package_name="level_discharge",
        resource_id="ld7",
        period_start=datetime(2020, 10, 1, 0, 0, 0),
        period_end=None,
        is_closed=False,
    )
    empty_ld7 = parse(
        _payload(
            _ckan_bytes([], ld7_fields),
            station="2105",
            product="level_discharge_daily_discharge",
            coords=ld7_route,
            start=(2019, 10, 1, 0, 0, 0),
            end=(2025, 9, 30, 23, 59, 59),
        ),
        config(),
    )
    assert empty_ld7.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert empty_ld7.outcomes[0].window.start == datetime(2020, 10, 1, 0, 0, 0)
    assert empty_ld7.inventories[0].completeness is InventoryCompleteness.INCOMPLETE

    null_only_ld7 = parse(
        _payload(
            _ckan_bytes(
                [
                    {
                        "_id": 10,
                        "זיהוי תחנה הידרומטרית": 30131,
                        "תאריך": "01/10/2020",
                        "נפח יומי (מ''ק)": None,
                        "ספיקה יומית ממוצעת (מ''ק/שניה)": None,
                        "שנה הידרולוגית": "2020/2021",
                    }
                ],
                ld7_fields,
            ),
            station="30131",
            product="level_discharge_daily_discharge",
            coords=ld7_route,
            start=(2020, 10, 1, 0, 0, 0),
            end=(2021, 9, 30, 23, 59, 59),
        ),
        config(),
    )
    assert null_only_ld7.rows.height == 0
    assert null_only_ld7.outcomes[0].status is OutcomeStatus.EMPTY
    assert null_only_ld7.outcomes[0].coverage == "interval"
    assert null_only_ld7.outcomes[0].window.start == datetime(2020, 10, 1, 0, 0, 0)
    assert null_only_ld7.outcomes[0].window.end == datetime(2020, 10, 1, 23, 59, 59, 999999)
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in null_only_ld7.outcomes)
    assert null_only_ld7.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert null_only_ld7.annotations.observation_tables["il_iwa.level_discharge"].unmeasured_count == 1


def test_parse_group_hidrograph_segment_boundaries_and_maxdischarge_anchoring() -> None:
    from datetime import datetime

    from rivretrieve._internal.providers.il_iwa.config import IlIwaResourceRouteCoordinates, config
    from rivretrieve._internal.providers.il_iwa.parse import parse_group
    from rivretrieve._internal.source_series import OutcomeStatus

    hg_fields = [
        "_id",
        "זיהוי תחנה",
        "שנה הידרולוגית",
        "זמן מדידת ספיקה",
        "רום המים (מ')",
        "ספיקה (מ''ק/שנייה)",
        "סוג נתון",
        "סוג זרימה",
        "סוג רשומה",
    ]
    hg_bytes = _ckan_bytes(
        [
            {
                "_id": 1,
                "זיהוי תחנה": 30131,
                "שנה הידרולוגית": "2022/2023",
                "זמן מדידת ספיקה": "06/07/2023 12:40:00",
                "רום המים (מ')": 10.14,
                "ספיקה (מ''ק/שנייה)": 5.078,
                "סוג נתון": "משוחזרים",
                "סוג זרימה": "תקין",
                "סוג רשומה": "סיום קטע",
            },
            {
                "_id": 2,
                "זיהוי תחנה": 30131,
                "שנה הידרולוגית": "2022/2023",
                "זמן מדידת ספיקה": "06/07/2023 12:40:00",
                "רום המים (מ')": None,
                "ספיקה (מ''ק/שנייה)": 4.694,
                "סוג נתון": "מדודים",
                "סוג זרימה": "תקין",
                "סוג רשומה": "התחלת קטע",
            },
        ],
        hg_fields,
    )
    hg_route = IlIwaResourceRouteCoordinates(
        package_name="hidrograph",
        resource_id="hg3",
        period_start=datetime(2019, 10, 1, 0, 0, 0),
        period_end=None,
        is_closed=False,
    )
    p_q = _payload(hg_bytes, station="30131", product="hidrograph_event_discharge", coords=hg_route)
    p_h = _payload(hg_bytes, station="30131", product="hidrograph_event_stage", coords=hg_route)
    grouped = parse_group(
        p_q,
        {
            ("30131", ProductId("hidrograph_event_discharge")): p_q,
            ("30131", ProductId("hidrograph_event_stage")): p_h,
        },
        config(),
    )
    res_q = grouped[("30131", ProductId("hidrograph_event_discharge"))]
    res_h = grouped[("30131", ProductId("hidrograph_event_stage"))]
    # Both segment-boundary rows at the same timestamp preserved verbatim
    assert res_q.rows["value"].to_list() == [pytest.approx(5.078), pytest.approx(4.694)]
    assert res_q.rows["time"].to_list() == [datetime(2023, 7, 6, 12, 40), datetime(2023, 7, 6, 12, 40)]
    assert res_q.outcomes[0].status is OutcomeStatus.SUCCESS
    assert res_q.outcomes[0].coverage == "interval"
    assert res_q.outcomes[0].window.start == datetime(2023, 7, 6, 12, 40)
    assert res_q.outcomes[0].window.end == datetime(2023, 7, 6, 12, 40)
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in res_q.outcomes)
    # Stage has 1 measured row + 1 unmeasured segment-boundary slot
    assert res_h.rows["value"].to_list() == [pytest.approx(10.14)]
    h_ann = res_h.annotations.observation_tables["il_iwa.hidrograph"]
    assert h_ann.row_count == 2 and h_ann.unmeasured_count == 1
    assert h_ann.rows["record_type"].to_list() == ["סיום קטע", "התחלת קטע"]

    # maxdischarge_yearlyvolume: undated Q==0 anchored to YYYY-10-01 00:00:00, negative stage preserved
    mx_fields = [
        "_id",
        "זיהוי תחנה",
        "שנה הידרולוגית",
        "נפח שנתי (מלמ''ק)",
        "ספיקה מקסימלית (מ''ק/שניה)",
        "תאריך המדידה",
        "שעת המדידה",
        "רום המים (מ')",
        "הערות",
    ]
    mx_bytes = _ckan_bytes(
        [
            {
                "_id": 1,
                "זיהוי תחנה": 31198,
                "שנה הידרולוגית": "1988/1989",
                "נפח שנתי (מלמ''ק)": 0.0,
                "ספיקה מקסימלית (מ''ק/שניה)": 0.0,
                "תאריך המדידה": None,
                "שעת המדידה": None,
                "רום המים (מ')": -212.43,
                "הערות": "שנה יבשה",
            },
            {
                "_id": 2,
                "זיהוי תחנה": 31198,
                "שנה הידרולוגית": "1989/1990",
                "נפח שנתי (מלמ''ק)": None,
                "ספיקה מקסימלית (מ''ק/שניה)": None,
                "תאריך המדידה": "15/01/1990",
                "שעת המדידה": "08:00:00",
                "רום המים (מ')": -212.1,
                "הערות": None,
            },
        ],
        mx_fields,
    )
    mx_route = IlIwaResourceRouteCoordinates(
        package_name="maxdischarge_yearlyvolume",
        resource_id="mx0",
        period_start=None,
        period_end=None,
        is_closed=False,
    )
    pm_q = _payload(
        mx_bytes,
        station="31198",
        product="maxdischarge_annual_peak_discharge",
        coords=mx_route,
        start=(1988, 10, 1, 0, 0, 0),
        end=(1990, 9, 30, 23, 59, 59),
    )
    pm_h = _payload(
        mx_bytes,
        station="31198",
        product="maxdischarge_annual_peak_stage",
        coords=mx_route,
        start=(1988, 10, 1, 0, 0, 0),
        end=(1990, 9, 30, 23, 59, 59),
    )
    mx_grouped = parse_group(
        pm_q,
        {
            ("31198", ProductId("maxdischarge_annual_peak_discharge")): pm_q,
            ("31198", ProductId("maxdischarge_annual_peak_stage")): pm_h,
        },
        config(),
    )
    mq = mx_grouped[("31198", ProductId("maxdischarge_annual_peak_discharge"))]
    mh = mx_grouped[("31198", ProductId("maxdischarge_annual_peak_stage"))]
    assert mq.rows["time"].to_list() == [datetime(1988, 10, 1, 0, 0)]
    assert mq.rows["value"].to_list() == [0.0]
    assert mq.annotations.observation_tables["il_iwa.maxdischarge_yearlyvolume"].unmeasured_count == 1
    assert mh.rows["value"].to_list() == [pytest.approx(-212.43), pytest.approx(-212.1)]
    assert mh.outcomes[0].status is OutcomeStatus.SUCCESS

    # Missing required column in empty response fails closed with source.unsupported_structure
    bad_empty = _payload(
        _ckan_bytes([], ["_id", "זיהוי תחנה"]),
        station="31198",
        product="maxdischarge_annual_peak_discharge",
        coords=mx_route,
    )
    bad_res = parse_group(bad_empty, {("31198", ProductId("maxdischarge_annual_peak_discharge")): bad_empty}, config())
    only = bad_res[("31198", ProductId("maxdischarge_annual_peak_discharge"))]
    assert only.outcomes[0].status is OutcomeStatus.FAILED
    assert any(issue.code == "source.unsupported_structure" for issue in only.issues)


class _StubTransport:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.requests: list[object] = []

    def send(self, request):
        self.requests.append(request)
        return self._handler(request)


def _stages(planner=None):
    from dataclasses import dataclass

    from rivretrieve._internal.engine import ProductWindowDeclarations, ProviderConfig
    from rivretrieve._internal.providers.il_iwa.config import config as il_config
    from rivretrieve._internal.providers.il_iwa.config import window_declarations as il_window_declarations
    from rivretrieve._internal.providers.il_iwa.fetch import IlIwaRequestPlanner
    from rivretrieve._internal.providers.il_iwa.parse import parse as il_parse
    from rivretrieve._internal.providers.il_iwa.parse import parse_group as il_parse_group

    @dataclass(frozen=True)
    class _IlIwaStages:
        config: ProviderConfig
        window_declarations: ProductWindowDeclarations
        request_planner: IlIwaRequestPlanner

        def parse(self, payload, cfg):
            return il_parse(payload, cfg)

        def parse_group(self, payload, members, cfg):
            return il_parse_group(payload, members, cfg)

    return _IlIwaStages(
        config=il_config(),
        window_declarations=il_window_declarations(),
        request_planner=planner or IlIwaRequestPlanner(),
    )


def _ok_response(req, body: bytes):
    from datetime import UTC, datetime

    from rivretrieve._internal.transport import TransportResponse

    return TransportResponse(
        content=body,
        status_code=200,
        retrieved_at=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        content_type="application/json; charset=utf-8",
        url=req.url,
        request_parameters=dict(req.params or {}),
    )


def test_drive_end_to_end_dedup_lookup_batching_dual_facts_reuse_and_open_tail(tmp_path) -> None:
    import json

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint
    from rivretrieve._internal.observations import ReceiptMode
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.providers.il_iwa.fetch import IlIwaRequestPlanner
    from rivretrieve._internal.providers.il_iwa.series import (
        SPECS_BY_PRODUCT_ID,
        level_discharge_ld1_physical_facts,
        physical_facts,
    )
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.store import StoreRoot
    from tests.test_internal_driver import _provenance

    ld_pkg = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [
                    {"id": "ld1", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_1960 עד 1980", "datastore_active": True},
                    {"id": "ld6", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_2015 עד 2020", "datastore_active": True},
                    {"id": "ld7", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_2020 ואילך", "datastore_active": True},
                ]
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    ld1_fields = [
        "_id",
        "זיהוי תחנה הידרומטרית",
        "תאריך",
        "נפח יומי (מטר קוב)",
        "ספיקה יומית ממוצעת (מטר קוב/שניה)",
        "שנה הידרולוגית",
    ]
    ld_std_fields = [
        "_id",
        "זיהוי תחנה הידרומטרית",
        "תאריך",
        "נפח יומי (מ''ק)",
        "ספיקה יומית ממוצעת (מ''ק/שניה)",
        "שנה הידרולוגית",
    ]

    def handler(req):
        params = req.params or {}
        if req.url.endswith("/package_show"):
            body = ld_pkg
        else:
            rid = params["resource_id"]
            if rid == "ld1":
                body = _ckan_bytes(
                    [
                        {
                            "_id": 1,
                            "זיהוי תחנה הידרומטרית": 2105,
                            "תאריך": "01/10/1979",
                            "נפח יומי (מטר קוב)": 86400.0,
                            "ספיקה יומית ממוצעת (מטר קוב/שניה)": 1.0,
                            "שנה הידרולוגית": "1979/1980",
                        },
                        {
                            "_id": 2,
                            "זיהוי תחנה הידרומטרית": 30131,
                            "תאריך": "01/10/1979",
                            "נפח יומי (מטר קוב)": 172800.0,
                            "ספיקה יומית ממוצעת (מטר קוב/שניה)": 2.0,
                            "שנה הידרולוגית": "1979/1980",
                        },
                    ],
                    ld1_fields,
                )
            elif rid == "ld6":
                body = _ckan_bytes(
                    [
                        {
                            "_id": 3,
                            "זיהוי תחנה הידרומטרית": 2105,
                            "תאריך": "30/09/2020",
                            "נפח יומי (מ''ק)": 43200.0,
                            "ספיקה יומית ממוצעת (מ''ק/שניה)": 0.5,
                            "שנה הידרולוגית": "2019/2020",
                        },
                        {
                            "_id": 4,
                            "זיהוי תחנה הידרומטרית": 30131,
                            "תאריך": "30/09/2020",
                            "נפח יומי (מ''ק)": 259200.0,
                            "ספיקה יומית ממוצעת (מ''ק/שניה)": 3.0,
                            "שנה הידרולוגית": "2019/2020",
                        },
                    ],
                    ld_std_fields,
                )
            elif rid == "ld7":
                body = _ckan_bytes([], ld_std_fields)
            else:
                raise AssertionError(f"Unexpected resource {rid}")
        return _ok_response(req, body)

    transport = _StubTransport(handler)
    store = StoreRoot(tmp_path / "store")
    stages = _stages(IlIwaRequestPlanner())

    # 1. Request closed window spanning LD[1] + LD[6] for TWO stations -> 1 lookup + 1 batched call per resource!
    req_closed = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105", "30131"),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(1979, 10, 1, 0, 0, 0, 0), WindowEndpoint(2020, 9, 30, 23, 59, 59, 999999)
        ),
    )
    res1 = drive(
        req_closed,
        stages,
        transport=transport,
        store=store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_closed),
    )
    # Only 1 package_show + 1 batched LD[1] + 1 batched LD[6] = 3 total HTTP requests (LD[7] not queried!)
    assert len(transport.requests) == 3
    assert res1.canonical_rows.height == 4
    assert set(res1.canonical_rows["facts_id"].to_list()) == {
        level_discharge_ld1_physical_facts().facts_id,
        physical_facts(SPECS_BY_PRODUCT_ID["level_discharge_daily_discharge"]).facts_id,
    }
    assert all(o.status is OutcomeStatus.SUCCESS for o in res1.outcomes)

    # 2. Repeat closed historical window inside LD[6] -> served 100% offline from store (0 new HTTP calls!)
    transport.requests.clear()
    req_reuse = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105",),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(2019, 10, 1, 0, 0, 0, 0), WindowEndpoint(2020, 9, 30, 23, 59, 59, 999999)
        ),
    )
    res2 = drive(
        req_reuse,
        stages,
        transport=transport,
        store=store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_reuse),
    )
    assert len(transport.requests) == 0
    assert res2.canonical_rows.height == 1
    assert res2.canonical_rows["value"].to_list() == [pytest.approx(0.5)]

    # 3. Request spanning LD[6] + open-ended LD[7] (which returns []) -> LD[6] row survives AND LD[7] is UNRESOLVED
    transport.requests.clear()
    req_open = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105",),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(2019, 10, 1, 0, 0, 0, 0), WindowEndpoint(2025, 9, 30, 23, 59, 59, 999999)
        ),
    )
    res3 = drive(
        req_open,
        stages,
        transport=transport,
        store=store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_open),
    )
    assert res3.canonical_rows.height == 1
    assert res3.canonical_rows["value"].to_list() == [pytest.approx(0.5)]
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in res3.outcomes)
    # Because LD[7] is open-ended INCOMPLETE, a second query re-fetches LD[7] instead of serving empty from cache
    transport.requests.clear()
    drive(
        req_open,
        stages,
        transport=transport,
        store=store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_open),
    )
    assert len(transport.requests) >= 1


def test_drive_multipage_hidrograph_segment_boundary_across_pages_and_midchain_failure(tmp_path) -> None:
    import json

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint
    from rivretrieve._internal.observations import ReceiptMode
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.providers.il_iwa.fetch import IlIwaRequestPlanner
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.store import StoreRoot
    from rivretrieve._internal.transport import (
        TransportFailure,
        TransportFailureCategory,
        TransportFailureReason,
    )
    from tests.test_internal_driver import _provenance

    hg_pkg = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [
                    {"id": "hg3", "name": "הידרוגרף משנה הידרולוגית 2019/2020 ואילך", "datastore_active": True},
                ]
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    hg_fields = [
        "_id",
        "זיהוי תחנה",
        "שנה הידרולוגית",
        "זמן מדידת ספיקה",
        "רום המים (מ')",
        "ספיקה (מ''ק/שנייה)",
        "סוג נתון",
        "סוג זרימה",
        "סוג רשומה",
    ]
    # Segment-boundary duplicate timestamp (06/07/2023 12:40:00) straddles page 0 (offset=0) and page 1 (offset=2)!
    page0 = json.dumps(
        {
            "success": True,
            "result": {
                "total": 3,
                "total_was_estimated": False,
                "fields": [{"id": f, "type": "text"} for f in hg_fields],
                "records": [
                    {
                        "_id": 1,
                        "זיהוי תחנה": 30131,
                        "שנה הידרולוגית": "2022/2023",
                        "זמן מדידת ספיקה": "06/07/2023 12:00:00",
                        "רום המים (מ')": 10.1,
                        "ספיקה (מ''ק/שנייה)": 5.0,
                        "סוג נתון": "משוחזרים",
                        "סוג זרימה": "תקין",
                        "סוג רשומה": "נקודה פנימית",
                    },
                    {
                        "_id": 2,
                        "זיהוי תחנה": 30131,
                        "שנה הידרולוגית": "2022/2023",
                        "זמן מדידת ספיקה": "06/07/2023 12:40:00",
                        "רום המים (מ')": 10.14,
                        "ספיקה (מ''ק/שנייה)": 5.078,
                        "סוג נתון": "משוחזרים",
                        "סוג זרימה": "תקין",
                        "סוג רשומה": "סיום קטע",
                    },
                ],
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    page1 = json.dumps(
        {
            "success": True,
            "result": {
                "total": 3,
                "total_was_estimated": False,
                "fields": [{"id": f, "type": "text"} for f in hg_fields],
                "records": [
                    {
                        "_id": 3,
                        "זיהוי תחנה": 30131,
                        "שנה הידרולוגית": "2022/2023",
                        "זמן מדידת ספיקה": "06/07/2023 12:40:00",
                        "רום המים (מ')": 10.09,
                        "ספיקה (מ''ק/שנייה)": 4.694,
                        "סוג נתון": "מדודים",
                        "סוג זרימה": "תקין",
                        "סוג רשומה": "התחלת קטע",
                    },
                ],
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")

    fail_page1 = False
    truncate_page1 = False

    def handler(req):
        params = req.params or {}
        if req.url.endswith("/package_show"):
            return _ok_response(req, hg_pkg)
        offset = int(params.get("offset", 0))
        if offset == 0:
            return _ok_response(req, page0)
        if fail_page1:
            raise TransportFailure(
                req,
                TransportFailureReason.HTTP_STATUS,
                1,
                status_code=502,
                category=TransportFailureCategory.HTTP_STATUS,
            )
        if truncate_page1:
            # Server returns 0 rows even though total=3 -> must fail closed, not emit partial page0!
            empty_page1 = json.dumps(
                {
                    "success": True,
                    "result": {
                        "total": 3,
                        "total_was_estimated": False,
                        "fields": [{"id": f, "type": "text"} for f in hg_fields],
                        "records": [],
                    },
                },
                ensure_ascii=False,
            ).encode("utf-8")
            return _ok_response(req, empty_page1)
        return _ok_response(req, page1)

    # 1. Happy path: 2 pages shared across BOTH Q and H (1 lookup + 2 pages = 3 requests), NO FatalContractError!
    transport = _StubTransport(handler)
    stages = _stages(IlIwaRequestPlanner(page_size=2))
    req_hg = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("30131",),
        products=(ProductId("hidrograph_event_discharge"), ProductId("hidrograph_event_stage")),
        window=RequestedWindow(WindowEndpoint(2023, 7, 1, 0, 0, 0, 0), WindowEndpoint(2023, 7, 31, 23, 59, 59, 999999)),
    )
    res = drive(
        req_hg,
        stages,
        transport=transport,
        store=StoreRoot(tmp_path / "store_hg_ok"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_hg),
    )
    assert len(transport.requests) == 3
    q_rows = res.canonical_rows.filter(res.canonical_rows["product_id"] == "hidrograph_event_discharge")
    h_rows = res.canonical_rows.filter(res.canonical_rows["product_id"] == "hidrograph_event_stage")
    assert q_rows["value"].to_list() == [pytest.approx(5.0), pytest.approx(5.078), pytest.approx(4.694)]
    assert h_rows["value"].to_list() == [pytest.approx(10.1), pytest.approx(10.14), pytest.approx(10.09)]
    assert any(o.status is OutcomeStatus.SUCCESS for o in res.outcomes)
    assert not any(o.status is OutcomeStatus.FAILED for o in res.outcomes)

    # 2. Mid-chain failure on page 1 -> SANITIZE_AND_UNRESOLVED strips partial page 0 rows!
    fail_page1 = True
    res_fail = drive(
        req_hg,
        stages,
        transport=_StubTransport(handler),
        store=StoreRoot(tmp_path / "store_hg_fail"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_hg),
    )
    assert res_fail.canonical_rows.height == 0
    assert all(o.status in (OutcomeStatus.FAILED, OutcomeStatus.UNRESOLVED) for o in res_fail.outcomes)

    # 3. Truncated page 1 (empty records while total=3) -> SANITIZE_AND_UNRESOLVED with zero partial rows!
    fail_page1 = False
    truncate_page1 = True
    res_trunc = drive(
        req_hg,
        stages,
        transport=_StubTransport(handler),
        store=StoreRoot(tmp_path / "store_hg_trunc"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_hg),
    )
    assert res_trunc.canonical_rows.height == 0
    assert all(o.status is OutcomeStatus.UNRESOLVED for o in res_trunc.outcomes)
    assert any(issue.code == "source.acquisition_incomplete" for issue in res_trunc.issues)

    # 4. Malformed JSON on page 1 -> fails closed cleanly with strictly FAILED and zero partial rows!
    def bad_json_handler(req):
        params = req.params or {}
        if req.url.endswith("/package_show"):
            return _ok_response(req, hg_pkg)
        if int(params.get("offset", 0)) == 0:
            return _ok_response(req, page0)
        return _ok_response(req, b"<html>500 Error</html>")

    res_bad_json = drive(
        req_hg,
        stages,
        transport=_StubTransport(bad_json_handler),
        store=StoreRoot(tmp_path / "store_hg_bad_json"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_hg),
    )
    assert res_bad_json.canonical_rows.height == 0
    assert all(o.status is OutcomeStatus.FAILED for o in res_bad_json.outcomes)
    assert any(issue.code == "source.unsupported_structure" for issue in res_bad_json.issues)


def test_drive_maxdischarge_multi_station_shared_qh_batching(tmp_path) -> None:
    import json

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint
    from rivretrieve._internal.observations import ReceiptMode
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.store import StoreRoot
    from tests.test_internal_driver import _provenance

    mx_pkg = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [
                    {"id": "mx0", "name": "נפחים שנתיים וספיקות מקסימליות בתחנות", "datastore_active": True},
                ]
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    mx_fields = [
        "_id",
        "זיהוי תחנה",
        "שנה הידרולוגית",
        "נפח שנתי (מלמ''ק)",
        "ספיקה מקסימלית (מ''ק/שניה)",
        "תאריך המדידה",
        "שעת המדידה",
        "רום המים (מ')",
        "הערות",
    ]
    mx_body = _ckan_bytes(
        [
            {
                "_id": 1,
                "זיהוי תחנה": 2105,
                "שנה הידרולוגית": "2022/2023",
                "נפח שנתי (מלמ''ק)": 5.0,
                "ספיקה מקסימלית (מ''ק/שניה)": 12.3,
                "תאריך המדידה": "15/01/2023",
                "שעת המדידה": "09:30:00",
                "רום המים (מ')": 1.25,
                "הערות": None,
            },
            {
                "_id": 2,
                "זיהוי תחנה": 31198,
                "שנה הידרולוגית": "2022/2023",
                "נפח שנתי (מלמ''ק)": 0.0,
                "ספיקה מקסימלית (מ''ק/שניה)": 0.0,
                "תאריך המדידה": None,
                "שעת המדידה": None,
                "רום המים (מ')": -212.5,
                "הערות": "יבש",
            },
        ],
        mx_fields,
    )

    def handler(req):
        if req.url.endswith("/package_show"):
            return _ok_response(req, mx_pkg)
        return _ok_response(req, mx_body)

    transport = _StubTransport(handler)
    req_mx = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105", "31198"),
        products=(
            ProductId("maxdischarge_annual_peak_discharge"),
            ProductId("maxdischarge_annual_peak_stage"),
        ),
        window=RequestedWindow(
            WindowEndpoint(2022, 10, 1, 0, 0, 0, 0), WindowEndpoint(2023, 9, 30, 23, 59, 59, 999999)
        ),
    )
    res = drive(
        req_mx,
        _stages(),
        transport=transport,
        store=StoreRoot(tmp_path / "store_mx"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_mx),
    )
    # 1 package_show + 1 batched datastore_search across BOTH stations and BOTH Q+H products = 2 HTTP calls!
    assert len(transport.requests) == 2
    assert res.canonical_rows.height == 4
    assert any(o.status is OutcomeStatus.SUCCESS for o in res.outcomes)
    assert not any(o.status is OutcomeStatus.FAILED for o in res.outcomes)


def test_drive_unrecognized_hebrew_period_label_fails_closed_without_datastore_calls(tmp_path) -> None:
    import json

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint
    from rivretrieve._internal.observations import ReceiptMode
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.store import StoreRoot
    from tests.test_internal_driver import _provenance

    bad_pkg = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [{"id": "bad1", "name": "משהו לא מוכר", "datastore_active": True}],
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")

    transport = _StubTransport(lambda req: _ok_response(req, bad_pkg))
    req_bad = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105",),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(2023, 1, 1, 0, 0, 0, 0), WindowEndpoint(2023, 12, 31, 23, 59, 59, 999999)
        ),
    )
    res = drive(
        req_bad,
        _stages(),
        transport=transport,
        store=StoreRoot(tmp_path / "store_bad"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_bad),
    )
    assert len(transport.requests) == 1  # only package_show; zero datastore_search calls
    assert res.canonical_rows.height == 0
    assert any(o.status is OutcomeStatus.FAILED for o in res.outcomes)
    assert any(issue.code == "source.unsupported_structure" for issue in res.issues)


def test_drive_open_ended_unmeasured_annotations_seal_store_and_stay_non_reusable(tmp_path) -> None:
    import json

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint
    from rivretrieve._internal.observations import ReceiptMode
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.store import StoreRoot
    from tests.test_internal_driver import _provenance

    ld_pkg = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [
                    {"id": "ld7", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_2020 ואילך", "datastore_active": True},
                ]
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    ld_fields = [
        "_id",
        "זיהוי תחנה הידרומטרית",
        "תאריך",
        "נפח יומי (מ''ק)",
        "ספיקה יומית ממוצעת (מ''ק/שניה)",
        "שנה הידרולוגית",
    ]
    mixed_body = _ckan_bytes(
        [
            {
                "_id": 1,
                "זיהוי תחנה הידרומטרית": 30131,
                "תאריך": "01/10/2021",
                "נפח יומי (מ''ק)": None,
                "ספיקה יומית ממוצעת (מ''ק/שניה)": None,
                "שנה הידרולוגית": "2021/2022",
            },
            {
                "_id": 2,
                "זיהוי תחנה הידרומטרית": 30131,
                "תאריך": "02/10/2021",
                "נפח יומי (מ''ק)": 86400.0,
                "ספיקה יומית ממוצעת (מ''ק/שניה)": 1.0,
                "שנה הידרולוגית": "2021/2022",
            },
        ],
        ld_fields,
    )

    transport = _StubTransport(
        lambda req: _ok_response(req, ld_pkg if req.url.endswith("/package_show") else mixed_body)
    )
    store = StoreRoot(tmp_path / "open_unmeasured_store")
    req = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("30131",),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(2021, 10, 1, 0, 0, 0, 0), WindowEndpoint(2021, 10, 5, 23, 59, 59, 999999)
        ),
    )
    res = drive(
        req,
        _stages(),
        transport=transport,
        store=store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req),
    )
    assert res.canonical_rows.height == 1
    assert res.annotations.observation_tables["il_iwa.level_discharge"].unmeasured_count == 1
    assert any(o.status is OutcomeStatus.SUCCESS for o in res.outcomes)
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in res.outcomes)

    # Repeating cache="reuse" on open-ended LD[7] MUST re-fetch (InventoryCompleteness.INCOMPLETE).
    transport.requests.clear()
    drive(
        req,
        _stages(),
        transport=transport,
        store=store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req),
    )
    assert len(transport.requests) >= 1


def test_drive_sibling_resource_failure_isolates_ld6_from_ld7_transport_failure(tmp_path) -> None:
    import json

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint
    from rivretrieve._internal.observations import ReceiptMode
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.store import StoreRoot
    from rivretrieve._internal.transport import (
        TransportFailure,
        TransportFailureCategory,
        TransportFailureReason,
    )
    from tests.test_internal_driver import _provenance

    ld_pkg = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [
                    {"id": "ld6", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_2015 עד 2020", "datastore_active": True},
                    {"id": "ld7", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_2020 ואילך", "datastore_active": True},
                ]
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    ld_fields = [
        "_id",
        "זיהוי תחנה הידרומטרית",
        "תאריך",
        "נפח יומי (מ''ק)",
        "ספיקה יומית ממוצעת (מ''ק/שניה)",
        "שנה הידרולוגית",
    ]
    ld6_body = _ckan_bytes(
        [
            {
                "_id": 1,
                "זיהוי תחנה הידרומטרית": 2105,
                "תאריך": "30/09/2020",
                "נפח יומי (מ''ק)": 43200.0,
                "ספיקה יומית ממוצעת (מ''ק/שניה)": 0.5,
                "שנה הידרולוגית": "2019/2020",
            }
        ],
        ld_fields,
    )

    def handler(req):
        params = req.params or {}
        if req.url.endswith("/package_show"):
            return _ok_response(req, ld_pkg)
        if params.get("resource_id") == "ld6":
            return _ok_response(req, ld6_body)
        raise TransportFailure(
            req,
            TransportFailureReason.HTTP_STATUS,
            1,
            status_code=502,
            category=TransportFailureCategory.HTTP_STATUS,
        )

    store = StoreRoot(tmp_path / "sibling_isolation_store")
    req = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105",),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(2019, 10, 1, 0, 0, 0, 0),
            WindowEndpoint(2022, 9, 30, 23, 59, 59, 999999),
        ),
    )
    res = drive(
        req,
        _stages(),
        transport=_StubTransport(handler),
        store=store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req),
    )
    # LD[6] row must survive intact when sibling resource LD[7] fails with HTTP 502!
    assert res.canonical_rows.height == 1
    assert res.canonical_rows["value"].to_list() == [pytest.approx(0.5)]
    assert any(o.status is OutcomeStatus.SUCCESS for o in res.outcomes)
    assert any(o.status is OutcomeStatus.FAILED for o in res.outcomes)

    # And LD[6]'s closed coverage must already be sealed in StoreRoot (0 new HTTP calls for LD[6]!).
    reuse_transport = _StubTransport(handler)
    req_ld6_only = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105",),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(2019, 10, 1, 0, 0, 0, 0),
            WindowEndpoint(2020, 9, 30, 23, 59, 59, 999999),
        ),
    )
    res_reuse = drive(
        req_ld6_only,
        _stages(),
        transport=reuse_transport,
        store=store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_ld6_only),
    )
    assert len(reuse_transport.requests) == 0
    assert res_reuse.canonical_rows.height == 1


def test_drive_cold_partial_day_level_discharge_preserves_calendar_day(tmp_path) -> None:
    import json

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint
    from rivretrieve._internal.observations import ReceiptMode
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.store import StoreRoot
    from tests.test_internal_driver import _provenance

    ld_pkg = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [
                    {"id": "ld6", "name": "נפחים_יומיים_וספיקה_ממוצעת_בתחנות_2015 עד 2020", "datastore_active": True},
                ]
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    ld_fields = [
        "_id",
        "זיהוי תחנה הידרומטרית",
        "תאריך",
        "נפח יומי (מ''ק)",
        "ספיקה יומית ממוצעת (מ''ק/שניה)",
        "שנה הידרולוגית",
    ]
    ld6_body = _ckan_bytes(
        [
            {
                "_id": 1,
                "זיהוי תחנה הידרומטרית": 2105,
                "תאריך": "30/09/2020",
                "נפח יומי (מ''ק)": 43200.0,
                "ספיקה יומית ממוצעת (מ''ק/שניה)": 0.5,
                "שנה הידרולוגית": "2019/2020",
            }
        ],
        ld_fields,
    )
    req = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105",),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(2020, 9, 30, 12, 0, 0, 0),
            WindowEndpoint(2020, 9, 30, 18, 0, 0, 0),
        ),
    )
    res = drive(
        req,
        _stages(),
        transport=_StubTransport(lambda r: _ok_response(r, ld_pkg if r.url.endswith("/package_show") else ld6_body)),
        store=StoreRoot(tmp_path / "cold_partial_day_store"),
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req),
    )
    assert res.canonical_rows.height == 1
    assert res.canonical_rows["value"].to_list() == [pytest.approx(0.5)]
    assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS]


def test_drive_pagination_cycle_and_non_dict_record_fail_closed(tmp_path) -> None:
    import json
    from datetime import UTC, datetime

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint
    from rivretrieve._internal.observations import ReceiptMode
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.providers.il_iwa.fetch import IlIwaRequestPlanner
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.store import StoreRoot
    from rivretrieve._internal.transport import TransportResponse
    from tests.test_internal_driver import _provenance

    hg_pkg = json.dumps(
        {
            "success": True,
            "result": {
                "resources": [
                    {"id": "hg3", "name": "הידרוגרף משנה הידרולוגית 2019/2020 ואילך", "datastore_active": True},
                ]
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    hg_fields = [
        "_id",
        "זיהוי תחנה",
        "שנה הידרולוגית",
        "זמן מדידת ספיקה",
        "רום המים (מ')",
        "ספיקה (מ''ק/שנייה)",
        "סוג נתון",
        "סוג זרימה",
        "סוג רשומה",
    ]
    page0 = json.dumps(
        {
            "success": True,
            "result": {
                "total": 10,
                "total_was_estimated": False,
                "fields": [{"id": f, "type": "text"} for f in hg_fields],
                "records": [
                    {
                        "_id": 1,
                        "זיהוי תחנה": 30131,
                        "שנה הידרולוגית": "2022/2023",
                        "זמן מדידת ספיקה": "06/07/2023 12:00:00",
                        "רום המים (מ')": 10.1,
                        "ספיקה (מ''ק/שנייה)": 5.0,
                        "סוג נתון": "משוחזרים",
                        "סוג זרימה": "תקין",
                        "סוג רשומה": "נקודה פנימית",
                    },
                    {
                        "_id": 2,
                        "זיהוי תחנה": 30131,
                        "שנה הידרולוגית": "2022/2023",
                        "זמן מדידת ספיקה": "06/07/2023 12:10:00",
                        "רום המים (מ')": 10.2,
                        "ספיקה (מ''ק/שנייה)": 5.1,
                        "סוג נתון": "משוחזרים",
                        "סוג זרימה": "תקין",
                        "סוג רשומה": "נקודה פנימית",
                    },
                ],
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")

    # 1. Cycle detection: server echoes offset=0 on page 2 -> cursor_key repeats -> _on_cycle strips partial rows!
    def cycle_handler(req):
        if req.url.endswith("/package_show"):
            return _ok_response(req, hg_pkg)
        echoed = dict(req.params or {})
        echoed["offset"] = "0"
        return TransportResponse(
            content=page0,
            status_code=200,
            retrieved_at=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
            content_type="application/json; charset=utf-8",
            url=req.url,
            request_parameters=echoed,
        )

    req_hg = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("30131",),
        products=(ProductId("hidrograph_event_discharge"),),
        window=RequestedWindow(WindowEndpoint(2023, 7, 1, 0, 0, 0, 0), WindowEndpoint(2023, 7, 31, 23, 59, 59, 999999)),
    )
    res_cycle = drive(
        req_hg,
        _stages(IlIwaRequestPlanner(page_size=2)),
        transport=_StubTransport(cycle_handler),
        store=StoreRoot(tmp_path / "cycle_store"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_hg),
    )
    assert res_cycle.canonical_rows.height == 0
    assert all(o.status is OutcomeStatus.UNRESOLVED for o in res_cycle.outcomes)
    assert any(issue.code == "source.acquisition_incomplete" for issue in res_cycle.issues)

    # 2. Non-dict record element in CKAN records fails closed with FAILED + source.unsupported_structure
    null_rec_page = json.dumps(
        {
            "success": True,
            "result": {
                "total": 1,
                "total_was_estimated": False,
                "fields": [{"id": f, "type": "text"} for f in hg_fields],
                "records": [None],
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    res_null_rec = drive(
        req_hg,
        _stages(),
        transport=_StubTransport(
            lambda r: _ok_response(r, hg_pkg if r.url.endswith("/package_show") else null_rec_page)
        ),
        store=StoreRoot(tmp_path / "null_rec_store"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_hg),
    )
    assert res_null_rec.canonical_rows.height == 0
    assert all(o.status is OutcomeStatus.FAILED for o in res_null_rec.outcomes)
    assert any(issue.code == "source.unsupported_structure" for issue in res_null_rec.issues)
