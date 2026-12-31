"""Official observation-annotation schema definitions for Germany (Schleswig-Holstein) LfU SH Pegel (``de_sh``)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import polars as pl

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_annotations import (
    AnnotationField,
    AnnotationSchema,
    AnnotationScope,
    ObservationAnnotationTable,
)

from .plugin import PROVIDER_ID

ABFLUSS_SCHEMA_URL = "https://opendata.schleswig-holstein.de/schema/pegel-abfluss.json"
WASSERSTAND_SCHEMA_URL = "https://opendata.schleswig-holstein.de/schema/pegel-wasserstand.json"

ABFLUSS_STATUS_FIELD = AnnotationField(
    name="abfluss_status",
    dtype="Int8",
    description=(
        "Verbatim LfU SH discharge quality flag from pegel-abfluss.json: "
        "0 = nicht qualitätsgesichert (not quality-assured), 1 = qualitätsgesichert (quality-assured)."
    ),
    reference_url=ABFLUSS_SCHEMA_URL,
)

WASSERSTAND_STATUS_FIELD = AnnotationField(
    name="wasserstand_status",
    dtype="Int8",
    description=(
        "Verbatim LfU SH stage quality flag from pegel-wasserstand.json: "
        "0 = nicht qualitätsgesichert (not quality-assured), 1 = qualitätsgesichert (quality-assured)."
    ),
    reference_url=WASSERSTAND_SCHEMA_URL,
)

DE_SH_ABFLUSS_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.abfluss_observations",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(ABFLUSS_STATUS_FIELD,),
)

DE_SH_WASSERSTAND_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.wasserstand_observations",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(WASSERSTAND_STATUS_FIELD,),
)


def build_observation_annotations(
    product_id: str,
    *,
    series_id: str,
    facts_id: str,
    station_id: str,
    times: pl.Series | Sequence[datetime],
    measured: pl.Series | Sequence[bool],
    measurement_indices: Sequence[int | None] | pl.Series,
    statuses: Sequence[int] | pl.Series,
) -> ObservationAnnotationTable:
    """Build a slot-level observation annotation table preserving ``0``/``1`` QA status flags."""
    if product_id == "abfluss":
        schema = DE_SH_ABFLUSS_OBSERVATION_SCHEMA
        field_name = "abfluss_status"
        time_zone = "unknown"
    elif product_id == "wasserstand":
        schema = DE_SH_WASSERSTAND_OBSERVATION_SCHEMA
        field_name = "wasserstand_status"
        time_zone = "+01:00"
    else:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id for observation annotations: {product_id!r}")

    status_series = (
        statuses.cast(pl.Int8) if isinstance(statuses, pl.Series) else pl.Series(field_name, statuses, dtype=pl.Int8)
    )
    return ObservationAnnotationTable.from_slot_rows(
        schema=schema,
        series_id=series_id,
        facts_id=facts_id,
        station_id=station_id,
        product_id=product_id,
        times=times,
        time_zone=time_zone,
        measured=measured,
        measurement_indices=measurement_indices,
        columns={field_name: status_series},
    )


__all__ = [
    "ABFLUSS_SCHEMA_URL",
    "ABFLUSS_STATUS_FIELD",
    "DE_SH_ABFLUSS_OBSERVATION_SCHEMA",
    "DE_SH_WASSERSTAND_OBSERVATION_SCHEMA",
    "WASSERSTAND_SCHEMA_URL",
    "WASSERSTAND_STATUS_FIELD",
    "build_observation_annotations",
]
