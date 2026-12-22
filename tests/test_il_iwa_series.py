"""Unit tests for Israel Water Authority (``il_iwa``) series identities, physical facts, and annotation schemas."""

from __future__ import annotations

from datetime import datetime

import polars as pl
import pytest

from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    AnnotationScope,
    ObservationAnnotationTable,
)


def test_annotation_schemas_have_plain_dtypes_urls_verified_vocabularies_and_shared_hydrological_year() -> None:
    from rivretrieve._internal.providers.il_iwa.annotations import (
        HYDROLOGICAL_YEAR_FIELD,
        IL_IWA_HIDROGRAPH_SCHEMA,
        IL_IWA_LEVEL_DISCHARGE_SCHEMA,
        IL_IWA_MAXDISCHARGE_SCHEMA,
    )

    schemas = (
        IL_IWA_LEVEL_DISCHARGE_SCHEMA,
        IL_IWA_HIDROGRAPH_SCHEMA,
        IL_IWA_MAXDISCHARGE_SCHEMA,
    )
    assert [s.schema_id for s in schemas] == [
        "il_iwa.level_discharge",
        "il_iwa.hidrograph",
        "il_iwa.maxdischarge_yearlyvolume",
    ]
    for schema in schemas:
        assert schema.provider_id == "il_iwa"
        assert schema.scope is AnnotationScope.OBSERVATION
        by_name = {field.name: field for field in schema.fields}
        assert by_name["hydrological_year"] == HYDROLOGICAL_YEAR_FIELD
        for field in schema.fields:
            assert field.reference_url is not None
            assert field.reference_url.startswith("https://data.gov.il/")

    assert IL_IWA_LEVEL_DISCHARGE_SCHEMA.polars_schema() == {
        "daily_volume_m3": pl.Float64(),
        "hydrological_year": pl.String(),
    }
    assert IL_IWA_HIDROGRAPH_SCHEMA.polars_schema() == {
        "data_type": pl.String(),
        "flow_type": pl.String(),
        "record_type": pl.String(),
        "hydrological_year": pl.String(),
    }
    assert IL_IWA_MAXDISCHARGE_SCHEMA.polars_schema() == {
        "hydrological_year": pl.String(),
        "peak_date": pl.String(),
        "peak_time": pl.String(),
        "annual_volume_mcm": pl.Float64(),
        "notes": pl.String(),
    }

    hg_fields = {f.name: f for f in IL_IWA_HIDROGRAPH_SCHEMA.fields}
    assert "מדודים" in hg_fields["data_type"].description
    assert "משוחזרים" in hg_fields["data_type"].description
    for token in ("תקין", "גאות", "ביוב", "אחר", "תקין+אחר"):
        assert token in hg_fields["flow_type"].description
    for token in ("התחלת קטע", "נקודה פנימית", "סיום קטע"):
        assert token in hg_fields["record_type"].description


