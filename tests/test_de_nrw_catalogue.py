"""Unit and offline v4 publication tests for Germany NRW LANUK OpenGeodata (``de_nrw``) Step 2 catalogue."""

from __future__ import annotations

import io
import json
import struct
import zipfile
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
    RetainedInputUse,
    SourceStatement,
)
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_nrw.catalogue_build import CATALOGUE_PLUGIN
from rivretrieve._internal.providers.de_nrw.generate_catalogue import (
    build_catalogue,
    parse_hydro_zip_cd_members,
    station_native_table,
)
from rivretrieve._internal.providers.de_nrw.origins import (
    STATION_CATALOGUE_ORIGINS,
    build_acquisition_provenance,
)
from rivretrieve._internal.providers.de_nrw.series import (
    parse_hydro_csv_filename,
)


def _make_zip_bytes(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _make_minimal_shapefile_zip(rows: list[dict[str, str]]) -> bytes:
    """Build a minimal valid ESRI Shapefile ZIP (.dbf + .prj) with the LANUK NRW DBF schema."""
    field_specs = [
        ("sttn_nm", "C", 40),
        ("WISKI", "C", 20),
        ("statn_d", "N", 24),
        ("Info_1", "C", 10),
        ("Meldpgl", "C", 10),
        ("Dtnpflg", "C", 30),
        ("Hygon", "C", 20),
        ("Mttlwrt", "C", 10),
        ("Zweck", "C", 35),
        ("Betrebr", "C", 25),
        ("KOORDX", "N", 24),
        ("KOORDYY", "N", 24),
        ("UTMZone", "C", 10),
        ("Errchtn", "N", 9),
        ("GewS", "N", 16),
        ("EZG", "N", 16),
        ("Nllpnkt", "N", 16),
        ("Kommune", "C", 25),
        ("Kreis", "C", 25),
    ]
    rec_len = 1 + sum(length for _, _, length in field_specs)
    hdr_len = 32 + 32 * len(field_specs) + 1
    header = struct.pack("<BBBBIHH20x", 3, 24, 6, 12, len(rows), hdr_len, rec_len)
    field_bytes = b"".join(
        struct.pack("<11sc4xBB14x", name.encode("ascii").ljust(11, b"\x00"), ftype.encode("ascii"), flen, 0)
        for name, ftype, flen in field_specs
    )
    records = []
    for row in rows:
        parts = [b" "]
        for name, ftype, flen in field_specs:
            val = row.get(name, "").encode("cp1252")
            parts.append(val.rjust(flen, b" ") if ftype == "N" else val.ljust(flen, b" "))
        records.append(b"".join(parts))
    dbf = header + field_bytes + b"\x0d" + b"".join(records) + b"\x1a"
    prj = (
        b'PROJCS["ETRS_1989_UTM_Zone_32N",GEOGCS["GCS_ETRS_1989",'
        b'DATUM["D_ETRS_1989",SPHEROID["GRS_1980",6378137.0,298.257222101]],'
        b'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],'
        b'PROJECTION["Transverse_Mercator"],PARAMETER["False_Easting",500000.0],'
        b'PARAMETER["False_Northing",0.0],PARAMETER["Central_Meridian",9.0],'
        b'PARAMETER["Scale_Factor",0.9996],PARAMETER["Latitude_Of_Origin",0.0],UNIT["Meter",1.0]]'
    )
    return _make_zip_bytes(
        {
            "Hydrologische-Stationen-NRW_EPSG25832.dbf": dbf,
            "Hydrologische-Stationen-NRW_EPSG25832.prj": prj,
        }
    )


def test_parse_hydro_csv_filename_supports_all_five_unit_variants() -> None:
    parsed = [
        parse_hydro_csv_filename("2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv"),
        parse_hydro_csv_filename("2766424000100_Rehringhausen_1950-1959_Abfluss_ls.csv"),
        parse_hydro_csv_filename("2785790000300_Kesseler 3_1910-1919_Wasserstand_cm.csv"),
        parse_hydro_csv_filename("2721221000100_Lahnhof 1_1950-1959_Wasserstand_mm.csv"),
        parse_hydro_csv_filename("2785710000100_Hovestadt_2020-2025_Wasserstand_m.csv"),
    ]
    assert [(p.station_id, p.station_name, p.product_id, p.source_unit) for p in parsed] == [
        ("2718193000100", "Ahrhuette-Neuhof", "discharge", "m3/s"),
        ("2766424000100", "Rehringhausen", "discharge", "l/s"),
        ("2785790000300", "Kesseler 3", "stage", "cm"),
        ("2721221000100", "Lahnhof 1", "stage", "mm"),
        ("2785710000100", "Hovestadt", "stage", "m"),
    ]
    with pytest.raises(FatalContractError):
        parse_hydro_csv_filename("unexpected_name.csv")


def test_parse_hydro_zip_cd_members_reads_full_and_tail_slices() -> None:
    raw_zip = _make_zip_bytes(
        {
            "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": b"x" * 2048,
            "2766424000100_Rehringhausen_2020-2025_Abfluss_ls.csv": b"y" * 2048,
        }
    )
    expected = (
        "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv",
        "2766424000100_Rehringhausen_2020-2025_Abfluss_ls.csv",
    )
    assert parse_hydro_zip_cd_members(raw_zip) == expected
    assert parse_hydro_zip_cd_members(raw_zip[-512:]) == expected
    with pytest.raises(FatalContractError):
        parse_hydro_zip_cd_members(b"not a zip central directory")


def test_station_native_table_and_v4_catalogue_handle_reconciliation_coords_units_and_sentinels(
    tmp_path: Path,
) -> None:
    csv_text = "\n".join(
        [
            "station_name;station_id;Meldepegel;Datenpfleger;Mittelwert;Zweck;Betreiber;KOORDX;KOORDYY;UTMZone;Errichtung;GewS;EZG;Nullpunkt;Kommune;Kreis;Name",
            # Primary CSV station with EPSG:25832 + EZG=0 sentinel + Nullpunkt=9999.9 sentinel + l/s & mm units
            "Rehringhausen;2766424000100;nein;LANUV, Hagen;#NV;Grundmessnetz des Landes;LANUV, NRW;421589;5654000;32U;19571101;1.2;0;9999.9;Olpe;Olpe;Ruhreinzugsgebiet_NRW",
            # Primary CSV station with EZG=NA and normal Nullpunkt + m3/s & cm units
            "Ahrhütte-Neuhof;2718193000100;nein;LANUV, Eschweiler;24;Grundmessnetz des Landes;LANUV, NRW;339937.1385;5583651.051;32U;19861101;71.5;NA;340.587;Blankenheim;Euskirchen;Ahreinzugsgebiet_NRW",
            # Listed CSV station with ZERO ZIP members -> must be dropped
            "Unused_Gauge;9999999000100;nein;LANUV, NRW;10;Grundmessnetz des Landes;LANUV, NRW;350000;5650000;32U;19900101;2.0;12.3;100.0;Foo;Bar;Ruhreinzugsgebiet_NRW",
            # All-NA Emscher spatial-join artifact row -> must be dropped
            "NA;NA;NA;NA;NA;NA;NA;NA;NA;NA;NA;NA;NA;NA;NA;NA;Emschereinzugsgebiet_NRW",
        ]
    )
    hydro_csv_zip = _make_zip_bytes({"Hydrologische-Stationen-NRW_EPSG25832.csv": csv_text.encode("cp1252")})
    hydro_shape_zip = _make_minimal_shapefile_zip(
        [
            # Valid Shapefile-only station (Uchtdorf) that appears in ZIP -> recovered with EPSG:25832
            {
                "sttn_nm": "Uchtdorf",
                "statn_d": "4589000000100.0000000000",
                "Meldpgl": "nein",
                "Dtnpflg": "LANUV, Minden",
                "Zweck": "Sondermessnetz des Landes",
                "Betrebr": "LANUV, NRW",
                "KOORDX": "506784.8394",
                "KOORDYY": "5778823.548",
                "UTMZone": "32U",
                "Errchtn": "20040401",
                "GewS": "5.247",
                "EZG": "104.92",
                "Nllpnkt": "70.397",
                "Kommune": "Rinteln",
                "Kreis": "",
            },
            # Broken Shapefile-only station (KOORDX=356.537 missing x1000) -> masked to null/unknown
            {
                "sttn_nm": "Stadtlohn_Schanzring",
                "statn_d": "9284500000200.0000000000",
                "Meldpgl": "ja",
                "Dtnpflg": "LANUV, Recklinghausen",
                "Zweck": "Verdichtungsmessnetz des Landes",
                "Betrebr": "LANUV, NRW",
                "KOORDX": "356.537",
                "KOORDYY": "5762523.51",
                "UTMZone": "32U",
                "Errchtn": "20170626",
                "GewS": "41.541",
                "EZG": "70.126",
                "Nllpnkt": "231.34",
                "Kommune": "",
                "Kreis": "Borken",
            },
        ]
    )
    hygon_txt = "\n".join(
        [
            "station_latitude;station_longitude;station_name;station_no;catchment_no;catchment_name",
            # Post-2024 fallback station with native WGS84 + Wasserstand_m
            "51.6596912885462;8.1441578321328;Hovestadt;2785710000100;278;Lippeeinzugsgebiet",
        ]
    ).encode("utf-8")

    cd_payloads = {
        "q/sample_q.cd.bin": _make_zip_bytes(
            {
                "2766424000100_Rehringhausen_2020-2025_Abfluss_ls.csv": b"h\n",
                "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": b"h\n",
                "4589000000100_Uchtdorf_2020-2025_Abfluss_m3s.csv": b"h\n",
                "4611900000100_Detmold_1980-1989_Abfluss_m3s.csv": b"h\n",
            }
        ),
        "w/sample_w.cd.bin": _make_zip_bytes(
            {
                "2766424000100_Rehringhausen_2020-2025_Wasserstand_mm.csv": b"h\n",
                "2718193000100_Ahrhuette-Neuhof_2020-2025_Wasserstand_cm.csv": b"h\n",
                "2785710000100_Hovestadt_2020-2025_Wasserstand_m.csv": b"h\n",
                "9284500000200_Stadtlohn_Schanzring_2020-2025_Wasserstand_cm.csv": b"h\n",
            }
        ),
    }

    native = station_native_table(
        hydro_csv_zip=hydro_csv_zip,
        hydro_shape_zip=hydro_shape_zip,
        hygon_stations_txt=hygon_txt,
        zip_cd_payloads=cd_payloads,
        retrieved_at=RetrievedAt(datetime(2026, 12, 31, 10, 50, tzinfo=UTC)),
    )
    assert native.data["station_id"].to_list() == [
        "2718193000100",
        "2766424000100",
        "2785710000100",
        "4589000000100",
        "4611900000100",
        "9284500000200",
    ]
    assert "9999999000100" not in native.data["station_id"].to_list()

    # Build full v4 catalogue and verify stations, products, units, and verbatim sentinels
    rec_path = "maintenance/catalogue/de_nrw/official/access_web/de-nrw-govdata-dl-de-zero-2-0.body"
    rec_file = tmp_path / rec_path
    rec_file.parent.mkdir(parents=True, exist_ok=True)
    rec_bytes = b"Datenlizenz Deutschland \xe2\x80\x93 Zero \xe2\x80\x93 Version 2.0\n"
    rec_file.write_bytes(rec_bytes)
    import hashlib

    rec_sha = hashlib.sha256(rec_bytes).hexdigest()
    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/de_nrw/official/native.parquet",
            revision="0" * 40,
            sha256="a" * 64,
            byte_size=123,
        ),
        recordings=(
            RecordingReference(
                recording_id="de-nrw-govdata-dl-de-zero-2-0",
                repository_path=rec_path,
                source_url="https://www.govdata.de/dl-de/zero-2-0",
                retrieved_at=datetime(2026, 12, 31, 10, 13, tzinfo=UTC),
                media_type="text/html",
                sha256=rec_sha,
            ),
        ),
        acquisitions=(
            AcquisitionRecord(
                acquisition_id="de-nrw-access-2026-12-31",
                method="http_request",
                instant_type="retrieval",
                description="Synthetic test access capture",
                requested_from=("https://www.govdata.de/dl-de/zero-2-0",),
                retrieved_at_start=datetime(2026, 12, 31, 10, 13, tzinfo=UTC),
                recording_ids=("de-nrw-govdata-dl-de-zero-2-0",),
            ),
        ),
        source_bindings=(
            FactBinding(
                fact_group="synthetic_de_nrw",
                facts=(
                    "source.station.hydro_table",
                    "source.station.hydro_table_schema",
                    "source.station.crs_etrs89_utm32",
                    "source.station.hygon_wgs84_fallback",
                    "source.product.hydro_archive_columns",
                    "source.series.meaning_witnesses",
                    "source.station_product.zip_cd_membership",
                    "source.provider.license_dl_de_zero",
                ),
                source_id="de_nrw",
                acquisition_id="de-nrw-access-2026-12-31",
            ),
        ),
        statements=(
            SourceStatement(
                kind="license",
                exact_text="Datenlizenz Deutschland – Zero – Version 2.0",
                fact="source.provider.license_dl_de_zero",
                recording_id="de-nrw-govdata-dl-de-zero-2-0",
                verification_status="verified_public_recording",
            ),
        ),
    )

    generated = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 31),
        provenance=provenance,
    )
    assert generated.provider_info["license"] == "Datenlizenz Deutschland – Zero – Version 2.0"
    assert generated.provider_info["citation"] is None
    assert str(generated.provider_info["bulk_observations"]).startswith("true:")

    st = generated.stations.sort("station_id")
    by_id = {row["station_id"]: row for row in st.iter_rows(named=True)}
    # Primary EPSG:25832 reprojected cleanly
    assert by_id["2718193000100"]["crs"] == "EPSG:4326"
    assert 50.3 < by_id["2718193000100"]["latitude"] < 50.6
    # Recovered Shapefile Uchtdorf
    assert by_id["4589000000100"]["crs"] == "EPSG:4326"
    assert 52.1 < by_id["4589000000100"]["latitude"] < 52.2
    # OpenHygon WGS84 fallback
    assert by_id["2785710000100"]["crs"] == "EPSG:4326"
    assert by_id["2785710000100"]["latitude"] == pytest.approx(51.6596912885462)
    # Broken Stadtlohn KOORDX=356.537 masked to unknown/null
    assert by_id["9284500000200"]["crs"] == "unknown"
    assert by_id["9284500000200"]["latitude"] is None
    # Archive-only historical station masked to unknown/null
    assert by_id["4611900000100"]["crs"] == "unknown"
    assert by_id["4611900000100"]["latitude"] is None

    # Verify per-station native units in source_descriptions
    units_by_pair = {
        (sid, d.product_id): d.facts[0].source_unit.value
        for d in generated.source_descriptions.descriptions
        for sid in d.station_ids
    }
    assert units_by_pair[("2766424000100", "discharge")] == "l/s"
    assert units_by_pair[("2766424000100", "stage")] == "mm"
    assert units_by_pair[("2718193000100", "discharge")] == "m³/s"
    assert units_by_pair[("2718193000100", "stage")] == "cm"
    assert units_by_pair[("2785710000100", "stage")] == "m"

    # Publish Format v4 directory and verify station_metadata.parquet preserves verbatim 0.0 / 9999.9
    out_dir = tmp_path / "catalogue"
    rev = "0" * 40
    synthetic_ref = ArchiveMemberReference(
        archive_repository="https://github.com/RivRetrieve/verification-evidence",
        archive_revision=rev,
        collection_id="de_nrw-synthetic-test",
        manifest_sha256="b" * 64,
        artifact_id="synthetic-native",
        sha256="a" * 64,
        byte_size=123,
        role="derived_input",
    )
    build_inputs = CatalogueBuildInputs(
        build=CodeReference(
            repository="https://github.com/RivRetrieve/RivRetrieve",
            revision=rev,
            repository_path="src/rivretrieve/_internal/providers/de_nrw/catalogue_build.py",
            symbol="CATALOGUE_PLUGIN",
        ),
        declarations=tuple(
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision=rev,
                repository_path=path,
                symbol=symbol,
            )
            for path, symbol in CATALOGUE_PLUGIN.declaration_locations
            if path.startswith("src/")
        ),
        inputs=(
            RetainedInputUse(
                reference=synthetic_ref,
                usage="native_table",
                facts=(
                    "source.station.hydro_table",
                    "source.station.hydro_table_schema",
                    "source.station.crs_etrs89_utm32",
                    "source.station.hygon_wgs84_fallback",
                ),
            ),
        ),
    )
    publish_catalogue_dir(
        out_dir,
        provider_info=generated.provider_info,
        products=generated.products,
        stations=generated.stations,
        station_products=generated.station_products,
        provenance=generated.acquisition_provenance,
        origins=(STATION_CATALOGUE_ORIGINS,),
        build_inputs=build_inputs,
        native_table=native,
        metadata_fields=CATALOGUE_PLUGIN.station_metadata_fields,
        station_metadata_notice=CATALOGUE_PLUGIN.station_metadata_notice,
        source_descriptions=generated.source_descriptions,
    )
    assert (out_dir / "format.json").is_file()
    assert (out_dir / "croissant.json").is_file()
    sm_df = pl.read_parquet(out_dir / "station_metadata.parquet")
    sm_by_id = {row["station_id"]: row for row in sm_df.iter_rows(named=True)}
    assert sm_by_id["2766424000100"]["drainage_area_km2"] == 0.0
    assert sm_by_id["2766424000100"]["elevation_m"] == 9999.9
    assert sm_by_id["2718193000100"]["drainage_area_km2"] is None
    assert sm_by_id["2718193000100"]["elevation_m"] == pytest.approx(340.587)
    assert sm_by_id["2718193000100"]["Errichtung"] == date(1986, 11, 1)
    assert sm_by_id["2718193000100"]["water_body_name"] is None
    assert sm_by_id["2718193000100"]["elevation_datum"] is None
    assert sm_by_id["4611900000100"]["station_name"] == "Detmold"
    assert sm_by_id["2785710000100"]["station_name"] == "Hovestadt"
    prov_json = json.loads((out_dir / "provider.json").read_text("utf-8"))
    assert prov_json["license"] == "Datenlizenz Deutschland – Zero – Version 2.0"
    assert prov_json["citation"] is None
    assert str(prov_json["bulk_observations"]).startswith("true:")


