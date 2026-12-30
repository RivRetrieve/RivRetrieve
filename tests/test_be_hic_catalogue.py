"""Source-independent and governing tests for Belgium (Flanders) Waterinfo HIC (``be_hic``) Step 2 catalogue."""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogue_origins import (
    Field,
    NativeColumn,
    enforce_catalogue_origins,
    validate_catalogue_origins,
)
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.be_hic.generate_catalogue import (
    STATION_SOURCE_SCHEMA,
    build_catalogue,
    catalogue_tables,
    main,
    parse_kiwis_table,
    read_catalogue_sources,
    station_native_and_associations,
)
from rivretrieve._internal.providers.be_hic.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    build_acquisition_provenance,
)
from rivretrieve._internal.providers.be_hic.series import (
    KIWIS_NAMESPACE,
    PRODUCT_BY_ID,
    PRODUCT_SPECS,
    describe_associations,
)


def _st_row(
    station_no: str,
    *,
    name: str = "Aarschot Afwaarts/Demer",
    river: str = "Demer",
    lat: str = "50.985",
    lon: str = "4.835",
    ce: str = "682800.0",
    cn: str = "686000.0",
    lx: str = "182800.0",
    ly: str = "186000.0",
    dataowner: str = "HIC",
    gauge_datum: str = "8.5",
) -> dict[str, str]:
    return {
        "station_no": station_no,
        "station_id": f"id-{station_no}",
        "station_name": name,
        "river_name": river,
        "station_latitude": lat,
        "station_longitude": lon,
        "station_carteasting": ce,
        "station_cartnorthing": cn,
        "station_local_x": lx,
        "station_local_y": ly,
        "station_georefsystem": "Belgian Lambert 72",
        "Portal_Bekken": "Demerbekken",
        "Portal_Rivier": river,
        "Portal_StationType": "Peil/Debiet",
        "object_type": "General;Surface water;Web Portal",
        "dataowner": dataowner,
        "dataprovider": "MOW-HIC",
        "site_no": "Aarschot",
        "site_name": "Aarschot",
        "Stationsnummer_voor_migratie": "",
        "Stationsnaam_voor_migratie": "",
        "station_gauge_datum": gauge_datum,
        "station_gauge_datum_postfix": "TAW",
        "Normaalpeil_H": "",
        "TidalReferenceStation": "",
        "TidalTimeDifferenceHW": "",
        "TidalTimeDifferenceLW": "",
        "station_timezone": "(UTC+01:00) Generic time zone",
        "station_utcoffset": "-60",
        "CATCHMENT_SIZE": "1,00 km²",
    }


def _ts_row(
    station_no: str,
    ts_id: str,
    *,
    ptype: str = "Q",
    param: str = "Q",
    ts_name: str = "DagGem",
    unit: str = "m³/s",
    from_str: str = "2020-01-01T00:00:00.000+01:00",
    to_str: str = "2026-12-29T00:00:00.000+01:00",
) -> dict[str, str]:
    return {
        "station_no": station_no,
        "station_name": f"Name-{station_no}",
        "ts_id": ts_id,
        "ts_name": ts_name,
        "parametertype_name": ptype,
        "stationparameter_name": param,
        "ts_unitsymbol": unit,
        "from": from_str,
        "to": to_str,
    }


