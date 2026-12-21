"""SENAMHI source declarations for offline station discovery."""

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
    ConversionName,
    Field,
    NativeColumn,
    NullableFloatConversion,
    Withheld,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    CanonicalCompletion,
    SelectedAcquisitionProvenanceSpec,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

_NULLABLE_COORDINATE = NullableFloatConversion(ConversionName("float"), allow_none=True, allow_blank=False)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue("pe_senamhi")),
    "station_id": Field(NativeColumn("stationId")),
    "latitude": Field(NativeColumn("latitude"), _NULLABLE_COORDINATE),
    "longitude": Field(NativeColumn("longitude"), _NULLABLE_COORDINATE),
    "crs": Withheld(),
}
STATION_METADATA_NOTICE = (
    "Información recopilada y trabajada por el Servicio Nacional de Meteorología e Hidrología del Perú. "
    "El uso que se le da a esta información es de mi (nuestra) entera responsabilidad."
)

_SENAMHI_CATALOG_DOC_URL = "https://servicios.senamhi.gob.pe/api/management/catalog"

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="Station name in the SENAMHI station registry.",
        reference_url=_SENAMHI_CATALOG_DOC_URL,
    ),
    StationMetadataField(
        "altitude",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        support_facts=("source.station.altitude_unit",),
        description="Station elevation in metres in the SENAMHI station registry (vertical datum unspecified).",
        reference_url=_SENAMHI_CATALOG_DOC_URL,
    ),
    StationMetadataField(
        "legacyStationId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "typeId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="SENAMHI station type code (for example H for hydrological, M for meteorological).",
        reference_url=_SENAMHI_CATALOG_DOC_URL,
    ),
    StationMetadataField(
        "typeDescription",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "categoryId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "categoryDescription",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "categoryAbbreviation",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "conditionId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="Operational condition code of the station in the SENAMHI catalog.",
        reference_url=_SENAMHI_CATALOG_DOC_URL,
    ),
    StationMetadataField(
        "subTypeId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="SENAMHI station subtype code (A for automatic, C for conventional).",
        reference_url=_SENAMHI_CATALOG_DOC_URL,
    ),
    StationMetadataField(
        "subTypeDescription",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "classId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="Equipment class code in the SENAMHI station catalog.",
        reference_url=_SENAMHI_CATALOG_DOC_URL,
    ),
    StationMetadataField(
        "receptionTypeId",
        "Int64",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "receptionTypeDescription",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "departmentId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "provinceId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "districtId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
    ),
    StationMetadataField(
        "zonalDirectionId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="SENAMHI regional zonal directorate identifier.",
        reference_url=_SENAMHI_CATALOG_DOC_URL,
    ),
    StationMetadataField(
        "waterBody",
        "String",
        core_column="water_body_name",
        source_scope="phisis_detail",
        source_facts=("source.station.phisis_detail",),
    ),
    StationMetadataField(
        "waterBodyType",
        "String",
        source_scope="phisis_detail",
        source_facts=("source.station.phisis_detail",),
    ),
    StationMetadataField(
        "levelType",
        "String",
        source_scope="phisis_detail",
        source_facts=("source.station.phisis_detail",),
    ),
    StationMetadataField(
        "automaticCode",
        "String",
        source_scope="phisis_detail",
        source_facts=("source.station.phisis_detail",),
    ),
    StationMetadataField(
        "conventionalCode",
        "String",
        source_scope="phisis_detail",
        source_facts=("source.station.phisis_detail",),
    ),
)


_CATALOGUE_SOURCE_FACTS = {
    "station": ("source.station.registry", "source.station.phisis_detail"),
    "product": ("source.station_product.associations", "source.series.frequency"),
    "station_product": ("source.station_product.associations", "source.station_product.inventory_support"),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id="pe_senamhi",
    issuer="Servicio Nacional de Meteorología e Hidrología del Perú (SENAMHI)",
    evidence_description="Selected SENAMHI catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.altitude_unit",
        "source.provider.terms",
        "source.provider.attribution",
        "source.series.fields",
    ),
    withheld_facts=(
        WithheldFact(
            fact_group="unestablished_station_crs",
            source_id="pe_senamhi",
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
                external_inputs=(ExternalFactReference(source_id="pe_senamhi", fact="source.station.crs"),),
            ),
            fact_group="canonical_senamhi_crs",
        ),
    ),
    fact_group_prefix="canonical_senamhi",
    carrier_transformation_name="SENAMHI source facts to canonical {carrier}; unsupported meanings remain unknown",
    terms_transformation_name="Selected SENAMHI attribution; no inferred license",
    terms_source_facts=("source.provider.terms", "source.provider.attribution"),
    provider_transformation_name="RivRetrieve SENAMHI identity and live observation capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind original source evidence and a retained derivative to catalogue facts.

    Acquisitions and exact statements come from the verified selection. Unknown
    CRS, temporal support and record bounds remain unknown in canonical output.
    """
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


CATALOGUE_SUPPORTING_INPUTS = {}
CATALOGUE_BUILD_DECLARATIONS = (
    ("maintenance/catalogue/pe_senamhi/official/selection.json", None),
    ("maintenance/catalogue/pe_senamhi/station_metadata.json", None),
    ("src/rivretrieve/_internal/providers/pe_senamhi/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/pe_senamhi/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/pe_senamhi/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/pe_senamhi/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/pe_senamhi/series.py", "series_mappings"),
    ("src/rivretrieve/_internal/providers/pe_senamhi/generate_catalogue.py", "read_catalogue_sources"),
    ("src/rivretrieve/_internal/providers/pe_senamhi/station_metadata.py", "project_station_metadata"),
)
