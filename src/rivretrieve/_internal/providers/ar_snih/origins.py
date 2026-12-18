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
from rivretrieve._internal.catalogues.station_metadata import MetadataField

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue("ar_snih")),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude"), FloatConversion()),
    "longitude": Field(NativeColumn("longitude"), FloatConversion()),
    "crs": Documented(
        DocumentedValue("EPSG:4326"),
        Evidence("https://snih.hidricosargentina.gob.ar/Script/Mapa.js"),
    ),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Argentina's Sistema Nacional de Información Hídrica (SNIH, "
    "https://snih.hidricosargentina.gob.ar/), published by the Subsecretaría de Recursos Hídricos de la Nación "
    "(SsRH; referred to as Secretaría de Infraestructura y Política Hídrica, SIPH, in Terminos.aspx and "
    "2017-2019 publications), reused under SNIH Términos y condiciones de uso (Terminos.aspx, Sections 4 and 7). "
    "RivRetrieve retains the 778 distinct stations carrying at least one in-scope parameter association "
    "(excluding two synthetic Red=99 stub duplicate rows on 13050 and 13339 and seven coordinate-less orphan "
    "associations), negates SNIH's positive-stored Latitud/Longitud to southern/western hemisphere EPSG:4326 "
    "decimal degrees per Script/Mapa.js, sets 'NA' Rio placeholders to null, maps non-positive Area (-999, 0) "
    "and Cota (-999, -99, 0) placeholders to null, and withholds CeroEscala (gauge-zero height, not station "
    "elevation). Area (km²) and Cota (m, ALTITUD msnm; specific vertical datum left unknown because SistemaCota "
    "uses unlabelled numeric codes) units are taken from SNIH's official Publicaciones Hidrometeorológicas "
    "station sheets (QMM_3050.pdf, QMM_0604.pdf)."
)

STATION_METADATA_FIELDS: tuple[MetadataField, ...] = (
    MetadataField(
        "station_name",
        "station_name",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
    ),
    MetadataField(
        "water_body_name",
        "river_name",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
    ),
    MetadataField(
        "drainage_area",
        "area_km2",
        "km²",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        support_facts=("source.station.area_and_elevation_units",),
    ),
    MetadataField(
        "elevation",
        "cota_m",
        "m",
        source_scope="snih_leer_estaciones",
        source_facts=("source.station.leer_estaciones",),
        support_facts=("source.station.area_and_elevation_units",),
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "ar-snih-leer-estaciones",
    "ar-snih-leer-lista-redes",
    "ar-snih-leer-lista-asociaciones",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.leer_estaciones",
        "source.station.leer_lista_redes",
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
    provider_id="ar_snih",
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
                external_inputs=(ExternalFactReference(source_id="ar_snih", fact="source.station.crs_epsg4326"),),
            ),
            fact_group="canonical_ar_snih_crs",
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
    ("maintenance/catalogue/ar_snih/official/selection.json", None),
    ("src/rivretrieve/_internal/providers/ar_snih/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/ar_snih/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/ar_snih/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/ar_snih/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/ar_snih/generate_catalogue.py", "read_catalogue_sources"),
    ("src/rivretrieve/_internal/providers/ar_snih/annotations.py", "AR_SNIH_OBSERVATION_SCHEMA"),
    ("src/rivretrieve/_internal/providers/ar_snih/annotations.py", "AR_SNIH_SERIES_SCHEMA"),
    ("src/rivretrieve/_internal/providers/ar_snih/series.py", "PRODUCT_SPECS"),
    ("src/rivretrieve/_internal/providers/ar_snih/series.py", "physical_facts"),
    ("src/rivretrieve/_internal/providers/ar_snih/series.py", "source_series"),
)
