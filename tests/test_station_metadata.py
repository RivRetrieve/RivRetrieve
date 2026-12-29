"""Synthetic and packaged station metadata contracts for v4 catalogues."""

from __future__ import annotations

import json
import shutil
import socket
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.catalogues.artifact import (
    CATALOGUE_FORMAT_VERSION,
    CorruptCatalogArtifactError,
    load_packaged_catalogue_artifact,
)
from rivretrieve._internal.catalogues.native import RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.station_metadata import CORE_METADATA_SCHEMA


def _assert_provider_metadata_declarations(
    provider: str,
    fields: tuple[object, ...],
    declarations: tuple[tuple[str, str | None], ...],
) -> None:
    per_provider_review = (f"maintenance/catalogue/{provider}/station_metadata.json", None)
    legacy_review = ("maintenance/catalogue/station_metadata/review.json", None)
    assert (
        "src/rivretrieve/_internal/providers/" + provider + "/origins.py",
        "STATION_METADATA_FIELDS",
    ) in declarations
    assert per_provider_review in declarations
    assert legacy_review not in declarations
    assert all(isinstance(field, StationMetadataField) for field in fields)
    if provider == "th_thaiwater":
        assert all(field.core_column not in {"station_name", "water_body_name"} for field in fields)


def test_metadata_declarations_cover_providers_without_unreviewed_names() -> None:
    from importlib import import_module

    for provider in BUILTIN_PROVIDER_IDS:
        origins = import_module(f"rivretrieve._internal.providers.{provider}.origins")
        _assert_provider_metadata_declarations(
            provider,
            origins.STATION_METADATA_FIELDS,
            origins.CATALOGUE_BUILD_DECLARATIONS,
        )


def test_metadata_declaration_contract_requires_per_provider_v4_path() -> None:
    v4_field = StationMetadataField("name", "String", core_column="station_name")
    origins_ref = ("src/rivretrieve/_internal/providers/example/origins.py", "STATION_METADATA_FIELDS")
    v4_path = ("maintenance/catalogue/example/station_metadata.json", None)
    legacy_path = ("maintenance/catalogue/station_metadata/review.json", None)

    _assert_provider_metadata_declarations("example", (v4_field,), (origins_ref, v4_path))
    _assert_provider_metadata_declarations("example", (), (origins_ref, v4_path))

    with pytest.raises(AssertionError):
        _assert_provider_metadata_declarations("example", (v4_field,), (origins_ref, legacy_path))
    with pytest.raises(AssertionError):
        _assert_provider_metadata_declarations("example", (v4_field,), (origins_ref, v4_path, legacy_path))
    with pytest.raises(AssertionError):
        _assert_provider_metadata_declarations("example", (v4_field,), (origins_ref,))


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_offline_public_api_mixed_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("metadata must stay offline")

    selected = rr.pick(rr.find(), provider=["ca_eccc", "us_usgs"], station=["02GA010", "07374000"])
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(discovery, "_resolve_credentials", forbidden)
    monkeypatch.setattr(discovery, "dotenv_values", forbidden)

    core = rr.metadata(selected)
    assert core.schema == CORE_METADATA_SCHEMA
    assert core.height == 2
    assert set(core["provider_id"]) == {"ca_eccc", "us_usgs"}

    by_provider = rr.metadata_by_provider(selected)
    assert set(by_provider) == {"ca_eccc", "us_usgs"}
    assert "DRAINAGE_AREA_EFFECT" in by_provider["ca_eccc"].columns
    assert {"contributing_drainage_area", "vertical_datum_name"} <= set(by_provider["us_usgs"].columns)
    assert "source_scopes" not in by_provider["us_usgs"].columns


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_packaged_catalogues_are_strictly_v4_and_reject_v3(tmp_path: Path) -> None:
    providers_root = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers"
    for provider in BUILTIN_PROVIDER_IDS:
        cat_dir = providers_root / provider / "catalogue"
        fmt = json.loads((cat_dir / "format.json").read_text(encoding="utf-8"))
        assert fmt["catalogue_format_version"] == CATALOGUE_FORMAT_VERSION
        assert (cat_dir / "metadata_fields.json").is_file()
        prov_text = (cat_dir / "provenance.json").read_text(encoding="utf-8")
        assert "declarations/station_metadata/review.json" not in prov_text
        assert f"declarations/{provider}/station_metadata.json" in prov_text

    copied = tmp_path / "ar_ina_v3"
    shutil.copytree(providers_root / "ar_ina/catalogue", copied)
    fmt = json.loads((copied / "format.json").read_text(encoding="utf-8"))
    fmt["catalogue_format_version"] = 3
    (copied / "format.json").write_text(json.dumps(fmt), encoding="utf-8")
    with pytest.raises(CorruptCatalogArtifactError):
        load_packaged_catalogue_artifact(copied, on_issue="raise")


