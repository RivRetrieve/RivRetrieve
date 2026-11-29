"""Synthetic checks of Ireland EPA HydroNet (`ie_epa`) series meaning and UK clock offsets."""

from __future__ import annotations

from datetime import UTC, datetime

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal.conversion import convert
from rivretrieve._internal.engine import (
    Instant,
    ProductConfig,
    ProviderConfig,
    RequestedWindow,
    SourceCallOrigin,
    SourceCoordinates,
    Unit,
    UnknownOriginFact,
    WindowEndpoint,
    ZoneValue,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.observations import (
    ObservationDataSchema,
    ObservationProvenance,
    ObservationResult,
    ReceiptAuthorship,
    ReceiptEntry,
    Receipts,
)
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.ie_epa.annotations import (
    FAQ_URL,
    IE_EPA_OBSERVATION_SCHEMA,
    IE_EPA_STATION_DATUM_SCHEMA,
)
from rivretrieve._internal.providers.ie_epa.clock import label_offsets
from rivretrieve._internal.providers.ie_epa.series import (
    SERIES_DEFINITIONS,
    SeriesDefinition,
    catalogue_product_rows,
    describe_associations,
)
from rivretrieve._internal.source_annotations import AnnotationScope
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceState,
    PhysicalPredicate,
    SeriesScope,
    SourceSeries,
)

GMT, BST, BDST = "+00:00", "+01:00", "+02:00"


def _definition(product_id: str, variant: str | None = None) -> SeriesDefinition:
    (match,) = [item for item in SERIES_DEFINITIONS if item.product_id == product_id and item.variant == variant]
    return match


def _series(definition: SeriesDefinition, station_id: str = "14057") -> SourceSeries:
    return SourceSeries(
        series_id=f"ie_epa/{station_id}/{definition.product_id}/{definition.column}",
        provider_id="ie_epa",
        station_id=station_id,
        product_id=definition.product_id,
        identity=definition.identity(),
        variant=definition.variant,
        facts=definition.segments(),
    )


# --- Series definitions -------------------------------------------------------------------------


def test_stage_15min_publishes_relative_and_absolute_variants_with_distinct_vertical_facts() -> None:
    relative = _definition("stage_15min", "relative")
    absolute = _definition("stage_15min", "absolute")

    assert (relative.column, absolute.column) == ("Value", "Absolute Value")
    assert relative.identity().published_id == "Value"
    assert absolute.identity().published_id == "Absolute Value"
    assert relative.identity().namespace == absolute.identity().namespace
    for facts in relative.segments():
        assert facts.vertical_reference.value == "gauge_zero"
        assert facts.vertical_datum.state is EvidenceState.SOURCE_SILENT
    for definition in (absolute, _definition("stage_daily")):
        for facts in definition.segments():
            assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
            assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
    gauge_zero = SeriesScope(predicates=(PhysicalPredicate(field="vertical_reference", value="gauge_zero"),))
    above_sea = SeriesScope(predicates=(PhysicalPredicate(field="vertical_reference", value="above_sea_level"),))
    assert gauge_zero.matches(_series(relative))
    assert not gauge_zero.matches(_series(absolute))
    assert not any(above_sea.matches(_series(item)) for item in SERIES_DEFINITIONS)


def test_only_absolute_stage_series_carry_the_current_datum_annotation() -> None:
    carriers = {
        (item.product_id, item.variant)
        for item in SERIES_DEFINITIONS
        if IE_EPA_STATION_DATUM_SCHEMA in item.annotation_schemas
    }
    assert carriers == {("stage_15min", "absolute"), ("stage_daily", None)}
    assert all(IE_EPA_OBSERVATION_SCHEMA in item.annotation_schemas for item in SERIES_DEFINITIONS)


def test_daily_products_are_start_labelled_gmt_day_means_in_every_clock_segment() -> None:
    for product_id in ("stage_daily", "discharge_daily"):
        segments = _definition(product_id).segments()
        expected = ((GMT, "00:00"), (BST, "01:00"), (BDST, "02:00"))
        for facts, (zone, label) in zip(segments, expected, strict=True):
            assert facts.frequency.value == "P1D"
            assert facts.statistic.value == "mean"
            assert facts.temporal_support.value == "calendar_day"
            assert facts.day_definition.value == "+00:00"
            assert facts.timestamp_anchor.value == "start"
            assert facts.time_zone.value == zone
            assert facts.label_time == label
            assert facts.clipping_axis is ClippingAxis.CALENDAR_DATE


