"""Official source-annotation schemas for Belgium (Flanders) Waterinfo HIC (``be_hic``)."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

BE_HIC_QUALITY_CODES_URL = (
    "https://hicws.vlaanderen.be/KiWIS/KiWIS"
    "?service=kisters&type=queryServices&datasource=4&request=getQualityCodes&format=json"
)
BE_HIC_MANUAL_URL = "https://hicws.vlaanderen.be/Manual_for_the_use_of_webservices_HIC.pdf"

QUALITY_CODES: dict[int, tuple[str, str]] = {
    6: ("Ext_G_X", "Good quality: external - 6"),
    7: ("Ext_E_X", "Estimated quality: external - 7"),
    8: ("Ext_S_X", "Suspect quality: external - 8"),
    11: ("M_G_1", "Good quality (excellent) (nothing altered to data): based on manual validation - 11"),
    15: (
        "M_G_2",
        "Good quality (automatic interpolation of small holes): based on manual validation - 15",
    ),
    19: ("MP_G_2", "Good quality (>85% data, <10% correction): based on NEMO validation - 19"),
    21: ("Mcal_G_1", "Calculated values, based on Good_excellent quality data - 21"),
    22: ("Mcal_G_2", "Calculated values, based on manually validated good quality data - 22"),
    31: (
        "M_E_2",
        "Estimate of good quality (manual interpolation of bigger holes): based on manual validation  - 31",
    ),
    32: ("MP_E_2", "Estimate of good quality (<85% data, <10% correction): based on NEMO validation - 32"),
    33: (
        "MP_E_3",
        "Estimate of moderate quality (>85% data, 10%<correction<20%): based on NEMO validation - 33",
    ),
    34: (
        "MP_E_3",
        "Estimate of moderate quality (filling in of missing data  when >85% data, 20%<correction or < 85% data, correction < 10%)): based on NEMO validation - 34",
    ),
    41: (
        "Mcal_E_2",
        "Calculated values, based on manually validated estimated values of good quality - 41",
    ),
    42: (
        "Mcal_E_3",
        "Calculated values, based on manually validated estimated values of moderate quality - 42",
    ),
    43: (
        "Mcal_E_BLV",
        "Calculated values, but calculated beyond the limit of validation range of rating curve",
    ),
    61: ("M_S_X", "Suspect quality: based on manual validation - 61"),
    62: (
        "MP_S_X",
        "Suspect quality  (>85% data, 20%>correction or < 85% data, correction > 10%): based on NEMO - 62",
    ),
    63: (
        "MP_S_X",
        "Suspect quality (filling in of missing data when  >85% data, 20%>correction or < 85% data, correction > 10%): based on NEMO validation - 63",
    ),
    71: ("Mcal_S_X", "Calculated values, based on suspected data - 71"),
    72: (
        "Mcal_S_BLE",
        "Calculated values, but calculated beyond the limit of extrapolation range of rating curve - 72",
    ),
    111: ("A_C1_1", "Good quality: based on automatic validation - Sensor 1 - 111"),
    112: ("A_C2_1", "Good quality: based on automatic validation - Sensor 2 - 112"),
    113: ("A_C3_1", "Good quality: based on automatic validation - Sensor 3 - 113"),
    115: (
        "A_C1_2",
        "Good quality (automatic interpolation of small holes): based on automatic validation - Sensor 1 - 115",
    ),
    116: (
        "A_C2_2",
        "Good quality (automatic interpolation of small holes): based on automatic validation - Sensor 2 - 116",
    ),
    117: (
        "A_C3_2",
        "Good quality (automatic interpolation of small holes): based on automatic validation - Sensor 3 - 117",
    ),
    121: (
        "Acal_C_1",
        "Calculated values, based on automatically validated very good quality data - 121",
    ),
    122: (
        "Acal_C_2",
        "Calculated values, based on automatically validated good quality data (automatic interpolation of small holes) - 122",
    ),
    130: ("Th_Merge", "threshold for merger - 130"),
    161: (
        "A_S1_X",
        "Suspect quality: based on automatic validation (like plausibility checks) - Sensor 1 - 161",
    ),
    162: (
        "A_S2_X",
        "Suspect quality: based on automatic validation (like plausibility checks) -Sensor 2 - 162",
    ),
    163: (
        "A_S3_X",
        "Suspect quality: based on automatic validation (like plausibility checks) - Sensor 3 - 163",
    ),
    171: ("Acal_S_X", "Calculated values, based on automatically validated suspected data - 171"),
    172: (
        "Acal_S_BLE",
        "Calculated values, but calculated beyond the limit of extrapolation range of rating curve - 172",
    ),
    221: ("I_U1_X", "Unknown: Default quality of incoming values - Sensor 1 - 221"),
    222: ("I_U2_X", "Unknown: Default quality of incoming values - Sensor 2 - 222"),
    223: ("I_U3_X", "Unknown: Default quality of incoming values - Sensor 3 - 223"),
    254: ("Th_Aggr", "threshold for aggregated time series - 254"),
}

QUALITY_CODE_FIELD = AnnotationField(
    name="quality_code",
    dtype="Int64",
    description=(
        "HIC KiWIS getQualityCodes numeric quality key emitted per observation row across all 38 "
        "documented datasource=4 codes (6-8 external, 11-72 manual/NEMO/calculated validation including "
        "rating-curve limit flags 43 Mcal_E_BLV and 72 Mcal_S_BLE, 111-172 automatic validation/calculated, "
        "221-223 incoming default unknown, 254 aggregation threshold), or -1 on published Value=null missing "
        "slots. RivRetrieve preserves the publisher code verbatim without filtering or ranking."
    ),
    reference_url=BE_HIC_QUALITY_CODES_URL,
)

QUALITY_CODE_NAME_FIELD = AnnotationField(
    name="quality_code_name",
    dtype="String",
    description=(
        "Verbatim HIC KiWIS Quality Code Name paired with quality_code (for example M_G_1, Mcal_G_1, "
        "Mcal_E_BLV, A_C1_1, I_U1_X), or null when Quality Code is -1 on published Value=null missing slots."
    ),
    reference_url=BE_HIC_QUALITY_CODES_URL,
)

QUALITY_CODE_DESCRIPTION_FIELD = AnnotationField(
    name="quality_code_description",
    dtype="String",
    description=(
        "Verbatim HIC KiWIS Quality Code Description paired with quality_code, or null when Quality Code is -1 "
        "on published Value=null missing slots."
    ),
    reference_url=BE_HIC_QUALITY_CODES_URL,
)

BE_HIC_QUALITY_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.quality",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(QUALITY_CODE_FIELD, QUALITY_CODE_NAME_FIELD, QUALITY_CODE_DESCRIPTION_FIELD),
)

TIDE_NUMBER_FIELD = AnnotationField(
    name="tide_number",
    dtype="Int64",
    description=(
        "HIC KiWIS cmdtide sequential half-tide index (Tide Number) emitted on tidal high-water and "
        "low-water extreme series (Pv.HWLW, Pv.HW, Pv.LW), or null when absent on historical slots."
    ),
    reference_url=BE_HIC_MANUAL_URL,
)

BE_HIC_TIDE_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.tide",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(TIDE_NUMBER_FIELD,),
)

__all__ = [
    "BE_HIC_MANUAL_URL",
    "BE_HIC_QUALITY_CODES_URL",
    "BE_HIC_QUALITY_SCHEMA",
    "BE_HIC_TIDE_SCHEMA",
    "QUALITY_CODES",
    "QUALITY_CODE_DESCRIPTION_FIELD",
    "QUALITY_CODE_FIELD",
    "QUALITY_CODE_NAME_FIELD",
    "TIDE_NUMBER_FIELD",
]
