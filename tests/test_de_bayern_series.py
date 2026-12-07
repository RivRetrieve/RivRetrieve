"""Unit tests for Germany (Bavaria) LfU GKD Bayern (``de_bayern``) Step 3 series semantics and annotations."""

from __future__ import annotations

import polars as pl
import pytest

from rivretrieve._internal.providers.de_bayern.annotations import (
    DE_BAYERN_FLUESSE_URL,
    DE_BAYERN_SERIES_SCHEMA,
    build_series_annotations,
)
from rivretrieve._internal.providers.de_bayern.generate_catalogue import catalogue_product_rows
from rivretrieve._internal.providers.de_bayern.series import (
    NAMESPACE,
    PRODUCT_SPECS,
    PRODUCTS_BY_ID,
    physical_facts,
    source_identity,
    source_series,
)
from rivretrieve._internal.source_annotations import AnnotationScope
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission


def test_product_specs_cover_all_twelve_gkd_bayern_products() -> None:
    assert len(PRODUCT_SPECS) == 12
    assert set(PRODUCTS_BY_ID) == {
        "discharge_daily_max",
        "discharge_daily_mean",
        "discharge_daily_min",
        "discharge_subdaily",
        "stage_daily_max",
        "stage_daily_mean",
        "stage_daily_min",
        "stage_subdaily",
        "temperature_daily_max",
        "temperature_daily_mean",
        "temperature_daily_min",
        "temperature_subdaily",
    }


@pytest.mark.parametrize(
    ("product_id", "expected_quantity", "expected_source_unit", "expected_target_unit", "expected_stat"),
    [
        ("discharge_daily_mean", "discharge", "m3/s", "m3/s", "mean"),
        ("discharge_daily_max", "discharge", "m3/s", "m3/s", "max"),
        ("discharge_daily_min", "discharge", "m3/s", "m3/s", "min"),
        ("stage_daily_mean", "stage", "cm", "m", "mean"),
        ("stage_daily_max", "stage", "cm", "m", "max"),
        ("stage_daily_min", "stage", "cm", "m", "min"),
        ("temperature_daily_mean", "temperature", "degC", "degC", "mean"),
        ("temperature_daily_max", "temperature", "degC", "degC", "max"),
        ("temperature_daily_min", "temperature", "degC", "degC", "min"),
    ],
)
def test_daily_physical_facts_establish_p1d_statistics_and_honest_unknowns(
    product_id: str,
    expected_quantity: str,
    expected_source_unit: str,
    expected_target_unit: str,
    expected_stat: str,
) -> None:
    spec = PRODUCTS_BY_ID[product_id]
    datum = "m NHN (DHHN2016)" if spec.theme == "wasserstand" else None
    facts = physical_facts(spec, gauge_zero_unit=datum)

    assert facts.quantity.state is EvidenceState.KNOWN
    assert facts.quantity.value == expected_quantity
    assert facts.source_unit.state is EvidenceState.KNOWN
    assert facts.source_unit.value == expected_source_unit
    assert facts.frequency.state is EvidenceState.KNOWN
    assert facts.frequency.value == "P1D"
    assert facts.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert facts.statistic.state is EvidenceState.KNOWN
    assert facts.statistic.value == expected_stat
    assert facts.label_time is None
    assert facts.day_definition.state is EvidenceState.NOT_ESTABLISHED
    assert facts.timestamp_anchor.state is EvidenceState.NOT_ESTABLISHED
    assert facts.time_zone.state is EvidenceState.NOT_ESTABLISHED

    if expected_stat == "mean":
        assert facts.temporal_support.state is EvidenceState.KNOWN
        assert facts.temporal_support.value == "interval"
    else:
        assert facts.temporal_support.state is EvidenceState.NOT_ESTABLISHED

    admitted = admission(facts)
    assert admitted.status == "supported"
    assert admitted.target_unit == expected_target_unit


def test_subdaily_physical_facts_match_verbatim_gkd_statements() -> None:
    q = physical_facts(PRODUCTS_BY_ID["discharge_subdaily"])
    w = physical_facts(PRODUCTS_BY_ID["stage_subdaily"], gauge_zero_unit="m NN (DHHN12)")
    wt = physical_facts(PRODUCTS_BY_ID["temperature_subdaily"])

    for facts in (q, w, wt):
        assert facts.frequency.state is EvidenceState.NOT_ESTABLISHED
        assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
        assert facts.temporal_support.state is EvidenceState.NOT_ESTABLISHED
        assert facts.day_definition.state is EvidenceState.NOT_ESTABLISHED
        assert facts.timestamp_anchor.state is EvidenceState.NOT_ESTABLISHED
        assert facts.time_zone.state is EvidenceState.NOT_ESTABLISHED
        assert facts.label_time is None

    assert q.statistic.state is EvidenceState.SOURCE_SILENT
    assert w.statistic.state is EvidenceState.KNOWN
    assert w.statistic.value == "mean"
    assert wt.statistic.state is EvidenceState.KNOWN
    assert wt.statistic.value == "mean"

    assert admission(q).target_unit == "m3/s"
    assert admission(w).target_unit == "m"
    assert admission(wt).target_unit == "degC"


