"""Physical facts and reading annotations of the Environment Agency Hydrology API (``uk_ea``)."""

from __future__ import annotations

import polars as pl
import pytest

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.uk_ea.annotations import UK_EA_READINGS_SCHEMA, reading_annotation_columns
from rivretrieve._internal.providers.uk_ea.series import PRODUCT_FACTS, physical_facts
from rivretrieve._internal.source_annotations import AnnotationScope
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission

INVENTORIES = "catalogue:uk_ea:source.product.measure_inventories"
DEFINITIONS = "catalogue:uk_ea:source.series.field_definitions"
GMT = ("catalogue:uk_ea:source.series.recorded_in_gmt", "catalogue:uk_ea:source.series.dataset_gmt_note")
WATER_DAY = "catalogue:uk_ea:source.series.water_day"

# product: (quantity, source unit, frequency, statistic, temporal support)
EXPECTED = {
    "discharge_15min_instantaneous": ("discharge", "m3/s", "PT15M", "instantaneous", "instantaneous"),
    "discharge_daily_max": ("discharge", "m3/s", "P1D", "max", "interval"),
    "discharge_daily_mean": ("discharge", "m3/s", "P1D", "mean", "interval"),
    "discharge_daily_min": ("discharge", "m3/s", "P1D", "min", "interval"),
    "stage_15min_instantaneous": ("stage", "m", "PT15M", "instantaneous", "instantaneous"),
    "stage_daily_max": ("stage", "m", "P1D", "max", "interval"),
    "stage_daily_min": ("stage", "m", "P1D", "min", "interval"),
    "water_temperature_15min_instantaneous": ("temperature", "°C", "PT15M", "instantaneous", "instantaneous"),
    "water_temperature_daily_max": ("temperature", "°C", "P1D", "max", "interval"),
    "water_temperature_daily_mean": ("temperature", "°C", "P1D", "mean", "interval"),
    "water_temperature_daily_min": ("temperature", "°C", "P1D", "min", "interval"),
}
WATER_DAY_PRODUCTS = {
    "discharge_daily_max",
    "discharge_daily_mean",
    "discharge_daily_min",
    "stage_daily_max",
    "stage_daily_min",
}


def test_every_packaged_product_has_facts() -> None:
    assert set(PRODUCT_FACTS) == set(EXPECTED)
    with pytest.raises(FatalContractError, match="no physical facts"):
        physical_facts("stage_daily_mean")


@pytest.mark.parametrize("product", sorted(EXPECTED))
def test_published_fields_establish_unit_frequency_statistic_and_support(product: str) -> None:
    facts = physical_facts(product)
    quantity, unit, frequency, statistic, support = EXPECTED[product]
    assert (facts.quantity.value, facts.quantity.state, facts.quantity.evidence) == (
        quantity,
        EvidenceState.KNOWN,
        (INVENTORIES,),
    )
    for fact, value in (
        (facts.source_unit, unit),
        (facts.frequency, frequency),
        (facts.statistic, statistic),
        (facts.temporal_support, support),
    ):
        assert (fact.value, fact.state, fact.evidence) == (value, EvidenceState.KNOWN, (INVENTORIES, DEFINITIONS))
    assert admission(facts).status == "supported"


@pytest.mark.parametrize("product", sorted(EXPECTED))
def test_every_product_is_recorded_in_gmt_and_clips_on_source_timestamps(product: str) -> None:
    facts = physical_facts(product)
    assert (facts.time_zone.value, facts.time_zone.state, facts.time_zone.evidence) == (
        "+00:00",
        EvidenceState.KNOWN,
        GMT,
    )
    assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert facts.label_time is None


@pytest.mark.parametrize("product", sorted(WATER_DAY_PRODUCTS))
def test_discharge_and_stage_daily_values_use_the_published_water_day(product: str) -> None:
    day = physical_facts(product).day_definition
    assert (day.value, day.state, day.evidence) == ("09:00+00:00", EvidenceState.KNOWN, (WATER_DAY,))


def test_only_daily_mean_discharge_is_start_anchored() -> None:
    for product in EXPECTED:
        anchor = physical_facts(product).timestamp_anchor
        if product == "discharge_daily_mean":
            assert (anchor.value, anchor.state, anchor.evidence) == ("start", EvidenceState.KNOWN, (WATER_DAY,))
        else:
            assert (anchor.value, anchor.state, anchor.evidence) == (None, EvidenceState.NOT_ESTABLISHED, ())


@pytest.mark.parametrize("product", sorted(set(EXPECTED) - WATER_DAY_PRODUCTS))
def test_other_products_leave_the_day_definition_unestablished(product: str) -> None:
    day = physical_facts(product).day_definition
    assert (day.value, day.state) == (None, EvidenceState.NOT_ESTABLISHED)


