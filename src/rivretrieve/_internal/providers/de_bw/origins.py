"""Station catalogue origin, Format v4 metadata, and provenance declarations for ``de_bw``."""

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
    ConstantCrsConversion,
    ConversionName,
    Field,
    NativeColumn,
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
PROVIDER_NAME = "LUBW Landesanstalt für Umwelt Baden-Württemberg (UDO 4.0)"

UDO_LANDESPEGEL_URL = "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel"
UIS_TERMS_URL = "https://www.lubw.baden-wuerttemberg.de/umweltinformationssystem/nutzungsvereinbarung"
RIPS_META_URL = "https://rips-metadaten.lubw.de/trefferanzeige?docuuid=6fd202a3-e14f-4bf7-ad7f-631aa36f9abf"

VERIFIED_TERMS = (
    "Die LUBW Landesanstalt für Umwelt Baden-Württemberg ist Nutzungsrechtsinhaber von "
    "Geometrie- und Sachdaten, Dokumenten und Bildern aus dem Staatlich-Kommunalen "
    'Datenverbund (SKDV), kurz: "UIS-Daten". Der Nutzer kann die UIS-Daten von der LUBW '
    "unter folgenden Bedingungen herunterladen:"
)
VERIFIED_CITATION = (
    "Bei der Weiterverwendung der Daten ist an geeigneter Stelle wie folgt auf die LUBW "
    "hinzuweisen: „Grundlage: Daten aus dem Umweltinformationssystem (UIS) der LUBW "
    'Landesanstalt für Umwelt Baden-Württemberg".'
)

_LAT_COL = NativeColumn("latitude")
_LON_COL = NativeColumn("longitude")

CRS_CONVERSION = ConstantCrsConversion(
    ConversionName("de_bw_crs_epsg4326"),
    crs="EPSG:4326",
    coordinate_columns=(_LON_COL, _LAT_COL),
    on_missing="unknown",
    require_complete_pair=True,
)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(PROVIDER_ID)),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(_LAT_COL),
    "longitude": Field(_LON_COL),
    "crs": Field(_LAT_COL, CRS_CONVERSION),
}

STATION_METADATA_NOTICE = (
    "Station metadata from LUBW Landesanstalt für Umwelt Baden-Württemberg, Abteilung 4 – "
    "Wasser (Pegel- und Datendienst; field operation by the four Regierungspräsidien), "
    "published via UDO 4.0 (https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel) "
    "under the UIS-Nutzungsvereinbarung "
    "(https://www.lubw.baden-wuerttemberg.de/umweltinformationssystem/nutzungsvereinbarung; "
    "mandatory attribution: 'Grundlage: Daten aus dem Umweltinformationssystem (UIS) der "
    "LUBW Landesanstalt für Umwelt Baden-Württemberg'). Covers 255 flowing surface-water "
    "Landespegel keyed by LUBW Messstellennummer (never mixed with HVZ/NIZ DASA IDs), "
    "including all 8 '(Add.)' summed gauges verbatim and river stage-only gauge 61307 "
    "(Weinheim / Weschnitz), while excluding 3 standing-water Bodensee lake-level gauges "
    "(906 Konstanz, 913 Friedrichshafen, 76171 Radolfzell). Of the 255 stations, 253 carry "
    "server-reprojected EPSG:4326 coordinates from UDO 4.0 KML and 2 active stations "
    "(1118 Königsbronn, 1462 Wendlingen-Kläranlage) emit placeholder (0.0, 90.0) North Pole "
    "coordinates in UDO 4.0 KML and are mapped to null latitude/longitude with crs='unknown'. "
    "26 stations overlap with de_niwis (1991–present subset). Catchment area, gauge-zero "
    "elevation, and operator are not published in UDO 4.0 (and HVZ/NIZ carry restrictive "
    "Impressum terms without UIS linkage), so drainage_area_km2 and elevation_m remain null."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Station",
        "String",
        core_column="station_name",
        source_scope="udo_landespegel_kml",
        source_facts=("source.station.udo_inventory",),
        description=(
            "Official LUBW Landespegel station name from UDO 4.0 KML export "
            "(preserves '(Add.)' suffixes verbatim; avoids double-space glitches on "
            "2301 and 47540 in D Messstelle)."
        ),
        reference_url=UDO_LANDESPEGEL_URL,
    ),
    StationMetadataField(
        "Gewässer",
        "String",
        core_column="water_body_name",
        source_scope="udo_landespegel_kml",
        source_facts=("source.station.udo_inventory",),
        description="Official water-body name (German: Gewässer) from UDO 4.0 KML export.",
        reference_url=UDO_LANDESPEGEL_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "acq_de_bw_catalogue",
    "acq_de_bw_terms",
)

_CATALOGUE_SOURCE_FACTS: dict[str, tuple[str, ...]] = {
    "station": (
        "source.station.udo_inventory",
        "source.station.crs_epsg4326",
    ),
    "product": (
        "source.product.exportviews",
        "source.product.series_meaning_witnesses",
    ),
    "station_product": (
        "source.station.udo_inventory",
        "source.station_product.tagesaktuelle_q",
        "source.station_product.tagesaktuelle_w",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=PROVIDER_ID,
    issuer=PROVIDER_NAME,
    operator="LUBW Landesanstalt für Umwelt Baden-Württemberg (umweltdaten.lubw.baden-wuerttemberg.de)",
    evidence_description="Selected official LUBW UDO 4.0 / RIPS source ({source_url})",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.crs_epsg4326",
        "source.provider.terms",
        "source.provider.citation",
    ),
    required_statements=(
        StatementRequirement("terms", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    forbidden_statement_kinds=("license",),
    pre_carrier_completions=(
        CanonicalCompletion(
            facts=("station.crs",),
            transformation=Transformation(
                name=(
                    "Bind UDO 4.0 KML server-reprojected WGS84 coordinates to EPSG:4326 "
                    "and null (0.0, 90.0) North Pole placeholders to crs='unknown'"
                ),
                external_inputs=(
                    ExternalFactReference(source_id=PROVIDER_ID, fact="source.station.crs_epsg4326"),
                    ExternalFactReference(source_id=PROVIDER_ID, fact="source.station.udo_inventory"),
                ),
            ),
            fact_group=f"canonical_{PROVIDER_ID}_crs",
        ),
    ),
    carrier_transformation_name="LUBW UDO 4.0 source facts to canonical {carrier}",
    terms_transformation_name=(
        "LUBW UIS-Nutzungsvereinbarung custom attribution-only terms and mandatory citation "
        "verbatim from lubw.baden-wuerttemberg.de/umweltinformationssystem/nutzungsvereinbarung"
    ),
    terms_source_facts=("source.provider.terms", "source.provider.citation"),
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
    """Bind selected LUBW UDO 4.0 / RIPS evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "SERIES_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "product_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_descriptions"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
