"""Focused unit and contract tests for Italy (Tuscany) SIR (``it_sir``) Step 2 catalogue."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
)
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.it_sir.generate_catalogue import (
    EXCLUDED_NON_RIVER_IDS,
    NATIVE_SOURCE_SCHEMA,
    build_catalogue,
    csv_has_observations,
    parse_census_products,
    station_native_table,
)
from rivretrieve._internal.providers.it_sir.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    VERIFIED_CITATION,
    VERIFIED_LICENSE,
    SirMixedCoordinateConversion,
    SirMixedCrsConversion,
    build_acquisition_provenance,
)


def _sample_ajax_sir() -> bytes:
    # Include an accented Latin-1 byte (0xf2 = 'ò') to verify raw Latin-1 decoding,
    # a kept WFS river station with quota=0 sentinel, a kept negative-quota river station,
    # an excluded hysto=0 station, an excluded marine station, an excluded lake station,
    # and an excluded karst cave station.
    payload = (
        '{"type":"featureCollection","features":['
        '{"id":"TOS01004005","name":"Carrara","lon":10.103,"lat":44.082,"manager":"REG-TOS","hysto":1,'
        '"description":"<h6><b>TOS01004005 &bull; Carrara</b></h6><b>(Stazione autom.)</b><br />'
        "<b>Com.</b> Carrara (MS)<br /><b>Fiume</b> Carrione<br /><b>WGS84 [&deg;]</b> Lat 44.082 Lon 10.103<br />"
        '<b>Quota staz. slm [m]</b> 108.00<br />idrometro"},'
        '{"id":"TOS01004731","name":"Ponte di Scandicci","lon":11.194,"lat":43.755,"manager":"REG-TOS","hysto":1,'
        '"description":"<h6><b>TOS01004731 &bull; Ponte di Scandicci</b></h6><b>(Stazione autom.)</b><br />'
        "<b>Com.</b> Scandicci (FI)<br /><b>Fiume</b> Greve<br /><b>WGS84 [&deg;]</b> Lat 43.755 Lon 11.194<br />"
        '<b>Quota staz. slm [m]</b> 0.00<br />idrometro"},'
        '{"id":"TOS02004369","name":"Bocca di Serchio","lon":10.275,"lat":43.785,"manager":"REG-TOS","hysto":1,'
        '"description":"<h6><b>TOS02004369 &bull; Bocca di Serchio</b></h6><b>(Stazione autom.)</b><br />'
        "<b>Com.</b> San Giuliano Terme (PI)<br /><b>Fiume</b> Serchio<br /><b>WGS84 [&deg;]</b> Lat 43.785 Lon 10.275<br />"
        '<b>Quota staz. slm [m]</b> -0.23<br />idrometro"},'
        '{"id":"TOS13000001","name":"Sonda Rosano","lon":11.411,"lat":43.784,"manager":"REG-TOS","hysto":1,'
        '"description":"<h6><b>TOS13000001 &bull; Sonda Rosano</b></h6><b>(Stazione autom.)</b><br />'
        "<b>Com.</b> Pontassieve (FI)<br /><b>WGS84 [&deg;]</b> Lat 43.784 Lon 11.411<br />"
        '<b>Quota staz. slm [m]</b> 85.00<br />idrometro, termometro acqua"},'
        '{"id":"TOS03005402","name":"Strada dei 4 comuni","lon":10.714,"lat":43.244,"manager":"REG-TOS","hysto":0,'
        '"description":"<h6><b>TOS03005402 &bull; Strada dei 4 comuni</b></h6><b>(Stazione autom.)</b><br />'
        '<b>Com.</b> Monteverdi (PI)<br /><b>Fiume</b> Sterza<br /><b>Quota staz. slm [m]</b> 0.00<br />idrometro"},'
        '{"id":"TOS01005981","name":"Livorno Mareografo","lon":10.300,"lat":43.550,"manager":"REG-TOS","hysto":1,'
        '"description":"<h6><b>TOS01005981 &bull; Livorno Mareografo</b></h6><b>(Stazione autom.)</b><br />'
        '<b>Com.</b> Livorno (LI)<br /><b>Fiume</b> Mare<br /><b>Quota staz. slm [m]</b> 0.00<br />idrometro"},'
        '{"id":"TOS02004081","name":"Torre del Lago","lon":10.305,"lat":43.825,"manager":"REG-TOS","hysto":1,'
        '"description":"<h6><b>TOS02004081 &bull; Torre del Lago</b></h6><b>(Stazione autom.)</b><br />'
        '<b>Com.</b> Viareggio (LU)<br /><b>Fiume</b> Lago Massaciuccoli<br /><b>Quota staz. slm [m]</b> 1.00<br />idrometro"},'
        '{"id":"TOS13000016","name":"Equi Grotte","lon":10.152,"lat":44.167,"manager":"REG-TOS","hysto":1,'
        '"description":"<h6><b>TOS13000016 &bull; Equi Grotte</b></h6><b>(Stazione autom.)</b><br />'
        '<b>Com.</b> Massa (MS)<br /><b>Quota staz. slm [m]</b> <br />idrometro, termometro acqua"}'
        "]}"
    )
    return payload.encode("latin-1")


def _sample_ajax_trad() -> bytes:
    payload = (
        '{"type":"featureCollection","features":['
        '{"id":"TOS10005700","name":"Casamallecchi ò","lon":11.0,"lat":43.0,"manager":"REG-TOS","hysto":1,'
        '"description":"<h6><b>TOS10005700 &bull; Casamallecchi ò</b></h6><b>(Stazione trad.)</b><br />'
        "<b>Com.</b> Campo nell\u2019Elba (LI)<br /><b>Fiume</b> Merse<br /><b>WGS84 [&deg;]</b> Lat 43.000 Lon 11.000<br />"
        '<b>Quota staz. slm [m]</b> <br />idrometro"}'
        "]}"
    )
    return payload.encode("cp1252")


def _sample_wfs_idrometri() -> dict[str, object]:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [1588321.62370682, 4881587.54270292]},
                "properties": {
                    "id_stazione": "TOS01004005",
                    "nome": "Carrara",
                    "comune": "Carrara",
                    "provincia": "MS",
                    "zero_idrometrico": 95.69,
                    "quota": 108,
                    "gc": "GCTN",
                    "zona": "V",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [1676524.0, 4846990.0]},
                "properties": {
                    "id_stazione": "TOS01004731",
                    "nome": "Ponte di Scandicci",
                    "comune": "Scandicci",
                    "provincia": "FI",
                    "zero_idrometrico": 42.26,
                    "quota": 0,
                    "gc": "GCVI",
                    "zona": "B",
                },
            },
        ],
    }


def _sample_wfs_bacini() -> dict[str, object]:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "id": 1,
                    "nome_bacin": "Carrara",
                    "id_stazion": "TOS01004005",
                    "sup_kmq": 48.25,
                    "count_pluvio_bac": 3,
                },
            },
            {
                "type": "Feature",
                "properties": {
                    "id": 159,
                    "nome_bacin": "Ponte di Scandicci",
                    "id_stazion": "TO001004731",  # Upstream typo: must remain unmapped!
                    "sup_kmq": 280.709,
                    "count_pluvio_bac": 6,
                },
            },
        ],
    }


def _sample_provenance(tmp_path: Path):
    lic = tmp_path / "licenze.html"
    lic.write_text(
        f"<p>I dati pubblicati dal Settore Idrologico e Geologico Regionale (SIR) - Regione Toscana sono distribuiti con licenza {VERIFIED_LICENSE}.</p>"
        f"<p>{VERIFIED_CITATION}</p>",
        encoding="utf-8",
    )
    import hashlib

    raw = lic.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    rec = RecordingReference(
        recording_id="it-sir-terms-licenze",
        repository_path="licenze.html",
        source_url="https://www.sir.toscana.it/licenze",
        retrieved_at="2026-12-21T19:08:00+00:00",
        sha256=sha,
        media_type="text/html",
    )
    acqs = (
        AcquisitionRecord(
            acquisition_id="it-sir-ajax-inventory",
            method="http_request",
            instant_type="retrieval",
            description="SIR AJAX inventory",
            requested_from=("https://www.sir.toscana.it/open_layers/ajax_stations.php",),
            retrieved_at_start="2026-12-21T19:08:00+00:00",
        ),
        AcquisitionRecord(
            acquisition_id="it-sir-wfs-gis",
            method="http_request",
            instant_type="retrieval",
            description="SIR WFS layers",
            requested_from=("https://geo.sir.toscana.it/geoserver/geo/ows",),
            retrieved_at_start="2026-12-21T19:08:10+00:00",
        ),
        AcquisitionRecord(
            acquisition_id="it-sir-census",
            method="http_request",
            instant_type="retrieval",
            description="SIR station-product census",
            requested_from=("https://www.sir.toscana.it/archivio/stazione_full.php",),
            retrieved_at_start="2026-12-21T20:40:00+00:00",
        ),
        AcquisitionRecord(
            acquisition_id="it-sir-witnesses",
            method="http_request",
            instant_type="retrieval",
            description="SIR observation witnesses",
            requested_from=("https://www.sir.toscana.it/archivio/download.php",),
            retrieved_at_start="2026-12-21T19:09:00+00:00",
        ),
        AcquisitionRecord(
            acquisition_id="it-sir-series-docs",
            method="http_request",
            instant_type="retrieval",
            description="SIR validation and archive docs",
            requested_from=("https://www.sir.toscana.it/criteri-validazione",),
            retrieved_at_start="2026-12-22T10:49:20+00:00",
        ),
        AcquisitionRecord(
            acquisition_id="it-sir-terms-licenze",
            method="http_request",
            instant_type="retrieval",
            description="SIR licence page",
            requested_from=("https://www.sir.toscana.it/licenze",),
            retrieved_at_start="2026-12-21T19:08:00+00:00",
            recording_ids=("it-sir-terms-licenze",),
        ),
    )
    bindings = (
        FactBinding(
            fact_group="ajax_inventory",
            facts=("source.station.ajax_inventory", "source.station.crs_epsg4326"),
            source_id="it_sir",
            acquisition_id="it-sir-ajax-inventory",
        ),
        FactBinding(
            fact_group="wfs_gis",
            facts=(
                "source.station.wfs_idrometri",
                "source.station.wfs_bacini",
                "source.station.zero_idrometrico_unit",
            ),
            source_id="it_sir",
            acquisition_id="it-sir-wfs-gis",
        ),
        FactBinding(
            fact_group="census",
            facts=("source.product.archive_legends", "source.station_product.census"),
            source_id="it_sir",
            acquisition_id="it-sir-census",
        ),
        FactBinding(
            fact_group="witnesses",
            facts=("source.station_product.observation_witnesses",),
            source_id="it_sir",
            acquisition_id="it-sir-witnesses",
        ),
        FactBinding(
            fact_group="series_docs",
            facts=(
                "source.series.validation_and_archive_docs",
                "source.series.multistation_witnesses",
            ),
            source_id="it_sir",
            acquisition_id="it-sir-series-docs",
        ),
        FactBinding(
            fact_group="terms",
            facts=("source.provider.license", "source.provider.citation", "source.provider.terms"),
            source_id="it_sir",
            acquisition_id="it-sir-terms-licenze",
        ),
    )
    statements = (
        SourceStatement(
            kind="license",
            exact_text=VERIFIED_LICENSE,
            recording_id="it-sir-terms-licenze",
            fact="source.provider.license",
            verification_status="verified_public_recording",
        ),
        SourceStatement(
            kind="citation",
            exact_text=VERIFIED_CITATION,
            recording_id="it-sir-terms-licenze",
            fact="source.provider.citation",
            verification_status="verified_public_recording",
        ),
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="native.parquet",
            revision="0" * 40,
            sha256="0" * 64,
            byte_size=123,
        ),
        (rec,),
        acquisitions=acqs,
        source_bindings=bindings,
        statements=statements,
    )


def test_mixed_coordinate_and_crs_conversions() -> None:
    coord_conv = SirMixedCoordinateConversion()
    crs_conv = SirMixedCrsConversion()

    # WFS EPSG:3003 row reprojects to WGS84 near Carrara (44.082, 10.103)
    wfs_row = {
        "wfs_x_epsg3003": 1588321.62370682,
        "wfs_y_epsg3003": 4881587.54270292,
        "ajax_lat": 44.082,
        "ajax_lon": 10.103,
    }
    lat = coord_conv.apply("latitude", NativeColumn("wfs_y_epsg3003"), wfs_row)
    lon = coord_conv.apply("longitude", NativeColumn("wfs_x_epsg3003"), wfs_row)
    assert isinstance(lat, float) and isinstance(lon, float)
    assert abs(lat - 44.082) < 0.002
    assert abs(lon - 10.103) < 0.002
    assert crs_conv.apply("crs", NativeColumn("wfs_x_epsg3003"), wfs_row) == "EPSG:4326"

    # Non-WFS valid AJAX row falls back to AJAX WGS84
    ajax_row = {"wfs_x_epsg3003": None, "wfs_y_epsg3003": None, "ajax_lat": 43.784, "ajax_lon": 11.411}
    assert coord_conv.apply("latitude", NativeColumn("wfs_y_epsg3003"), ajax_row) == 43.784
    assert coord_conv.apply("longitude", NativeColumn("wfs_x_epsg3003"), ajax_row) == 11.411
    assert crs_conv.apply("crs", NativeColumn("wfs_x_epsg3003"), ajax_row) == "EPSG:4326"

    # (43.0, 11.0) traditional placeholder masks to None and emits crs='unknown'
    ph_row = {"wfs_x_epsg3003": None, "wfs_y_epsg3003": None, "ajax_lat": 43.0, "ajax_lon": 11.0}
    assert coord_conv.apply("latitude", NativeColumn("wfs_y_epsg3003"), ph_row) is None
    assert coord_conv.apply("longitude", NativeColumn("wfs_x_epsg3003"), ph_row) is None
    assert crs_conv.apply("crs", NativeColumn("wfs_x_epsg3003"), ph_row) == "unknown"


def test_parse_census_products_and_csv_has_observations() -> None:
    full_html = b'<b><a href="javascript:void(0)" onclick="getDataDetail(\'pluvio\',2026)">Archivio storico</a></b>'
    legend_html = (
        b"onclick=\"getDataDetail('idro_l',2026)\" onclick=\"getDataDetail('idro_h12',1996)\" "
        b"onclick=\"getDataDetail('idro_p',2025)\" onclick=\"getDataDetail('idro_l_15')\""
    )
    assert parse_census_products(full_html, legend_html) == frozenset({"idro_p", "idro_l", "idro_h12"})
    assert parse_census_products(b"", None) == frozenset()

    nonempty_csv = b'"Stazione";"Carrara"\n"gg/mm/aaaa";"Portata [mc/s]";"Tipo Dato"\n01/01/2006;1,055;V\n'
    empty_csv = b'"Stazione";""\n"gg/mm/aaaa";"Livello [m]";"Tipo Dato"\n'
    missing_only_csv = b'"Stazione";"X"\n"gg/mm/aaaa";"Livello [m]";"Tipo Dato"\n01/01/2006;;@\n'
    anomalous_at_only_csv = b'"Stazione";"X"\n"gg/mm/aaaa";"Livello [m]";"Tipo Dato"\n10/12/2008;0,00;@\n'
    assert csv_has_observations(nonempty_csv) is True
    assert csv_has_observations(empty_csv) is False
    assert csv_has_observations(missing_only_csv) is False
    assert csv_has_observations(anomalous_at_only_csv) is False


def test_station_native_table_and_build_catalogue_contracts(tmp_path: Path) -> None:
    assert len(EXCLUDED_NON_RIVER_IDS) == 12
    census = {
        "TOS01004005": frozenset({"idro_p", "idro_l"}),
        "TOS01004731": frozenset({"idro_l"}),
        "TOS02004369": frozenset({"idro_l", "idro_h12"}),
        "TOS13000001": frozenset({"idro_l"}),
        "TOS10005700": frozenset({"idro_p", "idro_h12"}),
    }
    native = station_native_table(
        _sample_ajax_sir(),
        _sample_ajax_trad(),
        _sample_wfs_idrometri(),
        _sample_wfs_bacini(),
        census_products=census,
        witnessed_nonempty={("TOS01004005", "idro_p"), ("TOS10005700", "idro_p")},
        retrieved_at=RetrievedAt(datetime(2026, 12, 21, 19, 8, 0, tzinfo=UTC)),
    )
    # 5 kept river hysto=1 stations (excluded hysto=0, marine, lake, karst cave)
    assert native.data.height == 5
    by_id = {row["station_id"]: row for row in native.data.to_dicts()}
    assert set(by_id) == {"TOS01004005", "TOS01004731", "TOS02004369", "TOS13000001", "TOS10005700"}

    # Windows-1252 bytes (0xf2 -> ò, 0x92 -> U+2019 right single quotation mark) preserved without C1 control chars
    assert by_id["TOS10005700"]["name"] == "Casamallecchi ò"
    assert by_id["TOS10005700"]["comune"] == "Campo nell\u2019Elba"
    assert "\x92" not in by_id["TOS10005700"]["comune"]
    assert "quota_raw" not in NATIVE_SOURCE_SCHEMA
    assert "quota_raw" not in native.data.columns
    assert by_id["TOS01004731"]["quota"] == 0.0
    assert by_id["TOS02004369"]["quota"] == -0.23
    assert by_id["TOS10005700"]["quota"] is None
    # Strict verbatim bacini join: TOS01004005 matches, TO001004731 typo stays None
    assert by_id["TOS01004005"]["sup_kmq"] == 48.25
    assert by_id["TOS01004731"]["sup_kmq"] is None
    # Sonda Rosano has null fiume
    assert by_id["TOS13000001"]["fiume"] is None

    prov = _sample_provenance(tmp_path)
    cat = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 21),
        provenance=prov,
    )
    assert cat.stations.schema == STATION_CATALOG_SCHEMA.polars_schema
    assert cat.products.schema == PRODUCT_CATALOG_SCHEMA.polars_schema
    assert cat.station_products.schema == STATION_PRODUCT_CATALOG_SCHEMA.polars_schema

    stations = {row["station_id"]: row for row in cat.stations.to_dicts()}
    assert stations["TOS10005700"]["latitude"] is None
    assert stations["TOS10005700"]["longitude"] is None
    assert stations["TOS10005700"]["crs"] == "unknown"
    assert stations["TOS01004005"]["crs"] == "EPSG:4326"
    assert stations["TOS13000001"]["crs"] == "EPSG:4326"

    # 3 products with Step 3 physical facts established
    prods = {row["product_id"]: row for row in cat.products.to_dicts()}
    assert set(prods) == {"discharge_daily", "stage_daily", "stage_daily_historical"}
    assert prods["discharge_daily"]["frequency"] == "P1D"
    assert prods["discharge_daily"]["statistic"] == "mean"
    assert prods["discharge_daily"]["period_type"] == "calendar_day"
    assert prods["discharge_daily"]["period_anchor"] == "unknown"
    assert prods["stage_daily"]["frequency"] == "P1D"
    assert prods["stage_daily"]["statistic"] == "mean"
    assert prods["stage_daily"]["period_type"] == "calendar_day"
    assert prods["stage_daily"]["period_anchor"] == "unknown"
    assert prods["stage_daily_historical"]["frequency"] == "P1D"
    assert prods["stage_daily_historical"]["statistic"] == "unknown"
    assert prods["stage_daily_historical"]["period_type"] == "unknown"
    assert prods["stage_daily_historical"]["period_anchor"] == "unknown"

    # Station-product availability: only witnessed pairs are 'available'; all others 'unknown'; null record dates
    sp = {(r["station_id"], r["product_id"]): r for r in cat.station_products.to_dicts()}
    assert len(sp) == 8
    assert sp[("TOS01004005", "discharge_daily")]["availability"] == "available"
    assert sp[("TOS10005700", "discharge_daily")]["availability"] == "available"
    assert sp[("TOS01004005", "stage_daily")]["availability"] == "unknown"
    assert sp[("TOS10005700", "stage_daily_historical")]["availability"] == "unknown"
    for row in sp.values():
        assert row["published_record_start_date"] is None
        assert row["published_record_end_date"] is None

    field_names = [f.source_field for f in STATION_METADATA_FIELDS]
    assert field_names == [
        "name",
        "fiume",
        "quota",
        "sup_kmq",
        "zero_idrometrico",
        "comune",
        "provincia",
        "zona",
    ]
    assert "gc" not in field_names
    quota_field = next(f for f in STATION_METADATA_FIELDS if f.source_field == "quota")
    assert quota_field.description is not None
    assert "verbatim" in quota_field.description.lower()
    assert "0.0" in quota_field.description
    assert "masked to null" not in quota_field.description.lower()
    assert "0.0" in STATION_METADATA_NOTICE
    assert "verbatim" in STATION_METADATA_NOTICE.lower()
    assert "masks 61 missing-elevation" not in STATION_METADATA_NOTICE.lower()

    station_origin = STATION_CATALOGUE_ORIGINS["station_id"]
    assert isinstance(station_origin, Field)
    meta_table, meta_catalog = build_station_metadata_v4(
        "it_sir",
        native,
        cat.stations,
        station_origin,
        STATION_METADATA_FIELDS,
    )
    assert "gc" not in meta_table.columns
    assert [entry["column"] for entry in meta_catalog] == field_names
    meta_by_id = {row["station_id"]: row for row in meta_table.to_dicts()}
    assert meta_by_id["TOS01004731"]["elevation_m"] == 0.0
    assert meta_by_id["TOS02004369"]["elevation_m"] == pytest.approx(-0.23)
    assert meta_by_id["TOS10005700"]["elevation_m"] is None

    assert cat.provider_info["license"] == VERIFIED_LICENSE
    assert cat.provider_info["citation"] == VERIFIED_CITATION


def test_witness_absent_from_census_fails_loudly() -> None:
    complete_census = {
        "TOS01004005": frozenset({"idro_l"}),
        "TOS01004731": frozenset({"idro_l"}),
        "TOS02004369": frozenset({"idro_l"}),
        "TOS10005700": frozenset({"idro_p"}),
        "TOS13000001": frozenset({"idro_l"}),
    }
    with pytest.raises(FatalContractError, match="absent from station census"):
        station_native_table(
            _sample_ajax_sir(),
            _sample_ajax_trad(),
            _sample_wfs_idrometri(),
            _sample_wfs_bacini(),
            census_products=complete_census,
            witnessed_nonempty={("TOS01004005", "idro_p")},
            retrieved_at=RetrievedAt(datetime(2026, 12, 21, 19, 8, 0, tzinfo=UTC)),
        )


def test_missing_census_station_and_partner_manager_fail_loudly() -> None:
    with pytest.raises(FatalContractError, match="census missing kept stations"):
        station_native_table(
            _sample_ajax_sir(),
            _sample_ajax_trad(),
            _sample_wfs_idrometri(),
            _sample_wfs_bacini(),
            census_products={"TOS01004005": frozenset({"idro_l"})},
            witnessed_nonempty=frozenset(),
            retrieved_at=RetrievedAt(datetime(2026, 12, 21, 19, 8, 0, tzinfo=UTC)),
        )

    partner_sir = _sample_ajax_sir().replace(b'"REG-TOS"', b'"REG-EMR"', 1)
    with pytest.raises(FatalContractError, match="non-SIR manager"):
        station_native_table(
            partner_sir,
            _sample_ajax_trad(),
            _sample_wfs_idrometri(),
            _sample_wfs_bacini(),
            census_products={
                "TOS01004005": frozenset({"idro_l"}),
                "TOS01004731": frozenset({"idro_l"}),
                "TOS02004369": frozenset({"idro_l"}),
                "TOS10005700": frozenset({"idro_p"}),
                "TOS13000001": frozenset({"idro_l"}),
            },
            witnessed_nonempty=frozenset(),
            retrieved_at=RetrievedAt(datetime(2026, 12, 21, 19, 8, 0, tzinfo=UTC)),
        )


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_packaged_it_sir_offline_discovery_metadata_and_policy() -> None:
    found = rr.find(provider="it_sir")
    frame = rr.as_frame(found)
    assert frame.height == 370
    assert frame["station_id"].n_unique() == 218
    assert sorted(frame["product_id"].unique().to_list()) == [
        "discharge_daily",
        "stage_daily",
        "stage_daily_historical",
    ]

    # Step 3 physical-predicate discovery checks
    daily_mean = rr.as_frame(rr.find(provider="it_sir", frequency="P1D", statistic="mean"))
    assert daily_mean.height == 322
    assert sorted(daily_mean["product_id"].unique().to_list()) == ["discharge_daily", "stage_daily"]
    assert daily_mean.filter(daily_mean["product_id"] == "discharge_daily").height == 119
    assert daily_mean.filter(daily_mean["product_id"] == "stage_daily").height == 203

    daily_stage = rr.as_frame(rr.find(provider="it_sir", quantity="stage", frequency="P1D"))
    assert daily_stage.height == 251
    assert sorted(daily_stage["product_id"].unique().to_list()) == ["stage_daily", "stage_daily_historical"]
    assert daily_stage.filter(daily_stage["product_id"] == "stage_daily_historical").height == 48

    daily_discharge = rr.as_frame(rr.find(provider="it_sir", quantity="discharge", frequency="P1D", statistic="mean"))
    assert daily_discharge.height == 119
    assert daily_discharge["product_id"].unique().to_list() == ["discharge_daily"]

    meta_core = rr.metadata(found)
    assert meta_core.height == 218
    assert meta_core["station_name"].null_count() == 0
    assert meta_core["water_body_name"].is_not_null().sum() == 214
    assert meta_core["elevation_m"].is_not_null().sum() == 183
    assert (meta_core["elevation_m"] == 0.0).sum() == 61
    assert meta_core["drainage_area_km2"].is_not_null().sum() == 157

    meta_extra = rr.metadata(found, extra=True)
    assert meta_extra.height == 218
    assert "gc" not in meta_extra.columns
    by_id = {row["station_id"]: row for row in meta_extra.to_dicts()}
    assert by_id["TOS02004369"]["elevation_m"] == pytest.approx(-0.23)
    assert by_id["TOS01004731"]["elevation_m"] == 0.0
    assert by_id["TOS10004860"]["elevation_m"] is None
    assert by_id["TOS01004731"]["drainage_area_km2"] is None
    assert by_id["TOS10005700"]["comune"] == "Monticiano"
    assert by_id["TOS10005700"]["provincia"] == "SI"
    assert by_id["TOS10005950"]["comune"] == "Campo nell\u2019Elba"
    assert "\x92" not in by_id["TOS10005950"]["comune"]
    assert meta_extra["zero_idrometrico"].is_not_null().sum() == 172

    fields = rr.metadata_fields("it_sir")
    assert fields["column"].to_list() == [
        "name",
        "fiume",
        "quota",
        "sup_kmq",
        "zero_idrometrico",
        "comune",
        "provincia",
        "zona",
    ]
    assert "gc" not in fields["column"].to_list()

    policy = rr.policy("it_sir")
    assert sorted(s.service_id for s in policy.services) == ["it_sir.geoserver", "it_sir.portal"]
