"""Offline unit tests for Belgium (Flanders) Waterinfo HIC (``be_hic``) retrieval planning and parsing."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import polars as pl
import pytest

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    Payload,
    RenderedWindow,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    UnknownOriginReason,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.be_hic.annotations import (
    BE_HIC_QUALITY_SCHEMA,
    BE_HIC_TIDE_SCHEMA,
)
from rivretrieve._internal.providers.be_hic.config import (
    BeHicTimeseriesListCoordinates,
    BeHicTimeseriesValuesCoordinates,
    config,
    window_declarations,
)
from rivretrieve._internal.providers.be_hic.fetch import (
    BeHicRequestPlanner,
    resolve_timeseries_list,
)
from rivretrieve._internal.providers.be_hic.parse import parse
from rivretrieve._internal.providers.be_hic.series import PRODUCT_BY_ID, PRODUCT_SPECS, source_series
from rivretrieve._internal.request_planning import ConsumerNeed
from rivretrieve._internal.source_series import OutcomeStatus, SeriesScope, SeriesWindow
from rivretrieve._internal.time_axis import TimeAxis


def _origin() -> SourceCallOrigin:
    na = UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE)
    return SourceCallOrigin(
        url="https://hicws.vlaanderen.be/KiWIS/KiWIS",
        request_parameters={},
        status_code=200,
        retrieved_at=datetime(2026, 12, 30, 20, 0, tzinfo=UTC),
        content_type="application/json",
        source_path=na,
        query=na,
    )


def _payload(
    station: str,
    product_id: str,
    coords: BeHicTimeseriesListCoordinates | BeHicTimeseriesValuesCoordinates,
    content: bytes,
    start: datetime = datetime(2024, 7, 1),
    end: datetime = datetime(2024, 7, 3, 23, 59, 59),
) -> Payload:
    return Payload(
        source_coordinates=SourceCoordinates(coords),
        station_products=((station, ProductId(product_id)),),
        fetch_window=_make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end)),
        content=content,
        origin=_origin(),
        prerequisite_calls=(),
        acquisition_axis=TimeAxis.UTC,
        acquisition_id="acq-test-1",
        scope=SeriesScope(
            provider_ids=("be_hic",),
            station_ids=(station,),
            product_ids=(product_id,),
        ),
    )


def test_config_window_declarations_and_planner_contracts() -> None:
    cfg = config()
    decls = window_declarations()
    assert cfg.zone.value == "+01:00"
    assert len(cfg.products) == 11

    for spec in PRODUCT_SPECS:
        decl = decls.products[ProductId(spec.product_id)]
        if (spec.frequency is None and not spec.is_cmdtide) or spec.frequency == "PT10M":
            assert decl.granularity == "capped-span"
            assert decl.size == 90
        elif spec.frequency == "PT1H":
            assert decl.granularity == "capped-span"
            assert decl.size == 1825
        else:
            assert decl.granularity == "iso-instant"
            assert decl.size is None

    # Planner skips getTimeseriesList when known_series supplies KiWIS.ts_id, and plans cmdtide Tide Number.
    planner = BeHicRequestPlanner()
    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2024, 7, 1)),
        WindowEndpoint.from_datetime(datetime(2024, 7, 3, 23, 59, 59)),
    )
    rendered = (RenderedWindow(start="2024-06-30T23:00:00Z", stop="2024-07-03T22:59:59Z", bounds=fw),)
    known = source_series("zes21a-1066", "stage_tidal_high", ts_id="53999010", origin="catalogue")
    sw = SeriesWindow(start=datetime(2024, 7, 1), end=datetime(2024, 7, 3, 23, 59, 59), axis=TimeAxis.UTC)
    iv = RequestedInterval(start=datetime(2024, 7, 1), end=datetime(2024, 7, 3, 23, 59, 59))
    need = ConsumerNeed(
        station="zes21a-1066",
        product=ProductId("stage_tidal_high"),
        scope=SeriesScope(provider_ids=("be_hic",), station_ids=("zes21a-1066",), product_ids=("stage_tidal_high",)),
        known_series=(known,),
        interval=iv,
        window=sw,
        fetch_window=fw,
        rendered=rendered,
    )
    assert planner.plan_lookups((need,), cfg) == ()
    plan = planner.plan_observations((need,), {}, cfg)
    assert len(plan.requests) == 1
    params = plan.requests[0].request.params
    assert params["datasource"] == "4"
    assert params["timezone"] == "UTC"
    assert "Tide Number" in params["returnfields"]
    assert "ts_type_name" not in params["md_returnfields"]

    # Uncatalogued need plans a getTimeseriesList lookup with datasource=4.
    uncat_need = ConsumerNeed(
        station="dem02a-1066",
        product=ProductId("discharge_daily_mean"),
        scope=SeriesScope(
            provider_ids=("be_hic",), station_ids=("dem02a-1066",), product_ids=("discharge_daily_mean",)
        ),
        known_series=(),
        interval=iv,
        window=sw,
        fetch_window=fw,
        rendered=rendered,
    )
    lookups = planner.plan_lookups((uncat_need,), cfg)
    assert len(lookups) == 1
    assert lookups[0].request.params["request"] == "getTimeseriesList"
    assert lookups[0].request.params["datasource"] == "4"
    assert lookups[0].request.params["station_no"] == "dem02a-1066"
    assert lookups[0].request.params["ts_name"] == "DagGem"


def test_parse_values_quality_tide_nulls_and_sorting() -> None:
    cfg = config()

    # 1. Daily discharge: UTC 23:00 -> CET 00:00+01:00, unsorted rows sorted, null/-1 preserved.
    daily_body = json.dumps(
        [
            {
                "ts_id": "62312010",
                "ts_name": "DagGem",
                "station_no": "dem02a-1066",
                "parametertype_name": "Q",
                "stationparameter_name": "Q",
                "ts_unitsymbol": "m³/s",
                "columns": "Timestamp,Value,Quality Code,Quality Code Name,Quality Code Description",
                "rows": "2",
                "data": [
                    ["2024-07-01T23:00:00.000Z", None, -1, None, None],
                    [
                        "2024-06-30T23:00:00.000Z",
                        23.97,
                        21,
                        "Mcal_G_1",
                        "Calculated values, based on Good_excellent quality data - 21",
                    ],
                ],
            }
        ]
    ).encode()
    parsed = parse(
        _payload(
            "dem02a-1066",
            "discharge_daily_mean",
            BeHicTimeseriesValuesCoordinates("discharge_daily_mean", ts_id="62312010"),
            daily_body,
        ),
        cfg,
    )
    assert parsed.issues == ()
    assert parsed.rows["time"].to_list() == [datetime(2024, 7, 1, 0, 0), datetime(2024, 7, 2, 0, 0)]
    assert parsed.rows["value"].to_list() == [23.97, None]
    assert parsed.rows["time_zone"].unique().to_list() == ["+01:00"]
    assert list(parsed.annotations.observation_tables.keys()) == [BE_HIC_QUALITY_SCHEMA.schema_id]
    q_rows = parsed.annotations.observation_tables[BE_HIC_QUALITY_SCHEMA.schema_id].rows
    assert q_rows["quality_code"].to_list() == [21, -1]
    assert q_rows["quality_code_name"].to_list() == ["Mcal_G_1", None]
    assert q_rows["measured"].to_list() == [True, True]

    # 2. Tidal cmdtide emits both be_hic.quality and be_hic.tide.
    tide_body = json.dumps(
        [
            {
                "ts_id": "53995010",
                "ts_name": "Pv.HWLW",
                "station_no": "zes21a-1066",
                "parametertype_name": "W",
                "stationparameter_name": "W",
                "ts_unitsymbol": "m",
                "columns": "Timestamp,Value,Quality Code,Quality Code Name,Quality Code Description,Tide Number",
                "rows": "2",
                "data": [
                    ["2024-07-01T04:39:00.000Z", -0.06, 11, "M_G_1", "Good quality - 11", 20240706],
                    ["2024-07-01T10:33:00.000Z", 5.22, 11, "M_G_1", "Good quality - 11", 20240707],
                ],
            }
        ]
    ).encode()
    parsed_tide = parse(
        _payload(
            "zes21a-1066",
            "stage_tidal_high_low",
            BeHicTimeseriesValuesCoordinates("stage_tidal_high_low", ts_id="53995010"),
            tide_body,
        ),
        cfg,
    )
    assert sorted(parsed_tide.annotations.observation_tables.keys()) == [
        BE_HIC_QUALITY_SCHEMA.schema_id,
        BE_HIC_TIDE_SCHEMA.schema_id,
    ]
    t_rows = parsed_tide.annotations.observation_tables[BE_HIC_TIDE_SCHEMA.schema_id].rows
    assert t_rows["tide_number"].to_list() == [20240706, 20240707]

    # 3. Empty data list produces OutcomeStatus.EMPTY with no annotations.
    empty_body = json.dumps(
        [
            {
                "ts_id": "62312010",
                "ts_name": "DagGem",
                "station_no": "dem02a-1066",
                "parametertype_name": "Q",
                "stationparameter_name": "Q",
                "ts_unitsymbol": "m³/s",
                "columns": "Timestamp,Value,Quality Code,Quality Code Name,Quality Code Description",
                "rows": "0",
                "data": [],
            }
        ]
    ).encode()
    parsed_empty = parse(
        _payload(
            "dem02a-1066",
            "discharge_daily_mean",
            BeHicTimeseriesValuesCoordinates("discharge_daily_mean", ts_id="62312010"),
            empty_body,
        ),
        cfg,
    )
    assert parsed_empty.rows.is_empty()
    assert [o.status for o in parsed_empty.outcomes] == [OutcomeStatus.EMPTY]


@pytest.mark.parametrize(
    "bad_body",
    [
        b'{"type":"error","code":"DatasourceError","message":"Too many values"}',
        b"<html><body>HIC-webservices onbereikbaar</body></html>",
        json.dumps(
            [
                {
                    "ts_id": "62312010",
                    "ts_name": "DagGem",
                    "station_no": "dem02a-1066",
                    "parametertype_name": "Q",
                    "stationparameter_name": "Q",
                    "ts_unitsymbol": "m³/s",
                    "columns": "Timestamp,Value,Quality Code,Quality Code Name,Quality Code Description",
                    "rows": "1",
                    "data": [["2024-07-01T12:00:00.000Z", 10.0, 11, "M_G_1", "bad anchor"]],
                }
            ]
        ).encode(),
        json.dumps(
            [
                {
                    "ts_id": "62312010",
                    "ts_name": "DagGem",
                    "station_no": "dem02a-1066",
                    "parametertype_name": "Q",
                    "stationparameter_name": "Q",
                    "ts_unitsymbol": "m³/s",
                    "columns": "Timestamp,Value,Quality Code,Quality Code Name,Quality Code Description",
                    "rows": "2",
                    "data": [
                        ["2024-06-30T23:00:00.000Z", 10.0, 11, "M_G_1", "dup"],
                        ["2024-06-30T23:00:00.000Z", 10.0, 11, "M_G_1", "dup"],
                    ],
                }
            ]
        ).encode(),
    ],
)
def test_parse_isolates_kiwis_errors_nginx_html_and_structural_violations(bad_body: bytes) -> None:
    res = parse(
        _payload(
            "dem02a-1066",
            "discharge_daily_mean",
            BeHicTimeseriesValuesCoordinates("discharge_daily_mean", ts_id="62312010"),
            bad_body,
        ),
        config(),
    )
    assert res.rows.is_empty()
    assert [o.status for o in res.outcomes] == [OutcomeStatus.FAILED]
    assert res.issues[0].code == "source.unsupported_structure"


def test_resolve_timeseries_list_handles_no_matches_dedup_and_parameter_disambiguation() -> None:
    spec_q = PRODUCT_BY_ID["discharge_daily_mean"]
    assert resolve_timeseries_list(b'[["message"], ["No matches."]]', "INVALID", spec_q) is None

    # Deduplicates identical ts_id (zes29f-1066 shared across 156169 & 260592) and ignores other parameters.
    payload = json.dumps(
        [
            ["ts_id", "ts_name", "station_no", "stationparameter_name", "parametertype_name", "ts_unitsymbol"],
            ["83735010", "DagGem", "zes29f-1066", "Q", "Q", "m³/s"],
            ["83735010", "DagGem", "zes29f-1066", "Q", "Q", "m³/s"],
            ["99999010", "DagGem", "zes29f-1066", "H", "H", "m"],
        ]
    ).encode()
    assert resolve_timeseries_list(payload, "zes29f-1066", spec_q) == "83735010"

    # Lookup returning No matches parses cleanly to OutcomeStatus.NO_MATCH.
    no_match = parse(
        _payload(
            "zes21a-1066",
            "discharge_daily_mean",
            BeHicTimeseriesListCoordinates("discharge_daily_mean", "DagGem"),
            b'[["message"], ["No matches."]]',
        ),
        config(),
    )
    assert isinstance(no_match.rows, pl.DataFrame) and no_match.rows.is_empty()
    assert [o.status for o in no_match.outcomes] == [OutcomeStatus.NO_MATCH]
