"""Test-first unit tests for Iceland IMO (``is_imo``) Step 3 series identity, physical facts, and annotations."""

from __future__ import annotations

import polars as pl
import pytest

from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_annotations import AnnotationScope
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission


def test_is_imo_quality_annotation_schema_and_lookup() -> None:
    from rivretrieve._internal.providers.is_imo.annotations import (
        IS_IMO_QUALITY_SCHEMA,
        QUALITY_CODE_BY_KEY,
        build_quality_annotation_columns,
        quality_code_for_key,
    )

    assert IS_IMO_QUALITY_SCHEMA.schema_id == "is_imo.quality"
    assert IS_IMO_QUALITY_SCHEMA.provider_id == "is_imo"
    assert IS_IMO_QUALITY_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert [(f.name, f.dtype) for f in IS_IMO_QUALITY_SCHEMA.fields] == [
        ("quality_key", "Int64"),
        ("quality_code", "String"),
    ]
    for field in IS_IMO_QUALITY_SCHEMA.fields:
        assert field.reference_url.startswith("https://vedurstofa.wiskiweb.kisters.cloud/")
        assert len(field.description) > 40

    # Exact 12-code mapping verbatim from internet/metadata/w7/qualities.parquet
    assert len(QUALITY_CODE_BY_KEY) == 12
    assert quality_code_for_key(0) == "Excellent"
    assert quality_code_for_key(1) == "-"
    assert quality_code_for_key(39) == "Good"
    assert quality_code_for_key(40) == "Good"
    assert quality_code_for_key(41) == "Good"
    assert quality_code_for_key(80) == "Fair"
    assert quality_code_for_key(99) == "Est High"
    assert quality_code_for_key(100) == "Estimated"
    assert quality_code_for_key(101) == "Est Low "
    assert quality_code_for_key(120) == "Suspect"
    assert quality_code_for_key(200) == "Unchecked"
    assert quality_code_for_key(254) == "errorValue"
    assert quality_code_for_key(999) is None
    assert quality_code_for_key(None) is None

    # Preserves 254 (errorValue), 120 (Suspect), unmapped integers, and nulls verbatim without dropping rows
    cols = build_quality_annotation_columns([40.0, 120.0, 254.0, 777.0, None])
    assert cols.schema == IS_IMO_QUALITY_SCHEMA
    assert cols.columns["quality_key"].to_list() == [40, 120, 254, 777, None]
    assert cols.columns["quality_code"].to_list() == ["Good", "Suspect", "errorValue", None, None]
    assert cols.columns["quality_key"].dtype == pl.Int64
    assert cols.columns["quality_code"].dtype == pl.String


def test_is_imo_quality_annotations_reject_invalid_types_and_handle_nan() -> None:
    from rivretrieve._internal.providers.is_imo.annotations import build_quality_annotation_columns

    cols = build_quality_annotation_columns([40.0, float("nan"), 255.0])
    assert cols.columns["quality_key"].to_list() == [40, None, 255]
    assert cols.columns["quality_code"].to_list() == ["Good", None, None]

    with pytest.raises(UnsupportedSourceStructureError, match="integer"):
        build_quality_annotation_columns([40.5])
    with pytest.raises(UnsupportedSourceStructureError, match="integer"):
        build_quality_annotation_columns([float("inf")])
    with pytest.raises(UnsupportedSourceStructureError, match="integer"):
        build_quality_annotation_columns([float("-inf")])
    with pytest.raises(UnsupportedSourceStructureError, match="boolean"):
        build_quality_annotation_columns([True])


