"""Unit and contract tests for Italy (Piedmont) ARPA Piemonte MeteoIdro (``it_piemonte``)."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from types import MappingProxyType

import pytest

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    UnknownOriginReason,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.it_piemonte.config import (
    ItPiemonteDailyCoordinates,
    ItPiemonteFloraCoordinates,
    ItPiemonteMonthlyCoordinates,
    ItPiemonteRealtimeCoordinates,
    config,
    window_declarations,
)
from rivretrieve._internal.providers.it_piemonte.fetch import (
    SERVICE_FLORA,
    SERVICE_METEOIDRO,
    SERVICE_REALTIME,
    ItPiemonteRequestPlanner,
)
from rivretrieve._internal.providers.it_piemonte.parse import (
    ItPiemonteStationCodeEntry,
    parse,
    parse_group,
)
from rivretrieve._internal.providers.it_piemonte.series import (
    PRODUCT_SPECS,
    SPECS_BY_PRODUCT_ID,
    diversion_role_for,
    id9_to_station_id,
    product_physical_facts,
    station_id_to_id9,
    validate_station_id,
)
from rivretrieve._internal.request_planning import ConsumerNeed
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceState,
    InventoryCompleteness,
    OutcomeStatus,
    SeriesScope,
    SeriesWindow,
    TimeAxis,
)


def _fw(start: datetime, end: datetime) -> FetchWindow:
    return _make_fetch_window(
        WindowEndpoint(start.year, start.month, start.day, start.hour, start.minute, start.second, 0),
        WindowEndpoint(end.year, end.month, end.day, end.hour, end.minute, end.second, 0),
    )


def _make_need(station_id: str, product_id: str, start: datetime, end: datetime) -> ConsumerNeed:
    return ConsumerNeed(
        station=station_id,
        product=ProductId(product_id),
        scope=SeriesScope(provider_ids=("it_piemonte",), station_ids=(station_id,), product_ids=(product_id,)),
        known_series=(),
        interval=RequestedInterval(start=start, end=end),
        window=SeriesWindow(start=start, end=end, axis=TimeAxis.NATIVE),
        fetch_window=_fw(start, end),
        rendered=(),
    )


def _make_payload(
    station_id: str,
    products: tuple[str, ...],
    body: object,
    coords: object,
    *,
    start: datetime = datetime(2024, 6, 1),
    end: datetime = datetime(2024, 6, 2),
) -> Payload:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    return Payload(
        source_coordinates=SourceCoordinates(coords),
        station_products=tuple((station_id, ProductId(p)) for p in products),
        fetch_window=_fw(start, end),
        content=raw,
        origin=SourceCallOrigin(
            url="https://example.invalid/test",
            request_parameters={"data_min": start.date().isoformat(), "data_max": end.date().isoformat()},
            status_code=200,
            retrieved_at=datetime(2026, 12, 18, 8, 0, tzinfo=UTC),
            content_type="application/json",
            source_path=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            query=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
        ),
        prerequisite_calls=(),
        acquisition_axis=TimeAxis.NATIVE,
        acquisition_id="test-acq",
    )


def test_station_id_validation_and_id9_roundtrip() -> None:
    assert validate_station_id("PIE-001034-700") == "PIE-001034-700"
    assert station_id_to_id9("PIE-001034-700") == "001034700"
    assert id9_to_station_id("001034700") == "PIE-001034-700"
    for bad in ("PIE-1034-700", "001034700", "PIE-001034-700'; DROP", ""):
        with pytest.raises(FatalContractError):
            validate_station_id(bad)
    for bad_id9 in ("00103470", "PIE001034", "0010347001", "abc"):
        with pytest.raises(FatalContractError):
            id9_to_station_id(bad_id9)


def test_declaration_import_stays_lazy() -> None:
    code = (
        "import sys; "
        "import rivretrieve._internal.providers.it_piemonte.declaration as d; "
        "assert d.declaration.required_credentials == (); "
        "loaded = [m for m in sys.modules if 'it_piemonte.' in m]; "
        "assert loaded == ['rivretrieve._internal.providers.it_piemonte.declaration'], loaded"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_physical_facts_and_window_declarations() -> None:
    assert len(PRODUCT_SPECS) == 25
    stage_facts = product_physical_facts(SPECS_BY_PRODUCT_ID["stage_daily"])
    assert stage_facts.statistic.state is EvidenceState.NOT_ESTABLISHED
    assert stage_facts.temporal_support.state is EvidenceState.NOT_ESTABLISHED
    assert stage_facts.time_zone.state is EvidenceState.NOT_ESTABLISHED
    assert stage_facts.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert stage_facts.vertical_reference.value == "gauge_zero"

    q_facts = product_physical_facts(SPECS_BY_PRODUCT_ID["discharge_daily_mean"])
    assert q_facts.statistic.value == "mean"
    assert q_facts.temporal_support.value == "interval"
    assert q_facts.day_definition.state is EvidenceState.NOT_ESTABLISHED

    rt_facts = product_physical_facts(SPECS_BY_PRODUCT_ID["stage_hourly_realtime"])
    assert rt_facts.time_zone.value == "+00:00"
    assert rt_facts.statistic.value == "instantaneous"
    assert rt_facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP

    flora_facts = product_physical_facts(SPECS_BY_PRODUCT_ID["discharge_annual_peak"])
    assert flora_facts.frequency.value == "P1Y"
    assert flora_facts.statistic.value == "max"
    assert flora_facts.temporal_support.value == "calendar_year"
    assert flora_facts.timestamp_anchor.value == "start"
    assert flora_facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP

    decls = window_declarations().products
    assert decls[ProductId("discharge_daily_mean")].size == 366
    assert decls[ProductId("stage_hourly_realtime")].granularity == "none"
    assert decls[ProductId("discharge_monthly_mean")].granularity == "none"
    assert decls[ProductId("discharge_annual_peak")].granularity == "none"


def test_diversion_role_classification() -> None:
    assert diversion_role_for("PIE-018107-700", SPECS_BY_PRODUCT_ID["discharge_daily_mean"]) == "river_net_of_diversion"
    assert diversion_role_for("PIE-018107-700", SPECS_BY_PRODUCT_ID["discharge_canal_daily_mean"]) == "diversion_canal"
    assert (
        diversion_role_for("PIE-018107-700", SPECS_BY_PRODUCT_ID["discharge_natural_daily_mean"])
        == "natural_reconstructed_sum"
    )
    assert diversion_role_for("PIE-001058-900", SPECS_BY_PRODUCT_ID["discharge_daily_mean"]) == "standard"


def test_parse_daily_annotations_nulls_and_undocumented_flags() -> None:
    body = {
        "count": 2,
        "next": None,
        "previous": None,
        "results": [
            {
                "data": "2024-06-01",
                "fk_id_punto_misura_idro": "https://utility.arpa.piemonte.it/meteoidro/punti_misura_idro/PIE-018107-700/",
                "livellomedio": None,
                "livellomedio1": 1.1,
                "lclasse": "M0x",
                "portatamedia": 54.9,
                "portatamedia1": 10.0,
                "portatamediat": 64.9,
                "pclasse": "MEx0",
            },
            {
                "data": "2024-06-02",
                "fk_id_punto_misura_idro": "https://utility.arpa.piemonte.it/meteoidro/punti_misura_idro/PIE-018107-700/",
                "livellomedio": 1.8,
                "livellomedio1": None,
                "lclasse": "MN*",
                "portatamedia": None,
                "portatamedia1": None,
                "portatamediat": None,
                "pclasse": "M0A0",
            },
        ],
    }
    coords = ItPiemonteDailyCoordinates(column="portatamedia", product_id="discharge_daily_mean")
    p_q = _make_payload("PIE-018107-700", ("discharge_daily_mean",), body, coords)
    p_h = _make_payload(
        "PIE-018107-700",
        ("stage_daily",),
        body,
        ItPiemonteDailyCoordinates(column="livellomedio", product_id="stage_daily"),
    )
    entry = ItPiemonteStationCodeEntry(station_code="S1", gauge_zero_m=100.0, has_datum_shift_note=True)
    res = parse_group(
        p_q,
        {
            ("PIE-018107-700", ProductId("discharge_daily_mean")): p_q,
            ("PIE-018107-700", ProductId("stage_daily")): p_h,
        },
        config(),
        station_codes=MappingProxyType({"PIE-018107-700": entry}),
    )
    q_parsed = res[("PIE-018107-700", ProductId("discharge_daily_mean"))]
    assert q_parsed.issues == ()
    assert q_parsed.rows["value"].to_list() == [54.9, None]
    q_ann = q_parsed.annotations.observation_tables["it_piemonte.daily_observations"].rows
    assert q_ann["source_class"].to_list() == ["MEx0", "M0A0"]
    assert q_ann["validation_level"].to_list() == ["M", "M"]
    assert q_ann["value_flag"].to_list() == ["E", "0"]
    assert q_ann["reconstructed_without_stage"].to_list() == [True, None]

    h_ann = (
        res[("PIE-018107-700", ProductId("stage_daily"))]
        .annotations.observation_tables["it_piemonte.daily_observations"]
        .rows
    )
    assert h_ann["value_flag"].to_list() == ["0", "N"]
    assert h_ann["reconstructed_without_stage"].to_list() == [None, None]


def test_parse_rejects_wrong_station_duplicates_and_arcgis_error() -> None:
    cfg = config()
    bad_fk = _make_payload(
        "PIE-001058-900",
        ("discharge_daily_mean",),
        {
            "count": 1,
            "next": None,
            "results": [
                {
                    "data": "2024-06-01",
                    "fk_id_punto_misura_idro": "https://utility.arpa.piemonte.it/meteoidro/punti_misura_idro/PIE-999999-900/",
                    "portatamedia": 1.0,
                }
            ],
        },
        ItPiemonteDailyCoordinates(column="portatamedia", product_id="discharge_daily_mean"),
    )
    r_fk = parse(bad_fk, cfg)
    assert r_fk.outcomes[0].status is OutcomeStatus.FAILED
    assert r_fk.issues[0].code == "source.unsupported_structure"

    dup_date = _make_payload(
        "PIE-001058-900",
        ("discharge_daily_mean",),
        {
            "count": 2,
            "next": None,
            "results": [
                {"data": "2024-06-01", "fk_id_punto_misura_idro": ".../PIE-001058-900/", "portatamedia": 1.0},
                {"data": "2024-06-01", "fk_id_punto_misura_idro": ".../PIE-001058-900/", "portatamedia": 2.0},
            ],
        },
        ItPiemonteDailyCoordinates(column="portatamedia", product_id="discharge_daily_mean"),
    )
    assert parse(dup_date, cfg).outcomes[0].status is OutcomeStatus.FAILED

    bad_rt = _make_payload(
        "PIE-001034-700",
        ("stage_hourly_realtime",),
        {"properties": {"sensor": "009999999", "idro": {}}},
        ItPiemonteRealtimeCoordinates(),
    )
    assert parse(bad_rt, cfg).outcomes[0].status is OutcomeStatus.FAILED

    arcgis_err = _make_payload(
        "PIE-001058-900",
        ("discharge_annual_peak",),
        {"error": {"code": 400, "message": "Unable to complete operation."}},
        ItPiemonteFloraCoordinates(),
    )
    assert parse(arcgis_err, cfg).outcomes[0].status is OutcomeStatus.FAILED


def test_realtime_rolling_bounds_and_live_gauge_zero_override() -> None:
    payload = _make_payload(
        "PIE-001034-700",
        ("stage_hourly_realtime",),
        {
            "properties": {
                "sensor": "001034700",
                "zero_hydrometric": 182.5,
                "idro": {
                    "2026-12-12T00:00": {"value": 1.1, "valid_type": "OK", "flag_type": "0"},
                    "2026-12-12T01:00": {"value": None, "valid_type": "OK", "flag_type": "0"},
                },
            }
        },
        ItPiemonteRealtimeCoordinates(),
        start=datetime(2026, 12, 1, 0, 0),
        end=datetime(2026, 12, 15, 0, 0),
    )
    parsed = parse(
        payload,
        config(),
        station_codes=MappingProxyType({"PIE-001034-700": ItPiemonteStationCodeEntry(gauge_zero_m=180.0)}),
    )
    assert parsed.issues == ()
    assert parsed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert parsed.rows["value"].to_list() == [1.1, None]
    assert parsed.rows["time_zone"].to_list() == ["+00:00", "+00:00"]
    assert len(parsed.outcomes) == 3
    assert parsed.outcomes[0].status is OutcomeStatus.SUCCESS
    assert parsed.outcomes[0].coverage == "observations"
    assert parsed.outcomes[1].status is OutcomeStatus.UNRESOLVED
    assert parsed.outcomes[1].window.end < parsed.outcomes[0].window.start
    assert parsed.outcomes[2].status is OutcomeStatus.UNRESOLVED
    assert parsed.outcomes[2].window.start > parsed.outcomes[0].window.end
    sann = parsed.annotations.series_tables["it_piemonte.series"].rows.row(0, named=True)
    assert sann["gauge_zero_m"] == pytest.approx(182.5)


def test_monthly_stepper_refuses_second_page_to_prevent_drift() -> None:
    planner = ItPiemonteRequestPlanner()
    start, end = datetime(2020, 1, 1), datetime(2020, 12, 31)
    need_m = _make_need("PIE-001058-900", "discharge_monthly_mean", start, end)
    need_y = _make_need("PIE-001058-900", "discharge_annual_mean", start, end)
    plan = planner.plan_observations((need_m, need_y), {}, config())
    assert len(plan.requests) == 1
    req = plan.requests[0]
    assert req.service_id == SERVICE_METEOIDRO
    assert req.pagination is not None

    paginated = _make_payload(
        "PIE-001058-900",
        ("discharge_monthly_mean", "discharge_annual_mean"),
        {"count": 400, "next": "https://utility.arpa.piemonte.it/meteoidro/dati_mensili_idro/?page=2", "results": []},
        ItPiemonteMonthlyCoordinates(
            id_parametro="PORTATA", id_aggregazione=53, is_annual=False, product_id="discharge_monthly_mean"
        ),
        start=start,
        end=end,
    )
    step = req.pagination.step_page(paginated, req.consumers, config())
    assert step.stop_reason is not None
    assert "exceeded one page" in step.stop_reason
    assert step.issues[0].code == "source.unsupported_structure"
    assert step.interpretations == {}


def test_planner_assigns_distinct_service_ids() -> None:
    planner = ItPiemonteRequestPlanner()
    start, end = datetime(2026, 12, 1), datetime(2026, 12, 10)
    needs = (
        _make_need("PIE-001034-700", "stage_hourly_realtime", start, end),
        _make_need("PIE-001034-700", "discharge_annual_peak", start, end),
    )
    plan = planner.plan_observations(needs, {}, config())
    assert {r.service_id for r in plan.requests} == {SERVICE_REALTIME, SERVICE_FLORA}
