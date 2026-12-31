"""Official observation-annotation schema definitions for Germany (Berlin) Wasserportal Berlin (``de_berlin``)."""

from __future__ import annotations

from collections.abc import Sequence

import polars as pl

from rivretrieve._internal.source_annotations import (
    AnnotationField,
    AnnotationSchema,
    AnnotationScope,
    ObservationAnnotationTable,
)

from .plugin import PROVIDER_ID

DE_BERLIN_GETTING_DATA_PDF_URL = "https://wasserportal.berlin.de/download/wasserportal_berlin_getting_data.pdf"

OCCURRENCE_TIMESTAMP_FIELD = AnnotationField(
    name="occurrence_timestamp",
    dtype="String",
    description=(
        "Verbatim Wasserportal Berlin extremum occurrence timestamp ('Zeitpunkt Minimum' for min "
        "products, 'Zeitpunkt Maximum' for max products, formatted 'dd.mm.yyyy HH:MM' in upstream "
        "wall-clock time) published on daily water temperature (owt) and monthly discharge/water "
        "temperature (odf/wdf/owt) CSV tables; null on missing (-777) rows and on mean/15-min products."
    ),
    reference_url=DE_BERLIN_GETTING_DATA_PDF_URL,
)

DE_BERLIN_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.observation",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(OCCURRENCE_TIMESTAMP_FIELD,),
)


def build_observation_annotations(
    rows: pl.DataFrame,
    occurrence_timestamps: Sequence[str | None] | pl.Series,
) -> ObservationAnnotationTable:
    """Build a measured-row observation annotation table preserving ``Zeitpunkt Minimum/Maximum``."""
    return ObservationAnnotationTable.from_measured_rows(
        schema=DE_BERLIN_OBSERVATION_SCHEMA,
        rows=rows,
        columns={"occurrence_timestamp": occurrence_timestamps},
    )


__all__ = [
    "DE_BERLIN_GETTING_DATA_PDF_URL",
    "DE_BERLIN_OBSERVATION_SCHEMA",
    "OCCURRENCE_TIMESTAMP_FIELD",
    "build_observation_annotations",
]
