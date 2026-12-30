"""Public API integration tests for Belgium (Flanders) Waterinfo VMM (`be_vmm`)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.providers.be_vmm.annotations import BE_VMM_QUALITY_SCHEMA
from rivretrieve._internal.providers.be_vmm.series import PRODUCT_BY_ID
from rivretrieve._internal.selection import _Selection
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

_RETRIEVED_AT = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)


def _select_products(station: str, *products: str) -> _Selection:
    selected = rr.find(provider="be_vmm", station=station)
    series_ids = rr.as_frame(selected).filter(pl.col("product_id").is_in(products))["series_id"].to_list()
    assert len(series_ids) == len(products)
    picked = rr.pick(selected, series_id=series_ids)
    assert isinstance(picked, _Selection)
    return picked


@pytest.mark.parametrize(
    ("station", "product_id", "ts_shortname", "raw_unit", "expected_unit", "rows", "expected_val"),
    [
        (
            "L01_428",
            "discharge_daily_mean",
            "Day.Mean",
            "m³/s",
            "m3/s",
            [["2024-03-30T23:00:00.000Z", 0.91, 10, "ExcellentM", "Excellent manual"]],
            0.91,
        ),
        (
            "L05_407",
            "stage_15min",
            "15m.Cmd.Pv.RelAbs",
            "m",
            "m",
            [["2024-03-30T23:00:00.000Z", 0.106, 14.426, 10, "ExcellentM", "Excellent manual"]],
            14.426,
        ),
        (
            "IMC_687010",
            "water_temperature_daily_mean",
            "Day.Mean",
            "°C",
            "degC",
            [["2024-03-30T23:00:00.000Z", 11.4, 130, "GoodA", "Good automatic"]],
            11.4,
        ),
    ],
)
def test_public_fetch_end_to_end_series_id_parity_annotations_and_provenance(
    monkeypatch: pytest.MonkeyPatch,
    station: str,
    product_id: str,
    ts_shortname: str,
    raw_unit: str,
    expected_unit: str,
    rows: list[list[object]],
    expected_val: float,
) -> None:
    selection = _select_products(station, product_id)
    cat_frame = rr.series(selection)
    cat_series_id = cat_frame["series_id"][0]
    cat_facts_id = cat_frame["facts_id"][0]
    ts_id = selection.series[0].identity.published_id
    assert ts_id is not None
    spec = PRODUCT_BY_ID[product_id]
    cols = (
        "Timestamp,Value,Absolute Value,Quality Code,Quality Code Name,Quality Code Description"
        if spec.reads_absolute_value_column
        else "Timestamp,Value,Quality Code,Quality Code Name,Quality Code Description"
    )

    class _MockClient:
        def send(self, request: TransportRequest) -> TransportResponse:
            params = dict(request.params or {})
            assert params["datasource"] == "1"
            assert params["request"] == "getTimeseriesValues"
            assert params["timezone"] == "UTC"
            assert params["ts_id"] == ts_id
            payload = [
                {
                    "station_no": station,
                    "station_name": station,
                    "ts_id": ts_id,
                    "ts_name": spec.native_id,
                    "ts_shortname": ts_shortname,
                    "stationparameter_name": spec.stationparameter_names[0],
                    "parametertype_name": spec.parametertype_name,
                    "ts_unitsymbol": raw_unit,
                    "rows": str(len(rows)),
                    "columns": cols,
                    "data": rows,
                }
            ]
            return TransportResponse(
                content=json.dumps(payload).encode("utf-8"),
                status_code=200,
                retrieved_at=_RETRIEVED_AT,
                content_type="application/json",
                url=request.url,
                request_parameters=params,
            )

    monkeypatch.setattr(discovery, "HttpClient", _MockClient)
    result = rr.fetch(selection, start="2024-03-31", end="2024-03-31", cache="bypass")
    assert result.issues == ()
    assert result.data["series_id"].to_list() == [cat_series_id]
    assert result.data["facts_id"].to_list() == [cat_facts_id]
    assert result.data["unit"].to_list() == [expected_unit]
    assert result.data["value"].to_list() == [pytest.approx(expected_val)]
    assert result.data["time_zone"].to_list() == ["+01:00"]

    assert result.provenance.license == "modellicentie voor gratis hergebruik Vlaanderen v1.0"
    assert (
        result.provenance.citation == "Bij hergebruik van de data vermeld je steeds als bron de VMM-website "
        "(bv. https://vmm.vlaanderen.be,  https://waterinfo.vlaanderen.be, "
        "www.zonderisgezonder.be ...) waar je de data hebt verkregen."
    )

    ann_meta = rr.annotations(result)
    assert ann_meta["schema"].unique().to_list() == [BE_VMM_QUALITY_SCHEMA.schema_id]
    annotated = result.to_polars(annotations=True)
    assert {"quality_code", "quality_code_name", "quality_code_description"} <= set(annotated.columns)
    assert rr.to_utc(result).data["time_zone"].to_list() == ["+00:00"]


def test_public_fetch_isolates_failed_station_alongside_success(monkeypatch: pytest.MonkeyPatch) -> None:
    sel = rr.find(
        provider="be_vmm",
        station=["L01_428", "L01_491"],
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    ts_by_station = {s.station_id: s.identity.published_id for s in sel.series}

    class _PartialClient:
        def send(self, request: TransportRequest) -> TransportResponse:
            params = dict(request.params or {})
            if params["ts_id"] == ts_by_station["L01_491"]:
                raise TransportFailure(
                    request,
                    TransportFailureReason.HTTP_STATUS,
                    1,
                    status_code=503,
                    category=TransportFailureCategory.HTTP_STATUS,
                )
            payload = [
                {
                    "station_no": "L01_428",
                    "station_name": "Gistel/Moerdijkvaart",
                    "ts_id": ts_by_station["L01_428"],
                    "ts_name": "DagGem",
                    "ts_shortname": "Day.Mean",
                    "stationparameter_name": "Q",
                    "parametertype_name": "Q",
                    "ts_unitsymbol": "m³/s",
                    "rows": "1",
                    "columns": "Timestamp,Value,Quality Code,Quality Code Name,Quality Code Description",
                    "data": [["2024-03-30T23:00:00.000Z", 0.91, 10, "ExcellentM", "Excellent manual"]],
                }
            ]
            return TransportResponse(
                content=json.dumps(payload).encode("utf-8"),
                status_code=200,
                retrieved_at=_RETRIEVED_AT,
                content_type="application/json",
                url=request.url,
                request_parameters=params,
            )

    monkeypatch.setattr(discovery, "HttpClient", _PartialClient)
    result = rr.fetch(sel, start="2024-03-31", end="2024-03-31", cache="bypass", on_issue="ignore")
    assert result.data["station_id"].to_list() == ["L01_428"]
    assert any(issue.severity == "error" for issue in result.issues)