def test_usgs_modern_metadata_projects_only_usgs_ogc_monitoring_locations() -> None:
    from rivretrieve._internal.providers.us_usgs.origins import STATION_METADATA_FIELDS
    from rivretrieve._internal.providers.us_usgs.station_metadata import project_modern_station_metadata

    retrieved = RetrievedAt(datetime(2026, 1, 1, tzinfo=UTC))
    modern_native = stamp_native_table(
        pl.DataFrame(
            {
                "station_id": ["001", "outside"],
                "agency_code": ["USGS", "USGS"],
                "monitoring_location_number": ["001", "outside"],
                "monitoring_location_id": ["USGS-001", "USGS-outside"],
                "id": ["USGS-001", "USGS-outside"],
                "monitoring_location_name": ["One", "Outside"],
                "site_type_code": ["ST", "ST"],
                "site_type": ["Stream", "Stream"],
                "hydrologic_unit_code": ["02070008", "02070008"],
                "basin_code": [None, None],
                "drainage_area": [1.0, 9.0],
                "contributing_drainage_area": [0.5, 8.0],
                "altitude": [2.3, 10.0],
                "vertical_datum": ["NAVD88", "NGVD29"],
                "vertical_datum_name": ["North American Vertical Datum of 1988", "NGVD29"],
                "altitude_accuracy": [0.1, 0.2],
                "altitude_method_code": ["L", "L"],
                "altitude_method_name": ["Level", "Level"],
                "horizontal_positional_accuracy_code": ["S", "S"],
                "horizontal_position_method_code": ["M", "M"],
                "original_horizontal_datum": ["NAD83", "NAD83"],
                "country_code": ["US", "US"],
                "state_code": ["24", "24"],
                "state_name": ["Maryland", "Maryland"],
                "county_code": ["031", "031"],
                "county_name": ["Montgomery County", "Montgomery County"],
                "district_code": ["24", "24"],
                "time_zone_abbreviation": ["EST", "EST"],
                "uses_daylight_savings": ["Y", "Y"],
            },
            schema={
                "station_id": pl.String,
                "agency_code": pl.String,
                "monitoring_location_number": pl.String,
                "monitoring_location_id": pl.String,
                "id": pl.String,
                "monitoring_location_name": pl.String,
                "site_type_code": pl.String,
                "site_type": pl.String,
                "hydrologic_unit_code": pl.String,
                "basin_code": pl.String,
                "drainage_area": pl.Float64,
                "contributing_drainage_area": pl.Float64,
                "altitude": pl.Float64,
                "vertical_datum": pl.String,
                "vertical_datum_name": pl.String,
                "altitude_accuracy": pl.Float64,
                "altitude_method_code": pl.String,
                "altitude_method_name": pl.String,
                "horizontal_positional_accuracy_code": pl.String,
                "horizontal_position_method_code": pl.String,
                "original_horizontal_datum": pl.String,
                "country_code": pl.String,
                "state_code": pl.String,
                "state_name": pl.String,
                "county_code": pl.String,
                "county_name": pl.String,
                "district_code": pl.String,
                "time_zone_abbreviation": pl.String,
                "uses_daylight_savings": pl.String,
            },
        ),
        retrieved,
    )
    stations = pl.DataFrame({"station_id": ["001"]})
    before = modern_native.data.clone()
    result, catalog = project_modern_station_metadata(modern_native, stations, STATION_METADATA_FIELDS)
    assert_frame_equal(result.select("station_id").sort("station_id"), stations)
    row = result.row(0, named=True)
    assert row["altitude"] == pytest.approx(2.3)
    assert row["elevation_m"] == pytest.approx(2.3 * 0.3048)
    assert row["elevation_datum"] == "NAVD88"
    assert row["drainage_area"] == pytest.approx(1.0)
    assert row["contributing_drainage_area"] == pytest.approx(0.5)
    assert row["station_name"] == "One"
    assert "source_scopes" not in result.columns
    alt_entry = next(entry for entry in catalog if entry["source_field"] == "altitude")
    assert alt_entry["source_unit"] == "feet"
    assert alt_entry["support_fact"] == "metadata.altitude"
    assert alt_entry["datum_support_fact"] == "metadata.altitude.datum"
    assert_frame_equal(modern_native.data, before)


