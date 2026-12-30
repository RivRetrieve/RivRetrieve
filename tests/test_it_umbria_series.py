"""Focused offline unit and contract tests for ``it_umbria`` Step 3 series identity, facts, and pure parser."""

from __future__ import annotations

import io
import zipfile
from datetime import datetime

import polars as pl
import pytest

from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.it_umbria.series import (
    CKAN_STORICO_NAMESPACE,
    SERIES_SPECS,
    parse_storico_csv,
    parse_storico_zip,
    product_facts,
    source_descriptions,
    source_series,
)
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceState,
    SourceIdentity,
    SourceSeries,
    admission,
    stable_id,
)
from rivretrieve._internal.store.compiler import ENGINE_COLUMN_TYPES, ENGINE_INPUT_COLUMNS, ValueState


def _make_zip(member_name: str, csv_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, csv_text.encode("utf-8"))
    return buf.getvalue()


_HEADER = (
    "ID_SENSORE_DETTAGLIO,ID_TIPOLOGIA_SENSORE,STRUMENTO,TIPO_STRUMENTO,UNITA_MISURA,"
    "ID_STAZIONE,COMUNE,NOME_STAZIONE,LATITUDINE,LONGITUDINE,ANNO,MESE,GIORNO,AVGDAY,MINDAY,MAXDAY\n"
)


def test_step3_physical_facts_and_product_row_projections() -> None:
    assert [spec.product_id for spec in SERIES_SPECS] == [
        "discharge_daily_avgday",
        "discharge_daily_min",
        "discharge_daily_max",
        "stage_daily_avgday",
        "stage_daily_min",
        "stage_daily_max",
    ]
    descs = source_descriptions()
    assert len(descs.descriptions) == 6

    for spec in SERIES_SPECS:
        facts = product_facts(spec.product_id)
        assert facts.facts_id == stable_id(facts.model_dump_json(exclude={"facts_id"}))
        assert facts.quantity.state is EvidenceState.KNOWN
        assert facts.quantity.value == spec.quantity
        assert facts.source_unit.state is EvidenceState.KNOWN
        assert facts.source_unit.value == spec.source_unit
        assert facts.normalized_unit == spec.normalized_unit
        assert facts.frequency.state is EvidenceState.KNOWN
        assert facts.frequency.value == "P1D"
        assert facts.temporal_support.state is EvidenceState.KNOWN
        assert facts.temporal_support.value == "calendar_day"
        assert facts.day_definition.state is EvidenceState.SOURCE_SILENT
        assert facts.timestamp_anchor.state is EvidenceState.SOURCE_SILENT
        assert facts.time_zone.state is EvidenceState.SOURCE_SILENT
        assert facts.clipping_axis is ClippingAxis.CALENDAR_DATE
        assert facts.label_time is None

        if spec.value_column == "AVGDAY":
            assert facts.statistic.state is EvidenceState.NOT_ESTABLISHED
            assert facts.statistic.value is None
        else:
            assert facts.statistic.state is EvidenceState.KNOWN
            assert facts.statistic.value == spec.statistic

        if spec.quantity == "stage":
            assert facts.vertical_reference.state is EvidenceState.SOURCE_SILENT
            assert facts.vertical_datum.state is EvidenceState.SOURCE_SILENT
            assert facts.source_unit_definition is None
        else:
            assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
            assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
            assert facts.source_unit_definition is not None
            assert facts.source_unit_definition.code == "mc/s"
            assert facts.source_unit_definition.unit == "m3/s"

        decision = admission(facts)
        assert decision.status == "supported"
        assert decision.target_unit == spec.normalized_unit

        row = product_row("it_umbria", spec.product_id, spec.native_id, facts)
        assert row["period_type"] == "calendar_day"
        assert row["period_anchor"] == "unknown"
        assert row["statistic"] == ("unknown" if spec.value_column == "AVGDAY" else spec.statistic)


def test_source_series_reuses_known_series_identity_and_facts() -> None:
    base = source_series("77000", "discharge_daily_min")
    higher_origin = SourceSeries(
        series_id=base.series_id,
        provider_id="it_umbria",
        station_id="77000",
        product_id="discharge_daily_min",
        identity=SourceIdentity(
            namespace=CKAN_STORICO_NAMESPACE,
            published_id="portata_storico:MINDAY",
            description="catalogue-origin identity",
            origin="catalogue",
            evidence=base.identity.evidence,
        ),
        variant=None,
        facts=(base.facts[0].model_copy(update={"facts_id": "preserved-facts-id"}),),
    )
    reused = source_series("77000", "discharge_daily_min", known_series=(higher_origin,))
    assert reused.identity.origin == "catalogue"
    assert reused.facts[0].facts_id == "preserved-facts-id"


