"""Offline unit and Format v4 catalogue tests for Germany (Schleswig-Holstein) LfU SH Pegel (``de_sh``)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal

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


def _ckan_pkg(
    *,
    mstnr: str,
    param: str,
    title: str,
    water_body_tags: tuple[str, ...],
    status_tag: str = "in Betrieb",
    lon: float = 9.317,
    lat: float = 54.511,
    contact_name: str = "LKN, Husum",
    csv_url: str | None = None,
) -> dict[str, object]:
    suffix = "q" if param == "Abfluss" else "w"
    url = csv_url if csv_url is not None else f"https://hsi-sh.de/pegel/download/{mstnr}_{suffix}_messwerte.csv"
    tags = [{"name": "Pegel"}, {"name": param}, {"name": status_tag}]
    tags.extend({"name": tag} for tag in water_body_tags)
    return {
        "name": f"{param.lower()}-pegel-{mstnr}",
        "title": title,
        "license_id": "http://dcat-ap.de/def/licenses/cc-by/4.0",
        "tags": tags,
        "extras": [
            {"key": "uri", "value": f"http://lfu.landsh.de/pegel/{mstnr}/{param}"},
            {"key": "spatial", "value": json.dumps({"type": "Point", "coordinates": [lon, lat]})},
            {"key": "contact_name", "value": contact_name},
        ],
        "resources": [
            {
                "url": url,
                "mimetype": "text/csv",
                "format": "http://publications.europa.eu/resource/authority/file-type/CSV",
            },
            {
                "url": f"https://hsi-sh.de/pegel/od/{mstnr}_{suffix}_messwerte.json",
                "mimetype": "application/json",
                "format": "http://publications.europa.eu/resource/authority/file-type/JSON",
            },
        ],
    }


def _sample_ckan_payload() -> dict[str, object]:
    return {
        "success": True,
        "result": {
            "count": 8,
            "results": [
                # Overview dataset ignored by URI filter
                {
                    "name": "hydrologisches-pegel-messnetz",
                    "title": "Hydrologisches Pegel-Messnetz",
                    "tags": [{"name": "Pegel"}],
                    "extras": [
                        {
                            "key": "uri",
                            "value": "http://registry.gdi-de.org/id/de.sh/1f7866d9-c39c-4e55-823d-3c4faf7d299c",
                        }
                    ],
                    "resources": [],
                },
                # 114069: Q + W, active, matched in LLUR
                _ckan_pkg(
                    mstnr="114069",
                    param="Abfluss",
                    title="Abfluss Pegel Treia - Treene",
                    water_body_tags=("Treene",),
                    status_tag="in Betrieb",
                    lon=9.31701,
                    lat=54.51123,
                    contact_name="LKN, Husum",
                ),
                _ckan_pkg(
                    mstnr="114069",
                    param="Wasserstand",
                    title="Wasserstand Pegel Treia - Treene",
                    water_body_tags=("Treene",),
                    status_tag="in Betrieb",
                    lon=9.31701,
                    lat=54.51123,
                    contact_name="LKN, Husum",
                ),
                # 114396: hyphenated station name, retired, matched in LLUR with stillgelegtAm & pnp=0.0
                _ckan_pkg(
                    mstnr="114396",
                    param="Wasserstand",
                    title="Wasserstand Pegel Westerrade - Struckau - Trave",
                    water_body_tags=("Trave",),
                    status_tag="stillgelegt",
                    lon=10.451,
                    lat=53.932,
                    contact_name="LKN, Kiel",
                ),
                # 114511: stage-only, untagged water body, absent from LLUR, Null Island (0.0, 0.0) sentinel
                _ckan_pkg(
                    mstnr="114511",
                    param="Wasserstand",
                    title="Wasserstand Pegel Bottschlotter See",
                    water_body_tags=(),
                    status_tag="in Betrieb",
                    lon=0.0,
                    lat=0.0,
                    contact_name="LKN, Husum",
                ),
                # 110007: excluded via CKAN "Nordsee" tag
                _ckan_pkg(
                    mstnr="110007",
                    param="Wasserstand",
                    title="Wasserstand Pegel Schlüttsiel AP - Nordsee",
                    water_body_tags=("Nordsee",),
                    lon=8.756,
                    lat=54.681,
                ),
                # 111091: untagged in CKAN, excluded via LLUR fallback gewaesser="Nordsee"
                _ckan_pkg(
                    mstnr="111091",
                    param="Wasserstand",
                    title="Wasserstand Pegel Hooge Schulwarft",
                    water_body_tags=(),
                    lon=8.547,
                    lat=54.571,
                ),
                # 110099: excluded via CKAN "Salzwasserbiotop Beltringharde" tag
                _ckan_pkg(
                    mstnr="110099",
                    param="Wasserstand",
                    title="Wasserstand Pegel Beltringharde - Salzwasserbiotop Beltringharde",
                    water_body_tags=("Salzwasserbiotop Beltringharde",),
                    lon=8.891,
                    lat=54.552,
                ),
            ],
        },
    }


def _sample_llur_csv() -> bytes:
    header = (
        "pegelNummer;pegelName;betreiber;gewaesser;geogrLaenge;geogrBreite;"
        "von;bis;parameter;stillgelegtAm;isDFUE;einzugsgebiet;pnp;pnp_gueltig_ab;gewaesserfolge"
    )
    rows = [
        header,
        "114069;Treia;LKN, Husum;Treene;9.317;54.511;1984-11-02;2020-01-22;Abfluss;;true;481.5;2.350000;1994-11-01;Nordsee/Eider/Treene",
        "114069;Treia;LKN, Husum;Treene;9.317;54.511;1984-11-02;2020-01-22;Wasserstand;;true;481.5;2.350000;1994-11-01;Nordsee/Eider/Treene",
        "114396;Westerrade - Struckau;LKN, Kiel;Trave;10.451;53.932;1996-06-01;1997-10-31;Wasserstand;1997-10-31;false;;0.000000;1996-06-01;",
        "111091;Hooge Schulwarft;LKN, Husum;Nordsee;8.547;54.571;1984-11-01;2020-01-22;Wasserstand;;true;;-5.000000;1990-01-01;",
    ]
    return ("\n".join(rows) + "\n").encode("utf-8")


def test_station_native_table_applies_metadata_only_exclusions_and_preserves_names() -> None:
    from rivretrieve._internal.providers.de_sh.generate_catalogue import station_native_table

    native = station_native_table(
        _sample_ckan_payload(),
        _sample_llur_csv(),
        retrieved_at=RetrievedAt(datetime(2026, 12, 31, 10, 3, 53, tzinfo=UTC)),
    )
    df = native.data
    assert df["station_id"].to_list() == ["114069", "114396", "114511"]
    assert df.schema["has_llur_stammdaten"] == pl.Boolean
    assert df.schema["stillgelegtAm"] == pl.Date
    assert df.schema["pnp_gueltig_ab"] == pl.Date
    assert df.schema["einzugsgebiet"] == pl.Float64
    assert df.schema["pnp"] == pl.Float64

    treia = df.filter(pl.col("station_id") == "114069").row(0, named=True)
    assert treia["station_name"] == "Treia"
    assert treia["water_body_name"] == "Treene"
    assert treia["betriebsstatus"] == "in Betrieb"
    assert treia["contact_name"] == "LKN, Husum"
    assert treia["has_llur_stammdaten"] is True
    assert treia["has_abfluss"] is True
    assert treia["has_wasserstand"] is True
    assert treia["einzugsgebiet"] == pytest.approx(481.5)
    assert treia["gewaesserfolge"] == "Nordsee/Eider/Treene"
    assert treia["pnp"] == pytest.approx(2.35)
    assert treia["pnp_gueltig_ab"] == date(1994, 11, 1)
    assert treia["stillgelegtAm"] is None
    assert treia["abfluss_csv_url"] == "https://hsi-sh.de/pegel/download/114069_q_messwerte.csv"
    assert treia["wasserstand_csv_url"] == "https://hsi-sh.de/pegel/download/114069_w_messwerte.csv"

    westerrade = df.filter(pl.col("station_id") == "114396").row(0, named=True)
    assert westerrade["station_name"] == "Westerrade - Struckau"
    assert westerrade["water_body_name"] == "Trave"
    assert westerrade["betriebsstatus"] == "stillgelegt"
    assert westerrade["stillgelegtAm"] == date(1997, 10, 31)
    assert westerrade["pnp"] == 0.0
    assert westerrade["has_abfluss"] is False
    assert westerrade["has_wasserstand"] is True

    bottschlotter = df.filter(pl.col("station_id") == "114511").row(0, named=True)
    assert bottschlotter["station_name"] == "Bottschlotter See"
    assert bottschlotter["water_body_name"] is None
    assert bottschlotter["has_llur_stammdaten"] is False
    assert bottschlotter["latitude"] is None
    assert bottschlotter["longitude"] is None
    assert bottschlotter["latitude_raw"] == 0.0
    assert bottschlotter["longitude_raw"] == 0.0


def test_station_native_table_rejects_multi_water_body_tags_bad_urls_and_out_of_bounds_coords() -> None:
    from rivretrieve._internal.providers.de_sh.generate_catalogue import station_native_table

    retrieved = RetrievedAt(datetime(2026, 12, 31, 10, 3, 53, tzinfo=UTC))

    # Multi-tag anomaly fails fast
    bad_tags = {
        "success": True,
        "result": {
            "count": 1,
            "results": [
                _ckan_pkg(
                    mstnr="114069",
                    param="Wasserstand",
                    title="Wasserstand Pegel Treia - Treene",
                    water_body_tags=("Treene", "Eider"),
                )
            ],
        },
    }
    with pytest.raises(FatalContractError, match="multiple water-body tags"):
        station_native_table(bad_tags, _sample_llur_csv(), retrieved_at=retrieved)

    # Non-template CSV URL fails fast
    bad_url = {
        "success": True,
        "result": {
            "count": 1,
            "results": [
                _ckan_pkg(
                    mstnr="114069",
                    param="Wasserstand",
                    title="Wasserstand Pegel Treia - Treene",
                    water_body_tags=("Treene",),
                    csv_url="https://hsi-sh.de/pegel/download/unexpected.csv",
                )
            ],
        },
    }
    with pytest.raises(FatalContractError, match="CSV URL"):
        station_native_table(bad_url, _sample_llur_csv(), retrieved_at=retrieved)

    # Out-of-bounds non-(0,0) coordinates fail fast
    bad_coords = {
        "success": True,
        "result": {
            "count": 1,
            "results": [
                _ckan_pkg(
                    mstnr="114069",
                    param="Wasserstand",
                    title="Wasserstand Pegel Treia - Treene",
                    water_body_tags=("Treene",),
                    lon=15.0,
                    lat=48.0,
                )
            ],
        },
    }
    with pytest.raises(FatalContractError, match="outside Schleswig-Holstein"):
        station_native_table(bad_coords, _sample_llur_csv(), retrieved_at=retrieved)


def test_build_and_publish_format_v4_catalogue_roundtrip(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues.plugin import BuiltCatalogue, publish_catalogue_plugin
    from rivretrieve._internal.providers.de_sh.catalogue_build import CATALOGUE_PLUGIN
    from rivretrieve._internal.providers.de_sh.generate_catalogue import build_catalogue, station_native_table
    from rivretrieve._internal.providers.de_sh.origins import (
        STATION_CATALOGUE_ORIGINS,
        build_acquisition_provenance,
    )

    retrieved_at = datetime(2026, 12, 31, 10, 3, 53, tzinfo=UTC)
    native = station_native_table(
        _sample_ckan_payload(),
        _sample_llur_csv(),
        retrieved_at=RetrievedAt(retrieved_at),
    )

    rec_ckan = RecordingReference(
        recording_id="de-sh-ckan-lfu-pegel-all",
        repository_path="maintenance/catalogue/de_sh/official/access_web/de-sh-ckan-lfu-pegel-all.body",
        source_url="https://opendata.schleswig-holstein.de/api/3/action/package_search?fq=organization:lfu+AND+tags:Pegel&rows=1000",
        retrieved_at=retrieved_at,
        media_type="application/json",
        sha256="a" * 64,
    )
    rec_llur_csv = RecordingReference(
        recording_id="de-sh-llur-pegel-csv",
        repository_path="maintenance/catalogue/de_sh/official/access_web/de-sh-llur-pegel-csv.body",
        source_url="https://opendata.schleswig-holstein.de/dataset/a78f23ef-7180-4274-96a3-b32150359035/resource/ea7a76cc-0ef5-4d01-8f63-4152f44a1556/download/pegel.csv",
        retrieved_at=retrieved_at,
        media_type="text/csv",
        sha256="b" * 64,
    )
    rec_llur_schema = RecordingReference(
        recording_id="de-sh-llur-pegel-stammdaten-json",
        repository_path="maintenance/catalogue/de_sh/official/access_web/de-sh-llur-pegel-stammdaten-json.body",
        source_url="https://opendata.schleswig-holstein.de/dataset/a78f23ef-7180-4274-96a3-b32150359035/resource/40cfad89-b3cc-4d6c-9b6d-465c271366cb/download/pegel-stammdaten.json",
        retrieved_at=retrieved_at,
        media_type="application/json",
        sha256="c" * 64,
    )
    rec_llur_pkg = RecordingReference(
        recording_id="de-sh-ckan-pkg-pegel-stammdaten",
        repository_path="maintenance/catalogue/de_sh/official/access_web/de-sh-ckan-pkg-pegel-stammdaten.body",
        source_url="https://opendata.schleswig-holstein.de/api/3/action/package_show?id=pegel-stammdaten",
        retrieved_at=retrieved_at,
        media_type="application/json",
        sha256="d" * 64,
    )
    rec_schema_q = RecordingReference(
        recording_id="de-sh-schema-abfluss",
        repository_path="maintenance/catalogue/de_sh/official/access_web/de-sh-schema-abfluss.body",
        source_url="https://opendata.schleswig-holstein.de/schema/pegel-abfluss.json",
        retrieved_at=retrieved_at,
        media_type="application/json",
        sha256="e" * 64,
    )
    rec_schema_w = RecordingReference(
        recording_id="de-sh-schema-wasserstand",
        repository_path="maintenance/catalogue/de_sh/official/access_web/de-sh-schema-wasserstand.body",
        source_url="https://opendata.schleswig-holstein.de/schema/pegel-wasserstand.json",
        retrieved_at=retrieved_at,
        media_type="application/json",
        sha256="f" * 64,
    )

    acquisitions = (
        AcquisitionRecord(
            acquisition_id="de-sh-catalogue-ckan-2026-12-31",
            method="http_request",
            instant_type="retrieval",
            retrieved_at_start=retrieved_at,
            description="Synthetic CKAN LfU SH Pegel search",
            requested_from=(rec_ckan.source_url,),
            recording_ids=("de-sh-ckan-lfu-pegel-all",),
        ),
        AcquisitionRecord(
            acquisition_id="de-sh-catalogue-llur-2026-12-31",
            method="http_campaign",
            instant_type="retrieval",
            retrieved_at_start=retrieved_at,
            description="Synthetic LLUR pegel-stammdaten supplement",
            requested_from=(rec_llur_csv.source_url, rec_llur_schema.source_url),
            recording_ids=(
                "de-sh-llur-pegel-csv",
                "de-sh-llur-pegel-stammdaten-json",
            ),
        ),
        AcquisitionRecord(
            acquisition_id="de-sh-terms-llur-2026-12-31",
            method="http_request",
            instant_type="retrieval",
            retrieved_at_start=retrieved_at,
            description="Synthetic LLUR CKAN package terms capture",
            requested_from=(rec_llur_pkg.source_url,),
            recording_ids=("de-sh-ckan-pkg-pegel-stammdaten",),
        ),
        AcquisitionRecord(
            acquisition_id="de-sh-schemas-2026-12-31",
            method="http_campaign",
            instant_type="retrieval",
            retrieved_at_start=retrieved_at,
            description="Synthetic Frictionless schema capture",
            requested_from=(rec_schema_q.source_url, rec_schema_w.source_url),
            recording_ids=("de-sh-schema-abfluss", "de-sh-schema-wasserstand"),
        ),
    )
    source_bindings = (
        FactBinding(
            fact_group="de_sh_ckan_sources",
            source_id="de_sh",
            acquisition_id="de-sh-catalogue-ckan-2026-12-31",
            facts=(
                "source.station.ckan_lfu_pegel",
                "source.product.ckan_pegel_listings",
                "source.station_product.ckan_membership",
                "source.provider.terms_lfu_cc_by_4",
            ),
        ),
        FactBinding(
            fact_group="de_sh_llur_sources",
            source_id="de_sh",
            acquisition_id="de-sh-catalogue-llur-2026-12-31",
            facts=(
                "source.station.llur_stammdaten",
                "source.station.llur_einzugsgebiet_unit",
            ),
        ),
        FactBinding(
            fact_group="de_sh_llur_terms",
            source_id="de_sh",
            acquisition_id="de-sh-terms-llur-2026-12-31",
            facts=("source.provider.terms_llur_dl_by_de_2",),
        ),
        FactBinding(
            fact_group="de_sh_frictionless_schemas",
            source_id="de_sh",
            acquisition_id="de-sh-schemas-2026-12-31",
            facts=("source.product.frictionless_schemas",),
        ),
    )
    statements = (
        SourceStatement(
            kind="terms",
            verification_status="verified_public_recording",
            fact="source.provider.terms_lfu_cc_by_4",
            recording_id="de-sh-ckan-lfu-pegel-all",
            exact_text='"license_id": "http://dcat-ap.de/def/licenses/cc-by/4.0"',
        ),
        SourceStatement(
            kind="terms",
            verification_status="verified_public_recording",
            fact="source.provider.terms_llur_dl_by_de_2",
            recording_id="de-sh-ckan-pkg-pegel-stammdaten",
            exact_text='"license_id": "http://dcat-ap.de/def/licenses/dl-by-de/2.0"',
        ),
    )

    native_bytes = b"synthetic-de-sh-native"
    native_sha = sha256(native_bytes).hexdigest()
    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/de_sh/official/native.parquet",
            revision="0" * 40,
            sha256=native_sha,
            byte_size=len(native_bytes),
        ),
        (rec_ckan, rec_llur_csv, rec_llur_schema, rec_llur_pkg, rec_schema_q, rec_schema_w),
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )

    catalogue = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 31),
        provenance=provenance,
    )
    assert catalogue.provider_info["license"] is None
    assert catalogue.provider_info["citation"] is None
    crs_by_station = dict(
        zip(catalogue.stations["station_id"].to_list(), catalogue.stations["crs"].to_list(), strict=True)
    )
    assert crs_by_station == {"114069": "EPSG:4326", "114396": "EPSG:4326", "114511": "unknown"}
    assert catalogue.products["product_id"].to_list() == ["abfluss", "wasserstand"]
    assert catalogue.products["frequency"].unique().to_list() == ["unknown"]
    assert catalogue.station_products.height == 4
    assert catalogue.station_products["availability"].cast(pl.String).unique().to_list() == ["unknown"]

    def _ref(
        artifact_id: str,
        digest: str,
        size: int = 10,
        role: Literal["publisher_original", "response_recording", "derived_input"] = "response_recording",
    ) -> ArchiveMemberReference:
        return ArchiveMemberReference(
            archive_repository="https://github.com/RivRetrieve/verification-evidence",
            archive_revision="0" * 40,
            collection_id="de_sh-access-2026-12-31-v1",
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
            repository_path="src/rivretrieve/_internal/providers/de_sh/catalogue_build.py",
            symbol="CATALOGUE_PLUGIN",
        ),
        declarations=(
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/origins.py",
                symbol="build_acquisition_provenance",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/origins.py",
                symbol="STATION_METADATA_FIELDS",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/origins.py",
                symbol="STATION_METADATA_NOTICE",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/annotations.py",
                symbol="DE_SH_ABFLUSS_OBSERVATION_SCHEMA",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/annotations.py",
                symbol="DE_SH_WASSERSTAND_OBSERVATION_SCHEMA",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/series.py",
                symbol="PRODUCT_SPECS",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/series.py",
                symbol="placeholder_physical_facts",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/series.py",
                symbol="physical_facts",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/series.py",
                symbol="describe_catalogue_placeholders",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/station_metadata.py",
                symbol="project_station_metadata",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/generate_catalogue.py",
                symbol="build_catalogue",
            ),
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="0" * 40,
                repository_path="src/rivretrieve/_internal/providers/de_sh/generate_catalogue.py",
                symbol="read_catalogue_sources",
            ),
        ),
        inputs=(
            RetainedInputUse(
                reference=_ref("de-sh-native-table", native_sha, len(native_bytes), role="derived_input"),
                usage="native_table",
                facts=(
                    "source.station.ckan_lfu_pegel",
                    "source.station.llur_stammdaten",
                    "source.product.ckan_pegel_listings",
                    "source.station_product.ckan_membership",
                ),
            ),
            RetainedInputUse(
                reference=_ref("de-sh-ckan-lfu-pegel-all-body", rec_ckan.sha256),
                usage="recording",
                facts=(
                    "source.station.ckan_lfu_pegel",
                    "source.product.ckan_pegel_listings",
                    "source.station_product.ckan_membership",
                    "source.provider.terms_lfu_cc_by_4",
                ),
            ),
            RetainedInputUse(
                reference=_ref("de-sh-llur-pegel-csv-body", rec_llur_csv.sha256),
                usage="recording",
                facts=("source.station.llur_stammdaten",),
            ),
            RetainedInputUse(
                reference=_ref("de-sh-llur-pegel-stammdaten-json-body", rec_llur_schema.sha256),
                usage="recording",
                facts=("source.station.llur_einzugsgebiet_unit",),
            ),
            RetainedInputUse(
                reference=_ref("de-sh-ckan-pkg-pegel-stammdaten-body", rec_llur_pkg.sha256),
                usage="recording",
                facts=("source.provider.terms_llur_dl_by_de_2",),
            ),
            RetainedInputUse(
                reference=_ref("de-sh-schema-abfluss-body", rec_schema_q.sha256),
                usage="recording",
                facts=("source.product.frictionless_schemas",),
            ),
            RetainedInputUse(
                reference=_ref("de-sh-schema-wasserstand-body", rec_schema_w.sha256),
                usage="recording",
                facts=("source.product.frictionless_schemas",),
            ),
        ),
    )

    out_dir = tmp_path / "de_sh_cat"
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
            metadata_field_catalog=catalogue.metadata_field_catalog,
        ),
        out_dir,
        build_inputs=build_inputs,
        native_table=native,
    )
    fmt = json.loads((out_dir / "format.json").read_text(encoding="utf-8"))
    assert fmt["catalogue_format_version"] == CATALOGUE_FORMAT_VERSION == 4
    artifact = load_packaged_catalogue_artifact(out_dir, on_issue="raise")
    assert artifact.provider_info["provider_id"] == "de_sh"
    assert artifact.stations.height == 3

    meta = pl.read_parquet(out_dir / "station_metadata.parquet").sort("station_id")
    assert meta["station_name"].to_list() == ["Treia", "Westerrade - Struckau", "Bottschlotter See"]
    assert meta["water_body_name"].to_list() == ["Treene", "Trave", None]
    assert meta["drainage_area_km2"].to_list() == [481.5, None, None]
    assert meta["elevation_m"].null_count() == 3
    assert meta["elevation_datum"].null_count() == 3
    assert meta["pnp"].to_list() == [2.35, 0.0, None]
    assert meta["source_scopes"].to_list() == [
        ["ckan_lfu", "llur_stammdaten"],
        ["ckan_lfu", "llur_stammdaten"],
        ["ckan_lfu"],
    ]

    field_catalog = json.loads((out_dir / METADATA_FIELD_CATALOG_FILENAME).read_text(encoding="utf-8"))
    by_col = {entry["column"]: entry for entry in field_catalog}
    assert by_col["source_scopes"]["dtype"] == "List(String)"
    assert by_col["pnp"]["core_column"] is None
    assert by_col["einzugsgebiet"]["core_column"] == "drainage_area_km2"
    assert by_col["einzugsgebiet"]["source_unit"] == "km²"
    assert "has_llur_stammdaten" not in by_col
    assert "abfluss_csv_url" not in by_col


def test_packaged_de_sh_offline_discovery_format_v4_metadata_and_dual_licence() -> None:
    import rivretrieve as rr

    providers = rr.providers()
    assert "de_sh" in providers["provider_id"].to_list()
    assert sorted(rr.products("de_sh")) == ["abfluss", "wasserstand"]

    sel = rr.find(provider="de_sh")
    assert len(sel.locations) == 514
    assert {loc.crs for loc in sel.locations} == {"EPSG:4326", "unknown"}

    missing_coords = [loc for loc in sel.locations if loc.latitude is None or loc.longitude is None]
    assert [loc.station_id for loc in missing_coords] == ["114511"]
    assert [loc.crs for loc in missing_coords] == ["unknown"]

    packaged_sp = pl.read_parquet(
        Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/de_sh/catalogue/station_products.parquet"
    )
    assert packaged_sp.height == 735
    assert packaged_sp.filter(pl.col("product_id") == "abfluss").height == 221
    assert packaged_sp.filter(pl.col("product_id") == "wasserstand").height == 514
    assert packaged_sp["availability"].cast(pl.String).unique().to_list() == ["unknown"]
    assert packaged_sp["published_record_start_date"].null_count() == 735
    assert packaged_sp["published_record_end_date"].null_count() == 735

    core_meta = rr.metadata(sel)
    assert core_meta.height == 514
    assert core_meta["station_name"].null_count() == 0
    assert core_meta["water_body_name"].drop_nulls().len() == 446
    assert core_meta["drainage_area_km2"].drop_nulls().len() == 384
    assert core_meta["elevation_m"].null_count() == 514
    assert core_meta["elevation_datum"].null_count() == 514

    extra_meta = rr.metadata(sel, extra=True)
    assert extra_meta.height == 514
    assert extra_meta.schema["stillgelegtAm"] == pl.Date
    assert extra_meta.schema["pnp_gueltig_ab"] == pl.Date
    assert extra_meta.schema["source_scopes"] == pl.List(pl.String)
    assert extra_meta["pnp"].drop_nulls().len() == 463
    assert extra_meta.filter(pl.col("pnp") == 0.0).height == 136
    assert extra_meta["stillgelegtAm"].drop_nulls().len() == 161
    assert extra_meta["gewaesserfolge"].drop_nulls().len() == 91
    assert extra_meta.filter(pl.col("source_scopes").list.contains("llur_stammdaten")).height == 465
    assert extra_meta.filter(pl.col("source_scopes").list.len() == 1).height == 49
    for withheld_col in ("has_llur_stammdaten", "abfluss_csv_url", "wasserstand_csv_url", "latitude_raw"):
        assert withheld_col not in extra_meta.columns

    fields_df = rr.metadata_fields("de_sh")
    assert fields_df.height == 10
    assert fields_df.filter(pl.col("column") == "pnp").row(0, named=True)["core_column"] is None
    assert fields_df.filter(pl.col("column") == "einzugsgebiet").row(0, named=True)["source_unit"] == "km²"

    descriptor = rr.describe("de_sh")
    assert descriptor["name"] == "rivretrieve-de_sh-catalogue"
    assert "license" not in descriptor
    assert "citation" not in descriptor

    evidence = rr.provenance("de_sh")
    terms_statements = [st for rec in evidence.header.source_records for st in rec.statements if st.kind == "terms"]
    assert len(terms_statements) == 5

    cat_dir = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/de_sh/catalogue"
    packaged_ss = pl.read_parquet(cat_dir / "source_series.parquet").sort("product_id")
    assert packaged_ss["product_id"].to_list() == ["abfluss", "wasserstand"]
    assert packaged_ss["identity_namespace"].to_list() == ["de_sh.abfluss", "de_sh.wasserstand"]
    assert packaged_ss["identity_origin"].to_list() == ["response", "response"]
    assert packaged_ss["identity_published_id"].null_count() == 2
    assert packaged_ss["variant"].null_count() == 2
    for ev_list in packaged_ss["identity_evidence"].to_list():
        assert "catalogue:de_sh:source.product.frictionless_schemas" in ev_list

    packaged_pf = pl.read_parquet(cat_dir / "physical_facts.parquet")
    pf_by_qty = {row["quantity"]: row for row in packaged_pf.to_dicts()}
    assert pf_by_qty["discharge"]["source_unit"] == "m3/s"
    assert pf_by_qty["discharge"]["time_zone_state"] == "source_silent"
    assert pf_by_qty["discharge"]["frequency_state"] == "not_established"
    assert pf_by_qty["stage"]["source_unit"] == "cm"
    assert pf_by_qty["stage"]["time_zone"] == "+01:00"
    assert pf_by_qty["stage"]["time_zone_state"] == "known"
    assert pf_by_qty["stage"]["vertical_reference_state"] == "source_silent"
    assert pf_by_qty["stage"]["vertical_datum_state"] == "source_silent"
    assert pf_by_qty["stage"]["clipping_axis"] == "source_timestamp"
    assert "source.product.frictionless_schemas" in evidence.facts["name"].to_list()
    assert "de_sh_frictionless_schemas" in evidence.bindings["fact_group"].to_list()


def test_selected_supporting_inputs_maps_capture_receipts_and_requires_them() -> None:
    from rivretrieve._internal.acquisition_provenance import AcquisitionProvenance
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.providers.de_sh import generate_catalogue as gen

    cat_dir = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/de_sh/catalogue"
    evidence = load_packaged_catalogue_artifact(cat_dir, on_issue="raise").acquisition_provenance
    assert evidence is not None
    provenance = reconstruct_provenance(evidence)
    assert isinstance(provenance, AcquisitionProvenance)

    first_body = provenance.source_records[0].evidence[0].recording.repository_path
    receipt_path = first_body.removesuffix(".body") + ".receipt.json"
    supported = gen.selected_supporting_inputs(
        provenance, {"captures": [{"body": first_body, "receipt": receipt_path}]}
    )
    assert list(supported) == [receipt_path]
    assert len(supported[receipt_path]) >= 1

    with pytest.raises(KeyError):
        gen.selected_supporting_inputs(provenance, {"captures": [{"body": first_body}]})


def test_parse_optional_float_rejects_underscore_literals() -> None:
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.de_sh.generate_catalogue import _parse_optional_float

    assert _parse_optional_float("480.72", field="einzugsgebiet", station_id="114069") == pytest.approx(480.72)
    assert _parse_optional_float("", field="einzugsgebiet", station_id="114069") is None
    with pytest.raises(FatalContractError, match="invalid float"):
        _parse_optional_float("1_000.5", field="einzugsgebiet", station_id="114069")
