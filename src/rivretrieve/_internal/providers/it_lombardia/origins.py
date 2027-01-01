"""Italy (Lombardy) ARPA Lombardia (``it_lombardia``) catalogue origins and provenance declarations."""

from __future__ import annotations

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

from .plugin import PROVIDER_ID

PROVIDER_NAME = "ARPA Lombardia — Servizio IdroNivoMeteoClima"
CRS_SUPPORT = "https://dev.socrata.com/docs/datatypes/point.html"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_SUPPORT)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from ARPA Lombardia — Servizio IdroNivoMeteoClima "
    "(https://www.arpalombardia.it/temi-ambientali/meteo-e-clima/), published on Regione Lombardia "
    "Open Data (https://www.dati.lombardia.it/) via Socrata dataset nf78-nj6b (Stazioni Idro Nivo "
    "Meteorologiche). Datasets in this provider carry two open licences: Creative Commons CC0 1.0 "
    "Universal (nf78-nj6b, validated historical stage archives xubc-puka/gsyu-uxt3/3e8b-w7ay, and "
    "rolling live feed 647i-nhxk) and Italian Open Data License 2.0 (IODL 2.0, requiring attribution "
    "to ARPA Lombardia on validated historical discharge archives 3iu8-z7xf/rdbp-83r6/ujnt-2rtf). "
    "RivRetrieve retains all 80 active (storico='N') hydrometric stations (including lake-level and "
    "cross-border Po-basin gauges), maps nomestazione to station_name, exposes provincia and "
    "extra-only quota (unit and vertical datum not declared in ARPA Lombardia metadata), and leaves "
    "water_body_name and drainage_area_km2 absent."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "nomestazione",
        "String",
        core_column="station_name",
        source_scope="nf78_nj6b",
        source_facts=("source.catalogue.nf78_nj6b",),
    ),
    StationMetadataField(
        "provincia",
        "String",
        source_scope="nf78_nj6b",
        source_facts=("source.catalogue.nf78_nj6b",),
    ),
    StationMetadataField(
        "quota",
        "Float64",
        source_scope="nf78_nj6b",
        source_facts=("source.catalogue.nf78_nj6b",),
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "acq_lombardia_catalogue",
    "acq_lombardia_archive_membership",
    "acq_lombardia_live_membership",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.catalogue.nf78_nj6b",
        "source.station.crs_epsg4326",
    ),
    "product": (
        "source.catalogue.nf78_nj6b",
        "source.product.archive_views",
        "source.product.live_647i_nhxk",
        "source.series.codici_qualita",
        "source.series.semantic_witnesses",
    ),
    "station_product": (
        "source.catalogue.nf78_nj6b",
        "source.station_product.archive_membership",
        "source.station_product.live_membership",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="ARPA Lombardia",
    operator="Regione Lombardia Open Data (dati.lombardia.it)",
    evidence_description="Selected official ARPA Lombardia / Regione Lombardia recording from {source_url}",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.provider.terms_cc0",
        "source.provider.terms_cc0_legalcode",
        "source.provider.terms_iodl_view",
        "source.provider.terms_iodl",
        "source.provider.terms_portal",
    ),
    terms_source_facts=(
        "source.provider.terms_cc0",
        "source.provider.terms_cc0_legalcode",
        "source.provider.terms_iodl_view",
        "source.provider.terms_iodl",
        "source.provider.terms_portal",
    ),
    required_statements=(StatementRequirement("terms", require_fact=True),),
    forbidden_statement_kinds=("license", "citation"),
    carrier_transformation_name=(
        f"RivRetrieve {PROVIDER_ID} {{carrier}} catalogue derivation; "
        "unestablished archive statistic, stage vertical datum, and mixed-cadence frequency remain source-silent or unknown"
    ),
    terms_transformation_name=(
        "Selected ARPA Lombardia / Regione Lombardia mixed CC0 1.0 and IODL 2.0 dataset terms statements"
    ),
    provider_transformation_name=f"RivRetrieve {PROVIDER_ID} identity and offline catalogue capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official ARPA Lombardia evidence and derived native table to catalogue facts."""
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}

CATALOGUE_BUILD_DECLARATIONS: tuple[tuple[str, str | None], ...] = (
    (f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "SERIES_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "product_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_descriptions"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)

__all__ = [
    "CATALOGUE_BUILD_DECLARATIONS",
    "CATALOGUE_SUPPORTING_INPUTS",
    "CRS_SUPPORT",
    "NATIVE_TABLE_ACQUISITION_IDS",
    "PROVIDER_ID",
    "PROVIDER_NAME",
    "STATION_CATALOGUE_ORIGINS",
    "STATION_METADATA_FIELDS",
    "STATION_METADATA_NOTICE",
    "build_acquisition_provenance",
]
