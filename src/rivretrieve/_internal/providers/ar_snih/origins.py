"""Argentina SSRH SNIH (``ar_snih``) source declarations for offline river station discovery."""

from __future__ import annotations

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    ExternalFactReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
    Transformation,
)
from rivretrieve._internal.catalogue_origins import (
    Authored,
    AuthoredValue,
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    FloatConversion,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    CanonicalCompletion,
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

_FILTROS_URL = "https://snih.hidricosargentina.gob.ar/Filtros.aspx"
_FILTROS_JS_URL = "https://snih.hidricosargentina.gob.ar/Script/Filtros.js"
_MAPA_JS_URL = "https://snih.hidricosargentina.gob.ar/Script/Mapa.js"
_MUESTRADATOS_JS_URL = "https://snih.hidricosargentina.gob.ar/Script/MuestraDatos.js"
_MET_EST_HID_URL = "https://snih.hidricosargentina.gob.ar/Publicaciones/Datos/Metodo/Met_Est_Hid.pdf"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude"), FloatConversion()),
    "longitude": Field(NativeColumn("longitude"), FloatConversion()),
    "crs": Documented(
        DocumentedValue("EPSG:4326"),
        Evidence(_MAPA_JS_URL),
    ),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Argentina's Sistema Nacional de Información Hídrica (SNIH, "
    "https://snih.hidricosargentina.gob.ar/), published by the Subsecretaría de Recursos Hídricos de la Nación "
    "(SsRH; referred to as Secretaría de Infraestructura y Política Hídrica, SIPH, in Terminos.aspx and "
    "2017-2019 publications), reused under SNIH Términos y condiciones de uso (Terminos.aspx, Sections 4 and 7). "
    "RivRetrieve retains the 778 distinct stations carrying at least one in-scope parameter association "
    "(excluding two synthetic Red=99 stub duplicate rows on 13050 and 13339 and seven coordinate-less orphan "
    "associations) from the 2026-12-18 listing snapshot and negates SNIH's positive-stored Latitud/Longitud to "
    "southern/western hemisphere EPSG:4326 decimal degrees per Script/Mapa.js. Core and extra columns preserve "
    "verbatim SNIH field names and official lookup labels from leerListaRedes, leerListaSistemas, "
    "leerListaCuencas, and Script/Filtros.js listaProvincias. Agency values are preserved verbatim without "
    "filtering, including Rio='NA' (2 stations), Area=-999 (274 stations), Area=0 (97 stations), "
    "Area=10200000 km² (station 12622), Cota=-999 (107 stations), Cota=-99 (station 13413), Cota=0 (39 stations), "
    "Alta=1901-01-01 (2 stations), and Baja=2200-12-31 (SNIH's open/active station sentinel on 585 stations). "
    "Area (km²) and Cota (m, ALTITUD msnm; vertical datum unset because SistemaCota uses unlabelled numeric codes) "
    "units come from SNIH's Publicaciones Hidrometeorológicas station sheets (QMM_3050.pdf, QMM_0604.pdf). "
    "CeroEscala and SistemaCota are withheld. Operational fields Tipo, Transmision, and Baja reflect the "
    "2026-12-18 snapshot and are informational only."
)

