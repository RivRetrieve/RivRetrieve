"""Austria eHYD source declarations for offline river station discovery."""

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
from rivretrieve._internal.catalogues.station_metadata import QuantityParseRule, StationMetadataField

from .plugin import PROVIDER_ID

CRS_EVIDENCE_URL = "https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections?f=application%2Fjson"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("hzbnr")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_EVIDENCE_URL)),
}

STATION_METADATA_NOTICE = (
    "Datenquelle: ehyd.gv.at. Station metadata is published under CC BY 4.0 by the "
    "Federal Ministry of Agriculture and Forestry, Climate and Environmental Protection, "
    "Regions and Water Management (BMLUK). Source field values remain unchanged; "
    "this metadata projection is produced by RivRetrieve."
)

_OWF_COLLECTIONS_URL = "https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections?f=application%2Fjson"
_OWF_GENERAL_DOC_URL = "https://ehyd.gv.at/assets/documents/eHYD_Allgemein.pdf"
_PEGEL_AKTUELL_DOC_URL = "https://ehyd.gv.at/assets/documents/Aktuelle_Daten.pdf"

OWF_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        source_scope="messstellen_owf",
        source_facts=("source.station.owf_registry",),
        description="Official station name in the eHYD surface-water (OWF) registry.",
        reference_url=_OWF_COLLECTIONS_URL,
    ),
    StationMetadataField(
        "gewaesser",
        "String",
        core_column="water_body_name",
        source_scope="messstellen_owf",
        source_facts=("source.station.owf_registry",),
        description="Water body name in the eHYD surface-water (OWF) registry.",
        reference_url=_OWF_COLLECTIONS_URL,
    ),
    StationMetadataField(
        "messstellenart",
        "String",
        source_scope="messstellen_owf",
        source_facts=("source.station.owf_registry",),
        description="eHYD station type classification in the surface-water registry.",
        reference_url=_OWF_COLLECTIONS_URL,
    ),
    StationMetadataField(
        "dienststelle",
        "String",
        source_scope="messstellen_owf",
        source_facts=("source.station.owf_registry",),
        description="Responsible Austrian hydrographic service office operating the station.",
        reference_url=_OWF_COLLECTIONS_URL,
    ),
    StationMetadataField(
        "errichtet",
        "Int64",
        source_scope="messstellen_owf",
        source_facts=("source.station.owf_registry",),
        description="Year the surface-water station was established.",
        reference_url=_OWF_COLLECTIONS_URL,
    ),
    StationMetadataField(
        "aufgelassen",
        "Int64",
        source_scope="messstellen_owf",
        source_facts=("source.station.owf_registry",),
        description="Year the surface-water station was decommissioned, when applicable.",
        reference_url=_OWF_COLLECTIONS_URL,
    ),
    StationMetadataField(
        "orogr.Einzugsgebiet [km²]",
        "String",
        core_column="drainage_area_km2",
        source_unit="km²",
        parse_rule=QuantityParseRule(decimal_separator=","),
        source_scope="owf_stammdaten",
        source_facts=("source.station.owf_stammdaten",),
        description="Orographic catchment area in square kilometres from the eHYD station Stammdaten file.",
        reference_url=_OWF_GENERAL_DOC_URL,
    ),
)

PEGEL_AKTUELL_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "messstelle",
        "String",
        core_column="station_name",
        source_scope="pegel_aktuell",
        source_facts=("source.station.pegel_aktuell_registry",),
        description="Station name in the eHYD Pegel Aktuell live telemetry feed.",
        reference_url=_PEGEL_AKTUELL_DOC_URL,
    ),
    StationMetadataField(
        "gewasser",
        "String",
        core_column="water_body_name",
        source_scope="pegel_aktuell",
        source_facts=("source.station.pegel_aktuell_registry",),
        description="Water body name in the eHYD Pegel Aktuell live telemetry feed.",
        reference_url=_PEGEL_AKTUELL_DOC_URL,
    ),
    StationMetadataField(
        "hd",
        "String",
        source_scope="pegel_aktuell",
        source_facts=("source.station.pegel_aktuell_registry",),
        description="Provincial hydrographic service (Hydrographischer Dienst) reporting the live telemetry station.",
        reference_url=_PEGEL_AKTUELL_DOC_URL,
    ),
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    *OWF_METADATA_FIELDS,
    *PEGEL_AKTUELL_METADATA_FIELDS,
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "at-ehyd-owf-registry",
    "at-ehyd-owf-archive",
    "at-ehyd-pegel-aktuell-registry",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.owf_registry",
        "source.station.owf_stammdaten",
        "source.station.pegel_aktuell_registry",
        "source.station.documented_crs",
    ),
    "product": (
        "source.station_product.owf_associations",
        "source.station_product.pegel_aktuell_associations",
        "source.station.pegelnullpunkt_definition",
        "source.product.owf_export_descriptors",
        "source.product.pegelordnung_temporal_rules",
        "source.product.pegel_aktuell_coordinates",
        "source.series.pegel_aktuell_fields",
        "source.product.pegel_aktuell_temporal_meaning",
    ),
    "station_product": (
        "source.station.owf_registry",
        "source.station.pegel_aktuell_registry",
        "source.station_product.owf_associations",
        "source.station_product.pegel_aktuell_associations",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer=(
        "Bundesministerium für Land- und Forstwirtschaft, Klima- und Umweltschutz, "
        "Regionen und Wasserwirtschaft (BMLUK)"
    ),
    evidence_description="Selected official eHYD catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=("source.provider.license", "source.provider.citation"),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    fact_group_prefix="canonical_ehyd",
    carrier_transformation_name="eHYD source facts to canonical {carrier}; unestablished temporal meanings remain unknown",
    terms_transformation_name="Selected INSPIRE Austria CC BY 4.0 license and ehyd.gv.at attribution",
    provider_transformation_name="RivRetrieve Austria eHYD identity and live observation capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official eHYD source evidence and derived native table to catalogue facts.

    Acquisitions and exact statements come from the verified selection. Unestablished
    temporal meanings and record bounds remain unknown in canonical catalogue products.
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py", "project_station_metadata"),
)
