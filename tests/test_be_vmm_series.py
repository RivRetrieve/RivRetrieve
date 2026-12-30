"""Source-independent tests for Belgium (Flanders) Waterinfo VMM (`be_vmm`) Step 3 series meaning and annotations."""

from __future__ import annotations

from datetime import datetime

import pytest

from rivretrieve._internal.physical_window import native_window
from rivretrieve._internal.providers.be_vmm.annotations import (
    BE_VMM_QUALITY_REFERENCE_URL,
    BE_VMM_QUALITY_SCHEMA,
)
from rivretrieve._internal.providers.be_vmm.series import (
    KIWIS_NAMESPACE,
    PRODUCT_BY_ID,
    PRODUCT_SPECS,
    catalogue_product_rows,
    source_series,
)
from rivretrieve._internal.source_annotations import AnnotationScope
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, PhysicalPredicate, SeriesScope, admission


def test_be_vmm_quality_annotation_schema() -> None:
    assert BE_VMM_QUALITY_SCHEMA.schema_id == "be_vmm.quality"
    assert BE_VMM_QUALITY_SCHEMA.provider_id == "be_vmm"
    assert BE_VMM_QUALITY_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert [(field.name, field.dtype) for field in BE_VMM_QUALITY_SCHEMA.fields] == [
        ("quality_code", "Int64"),
        ("quality_code_name", "String"),
        ("quality_code_description", "String"),
    ]
    assert all(field.reference_url == BE_VMM_QUALITY_REFERENCE_URL for field in BE_VMM_QUALITY_SCHEMA.fields)


def test_all_73_products_satisfy_step3_physical_contracts_and_cet_windowing() -> None:
    assert len(PRODUCT_SPECS) == 73
    assert len(PRODUCT_BY_ID) == 73
    rows = {row["product_id"]: row for row in catalogue_product_rows()}
    assert len(rows) == 73

    for spec in PRODUCT_SPECS:
        mapping = spec.series_mapping(published_id="67032042")
        assert mapping.namespace == KIWIS_NAMESPACE
        facts = mapping.physical_facts()
        dec = admission(facts)
        assert dec.status == "supported"
        assert facts.time_zone.state is EvidenceState.KNOWN
        assert facts.time_zone.value == "+01:00"

        if spec.quantity == "discharge":
            assert facts.source_unit.value == "m³/s"
            assert dec.target_unit == "m3/s"
            assert dec.factor == pytest.approx(1.0)
            assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
            assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
        elif spec.quantity == "temperature":
            assert facts.source_unit.value == "°C"
            assert dec.target_unit == "degC"
            assert dec.factor == pytest.approx(1.0)
            assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
            assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
        else:
            assert facts.source_unit.value == "m"
            assert dec.target_unit == "m"
            assert dec.factor == pytest.approx(1.0)
            if spec.vertical_reference == "above_sea_level":
                assert facts.vertical_reference.state is EvidenceState.KNOWN
                assert facts.vertical_reference.value == "above_sea_level"
            else:
                assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
                assert facts.vertical_reference.value is None
            assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
            assert facts.vertical_datum.value is None

        cat_row = rows[spec.product_id]
        assert cat_row["unit"] == dec.target_unit
        assert facts.frequency.value == spec.frequency
        assert cat_row["frequency"] == spec.frequency

        if spec.is_historical_daily_utc_midnight:
            assert facts.frequency.value == "P1D"
            assert facts.statistic.value == "mean"
            assert facts.day_definition.state is EvidenceState.NOT_ESTABLISHED
            assert facts.clipping_axis is ClippingAxis.CALENDAR_DATE
            assert facts.label_time == "01:00"
        elif spec.frequency == "P1D":
            assert facts.day_definition.value == "+01:00"
            assert facts.clipping_axis is ClippingAxis.CALENDAR_DATE
            assert facts.label_time == "00:00"
            win = native_window(datetime(2024, 3, 29, 12, 0), datetime(2024, 4, 2, 6, 0), facts)
            assert win.start == datetime(2024, 3, 29, 0, 0)
            assert win.end == datetime(2024, 4, 2, 23, 59, 59, 999999)
        elif spec.frequency in {"P1M", "P1Y"}:
            assert facts.day_definition.value is None
            assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
            assert facts.label_time == "00:00"
        else:
            assert facts.day_definition.value is None
            assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
            assert facts.label_time is None


def test_be_vmm_shortname_priority_and_frequency_predicates() -> None:
    stage_hourly = PRODUCT_BY_ID["stage_hourly"]
    assert stage_hourly.shortname_rank("h.Cmd.Abs") == 0
    assert stage_hourly.shortname_rank("60m.Cmd.Abs") == 1
    assert stage_hourly.shortname_rank("h.Cmd.P.RelAbs") is None

    stage_15min = PRODUCT_BY_ID["stage_15min"]
    assert stage_15min.reads_absolute_value_column is True
    assert stage_15min.shortname_rank("15m.Cmd.Pv.RelAbs") == 0
    assert stage_15min.shortname_rank("15m.Cmd.Pv.Abs") == 1

    hourly = source_series("L01_428", "discharge_hourly", ts_id="67030042")
    yearly = source_series("L01_428", "discharge_yearly_mean", ts_id="67041042")
    assert SeriesScope(predicates=(PhysicalPredicate(field="frequency", value="PT60M"),)).matches(hourly)
    assert SeriesScope(predicates=(PhysicalPredicate(field="frequency", value="P12M"),)).matches(yearly)
    with pytest.raises(ValueError, match="Unsupported frequency 'daily'"):
        PhysicalPredicate(field="frequency", value="daily")
