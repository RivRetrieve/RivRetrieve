"""Source-independent and governing tests for Belgium (Flanders) Waterinfo VMM (`be_vmm`) Step 2 catalogue."""

from __future__ import annotations

import json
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
from rivretrieve._internal.catalogue_origins import (
    Field,
    NativeColumn,
    enforce_catalogue_origins,
    validate_catalogue_origins,
)
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.be_vmm.generate_catalogue import (
    STATION_SOURCE_SCHEMA,
    build_catalogue,
    catalogue_tables,
    parse_catchment_size,
    parse_kiwis_table,
    station_native_and_associations,
)
from rivretrieve._internal.providers.be_vmm.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    build_acquisition_provenance,
)
from rivretrieve._internal.providers.be_vmm.series import (
    KIWIS_NAMESPACE,
    PRODUCT_BY_ID,
    PRODUCT_SPECS,
    describe_associations,
)

_LICENSE = "modellicentie voor gratis hergebruik Vlaanderen v1.0"
_TERMS = (
    "De licentienemer krijgt het niet-exclusieve en wereldwijde recht om het product "
    "te hergebruiken voor elk rechtmatig doeleinde, met inbegrip van het reproduceren, "
    "doorgeven, publiceren, aanpassen en commercieel exploiteren van het product."
)
_CITATION = (
    "Bij hergebruik van de data vermeld je steeds als bron de VMM-website "
    "(bv. https://vmm.vlaanderen.be,  https://waterinfo.vlaanderen.be, "
    "www.zonderisgezonder.be ...) waar je de data hebt verkregen."
)


def _st_row(
    station_no: str,
    *,
    name: str = "Station A",
    river: str = "Dijle",
    catchment: str = "125,50 km²",
    lat: str = "50.85",
    lon: str = "4.70",
    site_no: str = "AOW_LIMNIGRAFEN",
    dataowner: str = "VMM",
) -> dict[str, str]:
    return {
        "station_no": station_no,
        "station_id": f"id-{station_no}",
        "station_name": name,
        "station_longname": "",
        "river_name": river,
        "CATCHMENT_SIZE": catchment,
        "station_latitude": lat,
        "station_longitude": lon,
        "station_georefsystem": "Belge Lambert 72",
        "Portal_Bekken": "Dijle-Zennebekken",
        "river_code": "R01",
        "WTO_OBJECT": river,
        "site_no": site_no,
        "site_name": site_no,
        "object_type": "Surface Water",
        "dataowner": dataowner,
        "dataprovider": "VMM",
        "station_status": "Active",
        "STA_TOWN": "Leuven",
        "station_gauge_datum": "14.32",
        "station_gauge_datum_unit": "TAW",
    }


def _ts_row(
    station_no: str,
    ts_id: str,
    ts_name: str,
    *,
    ts_shortname: str = "Day.Mean",
    pt: str = "Q",
    param: str = "Q",
    unit: str = "m³/s",
) -> dict[str, str]:
    return {
        "station_no": station_no,
        "station_name": f"Name-{station_no}",
        "ts_id": ts_id,
        "ts_name": ts_name,
        "ts_shortname": ts_shortname,
        "parametertype_name": pt,
        "stationparameter_name": param,
        "ts_unitsymbol": unit,
    }


def _provenance():
    rec = RecordingReference(
        recording_id="kiwis-getStationList-allfields",
        repository_path="maintenance/catalogue/be_vmm/official/access/responses/kiwis_getStationList_allfields.json",
        source_url="https://download.waterinfo.be/tsmdownload/KiWIS/KiWIS",
        retrieved_at=datetime(2026, 12, 30, 20, 0, tzinfo=UTC),
        media_type="application/json",
        sha256="a" * 64,
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/be_vmm/official/native.parquet",
            revision="b" * 40,
            sha256="c" * 64,
            byte_size=1024,
        ),
        (rec,),
        acquisitions=(
            AcquisitionRecord(
                acquisition_id="kiwis-getStationList-allfields",
                description="Synthetic VMM KiWIS capture",
                method="http_request",
                requested_from=("https://download.waterinfo.be/tsmdownload/KiWIS/KiWIS",),
                instant_type="retrieval",
                retrieved_at_start=datetime(2026, 12, 30, 20, 0, tzinfo=UTC),
                recording_ids=("kiwis-getStationList-allfields",),
            ),
        ),
        source_bindings=(
            FactBinding(
                fact_group="be_vmm_sources",
                facts=(
                    "source.station.kiwis_station_list",
                    "source.station.documented_crs",
                    "source.station.catchment_size_unit",
                    "source.station_product.kiwis_tslist",
                    "source.series.fields",
                    "source.series.temporal_semantics",
                    "source.series.stage_vertical_reference",
                    "source.series.annotations",
                    "source.provider.license",
                    "source.provider.terms",
                    "source.provider.attribution",
                ),
                source_id="be_vmm",
                acquisition_id="kiwis-getStationList-allfields",
            ),
        ),
        statements=(
            SourceStatement(
                kind="license",
                exact_text=_LICENSE,
                recording_id="kiwis-getStationList-allfields",
                fact="source.provider.license",
                verification_status="verified_public_recording",
            ),
            SourceStatement(
                kind="terms",
                exact_text=_TERMS,
                recording_id="kiwis-getStationList-allfields",
                fact="source.provider.terms",
                verification_status="verified_public_recording",
            ),
            SourceStatement(
                kind="citation",
                exact_text=_CITATION,
                recording_id="kiwis-getStationList-allfields",
                fact="source.provider.attribution",
                verification_status="verified_public_recording",
            ),
        ),
    )


