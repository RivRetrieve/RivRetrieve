"""Offline unit and contract tests for Italy (Lombardy) ARPA Lombardia (``it_lombardia``) series semantics."""

from __future__ import annotations

import pytest

from rivretrieve._internal.conversion import admission
from rivretrieve._internal.providers.it_lombardia.series import (
    PRODUCT_IDS,
    PROVIDER_ID,
    SOCRATA_NAMESPACE,
    product_facts,
    product_identity,
    source_descriptions,
    source_series,
)
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, reuse_known_series


def test_four_products_separate_validated_and_live_with_honest_physical_facts() -> None:
    assert PROVIDER_ID == "it_lombardia"
    assert PRODUCT_IDS == (
        "stage_validated",
        "stage_live",
        "discharge_validated",
        "discharge_live",
    )

    stage_val = product_facts("stage_validated")
    stage_live = product_facts("stage_live")
    q_val = product_facts("discharge_validated")
    q_live = product_facts("discharge_live")

    # Stage physical facts: cm -> m, gauge_zero reference, silent vertical datum
    for facts in (stage_val, stage_live):
        assert facts.quantity.state is EvidenceState.KNOWN
        assert facts.quantity.value == "stage"
        assert facts.source_unit.value == "cm"
        assert facts.normalized_unit == "cm"
        assert facts.vertical_reference.state is EvidenceState.KNOWN
        assert facts.vertical_reference.value == "gauge_zero"
        assert facts.vertical_datum.state is EvidenceState.SOURCE_SILENT
        assert facts.vertical_datum.value is None
        adm = admission(facts)
        assert adm.status == "supported"
        assert adm.target_unit == "m"
        assert adm.factor == pytest.approx(0.01)

    # Discharge physical facts: m3/s, vertical reference/datum not applicable
    for facts in (q_val, q_live):
        assert facts.quantity.state is EvidenceState.KNOWN
        assert facts.quantity.value == "discharge"
        assert facts.source_unit.value == "m3/s"
        assert facts.normalized_unit == "m3/s"
        assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
        assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
        adm = admission(facts)
        assert adm.status == "supported"
        assert adm.target_unit == "m3/s"
        assert adm.factor == pytest.approx(1.0)

    # Statistic: KNOWN("mean") on live (idoperatore=1), SOURCE_SILENT on validated archives
    assert stage_live.statistic.state is EvidenceState.KNOWN
    assert stage_live.statistic.value == "mean"
    assert q_live.statistic.state is EvidenceState.KNOWN
    assert q_live.statistic.value == "mean"
    assert stage_val.statistic.state is EvidenceState.SOURCE_SILENT
    assert stage_val.statistic.value is None
    assert q_val.statistic.state is EvidenceState.SOURCE_SILENT
    assert q_val.statistic.value is None

    # Shared temporal semantics & mixed-cadence frequency=NOT_ESTABLISHED
    for facts in (stage_val, stage_live, q_val, q_live):
        assert facts.frequency.state is EvidenceState.NOT_ESTABLISHED
        assert facts.frequency.value is None
        assert facts.temporal_support.state is EvidenceState.KNOWN
        assert facts.temporal_support.value == "interval"
        assert facts.timestamp_anchor.state is EvidenceState.KNOWN
        assert facts.timestamp_anchor.value == "end"
        assert facts.time_zone.state is EvidenceState.KNOWN
        assert facts.time_zone.value == "+01:00"
        assert facts.day_definition.state is EvidenceState.NOT_ESTABLISHED
        assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
        assert facts.label_time is None


def test_source_series_identities_variants_and_reuse_known_series() -> None:
    descs = source_descriptions()
    assert len(descs.descriptions) >= 4

    seen_ids: set[str] = set()
    for pid in PRODUCT_IDS:
        ident = product_identity(pid)
        assert ident.namespace == SOCRATA_NAMESPACE
        assert ident.origin == "mapping"
        assert ident.published_id == pid

        series = source_series("871", pid)
        assert series.provider_id == "it_lombardia"
        assert series.station_id == "871"
        assert series.product_id == pid
        assert series.variant == pid
        assert series.series_id not in seen_ids
        seen_ids.add(series.series_id)

        reused = reuse_known_series(series, (series,))
        assert reused.series_id == series.series_id
        assert reused.facts[0].facts_id == series.facts[0].facts_id


