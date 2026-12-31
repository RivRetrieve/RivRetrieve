"""Step 3 unit tests for Belgium (Flanders) Waterinfo HIC (``be_hic``) series meaning and annotations."""

from __future__ import annotations

import pytest

from rivretrieve._internal.providers.be_hic.annotations import (
    BE_HIC_QUALITY_CODES_URL,
    BE_HIC_QUALITY_SCHEMA,
    BE_HIC_TIDE_SCHEMA,
    QUALITY_CODES,
)
from rivretrieve._internal.providers.be_hic.series import (
    KIWIS_NAMESPACE,
    PRODUCT_BY_ID,
    PRODUCT_SPECS,
    physical_facts,
    source_series,
)


def test_quality_and_tide_annotation_schemas() -> None:
    assert len(QUALITY_CODES) == 38
    assert QUALITY_CODES[11][0] == "M_G_1"
    assert QUALITY_CODES[43][0] == "Mcal_E_BLV"
    assert QUALITY_CODES[72][0] == "Mcal_S_BLE"
    assert QUALITY_CODES[221][0] == "I_U1_X"
    assert QUALITY_CODES[254][0] == "Th_Aggr"

    assert BE_HIC_QUALITY_SCHEMA.schema_id == "be_hic.quality"
    assert BE_HIC_QUALITY_SCHEMA.provider_id == "be_hic"
    assert str(BE_HIC_QUALITY_SCHEMA.scope) == "observation"
    assert [(f.name, f.dtype) for f in BE_HIC_QUALITY_SCHEMA.fields] == [
        ("quality_code", "Int64"),
        ("quality_code_name", "String"),
        ("quality_code_description", "String"),
    ]
    assert all(f.reference_url == BE_HIC_QUALITY_CODES_URL for f in BE_HIC_QUALITY_SCHEMA.fields)

    assert BE_HIC_TIDE_SCHEMA.schema_id == "be_hic.tide"
    assert BE_HIC_TIDE_SCHEMA.provider_id == "be_hic"
    assert str(BE_HIC_TIDE_SCHEMA.scope) == "observation"
    assert [(f.name, f.dtype) for f in BE_HIC_TIDE_SCHEMA.fields] == [("tide_number", "Int64")]


@pytest.mark.parametrize("product_id", [spec.product_id for spec in PRODUCT_SPECS])
def test_product_physical_facts_match_verified_step3_semantics(product_id: str) -> None:
    spec = PRODUCT_BY_ID[product_id]
    facts = physical_facts(product_id)

    assert facts.quantity.value == spec.quantity
    assert facts.source_unit.value == spec.source_unit
    assert facts.normalized_unit == spec.normalized_unit
    assert facts.time_zone.value == "+01:00"
    assert facts.frequency.value == spec.frequency
    assert facts.statistic.value == spec.statistic

    if spec.frequency == "P1D":
        assert facts.temporal_support.value == "interval"
        assert facts.timestamp_anchor.value == "start"
        assert facts.day_definition.value == "+01:00"
        assert facts.clipping_axis.value == "calendar_date"
        assert facts.label_time == "00:00"
        assert "catalogue:be_hic:source.series.temporal_semantics" in facts.temporal_support.evidence
    elif spec.frequency == "PT1H":
        assert facts.temporal_support.value == "interval"
        assert facts.timestamp_anchor.value == "end"
        assert facts.day_definition.value is None
        assert facts.clipping_axis.value == "source_timestamp"
        assert facts.label_time is None
        assert "catalogue:be_hic:source.series.temporal_semantics" in facts.temporal_support.evidence
    else:
        assert facts.temporal_support.value is None
        assert facts.timestamp_anchor.value is None
        assert facts.day_definition.value is None
        assert facts.clipping_axis.value == "source_timestamp"
        assert facts.label_time is None

    if spec.quantity == "stage":
        assert facts.vertical_reference.value == "above_sea_level"
        assert facts.vertical_datum.value == "TAW"
        assert "catalogue:be_hic:source.series.stage_vertical_reference" in facts.vertical_reference.evidence
    else:
        assert facts.vertical_reference.value is None
        assert facts.vertical_datum.value is None


def test_cmdtide_statistics_and_source_series_identity() -> None:
    assert PRODUCT_BY_ID["stage_tidal_high"].statistic == "max"
    assert PRODUCT_BY_ID["stage_tidal_low"].statistic == "min"
    assert PRODUCT_BY_ID["stage_tidal_high_low"].statistic is None
    assert {spec.product_id for spec in PRODUCT_SPECS if spec.is_cmdtide} == {
        "stage_tidal_high_low",
        "stage_tidal_high",
        "stage_tidal_low",
    }

    series = source_series("zes21a-1066", "stage_tidal_high", ts_id="53999010", origin="catalogue")
    assert series.identity.namespace == KIWIS_NAMESPACE
    assert series.identity.published_id == "53999010"
    assert series.variant == "53999010"
    assert series.facts[0].statistic.value == "max"
    assert series.facts[0].vertical_datum.value == "TAW"
