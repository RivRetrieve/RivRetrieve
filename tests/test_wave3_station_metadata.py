"""Source-independent tests for Wave 3 station metadata curation and scoped projections."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import polars as pl
import pytest

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4


def test_ba_fhmzbih_station_metadata_fields_and_notice() -> None:
    from rivretrieve._internal.providers.ba_fhmzbih import origins

    assert hasattr(origins, "STATION_METADATA_NOTICE")
    assert "MIT" in origins.STATION_METADATA_NOTICE
    assert (
        "src/rivretrieve/_internal/providers/ba_fhmzbih/origins.py",
        "STATION_METADATA_NOTICE",
    ) in origins.CATALOGUE_BUILD_DECLARATIONS

    by_name = {field.source_field: field for field in origins.STATION_METADATA_FIELDS}
    assert set(by_name) == {
        "metadata_station_name",
        "metadata_river_name",
        "metadata_CATCHMENT_SIZE",
        "metadata_catchment_name",
        "metadata_site_no",
    }
    assert by_name["metadata_station_name"].core_column == "station_name"
    assert by_name["metadata_river_name"].core_column == "water_body_name"
    assert by_name["metadata_CATCHMENT_SIZE"].core_column == "drainage_area_km2"

    native = stamp_native_table(
        pl.DataFrame(
            {
                "metadata_station_no": ["4024", "4510"],
                "metadata_station_name": ["HS Maglaj", "HS Ripač"],
                "metadata_river_name": ["Bosna", "Una"],
                "metadata_CATCHMENT_SIZE": ["1600.00 km²", ""],
                "metadata_catchment_name": ["Bosna", "Una"],
                "metadata_site_no": ["4", "2"],
            }
        ),
        RetrievedAt(datetime(2026, 8, 2, tzinfo=UTC)),
    )
    stations = pl.DataFrame({"provider_id": ["ba_fhmzbih", "ba_fhmzbih"], "station_id": ["4024", "4510"]})
    table, _ = build_station_metadata_v4(
        "ba_fhmzbih",
        native,
        stations,
        Field(NativeColumn("metadata_station_no")),
        origins.STATION_METADATA_FIELDS,
    )
    rows = {row["station_id"]: row for row in table.iter_rows(named=True)}
    assert rows["4024"]["station_name"] == "HS Maglaj"
    assert rows["4024"]["water_body_name"] == "Bosna"
    assert rows["4024"]["drainage_area_km2"] == pytest.approx(1600.0)
    assert rows["4024"]["metadata_CATCHMENT_SIZE"] == "1600.00 km²"
    assert rows["4024"]["metadata_catchment_name"] == "Bosna"
    assert rows["4024"]["metadata_site_no"] == "4"
    assert rows["4510"]["drainage_area_km2"] is None


def test_be_wal_curated_kiwis_metadata_excludes_pii() -> None:
    from rivretrieve._internal.providers.be_wal import origins
    from rivretrieve._internal.providers.be_wal.generate_catalogue import station_native_and_associations

    by_name = {field.source_field: field for field in origins.STATION_METADATA_FIELDS}
    expected_extras = {
        "TYPE_STATION",
        "ADMINISTRATEUR",
        "RESEAUX",
        "site_no",
        "site_name",
        "object_type",
        "station_status",
        "PAYS",
        "REGION",
        "PROVINCE",
        "COMMUNE_LOCALITE",
        "ISIN_COMMUNE",
        "DISTHYDRO",
        "BV_DCE",
        "BASSIN_GESTION_WEB",
        "CATEGORIE_COURS_DEAU",
        "river_code",
        "STA_PUBINT",
        "STATEL",
        "STABILITE_JAUGE",
        "station_longname",
        "station_timezone",
    }
    assert expected_extras <= set(by_name)
    assert "COD_HYDROGRAPHE" not in by_name
    assert "ADRESSE" not in by_name
    assert "station_gauge_datum" not in by_name

    st_row = {
        "station_no": "3643",
        "station_id": "11893",
        "station_name": "CHAUDFONTAINE",
        "station_longname": "CHAUDFONTAINE Pont",
        "river_name": "Vesdre",
        "CATCHMENT_SIZE": "683,26 km²",
        "station_latitude": "50.58",
        "station_longitude": "5.64",
        "station_local_x": "240000.0",
        "station_local_y": "142000.0",
        "station_georefsystem": "Lambert 72",
        "TYPE_STATION": "Limnimètre",
        "ADMINISTRATEUR": "DGH",
        "RESEAUX": "Direction de la Gestion hydrologique",
        "site_no": "DGH",
        "site_name": "Direction de la Gestion hydrologique",
        "object_type": "General;Limnimétrie DGH",
        "station_status": "Active",
        "PAYS": "Belgique",
        "REGION": "WALLONIE",
        "PROVINCE": "LIEGE",
        "COMMUNE_LOCALITE": "",
        "ISIN_COMMUNE": "Chaudfontaine",
        "DISTHYDRO": "District de la Meuse",
        "BV_DCE": "Vesdre / VE",
        "BASSIN_GESTION_WEB": "Vesdre",
        "CATEGORIE_COURS_DEAU": "Catégorie 1",
        "river_code": "123456",
        "STA_PUBINT": "",
        "STATEL": "yes",
        "STABILITE_JAUGE": "",
        "station_timezone": "(UTC+01:00) Brussels, Copenhagen, Madrid, Paris",
        "station_utcoffset": "-60",
        "station_gauge_datum": "100.0",
        "station_gauge_datum_unit": "DNG",
        "COD_HYDROGRAPHE": "Staff Person",
    }
    ts_row = {
        "station_no": "3643",
        "station_name": "CHAUDFONTAINE",
        "ts_id": "1001",
        "ts_name": "20-Debit.Jour.Moyen",
        "ts_shortname": "Test",
        "ts_path": "DGH/3643/20-Debit.Jour.Moyen",
        "stationparameter_name": "Débit",
        "ts_unitsymbol": "m³/s",
        "from": "2020-01-01T00:00:00.000+01:00",
        "to": "2026-11-23T00:00:00.000+01:00",
    }
    native, _ = station_native_and_associations(
        [st_row],
        [ts_row],
        empty_check_payloads=(),
        retrieved_at=RetrievedAt(datetime(2026, 11, 23, 20, 0, tzinfo=UTC)),
    )
    assert "COD_HYDROGRAPHE" not in native.data.columns
    stations = pl.DataFrame({"provider_id": ["be_wal"], "station_id": ["3643"]})
    table, _ = build_station_metadata_v4(
        "be_wal",
        native,
        stations,
        Field(NativeColumn("station_no")),
        origins.STATION_METADATA_FIELDS,
    )
    row = table.row(0, named=True)
    assert row["RESEAUX"] == "Direction de la Gestion hydrologique"
    assert row["DISTHYDRO"] == "District de la Meuse"
    assert row["ISIN_COMMUNE"] == "Chaudfontaine"
    assert row["COMMUNE_LOCALITE"] is None
    assert row["STA_PUBINT"] is None


def test_bg_nimh_verbatim_bulgarian_headers() -> None:
    from rivretrieve._internal.providers.bg_nimh import origins
    from rivretrieve._internal.providers.bg_nimh.generate_catalogue import STATION_SOURCE_SCHEMA, parse_reki_const

    reki_sample = (
        "БАСЕЙН,№ ХМС,РЕКА,МЕСТОПОЛОЖЕНИЕ,Qmin [m3/s],Qср. [m3/s],Qmax [m3/s]\n"
        "Дунавски басейн,16850,Огоста,Мизия,2.000,18.273,735.000\n"
    ).encode()
    assert parse_reki_const(reki_sample) == {"16850": {"БАСЕЙН": "Дунавски басейн"}}

    by_name = {field.source_field: field for field in origins.STATION_METADATA_FIELDS}
    assert set(by_name) == {
        "пункт",
        "река",
        "стар № ХМС",
        "водно тяло",
        "честота (воден стоеж)",
        "БАСЕЙН",
    }
    assert by_name["пункт"].core_column == "station_name"
    assert by_name["река"].core_column == "water_body_name"
    assert by_name["БАСЕЙН"].source_scope == "reki_data_const_b"
    assert "пункт" in STATION_SOURCE_SCHEMA
    assert "БАСЕЙН" in STATION_SOURCE_SCHEMA


def test_cz_chmi_curated_fields_and_official_docs() -> None:
    from rivretrieve._internal.providers.cz_chmi import origins

    by_name = {field.source_field: field for field in origins.STATION_METADATA_FIELDS}
    assert set(by_name) == {"PLO_STA", "STATION_NAME", "STREAM_NAME", "DBC", "HLGP4"}
    for field in origins.STATION_METADATA_FIELDS:
        assert field.description is not None and field.description.strip()
        assert field.reference_url == "https://opendata.chmi.cz/hydrology/read_me/Popis_kodu_historical.pdf"


def test_de_pegelonline_curated_fields_and_notice() -> None:
    from rivretrieve._internal.providers.de_pegelonline import origins

    by_name = {field.source_field: field for field in origins.STATION_METADATA_FIELDS}
    assert set(by_name) == {
        "longname",
        "shortname",
        "water_longname",
        "water_shortname",
        "number",
        "km",
        "agency",
        "w_gauge_zero_value",
    }
    assert by_name["km"].source_unit == "km"
    assert by_name["km"].core_column is None
    assert "source names and absence remain unchanged" not in origins.STATION_METADATA_NOTICE
    for field in origins.STATION_METADATA_FIELDS:
        assert field.description is not None and field.description.strip()
        assert field.reference_url == "https://www.pegelonline.wsv.de/webservice/dokuRestapi"


def test_fr_hydroportail_projects_station_and_site_fields() -> None:
    from rivretrieve._internal.providers.fr_hydroportail import origins
    from rivretrieve._internal.providers.fr_hydroportail.station_metadata import project_station_metadata

    assert hasattr(origins, "STATION_METADATA_NOTICE")
    assert "MIT" in origins.STATION_METADATA_NOTICE
    assert (
        "src/rivretrieve/_internal/providers/fr_hydroportail/origins.py",
        "STATION_METADATA_NOTICE",
    ) in origins.CATALOGUE_BUILD_DECLARATIONS
    assert (
        "src/rivretrieve/_internal/providers/fr_hydroportail/station_metadata.py",
        "project_station_metadata",
    ) in origins.CATALOGUE_BUILD_DECLARATIONS

    native = stamp_native_table(
        pl.DataFrame(
            {
                "bookmarkCode": ["A100001001"],
                "site_code": ["A1000010"],
                "label": ["Le Rhin à Bâle [Station]"],
                "entityStatus": ["active"],
                "x": [7.58],
                "y": [47.55],
                "station_json": [json.dumps({"bookmarkCode": "A100001001", "label": "Le Rhin à Bâle [Station]"})],
                "site_json": [json.dumps({"bookmarkCode": "A1000010", "label": "Le Rhin à Bâle"})],
            }
        ),
        RetrievedAt(datetime(2026, 9, 13, tzinfo=UTC)),
    )
    stations = pl.DataFrame({"provider_id": ["fr_hydroportail"], "station_id": ["A100001001"]})
    table, _ = project_station_metadata(native, stations)
    row = table.row(0, named=True)
    assert row["station_name"] == "Le Rhin à Bâle [Station]"
    assert row["entityStatus"] == "active"
    assert row["site_bookmarkCode"] == "A1000010"
    assert row["site_label"] == "Le Rhin à Bâle"


def test_it_arpae_verbatim_river_gauge_datum_and_extras() -> None:
    from rivretrieve._internal.providers.it_arpae import origins
    from rivretrieve._internal.providers.it_arpae.generate_catalogue import NATIVE_STATION_SCHEMA

    assert "river_gauge_datum" in NATIVE_STATION_SCHEMA
    assert "river_gauge_datum_m" not in NATIVE_STATION_SCHEMA
    assert "macroarea_name" in NATIVE_STATION_SCHEMA
    by_name = {field.source_field: field for field in origins.STATION_METADATA_FIELDS}
    assert set(by_name) == {
        "name",
        "subbasin_name",
        "height",
        "basin_name",
        "macroarea_name",
        "region_name",
        "province_name",
        "municipality_name",
        "owner",
        "maintainer",
        "river_gauge_datum",
    }
    assert by_name["river_gauge_datum"].core_column is None
    assert by_name["river_gauge_datum"].source_unit == "m"


def test_it_bolzano_scoped_multilingual_projection() -> None:
    from rivretrieve._internal.providers.it_bolzano import origins
    from rivretrieve._internal.providers.it_bolzano.generate_catalogue import STATION_SOURCE_SCHEMA
    from rivretrieve._internal.providers.it_bolzano.station_metadata import project_station_metadata

    assert (
        "src/rivretrieve/_internal/providers/it_bolzano/station_metadata.py",
        "project_station_metadata",
    ) in origins.CATALOGUE_BUILD_DECLARATIONS

    native = stamp_native_table(
        pl.DataFrame(
            [
                {
                    "station_id": "14750PG",
                    "source_register": "v1_stations",
                    "latitude": 46.63,
                    "longitude": 10.95,
                    "epsg25832_easting": 649000.0,
                    "epsg25832_northing": 5166000.0,
                    "SCODE": "14750PG",
                    "NAME_I": "Adige - Stava",
                    "NAME_D": "Etsch - Staben",
                    "NAME_L": "Etsch - Staben",
                    "NAME_E": "Etsch - Staben",
                    "ALT": 0.0,
                    "CODE": None,
                    "NAME_IT": None,
                    "NAME_DE": None,
                    "NAME_LD": None,
                    "NAME_EN": None,
                    "ELEVATION": None,
                    "q_source": None,
                    "w_source": "v1_sensors",
                    "wt_source": "v1_sensors",
                },
                {
                    "station_id": "22330PG",
                    "source_register": "wfs_gauging_stations",
                    "latitude": 46.72,
                    "longitude": 11.19,
                    "epsg25832_easting": 667000.0,
                    "epsg25832_northing": 5176000.0,
                    "SCODE": None,
                    "NAME_I": None,
                    "NAME_D": None,
                    "NAME_L": None,
                    "NAME_E": None,
                    "ALT": None,
                    "CODE": "22330PG",
                    "NAME_IT": "PASSIRIO A SALTUSIO",
                    "NAME_DE": "PASSER BEI SALTAUS",
                    "NAME_LD": "PASSER BEI SALTAUS",
                    "NAME_EN": "NULL",
                    "ELEVATION": 471.0,
                    "q_source": "ts_witness_retired",
                    "w_source": "ts_witness_retired",
                    "wt_source": None,
                },
            ],
            schema=STATION_SOURCE_SCHEMA,
        ),
        RetrievedAt(datetime(2026, 12, 18, tzinfo=UTC)),
    )
    stations = pl.DataFrame({"provider_id": ["it_bolzano", "it_bolzano"], "station_id": ["14750PG", "22330PG"]})
    table, _ = project_station_metadata(native, stations)
    rows = {row["station_id"]: row for row in table.iter_rows(named=True)}
    assert rows["14750PG"]["source_scopes"] == ["v1_stations"]
    assert rows["14750PG"]["station_name"] == "Adige - Stava"
    assert rows["14750PG"]["NAME_D"] == "Etsch - Staben"
    assert rows["14750PG"]["elevation_m"] == 0.0
    assert rows["22330PG"]["source_scopes"] == ["wfs_gauging_stations"]
    assert rows["22330PG"]["station_name"] == "PASSIRIO A SALTUSIO"
    assert rows["22330PG"]["NAME_DE"] == "PASSER BEI SALTAUS"
    assert rows["22330PG"]["NAME_EN"] == "NULL"
    assert rows["22330PG"]["elevation_m"] == 471.0


def test_it_piemonte_scoped_verbatim_projection() -> None:
    from rivretrieve._internal.providers.it_piemonte import origins
    from rivretrieve._internal.providers.it_piemonte.generate_catalogue import NATIVE_STATION_SCHEMA
    from rivretrieve._internal.providers.it_piemonte.station_metadata import project_station_metadata

    assert (
        "src/rivretrieve/_internal/providers/it_piemonte/station_metadata.py",
        "project_station_metadata",
    ) in origins.CATALOGUE_BUILD_DECLARATIONS
    assert "denominazione" in NATIVE_STATION_SCHEMA
    assert "station_name" not in NATIVE_STATION_SCHEMA

    native = stamp_native_table(
        pl.DataFrame(
            [
                {
                    "station_id": "PIE-004233-901",
                    "latitude": 44.31,
                    "longitude": 7.41,
                    "source_registry": "meteoidro",
                    "has_datum_shift_note": False,
                    "record_start_date": date(1995, 1, 1),
                    "record_end_date": date(2025, 12, 31),
                    "denominazione": "ANDONNO GESSO",
                    "corso_acqua": "GESSO",
                    "quota_stazione": 725.0,
                    "superficie_bacino": 213.0,
                    "codice_stazione": "S1234",
                    "zero_idrometrico": 721.5,
                    "bacino_idrografico": "STURA DI DEMONTE",
                    "comune": "VALDIERI",
                    "codice_istat_comune": "004233",
                    "sigla_prov": "CN",
                    "indirizzo_localita": "PONTE",
                    "tipo_staz": "I",
                    "data_inizio_dati": date(1995, 1, 1),
                    "data_fine_dati": date(2025, 12, 31),
                    "note": None,
                    "name": None,
                    "river": None,
                    "quote": None,
                    "basin_surface": None,
                    "zero_hydrometric": None,
                    "basin": None,
                    "municipality": None,
                    "province": None,
                    "province_sign": None,
                    "region": None,
                    "area": None,
                    "locality": None,
                    "station_type": None,
                    "date_start_publication": None,
                    "stazione": None,
                    "flora_comune": None,
                    "periodo": None,
                },
                {
                    "station_id": "PIE-001292-900",
                    "latitude": 45.14,
                    "longitude": 7.62,
                    "source_registry": "rischi_naturali",
                    "has_datum_shift_note": False,
                    "record_start_date": None,
                    "record_end_date": None,
                    "denominazione": None,
                    "corso_acqua": None,
                    "quota_stazione": None,
                    "superficie_bacino": None,
                    "codice_stazione": None,
                    "zero_idrometrico": None,
                    "bacino_idrografico": None,
                    "comune": None,
                    "codice_istat_comune": None,
                    "sigla_prov": None,
                    "indirizzo_localita": None,
                    "tipo_staz": None,
                    "data_inizio_dati": None,
                    "data_fine_dati": None,
                    "note": None,
                    "name": "VENARIA CERONDA",
                    "river": "CERONDA",
                    "quote": 253.0,
                    "basin_surface": 171.0,
                    "zero_hydrometric": 246.06,
                    "basin": "STURA DI LANZO",
                    "municipality": "VENARIA REALE",
                    "province": "PROVINCIA DI TORINO",
                    "province_sign": "TO",
                    "region": "PIEMONTE",
                    "area": "Piem-L",
                    "locality": "PASSERELLA PEDONALE",
                    "station_type": "IPT",
                    "date_start_publication": "1997-12-24 00:00:00",
                    "stazione": None,
                    "flora_comune": None,
                    "periodo": None,
                },
                {
                    "station_id": "PIE-006037-700",
                    "latitude": 44.83,
                    "longitude": 8.62,
                    "source_registry": "flora",
                    "has_datum_shift_note": False,
                    "record_start_date": date(1997, 1, 1),
                    "record_end_date": date(2021, 12, 31),
                    "denominazione": None,
                    "corso_acqua": None,
                    "quota_stazione": None,
                    "superficie_bacino": None,
                    "codice_stazione": None,
                    "zero_idrometrico": None,
                    "bacino_idrografico": None,
                    "comune": None,
                    "codice_istat_comune": None,
                    "sigla_prov": None,
                    "indirizzo_localita": None,
                    "tipo_staz": None,
                    "data_inizio_dati": None,
                    "data_fine_dati": None,
                    "note": None,
                    "name": None,
                    "river": None,
                    "quote": None,
                    "basin_surface": None,
                    "zero_hydrometric": None,
                    "basin": None,
                    "municipality": None,
                    "province": None,
                    "province_sign": None,
                    "region": None,
                    "area": None,
                    "locality": None,
                    "station_type": None,
                    "date_start_publication": None,
                    "stazione": "Orba a Casalcermelli",
                    "flora_comune": "Casal Cermelli",
                    "periodo": "1997-2021",
                },
            ],
            schema=NATIVE_STATION_SCHEMA,
        ),
        RetrievedAt(datetime(2026, 12, 18, tzinfo=UTC)),
    )
    stations = pl.DataFrame(
        {
            "provider_id": ["it_piemonte"] * 3,
            "station_id": ["PIE-001292-900", "PIE-004233-901", "PIE-006037-700"],
        }
    )
    table, _ = project_station_metadata(native, stations)
    rows = {row["station_id"]: row for row in table.iter_rows(named=True)}
    assert rows["PIE-004233-901"]["source_scopes"] == ["meteoidro"]
    assert rows["PIE-004233-901"]["station_name"] == "ANDONNO GESSO"
    assert rows["PIE-004233-901"]["water_body_name"] == "GESSO"
    assert rows["PIE-004233-901"]["drainage_area_km2"] == pytest.approx(213.0)
    assert rows["PIE-004233-901"]["meteoidro.comune"] == "VALDIERI"
    assert rows["PIE-004233-901"]["zero_idrometrico"] == pytest.approx(721.5)
    assert rows["PIE-001292-900"]["source_scopes"] == ["rischi_naturali"]
    assert rows["PIE-001292-900"]["station_name"] == "VENARIA CERONDA"
    assert rows["PIE-001292-900"]["water_body_name"] == "CERONDA"
    assert rows["PIE-001292-900"]["drainage_area_km2"] == pytest.approx(171.0)
    assert rows["PIE-001292-900"]["zero_hydrometric"] == pytest.approx(246.06)
    assert rows["PIE-006037-700"]["source_scopes"] == ["flora"]
    assert rows["PIE-006037-700"]["station_name"] == "Orba a Casalcermelli"
    assert rows["PIE-006037-700"]["water_body_name"] is None
    assert rows["PIE-006037-700"]["flora.comune"] == "Casal Cermelli"
    assert rows["PIE-006037-700"]["periodo"] == "1997-2021"