def test_packaged_de_nrw_catalogue_public_api_contract() -> None:
    import rivretrieve as rr

    providers = rr.providers()
    nrw_row = providers.filter(pl.col("provider_id") == "de_nrw").row(0, named=True)
    assert nrw_row["access"] == "open"
    assert nrw_row["required_credentials"] == []

    sel = rr.find(provider="de_nrw")
    assert len(sel.series) == 489
    assert len(sel.locations) == 251

    meta = rr.metadata(sel, extra=True)
    assert meta.height == 251
    assert dict(meta.group_by("crs").len().iter_rows()) == {"EPSG:4326": 244, "unknown": 7}
    assert meta["water_body_name"].null_count() == 251
    assert meta["elevation_datum"].null_count() == 251

    by_id = {row["station_id"]: row for row in meta.iter_rows(named=True)}
    # Verbatim numeric sentinels preserved in Float64 core
    assert by_id["2766424000100"]["elevation_m"] == 9999.9
    assert by_id["2766424000100"]["station_name"] == "Rehringhausen"
    assert by_id["2745400000100"]["drainage_area_km2"] == 0.0
    assert by_id["2764590000200"]["drainage_area_km2"] == 0.0
    assert by_id["2764590000200"]["elevation_m"] == 0.0
    assert by_id["2721421000100"]["elevation_m"] == 0.0
    assert by_id["2824900000200"]["drainage_area_km2"] is None
    # OpenHygon fallback station
    assert by_id["2785710000100"]["crs"] == "EPSG:4326"
    assert by_id["2785710000100"]["station_name"] == "Hovestadt"
    assert by_id["2785710000100"]["drainage_area_km2"] is None
    # Archive-only historical station
    assert by_id["4611900000100"]["crs"] == "unknown"
    assert by_id["4611900000100"]["latitude"] is None

    fields = rr.metadata_fields("de_nrw")
    assert fields.height == 12
    desc = rr.describe("de_nrw")
    assert desc["license"] == "Datenlizenz Deutschland – Zero – Version 2.0"
    assert desc.get("citeAs") is None
    sm_record = next(rec for rec in desc["recordSet"] if rec["@id"] == "station_metadata")
    assert sm_record["description"] == CATALOGUE_PLUGIN.station_metadata_notice


def test_catalogue_parsers_and_build_reject_underscores_non_ascii_and_missing_checked_on() -> None:
    from types import SimpleNamespace

    from rivretrieve._internal.providers.de_nrw import catalogue_build, generate_catalogue

    for bad_float in ("1_000.5", "١٢٣.4", "9" * 5000):
        with pytest.raises(FatalContractError):
            generate_catalogue._parse_float(bad_float, field_name="EZG", context="test")

    with pytest.raises(FatalContractError):
        generate_catalogue._parse_yyyymmdd("١٩٨٦١١٠١", context="test")

    bad_dbf_zip = _make_minimal_shapefile_zip([{"statn_d": "271819300010²"}])
    with pytest.raises(FatalContractError):
        generate_catalogue._read_hydro_shape_zip(bad_dbf_zip)

    with pytest.raises(FatalContractError, match="checked_on"):
        catalogue_build._build(SimpleNamespace(checked_on=None), {})

    assert not hasattr(generate_catalogue, "selected_supporting_inputs")
