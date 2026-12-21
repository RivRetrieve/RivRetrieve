"""Argentina INA Alerta5 source declarations for offline hydrometric station discovery."""

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogue_origins import (
    Authored,
    AuthoredValue,
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

CRS_EVIDENCE_URL = "https://alerta.ina.gob.ar/a5/secciones/mapa/puntual"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue("ar_ina")),
    "station_id": Field(NativeColumn("id")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_EVIDENCE_URL)),
}

STATION_METADATA_NOTICE = (
    "Station metadata is published under Creative Commons Atribución 4.0 Internacional by the "
    "Instituto Nacional del Agua (INA) via Argentina.gob.ar. Source station and water-body names "
    "remain unchanged; this metadata projection is produced by RivRetrieve."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField("nombre", "String", core_column="station_name"),
    StationMetadataField("rio", "String", core_column="water_body_name"),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "ar-ina-estaciones-snapshot",
    "ar-ina-series-catalogue",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.estaciones_registry",
        "source.station.series_embedded_estacion",
        "source.station.openapi_estacion_schema",
        "source.station.documented_crs",
    ),
    "product": (
        "source.product.variables_unidades_procedimientos",
        "source.product.observation_temporal_semantics",
        "source.product.series_meaning_witnesses",
        "source.station_product.series_associations",
        "source.station.cero_ign_definition",
    ),
    "station_product": (
        "source.station.estaciones_registry",
        "source.station.series_embedded_estacion",
        "source.station_product.series_associations",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id="ar_ina",
    issuer="Instituto Nacional del Agua (INA)",
    operator="Sistema de Información Hidrológica (Alerta5)",
    evidence_description="Selected official INA Alerta5 catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=("source.provider.license",),
    required_statements=(StatementRequirement("license", require_fact=True),),
    carrier_transformation_name="INA Alerta5 source facts to canonical {carrier}; unestablished temporal meanings remain unknown",
    terms_transformation_name="Selected Argentina.gob.ar CC BY 4.0 license statement; unestablished citation remains null",
    provider_transformation_name="RivRetrieve Argentina INA Alerta5 identity and live observation capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official INA Alerta5 source evidence and derived native table to catalogue facts.

    Acquisitions and exact statements come from the verified selection. Unestablished
    temporal meanings (such as Continuous slotted stage statistics and pre-2009 DST
    fixed day offsets) and record bounds remain unknown in canonical catalogue tables;
    unestablished citation wording remains null.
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
    ("maintenance/catalogue/ar_ina/official/selection.json", None),
    ("maintenance/catalogue/ar_ina/station_metadata.json", None),
    ("src/rivretrieve/_internal/providers/ar_ina/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/ar_ina/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/ar_ina/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/ar_ina/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/ar_ina/generate_catalogue.py", "read_catalogue_sources"),
    ("src/rivretrieve/_internal/providers/ar_ina/series.py", "source_series"),
)
