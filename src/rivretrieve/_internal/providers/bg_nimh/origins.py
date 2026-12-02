"""Bulgaria NIMH source declarations for offline river station discovery."""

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
    FloatConversion,
    NativeColumn,
)
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FACT_UNIVERSE
from rivretrieve._internal.catalogues.station_metadata import MetadataField

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue("bg_nimh")),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude"), FloatConversion()),
    "longitude": Field(NativeColumn("longitude"), FloatConversion()),
    "crs": Documented(
        DocumentedValue("EPSG:4326"),
        Evidence("https://www.danubehis.org/results/BG16850_HYDRO"),
    ),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Bulgaria's National Institute of Meteorology and Hydrology (НИМХ / NIMH), "
    "combining NIMH's 2025 Hydrometric Station Register (https://hydro.bg/bg/data/Registar_XMC_NIMH_2025.pdf) "
    "and NIMH Open Data static metadata (https://info.meteo.bg/openData/static/rekiDataConstB.txt), "
    "reused under NIMH Open Data Terms (Directive (EU) 2019/1024, Directive 2003/4/EC, and INSPIRE "
    "Directive 2007/2/EC). RivRetrieve selected the 68 operational ('оперативна') stations, normalized "
    "Latin/Cyrillic homoglyphs in register text, and projected station_name and water_body_name from "
    "the 2025 Hydrometric Register."
)

STATION_METADATA_FIELDS: tuple[MetadataField, ...] = (
    MetadataField(
        "station_name",
        "station_name",
        source_scope="registar_xmc_nimh_2025",
        source_facts=("source.station.registar_2025_pdf",),
    ),
    MetadataField(
        "water_body_name",
        "river_name",
        source_scope="registar_xmc_nimh_2025",
        source_facts=("source.station.registar_2025_pdf",),
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "bg-nimh-registar-2025-pdf",
    "bg-nimh-reki-data-const-b",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.registar_2025_pdf",
        "source.station.reki_data_const_b",
    ),
    "product": (
        "source.product.opendata_csv_schema",
        "source.product.hydro_bg_semantics",
    ),
    "station_product": (
        "source.station.registar_2025_pdf",
        "source.station.reki_data_const_b",
        "source.product.opendata_csv_schema",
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
    """Bind selected official NIMH source evidence and derived native table to catalogue facts."""
    if any(binding.source_id != "bg_nimh" or binding.transformation is not None for binding in source_bindings):
        raise ValueError("NIMH source bindings must directly identify selected acquisitions")
    facts = tuple(binding_fact for binding in source_bindings for binding_fact in binding.facts)
    required = {fact for group in _CATALOGUE_SOURCE_FACTS.values() for fact in group}
    required.update(
        (
            "source.station.crs_epsg4326",
            "source.provider.terms",
            "source.provider.attribution",
        )
    )
    if missing := required - set(facts):
        raise ValueError(f"Missing NIMH source facts: {sorted(missing)!r}")
    if not any(statement.kind == "terms" for statement in statements):
        raise ValueError("bg_nimh catalogue requires selected NIMH terms statement")

    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id="bg_nimh",
        native_table=native_identity,
        source_records=(
            SourceRecord(
                source_id="bg_nimh",
                issuer="National Institute of Meteorology and Hydrology of Bulgaria (НИМХ / NIMH)",
                operator="NIMH Open Data (https://info.meteo.bg/openData/)",
                acquisitions=acquisitions,
                evidence=tuple(
                    EvidenceReference(
                        evidence_id=item.recording_id,
                        description="Selected official NIMH catalogue source",
                        recording=item,
                    )
                    for item in recordings
                ),
                statements=statements,
            ),
        ),
        fact_bindings=source_bindings,
        fact_universe=facts,
    )
    provenance = complete_transformed_fact_universe(
        provenance,
        ("station.crs",),
        transformation=Transformation(
            name="BGS2005 / WGS84 EPSG:4326 decimal degrees verified against ICPDR DanubeHIS",
            external_inputs=(ExternalFactReference(source_id="bg_nimh", fact="source.station.crs_epsg4326"),),
        ),
        fact_group="canonical_bg_nimh_crs",
    )
    for carrier, source_facts in _CATALOGUE_SOURCE_FACTS.items():
        provenance = complete_transformed_fact_universe(
            provenance,
            tuple(fact for fact in CATALOGUE_FACT_UNIVERSE if fact.startswith(carrier + ".")),
            transformation=Transformation(
                name=f"NIMH source facts to canonical {carrier}",
                external_inputs=tuple(ExternalFactReference(source_id="bg_nimh", fact=fact) for fact in source_facts),
            ),
            fact_group=f"canonical_bg_nimh_{carrier}",
        )
    term_facts = tuple(statement.fact for statement in statements if statement.fact is not None) or (
        "source.provider.terms",
        "source.provider.attribution",
    )
    provenance = complete_transformed_fact_universe(
        provenance,
        ("provider.license", "provider.citation"),
        transformation=Transformation(
            name="NIMH Open Data Terms (consent.js; Directive (EU) 2019/1024, 2003/4/EC, INSPIRE); license unset",
            external_inputs=tuple(ExternalFactReference(source_id="bg_nimh", fact=fact) for fact in term_facts),
        ),
        fact_group="canonical_bg_nimh_terms",
    )
    return complete_transformed_fact_universe(
        provenance,
        tuple(fact for fact in CATALOGUE_FACT_UNIVERSE if fact.startswith("provider.")),
        transformation=Transformation(
            name="RivRetrieve Bulgaria NIMH identity and live operational capabilities",
            kind="authored_constant",
            external_inputs=(),
        ),
        fact_group="canonical_bg_nimh_provider",
    )


CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}
CATALOGUE_BUILD_DECLARATIONS = (
    ("maintenance/catalogue/bg_nimh/official/selection.json", None),
    ("src/rivretrieve/_internal/providers/bg_nimh/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/bg_nimh/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/bg_nimh/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/bg_nimh/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/bg_nimh/generate_catalogue.py", "read_catalogue_sources"),
    ("src/rivretrieve/_internal/providers/bg_nimh/annotations.py", "BG_NIMH_OBSERVATION_SCHEMA"),
    ("src/rivretrieve/_internal/providers/bg_nimh/annotations.py", "BG_NIMH_SERIES_SCHEMA"),
    ("src/rivretrieve/_internal/providers/bg_nimh/station_metadata.py", "project_station_metadata"),
    ("src/rivretrieve/_internal/providers/bg_nimh/series.py", "PRODUCT_SPECS"),
    ("src/rivretrieve/_internal/providers/bg_nimh/series.py", "physical_facts"),
    ("src/rivretrieve/_internal/providers/bg_nimh/series.py", "source_series"),
)