def test_parse_storico_portata_collapses_fanout_duplicates_preserves_na_and_negatives() -> None:
    csv_text = (
        _HEADER
        # 1-digit GIORNO + ID_TIPOLOGIA_SENSORE join fan-out (31202 & 31204) with identical values
        + "70950,31202,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,1994,01,3,24.39,21.6,27.18\n"
        + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,1994,01,3,24.39,21.6,27.18\n"
        # Byte-identical duplicate row on earlier date (tests chronological sorting)
        + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,1994,01,01,26.25,16.28,36.22\n"
        + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,1994,01,01,26.25,16.28,36.22\n"
        # Literal NA published null row (must be retained as value=None, ValueState.PUBLISHED_NULL)
        + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,1994,01,02,NA,NA,NA\n"
        # Small negative discharge preserved verbatim
        + "70999,31204,Idrometro,Portata,mc/s,496000,CASCIA,Cascia,42.7,13.0,2024,08,5,-0.395,-0.51,-0.28\n"
    )
    batch = parse_storico_zip(_make_zip("portata.csv", csv_text), archive_kind="portata")

    assert tuple(batch.rows.columns) == ENGINE_INPUT_COLUMNS
    for col, dtype in ENGINE_COLUMN_TYPES.items():
        assert batch.rows.schema[col] == dtype

    # 3 unique dates on 77000 + 1 date on 496000 = 4 dates * 3 products = 12 native rows
    assert batch.rows.height == 12
    assert len(batch.series) == 6
    assert batch.rows["time_zone"].unique().to_list() == ["unknown"]
    assert batch.rows["source_unit"].unique().to_list() == ["mc/s"]

    # Check chronological order & NA preservation on 77000 discharge_daily_avgday
    st77_avg = batch.rows.filter((pl.col("station_id") == "77000") & (pl.col("product") == "discharge_daily_avgday"))
    assert st77_avg["time"].to_list() == [
        datetime(1994, 1, 1),
        datetime(1994, 1, 2),
        datetime(1994, 1, 3),
    ]
    assert st77_avg["value"].to_list() == [26.25, None, 24.39]
    assert st77_avg["value_state"].to_list() == [
        ValueState.PUBLISHED_VALUE.value,
        ValueState.PUBLISHED_NULL.value,
        ValueState.PUBLISHED_VALUE.value,
    ]

    # Check negative discharge preserved verbatim on 496000
    st496 = {
        row["product"]: (row["value"], row["value_state"])
        for row in batch.rows.filter(pl.col("station_id") == "496000").to_dicts()
    }
    assert st496 == {
        "discharge_daily_avgday": (-0.395, ValueState.PUBLISHED_VALUE.value),
        "discharge_daily_min": (-0.51, ValueState.PUBLISHED_VALUE.value),
        "discharge_daily_max": (-0.28, ValueState.PUBLISHED_VALUE.value),
    }


def test_parse_storico_livello_filters_stations_and_preserves_extreme_stage_spikes() -> None:
    csv_text = (
        _HEADER
        # Excluded non-river lake station 74200 (must be skipped when station_ids is supplied)
        + "13207,30601,Idrometro,Idrometro,m,74200,CASTIGLIONE DEL LAGO,Polvese 1,43.1,12.1,2024,01,01,-0.9,-0.91,-0.89\n"
        # Kept station with extreme telemetry-fault spike preserved verbatim
        + "12882,30104,Idrometro,Idrometro,m,451200,CASTIGLIONE DEL LAGO,Ponte Tresa,43.0,12.0,2024,01,1,1310.7,-291.8,2621.44\n"
    )
    batch = parse_storico_csv(csv_text.encode("utf-8"), archive_kind="livello", station_ids={"451200"})
    assert batch.rows.height == 3
    assert batch.rows["station_id"].unique().to_list() == ["451200"]
    assert batch.rows["source_unit"].unique().to_list() == ["m"]
    by_prod = {row["product"]: row["value"] for row in batch.rows.to_dicts()}
    assert by_prod == {
        "stage_daily_avgday": 1310.7,
        "stage_daily_min": -291.8,
        "stage_daily_max": 2621.44,
    }


