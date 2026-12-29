"""Official source-annotation schema definitions for ``bg_nimh``."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

BG_NIMH_OPENDATA_URL = "https://info.meteo.bg/openData/river-runoff/"
BG_NIMH_HYDRO_TABLE_URL = "https://hydro.bg/bg/t1.php?ime=&gr=data/&gn=tablRekiB2017"

BG_NIMH_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.daily_csv",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(
        AnnotationField(
            name="delta_h_cm",
            dtype="Int64",
            description=(
                "Published 24-hour water-level change (dH, in cm) between consecutive 08:00 Europe/Sofia "
                "observations from NIMH's daily WEB_stations_HYDRO{YYYYMMDD}.csv file. Null when NIMH "
                "publishes 'n.a.' for an unmeasured day."
            ),
            reference_url=BG_NIMH_OPENDATA_URL,
        ),
        AnnotationField(
            name="flow_threshold_code",
            dtype="String",
            description=(
                "NIMH condition1 hydrological class verbatim from WEB_stations_HYDRO{YYYYMMDD}.csv, "
                "defined on hydro.bg against 1991-2006 IHA daily discharge quantiles: "
                "'1' low water (<25th percentile), '2' medium water, '3' high water (>75th percentile), "
                "'4' flood warning (>=20-year annual maximum Q), '0' unmeasured ('n.a.'), or '' (empty "
                "string) for unrated diversion canals (51371, 71801). Preserved without interpretation."
            ),
            reference_url=BG_NIMH_HYDRO_TABLE_URL,
        ),
        AnnotationField(
            name="stage_trend_code",
            dtype="String",
            description=(
                "NIMH condition2 stage-trend code verbatim from WEB_stations_HYDRO{YYYYMMDD}.csv: "
                "'6' falling stage (dH < 0), '7' rising stage (dH > 0), '8' unchanged stage (dH == 0), "
                "or '0' unmeasured (dH == 'n.a.'). Preserved without interpretation."
            ),
            reference_url=BG_NIMH_HYDRO_TABLE_URL,
        ),
    ),
)

BG_NIMH_SERIES_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.series",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.SERIES,
    fields=(
        AnnotationField(
            name="provisional_rating_curve",
            dtype="Boolean",
            description=(
                "True for operational discharge series (Q), which NIMH explicitly notes are computed "
                "from provisional rating curves ('временни ключови криви') and unvalidated; False for "
                "directly observed staff-gauge stage series (H)."
            ),
            reference_url=BG_NIMH_HYDRO_TABLE_URL,
        ),
        AnnotationField(
            name="sediment_unreliable_flag",
            dtype="Boolean",
            description=(
                "True for station 51880 (Struma at Marino Pole), which carries NIMH's '**' footnote on "
                "hydro.bg stating that stage and discharge readings are unreliable due to sediment "
                "deposition at the station; False for all other 67 operational stations."
            ),
            reference_url=BG_NIMH_HYDRO_TABLE_URL,
        ),
    ),
)

__all__ = [
    "BG_NIMH_HYDRO_TABLE_URL",
    "BG_NIMH_OBSERVATION_SCHEMA",
    "BG_NIMH_OPENDATA_URL",
    "BG_NIMH_SERIES_SCHEMA",
]