def test_15min_products_are_instantaneous_and_not_found_by_a_15_minute_frequency() -> None:
    pt15m = SeriesScope(predicates=(PhysicalPredicate(field="frequency", value="PT15M"),))
    for definition in (
        _definition("stage_15min", "relative"),
        _definition("stage_15min", "absolute"),
        _definition("discharge_15min"),
    ):
        for facts, zone in zip(definition.segments(), (GMT, BST, BDST), strict=True):
            assert facts.frequency.state is EvidenceState.NOT_ESTABLISHED
            assert facts.statistic.value == "instantaneous"
            assert facts.temporal_support.value == "instantaneous"
            assert facts.timestamp_anchor.value == "measurement_time"
            assert facts.day_definition.state is EvidenceState.NOT_ESTABLISHED
            assert facts.time_zone.value == zone
            assert facts.label_time is None
            assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
        assert not pt15m.matches(_series(definition))
    rows = {row["product_id"]: row for row in catalogue_product_rows()}
    assert rows["stage_15min"]["frequency"] == rows["discharge_15min"]["frequency"] == "unknown"


def test_product_rows_do_not_depend_on_which_segment_or_variant_they_carry() -> None:
    from rivretrieve._internal.catalogues.products import product_row

    rows = {row["product_id"]: row for row in catalogue_product_rows()}
    for definition in SERIES_DEFINITIONS:
        for facts in definition.segments():
            row = product_row("ie_epa", definition.product_id, rows[definition.product_id]["native_id"], facts)
            assert row == rows[definition.product_id]


def test_descriptions_keep_one_identity_per_published_column_with_every_clock_segment() -> None:
    descriptions = describe_associations().descriptions
    assert sorted((item.product_id, item.variant, item.identity.published_id) for item in descriptions) == [
        ("discharge_15min", None, "Value"),
        ("discharge_daily", None, "Value"),
        ("stage_15min", "absolute", "Absolute Value"),
        ("stage_15min", "relative", "Value"),
        ("stage_daily", None, "Value"),
    ]
    for item in descriptions:
        assert [facts.time_zone.value for facts in item.facts] == [GMT, BST, BDST]
        assert len({facts.facts_id for facts in item.facts}) == 3
    every_fact = {
        ref.removeprefix("catalogue:ie_epa:")
        for item in descriptions
        for facts in item.facts
        for name in type(facts).model_fields
        for ref in getattr(getattr(facts, name), "evidence", ())
    }
    assert {
        "source.series.stage_references",
        "source.series.time_labels",
        "source.series.daily_means",
        "source.series.instantaneous_values",
    } <= every_fact


@pytest.mark.parametrize("product_id", ["stage_daily", "discharge_15min"])
def test_rows_outside_the_three_clock_offsets_have_no_fact_segment(product_id: str) -> None:
    with pytest.raises(FatalContractError, match="no '\\+03:00' fact segment"):
        _definition(product_id).facts_for_offset("+03:00")


def test_annotation_schemas_keep_quality_codes_verbatim_and_datum_as_series_attribute() -> None:
    (quality,) = IE_EPA_OBSERVATION_SCHEMA.fields
    (datum,) = IE_EPA_STATION_DATUM_SCHEMA.fields
    assert IE_EPA_OBSERVATION_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert (quality.name, quality.dtype, quality.reference_url) == ("quality_code_name", "String", FAQ_URL)
    assert IE_EPA_STATION_DATUM_SCHEMA.scope is AnnotationScope.SERIES
    assert (datum.name, datum.dtype) == ("station_gauge_datum_unit", "String")
    assert "current" in datum.description


# --- UK clock offsets ----------------------------------------------------------------------------


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text)


def test_offsets_follow_summer_time_across_spring_change() -> None:
    labels = [_at("2016-03-27 00:45"), _at("2016-03-27 02:00"), _at("2016-03-27 02:15")]
    assert label_offsets(labels) == (GMT, BST, BST)


