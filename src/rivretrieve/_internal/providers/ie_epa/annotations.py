"""Source-annotation schemas for Ireland EPA HydroNet (``ie_epa``)."""

from __future__ import annotations

from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope

FAQ_URL = "https://epawebapp.epa.ie/Hydronet/output/html/FAQ.html"

QUALITY_CODE_NAME_FIELD = AnnotationField(
    name="quality_code_name",
    dtype="String",
    description=(
        "HydroNet's `Quality Code Name` for the row, exactly as written in the export. It is empty "
        "when the row's `Value` is empty. A 15-minute stage row has one code for both `Value` and "
        "`Absolute Value`, so an `absolute` slot without a value keeps the code of `Value`. "
        "The HydroNet FAQ describes some of these names, and describes "
        "`Estimated` only for water level. Names it does not list, such as `Fair`, `Excellent`, "
        "`Poor`, `Uncertain`, `Pumping` and plain `Extrapolated`, have no published meaning. "
        "RivRetrieve does not rank or interpret the codes."
    ),
    reference_url=FAQ_URL,
)

STATION_GAUGE_DATUM_UNIT_FIELD = AnnotationField(
    name="station_gauge_datum_unit",
    dtype="String",
    description=(
        "The file header `#station_gauge_datum_unit`, exactly as written: the label of the station's "
        "current gauge datum, such as `m OD Malin (OSGM15)`, `m (TBM)`, `---` or empty. It names only "
        "the datum in use when the file was exported. Earlier absolute stage values can be on other "
        "datums that HydroNet does not name."
    ),
)

IE_EPA_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id="ie_epa.observation",
    provider_id="ie_epa",
    scope=AnnotationScope.OBSERVATION,
    fields=(QUALITY_CODE_NAME_FIELD,),
)

IE_EPA_STATION_DATUM_SCHEMA = AnnotationSchema(
    schema_id="ie_epa.station_datum",
    provider_id="ie_epa",
    scope=AnnotationScope.SERIES,
    fields=(STATION_GAUGE_DATUM_UNIT_FIELD,),
)
