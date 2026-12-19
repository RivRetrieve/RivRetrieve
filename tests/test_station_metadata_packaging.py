"""Installed station metadata remains offline and excludes native source tables."""

from __future__ import annotations

from tarfile import open as open_tar
from zipfile import ZipFile

import pytest

from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from tests._distribution import InstalledDistribution

_PROJECTIONS = tuple(
    f"rivretrieve/_internal/providers/{provider}/catalogue/station_metadata.parquet"
    for provider in BUILTIN_PROVIDER_IDS
)
_OBSOLETE_PROJECTION = "rivretrieve/_internal/catalogues/drainage_areas.parquet"


@pytest.mark.parametrize("installed_distribution", ["wheel", "sdist-wheel"], indirect=True)
def test_installed_station_metadata_offline(installed_distribution: InstalledDistribution) -> None:
    if installed_distribution.sdist is not None:
        with open_tar(installed_distribution.sdist, "r:gz") as archive:
            names = archive.getnames()
            assert not any(name.endswith("/native.parquet") for name in names)
            assert not any(name.endswith((".xlsx", ".eml")) for name in names)
            assert not any(name.endswith("/src/" + _OBSOLETE_PROJECTION) for name in names)
            for projection in _PROJECTIONS:
                assert any(name.endswith("/src/" + projection) for name in names)
    with ZipFile(installed_distribution.wheel) as wheel:
        assert _OBSOLETE_PROJECTION not in wheel.namelist()
        assert set(_PROJECTIONS) <= set(wheel.namelist())
        assert not any(name.endswith("/native.parquet") for name in wheel.namelist())
        assert not any(name.endswith((".xlsx", ".eml")) for name in wheel.namelist())
    installed_distribution.verify(_VERIFICATION)


