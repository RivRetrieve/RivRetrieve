"""Step 3 series identity, physical meaning, Admission, and fail-closed CSV contract tests for ``de_nrw``."""

from __future__ import annotations

from datetime import datetime

import polars as pl
import pytest

from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.de_nrw.series import (
    SOURCE_NAMESPACE,
    catalogue_product_rows,
    describe_associations,
    parse_hydro_csv_header,
    parse_hydro_csv_timestamp,
    parse_hydro_csv_value,
    physical_facts,
    source_series,
    validate_hydro_csv_row_columns,
)
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission


@pytest.mark.parametrize(
    ("product_id", "unit_code", "expected_source_unit", "expected_norm_unit", "expected_target", "expected_factor"),
    [
        ("discharge", "m3/s", "m³/s", "m3/s", "m3/s", 1.0),
        ("discharge", "l/s", "l/s", "l/s", "m3/s", 0.001),
        ("stage", "cm", "cm", "cm", "m", 0.01),
        ("stage", "mm", "mm", "mm", "m", 0.001),
        ("stage", "m", "m", "m", "m", 1.0),
    ],
)
def test_step3_physical_facts_and_admission_across_all_five_native_units(
    product_id: str,
    unit_code: str,
    expected_source_unit: str,
    expected_norm_unit: str,
    expected_target: str,
    expected_factor: float,
) -> None:
    facts = physical_facts(product_id, unit_code)
    assert facts.quantity.state is EvidenceState.KNOWN
    assert facts.quantity.value == product_id
    assert facts.source_unit.state is EvidenceState.KNOWN
    assert facts.source_unit.value == expected_source_unit
    assert facts.normalized_unit == expected_norm_unit

    # Primary segment establishes fixed +01:00 CET/MEZ year-round
    assert facts.time_zone.state is EvidenceState.KNOWN
    assert facts.time_zone.value == "+01:00"
    assert "catalogue:de_nrw:source.series.meaning_witnesses" in facts.time_zone.evidence

    # Multi-decade mixed-cadence semantics stay honestly SOURCE_SILENT
    for silent_field in ("frequency", "statistic", "temporal_support", "day_definition", "timestamp_anchor"):
        ef = getattr(facts, silent_field)
        assert ef.state is EvidenceState.SOURCE_SILENT, f"Expected {silent_field} SOURCE_SILENT"
        assert ef.value is None
    assert facts.label_time is None
    assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP

    # Stage vertical reference is established as gauge_zero; vertical datum stays SOURCE_SILENT
    if product_id == "stage":
        assert facts.vertical_reference.state is EvidenceState.KNOWN
        assert facts.vertical_reference.value == "gauge_zero"
        assert "catalogue:de_nrw:source.series.meaning_witnesses" in facts.vertical_reference.evidence
        assert facts.vertical_datum.state is EvidenceState.SOURCE_SILENT
        assert facts.vertical_datum.value is None
    else:
        assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
        assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED

    # Admission computes exact dimensional target unit and factor
    adm = admission(facts)
    assert adm.status == "supported"
    assert adm.target_unit == expected_target
    assert adm.factor == pytest.approx(expected_factor)
    assert adm.offset == 0.0


def test_two_segment_naive_timezone_facts_are_distinct_and_honest() -> None:
    primary = physical_facts("stage", "cm", time_zone_known=True)
    naive = physical_facts("stage", "cm", time_zone_known=False)

    assert primary.facts_id != naive.facts_id
    assert primary.time_zone.state is EvidenceState.KNOWN
    assert primary.time_zone.value == "+01:00"
    assert naive.time_zone.state is EvidenceState.SOURCE_SILENT
    assert naive.time_zone.value is None
    assert naive.vertical_reference.value == "gauge_zero"
    assert admission(naive).status == "supported"
    assert admission(naive).factor == pytest.approx(0.01)


