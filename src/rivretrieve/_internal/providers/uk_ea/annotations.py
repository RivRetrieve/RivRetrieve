"""Observation annotations of Environment Agency Hydrology API (``uk_ea``) readings.

Seven per-reading fields are kept as the strings EA publishes. Their
vocabularies are observed, not closed: an unseen string is kept, never rejected.
Quality codes are never ranked or used to drop or null a value. EA sends
``valid``/``invalid``/``missing`` as strings, although the reference types them
``xsd:int``; a JSON integer in one of these three fields is stored as its exact
decimal digits. They are never rescaled.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import polars as pl

from rivretrieve._internal.provider_series import MappedAnnotationColumns, UnsupportedSourceStructureError
from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

__all__ = ["READING_FIELDS", "UK_EA_READINGS_SCHEMA", "reading_annotation_columns"]

REFERENCE_URL = "https://environment.data.gov.uk/hydrology/doc/reference"

_INTEGER_FIELDS = frozenset({"valid", "invalid", "missing"})

_PERCENTAGE = (
    "Hydrology API reference: 'Percentage of data points for aggregate value (e.g. daily mean) which were {0}', "
    "typed xsd:int and listed under the full view; default-view daily responses also carry it. EA sends it as a "
    "string, such as '9166', kept as published; a JSON integer is stored as its decimal digits (9270 becomes "
    "'9270'). It is never rescaled."
)

READING_FIELDS: tuple[AnnotationField, ...] = (
    AnnotationField(
        name="date",
        dtype="String",
        description=(
            "Hydrology API reference: 'The date of the reading' (xsd:date). Kept as published; it is not derived "
            "from dateTime and may repeat or be absent across daily rows."
        ),
        reference_url=REFERENCE_URL,
    ),
    AnnotationField(
        name="quality",
        dtype="String",
        description=(
            "Hydrology API reference: 'The quality of this reading'. Published values include Good, Estimated, "
            "Suspect, Unchecked and Missing; a reading marked Missing 'will not include a value at all'. Kept as "
            "published, never ranked, and never used to remove or null a value."
        ),
        reference_url=REFERENCE_URL,
    ),
    AnnotationField(
        name="completeness",
        dtype="String",
        description=(
            "Hydrology API reference: 'Whether the value is based on complete data or not'. Published values "
            "include Complete and Incomplete. Kept as published."
        ),
        reference_url=REFERENCE_URL,
    ),
    AnnotationField(
        name="qcode",
        dtype="String",
        description=(
            "Hydrology API reference: 'Other qualifiers for this reading', with values such as "
            "ExtrapolateUpperPart. The reference's quality-flag table names this field qflag ('Other qualifying "
            "information.'), but responses use qcode. Kept as published."
        ),
        reference_url=REFERENCE_URL,
    ),
    AnnotationField(name="valid", dtype="String", description=_PERCENTAGE.format("valid"), reference_url=REFERENCE_URL),
    AnnotationField(
        name="invalid", dtype="String", description=_PERCENTAGE.format("invalid"), reference_url=REFERENCE_URL
    ),
    AnnotationField(
        name="missing", dtype="String", description=_PERCENTAGE.format("missing"), reference_url=REFERENCE_URL
    ),
)

UK_EA_READINGS_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.readings",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=READING_FIELDS,
)


def reading_annotation_columns(items: Sequence[Mapping[str, object]]) -> MappedAnnotationColumns:
    """Align the seven published reading fields 1:1 with ``items``; an absent field stays null.

    EA sends every field as a string. ``valid``, ``invalid`` and ``missing`` may
    also arrive as a JSON integer, stored as its exact decimal digits. Any other
    type, including a float or boolean, is an unsupported source structure.
    """
    columns: dict[str, list[str | None]] = {field.name: [] for field in READING_FIELDS}
    for item in items:
        for name, values in columns.items():
            value = item.get(name)
            if value is None or isinstance(value, str):
                values.append(value)
            elif name in _INTEGER_FIELDS and type(value) is int:
                values.append(str(value))
            else:
                expected = "a string or integer" if name in _INTEGER_FIELDS else "a string"
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} reading field {name!r} is not {expected}: {value!r}"
                )
    return MappedAnnotationColumns(
        schema=UK_EA_READINGS_SCHEMA,
        columns={name: pl.Series(name, values, dtype=pl.String) for name, values in columns.items()},
    )
