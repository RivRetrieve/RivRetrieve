"""Finland SYKE source declarations for offline river station discovery."""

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
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

# SYKE's own TauluKuvaus/SarakeKuvaus description fields are null for every one of
# Paikka's coordinate columns (confirmed live 2026-11-07) -- the source never labels
# which coordinate pair is "the" datum. Cross-checking the actual published numbers
# with pyproj (not the field names) showed KoordYk/KoordPk/KoordLat/KoordLong are the
# same legacy KKJ/Hayford-1924 point in three encodings, while KoordErTm (ETRS-TM35FIN,
# EPSG:3067) is a genuinely different modern datum (ETRS89), offset ~200m -- matching
# Finland's documented official KKJ->ETRS89 shift, not source noise. ETRS89 is
# Finland's current national standard (KKJ superseded circa 2005); this choice is a
# standard, documented Finnish geodetic convention, not a source-stated fact about any
# one station -- the same epistemic shape as au_bom's MGA/AMG zone handling.

_ERTM_TO_ETRS89_CRS = ConstantCrsConversion(
    ConversionName(f"{PROVIDER_ID}.ertm_to_etrs89_crs"),
    crs="EPSG:4258",
    on_missing="error",
)


STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("Paikka_Id")),
    "latitude": Field(NativeColumn("latitude_etrs89")),
    "longitude": Field(NativeColumn("longitude_etrs89")),
    "crs": Field(NativeColumn("KoordErTmIta"), _ERTM_TO_ETRS89_CRS),
}

STATION_METADATA_NOTICE = (
    "Station metadata from the Finnish Environment Institute's (Syke) hydrology OData service, "
    "Hydrologiarajapinta (rajapinnat.ymparisto.fi). Syke's open data, including this API, is "
    "licensed under Creative Commons Attribution 4.0 International; Syke's own worked example "
    "is 'Source: Finnish Environment Institute (Syke)'. Source names remain unchanged; this "
    "metadata projection is produced by RivRetrieve."
)

_TILA_URL = "https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata/Tila"

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField("Nimi", "String", core_column="station_name"),
    StationMetadataField("Nro", "String"),
    StationMetadataField("KuntaNimi", "String"),
    StationMetadataField("VesalNimi", "String"),
    StationMetadataField("PaaVesalNimi", "String"),
    StationMetadataField("JarviNimi", "String"),
    StationMetadataField("JarviNro", "String"),
    StationMetadataField(
        "Tila_Id",
        "Int64",
        description=(
            "Operational status identifier from Syke's Tila lookup table "
            "(1=Jatkuva, 2=Lopetettu, 3=Satunnainen, 4=Ei poiminnassa, 5=Määräaikainen)."
        ),
        reference_url=_TILA_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = ("paikka_site_list",)

# Canonical catalogue facts this provider must bind, grouped by the catalogue
# schema prefix they close (CATALOGUE_FACT_UNIVERSE = provider.* | product.* |
# station.* | station_product.*).
_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.paikka_site_list",
        "source.station.ertm_coordinates",
    ),
    "product": (
        "source.product.suure_catalogue",
        "source.product.taulukuvaus_description",
    ),
    "station_product": ("source.station_product.paikka_suure_witnessed",),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Finnish Environment Institute (Suomen ympäristökeskus, Syke)",
    operator="Hydrologiarajapinta OData service",
    evidence_description="Selected official SYKE Hydrologiarajapinta catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=("source.provider.license", "source.provider.citation"),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    carrier_transformation_name="SYKE source facts to canonical {carrier}; unestablished facts remain unknown",
    terms_transformation_name="Selected SYKE license and attribution statements",
    provider_transformation_name="RivRetrieve Finland SYKE identity and live observation capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official SYKE source evidence and derived native table to catalogue facts.

    Acquisitions and exact statements come from the verified selection. SYKE does not
    document a time zone name, whether a daily value is a mean, or the applicability
    of each site's own stage-datum correction; these remain unknown in canonical
    catalogue products rather than being inferred here.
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
    (f"maintenance/catalogue/{PROVIDER_ID}/official/catalogue.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "describe_catalogue"),
)