@pytest.mark.parametrize(
    ("label", "csv_text", "archive_kind", "match"),
    [
        (
            "conflicting_numeric_duplicate",
            _HEADER
            + "70950,31202,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,1994,01,01,26.25,16.28,36.22\n"
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,1994,01,01,99.99,16.28,36.22\n",
            "portata",
            "conflicting duplicate",
        ),
        (
            "conflicting_na_vs_value_duplicate",
            _HEADER
            + "70950,31202,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,1994,01,01,26.25,16.28,36.22\n"
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,1994,01,01,NA,NA,NA\n",
            "portata",
            "conflicting duplicate",
        ),
        (
            "missing_required_column",
            "ID_STAZIONE,ANNO,MESE,GIORNO,AVGDAY\n77000,2024,01,01,1.0\n",
            "portata",
            "missing required columns",
        ),
        (
            "unexpected_unit",
            _HEADER
            + "70950,31204,Idrometro,Portata,l/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n",
            "portata",
            "UNITA_MISURA",
        ),
        (
            "unexpected_strumento",
            _HEADER
            + "70950,31204,Pluviometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n",
            "portata",
            "STRUMENTO",
        ),
        (
            "unexpected_tipo_strumento",
            _HEADER + "70950,31204,Idrometro,Portata,m,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n",
            "livello",
            "TIPO_STRUMENTO",
        ),
        (
            "multi_sensor_disjoint_dates",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n"
            + "70951,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,02,2.0,2.0,2.0\n",
            "portata",
            "ID_SENSORE_DETTAGLIO",
        ),
        (
            "multi_sensor_overlapping_identical_values",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n"
            + "70951,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n",
            "portata",
            "ID_SENSORE_DETTAGLIO",
        ),
        (
            "blank_sensor_id",
            _HEADER + ",31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n",
            "portata",
            "ID_SENSORE_DETTAGLIO",
        ),
        (
            "truncated_row_missing_trailing_sensor_column",
            "ID_STAZIONE,STRUMENTO,TIPO_STRUMENTO,UNITA_MISURA,ANNO,MESE,GIORNO,AVGDAY,MINDAY,MAXDAY,ID_TIPOLOGIA_SENSORE,ID_SENSORE_DETTAGLIO\n"
            + "77000,Idrometro,Portata,mc/s,2024,01,01,1.0,1.0,1.0,31204\n",
            "portata",
            "truncated row",
        ),
        (
            "invalid_calendar_date",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2023,02,29,1.0,1.0,1.0\n",
            "portata",
            "invalid calendar date",
        ),
        (
            "unparseable_non_na_token",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,missing,1.0,1.0\n",
            "portata",
            "AVGDAY",
        ),
        (
            "non_finite_nan_token",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,NaN,1.0,1.0\n",
            "portata",
            "AVGDAY",
        ),
        (
            "non_finite_inf_token",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,inf,1.0,1.0\n",
            "portata",
            "AVGDAY",
        ),
    ],
)
def test_parse_storico_fails_closed_on_malformed_or_conflicting_inputs(
    label: str, csv_text: str, archive_kind: str, match: str
) -> None:
    del label
    with pytest.raises(UnsupportedSourceStructureError, match=match):
        parse_storico_csv(csv_text.encode("utf-8"), archive_kind=archive_kind)  # type: ignore[arg-type]


def test_parse_storico_zip_rejects_bad_or_multi_member_zip_and_handles_empty_filter() -> None:
    with pytest.raises(UnsupportedSourceStructureError, match="valid ZIP"):
        parse_storico_zip(b"not-a-zip", archive_kind="portata")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.csv", _HEADER)
        zf.writestr("b.csv", _HEADER)
    with pytest.raises(UnsupportedSourceStructureError, match="expected 1 CSV"):
        parse_storico_zip(buf.getvalue(), archive_kind="portata")

    empty_batch = parse_storico_csv(
        (
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n"
        ).encode("utf-8"),
        archive_kind="portata",
        station_ids={"999999"},
    )
    assert empty_batch.rows.is_empty()
    assert tuple(empty_batch.rows.columns) == ENGINE_INPUT_COLUMNS
    assert empty_batch.series == ()


def test_parse_storico_csv_propagates_reused_known_series() -> None:
    known = tuple(
        source_series("77000", pid) for pid in ("discharge_daily_avgday", "discharge_daily_min", "discharge_daily_max")
    )
    batch = parse_storico_csv(
        (
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,2.0,1.0,3.0\n"
        ).encode("utf-8"),
        archive_kind="portata",
        known_series=known,
    )
    assert batch.series == known
    expected_facts_by_product = {s.product_id: s.facts[0].facts_id for s in known}
    for row in batch.rows.to_dicts():
        assert row["facts_id"] == expected_facts_by_product[row["product"]]
