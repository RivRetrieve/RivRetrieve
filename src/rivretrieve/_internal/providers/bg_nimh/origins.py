"""Bulgaria NIMH source declarations for offline river station discovery."""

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
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    FloatConversion,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    CanonicalCompletion,
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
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
    "Latin/Cyrillic homoglyphs in Cyrillic register text cells, and preserved verbatim Bulgarian column "
    "headers (пункт, река, стар № ХМС, водно тяло, честота (воден стоеж), and БАСЕЙН)."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "пункт",
        "String",
        core_column="station_name",
        source_scope="registar_xmc_nimh_2025",
        source_facts=("source.station.registar_2025_pdf",),
    ),
    StationMetadataField(
        "река",
        "String",
        core_column="water_body_name",
        source_scope="registar_xmc_nimh_2025",
        source_facts=("source.station.registar_2025_pdf",),
    ),
    StationMetadataField(
        "стар № ХМС",
        "String",
        source_scope="registar_xmc_nimh_2025",
        source_facts=("source.station.registar_2025_pdf",),
    ),
    StationMetadataField(
        "водно тяло",
        "String",
        source_scope="registar_xmc_nimh_2025",
        source_facts=("source.station.registar_2025_pdf",),
    ),
    StationMetadataField(
        "честота (воден стоеж)",
        "String",
        source_scope="registar_xmc_nimh_2025",
        source_facts=("source.station.registar_2025_pdf",),
    ),
    StationMetadataField(
        "БАСЕЙН",
        "String",
        source_scope="reki_data_const_b",
        source_facts=("source.station.reki_data_const_b",),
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


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="National Institute of Meteorology and Hydrology of Bulgaria (НИМХ / NIMH)",
    operator="NIMH Open Data (https://info.meteo.bg/openData/)",
    evidence_description="Selected official NIMH catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.crs_epsg4326",
        "source.provider.terms",
        "source.provider.attribution",
    ),
    required_statements=(StatementRequirement("terms", require_fact=False),),
    pre_carrier_completions=(
        CanonicalCompletion(
            facts=("station.crs",),
            transformation=Transformation(
                name="BGS2005 / WGS84 EPSG:4326 decimal degrees verified against ICPDR DanubeHIS",
                external_inputs=(
                    ExternalFactReference(source_id=str(PROVIDER_ID), fact="source.station.crs_epsg4326"),
                ),
            ),
            fact_group=f"canonical_{PROVIDER_ID}_crs",
        ),
    ),
    carrier_transformation_name="NIMH source facts to canonical {carrier}",
    terms_transformation_name="NIMH Open Data Terms (consent.js; Directive (EU) 2019/1024, 2003/4/EC, INSPIRE); license unset",
    terms_fallback_facts=("source.provider.terms", "source.provider.attribution"),
    provider_transformation_name="RivRetrieve Bulgaria NIMH identity and live operational capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official NIMH source evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "BG_NIMH_OBSERVATION_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "BG_NIMH_SERIES_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_series"),
)
