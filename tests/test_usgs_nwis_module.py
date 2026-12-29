from __future__ import annotations

import polars as pl

import rivretrieve as rr
from rivretrieve._internal.providers.plugin import load_native_plugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.providers.us_usgs.config import config, window_declarations
from rivretrieve._internal.providers.us_usgs.fetch import UsUsgsRequestPlanner
from rivretrieve._internal.providers.us_usgs.parse import parse
from tests._catalogue import catalogue_path, catalogue_reader, provider_info

plugin = load_native_plugin("us_usgs", eager_stages=True)
assert isinstance(plugin.observations, LiveStages)
stages = plugin.observations.stages


def test_us_usgs_in_providers_list() -> None:
    assert "us_usgs" in rr.providers().get_column("provider_id").to_list()


def test_us_usgs_declares_the_engine_stage_contract() -> None:
    assert stages.config is config()
    assert stages.window_declarations is window_declarations()
    assert isinstance(stages.request_planner, UsUsgsRequestPlanner)
    assert not hasattr(stages, "fetch")
    assert len(stages.request_planner._monitoring_locations) == 29_625
    assert stages.request_planner._monitoring_locations["07374000"] == "USGS-07374000"
    assert stages.parse is parse
    assert stages.observation_source == "live"


def test_us_usgs_stations_offline() -> None:
    result = catalogue_reader("us_usgs").read_stations()
    assert result.data.height == 29_625
    assert set(result.data["crs"].unique()) == {"EPSG:4326", "unknown"}


def test_us_usgs_products_offline() -> None:
    result = catalogue_reader("us_usgs").read_products()
    assert result.data.height == 6
    product_ids = set(result.data["product_id"].to_list())
    assert product_ids == {
        "discharge_daily_mean",
        "discharge_instantaneous",
        "stage_daily_mean",
        "stage_daily_max",
        "stage_daily_min",
        "stage_instantaneous",
    }


def test_us_usgs_station_products_offline() -> None:
    result = catalogue_reader("us_usgs").read_station_products()
    assert result.data.height == 177_750
    assert "unknown" not in set(result.data["availability"].cast(str))
    assert result.data.filter(pl.col("availability") == "available").height == 63_469
    assert result.data["published_record_start_date"].null_count() == 177_750
    assert result.data["published_record_end_date"].null_count() == 177_750
    missing = result.data.filter((pl.col("station_id") == "04208504") & (pl.col("product_id") == "stage_instantaneous"))
    assert missing["availability"].item() == "unavailable"
    assert missing["availability_reason"].item() == "No matching series in the complete modern metadata snapshot"


def test_us_usgs_info() -> None:
    info = provider_info("us_usgs")
    assert info.provider_id == "us_usgs"
    assert "USGS" in info.name or "Geological Survey" in info.name
    assert info.catalogue_version == "2026-11-03"


def test_us_usgs_declared_catalogue_path_exists() -> None:
    assert catalogue_path("us_usgs").exists()
    assert (catalogue_path("us_usgs") / "provider.json").exists()
    assert (catalogue_path("us_usgs") / "stations.parquet").exists()
    assert (catalogue_path("us_usgs") / "products.parquet").exists()
    assert (catalogue_path("us_usgs") / "station_products.parquet").exists()


def test_us_usgs_station_fields() -> None:
    result = catalogue_reader("us_usgs").read_stations()
    df = result.data
    assert "station_id" in df.columns
    assert "latitude" in df.columns
    assert "longitude" in df.columns
    assert "crs" in df.columns
    row = df.filter(df["station_id"] == "07374000")
    assert row.height == 1
    assert row["crs"][0] == "EPSG:4326"
    assert abs(row["latitude"][0] - 30.44) < 0.1