def _provenance():
    rec = RecordingReference(
        recording_id="hic-kiwis-getStationList-all",
        repository_path="maintenance/catalogue/be_hic/official/web/hic-kiwis-getStationList-all.body",
        source_url="https://hicws.vlaanderen.be/KiWIS/KiWIS",
        retrieved_at=datetime(2026, 12, 30, 16, 12, tzinfo=UTC),
        media_type="application/json",
        sha256="a" * 64,
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/be_hic/official/native.parquet",
            revision="b" * 40,
            sha256="c" * 64,
            byte_size=1024,
        ),
        (rec,),
        acquisitions=(
            AcquisitionRecord(
                acquisition_id="hic-kiwis-getStationList-all",
                method="http_request",
                instant_type="retrieval",
                description="Synthetic test acquisition",
                requested_from=("https://hicws.vlaanderen.be/KiWIS/KiWIS",),
                retrieved_at_start=datetime(2026, 12, 30, 16, 12, tzinfo=UTC),
                recording_ids=("hic-kiwis-getStationList-all",),
            ),
        ),
        source_bindings=(
            FactBinding(
                fact_group="all",
                facts=(
                    "source.station.kiwis_station_list",
                    "source.station.documented_crs",
                    "source.station_product.kiwis_tslist",
                    "source.series.fields",
                    "source.series.temporal_semantics",
                    "source.series.stage_vertical_reference",
                    "source.series.annotations",
                    "source.provider.terms",
                    "source.provider.attribution",
                ),
                source_id="be_hic",
                acquisition_id="hic-kiwis-getStationList-all",
            ),
        ),
        statements=(
            SourceStatement(
                kind="terms",
                exact_text="The data from the database of the Hydrological Information Centre (HIC) are intended for information and non-commercial purposes.",
                recording_id="hic-kiwis-getStationList-all",
                fact="source.provider.terms",
                verification_status="verified_public_recording",
            ),
            SourceStatement(
                kind="citation",
                exact_text="Flanders Hydraulics Research. Measurements and forecasts from the database of the Hydrological Information Centre [DATA]. [date of retrieval: dd/mm/jjjj].",
                recording_id="hic-kiwis-getStationList-all",
                fact="source.provider.attribution",
                verification_status="verified_public_recording",
            ),
        ),
    )


def test_parse_kiwis_table_rejects_malformed_payloads() -> None:
    assert parse_kiwis_table(b'[["a", "b"], [1, null]]', "ok") == [{"a": "1", "b": ""}]
    with pytest.raises(FatalContractError):
        parse_kiwis_table(b"{}", "bad")
    with pytest.raises(FatalContractError):
        parse_kiwis_table(b'[["a", "b"], [1]]', "ragged")


def test_station_native_deduplicates_shared_ts_id_and_excludes_out_of_group_stations() -> None:
    st_rows = [
        _st_row("dem02a-1066"),
        _st_row("zes29f-1066", name="Schelle calc/Zeeschelde", river="Zeeschelde"),
        _st_row("leibos-9999", name="Gent IN calc/LeieBovenschelde", river="---"),
        _st_row("meteo-01", name="Excluded Meteo Station"),
    ]
    ts_rows = [
        _ts_row("dem02a-1066", "62312010", ptype="Q", param="Q", ts_name="DagGem", unit="m³/s"),
        _ts_row("zes29f-1066", "83735010", ptype="Q", param="Q", ts_name="DagGem", unit="m³/s"),
        # Exact same ts_id repeated from group 260592
        _ts_row("zes29f-1066", "83735010", ptype="Q", param="Q", ts_name="DagGem", unit="m³/s"),
        _ts_row("leibos-9999", "119040010", ptype="Q", param="Q", ts_name="DagGem", unit="m³/s"),
    ]
    native, assocs = station_native_and_associations(
        st_rows,
        ts_rows,
        retrieved_at=RetrievedAt(datetime(2026, 12, 30, 16, 12, tzinfo=UTC)),
    )
    assert native.data.drop("retrieved_at").schema == STATION_SOURCE_SCHEMA
    assert native.data["station_no"].to_list() == ["dem02a-1066", "leibos-9999", "zes29f-1066"]
    assert native.data.filter(pl.col("station_no") == "leibos-9999")["river_name"].to_list() == [None]
    assert assocs.height == 3

    products, stations, pairs = catalogue_tables(native, assocs, checked_on=date(2026, 12, 30))
    assert products.height == len(PRODUCT_SPECS) == 11
    assert stations.height == 3
    assert pairs.height == 3 * 11
    assert pairs.filter(pl.col("availability") == "available").height == 3

    assert validate_catalogue_origins(ProviderId("be_hic"), STATION_CATALOGUE_ORIGINS, native, stations) == []
    enforce_catalogue_origins(ProviderId("be_hic"), STATION_CATALOGUE_ORIGINS, native, stations)

    meta, catalog = build_station_metadata_v4(
        "be_hic",
        native,
        stations,
        Field(NativeColumn("station_no")),
        STATION_METADATA_FIELDS,
    )
    assert meta.height == 3
    assert meta["drainage_area_km2"].null_count() == 3
    assert meta["elevation_m"].null_count() == 3
    assert len(catalog) == len(STATION_METADATA_FIELDS)

    descs = describe_associations(assocs)
    assert len(descs.descriptions) == 3
    assert all(d.identity.namespace == KIWIS_NAMESPACE for d in descs.descriptions)

    built = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        associations=assocs,
        checked_on=date(2026, 12, 30),
        provenance=_provenance(),
    )
    assert built.provider_info["license"] is None
    assert "Flanders Hydraulics Research" in str(built.provider_info["citation"])
    assert set(PRODUCT_BY_ID) == {spec.product_id for spec in PRODUCT_SPECS}


