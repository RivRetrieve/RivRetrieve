"""Focused source-independent tests for the Iceland IMO (``is_imo``) offline catalogue and declaration."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime

import polars as pl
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
from rivretrieve._internal.providers.registration import LiveStages

LICENSE_TEXT = "CC BY 4.0"
CITATION_TEXT = (
    "When open data from the Icelandic Meteorological Office is used under this licence, "
    "the source of the information (the Icelandic Meteorological Office), the name of the "
    "dataset, and the licence terms must always be cited."
)
CRS_TEXT = '"key": "EPSG:4326"'


def _filter_frame(rows: list[dict[str, object]]) -> pl.DataFrame:
    schema = pl.Schema(
        {
            "station_no": pl.String,
            "site_no": pl.String,
            "site_name": pl.String,
            "station_name": pl.String,
            "station_latitude": pl.Float64,
            "station_longitude": pl.Float64,
            "river": pl.String,
            "owner": pl.String,
            "station_type": pl.String,
            "active": pl.String,
            "station_created": pl.Datetime("ms", None),
            "station_elevation": pl.Float32,
            "external_web_visible": pl.Boolean,
            "stationparameter_name": pl.String,
            "ts_shortname": pl.String,
            "unit_symbol": pl.String,
            "ts_path": pl.String,
            "ts_first_timestamp": pl.Datetime("us", "UTC"),
            "ts_last_timestamp": pl.Datetime("us", "UTC"),
        }
    )
    return pl.DataFrame(rows, schema=schema)


def _sample_filter_frames() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    t0 = datetime(1976, 8, 26, 16, 59, tzinfo=UTC)
    t1 = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    t_site = datetime(1962, 9, 1, 0, 0, tzinfo=UTC)

    discharge = _filter_frame(
        [
            {
                "station_no": "V198",
                "site_no": "vhm198",
                "site_name": "vhm 198 Hvalá; Óp",
                "station_name": "Hvalá; Óp",
                "station_latitude": 66.071,
                "station_longitude": -21.741,
                "river": "Hvalá",
                "owner": "Veðurstofa Íslands",
                "station_type": "Mixed",
                "active": "Í Rekstri",
                "station_created": datetime(1976, 8, 26, 0, 0),
                "station_elevation": 25.0,
                "external_web_visible": True,
                "stationparameter_name": "Q.U",
                "ts_shortname": "Cmd_U_FULL_STATION",
                "unit_symbol": "m³/s",
                "ts_path": "vhm198/V198/Q_U/Cmd_U_FULL_STATION",
                "ts_first_timestamp": t0,
                "ts_last_timestamp": t1,
            },
            {
                "station_no": "V669",
                "site_no": "VHM669",
                "site_name": "vhm 669 Krossá, Skarðsströnd",
                "station_name": "Krossá Skarðsströnd, Barnaklettar",
                "station_latitude": 65.249,
                "station_longitude": -22.271,
                "river": None,
                "owner": "Veðurstofa Íslands",
                "station_type": "Mixed",
                "active": "Í Rekstri",
                "station_created": datetime(2025, 11, 20, 0, 0),
                "station_elevation": None,
                "external_web_visible": True,
                "stationparameter_name": "Q.U",
                "ts_shortname": "Cmd_U_FULL_STATION",
                "unit_symbol": "m³/s",
                "ts_path": "VHM669/V669/Q_U/Cmd_U_FULL_STATION",
                "ts_first_timestamp": None,
                "ts_last_timestamp": None,
            },
            {
                "station_no": "vhm60",
                "site_no": "vhm60",
                "site_name": "vhm 60 Eystri-Rangá, Tungufoss",
                "station_name": "vhm 60 Eystri-Rangá, Tungufoss",
                "station_latitude": 63.79722,
                "station_longitude": -20.11272,
                "river": None,
                "owner": None,
                "station_type": None,
                "active": "Í Rekstri",
                "station_created": None,
                "station_elevation": None,
                "external_web_visible": True,
                "stationparameter_name": "Q.U",
                "ts_shortname": "Cmd_U_FULL_SITE",
                "unit_symbol": "m³/s",
                "ts_path": "vhm60/vhm60/Q_U/Cmd_U_FULL_SITE",
                "ts_first_timestamp": t_site,
                "ts_last_timestamp": t1,
            },
            {
                "station_no": "V9999",
                "site_no": "vhm9999",
                "site_name": "vhm 9999 Internal Hidden",
                "station_name": "Internal Hidden Gauge",
                "station_latitude": 64.5,
                "station_longitude": -19.0,
                "river": "Hidden",
                "owner": "Veðurstofa Íslands",
                "station_type": "Mixed",
                "active": "Í Rekstri",
                "station_created": datetime(2000, 1, 1, 0, 0),
                "station_elevation": 100.0,
                "external_web_visible": False,
                "stationparameter_name": "Q.U",
                "ts_shortname": "Cmd_U_FULL_STATION",
                "unit_symbol": "m³/s",
                "ts_path": "vhm9999/V9999/Q_U/Cmd_U_FULL_STATION",
                "ts_first_timestamp": t0,
                "ts_last_timestamp": t1,
            },
        ]
    )
    level = _filter_frame(
        [
            {
                "station_no": "V486",
                "site_no": "vhm486",
                "site_name": "vhm 486 Víðidalsá, Víðidal; Kolugil",
                "station_name": "Víðidalsá í Víðidal, Kolugil",
                "station_latitude": 65.331,
                "station_longitude": -20.573,
                "river": "---",
                "owner": "Veðurstofa Íslands",
                "station_type": "Mixed",
                "active": "0 mælir",
                "station_created": datetime(2003, 10, 12, 0, 0),
                "station_elevation": 0.0,
                "external_web_visible": True,
                "stationparameter_name": "W.U",
                "ts_shortname": "Cmd_U_FULL_STATION",
                "unit_symbol": "m",
                "ts_path": "vhm486/V486/W_U/Cmd_U_FULL_STATION",
                "ts_first_timestamp": t0,
                "ts_last_timestamp": t1,
            },
            {
                "station_no": "V669",
                "site_no": "VHM669",
                "site_name": "vhm 669 Krossá, Skarðsströnd",
                "station_name": "Krossá Skarðsströnd, Barnaklettar",
                "station_latitude": 65.249,
                "station_longitude": -22.271,
                "river": None,
                "owner": "Veðurstofa Íslands",
                "station_type": "Mixed",
                "active": "Í Rekstri",
                "station_created": datetime(2025, 11, 20, 0, 0),
                "station_elevation": None,
                "external_web_visible": True,
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK",
                "unit_symbol": "cm",
                "ts_path": "VHM669/V669/W/Cmd_L_SK",
                "ts_first_timestamp": t0,
                "ts_last_timestamp": t1,
            },
            {
                "station_no": "V669",
                "site_no": "VHM669",
                "site_name": "vhm 669 Krossá, Skarðsströnd",
                "station_name": "Krossá Skarðsströnd, Barnaklettar",
                "station_latitude": 65.249,
                "station_longitude": -22.271,
                "river": None,
                "owner": "Veðurstofa Íslands",
                "station_type": "Mixed",
                "active": "Í Rekstri",
                "station_created": datetime(2025, 11, 20, 0, 0),
                "station_elevation": None,
                "external_web_visible": True,
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK2",
                "unit_symbol": "cm",
                "ts_path": "VHM669/V669/W/Cmd_L_SK2",
                "ts_first_timestamp": t0,
                "ts_last_timestamp": t1,
            },
            {
                "station_no": "V459",
                "site_no": "vhm84",
                "site_name": "vhm 84 Kleifarvatn",
                "station_name": "Kleifarvatn; Syðri-Stapi",
                "station_latitude": 63.92,
                "station_longitude": -22.0,
                "river": "---",
                "owner": "Veðurstofa Íslands",
                "station_type": "Surface water",
                "active": "Í Rekstri",
                "station_created": datetime(1995, 1, 1, 0, 0),
                "station_elevation": 0.0,
                "external_web_visible": True,
                "stationparameter_name": "W.U",
                "ts_shortname": "Cmd_U_FULL_STATION",
                "unit_symbol": "m",
                "ts_path": "vhm84/V459/W_U/Cmd_U_FULL_STATION",
                "ts_first_timestamp": t0,
                "ts_last_timestamp": t1,
            },
            {
                "station_no": "V416",
                "site_no": "vhm264",
                "site_name": "vhm 264 Jökulsárlón II",
                "station_name": "Jökulsárlón II",
                "station_latitude": 64.048,
                "station_longitude": -16.18,
                "river": "Jökulsárlón",
                "owner": "Veðurstofa Íslands",
                "station_type": "Surface water",
                "active": "Í Rekstri",
                "station_created": datetime(1999, 1, 1, 0, 0),
                "station_elevation": 1.0,
                "external_web_visible": True,
                "stationparameter_name": "W.U",
                "ts_shortname": "Cmd_U_FULL_STATION",
                "unit_symbol": "m",
                "ts_path": "vhm264/V416/W_U/Cmd_U_FULL_STATION",
                "ts_first_timestamp": t0,
                "ts_last_timestamp": t1,
            },
        ]
    )
    temperature = _filter_frame(
        [
            {
                "station_no": "V669",
                "site_no": "VHM669",
                "site_name": "vhm 669 Krossá, Skarðsströnd",
                "station_name": "Krossá Skarðsströnd, Barnaklettar",
                "station_latitude": 65.249,
                "station_longitude": -22.271,
                "river": None,
                "owner": "Veðurstofa Íslands",
                "station_type": "Mixed",
                "active": "Í Rekstri",
                "station_created": datetime(2025, 11, 20, 0, 0),
                "station_elevation": None,
                "external_web_visible": True,
                "stationparameter_name": "TWater",
                "ts_shortname": "Cmd_L",
                "unit_symbol": "°C",
                "ts_path": "VHM669/V669/TWater/Cmd_L",
                "ts_first_timestamp": t0,
                "ts_last_timestamp": t1,
            },
            {
                "station_no": "V416",
                "site_no": "vhm264",
                "site_name": "vhm 264 Jökulsárlón II",
                "station_name": "Jökulsárlón II",
                "station_latitude": 64.048,
                "station_longitude": -16.18,
                "river": "Jökulsárlón",
                "owner": "Veðurstofa Íslands",
                "station_type": "Surface water",
                "active": "Í Rekstri",
                "station_created": datetime(1999, 1, 1, 0, 0),
                "station_elevation": 1.0,
                "external_web_visible": True,
                "stationparameter_name": "TWater",
                "ts_shortname": "Cmd_L",
                "unit_symbol": "°C",
                "ts_path": "vhm264/V416/TWater/Cmd_L",
                "ts_first_timestamp": t0,
                "ts_last_timestamp": t1,
            },
        ]
    )
    return discharge, level, temperature


def _synthetic_provenance():
    from rivretrieve._internal.providers.is_imo.origins import build_acquisition_provenance

    cfg_body = f'{{"projections":[{{{CRS_TEXT}}}],"terms":"{LICENSE_TEXT} {CITATION_TEXT}"}}'.encode()
    cfg_sha = hashlib.sha256(cfg_body).hexdigest()
    rec_cfg = RecordingReference(
        recording_id="is-imo-config",
        repository_path="maintenance/catalogue/is_imo/official/access_web/is-imo-config.body",
        source_url="https://vedurstofa.wiskiweb.kisters.cloud/config/config.json",
        retrieved_at="2026-12-19T11:24:15+00:00",
        media_type="application/json",
        sha256=cfg_sha,
    )
    dummy_sha = hashlib.sha256(b"dummy").hexdigest()
    rec_q = RecordingReference(
        recording_id="is-imo-filter-discharge",
        repository_path="maintenance/catalogue/is_imo/official/access_web/is-imo-filter-discharge.body",
        source_url="https://vedurstofa.wiskiweb.kisters.cloud/internet/filters/surface_water_discharge.parquet",
        retrieved_at="2026-12-19T11:24:17+00:00",
        media_type="application/octet-stream",
        sha256=dummy_sha,
    )
    rec_w = RecordingReference(
        recording_id="is-imo-filter-level",
        repository_path="maintenance/catalogue/is_imo/official/access_web/is-imo-filter-level.body",
        source_url="https://vedurstofa.wiskiweb.kisters.cloud/internet/filters/surface_water_level.parquet",
        retrieved_at="2026-12-19T11:24:19+00:00",
        media_type="application/octet-stream",
        sha256=dummy_sha,
    )
    rec_t = RecordingReference(
        recording_id="is-imo-filter-temperature",
        repository_path="maintenance/catalogue/is_imo/official/access_web/is-imo-filter-temperature.body",
        source_url="https://vedurstofa.wiskiweb.kisters.cloud/internet/filters/surface_water_temperature.parquet",
        retrieved_at="2026-12-19T11:24:20+00:00",
        media_type="application/octet-stream",
        sha256=dummy_sha,
    )
    rec_qual = RecordingReference(
        recording_id="is-imo-qualities",
        repository_path="maintenance/catalogue/is_imo/official/access_web/is-imo-qualities.body",
        source_url="https://vedurstofa.wiskiweb.kisters.cloud/internet/metadata/w7/qualities.parquet",
        retrieved_at="2026-12-19T11:24:21+00:00",
        media_type="application/octet-stream",
        sha256=dummy_sha,
    )
    rec_sem = RecordingReference(
        recording_id="is-imo-zattrs-q-station-v10",
        repository_path="maintenance/catalogue/is_imo/official/series_web/is-imo-zattrs-q-station-v10.body",
        source_url="https://vedurstofa.wiskiweb.kisters.cloud/internet/timeseries/vhm10/V10/Q_U/Cmd_U_FULL_STATION/.zattrs",
        retrieved_at="2026-12-19T16:24:49+00:00",
        media_type="application/octet-stream",
        sha256=dummy_sha,
    )
    acquisitions = (
        AcquisitionRecord(
            acquisition_id="is-imo-config-2026-12-19",
            method="http_request",
            instant_type="retrieval",
            description="Synthetic config.json capture for unit test.",
            requested_from=(rec_cfg.source_url,),
            retrieved_at_start=rec_cfg.retrieved_at,
            recording_ids=(rec_cfg.recording_id,),
        ),
        AcquisitionRecord(
            acquisition_id="is-imo-filter-catalogues-2026-12-19",
            method="http_campaign",
            instant_type="retrieval_interval",
            description="Synthetic surface-water filter Parquet captures.",
            requested_from=(rec_q.source_url, rec_w.source_url, rec_t.source_url),
            retrieved_at_start=rec_q.retrieved_at,
            retrieved_at_end=rec_t.retrieved_at,
            recording_ids=(rec_q.recording_id, rec_w.recording_id, rec_t.recording_id),
        ),
        AcquisitionRecord(
            acquisition_id="is-imo-qualities-2026-12-19",
            method="http_request",
            instant_type="retrieval",
            description="Synthetic qualities.parquet capture.",
            requested_from=(rec_qual.source_url,),
            retrieved_at_start=rec_qual.retrieved_at,
            recording_ids=(rec_qual.recording_id,),
        ),
        AcquisitionRecord(
            acquisition_id="is-imo-series-semantics-2026-12-19",
            method="http_request",
            instant_type="retrieval",
            description="Synthetic Step 3 Zarr .zattrs witness.",
            requested_from=(rec_sem.source_url,),
            retrieved_at_start=rec_sem.retrieved_at,
            recording_ids=(rec_sem.recording_id,),
        ),
    )
    statements = (
        SourceStatement(
            kind="license",
            exact_text=LICENSE_TEXT,
            recording_id=rec_cfg.recording_id,
            fact="source.provider.license",
            verification_status="verified_public_recording",
        ),
        SourceStatement(
            kind="citation",
            exact_text=CITATION_TEXT,
            recording_id=rec_cfg.recording_id,
            fact="source.provider.citation",
            verification_status="verified_public_recording",
        ),
        SourceStatement(
            kind="terms",
            exact_text="Act No. 45/2018",
            recording_id=rec_cfg.recording_id,
            fact="source.provider.terms",
            verification_status="verified_public_recording",
        ),
    )
    source_bindings = (
        FactBinding(
            fact_group="surface_water_filters",
            facts=("source.station.filter_catalogues", "source.product.wiski_series"),
            source_id="is_imo",
            acquisition_id="is-imo-filter-catalogues-2026-12-19",
        ),
        FactBinding(
            fact_group="config_crs_and_terms",
            facts=(
                "source.station.epsg4326_crs",
                "source.provider.license",
                "source.provider.citation",
                "source.provider.terms",
            ),
            source_id="is_imo",
            acquisition_id="is-imo-config-2026-12-19",
        ),
        FactBinding(
            fact_group="quality_codes",
            facts=("source.series.quality_codes",),
            source_id="is_imo",
            acquisition_id="is-imo-qualities-2026-12-19",
        ),
        FactBinding(
            fact_group="series_semantics",
            facts=("source.series.fields", "source.series.temporal_semantics"),
            source_id="is_imo",
            acquisition_id="is-imo-series-semantics-2026-12-19",
        ),
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/is_imo/official/native.parquet",
            revision="0" * 40,
            sha256=dummy_sha,
            byte_size=123,
        ),
        (rec_cfg, rec_q, rec_w, rec_t, rec_qual, rec_sem),
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


def test_station_native_table_filters_hidden_and_non_river_and_preserves_verbatim_fields() -> None:
    from rivretrieve._internal.providers.is_imo.generate_catalogue import station_native_table

    q, w, t = _sample_filter_frames()
    native = station_native_table(q, w, t, retrieved_at=RetrievedAt(datetime(2026, 12, 19, 11, 24, 17, tzinfo=UTC)))

    assert native.data["station_no"].to_list() == ["V198", "V486", "V669", "vhm60"]
    assert "V9999" not in native.data["station_no"].to_list()
    assert "V459" not in native.data["station_no"].to_list()
    assert "V416" not in native.data["station_no"].to_list()
    v486 = native.data.filter(pl.col("station_no") == "V486").row(0, named=True)
    assert v486["river"] == "---"
    assert v486["active"] == "0 mælir"
    assert v486["site_name"] == "vhm 486 Víðidalsá, Víðidal; Kolugil"
    assert v486["station_created"] == date(2003, 10, 12)
    assert v486["station_elevation"] == 0.0
    v198 = native.data.filter(pl.col("station_no") == "V198").row(0, named=True)
    assert v198["station_elevation"] == 25.0
    assert v198["station_created"] == date(1976, 8, 26)
    v669 = native.data.filter(pl.col("station_no") == "V669").row(0, named=True)
    assert v669["status_Q_U_FULL_STATION"] == "unavailable"
    assert v669["start_Q_U_FULL_STATION"] is None
    assert v669["status_W_L_SK"] == "available"
    assert v669["status_W_L_SK2"] == "available"
    assert v669["status_TWATER_L"] == "available"
    assert v669["start_W_L_SK"] == date(1976, 8, 26)
    assert v669["end_W_L_SK"] == date(2026, 12, 19)


def test_station_native_table_rejects_cross_file_coordinate_conflict() -> None:
    from rivretrieve._internal.providers.is_imo.generate_catalogue import station_native_table

    q, w, t = _sample_filter_frames()
    bad_t = t.with_columns(
        pl.when(pl.col("station_no") == "V669")
        .then(pl.lit(64.0))
        .otherwise(pl.col("station_latitude"))
        .alias("station_latitude")
    )
    with pytest.raises(FatalContractError, match="inconsistent"):
        station_native_table(q, w, bad_t, retrieved_at=RetrievedAt(datetime(2026, 12, 19, 11, 24, 17, tzinfo=UTC)))


def test_build_catalogue_and_metadata_projection() -> None:
    from rivretrieve._internal.providers.is_imo.generate_catalogue import (
        PRODUCT_SPECS,
        build_catalogue,
        station_native_table,
    )
    from rivretrieve._internal.providers.is_imo.origins import (
        STATION_CATALOGUE_ORIGINS,
        STATION_METADATA_FIELDS,
    )

    q, w, t = _sample_filter_frames()
    native = station_native_table(q, w, t, retrieved_at=RetrievedAt(datetime(2026, 12, 19, 11, 24, 17, tzinfo=UTC)))
    provenance = _synthetic_provenance()

    cat = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 19),
        provenance=provenance,
    )
    assert len(PRODUCT_SPECS) == 11
    assert cat.products.height == 11
    assert cat.stations["station_id"].to_list() == ["V198", "V486", "V669", "vhm60"]
    assert cat.stations["crs"].unique().to_list() == ["EPSG:4326"]

    # 7 non-null station-product rows across the 4 sample stations (6 available, 1 unavailable)
    assert cat.station_products.height == 7
    assert cat.station_products.filter(pl.col("availability") == "available").height == 6
    unavail = cat.station_products.filter(pl.col("availability") == "unavailable")
    assert unavail.height == 1
    assert unavail.row(0, named=True)["station_id"] == "V669"
    assert unavail.row(0, named=True)["product_id"] == "Q_U_FULL_STATION"
    assert unavail.row(0, named=True)["published_record_start_date"] is None
    assert unavail.row(0, named=True)["availability_reason"]

    # Provider info terms parity
    assert cat.provider_info["license"] == LICENSE_TEXT
    assert cat.provider_info["citation"] == CITATION_TEXT
    assert cat.provider_info["bulk_observations"] == "none"

    meta, field_catalog = build_station_metadata_v4(
        "is_imo",
        native,
        cat.stations,
        Field(NativeColumn("station_no")),
        STATION_METADATA_FIELDS,
    )
    assert meta.height == 4
    assert meta.columns == [
        "provider_id",
        "station_id",
        "station_name",
        "water_body_name",
        "drainage_area_km2",
        "elevation_m",
        "elevation_datum",
        "site_no",
        "site_name",
        "owner",
        "station_type",
        "active",
        "station_created",
        "station_elevation",
    ]
    assert [entry["core_column"] for entry in field_catalog] == [
        "station_name",
        "water_body_name",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ]
    assert [entry["source_field"] for entry in field_catalog] == [
        "station_name",
        "river",
        "site_no",
        "site_name",
        "owner",
        "station_type",
        "active",
        "station_created",
        "station_elevation",
    ]
    assert meta["station_name"].null_count() == 0
    assert meta["water_body_name"].drop_nulls().len() == 2
    assert meta["water_body_name"].null_count() == 2
    assert meta.filter(pl.col("station_id") == "V486").row(0, named=True)["water_body_name"] == "---"
    assert meta["drainage_area_km2"].null_count() == 4
    assert meta["elevation_m"].null_count() == 4
    assert meta["elevation_datum"].null_count() == 4
    assert meta["station_elevation"].drop_nulls().to_list() == [25.0, 0.0]
    assert meta["station_created"].drop_nulls().len() == 3


def test_declaration_registers_lazy_live_stages_with_policy() -> None:
    from rivretrieve._internal.providers.is_imo.declaration import declaration, load_station_codes

    assert isinstance(declaration.observations, LiveStages)
    assert declaration.required_credentials == ()
    assert declaration.optional_credentials == ()
    assert len(declaration.service_policies) == 1
    pol = declaration.service_policies[0]
    assert pol.service_id == "is_imo.wiskiweb"
    assert pol.host_origins == ("https://vedurstofa.wiskiweb.kisters.cloud",)
    assert pol.operations == ("observations", "lookup", "catalogue_capture")
    assert pol.recommendations.minimum_interval_seconds == 0.25
    assert pol.recommendations.max_in_flight == 2

    codes = load_station_codes()
    assert len(codes) == 67
    assert codes["V543"] == "vhm107"
    assert codes["V669"] == "VHM669"
    assert codes["V414"] == "vhm414"


def test_packaged_catalogue_discovery_and_metadata_contracts() -> None:
    import rivretrieve as rr
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.providers.is_imo.declaration import declaration

    providers = rr.providers()
    assert "is_imo" in providers["provider_id"].to_list()
    provider_row = providers.filter(pl.col("provider_id") == "is_imo").row(0, named=True)
    assert provider_row["required_credentials"] == []
    assert provider_row["optional_credentials"] == []

    descriptor = rr.describe("is_imo")
    assert descriptor["license"] == LICENSE_TEXT
    assert descriptor["citation"] == CITATION_TEXT

    # Default find returns available rows only (187 across 67 stations, 11 products)
    selection = rr.find(provider="is_imo")
    available = rr.as_frame(selection)
    assert available.height == 187
    assert available["station_id"].n_unique() == 67
    assert available["product_id"].n_unique() == 11

    # Packaged catalogue artifact contains 198 total rows (187 available + 11 unavailable)
    artifact = load_packaged_catalogue_artifact(declaration.catalogue, on_issue="raise")
    assert artifact.stations.height == 67
    assert artifact.products.height == 11
    assert artifact.station_products.height == 198
    assert artifact.station_products.filter(pl.col("availability") == "available").height == 187
    assert artifact.station_products.filter(pl.col("availability") == "unavailable").height == 11

    # Verified station-identity and scope invariants
    station_ids = set(artifact.stations["station_id"].to_list())
    assert len(station_ids) == 67
    assert "V459" not in station_ids  # Kleifarvatn lake excluded
    assert "V416" not in station_ids  # Jökulsárlón glacial lagoon excluded
    assert {"vhm19", "vhm60", "vhm150", "vhm162", "vhm218", "vhm235"} <= station_ids
    assert {"V321", "V68"} <= station_ids  # Active '0 mælir' benchmark gauges retained
    assert artifact.stations["crs"].unique().to_list() == ["EPSG:4326"]

    summary = rr.metadata(selection)
    assert summary.height == 67
    assert summary["station_name"].null_count() == 0
    assert summary["water_body_name"].drop_nulls().len() == 55
    assert summary["water_body_name"].null_count() == 12
    assert summary["drainage_area_km2"].null_count() == 67
    assert summary["elevation_m"].null_count() == 67
    assert summary["elevation_datum"].null_count() == 67
    assert summary["crs"].unique().to_list() == ["EPSG:4326"]
    for placeholder_station in ("V486", "V574", "V633"):
        row = summary.filter(pl.col("station_id") == placeholder_station)
        assert row.height == 1
        assert row.row(0, named=True)["water_body_name"] == "---"

    extra_meta = rr.metadata(selection, extra=True)
    assert extra_meta.height == 67
    for extra_col in (
        "site_no",
        "site_name",
        "owner",
        "station_type",
        "active",
        "station_created",
        "station_elevation",
    ):
        assert extra_col in extra_meta.columns
    assert extra_meta["site_no"].null_count() == 0
    assert extra_meta["site_name"].null_count() == 0
    assert extra_meta["owner"].drop_nulls().len() == 59
    assert extra_meta["station_type"].drop_nulls().len() == 61
    assert extra_meta["active"].null_count() == 0
    assert extra_meta["station_created"].drop_nulls().len() == 58
    assert extra_meta["station_elevation"].drop_nulls().len() == 57
    assert extra_meta.filter(pl.col("station_elevation") == 0.0).height == 8

    fields_df = rr.metadata_fields("is_imo")
    assert fields_df["core_column"].to_list() == [
        "station_name",
        "water_body_name",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ]
    assert fields_df["source_field"].to_list() == [
        "station_name",
        "river",
        "site_no",
        "site_name",
        "owner",
        "station_type",
        "active",
        "station_created",
        "station_elevation",
    ]

    # Policy and provenance public APIs work cleanly offline
    policy = rr.policy("is_imo")
    assert len(policy.services) == 1
    assert policy.services[0].service_id == "is_imo.wiskiweb"
    prov = rr.provenance("is_imo")
    assert prov.header.provider_id == "is_imo"
    assert prov.acquisitions.height == 4
    assert prov.facts.height > 0

    # Step 3 physical facts, UTC time_zone, unit preservation, and variant selection offline
    assert available["time_zone"].unique().to_list() == ["+00:00"]
    assert available["admission"].unique().to_list() == ["supported"]
    for unset_col in (
        "frequency_state",
        "statistic_state",
        "temporal_support_state",
        "day_definition_state",
        "timestamp_anchor_state",
        "vertical_reference_state",
        "vertical_datum_state",
    ):
        assert available[unset_col].unique().to_list() == ["not_established"]

    compiled_stage = rr.as_frame(rr.find(provider="is_imo", quantity="stage", variant="compiled"))
    assert compiled_stage.height == 52
    assert compiled_stage["source_unit"].unique().to_list() == ["m"]
    assert compiled_stage["unit"].unique().to_list() == ["m"]

    v102_stage = rr.find(provider="is_imo", station="V102", quantity="stage")
    v102_df = rr.as_frame(v102_stage)
    assert set(v102_df["variant"].to_list()) == {"compiled", "sensor_sk", "sensor_lb_s"}
    v102_sk = rr.as_frame(rr.pick(v102_stage, variant="sensor_sk"))
    assert v102_sk.height == 1
    assert v102_sk.row(0, named=True)["source_unit"] == "cm"
    assert v102_sk.row(0, named=True)["unit"] == "m"

    v414_stage = rr.as_frame(rr.find(provider="is_imo", station="V414", quantity="stage"))
    assert set(v414_stage["variant"].to_list()) == {"sensor_lb_s1", "sensor_lb_s2", "sensor_sk"}

    site_q = rr.as_frame(rr.find(provider="is_imo", quantity="discharge", variant="site"))
    assert site_q.height == 6
    assert set(site_q["station_id"].to_list()) == {"vhm19", "vhm60", "vhm150", "vhm162", "vhm218", "vhm235"}

    station_q = rr.as_frame(rr.find(provider="is_imo", quantity="discharge", variant="station"))
    assert station_q.height == 36

    temp = rr.as_frame(rr.find(provider="is_imo", quantity="temperature"))
    assert temp.height == 40
    assert temp["variant"].null_count() == 40
    assert temp["source_unit"].unique().to_list() == ["°C"]
    assert temp["unit"].unique().to_list() == ["degC"]