def test_annotation_schemas_carry_verified_fields_and_official_urls() -> None:
    from rivretrieve._internal.providers.it_lombardia.series import (
        LIVE_OBSERVATION_SCHEMA,
        VALIDATED_OBSERVATION_SCHEMA,
    )
    from rivretrieve._internal.source_annotations import AnnotationScope

    assert VALIDATED_OBSERVATION_SCHEMA.schema_id == "it_lombardia.validated_observation"
    assert VALIDATED_OBSERVATION_SCHEMA.provider_id == "it_lombardia"
    assert VALIDATED_OBSERVATION_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert [f.name for f in VALIDATED_OBSERVATION_SCHEMA.fields] == ["stato"]
    assert VALIDATED_OBSERVATION_SCHEMA.fields[0].dtype == "String"
    assert VALIDATED_OBSERVATION_SCHEMA.fields[0].reference_url.startswith("https://www.dati.lombardia.it/")

    assert LIVE_OBSERVATION_SCHEMA.schema_id == "it_lombardia.live_observation"
    assert LIVE_OBSERVATION_SCHEMA.provider_id == "it_lombardia"
    assert LIVE_OBSERVATION_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert [f.name for f in LIVE_OBSERVATION_SCHEMA.fields] == ["stato", "idoperatore"]
    for field in LIVE_OBSERVATION_SCHEMA.fields:
        assert field.dtype == "String"
        assert field.reference_url == "https://www.dati.lombardia.it/d/647i-nhxk"


def test_parse_validated_stage_and_discharge_masks_zero_placeholders_and_keeps_dry_bed_and_negatives() -> None:
    from datetime import datetime

    from rivretrieve._internal.providers.it_lombardia.series import (
        VALIDATED_OBSERVATION_SCHEMA,
        VALIDATED_UNMEASURED_STATUS_CODES,
        parse_socrata_rows,
    )

    assert (
        frozenset({"141", "151", "152", "153", "155", "160", "161", "201", "202", "254", "255"})
        == VALIDATED_UNMEASURED_STATUS_CODES
    )

    # Stage validated: DST spring-forward + dry bed stato=7 + negative stage + unmeasured placeholders + omitted valore
    stage_rows = [
        {"idsensore": "8394", "data": "2024-03-31T02:00:00.000", "valore": "-862", "stato": "1"},
        {"idsensore": "8394", "data": "2024-03-31T02:10:00.000", "valore": "0", "stato": "7"},
        {"idsensore": "8394", "data": "2024-03-31T02:20:00.000", "valore": "0", "stato": "201"},
        {"idsensore": "8394", "data": "2024-03-31T02:30:00.000", "valore": "0", "stato": "160"},
        {"idsensore": "8394", "data": "2024-03-31T02:40:00.000", "stato": "151"},  # Socrata omits NULL valore
        {"idsensore": "8394", "data": "2024-03-31T02:50:00.000", "valore": "44", "stato": "60"},
        {"idsensore": "8394", "data": "2024-03-31T03:00:00.000", "valore": "-57", "stato": "149"},
    ]
    parsed_stage = parse_socrata_rows(
        stage_rows,
        station_id="916",
        product_id="stage_validated",
        expected_sensor_id="8394",
    )
    assert parsed_stage.rows.height == 4
    assert parsed_stage.rows["value"].to_list() == [-862.0, 0.0, 44.0, -57.0]
    assert parsed_stage.rows["time"].to_list() == [
        datetime(2024, 3, 31, 2, 0),
        datetime(2024, 3, 31, 2, 10),
        datetime(2024, 3, 31, 2, 50),
        datetime(2024, 3, 31, 3, 0),
    ]
    assert parsed_stage.rows["time_zone"].to_list() == ["+01:00"] * 4
    assert parsed_stage.rows["source_unit"].to_list() == ["cm"] * 4

    ann = parsed_stage.annotations.observation_tables[VALIDATED_OBSERVATION_SCHEMA.schema_id].rows
    assert ann.height == 7
    assert ann["measured"].to_list() == [True, True, False, False, False, True, True]
    assert ann["stato"].to_list() == ["1", "7", "201", "160", "151", "60", "149"]

    # Discharge validated: mask stato=160/202/152/155/255/141/153/161/254 fake zeroes, preserve rare negative -1.188
    q_rows = [
        {"idsensore": "10805", "data": "2015-08-01T00:10:00.000", "valore": "-1.188", "stato": "1"},
        {"idsensore": "10805", "data": "2015-08-01T00:20:00.000", "valore": "0.0", "stato": "160"},
        {"idsensore": "10805", "data": "2015-08-01T00:30:00.000", "valore": "0.0", "stato": "202"},
        {"idsensore": "10805", "data": "2015-08-01T00:40:00.000", "valore": "12.5", "stato": "70"},
    ]
    parsed_q = parse_socrata_rows(
        q_rows,
        station_id="871",
        product_id="discharge_validated",
        expected_sensor_id="10805",
    )
    assert parsed_q.rows["value"].to_list() == [-1.188, 12.5]
    assert parsed_q.rows["source_unit"].to_list() == ["m3/s", "m3/s"]
    q_ann = parsed_q.annotations.observation_tables[VALIDATED_OBSERVATION_SCHEMA.schema_id].rows
    assert q_ann["measured"].to_list() == [True, False, False, True]
    assert q_ann["stato"].to_list() == ["1", "160", "202", "70"]


