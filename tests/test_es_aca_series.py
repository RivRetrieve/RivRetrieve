"""Unit tests for Spain (Catalonia) ACA (``es_aca``) Step 3 series identity, physical facts, and annotations."""

from __future__ import annotations

from datetime import datetime

import pytest

from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.es_aca.annotations import (
    ES_ACA_QUALITY_CODES,
    ES_ACA_QUALITY_REFERENCE_URL,
    ES_ACA_QUALITY_SCHEMA,
)
from rivretrieve._internal.providers.es_aca.series import (
    CATALOGUE_SERIES_FACTS_EVIDENCE,
    CATALOGUE_SERIES_IDENTITY_EVIDENCE,
    CATALOGUE_VIEWS_EVIDENCE,
    DAILY_NAMESPACE,
    FIVE_MIN_NAMESPACE,
    PRODUCT_SPECS,
    catalogue_source_descriptions,
    parse_socrata_rows,
    physical_facts,
)
from rivretrieve._internal.source_annotations import AnnotationScope
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission, stable_id


def test_quality_annotation_schema_contract() -> None:
    assert ES_ACA_QUALITY_SCHEMA.schema_id == "es_aca.quality"
    assert ES_ACA_QUALITY_SCHEMA.provider_id == "es_aca"
    assert ES_ACA_QUALITY_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert len(ES_ACA_QUALITY_SCHEMA.fields) == 1
    field = ES_ACA_QUALITY_SCHEMA.fields[0]
    assert field.name == "nivell_qualitat"
    assert field.dtype == "String"
    assert field.reference_url == ES_ACA_QUALITY_REFERENCE_URL
    assert ES_ACA_QUALITY_REFERENCE_URL.startswith("https://analisi.transparenciacatalunya.cat/")
    for code in ("NQ_REV1", "NQ_CEDEX", "NQ_MAN", "NQ_REV0"):
        assert code in ES_ACA_QUALITY_CODES
        assert code in field.description


def test_physical_facts_and_product_projection_conservatism() -> None:
    assert tuple(spec.product_id for spec in PRODUCT_SPECS) == (
        "daily_discharge",
        "daily_stage",
        "5min_discharge",
        "5min_stage",
    )

    for spec in PRODUCT_SPECS:
        facts = physical_facts(spec.product_id)
        assert facts.facts_id == stable_id(facts.model_dump_json(exclude={"facts_id"}))
        assert facts.source_unit_definition is None
        assert facts.label_time is None
        assert facts.day_definition.state is EvidenceState.SOURCE_SILENT
        assert facts.timestamp_anchor.state is EvidenceState.SOURCE_SILENT
        assert facts.time_zone.state is EvidenceState.SOURCE_SILENT

        decision = admission(facts)
        assert decision.status == "supported"
        assert decision.target_unit == spec.target_unit
        assert decision.factor == 1.0
        assert decision.offset == 0.0

        projected = product_row("es_aca", spec.product_id, spec.native_id, facts)
        assert projected["observed_property"] == spec.observed_property
        assert projected["unit"] == spec.target_unit

        if spec.product_id.startswith("daily_"):
            assert facts.frequency.state is EvidenceState.KNOWN
            assert facts.frequency.value == "P1D"
            assert facts.statistic.state is EvidenceState.KNOWN
            assert facts.statistic.value == "mean"
            assert facts.temporal_support.state is EvidenceState.KNOWN
            assert facts.temporal_support.value == "calendar_day"
            assert facts.clipping_axis is ClippingAxis.CALENDAR_DATE
            assert projected["frequency"] == "P1D"
            assert projected["statistic"] == "mean"
            assert projected["period_type"] == "calendar_day"
            assert projected["period_anchor"] == "unknown"
        else:
            assert facts.frequency.state is EvidenceState.KNOWN
            assert facts.frequency.value == "PT5M"
            assert facts.statistic.state is EvidenceState.SOURCE_SILENT
            assert facts.temporal_support.state is EvidenceState.SOURCE_SILENT
            assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
            assert projected["frequency"] == "PT5M"
            assert projected["statistic"] == "unknown"
            assert projected["period_type"] == "unknown"
            assert projected["period_anchor"] == "unknown"

        if spec.observed_property == "stage":
            assert facts.vertical_reference.state is EvidenceState.SOURCE_SILENT
            assert facts.vertical_datum.state is EvidenceState.SOURCE_SILENT
        else:
            assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
            assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED

    descriptions = catalogue_source_descriptions()
    assert descriptions.provider_id == "es_aca"
    assert len(descriptions.descriptions) == 4
    assert len({d.identity_key for d in descriptions.descriptions}) == 4
    expected_ns = {
        "daily_discharge": DAILY_NAMESPACE,
        "daily_stage": DAILY_NAMESPACE,
        "5min_discharge": FIVE_MIN_NAMESPACE,
        "5min_stage": FIVE_MIN_NAMESPACE,
    }
    for desc in descriptions.descriptions:
        assert desc.station_id is None
        assert desc.station_ids == ()
        assert desc.variant is None
        assert desc.identity.origin == "response"
        assert desc.identity.published_id is None
        assert desc.identity.namespace == expected_ns[desc.product_id]
        assert CATALOGUE_VIEWS_EVIDENCE in desc.identity.evidence
        assert CATALOGUE_SERIES_FACTS_EVIDENCE in desc.facts[0].frequency.evidence
        assert CATALOGUE_SERIES_IDENTITY_EVIDENCE in desc.identity.evidence