def test_stage_vertical_reference_and_per_station_vertical_datum() -> None:
    spec = PRODUCTS_BY_ID["stage_daily_mean"]

    nhn = physical_facts(spec, gauge_zero_unit="m NHN (DHHN2016)")
    assert nhn.vertical_reference.state is EvidenceState.KNOWN
    assert nhn.vertical_reference.value == "gauge_zero"
    assert nhn.vertical_datum.state is EvidenceState.KNOWN
    assert nhn.vertical_datum.value == "m NHN (DHHN2016)"

    nn = physical_facts(spec, gauge_zero_unit="m NN (DHHN12)")
    assert nn.vertical_datum.state is EvidenceState.KNOWN
    assert nn.vertical_datum.value == "m NN (DHHN12)"
    assert nn.facts_id != nhn.facts_id

    silent = physical_facts(spec, gauge_zero_unit=None)
    assert silent.vertical_reference.state is EvidenceState.KNOWN
    assert silent.vertical_reference.value == "gauge_zero"
    assert silent.vertical_datum.state is EvidenceState.SOURCE_SILENT
    assert silent.vertical_datum.value is None
    assert silent.facts_id not in {nhn.facts_id, nn.facts_id}

    q = physical_facts(PRODUCTS_BY_ID["discharge_daily_mean"], gauge_zero_unit="m NHN (DHHN2016)")
    assert q.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
    assert q.vertical_datum.state is EvidenceState.NOT_ESTABLISHED


def test_source_identity_and_canonical_product_rows() -> None:
    spec = PRODUCTS_BY_ID["temperature_daily_mean"]
    ident = source_identity(spec, origin="catalogue")
    assert ident.namespace == NAMESPACE
    assert ident.published_id == "wassertemperatur/jahreswerte/Wassertemperatur"
    assert ident.origin == "catalogue"
    assert "Step 2" not in (ident.description or "")
    assert ident.evidence

    series = source_series("10091008", "stage_daily_mean", gauge_zero_unit="m NHN (DHHN2016)", origin="catalogue")
    assert series.provider_id == "de_bayern"
    assert series.station_id == "10091008"
    assert series.product_id == "stage_daily_mean"
    assert series.facts[0].vertical_datum.value == "m NHN (DHHN2016)"

    rows = {row["product_id"]: row for row in catalogue_product_rows()}
    assert len(rows) == 12
    assert rows["discharge_daily_mean"]["frequency"] == "P1D"
    assert rows["discharge_daily_mean"]["statistic"] == "mean"
    assert rows["discharge_daily_mean"]["period_type"] == "interval"
    assert rows["discharge_daily_mean"]["period_anchor"] == "unknown"
    assert rows["discharge_daily_max"]["frequency"] == "P1D"
    assert rows["discharge_daily_max"]["statistic"] == "max"
    assert rows["discharge_daily_max"]["period_type"] == "unknown"
    assert rows["stage_daily_mean"]["unit"] == "m"
    assert rows["stage_subdaily"]["frequency"] == "unknown"
    assert rows["stage_subdaily"]["statistic"] == "mean"
    assert rows["temperature_subdaily"]["observed_property"] == "water_temperature"
    assert rows["temperature_subdaily"]["statistic"] == "mean"
    assert rows["discharge_subdaily"]["statistic"] == "unknown"


def test_series_annotation_schema_and_builder() -> None:
    assert DE_BAYERN_SERIES_SCHEMA.schema_id == "de_bayern.series"
    assert DE_BAYERN_SERIES_SCHEMA.provider_id == "de_bayern"
    assert DE_BAYERN_SERIES_SCHEMA.scope is AnnotationScope.SERIES
    fields = {f.name: f for f in DE_BAYERN_SERIES_SCHEMA.fields}
    assert set(fields) == {"is_virtual_gauge", "operator"}
    assert fields["is_virtual_gauge"].dtype == "Boolean"
    assert fields["operator"].dtype == "String"
    assert all(f.reference_url and f.reference_url.startswith("https://www.gkd.bayern.de/") for f in fields.values())
    assert DE_BAYERN_FLUESSE_URL == "https://www.gkd.bayern.de/de/fluesse"

    table = build_series_annotations(
        [
            ("s1", True, "Wasserwirtschaftsamt München"),
            ("s2", False, "Wasserwirtschaftsamt Donauwörth"),
            ("s3", False, None),
        ]
    )
    assert table.schema == DE_BAYERN_SERIES_SCHEMA
    assert table.rows.schema == pl.Schema(
        {"series_id": pl.String, "is_virtual_gauge": pl.Boolean, "operator": pl.String}
    )
    assert table.rows.to_dicts() == [
        {"series_id": "s1", "is_virtual_gauge": True, "operator": "Wasserwirtschaftsamt München"},
        {"series_id": "s2", "is_virtual_gauge": False, "operator": "Wasserwirtschaftsamt Donauwörth"},
        {"series_id": "s3", "is_virtual_gauge": False, "operator": None},
    ]