@pytest.mark.parametrize("provider", ["no_nve", "ca_eccc", "us_usgs", "pl_imgw"])
def test_metadata_definitions_resolve_adopted_nonruntime_source_support(provider: str) -> None:
    from importlib import import_module

    from tests._provenance import canonical_legacy_provenance

    origins = import_module(f"rivretrieve._internal.providers.{provider}.origins")
    builder = getattr(origins, "build_acquisition_provenance", None)
    provenance = builder() if builder is not None else canonical_legacy_provenance(provider)
    direct = {
        fact: binding
        for binding in provenance.fact_bindings
        if binding.transformation is None
        for fact in binding.facts
    }
    acquisitions = {
        (source.source_id, item.acquisition_id): item
        for source in provenance.source_records
        for item in source.acquisitions
    }
    facts = {fact for field in origins.STATION_METADATA_FIELDS for fact in (*field.support_facts, *field.datum_support)}
    assert facts
    for fact in facts:
        binding = direct[fact]
        acquisition = acquisitions[(binding.source_id, binding.acquisition_id)]
        assert acquisition.method != "runtime_http_request"
        assert acquisition.instant_type != "runtime"
        assert origins.CATALOGUE_SUPPORTING_INPUTS[fact]


def test_ana_elevation_context_keeps_its_existing_inventory_acquisition() -> None:
    from rivretrieve._internal.acquisition_provenance import NativeTableIdentity
    from rivretrieve._internal.providers.br_ana.capture import CapturedInventoryResponse, InventoryCapture
    from rivretrieve._internal.providers.br_ana.inventory import BRAZILIAN_UNITS, INVENTORY_URL
    from rivretrieve._internal.providers.br_ana.origins import STATION_METADATA_FIELDS, build_acquisition_provenance

    requests = [(f"inventory_UF_{unit}", {"Unidade Federativa": unit}) for unit in BRAZILIAN_UNITS]
    requests += [(f"inventory_basin_{basin}", {"Código da Bacia": basin}) for basin in range(1, 10)]
    responses = tuple(
        CapturedInventoryResponse(
            recording_id=identity,
            repository_path=f"synthetic/{identity}.json.xz",
            recording_sha256="a" * 64,
            recording_byte_size=1,
            requested_url=INVENTORY_URL,
            parameters=parameters,
            retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
            media_type="application/json",
            payload_sha256="b" * 64,
            byte_size=1,
            row_count=1,
            distinct_station_count=1,
        )
        for identity, parameters in requests
    )
    capture = InventoryCapture(
        schema_version=1,
        responses=responses,
        native_table=NativeTableIdentity(
            repository_path="synthetic/native.parquet", revision="c" * 40, sha256="d" * 64
        ),
        response_row_count=36,
        distinct_station_count=1,
        fluviometric_station_count=1,
        pluviometric_station_count=0,
        canonicalization=("synthetic union",),
        population_scope="Synthetic inventory",
        attempt_record_paths=(),
        supporting_evidence=(),
    )
    provenance = build_acquisition_provenance(capture)
    fact = "source.ana.station_elevation_field_context"
    binding = next(binding for binding in provenance.fact_bindings if fact in binding.facts)
    assert binding.acquisition_id == "inventory_UF_AM"
    assert binding.source_id == "br_ana.hidro_inventory"
    field = next(field for field in STATION_METADATA_FIELDS if field.source_field == "Altitude")
    assert (field.source_field, field.core_column, field.source_unit, field.datum, field.datum_field) == (
        "Altitude",
        None,
        None,
        None,
        None,
    )
    assert field.support_facts == (fact,)
    assert all(
        reference.fact != fact
        for binding in provenance.fact_bindings
        if binding.transformation is not None
        for reference in binding.transformation.external_inputs
    )


