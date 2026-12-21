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

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue("co_ideam")),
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

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Nombre",
        "String",
        core_column="station_name",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
    ),
    StationMetadataField(
        "Corriente",
        "String",
        core_column="water_body_name",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
    ),
    StationMetadataField(
        "Altitud",
        "String",
        source_scope="catalogo_estaciones",
        source_facts=("source.station.catalogo_registry",),
        support_facts=("source.station.altitud_field_context",),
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
    provider_id="co_ideam",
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
            source_id="co_ideam",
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
                external_inputs=(ExternalFactReference(source_id="co_ideam", fact="source.station.crs"),),
            ),
            fact_group="canonical_co_ideam_crs",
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
    ("maintenance/catalogue/co_ideam/official/selection.json", None),
    ("maintenance/catalogue/co_ideam/station_metadata.json", None),
    ("src/rivretrieve/_internal/providers/co_ideam/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/co_ideam/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/co_ideam/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/co_ideam/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/co_ideam/generate_catalogue.py", "read_catalogue_sources"),
    ("src/rivretrieve/_internal/providers/co_ideam/series.py", "source_series"),
)
