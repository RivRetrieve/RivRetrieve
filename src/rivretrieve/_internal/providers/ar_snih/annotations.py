"""Official source-annotation schema definitions for Argentina SSRH SNIH (``ar_snih``)."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

SNIH_PORTAL_URL = "https://snih.hidricosargentina.gob.ar/"
SNIH_FILTROS_URL = "https://snih.hidricosargentina.gob.ar/Filtros.aspx"
SNIH_TERMS_URL = "https://snih.hidricosargentina.gob.ar/Terminos.aspx"
SNIH_MUESTRADATOS_JS_URL = "https://snih.hidricosargentina.gob.ar/Script/MuestraDatos.js"

# Official Calificador code labels from SNIH's Script/MuestraDatos.js
# (ValorCalificadorATexto and TextoCalificador, lines 975-1052).
CALIFICADOR_LABELS: dict[str, str] = {
    ">": ">",
    "<": "<",
    "&": "VNC",
    "@": "ND",
    ")": "LDND",
    "%": "SD",
    "(": "NC",
    "D": "Dudoso",
    "T": "Desbordado",
    "A": "Acumulado",
    "C": "Congelado",
    "S": "Río Seco",
}

AR_SNIH_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.historical",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(
        AnnotationField(
            name="calificador",
            dtype="String",
            description=(
                "Trimmed SNIH Calificador qualifier code verbatim from MuestraDatos.aspx/LeerDatosHistoricos "
                "('' when blank/unflagged). Portal JS (Script/MuestraDatos.js) maps non-blank symbols and "
                "letters: '>', '<', '&' (VNC), '@' (ND), ')' (LDND), '%' (SD), '(' (NC), 'D' (Dudoso), "
                "'T' (Desbordado), 'A' (Acumulado), 'C' (Congelado), 'S' (Río Seco). Preserved without ranking "
                "or quality judgement."
            ),
            reference_url=SNIH_MUESTRADATOS_JS_URL,
        ),
        AnnotationField(
            name="validado",
            dtype="Boolean",
            description=(
                "Verbatim SNIH Validado boolean from MuestraDatos.aspx/LeerDatosHistoricos indicating whether "
                "SNIH marks the record as validated (True) or unvalidated (False). RivRetrieve passes "
                "validados=True for networks in SNIH's redesValidadas (1, 21, 22) and validados=False for "
                "other networks, matching the portal."
            ),
            reference_url=SNIH_MUESTRADATOS_JS_URL,
        ),
    ),
)

AR_SNIH_SERIES_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.series",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.SERIES,
    fields=(
        AnnotationField(
            name="red_id",
            dtype="Int64",
            description=(
                "Numeric SNIH network identifier (Red) from Filtros.aspx/LeerEstaciones and "
                "Filtros.aspx/leerListaRedes (e.g., 1 for Red Hidrológica Nacional)."
            ),
            reference_url=SNIH_FILTROS_URL,
        ),
        AnnotationField(
            name="red_name",
            dtype="String",
            description=(
                "Official Spanish network name (Descripcion) from Filtros.aspx/leerListaRedes, preserved to "
                "support Section 7 attribution to contributing networks."
            ),
            reference_url=SNIH_TERMS_URL,
        ),
        AnnotationField(
            name="validation_tier",
            dtype="String",
            description=(
                "SNIH publication tier for the series route: 'historical' for MuestraDatos.aspx/"
                "LeerDatosHistoricos (Base de Datos Histórica) or 'raw_telemetry' for MuestraDatos.aspx/"
                "LeerUltimosRegistros (unvalidated sensor records, DATOS SIN VALIDAR)."
            ),
            reference_url=SNIH_TERMS_URL,
        ),
        AnnotationField(
            name="mes_hidrologico",
            dtype="Int64",
            description=(
                "Station hydrological-year starting calendar month (1-12, or -1 if unset) from "
                "Filtros.aspx/LeerEstaciones (MesHidrologico). Annual extrema products (105 QMDmax, "
                "106 QMDmin) are stamped on the first day of this month."
            ),
            reference_url=SNIH_FILTROS_URL,
        ),
    ),
)

__all__ = [
    "AR_SNIH_OBSERVATION_SCHEMA",
    "AR_SNIH_SERIES_SCHEMA",
    "CALIFICADOR_LABELS",
    "SNIH_FILTROS_URL",
    "SNIH_MUESTRADATOS_JS_URL",
    "SNIH_PORTAL_URL",
    "SNIH_TERMS_URL",
]
