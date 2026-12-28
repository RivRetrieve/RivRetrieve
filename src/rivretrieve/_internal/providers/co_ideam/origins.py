"""Colombia IDEAM source declarations for offline river station discovery."""

from rivretrieve._internal.acquisition_provenance import (
    AbsenceMarkerValue,
    AcquisitionProvenance,
    AcquisitionRecord,
    ExternalFactReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
    Transformation,
    WithheldFact,
)
from rivretrieve._internal.catalogue_origins import (
    Authored,
    AuthoredValue,
    Field,
    FloatConversion,
    NativeColumn,
    Withheld,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    CanonicalCompletion,
    SelectedAcquisitionProvenanceSpec,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("Codigo")),
    "latitude": Field(NativeColumn("Latitud"), FloatConversion()),
    "longitude": Field(NativeColumn("Longitud"), FloatConversion()),
    "crs": Withheld(),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Colombia's Instituto de Hidrología, Meteorología y Estudios Ambientales (IDEAM), "
    "distributed through the IDEAM Open Data Cloud Object Store (https://datos.ideam.gov.co/s3-estacionesideam/) "
    "and Datos Abiertos Colombia (https://www.datos.gov.co/). This RivRetrieve projection is distributed under "
    "Creative Commons Attribution-ShareAlike 4.0 International (https://creativecommons.org/licenses/by-sa/4.0/). "
    "RivRetrieve selected the declared source fields and encoded their values and absence states; source names "
    "and elevations remain unchanged. Processing and publication of this projection: RivRetrieve."
)

_CATALOGO_REFERENCE_URL = (
    "https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu"
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Nombre",
        "String",
        core_column="station_name",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Station name in the IDEAM national station catalogue.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Corriente",
        "String",
        core_column="water_body_name",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Watercourse on which the station is located.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Altitud",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        support_facts=("source.station.altitud_field_context",),
        description="Reported height above sea level of the measurement station; unit and datum are not declared.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Categoria",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Station category according to its measurement class.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Tecnologia",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Measurement technology (conventional, automatic with telemetry, or automatic without telemetry).",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Estado",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Operational status of the measurement station.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Fecha_instalacion",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Installation timestamp or date string of the monitoring station.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Fecha_suspension",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Suspension timestamp or date string when the station was suspended.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Departamento",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Department where the station is located.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Municipio",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Municipality where the station is located.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Area_Operativa",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="IDEAM operational area.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Area_Hidrografica",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Hydrographic area where the station is located.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Zona_Hidrografica",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Hydrographic zone where the station is located.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Subzona_Hidrografica",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Hydrographic subzone where the station is located.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Entidad",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        description="Entity owning the station.",
        reference_url=_CATALOGO_REFERENCE_URL,
    ),
    StationMetadataField(
        "Red",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
    ),
    StationMetadataField(
        "Subred",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "co-ideam-s3-catalogo-estaciones",
    "co-ideam-s3-catalogo-variables",
    "co-ideam-s3-historicos-listings",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.catalogo_registry",
        "source.station_product.s3_prefix_listings",
    ),
    "product": (
        "source.product.variables_catalogue",
        "source.station_product.s3_prefix_listings",
        "source.product.datosgov_series_definitions",
        "source.product.ideam_hydrological_manuals",
        "source.product.s3_observation_witnesses",
    ),
    "station_product": (
        "source.station.catalogo_registry",
        "source.station_product.s3_prefix_listings",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Instituto de Hidrología, Meteorología y Estudios Ambientales (IDEAM)",
    operator="Datos Abiertos IDEAM",
    evidence_description="Selected official IDEAM catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.altitud_field_context",
        "source.provider.license",
        "source.provider.citation",
        "source.provider.terms_series",
    ),
    withheld_facts=(
        WithheldFact(
            fact_group="unestablished_station_crs",
            source_id=str(PROVIDER_ID),
            facts=("source.station.crs",),
            reason="no_acquisition_record_established",
        ),
    ),
    pre_carrier_completions=(
        CanonicalCompletion(
            facts=("station.crs",),
            transformation=Transformation(
                name="Unestablished source CRS remains unknown",
                kind="absence_marker",
                marker_value=AbsenceMarkerValue.UNKNOWN,
                external_inputs=(ExternalFactReference(source_id=str(PROVIDER_ID), fact="source.station.crs"),),
            ),
            fact_group=f"canonical_{PROVIDER_ID}_crs",
        ),
    ),
    carrier_transformation_name="IDEAM source facts to canonical {carrier}; unestablished temporal meanings remain unknown",
    terms_transformation_name="Selected Datos Abiertos Colombia CC BY-SA 4.0 license and IDEAM attribution",
    provider_transformation_name="RivRetrieve Colombia IDEAM identity and live observation capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official IDEAM source evidence and derived native table to catalogue facts.

    Acquisitions and exact statements come from the verified selection. Unestablished
    CRS, sub-daily cadence, temporal support, time zone, vertical datum, and record
    bounds remain unknown in canonical catalogue products.
    """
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_series"),
)
