"""Verify packaged Bavaria LfU GKD Bayern (``de_bayern``) catalogue counts, metadata partitions, and series claims."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact

_CATALOGUE_DIR = Path(__file__).resolve().parents[1] / "src/rivretrieve/_internal/providers/de_bayern/catalogue"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def test_de_bayern_packaged_catalogue_counts_and_exclusions() -> None:
    artifact = load_packaged_catalogue_artifact(_CATALOGUE_DIR, on_issue="raise")
    stations = artifact.stations
    products = artifact.products
    pairs = artifact.station_products

    assert stations.height == 593
    assert products.height == 12
    assert pairs.height == 4_944
    assert stations.filter(pl.col("crs") == "EPSG:4326").height == 593
    assert pairs.filter(pl.col("availability") == "available").height == 4_944

    # Defensive exclusions: v="S" flood-retention/lake-stage gauges and dl!='2' gauges must not appear
    for excluded in ("11606353", "13134055", "11402770"):
        assert stations.filter(pl.col("station_id") == excluded).height == 0

    # Station 15201001 has dl!='2' on Q/W (excluded) and verified download-enabled WT (admitted for WT only)
    p_15201001 = sorted(pairs.filter(pl.col("station_id") == "15201001")["product_id"].to_list())
    assert p_15201001 == [
        "temperature_daily_max",
        "temperature_daily_mean",
        "temperature_daily_min",
        "temperature_subdaily",
    ]

    find_df = rr.as_frame(rr.find(provider="de_bayern"))
    assert find_df.height == 4_944
    assert find_df["station_id"].n_unique() == 593


def test_de_bayern_station_metadata_partitions_and_alpine_thousands_parsing() -> None:
    sel = rr.find(provider="de_bayern", station=["11944004", "11416006", "16005703", "24088001"])
    meta = rr.metadata(sel)
    source = rr.metadata(sel, view="source")

    # Standard hydrometric gauge (Achsheim on Schmutter)
    achsheim = meta.filter(pl.col("station_id") == "11944004").row(0, named=True)
    assert achsheim["station_name"] == "Achsheim"
    assert achsheim["water_body_name_value"] == ["Schmutter"]
    assert float(achsheim["drainage_area_value"][0]) == pytest.approx(359.1)
    assert float(achsheim["elevation_value"][0]) == pytest.approx(437.85)
    assert achsheim["elevation_datum"] == ["m NHN (DHHN2016)"]

    # Alpine hydrometric gauge >= 1000 m NHN (German thousands dot 1.026,62 -> 1026.62)
    alpine = meta.filter(pl.col("station_id") == "11416006").row(0, named=True)
    assert float(alpine["elevation_value"][0]) > 1000.0

    # Virtual discharge gauge (München virtuell): Pegelnullpunktshöhe == '--' -> source_null
    virt_elev = source.filter(
        (pl.col("station_id") == "16005703") & (pl.col("attribute_role") == "elevation")
    ).row(0, named=True)
    assert virt_elev["state"] == "source_null"

    # WT-only cross-border gauge (Frankfurt Osthafen 24088001): Geländehöhe withheld -> no_metadata
    wt_only = source.filter(pl.col("station_id") == "24088001")
    assert dict(wt_only.select("attribute_role", "state").iter_rows()) == {
        "station_name": "value",
        "water_body_name": "value",
        "drainage_area": "no_metadata",
        "elevation": "no_metadata",
    }
