"""Unit tests for Italy (Tuscany) SIR (``it_sir``) Step 3 series identities, physical facts, and annotations."""

from __future__ import annotations

from datetime import datetime

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.observations import ObservationProvenance, ObservationResult, Receipts
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    AnnotationScope,
    ObservationAnnotationTable,
    with_annotations,
)
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceState,
    admission,
    stable_id,
)


def test_it_sir_series_identities_physical_facts_and_admission() -> None:
    from rivretrieve._internal.providers.it_sir.series import (
        ARCHIVIO_NAMESPACE,
        PRODUCT_IDS,
        product_facts,
        product_identity,
        source_descriptions,
        source_series,
    )

    assert PRODUCT_IDS == ("discharge_daily", "stage_daily", "stage_daily_historical")

    expected_identities = {
        "discharge_daily": ("idro_p", "Portate idrometriche medie giornaliere - Sez. C"),
        "stage_daily": ("idro_l", "Livelli idrometrici medi giornalieri"),
        "stage_daily_historical": ("idro_h12", "Osservazioni idrometriche giornaliere - Sez. B, Tab. 1"),
    }
    seen_series_ids: set[str] = set()
    for product_id, (native_id, desc) in expected_identities.items():
        ident = product_identity(product_id)
        assert ident.namespace == ARCHIVIO_NAMESPACE
        assert ident.published_id == native_id
        assert ident.description == desc
        assert ident.origin == "mapping"
        assert ident.evidence

        series = source_series("TOS01004005", product_id)
        assert series.provider_id == "it_sir"
        assert series.station_id == "TOS01004005"
        assert series.product_id == product_id
        assert series.variant is None
        assert series.series_id == stable_id("it_sir", "TOS01004005", ARCHIVIO_NAMESPACE, native_id)
        assert len(series.facts) == 1
        seen_series_ids.add(series.series_id)
    assert len(seen_series_ids) == 3

    # 1. discharge_daily (idro_p): mc/s -> m3/s via SourceUnitCodeDefinition, daily mean, silent day boundary/tz
    f_q = product_facts("discharge_daily")
    adm_q = admission(f_q)
    assert adm_q.status == "supported"
    assert adm_q.target_unit == "m3/s"
    assert adm_q.factor == 1.0
    assert adm_q.offset == 0.0
    assert f_q.quantity.state is EvidenceState.KNOWN and f_q.quantity.value == "discharge"
    assert f_q.source_unit.state is EvidenceState.KNOWN and f_q.source_unit.value == "mc/s"
    assert f_q.normalized_unit == "m3/s"
    assert f_q.source_unit_definition is not None
    assert f_q.source_unit_definition.provider_id == "it_sir"
    assert f_q.source_unit_definition.namespace == ARCHIVIO_NAMESPACE
    assert f_q.source_unit_definition.code == "mc/s"
    assert f_q.source_unit_definition.unit == "m3/s"
    assert f_q.source_unit_definition.evidence
    assert f_q.frequency.state is EvidenceState.KNOWN and f_q.frequency.value == "P1D"
    assert f_q.statistic.state is EvidenceState.KNOWN and f_q.statistic.value == "mean"
    assert f_q.temporal_support.state is EvidenceState.KNOWN and f_q.temporal_support.value == "calendar_day"
    assert f_q.day_definition.state is EvidenceState.SOURCE_SILENT and f_q.day_definition.evidence
    assert f_q.timestamp_anchor.state is EvidenceState.SOURCE_SILENT and f_q.timestamp_anchor.evidence
    assert f_q.time_zone.state is EvidenceState.SOURCE_SILENT and f_q.time_zone.evidence
    assert f_q.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
    assert f_q.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
    assert f_q.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert f_q.label_time is None

    # 2. stage_daily (idro_l): gauge_zero vertical reference, silent datum/day boundary/tz
    f_l = product_facts("stage_daily")
    adm_l = admission(f_l)
    assert adm_l.status == "supported"
    assert adm_l.target_unit == "m"
    assert adm_l.factor == 1.0
    assert adm_l.offset == 0.0
    assert f_l.quantity.state is EvidenceState.KNOWN and f_l.quantity.value == "stage"
    assert f_l.source_unit.state is EvidenceState.KNOWN and f_l.source_unit.value == "m"
    assert f_l.normalized_unit == "m"
    assert f_l.source_unit_definition is None
    assert f_l.frequency.state is EvidenceState.KNOWN and f_l.frequency.value == "P1D"
    assert f_l.statistic.state is EvidenceState.KNOWN and f_l.statistic.value == "mean"
    assert f_l.temporal_support.state is EvidenceState.KNOWN and f_l.temporal_support.value == "calendar_day"
    assert f_l.day_definition.state is EvidenceState.SOURCE_SILENT and f_l.day_definition.evidence
    assert f_l.timestamp_anchor.state is EvidenceState.SOURCE_SILENT and f_l.timestamp_anchor.evidence
    assert f_l.time_zone.state is EvidenceState.SOURCE_SILENT and f_l.time_zone.evidence
    assert f_l.vertical_reference.state is EvidenceState.KNOWN and f_l.vertical_reference.value == "gauge_zero"
    assert f_l.vertical_datum.state is EvidenceState.SOURCE_SILENT and f_l.vertical_datum.evidence
    assert f_l.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert f_l.label_time is None

    # 3. stage_daily_historical (idro_h12): statistic & temporal_support MUST stay SOURCE_SILENT
    f_h12 = product_facts("stage_daily_historical")
    adm_h12 = admission(f_h12)
    assert adm_h12.status == "supported"
    assert adm_h12.target_unit == "m"
    assert f_h12.quantity.state is EvidenceState.KNOWN and f_h12.quantity.value == "stage"
    assert f_h12.source_unit.state is EvidenceState.KNOWN and f_h12.source_unit.value == "m"
    assert f_h12.normalized_unit == "m"
    assert f_h12.source_unit_definition is None
    assert f_h12.frequency.state is EvidenceState.KNOWN and f_h12.frequency.value == "P1D"
    assert f_h12.statistic.state is EvidenceState.SOURCE_SILENT and f_h12.statistic.value is None
    assert f_h12.statistic.evidence
    assert f_h12.temporal_support.state is EvidenceState.SOURCE_SILENT and f_h12.temporal_support.value is None
    assert f_h12.temporal_support.evidence
    assert f_h12.day_definition.state is EvidenceState.SOURCE_SILENT and f_h12.day_definition.evidence
    assert f_h12.timestamp_anchor.state is EvidenceState.SOURCE_SILENT and f_h12.timestamp_anchor.evidence
    assert f_h12.time_zone.state is EvidenceState.SOURCE_SILENT and f_h12.time_zone.evidence
    assert f_h12.vertical_reference.state is EvidenceState.KNOWN and f_h12.vertical_reference.value == "gauge_zero"
    assert f_h12.vertical_datum.state is EvidenceState.SOURCE_SILENT and f_h12.vertical_datum.evidence
    assert f_h12.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert f_h12.label_time is None

    descriptions = source_descriptions()
    assert descriptions.provider_id == "it_sir"
    assert len(descriptions.descriptions) == 3
    by_prod = {item.product_id: item for item in descriptions.descriptions}
    assert by_prod["discharge_daily"].native_coordinate == "archivio/download.php?IDST=idro_p"
    assert by_prod["stage_daily"].native_coordinate == "archivio/download.php?IDST=idro_l"
    assert by_prod["stage_daily_historical"].native_coordinate == "archivio/download.php?IDST=idro_h12"
    for item in by_prod.values():
        assert item.station_id is None
        assert item.station_ids == ()
        assert item.variant is None

    with pytest.raises(FatalContractError, match="Unsupported it_sir product"):
        product_facts("water_temperature")


