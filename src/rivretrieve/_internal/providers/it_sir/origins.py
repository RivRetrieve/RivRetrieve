"""Italy (Tuscany) Regione Toscana SIR (``it_sir``) catalogue origins and provenance declarations.

Coordinate CRS: 176 kept river stations present in GeoServer WFS
``geo:cf_idrometri`` are reprojected from native ``EPSG:3003`` (Monte Mario /
Italy zone 1) to ``EPSG:4326`` via ``pyproj``; the remaining 47 non-WFS
stations use native ``EPSG:4326`` coordinates from ``ajax_stations.php``.
Three traditional stations carrying exact ``(43.0, 11.0)`` placeholder
coordinates across distinct Tuscan basins (``TOS10004750``, ``TOS10005700``,
``TOS10005710``) are masked to null coordinates with ``crs="unknown"`` while
retaining raw coordinate columns in ``native.parquet``.
"""

from __future__ import annotations

from collections.abc import Mapping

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
    Field,
    FieldConversion,
    NativeColumn,
    _coerce_strict_numeric,
    _pyproj_transformer,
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
PROVIDER_NAME = "Settore Idrologico e Geologico Regionale (SIR) — Regione Toscana"

VERIFIED_LICENSE = "Creative Commons Attribuzione-CondividiAlloStessoModo 4.0 Internazionale (CC BY-SA 4.0)"
VERIFIED_CITATION = (
    "Settore Idrologico e Geologico Regionale (SIR) - Regione Toscana. "
    "Dati distribuiti con licenza Creative Commons CC BY-SA 4.0."
)

ARCHIVE_PORTAL_URL = "https://www.sir.toscana.it/consistenza-rete"
STRATI_GIS_URL = "https://www.sir.toscana.it/strati-gis"
OPENTOSCANA_ZONE_ALLERTA_URL = "https://dati.toscana.it/dataset/zone-allerta-395"
WFS_IDROMETRI_SCHEMA_URL = (
    "https://geo.sir.toscana.it/geoserver/geo/ows"
    "?service=WFS&version=1.0.0&request=DescribeFeatureType&typeName=geo:cf_idrometri"
)
WFS_BACINI_SCHEMA_URL = (
    "https://geo.sir.toscana.it/geoserver/geo/ows"
    "?service=WFS&version=1.0.0&request=DescribeFeatureType&typeName=geo:cf_bacini_sottesi_2022"
)

_WFS_X_COL = NativeColumn("wfs_x_epsg3003")
_WFS_Y_COL = NativeColumn("wfs_y_epsg3003")
_AJAX_LAT_COL = NativeColumn("ajax_lat")
_AJAX_LON_COL = NativeColumn("ajax_lon")
_PLACEHOLDER_LAT = 43.0
_PLACEHOLDER_LON = 11.0


def _resolve_sir_wgs84(native_row: Mapping[str, object]) -> tuple[float, float] | None:
    """Resolve one native SIR row to ``(latitude, longitude)`` in EPSG:4326 or ``None``."""
    wfs_x = _coerce_strict_numeric(native_row[str(_WFS_X_COL)], column=_WFS_X_COL)
    wfs_y = _coerce_strict_numeric(native_row[str(_WFS_Y_COL)], column=_WFS_Y_COL)
    if (wfs_x is None) != (wfs_y is None):
        raise ValueError("it_sir WFS EPSG:3003 coordinates must both be present or both null")
    if wfs_x is not None and wfs_y is not None:
        lon, lat = _pyproj_transformer("EPSG:3003", "EPSG:4326").transform(wfs_x, wfs_y)
        return float(lat), float(lon)

    ajax_lat = _coerce_strict_numeric(native_row[str(_AJAX_LAT_COL)], column=_AJAX_LAT_COL)
    ajax_lon = _coerce_strict_numeric(native_row[str(_AJAX_LON_COL)], column=_AJAX_LON_COL)
    if (ajax_lat is None) != (ajax_lon is None):
        raise ValueError("it_sir AJAX WGS84 coordinates must both be present or both null")
    if ajax_lat is None or ajax_lon is None:
        return None
    if ajax_lat == _PLACEHOLDER_LAT and ajax_lon == _PLACEHOLDER_LON:
        return None
    return ajax_lat, ajax_lon