def test_label_in_skipped_spring_hour_is_refused() -> None:
    with pytest.raises(UnsupportedSourceStructureError, match="skipped"):
        label_offsets([_at("2016-03-27 00:45"), _at("2016-03-27 01:30")])


def test_repeated_autumn_hour_is_summer_time_then_gmt_in_file_order() -> None:
    hour = ["01:00", "01:15", "01:30", "01:45"]
    labels = [_at("2016-10-30 00:45"), *(_at(f"2016-10-30 {t}") for t in hour * 2), _at("2016-10-30 02:00")]
    assert label_offsets(labels) == (BST, *([BST] * 4), *([GMT] * 4), GMT)


def test_sparse_repeated_hour_switches_to_gmt_when_labels_step_back() -> None:
    # Before 1981 the autumn change was at 02:00 GMT, so 02:00-02:59 repeats. An
    # "earliest instant" rule would put 02:10 before 02:40 and break UTC order.
    assert label_offsets([_at("1964-10-25 02:40"), _at("1964-10-25 02:10")]) == (BST, GMT)


def test_single_row_in_repeated_hour_is_the_first_copy() -> None:
    assert label_offsets([_at("2016-10-30 01:30"), _at("2016-10-30 03:00")]) == (BST, GMT)


def test_third_pass_through_a_repeated_hour_is_refused() -> None:
    labels = [_at("2016-10-30 01:30"), _at("2016-10-30 01:30"), _at("2016-10-30 01:30")]
    with pytest.raises(UnsupportedSourceStructureError, match="repeated"):
        label_offsets(labels)


def test_repeated_hour_state_does_not_carry_into_the_next_year() -> None:
    labels = [_at("2016-10-30 01:40"), _at("2016-10-30 01:20"), _at("2017-10-29 01:10"), _at("2017-10-29 01:40")]
    assert label_offsets(labels) == (BST, GMT, BST, BST)


@pytest.mark.parametrize("label", ["1975-03-16 02:00", "1968-02-18 02:30", "1972-03-19 02:30"])
def test_pre_1981_skipped_spring_hour_at_two_is_refused(label: str) -> None:
    with pytest.raises(UnsupportedSourceStructureError, match="skipped"):
        label_offsets([_at(label)])


def test_pre_1981_spring_hour_boundaries_are_accepted() -> None:
    assert label_offsets([_at("1975-03-16 01:59"), _at("1975-03-16 03:00")]) == (GMT, BST)


def test_1971_repeated_hour_at_two_is_summer_time_then_gmt() -> None:
    assert label_offsets([_at("1971-10-31 02:30"), _at("1971-10-31 02:15")]) == (BST, GMT)


def test_1968_to_1971_standard_time_is_plus_one_all_year() -> None:
    labels = [_at("1969-12-15 01:00"), _at("1970-01-15 12:00"), _at("1971-11-01 00:00")]
    assert label_offsets(labels) == (BST, BST, GMT)


def test_daily_labels_take_the_offset_at_midnight_utc() -> None:
    labels = [_at("1985-03-31 00:00"), _at("1985-04-01 01:00"), _at("2016-10-30 01:00"), _at("2016-10-31 00:00")]
    assert label_offsets(labels) == (GMT, BST, BST, GMT)


def test_labels_before_greenwich_mean_time_are_refused() -> None:
    # London local mean time (-00:01:15) applied before December 1847.
    with pytest.raises(UnsupportedSourceStructureError, match="offset"):
        label_offsets([_at("1840-01-01 00:00")])


def test_1946_winter_labels_are_gmt_where_dublin_would_be_plus_one() -> None:
    assert label_offsets([_at("1946-01-15 12:00"), _at("1946-02-01 00:00")]) == (GMT, GMT)


def test_spring_1948_labels_are_summer_time_from_14_march() -> None:
    labels = [_at("1948-03-13 12:00"), _at("1948-03-14 03:00"), _at("1948-04-17 12:00"), _at("1948-04-18 12:00")]
    assert label_offsets(labels) == (GMT, BST, BST, BST)


def test_double_summer_time_repeated_hour_is_plus_two_then_plus_one() -> None:
    # 1945-07-15 01:00 UTC: clocks go back from +02:00 to +01:00, repeating 02:00-02:59.
    labels = [_at("1945-07-15 01:45"), _at("1945-07-15 02:30"), _at("1945-07-15 02:15"), _at("1945-07-15 03:00")]
    assert label_offsets(labels) == (BDST, BDST, BST, BST)


