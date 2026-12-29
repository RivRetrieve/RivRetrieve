"""Official source-annotation schema definitions for Germany (Bavaria) LfU GKD Bayern (``de_bayern``).

GKD Bayern's HTML observation tables (``/jahreswerte/tabelle`` and ``/messwerte/tabelle``)
carry no per-row quality or approval column (``Prüfstatus`` appears only in
``robots.txt``-disallowed Downloadcenter CSV exports). Accordingly, ``de_bayern``
declares a ``SERIES``-scope annotation schema only and no ``OBSERVATION``-scope schema.
"""

from __future__ import annotations

from collections.abc import Iterable

import polars as pl

from rivretrieve._internal.source_annotations import (
    AnnotationField,
    AnnotationSchema,
    AnnotationScope,
    SeriesAnnotationTable,
)

from .plugin import PROVIDER_ID

DE_BAYERN_FLUESSE_URL = "https://www.gkd.bayern.de/de/fluesse"
DE_BAYERN_ABFLUSS_URL = "https://www.gkd.bayern.de/de/fluesse/abfluss"

DE_BAYERN_SERIES_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.series",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.SERIES,
    fields=(
        AnnotationField(
            name="is_virtual_gauge",
            dtype="Boolean",
            description=(
                "True for composite-summation virtual discharge gauges labeled '(virtuell)' on "
                "GKD Bayern (whose station pages display 'Virtueller Pegel zur Abflusssummation!'); "
                "False for physical river gauges."
            ),
            reference_url=DE_BAYERN_ABFLUSS_URL,
        ),
        AnnotationField(
            name="operator",
            dtype="String",
            description=(
                "Station operator ('Betreiber') verbatim from GKD Bayern Stammdaten "
                "(for example regional Wasserwirtschaftsämter, WSV, or hydropower operators)."
            ),
            reference_url=DE_BAYERN_FLUESSE_URL,
        ),
    ),
)


def build_series_annotations(
    rows: Iterable[tuple[str, bool, str | None]],
) -> SeriesAnnotationTable:
    """Build a validated ``de_bayern.series`` annotation table from ``(series_id, is_virtual_gauge, operator)`` tuples."""
    frame = pl.DataFrame(
        list(rows),
        schema={
            "series_id": pl.String,
            "is_virtual_gauge": pl.Boolean,
            "operator": pl.String,
        },
        orient="row",
    )
    return SeriesAnnotationTable.from_rows(schema=DE_BAYERN_SERIES_SCHEMA, rows=frame)


__all__ = [
    "DE_BAYERN_ABFLUSS_URL",
    "DE_BAYERN_FLUESSE_URL",
    "DE_BAYERN_SERIES_SCHEMA",
    "build_series_annotations",
]
