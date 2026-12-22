"""Unit tests for the offline Sweden SMHI (``se_smhi``) station catalogue and Step 3 series projections."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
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
from rivretrieve._internal.providers.se_smhi.generate_catalogue import (
    build_catalogue,
    csv_has_observations,
    selected_supporting_inputs,
    station_native_table,
)
from rivretrieve._internal.providers.se_smhi.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    VERIFIED_LICENSE,
    build_acquisition_provenance,
)

_RETRIEVED_AT = RetrievedAt(datetime(2026, 12, 21, 12, 12, 29, tzinfo=UTC))
_CHECKED_ON = date(2026, 12, 21)

_SAMPLE_NONEMPTY_CSV = (
    "\ufeffStationsnamn;StationsId;Stationsnät;Stationens latitud;Stationens longitud\n"
    "ABISKO;2357;SMHIs stationsnät;68.1936;19.9859\n"
    "\n"
    "Parameternamn;Enhet\n"
    "Vattenföring (Dygn);m³/s\n"
    "\n"
    "Datum (svensk sommartid);Vattenföring (Dygn);Kvalitet;;\n"
    "1984-08-17;107;G;;;Tidsperiod (fr.o.m.) = 1983-12-31\n"
).encode()

_SAMPLE_EMPTY_CSV = (
    "\ufeffStationsnamn;StationsId;Stationsnät;Stationens latitud;Stationens longitud\n"
    "Hörnefors VM;90038;SMHIs stationsnät;63.6356;19.9133\n"
    "\n"
    "Parameternamn;Enhet\n"
    "Vattenföring (15 min);m³/s\n"
    "\n"
    "Datum Tid (UTC);Vattenföring (15 min);Kvalitet;;\n"
    ";;;;;Tidsperiod (fr.o.m.) = 2010-10-31 11:30:00 (UTC)\n"
    ";;;;;Tidsperiod (t.o.m.) = 2015-04-15 06:45:00 (UTC)\n"
).encode()


def _station(
    sid: int,
    name: str,
    *,
    lat: float = 68.1936,
    lon: float = 19.9859,
    catchment_name: str = "TORNEÄLVEN",
    catchment_number: int = 1000,
    catchment_size: float = 3350.0,
    region: int = 1,
    owner: str = "SMHI",
    measuring_stations: str = "CORE",
    active: bool = True,
    start_ms: int = 441676800000,
    end_ms: int = 1797811200000,
) -> dict[str, object]:
    return {
        "id": sid,
        "key": str(sid),
        "name": name,
        "latitude": lat,
        "longitude": lon,
        "catchmentName": catchment_name,
        "catchmentNumber": catchment_number,
        "catchmentSize": catchment_size,
        "region": region,
        "owner": owner,
        "measuringStations": measuring_stations,
        "active": active,
        "from": start_ms,
        "to": end_ms,
        "updated": end_ms,
        "title": name,
        "summary": "",
        "link": [],
    }


def _synthetic_param_payloads() -> dict[str, dict[str, list[dict[str, object]]]]:
    s_abisko = _station(2357, "ABISKO")
    s_zero_coord = _station(
        10434, "BARLINGBO", lat=0.0, lon=0.0, active=False, owner="Extern", measuring_stations="ADDITIONAL"
    )
    s_zero_area = _station(
        90050, "Hestadbäcken HE 30 VM", lat=58.4654, lon=15.9936, catchment_size=0.0, catchment_name="", region=-9999
    )
    s_neg_area = _station(
        2755, "AVERSTADÅN", lat=59.1, lon=13.5, catchment_number=-9999, catchment_size=-9999.0, region=-9999
    )
    s_p2_empty = _station(
        90038, "Hörnefors VM", lat=63.6356, lon=19.9133, catchment_name="", catchment_size=388.967, active=False
    )
    s_temp = _station(
        80057,
        "ALBY KRV TEMP",
        lat=62.4917,
        lon=15.4780,
        catchment_size=-9999.0,
        owner="-",
        measuring_stations="ADDITIONAL",
        active=False,
    )
    return {
        "1": {"station": [s_abisko, s_zero_coord, s_zero_area, s_neg_area]},
        "2": {"station": [s_abisko, s_p2_empty]},
        "10": {"station": [s_abisko]},
        "4": {"station": [s_temp]},
    }


def _synthetic_provenance(native_sha: str = "a" * 64) -> AcquisitionProvenance:
    rec_terms = RecordingReference(
        recording_id="se-smhi-terms-villkor",
        repository_path="maintenance/catalogue/se_smhi/official/access_v1/se-smhi-terms-villkor.body",
        source_url="https://www.smhi.se/data/om-smhis-data/villkor-for-anvandning",
        retrieved_at=datetime(2026, 12, 21, 12, 12, 17, tzinfo=UTC),
        media_type="text/html",
        sha256="b" * 64,
    )
    rec_datapolicy = RecordingReference(
        recording_id="se-smhi-terms-datapolicy",
        repository_path="maintenance/catalogue/se_smhi/official/access_v1/se-smhi-terms-datapolicy.body",
        source_url="https://www.smhi.se/data/om-smhis-data/smhis-datapolicy",
        retrieved_at=datetime(2026, 12, 21, 12, 12, 19, tzinfo=UTC),
        media_type="text/html",
        sha256="d" * 64,
    )
    rec_params = RecordingReference(
        recording_id="se-smhi-param-1-stations",
        repository_path="maintenance/catalogue/se_smhi/official/access_v1/se-smhi-param-1-stations.body",
        source_url="https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1.json",
        retrieved_at=datetime(2026, 12, 21, 12, 12, 29, tzinfo=UTC),
        media_type="application/json",
        sha256="c" * 64,
    )
    acquisitions = (
        AcquisitionRecord(
            acquisition_id="se-smhi-parameter-listings-2026-12-21",
            method="http_request",
            instant_type="retrieval",
            description="SMHI HydroObs parameter station listings",
            requested_from=("https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1.json",),
            retrieved_at_start=datetime(2026, 12, 21, 12, 12, 29, tzinfo=UTC),
            recording_ids=("se-smhi-param-1-stations",),
        ),
        AcquisitionRecord(
            acquisition_id="se-smhi-terms-villkor",
            method="http_request",
            instant_type="retrieval",
            description="SMHI Villkor för användning",
            requested_from=("https://www.smhi.se/data/om-smhis-data/villkor-for-anvandning",),
            retrieved_at_start=datetime(2026, 12, 21, 12, 12, 17, tzinfo=UTC),
            recording_ids=("se-smhi-terms-villkor",),
        ),
        AcquisitionRecord(
            acquisition_id="se-smhi-terms-datapolicy",
            method="http_request",
            instant_type="retrieval",
            description="SMHI datapolicy",
            requested_from=("https://www.smhi.se/data/om-smhis-data/smhis-datapolicy",),
            retrieved_at_start=datetime(2026, 12, 21, 12, 12, 19, tzinfo=UTC),
            recording_ids=("se-smhi-terms-datapolicy",),
        ),
    )
    bindings = (
        FactBinding(
            fact_group="parameter_listings",
            facts=(
                "source.station.parameter_listings",
                "source.station.crs_epsg4326",
                "source.station.catchment_size_unit_and_sentinels",
                "source.station.schema_and_docs",
                "source.series.iso_metadata",
                "source.series.hydroobs_docs",
                "source.series.multistation_witnesses",
                "source.product.parameter_listings",
                "source.station_product.parameter_listings",
                "source.station_product.observation_witnesses",
            ),
            source_id="se_smhi",
            acquisition_id="se-smhi-parameter-listings-2026-12-21",
        ),
        FactBinding(
            fact_group="terms_villkor",
            facts=("source.provider.license", "source.provider.terms"),
            source_id="se_smhi",
            acquisition_id="se-smhi-terms-villkor",
        ),
        FactBinding(
            fact_group="terms_datapolicy",
            facts=("source.provider.datapolicy",),
            source_id="se_smhi",
            acquisition_id="se-smhi-terms-datapolicy",
        ),
    )
    statements = (
        SourceStatement(
            kind="license",
            exact_text=VERIFIED_LICENSE,
            verification_status="verified_public_recording",
            recording_id="se-smhi-terms-villkor",
            fact="source.provider.license",
        ),
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/se_smhi/official/native.parquet",
            revision="0" * 40,
            sha256=native_sha,
            byte_size=1234,
        ),
        (rec_params, rec_terms, rec_datapolicy),
        acquisitions=acquisitions,
        source_bindings=bindings,
        statements=statements,
    )


def test_csv_has_observations_distinguishes_data_from_header_only() -> None:
    assert csv_has_observations(_SAMPLE_NONEMPTY_CSV) is True
    assert csv_has_observations(_SAMPLE_EMPTY_CSV) is False


def test_station_native_table_preserves_numeric_sentinels_and_masks_zero_coords() -> None:
    payloads = _synthetic_param_payloads()
    native = station_native_table(
        payloads,
        witnessed_nonempty={("2357", "1"), ("10434", "1"), ("90050", "1")},
        witnessed_empty={("90038", "2")},
        retrieved_at=_RETRIEVED_AT,
    )
    df = native.data
    assert df.height == 6
    assert "catchmentSize_raw" not in df.columns
    assert "catchmentNumber_raw" not in df.columns
    by_id = {row["station_id"]: row for row in df.to_dicts()}

    assert by_id["10434"]["latitude"] is None
    assert by_id["10434"]["longitude"] is None
    assert by_id["10434"]["latitude_raw"] == 0.0
    assert by_id["10434"]["longitude_raw"] == 0.0

    assert by_id["2755"]["catchmentSize"] == -9999.0
    assert by_id["2755"]["catchmentNumber"] == -9999
    assert by_id["90050"]["catchmentSize"] == 0.0
    assert by_id["2357"]["catchmentSize"] == 3350.0

    assert by_id["90050"]["catchmentName"] is None
    assert by_id["90050"]["catchmentName_raw"] == ""

    assert by_id["80057"]["owner"] == "-"
    assert by_id["80057"]["measuringStations"] == "ADDITIONAL"
    assert by_id["80057"]["active"] is False

    assert by_id["2357"]["witnessed_p1"] is True
    assert by_id["2357"]["witnessed_p2"] is False
    assert by_id["90038"]["witnessed_empty_p2"] is True


def test_station_native_table_rejects_cross_parameter_drift() -> None:
    payloads = _synthetic_param_payloads()
    # Mutate station 2357 name in param 2 to trigger cross-parameter drift check
    payloads["2"]["station"][0] = {**payloads["2"]["station"][0], "name": "ABISKO DRIFT"}
    with pytest.raises(FatalContractError, match="differs across parameters"):
        station_native_table(
            payloads,
            witnessed_nonempty=set(),
            witnessed_empty=set(),
            retrieved_at=_RETRIEVED_AT,
        )


def test_station_native_table_rejects_invalid_witnesses_and_half_missing_coords() -> None:
    payloads = _synthetic_param_payloads()
    with pytest.raises(FatalContractError, match="both non-empty and empty"):
        station_native_table(
            payloads,
            witnessed_nonempty={("2357", "1")},
            witnessed_empty={("2357", "1")},
            retrieved_at=_RETRIEVED_AT,
        )
    with pytest.raises(FatalContractError, match="absent from parameter listings"):
        station_native_table(
            payloads,
            witnessed_nonempty={("999999", "1")},
            witnessed_empty=set(),
            retrieved_at=_RETRIEVED_AT,
        )
    broken = _synthetic_param_payloads()
    broken["4"]["station"][0] = {**broken["4"]["station"][0], "longitude": None}
    with pytest.raises(FatalContractError, match="half-missing coordinates"):
        station_native_table(
            broken,
            witnessed_nonempty=set(),
            witnessed_empty=set(),
            retrieved_at=_RETRIEVED_AT,
        )


def test_selected_supporting_inputs_includes_receipts_and_observation_witnesses() -> None:
    provenance = _synthetic_provenance()
    selection: dict[str, object] = {
        "captures": [
            {
                "body": "maintenance/catalogue/se_smhi/official/access_v1/se-smhi-terms-villkor.body",
                "receipt": "maintenance/catalogue/se_smhi/official/access_v1/se-smhi-terms-villkor.receipt.json",
            }
        ],
        "observation_witnesses": [
            {
                "station_id": "2357",
                "parameter_id": "1",
                "body": "maintenance/catalogue/se_smhi/official/access_v1/se-smhi-p1-s2357-ca-csv.body",
            },
            {
                "station_id": "90038",
                "parameter_id": "2",
                "body": "maintenance/catalogue/se_smhi/official/catalogue_web/se-smhi-edge-p2-s90038-ca-csv.body",
            },
        ],
    }
    supporting = selected_supporting_inputs(provenance, selection)
    assert supporting == {
        "maintenance/catalogue/se_smhi/official/access_v1/se-smhi-p1-s2357-ca-csv.body": (
            "source.station_product.observation_witnesses",
        ),
        "maintenance/catalogue/se_smhi/official/access_v1/se-smhi-terms-villkor.receipt.json": (
            "source.provider.license",
            "source.provider.terms",
        ),
        "maintenance/catalogue/se_smhi/official/catalogue_web/se-smhi-edge-p2-s90038-ca-csv.body": (
            "source.station_product.observation_witnesses",
        ),
    }


def test_build_catalogue_and_v4_metadata_contract() -> None:
    payloads = _synthetic_param_payloads()
    native = station_native_table(
        payloads,
        witnessed_nonempty={("2357", "1"), ("10434", "1"), ("90050", "1")},
        witnessed_empty={("90038", "2")},
        retrieved_at=_RETRIEVED_AT,
    )
    provenance = _synthetic_provenance()
    cat = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=_CHECKED_ON,
        provenance=provenance,
    )

    assert cat.stations.height == 6
    assert cat.stations["crs"].unique().to_list() == ["EPSG:4326"]
    assert cat.stations.filter(pl.col("station_id") == "10434")["latitude"].item() is None

    assert cat.products.height == 4
    products_by_id = {row["product_id"]: row for row in cat.products.to_dicts()}
    assert set(products_by_id) == {
        "discharge_daily",
        "discharge_15min",
        "discharge_monthly",
        "water_temperature",
    }
    assert products_by_id["discharge_daily"]["frequency"] == "P1D"
    assert products_by_id["discharge_daily"]["period_type"] == "calendar_day"
    assert products_by_id["discharge_daily"]["period_anchor"] == "start"
    assert products_by_id["discharge_15min"]["frequency"] == "PT15M"
    assert products_by_id["discharge_15min"]["period_type"] == "unknown"
    assert products_by_id["discharge_15min"]["period_anchor"] == "start"
    assert products_by_id["discharge_monthly"]["frequency"] == "P1M"
    assert products_by_id["discharge_monthly"]["period_type"] == "calendar_month"
    assert products_by_id["discharge_monthly"]["period_anchor"] == "unknown"
    assert products_by_id["water_temperature"]["frequency"] == "P1D"
    assert products_by_id["water_temperature"]["period_type"] == "unknown"
    assert products_by_id["water_temperature"]["period_anchor"] == "unknown"
    assert set(cat.products["statistic"].to_list()) == {"unknown"}

    # Listed pairs: 4 in p1 + 2 in p2 + 1 in p10 + 1 in p4 = 8
    assert cat.station_products.height == 8
    assert cat.station_products["published_record_start_date"].null_count() == 8
    assert cat.station_products["published_record_end_date"].null_count() == 8
    avail = set(
        cat.station_products.filter(pl.col("availability") == "available")
        .select("station_id", "product_id")
        .iter_rows()
    )
    assert avail == {
        ("2357", "discharge_daily"),
        ("10434", "discharge_daily"),
        ("90050", "discharge_daily"),
    }
    row_90038 = cat.station_products.filter(
        (pl.col("station_id") == "90038") & (pl.col("product_id") == "discharge_15min")
    ).to_dicts()[0]
    assert row_90038["availability"] == "unknown"
    assert "header-only" in row_90038["availability_reason"]

    assert cat.provider_info["license"] == VERIFIED_LICENSE
    assert cat.provider_info["citation"] is None

    # Format v4 station metadata projection
    meta_table, meta_catalog = build_station_metadata_v4(
        "se_smhi",
        native,
        cat.stations,
        Field(NativeColumn("station_id")),
        STATION_METADATA_FIELDS,
    )
    assert meta_table.height == 6
    assert meta_table["water_body_name"].null_count() == 6
    assert meta_table["elevation_m"].null_count() == 6
    assert meta_table.filter(pl.col("station_id") == "2755")["drainage_area_km2"].item() == -9999.0
    assert meta_table.filter(pl.col("station_id") == "2755")["catchmentNumber"].item() == -9999
    assert meta_table.filter(pl.col("station_id") == "90050")["drainage_area_km2"].item() == 0.0
    assert meta_table.filter(pl.col("station_id") == "2357")["drainage_area_km2"].item() == 3350.0
    assert meta_table.filter(pl.col("station_id") == "80057")["owner"].item() == "-"
    extra_cols = [c["column"] for c in meta_catalog if c["in_extra"]]
    assert extra_cols == [
        "catchmentName",
        "catchmentNumber",
        "owner",
        "measuringStations",
        "active",
    ]
    assert "region" not in meta_table.columns


def test_packaged_se_smhi_catalogue_supports_offline_discovery() -> None:
    import json

    import rivretrieve as rr
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact

    selection = rr.find(provider="se_smhi")
    frame = rr.as_frame(selection)
    assert frame.height == 2_012
    assert frame["station_id"].n_unique() == 878
    assert set(frame["product_id"].unique().to_list()) == {
        "discharge_daily",
        "discharge_15min",
        "discharge_monthly",
        "water_temperature",
    }

    core_meta = rr.metadata(selection)
    assert core_meta.height == 878
    assert core_meta["crs"].unique().to_list() == ["EPSG:4326"]
    assert set(core_meta.filter(pl.col("latitude").is_null())["station_id"].to_list()) == {
        "10434",
        "10334",
        "3",
        "20008",
        "10325",
        "8",
    }
    assert core_meta["longitude"].null_count() == 6
    assert core_meta["station_name"].null_count() == 0
    assert core_meta["water_body_name"].null_count() == 878
    assert core_meta["elevation_m"].null_count() == 878
    assert core_meta["drainage_area_km2"].null_count() == 0
    assert core_meta.filter(pl.col("drainage_area_km2") == -9999.0).height == 203
    assert core_meta.filter(pl.col("drainage_area_km2") == 0.0).height == 1
    assert core_meta.filter(pl.col("station_id") == "90050")["drainage_area_km2"].item() == 0.0
    assert core_meta.filter(pl.col("station_id") == "2755")["drainage_area_km2"].item() == -9999.0
    assert core_meta.filter(pl.col("station_id") == "1954")["drainage_area_km2"].item() == 46882.71

    extra_meta = rr.metadata(selection, extra=True)
    assert extra_meta.height == 878
    assert extra_meta["catchmentName"].null_count() == 33
    assert extra_meta.filter(pl.col("owner") == "-").height == 176
    assert "region" not in extra_meta.columns
    assert "additionalInformation" not in extra_meta.columns

    fields = rr.metadata_fields("se_smhi")
    assert fields["column"].to_list() == [
        "name",
        "catchmentSize",
        "catchmentName",
        "catchmentNumber",
        "owner",
        "measuringStations",
        "active",
    ]
    assert fields.filter(pl.col("column") == "catchmentSize")["source_unit"].item() == "km2"
    assert fields.filter(pl.col("in_extra"))["column"].to_list() == [
        "catchmentName",
        "catchmentNumber",
        "owner",
        "measuringStations",
        "active",
    ]

    catalogue_dir = Path(__file__).resolve().parents[1] / "src/rivretrieve/_internal/providers/se_smhi/catalogue"
    artifact = load_packaged_catalogue_artifact(catalogue_dir, on_issue="raise")
    fmt = json.loads((catalogue_dir / "format.json").read_text(encoding="utf-8"))
    assert fmt["catalogue_format_version"] == 4
    assert artifact.provider_info["license"] == VERIFIED_LICENSE
    assert artifact.provider_info["citation"] is None
    assert artifact.provider_info["bulk_observations"] == "none"
    assert artifact.station_products.height == 2_012
    assert artifact.station_products["published_record_start_date"].null_count() == 2_012
    assert artifact.station_products["published_record_end_date"].null_count() == 2_012
    assert artifact.station_products.filter(pl.col("availability") == "available").height == 7
    assert (
        artifact.station_products.filter(
            (pl.col("station_id") == "90038") & (pl.col("product_id") == "discharge_15min")
        )["availability"].item()
        == "unknown"
    )

    # Step 3 physical-meaning projections and offline discovery filters
    products_by_id = {row["product_id"]: row for row in artifact.products.to_dicts()}
    assert products_by_id["discharge_daily"]["frequency"] == "P1D"
    assert products_by_id["discharge_daily"]["period_type"] == "calendar_day"
    assert products_by_id["discharge_daily"]["period_anchor"] == "start"
    assert products_by_id["discharge_15min"]["frequency"] == "PT15M"
    assert products_by_id["discharge_15min"]["period_type"] == "unknown"
    assert products_by_id["discharge_15min"]["period_anchor"] == "start"
    assert products_by_id["discharge_monthly"]["frequency"] == "P1M"
    assert products_by_id["discharge_monthly"]["period_type"] == "calendar_month"
    assert products_by_id["discharge_monthly"]["period_anchor"] == "unknown"
    assert products_by_id["water_temperature"]["frequency"] == "P1D"
    assert products_by_id["water_temperature"]["period_type"] == "unknown"
    assert products_by_id["water_temperature"]["period_anchor"] == "unknown"
    assert set(artifact.products["statistic"].to_list()) == {"unknown"}

    assert rr.as_frame(rr.find(provider="se_smhi", quantity="discharge", frequency="P1D")).height == 697
    assert rr.as_frame(rr.find(provider="se_smhi", quantity="discharge", frequency="PT15M")).height == 458
    assert rr.as_frame(rr.find(provider="se_smhi", quantity="discharge", frequency="P1M")).height == 681
    assert rr.as_frame(rr.find(provider="se_smhi", quantity="temperature", frequency="P1D")).height == 176

    series_frame = rr.series(selection)
    assert series_frame.height == 2_012
    assert set(series_frame["admission"].unique().to_list()) == {"supported"}
    assert set(series_frame["identity_namespace"].unique().to_list()) == {"se_smhi.hydroobs.v1"}
    assert set(series_frame["statistic_state"].unique().to_list()) == {"source_silent"}
    assert series_frame["variant"].null_count() == 2_012

    daily_row = series_frame.filter(
        (pl.col("station_id") == "2357") & (pl.col("product_id") == "discharge_daily")
    ).to_dicts()[0]
    assert daily_row["published_id"] == "1"
    assert daily_row["description"] == "Vattenföring (Dygn)"
    assert daily_row["time_zone"] == "+02:00"
    assert daily_row["day_definition"] == "+02:00"
    assert daily_row["timestamp_anchor"] == "start"
    assert daily_row["temporal_support"] == "calendar_day"

    q15_row = series_frame.filter(
        (pl.col("station_id") == "2773") & (pl.col("product_id") == "discharge_15min")
    ).to_dicts()[0]
    assert q15_row["published_id"] == "2"
    assert q15_row["time_zone"] == "+00:00"
    assert q15_row["timestamp_anchor"] == "start"
    assert q15_row["temporal_support_state"] == "source_silent"

    mon_row = series_frame.filter(
        (pl.col("station_id") == "2357") & (pl.col("product_id") == "discharge_monthly")
    ).to_dicts()[0]
    assert mon_row["published_id"] == "10"
    assert mon_row["temporal_support"] == "calendar_month"
    assert mon_row["timestamp_anchor_state"] == "source_silent"
    assert mon_row["time_zone_state"] == "not_established"

    temp_row = series_frame.filter(
        (pl.col("station_id") == "80057") & (pl.col("product_id") == "water_temperature")
    ).to_dicts()[0]
    assert temp_row["published_id"] == "4"
    assert temp_row["quantity"] == "temperature"
    assert temp_row["source_unit"] == "°C"
    assert temp_row["unit"] == "degC"
    assert temp_row["time_zone"] == "+02:00"
    assert temp_row["day_definition_state"] == "source_silent"
    assert temp_row["timestamp_anchor_state"] == "source_silent"
    assert temp_row["temporal_support_state"] == "source_silent"

    # source_series() IDs and facts_ids must match packaged catalogue materialization & reuse_known_series()
    from rivretrieve._internal.catalogues.source_series import materialize_series
    from rivretrieve._internal.providers.se_smhi.series import source_series
    from rivretrieve._internal.source_series import reuse_known_series

    known_series, _ = materialize_series(artifact)
    known_by_key = {(s.station_id, s.product_id): s for s in known_series}

    for sid, pid, row in (
        ("2357", "discharge_daily", daily_row),
        ("2773", "discharge_15min", q15_row),
        ("2357", "discharge_monthly", mon_row),
        ("80057", "water_temperature", temp_row),
    ):
        built = source_series(sid, pid)
        assert built.series_id == row["series_id"]
        assert built.facts[0].facts_id == row["facts_id"]
        catalogue_series = known_by_key[(sid, pid)]
        assert built.series_id == catalogue_series.series_id
        # Verify reuse_known_series matches by series_id and reuses the catalogue's facts_id
        synthetic = built.model_copy(
            update={"facts": (built.facts[0].model_copy(update={"facts_id": "synthetic-override"}),)}
        )
        reused = reuse_known_series(synthetic, (catalogue_series,))
        assert reused.series_id == catalogue_series.series_id
        assert reused.facts[0].facts_id == catalogue_series.facts[0].facts_id