def test_source_identity_and_products_table_keep_unknown_cadence_and_statistic() -> None:
    rows = {row["product_id"]: row for row in catalogue_product_rows()}
    assert set(rows) == {"discharge", "stage"}
    for pid, expected_unit, expected_native in [
        ("discharge", "m3/s", "hydro/q"),
        ("stage", "m", "hydro/w"),
    ]:
        assert rows[pid]["observed_property"] == pid
        assert rows[pid]["unit"] == expected_unit
        assert rows[pid]["native_id"] == expected_native
        assert rows[pid]["frequency"] == "unknown"
        assert rows[pid]["statistic"] == "unknown"
        assert rows[pid]["period_type"] == "unknown"
        assert rows[pid]["period_anchor"] == "unknown"

    s_q = source_series("2718193000100", "discharge", "m3/s")
    s_w = source_series("2718193000100", "stage", "cm")
    assert s_q.series_id != s_w.series_id
    assert s_q.identity.namespace == SOURCE_NAMESPACE
    assert s_q.identity.published_id == "hydro/q"
    assert s_w.identity.published_id == "hydro/w"
    assert s_q.variant is None

    descs = describe_associations(
        [
            ("2718193000100", "discharge", "m3/s"),
            ("2785710000100", "stage", "m"),
            ("3448310000300", "stage", "cm"),
        ]
    )
    assert len(descs.descriptions) == 3
    by_station = {sid: d.facts[0] for d in descs.descriptions for sid in d.station_ids}
    assert by_station["2718193000100"].time_zone.value == "+01:00"
    assert by_station["2785710000100"].time_zone.value == "+01:00"
    assert by_station["3448310000300"].time_zone.state is EvidenceState.SOURCE_SILENT
    assert by_station["3448310000300"].time_zone.value is None


@pytest.mark.parametrize(
    ("header", "expected_product", "expected_unit_code", "expected_source_unit"),
    [
        ("station_name;station_no;dateTime;value[m³/s]", "discharge", "m3/s", "m³/s"),
        ("station_name;station_no;dateTime;value[l/s]", "discharge", "l/s", "l/s"),
        ("station_name;station_no;dateTime;value[cm]", "stage", "cm", "cm"),
        ("station_name;station_no;dateTime;value[mm]", "stage", "mm", "mm"),
        ("station_name;station_no;dateTime;value[m]", "stage", "m", "m"),
    ],
)
def test_parse_hydro_csv_header_accepts_all_five_official_headers(
    header: str,
    expected_product: str,
    expected_unit_code: str,
    expected_source_unit: str,
) -> None:
    parsed = parse_hydro_csv_header(
        header,
        expected_product_id=expected_product,
        expected_unit_code=expected_unit_code,
    )
    assert parsed.product_id == expected_product
    assert parsed.unit_code == expected_unit_code
    assert parsed.source_unit == expected_source_unit


def test_parse_hydro_csv_header_rejects_mismatch_extra_columns_and_unknown_units() -> None:
    # Filename vs header unit mismatch
    with pytest.raises(UnsupportedSourceStructureError):
        parse_hydro_csv_header(
            "station_name;station_no;dateTime;value[m³/s]",
            expected_product_id="discharge",
            expected_unit_code="l/s",
        )
    # Wrong product
    with pytest.raises(UnsupportedSourceStructureError):
        parse_hydro_csv_header(
            "station_name;station_no;dateTime;value[cm]",
            expected_product_id="discharge",
            expected_unit_code="m3/s",
        )
    # Extra 5th column (e.g. unexpected quality flag)
    with pytest.raises(UnsupportedSourceStructureError):
        parse_hydro_csv_header("station_name;station_no;dateTime;value[cm];status")
    # Unrecognized unit
    with pytest.raises(UnsupportedSourceStructureError):
        parse_hydro_csv_header("station_name;station_no;dateTime;value[ft]")
    # Wrong column count on data row
    with pytest.raises(UnsupportedSourceStructureError):
        validate_hydro_csv_row_columns(["Ahr", "2718193000100", "2020-01-01T00:00:00+01:00"])
    with pytest.raises(UnsupportedSourceStructureError):
        validate_hydro_csv_row_columns(["Ahr", "2718193000100", "2020-01-01T00:00:00+01:00", "1.2", "Q"])


