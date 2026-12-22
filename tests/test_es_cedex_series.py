"""Offline unit tests for Spain MITECO & CEDEX (``es_cedex``) Step 3 series facts, row classifier, and annotations."""

from __future__ import annotations

from datetime import date

import pytest

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_annotations import AnnotationScope
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission, stable_id


def test_es_cedex_series_annotation_schema_and_builder() -> None:
    from rivretrieve._internal.providers.es_cedex.annotations import (
        ANUARIO_MEMORIA_URL,
        DESCRIPCION_TABLAS_URL,
        ES_CEDEX_SERIES_SCHEMA,
        build_series_annotations,
    )

    assert ES_CEDEX_SERIES_SCHEMA.schema_id == "es_cedex.series"
    assert ES_CEDEX_SERIES_SCHEMA.provider_id == "es_cedex"
    assert ES_CEDEX_SERIES_SCHEMA.scope is AnnotationScope.SERIES
    assert [field.name for field in ES_CEDEX_SERIES_SCHEMA.fields] == [
        "anuario_edition",
        "observ1",
        "comentario",
    ]
    assert all(field.dtype == "String" for field in ES_CEDEX_SERIES_SCHEMA.fields)
    by_name = {field.name: field for field in ES_CEDEX_SERIES_SCHEMA.fields}
    assert by_name["anuario_edition"].reference_url == ANUARIO_MEMORIA_URL
    assert by_name["observ1"].reference_url == DESCRIPCION_TABLAS_URL
    assert by_name["comentario"].reference_url == DESCRIPCION_TABLAS_URL
    assert all(
        field.reference_url is not None and field.reference_url.startswith("https://ceh.cedex.es/")
        for field in ES_CEDEX_SERIES_SCHEMA.fields
    )

    table = build_series_annotations(
        [
            {
                "series_id": "sid-1",
                "anuario_edition": "2021-2022",
                "observ1": "AÑO 2021/2022 PROVISIONAL",
                "comentario": "OBTENCION DE DATOS DIARIOS SEGUN DIA HIDROLOGICO (8 A 8)",
            },
            {
                "series_id": "sid-2",
                "anuario_edition": "2021-2022",
                "observ1": None,
                "comentario": None,
            },
        ]
    )
    assert table.row_count == 2
    assert table.rows.columns == ["series_id", "anuario_edition", "observ1", "comentario"]
    assert table.rows["observ1"].to_list() == ["AÑO 2021/2022 PROVISIONAL", None]
    assert table.rows["comentario"].to_list() == [
        "OBTENCION DE DATOS DIARIOS SEGUN DIA HIDROLOGICO (8 A 8)",
        None,
    ]

    empty = build_series_annotations([])
    assert empty.row_count == 0
    assert empty.rows.columns == ["series_id", "anuario_edition", "observ1", "comentario"]

    with pytest.raises(FatalContractError, match="unique non-null series_id"):
        build_series_annotations(
            [
                {"series_id": "dup", "anuario_edition": "2021-2022", "observ1": None, "comentario": None},
                {"series_id": "dup", "anuario_edition": "2021-2022", "observ1": "X", "comentario": None},
            ]
        )


