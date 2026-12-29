"""Official observation-level source-annotation schema and slot helpers for Regione Toscana SIR (``it_sir``)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime

from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_annotations import (
    AnnotationField,
    AnnotationSchema,
    AnnotationScope,
    ObservationAnnotationTable,
)
from rivretrieve._internal.source_series import SourceSeries

from .plugin import PROVIDER_ID

IT_SIR_QUALITY_DOCS_URL = "https://www.sir.toscana.it/criteri-validazione"
MISSING_FLAG = "@"

QUALITY_CODES: dict[str, str] = {
    "N": "dato non validato",
    "R": "dato ricostruito",
    "I": "dato incerto",
    "@": "dato mancante",
    "V": "dato validato",
    "P": "dato prevalidato soggetto ad eventuali modifiche",
}

QUALITY_CODE_FIELD = AnnotationField(
    name="tipo_dato",
    dtype="String",
    description=(
        "Verbatim SIR 'Tipo Dato' validation/status code emitted per daily row in archive CSV exports. "
        "Documented CSV-legend codes: 'N' (dato non validato), 'R' (dato ricostruito), 'I' (dato incerto), "
        "'@' (dato mancante), 'V' (dato validato), and 'P' (dato prevalidato soggetto ad eventuali modifiche). "
        "Undocumented observed legacy codes from historical Annali Idrologici transcriptions (such as 'A' on "
        "empty rows) are preserved verbatim without inventing meanings, filtering, or ranking; blank flags on "
        "measured rows map to null."
    ),
    reference_url=IT_SIR_QUALITY_DOCS_URL,
)

IT_SIR_QUALITY_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.quality",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(QUALITY_CODE_FIELD,),
)

type ClassifiedSirRow = tuple[datetime, float | None, bool, str | None]


def classify_csv_row(raw_date: str, raw_value: str, raw_flag: str) -> ClassifiedSirRow:
    """Classify one SIR archive CSV row into ``(time, value, measured, tipo_dato)``.

    Rules:
    - Dates must parse strictly as ``DD/MM/YYYY``.
    - ``@`` (*dato mancante*) takes precedence even when a numeric value string is present,
      producing an unmeasured slot with ``value=None`` and ``tipo_dato="@"``.
    - Empty value strings produce an unmeasured slot preserving the trimmed flag verbatim
      (mapping blank ``""`` to ``None``).
    - Non-empty values with ``flag != "@"`` must parse as finite decimal-comma floats,
      producing a measured row with ``tipo_dato`` set to the trimmed flag or ``None`` if blank.
    """
    date_text = raw_date.strip()
    try:
        obs_time = datetime.strptime(date_text, "%d/%m/%Y")
    except ValueError as exc:
        raise UnsupportedSourceStructureError(
            f"Invalid {PROVIDER_ID} CSV date {raw_date!r}; expected DD/MM/YYYY"
        ) from exc

    flag_text = raw_flag.strip()
    tipo_dato: str | None = flag_text or None
    val_text = raw_value.strip()

    if flag_text == MISSING_FLAG or not val_text:
        return (obs_time, None, False, tipo_dato)

    try:
        numeric = float(val_text.replace(",", "."))
    except ValueError as exc:
        raise UnsupportedSourceStructureError(
            f"Invalid {PROVIDER_ID} CSV numeric value {raw_value!r} on {date_text}"
        ) from exc
    if not math.isfinite(numeric):
        raise UnsupportedSourceStructureError(
            f"Non-finite {PROVIDER_ID} CSV numeric value {raw_value!r} on {date_text}"
        )

    return (obs_time, numeric, True, tipo_dato)


def build_quality_annotations(
    *,
    series: SourceSeries,
    classified_rows: Sequence[ClassifiedSirRow],
    time_zone: str = "unknown",
) -> ObservationAnnotationTable:
    """Build ``it_sir.quality`` annotations via ``ObservationAnnotationTable.from_slot_rows``."""
    times: list[datetime] = []
    measured_flags: list[bool] = []
    measurement_indices: list[int | None] = []
    tipo_dato_values: list[str | None] = []

    meas_idx = 0
    for obs_time, _value, is_measured, tipo_dato in classified_rows:
        times.append(obs_time)
        measured_flags.append(is_measured)
        if is_measured:
            measurement_indices.append(meas_idx)
            meas_idx += 1
        else:
            measurement_indices.append(None)
        tipo_dato_values.append(tipo_dato)

    return ObservationAnnotationTable.from_slot_rows(
        schema=IT_SIR_QUALITY_SCHEMA,
        series_id=series.series_id,
        facts_id=series.facts[0].facts_id,
        station_id=series.station_id,
        product_id=series.product_id,
        times=times,
        time_zone=time_zone,
        measured=measured_flags,
        measurement_indices=measurement_indices,
        columns={"tipo_dato": tipo_dato_values},
    )


__all__ = [
    "IT_SIR_QUALITY_DOCS_URL",
    "IT_SIR_QUALITY_SCHEMA",
    "MISSING_FLAG",
    "QUALITY_CODES",
    "QUALITY_CODE_FIELD",
    "ClassifiedSirRow",
    "build_quality_annotations",
    "classify_csv_row",
]