def test_parse_hydro_csv_timestamp_accepts_fixed_cet_and_naive_and_rejects_other_offsets() -> None:
    # Fixed +01:00 (winter and summer)
    ts_w = parse_hydro_csv_timestamp("2020-01-01T00:00:00+01:00")
    assert ts_w.time_zone == "+01:00"
    assert ts_w.time_zone_known is True
    assert ts_w.naive_local == datetime(2020, 1, 1, 0, 0, 0)

    ts_s = parse_hydro_csv_timestamp("2020-07-15T14:35:00+01:00")
    assert ts_s.time_zone == "+01:00"
    assert ts_s.time_zone_known is True
    assert ts_s.naive_local == datetime(2020, 7, 15, 14, 35, 0)

    # Space-separated naive legacy timestamp (Gravenhorst-Ostfeld 1900-1910)
    ts_naive = parse_hydro_csv_timestamp("1902-01-21 00:15:00")
    assert ts_naive.time_zone == "unknown"
    assert ts_naive.time_zone_known is False
    assert ts_naive.naive_local == datetime(1902, 1, 21, 0, 15, 0)

    # Non-+01:00 explicit offsets and malformed timestamps fail closed
    for bad in (
        "2020-07-15T14:35:00+02:00",
        "2020-07-15T14:35:00Z",
        "2020-07-15T14:35:00-05:00",
        "2020-07-15T14:35:00",
        "2020-07-15",
        "not-a-timestamp",
    ):
        with pytest.raises(UnsupportedSourceStructureError):
            parse_hydro_csv_timestamp(bad)


def test_parse_hydro_csv_value_handles_na_negatives_and_rejects_commas_or_non_finite() -> None:
    assert parse_hydro_csv_value("NA") is None
    assert parse_hydro_csv_value("0") == 0.0
    assert parse_hydro_csv_value("-5.9") == pytest.approx(-5.9)
    assert parse_hydro_csv_value("1068.838") == pytest.approx(1068.838)

    for bad in ("", "1,23", "1_000", "NaN", "inf", "-inf", "#NV", "abc", "9" * 5000):
        with pytest.raises(UnsupportedSourceStructureError):
            parse_hydro_csv_value(bad)


def test_series_parsers_reject_non_ascii_digits() -> None:
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.de_nrw.series import parse_hydro_csv_filename

    with pytest.raises(FatalContractError):
        parse_hydro_csv_filename("2718193000100_Ahr_٢٠٢٠-2025_Abfluss_m3s.csv")
    with pytest.raises(UnsupportedSourceStructureError):
        parse_hydro_csv_timestamp("٢٠٢٠-01-01T00:00:00+01:00")
    with pytest.raises(UnsupportedSourceStructureError):
        parse_hydro_csv_timestamp("١٩٠٢-01-21 00:15:00")


def test_packaged_de_nrw_catalogue_exposes_step3_timezone_and_vertical_filters() -> None:
    import rivretrieve as rr

    tz_sel = rr.find(provider="de_nrw", time_zone="+01:00")
    assert len(tz_sel.series) == 488
    assert len(rr.find(provider="de_nrw", station="3448310000300", time_zone="+01:00").series) == 0
    grav_series = rr.series(rr.find(provider="de_nrw", station="3448310000300"))
    assert grav_series["time_zone"].to_list() == [None]

    stage_sel = rr.find(provider="de_nrw", vertical_reference="gauge_zero")
    assert len(stage_sel.series) == 243

    # Variable-cadence streams must NOT falsely match fixed-frequency or instantaneous filters
    assert len(rr.find(provider="de_nrw", frequency="PT15M").series) == 0
    assert len(rr.find(provider="de_nrw", statistic="instantaneous").series) == 0

    # Check source_unit spellings in packaged physical_facts
    from importlib.resources import files

    pf = pl.read_parquet(files("rivretrieve._internal.providers.de_nrw.catalogue").joinpath("physical_facts.parquet"))
    assert pf.height == 6
    assert set(pf["source_unit"].to_list()) == {"m³/s", "l/s", "cm", "mm", "m"}
    assert set(pf["normalized_unit"].to_list()) == {"m3/s", "l/s", "cm", "mm", "m"}
    assert set(pf["time_zone"].to_list()) == {"+01:00", "unknown"}