class SirMixedCoordinateConversion(FieldConversion):
    """Resolve WFS EPSG:3003 (via pyproj) or AJAX WGS84 coordinates, masking (43.0, 11.0) placeholders."""

    __slots__ = ()

    @property
    def name(self) -> ConversionName:
        return ConversionName("it_sir_mixed_wfs_epsg3003_or_ajax_wgs84")

    def _identity_fields(self) -> tuple[tuple[str, object], ...]:
        return (
            ("wfs_x", _WFS_X_COL),
            ("wfs_y", _WFS_Y_COL),
            ("ajax_lat", _AJAX_LAT_COL),
            ("ajax_lon", _AJAX_LON_COL),
            ("placeholder", (_PLACEHOLDER_LAT, _PLACEHOLDER_LON)),
        )

    def apply(
        self,
        canonical_column: str,
        native_column: NativeColumn,
        native_row: Mapping[str, object],
    ) -> object:
        del native_column
        if canonical_column not in {"latitude", "longitude"}:
            raise ValueError(f"{self.name} applies only to latitude or longitude")
        resolved = _resolve_sir_wgs84(native_row)
        if resolved is None:
            return None
        return resolved[0] if canonical_column == "latitude" else resolved[1]


class SirMixedCrsConversion(FieldConversion):
    """Emit ``EPSG:4326`` when SIR coordinates resolve and ``unknown`` on masked placeholder rows."""

    __slots__ = ()

    @property
    def name(self) -> ConversionName:
        return ConversionName("it_sir_mixed_crs")

    def _identity_fields(self) -> tuple[tuple[str, object], ...]:
        return (
            ("wfs_x", _WFS_X_COL),
            ("wfs_y", _WFS_Y_COL),
            ("ajax_lat", _AJAX_LAT_COL),
            ("ajax_lon", _AJAX_LON_COL),
            ("placeholder", (_PLACEHOLDER_LAT, _PLACEHOLDER_LON)),
            ("crs", "EPSG:4326"),
            ("on_missing", "unknown"),
        )

    def apply(
        self,
        canonical_column: str,
        native_column: NativeColumn,
        native_row: Mapping[str, object],
    ) -> object:
        del canonical_column, native_column
        return "EPSG:4326" if _resolve_sir_wgs84(native_row) is not None else "unknown"


STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(PROVIDER_ID)),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(_WFS_Y_COL, SirMixedCoordinateConversion()),
    "longitude": Field(_WFS_X_COL, SirMixedCoordinateConversion()),
    "crs": Field(_WFS_X_COL, SirMixedCrsConversion()),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Settore Idrologico e Geologico Regionale (SIR) — Regione Toscana "
    "(https://www.sir.toscana.it/), distributed under Creative Commons Attribuzione-CondividiAlloStessoModo "
    "4.0 Internazionale (CC BY-SA 4.0; attribution example: 'Settore Idrologico e Geologico Regionale (SIR) - "
    "Regione Toscana. Dati distribuiti con licenza Creative Commons CC BY-SA 4.0.'). "
    "Covers 223 SIR-managed (REG-TOS + SIM-PI) river stations with published historical archives (hysto=1: "
    "194 Automatiche SIR and 29 Tradizionali) from ajax_stations.php, enriched with GeoServer WFS "
    "geo:cf_idrometri (176 stations) and geo:cf_bacini_sottesi_2022 (157 exact station-ID matches). "
    "Partner-managed stations (41), hysto=0 stations without archive products (28), and non-river marine, "
    "harbour, Orbetello Lagoon, lake, and karst-cave stations (12 hysto=1 plus 4 WFS-only Orbetello Lagoon "
    "gauges) are excluded; 4 Arno river Sonde and 6 named-river flood-detention gauges (casse) are retained. "
    "Coordinates combine WFS EPSG:3003 reprojected to EPSG:4326 (176 stations) and AJAX WGS84 (47 stations), "
    "masking exact (43.0, 11.0) placeholder coordinates on 3 traditional stations (TOS10004750, TOS10005700, "
    "TOS10005710) to null with crs='unknown'. Station elevation (Quota staz. slm [m]) preserves "
    "agency-published values verbatim, including 61 stations with 0.0 (including inland stations where "
    "0.0 is an agency missing-elevation sentinel) and genuine negative coastal-plain elevations (e.g., "
    "-0.23 m at Bocca di Serchio); no vertical datum beyond generic 'slm' is stated. Drainage area joins "
    "geo:cf_bacini_sottesi_2022 strictly verbatim on id_stazion == station_id, leaving the upstream typo "
    "'TO001004731' for TOS01004731 (Ponte di Scandicci) unmapped."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        source_scope="sir_toscana_registry",
        source_facts=("source.station.ajax_inventory",),
        description="Official SIR hydrometric station name from the historical archive inventory.",
        reference_url=ARCHIVE_PORTAL_URL,
    ),
    StationMetadataField(
        "fiume",
        "String",
        core_column="water_body_name",
        source_scope="sir_toscana_registry",
        source_facts=("source.station.ajax_inventory",),
        description="Named river or stream (Fiume) at the gauge from SIR's historical archive inventory.",
        reference_url=ARCHIVE_PORTAL_URL,
    ),
    StationMetadataField(
        "quota",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        datum=None,
        datum_field=None,
        source_scope="sir_toscana_registry",
        source_facts=("source.station.ajax_inventory",),
        support_facts=("source.station.ajax_inventory",),
        description=(
            "Station elevation in metres above sea level (Quota staz. slm [m]) from SIR's archive "
            "inventory; published values are preserved verbatim, including 0.0 on 61 stations "
            "(including inland stations where 0.0 is an agency missing-elevation sentinel) and "
            "negative coastal-plain elevations. No specific vertical datum is stated beyond 'slm'."
        ),
        reference_url=ARCHIVE_PORTAL_URL,
    ),
    StationMetadataField(
        "sup_kmq",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="sir_toscana_registry",
        source_facts=("source.station.wfs_bacini",),
        support_facts=("source.station.wfs_bacini",),
        description=(
            "Sub-catchment drainage area in km² from SIR GeoServer WFS layer geo:cf_bacini_sottesi_2022 "
            "(strict verbatim station-ID join; upstream typo TO001004731 left unmapped)."
        ),
        reference_url=WFS_BACINI_SCHEMA_URL,
    ),
    StationMetadataField(
        "zero_idrometrico",
        "Float64",
        source_unit="m",
        source_scope="sir_toscana_registry",
        source_facts=("source.station.wfs_idrometri",),
        support_facts=("source.station.zero_idrometrico_unit",),
        description=(
            "Stage gauge zero elevation in metres above sea level (Zero idr. slm [m]) from SIR "
            "GeoServer WFS layer geo:cf_idrometri."
        ),
        reference_url=WFS_IDROMETRI_SCHEMA_URL,
    ),
    StationMetadataField(
        "comune",
        "String",
        source_scope="sir_toscana_registry",
        source_facts=("source.station.ajax_inventory",),
        description="Italian municipality (Comune) where the gauge is located.",
        reference_url=ARCHIVE_PORTAL_URL,
    ),
    StationMetadataField(
        "provincia",
        "String",
        source_scope="sir_toscana_registry",
        source_facts=("source.station.ajax_inventory",),
        description="Two-letter Italian province code (Provincia).",
        reference_url=ARCHIVE_PORTAL_URL,
    ),
    StationMetadataField(
        "zona",
        "String",
        source_scope="sir_toscana_registry",
        source_facts=("source.station.wfs_idrometri",),
        description="Tuscany civil-protection alert zone code (Zone Allerta CFR, Del. 395/2015).",
        reference_url=OPENTOSCANA_ZONE_ALLERTA_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "it-sir-ajax-inventory",
    "it-sir-wfs-gis",
    "it-sir-census",
    "it-sir-witnesses",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.ajax_inventory",
        "source.station.wfs_idrometri",
        "source.station.wfs_bacini",
    ),
    "product": (
        "source.product.archive_legends",
        "source.series.validation_and_archive_docs",
        "source.series.multistation_witnesses",
    ),
    "station_product": (
        "source.station.ajax_inventory",
        "source.station_product.census",
        "source.station_product.observation_witnesses",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=PROVIDER_ID,
    issuer=PROVIDER_NAME,
    operator="Regione Toscana — Direzione Difesa del Suolo e Protezione Civile (www.sir.toscana.it)",
    evidence_description="Selected official Regione Toscana SIR source ({source_url})",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.crs_epsg4326",
        "source.station.zero_idrometrico_unit",
        "source.series.validation_and_archive_docs",
        "source.series.multistation_witnesses",
        "source.provider.license",
        "source.provider.citation",
        "source.provider.terms",
    ),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    pre_carrier_completions=(
        CanonicalCompletion(
            facts=("station.crs",),
            transformation=Transformation(
                name=(
                    "Reproject WFS geo:cf_idrometri EPSG:3003 to EPSG:4326 (176 stations), fall back to "
                    "ajax_stations.php WGS84 (47 stations), and mask (43.0, 11.0) placeholders (3 stations) "
                    "to null with crs='unknown'"
                ),
                external_inputs=(
                    ExternalFactReference(source_id=PROVIDER_ID, fact="source.station.crs_epsg4326"),
                    ExternalFactReference(source_id=PROVIDER_ID, fact="source.station.wfs_idrometri"),
                ),
            ),
            fact_group=f"canonical_{PROVIDER_ID}_crs",
        ),
    ),
    carrier_transformation_name="Regione Toscana SIR source facts to canonical {carrier}",
    terms_transformation_name=(
        "Creative Commons Attribuzione-CondividiAlloStessoModo 4.0 Internazionale (CC BY-SA 4.0) "
        "licence, conditions, and attribution example verbatim from sir.toscana.it/licenze"
    ),
    terms_source_facts=("source.provider.license", "source.provider.citation", "source.provider.terms"),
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
    """Bind selected official Regione Toscana SIR evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "product_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_descriptions"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "IT_SIR_QUALITY_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