@pytest.mark.parametrize("product", sorted(EXPECTED))
def test_stage_datum_is_source_silent_and_absent_elsewhere(product: str) -> None:
    facts = physical_facts(product)
    for fact in (facts.vertical_reference, facts.vertical_datum):
        if product.startswith("stage_"):
            assert (fact.value, fact.state, fact.evidence) == (
                None,
                EvidenceState.SOURCE_SILENT,
                (INVENTORIES, DEFINITIONS),
            )
        else:
            assert (fact.value, fact.state) == (None, EvidenceState.NOT_ESTABLISHED)


def test_facts_ids_identify_distinct_physical_meanings() -> None:
    ids = {product: physical_facts(product).facts_id for product in EXPECTED}
    assert len(set(ids.values())) == len(ids)
    assert physical_facts("stage_daily_min").facts_id == ids["stage_daily_min"]


def test_reading_schema_declares_seven_published_string_fields() -> None:
    assert UK_EA_READINGS_SCHEMA.schema_id == "uk_ea.readings"
    assert UK_EA_READINGS_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert [(field.name, field.dtype) for field in UK_EA_READINGS_SCHEMA.fields] == [
        (name, "String") for name in ("date", "quality", "completeness", "qcode", "valid", "invalid", "missing")
    ]
    descriptions = {field.name: field.description for field in UK_EA_READINGS_SCHEMA.fields}
    assert "qflag" in descriptions["qcode"]
    assert "xsd:int" in descriptions["valid"] and "never rescaled" in descriptions["valid"]
    assert all(field.reference_url.startswith("https://") for field in UK_EA_READINGS_SCHEMA.fields)


def test_reading_annotations_keep_published_strings_and_absences() -> None:
    items = [
        {"dateTime": "2026-11-01T00:00:00", "date": "2026-11-01", "value": 1.2, "quality": "Good",
         "completeness": "Complete", "valid": "9166", "invalid": "0", "missing": "833"},
        {"dateTime": "2026-11-01T22:00:00", "date": "2026-11-01", "quality": "Missing"},
        {"dateTime": "2026-11-02T09:00:00", "quality": "NeverSeenBefore", "qcode": "ExtrapolateUpperPart"},
    ]  # fmt: skip
    mapped = reading_annotation_columns(items)
    assert mapped.schema is UK_EA_READINGS_SCHEMA
    frame = pl.DataFrame(mapped.columns)
    assert frame.to_dicts() == [
        {"date": "2026-11-01", "quality": "Good", "completeness": "Complete", "qcode": None,
         "valid": "9166", "invalid": "0", "missing": "833"},
        {"date": "2026-11-01", "quality": "Missing", "completeness": None, "qcode": None,
         "valid": None, "invalid": None, "missing": None},
        {"date": None, "quality": "NeverSeenBefore", "completeness": None, "qcode": "ExtrapolateUpperPart",
         "valid": None, "invalid": None, "missing": None},
    ]  # fmt: skip


def test_percentage_fields_accept_a_json_integer_as_its_decimal_digits() -> None:
    # No genuine integer example exists; the reference types these fields xsd:int.
    mapped = reading_annotation_columns([{"valid": 9270, "invalid": 0, "missing": "729"}, {"valid": -1}])
    frame = pl.DataFrame(mapped.columns)
    assert frame.select("valid", "invalid", "missing").to_dicts() == [
        {"valid": "9270", "invalid": "0", "missing": "729"},
        {"valid": "-1", "invalid": None, "missing": None},
    ]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("valid", 92.7),
        ("valid", True),
        ("invalid", False),
        ("missing", [729]),
        ("missing", {"value": 729}),
        ("date", 20261101),
        ("quality", 1),
        ("completeness", True),
        ("qcode", ["ExtrapolateUpperPart"]),
    ],
)
def test_other_reading_field_types_are_an_unsupported_structure(field: str, value: object) -> None:
    with pytest.raises(UnsupportedSourceStructureError, match=field):
        reading_annotation_columns([{field: value}])


def test_facts_agree_with_the_classifying_published_fields() -> None:
    from rivretrieve._internal.providers.uk_ea.generate_catalogue import PRODUCT_SPECS

    statistics = {"instantaneous": "instantaneous", "mean": "mean", "minimum": "min", "maximum": "max"}
    periods = {900: "PT15M", 86400: "P1D"}
    assert {spec.product_id for spec in PRODUCT_SPECS} == set(PRODUCT_FACTS)
    for spec in PRODUCT_SPECS:
        facts = physical_facts(spec.product_id)
        assert facts.source_unit.value == spec.unit_name
        assert facts.frequency.value == periods[spec.period]
        assert facts.statistic.value == statistics[spec.value_statistic.rsplit("/", 1)[1]]
