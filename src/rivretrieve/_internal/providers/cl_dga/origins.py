"""Chile DGA source declarations for offline river station discovery."""

from __future__ import annotations

import re
from collections.abc import Mapping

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
    FieldConversion,
    NativeColumn,
    Withheld,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    CanonicalCompletion,
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

_UNSIGNED_DMS_7 = re.compile(r"\d{7}")

MOP_TERMS_TEXT = (
    "Siempre que no sea para fines comerciales, el MOP autoriza la reproducción de los contenidos de este sitio, "
    "citando en forma clara su procedencia. Si se desea hacer dicha referencia en materiales promocionales u otros "
    "medios, se podrá hacer sólo con el permiso por escrito de parte del Ministerio de Obras Públicas, lo cual debe "
    "solicitarse en Contáctenos o a través de la Oficina de Información, Reclamos y Sugerencias (OIRS)."
)

DGA_CITATION = (
    "Dirección General de Aguas (DGA), Ministerio de Obras Públicas (MOP), Chile — "
    "Estadística Hidrométrica (https://mapas2.mop.gob.cl/); "
    "condiciones de uso: https://www.mop.gob.cl/condiciones-de-uso/"
)


def unsigned_dms_coordinate(value: object, canonical_column: str) -> float:
    """Convert DGA's 7-digit unsigned DDDMMSS string to signed decimal degrees.

    DGA publishes magnitudes without hemisphere sign across Chilean stations
    (southern latitude and western longitude). Seven verified stations carry
    ``seconds == 60`` across both historical ZIPs and ``Informe Nacional``,
    which evaluates to the exact 1-minute carry matching ``mapas2`` JSON.
    """
    if canonical_column not in {"latitude", "longitude"}:
        raise ValueError("Chile DMS conversion is only defined for latitude and longitude")
    if not isinstance(value, str) or _UNSIGNED_DMS_7.fullmatch(value) is None:
        raise ValueError("Chile DMS coordinate must be a 7-digit DDDMMSS string")
    degrees = int(value[:3])
    minutes = int(value[3:5])
    seconds = int(value[5:7])
    if minutes >= 60 or seconds > 60:
        raise ValueError(f"Chile DMS coordinate has out-of-range minutes or seconds: {value!r}")
    magnitude = degrees + minutes / 60.0 + seconds / 3600.0
    if canonical_column == "latitude":
        if not 15.0 <= magnitude <= 57.0:
            raise ValueError(f"Chile latitude outside Chilean bounds: {value!r}")
        return -magnitude
    if not 65.0 <= magnitude <= 110.0:
        raise ValueError(f"Chile longitude outside Chilean bounds: {value!r}")
    return -magnitude


class ChileUnsignedDmsConversion(FieldConversion):
    """Apply Chile's southern and western signs to DGA's unsigned 7-digit DDDMMSS fields."""

    __slots__ = ()

    @property
    def name(self) -> ConversionName:
        return ConversionName(f"{PROVIDER_ID}.unsigned_dms")

    def apply(
        self,
        canonical_column: str,
        native_column: NativeColumn,
        native_row: Mapping[str, object],
    ) -> object:
        expected_native_column = {"latitude": "LAT", "longitude": "LONG"}.get(canonical_column)
        if expected_native_column is None:
            raise ValueError("Chile DMS conversion is only defined for coordinates")
        if native_column != expected_native_column:
            raise ValueError(f"Chile {canonical_column} conversion requires native field {expected_native_column!r}")
        return unsigned_dms_coordinate(native_row[str(native_column)], canonical_column)


STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("CODIGO ESTACION")),
    "latitude": Field(NativeColumn("LAT"), ChileUnsignedDmsConversion()),
    "longitude": Field(NativeColumn("LONG"), ChileUnsignedDmsConversion()),
    "crs": Withheld(),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Chile's Dirección General de Aguas (DGA), Ministerio de Obras Públicas (MOP), "
    "published via Estadística Hidrométrica (https://mapas2.mop.gob.cl/). Packaged catalogues and station "
    "metadata are excluded from RivRetrieve's MIT software licence; source material remains governed by MOP "
    "terms (https://www.mop.gob.cl/condiciones-de-uso/), which authorize non-commercial reproduction with clear "
    "citation and may require written permission for commercial reuse, while a dataset-specific open licence "
    "remains unestablished. Source station metadata values and elevations are preserved without hydrological "
    "interpretation; ALTITUD=0 placeholders are withheld as null and vertical datum remains unknown. "
    "Processing and projection: RivRetrieve."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "NOMBRE ESTACION",
        "String",
        core_column="station_name",
        source_scope="mapas2_historico",
        source_facts=("source.station.zip_metadata",),
    ),
    StationMetadataField(
        "ALTITUD",
        "Int64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="mapas2_historico",
        source_facts=("source.station.zip_metadata",),
        support_facts=("source.station.altitud_unit",),
    ),
    StationMetadataField(
        "COD_REGION",
        "String",
        source_scope="mapas2_historico",
        source_facts=("source.station.zip_metadata",),
    ),
    StationMetadataField(
        "REGION",
        "String",
        source_scope="mapas2_historico",
        source_facts=("source.station.zip_metadata",),
    ),
    StationMetadataField(
        "COMUNA",
        "String",
        source_scope="mapas2_historico",
        source_facts=("source.station.zip_metadata",),
    ),
    StationMetadataField(
        "Cuenca",
        "String",
        source_scope="informe_nacional",
        source_facts=("source.station.supporting_reconciliation",),
    ),
    StationMetadataField(
        "SubCuenca",
        "String",
        source_scope="informe_nacional",
        source_facts=("source.station.supporting_reconciliation",),
    ),
    StationMetadataField(
        "SubSubCuenca",
        "String",
        source_scope="informe_nacional",
        source_facts=("source.station.supporting_reconciliation",),
    ),
    StationMetadataField(
        "Provincia",
        "List(String)",
        source_scope="informe_nacional",
        source_facts=("source.station.supporting_reconciliation",),
    ),
    StationMetadataField(
        "Fecha Instalación",
        "Date",
        source_scope="informe_nacional",
        source_facts=("source.station.supporting_reconciliation",),
    ),
    StationMetadataField(
        "Tipo de Estación",
        "String",
        source_scope="informe_nacional",
        source_facts=("source.station.supporting_reconciliation",),
    ),
    StationMetadataField(
        "estado_estacion",
        "String",
        source_scope="mapas2_visor",
        source_facts=("source.station.mapas2_json",),
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "cl-dga-mapas2-caudal-diario-nacional",
    "cl-dga-mapas2-caudal-medio-mensual-nacional",
    "cl-dga-mapas2-home",
    "cl-dga-informe-nacional-2026-09",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.zip_metadata",
        "source.station.supporting_reconciliation",
    ),
    "product": (
        "source.product.daily_discharge_zip",
        "source.product.monthly_discharge_zip",
    ),
    "station_product": (
        "source.product.daily_discharge_zip",
        "source.product.monthly_discharge_zip",
        "source.station.zip_metadata",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Dirección General de Aguas (DGA), Ministerio de Obras Públicas (MOP)",
    operator="Visor de Mapas y Estadística Hidrométrica (mapas2.mop.gob.cl)",
    evidence_description="Selected official DGA/MOP catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.altitud_unit",
        "source.station.mapas2_json",
        "source.provider.terms",
        "source.provider.attribution",
    ),
    required_statements=(StatementRequirement("terms", require_fact=True),),
    forbidden_statement_kinds=("license",),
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
    carrier_transformation_name="DGA source facts to canonical {carrier}; unestablished temporal meanings remain unknown",
    terms_transformation_name="Selected MOP portal terms and DGA attribution; dataset license remains null",
    terms_source_facts=("source.provider.terms", "source.provider.attribution"),
    provider_transformation_name="RivRetrieve Chile DGA identity and bulk observation capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected DGA/MOP source evidence and derived native table to catalogue facts.

    Acquisitions and exact statements come from the verified selection. Unestablished
    horizontal CRS, vertical datum, daily statistic, temporal support, time zone,
    and canonical record bounds remain unknown; ``ProviderInfoCatalog.license``
    remains ``None`` under MOP portal terms.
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "project_station_metadata"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "describe_products"),
)
