"""Focused tests for Germany (Rhineland-Palatinate) LfU RLP (``de_rlp``) Step 2 station catalogue."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.issues import FatalContractError


def _sample_messstellen() -> list[dict[str, object]]:
    return [
        {
            "id": 2718040300,
            "messstelleNr": "2718040300",
            "messstelle": "Altenahr",
            "gewaesser": "Ahr",
            "pnp": "165,451(DHHN2016)",
            "rechtswert": 356648.0,
            "hochwert": 5597926.0,
        },
        {
            "id": 2540080400,
            "messstelleNr": "2540080400",
            "messstelle": "Grolsheim",
            "gewaesser": "Nahe",
            "pnp": "84,609(DHHN92)",
            "rechtswert": 422645.0,
            "hochwert": 5530574.0,
        },
        {
            "id": 2377050700,
            "messstelleNr": "2377050700",
            "messstelle": "Siebeldingen",
            "gewaesser": "Queich",
            "pnp": "153,06(-)",
            "rechtswert": 430502.0,
            "hochwert": 5451695.0,
        },
        {
            "id": 2544070800,
            "messstelleNr": "2544070800",
            "messstelle": "Mengerschied B2",
            "gewaesser": "Lametbach",
            "pnp": None,
            "rechtswert": 392798.1,
            "hochwert": 5529948.9,
        },
        {
            "id": 2698070000,
            "messstelleNr": "2698070000",
            "messstelle": "Burgen 2",
            "gewaesser": "Baybach",
            "pnp": "88977(DHHN2016)",
            "rechtswert": 385676.2,
            "hochwert": 5562579.5,
        },
    ]


def test_parse_pnp_preserves_datums_maps_dash_to_none_and_keeps_outlier_verbatim() -> None:
    from rivretrieve._internal.providers.de_rlp.generate_catalogue import parse_pnp

    assert parse_pnp("165,451(DHHN2016)") == (165.451, "DHHN2016")
    assert parse_pnp("84,609(DHHN92)") == (84.609, "DHHN92")
    assert parse_pnp("153,06(-)") == (153.06, None)
    assert parse_pnp("88977(DHHN2016)") == (88977.0, "DHHN2016")
    assert parse_pnp(None) == (None, None)

    with pytest.raises(FatalContractError):
        parse_pnp("invalid-pnp")


def test_station_native_table_and_build_catalogue_project_all_stations_products_and_metadata(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues.station_metadata import (
        build_station_metadata_v4,
        validate_station_metadata_fields,
    )
    from rivretrieve._internal.providers.de_rlp.generate_catalogue import build_catalogue, station_native_table
    from rivretrieve._internal.providers.de_rlp.origins import (
        STATION_CATALOGUE_ORIGINS,
        STATION_METADATA_FIELDS,
        build_acquisition_provenance,
    )

    retrieved_at = RetrievedAt(datetime(2026, 12, 18, 13, 9, 30, tzinfo=UTC))
    native = station_native_table(
        _sample_messstellen(),
        ptm_q_ids=frozenset({"2718040300", "2698070000"}),
        ptm_w_ids=frozenset({"2718040300", "2377050700", "2698070000"}),
        p15_q_ids=frozenset({"2718040300", "2544070800"}),
        p15_w_ids=frozenset({"2718040300", "2377050700", "2544070800", "2698070000"}),
        retrieved_at=retrieved_at,
    )

    assert native.data.height == 5
    burgen = native.data.filter(pl.col("station_id") == "2698070000").row(0, named=True)
    assert burgen["pnp"] == "88977(DHHN2016)"
    assert burgen["pnp_value_m"] == 88977.0
    assert burgen["pnp_datum"] == "DHHN2016"

    siebeldingen = native.data.filter(pl.col("station_id") == "2377050700").row(0, named=True)
    assert siebeldingen["pnp_value_m"] == 153.06
    assert siebeldingen["pnp_datum"] is None

    rec = RecordingReference(
        recording_id="de-rlp-lizenz-page",
        repository_path="maintenance/catalogue/de_rlp/official/access_web/de-rlp-lizenz-page.body",
        source_url="https://wasserportal.rlp-umwelt.de/service/lizenz-und-quellenangaben",
        retrieved_at=retrieved_at.value,
        media_type="text/html; charset=utf-8",
        sha256="a" * 64,
    )
    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/de_rlp/official/native.parquet",
            revision="0" * 40,
            sha256="b" * 64,
            byte_size=1234,
        ),
        (rec,),
        acquisitions=(
            AcquisitionRecord(
                acquisition_id="de-rlp-messstellen-2026-12-18",
                method="http_request",
                instant_type="retrieval",
                description="Wasserportal licence and REST v01 station registry",
                requested_from=("https://wasserportal.rlp-umwelt.de/service/lizenz-und-quellenangaben",),
                retrieved_at_start=retrieved_at.value,
                recording_ids=("de-rlp-lizenz-page",),
            ),
        ),
        source_bindings=(
            FactBinding(
                fact_group="de-rlp-messstellen-2026-12-18",
                facts=(
                    "source.station.messstellen_registry",
                    "source.station.utm32_coordinates",
                    "source.station.pegelnullpunkt",
                    "source.product.rest_v01_routes",
                    "source.product.series_meaning_witnesses",
                    "source.station_product.ptm_q_membership",
                    "source.station_product.ptm_w_membership",
                    "source.station_product.p15_q_membership",
                    "source.station_product.p15_w_membership",
                    "source.provider.license",
                    "source.provider.terms",
                ),
                source_id="de_rlp",
                acquisition_id="de-rlp-messstellen-2026-12-18",
            ),
        ),
        statements=(
            SourceStatement(
                kind="license",
                exact_text="CC BY 4.0",
                recording_id="de-rlp-lizenz-page",
                fact="source.provider.license",
            ),
            SourceStatement(
                kind="terms",
                exact_text=(
                    "Landesamt für Umwelt RLP. Lizenz: CC BY 4.0. "
                    "Abgerufen am [Datum des Abrufs]. Datenstand: [Letzte Änderung]. "
                    "Link zu den Daten: [URL/GetCapabilities]. Daten verändert: [Art der Veränderung]."
                ),
                recording_id="de-rlp-lizenz-page",
                fact="source.provider.terms",
            ),
        ),
    )

    catalogue = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 18),
        provenance=provenance,
    )

    assert catalogue.stations.height == 5
    assert catalogue.stations["crs"].unique().to_list() == ["EPSG:4326"]
    assert all(6.0 <= lon <= 8.6 for lon in catalogue.stations["longitude"].to_list())
    assert all(48.8 <= lat <= 51.0 for lat in catalogue.stations["latitude"].to_list())

    assert catalogue.products["product_id"].to_list() == ["P15_Q", "P15_W", "PTM_Q", "PTM_W"]
    assert catalogue.station_products.height == 20
    # Grolsheim (2540080400) has 0 products -> unknown across all 4
    grolsheim_sp = catalogue.station_products.filter(pl.col("station_id") == "2540080400")
    assert grolsheim_sp["availability"].to_list() == ["unknown"] * 4
    assert catalogue.station_products["published_record_start_date"].null_count() == 20
    assert catalogue.station_products["published_record_end_date"].null_count() == 20

    assert catalogue.provider_info["license"] == "CC BY 4.0"
    assert catalogue.provider_info["citation"] is None

    from rivretrieve._internal.catalogue_origins import Field, NativeColumn

    station_origin = STATION_CATALOGUE_ORIGINS["station_id"]
    assert isinstance(station_origin, Field)
    assert station_origin == Field(NativeColumn("station_id"))
    metadata, field_catalog = build_station_metadata_v4(
        "de_rlp",
        native,
        catalogue.stations,
        station_origin,
        STATION_METADATA_FIELDS,
    )
    validate_station_metadata_fields("de_rlp", metadata, field_catalog, STATION_METADATA_FIELDS)
    assert [entry["column"] for entry in field_catalog if entry["in_extra"]] == ["pnp"]
    assert {entry["source_field"] for entry in field_catalog} == {
        "messstelle",
        "gewaesser",
        "pnp_value_m",
        "pnp_datum",
        "pnp",
    }

    burgen_meta = metadata.filter(pl.col("station_id") == "2698070000").row(0, named=True)
    assert burgen_meta["station_name"] == "Burgen 2"
    assert burgen_meta["water_body_name"] == "Baybach"
    assert burgen_meta["drainage_area_km2"] is None
    assert burgen_meta["elevation_m"] == 88977.0
    assert burgen_meta["elevation_datum"] == "DHHN2016"
    assert burgen_meta["pnp"] == "88977(DHHN2016)"

    sieb_meta = metadata.filter(pl.col("station_id") == "2377050700").row(0, named=True)
    assert sieb_meta["elevation_m"] == 153.06
    assert sieb_meta["elevation_datum"] is None
    assert sieb_meta["pnp"] == "153,06(-)"

    meng_meta = metadata.filter(pl.col("station_id") == "2544070800").row(0, named=True)
    assert meng_meta["elevation_m"] is None
    assert meng_meta["elevation_datum"] is None
    assert meng_meta["pnp"] is None


def test_station_native_table_rejects_duplicate_ids_and_out_of_bounds_coordinates() -> None:
    from rivretrieve._internal.providers.de_rlp.generate_catalogue import station_native_table

    retrieved_at = RetrievedAt(datetime(2026, 12, 18, 13, 9, 30, tzinfo=UTC))
    dup = _sample_messstellen()[:1] * 2
    with pytest.raises(FatalContractError):
        station_native_table(
            dup,
            ptm_q_ids=frozenset(),
            ptm_w_ids=frozenset(),
            p15_q_ids=frozenset(),
            p15_w_ids=frozenset(),
            retrieved_at=retrieved_at,
        )

    bad_coord = [dict(_sample_messstellen()[0], rechtswert=100.0, hochwert=100.0)]
    with pytest.raises(FatalContractError):
        station_native_table(
            bad_coord,
            ptm_q_ids=frozenset(),
            ptm_w_ids=frozenset(),
            p15_q_ids=frozenset(),
            p15_w_ids=frozenset(),
            retrieved_at=retrieved_at,
        )

    mismatch = [dict(_sample_messstellen()[0], messstelleNr="9999999999")]
    with pytest.raises(FatalContractError):
        station_native_table(
            mismatch,
            ptm_q_ids=frozenset(),
            ptm_w_ids=frozenset(),
            p15_q_ids=frozenset(),
            p15_w_ids=frozenset(),
            retrieved_at=retrieved_at,
        )


def test_origins_forbid_citation_statement_kind() -> None:
    from rivretrieve._internal.providers.de_rlp.origins import build_acquisition_provenance

    retrieved_at = datetime(2026, 12, 18, 10, 28, 55, tzinfo=UTC)
    rec = RecordingReference(
        recording_id="de-rlp-lizenz-page",
        repository_path="maintenance/catalogue/de_rlp/official/access_web/de-rlp-lizenz-page.body",
        source_url="https://wasserportal.rlp-umwelt.de/service/lizenz-und-quellenangaben",
        retrieved_at=retrieved_at,
        media_type="text/html; charset=utf-8",
        sha256="a" * 64,
    )
    with pytest.raises(ValueError, match="citation"):
        build_acquisition_provenance(
            NativeTableIdentity(
                location_kind="retained",
                repository_path="maintenance/catalogue/de_rlp/official/native.parquet",
                revision="0" * 40,
                sha256="b" * 64,
                byte_size=1234,
            ),
            (rec,),
            acquisitions=(
                AcquisitionRecord(
                    acquisition_id="de-rlp-messstellen-2026-12-18",
                    method="http_request",
                    instant_type="retrieval",
                    description="Test acquisition",
                    requested_from=(rec.source_url,),
                    retrieved_at_start=retrieved_at,
                    recording_ids=(rec.recording_id,),
                ),
            ),
            source_bindings=(
                FactBinding(
                    fact_group="all_facts",
                    source_id="de_rlp",
                    acquisition_id="de-rlp-messstellen-2026-12-18",
                    facts=(
                        "source.station.messstellen_registry",
                        "source.station.utm32_coordinates",
                        "source.station.pegelnullpunkt",
                        "source.product.rest_v01_routes",
                        "source.product.series_meaning_witnesses",
                        "source.station_product.ptm_q_membership",
                        "source.station_product.ptm_w_membership",
                        "source.station_product.p15_q_membership",
                        "source.station_product.p15_w_membership",
                        "source.provider.license",
                        "source.provider.terms",
                    ),
                ),
            ),
            statements=(
                SourceStatement(
                    kind="license",
                    exact_text="CC BY 4.0",
                    recording_id=rec.recording_id,
                    fact="source.provider.license",
                ),
                SourceStatement(
                    kind="terms",
                    exact_text="Landesamt für Umwelt RLP. Lizenz: CC BY 4.0.",
                    recording_id=rec.recording_id,
                    fact="source.provider.terms",
                ),
                SourceStatement(
                    kind="citation",
                    exact_text="Fabricated citation",
                    recording_id=rec.recording_id,
                    fact="source.provider.terms",
                ),
            ),
        )


def test_packaged_de_rlp_catalogue_discovery_metadata_and_policy() -> None:
    import rivretrieve as rr
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.providers.de_rlp.origins import STATION_METADATA_NOTICE

    providers = rr.providers().filter(pl.col("provider_id") == "de_rlp")
    assert providers.height == 1
    assert providers.row(0, named=True) == {
        "provider_id": "de_rlp",
        "required_credentials": [],
        "optional_credentials": [],
        "access": "open",
    }

    catalogue_dir = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/de_rlp/catalogue"
    artifact = load_packaged_catalogue_artifact(catalogue_dir, on_issue="raise")
    assert artifact.provider_info["license"] == "CC BY 4.0"
    assert artifact.provider_info["citation"] is None
    assert artifact.provider_info["catalogue_version"] == "2026-12-18"
    assert artifact.provider_info["bulk_observations"] == "none"

    sp = artifact.station_products
    assert sp["station_id"].n_unique() == 138
    assert sp.height == 552

    counts_by_product = {
        row["product_id"]: row["len"]
        for row in sp.filter(pl.col("availability") == "available").group_by("product_id").len().iter_rows(named=True)
    }
    assert counts_by_product == {
        "PTM_Q": 123,
        "PTM_W": 126,
        "P15_Q": 123,
        "P15_W": 129,
    }
    assert sp.filter(pl.col("availability") == "available").height == 501
    assert sp.filter(pl.col("availability") == "unknown").height == 51
    assert sp.filter(pl.col("availability") == "unavailable").height == 0

    # Two stations absent from P15/Q?start=P14D recovered via full rolling span
    for recovered_id in ("2544040100", "2718090200"):
        row = sp.filter((pl.col("station_id") == recovered_id) & (pl.col("product_id") == "P15_Q"))
        assert row["availability"].to_list() == ["available"]

    # Nine zero-product stations carry "unknown" across all four products
    zero_product_expected = {
        "2391020900",
        "2392060000",
        "2393030800",
        "2540080400",
        "2546060200",
        "2589090700",
        "2679060200",
        "2683080900",
        "2718010800",
    }
    available_stations = set(sp.filter(pl.col("availability") == "available")["station_id"].to_list())
    assert len(available_stations) == 129
    assert set(sp["station_id"].unique().to_list()) - available_stations == zero_product_expected

    # Public offline discovery under Step 3 admits all 552 (station, product) series
    # Public offline discovery exposes all 552 admitted series.
    selection = rr.find(provider="de_rlp")
    assert len(selection.series) == 552
    assert len(selection.known_series) == 552
    discovered = rr.as_frame(selection)
    assert discovered.height == 552
    assert discovered["station_id"].n_unique() == 138
    assert discovered["admission"].unique().to_list() == ["supported"]
    assert discovered["time_zone_state"].unique().to_list() == ["source_silent"]
    assert discovered["day_definition_state"].unique().to_list() == ["source_silent"]
    assert discovered["temporal_support_state"].unique().to_list() == ["source_silent"]
    assert discovered["timestamp_anchor_state"].unique().to_list() == ["source_silent"]

    meta = rr.metadata(selection)
    assert meta.height == 138
    assert meta["station_name"].null_count() == 0
    assert meta["water_body_name"].null_count() == 0
    assert meta["drainage_area_km2"].null_count() == 138
    assert meta.filter(pl.col("elevation_m").is_not_null()).height == 136
    assert meta.filter(pl.col("elevation_m").is_null())["station_id"].sort().to_list() == [
        "2544070800",
        "2679060200",
    ]
    assert meta.filter(pl.col("elevation_datum") == "DHHN2016").height == 128
    assert meta.filter(pl.col("elevation_datum") == "DHHN92").height == 4
    dash_rows = meta.filter(pl.col("elevation_m").is_not_null() & pl.col("elevation_datum").is_null())
    assert dash_rows["station_id"].sort().to_list() == [
        "2377050700",
        "2378050000",
        "2391020900",
        "2683080900",
    ]

    meta_extra = rr.metadata(selection, extra=True)
    assert "pnp" in meta_extra.columns
    assert meta_extra["pnp"].null_count() == 2
    burgen = meta_extra.filter(pl.col("station_id") == "2698070000").row(0, named=True)
    assert burgen["elevation_m"] == 88977.0
    assert burgen["elevation_datum"] == "DHHN2016"
    assert burgen["pnp"] == "88977(DHHN2016)"
    assert "88977(DHHN2016)" in STATION_METADATA_NOTICE

    fields_df = rr.metadata_fields("de_rlp")
    assert set(fields_df["source_field"]) == {"messstelle", "gewaesser", "pnp_value_m", "pnp_datum", "pnp"}
    assert fields_df.filter(pl.col("in_extra"))["column"].to_list() == ["pnp"]
    assert fields_df["reference_url"].null_count() == fields_df.height
    pnp_val_row = fields_df.filter(pl.col("source_field") == "pnp_value_m").row(0, named=True)
    assert pnp_val_row["core_column"] == "elevation_m"
    assert pnp_val_row["source_unit"] == "m"
    assert pnp_val_row["datum_column"] == "pnp_datum"
    assert pnp_val_row["in_extra"] is False

    raw_meta = pl.read_parquet(catalogue_dir / "station_metadata.parquet")
    assert raw_meta.columns == [
        "provider_id",
        "station_id",
        "station_name",
        "water_body_name",
        "drainage_area_km2",
        "elevation_m",
        "elevation_datum",
        "pnp",
    ]
    assert raw_meta["drainage_area_km2"].null_count() == 138
    assert raw_meta.filter(pl.col("elevation_m").is_null())["station_id"].sort().to_list() == [
        "2544070800",
        "2679060200",
    ]

    policy = rr.policy("de_rlp")
    assert len(policy.services) == 1
    svc = policy.services[0]
    assert svc.service_id == "de_rlp.restdienste"
    assert svc.operations == ("observations", "catalogue_capture")
    assert svc.minimum_interval_seconds == 1.0
    assert svc.max_in_flight == 1
