"""Unit tests for Germany (Berlin) Wasserportal Berlin (``de_berlin``) Step 3 series identity, physical meaning, and annotations."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.de_berlin.annotations import (
    DE_BERLIN_GETTING_DATA_PDF_URL,
    DE_BERLIN_OBSERVATION_SCHEMA,
    build_observation_annotations,
)
from rivretrieve._internal.providers.de_berlin.series import (
    PRODUCT_SPECS,
    SERIES_MEANING_EVIDENCE,
    decode_wasserportal_bytes,
    deduplicate_calendar_rows,
    is_ew_fifteen_minute_cadence,
    is_missing_stage_value,
    is_missing_standard_value,
    physical_facts,
    product_identity,
    resolve_source_series,
)
from rivretrieve._internal.source_annotations import AnnotationScope
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission


def test_all_15_products_physical_facts_and_admission() -> None:
    """Every product has verified units, stage vertical reference/datum, 15-min mean statistic, and valid admission."""
    assert len(PRODUCT_SPECS) == 15

    for spec in PRODUCT_SPECS:
        facts = physical_facts(spec.product_id)
        admitted = admission(facts)
        assert admitted.status == "supported", f"{spec.product_id} rejected: {admitted}"
        assert admitted.factor == pytest.approx(1.0)
        assert admitted.offset == pytest.approx(0.0)
        assert SERIES_MEANING_EVIDENCE in facts.source_unit.evidence

        # Temporal facts remain honestly SOURCE_SILENT; label_time remains None
        assert facts.time_zone.state == EvidenceState.SOURCE_SILENT
        assert facts.temporal_support.state == EvidenceState.SOURCE_SILENT
        assert facts.day_definition.state == EvidenceState.SOURCE_SILENT
        assert facts.timestamp_anchor.state == EvidenceState.SOURCE_SILENT
        assert facts.label_time is None

        if spec.quantity == "stage":
            assert facts.source_unit.value == "m+NHN"
            assert facts.normalized_unit == "m"
            assert facts.vertical_reference.state == EvidenceState.KNOWN
            assert facts.vertical_reference.value == "above_sea_level"
            assert facts.vertical_datum.state == EvidenceState.KNOWN
            assert facts.vertical_datum.value == "NHN"
        elif spec.quantity == "discharge":
            assert facts.source_unit.value == "m³/s"
            assert facts.normalized_unit == "m3/s"
            assert facts.vertical_reference.state == EvidenceState.NOT_ESTABLISHED
            assert facts.vertical_datum.state == EvidenceState.NOT_ESTABLISHED
        else:
            assert spec.quantity == "temperature"
            assert facts.source_unit.value == "°C"
            assert facts.normalized_unit == "degC"
            assert facts.vertical_reference.state == EvidenceState.NOT_ESTABLISHED
            assert facts.vertical_datum.state == EvidenceState.NOT_ESTABLISHED

        # 15-min ew statistic is KNOWN("mean") backed by CKAN + WaterML ConstPrec
        if spec.frequency == "PT15M":
            assert facts.statistic.state == EvidenceState.KNOWN
            assert facts.statistic.value == "mean"
            assert facts.clipping_axis == ClippingAxis.SOURCE_TIMESTAMP
        elif spec.frequency == "P1D":
            assert facts.clipping_axis == ClippingAxis.CALENDAR_DATE
        else:
            assert spec.frequency == "P1M"
            assert facts.clipping_axis == ClippingAxis.CALENDAR_MONTH


def test_observation_annotation_schema_and_builder() -> None:
    """DE_BERLIN_OBSERVATION_SCHEMA preserves Zeitpunkt Minimum/Maximum as nullable String."""
    import polars as pl

    assert DE_BERLIN_OBSERVATION_SCHEMA.schema_id == "de_berlin.observation"
    assert DE_BERLIN_OBSERVATION_SCHEMA.provider_id == "de_berlin"
    assert DE_BERLIN_OBSERVATION_SCHEMA.scope == AnnotationScope.OBSERVATION
    assert len(DE_BERLIN_OBSERVATION_SCHEMA.fields) == 1
    field = DE_BERLIN_OBSERVATION_SCHEMA.fields[0]
    assert field.name == "occurrence_timestamp"
    assert field.dtype == "String"
    assert field.reference_url == DE_BERLIN_GETTING_DATA_PDF_URL

    rows = pl.DataFrame(
        {
            "provider_id": ["de_berlin", "de_berlin", "de_berlin"],
            "station_id": ["5870400", "5870400", "5870400"],
            "product_id": ["water_temperature_daily_min"] * 3,
            "series_id": ["s1", "s1", "s1"],
            "facts_id": ["f1", "f1", "f1"],
            "time": [datetime(2025, 1, 1), datetime(2025, 1, 2), datetime(2025, 1, 3)],
            "time_zone": ["unknown", "unknown", "unknown"],
            "value": [3.71, 3.78, 3.80],
        }
    )
    table = build_observation_annotations(rows, ["01.01.2025 09:15", None, "03.01.2025 14:30"])
    assert table.schema == DE_BERLIN_OBSERVATION_SCHEMA
    assert table.rows["occurrence_timestamp"].to_list() == ["01.01.2025 09:15", None, "03.01.2025 14:30"]


def test_missing_value_sentinels_and_negative_discharge() -> None:
    """Stage masks -777 and round(PNP - 7.77, 2); discharge/temperature mask only -777 and keep reverse flow."""
    # Land Berlin 5870400 (PNP=28.85 -> 21.08), WSV 582720 (PNP=28.00 -> 20.23), Land MV 5811000 (PNP=60.00 -> 52.23)
    assert is_missing_stage_value(21.08, pegelnullpunkt_m=28.85) is True
    assert is_missing_stage_value(20.23, pegelnullpunkt_m=28.00) is True
    assert is_missing_stage_value(52.23, pegelnullpunkt_m=60.00) is True
    assert is_missing_stage_value(-777.0, pegelnullpunkt_m=28.85) is True
    assert is_missing_stage_value(29.34, pegelnullpunkt_m=28.85) is False
    assert is_missing_stage_value(21.09, pegelnullpunkt_m=28.85) is False

    # Discharge/temperature: -777 masked, genuine negative canal flow preserved
    assert is_missing_standard_value(-777.0) is True
    assert is_missing_standard_value(-4.246) is False
    assert is_missing_standard_value(0.0) is False


def test_decode_wasserportal_bytes_iso_8859_15() -> None:
    """CSV/XML bytes encoded in ISO-8859-15 decode cleanly without UTF-8 mojibake."""
    raw = 'Datum;Tagesmittelwert;"Gewässer: Spree";"Durchfluss in m³/s";"Wasssertemperatur in °C"'.encode("iso-8859-15")
    decoded = decode_wasserportal_bytes(raw)
    assert "Gewässer: Spree" in decoded
    assert "m³/s" in decoded
    assert "°C" in decoded


def test_deduplicate_calendar_rows_lossless_and_fail_closed() -> None:
    """Identical summer DST duplicate rows collapse cleanly; conflicting values raise UnsupportedSourceStructureError."""
    deduped = deduplicate_calendar_rows(
        [
            (date(2025, 3, 30), 29.35, None),
            (date(2025, 3, 31), 29.35, None),
            (date(2025, 3, 31), 29.35, None),
            (date(2025, 4, 1), 29.33, "01.04.2025 11:00"),
            (date(2025, 4, 1), 29.33, "01.04.2025 12:00"),
        ]
    )
    assert [(d, v) for d, v, _ in deduped] == [
        (date(2025, 3, 30), 29.35),
        (date(2025, 3, 31), 29.35),
        (date(2025, 4, 1), 29.33),
    ]
    # Keeps first occurrence timestamp when value matches
    assert deduped[2][2] == "01.04.2025 11:00"

    # Conflicting numeric values for same calendar date must fail closed
    with pytest.raises(UnsupportedSourceStructureError, match="conflicting"):
        deduplicate_calendar_rows(
            [
                (date(2025, 3, 31), 29.35, None),
                (date(2025, 3, 31), 29.40, None),
            ]
        )


def test_is_ew_fifteen_minute_cadence_detects_daily_wdf_ew() -> None:
    """Genuine 15-min (900s) series pass; daily-only, hourly, and 5-min cadences are rejected."""
    fifteen_min = [
        datetime(2026, 12, 1, 0, 0),
        datetime(2026, 12, 1, 0, 15),
        datetime(2026, 12, 1, 0, 30),
    ]
    assert is_ew_fifteen_minute_cadence(fifteen_min) is True

    # Sparse 15-min series with a 30-min gap still has quarter-hour slots
    assert is_ew_fifteen_minute_cadence([datetime(2026, 12, 1, 0, 0), datetime(2026, 12, 1, 0, 30)]) is True

    # WSV 582720 wdf ew daily-only timestamps
    daily_only = [
        datetime(2025, 10, 25, 0, 0),
        datetime(2025, 10, 26, 0, 0),
        datetime(2025, 10, 27, 0, 0),
    ]
    assert is_ew_fifteen_minute_cadence(daily_only) is False

    # Hourly and 5-min cadences are not 15-minute
    hourly = [
        datetime(2026, 12, 1, 0, 0),
        datetime(2026, 12, 1, 1, 0),
        datetime(2026, 12, 1, 2, 0),
    ]
    assert is_ew_fifteen_minute_cadence(hourly) is False
    assert is_ew_fifteen_minute_cadence([datetime(2026, 12, 1, 0, 0), datetime(2026, 12, 1, 0, 5)]) is False

    # Single-point midnight 00:00 cannot distinguish daily-only from 15-min -> fail closed; non-hour quarter-hour passes
    assert is_ew_fifteen_minute_cadence([datetime(2026, 12, 1, 0, 0)]) is False
    assert is_ew_fifteen_minute_cadence([datetime(2026, 12, 1, 12, 15)]) is True


def test_resolve_source_series_reuses_known_catalogue_series() -> None:
    """resolve_source_series matches all 918 packaged catalogue series_ids/facts_ids and reuses known_series."""
    from pathlib import Path

    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.catalogues.source_series import catalogue_series

    cat_dir = Path(__file__).resolve().parents[1] / "src/rivretrieve/_internal/providers/de_berlin/catalogue"
    artifact = load_packaged_catalogue_artifact(cat_dir, on_issue="raise")
    all_series, _ = catalogue_series(artifact)
    assert len(all_series) == 918

    for expected_cat in all_series:
        fresh = resolve_source_series(expected_cat.station_id, str(expected_cat.product_id))
        assert fresh.series_id == expected_cat.series_id
        assert fresh.identity == product_identity(str(expected_cat.product_id))
        assert fresh.facts == (physical_facts(str(expected_cat.product_id)),)
        assert fresh.facts[0].facts_id == expected_cat.facts[0].facts_id

    expected_one = next(s for s in all_series if s.station_id == "5870400" and s.product_id == "stage_daily_mean")
    # Verify reuse_known_series actually prefers a higher-ranked response-origin identity on the same series_id
    upgraded_known = expected_one.model_copy(
        update={"identity": expected_one.identity.model_copy(update={"origin": "response"})}
    )
    reused = resolve_source_series("5870400", "stage_daily_mean", known_series=(upgraded_known,))
    assert reused.series_id == expected_one.series_id
    assert reused.identity.origin == "response"