def test_parse_socrata_rows_parallel_codi_variable_1_to_n_separation() -> None:
    raw = [
        {
            "dia": "2026-05-15T00:00:00.000",
            "codi_estacio": "EA125",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4143482",
            "descripcio_variable": "EA125_Pont Molins_Cabal riu Muga",
            "nivell_qualitat": "NQ_REV1",
            "valor": "1.250",
            "unitat_mesura": "m³/s",
        },
        {
            "dia": "2026-05-15T00:00:00.000",
            "codi_estacio": "EA125",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4647134",
            "descripcio_variable": "EA125_Pont Molins_Cabal llavi assut",
            "nivell_qualitat": "NQ_REV0",
            "valor": "0.100",
            "unitat_mesura": "m³/s",
        },
        {
            "dia": "2026-05-15T00:00:00.000",
            "codi_estacio": "EA125",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4647141",
            "descripcio_variable": "EA125_Pont Molins_Cabal desguas dret manteniment",
            "nivell_qualitat": None,
            "valor": "0.025",
            "unitat_mesura": "m³/s",
        },
    ]

    parsed = parse_socrata_rows(raw, station_id="EA125", product_id="daily_discharge")
    assert len(parsed.series) == 3
    by_var = {s.variant: s for s in parsed.series}
    assert set(by_var) == {"4143482", "4647134", "4647141"}
    assert by_var["4143482"].identity.published_id == "4143482"
    assert by_var["4143482"].identity.description == "EA125_Pont Molins_Cabal riu Muga"
    assert by_var["4143482"].identity.origin == "response"
    assert by_var["4143482"].identity.namespace == DAILY_NAMESPACE
    assert len({s.series_id for s in parsed.series}) == 3

    assert parsed.rows.height == 3
    assert parsed.rows["time"].to_list() == [datetime(2026, 5, 15, 0, 0)] * 3
    assert parsed.rows["time_zone"].to_list() == ["unknown"] * 3
    assert parsed.rows["source_unit"].to_list() == ["m³/s"] * 3
    assert parsed.rows["value"].to_list() == pytest.approx([1.250, 0.100, 0.025])

    q_table = parsed.annotations.observation_tables["es_aca.quality"]
    assert q_table.rows["nivell_qualitat"].to_list() == ["NQ_REV1", "NQ_REV0", None]


def test_parse_socrata_rows_5min_cross_view_continuity_and_reuse() -> None:
    mmzz_row = {
        "dia": "2009-12-31T00:00:00.000",
        "hora": "23:55",
        "codi_estacio": "EA089",
        "tipus_variable": "Cabal riu",
        "codi_variable": "4652806",
        "descripcio_variable": "EA089_Fogars Selva_Cabal riu Tordera_BDX",
        "nivell_qualitat": "NQ_REV1",
        "valor": "2.410",
        "unitat_mesura": "m³/s",
    }
    nineevs_row = {
        "dia": "2010-01-01T00:00:00.000",
        "hora": "00:00",
        "codi_estacio": "EA089",
        "tipus_variable": "Cabal riu",
        "codi_variable": "4652806",
        "descripcio_variable": "EA089_Fogars Selva_Cabal riu Tordera_BDX",
        "nivell_qualitat": "NQ_REV1",
        "valor": "2.390",
        "unitat_mesura": "m³/s",
    }
    p1 = parse_socrata_rows([mmzz_row], station_id="EA089", product_id="5min_discharge")
    p2 = parse_socrata_rows([nineevs_row], station_id="EA089", product_id="5min_discharge", known_series=p1.series)

    assert p1.series[0].identity.namespace == FIVE_MIN_NAMESPACE
    assert p1.series[0].series_id == p2.series[0].series_id
    assert p1.series[0].facts[0].facts_id == p2.series[0].facts[0].facts_id
    assert p1.rows["time"].to_list() == [datetime(2009, 12, 31, 23, 55)]
    assert p2.rows["time"].to_list() == [datetime(2010, 1, 1, 0, 0)]


