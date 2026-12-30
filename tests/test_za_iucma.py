"""Source-independent tests for South Africa (Inkomati-Usuthu) IUCMA Water DSS (`za_iucma`)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal import driver
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.engine import (
    ObservationRequest,
    Payload,
    ProductWindowDeclarations,
    ProviderConfig,
    RequestedWindow,
    SourceCallOrigin,
    SourceCoordinates,
    StopConvention,
    UnknownOriginFact,
    WindowEndpoint,
    WindowGranularity,
    WindowRenderingVocabulary,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.za_iucma import config as za_config
from rivretrieve._internal.providers.za_iucma import fetch as za_fetch
from rivretrieve._internal.providers.za_iucma import generate_catalogue as za_gen
from rivretrieve._internal.providers.za_iucma import origins as za_origins
from rivretrieve._internal.providers.za_iucma import parse as za_parse
from rivretrieve._internal.providers.za_iucma import plugin as za_plugin
from rivretrieve._internal.providers.za_iucma import series as za_series
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceState,
    InventoryCompleteness,
    OutcomeStatus,
)
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)
from tests.test_internal_driver import _provenance

_UUID_DWS = "d3773432-d71a-459b-bf1a-df1a6feab380"
_UUID_ZED = "ae073da3-eb82-4321-bb69-35d01a44ae75"
_UUID_MRG = "81b46c3f-a3fe-4dca-91cf-694b8512020f"


def _make_payload(
    *,
    station: str = "X1H001",
    product: str = "discharge_12min_dws",
    variant: str = "dws_realtime",
    ts_uuid: str = _UUID_DWS,
    content: bytes,
    start: str = "2026-11-15T00:00:00",
    end: str = "2026-11-15T23:59:59",
) -> Payload:
    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime.fromisoformat(start)),
        WindowEndpoint.from_datetime(datetime.fromisoformat(end)),
    )
    origin = SourceCallOrigin(
        za_fetch.WATERDSS_DATATABLE_URL,
        {"timeseries_id": ts_uuid},
        200,
        datetime(2026, 12, 30, 20, 0, tzinfo=UTC),
        "application/json",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    return Payload(
        SourceCoordinates(za_config.ZaIucmaCoordinates(product_id=product, variant=variant)),  # type: ignore[arg-type]
        ((station, ProductId(product)),),
        fw,
        content,
        origin,
        (),
    )


def _sample_v2_row(
    ts: str,
    value: float | None,
    *,
    unit: str = "m^3/s",
    mtype: str = "Discharge",
) -> dict[str, object]:
    return {
        "id": "row-1",
        "date_time": ts,
        "value": value,
        "comment": "",
        "measurement_unit": unit,
        "measurement_type": mtype,
        "measurement_name": "X1H001 - Komati at Hooggenoeg (m3|sec)",
        "group_name": "Inkomati",
        "datasource_name": "X1H001 - Komati at Hooggenoeg (m3|sec)",
        "timeseries_value_status": 0,
        "timeseries_value_validated": False,
        "timeseries_value_approved": False,
        "timeseries_value_committed": True,
        "timeseries_value_locked": True,
    }


def test_wkt_multipoint_and_srid_conversions() -> None:
    row = {"geometry": "MULTIPOINT((30.99761 -26.03616))", "srid": 4326}
    assert za_origins.WKT_MULTIPOINT_CONVERSION.apply(
        "longitude", za_origins.NativeColumn("geometry"), row
    ) == pytest.approx(30.99761)
    assert za_origins.WKT_MULTIPOINT_CONVERSION.apply(
        "latitude", za_origins.NativeColumn("geometry"), row
    ) == pytest.approx(-26.03616)
    assert za_origins.SRID_TO_EPSG_CONVERSION.apply("crs", za_origins.NativeColumn("srid"), row) == "EPSG:4326"

    with pytest.raises(ValueError, match="Invalid WKT MULTIPOINT"):
        za_origins.parse_wkt_multipoint("POINT(30.99 -26.03)", "latitude")
    with pytest.raises(ValueError, match="Unsupported IUCMA Water DSS srid"):
        za_origins.SRID_TO_EPSG_CONVERSION.apply("crs", za_origins.NativeColumn("srid"), {"srid": 3857})


def test_station_native_table_filters_out_of_scope_and_empty_merged_placeholder() -> None:
    flow_gauges = [
        {
            "id": "669c9210-f466-4152-97cf-8d4f640a395c",
            "feature_id": "X1H001",
            "feature_name": "Komati at Hooggenoeg",
            "geometry": "MULTIPOINT((30.99761 -26.03616))",
            "srid": 4326,
            "timeseries_feature_link": "[]",
        },
        {
            "id": "11111111-1111-1111-1111-111111111111",
            "feature_id": "X3H023",
            "feature_name": "Sabie at Emmet",
            "geometry": "MULTIPOINT((31.02830 -25.03089))",
            "srid": 4326,
            "timeseries_feature_link": "[]",
        },
    ]
    jstree = [
        {"id": "g_dws", "parent": "#", "text": "DWS Real-time", "type": "group"},
        {"id": "g_dws_f", "parent": "g_dws", "text": "Flows", "type": "group"},
        {"id": "g_dws_ink", "parent": "g_dws_f", "text": "Inkomati", "type": "group"},
        {
            "id": _UUID_DWS,
            "parent": "g_dws_ink",
            "text": "X1H001 - Komati at Hooggenoeg (m3|sec)",
            "type": "timeseries",
            "data": {"timeseries_unit": "m^3/s"},
        },
        {"id": "g_zed", "parent": "#", "text": "Zednet Real-time", "type": "group"},
        {"id": "g_zed_f", "parent": "g_zed", "text": "Flows", "type": "group"},
        {"id": "g_zed_ink", "parent": "g_zed_f", "text": "Inkomati", "type": "group"},
        {"id": "g_zed_proc", "parent": "g_zed_ink", "text": "Processed", "type": "group"},
        {"id": "g_zed_ss", "parent": "g_zed_f", "text": "Sabie-Sand", "type": "group"},
        {
            "id": _UUID_ZED,
            "parent": "g_zed_ink",
            "text": "X1H001 - Komati at Hooggenoeg (m3|sec)",
            "type": "timeseries",
            "data": {"timeseries_unit": "m^3/s"},
        },
        {
            "id": "5b2c0f9d-7316-4402-b7ee-755e721c386b",
            "parent": "g_zed_proc",
            "text": "X1H001 - Komati at Hooggenoeg [72 hr Mov Av.] (m3|sec)",
            "type": "timeseries",
            "data": {"timeseries_unit": "m^3/s"},
        },
        {
            "id": "22222222-2222-2222-2222-222222222222",
            "parent": "g_zed_ss",
            "text": "X3H023 - Sabie at Emmet (m3|sec)",
            "type": "timeseries",
            "data": {"timeseries_unit": "m^3/s"},
        },
        {"id": "g_mrg", "parent": "#", "text": "MergedTS", "type": "group"},
        {"id": "g_mrg_f", "parent": "g_mrg", "text": "Flow", "type": "group"},
        {"id": "g_mrg_ink", "parent": "g_mrg_f", "text": "Inkomati", "type": "group"},
        {"id": "g_mrg_ss", "parent": "g_mrg_f", "text": "Sabie-Sand", "type": "group"},
        {
            "id": _UUID_MRG,
            "parent": "g_mrg_ink",
            "text": "X1H001 - Komati at Hooggenoeg (m3|sec)",
            "type": "timeseries",
            "data": {"timeseries_unit": "m^3/s"},
        },
        # Empty placeholder node (timeseries_unit={}) must be excluded from merged_daily_uuid
        {
            "id": "caf26df1-fe1c-4328-97cc-b09120830855",
            "parent": "g_mrg_ss",
            "text": "X3H023 - Sabie at Emmet (m3|sec)",
            "type": "timeseries",
            "data": {"timeseries_unit": {}},
        },
        # Out-of-scope treaty minimum flow must be ignored
        {"id": "g_im", "parent": "#", "text": "Inco Maputo", "type": "group"},
        {"id": "g_im_f", "parent": "g_im", "text": "Flows", "type": "group"},
        {"id": "g_im_m", "parent": "g_im_f", "text": "Minimum", "type": "group"},
        {
            "id": "33333333-3333-3333-3333-333333333333",
            "parent": "g_im_m",
            "text": "X1H001 - Komati [Minimum Flow] (m3|sec)",
            "type": "timeseries",
            "data": {"timeseries_unit": "m^3/s"},
        },
    ]

    native = za_gen.station_native_table(
        flow_gauges,
        jstree,
        retrieved_at=RetrievedAt(datetime(2026, 12, 30, 20, 0, tzinfo=UTC)),
    )
    rows = {r["feature_id"]: r for r in native.data.to_dicts()}
    assert set(rows) == {"X1H001", "X3H023"}
    assert rows["X1H001"]["sub_basin"] == "Inkomati"
    assert rows["X1H001"]["dws_realtime_uuid"] == _UUID_DWS
    assert rows["X1H001"]["zednet_realtime_uuid"] == _UUID_ZED
    assert rows["X1H001"]["merged_daily_uuid"] == _UUID_MRG
    assert rows["X3H023"]["sub_basin"] == "Sabie-Sand"
    assert rows["X3H023"]["zednet_realtime_uuid"] == "22222222-2222-2222-2222-222222222222"
    assert rows["X3H023"]["merged_daily_uuid"] is None


def test_series_physical_facts_and_window_declarations() -> None:
    dws_facts = za_series.physical_facts("discharge_12min_dws")
    zed_facts = za_series.physical_facts("discharge_12min_zednet")
    mrg_facts = za_series.physical_facts("discharge_daily_merged")

    assert dws_facts is za_series.physical_facts("discharge_12min_dws")
    for f in (dws_facts, zed_facts):
        assert f.quantity.value == "discharge"
        assert f.source_unit.value == "m^3/s"
        assert f.normalized_unit == "m3/s"
        assert f.frequency.value == "PT12M"
        assert f.statistic.value == "instantaneous"
        assert f.time_zone.value == "+02:00"
        assert f.timestamp_anchor.value == "measurement_time"
        assert f.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
        assert f.label_time is None

    assert mrg_facts.frequency.value == "P1D"
    assert mrg_facts.statistic.value == "mean"
    assert mrg_facts.time_zone.value == "+02:00"
    assert mrg_facts.day_definition.state is EvidenceState.NOT_ESTABLISHED
    assert mrg_facts.timestamp_anchor.state is EvidenceState.NOT_ESTABLISHED
    assert mrg_facts.label_time == "00:00"
    assert mrg_facts.clipping_axis is ClippingAxis.CALENDAR_DATE

    s_dws = za_series.source_series("X1H001", "discharge_12min_dws", _UUID_DWS)
    s_zed = za_series.source_series("X1H001", "discharge_12min_zednet", _UUID_ZED)
    assert s_dws.series_id != s_zed.series_id
    assert s_dws.variant == "dws_realtime"
    assert s_zed.variant == "zednet_realtime"
    assert s_dws.identity.published_id == _UUID_DWS

    decls = za_config.window_declarations().products
    assert decls[ProductId("discharge_12min_dws")].granularity == WindowGranularity("capped-span")
    assert decls[ProductId("discharge_12min_dws")].size == 90
    assert decls[ProductId("discharge_12min_dws")].rendering is WindowRenderingVocabulary.ISO_INSTANT
    assert decls[ProductId("discharge_12min_dws")].stop_convention is StopConvention.INCLUSIVE
    assert decls[ProductId("discharge_12min_dws")].render_zone == "+02:00"
    assert decls[ProductId("discharge_daily_merged")].size == 3650


def test_parse_valid_nulls_sorting_empty_and_malformed_payloads() -> None:
    cfg = za_config.config()
    uuids = {
        ("X1H001", "discharge_12min_dws"): _UUID_DWS,
        ("X1H001", "discharge_daily_merged"): _UUID_MRG,
    }

    # Valid with out-of-order timestamps + explicit null row
    body = json.dumps(
        [
            _sample_v2_row("2026-11-15T02:12:00", 9.62),
            _sample_v2_row("2026-11-15T02:00:00", None),
            _sample_v2_row("2026-11-15T02:24:00", 9.65),
        ]
    ).encode("utf-8")
    parsed = za_parse.parse(_make_payload(content=body), cfg, series_uuids=uuids)
    assert parsed.outcomes[0].status is OutcomeStatus.SUCCESS
    assert parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE
    assert parsed.rows["time"].to_list() == [
        datetime(2026, 11, 15, 2, 0),
        datetime(2026, 11, 15, 2, 12),
        datetime(2026, 11, 15, 2, 24),
    ]
    assert parsed.rows["value"].to_list() == [None, 9.62, 9.65]
    assert parsed.rows["time_zone"].to_list() == ["+02:00", "+02:00", "+02:00"]

    # Empty JSON array -> OutcomeStatus.EMPTY, COMPLETE inventory
    empty_parsed = za_parse.parse(_make_payload(content=b"[]"), cfg, series_uuids=uuids)
    assert empty_parsed.rows.is_empty()
    assert empty_parsed.outcomes[0].status is OutcomeStatus.EMPTY
    assert empty_parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE

    # Malformed payloads -> OutcomeStatus.FAILED with source.unsupported_structure
    bad_cases = [
        b"<html>500 Error</html>",
        b"{}",
        json.dumps([_sample_v2_row("2026-11-15T02:00:00", 1.0, unit="m")]).encode(),
        json.dumps([_sample_v2_row("2026-11-15T02:00:00", 1.0, mtype="Level")]).encode(),
        json.dumps([_sample_v2_row("2026-11-15T02:00:00Z", 1.0)]).encode(),
        json.dumps([_sample_v2_row("2026-11-15T02:00:00", True)]).encode(),  # type: ignore[arg-type]
        json.dumps([_sample_v2_row("2026-11-15T02:00:00", 1.0), _sample_v2_row("2026-11-15T02:00:00", 2.0)]).encode(),
    ]
    for bad in bad_cases:
        failed = za_parse.parse(_make_payload(content=bad), cfg, series_uuids=uuids)
        assert failed.outcomes[0].status is OutcomeStatus.FAILED
        assert failed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
        assert any(i.code == "source.unsupported_structure" for i in failed.issues)

    # Daily non-midnight timestamp rejected
    bad_daily = json.dumps([_sample_v2_row("2020-01-01T12:00:00", 1.257)]).encode()
    failed_daily = za_parse.parse(
        _make_payload(
            product="discharge_daily_merged",
            variant="merged_daily",
            ts_uuid=_UUID_MRG,
            content=bad_daily,
        ),
        cfg,
        series_uuids=uuids,
    )
    assert failed_daily.outcomes[0].status is OutcomeStatus.FAILED
    assert any(i.code == "source.unsupported_structure" for i in failed_daily.issues)


def test_driver_parallel_variants_failure_isolation_and_cache_reuse(tmp_path: Path) -> None:
    uuids = {
        ("X1H001", "discharge_12min_dws"): _UUID_DWS,
        ("X1H001", "discharge_12min_zednet"): _UUID_ZED,
    }
    calls: list[TransportRequest] = []

    class _FakeTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            calls.append(request)
            tid = (request.params or {}).get("timeseries_id")
            if tid == _UUID_DWS:
                payload = json.dumps(
                    [
                        _sample_v2_row("2026-11-15T02:00:00", 9.475),
                        _sample_v2_row("2026-11-15T02:12:00", 9.62),
                    ]
                ).encode("utf-8")
                return TransportResponse(
                    content=payload,
                    status_code=200,
                    retrieved_at=datetime(2026, 12, 30, 20, 0, tzinfo=UTC),
                    content_type="application/json; charset=utf-8",
                    url=request.url,
                    request_parameters=dict(request.params or {}),
                )
            raise TransportFailure(
                request,
                TransportFailureReason.HTTP_STATUS,
                1,
                status_code=500,
            )

    class _Stages:
        config: ProviderConfig = za_config.config()
        window_declarations: ProductWindowDeclarations = za_config.window_declarations()
        request_planner = za_fetch.ZaIucmaRequestPlanner(series_uuids=uuids)
        parse = staticmethod(lambda payload, cfg: za_parse.parse(payload, cfg, series_uuids=uuids))

    store = StoreRoot(tmp_path / "store")
    req = ObservationRequest(
        provider_id=ProviderId("za_iucma"),
        stations=("X1H001",),
        products=(ProductId("discharge_12min_dws"), ProductId("discharge_12min_zednet")),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 11, 15, 2, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 11, 15, 2, 12)),
        ),
    )
    result = driver.drive(
        req,
        _Stages(),
        provenance=_provenance(req),
        transport=_FakeTransport(),
        cache="reuse",
        store=store,
    )
    assert result.canonical_rows.height == 2
    assert result.canonical_rows["product_id"].unique().to_list() == ["discharge_12min_dws"]
    assert result.canonical_rows["value"].to_list() == pytest.approx([9.475, 9.62])
    assert any(i.severity == "error" for i in result.issues)
    assert len(calls) == 2

    # Second call for the succeeded product must serve completely offline from cache
    req_dws = ObservationRequest(
        provider_id=ProviderId("za_iucma"),
        stations=("X1H001",),
        products=(ProductId("discharge_12min_dws"),),
        window=req.window,
    )

    class _OfflineTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            raise AssertionError(f"Unexpected network call on cached interval: {request}")

    reused = driver.drive(
        req_dws,
        _Stages(),
        provenance=_provenance(req_dws),
        transport=_OfflineTransport(),
        cache="reuse",
        store=store,
    )
    assert reused.canonical_rows["value"].to_list() == pytest.approx([9.475, 9.62])


def test_packaged_za_iucma_catalogue_discovery_and_metadata() -> None:
    sel = rr.find(provider="za_iucma")
    frame = rr.as_frame(sel)
    assert frame.height == 100
    assert frame["station_id"].n_unique() == 48
    counts = dict(frame.group_by("product_id").len().iter_rows())
    assert counts == {
        "discharge_12min_dws": 40,
        "discharge_12min_zednet": 31,
        "discharge_daily_merged": 29,
    }

    meta = rr.metadata(rr.find(provider="za_iucma", station="X3H001"), extra=True).row(0, named=True)
    assert meta["station_name"] == "Sabie at Sabie"
    assert meta["sub_basin"] == "Sabie-Sand"
    assert meta["water_body_name"] is None
    assert meta["drainage_area_km2"] is None
    assert meta["elevation_m"] is None
    assert meta["crs"] == "EPSG:4326"

    desc = rr.describe("za_iucma")
    assert desc["name"] == "rivretrieve-za_iucma-catalogue"
    prov = rr.provenance("za_iucma")
    assert prov.header.provider_id == "za_iucma"
    assert za_plugin.PLUGIN.countries == ("ZAF",)
    assert za_plugin.PLUGIN.required_credentials == ()
