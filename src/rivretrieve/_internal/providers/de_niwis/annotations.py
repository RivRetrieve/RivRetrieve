"""Official observation-annotation schema definitions for Germany BfG/LAWA NIWIS (``de_niwis``)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import polars as pl

from rivretrieve._internal.source_annotations import (
    AnnotationField,
    AnnotationSchema,
    AnnotationScope,
    ObservationAnnotationTable,
)

from .plugin import PROVIDER_ID

NIWIS_FAQ_URL = "https://niwis-online.de/api/redaktion/227"

FLAG_FIELD = AnnotationField(
    name="flag",
    dtype="String",
    description=(
        "Verbatim NIWIS observation 'flag' string preserved without ranking or reinterpretation. "
        "Across the 395 surface-water gauges, observed values are 'Fehlwert' (upstream missing-value "
        "marker paired with -777.0), 'BfGAdded' (BfG-inserted missing-value slot paired with -777.0), "
        "'BfGUnplausibel' (BfG-flagged implausible/masked slot paired with -777.0), and null on "
        "measured observations; any unseen future flag string is preserved verbatim."
    ),
    reference_url=NIWIS_FAQ_URL,
)

DE_NIWIS_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.daily_observations",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(FLAG_FIELD,),
)


def build_observation_annotations(
    *,
    series_id: str,
    facts_id: str,
    station_id: str,
    product_id: str,
    times: pl.Series | Sequence[datetime],
    measured: pl.Series | Sequence[bool],
    measurement_indices: Sequence[int | None] | pl.Series,
    flags: Sequence[str | None] | pl.Series,
) -> ObservationAnnotationTable:
    """Build a slot-level observation annotation table preserving ``-777.0`` sentinel flags."""
    return ObservationAnnotationTable.from_slot_rows(
        schema=DE_NIWIS_OBSERVATION_SCHEMA,
        series_id=series_id,
        facts_id=facts_id,
        station_id=station_id,
        product_id=product_id,
        times=times,
        time_zone="unknown",
        measured=measured,
        measurement_indices=measurement_indices,
        columns={"flag": flags},
    )


__all__ = [
    "DE_NIWIS_OBSERVATION_SCHEMA",
    "FLAG_FIELD",
    "NIWIS_FAQ_URL",
    "build_observation_annotations",
]
