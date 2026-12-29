"""Official observation-annotation schema and quality-code lookup for Iceland IMO (``is_imo``)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from types import MappingProxyType

import polars as pl

from rivretrieve._internal.provider_series import MappedAnnotationColumns, UnsupportedSourceStructureError
from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

IMO_PORTAL_URL = "https://vedurstofa.wiskiweb.kisters.cloud/"
IMO_QUALITIES_URL = "https://vedurstofa.wiskiweb.kisters.cloud/internet/metadata/w7/qualities.parquet"

# Verbatim 12-row mapping from IMO internet/metadata/w7/qualities.parquet.
# Never rank or silently filter observations by quality code (including 254 and 120).
QUALITY_CODE_BY_KEY: Mapping[int, str] = MappingProxyType(
    {
        0: "Excellent",
        1: "-",
        39: "Good",
        40: "Good",
        41: "Good",
        80: "Fair",
        99: "Est High",
        100: "Estimated",
        101: "Est Low ",
        120: "Suspect",
        200: "Unchecked",
        254: "errorValue",
    }
)

QUALITY_KEY_FIELD = AnnotationField(
    name="quality_key",
    dtype="Int64",
    description=(
        "Verbatim integer WISKI quality key from column 1 ('quality') of IMO Zarr v2 observation arrays. "
        "Official IMO codes in internet/metadata/w7/qualities.parquet: "
        "0='Excellent' (Quality control data (Excellent)), "
        "1='-' (-), "
        "39='Good' (Gott+), "
        "40='Good' (Rétt gögn), "
        "41='Good' (Gott-), "
        "80='Fair' (Gögn sem eru nokkuð rétt (> 95)), "
        "99='Est High' (Notað fyrir Merger agent hækka forgang), "
        "100='Estimated' (Áætluð gögn, nánar skýrt með Standard remark), "
        "101='Est Low ' (Notað fyrir Merger agent, lækka forgang), "
        "120='Suspect' (Vafasöm gögn, nánar skýrt með standard remark), "
        "200='Unchecked' (Óyfirfarin gögn), "
        "254='errorValue' (Villukóði - breyta í hærri value). "
        "Any unmapped integer code is preserved verbatim; rows are never dropped or ranked by quality."
    ),
    reference_url=IMO_QUALITIES_URL,
)

QUALITY_CODE_FIELD = AnnotationField(
    name="quality_code",
    dtype="String",
    description=(
        "Verbatim English short label for quality_key joined from IMO internet/metadata/w7/qualities.parquet "
        "('Excellent', '-', 'Good', 'Fair', 'Est High', 'Estimated', 'Est Low ', 'Suspect', 'Unchecked', "
        "'errorValue'), or null when quality_key is null or not listed in the official lookup table. "
        "Not a RivRetrieve ranking or filter."
    ),
    reference_url=IMO_QUALITIES_URL,
)

IS_IMO_QUALITY_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.quality",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(QUALITY_KEY_FIELD, QUALITY_CODE_FIELD),
)


def quality_code_for_key(key: int | None) -> str | None:
    """Return the verbatim English ``quality_code`` label for ``key``, or ``None`` if null/unmapped."""
    if key is None:
        return None
    return QUALITY_CODE_BY_KEY.get(key)


def build_quality_annotation_columns(raw_keys: Sequence[float | int | None]) -> MappedAnnotationColumns:
    """Convert raw Zarr ``data[:, 1]`` quality entries into 1:1 aligned ``MappedAnnotationColumns``.

    Preserves every row (including ``254`` ``errorValue``, ``120`` ``Suspect``, unmapped
    integers, and ``NaN``/``None``) without dropping or re-ordering. Raises
    ``UnsupportedSourceStructureError`` if a finite non-integer float appears.
    """
    keys: list[int | None] = []
    codes: list[str | None] = []
    for raw in raw_keys:
        if raw is None:
            keys.append(None)
            codes.append(None)
            continue
        if isinstance(raw, bool):
            raise UnsupportedSourceStructureError(f"Unexpected boolean quality value: {raw!r}")
        if isinstance(raw, int):
            keys.append(raw)
            codes.append(QUALITY_CODE_BY_KEY.get(raw))
            continue
        val = float(raw)
        if math.isnan(val):
            keys.append(None)
            codes.append(None)
            continue
        if not math.isfinite(val) or not val.is_integer():
            raise UnsupportedSourceStructureError(f"IMO Zarr quality column must hold integer keys, got {raw!r}")
        key_int = int(val)
        keys.append(key_int)
        codes.append(QUALITY_CODE_BY_KEY.get(key_int))
    return MappedAnnotationColumns(
        schema=IS_IMO_QUALITY_SCHEMA,
        columns={
            "quality_key": pl.Series("quality_key", keys, dtype=pl.Int64),
            "quality_code": pl.Series("quality_code", codes, dtype=pl.String),
        },
    )


__all__ = [
    "IMO_PORTAL_URL",
    "IMO_QUALITIES_URL",
    "IS_IMO_QUALITY_SCHEMA",
    "QUALITY_CODE_BY_KEY",
    "QUALITY_CODE_FIELD",
    "QUALITY_KEY_FIELD",
    "build_quality_annotation_columns",
    "quality_code_for_key",
]