def test_it_sir_quality_schema_and_slot_classification_contract() -> None:
    from rivretrieve._internal.providers.it_sir.annotations import (
        IT_SIR_QUALITY_DOCS_URL,
        IT_SIR_QUALITY_SCHEMA,
        QUALITY_CODE_FIELD,
        QUALITY_CODES,
        build_quality_annotations,
        classify_csv_row,
    )
    from rivretrieve._internal.providers.it_sir.series import source_series

    assert IT_SIR_QUALITY_SCHEMA.schema_id == "it_sir.quality"
    assert IT_SIR_QUALITY_SCHEMA.provider_id == "it_sir"
    assert IT_SIR_QUALITY_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert IT_SIR_QUALITY_SCHEMA.fields == (QUALITY_CODE_FIELD,)
    assert QUALITY_CODE_FIELD.name == "tipo_dato"
    assert QUALITY_CODE_FIELD.dtype == "String"
    assert QUALITY_CODE_FIELD.reference_url == IT_SIR_QUALITY_DOCS_URL
    assert IT_SIR_QUALITY_DOCS_URL == "https://www.sir.toscana.it/criteri-validazione"
    assert set(QUALITY_CODES) == {"N", "R", "I", "@", "V", "P"}
    for code in ("N", "R", "I", "@", "V", "P"):
        assert f"'{code}'" in QUALITY_CODE_FIELD.description
    assert "legacy" in QUALITY_CODE_FIELD.description.lower()

    # Row-classification rules (Section 3.2 of Step 3 vision)
    # 1. Measured row with documented flag
    m_v = classify_csv_row("01/01/2006", "1,055", "V")
    assert m_v == (datetime(2006, 1, 1, 0, 0), 1.055, True, "V")
    # 2. Measured row with blank flag -> tipo_dato=None
    m_blank = classify_csv_row("28/08/2023", "0,473", "")
    assert m_blank == (datetime(2023, 8, 28, 0, 0), 0.473, True, None)
    # 3. Standard empty row with '@' -> unmeasured slot
    u_at = classify_csv_row("02/01/2006", "", "@")
    assert u_at == (datetime(2006, 1, 2, 0, 0), None, False, "@")
    # 4. Undocumented legacy empty row with 'A' -> unmeasured slot preserving 'A' verbatim
    u_legacy = classify_csv_row("10/07/1968", "", "A")
    assert u_legacy == (datetime(1968, 7, 10, 0, 0), None, False, "A")
    # 5. Anomalous value;@ row -> '@' takes precedence as unmeasured slot
    u_anom = classify_csv_row("10/12/2008", "0,00", "@")
    assert u_anom == (datetime(2008, 12, 10, 0, 0), None, False, "@")
    u_anom_q = classify_csv_row("10/03/2014", "21,496", "@")
    assert u_anom_q == (datetime(2014, 3, 10, 0, 0), None, False, "@")

    # Structural failures fail loudly via UnsupportedSourceStructureError
    with pytest.raises(UnsupportedSourceStructureError):
        classify_csv_row("2006-01-01", "1,0", "V")
    with pytest.raises(UnsupportedSourceStructureError):
        classify_csv_row("01/01/2006", "not-a-number", "V")

    # ObservationAnnotationTable.from_slot_rows round-trip with ObservationResult
    series = source_series("TOS01004005", "stage_daily")
    facts = series.facts[0]
    classified = [m_v, u_at, u_anom, u_legacy, m_blank]
    obs_table = build_quality_annotations(series=series, classified_rows=classified)
    assert isinstance(obs_table, ObservationAnnotationTable)
    assert obs_table.row_count == 5
    assert obs_table.unmeasured_count == 3
    assert obs_table.rows["measured"].to_list() == [True, False, False, False, True]
    assert obs_table.rows["tipo_dato"].to_list() == ["V", "@", "@", "A", None]
    assert obs_table.rows["time_zone"].to_list() == ["unknown"] * 5
    assert list(obs_table.measurement_indices) == [0, None, None, None, 1]

    measured_only = [r for r in classified if r[2]]
    data = pl.DataFrame(
        {
            "time": [r[0] for r in measured_only],
            "time_zone": ["unknown"] * len(measured_only),
            "station_id": ["TOS01004005"] * len(measured_only),
            "product_id": ["stage_daily"] * len(measured_only),
            "value": [r[1] for r in measured_only],
            "unit": ["m"] * len(measured_only),
            "series_id": [series.series_id] * len(measured_only),
            "facts_id": [facts.facts_id] * len(measured_only),
            "quantity": ["stage"] * len(measured_only),
            "source_unit": ["m"] * len(measured_only),
        },
        schema={
            "time": pl.Datetime("us"),
            "time_zone": pl.String,
            "station_id": pl.String,
            "product_id": pl.String,
            "value": pl.Float64,
            "unit": pl.String,
            "series_id": pl.String,
            "facts_id": pl.String,
            "quantity": pl.String,
            "source_unit": pl.String,
        },
    )
    result = with_annotations(
        ObservationResult(
            data=data,
            provenance=ObservationProvenance(source="it_sir", provider_id=ProviderId("it_sir")),
            receipts=Receipts(provider_id=ProviderId("it_sir")),
            source_series=(series,),
        ),
        AnnotationBundle(observation_tables={IT_SIR_QUALITY_SCHEMA.schema_id: obs_table}),
    )
    projected = result.to_polars(annotations=True)
    assert projected.height == 2
    assert projected["value"].to_list() == pytest.approx([1.055, 0.473])
    assert projected["tipo_dato"].to_list() == ["V", None]

    ann_df = rr.annotations(result, schema="it_sir.quality")
    assert ann_df.height == 5
    assert ann_df["measured"].to_list() == [True, False, False, False, True]
    assert ann_df["tipo_dato"].to_list() == ["V", "@", "@", "A", None]