def test_parse_live_stage_and_discharge_protects_valid_negative_999_stage_and_enforces_idoperatore() -> None:
    from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
    from rivretrieve._internal.providers.it_lombardia.series import (
        LIVE_OBSERVATION_SCHEMA,
        parse_socrata_rows,
    )

    # Stage live: -999 under VA MUST stay measured (real Po stage reaches -1620 cm); NA/-9999/null become unmeasured
    live_stage_rows = [
        {"idsensore": "8158", "data": "2026-10-25T02:00:00.000", "valore": "-999", "idoperatore": "1", "stato": "VA"},
        {"idsensore": "8158", "data": "2026-10-25T02:10:00.000", "valore": "-1620", "idoperatore": "1", "stato": "VA"},
        {"idsensore": "8158", "data": "2026-10-25T02:20:00.000", "valore": "-999", "idoperatore": "1", "stato": "NA"},
        {"idsensore": "8158", "data": "2026-10-25T02:30:00.000", "valore": "-9999", "idoperatore": "1", "stato": "VA"},
        {"idsensore": "8158", "data": "2026-10-25T02:40:00.000", "valore": None, "idoperatore": "1", "stato": "ND"},
        {"idsensore": "8158", "data": "2026-10-25T02:50:00.000", "valore": "12", "idoperatore": "1", "stato": "NI"},
    ]
    parsed_s = parse_socrata_rows(
        live_stage_rows,
        station_id="887",
        product_id="stage_live",
        expected_sensor_id="8158",
    )
    assert parsed_s.rows["value"].to_list() == [-999.0, -1620.0, 12.0]
    s_ann = parsed_s.annotations.observation_tables[LIVE_OBSERVATION_SCHEMA.schema_id].rows
    assert s_ann["measured"].to_list() == [True, True, False, False, False, True]
    assert s_ann["stato"].to_list() == ["VA", "VA", "NA", "VA", "ND", "NI"]
    assert s_ann["idoperatore"].to_list() == ["1"] * 6

    # Discharge live: preserve rare small negative -0.105 under VA; mask NA and -999/-9999 sentinels
    live_q_rows = [
        {
            "idsensore": "10805",
            "data": "2026-10-25T02:00:00.000",
            "valore": "-0.105",
            "idoperatore": "1",
            "stato": "VA",
        },
        {"idsensore": "10805", "data": "2026-10-25T02:10:00.000", "valore": "-999", "idoperatore": "1", "stato": "NA"},
        {"idsensore": "10805", "data": "2026-10-25T02:20:00.000", "valore": "-999", "idoperatore": "1", "stato": "VA"},
        {
            "idsensore": "10805",
            "data": "2026-10-25T02:30:00.000",
            "valore": "70.389",
            "idoperatore": "1",
            "stato": "VV",
        },
    ]
    parsed_q = parse_socrata_rows(
        live_q_rows,
        station_id="871",
        product_id="discharge_live",
        expected_sensor_id="10805",
    )
    assert parsed_q.rows["value"].to_list() == [-0.105, 70.389]
    q_ann = parsed_q.annotations.observation_tables[LIVE_OBSERVATION_SCHEMA.schema_id].rows
    assert q_ann["measured"].to_list() == [True, False, False, True]

    # Non-mean idoperatore != "1" fails closed with UnsupportedSourceStructureError
    with pytest.raises(UnsupportedSourceStructureError, match="idoperatore"):
        parse_socrata_rows(
            [
                {
                    "idsensore": "10805",
                    "data": "2026-10-25T02:00:00.000",
                    "valore": "70.3",
                    "idoperatore": "3",
                    "stato": "VA",
                }
            ],
            station_id="871",
            product_id="discharge_live",
            expected_sensor_id="10805",
        )