def test_parse_socrata_rows_preserves_duplicates_conflicting_revisions_outliers_and_negatives_verbatim() -> None:
    raw_5min = [
        {
            "dia": "2018-10-28T00:00:00.000",
            "hora": "10:45",
            "codi_estacio": "EA026",
            "tipus_variable": "Nivell riu",
            "codi_variable": "4652809",
            "descripcio_variable": "EA026_Montseny_Nivell riu Tordera_BDX",
            "nivell_qualitat": "NQ_REV1",
            "valor": "0.181",
            "unitat_mesura": "m",
        },
        {
            "dia": "2018-10-28T00:00:00.000",
            "hora": "10:45",
            "codi_estacio": "EA026",
            "tipus_variable": "Nivell riu",
            "codi_variable": "4652809",
            "descripcio_variable": "EA026_Montseny_Nivell riu Tordera_BDX",
            "nivell_qualitat": "NQ_REV0",
            "valor": "1.810",
            "unitat_mesura": "m",
        },
        {
            "dia": "2018-10-28T00:00:00.000",
            "hora": "10:45",
            "codi_estacio": "EA026",
            "tipus_variable": "Nivell riu",
            "codi_variable": "4652809",
            "descripcio_variable": "EA026_Montseny_Nivell riu Tordera_BDX",
            "nivell_qualitat": "NQ_REV1",
            "valor": "0.181",
            "unitat_mesura": "m",
        },
    ]
    parsed_5min = parse_socrata_rows(raw_5min, station_id="EA026", product_id="5min_stage")
    assert parsed_5min.rows.height == 3
    assert parsed_5min.rows["value"].to_list() == pytest.approx([0.181, 1.810, 0.181])
    assert parsed_5min.annotations.observation_tables["es_aca.quality"].rows["nivell_qualitat"].to_list() == [
        "NQ_REV1",
        "NQ_REV0",
        "NQ_REV1",
    ]

    raw_outliers = [
        {
            "dia": "2012-06-01T00:00:00.000",
            "codi_estacio": "EA028_C4028",
            "tipus_variable": "Nivell riu",
            "codi_variable": "4168200",
            "descripcio_variable": "EA028_Nivell riu",
            "nivell_qualitat": "NQ_REV1",
            "valor": "-2.005",
            "unitat_mesura": "m",
        },
        {
            "dia": "2012-06-02T00:00:00.000",
            "codi_estacio": "EA028_C4028",
            "tipus_variable": "Nivell riu",
            "codi_variable": "4168200",
            "descripcio_variable": "EA028_Nivell riu",
            "nivell_qualitat": "NQ_MAN",
            "valor": "3040445",
            "unitat_mesura": "m",
        },
    ]
    parsed_outliers = parse_socrata_rows(raw_outliers, station_id="EA028_C4028", product_id="daily_stage")
    assert parsed_outliers.rows["value"].to_list() == pytest.approx([-2.005, 3040445.0])


def test_parse_socrata_rows_empty_and_fail_closed_defects() -> None:
    empty = parse_socrata_rows([], station_id="EA089", product_id="daily_discharge")
    assert empty.rows.height == 0
    assert empty.series == ()
    assert empty.annotations.observation_tables == {}

    valid_daily = {
        "dia": "2018-05-15T00:00:00.000",
        "codi_estacio": "EA089",
        "tipus_variable": "Cabal riu",
        "codi_variable": "4168001",
        "descripcio_variable": "EA089_Cabal riu",
        "nivell_qualitat": "NQ_REV1",
        "valor": "8.846",
        "unitat_mesura": "m³/s",
    }

    for bad_val in (None, "", "   ", "NaN", "inf", "abc"):
        with pytest.raises(UnsupportedSourceStructureError, match="valor"):
            parse_socrata_rows([{**valid_daily, "valor": bad_val}], station_id="EA089", product_id="daily_discharge")

    with pytest.raises(UnsupportedSourceStructureError, match="unitat_mesura"):
        parse_socrata_rows([{**valid_daily, "unitat_mesura": "l/s"}], station_id="EA089", product_id="daily_discharge")

    with pytest.raises(UnsupportedSourceStructureError, match="tipus_variable"):
        parse_socrata_rows(
            [{**valid_daily, "tipus_variable": "Nivell riu", "unitat_mesura": "m"}],
            station_id="EA089",
            product_id="daily_discharge",
        )

    with pytest.raises(UnsupportedSourceStructureError, match="codi_variable"):
        parse_socrata_rows([{**valid_daily, "codi_variable": "  "}], station_id="EA089", product_id="daily_discharge")

    with pytest.raises(UnsupportedSourceStructureError, match="codi_estacio"):
        parse_socrata_rows([{**valid_daily, "codi_estacio": "EA004"}], station_id="EA089", product_id="daily_discharge")

    with pytest.raises(UnsupportedSourceStructureError, match="hora"):
        parse_socrata_rows([valid_daily], station_id="EA089", product_id="5min_discharge")

    with pytest.raises(UnsupportedSourceStructureError, match="hora"):
        parse_socrata_rows([{**valid_daily, "hora": "25:00"}], station_id="EA089", product_id="5min_discharge")

    with pytest.raises(UnsupportedSourceStructureError, match="dia"):
        parse_socrata_rows([{**valid_daily, "dia": "not-a-date"}], station_id="EA089", product_id="daily_discharge")

    with pytest.raises(UnsupportedSourceStructureError, match="mapping"):
        parse_socrata_rows(["not-a-dict"], station_id="EA089", product_id="daily_discharge")  # type: ignore[list-item]


