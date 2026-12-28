"""Spain MITECO & CEDEX Anuario de Aforos (``es_cedex``) catalogue origins and provenance declarations.

Coordinate conversion: CEDEX ``estaf.csv`` publishes projected coordinates
``xetrs89`` / ``yetrs89`` in ETRS89 / UTM zone 30N (``EPSG:25830``; explicitly
documented in ``AnuarioMemoria_2021_2022.pdf`` p. 24 as *"las coordenadas UTM30
para su localización en el Datum ETRS89"*) alongside packed-DMS ``longwgs84`` /
``latwgs84``. Empirical cross-checking across all 1,508 stations proved 38
upstream errors ``> 100 m`` in ``longwgs84``/``latwgs84`` (including dropped
minus signs shifting ``9204`` Matauco 419 km and ``9159`` Huarte 258 km east
into France, and dropped leading zeroes in minutes shifting four gauges by
31–58 km). Following ``si_arso`` precedent, ``longwgs84``/``latwgs84`` are kept
only in ``native.parquet`` for lineage; canonical ``stations.parquet``
coordinates are projected offline via ``PyprojCrsConversion`` from
``EPSG:25830`` to ``EPSG:4326`` (verified to 0.0 m against all 1,440 matched
EStreams gauges and 10/10 exact OpenStreetMap reverse-geocoding hits).
"""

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
    ConstantCrsConversion,
    ConversionName,
    Field,
    NativeColumn,
    PyprojCrsConversion,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

MITECO_TERMS_TEXT = (
    "Esta información se puede usar de modo libre y gratuito siempre que se mencione al "
    "Ministerio para la Transición Ecológica y el Reto Demográfico como autor y propietario "
    "de la información de la siguiente manera: Fuente: «© Ministerio para la Transición "
    "Ecológica y el Reto Demográfico»."
)

MITECO_CITATION_TEXT = "Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico»"

_ETRS89_UTM30_TO_WGS84 = PyprojCrsConversion(
    ConversionName("etrs89_utm30n_to_wgs84"),
    source_crs="EPSG:25830",
    target_crs="EPSG:4326",
    x_column=NativeColumn("xetrs89"),
    y_column=NativeColumn("yetrs89"),
    require_complete_pair=True,
    strict_numeric=True,
)
_ETRS89_UTM30_CRS = ConstantCrsConversion(
    ConversionName("etrs89_utm30n_to_wgs84_crs"),
    crs="EPSG:4326",
    coordinate_columns=(NativeColumn("xetrs89"), NativeColumn("yetrs89")),
    on_missing="unknown",
    require_complete_pair=True,
    strict_numeric=True,
)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("yetrs89"), _ETRS89_UTM30_TO_WGS84),
    "longitude": Field(NativeColumn("xetrs89"), _ETRS89_UTM30_TO_WGS84),
    "crs": Field(NativeColumn("xetrs89"), _ETRS89_UTM30_CRS),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Spain's Anuario de Aforos (edition 2021-2022), co-published by the "
    "Ministerio para la Transición Ecológica y el Reto Demográfico (MITECO) and the Centro de "
    "Estudios Hidrográficos (CEH) del CEDEX (https://ceh.cedex.es/anuarioaforos/), compiling river "
    "gauging stations operated by the 9 Confederaciones Hidrográficas plus Augas de Galicia "
    "(Galicia Costa). MITECO authorizes free reuse with attribution (Fuente: «© Ministerio para la "
    "Transición Ecológica y el Reto Demográfico»); note that CEH's site-wide aviso_legal.htm "
    "carries general website restrictions and CEDEX warns that parts of the portal data are "
    "informative/provisional and subject to later revision. Canonical coordinates are projected "
    "offline from estaf.csv xetrs89/yetrs89 (EPSG:25830 -> EPSG:4326). Core drainage_area_km2 "
    "maps suprest (station catchment area, km²), distinct from river-reach area suprcnc exposed "
    "as an extra column; elevation_m maps alti (m) with no published vertical datum."
)

_CEDEX_TABLES_DOC_URL = (
    "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf"
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "lugar",
        "String",
        core_column="station_name",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        description="Gauging station location name in CEDEX estaf.csv (blank on station 5913).",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "corriente",
        "String",
        core_column="water_body_name",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        description="Watercourse name joined from CEDEX basin lookup table cdr.csv via num_cuenca.",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "suprest",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km²",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        support_facts=("source.station.metadata_units",),
        description="Catchment area draining to the gauging station (Superficie cuenca estación, km²).",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "alti",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        support_facts=("source.station.metadata_units",),
        description="Station elevation in metres (Altitud estación; vertical datum not published).",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "gr_cuenca",
        "String",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        description="Spanish hydrographic demarcation name joined from basin gr_cuenca.csv.",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "munombre",
        "String",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        description="Municipality name joined from basin muni.csv via muni_id.",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "prov_nombre",
        "String",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        description="Province name joined from basin prov.csv via muni.csv.",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "serv",
        "Int64",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        description="Operational status flag in estaf.csv (1 = in service, 0 = historical/discontinued).",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "cod_saih",
        "String",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        description="Co-located SAIH real-time telemetry station code when published in estaf.csv.",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "suprcnc",
        "Float64",
        source_unit="km²",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        support_facts=("source.station.metadata_units",),
        description="Total watercourse catchment area (Superficie cuenca río, km²), distinct from station area suprest.",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "altimax",
        "Float64",
        source_unit="m",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        support_facts=("source.station.metadata_units",),
        description="Maximum catchment elevation in metres (Altitud máxima cuenca; vertical datum not published).",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "comentario",
        "String",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        description="Verbatim CEDEX station commentary (including 8 A 8 hydrological-day notices on 31 stations).",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
    StationMetadataField(
        "observ1",
        "String",
        source_scope="cedex_estaf",
        source_facts=("source.station.estaf_and_lookups",),
        description="Verbatim CEDEX data-quality and revision alert (provisional years, modified records, rating-curve notes).",
        reference_url=_CEDEX_TABLES_DOC_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "es-cedex-catalogue-2026-12-20",
    "es-cedex-afliq-2026-12-20",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.estaf_and_lookups",
        "source.station.crs_etrs89_utm30",
    ),
    "product": ("source.product.afliq_daily_columns",),
    "station_product": (
        "source.station.estaf_and_lookups",
        "source.station_product.afliq_membership",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Ministerio para la Transición Ecológica y el Reto Demográfico (MITECO)",
    operator="Centro de Estudios Hidrográficos (CEH) del CEDEX (ceh.cedex.es)",
    evidence_description="Selected official MITECO / CEH-CEDEX Anuario de Aforos recording from {source_url}",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.metadata_units",
        "source.provider.terms_miteco_ide",
        "source.provider.citation_miteco_ide",
    ),
    terms_source_facts=(
        "source.provider.terms_miteco_ide",
        "source.provider.citation_miteco_ide",
    ),
    required_statements=(
        StatementRequirement("terms", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    forbidden_statement_kinds=("license",),
    carrier_transformation_name=(
        "MITECO / CEH-CEDEX source facts to canonical {carrier}; unpublished temporal/vertical facts remain source_silent"
    ),
    terms_transformation_name="Selected MITECO Anuario de Aforos free-reuse and attribution terms",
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
    """Bind selected official MITECO / CEH-CEDEX evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "ES_CEDEX_SERIES_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_product_rows"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "describe_associations"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