def test_station_native_rejects_unit_mismatch_and_conflicting_ts_id() -> None:
    st_rows = [_st_row("dem02a-1066")]
    with pytest.raises(FatalContractError, match="contradicts expected"):
        station_native_and_associations(
            st_rows,
            [_ts_row("dem02a-1066", "62312010", ptype="Q", param="Q", ts_name="DagGem", unit="l/s")],
            retrieved_at=RetrievedAt(datetime(2026, 12, 30, 16, 12, tzinfo=UTC)),
        )
    with pytest.raises(FatalContractError, match="Multiple ts_ids"):
        station_native_and_associations(
            st_rows,
            [
                _ts_row("dem02a-1066", "62312010", ptype="Q", param="Q", ts_name="DagGem", unit="m³/s"),
                _ts_row("dem02a-1066", "62312011", ptype="Q", param="Q", ts_name="DagGem", unit="m³/s"),
            ],
            retrieved_at=RetrievedAt(datetime(2026, 12, 30, 16, 12, tzinfo=UTC)),
        )


@pytest.mark.governing(
    "maintenance/catalogue/be_hic/official",
    "maintenance/catalogue/be_hic/official/selection.json",
    "maintenance/catalogue/be_hic/station_metadata.json",
)
def test_selected_inputs_publish_deterministic_catalogue(
    retained_evidence_root: Path, catalogue_input_receipt, catalogue_build_inputs, tmp_path: Path
) -> None:
    """Build the real be_hic packaged catalogue deterministically from verified originals."""
    configured = os.environ.get("RIVRETRIEVE_CATALOGUE_PRODUCT_OUTPUT")
    if not configured:
        pytest.fail("Reviewed catalogue generation requires restricted product output.", pytrace=False)
    product_root = Path(configured).resolve()
    selection = "maintenance/catalogue/be_hic/official/selection.json"
    sources = read_catalogue_sources(
        retained_evidence_root, selection_path=selection, input_receipt=catalogue_input_receipt
    )
    build_inputs = catalogue_build_inputs(sources.provenance)
    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(catalogue_input_receipt.model_dump_json())
    build_path = tmp_path / "build-inputs.json"
    build_path.write_text(build_inputs.model_dump_json())
    outputs = [product_root / "be_hic-candidate", product_root / "be_hic-candidate-repeat"]
    for output in outputs:
        assert (
            main(
                [
                    "--evidence-root",
                    str(retained_evidence_root),
                    "--selection",
                    selection,
                    "--input-receipt",
                    str(receipt_path),
                    "--build-inputs",
                    str(build_path),
                    "--out",
                    str(output),
                ]
            )
            == 0
        )
        load_packaged_catalogue_artifact(output, on_issue="raise")
        stations = pl.read_parquet(output / "stations.parquet")
        assert stations.height == 259
        assert stations["crs"].unique().to_list() == ["EPSG:4326"]
        products = pl.read_parquet(output / "products.parquet")
        assert products.height == 11
        pairs = pl.read_parquet(output / "station_products.parquet")
        assert pairs.height == 259 * 11
        assert pairs.filter(pl.col("availability") == "available").height == 893
        assert pairs.filter(pl.col("availability") == "unavailable").height == 259 * 11 - 893
        assert pairs.filter(pl.col("availability") == "unknown").height == 0
        provider = json.loads((output / "provider.json").read_bytes())
        assert provider["license"] is None
        assert provider["citation"] == (
            "Flanders Hydraulics Research. Measurements and forecasts from the database of "
            "the Hydrological Information Centre [DATA]. [date of retrieval: dd/mm/jjjj]."
        )
        assert STATION_METADATA_NOTICE in json.dumps(
            json.loads((output / "croissant.json").read_bytes()), ensure_ascii=False
        )
        assert not (output / "native.parquet").exists()
    assert {p.name for p in outputs[0].iterdir()} == {p.name for p in outputs[1].iterdir()}
    for path in outputs[0].iterdir():
        repeated = outputs[1] / path.name
        if path.suffix == ".parquet":
            pl_testing.assert_frame_equal(pl.read_parquet(path), pl.read_parquet(repeated))
