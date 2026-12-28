"""Official source-annotation schema definitions for `de_pegelonline`."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

DE_PEGELONLINE_API_URL = "https://www.pegelonline.wsv.de/webservice/dokuRestapi"

DE_PEGELONLINE_TRM_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.trm",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(
        AnnotationField(
            name="difference",
            dtype="Float64",
            description=(
                "PEGELONLINE's published change from the previous day's scheduled ('Terminwerte') "
                "reading, reported in native centimetres (cm) while ObservationResult.data['value'] "
                "is converted to metres (m). Published only on TRM and TRM_WT."
            ),
            reference_url=DE_PEGELONLINE_API_URL,
        ),
    ),
)
