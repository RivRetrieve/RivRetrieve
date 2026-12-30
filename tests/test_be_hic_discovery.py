"""Offline public discovery checks for Belgium (Flanders) Waterinfo HIC (``be_hic``)."""

from __future__ import annotations

import socket

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal.providers.be_hic.series import PRODUCT_SPECS
from rivretrieve._internal.selection import UnknownStationError, _Selection

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def test_be_hic_offline_discovery_stations_products_metadata_and_predicates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbid_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("be_hic discovery must not attempt network access")

    monkeypatch.setattr(socket.socket, "connect", forbid_network)
    monkeypatch.setattr(socket.socket, "connect_ex", forbid_network)
    monkeypatch.setattr(socket, "create_connection", forbid_network)

    providers = rr.providers()
    row = providers.filter(pl.col("provider_id") == "be_hic").row(0, named=True)
    assert row == {
        "provider_id": "be_hic",
        "required_credentials": [],
        "optional_credentials": [],
        "access": "open",
    }

    products = set(rr.products("be_hic"))
    assert products == {spec.product_id for spec in PRODUCT_SPECS}
    assert len(products) == 11

    selection = rr.find(provider="be_hic")
    frame = rr.as_frame(selection)
    assert frame["station_id"].n_unique() == 259
    assert len(selection.series) == 893
    assert len(selection.locations) == 259
    assert {loc.crs for loc in selection.locations} == {"EPSG:4326"}
    assert all(loc.latitude is not None and loc.longitude is not None for loc in selection.locations)

    # Metadata checks: CATCHMENT_SIZE placeholder withheld -> drainage_area_km2 is all null.
    all_meta = rr.metadata(selection)
    assert all_meta.height == 259
    assert all_meta["station_name"].null_count() == 0
    assert all_meta["water_body_name"].null_count() == 7
    assert all_meta["drainage_area_km2"].null_count() == 259
    assert all_meta["elevation_m"].null_count() == 259
    assert "drainage_area_km2" not in rr.metadata_fields("be_hic")["core_column"].drop_nulls().to_list()
    assert "elevation_m" not in rr.metadata_fields("be_hic")["core_column"].drop_nulls().to_list()

    meta_dem02 = rr.metadata(rr.find(provider="be_hic", station="dem02a-1066"), extra=True).row(0, named=True)
    assert meta_dem02["station_name"] == "Aarschot Afwaarts/Demer"
    assert meta_dem02["water_body_name"] == "Demer"
    assert meta_dem02["Portal_Bekken"] == "Demerbekken"
    assert meta_dem02["station_gauge_datum"] == "8.5"
    assert meta_dem02["station_gauge_datum_postfix"] == "TAW"

    # Cross-border Dutch Meuse gauge, deduplicated calc gauge, weir-derived gauge, and tidal river gauge.
    assert rr.series(rr.find(provider="be_hic", station="SINT-WL1-1060")).height == 6
    assert rr.series(rr.find(provider="be_hic", station="zes29f-1066"))["product_id"].to_list() == [
        "discharge_daily_mean"
    ]
    assert rr.series(rr.find(provider="be_hic", station="OW023-STRUC-1073"))["product_id"].to_list() == [
        "discharge_high_resolution"
    ]
    antwerp_series = rr.series(rr.find(provider="be_hic", station="zes21a-1066"))
    assert set(antwerp_series["product_id"]) == {
        "stage_tidal_10min",
        "stage_tidal_high_low",
        "stage_tidal_high",
        "stage_tidal_low",
    }
    assert antwerp_series["vertical_reference"].unique().to_list() == ["above_sea_level"]
    assert antwerp_series["vertical_datum"].unique().to_list() == ["TAW"]

    # Catalogue identity survives bundle serialization.
    q_daily = rr.find(provider="be_hic", station="dem02a-1066", quantity="discharge", frequency="P1D", statistic="mean")
    restored = rr.from_bundle(rr.to_bundle(q_daily))
    assert isinstance(restored, _Selection)
    assert restored.known_series == q_daily.known_series
    assert [(s.identity.namespace, s.identity.published_id) for s in restored.series] == [("KiWIS.ts_id", "62312010")]

    # Excluded lab/meteo/non-Table-2 stations.
    for excluded_station in ("WL-H1-SGSK-1119", "dij13a-SF-1066", "plu01a-1066"):
        with pytest.raises(UnknownStationError):
            rr.find(provider="be_hic", station=excluded_station)

    descriptor = rr.describe("be_hic")
    assert descriptor.get("license") is None
