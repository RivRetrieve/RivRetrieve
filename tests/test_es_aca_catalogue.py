"""Unit tests for Spain (Catalonia) ACA (`es_aca`) offline Format v4 catalogue builder."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import polars as pl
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
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.es_aca.generate_catalogue import (
    build_catalogue,
    station_native_table,
)
from rivretrieve._internal.providers.es_aca.origins import (
    PROVIDER_ID,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    build_acquisition_provenance,
)

_VERBATIM_CITATION = (
    "Cal citar la font de la informació de la manera següent: Generalitat de Catalunya. "
    "Departament de [nom departament]. [organisme autònom, empresa pública], llevat dels casos "
    "en què hi hagi una llicència específica, on caldrà reconèixer-ne l'autoria i la titularitat "
    "dels drets d'explotació."
)


def _wfs_feature(
    code: str,
    *,
    name: str,
    cuenca: str,
    subcuenca: str,
    municipality: str,
    station_type: str,
    utm_x: float,
    utm_y: float,
    const_type: str | None = "Superfície de conca drenada",
    const_value: float | None = 123.45,
    variable: str = "Cabal riu",
    object_id: int = 1,
) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": f"AIGUA_XARXES_CONTROL_AUTO.{object_id}",
        "geometry": {"type": "MultiPoint", "coordinates": [[utm_x, utm_y]]},
        "properties": {
            "OBJECTID": object_id,
            "COD_ESTACION_USR": code,
            "DESC_ESTACION": name,
            "DESC_TIPO_ESTACION": station_type,
            "DESC_TERMINO_MUNICIPAL": municipality,
            "VALOR_UTM_X": utm_x,
            "VALOR_UTM_Y": utm_y,
            "DESC_CUENCA": cuenca,
            "DESC_SUBCUENCA": subcuenca,
            "DESC_TIPO_CONSTANTE": const_type,
            "VALOR": const_value,
            "COD_UNIDAD_MEDIDA": None,
            "DESC_TIPO_VARIABLE": variable,
            "COD_VARIABLE": "1001",
            "DESC_VARIABLE": f"{code}_{variable}",
            "DESC_UNIDAD_MEDIDA": "m3/s",
            "DATA_ULTIMA_DADA": "2026/12/20",
        },
    }


def _sample_inputs() -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    hprm_rows = [
        # Reservoir stations MUST be excluded
        {
            "codi_estacio": "E01",
            "estacio": "Embassament de Darnius Boadella (Darnius)",
            "conca": "La Muga",
            "subconca": "La Muga",
            "utm_x": "486262",
            "utm_y": "4687606",
            "tipus_variable": "Cabal riu",
            "n": "5",
            "dmin": "2026-12-16T00:00:00.000",
            "dmax": "2026-12-20T00:00:00.000",
        },
        {
            "codi_estacio": "E18",
            "estacio": "Embassament de Siurana (Cornudella de Montsant)",
            "conca": "L'ebre",
            "subconca": "Riu De Siurana",
            "utm_x": "325780",
            "utm_y": "4569400",
            "tipus_variable": "Cabal riu",
            "n": "5",
            "dmin": "2026-12-16T00:00:00.000",
            "dmax": "2026-12-20T00:00:00.000",
        },
        # Standard Abrera river gauge (composite + both daily & 5-min across both periods)
        {
            "codi_estacio": "EA005_C4005",
            "estacio": "Aforament - Abrera",
            "conca": "El Llobregat",
            "subconca": "Baix Llobregat",
            "utm_x": "409650",
            "utm_y": "4596023",
            "tipus_variable": "Cabal riu",
            "n": "9400",
            "dmin": "2000-01-01T00:00:00.000",
            "dmax": "2026-12-20T00:00:00.000",
        },
        {
            "codi_estacio": "EA005_C4005",
            "estacio": "Aforament - Abrera",
            "conca": "El Llobregat",
            "subconca": "Baix Llobregat",
            "utm_x": "409650",
            "utm_y": "4596023",
            "tipus_variable": "Nivell riu",
            "n": "9350",
            "dmin": "2000-01-02T00:00:00.000",
            "dmax": "2026-12-20T00:00:00.000",
        },
        # Siurana gauge tagged L'ebre (daily stage only, zero 5-min)
        {
            "codi_estacio": "EA111",
            "estacio": "Aforament - Cornudella de Montsant (Toll del Forn)",
            "conca": "L'ebre",
            "subconca": "Riu De Siurana",
            "utm_x": "327610",
            "utm_y": "4570540",
            "tipus_variable": "Nivell riu",
            "n": "4200",
            "dmin": "2014-03-10T00:00:00.000",
            "dmax": "2026-12-20T00:00:00.000",
        },
        # Retired EA072a with null catchment area and Qualitat Superficials type
        {
            "codi_estacio": "EA072a",
            "estacio": "Aforament - Sant Joan de les Abadesses (històrica)",
            "conca": "El Ter",
            "subconca": "Alt Ter",
            "utm_x": "441230",
            "utm_y": "4675600",
            "tipus_variable": "Cabal riu",
            "n": "1200",
            "dmin": "2000-01-01T00:00:00.000",
            "dmax": "2004-06-30T00:00:00.000",
        },
    ]
    wfs_geojson = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::25831"}},
        "features": [
            # Multi-variable WFS rows for EA005_C4005 must deduplicate cleanly
            _wfs_feature(
                "EA005_C4005",
                name="Aforament - Abrera",
                cuenca="EL LLOBREGAT",
                subcuenca="BAIX LLOBREGAT",
                municipality="ABRERA",
                station_type="Aforament",
                utm_x=409650.0,
                utm_y=4596023.0,
                const_value=4580.25,
                variable="Cabal riu",
                object_id=10,
            ),
            _wfs_feature(
                "EA005_C4005",
                name="Aforament - Abrera",
                cuenca="EL LLOBREGAT",
                subcuenca="BAIX LLOBREGAT",
                municipality="ABRERA",
                station_type="Aforament",
                utm_x=409650.0,
                utm_y=4596023.0,
                const_value=4580.25,
                variable="Nivell riu",
                object_id=11,
            ),
            _wfs_feature(
                "EA111",
                name="Aforament - Cornudella de Montsant (Toll del Forn)",
                cuenca="L'EBRE",
                subcuenca="RIU DE SIURANA",
                municipality="CORNUDELLA DE MONTSANT",
                station_type="Aforament -riu",
                utm_x=327610.0,
                utm_y=4570540.0,
                const_value=58.12,
                variable="Nivell riu",
                object_id=20,
            ),
            _wfs_feature(
                "EA072a",
                name="Aforament - Sant Joan de les Abadesses (històrica)",
                cuenca="EL TER",
                subcuenca="ALT TER",
                municipality="SANT JOAN DE LES ABADESSES",
                station_type="Qualitat Superficials",
                utm_x=441230.0,
                utm_y=4675600.0,
                const_type=None,
                const_value=None,
                variable="Cabal riu",
                object_id=30,
            ),
        ],
    }
    mmzz_rows = [
        {
            "codi_estacio": "EA005_C4005",
            "tipus_variable": "Cabal riu",
            "unitat_mesura": "m³/s",
            "n": "400000",
            "dmin": "1996-05-01T00:00:00.000",
            "dmax": "2009-12-31T00:00:00.000",
        },
        {
            "codi_estacio": "EA072a",
            "tipus_variable": "Cabal riu",
            "unitat_mesura": "m³/s",
            "n": "95000",
            "dmin": "1997-01-01T00:00:00.000",
            "dmax": "2004-06-30T00:00:00.000",
        },
    ]
    nineevs_rows = [
        {
            "codi_estacio": "EA005_C4005",
            "tipus_variable": "Cabal riu",
            "unitat_mesura": "m³/s",
            "n": "500000",
            "dmin": "2010-01-01T00:00:00.000",
            "dmax": "2019-12-31T00:00:00.000",
        },
        {
            "codi_estacio": "EA005_C4005",
            "tipus_variable": "Nivell riu",
            "unitat_mesura": "m",
            "n": "490000",
            "dmin": "2010-01-01T00:00:00.000",
            "dmax": "2019-12-31T00:00:00.000",
        },
    ]
    return hprm_rows, wfs_geojson, mmzz_rows, nineevs_rows


def _sample_provenance():
    recordings = (
        RecordingReference(
            recording_id="es-aca-hprm-summary-stations",
            repository_path="maintenance/catalogue/es_aca/official/access_v1/bodies/es-aca-hprm-summary-stations.json",
            source_url="https://analisi.transparenciacatalunya.cat/resource/hprm-xuw7.json",
            retrieved_at="2026-12-22T10:00:00+00:00",
            media_type="application/json",
            sha256="a" * 64,
        ),
        RecordingReference(
            recording_id="es-aca-wfs-control-auto-geojson",
            repository_path="maintenance/catalogue/es_aca/official/catalogue_v1/metadata/es-aca-wfs-control-auto-geojson.json",
            source_url="https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=GetFeature&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO&OUTPUTFORMAT=application/json",
            retrieved_at="2026-12-22T12:00:00+00:00",
            media_type="application/json",
            sha256="b" * 64,
        ),
        RecordingReference(
            recording_id="es-aca-wfs-capabilities",
            repository_path="maintenance/catalogue/es_aca/official/catalogue_v1/metadata/es-aca-wfs-capabilities.xml",
            source_url="https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=2.0.0",
            retrieved_at="2026-12-22T12:00:00+00:00",
            media_type="application/xml",
            sha256="c" * 64,
        ),
        RecordingReference(
            recording_id="es-aca-terms-llicencies",
            repository_path="maintenance/catalogue/es_aca/official/access_v1/bodies/es-aca-terms-llicencies.html",
            source_url="https://web.gencat.cat/ca/generalitat/dades-indicadors/dades-obertes/llicencies",
            retrieved_at="2026-12-22T10:00:00+00:00",
            media_type="text/html",
            sha256="d" * 64,
        ),
    )
    acquisitions = (
        AcquisitionRecord(
            acquisition_id="es-aca-socrata-hprm",
            method="http_request",
            instant_type="retrieval",
            description="Socrata hprm-xuw7 station summary",
            requested_from=("https://analisi.transparenciacatalunya.cat/resource/hprm-xuw7.json",),
            retrieved_at_start="2026-12-22T10:00:00+00:00",
            recording_ids=("es-aca-hprm-summary-stations",),
        ),
        AcquisitionRecord(
            acquisition_id="es-aca-wfs-control-auto",
            method="http_campaign",
            instant_type="retrieval_interval",
            description="ACA WFS AIGUA:AIGUA_XARXES_CONTROL_AUTO capabilities and GeoJSON",
            requested_from=(
                "https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=GetFeature&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO&OUTPUTFORMAT=application/json",
                "https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=2.0.0",
            ),
            retrieved_at_start="2026-12-22T12:00:00+00:00",
            retrieved_at_end="2026-12-22T12:01:00+00:00",
            recording_ids=("es-aca-wfs-control-auto-geojson", "es-aca-wfs-capabilities"),
        ),
        AcquisitionRecord(
            acquisition_id="es-aca-terms-and-citation",
            method="http_request",
            instant_type="retrieval",
            description="Generalitat de Catalunya open-data licence and attribution page",
            requested_from=("https://web.gencat.cat/ca/generalitat/dades-indicadors/dades-obertes/llicencies",),
            retrieved_at_start="2026-12-22T10:00:00+00:00",
            recording_ids=("es-aca-terms-llicencies",),
        ),
    )
    source_bindings = (
        FactBinding(
            fact_group="source_wfs_stations",
            facts=("source.station.wfs_control_auto", "source.station.crs_epsg25831"),
            source_id=PROVIDER_ID,
            acquisition_id="es-aca-wfs-control-auto",
        ),
        FactBinding(
            fact_group="source_socrata_census",
            facts=(
                "source.station.hprm_universe",
                "source.product.socrata_views",
                "source.product.series_physical_meaning",
                "source.series.identity_and_quality",
                "source.station_product.hprm_daily_census",
                "source.station_product.five_min_census",
            ),
            source_id=PROVIDER_ID,
            acquisition_id="es-aca-socrata-hprm",
        ),
        FactBinding(
            fact_group="source_terms",
            facts=(
                "source.provider.citation",
                "source.provider.terms",
                "source.provider.avis_legal_terms",
                "source.provider.homepage",
            ),
            source_id=PROVIDER_ID,
            acquisition_id="es-aca-terms-and-citation",
        ),
    )
    statements = (
        SourceStatement(
            kind="citation",
            fact="source.provider.citation",
            verification_status="verified_public_recording",
            recording_id="es-aca-terms-llicencies",
            exact_text=_VERBATIM_CITATION,
        ),
        SourceStatement(
            kind="terms",
            fact="source.provider.terms",
            verification_status="verified_public_recording",
            recording_id="es-aca-terms-llicencies",
            exact_text="No s’autoritza el subllicenciament de les dades.",
        ),
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/es_aca/official/native.parquet",
            revision="0" * 40,
            sha256="e" * 64,
            byte_size=1234,
        ),
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


def test_station_native_table_filters_reservoirs_and_reconciles_wfs_and_availability() -> None:
    hprm_rows, wfs_geojson, mmzz_rows, nineevs_rows = _sample_inputs()
    native = station_native_table(
        hprm_rows,
        wfs_geojson,
        mmzz_rows,
        nineevs_rows,
        retrieved_at=RetrievedAt(datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)),
    )

    assert native.data["COD_ESTACION_USR"].to_list() == ["EA005_C4005", "EA072a", "EA111"]
    rows = {r["COD_ESTACION_USR"]: r for r in native.data.to_dicts()}

    # Composite Abrera gauge merges mmzz (1996-2009) + 9evs (2010-2019) for 5min_discharge
    abrera = rows["EA005_C4005"]
    assert abrera["DESC_ESTACION"] == "Aforament - Abrera"
    assert abrera["DESC_TERMINO_MUNICIPAL"] == "ABRERA"
    assert abrera["Superfície de conca drenada"] == pytest.approx(4580.25)
    assert abrera["daily_discharge_available"] is True
    assert abrera["daily_discharge_start"] == date(2000, 1, 1)
    assert abrera["daily_discharge_end"] == date(2026, 12, 20)
    assert abrera["5min_discharge_available"] is True
    assert abrera["5min_discharge_start"] == date(1996, 5, 1)
    assert abrera["5min_discharge_end"] == date(2019, 12, 31)
    assert abrera["5min_stage_available"] is True
    assert abrera["5min_stage_start"] == date(2010, 1, 1)
    assert abrera["5min_stage_end"] == date(2019, 12, 31)

    # Siurana gauge has daily stage only; 5-min is NOT inferred from daily
    siurana = rows["EA111"]
    assert siurana["DESC_CUENCA"] == "L'EBRE"
    assert siurana["daily_discharge_available"] is False
    assert siurana["daily_stage_available"] is True
    assert siurana["5min_discharge_available"] is False
    assert siurana["5min_stage_available"] is False

    # Retired EA072a retains null catchment area and Qualitat Superficials type
    retired = rows["EA072a"]
    assert retired["DESC_TIPO_ESTACION"] == "Qualitat Superficials"
    assert retired["Superfície de conca drenada"] is None
    assert retired["5min_discharge_available"] is True
    assert retired["5min_discharge_end"] == date(2004, 6, 30)


def test_station_native_table_rejects_unexpected_constant_type_or_missing_wfs() -> None:
    hprm_rows, wfs_geojson, mmzz_rows, nineevs_rows = _sample_inputs()
    bad_const = {
        **wfs_geojson,
        "features": [
            *wfs_geojson["features"],
            _wfs_feature(
                "EA111",
                name="Aforament - Cornudella de Montsant (Toll del Forn)",
                cuenca="L'EBRE",
                subcuenca="RIU DE SIURANA",
                municipality="CORNUDELLA DE MONTSANT",
                station_type="Aforament -riu",
                utm_x=327610.0,
                utm_y=4570540.0,
                const_type="Altitud",
                const_value=400.0,
                object_id=99,
            ),
        ],
    }
    with pytest.raises(FatalContractError, match="DESC_TIPO_CONSTANTE"):
        station_native_table(
            hprm_rows,
            bad_const,
            mmzz_rows,
            nineevs_rows,
            retrieved_at=RetrievedAt(datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)),
        )

    missing_wfs = {
        **wfs_geojson,
        "features": [f for f in wfs_geojson["features"] if f["properties"]["COD_ESTACION_USR"] != "EA111"],
    }
    with pytest.raises(FatalContractError, match="EA111"):
        station_native_table(
            hprm_rows,
            missing_wfs,
            mmzz_rows,
            nineevs_rows,
            retrieved_at=RetrievedAt(datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)),
        )

    with pytest.raises(FatalContractError, match="EPSG:25831"):
        station_native_table(
            hprm_rows,
            {**wfs_geojson, "crs": None},
            mmzz_rows,
            nineevs_rows,
            retrieved_at=RetrievedAt(datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)),
        )

    bad_unit = [{**mmzz_rows[0], "unitat_mesura": "l/s"}, *mmzz_rows[1:]]
    with pytest.raises(FatalContractError, match="unitat_mesura"):
        station_native_table(
            hprm_rows,
            wfs_geojson,
            bad_unit,
            nineevs_rows,
            retrieved_at=RetrievedAt(datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)),
        )


def test_build_catalogue_reprojects_epsg25831_and_emits_v4_metadata_and_terms() -> None:
    hprm_rows, wfs_geojson, mmzz_rows, nineevs_rows = _sample_inputs()
    native = station_native_table(
        hprm_rows,
        wfs_geojson,
        mmzz_rows,
        nineevs_rows,
        retrieved_at=RetrievedAt(datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)),
    )
    provenance = _sample_provenance()
    catalogue = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 22),
        provenance=provenance,
    )

    assert catalogue.stations["station_id"].to_list() == ["EA005_C4005", "EA072a", "EA111"]
    assert catalogue.stations["crs"].unique().to_list() == ["EPSG:4326"]

    # Independently verified EPSG:25831 -> EPSG:4326 coordinate for Abrera (409650, 4596023)
    abrera = catalogue.stations.filter(pl.col("station_id") == "EA005_C4005").to_dicts()[0]
    assert abrera["latitude"] == pytest.approx(41.51074567322688, abs=1e-6)
    assert abrera["longitude"] == pytest.approx(1.9173103834211498, abs=1e-6)

    # Four unified products with verified Step 3 PhysicalFacts projection
    products = {r["product_id"]: r for r in catalogue.products.to_dicts()}
    assert set(products) == {"daily_discharge", "daily_stage", "5min_discharge", "5min_stage"}
    assert products["daily_discharge"]["observed_property"] == "discharge"
    assert products["daily_discharge"]["unit"] == "m3/s"
    assert products["daily_discharge"]["frequency"] == "P1D"
    assert products["daily_discharge"]["statistic"] == "mean"
    assert products["daily_discharge"]["period_type"] == "calendar_day"
    assert products["daily_discharge"]["period_anchor"] == "unknown"
    assert products["5min_stage"]["observed_property"] == "stage"
    assert products["5min_stage"]["unit"] == "m"
    assert products["5min_stage"]["frequency"] == "PT5M"
    assert products["5min_stage"]["statistic"] == "unknown"
    assert products["5min_stage"]["period_type"] == "unknown"
    assert products["5min_stage"]["period_anchor"] == "unknown"

    # Verified product-level SourceDescriptions (4 products, origin='catalogue')
    assert len(catalogue.source_descriptions.descriptions) == 4
    assert {d.product_id for d in catalogue.source_descriptions.descriptions} == set(products)
    assert all(
        d.identity.origin == "catalogue" and d.station_id is None for d in catalogue.source_descriptions.descriptions
    )

    # Empirical station_products pairs only (7 empirically observed pairs in synthetic fixture)
    pairs = set(catalogue.station_products.select("station_id", "product_id").iter_rows())
    assert pairs == {
        ("EA005_C4005", "daily_discharge"),
        ("EA005_C4005", "daily_stage"),
        ("EA005_C4005", "5min_discharge"),
        ("EA005_C4005", "5min_stage"),
        ("EA111", "daily_stage"),
        ("EA072a", "daily_discharge"),
        ("EA072a", "5min_discharge"),
    }
    assert catalogue.station_products["availability"].unique().to_list() == ["available"]

    # Provider terms: license is None (SEE_TERMS_OF_USE), citation is verbatim Catalan clause
    assert catalogue.provider_info["license"] is None
    assert catalogue.provider_info["citation"] == _VERBATIM_CITATION
    assert catalogue.provider_info["bulk_observations"] == "none"

    # Format v4 station_metadata projection: 1 core + 5 extras, no withheld columns
    meta_df, field_catalog = build_station_metadata_v4(
        PROVIDER_ID,
        native,
        catalogue.stations,
        Field(NativeColumn("COD_ESTACION_USR")),
        STATION_METADATA_FIELDS,
    )
    assert meta_df.height == 3
    assert [c["column"] for c in field_catalog if c["in_extra"]] == [
        "DESC_CUENCA",
        "DESC_SUBCUENCA",
        "DESC_TERMINO_MUNICIPAL",
        "DESC_TIPO_ESTACION",
        "Superfície de conca drenada",
    ]
    assert meta_df["water_body_name"].null_count() == 3
    assert meta_df["elevation_m"].null_count() == 3
    assert meta_df["drainage_area_km2"].null_count() == 3
    by_sid = {r["station_id"]: r for r in meta_df.to_dicts()}
    assert by_sid["EA005_C4005"]["station_name"] == "Aforament - Abrera"
    assert by_sid["EA005_C4005"]["Superfície de conca drenada"] == pytest.approx(4580.25)
    assert by_sid["EA072a"]["Superfície de conca drenada"] is None
    for withheld in ("OBJECTID", "VALOR_UTM_X", "VALOR_UTM_Y", "COD_UNIDAD_MEDIDA", "DESC_TIPO_CONSTANTE"):
        assert withheld not in meta_df.columns


def test_packaged_es_aca_offline_discovery_metadata_and_policy() -> None:
    selection = rr.find(provider="es_aca")
    frame = rr.as_frame(selection)
    assert frame["station_id"].n_unique() == 91
    assert frame.height == 310
    assert sorted(frame["product_id"].unique().to_list()) == [
        "5min_discharge",
        "5min_stage",
        "daily_discharge",
        "daily_stage",
    ]
    daily_rows = frame.filter(pl.col("product_id").str.starts_with("daily_"))
    assert daily_rows["frequency"].unique().to_list() == ["P1D"]
    assert daily_rows["statistic"].unique().to_list() == ["mean"]
    five_min_rows = frame.filter(pl.col("product_id").str.starts_with("5min_"))
    assert five_min_rows["frequency"].unique().to_list() == ["PT5M"]
    assert five_min_rows["statistic"].unique().to_list() == ["unknown"]
    station_ids = set(frame["station_id"].unique().to_list())
    assert {"EA005_C4005", "EA041", "EA111", "EA112", "EA072a"}.issubset(station_ids)
    assert all(sid.startswith("EA") for sid in station_ids)
    assert not any(sid in station_ids for sid in ("E01", "E06", "E07", "E12", "E13", "E14", "E16", "E18"))

    core_meta = rr.metadata(selection)
    assert core_meta.height == 91
    assert core_meta["station_name"].null_count() == 0
    assert core_meta["water_body_name"].null_count() == 91
    assert core_meta["elevation_m"].null_count() == 91
    assert core_meta["drainage_area_km2"].null_count() == 91

    extra_meta = rr.metadata(selection, extra=True)
    assert extra_meta.height == 91
    for col in (
        "DESC_CUENCA",
        "DESC_SUBCUENCA",
        "DESC_TERMINO_MUNICIPAL",
        "DESC_TIPO_ESTACION",
        "Superfície de conca drenada",
    ):
        assert col in extra_meta.columns
    assert extra_meta["Superfície de conca drenada"].is_not_null().sum() == 90
    ea072a = extra_meta.filter(pl.col("station_id") == "EA072a").to_dicts()[0]
    assert ea072a["Superfície de conca drenada"] is None

    fields = rr.metadata_fields("es_aca")
    assert sorted(fields["column"].to_list()) == [
        "DESC_CUENCA",
        "DESC_ESTACION",
        "DESC_SUBCUENCA",
        "DESC_TERMINO_MUNICIPAL",
        "DESC_TIPO_ESTACION",
        "Superfície de conca drenada",
    ]
    station_name_row = fields.filter(pl.col("column") == "DESC_ESTACION").to_dicts()[0]
    assert station_name_row["core_column"] == "station_name"

    policy = rr.policy("es_aca")
    service_ids = {svc.service_id for svc in policy.services}
    assert service_ids == {"es_aca.socrata", "es_aca.sig_wfs"}
