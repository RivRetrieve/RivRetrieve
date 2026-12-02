"""Italy (Emilia-Romagna) ARPAE-SIMC (``it_arpae``) catalogue origins and provenance declarations."""

from __future__ import annotations

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    EvidenceReference,
    ExternalFactReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceRecord,
    SourceStatement,
    Transformation,
    complete_transformed_fact_universe,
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
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FACT_UNIVERSE
from rivretrieve._internal.catalogues.station_metadata import MetadataField

PROVIDER_ID = "it_arpae"
PROVIDER_NAME = "Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (SIMC)"

CRS_SUPPORT = "https://apps.arpae.it/REST/meteo_opendata_stazioni"
LICENSE_URL = "https://www.arpae.it/it/note-legali-e-copyright"
TRANGES_URL = "https://arpa-simc.github.io/dballe/general_ref/tranges.html"

VERIFIED_LICENSE = "Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0)"
VERIFIED_CITATION = (
    "Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (https://www.arpae.it/), "
    "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/deed.it)"
)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(PROVIDER_ID)),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_SUPPORT)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (https://www.arpae.it/), "
    "published via apps.arpae.it/REST/meteo_opendata_stazioni and enriched with basin/subbasin names "
    "from simc.arpae.it/meteozen/rt_data/stations under Creative Commons Attribuzione 4.0 Internazionale "
    "(CC BY 4.0, https://creativecommons.org/licenses/by/4.0/deed.it). RivRetrieve preserves published "
    "station names, subbasin water-body names, and station elevations (m a.s.l.) verbatim; drainage area "
    "is not published in ARPAE JSON APIs and remains absent."
)

STATION_METADATA_FIELDS: tuple[MetadataField, ...] = (
    MetadataField(
        "station_name",
        "name",
        source_scope="arpae_station_registry",
        source_facts=("source.station.eve_stations", "source.station.rt_data_stations"),
    ),
    MetadataField(
        "water_body_name",
        "subbasin_name",
        source_scope="arpae_station_registry",
        source_facts=("source.station.rt_data_stations",),
    ),
    MetadataField(
        "elevation",
        "height",
        "m",
        source_scope="arpae_station_registry",
        source_facts=("source.station.eve_stations", "source.station.rt_data_stations"),
    ),
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.eve_stations",
        "source.station.rt_data_stations",
    ),
    "product": (
        "source.product.eve_datasets",
        "source.product.dballe_tranges",
        "source.product.portata_istantanea",
        "source.product.rt_data_timeseries",
    ),
    "station_product": (
        "source.station.eve_stations",
        "source.station.rt_data_stations",
        "source.product.portata_istantanea",
        "source.product.rt_data_timeseries",
    ),
}


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official ARPAE-SIMC source evidence and derived native table to catalogue facts."""
    if any(binding.source_id != PROVIDER_ID or binding.transformation is not None for binding in source_bindings):
        raise ValueError("ARPAE source bindings must directly identify selected acquisitions")
    facts = tuple(fact for binding in source_bindings for fact in binding.facts)
    required = {fact for group in _CATALOGUE_SOURCE_FACTS.values() for fact in group}
    required.update(("source.provider.license", "source.provider.citation"))
    if missing := required - set(facts):
        raise ValueError(f"Missing ARPAE source facts: {sorted(missing)!r}")
    if not any(statement.kind == "license" and statement.fact is not None for statement in statements):
        raise ValueError("it_arpae catalogue requires selected license evidence")
    if not any(statement.kind == "citation" and statement.fact is not None for statement in statements):
        raise ValueError("it_arpae catalogue requires selected citation evidence")

    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id=PROVIDER_ID,
        fact_universe=facts,
        native_table=native_identity,
        source_records=(
            SourceRecord(
                source_id=PROVIDER_ID,
                issuer="Arpae Emilia-Romagna",
                operator="Struttura Idro-Meteo-Clima (SIMC)",
                acquisitions=acquisitions,
                evidence=tuple(
                    EvidenceReference(
                        evidence_id=rec.recording_id,
                        description=f"Captured ARPAE-SIMC public response from {rec.source_url}",
                        recording=rec,
                    )
                    for rec in recordings
                ),
                statements=statements,
            ),
        ),
        fact_bindings=source_bindings,
    )
    for carrier, source_facts in _CATALOGUE_SOURCE_FACTS.items():
        provenance = complete_transformed_fact_universe(
            provenance,
            tuple(fact for fact in CATALOGUE_FACT_UNIVERSE if fact.startswith(f"{carrier}.")),
            transformation=Transformation(
                kind="derived_value",
                name=f"RivRetrieve it_arpae {carrier} catalogue table derivation",
                external_inputs=tuple(ExternalFactReference(source_id=PROVIDER_ID, fact=fact) for fact in source_facts),
            ),
            fact_group=f"canonical_it_arpae_{carrier}",
        )
    provenance = complete_transformed_fact_universe(
        provenance,
        ("provider.license", "provider.citation"),
        transformation=Transformation(
            kind="derived_value",
            name="RivRetrieve it_arpae verbatim terms binding",
            external_inputs=(
                ExternalFactReference(source_id=PROVIDER_ID, fact="source.provider.license"),
                ExternalFactReference(source_id=PROVIDER_ID, fact="source.provider.citation"),
            ),
        ),
        fact_group="canonical_it_arpae_terms",
    )
    return complete_transformed_fact_universe(
        provenance,
        tuple(fact for fact in CATALOGUE_FACT_UNIVERSE if fact.startswith("provider.")),
        transformation=Transformation(
            kind="authored_constant",
            name="RivRetrieve it_arpae identity and live observation capabilities",
            external_inputs=(),
        ),
        fact_group="canonical_it_arpae_provider",
    )


NATIVE_TABLE_ACQUISITION_IDS = (
    "it-arpae-eve-stations",
    "it-arpae-portata-istantanea",
    "it-arpae-rt-archivesummary",
    "it-arpae-rt-stations",
)

CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}

CATALOGUE_BUILD_DECLARATIONS: tuple[tuple[str, str | None], ...] = (
    ("maintenance/catalogue/it_arpae/official/selection.json", None),
    ("src/rivretrieve/_internal/providers/it_arpae/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/it_arpae/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    ("src/rivretrieve/_internal/providers/it_arpae/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    ("src/rivretrieve/_internal/providers/it_arpae/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/it_arpae/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/it_arpae/annotations.py", "IT_ARPAE_SERIES_SCHEMA"),
    ("src/rivretrieve/_internal/providers/it_arpae/series.py", "PRODUCT_SPECS"),
    ("src/rivretrieve/_internal/providers/it_arpae/series.py", "product_physical_facts"),
    ("src/rivretrieve/_internal/providers/it_arpae/series.py", "build_source_descriptions"),
    ("src/rivretrieve/_internal/providers/it_arpae/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/it_arpae/generate_catalogue.py", "read_catalogue_sources"),
    ("src/rivretrieve/_internal/providers/it_arpae/station_metadata.py", "project_station_metadata"),
)

__all__ = [
    "CATALOGUE_BUILD_DECLARATIONS",
    "CATALOGUE_SUPPORTING_INPUTS",
    "CRS_SUPPORT",
    "LICENSE_URL",
    "NATIVE_TABLE_ACQUISITION_IDS",
    "PROVIDER_ID",
    "PROVIDER_NAME",
    "STATION_CATALOGUE_ORIGINS",
    "STATION_METADATA_FIELDS",
    "STATION_METADATA_NOTICE",
    "TRANGES_URL",
    "VERIFIED_CITATION",
    "VERIFIED_LICENSE",
    "build_acquisition_provenance",
]
