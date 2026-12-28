"""Spain (Catalonia) Agència Catalana de l'Aigua (``es_aca``) catalogue origins and provenance.

Coordinate CRS: all 91 retained ``EA*`` river gauging stations match ACA's OGC WFS
layer ``AIGUA:AIGUA_XARXES_CONTROL_AUTO`` 1:1 with canonical ``VALOR_UTM_X`` and
``VALOR_UTM_Y`` in ``EPSG:25831`` (ETRS89 / UTM zone 31N, declared as
``<DefaultCRS>EPSG:25831</DefaultCRS>`` in WFS GetCapabilities and corroborated to
``< 0.001 m`` against deprecated Socrata view ``2bwe-vgpr`` WGS84 coordinates).
Coordinates are reprojected to ``EPSG:4326`` via ``PyprojCrsConversion``.
"""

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
    ConversionName,
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    NativeColumn,
    PyprojCrsConversion,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    CanonicalCompletion,
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID as _PROVIDER_ID

PROVIDER_ID = str(_PROVIDER_ID)
PROVIDER_NAME = "Agència Catalana de l'Aigua (ACA)"

WFS_CAPABILITIES_URL = "https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=2.0.0"
WFS_DESCRIBE_CONTROL_AUTO_URL = (
    "https://sig.gencat.cat/ows/AIGUA/wfs"
    "?SERVICE=WFS&REQUEST=DescribeFeatureType&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO"
)

ETRS89_UTM31N_TO_WGS84 = PyprojCrsConversion(
    ConversionName("etrs89_utm31n_epsg25831_to_wgs84"),
    source_crs="EPSG:25831",
    target_crs="EPSG:4326",
    x_column=NativeColumn("VALOR_UTM_X"),
    y_column=NativeColumn("VALOR_UTM_Y"),
)

