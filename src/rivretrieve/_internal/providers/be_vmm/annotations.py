"""Official source-annotation schema for Belgium (Flanders) Waterinfo VMM (`be_vmm`) KiWIS quality codes."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

BE_VMM_QUALITY_REFERENCE_URL = (
    "https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data"
)

QUALITY_CODE_FIELD = AnnotationField(
    name="quality_code",
    dtype="Int64",
    description=(
        "VMM Waterinfo KiWIS numeric Quality Code emitted per observation row "
        "(e.g. 10/110 Excellent manual/automatic, 30/100/130 Good manual/external/automatic, "
        "50/150 Moderate manual/automatic, 70/170 Poor, 80/180 Estimated, 90/190 Suspect, "
        "220 Default incoming value, or -1 alongside Value=null on published missing slots). "
        "RivRetrieve preserves the publisher code without filtering or ranking."
    ),
    reference_url=BE_VMM_QUALITY_REFERENCE_URL,
)

QUALITY_CODE_NAME_FIELD = AnnotationField(
    name="quality_code_name",
    dtype="String",
    description=(
        "Verbatim VMM Waterinfo KiWIS Quality Code Name paired with quality_code "
        "(e.g. ExcellentM, ExcellentA, GoodM, GoodA, GoodExt, ModerateM, ModerateA, "
        "SuspectM, Default), or null when Quality Code is -1 on published missing-value rows."
    ),
    reference_url=BE_VMM_QUALITY_REFERENCE_URL,
)

QUALITY_CODE_DESCRIPTION_FIELD = AnnotationField(
    name="quality_code_description",
    dtype="String",
    description=(
        "Verbatim VMM Waterinfo KiWIS Quality Code Description paired with quality_code "
        "as returned natively by getTimeseriesValues, or null when Quality Code is -1."
    ),
    reference_url=BE_VMM_QUALITY_REFERENCE_URL,
)

BE_VMM_QUALITY_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.quality",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(QUALITY_CODE_FIELD, QUALITY_CODE_NAME_FIELD, QUALITY_CODE_DESCRIPTION_FIELD),
)

__all__ = [
    "BE_VMM_QUALITY_REFERENCE_URL",
    "BE_VMM_QUALITY_SCHEMA",
    "QUALITY_CODE_DESCRIPTION_FIELD",
    "QUALITY_CODE_FIELD",
    "QUALITY_CODE_NAME_FIELD",
]