@pytest.mark.parametrize(
    "bad_row",
    [
        {"data": "2024-03-31T02:00:00.000", "valore": "10", "stato": "1"},  # missing idsensore
        {"idsensore": "8394", "valore": "10", "stato": "1"},  # missing data
        {"idsensore": "9999", "data": "2024-03-31T02:00:00.000", "valore": "10", "stato": "1"},  # wrong sensor
        {"idsensore": "8394", "data": "not-a-timestamp", "valore": "10", "stato": "1"},  # bad timestamp
        {"idsensore": "8394", "data": "2024-03-31T02:00:00Z", "valore": "10", "stato": "1"},  # unexpected tz offset
        {"idsensore": "8394", "data": "2024-03-31T02:00:00.000", "valore": "NaN", "stato": "1"},  # non-finite
        {"idsensore": "8394", "data": "2024-03-31T02:00:00.000", "valore": "abc", "stato": "1"},  # non-numeric
    ],
)
def test_parse_socrata_rows_fails_closed_on_malformed_structure(bad_row: dict[str, object]) -> None:
    from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
    from rivretrieve._internal.providers.it_lombardia.series import parse_socrata_rows

    with pytest.raises(UnsupportedSourceStructureError):
        parse_socrata_rows(
            [bad_row],
            station_id="916",
            product_id="stage_validated",
            expected_sensor_id="8394",
        )


