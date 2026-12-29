"""Official source-annotation schema definitions for ``it_piemonte``."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

from .plugin import PROVIDER_ID

ARPA_PIEMONTE_OPEN_DATA_URL = "https://www.arpa.piemonte.it/scheda-informativa/open-data"
ARPA_PIEMONTE_HYDRO_GUIDE_URL = (
    "https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dati_idrologici_-_Banca_Dati_Storica.pdf"
)
ARPA_PIEMONTE_METEO_GUIDE_URL = (
    "https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dati_meteo_-_Banca_Dati_Storica.pdf"
)
ARPA_PIEMONTE_REALTIME_GUIDE_URL = (
    "https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dei_dati_dati_in_tempo_reale.pdf"
)
ARPA_PIEMONTE_FLORA_URL = "https://www.arpa.piemonte.it/dato/portate-al-colmo"

IT_PIEMONTE_DAILY_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.daily_observations",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(
        AnnotationField(
            name="source_class",
            dtype="String",
            description=(
                "Verbatim ARPA Piemonte daily quality-class string from dati_giornalieri_idro "
                "('lclasse', 3 characters, for stage; 'pclasse', 4 characters, for discharge). "
                "The companion Banca Dati Storica meteorological guide documents the leading validation "
                "letter ('A' automatic, 'M' manual) and positional characters '0' (recorded OK), "
                "'*' (recorded uncertain), 'Z' (calculated OK), 'Y' (calculated uncertain), and "
                "'X' (not processable). Additional hydrological characters ('E', 'A' in a value slot, "
                "'N', and lowercase 'x') are not documented in the hydrological guide and are preserved "
                "verbatim without interpretation or ranking."
            ),
            reference_url=ARPA_PIEMONTE_METEO_GUIDE_URL,
        ),
        AnnotationField(
            name="validation_level",
            dtype="String",
            description=(
                "Leading validation-type character of 'lclasse' or 'pclasse' ('A' automatic validation, "
                "'M' manual operator validation) per the ARPA Piemonte Banca Dati Storica class legend. "
                "Null when 'lclasse'/'pclasse' is null or empty."
            ),
            reference_url=ARPA_PIEMONTE_METEO_GUIDE_URL,
        ),
        AnnotationField(
            name="value_flag",
            dtype="String",
            description=(
                "Single positional reliability character extracted from 'lclasse' (index 1 for livellomedio, "
                "index 2 for livellomedio1) or 'pclasse' (index 1 for portatamedia, index 2 for "
                "portatamedia1, index 3 for portatamediat). Preserved verbatim without ranking; null when "
                "the source class string is null or shorter than the column slot."
            ),
            reference_url=ARPA_PIEMONTE_METEO_GUIDE_URL,
        ),
        AnnotationField(
            name="reconstructed_without_stage",
            dtype="Boolean",
            description=(
                "For daily river discharge ('portatamedia'): True when 'portatamedia' is non-null while "
                "'livellomedio' is null. Footnote '*' of ARPA Piemonte's hydrological reading guide states "
                "that discharge without stage is reconstructed or estimated from a water balance rather than "
                "observed via a hydrometric level. False when both 'portatamedia' and 'livellomedio' are "
                "present; null when 'portatamedia' is null or for stage, canal, and natural-sum series."
            ),
            reference_url=ARPA_PIEMONTE_HYDRO_GUIDE_URL,
        ),
    ),
)

IT_PIEMONTE_REALTIME_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.realtime_observations",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(
        AnnotationField(
            name="valid_type",
            dtype="String",
            description=(
                "Verbatim automatic-validation status string ('valid_type', for example 'OK') attached to "
                "each hourly observation in rischi_naturali/data/tr/idro/{id9}.geojson. Preserved verbatim "
                "without ranking."
            ),
            reference_url=ARPA_PIEMONTE_REALTIME_GUIDE_URL,
        ),
        AnnotationField(
            name="flag_type",
            dtype="String",
            description=(
                "Verbatim flag code string ('flag_type', for example '0') attached to each hourly "
                "observation in rischi_naturali/data/tr/idro/{id9}.geojson. Preserved verbatim without ranking."
            ),
            reference_url=ARPA_PIEMONTE_REALTIME_GUIDE_URL,
        ),
    ),
)

IT_PIEMONTE_FLORA_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.flora_observations",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.OBSERVATION,
    fields=(
        AnnotationField(
            name="return_period_years",
            dtype="Float64",
            description=(
                "Verbatim empirical return period ('t_ritorno', in years) published alongside the annual "
                "maximum peak discharge ('q_colmo') in ARPA Piemonte's Portate_al_colmo/MapServer/2 table."
            ),
            reference_url=ARPA_PIEMONTE_FLORA_URL,
        ),
    ),
)

IT_PIEMONTE_SERIES_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.series",
    provider_id=str(PROVIDER_ID),
    scope=AnnotationScope.SERIES,
    fields=(
        AnnotationField(
            name="validation_status",
            dtype="String",
            description=(
                "ARPA Piemonte product-level validation regime: 'manually_validated_annual_archive' for "
                "Banca Dati Storica daily/monthly/annual MeteoIdro series, 'automatically_validated_realtime' "
                "for rolling hourly rischi_naturali GeoJSON stage (subject to later operator revision), or "
                "'published_annual_peak_catalogue' for the FLORA/RESBA Portate al colmo ArcGIS table."
            ),
            reference_url=ARPA_PIEMONTE_OPEN_DATA_URL,
        ),
        AnnotationField(
            name="source_endpoint",
            dtype="String",
            description=(
                "Upstream ARPA Piemonte endpoint serving the series: 'dati_giornalieri_idro', "
                "'dati_mensili_idro', 'rischi_naturali_tr_idro', or 'flora_portate_al_colmo'."
            ),
            reference_url=ARPA_PIEMONTE_OPEN_DATA_URL,
        ),
        AnnotationField(
            name="source_parameter",
            dtype="String",
            description=(
                "Native ARPA Piemonte field or parameter identifier for the series ('portatamedia', "
                "'portatamedia1', 'portatamediat', 'livellomedio', 'livellomedio1', 'idro', 'PORTATA', "
                "'PORT_FIU', 'PORT_NAT', or 'q_colmo')."
            ),
            reference_url=ARPA_PIEMONTE_HYDRO_GUIDE_URL,
        ),
        AnnotationField(
            name="diversion_role",
            dtype="String",
            description=(
                "Role of the series at irrigation-diversion weir sites: 'river_net_of_diversion' for "
                "in-channel discharge at the seven paired-diversion stations (net of the canal withdrawal), "
                "'diversion_canal' for canal-only stage or discharge, 'natural_reconstructed_sum' for "
                "Portata naturale (river plus canal sum), or 'standard' for all other series."
            ),
            reference_url=ARPA_PIEMONTE_HYDRO_GUIDE_URL,
        ),
        AnnotationField(
            name="station_code",
            dtype="String",
            description=(
                "Latest published ARPA Piemonte 'codice_stazione' from MeteoIdro stazione_idrologica. "
                "Note that codice_stazione '413' is shared by two distinct measurement points "
                "(PIE-002016-900 and PIE-002016-901). Null for real-time-only and FLORA-only stations."
            ),
            reference_url=ARPA_PIEMONTE_OPEN_DATA_URL,
        ),
        AnnotationField(
            name="gauge_zero_m",
            dtype="Float64",
            description=(
                "Published hydrometric zero ('zero_idrometrico' / 'zero_hydrometric') in metres above sea "
                "level from the live GeoJSON response (when present for stage_hourly_realtime) or the latest "
                "stazione_idrologica era; null when unpublished. Check has_datum_shift_note before treating "
                "this as constant across historical stage records."
            ),
            reference_url=ARPA_PIEMONTE_HYDRO_GUIDE_URL,
        ),
        AnnotationField(
            name="has_datum_shift_note",
            dtype="Boolean",
            description=(
                "True when stazione_idrologica splits across multiple eras with different zero_idrometrico "
                "values or a sensore_idro note records a zero idrometrico change for this station; False "
                "otherwise."
            ),
            reference_url=ARPA_PIEMONTE_HYDRO_GUIDE_URL,
        ),
        AnnotationField(
            name="weir_backwater_note",
            dtype="String",
            description=(
                "Verbatim station-level note from stazione_idrologica when published (for example "
                "'Livelli idrometrici influenzati da traversa mobile a valle' at downstream-weir stations); "
                "null when absent."
            ),
            reference_url=ARPA_PIEMONTE_HYDRO_GUIDE_URL,
        ),
    ),
)

__all__ = [
    "ARPA_PIEMONTE_FLORA_URL",
    "ARPA_PIEMONTE_HYDRO_GUIDE_URL",
    "ARPA_PIEMONTE_METEO_GUIDE_URL",
    "ARPA_PIEMONTE_OPEN_DATA_URL",
    "ARPA_PIEMONTE_REALTIME_GUIDE_URL",
    "IT_PIEMONTE_DAILY_OBSERVATION_SCHEMA",
    "IT_PIEMONTE_FLORA_OBSERVATION_SCHEMA",
    "IT_PIEMONTE_REALTIME_OBSERVATION_SCHEMA",
    "IT_PIEMONTE_SERIES_SCHEMA",
]
