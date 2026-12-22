"""Unit tests for Sweden SMHI (``se_smhi``) Step 3 series identities, physical facts, and annotations."""

from __future__ import annotations

from datetime import datetime

import polars as pl
import pytest

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_annotations import AnnotationScope, ObservationAnnotationTable
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission


def test_se_smhi_series_identities_physical_facts_and_admission() -> None:
    from rivretrieve._internal.providers.se_smhi.series import (
        HYDROOBS_NAMESPACE,
        PRODUCT_IDS,
        product_facts,
        product_identity,
        source_descriptions,
        source_series,
    )

    assert PRODUCT_IDS == ("discharge_daily", "discharge_15min", "discharge_monthly", "water_temperature")

    expected_identities = {
        "discharge_daily": ("1", "Vattenföring (Dygn)"),
        "discharge_15min": ("2", "Vattenföring (15 min)"),
        "discharge_monthly": ("10", "Vattenföring (Månad)"),
        "water_temperature": ("4", "Vattendragstemperatur"),
    }
    for product_id, (pub_id, desc) in expected_identities.items():
        ident = product_identity(product_id)
        assert ident.namespace == HYDROOBS_NAMESPACE
        assert ident.published_id == pub_id
        assert ident.description == desc
        assert ident.origin == "mapping"
        assert ident.evidence

        series = source_series("2357", product_id)
        assert series.provider_id == "se_smhi"
        assert series.station_id == "2357"
        assert series.product_id == product_id
        assert series.variant is None
        assert len(series.facts) == 1

    # 1. discharge_daily (param 1): fixed +02:00 Swedish summer time year-round
    f_daily = product_facts("discharge_daily")
    assert admission(f_daily).status == "supported"
    assert admission(f_daily).target_unit == "m3/s"
    assert admission(f_daily).factor == 1.0
    assert admission(f_daily).offset == 0.0
    assert f_daily.quantity.value == "discharge"
    assert f_daily.source_unit.value == "m³/s"
    assert f_daily.normalized_unit == "m3/s"
    assert f_daily.frequency.value == "P1D"
    assert f_daily.statistic.state is EvidenceState.SOURCE_SILENT
    assert f_daily.statistic.value is None
    assert f_daily.statistic.evidence
    assert f_daily.temporal_support.value == "calendar_day"
    assert f_daily.day_definition.value == "+02:00"
    assert f_daily.timestamp_anchor.value == "start"
    assert f_daily.time_zone.value == "+02:00"
    assert f_daily.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert f_daily.label_time == "00:00"
    assert f_daily.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
    assert f_daily.vertical_datum.state is EvidenceState.NOT_ESTABLISHED

    # 2. discharge_15min (param 2): UTC start anchor, 15-min cadence
    f_15m = product_facts("discharge_15min")
    assert admission(f_15m).status == "supported"
    assert admission(f_15m).target_unit == "m3/s"
    assert f_15m.frequency.value == "PT15M"
    assert "catalogue:se_smhi:source.series.multistation_witnesses" not in f_15m.frequency.evidence
    assert "catalogue:se_smhi:source.series.multistation_witnesses" not in f_15m.time_zone.evidence
    assert f_15m.statistic.state is EvidenceState.SOURCE_SILENT
    assert f_15m.temporal_support.state is EvidenceState.SOURCE_SILENT
    assert f_15m.day_definition.state is EvidenceState.NOT_ESTABLISHED
    assert f_15m.timestamp_anchor.value == "start"
    assert f_15m.time_zone.value == "+00:00"
    assert f_15m.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert f_15m.label_time is None

    # 3. discharge_monthly (param 10): CALENDAR_MONTH, gated time_zone/label_time unestablished
    f_mon = product_facts("discharge_monthly")
    assert admission(f_mon).status == "supported"
    assert admission(f_mon).target_unit == "m3/s"
    assert f_mon.frequency.value == "P1M"
    assert f_mon.statistic.state is EvidenceState.SOURCE_SILENT
    assert f_mon.temporal_support.value == "calendar_month"
    assert f_mon.timestamp_anchor.state is EvidenceState.SOURCE_SILENT
    assert f_mon.time_zone.state is EvidenceState.NOT_ESTABLISHED
    assert f_mon.day_definition.state is EvidenceState.NOT_ESTABLISHED
    assert f_mon.clipping_axis is ClippingAxis.CALENDAR_MONTH
    assert f_mon.label_time is None

    # 4. water_temperature (param 4): multi-station verified +02:00 / 00:00, silent day boundary
    f_temp = product_facts("water_temperature")
    assert admission(f_temp).status == "supported"
    assert admission(f_temp).target_unit == "degC"
    assert admission(f_temp).factor == 1.0
    assert admission(f_temp).offset == 0.0
    assert f_temp.quantity.value == "temperature"
    assert f_temp.source_unit.value == "°C"
    assert f_temp.normalized_unit == "degC"
    assert f_temp.frequency.value == "P1D"
    assert f_temp.statistic.state is EvidenceState.SOURCE_SILENT
    assert f_temp.temporal_support.state is EvidenceState.SOURCE_SILENT
    assert f_temp.day_definition.state is EvidenceState.SOURCE_SILENT
    assert f_temp.timestamp_anchor.state is EvidenceState.SOURCE_SILENT
    assert f_temp.time_zone.value == "+02:00"
    assert "catalogue:se_smhi:source.series.iso_metadata" not in f_temp.time_zone.evidence
    assert "catalogue:se_smhi:source.product.parameter_listings" in f_temp.time_zone.evidence
    assert "catalogue:se_smhi:source.series.multistation_witnesses" in f_temp.time_zone.evidence
    assert f_temp.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert f_temp.label_time == "00:00"

    descriptions = source_descriptions()
    assert descriptions.provider_id == "se_smhi"
    assert {item.product_id for item in descriptions.descriptions} == set(PRODUCT_IDS)

    with pytest.raises(FatalContractError, match="Unsupported se_smhi product"):
        product_facts("stage_daily")


