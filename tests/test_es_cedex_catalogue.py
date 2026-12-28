"""Offline catalogue builder and Format v4 metadata tests for Spain MITECO & CEDEX (``es_cedex``)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.es_cedex.generate_catalogue import (
    NATIVE_SOURCE_SCHEMA,
    build_catalogue,
    parse_afliq_availability,
    station_native_table,
)
from rivretrieve._internal.providers.es_cedex.origins import (
    MITECO_CITATION_TEXT,
    MITECO_TERMS_TEXT,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    build_acquisition_provenance,
)


def _sample_basin_csvs() -> dict[str, dict[str, bytes]]:
    estaf_galicia = (
        "indroea;lugar;comentario;serv;suprest;suprcnc;hoja_id;alti;altimax;naa;naam;naai;"
        "num_cuenca;muni_id;xutm;yutm;xutm30;yutm30;long;lat;longwgs84;latwgs84;"
        "observ1;observ2;observ3;observ4;observ5;xetrs89;yetrs89;cod_saih\r\n"
        "1510;ESCABANAS                          ;;1;45;65;93;27;450;12;12;5;"
        "1930;15023;484400;4756600;-4957;4775279;-91125;425742;-91130;425738;"
        "OBS TEST                          ;;;;;-5067;4775072;G010\r\n"
        "5913;                                   ;INT 1931   ;0;2000;2479;904;0;;1;2;0;"
        "1930;15023;417244;4247069;535245;4745794;23407;425147;23403;425143;"
        ";;;;;535139;4745586;\r\n"
    ).encode("iso-8859-1")
    cdr_galicia = (
        "num_cuenca;corriente;tipo_corr_id;cdr1;cdr2;desde;hasta;comentario;longitud;suprcnc;ambito_id\r\n"
        "1930;CEE                           ;12;01;0001;ORIGEN;MAR;;10;65;14\r\n"
    ).encode("iso-8859-1")
    gr_galicia = "gr_cuenca_id;gr_cuenca\r\n14;GALICIA COSTA                 \r\n".encode("iso-8859-1")
    muni_galicia = "muni_id;prov_id;munombre\r\n15023;15;CEE                 \r\n".encode("iso-8859-1")
    prov_galicia = "prov_id;prov_nombre;auton_id\r\n15;CORUÑA, A            ;12\r\n".encode("iso-8859-1")
    return {
        "galicia-costa": {
            "estaf": estaf_galicia,
            "cdr": cdr_galicia,
            "gr_cuenca": gr_galicia,
            "muni": muni_galicia,
            "prov": prov_galicia,
        }
    }


def _sample_afliq_csvs() -> dict[str, bytes]:
    return {
        "galicia-costa": (
            "indroea;fecha;altura;caudal\r\n1510;01/10/2020;0.45;2.150\r\n5913;01/10/1930;0.30;\r\n"
        ).encode("iso-8859-1")
    }


def _sample_provenance():
    retrieved = datetime(2026, 12, 20, 20, 8, 25, tzinfo=UTC)
    recordings = (
        RecordingReference(
            recording_id="es-cedex-miteco-ide-anuario",
            repository_path="maintenance/catalogue/es_cedex/official/access_web/es-cedex-miteco-ide-anuario.body",
            source_url="https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/anuario-de-aforos.html",
            retrieved_at=retrieved,
            media_type="text/html",
            sha256="a" * 64,
        ),
        RecordingReference(
            recording_id="es-cedex-descripcion-tablas-pdf",
            repository_path="maintenance/catalogue/es_cedex/official/access_web/es-cedex-descripcion-tablas-pdf.body",
            source_url="https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf",
            retrieved_at=retrieved,
            media_type="application/pdf",
            sha256="b" * 64,
        ),
        RecordingReference(
            recording_id="es-cedex-anuario-memoria-2021-2022-pdf",
            repository_path="maintenance/catalogue/es_cedex/official/access_web/es-cedex-anuario-memoria-2021-2022-pdf.body",
            source_url="https://ceh.cedex.es/anuarioaforos/AnuarioMemoria_2021_2022.pdf",
            retrieved_at=retrieved,
            media_type="application/pdf",
            sha256="c" * 64,
        ),
    )
    acquisitions = (
        AcquisitionRecord(
            acquisition_id="es-cedex-catalogue-2026-12-20",
            method="http_campaign",
            instant_type="retrieval",
            requested_from=("https://ceh.cedex.es/anuarioaforos/demarcaciones.asp",),
            retrieved_at_start=retrieved,
            description="Selected 10-basin CEDEX estaf/lookup CSVs",
        ),
        AcquisitionRecord(
            acquisition_id="es-cedex-afliq-2026-12-20",
            method="http_campaign",
            instant_type="retrieval",
            requested_from=("https://ceh.cedex.es/anuarioaforos/demarcaciones.asp",),
            retrieved_at_start=retrieved,
            description="Selected 10-basin CEDEX afliq.csv snapshot",
        ),
        AcquisitionRecord(
            acquisition_id="es-cedex-docs-2026-12-20",
            method="http_request",
            instant_type="retrieval",
            requested_from=(
                "https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/anuario-de-aforos.html",
            ),
            retrieved_at_start=retrieved,
            description="Official CEDEX/MITECO docs and terms recordings",
            recording_ids=(
                "es-cedex-miteco-ide-anuario",
                "es-cedex-descripcion-tablas-pdf",
                "es-cedex-anuario-memoria-2021-2022-pdf",
            ),
        ),
    )
    bindings = (
        FactBinding(
            fact_group="station_estaf_and_lookups",
            facts=("source.station.estaf_and_lookups",),
            source_id="es_cedex",
            acquisition_id="es-cedex-catalogue-2026-12-20",
        ),
        FactBinding(
            fact_group="afliq_membership",
            facts=("source.station_product.afliq_membership",),
            source_id="es_cedex",
            acquisition_id="es-cedex-afliq-2026-12-20",
        ),
        FactBinding(
            fact_group="docs_and_terms",
            facts=(
                "source.station.crs_etrs89_utm30",
                "source.station.metadata_units",
                "source.product.afliq_daily_columns",
                "source.provider.terms_miteco_ide",
                "source.provider.citation_miteco_ide",
            ),
            source_id="es_cedex",
            acquisition_id="es-cedex-docs-2026-12-20",
        ),
    )
    statements = (
        SourceStatement(
            kind="terms",
            exact_text=MITECO_TERMS_TEXT,
            recording_id="es-cedex-miteco-ide-anuario",
            fact="source.provider.terms_miteco_ide",
            verification_status="verified_public_recording",
        ),
        SourceStatement(
            kind="citation",
            exact_text=MITECO_CITATION_TEXT,
            recording_id="es-cedex-miteco-ide-anuario",
            fact="source.provider.citation_miteco_ide",
            verification_status="verified_public_recording",
        ),
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/es_cedex/official/native.parquet",
            revision="0" * 40,
            sha256="d" * 64,
            byte_size=1234,
        ),
        recordings,
        acquisitions=acquisitions,
        source_bindings=bindings,
        statements=statements,
    )


def test_parse_afliq_availability_and_station_native_table() -> None:
    basin_csvs = _sample_basin_csvs()
    avail, orphans = parse_afliq_availability(_sample_afliq_csvs(), {"galicia-costa": {"1510", "5913"}})
    assert orphans == ()
    assert avail == {
        "1510": (True, True),
        "5913": (False, True),
    }

    native = station_native_table(
        basin_csvs,
        avail,
        retrieved_at=RetrievedAt(datetime(2026, 12, 20, 20, 8, 25, tzinfo=UTC)),
    )
    assert native.data.drop("retrieved_at").schema == NATIVE_SOURCE_SCHEMA
    assert native.data["station_id"].to_list() == ["1510", "5913"]

    by_id = {row["station_id"]: row for row in native.data.to_dicts()}
    # Trimmed fixed-width padding, joined lookups, numeric Float64 casts
    assert by_id["1510"]["lugar"] == "ESCABANAS"
    assert by_id["1510"]["corriente"] == "CEE"
    assert by_id["1510"]["gr_cuenca"] == "GALICIA COSTA"
    assert by_id["1510"]["munombre"] == "CEE"
    assert by_id["1510"]["prov_nombre"] == "CORUÑA, A"
    assert by_id["1510"]["suprest"] == 45.0
    assert by_id["1510"]["suprcnc"] == 65.0
    assert by_id["1510"]["alti"] == 27.0
    assert by_id["1510"]["altimax"] == 450.0
    assert by_id["1510"]["serv"] == 1
    assert by_id["1510"]["cod_saih"] == "G010"
    assert by_id["1510"]["observ1"] == "OBS TEST"
    assert by_id["1510"]["has_caudal"] is True
    assert by_id["1510"]["has_altura"] is True

    # Blank lugar becomes None; alti=0.0 preserved verbatim; stage-only availability preserved
    assert by_id["5913"]["lugar"] is None
    assert by_id["5913"]["alti"] == 0.0
    assert by_id["5913"]["altimax"] is None
    assert by_id["5913"]["cod_saih"] is None
    assert by_id["5913"]["comentario"] == "INT 1931"
    assert by_id["5913"]["has_caudal"] is False
    assert by_id["5913"]["has_altura"] is True


def test_build_catalogue_projects_etrs89_utm30_and_v4_metadata() -> None:
    avail, _ = parse_afliq_availability(_sample_afliq_csvs(), {"galicia-costa": {"1510", "5913"}})
    native = station_native_table(
        _sample_basin_csvs(),
        avail,
        retrieved_at=RetrievedAt(datetime(2026, 12, 20, 20, 8, 25, tzinfo=UTC)),
    )
    catalogue = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 20),
        provenance=_sample_provenance(),
    )

    assert catalogue.provider_info["license"] is None
    assert catalogue.provider_info["citation"] == MITECO_CITATION_TEXT
    assert str(catalogue.provider_info["bulk_observations"]).startswith("true:")

    stations = {r["station_id"]: r for r in catalogue.stations.to_dicts()}
    assert stations["1510"]["crs"] == "EPSG:4326"
    # Independently verified EPSG:25830 -> EPSG:4326 coordinates:
    # (-5067, 4775072) -> (-9.19169, 42.96057) (western Galicia negative UTM30 easting)
    assert stations["1510"]["longitude"] == pytest.approx(-9.19169, abs=1e-4)
    assert stations["1510"]["latitude"] == pytest.approx(42.96057, abs=1e-4)
    # (535139, 4745586) -> (-2.56985, 42.86205) (ignores corrupted longwgs84=23403)
    assert stations["5913"]["longitude"] == pytest.approx(-2.56985, abs=1e-4)
    assert stations["5913"]["latitude"] == pytest.approx(42.86205, abs=1e-4)

    assert set(catalogue.products["product_id"].to_list()) == {"caudal", "altura"}
    for row in catalogue.products.to_dicts():
        assert row["frequency"] == "P1D"
        assert row["statistic"] == "mean"
        assert row["period_type"] == "unknown"
        assert row["period_anchor"] == "unknown"

    assert catalogue.source_descriptions is not None
    assert [d.product_id for d in catalogue.source_descriptions.descriptions] == ["altura", "caudal"]
    assert all(
        d.identity.namespace == "es_cedex.anuarioaforos.afliq" for d in catalogue.source_descriptions.descriptions
    )

    pairs = {(r["station_id"], r["product_id"]): r for r in catalogue.station_products.to_dicts()}
    assert pairs[("1510", "caudal")]["availability"] == "available"
    assert pairs[("1510", "altura")]["availability"] == "available"
    assert pairs[("5913", "caudal")]["availability"] == "unavailable"
    assert pairs[("5913", "altura")]["availability"] == "available"
    assert all(r["published_record_start_date"] is None for r in pairs.values())
    assert all(r["published_record_end_date"] is None for r in pairs.values())

    meta_table, meta_catalog = build_station_metadata_v4(
        "es_cedex",
        native,
        catalogue.stations,
        Field(NativeColumn("station_id")),
        STATION_METADATA_FIELDS,
    )
    assert meta_table.height == 2
    assert len(meta_catalog) == 13  # 4 core + 9 extra
    in_extra_cols = {entry["column"] for entry in meta_catalog if entry["in_extra"]}
    assert in_extra_cols == {
        "gr_cuenca",
        "munombre",
        "prov_nombre",
        "serv",
        "cod_saih",
        "suprcnc",
        "altimax",
        "comentario",
        "observ1",
    }
    meta_by_id = {r["station_id"]: r for r in meta_table.to_dicts()}
    assert meta_by_id["1510"]["station_name"] == "ESCABANAS"
    assert meta_by_id["1510"]["water_body_name"] == "CEE"
    assert meta_by_id["1510"]["drainage_area_km2"] == 45.0
    assert meta_by_id["1510"]["elevation_m"] == 27.0
    assert meta_by_id["1510"]["elevation_datum"] is None
    assert meta_by_id["5913"]["station_name"] is None
    assert meta_by_id["5913"]["elevation_m"] == 0.0


def test_station_native_table_fails_closed_on_missing_lookup_key() -> None:
    broken = _sample_basin_csvs()
    broken["galicia-costa"]["cdr"] = (
        b"num_cuenca;corriente;tipo_corr_id;cdr1;cdr2;desde;hasta;comentario;longitud;suprcnc;ambito_id\r\n"
    )
    with pytest.raises(FatalContractError, match="num_cuenca"):
        station_native_table(
            broken,
            {"1510": (True, True), "5913": (False, True)},
            retrieved_at=RetrievedAt(datetime(2026, 12, 20, 20, 8, 25, tzinfo=UTC)),
        )


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_packaged_catalogue_discovery_metadata_policy_and_observation_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import polars as pl

    import rivretrieve as rr
    from rivretrieve._internal.issues import IssuePolicyError

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "empty-cache"))

    providers = rr.providers()
    row = providers.filter(pl.col("provider_id") == "es_cedex").row(0, named=True)
    assert row["access"] == "open"
    assert row["required_credentials"] == []
    assert row["optional_credentials"] == []
    assert sorted(rr.products("es_cedex")) == ["altura", "caudal"]

    sel = rr.find(provider="es_cedex")
    assert len(sel.locations) == 1_508
    assert {loc.crs for loc in sel.locations} == {"EPSG:4326"}
    assert all(loc.latitude is not None and loc.longitude is not None for loc in sel.locations)

    series_df = rr.series(sel)
    assert series_df.height == 2_832  # 1,428 caudal + 1,404 altura (excludes 184 unavailable pairs)
    assert set(series_df["product_id"].to_list()) == {"altura", "caudal"}
    assert set(series_df["admission"].to_list()) == {"supported"}
    assert set(series_df["frequency"].to_list()) == {"P1D"}
    assert set(series_df["statistic"].to_list()) == {"mean"}
    assert set(series_df["identity_namespace"].to_list()) == {"es_cedex.anuarioaforos.afliq"}
    for col in ("temporal_support", "day_definition", "timestamp_anchor", "time_zone"):
        assert series_df[col].null_count() == 2_832
        assert set(series_df[f"{col}_state"].to_list()) == {"source_silent"}

    altura_series = series_df.filter(pl.col("product_id") == "altura")
    caudal_series = series_df.filter(pl.col("product_id") == "caudal")
    assert altura_series["vertical_reference"].null_count() == 1_404
    assert altura_series["vertical_datum"].null_count() == 1_404
    assert set(altura_series["vertical_reference_state"].to_list()) == {"source_silent"}
    assert set(altura_series["vertical_datum_state"].to_list()) == {"source_silent"}
    assert caudal_series["vertical_reference"].null_count() == 1_428
    assert caudal_series["vertical_datum"].null_count() == 1_428
    assert set(caudal_series["vertical_reference_state"].to_list()) == {"not_established"}
    assert set(caudal_series["vertical_datum_state"].to_list()) == {"not_established"}

    # Confirm rr.find physical filtering and exact series_id agreement with es_cedex.series.source_series
    from rivretrieve._internal.providers.es_cedex.series import source_series

    q_found = rr.find(provider="es_cedex", quantity="discharge", frequency="P1D", statistic="mean")
    h_found = rr.find(provider="es_cedex", quantity="stage", frequency="P1D", statistic="mean")
    assert len(q_found.locations) == 1_428
    assert len(h_found.locations) == 1_404
    row_1510_q = series_df.filter((pl.col("station_id") == "1510") & (pl.col("product_id") == "caudal")).row(
        0, named=True
    )
    assert row_1510_q["series_id"] == source_series("1510", "caudal").series_id
    row_1510_h = series_df.filter((pl.col("station_id") == "1510") & (pl.col("product_id") == "altura")).row(
        0, named=True
    )
    assert row_1510_h["series_id"] == source_series("1510", "altura").series_id

    # Spot-check EPSG:25830 -> EPSG:4326 projection against known upstream longwgs84 bugs
    by_sid = {loc.station_id: loc for loc in sel.locations}
    assert by_sid["1510"].longitude == pytest.approx(-9.19169, abs=1e-4)
    assert by_sid["1510"].latitude == pytest.approx(42.96057, abs=1e-4)
    assert by_sid["9204"].longitude == pytest.approx(-2.56985, abs=1e-4)
    assert by_sid["9204"].latitude == pytest.approx(42.86205, abs=1e-4)
    assert by_sid["9159"].longitude == pytest.approx(-1.58370, abs=1e-4)
    assert by_sid["9159"].latitude == pytest.approx(42.85204, abs=1e-4)
    assert by_sid["2133"].longitude == pytest.approx(-4.30533, abs=1e-4)
    assert by_sid["2133"].latitude == pytest.approx(42.56113, abs=1e-4)
    assert by_sid["9021"].longitude == pytest.approx(1.93318, abs=1e-4)
    assert by_sid["9021"].latitude == pytest.approx(42.42356, abs=1e-4)

    # Empirical 10-basin afliq.csv availability counts
    pairs = pl.read_parquet(
        Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/es_cedex/catalogue/station_products.parquet"
    )
    assert pairs.height == 3_016
    assert pairs.filter((pl.col("product_id") == "caudal") & (pl.col("availability") == "available")).height == 1_428
    assert pairs.filter((pl.col("product_id") == "caudal") & (pl.col("availability") == "unavailable")).height == 80
    assert pairs.filter((pl.col("product_id") == "altura") & (pl.col("availability") == "available")).height == 1_404
    assert pairs.filter((pl.col("product_id") == "altura") & (pl.col("availability") == "unavailable")).height == 104
    # Verified empirical H-only (1166), Q-only (1122), and neither (3010) stations
    assert (
        pairs.filter((pl.col("station_id") == "1166") & (pl.col("product_id") == "caudal"))["availability"].item()
        == "unavailable"
    )
    assert (
        pairs.filter((pl.col("station_id") == "1166") & (pl.col("product_id") == "altura"))["availability"].item()
        == "available"
    )
    assert (
        pairs.filter((pl.col("station_id") == "1122") & (pl.col("product_id") == "caudal"))["availability"].item()
        == "available"
    )
    assert (
        pairs.filter((pl.col("station_id") == "1122") & (pl.col("product_id") == "altura"))["availability"].item()
        == "unavailable"
    )
    assert (
        pairs.filter((pl.col("station_id") == "3010") & (pl.col("product_id") == "caudal"))["availability"].item()
        == "unavailable"
    )
    assert (
        pairs.filter((pl.col("station_id") == "3010") & (pl.col("product_id") == "altura"))["availability"].item()
        == "unavailable"
    )

    # Format v4 station metadata (core vs extra=True)
    # rr.metadata(sel) covers the 1,479 stations with at least one available product (excludes 29 neither-product gauges)
    core_meta = rr.metadata(sel, extra=False)
    assert core_meta.height == 1_479
    assert core_meta["water_body_name"].null_count() == 0
    assert core_meta["drainage_area_km2"].null_count() == 0
    assert core_meta.filter(pl.col("station_id") == "1299")["elevation_m"].item() == 0.0
    assert core_meta["elevation_datum"].null_count() == 1_479

    # Full packaged station_metadata.parquet retains all 1,508 stations (including station 5913 with null station_name)
    packaged_meta = pl.read_parquet(
        Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/es_cedex/catalogue/station_metadata.parquet"
    )
    assert packaged_meta.height == 1_508
    assert packaged_meta["station_name"].null_count() == 1
    assert packaged_meta.filter(pl.col("station_id") == "5913")["station_name"].item() is None
    assert packaged_meta["elevation_m"].null_count() == 7

    full_meta = rr.metadata(sel, extra=True)
    for col in (
        "gr_cuenca",
        "munombre",
        "prov_nombre",
        "serv",
        "cod_saih",
        "suprcnc",
        "altimax",
        "comentario",
        "observ1",
    ):
        assert col in full_meta.columns
        assert col not in core_meta.columns

    fields = rr.metadata_fields("es_cedex")
    assert fields.height == 13
    assert fields.filter(pl.col("in_extra")).height == 9
    assert fields.filter(pl.col("column") == "suprest").row(0, named=True)["source_unit"] == "km²"
    assert fields.filter(pl.col("column") == "alti").row(0, named=True)["source_unit"] == "m"

    descriptor = rr.describe("es_cedex")
    assert descriptor["name"] == "rivretrieve-es_cedex-catalogue"
    assert descriptor["citation"] == MITECO_CITATION_TEXT
    assert "license" not in descriptor
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.providers.es_cedex.declaration import declaration as es_cedex_declaration

    packaged_art = load_packaged_catalogue_artifact(es_cedex_declaration.catalogue, on_issue="raise")
    assert str(packaged_art.provider_info["bulk_observations"]).startswith("true:")
    policy = rr.policy("es_cedex")
    assert [s.service_id for s in policy.services] == ["es_cedex.cedex_portal"]
    assert policy.service("es_cedex.cedex_portal").tls_ciphers == "DEFAULT:AES256-GCM-SHA384"

    # BulkStore refuses implicit observation retrieval before rivretrieve.download("es_cedex")
    one = rr.find(provider="es_cedex", station="1510", quantity="discharge")
    with pytest.raises(IssuePolicyError) as err:
        rr.fetch(one, start="2020-01-01", end="2020-01-05", on_issue="raise")
    assert any('rivretrieve.download("es_cedex")' in issue.message for issue in err.value.issues)


def test_generate_catalogue_numeric_parsers_reject_non_finite_and_non_ascii_digits() -> None:
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.es_cedex.generate_catalogue import (
        _parse_optional_float,
        _parse_required_float,
        _parse_required_int,
    )

    for bad_float in ("NaN", "inf", "-inf"):
        with pytest.raises(FatalContractError):
            _parse_required_float(bad_float, "suprest", "1080")
        with pytest.raises(FatalContractError):
            _parse_optional_float(bad_float, "alti", "1080")

    with pytest.raises(FatalContractError):
        _parse_required_int("٢", "serv", "1080")


def test_build_catalogue_enforces_tampered_coordinate_origins_independently() -> None:
    from rivretrieve._internal.catalogue_origins import Withheld

    avail, _ = parse_afliq_availability(_sample_afliq_csvs(), {"galicia-costa": {"1510", "5913"}})
    native = station_native_table(
        _sample_basin_csvs(),
        avail,
        retrieved_at=RetrievedAt(datetime(2026, 12, 20, 20, 8, 25, tzinfo=UTC)),
    )
    provenance = _sample_provenance()

    withheld_crs = {**STATION_CATALOGUE_ORIGINS, "crs": Withheld()}
    with pytest.raises(FatalContractError):
        build_catalogue(native, withheld_crs, checked_on=date(2026, 12, 20), provenance=provenance)

    unconverted_lat = {**STATION_CATALOGUE_ORIGINS, "latitude": Field(NativeColumn("yetrs89"))}
    with pytest.raises(FatalContractError):
        build_catalogue(native, unconverted_lat, checked_on=date(2026, 12, 20), provenance=provenance)

    unconverted_lon = {**STATION_CATALOGUE_ORIGINS, "longitude": Field(NativeColumn("xetrs89"))}
    with pytest.raises(FatalContractError):
        build_catalogue(native, unconverted_lon, checked_on=date(2026, 12, 20), provenance=provenance)