def test_double_summer_time_skipped_hour_is_refused() -> None:
    # 1947-04-13 01:00 UTC: clocks go forward from +01:00 to +02:00, skipping 02:00-02:59.
    assert label_offsets([_at("1947-04-13 01:59"), _at("1947-04-13 03:00")]) == (BST, BDST)
    with pytest.raises(UnsupportedSourceStructureError, match="skipped"):
        label_offsets([_at("1947-04-13 02:30")])


def test_double_summer_time_daily_labels_are_two_oclock() -> None:
    labels = [_at("1945-07-14 02:00"), _at("1945-07-15 02:00"), _at("1945-07-16 01:00")]
    assert label_offsets(labels) == (BDST, BDST, BST)


# --- Engine behaviour with both segments --------------------------------------------------------


def _rows(definition: SeriesDefinition, labels: list[datetime]) -> tuple[pl.DataFrame, SourceSeries]:
    series = _series(definition)
    offsets = label_offsets(labels)
    rows = pl.DataFrame(
        {
            "station_id": series.station_id,
            "product_id": series.product_id,
            "time": labels,
            "value": [float(index) for index in range(len(labels))],
            "time_zone": list(offsets),
            "series_id": series.series_id,
            "facts_id": [definition.facts_for_offset(offset).facts_id for offset in offsets],
            "source_unit": definition.spec.source_unit,
        },
        schema={
            "station_id": pl.String,
            "product_id": pl.String,
            "time": pl.Datetime("us"),
            "value": pl.Float64,
            "time_zone": pl.String,
            "series_id": pl.String,
            "facts_id": pl.String,
            "source_unit": pl.String,
        },
    )
    return rows, series


def _config(definition: SeriesDefinition) -> ProviderConfig:
    unit = Unit.M if definition.spec.quantity == "stage" else Unit.M3_S
    product = ProductConfig(coordinates=SourceCoordinates(definition.product_id), unit=unit, semantics=Instant())
    return ProviderConfig(zone=ZoneValue("unknown"), products={ProductId(definition.product_id): product})


def _window(start: str, end: str) -> RequestedWindow:
    return RequestedWindow(WindowEndpoint.from_datetime(_at(start)), WindowEndpoint.from_datetime(_at(end)))


def _converted(definition: SeriesDefinition, labels: list[datetime], start: str, end: str) -> pl.DataFrame:
    rows, series = _rows(definition, labels)
    return convert(rows, _config(definition), _window(start, end), series=(series,)).value


def _result(frame: pl.DataFrame, series: SourceSeries) -> ObservationResult:
    provider = ProviderId("ie_epa")
    data = frame.select(ObservationDataSchema.polars_schema.names()).cast(ObservationDataSchema.polars_schema)
    origin = SourceCallOrigin(
        url="https://example.invalid/complete_15min.zip",
        request_parameters={},
        status_code=200,
        retrieved_at=datetime(2026, 11, 29, tzinfo=UTC),
        content_type="application/zip",
        source_path=UnknownOriginFact(),
        query=UnknownOriginFact(),
    )
    receipts = Receipts(
        provider_id=provider,
        entries=(ReceiptEntry(content=b"synthetic", origin=origin, authorship=ReceiptAuthorship.PUBLISHER_PAYLOAD),),
    )
    return ObservationResult(
        data=data,
        provenance=ObservationProvenance(source="live", provider_id=provider, metadata="{}"),
        issues=(),
        receipts=receipts,
        source_series=(series,),
    )


def test_repeated_autumn_hour_is_clipped_by_label_and_kept_distinct_in_utc() -> None:
    definition = _definition("stage_15min", "absolute")
    labels = [_at(f"2016-10-30 {t}") for t in ("00:45", "01:00", "01:30", "01:00", "01:30", "02:00")]
    rows, series = _rows(definition, labels)

    kept = convert(rows, _config(definition), _window("2016-10-30 01:00", "2016-10-30 01:59"), series=(series,))
    assert kept.value["time"].dt.strftime("%H:%M").to_list() == ["01:00", "01:30", "01:00", "01:30"]
    assert kept.value["time_zone"].to_list() == [BST, BST, GMT, GMT]

    utc = rr.to_utc(_result(kept.value, series)).data
    assert utc["time"].to_list() == [
        _at("2016-10-30 00:00"),
        _at("2016-10-30 00:30"),
        _at("2016-10-30 01:00"),
        _at("2016-10-30 01:30"),
    ]
    assert utc["time"].is_sorted()


