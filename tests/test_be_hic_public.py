"""Public Belgium (Flanders) Waterinfo HIC (``be_hic``) retrieval, annotations, and isolation tests."""

from __future__ import annotations

import json
import warnings
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.discovery import EmptySelectionError
from rivretrieve._internal.issues import IssuePolicyError
from rivretrieve._internal.observations import ObservationResult
from rivretrieve._internal.providers.be_hic.annotations import (
    BE_HIC_QUALITY_SCHEMA,
    BE_HIC_TIDE_SCHEMA,
)
from rivretrieve._internal.providers.be_hic.series import PRODUCT_BY_ID, PRODUCT_SPECS
from rivretrieve._internal.selection import UnknownStationError, _Selection
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

_RETRIEVED_AT = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)

_PRODUCT_STATION: dict[str, str] = {
    "discharge_daily_mean": "dem02a-1066",
    "discharge_hourly_mean": "dem02a-1066",
    "discharge_high_resolution": "dem02a-1066",
    "stage_daily_mean": "dem02a-1066",
    "stage_hourly_mean": "dem02a-1066",
    "stage_high_resolution": "dem02a-1066",
    "stage_tidal_10min": "zes21a-1066",
    "stage_tidal_high_low": "zes21a-1066",
    "stage_tidal_high": "zes21a-1066",
    "stage_tidal_low": "zes21a-1066",
    "water_temperature_high_resolution": "den02a-SF-1066",
}

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _select_products(station: str, *products: str) -> _Selection:
    selected = rr.find(provider="be_hic", station=station)
    series_ids = rr.as_frame(selected).filter(pl.col("product_id").is_in(products))["series_id"].to_list()
    assert len(series_ids) == len(products)
    picked = rr.pick(selected, series_id=series_ids)
    assert isinstance(picked, _Selection)
    return picked


def _raise_http_failure(request: TransportRequest, status_code: int = 502) -> NoReturn:
    raise TransportFailure(
        request,
        TransportFailureReason.HTTP_STATUS,
        1,
        status_code=status_code,
        category=TransportFailureCategory.HTTP_STATUS,
    )


def _kiwis_response(
    request: TransportRequest,
    *,
    ts_id: str,
    ts_name: str,
    station_no: str,
    parametertype_name: str,
    param_name: str,
    unitsymbol: str,
    rows: Sequence[Sequence[object]],
    include_tide: bool = False,
    status_code: int = 200,
) -> TransportResponse:
    cols = "Timestamp,Value,Quality Code,Quality Code Name,Quality Code Description"
    if include_tide:
        cols += ",Tide Number"
    payload = [
        {
            "ts_id": ts_id,
            "ts_name": ts_name,
            "station_no": station_no,
            "stationparameter_name": param_name,
            "parametertype_name": parametertype_name,
            "ts_unitsymbol": unitsymbol,
            "columns": cols,
            "rows": str(len(rows)),
            "data": rows,
        }
    ]
    return TransportResponse(
        content=json.dumps(payload).encode("utf-8"),
        status_code=status_code,
        retrieved_at=_RETRIEVED_AT,
        content_type="application/json",
        url=request.url,
        request_parameters=dict(request.params or {}),
    )