def test_se_smhi_quality_annotation_schema_validates_codes() -> None:
    from rivretrieve._internal.providers.se_smhi.annotations import (
        QUALITY_CODE_FIELD,
        QUALITY_CODES,
        SE_SMHI_QUALITY_DOCS_URL,
        SE_SMHI_QUALITY_SCHEMA,
    )
    from rivretrieve._internal.providers.se_smhi.series import source_series

    assert SE_SMHI_QUALITY_SCHEMA.schema_id == "se_smhi.quality"
    assert SE_SMHI_QUALITY_SCHEMA.provider_id == "se_smhi"
    assert SE_SMHI_QUALITY_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert SE_SMHI_QUALITY_SCHEMA.fields == (QUALITY_CODE_FIELD,)
    assert QUALITY_CODE_FIELD.name == "quality"
    assert QUALITY_CODE_FIELD.dtype == "String"
    assert QUALITY_CODE_FIELD.reference_url == SE_SMHI_QUALITY_DOCS_URL
    assert SE_SMHI_QUALITY_DOCS_URL.startswith("https://opendata.smhi.se/")
    assert set(QUALITY_CODES) == {"G", "Y", "O"}

    series = source_series("2357", "discharge_daily")
    facts_id = series.facts[0].facts_id
    rows = pl.DataFrame(
        {
            "series_id": [series.series_id] * 3,
            "facts_id": [facts_id] * 3,
            "station_id": ["2357"] * 3,
            "product_id": ["discharge_daily"] * 3,
            "time": [
                datetime(2026, 12, 18, 0, 0),
                datetime(2026, 12, 19, 0, 0),
                datetime(2026, 12, 20, 0, 0),
            ],
            "time_zone": ["+02:00"] * 3,
        }
    )
    table = ObservationAnnotationTable.from_measured_rows(
        schema=SE_SMHI_QUALITY_SCHEMA,
        rows=rows,
        columns={"quality": ["G", "Y", "O"]},
    )
    assert table.rows["quality"].to_list() == ["G", "Y", "O"]
    assert table.rows["measured"].to_list() == [True, True, True]