LEER_ESTACIONES_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Descripcion",
        "String",
        core_column="station_name",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="Station name published by SNIH.",
        reference_url=_FILTROS_URL,
    ),
    StationMetadataField(
        "Rio",
        "String",
        core_column="water_body_name",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="Watercourse name published by SNIH (literal 'NA' on stations 12627 and 282338 is preserved verbatim).",
        reference_url=_FILTROS_URL,
    ),
    StationMetadataField(
        "Area",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km²",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        support_facts=("source.station.area_and_elevation_units",),
        description=(
            "Contributing catchment area in square kilometres per SNIH Publicaciones Hidrometeorológicas "
            "station sheets; agency values -999 (274 stations), 0 (97 stations), and outlier 10200000 km² "
            "(station 12622) are preserved verbatim."
        ),
        reference_url=_MET_EST_HID_URL,
    ),
    StationMetadataField(
        "Cota",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        support_facts=("source.station.area_and_elevation_units",),
        description=(
            "Station altitude in metres (ALTITUD msnm per SNIH station sheets; vertical datum unset because "
            "SistemaCota uses unlabelled numeric codes); agency values -999 (107 stations), -99 (station 13413), "
            "and 0 (39 stations) are preserved verbatim."
        ),
        reference_url=_MET_EST_HID_URL,
    ),
    StationMetadataField(
        "Red",
        "Int64",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="SNIH contributing hydrological network code, paired with snih_leer_lista_redes.Descripcion.",
        reference_url=_FILTROS_URL,
    ),
    StationMetadataField(
        "Provincia",
        "Int64",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="SNIH Argentine province code (1 to 23), paired with snih_filtros_js_provincias.Nombre.",
        reference_url=_FILTROS_JS_URL,
    ),
    StationMetadataField(
        "Sistema",
        "Int64",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="SNIH hydrological system code, paired with snih_leer_lista_sistemas.Descripcion.",
        reference_url=_FILTROS_URL,
    ),
    StationMetadataField(
        "Cuenca",
        "Int64",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description=(
            "SNIH hydrological basin code, paired with snih_leer_lista_cuencas.Nombre "
            "(-1 on 4 stations and 0 on 1 station are unset)."
        ),
        reference_url=_FILTROS_URL,
    ),
    StationMetadataField(
        "Subcuenca",
        "String",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="Sub-basin name published by SNIH (non-empty placeholders such as '--', '-', and 'S/D' preserved verbatim).",
        reference_url=_FILTROS_URL,
    ),
    StationMetadataField(
        "AfluenteDe",
        "String",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="Receiving watercourse or tributary-of name published by SNIH.",
        reference_url=_FILTROS_URL,
    ),
    StationMetadataField(
        "Departamento",
        "String",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="Argentine administrative department name published by SNIH.",
        reference_url=_FILTROS_URL,
    ),
    StationMetadataField(
        "Poblado",
        "String",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="Nearest town or settlement name published by SNIH.",
        reference_url=_FILTROS_URL,
    ),
    StationMetadataField(
        "Lugar",
        "String",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="Site or landmark location label published by SNIH and shown in map popups and QMM station sheets.",
        reference_url=_MAPA_JS_URL,
    ),
    StationMetadataField(
        "MesHidrologico",
        "Int64",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description=(
            "Starting calendar month (1 to 12) of the station's hydrological year (año hidrológico), "
            "used to stamp annual discharge extrema (codes 105 and 106)."
        ),
        reference_url=_MET_EST_HID_URL,
    ),
    StationMetadataField(
        "Tipo",
        "String",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description=(
            "Station parameter-class letter codes as of the 2026-12-18 listing snapshot (informational only): "
            "H (Hidrométrico), M (Meteorológico), G (Geohidrométrico), A (Calidad de Agua), N (Nivométrico)."
        ),
        reference_url=_MUESTRADATOS_JS_URL,
    ),
    StationMetadataField(
        "Transmision",
        "String",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description=(
            "Data transmission mode code as of the 2026-12-18 listing snapshot (informational only): "
            "T (telemetric), M (manual), A (automatic); M and A are grouped as conventional in the SNIH portal."
        ),
        reference_url=_FILTROS_JS_URL,
    ),
    StationMetadataField(
        "Alta",
        "Date",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description="Station opening or registration calendar date parsed from SNIH /Date(<epoch_ms>)/ (2 stations carry 1901-01-01).",
        reference_url=_FILTROS_URL,
    ),
    StationMetadataField(
        "Baja",
        "Date",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        description=(
            "Station deactivation calendar date as of the 2026-12-18 listing snapshot (informational only); "
            "2200-12-31 is SNIH's open/active sentinel (585 active, 193 inactive from 1943-09-30 to 2023-06-07)."
        ),
        reference_url=_MAPA_JS_URL,
    ),
)

LEER_LISTA_REDES_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Descripcion",
        "String",
        source_scope="snih_leer_lista_redes",
        source_facts=("source.station.leer_lista_redes",),
        description="Official SNIH contributing network name from Filtros.aspx/leerListaRedes joined on Red == Codigo.",
        reference_url=_FILTROS_URL,
    ),
)