@pytest.mark.parametrize(
    ("station", "product_id", "raw_unit", "expected_unit", "raw_value", "expected_value"),
    [
        ("dem02a-1066", "discharge_daily_mean", "m³/s", "m3/s", 23.97, 23.97),
        ("dem02a-1066", "stage_daily_mean", "m", "m", 10.34, 10.34),
        ("zes21a-1066", "stage_tidal_10min", "m", "m", 3.49, 3.49),
        ("den02a-SF-1066", "water_temperature_high_resolution", "°C", "degC", 22.2, 22.2),
    ],
)
def test_public_fetch_picked_by_catalogue_series_id_returns_matching_rows(
    monkeypatch: pytest.MonkeyPatch,
    station: str,
    product_id: str,
    raw_unit: str,
    expected_unit: str,
    raw_value: float,
    expected_value: float,
) -> None:
    selection = _select_products(station, product_id)
    cat_frame = rr.series(selection)
    assert cat_frame.height == 1
    cat_series_id = cat_frame["series_id"][0]
    cat_facts_id = cat_frame["facts_id"][0]
    ts_id = selection.series[0].identity.published_id
    assert ts_id is not None
    spec = PRODUCT_BY_ID[product_id]

    class _ParityTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            params = dict(request.params or {})
            assert params["request"] == "getTimeseriesValues"
            assert params["datasource"] == "4"
            assert params["timezone"] == "UTC"
            assert params["ts_id"] == ts_id
            return _kiwis_response(
                request,
                ts_id=ts_id,
                ts_name=spec.native_id,
                station_no=station,
                parametertype_name=spec.parametertype_name,
                param_name=spec.stationparameter_names[0],
                unitsymbol=raw_unit,
                rows=[["2025-12-31T23:00:00.000Z", raw_value, 11, "M_G_1", "Good quality - 11"]],
                include_tide=spec.is_cmdtide,
            )

    monkeypatch.setattr(discovery, "HttpClient", _ParityTransport)

    picked = rr.pick(selection, series_id=[cat_series_id])
    assert isinstance(picked, _Selection)
    result = rr.fetch(picked, start="2026-01-01", end="2026-01-01T23:59:59", cache="bypass")
    assert [issue.code for issue in result.issues] == ["provenance.license_not_established"]
    assert result.data.height == 1
    assert result.data["series_id"].to_list() == [cat_series_id]
    assert result.data["facts_id"].to_list() == [cat_facts_id]
    assert result.data["unit"].to_list() == [expected_unit]
    assert result.data["time_zone"].to_list() == ["+01:00"]
    assert result.data["time"].to_list() == [datetime(2026, 1, 1, 0, 0)]
    assert result.data["value"].to_list() == [pytest.approx(expected_value)]
    assert [o.status for o in result.outcomes] == [OutcomeStatus.SUCCESS]


def test_public_all_11_products_annotations_utc_provenance_and_bundle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    all_sel = rr.find(provider="be_hic")
    selected_series_ids: list[str] = []
    ts_meta: dict[str, tuple[str, str, str, str, str, str, bool]] = {}
    for spec in PRODUCT_SPECS:
        station = _PRODUCT_STATION[spec.product_id]
        matches = [s for s in all_sel.series if s.station_id == station and s.product_id == spec.product_id]
        assert len(matches) == 1
        item = matches[0]
        assert item.identity.published_id is not None
        selected_series_ids.append(item.series_id)
        ts_meta[item.identity.published_id] = (
            spec.product_id,
            station,
            spec.native_id,
            spec.parametertype_name,
            spec.stationparameter_names[0],
            spec.source_unit,
            spec.is_cmdtide,
        )

    picked = rr.pick(all_sel, series_id=selected_series_ids)
    assert isinstance(picked, _Selection)
    assert len(picked.series) == 11

    class _All11Transport:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, request: TransportRequest) -> TransportResponse:
            self.calls += 1
            params = dict(request.params or {})
            ts_id = str(params["ts_id"])
            pid, station, native_id, ptype, pname, unit, is_tide = ts_meta[ts_id]
            if pid == "stage_tidal_high_low":
                row: list[object] = ["2023-12-31T23:00:00.000Z", None, -1, None, None, 20240101]
            elif is_tide:
                row = ["2023-12-31T23:00:00.000Z", 5.22, 11, "M_G_1", "Good quality - 11", 20240101]
            elif unit == "°C":
                row = ["2023-12-31T23:00:00.000Z", 12.5, 11, "M_G_1", "Good quality - 11"]
            else:
                row = ["2023-12-31T23:00:00.000Z", 21.4, 21, "Mcal_G_1", "Calculated good - 21"]
            return _kiwis_response(
                request,
                ts_id=ts_id,
                ts_name=native_id,
                station_no=station,
                parametertype_name=ptype,
                param_name=pname,
                unitsymbol=unit,
                rows=[row],
                include_tide=is_tide,
            )

    transport = _All11Transport()
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    result = rr.fetch(picked, start="2024-01-01", end="2024-01-01T23:59:59", cache="bypass", receipts=True)
    assert transport.calls == 11
    assert [issue.code for issue in result.issues] == ["provenance.license_not_established"]
    assert result.data.height == 11
    assert set(result.data["unit"]) == {"m3/s", "m", "degC"}

    ann_catalog = rr.annotations(result)
    assert set(ann_catalog["schema"].unique().to_list()) == {
        BE_HIC_QUALITY_SCHEMA.schema_id,
        BE_HIC_TIDE_SCHEMA.schema_id,
    }
    q_df = rr.annotations(result, schema=BE_HIC_QUALITY_SCHEMA.schema_id)
    assert q_df.height == 11
    assert q_df.filter(pl.col("quality_code") == -1).height == 1
    t_df = rr.annotations(result, schema=BE_HIC_TIDE_SCHEMA.schema_id)
    assert t_df.height == 3
    assert t_df["tide_number"].unique().to_list() == [20240101]

    utc_result = rr.to_utc(result)
    assert utc_result.data["time_zone"].unique().to_list() == ["+00:00"]
    assert utc_result.data["time"].unique().to_list() == [datetime(2023, 12, 31, 23, 0)]

    restored = rr.from_bundle(rr.to_bundle(result))
    assert isinstance(restored, ObservationResult)
    assert_frame_equal(restored.data, result.data)
    assert_frame_equal(rr.annotations(restored, schema=BE_HIC_QUALITY_SCHEMA.schema_id), q_df)
    assert_frame_equal(rr.annotations(restored, schema=BE_HIC_TIDE_SCHEMA.schema_id), t_df)