_CRS_EVIDENCE = Evidence(WFS_CAPABILITIES_URL)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(PROVIDER_ID)),
    "station_id": Field(NativeColumn("COD_ESTACION_USR")),
    "latitude": Field(NativeColumn("VALOR_UTM_Y"), ETRS89_UTM31N_TO_WGS84),
    "longitude": Field(NativeColumn("VALOR_UTM_X"), ETRS89_UTM31N_TO_WGS84),
    "crs": Documented(DocumentedValue("EPSG:4326"), _CRS_EVIDENCE),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Agència Catalana de l'Aigua (ACA) / Generalitat de Catalunya via "
    "OGC WFS AIGUA:AIGUA_XARXES_CONTROL_AUTO (https://sig.gencat.cat/ows/AIGUA/wfs) reconciled "
    "1:1 with the 91 EA* river gauging stations published in Socrata Open Data Catalunya views "
    "hprm-xuw7 (daily, 2000–present), mmzz-keb8 (5-minute, 1996–2009), and 9evs-b5nk (5-minute, "
    "2010–2019). Includes 20 composite EA*_* river gauges, 3 non-overlapping ACA-operated Riu de "
    "Siurana gauges (EA041, EA111, EA112), 2 Qualitat Superficials gauges publishing river "
    "discharge/stage, and retired EA072a; excludes all E<digits> reservoir stations (E01–E18). "
    "Coordinates are reprojected from official WFS EPSG:25831 (ETRS89 / UTM zone 31N) to "
    "EPSG:4326. Core water_body_name and elevation_m/elevation_datum are absent because neither "
    "Socrata nor WFS publishes a standalone river-name or station-elevation field. Catchment "
    "drainage area (`Superfície de conca drenada`, populated on 90/91 stations, null on EA072a) "
    "is retained as an extra column with source_unit=None rather than promoted to core "
    "drainage_area_km2 because WFS COD_UNIDAD_MEDIDA is null on all features and no official "
    "ACA/IDEC schema explicitly declares km²."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "DESC_ESTACION",
        "String",
        core_column="station_name",
        source_scope="aca_wfs_control_auto",
        source_facts=("source.station.wfs_control_auto",),
        description="Official ACA automatic control-network station name.",
        reference_url=WFS_DESCRIBE_CONTROL_AUTO_URL,
    ),
    StationMetadataField(
        "DESC_CUENCA",
        "String",
        core_column=None,
        source_scope="aca_wfs_control_auto",
        source_facts=("source.station.wfs_control_auto",),
        description="River basin name (conca) in ACA's automatic control network.",
        reference_url=WFS_DESCRIBE_CONTROL_AUTO_URL,
    ),
    StationMetadataField(
        "DESC_SUBCUENCA",
        "String",
        core_column=None,
        source_scope="aca_wfs_control_auto",
        source_facts=("source.station.wfs_control_auto",),
        description="River sub-basin name (subconca) in ACA's automatic control network.",
        reference_url=WFS_DESCRIBE_CONTROL_AUTO_URL,
    ),
    StationMetadataField(
        "DESC_TERMINO_MUNICIPAL",
        "String",
        core_column=None,
        source_scope="aca_wfs_control_auto",
        source_facts=("source.station.wfs_control_auto",),
        description="Municipality name (terme municipal) where the station is located.",
        reference_url=WFS_DESCRIBE_CONTROL_AUTO_URL,
    ),
    StationMetadataField(
        "DESC_TIPO_ESTACION",
        "String",
        core_column=None,
        source_scope="aca_wfs_control_auto",
        source_facts=("source.station.wfs_control_auto",),
        description=(
            "ACA automatic control-network station type (Aforament, Aforament -riu, or Qualitat Superficials)."
        ),
        reference_url=WFS_DESCRIBE_CONTROL_AUTO_URL,
    ),
    StationMetadataField(
        "Superfície de conca drenada",
        "Float64",
        core_column=None,
        source_unit=None,
        source_scope="aca_wfs_control_auto",
        source_facts=("source.station.wfs_control_auto",),
        description=None,
        reference_url=None,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "es-aca-socrata-hprm",
    "es-aca-wfs-control-auto",
    "es-aca-socrata-5min-census",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.hprm_universe",
        "source.station.wfs_control_auto",
    ),
    "product": (
        "source.product.socrata_views",
        "source.product.series_physical_meaning",
    ),
    "station_product": (
        "source.station_product.hprm_daily_census",
        "source.station_product.five_min_census",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=PROVIDER_ID,
    issuer=PROVIDER_NAME,
    operator="Generalitat de Catalunya — Dades Obertes (analisi.transparenciacatalunya.cat) & SIG (sig.gencat.cat)",
    evidence_description="Selected official Generalitat de Catalunya / ACA source ({source_url})",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.crs_epsg25831",
        "source.series.identity_and_quality",
        "source.provider.citation",
        "source.provider.terms",
        "source.provider.avis_legal_terms",
        "source.provider.homepage",
    ),
    required_statements=(
        StatementRequirement("citation", require_fact=True),
        StatementRequirement("terms", require_fact=True),
    ),
    forbidden_statement_kinds=("license",),
    pre_carrier_completions=(
        CanonicalCompletion(
            facts=("station.crs",),
            transformation=Transformation(
                name=(
                    "Reproject WFS AIGUA:AIGUA_XARXES_CONTROL_AUTO EPSG:25831 "
                    "(ETRS89 / UTM zone 31N) coordinates to EPSG:4326 on all 91 EA* stations"
                ),
                external_inputs=(
                    ExternalFactReference(source_id=PROVIDER_ID, fact="source.station.crs_epsg25831"),
                    ExternalFactReference(source_id=PROVIDER_ID, fact="source.station.wfs_control_auto"),
                ),
            ),
            fact_group=f"canonical_{PROVIDER_ID}_crs",
        ),
    ),
    carrier_transformation_name="ACA / Generalitat de Catalunya source facts to canonical {carrier}",
    terms_transformation_name=(
        "Generalitat de Catalunya open-data reuse terms and verbatim attribution clause; "
        "Socrata licenseId='SEE_TERMS_OF_USE' leaves provider.license null"
    ),
    terms_source_facts=("source.provider.citation", "source.provider.terms", "source.provider.avis_legal_terms"),
    provider_transformation_name=f"RivRetrieve {PROVIDER_ID} identity and offline discovery capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official ACA / Generalitat de Catalunya evidence and native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_CATALOGUE_ORIGINS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_source_descriptions"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