_VERIFICATION = r"""
import json
import socket
import sys
from importlib import import_module
from importlib.resources import files
from pathlib import Path


def forbid_network(*args, **kwargs):
    raise AssertionError("Installed station metadata lookup attempted network access")


socket.socket.connect = forbid_network
socket.socket.connect_ex = forbid_network
socket.create_connection = forbid_network
socket.getaddrinfo = forbid_network

import polars as pl
from polars.testing import assert_frame_equal
import rivretrieve as rr

assert Path(rr.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()), rr.__file__
assert "site-packages" in Path(rr.__file__).parts
catalogues = files("rivretrieve._internal.catalogues")
assert not catalogues.joinpath("drainage_areas.parquet").is_file()
assert not hasattr(rr, "drainage_areas")
provider_root = files("rivretrieve._internal.providers")
provider_ids = rr.providers()["provider_id"].to_list()
frames = []
selections = []
for provider_id in provider_ids:
    catalogue = provider_root.joinpath(provider_id, "catalogue")
    assert not catalogue.joinpath("native.parquet").is_file()
    assert catalogue.joinpath("station_metadata.parquet").is_file()
    stations = pl.read_parquet(catalogue.joinpath("stations.parquet"))
    station_id = "02GA010" if provider_id == "ca_eccc" else stations["station_id"][0]
    if provider_id == "ch_foen":
        pairs = pl.read_parquet(catalogue.joinpath("station_products.parquet"))
        station_id = pairs.filter(pl.col("availability") == "available")["station_id"][0]
    selection = rr.find(provider=provider_id, station=station_id)
    selections.append(rr.from_bundle(rr.to_bundle(selection)))
    frames.append(rr.metadata(selections[-1], view="source"))
    if provider_id in {
        "ar_ina",
        "at_ehyd",
        "be_wal",
        "bg_nimh",
        "br_ana",
        "ca_eccc",
        "cl_dga",
        "co_ideam",
        "cz_chmi",
        "de_pegelonline",
        "de_rlp",
        "ee_est",
        "fr_hubeau",
        "ie_opw",
        "it_arpae",
        "it_bolzano",
        "it_piemonte",
        "lt_lhmt",
        "no_nve",
        "uk_nrfa",
        "usgs_nwis",
    }:
        expected_notice = import_module(f"rivretrieve._internal.providers.{provider_id}.origins").STATION_METADATA_NOTICE
        assert isinstance(expected_notice, str) and expected_notice.strip()
        descriptor = rr.describe(provider_id)
        metadata_record = next(record for record in descriptor["recordSet"] if record["@id"] == "station_metadata")
        assert metadata_record["description"] == expected_notice

poland = rr.from_bundle(rr.to_bundle(rr.find(provider="pl_imgw")))
poland_source = rr.metadata(poland, view="source").filter(pl.col("attribute_role") == "drainage_area")
assert poland_source.height == 1301
assert set(poland_source["source_unit"]) == {"square kilometre"}
poland_summary = rr.metadata(poland)
assert poland_summary["drainage_area_unit"].to_list() == [["square kilometre"]] * 1301
assert_frame_equal(
    poland_summary.select("station_id", "drainage_area_field", "drainage_area_value", "drainage_area_unit")
    .explode("drainage_area_field", "drainage_area_value", "drainage_area_unit")
    .rename({"drainage_area_field": "source_field", "drainage_area_value": "source_value", "drainage_area_unit": "source_unit"})
    .sort("station_id"),
    poland_source.select("station_id", "source_field", "source_value", "source_unit").sort("station_id"),
)
elevations = rr.metadata(poland, view="source").filter(pl.col("attribute_role") == "elevation")
assert elevations.height == elevations["station_id"].n_unique() == 1301
assert set(elevations["source_field"]) == {"gauge_altitude"}
assert set(elevations["source_dtype"]) == {"String"}
assert set(elevations["source_unit"]) == {"m"}
assert set(elevations["state"]) == {"value"}
assert set(elevations["source_datum_dtype"]) == {"String"}
assert set(elevations["source_datum_field"]) == {"Vertical reference system"}
assert set(elevations["support_fact"]) == {"metadata.elevation.gauge_altitude"}
assert set(elevations["datum_support_fact"]) == {"metadata.elevation.gauge_altitude.datum"}
assert dict(elevations.group_by("source_datum").len().iter_rows()) == {
    "EVRF2007": 851, "Kronsztadt": 390, "ND": 60,
}
assert all(isinstance(json.loads(value), str) for value in elevations["source_value"])
assert elevations.filter(pl.col("source_value") == '"ND"').height == 60
assert elevations.filter((pl.col("source_value") == '"ND"') != (pl.col("source_datum") == "ND")).is_empty()
assert_frame_equal(
    poland_summary.select("station_id", "elevation_field", "elevation_value", "elevation_unit", "elevation_datum")
    .explode("elevation_field", "elevation_value", "elevation_unit", "elevation_datum")
    .rename({"elevation_field": "source_field", "elevation_value": "source_value",
             "elevation_unit": "source_unit", "elevation_datum": "source_datum"})
    .sort("station_id"),
    elevations.select("station_id", "source_field", "source_value", "source_unit", "source_datum").sort("station_id"),
)
actual = pl.concat(frames)
schema = pl.Schema({
    "provider_id": pl.String,
    "station_id": pl.String,
    "source_field": pl.String,
    "source_scope": pl.String,
    "source_value": pl.String,
    "source_dtype": pl.String,
    "source_unit": pl.String,
    "state": pl.Enum(["value", "source_null", "no_metadata"]),
    "attribute_role": pl.Enum(["station_name", "water_body_name", "drainage_area", "elevation"]),
    "support_fact": pl.String,
    "source_datum": pl.String,
    "source_datum_field": pl.String,
    "source_datum_dtype": pl.String,
    "datum_support_fact": pl.String,
})
assert actual.schema == schema
assert set(actual["provider_id"]) == set(provider_ids)
keys = ["provider_id", "station_id", "attribute_role", "source_field", "source_value", "support_fact"]
assert actual.unique(subset=keys).height == actual.height
assert_frame_equal(actual, pl.concat([rr.metadata(item, view="source") for item in selections]))
for value in actual["source_value"].drop_nulls():
    assert isinstance(json.loads(value), (str, int, float, bool))
assert actual.filter(pl.col("state") != "value")["source_value"].null_count() == actual.filter(
    pl.col("state") != "value"
).height
canada = actual.filter((pl.col("provider_id") == "ca_eccc") & (pl.col("attribute_role") == "drainage_area"))
gross = canada.filter(pl.col("source_field") == "DRAINAGE_AREA_GROSS").row(0, named=True)
assert gross["station_id"] == "02GA010"
assert gross["source_value"] == "1035.0"
assert json.loads(gross["source_value"]) == 1035.0
assert gross["source_dtype"] == "Float64"
assert gross["state"] == "value"
effective = canada.filter(pl.col("source_field") == "DRAINAGE_AREA_EFFECT").row(0, named=True)
assert effective["source_dtype"] == "Float64"
assert effective["source_value"] is None
assert effective["state"] == "source_null"
for provider, station, role, field, raw, numeric, unit, datum in [
    ("usgs_nwis", "07374000", "elevation", "alt_va", " 0.00", "0.00", "feet", "NAVD88"),
    ("ba_fhmzbih", "4024", "drainage_area", "metadata_CATCHMENT_SIZE", "1600.00 km²", "1600.00", "km²", None),
    ("ch_foen", "2004", "drainage_area", "Catchment size", "713 km2", "713", "km2", None),
    ("ch_foen", "2004", "elevation", "Station altitude", "432 m a.s.l.", "432", "m", "LN02"),
    ("at_ehyd", "209486", "drainage_area", "orogr.Einzugsgebiet [km²]", "55,3", "55,3", "km²", None),
]:
    gauge = rr.find(provider=provider, station=station)
    source = rr.metadata(gauge, view="source").filter(pl.col("source_field") == field).row(0, named=True)
    summary = rr.metadata(gauge).row(0, named=True)
    assert "station_name_alternatives" not in summary
    index = summary[f"{role}_field"].index(field)
    assert json.loads(source["source_value"]) == raw
    assert source["source_dtype"] == "String"
    assert summary[f"{role}_value"][index] == json.dumps(numeric)
    assert summary[f"{role}_unit"][index] == source["source_unit"] == unit
    if role == "elevation":
        assert summary["elevation_datum"][index] == source["source_datum"] == datum

ar_ina_gauge = rr.find(provider="ar_ina", station="8")
ar_ina_summary = rr.metadata(ar_ina_gauge).row(0, named=True)
assert ar_ina_summary["station_name"] == "Andresito"
assert ar_ina_summary["water_body_name_field"] == ["rio"]
assert ar_ina_summary["water_body_name_value"] == ["IGUAZU"]
assert ar_ina_summary["drainage_area_value"] is None
assert ar_ina_summary["elevation_value"] is None
ar_ina_source = rr.metadata(ar_ina_gauge, view="source")
assert dict(ar_ina_source.select("attribute_role", "state").iter_rows()) == {
    "station_name": "value",
    "water_body_name": "value",
    "drainage_area": "no_metadata",
    "elevation": "no_metadata",
}

be_wal_gauge = rr.find(provider="be_wal", station="1046")
be_wal_summary = rr.metadata(be_wal_gauge).row(0, named=True)
assert be_wal_summary["station_name"] == "BIERGES"
assert be_wal_summary["water_body_name_field"] == ["river_name"]
assert be_wal_summary["water_body_name_value"] == ["Dyle"]
assert be_wal_summary["drainage_area_field"] == ["CATCHMENT_SIZE"]
assert be_wal_summary["drainage_area_value"] == ["310.19"]
assert be_wal_summary["drainage_area_unit"] == ["km2"]
assert be_wal_summary["elevation_value"] is None
be_wal_source = rr.metadata(be_wal_gauge, view="source")
assert dict(be_wal_source.select("attribute_role", "state").iter_rows()) == {
    "station_name": "value",
    "water_body_name": "value",
    "drainage_area": "value",
    "elevation": "no_metadata",
}
be_wal_liege_source = rr.metadata(rr.find(provider="be_wal", station="7102"), view="source")
assert dict(be_wal_liege_source.select("attribute_role", "state").iter_rows()) == {
    "station_name": "value",
    "water_body_name": "value",
    "drainage_area": "source_null",
    "elevation": "no_metadata",
}

bg_nimh_gauge = rr.find(provider="bg_nimh", station="16850")
bg_nimh_summary = rr.metadata(bg_nimh_gauge).row(0, named=True)
assert bg_nimh_summary["station_name"] == "с.Бутан"
assert bg_nimh_summary["water_body_name_field"] == ["river_name"]
assert bg_nimh_summary["water_body_name_value"] == ["Огоста"]
assert bg_nimh_summary["drainage_area_value"] is None
assert bg_nimh_summary["elevation_value"] is None
bg_nimh_source = rr.metadata(bg_nimh_gauge, view="source")
assert dict(bg_nimh_source.select("attribute_role", "state").iter_rows()) == {
    "station_name": "value",
    "water_body_name": "value",
    "drainage_area": "no_metadata",
    "elevation": "no_metadata",
}

it_bolzano_active = rr.metadata(rr.find(provider="it_bolzano", station="89940PG")).row(0, named=True)
assert it_bolzano_active["station_name"] == "ADIGE A SALORNO"
assert it_bolzano_active["elevation_field"] == ["ALT", "ELEVATION"]
assert it_bolzano_active["elevation_value"] == ["205.57", None]
it_bolzano_retired = rr.metadata(rr.find(provider="it_bolzano", station="22330PG")).row(0, named=True)
assert it_bolzano_retired["station_name"] == "PASSIRIO A SALTUSIO"
assert it_bolzano_retired["elevation_value"] == [None, "471.0"]
it_bolzano_zero = rr.metadata(rr.find(provider="it_bolzano", station="14750PG")).row(0, named=True)
assert it_bolzano_zero["station_name"] == "Adige – Stava"
assert it_bolzano_zero["elevation_value"] == ["0.0", None]

cl_dga_elev_gauge = rr.find(provider="cl_dga", station="01001001")
cl_dga_elev_source = rr.metadata(cl_dga_elev_gauge, view="source")
assert cl_dga_elev_source.filter(pl.col("attribute_role") == "station_name")["source_value"].to_list() == [
    '"RIO CAQUENA EN NACIMIENTO"'
]
assert dict(cl_dga_elev_source.select("attribute_role", "state").iter_rows()) == {
    "station_name": "value",
    "water_body_name": "no_metadata",
    "drainage_area": "no_metadata",
    "elevation": "value",
}
cl_dga_elev_row = cl_dga_elev_source.filter(pl.col("attribute_role") == "elevation").row(0, named=True)
assert cl_dga_elev_row["source_field"] == "ALTITUD"
assert cl_dga_elev_row["source_value"] == "4385"
assert cl_dga_elev_row["source_dtype"] == "Int64"
assert cl_dga_elev_row["source_unit"] == "m"
assert cl_dga_elev_row["source_datum"] is None

cl_dga_null_gauge = rr.find(provider="cl_dga", station="01001002")
cl_dga_null_elev = rr.metadata(cl_dga_null_gauge, view="source").filter(pl.col("attribute_role") == "elevation").row(
    0, named=True
)
assert cl_dga_null_elev["source_field"] == "ALTITUD"
assert cl_dga_null_elev["source_value"] is None
assert cl_dga_null_elev["source_dtype"] == "Int64"
assert cl_dga_null_elev["source_unit"] == "m"
assert cl_dga_null_elev["state"] == "source_null"
assert cl_dga_null_elev["source_datum"] is None

ee_est_gauge = rr.find(provider="ee_est", station="SJA8821000")
ee_est_summary = rr.metadata(ee_est_gauge).row(0, named=True)
assert ee_est_summary["station_name"] == "Ahja HJ"
assert ee_est_summary["water_body_name_field"] == ["veekogu_nimi"]
assert ee_est_summary["water_body_name_value"] == ["Ahja jõgi"]
assert ee_est_summary["drainage_area_field"] == ["area"]
assert ee_est_summary["drainage_area_value"] == ["896.51"]
assert ee_est_summary["drainage_area_unit"] == ["km2"]
assert ee_est_summary["elevation_value"] is None
ee_est_source = rr.metadata(ee_est_gauge, view="source")
assert dict(ee_est_source.select("attribute_role", "state").iter_rows()) == {
    "station_name": "value",
    "water_body_name": "value",
    "drainage_area": "value",
    "elevation": "no_metadata",
}

ie_opw_gauge = rr.find(provider="ie_opw", station="01041")
ie_opw_summary = rr.metadata(ie_opw_gauge).row(0, named=True)
assert ie_opw_summary["station_name"] == "Sandy Mills"
assert ie_opw_summary["water_body_name_field"] == ["WTO_OBJECT"]
assert ie_opw_summary["water_body_name_value"] == ["DEELE"]
assert ie_opw_summary["drainage_area_field"] == ["CATCHMENT_SIZE"]
assert ie_opw_summary["drainage_area_value"] == ['"113.00"']
assert ie_opw_summary["drainage_area_unit"] == ["km²"]
assert ie_opw_summary["elevation_value"] is None
ie_opw_source = rr.metadata(ie_opw_gauge, view="source")
assert dict(ie_opw_source.select("attribute_role", "state").iter_rows()) == {
    "station_name": "value",
    "water_body_name": "value",
    "drainage_area": "value",
    "elevation": "no_metadata",
}

it_arpae_gauge = rr.find(provider="it_arpae", station="11255")
it_arpae_summary = rr.metadata(it_arpae_gauge).row(0, named=True)
assert it_arpae_summary["station_name"] == "Bobbio"
assert it_arpae_summary["water_body_name_field"] == ["subbasin_name"]
assert it_arpae_summary["water_body_name_value"] == ["TREBBIA"]
assert it_arpae_summary["drainage_area_value"] is None
assert it_arpae_summary["elevation_field"] == ["height"]
assert it_arpae_summary["elevation_value"] == ["272.0"]
assert it_arpae_summary["elevation_unit"] == ["m"]
it_arpae_source = rr.metadata(it_arpae_gauge, view="source")
assert dict(it_arpae_source.select("attribute_role", "state").iter_rows()) == {
    "station_name": "value",
    "water_body_name": "value",
    "drainage_area": "no_metadata",
    "elevation": "value",
}

it_piemonte_gauge = rr.find(provider="it_piemonte", station="PIE-001058-900")
it_piemonte_summary = rr.metadata(it_piemonte_gauge).row(0, named=True)
assert it_piemonte_summary["station_name"] == "CARIGNANO PO"
assert it_piemonte_summary["water_body_name_field"] == ["water_body_name"]
assert it_piemonte_summary["water_body_name_value"] == ["PO"]
assert it_piemonte_summary["drainage_area_field"] == ["drainage_area_km2"]
assert it_piemonte_summary["drainage_area_value"] == ["3976.0"]
assert it_piemonte_summary["drainage_area_unit"] == ["km2"]
assert it_piemonte_summary["elevation_field"] == ["elevation_m"]
assert it_piemonte_summary["elevation_value"] == ["240.0"]
assert it_piemonte_summary["elevation_unit"] == ["m"]
it_piemonte_fallback = rr.find(provider="it_piemonte", station="PIE-004233-901")
assert rr.metadata(it_piemonte_fallback).row(0, named=True)["drainage_area_value"] == ["213.0"]

de_rlp_gauge = rr.find(provider="de_rlp", station="2718040300")
de_rlp_summary = rr.metadata(de_rlp_gauge).row(0, named=True)
assert de_rlp_summary["station_name"] == "Altenahr"
assert de_rlp_summary["water_body_name_field"] == ["gewaesser"]
assert de_rlp_summary["water_body_name_value"] == ["Ahr"]
assert de_rlp_summary["drainage_area_value"] is None
assert de_rlp_summary["elevation_field"] == ["pnp_value_m"]
assert de_rlp_summary["elevation_value"] == ["160.522"]
assert de_rlp_summary["elevation_unit"] == ["m"]
assert de_rlp_summary["elevation_datum"] == ["DHHN2016"]
de_rlp_burgen = rr.find(provider="de_rlp", station="2698070000")
assert rr.metadata(de_rlp_burgen).row(0, named=True)["elevation_value"] == ["88977.0"]

thames = rr.find(provider="uk_nrfa", station="39001")
thames_elev = rr.metadata(thames, view="source").filter(pl.col("attribute_role") == "elevation").row(0, named=True)
assert thames_elev["source_field"] == "station-level"
assert thames_elev["source_value"] == "4.7"
assert thames_elev["source_datum"] == "Ordnance Datum"
ni = rr.find(provider="uk_nrfa", station="201002")
ni_elev = rr.metadata(ni, view="source").filter(pl.col("attribute_role") == "elevation").row(0, named=True)
assert ni_elev["source_value"] == "61.0"
assert ni_elev["source_datum"] == "Malin Head"
null_elev = rr.metadata(rr.find(provider="uk_nrfa", station="15046"), view="source").filter(
    pl.col("attribute_role") == "elevation"
).row(0, named=True)
assert null_elev["state"] == "source_null"
assert null_elev["source_value"] is None
assert null_elev["source_datum"] == "Ordnance Datum"

empty = rr.pick(rr.pick(selection, quantity="discharge"), quantity="stage")
assert_frame_equal(rr.metadata(empty, view="source"), pl.DataFrame(schema=schema))
assert rr.metadata(empty).is_empty()
assert "station_name_alternatives" not in rr.metadata(empty).columns
"""