def test_parse_kiwis_table_and_catchment_size_placeholders() -> None:
    raw = json.dumps([["a", "b"], ["1", None]]).encode("utf-8")
    assert parse_kiwis_table(raw, "sample") == [{"a": "1", "b": ""}]
    assert parse_catchment_size("", station_no="X") is None
    assert parse_catchment_size("0,00 km²", station_no="L01") is None
    assert parse_catchment_size("221,50 km²", station_no="L01_428") == pytest.approx(221.5)
    with pytest.raises(FatalContractError, match="unsupported CATCHMENT_SIZE"):
        parse_catchment_size("unknown", station_no="X")


def test_station_native_filters_hydraulic_structures_non_river_and_resolves_hourly_collisions() -> None:
    stations = [
        _st_row("L01_428", catchment="221,50 km²"),
        _st_row("ARW06-347", catchment="0,00 km²", site_no="ARW_MPS", dataowner="VMM-ARW"),
        _st_row("KW01", site_no="AOW_KUNSTWERK"),  # Excluded hydraulic structure
        _st_row("KW02", site_no="PROVINCIES_KUNSTWERKEN"),  # Excluded hydraulic structure
        _st_row("OV01", site_no="ARW_OVERSTORT"),  # Excluded sewer overflow
        _st_row("MET01", site_no="AOW_METEO"),  # Excluded meteo
        _st_row("NOCOORD", lat="", lon=""),  # Excluded coordinate-less shell
        _st_row("NO_TS"),  # Excluded zero in-scope series
    ]
    ts_rows = [
        _ts_row("L01_428", "1001", "DagGem", ts_shortname="Day.Mean", pt="Q", param="Q", unit="m³/s"),
        # Hourly collision: h.Cmd.Abs (rank 0) beats 60m.Cmd.Abs (rank 1), h.Cmd.P.RelAbs ignored
        _ts_row("L01_428", "2001", "P.60", ts_shortname="60m.Cmd.Abs", pt="H", param="H", unit="m"),
        _ts_row("L01_428", "2002", "P.60", ts_shortname="h.Cmd.Abs", pt="H", param="H", unit="m"),
        _ts_row("L01_428", "2003", "P.60", ts_shortname="h.Cmd.P.RelAbs", pt="H", param="H", unit="m"),
        _ts_row("ARW06-347", "3001", "Pv.15", ts_shortname="15m.Cmd.Pv.RelAbs", pt="H", param="H", unit="m"),
        _ts_row("KW01", "4001", "DagGem", ts_shortname="Day.Mean", pt="Q", param="Q", unit="m³/s"),
    ]
    native, assocs = station_native_and_associations(
        stations,
        ts_rows,
        retrieved_at=RetrievedAt(datetime(2026, 12, 30, 20, 0, tzinfo=UTC)),
    )
    assert native.data.drop("retrieved_at").schema == STATION_SOURCE_SCHEMA
    assert native.data["station_no"].to_list() == ["ARW06-347", "L01_428"]
    assert native.data["CATCHMENT_SIZE"].to_list() == [None, 221.5]
    hourly_assoc = assocs.filter((pl.col("station_id") == "L01_428") & (pl.col("product_id") == "stage_hourly"))
    assert hourly_assoc["ts_id"].to_list() == ["2002"]
    assert hourly_assoc["ts_shortname"].to_list() == ["h.Cmd.Abs"]


