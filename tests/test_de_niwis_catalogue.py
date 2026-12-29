"""Offline unit and Format v4 catalogue tests for Germany (Nationwide) BfG/LAWA NIWIS (``de_niwis``)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from hashlib import sha256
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
    RetainedInputUse,
    SourceStatement,
)
from rivretrieve._internal.catalogues.artifact import (
    CATALOGUE_FORMAT_VERSION,
    load_packaged_catalogue_artifact,
)
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.station_metadata import METADATA_FIELD_CATALOG_FILENAME


def _sample_messstelle() -> list[dict[str, object]]:
    return [
        {
            "messstelleNr": "DESM_DETH252401",
            "name": "Steinach",
            "landcode": "DETH",
            "lizenz": "dl-by-de/2.0",
            "messgroesse": ["Abfluss"],
        },
        {
            "messstelleNr": "DESM_DEMV04803.5",
            "name": "Klempenow_Straßenbrücke",
            "landcode": "DEMV",
            "lizenz": "cc by-sa 3.0",
            "messgroesse": ["Abfluss"],
        },
        {
            "messstelleNr": "DESM_GW_0001",
            "name": "Groundwater Well",
            "landcode": "DEBB",
            "lizenz": "dl-zero-de/2.0",
            "messgroesse": ["Grundwasserstand"],
        },
    ]


def _sample_stammdaten() -> dict[str, dict[str, object]]:
    return {
        "DESM_DETH252401": {
            "messstelleNr": "DESM_DETH252401",
            "name": "Steinach",
            "landcode": "DETH",
            "lizenz": "dl-by-de/2.0",
            "messgroesse": ["Abfluss"],
            "institution": "TLUBN",
            "betreiber": "TLUBN",
            "urlInstitution": "https://tlubn.thueringen.de/",
            "urlBetreiber": "https://tlubn.thueringen.de/",
            "urlMessstelle": "http://hnz-th.thueringen.de/nw2.0/25240.1_stamm_hnz.html",
            "hoehensystem": "NHN",
            "bemerkung": None,
            "laenge": 11.1588523165077,
            "breite": 50.4304586244347,
            "gewaesser": "Steinach",
            "gkz": None,
            "lageGewaesser": "43.2",
            "ezgGroesse": 37,
            "hoehePnp": 485.53,
        },
        "DESM_DEMV04803.5": {
            "messstelleNr": "DESM_DEMV04803.5",
            "name": "Klempenow_Straßenbrücke",
            "landcode": "DEMV",
            "lizenz": "cc by-sa 3.0",
            "messgroesse": ["Abfluss"],
            "institution": "LUNG MV",
            "betreiber": "StALU Mecklenburgische Seenplatte",
            "urlInstitution": "https://www.lung.mv-regierung.de/",
            "urlBetreiber": "https://pegelportal-mv.de/pegel_mv.html",
            "urlMessstelle": "https://pegelportal-mv.de/pegel-mv/04803.5.html",
            "hoehensystem": "SNN76",
            "bemerkung": "Test note",
            "laenge": 13.316219,
            "breite": 53.794826,
            "gewaesser": "Tollense",
            "gkz": 9664,
            "lageGewaesser": None,
            "ezgGroesse": 1409,
            "hoehePnp": 1.0,
        },
    }


def test_has_valid_observation_filters_sentinel_and_nulls() -> None:
    from rivretrieve._internal.providers.de_niwis.generate_catalogue import has_valid_observation

    assert has_valid_observation([]) is False
    assert (
        has_valid_observation(
            [
                {"messstelleNr": "DESM_DENI3615104", "datum": "2026-06-16", "messwert": -777.0, "flag": "BfGAdded"},
                {"messstelleNr": "DESM_DENI3615104", "datum": "2026-06-15", "messwert": None, "flag": "Fehlwert"},
            ]
        )
        is False
    )
    assert (
        has_valid_observation(
            [
                {"messstelleNr": "DESM_DENI3615104", "datum": "2026-06-16", "messwert": -777.0, "flag": "BfGAdded"},
                {"messstelleNr": "DESM_DENI3615104", "datum": "2023-12-31", "messwert": 8.225, "flag": None},
            ]
        )
        is True
    )
    # Genuine negative discharge/stage (not -777.0) is a valid observation
    assert (
        has_valid_observation(
            [{"messstelleNr": "DESM_DEXX580840", "datum": "2013-06-08", "messwert": -33.6, "flag": None}]
        )
        is True
    )


def test_station_native_table_filters_groundwater_and_tracks_empirical_availability() -> None:
    from rivretrieve._internal.providers.de_niwis.generate_catalogue import station_native_table

    native = station_native_table(
        _sample_messstelle(),
        _sample_stammdaten(),
        abfluss_ids=frozenset({"DESM_DETH252401", "DESM_DEMV04803.5"}),
        wasserstand_ids=frozenset({"DESM_DETH252401"}),
        retrieved_at=RetrievedAt(datetime(2026, 12, 20, 16, 17, 0, tzinfo=UTC)),
    )
    df = native.data
    assert df["station_id"].to_list() == ["DESM_DEMV04803.5", "DESM_DETH252401"]
    assert df.schema["gkz"] == pl.Int64
    assert df.schema["ezgGroesse"] == pl.Float64
    assert df.schema["hoehePnp"] == pl.Float64

    deth = df.filter(pl.col("station_id") == "DESM_DETH252401").row(0, named=True)
    assert deth["has_abfluss"] is True
    assert deth["has_wasserstand"] is True  # empirical override despite messgroesse=["Abfluss"]
    assert deth["gkz"] is None
    assert deth["ezgGroesse"] == 37.0
    assert deth["hoehePnp"] == 485.53
    assert deth["hoehensystem"] == "NHN"

    demv = df.filter(pl.col("station_id") == "DESM_DEMV04803.5").row(0, named=True)
    assert demv["has_abfluss"] is True
    assert demv["has_wasserstand"] is False
    assert demv["gkz"] == 9664
    assert demv["lizenz"] == "cc by-sa 3.0"
    assert demv["bemerkung"] == "Test note"


def test_station_native_table_rejects_missing_stammdaten() -> None:
    from rivretrieve._internal.providers.de_niwis.generate_catalogue import station_native_table

    incomplete = {"DESM_DETH252401": _sample_stammdaten()["DESM_DETH252401"]}
    with pytest.raises(FatalContractError, match="missing stammdaten"):
        station_native_table(
            _sample_messstelle(),
            incomplete,
            abfluss_ids=frozenset(),
            wasserstand_ids=frozenset(),
            retrieved_at=RetrievedAt(datetime(2026, 12, 20, 16, 17, 0, tzinfo=UTC)),
        )


def test_build_and_write_format_v4_catalogue_roundtrip(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues.plugin import BuiltCatalogue, publish_catalogue_plugin
    from rivretrieve._internal.providers.de_niwis.catalogue_build import CATALOGUE_PLUGIN
    from rivretrieve._internal.providers.de_niwis.generate_catalogue import (
        build_catalogue,
        station_native_table,
    )
    from rivretrieve._internal.providers.de_niwis.origins import (
        STATION_CATALOGUE_ORIGINS,
        build_acquisition_provenance,
    )

    retrieved_at = datetime(2026, 12, 20, 16, 17, 0, tzinfo=UTC)
    native = station_native_table(
        _sample_messstelle(),
        _sample_stammdaten(),
        abfluss_ids=frozenset({"DESM_DETH252401", "DESM_DEMV04803.5"}),
        wasserstand_ids=frozenset({"DESM_DETH252401"}),
        retrieved_at=RetrievedAt(retrieved_at),
    )

    # Minimal synthetic recordings matching de_niwis provenance structure
    rec_messstelle = RecordingReference(
        recording_id="de-niwis-cat-messstelle-all",
        repository_path="maintenance/catalogue/de_niwis/official/web/de-niwis-cat-messstelle-all.body",
        source_url="https://niwis-online.de/api/daten/messstelle",
        retrieved_at=retrieved_at,
        media_type="application/json",
        sha256="a" * 64,
    )
    rec_terms = RecordingReference(
        recording_id="de-niwis-cms-nutzungsbedingungen",
        repository_path="maintenance/catalogue/de_niwis/official/access_web/de-niwis-cms-nutzungsbedingungen.body",
        source_url="https://niwis-online.de/api/redaktion/seitenlink/NUTZUNGSBEDINGUNGEN",
        retrieved_at=retrieved_at,
        media_type="application/json",
        sha256="b" * 64,
    )
    rec_terms_dl = RecordingReference(
        recording_id="de-niwis-cms-datenquellen-lizenzen",
        repository_path="maintenance/catalogue/de_niwis/official/access_web/de-niwis-cms-datenquellen-lizenzen.body",
        source_url="https://niwis-online.de/api/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN",
        retrieved_at=retrieved_at,
        media_type="application/json",
        sha256="e" * 64,
    )
    rec_glossar = RecordingReference(
        recording_id="de-niwis-cat-cms-glossar-203",
        repository_path="maintenance/catalogue/de_niwis/official/web/de-niwis-cat-cms-glossar-203.body",
        source_url="https://niwis-online.de/api/redaktion/203",
        retrieved_at=retrieved_at,
        media_type="application/json",
        sha256="c" * 64,
    )
    rec_chunk = RecordingReference(
        recording_id="de-niwis-cat-ui-chunk-ezg",
        repository_path="maintenance/catalogue/de_niwis/official/web/de-niwis-cat-ui-chunk-ezg.body",
        source_url="https://niwis-online.de/chunk-QREYGJ7K.js",
        retrieved_at=retrieved_at,
        media_type="application/javascript",
        sha256="d" * 64,
    )

    acquisitions = (
        AcquisitionRecord(
            acquisition_id="de-niwis-catalogue-2026-12-20",
            method="http_campaign",
            instant_type="retrieval",
            retrieved_at_start=retrieved_at,
            description="Synthetic NIWIS catalogue capture",
            requested_from=("https://niwis-online.de/api/daten/messstelle",),
            recording_ids=("de-niwis-cat-messstelle-all",),
        ),
        AcquisitionRecord(
            acquisition_id="de-niwis-metadata-units-2026-12-20",
            method="http_campaign",
            instant_type="retrieval",
            retrieved_at_start=retrieved_at,
            description="Synthetic NIWIS unit support capture",
            requested_from=("https://niwis-online.de/api/redaktion/203", "https://niwis-online.de/chunk-QREYGJ7K.js"),
            recording_ids=("de-niwis-cat-cms-glossar-203", "de-niwis-cat-ui-chunk-ezg"),
        ),
        AcquisitionRecord(
            acquisition_id="de-niwis-terms-nutzungsbedingungen-2026-12-20",
            method="http_request",
            instant_type="retrieval",
            retrieved_at_start=retrieved_at,
            description="Synthetic NIWIS NUTZUNGSBEDINGUNGEN capture",
            requested_from=("https://niwis-online.de/api/redaktion/seitenlink/NUTZUNGSBEDINGUNGEN",),
            recording_ids=("de-niwis-cms-nutzungsbedingungen",),
        ),
        AcquisitionRecord(
            acquisition_id="de-niwis-terms-datenquellen-2026-12-20",
            method="http_request",
            instant_type="retrieval",
            retrieved_at_start=retrieved_at,
            description="Synthetic NIWIS DATENQUELLEN_UND_LIZENZEN capture",
            requested_from=("https://niwis-online.de/api/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN",),
            recording_ids=("de-niwis-cms-datenquellen-lizenzen",),
        ),
    )
    source_bindings = (
        FactBinding(
            fact_group="de_niwis_catalogue_sources",
            source_id="de_niwis",
            acquisition_id="de-niwis-catalogue-2026-12-20",
            facts=(
                "source.station.messstelle_and_stammdaten",
                "source.product.niwis_daily_routes",
                "source.product.series_meaning_witnesses",
                "source.station_product.abfluss_membership",
                "source.station_product.wasserstand_membership",
            ),
        ),
        FactBinding(
            fact_group="de_niwis_metadata_units",
            source_id="de_niwis",
            acquisition_id="de-niwis-metadata-units-2026-12-20",
            facts=(
                "source.station.ezg_groesse_unit",
                "source.station.pegelnullpunkt_unit_and_datum",
            ),
        ),
        FactBinding(
            fact_group="de_niwis_terms_nb",
            source_id="de_niwis",
            acquisition_id="de-niwis-terms-nutzungsbedingungen-2026-12-20",
            facts=("source.provider.terms_nutzungsbedingungen",),
        ),
        FactBinding(
            fact_group="de_niwis_terms_dl",
            source_id="de_niwis",
            acquisition_id="de-niwis-terms-datenquellen-2026-12-20",
            facts=("source.provider.terms_datenquellen",),
        ),
    )
    statements = (
        SourceStatement(
            kind="terms",
            verification_status="verified_public_recording",
            fact="source.provider.terms_nutzungsbedingungen",
            recording_id="de-niwis-cms-nutzungsbedingungen",
            exact_text="Die bereitgestellten Daten d&uuml;rfen f&uuml;r private, wissenschaftliche und gewerbliche Zwecke genutzt werden.",
        ),
        SourceStatement(
            kind="terms",
            verification_status="verified_public_recording",
            fact="source.provider.terms_datenquellen",
            recording_id="de-niwis-cms-datenquellen-lizenzen",
            exact_text="Alle in NIWIS dargestellten und herunterladbaren Pegeldaten.",
        ),
    )

    native_bytes = b"synthetic-native"
    native_sha = sha256(native_bytes).hexdigest()
    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/de_niwis/official/native.parquet",
            revision="0" * 40,
            sha256=native_sha,
            byte_size=len(native_bytes),
        ),
        (rec_messstelle, rec_terms, rec_terms_dl, rec_glossar, rec_chunk),
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )

    catalogue = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 20),
        provenance=provenance,
    )
    assert catalogue.provider_info["license"] is None
    assert catalogue.provider_info["citation"] is None
    assert catalogue.stations["crs"].unique().to_list() == ["unknown"]
    assert catalogue.products["product_id"].to_list() == ["abfluss", "wasserstand"]
    assert catalogue.station_products["published_record_start_date"].null_count() == 4
    assert catalogue.station_products["published_record_end_date"].null_count() == 4

    def _ref(artifact_id: str, digest: str, size: int = 10, role: str = "response_recording") -> ArchiveMemberReference:
        return ArchiveMemberReference(
            archive_repository="https://github.com/RivRetrieve/verification-evidence",
            archive_revision="0" * 40,
            collection_id="de_niwis-catalogue-2026-12-20-v1",
            manifest_sha256="1" * 64,
            artifact_id=artifact_id,
            role=role,
            sha256=digest,
            byte_size=size,
        )

    build_inputs = CatalogueBuildInputs(
        build=CodeReference(
            repository="https://github.com/RivRetrieve/RivRetrieve",
            revision="0" * 40,
            repository_path="src/rivretrieve/_internal/providers/de_niwis/catalogue_build.py",
            symbol="CATALOGUE_PLUGIN",
        ),
        declarations=(
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_niwis/origins.py",
                symbol="build_acquisition_provenance",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_niwis/origins.py",
                symbol="STATION_METADATA_FIELDS",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_niwis/origins.py",
                symbol="STATION_METADATA_NOTICE",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_niwis/annotations.py",
                symbol="DE_NIWIS_OBSERVATION_SCHEMA",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_niwis/series.py",
                symbol="PRODUCT_SPECS",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_niwis/series.py",
                symbol="physical_facts",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_niwis/series.py",
                symbol="catalogue_product_rows",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_niwis/series.py",
                symbol="describe_associations",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_niwis/generate_catalogue.py",
                symbol="build_catalogue",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_niwis/generate_catalogue.py",
                symbol="read_catalogue_sources",
            ),
        ),
        inputs=(
            RetainedInputUse(
                reference=_ref("de-niwis-native-table", native_sha, len(native_bytes), role="derived_input"),
                usage="native_table",
                facts=(
                    "source.station.messstelle_and_stammdaten",
                    "source.product.niwis_daily_routes",
                    "source.station_product.abfluss_membership",
                    "source.station_product.wasserstand_membership",
                ),
            ),
            RetainedInputUse(
                reference=_ref("de-niwis-cat-messstelle-all-body", rec_messstelle.sha256),
                usage="recording",
                facts=(
                    "source.station.messstelle_and_stammdaten",
                    "source.product.niwis_daily_routes",
                    "source.station_product.abfluss_membership",
                    "source.station_product.wasserstand_membership",
                ),
            ),
            RetainedInputUse(
                reference=_ref("de-niwis-cat-cms-glossar-203-body", rec_glossar.sha256),
                usage="recording",
                facts=("source.station.pegelnullpunkt_unit_and_datum",),
            ),
            RetainedInputUse(
                reference=_ref("de-niwis-cat-ui-chunk-ezg-body", rec_chunk.sha256),
                usage="recording",
                facts=("source.station.ezg_groesse_unit",),
            ),
            RetainedInputUse(
                reference=_ref("de-niwis-cms-nutzungsbedingungen-body", rec_terms.sha256),
                usage="recording",
                facts=("source.provider.terms_nutzungsbedingungen",),
            ),
            RetainedInputUse(
                reference=_ref("de-niwis-cms-datenquellen-lizenzen-body", rec_terms_dl.sha256),
                usage="recording",
                facts=("source.provider.terms_datenquellen",),
            ),
        ),
    )

    out_dir = tmp_path / "de_niwis_cat"
    publish_catalogue_plugin(
        CATALOGUE_PLUGIN,
        BuiltCatalogue(
            provider_info=catalogue.provider_info,
            products=catalogue.products,
            stations=catalogue.stations,
            station_products=catalogue.station_products,
            acquisition_provenance=catalogue.acquisition_provenance,
            source_descriptions=catalogue.source_descriptions,
        ),
        out_dir,
        build_inputs=build_inputs,
        native_table=native,
    )
    fmt = json.loads((out_dir / "format.json").read_text(encoding="utf-8"))
    assert fmt["catalogue_format_version"] == CATALOGUE_FORMAT_VERSION == 4
    assert (out_dir / METADATA_FIELD_CATALOG_FILENAME).is_file()
    artifact = load_packaged_catalogue_artifact(out_dir, on_issue="raise")
    assert artifact.provider_info["provider_id"] == "de_niwis"
    assert artifact.stations.height == 2

    meta = pl.read_parquet(out_dir / "station_metadata.parquet").sort("station_id")
    assert meta["station_name"].to_list() == ["Klempenow_Straßenbrücke", "Steinach"]
    assert meta["water_body_name"].to_list() == ["Tollense", "Steinach"]
    assert meta["drainage_area_km2"].to_list() == [1409.0, 37.0]
    assert meta["elevation_m"].to_list() == [1.0, 485.53]
    assert meta["elevation_datum"].to_list() == ["SNN76", "NHN"]
    assert meta["lizenz"].to_list() == ["cc by-sa 3.0", "dl-by-de/2.0"]
    assert meta["gkz"].to_list() == [9664, None]
    assert meta["bemerkung"].to_list() == ["Test note", None]
    for withheld_url in ("urlInstitution", "urlBetreiber", "urlMessstelle"):
        assert withheld_url not in meta.columns

    field_catalog = json.loads((out_dir / METADATA_FIELD_CATALOG_FILENAME).read_text(encoding="utf-8"))
    assert len(field_catalog) == 12
    by_col = {entry["column"]: entry for entry in field_catalog}
    for withheld_url in ("urlInstitution", "urlBetreiber", "urlMessstelle"):
        assert withheld_url not in by_col
    for documented_col in (
        "name",
        "gewaesser",
        "ezgGroesse",
        "hoehePnp",
        "landcode",
        "lizenz",
        "institution",
        "betreiber",
        "bemerkung",
    ):
        assert isinstance(by_col[documented_col]["description"], str) and by_col[documented_col]["description"].strip()
        assert str(by_col[documented_col]["reference_url"]).startswith("https://niwis-online.de/")
    for undocumented_col in ("gkz", "lageGewaesser"):
        assert by_col[undocumented_col]["description"] is None
        assert by_col[undocumented_col]["reference_url"] is None


def test_packaged_de_niwis_offline_discovery_format_v4_metadata_and_catalogue_only() -> None:
    import rivretrieve as rr

    providers = rr.providers()
    assert "de_niwis" in providers["provider_id"].to_list()
    assert sorted(rr.products("de_niwis")) == ["abfluss", "wasserstand"]

    sel = rr.find(provider="de_niwis")
    assert len(sel.locations) == 395
    assert {loc.crs for loc in sel.locations} == {"unknown"}

    series_df = rr.series(sel)
    assert series_df.height == 395 * 2
    assert set(series_df["product_id"].to_list()) == {"abfluss", "wasserstand"}
    assert set(series_df["admission"].to_list()) == {"supported"}

    q_avail = rr.find(provider="de_niwis", quantity="discharge", frequency="P1D", statistic="mean")
    w_avail = rr.find(provider="de_niwis", quantity="stage", frequency="P1D", statistic="mean")
    assert len(q_avail.locations) == 395
    assert len(w_avail.locations) == 395
    assert len(q_avail.known_series) == 395
    assert len(w_avail.known_series) == 395
    assert {s.facts[0].vertical_datum.value for s in w_avail.known_series} == set(
        rr.metadata(sel)["elevation_datum"].unique().to_list()
    )
    assert all(s.facts[0].label_time is None for s in (*q_avail.known_series, *w_avail.known_series))

    packaged_sp = pl.read_parquet(
        Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/de_niwis/catalogue/station_products.parquet"
    )
    assert (
        packaged_sp.filter((pl.col("product_id") == "abfluss") & (pl.col("availability") == "available")).height == 390
    )
    assert packaged_sp.filter((pl.col("product_id") == "abfluss") & (pl.col("availability") == "unknown")).height == 5
    assert (
        packaged_sp.filter((pl.col("product_id") == "wasserstand") & (pl.col("availability") == "available")).height
        == 395
    )

    core_meta = rr.metadata(sel)
    assert core_meta.height == 395
    assert core_meta["station_name"].null_count() == 0
    assert core_meta["water_body_name"].null_count() == 0
    assert core_meta["drainage_area_km2"].null_count() == 0
    assert core_meta["elevation_m"].null_count() == 0
    assert core_meta["elevation_datum"].null_count() == 0
    assert core_meta["elevation_datum"].n_unique() == 16

    extra_meta = rr.metadata(sel, extra=True)
    assert extra_meta.height == 395
    for col in (
        "landcode",
        "lizenz",
        "institution",
        "betreiber",
        "gkz",
        "lageGewaesser",
        "bemerkung",
    ):
        assert col in extra_meta.columns
    for withheld_url in ("urlInstitution", "urlBetreiber", "urlMessstelle"):
        assert withheld_url not in extra_meta.columns
    assert extra_meta.schema["gkz"] == pl.Int64
    assert extra_meta["gkz"].drop_nulls().len() == 329
    assert extra_meta.filter(pl.col("bemerkung") == "0").height == 16
    cc_by_sa = extra_meta.filter(pl.col("lizenz") == "cc by-sa 3.0")
    assert cc_by_sa.height == 10
    assert "DESM_DEXX581000" in cc_by_sa["station_id"].to_list()

    fields_df = rr.metadata_fields("de_niwis")
    assert fields_df.height == 12
    assert fields_df.filter(pl.col("column") == "gkz").row(0, named=True)["dtype"] == "Int64"
    assert fields_df.filter(pl.col("column") == "ezgGroesse").row(0, named=True)["source_unit"] == "km²"
    assert fields_df.filter(pl.col("column") == "hoehePnp").row(0, named=True)["datum_column"] == "hoehensystem"

    descriptor = rr.describe("de_niwis")
    assert descriptor["name"] == "rivretrieve-de_niwis-catalogue"
    assert "license" not in descriptor
    assert "citation" not in descriptor

    policy = rr.policy("de_niwis")
    assert [svc.service_id for svc in policy.services] == ["de_niwis.api"]
    svc = policy.services[0]
    assert svc.operations == ("observations", "catalogue_capture")
    assert svc.minimum_interval_seconds == 0.5
    assert svc.max_in_flight == 2
    assert svc.request_window_days == 14_000


def test_selected_supporting_inputs_maps_capture_receipts_and_requires_them() -> None:
    from rivretrieve._internal.providers.de_niwis import generate_catalogue as gen

    provenance = _packaged_provenance_for_unit_test()
    first_body = provenance.source_records[0].evidence[0].recording.repository_path
    receipt_path = first_body.removesuffix(".body") + ".receipt.json"
    captures = [{"body": first_body, "receipt": receipt_path}]
    supported = gen.selected_supporting_inputs(provenance, {"captures": captures})
    assert list(supported) == [receipt_path]
    assert len(supported[receipt_path]) >= 1

    with pytest.raises(KeyError):
        gen.selected_supporting_inputs(provenance, {"captures": [{"body": first_body}]})


def _packaged_provenance_for_unit_test():
    from rivretrieve._internal.acquisition_provenance import AcquisitionProvenance
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance

    cat_dir = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/de_niwis/catalogue"
    evidence = load_packaged_catalogue_artifact(cat_dir, on_issue="raise").acquisition_provenance
    assert evidence is not None
    result = reconstruct_provenance(evidence)
    assert isinstance(result, AcquisitionProvenance)
    return result