def test_wave4_br_ana_ca_eccc_and_th_thaiwater_metadata_declarations() -> None:
    from rivretrieve._internal.providers.br_ana.origins import STATION_METADATA_FIELDS as BR_FIELDS
    from rivretrieve._internal.providers.ca_eccc.origins import (
        STATION_METADATA_FIELDS as CA_FIELDS,
    )
    from rivretrieve._internal.providers.ca_eccc.origins import (
        STATION_METADATA_NOTICE as CA_NOTICE,
    )
    from rivretrieve._internal.providers.th_thaiwater.origins import STATION_METADATA_FIELDS as TH_FIELDS

    br_by_name = {f.source_field: f for f in BR_FIELDS}
    assert len(br_by_name) == 34
    assert br_by_name["Estacao_Nome"].core_column == "station_name"
    assert br_by_name["Rio_Nome"].core_column == "water_body_name"
    assert br_by_name["Area_Drenagem"].core_column is None
    assert br_by_name["Area_Drenagem"].source_unit is None
    assert br_by_name["Altitude"].core_column is None
    assert br_by_name["Altitude"].source_unit is None
    assert br_by_name["UF_Nome_Estacao"].description is None
    assert br_by_name["UF_Nome_Estacao"].reference_url is None
    assert br_by_name["Operando"].description is not None
    assert br_by_name["Operando"].reference_url is not None
    assert "Data_Ultima_Atualizacao" not in br_by_name
    assert "Tipo_Estacao" not in br_by_name

    ca_by_name = {f.source_field: f for f in CA_FIELDS}
    assert set(ca_by_name) == {
        "STATION_NAME",
        "DRAINAGE_AREA_GROSS",
        "DRAINAGE_AREA_EFFECT",
        "PROV_TERR_STATE_LOC",
        "STATUS_EN",
        "STATUS_FR",
        "CONTRIBUTOR_EN",
        "CONTRIBUTOR_FR",
        "VERTICAL_DATUM",
        "REAL_TIME",
        "RHBN",
    }
    assert ca_by_name["VERTICAL_DATUM"].core_column is None
    assert ca_by_name["REAL_TIME"].dtype == "Int64"
    assert ca_by_name["RHBN"].dtype == "Int64"
    assert all(f.description is not None and f.reference_url is not None for f in CA_FIELDS)
    assert "End-use Licence" in CA_NOTICE
    assert "Open Government Licence" in CA_NOTICE

    assert TH_FIELDS == ()


@pytest.mark.parametrize(
    "provider,station,field,dtype,role,raw,numeric,unit,datum",
    [
        ("us_usgs", "07374000", "altitude", "Float64", "elevation", 0.0, "0.00", "feet", "NAVD88"),
        (
            "ba_fhmzbih",
            "4024",
            "metadata_CATCHMENT_SIZE",
            "String",
            "drainage_area",
            "1600.00 km²",
            "1600.00",
            "km²",
            None,
        ),
        ("ch_foen", "2004", "Catchment size", "String", "drainage_area", "713 km2", "713", "km2", None),
        ("ch_foen", "2004", "Station altitude", "String", "elevation", "432 m a.s.l.", "432", "m", "LN02"),
    ],
)
@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_public_quantity_presentation_examples_are_offline(
    provider: str,
    station: str,
    field: str,
    dtype: str,
    role: str,
    raw: str | float,
    numeric: str,
    unit: str,
    datum: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("Metadata must remain offline")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(discovery, "_resolve_credentials", forbidden)
    monkeypatch.setattr(discovery, "dotenv_values", forbidden)
    selected = rr.find(provider=provider, station=station)
    field_row = rr.metadata_fields(selected).filter(pl.col("source_field") == field).row(0, named=True)
    assert field_row["dtype"] == dtype
    assert field_row["source_unit"] == unit
    assert field_row["in_extra"] is True
    meta = rr.metadata(selected, extra=True).row(0, named=True)
    assert meta[field] == raw
    expected_num = float(numeric)
    if role == "elevation":
        assert meta["elevation_m"] == pytest.approx(expected_num * (0.3048 if unit == "feet" else 1.0))
        assert meta["elevation_datum"] == datum
    else:
        assert meta["drainage_area_km2"] == pytest.approx(expected_num)