def test_is_imo_series_mappings_variants_admission_and_conservatism() -> None:
    from rivretrieve._internal.providers.is_imo.series import (
        PRODUCT_SPECS,
        catalogue_product_rows,
        describe_catalogue_series,
        spec_for_product,
    )

    assert len(PRODUCT_SPECS) == 11

    expected_variants = {
        "Q_U_FULL_STATION": "station",
        "Q_U_FULL_SITE": "site",
        "W_U_FULL_STATION": "compiled",
        "W_L_SK": "sensor_sk",
        "W_L_SK2": "sensor_sk2",
        "W_L_BR_S": "sensor_br_s",
        "W_L_LB_S": "sensor_lb_s",
        "W_L_LB_S1": "sensor_lb_s1",
        "W_L_LB_S2": "sensor_lb_s2",
        "W_L_RD": "sensor_rd",
        "TWATER_L": None,
    }
    expected_units = {
        "Q_U_FULL_STATION": ("discharge", "m³/s", "m3/s", "m3/s", 1.0),
        "Q_U_FULL_SITE": ("discharge", "m³/s", "m3/s", "m3/s", 1.0),
        "W_U_FULL_STATION": ("stage", "m", "m", "m", 1.0),
        "W_L_SK": ("stage", "cm", "cm", "m", 0.01),
        "W_L_SK2": ("stage", "cm", "cm", "m", 0.01),
        "W_L_BR_S": ("stage", "cm", "cm", "m", 0.01),
        "W_L_LB_S": ("stage", "cm", "cm", "m", 0.01),
        "W_L_LB_S1": ("stage", "cm", "cm", "m", 0.01),
        "W_L_LB_S2": ("stage", "cm", "cm", "m", 0.01),
        "W_L_RD": ("stage", "cm", "cm", "m", 0.01),
        "TWATER_L": ("temperature", "°C", "degC", "degC", 1.0),
    }

    for spec in PRODUCT_SPECS:
        mapping = spec.series_mapping()
        assert mapping.variant == expected_variants[spec.product_id]
        facts = mapping.physical_facts()
        qty, src_u, norm_u, tgt_u, factor = expected_units[spec.product_id]
        assert facts.quantity.state is EvidenceState.KNOWN
        assert facts.quantity.value == qty
        assert facts.source_unit.state is EvidenceState.KNOWN
        assert facts.source_unit.value == src_u
        assert facts.normalized_unit == norm_u

        decision = admission(facts)
        assert decision.status == "supported"
        assert decision.target_unit == tgt_u
        assert decision.factor == factor
        assert decision.offset == 0.0

        # Established UTC time zone; mixed cadences & stage vertical refs explicitly not_established
        assert facts.time_zone.state is EvidenceState.KNOWN
        assert facts.time_zone.value == "+00:00"
        assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
        assert facts.label_time is None
        for attr in (
            "frequency",
            "statistic",
            "temporal_support",
            "day_definition",
            "timestamp_anchor",
            "vertical_reference",
            "vertical_datum",
        ):
            assert getattr(facts, attr).state is EvidenceState.NOT_ESTABLISHED
            assert getattr(facts, attr).value is None

    # product_row projection via shared helper
    rows = catalogue_product_rows()
    assert len(rows) == 11
    by_pid = {r["product_id"]: r for r in rows}
    assert by_pid["W_L_SK"]["unit"] == "m"
    assert by_pid["TWATER_L"]["observed_property"] == "water_temperature"
    assert by_pid["Q_U_FULL_STATION"]["frequency"] == "unknown"

    # SourceDescriptions explicitly propagate variant (unlike describe_mapped_products)
    sp = pl.DataFrame(
        [
            {"station_id": "V102", "product_id": "W_U_FULL_STATION"},
            {"station_id": "V102", "product_id": "W_L_SK"},
            {"station_id": "V102", "product_id": "TWATER_L"},
            {"station_id": "vhm60", "product_id": "Q_U_FULL_SITE"},
        ]
    )
    descs = describe_catalogue_series(sp)
    desc_by_pid = {str(d.product_id): d for d in descs.descriptions}
    assert desc_by_pid["W_U_FULL_STATION"].variant == "compiled"
    assert desc_by_pid["W_L_SK"].variant == "sensor_sk"
    assert desc_by_pid["TWATER_L"].variant is None
    assert desc_by_pid["Q_U_FULL_SITE"].variant == "site"

    # Lookup helper raises UnsupportedSourceStructureError on unknown native identifiers
    assert spec_for_product("W_L_SK").variant == "sensor_sk"
    with pytest.raises(UnsupportedSourceStructureError):
        spec_for_product("UNKNOWN_PRODUCT")


def test_is_imo_structural_vs_unsupported_unit_classification() -> None:
    from rivretrieve._internal.providers.is_imo.series import (
        EXCLUDED_NON_RIVER_STATIONS,
        validate_zarr_group_attrs,
        verify_or_classify_unit,
    )

    assert set(EXCLUDED_NON_RIVER_STATIONS) == {"V459", "V416"}

    # Valid .zattrs passes (with ts_spacing=None or omitted, as on V10)
    validate_zarr_group_attrs({"columns": ["data", "quality"], "ts_spacing": None})
    validate_zarr_group_attrs({"columns": ["data", "quality"]})

    # Malformed .zattrs (wrong column layout) raises UnsupportedSourceStructureError
    with pytest.raises(UnsupportedSourceStructureError, match="columns"):
        validate_zarr_group_attrs({"columns": ["quality", "data"]})

    # Exact unit passes Admission as supported; blank/whitespace unit raises UnsupportedSourceStructureError
    ok = verify_or_classify_unit("W_L_SK", "cm")
    assert ok.status == "supported"
    assert ok.factor == 0.01

    for bad in ("", "   "):
        with pytest.raises(UnsupportedSourceStructureError, match="blank"):
            verify_or_classify_unit("W_L_SK", bad)

    # Both unrecognized units AND same-dimension contradictions yield unsupported (never silently scaled by 0.01)
    unsup_unknown = verify_or_classify_unit("W_L_SK", "fathom")
    assert unsup_unknown.status == "unsupported"

    unsup_same_dim = verify_or_classify_unit("W_L_SK", "m")
    assert unsup_same_dim.status == "unsupported"
