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
    if provider in ("ba_fhmzbih", "fr_hydroportail", "th_thaiwater"):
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

    selected = rr.pick(rr.find(), provider=["ca_eccc", "usgs_nwis"], station=["02GA010", "07374000"])
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(discovery, "_resolve_credentials", forbidden)
    monkeypatch.setattr(discovery, "dotenv_values", forbidden)

    core = rr.metadata(selected)
    assert core.schema == CORE_METADATA_SCHEMA
    assert core.height == 2
    assert set(core["provider_id"]) == {"ca_eccc", "usgs_nwis"}

    by_provider = rr.metadata_by_provider(selected)
    assert set(by_provider) == {"ca_eccc", "usgs_nwis"}
    assert "DRAINAGE_AREA_EFFECT" in by_provider["ca_eccc"].columns
    assert {"contrib_drain_area_va", "source_scopes"} <= set(by_provider["usgs_nwis"].columns)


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


def test_usgs_elevation_scope_keeps_non_usgs_gauges_without_exposing_their_altitudes() -> None:
    from rivretrieve._internal.providers.usgs_nwis.origins import STATION_METADATA_FIELDS
    from rivretrieve._internal.providers.usgs_nwis.station_metadata import (
        LEGACY_SITEFILE_SCOPE,
        LEGACY_SITEFILE_USGS_SCOPE,
        MODERN_SCOPE,
        project_modern_station_metadata,
    )

    retrieved = RetrievedAt(datetime(2026, 1, 1, tzinfo=UTC))
    modern_native = stamp_native_table(
        pl.DataFrame(
            {
                "station_id": ["001", "002", "003", "outside"],
                "agency_code": ["USGS", "OTHER", "ANOTHER", "USGS"],
                "monitoring_location_number": ["001", "002", "003", "outside"],
                "monitoring_location_name": ["One", "Two", "Three", "Outside"],
            }
        ),
        retrieved,
    )
    legacy_native = stamp_native_table(
        pl.DataFrame(
            {
                "site_no": ["001", "002", "003", "outside"],
                "agency_cd": ["USGS", "OTHER", "ANOTHER", "USGS"],
                "station_nm": ["One", "Two", "Three", "Outside"],
                "drain_area_va": ["1.0", "2.0", "3.0", "9.0"],
                "contrib_drain_area_va": ["0", "1.0", "2.0", "8.0"],
                "alt_va": [" 002.30", "forbidden altitude A", "forbidden altitude B", "outside altitude"],
                "alt_datum_cd": ["Published code", "forbidden datum A", "forbidden datum B", "outside datum"],
            }
        ),
        retrieved,
    )
    stations = pl.DataFrame({"station_id": ["001", "002", "003"]})
    before = legacy_native.data.clone()
    result, catalog = project_modern_station_metadata(modern_native, legacy_native, stations, STATION_METADATA_FIELDS)
    assert_frame_equal(result.select("station_id").sort("station_id"), stations)
    rows = {row["station_id"]: row for row in result.iter_rows(named=True)}
    assert rows["001"]["alt_va"] == " 002.30"
    assert rows["001"]["elevation_m"] == pytest.approx(2.3 * 0.3048)
    assert rows["001"]["elevation_datum"] == "Published code"
    assert rows["001"]["source_scopes"] == [LEGACY_SITEFILE_SCOPE, LEGACY_SITEFILE_USGS_SCOPE, MODERN_SCOPE]
    for station in ("002", "003"):
        assert rows[station]["alt_va"] is None
        assert rows[station]["elevation_m"] is None
        assert rows[station]["elevation_datum"] is None
        assert rows[station]["source_scopes"] == [LEGACY_SITEFILE_SCOPE, MODERN_SCOPE]
    assert result.sort("station_id")["drain_area_va"].to_list() == ["1.0", "2.0", "3.0"]
    assert result.sort("station_id")["contrib_drain_area_va"].to_list() == ["0", "1.0", "2.0"]
    assert result.sort("station_id")["station_name"].to_list() == ["One", "Two", "Three"]
    alt_entry = next(entry for entry in catalog if entry["source_field"] == "alt_va")
    assert alt_entry["source_unit"] == "feet"
    assert alt_entry["support_fact"] == "metadata.legacy_sitefile_usgs.alt_va"
    assert alt_entry["datum_support_fact"] == "metadata.legacy_sitefile_usgs.alt_va.datum"
    assert_frame_equal(legacy_native.data, before)


@pytest.mark.parametrize("provider", ["no_nve", "ca_eccc", "usgs_nwis", "pl_imgw"])
def test_metadata_definitions_resolve_adopted_nonruntime_source_support(provider: str) -> None:
    from importlib import import_module

    origins = import_module(f"rivretrieve._internal.providers.{provider}.origins")
    provenance = origins.build_acquisition_provenance()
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


@pytest.mark.parametrize(
    "provider,station,field,role,raw,numeric,unit,datum",
    [
        ("usgs_nwis", "07374000", "alt_va", "elevation", " 0.00", "0.00", "feet", "NAVD88"),
        ("ba_fhmzbih", "4024", "metadata_CATCHMENT_SIZE", "drainage_area", "1600.00 km²", "1600.00", "km²", None),
        ("ch_foen", "2004", "Catchment size", "drainage_area", "713 km2", "713", "km2", None),
        ("ch_foen", "2004", "Station altitude", "elevation", "432 m a.s.l.", "432", "m", "LN02"),
    ],
)
@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_public_quantity_presentation_examples_are_offline(
    provider: str,
    station: str,
    field: str,
    role: str,
    raw: str,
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
    assert field_row["dtype"] == "String"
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
