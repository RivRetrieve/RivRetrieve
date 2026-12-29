"""Observation annotation schemas for Israel Water Authority (``il_iwa``) CKAN datasets.

Defines three observation-scoped ``AnnotationSchema`` contracts corresponding to the
three admitted CKAN DataStore packages (``level_discharge``, ``hidrograph``, and
``maxdischarge_yearlyvolume``). All three reuse a single shared
``HYDROLOGICAL_YEAR_FIELD`` instance so multi-package annotation projection in
``AnnotationBundle`` merges cleanly without cross-schema field collisions.
"""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

WATER_AUTHORITY_ORG_URL = "https://data.gov.il/organization/water_authority"
LEVEL_DISCHARGE_DATASET_URL = "https://data.gov.il/dataset/level_discharge"
HIDROGRAPH_DATASET_URL = "https://data.gov.il/dataset/hidrograph"
MAXDISCHARGE_DATASET_URL = "https://data.gov.il/dataset/maxdischarge_yearlyvolume"

HYDROLOGICAL_YEAR_FIELD = AnnotationField(
    name="hydrological_year",
    dtype="String",
    description=(
        "Publisher hydrological year label (שנה הידרולוגית, e.g. '2023/2024', covering "
        "1 October through 30 September across Israel Water Authority hydrometric datasets)."
    ),
    reference_url=WATER_AUTHORITY_ORG_URL,
)

DAILY_VOLUME_M3_FIELD = AnnotationField(
    name="daily_volume_m3",
    dtype="Float64",
    description=(
        "Daily total runoff volume in cubic metres from נפח יומי (מ''ק) "
        "(published as נפח יומי (מטר קוב) in the 1960–1980 resource). Preserves non-zero "
        "low-flow volumes on days where ספיקה יומית ממוצעת rounds to 0."
    ),
    reference_url=LEVEL_DISCHARGE_DATASET_URL,
)

DATA_TYPE_FIELD = AnnotationField(
    name="data_type",
    dtype="String",
    description=(
        "Verbatim Hebrew סוג נתון provenance qualifier published in hidrograph: "
        "'מדודים' (measured) or 'משוחזרים' (reconstructed)."
    ),
    reference_url=HIDROGRAPH_DATASET_URL,
)

FLOW_TYPE_FIELD = AnnotationField(
    name="flow_type",
    dtype="String",
    description=(
        "Verbatim Hebrew סוג זרימה flow-regime qualifier published in hidrograph; "
        "empirically observed values include 'תקין' (normal), 'גאות' (flood), "
        "'ביוב' (sewage/wastewater), 'אחר' (other), and 'תקין+אחר' (normal+other)."
    ),
    reference_url=HIDROGRAPH_DATASET_URL,
)

RECORD_TYPE_FIELD = AnnotationField(
    name="record_type",
    dtype="String",
    description=(
        "Verbatim Hebrew סוג רשומה breakpoint role published in hidrograph: "
        "'התחלת קטע' (segment start), 'נקודה פנימית' (interior point), or "
        "'סיום קטע' (segment end)."
    ),
    reference_url=HIDROGRAPH_DATASET_URL,
)

PEAK_DATE_FIELD = AnnotationField(
    name="peak_date",
    dtype="String",
    description=(
        "Verbatim peak measurement date from תאריך המדידה (DD/MM/YYYY) in "
        "maxdischarge_yearlyvolume, or null on undated dry-year rows."
    ),
    reference_url=MAXDISCHARGE_DATASET_URL,
)

PEAK_TIME_FIELD = AnnotationField(
    name="peak_time",
    dtype="String",
    description=(
        "Verbatim peak measurement clock time from שעת המדידה (HH:MM:SS) in "
        "maxdischarge_yearlyvolume, or null on undated dry-year rows."
    ),
    reference_url=MAXDISCHARGE_DATASET_URL,
)

ANNUAL_VOLUME_MCM_FIELD = AnnotationField(
    name="annual_volume_mcm",
    dtype="Float64",
    description=(
        "Annual total runoff volume in million cubic metres from נפח שנתי (מלמ''ק) in maxdischarge_yearlyvolume."
    ),
    reference_url=MAXDISCHARGE_DATASET_URL,
)

NOTES_FIELD = AnnotationField(
    name="notes",
    dtype="String",
    description=(
        "Verbatim Hebrew remark or provenance text from הערות in maxdischarge_yearlyvolume, or null when blank."
    ),
    reference_url=MAXDISCHARGE_DATASET_URL,
)

IL_IWA_LEVEL_DISCHARGE_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.level_discharge",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(DAILY_VOLUME_M3_FIELD, HYDROLOGICAL_YEAR_FIELD),
)

IL_IWA_HIDROGRAPH_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.hidrograph",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(DATA_TYPE_FIELD, FLOW_TYPE_FIELD, RECORD_TYPE_FIELD, HYDROLOGICAL_YEAR_FIELD),
)

IL_IWA_MAXDISCHARGE_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.maxdischarge_yearlyvolume",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(
        HYDROLOGICAL_YEAR_FIELD,
        PEAK_DATE_FIELD,
        PEAK_TIME_FIELD,
        ANNUAL_VOLUME_MCM_FIELD,
        NOTES_FIELD,
    ),
)

ANNOTATION_SCHEMAS: tuple[AnnotationSchema, ...] = (
    IL_IWA_LEVEL_DISCHARGE_SCHEMA,
    IL_IWA_HIDROGRAPH_SCHEMA,
    IL_IWA_MAXDISCHARGE_SCHEMA,
)

__all__ = [
    "ANNOTATION_SCHEMAS",
    "ANNUAL_VOLUME_MCM_FIELD",
    "DAILY_VOLUME_M3_FIELD",
    "DATA_TYPE_FIELD",
    "FLOW_TYPE_FIELD",
    "HIDROGRAPH_DATASET_URL",
    "HYDROLOGICAL_YEAR_FIELD",
    "IL_IWA_HIDROGRAPH_SCHEMA",
    "IL_IWA_LEVEL_DISCHARGE_SCHEMA",
    "IL_IWA_MAXDISCHARGE_SCHEMA",
    "LEVEL_DISCHARGE_DATASET_URL",
    "MAXDISCHARGE_DATASET_URL",
    "NOTES_FIELD",
    "PEAK_DATE_FIELD",
    "PEAK_TIME_FIELD",
    "RECORD_TYPE_FIELD",
    "WATER_AUTHORITY_ORG_URL",
]