def test_es_cedex_physical_facts_admission_and_source_descriptions() -> None:
    from rivretrieve._internal.providers.es_cedex.series import (
        SOURCE_NAMESPACE,
        catalogue_product_rows,
        describe_associations,
        physical_facts,
        source_series,
    )

    assert SOURCE_NAMESPACE == "es_cedex.anuarioaforos.afliq"

    q_facts = physical_facts("caudal")
    h_facts = physical_facts("altura")

    q_adm = admission(q_facts)
    h_adm = admission(h_facts)
    assert q_adm.status == "supported"
    assert q_adm.target_unit == "m3/s"
    assert q_adm.factor == 1.0 and q_adm.offset == 0.0
    assert h_adm.status == "supported"
    assert h_adm.target_unit == "m"
    assert h_adm.factor == 1.0 and h_adm.offset == 0.0

    assert q_facts.quantity.value == "discharge"
    assert q_facts.source_unit.value == "m3/s"
    assert q_facts.normalized_unit == "m3/s"
    assert q_facts.frequency.value == "P1D"
    assert q_facts.statistic.value == "mean"
    assert q_facts.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert q_facts.label_time is None

    assert h_facts.quantity.value == "stage"
    assert h_facts.source_unit.value == "m"
    assert h_facts.normalized_unit == "m"
    assert h_facts.frequency.value == "P1D"
    assert h_facts.statistic.value == "mean"
    assert h_facts.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert h_facts.label_time is None

    for field_name in ("temporal_support", "day_definition", "timestamp_anchor", "time_zone"):
        q_ef = getattr(q_facts, field_name)
        h_ef = getattr(h_facts, field_name)
        assert q_ef.state is EvidenceState.SOURCE_SILENT and q_ef.value is None
        assert h_ef.state is EvidenceState.SOURCE_SILENT and h_ef.value is None

    assert (
        q_facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED and q_facts.vertical_reference.value is None
    )
    assert q_facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED and q_facts.vertical_datum.value is None
    assert h_facts.vertical_reference.state is EvidenceState.SOURCE_SILENT and h_facts.vertical_reference.value is None
    assert h_facts.vertical_datum.state is EvidenceState.SOURCE_SILENT and h_facts.vertical_datum.value is None

    with pytest.raises(FatalContractError, match="Unsupported es_cedex product"):
        physical_facts("unknown_product")

    q_series = source_series("1510", "caudal")
    assert q_series.provider_id == "es_cedex"
    assert q_series.station_id == "1510"
    assert q_series.product_id == "caudal"
    assert q_series.variant is None
    assert q_series.identity.namespace == SOURCE_NAMESPACE
    assert q_series.identity.published_id == "caudal"
    assert q_series.series_id == stable_id("es_cedex", "1510", SOURCE_NAMESPACE, "caudal")
    assert q_series.facts == (q_facts,)

    prod_rows = catalogue_product_rows()
    assert [row["product_id"] for row in prod_rows] == ["altura", "caudal"]
    assert prod_rows[0]["observed_property"] == "stage"
    assert prod_rows[0]["unit"] == "m"
    assert prod_rows[1]["observed_property"] == "discharge"
    assert prod_rows[1]["unit"] == "m3/s"
    for row in prod_rows:
        assert row["frequency"] == "P1D"
        assert row["statistic"] == "mean"
        assert row["period_type"] == "unknown"
        assert row["period_anchor"] == "unknown"

    descs = describe_associations()
    assert descs.provider_id == "es_cedex"
    assert [d.product_id for d in descs.descriptions] == ["altura", "caudal"]
    assert all(d.identity.namespace == SOURCE_NAMESPACE for d in descs.descriptions)
    assert all(d.variant is None for d in descs.descriptions)


def test_classify_afliq_row_valid_and_edge_cases() -> None:
    from rivretrieve._internal.providers.es_cedex.series import classify_afliq_row

    # Genuine high-flow 999 value on Ebro 9002 (must NOT be sentinel-filtered)
    flood = classify_afliq_row(["9002", "07/03/1966", "4.31", "999"])
    assert flood.station_id == "9002"
    assert flood.observation_date == date(1966, 3, 7)
    assert flood.altura == 4.31
    assert flood.caudal == 999.0

    # Genuine negative stage (-10 m on Segura 7043) and extreme stage (98 m on Guadalquivir 5066)
    neg_h = classify_afliq_row(["7043", "07/10/1962", "-10", "1.251"])
    assert neg_h.altura == -10.0
    assert neg_h.caudal == 1.251
    extreme_h = classify_afliq_row(["5066", "10/07/1981", "98", "0.000"])
    assert extreme_h.altura == 98.0
    assert extreme_h.caudal == 0.0

    # Stage-only, discharge-only, and dual-empty rows
    h_only = classify_afliq_row(["1166", "01/10/2020", "0.42", ""])
    assert h_only.altura == 0.42 and h_only.caudal is None
    q_only = classify_afliq_row(["1122", "01/10/2020", "", "3.50"])
    assert q_only.altura is None and q_only.caudal == 3.5
    empty = classify_afliq_row(["1430", "01/10/2008", "", ""])
    assert empty.altura is None and empty.caudal is None


@pytest.mark.parametrize(
    ("row", "match"),
    [
        (["1510", "01/10/2020", "0.5"], "4 columns"),
        (["1510", "01/10/2020", "0.5", "1.0", "extra"], "4 columns"),
        (["", "01/10/2020", "0.5", "1.0"], "indroea"),
        (["   ", "01/10/2020", "0.5", "1.0"], "indroea"),
        (["ABC", "01/10/2020", "0.5", "1.0"], "indroea"),
        (["1510", "2020-10-01", "0.5", "1.0"], "fecha"),
        (["1510", "31/02/2020", "0.5", "1.0"], "fecha"),
        (["1510", "01/10/2020", "1,25", "1.0"], "altura"),
        (["1510", "01/10/2020", "NaN", "1.0"], "altura"),
        (["1510", "01/10/2020", "0.5", "inf"], "caudal"),
        (["1510", "01/10/2020", "0.5", "N/A"], "caudal"),
        (["1510", "01/10/2020", "1e309", "1.0"], "altura"),
        (["1510", "01/10/2020", "9" * 400, "1.0"], "non-finite altura"),
    ],
)
def test_classify_afliq_row_fails_closed(row: list[str], match: str) -> None:
    from rivretrieve._internal.providers.es_cedex.series import classify_afliq_row

    with pytest.raises(UnsupportedSourceStructureError, match=match):
        classify_afliq_row(row)
