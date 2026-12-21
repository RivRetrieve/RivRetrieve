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

CRS_EVIDENCE_URL = "https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections?f=application%2Fjson"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue("at_ehyd")),
    "station_id": Field(NativeColumn("hzbnr")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_EVIDENCE_URL)),
}

STATION_METADATA_NOTICE = (
    "Datenquelle: ehyd.gv.at. Station metadata is published under CC BY 4.0 by the "
    "Federal Ministry of Agriculture and Forestry, Climate and Environmental Protection, "
    "Regions and Water Management (BMLUK). Source names and catchment areas remain unchanged; "
    "this metadata projection is produced by RivRetrieve."
)

OWF_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        source_scope="messstellen_owf",
        source_facts=("source.station.owf_registry",),
    ),
    StationMetadataField(
        "gewaesser",
        "String",
        core_column="water_body_name",
        source_scope="messstellen_owf",
        source_facts=("source.station.owf_registry",),
    ),
    StationMetadataField(
        "orogr.Einzugsgebiet [km²]",
        "String",
        core_column="drainage_area_km2",
        source_unit="km²",
        parse_rule=QuantityParseRule(decimal_separator=","),
        source_scope="owf_stammdaten",
        source_facts=("source.station.owf_stammdaten",),
    ),
)

PEGEL_AKTUELL_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "messstelle",
        "String",
        core_column="station_name",
        source_scope="pegel_aktuell",
        source_facts=("source.station.pegel_aktuell_registry",),
    ),
    StationMetadataField(
        "gewasser",
        "String",
        core_column="water_body_name",
        source_scope="pegel_aktuell",
        source_facts=("source.station.pegel_aktuell_registry",),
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
    provider_id="at_ehyd",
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
    ("maintenance/catalogue/at_ehyd/official/selection.json", None),
    ("maintenance/catalogue/at_ehyd/station_metadata.json", None),
    ("src/rivretrieve/_internal/providers/at_ehyd/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/at_ehyd/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/at_ehyd/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/at_ehyd/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/at_ehyd/generate_catalogue.py", "read_catalogue_sources"),
    ("src/rivretrieve/_internal/providers/at_ehyd/series.py", "source_series"),
    ("src/rivretrieve/_internal/providers/at_ehyd/station_metadata.py", "project_station_metadata"),
)