def test_spring_change_rows_convert_to_continuous_utc() -> None:
    definition = _definition("discharge_15min")
    labels = [_at("2024-03-31 00:30"), _at("2024-03-31 00:45"), _at("2024-03-31 02:00"), _at("2024-03-31 02:15")]
    converted = _converted(definition, labels, "2024-03-31 00:00", "2024-03-31 23:59")
    utc = rr.to_utc(_result(converted, _series(definition))).data
    assert utc["time"].dt.strftime("%H:%M").to_list() == ["00:30", "00:45", "01:00", "01:15"]


def test_daily_date_request_selects_the_labelled_gmt_day_on_each_side_of_spring() -> None:
    definition = _definition("discharge_daily")
    labels = [_at("1985-03-30 00:00"), _at("1985-03-31 00:00"), _at("1985-04-01 01:00"), _at("1985-04-02 01:00")]

    winter = _converted(definition, labels, "1985-03-31", "1985-03-31")
    summer = _converted(definition, labels, "1985-04-01", "1985-04-01")
    both = _converted(definition, labels, "1985-03-31", "1985-04-01")

    assert winter.select("time", "time_zone").rows() == [(_at("1985-03-31 00:00"), GMT)]
    assert summer.select("time", "time_zone").rows() == [(_at("1985-04-01 01:00"), BST)]
    assert both.height == 2
    utc = rr.to_utc(_result(both, _series(definition))).data
    assert utc["time"].to_list() == [_at("1985-03-31 00:00"), _at("1985-04-01 00:00")]


def test_daily_date_request_in_year_round_summer_time_selects_one_label() -> None:
    definition = _definition("stage_daily")
    labels = [_at("1969-12-14 01:00"), _at("1969-12-15 01:00"), _at("1969-12-16 01:00")]
    converted = _converted(definition, labels, "1969-12-15", "1969-12-15")
    assert converted.select("time", "time_zone").rows() == [(_at("1969-12-15 01:00"), BST)]


def test_double_summer_time_daily_row_is_clipped_validated_and_converted() -> None:
    definition = _definition("discharge_daily")
    labels = [_at("1945-07-13 02:00"), _at("1945-07-14 02:00"), _at("1945-07-15 02:00"), _at("1945-07-16 01:00")]

    day = _converted(definition, labels, "1945-07-14", "1945-07-14")
    assert day.select("time", "time_zone").rows() == [(_at("1945-07-14 02:00"), BDST)]

    span = _converted(definition, labels, "1945-07-15", "1945-07-16")
    assert span["time_zone"].to_list() == [BDST, BST]
    utc = rr.to_utc(_result(span, _series(definition))).data
    assert utc["time"].to_list() == [_at("1945-07-15 00:00"), _at("1945-07-16 00:00")]

    rows, series = _rows(definition, [_at("1945-07-14 02:00")])
    wrong = rows.with_columns(pl.lit(datetime(1945, 7, 14, 1, 0)).cast(pl.Datetime("us")).alias("time"))
    with pytest.raises(FatalContractError, match="timestamp anchor 02:00"):
        convert(wrong, _config(definition), _window("1945-07-14", "1945-07-14"), series=(series,))


def test_daily_row_whose_label_contradicts_its_offset_is_refused() -> None:
    definition = _definition("discharge_daily")
    rows, series = _rows(definition, [_at("2020-06-15 01:00")])
    # A summer-date row labelled at 00:00 would belong to the previous GMT day.
    wrong = rows.with_columns(pl.lit(datetime(2020, 6, 15, 0, 0)).cast(pl.Datetime("us")).alias("time"))
    with pytest.raises(FatalContractError, match="timestamp anchor 01:00"):
        convert(wrong, _config(definition), _window("2020-06-15", "2020-06-15"), series=(series,))
