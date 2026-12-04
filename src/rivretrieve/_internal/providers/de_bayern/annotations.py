"""Official source-annotation schema definition for Bavaria LfU GKD Bayern (``de_bayern``)."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

GKD_BAYERN_FLUESSE_URL = "https://www.gkd.bayern.de/de/fluesse"

DE_BAYERN_SERIES_SCHEMA = AnnotationSchema(
    schema_id="de_bayern.series",
    provider_id="de_bayern",
    scope=AnnotationScope.SERIES,
    fields=(
        AnnotationField(
            name="is_virtual_gauge",
            dtype="Boolean",
            description=(
                "True for the download-enabled GKD Bayern '(virtuell)' computed total-river discharge "
                "series summing main-channel and diversion-canal flows; False for directly gauged river series."
            ),
            reference_url=GKD_BAYERN_FLUESSE_URL,
        ),
        AnnotationField(
            name="operator",
            dtype="String",
            description=(
                "Verbatim measuring or operating authority ('Betreiber') published on the station's GKD Bayern "
                "Stammdaten page (for example a regional Wasserwirtschaftsamt or federal Wasserstraßen- und "
                "Schifffahrtsamt); null when unpublished."
            ),
            reference_url=GKD_BAYERN_FLUESSE_URL,
        ),
        AnnotationField(
            name="gauge_zero_raw",
            dtype="String",
            description=(
                "Verbatim gauge-zero elevation string ('Pegelnullpunktshöhe') published on the station's GKD Bayern "
                "Stammdaten page (for example '437,85 m NHN (DHHN2016)'); null when '--' or absent."
            ),
            reference_url=GKD_BAYERN_FLUESSE_URL,
        ),
    ),
)

__all__ = [
    "DE_BAYERN_SERIES_SCHEMA",
    "GKD_BAYERN_FLUESSE_URL",
]
