"""Source-independent tests for the Netherlands Rijkswaterstaat (nl_rws) catalogue builder."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    ArchiveMemberReference,
    CatalogueBuildInputs,
    CodeReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputReceipt,
    RetainedInputReference,
    RetainedInputUse,
    SourceStatement,
)
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.native import RetrievedAt, write_native_table
from rivretrieve._internal.catalogues.source_series import materialize_series
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.nl_rws import generate_catalogue
from rivretrieve._internal.providers.nl_rws.origins import (
    COPYRIGHT_URL,
    STATION_CATALOGUE_ORIGINS,
    VERIFIED_LICENSE,
    build_acquisition_provenance,
)
from rivretrieve._internal.providers.nl_rws.series import PRODUCT_DEFINITIONS

RETRIEVED_AT = RetrievedAt(datetime(2026, 11, 25, 13, 45, 25, tzinfo=UTC))
CHECKED_ON = date(2026, 11, 25)


def _meta(
    mid: int,
    *,
    comp: str = "OW",
    g: str,
    e: str,
    h: str = "NVT",
    pt: str = "meting",
    wbw: str = "NVT",
    wbp: str = "other:F216",
    grp: str = "",
) -> dict[str, object]:
    return {
        "AquoMetadata_MessageID": mid,
        "Compartiment": {"Code": comp, "Omschrijving": comp},
        "Grootheid": {"Code": g, "Omschrijving": g},
        "Eenheid": {"Code": e, "Omschrijving": e},
        "Hoedanigheid": {"Code": h, "Omschrijving": h},
        "ProcesType": pt,
        "WaardeBewerkingsMethode": {"Code": wbw, "Omschrijving": wbw},
        "WaardeBepalingsMethode": {"Code": wbp, "Omschrijving": wbp},
        "Groepering": {"Code": grp, "Omschrijving": grp},
    }


def _synthetic_catalogus() -> dict[str, object]:
    return {
        "Succesvol": True,
        "LocatieLijst": [
            {
                "Locatie_MessageID": 1001,
                "Code": "lobith.bovenrijn.tolkamer",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 51.849,
                "Lon": 6.112,
                "Naam": "Lobith",
                "Omschrijving": "Bovenrijn Tolkamer",
            },
            {
                "Locatie_MessageID": 1002,
                "Code": "eijsden.grens",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 50.779,
                "Lon": 5.694,
                "Naam": "Eijsden grens",
                "Omschrijving": "Eijsden grens",
            },
            {
                "Locatie_MessageID": 1003,
                "Code": "kralendijk.plazabeachterminal",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 12.149638,
                "Lon": -68.277813,
                "Naam": "Kralendijk Plazabeach Terminal",
                "Omschrijving": "Bonaire",
            },
            {
                "Locatie_MessageID": 1004,
                "Code": "excluded.only.forecast",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 52.0,
                "Lon": 5.0,
                "Naam": "Excluded Station",
                "Omschrijving": "Forecast and tidal extreme only",
            },
            {
                "Locatie_MessageID": 1005,
                "Code": "stevensweert",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 51.132,
                "Lon": 5.839,
                "Naam": "Stevensweert",
                "Omschrijving": "Maas Stevensweert",
            },
            {
                "Locatie_MessageID": 1006,
                "Code": "nieuwegein.doorslag",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 52.024,
                "Lon": 5.083,
                "Naam": "Nieuwegein Doorslag",
                "Omschrijving": "Merwedekanaal Doorslag",
            },
            {
                "Locatie_MessageID": 1007,
                "Code": "synthetic.wave.hm0",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 52.5,
                "Lon": 4.2,
                "Naam": "Offshore Wave Buoy",
                "Omschrijving": "North Sea wave buoy",
            },
            {
                "Locatie_MessageID": 1008,
                "Code": "synthetic.wave.h13",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 53.0,
                "Lon": 4.3,
                "Naam": "Offshore H13 Buoy",
                "Omschrijving": "North Sea H1/3 buoy",
            },
            {
                "Locatie_MessageID": 1009,
                "Code": "katwijk.10km.uit.de.kust",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 52.25,
                "Lon": 4.25,
                "Naam": "Katwijk 10 km uit de kust",
                "Omschrijving": "Noordzee 10 km uit de kust",
            },
            {
                "Locatie_MessageID": 1010,
                "Code": "haarlem.recreatieplas.test",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 52.38,
                "Lon": 4.66,
                "Naam": "Recreatieplas Mooie Nel",
                "Omschrijving": "Zwemwater",
            },
            {
                "Locatie_MessageID": 1011,
                "Code": "denoever.waddenzee.voorhaven",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 52.936,
                "Lon": 5.041,
                "Naam": "Den Oever Waddenzee voorhaven",
                "Omschrijving": "Afsluitdijk spuisluis",
            },
            {
                "Locatie_MessageID": 1012,
                "Code": "vlissingen",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 51.442,
                "Lon": 3.596,
                "Naam": "Vlissingen",
                "Omschrijving": "Westerschelde",
            },
            {
                "Locatie_MessageID": 1013,
                "Code": "synthetic.m3d.only",
                "Coordinatenstelsel": "ETRS89",
                "Lat": 52.1,
                "Lon": 5.1,
                "Naam": "Daily Volume Only",
                "Omschrijving": "Only unadmitted m3/d product",
            },
        ],
        "AquoMetadataLijst": [
            # Parallel WaardeBepalingsMethode (F216 + F230) for the same physical product Q m3/s NVT
            _meta(1, g="Q", e="m3/s", h="NVT", pt="meting", wbw="NVT", wbp="other:F216"),
            _meta(2, g="Q", e="m3/s", h="NVT", pt="meting", wbw="NVT", wbp="other:F230"),
            _meta(3, g="Q", e="m3/s", h="NVT", pt="meting", wbw="GEM24H", wbp="other:F216"),
            _meta(4, g="Q", e="m3/d", h="NVT", pt="meting", wbw="NVT", wbp="other:F006"),
            _meta(5, g="WATHTE", e="cm", h="NAP", pt="meting", wbw="NVT"),
            _meta(6, g="WATHTE", e="cm", h="NAP", pt="meting", wbw="GEM24H"),
            _meta(7, g="WATHTE", e="cm", h="PLAATSLR", pt="meting", wbw="NVT"),
            _meta(8, g="WATHTE", e="cm", h="MSL", pt="meting", wbw="NVT"),
            _meta(9, g="WATHTE", e="cm", h="TAW", pt="meting", wbw="NVT"),
            _meta(10, g="T", e="oC", h="NVT", pt="meting", wbw="NVT"),
            _meta(11, g="T", e="oC", h="NVT", pt="meting", wbw="GEM24H"),
            # Wave-height metadata: Hm0 and H1/3 exclude a location; GOLFHTE alone does not
            _meta(12, g="Hm0", e="cm", h="NVT", pt="meting", wbw="NVT"),
            _meta(13, g="H1/3", e="cm", h="NVT", pt="meting", wbw="NVT"),
            _meta(14, g="GOLFHTE", e="cm", h="NVT", pt="meting", wbw="NVT"),
            # Out-of-scope entries that must be excluded
            _meta(20, g="Q", e="m3/s", h="NVT", pt="verwachting", wbw="NVT"),
            _meta(21, g="WATHTE", e="cm", h="NAP", pt="astronomisch", wbw="NVT"),
            _meta(22, g="WATHTE", e="cm", h="NAP", pt="meting", wbw="NVT", grp="GETETM2"),
            _meta(23, g="WATHTE", e="cm", h="NAP", pt="meting", wbw="NVT", grp="EXTMWTHTE2"),
            _meta(24, g="Q", e="m3/d", h="NVT", pt="meting", wbw="SOM"),
            _meta(25, g="WATHTE", e="cm", h="NAP", pt="meting", wbw="GEMH"),
            _meta(26, g="T", e="oC", h="NVT", pt="meting", wbw="GEM6H"),
            _meta(27, g="T", e="oC", h="NVT", pt="meting", wbw="GEM"),
            _meta(28, g="WATHTE", e="cm", h="NAP", pt="meting", wbw="other:EXTMND", grp=""),
            _meta(29, comp="LT", g="T", e="oC", h="NVT", pt="meting", wbw="NVT"),
            _meta(30, comp="OW", g="SALNTT", e="DIMSLS", h="NVT", pt="meting", wbw="NVT"),
        ],
        "AquoMetadataLocatieLijst": [
            # Lobith has both F216 and F230 for Q m3/s NVT -> must deduplicate to 1 association
            {"AquoMetaData_MessageID": 1, "Locatie_MessageID": 1001},
            {"AquoMetaData_MessageID": 2, "Locatie_MessageID": 1001},
            {"AquoMetaData_MessageID": 3, "Locatie_MessageID": 1001},
            {"AquoMetaData_MessageID": 4, "Locatie_MessageID": 1001},
            {"AquoMetaData_MessageID": 5, "Locatie_MessageID": 1001},
            {"AquoMetaData_MessageID": 6, "Locatie_MessageID": 1001},
            {"AquoMetaData_MessageID": 10, "Locatie_MessageID": 1001},
            {"AquoMetaData_MessageID": 11, "Locatie_MessageID": 1001},
            # Eijsden has TAW and PLAATSLR
            {"AquoMetaData_MessageID": 7, "Locatie_MessageID": 1002},
            {"AquoMetaData_MessageID": 9, "Locatie_MessageID": 1002},
            # Bonaire has MSL and T -> excluded by Lat < 50.0 (and MSL is unadmitted)
            {"AquoMetaData_MessageID": 8, "Locatie_MessageID": 1003},
            {"AquoMetaData_MessageID": 10, "Locatie_MessageID": 1003},
            # Excluded station only has out-of-scope metadata
            {"AquoMetaData_MessageID": 20, "Locatie_MessageID": 1004},
            {"AquoMetaData_MessageID": 21, "Locatie_MessageID": 1004},
            {"AquoMetaData_MessageID": 22, "Locatie_MessageID": 1004},
            {"AquoMetaData_MessageID": 23, "Locatie_MessageID": 1004},
            {"AquoMetaData_MessageID": 24, "Locatie_MessageID": 1004},
            {"AquoMetaData_MessageID": 25, "Locatie_MessageID": 1004},
            {"AquoMetaData_MessageID": 26, "Locatie_MessageID": 1004},
            {"AquoMetaData_MessageID": 27, "Locatie_MessageID": 1004},
            {"AquoMetaData_MessageID": 28, "Locatie_MessageID": 1004},
            {"AquoMetaData_MessageID": 29, "Locatie_MessageID": 1004},
            {"AquoMetaData_MessageID": 30, "Locatie_MessageID": 1004},
            # Stevensweert has NAP stage and GOLFHTE -> kept (GOLFHTE must not exclude river gauges)
            {"AquoMetaData_MessageID": 5, "Locatie_MessageID": 1005},
            {"AquoMetaData_MessageID": 14, "Locatie_MessageID": 1005},
            # Nieuwegein Doorslag has PLAATSLR stage -> kept
            {"AquoMetaData_MessageID": 7, "Locatie_MessageID": 1006},
            # Wave-height stations -> excluded by Hm0 / H1/3
            {"AquoMetaData_MessageID": 5, "Locatie_MessageID": 1007},
            {"AquoMetaData_MessageID": 12, "Locatie_MessageID": 1007},
            {"AquoMetaData_MessageID": 10, "Locatie_MessageID": 1008},
            {"AquoMetaData_MessageID": 13, "Locatie_MessageID": 1008},
            # Text-pattern exclusions -> excluded despite admitted T/WATHTE products
            {"AquoMetaData_MessageID": 10, "Locatie_MessageID": 1009},
            {"AquoMetaData_MessageID": 10, "Locatie_MessageID": 1010},
            # Explicit exclusion list stations -> excluded despite admitted Q/WATHTE products
            {"AquoMetaData_MessageID": 1, "Locatie_MessageID": 1011},
            {"AquoMetaData_MessageID": 5, "Locatie_MessageID": 1012},
            # Unadmitted m3/d-only station -> excluded by product admission
            {"AquoMetaData_MessageID": 4, "Locatie_MessageID": 1013},
        ],
    }


def _synthetic_provenance(native_bytes: bytes):
    catalogus_rec = RecordingReference(
        recording_id="nl_rws_catalogus_extended",
        repository_path="01b_catalogus_extended.json",
        source_url="https://ddapi20-waterwebservices.rijkswaterstaat.nl/METADATASERVICES/OphalenCatalogus",
        retrieved_at=RETRIEVED_AT.value,
        media_type="application/json",
        sha256="a" * 64,
    )
    terms_rec = RecordingReference(
        recording_id="nl_rws_copyright_html",
        repository_path="copyright.body",
        source_url=COPYRIGHT_URL,
        retrieved_at=RETRIEVED_AT.value,
        media_type="text/html; charset=utf-8",
        sha256="f" * 64,
    )
    acquisitions = (
        AcquisitionRecord(
            acquisition_id="nl_rws_catalogus",
            method="http_request",
            instant_type="retrieval",
            retrieved_at_start=RETRIEVED_AT.value,
            recording_ids=(catalogus_rec.recording_id,),
            description="Extended DDAPI 2.0 OphalenCatalogus snapshot",
            requested_from=(catalogus_rec.source_url,),
        ),
        AcquisitionRecord(
            acquisition_id="nl_rws_terms",
            method="http_request",
            instant_type="retrieval",
            retrieved_at_start=RETRIEVED_AT.value,
            recording_ids=(terms_rec.recording_id,),
            description="Rijkswaterstaat copyright page CC0 notice",
            requested_from=(terms_rec.source_url,),
        ),
    )
    bindings = (
        FactBinding(
            fact_group="nl_rws_catalogus_source",
            source_id="nl_rws",
            acquisition_id="nl_rws_catalogus",
            facts=(
                "source.station.ophalen_catalogus_locations",
                "source.station.etrs89_coordinates",
                "source.product.aquo_metadata_catalogue",
                "source.station_product.aquo_metadata_location_links",
            ),
        ),
        FactBinding(
            fact_group="nl_rws_terms_source",
            source_id="nl_rws",
            acquisition_id="nl_rws_terms",
            facts=("source.provider.license",),
        ),
    )
    statements = (
        SourceStatement(
            kind="license",
            exact_text=VERIFIED_LICENSE,
            recording_id=terms_rec.recording_id,
            fact="source.provider.license",
        ),
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/nl_rws/official/native.parquet",
            revision="b" * 40,
            sha256=hashlib.sha256(native_bytes).hexdigest(),
            byte_size=len(native_bytes),
        ),
        (catalogus_rec, terms_rec),
        acquisitions=acquisitions,
        source_bindings=bindings,
        statements=statements,
    )


def test_station_native_table_filters_scope_deduplicates_methods_and_preserves_native_fields() -> None:
    native, associations = generate_catalogue.station_native_table(_synthetic_catalogus(), retrieved_at=RETRIEVED_AT)
    # 4 river-related stations kept; Caribbean, wave (Hm0/H1/3), text-pattern, explicit-excluded,
    # unadmitted-product-only, and forecast-only stations dropped (while GOLFHTE river gauge is kept).
    assert native.data["Code"].to_list() == [
        "eijsden.grens",
        "lobith.bovenrijn.tolkamer",
        "nieuwegein.doorslag",
        "stevensweert",
    ]
    # Omschrijving and Locatie_MessageID preserved in NativeTable
    lobith = native.data.filter(pl.col("Code") == "lobith.bovenrijn.tolkamer").to_dicts()[0]
    assert lobith["Locatie_MessageID"] == 1001
    assert lobith["Naam"] == "Lobith"
    assert lobith["Omschrijving"] == "Bovenrijn Tolkamer"
    assert lobith["Coordinatenstelsel"] == "ETRS89"

    # Parallel F216 + F230 collapsed into one (Code, product_id) association; m3/d dropped
    lobith_products = sorted(associations.filter(pl.col("Code") == "lobith.bovenrijn.tolkamer")["product_id"].to_list())
    assert lobith_products == [
        "discharge_m3s_gem24h",
        "discharge_m3s_nvt",
        "stage_nap_gem24h",
        "stage_nap_nvt",
        "water_temperature_gem24h",
        "water_temperature_nvt",
    ]
    assert len(associations.filter(pl.col("Code") == "lobith.bovenrijn.tolkamer")) == 6
    assert set(associations["Code"].to_list()) == set(native.data["Code"].to_list())


def test_explicit_exclusion_sets_are_disjoint_and_match_union() -> None:
    groups = (
        generate_catalogue.EXCLUDED_OFFSHORE_AND_COASTAL_STATIONS,
        generate_catalogue.EXCLUDED_WADDEN_AND_EMS_DOLLARD_STATIONS,
        generate_catalogue.EXCLUDED_ZEELAND_AND_DELTA_BASIN_STATIONS,
        generate_catalogue.EXCLUDED_IJSSELMEER_AND_RANDMEREN_STATIONS,
        generate_catalogue.EXCLUDED_INLAND_LAKE_AND_RECREATION_STATIONS,
    )
    assert sum(len(group) for group in groups) == len(generate_catalogue.EXCLUDED_STATIONS)
    assert set().union(*groups) == generate_catalogue.EXCLUDED_STATIONS


def test_build_products_has_exact_eight_admitted_products_and_canonical_units() -> None:
    products = generate_catalogue.build_products()
    assert len(products) == 8
    assert len(PRODUCT_DEFINITIONS) == 8
    by_id = {row["product_id"]: row for row in products.iter_rows(named=True)}

    assert "discharge_m3d_nvt" not in by_id
    assert "stage_msl_nvt" not in by_id
    assert by_id["discharge_m3s_nvt"]["unit"] == "m3/s"
    assert by_id["discharge_m3s_nvt"]["frequency"] == "unknown"
    assert by_id["discharge_m3s_nvt"]["statistic"] == "unknown"

    assert by_id["discharge_m3s_gem24h"]["unit"] == "m3/s"
    assert by_id["discharge_m3s_gem24h"]["frequency"] == "P1D"
    assert by_id["discharge_m3s_gem24h"]["statistic"] == "mean"
    assert by_id["discharge_m3s_gem24h"]["period_anchor"] == "unknown"

    assert by_id["stage_nap_nvt"]["unit"] == "m"
    assert by_id["stage_nap_gem24h"]["frequency"] == "P1D"
    assert by_id["stage_nap_gem24h"]["statistic"] == "mean"
    assert {"stage_nap_nvt", "stage_plaatslr_nvt", "stage_taw_nvt"} <= set(by_id)

    assert by_id["water_temperature_nvt"]["observed_property"] == "water_temperature"
    assert by_id["water_temperature_nvt"]["unit"] == "degC"
    assert by_id["water_temperature_gem24h"]["frequency"] == "P1D"
    assert by_id["water_temperature_gem24h"]["statistic"] == "mean"


def test_write_and_load_packaged_catalogue_round_trip(tmp_path: Path) -> None:
    native, associations = generate_catalogue.station_native_table(_synthetic_catalogus(), retrieved_at=RETRIEVED_AT)
    native_path = tmp_path / "native.parquet"
    write_native_table(native, native_path)
    native_bytes = native_path.read_bytes()
    provenance = _synthetic_provenance(native_bytes)

    catalogue = generate_catalogue.build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        associations=associations,
        checked_on=CHECKED_ON,
        provenance=provenance,
    )
    assert catalogue.stations["crs"].to_list() == ["EPSG:4258"] * 4
    assert catalogue.station_products["published_record_start_date"].null_count() == len(catalogue.station_products)
    assert catalogue.station_products["published_record_end_date"].null_count() == len(catalogue.station_products)

    prefix = "src/rivretrieve/_internal/providers/nl_rws/"
    code_id = {"repository": "https://github.com/RivRetrieve/RivRetrieve", "revision": "c" * 40}
    archive_id = {
        "archive_repository": "https://github.com/RivRetrieve/verification-evidence",
        "archive_revision": "d" * 40,
        "collection_id": "nl_rws-access-2026-11-25-v1",
        "manifest_sha256": "e" * 64,
    }
    build_inputs = CatalogueBuildInputs(
        build=CodeReference(**code_id, repository_path=prefix + "catalogue_build.py", symbol="CATALOGUE_PLUGIN"),
        declarations=(
            CodeReference(**code_id, repository_path=prefix + "generate_catalogue.py", symbol="build_catalogue"),
            CodeReference(**code_id, repository_path=prefix + "origins.py", symbol="build_acquisition_provenance"),
            CodeReference(**code_id, repository_path=prefix + "origins.py", symbol="STATION_METADATA_FIELDS"),
            CodeReference(**code_id, repository_path=prefix + "origins.py", symbol="STATION_METADATA_NOTICE"),
            CodeReference(**code_id, repository_path=prefix + "generate_catalogue.py", symbol="describe_catalogue"),
        ),
        inputs=(
            RetainedInputUse(
                reference=ArchiveMemberReference(
                    **archive_id,
                    artifact_id="nl_rws_native_parquet",
                    role="derived_input",
                    sha256=provenance.native_table.sha256,
                    byte_size=len(native_bytes),
                ),
                usage="native_table",
                facts=(
                    "source.station.ophalen_catalogus_locations",
                    "source.station.etrs89_coordinates",
                    "source.station_product.aquo_metadata_location_links",
                ),
            ),
            RetainedInputUse(
                reference=ArchiveMemberReference(
                    **archive_id,
                    artifact_id="catalogus_extended",
                    role="response_recording",
                    sha256="a" * 64,
                    byte_size=1234,
                ),
                usage="recording",
                facts=(
                    "source.station.ophalen_catalogus_locations",
                    "source.station.etrs89_coordinates",
                    "source.product.aquo_metadata_catalogue",
                    "source.station_product.aquo_metadata_location_links",
                ),
            ),
            RetainedInputUse(
                reference=ArchiveMemberReference(
                    **archive_id,
                    artifact_id="copyright_body",
                    role="response_recording",
                    sha256="f" * 64,
                    byte_size=567,
                ),
                usage="recording",
                facts=("source.provider.license",),
            ),
        ),
    )

    from rivretrieve._internal.catalogues.plugin import BuiltCatalogue, publish_catalogue_plugin
    from rivretrieve._internal.providers.nl_rws.catalogue_build import CATALOGUE_PLUGIN

    out_dir = tmp_path / "catalogue"
    publish_catalogue_plugin(
        CATALOGUE_PLUGIN,
        BuiltCatalogue(
            provider_info=catalogue.provider_info,
            products=catalogue.products,
            stations=catalogue.stations,
            station_products=catalogue.station_products,
            acquisition_provenance=catalogue.acquisition_provenance,
        ),
        out_dir,
        build_inputs=build_inputs,
        native_table=native,
    )

    artifact = load_packaged_catalogue_artifact(out_dir, on_issue="raise")
    assert artifact.provider_info["provider_id"] == "nl_rws"
    assert len(artifact.stations) == 4
    assert len(artifact.products) == 8
    metadata_df = pl.read_parquet(out_dir / "station_metadata.parquet")
    assert "Lobith" in metadata_df["station_name"].to_list()
    assert metadata_df["water_body_name"].null_count() == metadata_df.height
    assert metadata_df["drainage_area_km2"].null_count() == metadata_df.height
    assert metadata_df["elevation_m"].null_count() == metadata_df.height
    series, _ = materialize_series(artifact)
    assert len({s.product_id for s in series}) == 8


def test_station_native_table_rejects_duplicate_code_and_unknown_crs() -> None:
    bad_dup = _synthetic_catalogus()
    bad_dup["LocatieLijst"] = [
        *bad_dup["LocatieLijst"],
        {
            "Locatie_MessageID": 9999,
            "Code": "lobith.bovenrijn.tolkamer",
            "Coordinatenstelsel": "ETRS89",
            "Lat": 51.85,
            "Lon": 6.11,
            "Naam": "Lobith Duplicate",
            "Omschrijving": "Duplicate",
        },
    ]
    with pytest.raises(FatalContractError, match="duplicate"):
        generate_catalogue.station_native_table(bad_dup, retrieved_at=RETRIEVED_AT)

    bad_crs = _synthetic_catalogus()
    bad_crs["LocatieLijst"][0]["Coordinatenstelsel"] = "RD"
    with pytest.raises(FatalContractError, match="ETRS89"):
        generate_catalogue.station_native_table(bad_crs, retrieved_at=RETRIEVED_AT)

    bad_dup_id = _synthetic_catalogus()
    bad_dup_id["LocatieLijst"] = [
        *bad_dup_id["LocatieLijst"],
        {
            "Locatie_MessageID": 1001,
            "Code": "lobith.different.code",
            "Coordinatenstelsel": "ETRS89",
            "Lat": 51.85,
            "Lon": 6.11,
            "Naam": "Lobith Duplicate ID",
            "Omschrijving": "Duplicate ID",
        },
    ]
    with pytest.raises(FatalContractError, match="duplicate Locatie_MessageID"):
        generate_catalogue.station_native_table(bad_dup_id, retrieved_at=RETRIEVED_AT)


def test_packaged_nl_rws_catalogue_loads_cleanly() -> None:
    catalogue_dir = Path("src/rivretrieve/_internal/providers/nl_rws/catalogue")
    artifact = load_packaged_catalogue_artifact(catalogue_dir, on_issue="raise")
    assert artifact.provider_info["provider_id"] == "nl_rws"
    assert artifact.provider_info["license"] == VERIFIED_LICENSE
    assert artifact.provider_info["citation"] is None
    assert len(artifact.stations) == 689
    assert len(artifact.products) == 8
    assert artifact.stations["crs"].unique().to_list() == ["EPSG:4258"]
    station_ids = set(artifact.stations["station_id"].to_list())
    assert {
        "lobith.bovenrijn.tolkamer",
        "eijsden.grens",
        "nieuwegein.doorslag",
        "stevensweert",
        "gorinchem",
    } <= station_ids
    assert station_ids.isdisjoint(
        {
            "kralendijk.plazabeachterminal",
            "a12",
            "vlissingen",
            "denoever.waddenzee.voorhaven",
            "markermeer.midden",
            "hoekvanholland",
            "loenderveenseplas",
        }
    )
    available_counts = (
        artifact.station_products.filter(pl.col("availability") == "available").group_by("product_id").len()
    )
    assert len(available_counts) == len(artifact.products)
    assert available_counts["len"].min() >= 1


def _write_retained_fixture(
    evidence_root: Path,
    *,
    catalogus_utc: str = "2026-11-28T09:15:30Z",
    copyright_utc: str = "2026-12-16T13:30:24+00:00",
    acquired_date: str = "2026-11-28",
    copyright_html: bytes | None = None,
    drop_consumer_path: str | None = None,
) -> RetainedInputReceipt:
    official_dir = evidence_root / "maintenance/catalogue/nl_rws/official"
    access_dir = official_dir / "access"
    access_dir.mkdir(parents=True, exist_ok=True)

    catalogus_bytes = json.dumps(_synthetic_catalogus()).encode("utf-8")
    catalogus_path = access_dir / "01b_catalogus_extended.json"
    catalogus_path.write_bytes(catalogus_bytes)
    catalogus_sha = hashlib.sha256(catalogus_bytes).hexdigest()

    parsed_cat_utc = datetime.fromisoformat(catalogus_utc.replace("Z", "+00:00"))
    native, _ = generate_catalogue.station_native_table(
        json.loads(catalogus_bytes), retrieved_at=RetrievedAt(parsed_cat_utc)
    )
    native_path = official_dir / "native.parquet"
    write_native_table(native, native_path)
    native_bytes = native_path.read_bytes()
    native_sha = hashlib.sha256(native_bytes).hexdigest()

    receipts_doc = {
        "provider_id": "nl_rws",
        "acquired_date": acquired_date,
        "requests": [
            {
                "file": "01b_catalogus_extended.json",
                "url": "https://ddapi20-waterwebservices.rijkswaterstaat.nl/METADATASERVICES/OphalenCatalogus",
                "status": 200,
                "utc": catalogus_utc,
                "bytes": len(catalogus_bytes),
                "sha256": catalogus_sha,
            },
        ],
    }
    receipts_bytes = json.dumps(receipts_doc).encode("utf-8")
    receipts_path = access_dir / "acquisition-receipts.json"
    receipts_path.write_bytes(receipts_bytes)
    receipts_sha = hashlib.sha256(receipts_bytes).hexdigest()

    copyright_bytes = (
        copyright_html
        if copyright_html is not None
        else f"<html><body><p>{VERIFIED_LICENSE}</p></body></html>".encode()
    )
    copyright_path = access_dir / "copyright.body"
    copyright_path.write_bytes(copyright_bytes)
    copyright_sha = hashlib.sha256(copyright_bytes).hexdigest()

    copyright_receipt_doc = {
        "fresh_acquisition": True,
        "stopped": "terminal_response",
        "hops": [
            {
                "hop": 0,
                "status": 200,
                "requested_url": COPYRIGHT_URL,
                "executed_url": COPYRIGHT_URL,
                "body_file": "copyright.body",
                "sha256": copyright_sha,
                "byte_size": len(copyright_bytes),
                "headers": {"Content-Type": "text/html; charset=utf-8"},
                "body_received_at": copyright_utc,
            }
        ],
    }
    copyright_receipt_bytes = json.dumps(copyright_receipt_doc).encode("utf-8")
    copyright_receipt_path = access_dir / "copyright.receipt.json"
    copyright_receipt_path.write_bytes(copyright_receipt_bytes)
    copyright_receipt_sha = hashlib.sha256(copyright_receipt_bytes).hexdigest()

    archive_rev = "e" * 40
    members = [
        (
            "maintenance/catalogue/nl_rws/official/native.parquet",
            "nl_rws-verification-2026-11-27-v1",
            "nl-rws-native",
            "derived_input",
            native_sha,
            len(native_bytes),
        ),
        (
            "maintenance/catalogue/nl_rws/official/access/01b_catalogus_extended.json",
            "nl_rws-access-2026-11-25-v1",
            "nl-rws-catalogus",
            "response_recording",
            catalogus_sha,
            len(catalogus_bytes),
        ),
        (
            "maintenance/catalogue/nl_rws/official/access/acquisition-receipts.json",
            "nl_rws-access-2026-11-25-v1",
            "nl-rws-receipts",
            "acquisition_receipt",
            receipts_sha,
            len(receipts_bytes),
        ),
        (
            "maintenance/catalogue/nl_rws/official/access/copyright.body",
            "nl_rws-copyright-2026-12-16-v1",
            "nl_rws_copyright_body",
            "response_recording",
            copyright_sha,
            len(copyright_bytes),
        ),
        (
            "maintenance/catalogue/nl_rws/official/access/copyright.receipt.json",
            "nl_rws-copyright-2026-12-16-v1",
            "nl_rws_copyright_receipt",
            "acquisition_receipt",
            copyright_receipt_sha,
            len(copyright_receipt_bytes),
        ),
    ]
    return RetainedInputReceipt(
        schema_version=3,
        code_revision="a" * 40,
        declaration_revision="a" * 40,
        archive_code_revision=archive_rev,
        inputs=tuple(
            RetainedInputReference(
                consumer_path=cpath,
                archive_repository="https://github.com/RivRetrieve/verification-evidence",
                archive_revision=archive_rev,
                collection_id=cid,
                manifest_sha256="b" * 64,
                artifact_id=aid,
                sha256=sha,
                byte_size=size,
                role=role,
            )
            for cpath, cid, aid, role, sha, size in members
            if cpath != drop_consumer_path
        ),
    )


def test_read_catalogue_sources_uses_actual_hashes_sizes_and_per_file_times(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    receipt = _write_retained_fixture(evidence_root)

    sources = generate_catalogue.read_catalogue_sources(evidence_root, input_receipt=receipt)
    assert sources.checked_on == date(2026, 11, 28)

    native_ref = sources.provenance.native_table
    assert native_ref is not None
    expected_native_bytes = (evidence_root / "maintenance/catalogue/nl_rws/official/native.parquet").read_bytes()
    from rivretrieve._internal.providers.nl_rws.origins import NATIVE_TABLE_REVISION

    assert native_ref.revision == NATIVE_TABLE_REVISION
    assert native_ref.sha256 == hashlib.sha256(expected_native_bytes).hexdigest()
    assert native_ref.byte_size == len(expected_native_bytes)

    other_rev = "f" * 40
    receipt_other_archive = receipt.model_copy(
        update={
            "archive_code_revision": other_rev,
            "declaration_revision": other_rev,
            "inputs": tuple(item.model_copy(update={"archive_revision": other_rev}) for item in receipt.inputs),
        }
    )
    sources_other = generate_catalogue.read_catalogue_sources(evidence_root, input_receipt=receipt_other_archive)
    assert sources_other.provenance.native_table is not None
    assert sources_other.provenance.native_table.revision == NATIVE_TABLE_REVISION

    recordings = {ev.recording.recording_id: ev.recording for ev in sources.provenance.source_records[0].evidence}
    cat_rec = recordings["nl_rws_catalogus_extended"]
    terms_rec = recordings["nl_rws_copyright_html"]
    assert (
        cat_rec.sha256
        == hashlib.sha256(
            (evidence_root / "maintenance/catalogue/nl_rws/official/access/01b_catalogus_extended.json").read_bytes()
        ).hexdigest()
    )
    assert cat_rec.retrieved_at == datetime(2026, 11, 28, 9, 15, 30, tzinfo=UTC)
    assert (
        terms_rec.sha256
        == hashlib.sha256(
            (evidence_root / "maintenance/catalogue/nl_rws/official/access/copyright.body").read_bytes()
        ).hexdigest()
    )
    assert terms_rec.retrieved_at == datetime(2026, 12, 16, 13, 30, 24, tzinfo=UTC)
    statements = sources.provenance.source_records[0].statements
    assert [(s.kind, s.exact_text) for s in statements] == [("license", VERIFIED_LICENSE)]


def test_read_catalogue_sources_rejects_non_verbatim_copyright_body(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    receipt = _write_retained_fixture(evidence_root, copyright_html=b"<html><body><p>CC0-1.0</p></body></html>")
    with pytest.raises(FatalContractError, match="quotation is absent from recorded bytes"):
        generate_catalogue.read_catalogue_sources(evidence_root, input_receipt=receipt)


def test_read_catalogue_sources_requires_receipt_and_rejects_missing_or_mismatched_inputs(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    receipt = _write_retained_fixture(evidence_root)

    with pytest.raises(FatalContractError):
        generate_catalogue.read_catalogue_sources(evidence_root, input_receipt=None)

    for dropped in (
        "maintenance/catalogue/nl_rws/official/native.parquet",
        "maintenance/catalogue/nl_rws/official/access/01b_catalogus_extended.json",
        "maintenance/catalogue/nl_rws/official/access/acquisition-receipts.json",
        "maintenance/catalogue/nl_rws/official/access/copyright.body",
        "maintenance/catalogue/nl_rws/official/access/copyright.receipt.json",
    ):
        sub_root = tmp_path / f"drop_{Path(dropped).name}"
        incomplete_receipt = _write_retained_fixture(sub_root, drop_consumer_path=dropped)
        with pytest.raises(FatalContractError):
            generate_catalogue.read_catalogue_sources(sub_root, input_receipt=incomplete_receipt)

    # Mismatched sha256 inside acquisition-receipts.json against verified catalogus bytes
    tampered_root = tmp_path / "tampered_receipt_entry"
    _write_retained_fixture(tampered_root)
    receipts_path = tampered_root / "maintenance/catalogue/nl_rws/official/access/acquisition-receipts.json"
    bad_doc = json.loads(receipts_path.read_text())
    bad_doc["requests"][0]["sha256"] = "0" * 64
    new_bytes = json.dumps(bad_doc).encode("utf-8")
    receipts_path.write_bytes(new_bytes)
    new_receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=receipt.code_revision,
        declaration_revision=receipt.declaration_revision,
        archive_code_revision=receipt.archive_code_revision,
        inputs=tuple(
            item.model_copy(update={"sha256": hashlib.sha256(new_bytes).hexdigest(), "byte_size": len(new_bytes)})
            if item.consumer_path.endswith("acquisition-receipts.json")
            else item
            for item in receipt.inputs
        ),
    )
    with pytest.raises(FatalContractError, match="sha256"):
        generate_catalogue.read_catalogue_sources(tampered_root, input_receipt=new_receipt)


def test_main_requires_input_receipt(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    _write_retained_fixture(evidence_root)
    build_inputs = tmp_path / "build-inputs.json"
    build_inputs.write_text("{}")
    with pytest.raises(FatalContractError):
        generate_catalogue.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--build-inputs",
                str(build_inputs),
                "--out",
                str(tmp_path / "out"),
            ]
        )
