"""Synthetic unit, driver/store, and parser tests for Belgium (Flanders) Waterinfo VMM (`be_vmm`)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

import polars as pl
import pytest

from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import (
    ObservationRequest,
    Payload,
    ProductWindowDeclarations,
    ProviderConfig,
    RequestedWindow,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.observations import ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.be_vmm.annotations import BE_VMM_QUALITY_SCHEMA
from rivretrieve._internal.providers.be_vmm.config import (
    BeVmmTimeseriesListCoordinates,
    BeVmmTimeseriesValuesCoordinates,
    config,
    window_declarations,
)
from rivretrieve._internal.providers.be_vmm.fetch import BeVmmRequestPlanner
from rivretrieve._internal.providers.be_vmm.parse import parse, resolve_timeseries_list
from rivretrieve._internal.providers.be_vmm.series import PRODUCT_BY_ID, source_series
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.time_axis import TimeAxis
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)
from tests.test_internal_driver import _provenance

_RETRIEVED_AT = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)


@dataclass(frozen=True)
class _BeVmmStages:
    config: ProviderConfig = config()
    window_declarations: ProductWindowDeclarations = window_declarations()
    request_planner: BeVmmRequestPlanner = BeVmmRequestPlanner()
    parse = staticmethod(parse)


def _origin() -> SourceCallOrigin:
    return SourceCallOrigin(
        url="https://download.waterinfo.be/tsmdownload/KiWIS/KiWIS",
        request_parameters=MappingProxyType({}),
        status_code=200,
        content_type="application/json",
        retrieved_at=_RETRIEVED_AT,
        source_path="/tsmdownload/KiWIS/KiWIS",
        query=UnknownOriginFact(),
    )


def _values_block(
    *,
    station_no: str,
    ts_id: str,
    ts_name: str,
    ts_shortname: str,
    pt: str,
    param: str,
    unit: str,
    rows: list[list[object]],
    include_abs: bool = False,
) -> bytes:
    cols = (
        "Timestamp,Value,Absolute Value,Quality Code,Quality Code Name,Quality Code Description"
        if include_abs
        else "Timestamp,Value,Quality Code,Quality Code Name,Quality Code Description"
    )
    payload = [
        {
            "station_no": station_no,
            "station_name": f"Station {station_no}",
            "ts_id": ts_id,
            "ts_name": ts_name,
            "ts_shortname": ts_shortname,
            "stationparameter_name": param,
            "parametertype_name": pt,
            "ts_unitsymbol": unit,
            "rows": str(len(rows)),
            "columns": cols,
            "data": rows,
        }
    ]
    return json.dumps(payload).encode("utf-8")


_DEFAULT_START = WindowEndpoint(2024, 3, 29, 0, 0, 0, 0)
_DEFAULT_END = WindowEndpoint(2024, 4, 2, 0, 0, 0, 0)


def _values_payload(
    station: str,
    product_id: str,
    ts_id: str,
    content: bytes,
    *,
    start: WindowEndpoint = _DEFAULT_START,
    end: WindowEndpoint = _DEFAULT_END,
) -> Payload:
    return Payload(
        station_products=((station, ProductId(product_id)),),
        content=content,
        origin=_origin(),
        source_coordinates=SourceCoordinates(BeVmmTimeseriesValuesCoordinates(product_id, ts_id=ts_id)),
        fetch_window=_make_fetch_window(start, end),
        acquisition_axis=TimeAxis.UTC,
        acquisition_id=f"acq-{station}-{product_id}",
        prerequisite_calls=(),
    )


def test_resolve_timeseries_list_handles_no_matches_and_hourly_priority() -> None:
    spec_h = PRODUCT_BY_ID["stage_hourly"]
    assert resolve_timeseries_list(b'["No matches."]', "MISSING", spec_h) is None

    table = [
        [
            "ts_id",
            "ts_name",
            "ts_shortname",
            "station_no",
            "stationparameter_name",
            "parametertype_name",
            "ts_unitsymbol",
        ],
        ["1001", "P.60", "60m.Cmd.Abs", "L01_428", "H", "H", "m"],
        ["1002", "P.60", "h.Cmd.Abs", "L01_428", "H", "H", "m"],
        ["1003", "P.60", "h.Cmd.P.RelAbs", "L01_428", "H", "H", "m"],
    ]
    assert resolve_timeseries_list(json.dumps(table).encode("utf-8"), "L01_428", spec_h) == "1002"


def test_parse_relabs_uses_absolute_value_and_abs_uses_value() -> None:
    cfg = config()
    # 15m.Cmd.Pv.RelAbs -> reads Absolute Value (column index 2)
    relabs_bytes = _values_block(
        station_no="L05_407",
        ts_id="3374042",
        ts_name="Pv.15",
        ts_shortname="15m.Cmd.Pv.RelAbs",
        pt="H",
        param="H",
        unit="m",
        rows=[["2024-06-30T22:00:00.000Z", 0.106, 14.426, 10, "ExcellentM", "Excellent manual"]],
        include_abs=True,
    )
    res_relabs = parse(_values_payload("L05_407", "stage_15min", "3374042", relabs_bytes), cfg)
    assert res_relabs.issues == ()
    assert res_relabs.rows["value"].to_list() == [pytest.approx(14.426)]
    assert res_relabs.rows["time"].to_list() == [datetime(2024, 6, 30, 23, 0)]
    assert res_relabs.rows["time_zone"].to_list() == ["+01:00"]

    # 15m.Cmd.Pv.Abs -> reads Value (column index 1) even though Absolute Value is requested
    abs_bytes = _values_block(
        station_no="KL08_234",
        ts_id="209273042",
        ts_name="Pv.15",
        ts_shortname="15m.Cmd.Pv.Abs",
        pt="H",
        param="H",
        unit="m",
        rows=[["2026-12-27T23:00:00.000Z", 19.72, None, 100, "GoodExt", "External good"]],
        include_abs=True,
    )
    res_abs = parse(_values_payload("KL08_234", "stage_15min", "209273042", abs_bytes), cfg)
    assert res_abs.issues == ()
    assert res_abs.rows["value"].to_list() == [pytest.approx(19.72)]


def test_parse_ohist_daggem_0100_anchor_and_rejects_wrong_anchor() -> None:
    cfg = config()
    ok_bytes = _values_block(
        station_no="HIS_L_10-2",
        ts_id="28095042",
        ts_name="O.Hist.DagGem",
        ts_shortname="Day.Cmd.His.O",
        pt="H",
        param="H",
        unit="m",
        rows=[["1975-01-01T00:00:00.000Z", 1.52, 220, "Default", "Default quality"]],
    )
    ok = parse(_values_payload("HIS_L_10-2", "stage_historical_daily_mean", "28095042", ok_bytes), cfg)
    assert ok.issues == ()
    assert ok.rows["time"].to_list() == [datetime(1975, 1, 1, 1, 0)]

    bad_bytes = _values_block(
        station_no="HIS_L_10-2",
        ts_id="28095042",
        ts_name="O.Hist.DagGem",
        ts_shortname="Day.Cmd.His.O",
        pt="H",
        param="H",
        unit="m",
        rows=[["1975-01-01T23:00:00.000Z", 1.52, 220, "Default", "Default quality"]],
    )
    bad = parse(_values_payload("HIS_L_10-2", "stage_historical_daily_mean", "28095042", bad_bytes), cfg)
    assert [o.status for o in bad.outcomes] == [OutcomeStatus.FAILED]
    assert [i.code for i in bad.issues] == ["source.unsupported_structure"]


def test_parse_preserves_null_minus1_and_fails_on_malformed_structure() -> None:
    cfg = config()
    gap_bytes = _values_block(
        station_no="L04_00E",
        ts_id="67751042",
        ts_name="DagGem",
        ts_shortname="Day.Mean",
        pt="Q",
        param="Qhis",
        unit="m³/s",
        rows=[
            ["2010-06-14T23:00:00.000Z", None, -1, None, None],
            ["2010-06-15T23:00:00.000Z", 0.45, 30, "GoodM", "Good manual"],
        ],
    )
    res = parse(_values_payload("L04_00E", "discharge_daily_mean", "67751042", gap_bytes), cfg)
    assert res.issues == ()
    assert res.rows["value"].to_list() == [None, pytest.approx(0.45)]
    ann = res.annotations.observation_tables[BE_VMM_QUALITY_SCHEMA.schema_id].rows
    assert ann["quality_code"].to_list() == [-1, 30]
    assert ann["quality_code_name"].to_list() == [None, "GoodM"]

    # Malformed JSON -> FAILED with source.unsupported_structure
    bad = parse(_values_payload("L04_00E", "discharge_daily_mean", "67751042", b"{not-json"), cfg)
    assert [o.status for o in bad.outcomes] == [OutcomeStatus.FAILED]
    assert [i.code for i in bad.issues] == ["source.unsupported_structure"]

    # Lookup malformed JSON -> FAILED with source.unsupported_structure
    lookup_payload = Payload(
        station_products=(("L04_00E", ProductId("discharge_daily_mean")),),
        content=b'{"type": "error", "code": "DatasourceError", "message": "boom"}',
        origin=_origin(),
        source_coordinates=SourceCoordinates(BeVmmTimeseriesListCoordinates("discharge_daily_mean", "DagGem")),
        fetch_window=_make_fetch_window(WindowEndpoint(2024, 1, 1, 0, 0, 0, 0), WindowEndpoint(2024, 1, 2, 0, 0, 0, 0)),
        acquisition_axis=TimeAxis.UTC,
        acquisition_id="lookup-err",
        prerequisite_calls=(),
    )
    bad_lookup = parse(lookup_payload, cfg)
    assert [o.status for o in bad_lookup.outcomes] == [OutcomeStatus.FAILED]
    assert [i.code for i in bad_lookup.issues] == ["source.unsupported_structure"]


def test_driver_window_chunking_partial_failure_isolation_and_cache_reuse(tmp_path: Path) -> None:
    calls: list[dict[str, str]] = []

    class _MockTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            params = dict(request.params or {})
            calls.append(params)
            ts_id = params.get("ts_id")
            if ts_id == "999999":
                raise TransportFailure(
                    request,
                    TransportFailureReason.HTTP_STATUS,
                    1,
                    status_code=503,
                    category=TransportFailureCategory.HTTP_STATUS,
                )
            if ts_id == "67053042":
                # 15-min chunked series: emit one row per chunk safely inside the chunk window
                ts_val = "2023-06-01T00:00:00.000Z" if len(calls) == 1 else "2024-01-15T00:00:00.000Z"
                body = _values_block(
                    station_no="L01_428",
                    ts_id="67053042",
                    ts_name="Pv.15",
                    ts_shortname="15m.Cmd.Pv.RunOff",
                    pt="Q",
                    param="Q",
                    unit="m³/s",
                    rows=[[ts_val, 1.25, 10, "ExcellentM", "Excellent manual"]],
                )
                return TransportResponse(
                    content=body,
                    status_code=200,
                    retrieved_at=_RETRIEVED_AT,
                    content_type="application/json",
                    url=request.url,
                    request_parameters=params,
                )
            body = _values_block(
                station_no="L01_428",
                ts_id="67032042",
                ts_name="DagGem",
                ts_shortname="Day.Mean",
                pt="Q",
                param="Q",
                unit="m³/s",
                rows=[["2024-03-30T23:00:00.000Z", 0.91, 10, "ExcellentM", "Excellent manual"]],
            )
            return TransportResponse(
                content=body,
                status_code=200,
                retrieved_at=_RETRIEVED_AT,
                content_type="application/json",
                url=request.url,
                request_parameters=params,
            )

    transport = _MockTransport()
    # 1. 15-min series spanning 400 days splits into 2 chunks (365d cap)
    known_15m = source_series("L01_428", "discharge_15min", ts_id="67053042", origin="catalogue")
    req_chunk = ObservationRequest(
        provider_id=ProviderId("be_vmm"),
        stations=("L01_428",),
        products=(ProductId("discharge_15min"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2023, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2024, 2, 10)),
        ),
        known_series=(known_15m,),
    )
    res_chunk = drive(
        req_chunk,
        _BeVmmStages(),
        provenance=_provenance(req_chunk),
        receipts=ReceiptMode.INCLUDE,
        transport=transport,
        cache="bypass",
        store=StoreRoot(tmp_path / "chunk-store"),
    )
    assert len(calls) == 2
    assert res_chunk.canonical_rows.height == 2
    assert [o.status for o in res_chunk.outcomes] == [OutcomeStatus.SUCCESS, OutcomeStatus.SUCCESS]

    # 2. Partial failure isolation: good station succeeds while failing station emits FAILED
    calls.clear()
    known_good = source_series("L01_428", "discharge_daily_mean", ts_id="67032042", origin="catalogue")
    known_bad = source_series("L01_429", "discharge_daily_mean", ts_id="999999", origin="catalogue")
    req_mixed = ObservationRequest(
        provider_id=ProviderId("be_vmm"),
        stations=("L01_428", "L01_429"),
        products=(ProductId("discharge_daily_mean"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2024, 3, 31)),
            WindowEndpoint.from_datetime(datetime(2024, 3, 31)),
        ),
        known_series=(known_good, known_bad),
    )
    res_mixed = drive(
        req_mixed,
        _BeVmmStages(),
        provenance=_provenance(req_mixed),
        receipts=ReceiptMode.OMIT,
        transport=transport,
        cache="bypass",
        store=StoreRoot(tmp_path / "mixed-store"),
    )
    assert res_mixed.canonical_rows["station_id"].to_list() == ["L01_428"]
    statuses = {o.station_id: o.status for o in res_mixed.outcomes}
    assert statuses == {"L01_428": OutcomeStatus.SUCCESS, "L01_429": OutcomeStatus.FAILED}

    # 3. Cache reuse serves second call offline; cache refresh re-downloads
    calls.clear()
    cache_store = StoreRoot(tmp_path / "reuse-store")
    req_cache = ObservationRequest(
        provider_id=ProviderId("be_vmm"),
        stations=("L01_428",),
        products=(ProductId("discharge_daily_mean"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2024, 3, 31)),
            WindowEndpoint.from_datetime(datetime(2024, 3, 31)),
        ),
        known_series=(known_good,),
    )
    first = drive(
        req_cache,
        _BeVmmStages(),
        provenance=_provenance(req_cache),
        receipts=ReceiptMode.OMIT,
        transport=transport,
        cache="reuse",
        store=cache_store,
    )
    assert len(calls) == 1
    second = drive(
        req_cache,
        _BeVmmStages(),
        provenance=_provenance(req_cache),
        receipts=ReceiptMode.OMIT,
        transport=transport,
        cache="reuse",
        store=cache_store,
    )
    assert len(calls) == 1
    assert first.canonical_rows.equals(second.canonical_rows)
    third = drive(
        req_cache,
        _BeVmmStages(),
        provenance=_provenance(req_cache),
        receipts=ReceiptMode.OMIT,
        transport=transport,
        cache="refresh",
        store=cache_store,
    )
    assert len(calls) == 2
    assert third.canonical_rows.filter(pl.col("station_id") == "L01_428").height == 1
