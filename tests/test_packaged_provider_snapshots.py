"""Independent expectations for approved packaged provider snapshots."""

from __future__ import annotations

from datetime import date

import pytest

from rivretrieve._internal.issues import ObservationsUnavailableError
from rivretrieve._internal.registry import ProviderRegistry
from tests._catalogue import catalogue_reader


def test_catalogue_only_registration_refuses_observation_retrieval() -> None:
    registry = ProviderRegistry()
    handle = registry.register("lt_lhmt", catalogue_reader("lt_lhmt").artifact)
    with pytest.raises(ObservationsUnavailableError, match="lt_lhmt"):
        handle.observations(stations="unused", products="unused", start=None, end=None)


def test_nve_packaged_snapshot_retains_availability_states() -> None:
    station_products = catalogue_reader("no_nve").read_station_products().data
    assert station_products.height == 44_118
    assert set(station_products["availability"].cast(str)) == {"available", "unavailable"}


def test_lithuanian_packaged_snapshot_preserves_declared_scope() -> None:
    catalogue = catalogue_reader("lt_lhmt").artifact
    assert catalogue.stations.height == 97
    assert catalogue.products.height == 2
    assert set(catalogue.products["product_id"]) == {"discharge_daily_mean", "stage_daily_mean"}
    assert catalogue.station_products.height == 194
    assert set(catalogue.station_products["availability"].cast(str)) == {"unknown"}
    station_ids = catalogue.stations["station_id"].to_list()
    assert station_ids == sorted(station_ids)
    assert catalogue.stations.columns == ["provider_id", "station_id", "latitude", "longitude", "crs"]
    assert catalogue.stations["crs"].unique().to_list() == ["EPSG:4326"]
    assert catalogue.provider_info["provider_id"] == "lt_lhmt"
    assert catalogue.provider_info["catalogue_version"] == "2026-08-01"
    assert catalogue.station_products["last_catalogue_check"].unique().to_list() == [date(2026, 8, 1)]
    assert not catalogue.provider_info["live_stations"]
    assert not catalogue.provider_info["live_products"]
    assert not catalogue.provider_info["live_station_products"]
