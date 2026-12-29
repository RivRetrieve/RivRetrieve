"""Official source-annotation schema definitions for `nl_rws`."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

DDAPI_CATALOGUS_URL = "https://ddapi20-waterwebservices.rijkswaterstaat.nl/METADATASERVICES/OphalenCatalogus"
AQUO_KWALITEITSOORDEEL_URL = "https://www.aquo.nl/index.php/Id-1e17d9e6-4e0e-4f88-8fe5-c71f6a7931db"

NL_RWS_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.observation",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(
        AnnotationField(
            name="statuswaarde",
            dtype="String",
            description=(
                "Rijkswaterstaat DDAPI 2.0 WaarnemingMetadata.Statuswaarde from OphalenCatalogus "
                "StatuswaardeLijst indicating the publisher's validation status for the observation "
                "(e.g. 'Ongecontroleerd', 'Gecontroleerd', 'Definitief')."
            ),
            reference_url=DDAPI_CATALOGUS_URL,
        ),
        AnnotationField(
            name="kwaliteitswaardecode",
            dtype="String",
            description=(
                "Aquo Kwaliteitsoordeel code attached via DDAPI 2.0 WaarnemingMetadata.Kwaliteitswaardecode "
                "(e.g. '00' normal value, '25' value interpolated in space and time, '99' gap value)."
            ),
            reference_url=AQUO_KWALITEITSOORDEEL_URL,
        ),
    ),
)