def test_parse_socrata_rows_accepts_clock_jittered_5min_hora_and_checks_descripcio_consistency() -> None:
    jitter_rows = [
        {
            "dia": "2008-05-15T00:00:00.000",
            "hora": "00:01",
            "codi_estacio": "EA101",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4440924",
            "descripcio_variable": None,
            "nivell_qualitat": "NQ_REV0",
            "valor": "1.264",
            "unitat_mesura": "m³/s",
        },
        {
            "dia": "2008-05-15T00:00:00.000",
            "hora": "00:07",
            "codi_estacio": "EA101",
            "tipus_variable": "Cabal riu",
            "codi_variable": "4440924",
            "descripcio_variable": "EA101_Cabal riu_BDX",
            "nivell_qualitat": "NQ_REV0",
            "valor": "1.250",
            "unitat_mesura": "m³/s",
        },
    ]
    parsed = parse_socrata_rows(jitter_rows, station_id="EA101", product_id="5min_discharge")
    assert parsed.rows["time"].to_list() == [datetime(2008, 5, 15, 0, 1), datetime(2008, 5, 15, 0, 7)]
    assert parsed.series[0].identity.description == "EA101_Cabal riu_BDX"

    conflicting_desc = [
        {**jitter_rows[1], "descripcio_variable": "EA101_Cabal riu_BDX"},
        {**jitter_rows[1], "hora": "00:10", "descripcio_variable": "EA101_OTHER_DESC"},
    ]
    with pytest.raises(UnsupportedSourceStructureError, match="descripcio_variable"):
        parse_socrata_rows(conflicting_desc, station_id="EA101", product_id="5min_discharge")


def test_parse_socrata_rows_rejects_huge_integers_underscore_floats_and_non_ascii_digits() -> None:
    from rivretrieve._internal.providers.es_aca.parse import decode_socrata_rows_payload

    valid_5min = {
        "dia": "2018-05-15T00:00:00.000",
        "hora": "00:00",
        "codi_estacio": "EA089",
        "tipus_variable": "Cabal riu",
        "codi_variable": "4652806",
        "descripcio_variable": "EA089_Cabal riu_BDX",
        "nivell_qualitat": "NQ_REV1",
        "valor": "1.25",
        "unitat_mesura": "m³/s",
    }

    with pytest.raises(UnsupportedSourceStructureError, match="valor"):
        parse_socrata_rows([{**valid_5min, "valor": 10**400}], station_id="EA089", product_id="5min_discharge")

    with pytest.raises(UnsupportedSourceStructureError, match="valor"):
        parse_socrata_rows([{**valid_5min, "valor": "1_000.5"}], station_id="EA089", product_id="5min_discharge")

    with pytest.raises(UnsupportedSourceStructureError, match="hora"):
        parse_socrata_rows([{**valid_5min, "hora": "١٢:٣٠"}], station_id="EA089", product_id="5min_discharge")

    huge_json = f'[{{"valor": {"9" * 5000}}}]'.encode()
    with pytest.raises(UnsupportedSourceStructureError, match="JSON"):
        decode_socrata_rows_payload(huge_json)


def test_catalogue_source_descriptions_declares_response_origin_and_matches_packaged_artifact() -> None:
    from rivretrieve._internal.catalogues.source_descriptions import content_identified_descriptions
    from tests._catalogue import catalogue_reader

    artifact = catalogue_reader("es_aca").artifact
    described = catalogue_source_descriptions()
    assert len(described.descriptions) == len(PRODUCT_SPECS) == 4
    for item in described.descriptions:
        assert item.identity.origin == "response"
        assert item.identity.published_id is None
    assert content_identified_descriptions(described) == artifact.source_descriptions


def test_find_es_aca_exposes_response_origin_placeholders() -> None:
    import rivretrieve as rr

    selection = rr.find(provider="es_aca", station="EA089")
    assert len(selection.series) == 4
    for series in selection.series:
        assert series.identity.origin == "response"
        assert series.identity.published_id is None
