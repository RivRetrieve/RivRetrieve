"""Installed station metadata remains offline and excludes native source tables."""

from __future__ import annotations

from tarfile import open as open_tar
from zipfile import ZipFile

import pytest

from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from tests._distribution import InstalledDistribution

_PROJECTIONS = tuple(
    f"rivretrieve/_internal/providers/{provider}/catalogue/{filename}"
    for provider in BUILTIN_PROVIDER_IDS
    for filename in ("station_metadata.parquet", "metadata_fields.json")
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
from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin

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
    frames.append(rr.metadata(selections[-1]))
    expected_notice = load_catalogue_plugin(provider_id).station_metadata_notice
    descriptor = rr.describe(provider_id)
    metadata_record = next(record for record in descriptor["recordSet"] if record["@id"] == "station_metadata")
    if expected_notice is not None:
        assert isinstance(expected_notice, str) and expected_notice.strip()
        assert metadata_record["description"] == expected_notice
    else:
        assert metadata_record.get("description") is None

poland = rr.from_bundle(rr.to_bundle(rr.find(provider="pl_imgw")))
poland_fields = rr.metadata_fields("pl_imgw")
area_meta = poland_fields.filter(pl.col("column") == "area").row(0, named=True)
assert area_meta["core_column"] == "drainage_area_km2"
assert area_meta["source_unit"] == "square kilometre"
assert area_meta["in_extra"] is False
elev_meta = poland_fields.filter(pl.col("column") == "gauge_altitude").row(0, named=True)
assert elev_meta["core_column"] == "elevation_m"
assert elev_meta["dtype"] == "String"
assert elev_meta["source_unit"] == "m"
assert elev_meta["datum_column"] == "Vertical reference system"
assert elev_meta["support_fact"] == "metadata.gauge_altitude"
assert elev_meta["datum_support_fact"] == "metadata.gauge_altitude.datum"
poland_summary = rr.metadata(poland, extra=True)
assert poland_summary.height == 1301
assert dict(poland_summary.group_by("elevation_datum").len().iter_rows()) == {
    "EVRF2007": 851, "Kronsztadt": 390, "ND": 60,
}
assert poland_summary.filter(pl.col("gauge_altitude") == "ND").height == 60
assert poland_summary.filter((pl.col("gauge_altitude") == "ND") != (pl.col("elevation_datum") == "ND")).is_empty()
actual = pl.concat(frames)
core_schema = pl.Schema({
    "provider_id": pl.String,
    "station_id": pl.String,
    "station_name": pl.String,
    "water_body_name": pl.String,
    "latitude": pl.Float64,
    "longitude": pl.Float64,
    "crs": pl.String,
    "drainage_area_km2": pl.Float64,
    "elevation_m": pl.Float64,
    "elevation_datum": pl.String,
})
assert actual.schema == core_schema
assert set(actual["provider_id"]) == set(provider_ids)
assert actual.height == len(provider_ids)
assert_frame_equal(actual, pl.concat([rr.metadata(item) for item in selections]))
by_provider = rr.metadata_by_provider(rr.find(provider="ca_eccc", station="02GA010"))
assert list(by_provider) == ["ca_eccc"]
canada = by_provider["ca_eccc"].row(0, named=True)
assert canada["drainage_area_km2"] == 1035.0
assert canada["DRAINAGE_AREA_EFFECT"] is None
for provider, station, field, dtype, role, raw, expected_num, unit, datum in [
    ("us_usgs", "07374000", "altitude", "Float64", "elevation", 0.0, 0.0, "feet", "NAVD88"),
    ("ba_fhmzbih", "4024", "metadata_CATCHMENT_SIZE", "String", "drainage_area", "1600.00 km²", 1600.0, "km²", None),
    ("ch_foen", "2004", "Catchment size", "String", "drainage_area", "713 km2", 713.0, "km2", None),
    ("ch_foen", "2004", "Station altitude", "String", "elevation", "432 m a.s.l.", 432.0, "m", "LN02"),
    ("at_ehyd", "209486", "orogr.Einzugsgebiet [km²]", "String", "drainage_area", "55,3", 55.3, "km²", None),
]:
    gauge = rr.find(provider=provider, station=station)
    field_row = rr.metadata_fields(gauge).filter(pl.col("source_field") == field).row(0, named=True)
    summary = rr.metadata(gauge, extra=True).row(0, named=True)
    assert field_row["dtype"] == dtype
    assert field_row["source_unit"] == unit
    assert summary[field] == raw
    if role == "elevation":
        assert summary["elevation_m"] == expected_num
        assert summary["elevation_datum"] == datum
    else:
        assert summary["drainage_area_km2"] == expected_num

ar_ina_summary = rr.metadata(rr.find(provider="ar_ina", station="8"), extra=True).row(0, named=True)
assert ar_ina_summary["station_name"] == "Andresito"
assert ar_ina_summary["water_body_name"] == "IGUAZU"
assert ar_ina_summary["drainage_area_km2"] is None
assert ar_ina_summary["elevation_m"] is None

be_vmm_summary = rr.metadata(rr.find(provider="be_vmm", station="L01_428"), extra=True).row(0, named=True)
assert be_vmm_summary["station_name"] == "Gistel/Moerdijkvaart"
assert be_vmm_summary["water_body_name"] == "Moerdijkvaart"
assert be_vmm_summary["drainage_area_km2"] == 93.8
assert be_vmm_summary["elevation_m"] is None

be_wal_summary = rr.metadata(rr.find(provider="be_wal", station="1046"), extra=True).row(0, named=True)
assert be_wal_summary["station_name"] == "BIERGES"
assert be_wal_summary["water_body_name"] == "Dyle"
assert be_wal_summary["drainage_area_km2"] == 310.19
assert be_wal_summary["elevation_m"] is None
be_wal_liege = rr.metadata(rr.find(provider="be_wal", station="7102"), extra=True).row(0, named=True)
assert be_wal_liege["drainage_area_km2"] is None

bg_nimh_summary = rr.metadata(rr.find(provider="bg_nimh", station="16850"), extra=True).row(0, named=True)
assert bg_nimh_summary["station_name"] == "с.Бутан"
assert bg_nimh_summary["water_body_name"] == "Огоста"
assert bg_nimh_summary["drainage_area_km2"] is None
assert bg_nimh_summary["elevation_m"] is None

de_niwis_rp = rr.metadata(rr.find(provider="de_niwis", station="DESM_DERP2375010200"), extra=True).row(0, named=True)
assert de_niwis_rp["station_name"] == "Minfeld"
assert de_niwis_rp["water_body_name"] == "Dierbach"
assert de_niwis_rp["crs"] == "unknown"
assert de_niwis_rp["drainage_area_km2"] == 312.0
assert de_niwis_rp["elevation_m"] == 130.19
assert de_niwis_rp["elevation_datum"] == "DHHN2016"
assert de_niwis_rp["landcode"] == "DERP"
assert de_niwis_rp["lizenz"] == "cc-by/4.0"

de_niwis_mv = rr.metadata(rr.find(provider="de_niwis", station="DESM_DEMV04803.5"), extra=True).row(0, named=True)
assert de_niwis_mv["station_name"] == "Klempenow_Straßenbrücke"
assert de_niwis_mv["water_body_name"] == "Tollense"
assert de_niwis_mv["crs"] == "unknown"
assert de_niwis_mv["drainage_area_km2"] == 1409.0
assert de_niwis_mv["elevation_m"] == 1.0
assert de_niwis_mv["elevation_datum"] == "SNN76"
assert de_niwis_mv["landcode"] == "DEMV"
assert de_niwis_mv["lizenz"] == "cc by-sa 3.0"

de_nrw_ahr = rr.metadata(rr.find(provider="de_nrw", station="2718193000100"), extra=True).row(0, named=True)
assert de_nrw_ahr["station_name"] == "Ahrhütte-Neuhof"
assert de_nrw_ahr["water_body_name"] is None
assert de_nrw_ahr["elevation_datum"] is None
assert de_nrw_ahr["crs"] == "EPSG:4326"
assert de_nrw_ahr["Name"] == "Ahreinzugsgebiet_NRW"
de_nrw_sentinel = rr.metadata(rr.find(provider="de_nrw", station="2766424000100"), extra=True).row(0, named=True)
assert de_nrw_sentinel["station_name"] == "Rehringhausen"
assert de_nrw_sentinel["elevation_m"] == 9999.9
de_nrw_archive_only = rr.metadata(rr.find(provider="de_nrw", station="4611900000100"), extra=True).row(0, named=True)
assert de_nrw_archive_only["crs"] == "unknown"
assert de_nrw_archive_only["latitude"] is None

it_bolzano_active = rr.metadata(rr.find(provider="it_bolzano", station="89940PG"), extra=True).row(0, named=True)
assert it_bolzano_active["station_name"] == "ADIGE A SALORNO"
assert it_bolzano_active["ALT"] == 205.57
assert it_bolzano_active["ELEVATION"] is None
assert it_bolzano_active["elevation_m"] == 205.57
it_bolzano_retired = rr.metadata(rr.find(provider="it_bolzano", station="22330PG"), extra=True).row(0, named=True)
assert it_bolzano_retired["station_name"] == "PASSIRIO A SALTUSIO"
assert it_bolzano_retired["ELEVATION"] == 471.0
assert it_bolzano_retired["elevation_m"] == 471.0
it_bolzano_zero = rr.metadata(rr.find(provider="it_bolzano", station="14750PG"), extra=True).row(0, named=True)
assert it_bolzano_zero["station_name"] == "Adige – Stava"
assert it_bolzano_zero["elevation_m"] == 0.0

cl_dga_elev = rr.metadata(rr.find(provider="cl_dga", station="01001001"), extra=True).row(0, named=True)
assert cl_dga_elev["station_name"] == "RIO CAQUENA EN NACIMIENTO"
assert cl_dga_elev["ALTITUD"] == 4385
assert cl_dga_elev["elevation_m"] == 4385.0
assert cl_dga_elev["elevation_datum"] is None
cl_dga_null = rr.metadata(rr.find(provider="cl_dga", station="01001002"), extra=True).row(0, named=True)
assert cl_dga_null["ALTITUD"] is None
assert cl_dga_null["elevation_m"] is None

ee_est_summary = rr.metadata(rr.find(provider="ee_est", station="SJA8821000"), extra=True).row(0, named=True)
assert ee_est_summary["station_name"] == "Ahja HJ"
assert ee_est_summary["water_body_name"] == "Ahja jõgi"
assert ee_est_summary["drainage_area_km2"] == 896.51
assert ee_est_summary["elevation_m"] is None

es_aca_summary = rr.metadata(rr.find(provider="es_aca", station="EA089"), extra=True).row(0, named=True)
assert es_aca_summary["station_name"] == "Aforament - Qualitat - Fogars de la Selva (Can Simó)"
assert es_aca_summary["water_body_name"] is None
assert es_aca_summary["drainage_area_km2"] is None
assert es_aca_summary["elevation_m"] is None
assert es_aca_summary["DESC_CUENCA"] == "LA TORDERA"
assert es_aca_summary["Superfície de conca drenada"] == 776.56
es_aca_retired = rr.metadata(rr.find(provider="es_aca", station="EA072a"), extra=True).row(0, named=True)
assert es_aca_retired["Superfície de conca drenada"] is None

es_cedex_summary = rr.metadata(rr.find(provider="es_cedex", station="1510"), extra=True).row(0, named=True)
assert es_cedex_summary["station_name"] == "ESCABANAS"
assert es_cedex_summary["water_body_name"] == "CEE"
assert es_cedex_summary["drainage_area_km2"] == 5.0
assert es_cedex_summary["elevation_m"] == 13.0
assert es_cedex_summary["elevation_datum"] is None
assert es_cedex_summary["gr_cuenca"] == "GALICIA COSTA"
assert es_cedex_summary["suprcnc"] == 102.0
es_cedex_zero = rr.metadata(rr.find(provider="es_cedex", station="1299"), extra=True).row(0, named=True)
assert es_cedex_zero["station_name"] == "SANTIANES DE TORNIN"
assert es_cedex_zero["drainage_area_km2"] == 463.0
assert es_cedex_zero["elevation_m"] == 0.0
assert es_cedex_zero["elevation_datum"] is None
assert es_cedex_zero["observ1"] == "FALTA FIABILIDAD EN CURVA DE GASTO, NO SE PUBLICAN Q PARA TODAS LAS H"

ie_opw_summary = rr.metadata(rr.find(provider="ie_opw", station="01041"), extra=True).row(0, named=True)
assert ie_opw_summary["station_name"] == "Sandy Mills"
assert ie_opw_summary["water_body_name"] == "DEELE"
assert ie_opw_summary["CATCHMENT_SIZE"] == "113.00 km²"
assert ie_opw_summary["drainage_area_km2"] == 113.0
assert ie_opw_summary["elevation_m"] is None

il_iwa_banyas = rr.metadata(rr.find(provider="il_iwa", station="30110"), extra=True).row(0, named=True)
assert il_iwa_banyas["station_name"] == "בניאס-שמורת הטבע"
assert il_iwa_banyas["water_body_name"] is None
assert il_iwa_banyas["drainage_area_km2"] == 99999.0
assert il_iwa_banyas["elevation_m"] is None
assert il_iwa_banyas["crs"] == "EPSG:4326"
assert il_iwa_banyas["תחום התנקזות של נחל ראשי"] == "חרמון"
assert il_iwa_banyas["שם אנגלית"] == "BANYAS-THE NATURE RESERVE"
il_iwa_haroa = rr.metadata(rr.find(provider="il_iwa", station="23103"), extra=True).row(0, named=True)
assert il_iwa_haroa["station_name"] == "הרועה - הר הנגב 6"
assert il_iwa_haroa["drainage_area_km2"] == 0.0
assert il_iwa_haroa["elevation_m"] is None
assert il_iwa_haroa["תחום התנקזות של נחל ראשי"] == "בשור"
il_iwa_natuf = rr.metadata(rr.find(provider="il_iwa", station="17141"), extra=True).row(0, named=True)
assert il_iwa_natuf["station_name"] == "נטוף - אתר גשר הכביש"
assert il_iwa_natuf["latitude"] is None
assert il_iwa_natuf["longitude"] is None
assert il_iwa_natuf["crs"] == "unknown"
assert il_iwa_natuf["drainage_area_km2"] is None
assert il_iwa_natuf["תחום התנקזות של נחל ראשי"] == "ירקון"
assert il_iwa_natuf["שטח משותף"] is None

is_imo_v10 = rr.metadata(rr.find(provider="is_imo", station="V10"), extra=True).row(0, named=True)
assert is_imo_v10["station_name"] == "Svartá, Reykjafoss"
assert is_imo_v10["water_body_name"] == "Svartá"
assert is_imo_v10["drainage_area_km2"] is None
assert is_imo_v10["elevation_m"] is None
assert is_imo_v10["station_elevation"] == 40.0
is_imo_v486 = rr.metadata(rr.find(provider="is_imo", station="V486"), extra=True).row(0, named=True)
assert is_imo_v486["water_body_name"] == "---"
assert is_imo_v486["elevation_m"] is None
is_imo_v159 = rr.metadata(rr.find(provider="is_imo", station="V159"), extra=True).row(0, named=True)
assert is_imo_v159["station_elevation"] == 0.0
assert is_imo_v159["elevation_m"] is None
assert is_imo_v159["elevation_datum"] is None

it_arpae_summary = rr.metadata(rr.find(provider="it_arpae", station="11255"), extra=True).row(0, named=True)
assert it_arpae_summary["station_name"] == "Bobbio"
assert it_arpae_summary["water_body_name"] == "TREBBIA"
assert it_arpae_summary["drainage_area_km2"] is None
assert it_arpae_summary["elevation_m"] == 272.0

it_lombardia_summary = rr.metadata(rr.find(provider="it_lombardia", station="871"), extra=True).row(0, named=True)
assert it_lombardia_summary["station_name"] == "Olginate S.Maria Lavello"
assert it_lombardia_summary["water_body_name"] is None
assert it_lombardia_summary["drainage_area_km2"] is None
assert it_lombardia_summary["elevation_m"] is None
assert it_lombardia_summary["provincia"] == "LC"
assert it_lombardia_summary["quota"] == 198.0

it_piemonte_summary = rr.metadata(rr.find(provider="it_piemonte", station="PIE-001058-900"), extra=True).row(0, named=True)
assert it_piemonte_summary["station_name"] == "CARIGNANO PO"
assert it_piemonte_summary["water_body_name"] == "PO"
assert it_piemonte_summary["drainage_area_km2"] == 3976.0
assert it_piemonte_summary["elevation_m"] == 240.0
it_piemonte_fallback = rr.find(provider="it_piemonte", station="PIE-004233-901")
assert rr.metadata(it_piemonte_fallback).row(0, named=True)["drainage_area_km2"] == 213.0

de_rlp_summary = rr.metadata(rr.find(provider="de_rlp", station="2718040300"), extra=True).row(0, named=True)
assert de_rlp_summary["station_name"] == "Altenahr"
assert de_rlp_summary["water_body_name"] == "Ahr"
assert de_rlp_summary["drainage_area_km2"] is None
assert de_rlp_summary["elevation_m"] == 160.522
assert de_rlp_summary["elevation_datum"] == "DHHN2016"
assert de_rlp_summary["pnp"] == "160,522(DHHN2016)"
de_rlp_burgen = rr.metadata(rr.find(provider="de_rlp", station="2698070000"), extra=True).row(0, named=True)
assert de_rlp_burgen["elevation_m"] == 88977.0
assert de_rlp_burgen["elevation_datum"] == "DHHN2016"
assert de_rlp_burgen["pnp"] == "88977(DHHN2016)"

de_sh_active = rr.metadata(rr.find(provider="de_sh", station="114069"), extra=True).row(0, named=True)
assert de_sh_active["station_name"] == "Treia"
assert de_sh_active["water_body_name"] == "Treene"
assert de_sh_active["drainage_area_km2"] == 480.72
assert de_sh_active["elevation_m"] is None
assert de_sh_active["elevation_datum"] is None
assert de_sh_active["betriebsstatus"] == "in Betrieb"
assert de_sh_active["contact_name"] == "LKN, Husum"
assert de_sh_active["gewaesserfolge"] == "Eider, Nordsee"
assert de_sh_active["stillgelegtAm"] is None
assert de_sh_active["pnp"] == -4.99
assert str(de_sh_active["pnp_gueltig_ab"]) == "2018-01-01"
assert de_sh_active["source_scopes"] == ["ckan_lfu", "llur_stammdaten"]
de_sh_retired = rr.metadata(rr.find(provider="de_sh", station="114396"), extra=True).row(0, named=True)
assert de_sh_retired["betriebsstatus"] == "stillgelegt"
assert str(de_sh_retired["stillgelegtAm"]) == "1997-10-31"
assert abs(de_sh_retired["pnp"] - 25.653999) < 1e-6
de_sh_null_island = rr.find(provider="de_sh", station="114511")
assert de_sh_null_island.locations[0].latitude is None
assert de_sh_null_island.locations[0].longitude is None
de_sh_null_meta = rr.metadata(de_sh_null_island, extra=True).row(0, named=True)
assert de_sh_null_meta["station_name"] == "Bottschlotter See"
assert de_sh_null_meta["drainage_area_km2"] is None
assert de_sh_null_meta["pnp"] is None
assert de_sh_null_meta["pnp_gueltig_ab"] is None
assert de_sh_null_meta["source_scopes"] == ["ckan_lfu"]

it_sir_auto = rr.metadata(rr.find(provider="it_sir", station="TOS01004659"), extra=True).row(0, named=True)
assert it_sir_auto["station_name"] == "Nave di Rosano"
assert it_sir_auto["water_body_name"] == "Arno"
assert abs(it_sir_auto["drainage_area_km2"] - 4095.076777207081) < 1e-9
assert it_sir_auto["elevation_m"] == 78.84
assert it_sir_auto["elevation_datum"] is None
assert it_sir_auto["zero_idrometrico"] == 72.27
assert it_sir_auto["provincia"] == "FI"
assert it_sir_auto["zona"] == "A3"
it_sir_trad = rr.metadata(rr.find(provider="it_sir", station="TOS10004860"), extra=True).row(0, named=True)
assert it_sir_trad["station_name"] == "Burgianico"
assert it_sir_trad["water_body_name"] == "Brana"
assert it_sir_trad["drainage_area_km2"] is None
assert it_sir_trad["elevation_m"] is None
assert it_sir_trad["zero_idrometrico"] is None
assert it_sir_trad["provincia"] == "PT"

it_umbria_full = rr.metadata(rr.find(provider="it_umbria", station="25300"), extra=True).row(0, named=True)
assert it_umbria_full["station_name"] == "Ponticelli"
assert it_umbria_full["water_body_name"] is None
assert it_umbria_full["drainage_area_km2"] is None
assert it_umbria_full["elevation_m"] is None
assert it_umbria_full["elevation_datum"] is None
assert it_umbria_full["COMUNE"] == "CITTA' DELLA PIEVE"
assert it_umbria_full["PROVINCIA"] == "PG"
assert it_umbria_full["LOCALITA"] == "PONTICELLI"
it_umbria_unmatched = rr.metadata(rr.find(provider="it_umbria", station="913200"), extra=True).row(0, named=True)
assert it_umbria_unmatched["station_name"] == "Terria di Contra"
assert it_umbria_unmatched["water_body_name"] is None
assert it_umbria_unmatched["drainage_area_km2"] is None
assert it_umbria_unmatched["elevation_m"] is None
assert it_umbria_unmatched["COMUNE"] == "FERENTILLO"
assert it_umbria_unmatched["PROVINCIA"] is None
assert it_umbria_unmatched["LOCALITA"] is None

thames = rr.metadata(rr.find(provider="uk_nrfa", station="39001")).row(0, named=True)
assert thames["elevation_m"] == 4.7
assert thames["elevation_datum"] == "Ordnance Datum"
ni = rr.metadata(rr.find(provider="uk_nrfa", station="201002")).row(0, named=True)
assert ni["elevation_m"] == 61.0
assert ni["elevation_datum"] == "Malin Head"
null_elev = rr.metadata(rr.find(provider="uk_nrfa", station="15046")).row(0, named=True)
assert null_elev["elevation_m"] is None
assert null_elev["elevation_datum"] == "Ordnance Datum"

za_iucma_summary = rr.metadata(rr.find(provider="za_iucma", station="X3H001"), extra=True).row(0, named=True)
assert za_iucma_summary["station_name"] == "Sabie at Sabie"
assert za_iucma_summary["water_body_name"] is None
assert za_iucma_summary["drainage_area_km2"] is None
assert za_iucma_summary["elevation_m"] is None
assert za_iucma_summary["sub_basin"] == "Sabie-Sand"

de_bw_summary = rr.metadata(rr.find(provider="de_bw", station="105"), extra=True).row(0, named=True)
assert de_bw_summary["station_name"] == "Kirchen-Hausen"
assert de_bw_summary["water_body_name"] == "Donau"
assert de_bw_summary["drainage_area_km2"] is None
assert de_bw_summary["elevation_m"] is None
assert de_bw_summary["elevation_datum"] is None

de_berlin_stage = rr.metadata(rr.find(provider="de_berlin", station="5827700"), extra=True).row(0, named=True)
assert de_berlin_stage["station_name"] == "Sophienwerder"
assert de_berlin_stage["water_body_name"] == "Spree"
assert de_berlin_stage["drainage_area_km2"] is None
assert de_berlin_stage["elevation_m"] == 28.0
assert de_berlin_stage["elevation_datum"] == "NHN"
assert de_berlin_stage["Betreiber"] == "Land Berlin"
assert de_berlin_stage["Flusskilometer"] == 0.6
de_berlin_owq = rr.metadata(rr.find(provider="de_berlin", station="141"), extra=True).row(0, named=True)
assert de_berlin_owq["station_name"] == "MS Mühlendammschleuse"
assert de_berlin_owq["elevation_m"] is None
assert de_berlin_owq["elevation_datum"] is None
assert de_berlin_owq["Messstellenstatus"] == "Inaktiv"

empty = rr.pick(rr.pick(selection, quantity="discharge"), quantity="stage")
assert_frame_equal(rr.metadata(empty), pl.DataFrame(schema=core_schema))
assert rr.metadata_by_provider(empty) == {}
assert rr.metadata_fields(empty).is_empty()
"""
