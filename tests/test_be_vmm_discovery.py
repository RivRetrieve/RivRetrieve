"""Offline public discovery checks for Belgium (Flanders) Waterinfo VMM (`be_vmm`)."""

from __future__ import annotations

import socket
import subprocess
import sys

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal.providers.be_vmm.series import PRODUCT_SPECS
from rivretrieve._internal.selection import UnknownStationError, _Selection

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def test_be_vmm_offline_discovery_stations_products_metadata_and_predicates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbid_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("be_vmm discovery must not attempt network access")

    monkeypatch.setattr(socket.socket, "connect", forbid_network)
    monkeypatch.setattr(socket.socket, "connect_ex", forbid_network)
    monkeypatch.setattr(socket, "create_connection", forbid_network)

    providers = rr.providers()
    row = providers.filter(pl.col("provider_id") == "be_vmm").row(0, named=True)
    assert row == {
        "provider_id": "be_vmm",
        "required_credentials": [],
        "optional_credentials": [],
        "access": "open",
    }

    products = set(rr.products("be_vmm"))
    assert products == {spec.product_id for spec in PRODUCT_SPECS}
    assert len(products) == 73

    selection = rr.find(provider="be_vmm")
    frame = rr.as_frame(selection)
    assert frame["station_id"].n_unique() == 1333
    assert len(selection.series) == 14_853
    assert len(selection.locations) == 1333
    assert {loc.crs for loc in selection.locations} == {"EPSG:4326"}
    assert all(loc.latitude is not None and loc.longitude is not None for loc in selection.locations)

    # Core and extra station metadata at L01_428 (Gistel/Moerdijkvaart) and ARW06-347 (unreferenced IoT site).
    meta_428 = rr.metadata(rr.find(provider="be_vmm", station="L01_428"), extra=True)
    assert meta_428.height == 1
    row_428 = meta_428.row(0, named=True)
    assert row_428["station_name"] == "Gistel/Moerdijkvaart"
    assert row_428["water_body_name"] == "Moerdijkvaart"
    assert row_428["drainage_area_km2"] == pytest.approx(93.8)
    assert row_428["elevation_m"] is None
    assert row_428["site_no"] == "AOW_LIMNIGRAFEN"
    assert row_428["dataowner"] == "VMM"

    meta_arw = rr.metadata(rr.find(provider="be_vmm", station="ARW06-347"), extra=True).row(0, named=True)
    assert meta_arw["drainage_area_km2"] is None
    assert meta_arw["elevation_m"] is None
    assert meta_arw["site_no"] == "ARW_MPS"

    all_meta = rr.metadata(selection)
    assert all_meta.filter(pl.col("drainage_area_km2").is_not_null()).height == 229
    assert all_meta.filter(pl.col("elevation_m").is_not_null()).height == 0
    assert "elevation_m" not in rr.metadata_fields("be_vmm")["core_column"].drop_nulls().to_list()

    # Physical predicate filtering: aggregated .Abs stage vs unreferenced 15-min RelAbs / historical daily stage.
    daily_stage = rr.find(provider="be_vmm", quantity="stage", frequency="P1D", statistic="mean")
    daily_stage_df = rr.series(daily_stage)
    assert daily_stage_df.height >= 1
    assert set(daily_stage_df["product_id"]) == {
        "stage_daily_mean",
        "stage_upstream_daily_mean",
        "stage_downstream_daily_mean",
        "stage_historical_daily_mean",
    }
    regular_stage = daily_stage_df.filter(pl.col("product_id") != "stage_historical_daily_mean")
    assert regular_stage["vertical_reference"].unique().to_list() == ["above_sea_level"]
    assert regular_stage["vertical_datum"].null_count() == regular_stage.height
    assert regular_stage["day_definition"].unique().to_list() == ["+01:00"]

    hist_stage = daily_stage_df.filter(pl.col("product_id") == "stage_historical_daily_mean")
    assert hist_stage["vertical_reference"].null_count() == hist_stage.height
    assert hist_stage["day_definition"].null_count() == hist_stage.height

    stage_15m = rr.series(rr.find(provider="be_vmm", quantity="stage", frequency="PT15M"))
    assert stage_15m.height >= 1
    assert stage_15m["vertical_reference"].null_count() == stage_15m.height

    # Equivalent ISO 8601 inputs canonicalize identically; legacy frequency aliases raise ValueError.
    hourly_q = rr.find(provider="be_vmm", station="L01_428", quantity="discharge", frequency="PT1H")
    assert hourly_q.series
    assert (
        rr.find(provider="be_vmm", station="L01_428", quantity="discharge", frequency="PT60M").series == hourly_q.series
    )
    with pytest.raises(ValueError, match="Unsupported frequency filter 'daily'"):
        rr.find(provider="be_vmm", station="L01_428", quantity="discharge", frequency="daily")

    # Catalogue identity survives bundle serialization.
    q_daily = rr.find(provider="be_vmm", station="L01_428", quantity="discharge", frequency="P1D", statistic="mean")
    restored = rr.from_bundle(rr.to_bundle(q_daily))
    assert isinstance(restored, _Selection)
    assert restored.known_series == q_daily.known_series
    assert [(s.identity.namespace, s.identity.published_id) for s in restored.series] == [("KiWIS.ts_id", "67032042")]

    # Excluded hydraulic structures, sewer overflows, and non-river stations are absent.
    for excluded_station in ("S01_001_KW", "INVALID999"):
        with pytest.raises(UnknownStationError):
            rr.find(provider="be_vmm", station=excluded_station)

    # Request policy is inspectable offline.
    policy = rr.policy("be_vmm").service("be_vmm.kiwis")
    assert policy.minimum_interval_seconds == pytest.approx(1.0)
    assert policy.max_in_flight == 1

    # Croissant descriptor carries verbatim VMM Modellicentie v1.0 and disclaimer attribution.
    descriptor = rr.describe("be_vmm")
    assert descriptor["license"] == "modellicentie voor gratis hergebruik Vlaanderen v1.0"
    assert (
        descriptor["citation"] == "Bij hergebruik van de data vermeld je steeds als bron de VMM-website "
        "(bv. https://vmm.vlaanderen.be,  https://waterinfo.vlaanderen.be, "
        "www.zonderisgezonder.be ...) waar je de data hebt verkregen."
    )


def test_be_vmm_discovery_keeps_runtime_and_catalogue_build_imports_lazy() -> None:
    code = """
import sys
import rivretrieve as rr
_ = rr.find(provider="be_vmm", station="L01_428")
forbidden = [
    "rivretrieve._internal.providers.be_vmm.fetch",
    "rivretrieve._internal.providers.be_vmm.parse",
    "rivretrieve._internal.providers.be_vmm.config",
    "rivretrieve._internal.providers.be_vmm.catalogue_build",
    "rivretrieve._internal.providers.be_vmm.generate_catalogue",
    "rivretrieve._internal.providers.be_vmm.origins",
]
loaded = [m for m in forbidden if m in sys.modules]
assert not loaded, f"Eagerly imported modules: {loaded}"
"""
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
