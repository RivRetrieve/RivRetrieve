"""Unit tests for Germany (Nationwide) BfG/LAWA NIWIS (``de_niwis``) Step 3 series identity, physical facts, and annotations."""

from __future__ import annotations

from datetime import datetime

import pytest

from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_annotations import AnnotationScope, ObservationAnnotationTable
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission, stable_id


def test_observation_annotation_schema_and_slot_rows_contract() -> None:
    from rivretrieve._internal.providers.de_niwis.annotations import (
        DE_NIWIS_OBSERVATION_SCHEMA,
        NIWIS_FAQ_URL,
        build_observation_annotations,
    )

    assert DE_NIWIS_OBSERVATION_SCHEMA.schema_id == "de_niwis.daily_observations"
    assert DE_NIWIS_OBSERVATION_SCHEMA.provider_id == "de_niwis"
    assert DE_NIWIS_OBSERVATION_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert len(DE_NIWIS_OBSERVATION_SCHEMA.fields) == 1
    field = DE_NIWIS_OBSERVATION_SCHEMA.fields[0]
    assert field.name == "flag"
    assert field.dtype == "String"
    assert field.reference_url == NIWIS_FAQ_URL == "https://niwis-online.de/api/redaktion/227"
    assert "Fehlwert" in field.description
    assert "BfGAdded" in field.description
    assert "BfGUnplausibel" in field.description

    table = build_observation_annotations(
        series_id="s-1",
        facts_id="f-1",
        station_id="DESM_DEBB5873301",
        product_id="wasserstand",
        times=[
            datetime(2025, 7, 5),
            datetime(2025, 7, 6),
            datetime(2025, 7, 7),
            datetime(2025, 7, 8),
        ],
        measured=[True, False, False, True],
        measurement_indices=[0, None, None, 1],
        flags=[None, "Fehlwert", "BfGUnplausibel", "CustomFutureFlag"],
    )
    assert isinstance(table, ObservationAnnotationTable)
    assert table.schema == DE_NIWIS_OBSERVATION_SCHEMA
    assert table.rows.height == 4
    assert table.rows["time_zone"].unique().to_list() == ["unknown"]
    assert table.rows["measured"].to_list() == [True, False, False, True]
    assert table.rows["flag"].to_list() == [None, "Fehlwert", "BfGUnplausibel", "CustomFutureFlag"]
    assert table.measurement_indices == (0, None, None, 1)


def test_series_physical_facts_admission_and_source_silent_temporal_fields() -> None:
    from rivretrieve._internal.providers.de_niwis.series import (
        PRODUCT_SPECS,
        SOURCE_NAMESPACE,
        catalogue_product_rows,
        physical_facts,
    )

    assert SOURCE_NAMESPACE == "de_niwis.daten"
    assert set(PRODUCT_SPECS) == {"abfluss", "wasserstand"}

    q_facts = physical_facts("abfluss")
    q_adm = admission(q_facts)
    assert q_adm.status == "supported"
    assert q_adm.target_unit == "m3/s"
    assert q_adm.factor == 1.0
    assert q_adm.offset == 0.0
    assert q_facts.quantity.value == "discharge"
    assert q_facts.source_unit.value == "m³/s"
    assert q_facts.normalized_unit == "m3/s"
    assert q_facts.frequency.value == "P1D"
    assert q_facts.statistic.value == "mean"
    assert q_facts.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert q_facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
    assert q_facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
    assert q_facts.time_zone.state is EvidenceState.SOURCE_SILENT
    assert q_facts.day_definition.state is EvidenceState.SOURCE_SILENT
    assert q_facts.temporal_support.state is EvidenceState.SOURCE_SILENT
    assert q_facts.timestamp_anchor.state is EvidenceState.SOURCE_SILENT
    assert q_facts.label_time is None
    assert q_facts.time_zone.evidence

    w_facts = physical_facts("wasserstand", vertical_datum="DHHN2016")
    w_adm = admission(w_facts)
    assert w_adm.status == "supported"
    assert w_adm.target_unit == "m"
    assert w_adm.factor == 0.01
    assert w_adm.offset == 0.0
    assert w_facts.quantity.value == "stage"
    assert w_facts.source_unit.value == "cm"
    assert w_facts.normalized_unit == "cm"
    assert w_facts.frequency.value == "P1D"
    assert w_facts.statistic.value == "mean"
    assert w_facts.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert w_facts.vertical_reference.value == "gauge_zero"
    assert w_facts.vertical_datum.state is EvidenceState.KNOWN
    assert w_facts.vertical_datum.value == "DHHN2016"
    assert w_facts.time_zone.state is EvidenceState.SOURCE_SILENT
    assert w_facts.label_time is None

    # Different datums yield distinct stable facts_id values; blank/missing datum fails closed.
    w_snn = physical_facts("wasserstand", vertical_datum="SNN76")
    assert w_snn.facts_id != w_facts.facts_id
    with pytest.raises(FatalContractError, match="hoehensystem"):
        physical_facts("wasserstand", vertical_datum=None)
    with pytest.raises(FatalContractError, match="hoehensystem"):
        physical_facts("wasserstand", vertical_datum="   ")

    product_rows = catalogue_product_rows()
    by_id = {row["product_id"]: row for row in product_rows}
    assert by_id["abfluss"]["frequency"] == "P1D"
    assert by_id["abfluss"]["statistic"] == "mean"
    assert by_id["abfluss"]["unit"] == "m3/s"
    assert by_id["wasserstand"]["frequency"] == "P1D"
    assert by_id["wasserstand"]["statistic"] == "mean"
    assert by_id["wasserstand"]["unit"] == "m"


