"""End-to-end catalogue publication mechanics for `de_pegelonline` on synthetic inputs."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import (
    ArchiveMemberReference,
    CatalogueBuildInputs,
    CodeReference,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputUse,
)
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.native import RetrievedAt, write_native_table
from rivretrieve._internal.catalogues.source_series import materialize_series
from rivretrieve._internal.providers.de_pegelonline import generate_catalogue
from rivretrieve._internal.providers.de_pegelonline.origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    STATION_CATALOGUE_ORIGINS,
    build_acquisition_provenance,
)

RETRIEVED_AT = RetrievedAt(datetime(2026, 11, 24, 20, 8, 8, tzinfo=UTC))

SYNTHETIC_PAYLOAD = [
    {
        "uuid": "616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        "number": "10080000",
        "shortname": "HOFKIRCHEN",
        "longname": "HOFKIRCHEN",
        "km": 2256.9,
        "agency": "DONAU",
        "longitude": 13.116,
        "latitude": 48.675,
        "water": {"shortname": "DONAU", "longname": "DONAU"},
        "timeseries": [
            {
                "shortname": "W",
                "unit": "cm",
                "equidistance": 15,
                "gaugeZero": {"unit": "m. ü. NHN", "value": 299.13},
            },
            {"shortname": "Q", "unit": "m³/s", "equidistance": 15},
            {"shortname": "WT", "unit": "°C", "equidistance": 60},
            {"shortname": "TRM", "unit": "cm"},
            {"shortname": "TRM_WT", "unit": "°C"},
        ],
    },
    {
        "uuid": "facc5c16-f700-4248-9893-a395bffaf2e4",
        "number": "321001",
        "shortname": "WALTROP",
        "longname": "WALTROP",
        "km": None,
        "agency": "RHEINE",
        "longitude": None,
        "latitude": None,
        "water": {"shortname": "DEK", "longname": "DORTMUND-EMS-KANAL"},
        "timeseries": [{"shortname": "W", "unit": "m+NN", "equidistance": 1, "gaugeZero": None}],
    },
    {
        "uuid": "5cdc6555-87d7-4fcd-834d-cbbe24c9d08b",
        "number": "4290010",
        "shortname": "DIEMELTALSPERRE",
        "longname": "DIEMELTALSPERRE",
        "km": 10.0,
        "agency": "HANN. MUENDEN",
        "longitude": 8.72,
        "latitude": 51.37,
        "water": {"shortname": "DIEMEL", "longname": "DIEMEL"},
        "timeseries": [
            {
                "shortname": "W",
                "unit": "m+PNP",
                "equidistance": 15,
                "gaugeZero": {"unit": "m. ü. NN", "value": 0.041},
            }
        ],
    },
    {
        "uuid": "99999999-0000-0000-0000-000000000099",
        "number": "9999",
        "shortname": "DFH_ONLY",
        "longname": "DFH_ONLY",
        "km": 1.0,
        "agency": "ELBE",
        "longitude": 9.0,
        "latitude": 53.0,
        "water": {"shortname": "ELBE", "longname": "ELBE"},
        "timeseries": [{"shortname": "DFH", "unit": "cm", "equidistance": 15}],
    },
]


@pytest.fixture(scope="module")
def _published(tmp_path_factory: pytest.TempPathFactory):
    tmp_path = tmp_path_factory.mktemp("de_pegelonline_catalogue")
    native = generate_catalogue.station_native_table(SYNTHETIC_PAYLOAD, retrieved_at=RETRIEVED_AT)
    native_path = tmp_path / "native.parquet"
    write_native_table(native, native_path)
    native_bytes = native_path.read_bytes()

    terms_bytes = (
        "<html><body><p>Informationen, Produkte oder Dienste, die Sie von dieser Website erhalten, dürfen übernommen "
        "werden. Dies geschieht auf der Grundlage der Lizenz DL-DE->Zero-2.0</p></body></html>"
    ).encode()
    terms_recording = RecordingReference(
        recording_id="de_pegelonline-terms",
        repository_path="maintenance/catalogue/de_pegelonline/official/terms.html",
        source_url="https://pegelonline.wsv.de/gast/nutzungsbedingungen",
        retrieved_at=datetime(2026, 11, 24, 17, 27, 46, tzinfo=UTC),
        media_type="text/html; charset=utf-8",
        sha256=hashlib.sha256(terms_bytes).hexdigest(),
    )
    provenance = build_acquisition_provenance(
        stations_retrieved_at=RETRIEVED_AT.value,
        native_identity=NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/de_pegelonline/official/native.parquet",
            revision="0" * 40,
            sha256=hashlib.sha256(native_bytes).hexdigest(),
            byte_size=len(native_bytes),
        ),
        terms_recording=terms_recording,
        license_exact_text=(
            "Informationen, Produkte oder Dienste, die Sie von dieser Website erhalten, dürfen übernommen "
            "werden. Dies geschieht auf der Grundlage der Lizenz DL-DE->Zero-2.0"
        ),
    )
    catalogue = generate_catalogue.build_catalogue(native, STATION_CATALOGUE_ORIGINS, acquisition_provenance=provenance)

    prefix = "src/rivretrieve/_internal/providers/de_pegelonline/"
    code_identity = {"repository": "https://github.com/RivRetrieve/RivRetrieve", "revision": "d" * 40}
    archive_identity = {
        "archive_repository": "https://github.com/RivRetrieve/verification-evidence",
        "archive_revision": "e" * 40,
        "collection_id": "synthetic",
        "manifest_sha256": "f" * 64,
    }
    build_inputs = CatalogueBuildInputs(
        build=CodeReference(**code_identity, repository_path=prefix + "catalogue_build.py", symbol="CATALOGUE_PLUGIN"),
        declarations=tuple(
            CodeReference(
                repository="https://github.com/RivRetrieve/verification-evidence",
                revision="e" * 40,
                repository_path="declarations/de_pegelonline/station_metadata.json",
                symbol=None,
            )
            if symbol is None
            else CodeReference(**code_identity, repository_path=path, symbol=symbol)
            for path, symbol in CATALOGUE_BUILD_DECLARATIONS
        ),
        inputs=(
            RetainedInputUse(
                reference=ArchiveMemberReference(
                    **archive_identity,
                    artifact_id="native",
                    role="derived_input",
                    sha256=provenance.native_table.sha256,
                    byte_size=len(native_bytes),
                ),
                usage="native_table",
                facts=(
                    "source.station.native_identity",
                    "source.station.native_geometry",
                    "source.station.documented_crs",
                    "source.product.native_timeseries_shortnames",
                    "source.product.temporal_meaning",
                    "source.station_product.native_timeseries_listing",
                    "source.station.timeseries_entry",
                    "source.station.gauge_zero",
                    "source.station.timeseries_equidistance",
                ),
            ),
            RetainedInputUse(
                reference=ArchiveMemberReference(
                    **archive_identity,
                    artifact_id="terms",
                    role="publisher_original",
                    sha256=terms_recording.sha256,
                    byte_size=len(terms_bytes),
                ),
                usage="recording",
                facts=("source.de_pegelonline.license_statement",),
            ),
        ),
    )
    from rivretrieve._internal.catalogues.plugin import BuiltCatalogue, publish_catalogue_plugin
    from rivretrieve._internal.providers.de_pegelonline.catalogue_build import CATALOGUE_PLUGIN

    output = tmp_path / "catalogue"
    assert catalogue.acquisition_provenance is not None
    publish_catalogue_plugin(
        CATALOGUE_PLUGIN,
        BuiltCatalogue(
            provider_info=catalogue.provider_info,
            products=catalogue.products,
            stations=catalogue.stations,
            station_products=catalogue.station_products,
            acquisition_provenance=catalogue.acquisition_provenance,
            source_descriptions=catalogue.source_descriptions,
            station_metadata=catalogue.station_metadata,
        ),
        output,
        build_inputs=build_inputs,
        native_table=native,
    )
    return output


def test_published_catalogue_loads_through_the_shared_artifact_loader(_published):
    artifact = load_packaged_catalogue_artifact(_published, on_issue="raise")

    assert artifact.provider_info["provider_id"] == "de_pegelonline"
    # 3 hydrological stations survive; the DFH-only station is excluded.
    assert artifact.stations.height == 3
    assert set(artifact.stations["crs"]) == {"EPSG:4326", "unknown"}
    assert artifact.source_descriptions is not None
    assert {description.product_id for description in artifact.source_descriptions.descriptions} == {
        "W",
        "Q",
        "WT",
        "TRM",
        "TRM_WT",
    }
    row = (
        pl.read_parquet(_published / "station_metadata.parquet")
        .filter(pl.col("station_id") == "616dd98e-816d-4e17-b8cd-57b163dbc8a2")
        .row(0, named=True)
    )
    assert row["elevation_datum"] == "m. ü. NHN"
    catalog = json.loads((_published / "metadata_fields.json").read_text("utf-8"))
    elev_entry = next(entry for entry in catalog if entry["source_field"] == "w_gauge_zero_value")
    assert elev_entry["source_unit"] == "m"
    assert elev_entry["datum_column"] == "w_gauge_zero_unit"


def test_published_catalogue_materializes_a_known_station_product(_published):
    artifact = load_packaged_catalogue_artifact(_published, on_issue="raise")

    series, _inventories = materialize_series(artifact)
    hofkirchen = [item for item in series if item.station_id == "616dd98e-816d-4e17-b8cd-57b163dbc8a2"]
    assert {item.product_id for item in hofkirchen} == {"W", "Q", "WT", "TRM", "TRM_WT"}