def test_parse_socrata_rows_sorts_chronologically_handles_empty_and_integrates_with_conversion() -> None:
    from datetime import datetime

    from rivretrieve._internal.conversion import convert_with_annotations
    from rivretrieve._internal.engine import (
        ProductConfig,
        ProviderConfig,
        RequestedWindow,
        SourceCoordinates,
        Unit,
        UnknownTemporalSupport,
        WindowEndpoint,
        ZoneValue,
    )
    from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
    from rivretrieve._internal.providers.it_lombardia.series import (
        FIXED_CET_TIME_ZONE,
        VALIDATED_OBSERVATION_SCHEMA,
        parse_socrata_rows,
    )

    empty = parse_socrata_rows([], station_id="916", product_id="stage_validated")
    assert empty.rows.is_empty()
    assert empty.annotations.is_empty

    # Out-of-order input (including unmeasured slot in the middle) must sort in lockstep
    unsorted = [
        {"idsensore": "8394", "data": "2024-10-27T02:20:00.000", "valore": "150", "stato": "1"},
        {"idsensore": "8394", "data": "2024-10-27T02:00:00.000", "valore": "-200", "stato": "2"},
        {"idsensore": "8394", "data": "2024-10-27T02:10:00.000", "valore": "0", "stato": "201"},
    ]
    parsed = parse_socrata_rows(
        unsorted,
        station_id="916",
        product_id="stage_validated",
        expected_sensor_id="8394",
    )
    assert parsed.rows["time"].to_list() == [
        datetime(2024, 10, 27, 2, 0),
        datetime(2024, 10, 27, 2, 20),
    ]
    ann_table = parsed.annotations.observation_tables[VALIDATED_OBSERVATION_SCHEMA.schema_id]
    assert ann_table.rows["measured"].to_list() == [True, False, True]
    assert ann_table.measurement_indices == (0, None, 1)

    # End-to-end shared conversion cm -> m preserves unmeasured slots in annotations only
    config = ProviderConfig(
        zone=ZoneValue(FIXED_CET_TIME_ZONE),
        products={
            "stage_validated": ProductConfig(
                coordinates=SourceCoordinates("stage_validated"),
                unit=Unit("cm"),
                semantics=UnknownTemporalSupport(),
            )
        },
    )
    window = RequestedWindow(
        WindowEndpoint.from_datetime(datetime(2024, 10, 27, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2024, 10, 28, 0, 0)),
    )
    conv_result, conv_bundle = convert_with_annotations(
        parsed.rows,
        parsed.annotations,
        config,
        window,
        series=(parsed.series,),
    )
    assert conv_result.value["value"].to_list() == pytest.approx([-2.0, 1.5])
    assert conv_result.value["unit"].to_list() == ["m", "m"]
    assert conv_result.value["quantity"].to_list() == ["stage", "stage"]
    assert conv_result.value["time_zone"].to_list() == ["+01:00", "+01:00"]
    conv_ann_table = conv_bundle.observation_tables[VALIDATED_OBSERVATION_SCHEMA.schema_id]
    assert conv_ann_table.rows["measured"].to_list() == [True, False, True]
    assert conv_ann_table.rows["stato"].to_list() == ["2", "201", "1"]
    assert conv_ann_table.measurement_indices == (0, None, 1)

    # All-unmeasured outage batch emits 0 measured rows, preserves prior matching facts_id
    # via reuse_known_series, and retains unmeasured slots through conversion
    known_facts = parsed.series.facts[0].model_copy(update={"facts_id": "known-catalogue-facts-id"})
    known_series = parsed.series.model_copy(update={"facts": (known_facts,)})
    outage = parse_socrata_rows(
        [
            {"idsensore": "8394", "data": "2024-10-27T03:00:00.000", "valore": "0", "stato": "201"},
            {"idsensore": "8394", "data": "2024-10-27T03:10:00.000", "valore": "0", "stato": "160"},
        ],
        station_id="916",
        product_id="stage_validated",
        expected_sensor_id="8394",
        known_series=(known_series,),
    )
    assert outage.series.facts[0].facts_id == "known-catalogue-facts-id"
    assert outage.rows.is_empty()
    outage_conv, outage_bundle = convert_with_annotations(
        outage.rows,
        outage.annotations,
        config,
        window,
        series=(outage.series,),
    )
    assert outage_conv.value.is_empty()
    outage_ann = outage_bundle.observation_tables[VALIDATED_OBSERVATION_SCHEMA.schema_id]
    assert outage_ann.rows["facts_id"].to_list() == ["known-catalogue-facts-id", "known-catalogue-facts-id"]
    assert outage_ann.rows["measured"].to_list() == [False, False]
    assert outage_ann.rows["stato"].to_list() == ["201", "160"]
    assert outage_ann.measurement_indices == (None, None)

    # Missing idoperatore and undocumented live stato both fail closed
    for bad_live in (
        {"idsensore": "10805", "data": "2026-10-25T02:00:00.000", "valore": "10", "stato": "VA"},
        {"idsensore": "10805", "data": "2026-10-25T02:00:00.000", "valore": "10", "idoperatore": "1", "stato": "XX"},
    ):
        with pytest.raises(UnsupportedSourceStructureError):
            parse_socrata_rows(
                [bad_live],
                station_id="871",
                product_id="discharge_live",
                expected_sensor_id="10805",
            )