def test_annotation_bundle_resolves_shared_hydrological_year_across_all_three_schemas() -> None:
    from rivretrieve._internal.providers.il_iwa.annotations import (
        IL_IWA_HIDROGRAPH_SCHEMA,
        IL_IWA_LEVEL_DISCHARGE_SCHEMA,
        IL_IWA_MAXDISCHARGE_SCHEMA,
    )

    ld_tbl = ObservationAnnotationTable.from_slot_rows(
        schema=IL_IWA_LEVEL_DISCHARGE_SCHEMA,
        series_id="s-ld",
        facts_id="f-ld",
        station_id="2105",
        product_id="level_discharge_daily_discharge",
        times=[datetime(2024, 1, 15, 0, 0)],
        time_zone="unknown",
        measured=[True],
        measurement_indices=[0],
        columns={"daily_volume_m3": [12.96], "hydrological_year": ["2023/2024"]},
    )
    hg_tbl = ObservationAnnotationTable.from_slot_rows(
        schema=IL_IWA_HIDROGRAPH_SCHEMA,
        series_id="s-hg",
        facts_id="f-hg",
        station_id="2105",
        product_id="hidrograph_event_discharge",
        times=[datetime(2024, 1, 15, 12, 0)],
        time_zone="unknown",
        measured=[True],
        measurement_indices=[1],
        columns={
            "data_type": ["מדודים"],
            "flow_type": ["גאות"],
            "record_type": ["נקודה פנימית"],
            "hydrological_year": ["2023/2024"],
        },
    )
    mx_tbl = ObservationAnnotationTable.from_slot_rows(
        schema=IL_IWA_MAXDISCHARGE_SCHEMA,
        series_id="s-mx",
        facts_id="f-mx",
        station_id="2105",
        product_id="maxdischarge_annual_peak_discharge",
        times=[datetime(2023, 10, 1, 0, 0)],
        time_zone="unknown",
        measured=[True],
        measurement_indices=[2],
        columns={
            "hydrological_year": ["2023/2024"],
            "peak_date": ["31/01/2024"],
            "peak_time": ["07:15:00"],
            "annual_volume_mcm": [11.2],
            "notes": [None],
        },
    )
    bundle = AnnotationBundle(
        observation_tables={
            IL_IWA_LEVEL_DISCHARGE_SCHEMA.schema_id: ld_tbl,
            IL_IWA_HIDROGRAPH_SCHEMA.schema_id: hg_tbl,
            IL_IWA_MAXDISCHARGE_SCHEMA.schema_id: mx_tbl,
        }
    )
    projected = {
        series.name: series
        for series in bundle.project_observation_columns(
            row_count=3,
            selection=("hydrological_year", "daily_volume_m3", "flow_type", "peak_date"),
        )
    }
    assert projected["hydrological_year"].to_list() == ["2023/2024", "2023/2024", "2023/2024"]
    assert projected["daily_volume_m3"].to_list() == [pytest.approx(12.96), None, None]
    assert projected["flow_type"].to_list() == [None, "גאות", None]
    assert projected["peak_date"].to_list() == [None, None, "31/01/2024"]


