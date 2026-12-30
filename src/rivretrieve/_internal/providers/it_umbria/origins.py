"""Station catalogue origin, Format v4 metadata, and provenance declarations for ``it_umbria``."""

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
    NullableFloatConversion,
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
PROVIDER_NAME = "Regione Umbria — Servizio Idrografico"

VERIFIED_LICENSE = "CC-BY 4.0"
VERIFIED_CITATION = (
    "Questo significa che, ove non diversamente specificato, i contenuti di questo sito "
    "sono liberamente distribuibili e riutilizzabili, a patto che sia sempre citata la "
    "fonte e – ove possibile – riportato l’indirizzo web della pagina originale."
)
VERIFIED_TERMS = (
    "Salvo ove diversamente indicato, i dati e documenti pubblicati sul presente sito sono "
    "messi a disposizione con licenza CC-BY 4.0, il cui testo integrale è disponibile al "
    "seguente indirizzo: https://creativecommons.org/licenses/by/4.0/legalcode.it."
)

PORTATA_DATASET_URL = (
    "https://dati.regione.umbria.it/dataset/servizio-idrografico-dati-idrometro-portata-storico"
)
LIVELLO_DATASET_URL = (
    "https://dati.regione.umbria.it/dataset/servizio-idrografico-dati-idrometro-livello-storico"
)
STAZIONI_DATASET_URL = "https://dati.regione.umbria.it/dataset/sir_stazioni_meteo"

_LAT_COL = NativeColumn("LATITUDINE")
_LON_COL = NativeColumn("LONGITUDINE")

LAT_CONVERSION = NullableFloatConversion(ConversionName("it_umbria_lat_float"), allow_none=False)
LON_CONVERSION = NullableFloatConversion(ConversionName("it_umbria_lon_float"), allow_none=False)
CRS_CONVERSION = ConstantCrsConversion(
    ConversionName("it_umbria_crs_epsg4326"),
    crs="EPSG:4326",
    coordinate_columns=(_LAT_COL, _LON_COL),
    on_missing="error",
)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(PROVIDER_ID)),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(_LAT_COL, LAT_CONVERSION),
    "longitude": Field(_LON_COL, LON_CONVERSION),
    "crs": Field(_LAT_COL, CRS_CONVERSION),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Regione Umbria — Servizio Idrografico published on the official "
    "Regione Umbria CKAN v3 Open Data portal (https://dati.regione.umbria.it/) under CC-BY 4.0 "
    "(https://dati.regione.umbria.it/notelegali/; cite Regione Umbria — Servizio Idrografico "
    "and link the original portal page where possible). Covers 52 flowing-water hydrometric "
    "stations (43 with both daily discharge and stage, including 74000 Anguillara; 9 stage-only "
    "river and tributary gauges) from the admitted daily storico ZIP archives, enriched with "
    "PROVINCIA and LOCALITA from sir_stazioni_meteo Elenco Stazioni. Excludes 5 non-river "
    "stage-only sites (Lake Trasimeno 74200 Polvese 1, 75000 S.Savino, 485300 Monte del Lago; "
    "hydroelectric canal 151800 Canale Medio Nera; flood-retention basin 407200 Cassa Molino "
    "di Bagni) and 5 registry-only hydrometric stations with zero observation rows in the "
    "storico ZIPs. Station 913200 (Terria di Contra, Ferentillo) is absent from the 2021-09-06 "
    "Elenco Stazioni snapshot, so PROVINCIA and LOCALITA are null there. COMUNE is sourced "
    "from the clean ASCII uppercase observation ZIPs rather than Elenco Stazioni (which has "
    "HTML-entity and UTF-8 mojibake corruption on 5 rows). Water-body name, station elevation, "
    "and drainage area are not published on CKAN and remain null in core metadata."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "NOME_STAZIONE",
        "String",
        core_column="station_name",
        source_scope="umbria_ckan_storico",
        source_facts=("source.station.inventory",),
        description=(
            "Official Servizio Idrografico station name embedded in the daily storico "
            "observation archives (exact parity with sir_stazioni_meteo Elenco Stazioni "
            "across all matched stations)."
        ),
        reference_url=LIVELLO_DATASET_URL,
    ),
    StationMetadataField(
        "COMUNE",
        "String",
        source_scope="umbria_ckan_storico",
        source_facts=("source.station.inventory",),
        description=(
            "Municipality (Comune) of the station from the daily storico observation archives "
            "(clean ASCII uppercase; avoids HTML-entity and UTF-8 mojibake present on 5 rows "
            "of Elenco Stazioni)."
        ),
        reference_url=LIVELLO_DATASET_URL,
    ),
    StationMetadataField(
        "PROVINCIA",
        "String",
        source_scope="umbria_sir_stazioni_meteo",
        source_facts=("source.station.elenco_stazioni",),
        description=(
            "Two-letter Italian province code (PG or TR) from sir_stazioni_meteo Elenco "
            "Stazioni; null for station 913200 (Terria di Contra), which is absent from the "
            "2021-09-06 registry snapshot."
        ),
        reference_url=STAZIONI_DATASET_URL,
    ),
    StationMetadataField(
        "LOCALITA",
        "String",
        source_scope="umbria_sir_stazioni_meteo",
        source_facts=("source.station.elenco_stazioni",),
        description=(
            "Locality or site description (Località) from sir_stazioni_meteo Elenco Stazioni; "
            "blank strings normalized to null (null for 913300 Scheggino and 913200 Terria di Contra)."
        ),
        reference_url=STAZIONI_DATASET_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "acq_umbria_obs",
    "acq_umbria_crs",
    "acq_umbria_terms",
)

_CATALOGUE_SOURCE_FACTS: dict[str, tuple[str, ...]] = {
    "station": (
        "source.station.inventory",
        "source.station.elenco_stazioni",
        "source.station.crs_epsg4326",
    ),
    "product": (
        "source.product.tracciatorecord",
        "source.station_product.storico_daily",
    ),
    "station_product": (
        "source.station.inventory",
        "source.station_product.storico_daily",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=PROVIDER_ID,
    issuer=PROVIDER_NAME,
    operator="Regione Umbria — Servizio Idrografico (dati.regione.umbria.it)",
    evidence_description="Selected official Regione Umbria Servizio Idrografico source ({source_url})",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.crs_epsg4326",
        "source.provider.license",
        "source.provider.citation",
        "source.provider.terms",
    ),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("citation", require_fact=True),
        StatementRequirement("terms", require_fact=True),
    ),
    pre_carrier_completions=(
        CanonicalCompletion(
            facts=("station.crs",),
            transformation=Transformation(
                name=(
                    "Bind native LATITUDINE/LONGITUDINE decimal degrees to EPSG:4326 using "
                    "sir_stazioni_meteo RDF/KML WGS84 coordinateSystem attestation"
                ),
                external_inputs=(
                    ExternalFactReference(source_id=PROVIDER_ID, fact="source.station.crs_epsg4326"),
                    ExternalFactReference(source_id=PROVIDER_ID, fact="source.station.inventory"),
                ),
            ),
            fact_group=f"canonical_{PROVIDER_ID}_crs",
        ),
    ),
    carrier_transformation_name="Regione Umbria Servizio Idrografico source facts to canonical {carrier}",
    terms_transformation_name=(
        "Creative Commons CC-BY 4.0 licence, terms, and attribution instruction verbatim from "
        "dati.regione.umbria.it/notelegali/"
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
    """Bind selected Regione Umbria Servizio Idrografico evidence and native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
