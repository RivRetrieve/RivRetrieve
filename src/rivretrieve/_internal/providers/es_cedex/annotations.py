"""Official source-annotation schema definitions for Spain MITECO & CEDEX (``es_cedex``).

Daily ``afliq.csv`` files publish no per-observation flag or ``orig_dato_id``
column (``ORIG_DATOS`` exists only on monthly/annual tables). Station-level
edition and caveat text from ``estaf.csv`` (``observ1`` and ``comentario``) is
therefore carried at ``AnnotationScope.SERIES`` under ``es_cedex.series``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import polars as pl

from rivretrieve._internal.source_annotations import (
    SERIES_STRUCTURAL_SCHEMA,
    AnnotationField,
    AnnotationSchema,
    AnnotationScope,
    SeriesAnnotationTable,
)

from .plugin import PROVIDER_ID

ANUARIO_MEMORIA_URL = "https://ceh.cedex.es/anuarioaforos/AnuarioMemoria_2021_2022.pdf"
DESCRIPCION_TABLAS_URL = (
    "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf"
)

ANUARIO_EDITION_FIELD = AnnotationField(
    name="anuario_edition",
    dtype="String",
    description=(
        "Verbatim Anuario de Aforos edition identifier (for example '2021-2022') of the compiled "
        "CEDEX CSV archive from which the series was read."
    ),
    reference_url=ANUARIO_MEMORIA_URL,
)

OBSERV1_FIELD = AnnotationField(
    name="observ1",
    dtype="String",
    description=(
        "Verbatim CEDEX estaf.csv station observation notes (observ1), documenting provisional "
        "hydrological years, modified historical records, and rating-curve reliability limits or "
        "omitted extreme discharges as published by MITECO & CEDEX."
    ),
    reference_url=DESCRIPCION_TABLAS_URL,
)

COMENTARIO_FIELD = AnnotationField(
    name="comentario",
    dtype="String",
    description=(
        "Verbatim CEDEX estaf.csv station commentary (comentario), including station-specific "
        "record interruptions, measurement methods, and explicit hydrological-day boundary notices "
        "(such as 'OBTENCION DE DATOS DIARIOS SEGUN DIA HIDROLOGICO (8 A 8)')."
    ),
    reference_url=DESCRIPCION_TABLAS_URL,
)

ES_CEDEX_SERIES_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.series",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.SERIES,
    fields=(ANUARIO_EDITION_FIELD, OBSERV1_FIELD, COMENTARIO_FIELD),
)


def build_series_annotations(rows: Sequence[Mapping[str, str | None]]) -> SeriesAnnotationTable:
    """Build a validated ``es_cedex.series`` ``SeriesAnnotationTable`` from row mappings."""
    if not rows:
        return SeriesAnnotationTable.empty(ES_CEDEX_SERIES_SCHEMA)
    expected_schema = {**SERIES_STRUCTURAL_SCHEMA, **ES_CEDEX_SERIES_SCHEMA.polars_schema()}
    frame = pl.DataFrame(rows, schema=expected_schema)
    return SeriesAnnotationTable.from_rows(schema=ES_CEDEX_SERIES_SCHEMA, rows=frame)


__all__ = [
    "ANUARIO_EDITION_FIELD",
    "ANUARIO_MEMORIA_URL",
    "COMENTARIO_FIELD",
    "DESCRIPCION_TABLAS_URL",
    "ES_CEDEX_SERIES_SCHEMA",
    "OBSERV1_FIELD",
    "build_series_annotations",
]