def test_catalogue_projects_73_products_wgs84_origins_and_metadata() -> None:
    assert len(PRODUCT_SPECS) == 73
    assert len(PRODUCT_BY_ID) == 73
    native, assocs = station_native_and_associations(
        [_st_row("L01_428", catchment="221,50 km²"), _st_row("IMC_687010", catchment="0,00 km²", site_no="ARW_MPS")],
        [
            _ts_row("L01_428", "67032042", "DagGem", ts_shortname="Day.Mean", pt="Q", param="Q", unit="m³/s"),
            _ts_row("IMC_687010", "52010042", "DagGem", ts_shortname="Day.Mean", pt="WT", param="Tw", unit="°C"),
        ],
        retrieved_at=RetrievedAt(datetime(2026, 12, 30, 20, 0, tzinfo=UTC)),
    )
    products, stations, pairs = catalogue_tables(native, assocs, checked_on=date(2026, 12, 30))
    assert products.height == 73
    assert stations.height == 2
    assert stations["crs"].to_list() == ["EPSG:4326", "EPSG:4326"]
    assert pairs.height == 146
    assert pairs.filter(pl.col("availability") == "available").height == 2
    assert pairs.filter(pl.col("availability") == "unavailable").height == 144
    assert validate_catalogue_origins(ProviderId("be_vmm"), STATION_CATALOGUE_ORIGINS, native, stations) == []
    with pytest.raises(FatalContractError, match="station_id"):
        enforce_catalogue_origins(
            ProviderId("be_vmm"),
            {**STATION_CATALOGUE_ORIGINS, "station_id": Field(NativeColumn("station_name"))},
            native,
            stations,
        )
    descs = describe_associations(assocs)
    assert len(descs.descriptions) == 2
    assert {d.identity.namespace for d in descs.descriptions} == {KIWIS_NAMESPACE}
    meta, catalog = build_station_metadata_v4(
        "be_vmm", native, stations, Field(NativeColumn("station_no")), STATION_METADATA_FIELDS
    )
    meta = meta.sort("station_id")
    assert meta["drainage_area_km2"].to_list() == [None, 221.5]
    assert meta["elevation_m"].to_list() == [None, None]
    area_entry = next(entry for entry in catalog if entry["source_field"] == "CATCHMENT_SIZE")
    assert area_entry["dtype"] == "Float64"
    assert area_entry["source_unit"] == "km2"
    assert area_entry["core_column"] == "drainage_area_km2"

    cat = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        associations=assocs,
        checked_on=date(2026, 12, 30),
        provenance=_provenance(),
    )
    assert cat.provider_info["license"] == _LICENSE
    assert cat.provider_info["citation"] == _CITATION


@pytest.mark.governing(
    "maintenance/catalogue/be_vmm/official",
    "maintenance/catalogue/be_vmm/official/selection.json",
    "maintenance/catalogue/be_vmm/station_metadata.json",
)
def test_selected_inputs_publish_deterministic_catalogue(
    retained_evidence_root, catalogue_input_receipt, catalogue_build_inputs, tmp_path
) -> None:
    """Build the real be_vmm packaged catalogue deterministically from verified originals."""
    import os
    from pathlib import Path

    import polars.testing as pl_testing

    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.providers.be_vmm.generate_catalogue import main, read_catalogue_sources
    from rivretrieve._internal.providers.be_vmm.origins import STATION_METADATA_NOTICE

    configured = os.environ.get("RIVRETRIEVE_CATALOGUE_PRODUCT_OUTPUT")
    if not configured:
        pytest.fail("Reviewed catalogue generation requires restricted product output.", pytrace=False)
    product_root = Path(configured).resolve()
    selection = "maintenance/catalogue/be_vmm/official/selection.json"
    sources = read_catalogue_sources(
        retained_evidence_root, selection_path=selection, input_receipt=catalogue_input_receipt
    )
    build_inputs = catalogue_build_inputs(sources.provenance)
    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(catalogue_input_receipt.model_dump_json())
    build_path = tmp_path / "build-inputs.json"
    build_path.write_text(build_inputs.model_dump_json())
    outputs = [product_root / "be_vmm-candidate", product_root / "be_vmm-candidate-repeat"]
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
        assert stations.height == 1333
        assert stations["crs"].unique().to_list() == ["EPSG:4326"]
        products = pl.read_parquet(output / "products.parquet")
        assert products.height == 73
        pairs = pl.read_parquet(output / "station_products.parquet")
        assert pairs.height == 1333 * 73
        assert pairs.filter(pl.col("availability") == "available").height == 14_853
        assert pairs.filter(pl.col("availability") == "unavailable").height == 1333 * 73 - 14_853
        assert pairs.filter(pl.col("availability") == "unknown").height == 0
        provider = json.loads((output / "provider.json").read_bytes())
        assert provider["license"] == _LICENSE
        assert provider["citation"] == _CITATION
        assert STATION_METADATA_NOTICE in json.dumps(
            json.loads((output / "croissant.json").read_bytes()), ensure_ascii=False
        )
        assert not (output / "native.parquet").exists()
    assert {p.name for p in outputs[0].iterdir()} == {p.name for p in outputs[1].iterdir()}
    for path in outputs[0].iterdir():
        repeated = outputs[1] / path.name
        if path.suffix == ".parquet":
            pl_testing.assert_frame_equal(pl.read_parquet(path), pl.read_parquet(repeated))
