"""Verify packaged Slovenia ARSO catalogue tables, coordinate rescues, and sentinel retention."""

from __future__ import annotations

from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact

_CATALOGUE_DIR = Path(__file__).resolve().parents[1] / "src/rivretrieve/_internal/providers/si_arso/catalogue"


def test_si_arso_packaged_catalogue_counts_and_coordinate_rescues() -> None:
    artifact = load_packaged_catalogue_artifact(_CATALOGUE_DIR, on_issue="raise")
    stations = artifact.stations
    products = artifact.products
    pairs = artifact.station_products
    find_rows = rr.as_frame(rr.find(provider="si_arso"))

    assert stations.height == 619
    assert products.height == 18
    assert pairs.height == 619 * 18

    assert stations.filter(stations["crs"] == "EPSG:4326").height == 612
    assert stations.filter(stations["crs"] == "unknown").height == 7
    assert pairs.filter(pairs["availability"] == "available").height == 5_628
    assert find_rows.height == 5_628
    assert find_rows["station_id"].n_unique() == 615

    for excluded in ("3280", "4360", "5290", "9350", "9400"):
        assert stations.filter(stations["station_id"] == excluded).height == 0

    for sid in ("2070", "6150", "6380", "6620"):
        row = stations.filter(stations["station_id"] == sid).row(0, named=True)
        assert row["crs"] == "EPSG:4326"
        assert row["latitude"] is not None and row["longitude"] is not None

    row_1060 = stations.filter(stations["station_id"] == "1060").row(0, named=True)
    assert row_1060["latitude"] == pytest.approx(46.681243, abs=1e-4)
    assert row_1060["longitude"] == pytest.approx(15.995303, abs=1e-4)

    for sid in ("5049", "6310", "6570", "7290", "7450", "9090", "9290"):
        row = stations.filter(stations["station_id"] == sid).row(0, named=True)
        assert row["crs"] == "unknown"
        assert row["latitude"] is None and row["longitude"] is None

    for sid in ("3105", "3370"):
        assert stations.filter(stations["station_id"] == sid).height == 1
        assert pairs.filter((pairs["station_id"] == sid) & (pairs["availability"] == "available")).height > 0

    for empty_arch in ("5400", "5410", "5420", "9060"):
        assert pairs.filter((pairs["station_id"] == empty_arch) & (pairs["availability"] == "available")).height == 0
        assert find_rows.filter(find_rows["station_id"] == empty_arch).height == 0


def test_si_arso_station_metadata_sentinels_and_partitions() -> None:
    sel = rr.find(provider="si_arso", station=["1060", "2070", "3105", "4450", "6310"])
    meta = rr.metadata(sel, extra=True)

    row_1060 = meta.filter(meta["station_id"] == "1060").row(0, named=True)
    assert row_1060["drainage_area_km2"] == pytest.approx(10197.2)

    row_2070 = meta.filter(meta["station_id"] == "2070").row(0, named=True)
    assert row_2070["F (km2)"] == pytest.approx(13423.02)
    assert row_2070["ZALEDJE - F (km2)"] is None
    assert row_2070["drainage_area_km2"] == pytest.approx(13423.02)

    row_4450 = meta.filter(meta["station_id"] == "4450").row(0, named=True)
    assert row_4450["drainage_area_km2"] == pytest.approx(99999.99)

    row_3105 = meta.filter(meta["station_id"] == "3105").row(0, named=True)
    assert row_3105["drainage_area_km2"] is None
    assert row_3105["F (km2)"] is None
    assert row_3105["ZALEDJE - F (km2)"] is None

    row_6310 = meta.filter(meta["station_id"] == "6310").row(0, named=True)
    assert row_6310["station_name"] == "Šmartno I"
    assert row_6310["water_body_name"] == "Paka"
    assert row_6310["drainage_area_km2"] is None

    assert meta.filter(meta["elevation_m"].is_not_null()).height == 0


def test_si_arso_canonical_iso_frequencies_and_legacy_refusal() -> None:
    pt5m = rr.series(rr.find(provider="si_arso", frequency="PT5M"))
    assert pt5m["station_id"].n_unique() == 8
    assert (
        rr.series(rr.find(provider="si_arso", frequency="PT300S"))["series_id"].to_list() == pt5m["series_id"].to_list()
    )

    pt30m_t1 = rr.series(rr.find(provider="si_arso", station="3900", frequency="PT30M"))
    assert sorted(pt30m_t1["product_id"].to_list()) == [
        "operational_discharge_10min",
        "operational_discharge_30min",
        "operational_stage_10min",
        "operational_stage_30min",
        "operational_temperature_10min",
        "operational_temperature_30min",
    ]
    assert (
        rr.series(rr.find(provider="si_arso", station="3900", frequency="PT1800S"))["series_id"].to_list()
        == pt30m_t1["series_id"].to_list()
    )

    pt1h = rr.series(rr.find(provider="si_arso", station="1060", frequency="PT1H"))
    assert rr.series(rr.find(provider="si_arso", station="1060", frequency="PT60M"))["series_id"].to_list() == (
        pt1h["series_id"].to_list()
    )

    for legacy in ("daily", "monthly", "10min", "hourly"):
        with pytest.raises(ValueError, match="ISO 8601 duration"):
            rr.find(provider="si_arso", frequency=legacy)
        with pytest.raises(ValueError, match="ISO 8601 duration"):
            rr.pick(rr.find(provider="si_arso", station="1060"), frequency=legacy)


