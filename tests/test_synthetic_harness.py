"""Synthetic harness isolation, caching, annotation, and offset-zone contracts."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope
from tests._synthetic import (
    CatalogueTemplateCache,
    ScriptedTransport,
    SyntheticCatalogueSpec,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    SyntheticStationSpec,
    bulk_stage_spec,
    catalogue_only_spec,
    default_bulk_stage_rows,
    instantaneous_discharge_product,
    live_hydro_spec,
    synthetic_json_document,
    synthetic_series_payload,
)


def test_synthetic_provider_isolates_builtin_roster_across_all_three_kinds(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    assert discovery._DEFAULT_PROVIDER_REGISTRATION_ENABLED is True
    synthetic_provider.mount_live(live_hydro_spec("zz_iso_live"))
    synthetic_provider.mount_bulk(
        bulk_stage_spec("zz_iso_bulk"),
        rows=default_bulk_stage_rows("B1"),
        precompile=True,
    )
    synthetic_provider.mount_catalogue_only(catalogue_only_spec("zz_iso_cat"))
    assert discovery._DEFAULT_PROVIDER_REGISTRATION_ENABLED is False
    registered = set(rr.providers()["provider_id"].to_list())
    assert registered == {"zz_iso_live", "zz_iso_bulk", "zz_iso_cat"}


def test_default_provider_registration_flag_restored_after_isolated_test() -> None:
    assert discovery._DEFAULT_PROVIDER_REGISTRATION_ENABLED is True


def test_session_catalogue_template_cache_isolates_per_test_mutations(
    tmp_path: Path,
    synthetic_catalogue_cache: CatalogueTemplateCache,
) -> None:
    spec = catalogue_only_spec("zz_cache_iso")
    first = synthetic_catalogue_cache.materialize(spec, tmp_path / "first" / "catalogue")
    original = (first / "provider.json").read_bytes()
    (first / "provider.json").write_bytes(b"corrupted")
    second = synthetic_catalogue_cache.materialize(spec, tmp_path / "second" / "catalogue")
    assert (second / "provider.json").read_bytes() == original


def test_synthetic_live_provider_supports_offset_timestamps_and_annotations(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    provider_id = "zz_ann_offset"
    schema = AnnotationSchema(
        schema_id=f"{provider_id}.obs.v1",
        provider_id=provider_id,
        scope=AnnotationScope.OBSERVATION,
        fields=(
            AnnotationField(
                name="approval_status",
                dtype="String",
                description="Synthetic approval grade",
            ),
        ),
    )
    spec = SyntheticCatalogueSpec(
        provider_id=provider_id,
        stations=(SyntheticStationSpec(station_id="S1", station_name="Offset Gauge"),),
        products=(
            instantaneous_discharge_product(
                source_unit="ft3/s",
                time_zone="-05:00",
                namespace=f"{provider_id}.ts",
                published_id="ts-1",
            ),
        ),
    )
    transport = ScriptedTransport(
        lambda _req: synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_instantaneous",
                    published_id="ts-1",
                    variant="ts-1",
                    namespace=f"{provider_id}.ts",
                    time_zone="-05:00",
                    observations=[
                        SyntheticObservationRow(
                            datetime(2024, 6, 1, 10, 0),
                            100.0,
                            "-05:00",
                            annotations={"approval_status": "Approved"},
                        ),
                    ],
                )
            ]
        )
    )
    synthetic_provider.mount_live(spec, transport=transport, annotation_schema=schema)
    selection = rr.find(provider=provider_id, station="S1", quantity="discharge")
    result = rr.fetch(selection, start="2024-06-01T00:00:00", end="2024-06-01T23:59:59", on_issue="ignore")
    assert result.data.height == 1
    assert result.data["unit"].to_list() == ["m3/s"]
    assert result.data["value"][0] == pytest.approx(2.8316846592, rel=1e-6)
    assert result.data["time_zone"].to_list() == ["-05:00"]
    ann_catalog = rr.annotations(result)
    assert ann_catalog["schema"].to_list() == [schema.schema_id]
    ann_frame = rr.annotations(result, schema=schema.schema_id)
    assert ann_frame["approval_status"].to_list() == ["Approved"]


def test_synthetic_catalogue_fingerprint_supports_explicit_metadata_fields(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

    spec = SyntheticCatalogueSpec(
        provider_id="zz_meta_fields",
        stations=(SyntheticStationSpec(station_id="S1", station_name="Meta Gauge", extra_metadata={"area_km2": 42.5}),),
        products=(instantaneous_discharge_product(source_unit="m3/s"),),
        metadata_fields=(
            StationMetadataField("station_label", "String", core_column="station_name"),
            StationMetadataField("area_km2", "Float64", core_column="drainage_area_km2", source_unit="km2"),
        ),
    )
    synthetic_provider.mount_catalogue_only(spec)
    meta = rr.metadata(rr.find(provider="zz_meta_fields"))
    assert meta["station_name"].to_list() == ["Meta Gauge"]
    assert meta["drainage_area_km2"].to_list() == [42.5]
