"""Official observation-level source-annotation schema for Sweden SMHI HydroObs (``se_smhi``)."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

SE_SMHI_QUALITY_DOCS_URL = "https://opendata.smhi.se/hydroobs/resources/data#quality-codes"

QUALITY_CODES: dict[str, tuple[str, str]] = {
    "G": ("Grön", "Kontrollerade och godkända värden (The value is controlled and approved)"),
    "Y": (
        "Gul",
        "Grovt kontrollerade värden; ISO 19139 adds misstänkta eller aggregerade värden (Roughly controlled value)",
    ),
    "O": ("Orange", "Okontrollerade värden (Uncontrolled values)"),
}

QUALITY_CODE_FIELD = AnnotationField(
    name="quality",
    dtype="String",
    description=(
        "Verbatim SMHI HydroObs quality code emitted per observation row in CSV ('Kvalitet') and JSON ('quality'): "
        "'G' (Grön / Green: Kontrollerade och godkända värden — controlled and approved values), "
        "'Y' (Gul / Yellow: Grovt kontrollerade värden — roughly controlled values; ISO 19139 adds suspect or "
        "aggregated values), or 'O' (Orange: Okontrollerade värden — uncontrolled values). "
        "RivRetrieve preserves the published code verbatim without filtering or ranking."
    ),
    reference_url=SE_SMHI_QUALITY_DOCS_URL,
)

SE_SMHI_QUALITY_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.quality",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(QUALITY_CODE_FIELD,),
)

__all__ = [
    "QUALITY_CODES",
    "QUALITY_CODE_FIELD",
    "SE_SMHI_QUALITY_DOCS_URL",
    "SE_SMHI_QUALITY_SCHEMA",
]