def test_si_arso_spisek_and_q_stats_curated_metadata_projection() -> None:
    from datetime import UTC, datetime
    from io import BytesIO

    import openpyxl
    import polars as pl

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.si_arso.generate_catalogue import (
        _parse_q_stats_workbook,
        _parse_spisek_workbook,
        station_native_table,
    )
    from rivretrieve._internal.providers.si_arso.station_metadata import project_station_metadata

    sp_wb = openpyxl.Workbook()
    ws = sp_wb.active
    assert ws is not None
    ws.title = "VSE_VP"
    ws.append(
        [
            "ŠIFRA",
            "VODOMERNA POSTAJA",
            "VODOTOK",
            "GKY",
            "GKX",
            "LON",
            "LAT",
            "ZALEDJE - F (km2)",
            "STACIONAŽA (km)",
            'KOTA "0"',
            'DATUM kote "0"',
            "H_od",
            "H_do",
            "Q_od",
            "Q_do",
            "T_od",
            "T_do",
            "AKTIVNOST",
        ]
    )
    ws.append(
        [
            1060,
            "Gornja Radgona I",
            "Mura",
            575900,
            171595,
            15.99,
            46.68,
            10197.2,
            106.64,
            203.15,
            "1939-01-01",
            1930,
            2019,
            1945,
            2018,
            1965,
            2019,
            "D",
        ]
    )
    sp_wb.create_sheet("LEGENDA").append(["IME_POLJA", "SIMBOL", "POJASNILO"])
    sp_buf = BytesIO()
    sp_wb.save(sp_buf)

    q_wb = openpyxl.Workbook()
    q_ws = q_wb.active
    assert q_ws is not None
    q_ws.title = "2070"
    q_ws.append(["Vodotok: Drava"])
    q_ws.append(["Postaja: Borl"])
    q_ws.append(["Šifra postaje: 2070"])
    q_ws.append(["F (km2): 13423,02"])
    q_ws.append(["Stacionaža (km): 73,08"])
    q_ws.append(["X koordinata: 138000  Y koordinata: 575000"])
    q_buf = BytesIO()
    q_wb.save(q_buf)

    spisek = _parse_spisek_workbook(sp_buf.getvalue())
    q_stats = _parse_q_stats_workbook(q_buf.getvalue())
    native = station_native_table(
        dropdown_station_names={"1060": {"Gornja Radgona I"}, "2070": {"Borl"}, "6310": {"Šmartno I"}},
        dropdown_river_names={"1060": {"Mura"}, "2070": {"Drava"}, "6310": {"Paka"}},
        spisek=spisek,
        q_stats=q_stats,
        in_scope_ids={"1060", "2070", "6310"},
        amp_station_ids={"1060"},
        retrieved_at=RetrievedAt(datetime(2026, 11, 23, tzinfo=UTC)),
    )
    stations = pl.DataFrame({"provider_id": ["si_arso"] * 3, "station_id": ["1060", "2070", "6310"]})
    metadata, catalog = project_station_metadata(native, stations)
    rows = {row["station_id"]: row for row in metadata.iter_rows(named=True)}
    assert rows["1060"]["STACIONAŽA (km)"] == pytest.approx(106.64)
    assert rows["1060"]["AKTIVNOST"] == "D"
    assert rows["1060"]["H_od"] == 1930
    assert rows["1060"]["Q_do"] == 2018
    assert rows["1060"]["T_od"] == 1965
    assert rows["1060"]["Stacionaža (km)"] is None
    assert rows["2070"]["Stacionaža (km)"] == pytest.approx(73.08)
    assert rows["2070"]["STACIONAŽA (km)"] is None
    assert rows["2070"]["AKTIVNOST"] is None
    assert rows["6310"]["Stacionaža (km)"] is None
    assert rows["6310"]["STACIONAŽA (km)"] is None
    by_key = {(e["source_scope"], e["source_field"]): e for e in catalog if e["source_scope"]}
    assert len(by_key) == 17
    assert all(e["description"] and e["reference_url"] for e in by_key.values())