def test_describe_associations_groups_compactly_by_hoehensystem() -> None:
    from rivretrieve._internal.providers.de_niwis.series import SOURCE_NAMESPACE, describe_associations

    station_datums = {
        "DESM_DEMV04803.5": "SNN76",
        "DESM_DETH252401": "NHN",
        "DESM_DEBY10000001": "DHHN2016",
        "DESM_DEBY10000002": "DHHN2016",
    }
    descriptions = describe_associations(station_datums)
    assert isinstance(descriptions, SourceDescriptions)
    # 1 product-wide abfluss + 3 datum-grouped wasserstand descriptions = 4 total
    assert len(descriptions.descriptions) == 4

    abfluss = [d for d in descriptions.descriptions if d.product_id == "abfluss"]
    assert len(abfluss) == 1
    assert abfluss[0].station_id is None
    assert abfluss[0].station_ids == ()
    assert abfluss[0].variant is None
    assert abfluss[0].identity.namespace == SOURCE_NAMESPACE
    assert abfluss[0].identity.published_id == "abfluss"

    wasserstand = [d for d in descriptions.descriptions if d.product_id == "wasserstand"]
    assert len(wasserstand) == 3
    by_datum = {d.facts[0].vertical_datum.value: d for d in wasserstand}
    assert set(by_datum) == {"DHHN2016", "NHN", "SNN76"}
    assert by_datum["DHHN2016"].station_ids == ("DESM_DEBY10000001", "DESM_DEBY10000002")
    assert by_datum["NHN"].station_ids == ("DESM_DETH252401",)
    assert by_datum["SNN76"].station_ids == ("DESM_DEMV04803.5",)
    for d in wasserstand:
        assert d.station_id is None
        assert d.series_id is None
        assert d.identity.namespace == SOURCE_NAMESPACE
        assert d.identity.published_id == "wasserstand"

    # Distinct per-station series_id via stable_id
    s1 = stable_id("de_niwis", "DESM_DEBY10000001", SOURCE_NAMESPACE, "wasserstand")
    s2 = stable_id("de_niwis", "DESM_DEBY10000002", SOURCE_NAMESPACE, "wasserstand")
    assert s1 != s2


def test_classify_observation_row_masks_sentinel_preserves_negative_stage_and_fails_closed() -> None:
    from rivretrieve._internal.providers.de_niwis.series import classify_observation_row

    # Genuine negative stage (-15.0 cm) is measured, NOT masked
    neg_stage = classify_observation_row(
        {
            "messstelleNr": "DESM_DEBB5873301",
            "datum": "2022-08-20",
            "messwert": -15.0,
            "einheit": "cm",
            "flag": None,
        },
        product_id="wasserstand",
    )
    assert neg_stage.measured is True
    assert neg_stage.value == -15.0
    assert neg_stage.flag is None
    assert neg_stage.observation_date == datetime(2022, 8, 20)

    # -777.0 sentinel with flag is unmeasured and retains exact flag
    for flag in ("Fehlwert", "BfGAdded", "BfGUnplausibel", None):
        masked = classify_observation_row(
            {
                "messstelleNr": "DESM_DENI3615104",
                "datum": "2026-06-16",
                "messwert": -777.0,
                "einheit": "m³/s",
                "flag": flag,
            },
            product_id="abfluss",
        )
        assert masked.measured is False
        assert masked.value is None
        assert masked.flag == flag

    # null messwert is unmeasured
    null_row = classify_observation_row(
        {
            "messstelleNr": "DESM_DENI3615104",
            "datum": "2026-06-17",
            "messwert": None,
            "einheit": "m³/s",
            "flag": "Fehlwert",
        },
        product_id="abfluss",
    )
    assert null_row.measured is False
    assert null_row.value is None
    assert null_row.flag == "Fehlwert"

    # Unexpected einheit, boolean messwert, non-finite float, bad datum, or non-string flag fail closed
    with pytest.raises(UnsupportedSourceStructureError, match="einheit"):
        classify_observation_row(
            {"messstelleNr": "S1", "datum": "2026-06-16", "messwert": 1.2, "einheit": "l/s", "flag": None},
            product_id="abfluss",
        )
    with pytest.raises(UnsupportedSourceStructureError, match="messwert"):
        classify_observation_row(
            {"messstelleNr": "S1", "datum": "2026-06-16", "messwert": True, "einheit": "m³/s", "flag": None},
            product_id="abfluss",
        )
    with pytest.raises(UnsupportedSourceStructureError, match="messwert"):
        classify_observation_row(
            {"messstelleNr": "S1", "datum": "2026-06-16", "messwert": float("nan"), "einheit": "m³/s", "flag": None},
            product_id="abfluss",
        )
    with pytest.raises(UnsupportedSourceStructureError, match="datum"):
        classify_observation_row(
            {"messstelleNr": "S1", "datum": "2026-06-16T00:00:00Z", "messwert": 1.2, "einheit": "m³/s", "flag": None},
            product_id="abfluss",
        )
    with pytest.raises(UnsupportedSourceStructureError, match="flag"):
        classify_observation_row(
            {"messstelleNr": "S1", "datum": "2026-06-16", "messwert": 1.2, "einheit": "m³/s", "flag": 123},
            product_id="abfluss",
        )