def test_public_failure_isolation_cache_reuse_and_closed_failures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    selected = _select_products("dem02a-1066", "discharge_daily_mean", "stage_daily_mean")
    q_ts_id = next(s.identity.published_id for s in selected.series if s.product_id == "discharge_daily_mean")
    assert q_ts_id is not None

    class _FaultTransport:
        def __init__(self) -> None:
            self.fail_all_code: int | None = None
            self.return_empty: bool = False

        def send(self, request: TransportRequest) -> TransportResponse:
            if self.fail_all_code is not None:
                _raise_http_failure(request, self.fail_all_code)
            params = dict(request.params or {})
            if self.return_empty:
                return _kiwis_response(
                    request,
                    ts_id=q_ts_id,
                    ts_name="DagGem",
                    station_no="dem02a-1066",
                    parametertype_name="Q",
                    param_name="Q",
                    unitsymbol="m³/s",
                    rows=[],
                )
            if params["ts_id"] == q_ts_id:
                return _kiwis_response(
                    request,
                    ts_id=q_ts_id,
                    ts_name="DagGem",
                    station_no="dem02a-1066",
                    parametertype_name="Q",
                    param_name="Q",
                    unitsymbol="m³/s",
                    rows=[["2023-12-31T23:00:00.000Z", 18.2, 21, "Mcal_G_1", "Calculated good - 21"]],
                )
            _raise_http_failure(request, 502)

    fault = _FaultTransport()
    monkeypatch.setattr(discovery, "HttpClient", lambda: fault)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        partial = rr.fetch(selected, start="2024-01-01", end="2024-01-01", cache="reuse", on_issue="warn")
    assert caught
    assert partial.data["product_id"].to_list() == ["discharge_daily_mean"]
    assert {o.product_id: o.status for o in partial.outcomes} == {
        "discharge_daily_mean": OutcomeStatus.SUCCESS,
        "stage_daily_mean": OutcomeStatus.FAILED,
    }

    q_only = _select_products("dem02a-1066", "discharge_daily_mean")
    fault.fail_all_code = 502
    with pytest.raises(IssuePolicyError):
        rr.fetch(q_only, start="2024-01-01", end="2024-01-01", cache="refresh", on_issue="raise")
    retained = rr.fetch(q_only, start="2024-01-01", end="2024-01-01", cache="refresh", on_issue="ignore")
    assert retained.data["value"].to_list() == pytest.approx([18.2])

    fault.fail_all_code = None
    fault.return_empty = True
    empty_res = rr.fetch(q_only, start="2035-01-01", end="2035-01-02", cache="bypass")
    assert empty_res.data.is_empty()
    assert [o.status for o in empty_res.outcomes] == [OutcomeStatus.EMPTY]

    monkeypatch.setattr(discovery, "HttpClient", lambda: pytest.fail("closed failure must not touch network"))
    empty_tz = rr.find(provider="be_hic", station="dem02a-1066", time_zone="Europe/Brussels")
    with pytest.raises(EmptySelectionError, match="be_hic"):
        rr.fetch(empty_tz, start="2024-01-01", end="2024-01-01")
    for excluded in ("WL-H1-SGSK-1119", "plu01a-1066"):
        with pytest.raises(UnknownStationError):
            rr.find(provider="be_hic", station=excluded)