def test_physical_facts_admission_and_explicit_source_silent_for_all_five_products() -> None:
    from rivretrieve._internal.providers.il_iwa.series import (
        PRODUCT_SPECS,
        SOURCE_NAMESPACE,
        SPECS_BY_PRODUCT_ID,
        UNIT_CODE_DEFINITIONS,
        physical_facts,
    )
    from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission

    assert len(PRODUCT_SPECS) == 5
    # LD[1] (1960-1980) alternate Hebrew spelling is exposed for Step 4/5 parsing
    ld1_def = UNIT_CODE_DEFINITIONS["מטר קוב/שניה"]
    assert ld1_def.provider_id == "il_iwa"
    assert ld1_def.namespace == SOURCE_NAMESPACE
    assert ld1_def.unit == "m3/s"

    expected = {
        "level_discharge_daily_discharge": (
            "discharge",
            "מ''ק/שניה",
            "m3/s",
            ("P1D", EvidenceState.KNOWN),
            ("mean", EvidenceState.KNOWN),
            (None, EvidenceState.SOURCE_SILENT),
            (None, EvidenceState.SOURCE_SILENT),
            ClippingAxis.CALENDAR_DATE,
        ),
        "hidrograph_event_discharge": (
            "discharge",
            "מ''ק/שנייה",
            "m3/s",
            (None, EvidenceState.SOURCE_SILENT),
            ("instantaneous", EvidenceState.KNOWN),
            ("instantaneous", EvidenceState.KNOWN),
            ("measurement_time", EvidenceState.KNOWN),
            ClippingAxis.SOURCE_TIMESTAMP,
        ),
        "hidrograph_event_stage": (
            "stage",
            "מ'",
            "m",
            (None, EvidenceState.SOURCE_SILENT),
            ("instantaneous", EvidenceState.KNOWN),
            ("instantaneous", EvidenceState.KNOWN),
            ("measurement_time", EvidenceState.KNOWN),
            ClippingAxis.SOURCE_TIMESTAMP,
        ),
        "maxdischarge_annual_peak_discharge": (
            "discharge",
            "מ''ק/שניה",
            "m3/s",
            ("P1Y", EvidenceState.KNOWN),
            ("max", EvidenceState.KNOWN),
            (None, EvidenceState.SOURCE_SILENT),
            ("start", EvidenceState.KNOWN),
            ClippingAxis.SOURCE_TIMESTAMP,
        ),
        "maxdischarge_annual_peak_stage": (
            "stage",
            "מ'",
            "m",
            ("P1Y", EvidenceState.KNOWN),
            (None, EvidenceState.SOURCE_SILENT),
            (None, EvidenceState.SOURCE_SILENT),
            ("start", EvidenceState.KNOWN),
            ClippingAxis.SOURCE_TIMESTAMP,
        ),
    }

    seen_facts_ids: set[str] = set()
    for pid, (qty, src_unit, norm_unit, freq, stat, supp, anchor, clip) in expected.items():
        spec = SPECS_BY_PRODUCT_ID[pid]
        facts = physical_facts(spec)
        # Cached and stable
        assert facts == physical_facts(spec)
        seen_facts_ids.add(facts.facts_id)

        assert facts.quantity.value == qty and facts.quantity.state is EvidenceState.KNOWN
        assert facts.source_unit.value == src_unit and facts.source_unit.state is EvidenceState.KNOWN
        assert facts.normalized_unit == norm_unit
        assert facts.source_unit_definition is not None
        assert facts.source_unit_definition.code == src_unit
        assert facts.source_unit_definition.unit == norm_unit
        assert facts.source_unit_definition.namespace == SOURCE_NAMESPACE

        assert (facts.frequency.value, facts.frequency.state) == freq
        assert (facts.statistic.value, facts.statistic.state) == stat
        assert (facts.temporal_support.value, facts.temporal_support.state) == supp
        assert (facts.timestamp_anchor.value, facts.timestamp_anchor.state) == anchor
        assert facts.clipping_axis is clip

        # Unstated facts must be explicitly SOURCE_SILENT (never NOT_ESTABLISHED)
        for silent_field in ("day_definition", "time_zone", "vertical_reference", "vertical_datum"):
            fact = getattr(facts, silent_field)
            assert fact.value is None
            assert fact.state is EvidenceState.SOURCE_SILENT

        decision = admission(facts)
        assert decision.status == "supported"
        assert decision.target_unit == norm_unit
        assert decision.factor == pytest.approx(1.0)
        assert decision.offset == pytest.approx(0.0)

    assert len(seen_facts_ids) == 5


def test_source_series_and_descriptions_match_series_id_and_reject_bad_ids() -> None:
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.il_iwa.series import (
        PRODUCT_SPECS,
        SOURCE_NAMESPACE,
        build_source_descriptions,
        source_series,
        validate_station_id,
    )

    assert validate_station_id("2105") == "2105"
    with pytest.raises(FatalContractError):
        validate_station_id("abc")
    with pytest.raises(FatalContractError):
        validate_station_id("0")
    with pytest.raises(FatalContractError):
        source_series("2105", "nonexistent_product")

    series = source_series("2105", "level_discharge_daily_discharge")
    assert series.provider_id == "il_iwa"
    assert series.station_id == "2105"
    assert series.variant is None
    assert series.identity.namespace == SOURCE_NAMESPACE
    assert series.facts[0].source_unit_definition is not None
    assert series.facts[0].source_unit_definition.namespace == series.identity.namespace

    pairs = tuple((sid, spec.product_id) for sid in ("2105", "30131") for spec in PRODUCT_SPECS)
    descriptions = build_source_descriptions(pairs)
    assert descriptions.provider_id == "il_iwa"
    assert len(descriptions.descriptions) == 5
    for desc in descriptions.descriptions:
        assert desc.variant is None
        assert desc.station_ids == ("2105", "30131")
        assert desc.identity.namespace == SOURCE_NAMESPACE
        # Verify stable_id matches materialize_series convention: stable_id(provider, station, *identity_key)
        assert desc.identity_key == (desc.identity.namespace, desc.identity.published_id)
        for sid in desc.station_ids:
            assert (
                source_series(sid, desc.product_id).series_id
                == source_series(sid, desc.product_id, origin="response").series_id
            )