LEER_LISTA_SISTEMAS_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Descripcion",
        "String",
        source_scope="snih_leer_lista_sistemas",
        source_facts=("source.station.leer_lista_sistemas",),
        description="Official SNIH hydrological system name from Filtros.aspx/leerListaSistemas joined on Sistema == Codigo.",
        reference_url=_FILTROS_URL,
    ),
)

LEER_LISTA_CUENCAS_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Nombre",
        "String",
        source_scope="snih_leer_lista_cuencas",
        source_facts=("source.station.leer_lista_cuencas",),
        description=(
            "Official SNIH hydrological basin name from Filtros.aspx/leerListaCuencas joined on Cuenca == Codigo "
            "(null on 5 Sistema=20 stations with unset Cuenca codes -1 or 0)."
        ),
        reference_url=_FILTROS_URL,
    ),
)

FILTROS_JS_PROVINCIAS_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Nombre",
        "String",
        source_scope="snih_filtros_js_provincias",
        source_facts=("source.station.filtros_js_provincias",),
        description="Official Argentine province name from Script/Filtros.js listaProvincias joined on Provincia == Codigo.",
        reference_url=_FILTROS_JS_URL,
    ),
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    *LEER_ESTACIONES_METADATA_FIELDS,
    *LEER_LISTA_REDES_METADATA_FIELDS,
    *LEER_LISTA_SISTEMAS_METADATA_FIELDS,
    *LEER_LISTA_CUENCAS_METADATA_FIELDS,
    *FILTROS_JS_PROVINCIAS_METADATA_FIELDS,
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "ar-snih-leer-estaciones",
    "ar-snih-leer-lista-redes",
    "ar-snih-leer-lista-sistemas",
    "ar-snih-leer-lista-cuencas",
    "ar-snih-crs-js",
    "ar-snih-leer-lista-asociaciones",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.leer_estaciones",
        "source.station.leer_lista_redes",
        "source.station.leer_lista_sistemas",
        "source.station.leer_lista_cuencas",
        "source.station.filtros_js_provincias",
        "source.station.leer_lista_asociaciones",
    ),
    "product": (
        "source.product.codigos_medicion",
        "source.product.temporal_semantics",
        "source.product.stage_gauge_zero",
        "source.product.muestradatos_js",
    ),
    "station_product": (
        "source.station.leer_estaciones",
        "source.station.leer_lista_asociaciones",
        "source.product.codigos_medicion",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer=(
        "Subsecretaría de Recursos Hídricos de la Nación (SsRH; named Secretaría de Infraestructura y "
        "Política Hídrica, SIPH, in Terminos.aspx)"
    ),
    operator="Sistema Nacional de Información Hídrica (SNIH, https://snih.hidricosargentina.gob.ar/)",
    evidence_description="Selected official SNIH catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.crs_epsg4326",
        "source.station.area_and_elevation_units",
        "source.station_product.associations",
        "source.provider.terms",
        "source.provider.attribution",
    ),
    required_statements=(
        StatementRequirement("terms", require_fact=False),
        StatementRequirement("citation", require_fact=False),
    ),
    pre_carrier_completions=(
        CanonicalCompletion(
            facts=("station.crs",),
            transformation=Transformation(
                name=(
                    "Positive-stored SNIH Latitud/Longitud negated to EPSG:4326 per Script/Mapa.js "
                    "and corroborated against ar_ina EPSG:4326 (median 0.000 m across 457 matched gauges)"
                ),
                external_inputs=(
                    ExternalFactReference(source_id=str(PROVIDER_ID), fact="source.station.crs_epsg4326"),
                ),
            ),
            fact_group=f"canonical_{PROVIDER_ID}_crs",
        ),
    ),
    carrier_transformation_name="SNIH source facts to canonical {carrier}",
    terms_transformation_name=(
        "SNIH Términos y condiciones de uso (Terminos.aspx, Sections 4 and 7; custom permissive open-data "
        "licence with mandatory attribution and last-update date; short licence identifier unset)"
    ),
    terms_fallback_facts=("source.provider.terms", "source.provider.attribution"),
    provider_transformation_name="RivRetrieve Argentina SNIH identity and live capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official SNIH source evidence and derived native table to catalogue facts."""
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}
CATALOGUE_BUILD_DECLARATIONS = (
    (f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py", "project_station_metadata"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "AR_SNIH_OBSERVATION_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "AR_SNIH_SERIES_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_series"),
)
