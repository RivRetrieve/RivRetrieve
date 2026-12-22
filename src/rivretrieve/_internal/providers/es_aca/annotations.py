"""Official source-annotation schema definitions for Spain (Catalonia) ACA (``es_aca``)."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

ES_ACA_QUALITY_REFERENCE_URL = "https://analisi.transparenciacatalunya.cat/api/views/hprm-xuw7.json"

# Official ACA NQ_ATOM validation codes published on Socrata Open Data Catalunya
# views hprm-xuw7, mmzz-keb8, and 9evs-b5nk. Recorded neutrally as source
# vocabulary only; never ranked or used to filter rows.
ES_ACA_QUALITY_CODES: dict[str, str] = {
    "NQ_REV1": "Validated data (dades validades)",
    "NQ_CEDEX": "Manual data from the hydrological yearbook (dades manuals procedents de l'anuari d'aforaments)",
    "NQ_MAN": "Manual or direct field measurement (dades manuals / mesura directa)",
    "NQ_REV0": "Unreviewed automatic data (dades automàtiques sense validar)",
}

ES_ACA_QUALITY_SCHEMA = AnnotationSchema(
    schema_id="es_aca.quality",
    provider_id="es_aca",
    scope=AnnotationScope.OBSERVATION,
    fields=(
        AnnotationField(
            name="nivell_qualitat",
            dtype="String",
            description=(
                "Official ACA observation validation level (nivell_qualitat) verbatim from "
                "Generalitat de Catalunya Socrata views hprm-xuw7, mmzz-keb8, and 9evs-b5nk: "
                "'NQ_REV1' (validated data), 'NQ_CEDEX' (manual hydrological yearbook data), "
                "'NQ_MAN' (manual/direct measurement), 'NQ_REV0' (unreviewed automatic data), "
                "or null when omitted by ACA. Preserved verbatim without ranking or filtering."
            ),
            reference_url=ES_ACA_QUALITY_REFERENCE_URL,
        ),
    ),
)

__all__ = [
    "ES_ACA_QUALITY_CODES",
    "ES_ACA_QUALITY_REFERENCE_URL",
    "ES_ACA_QUALITY_SCHEMA",
]
