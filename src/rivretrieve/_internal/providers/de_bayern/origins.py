"""Bavaria LfU GKD Bayern (``de_bayern``) catalogue origins and provenance declarations."""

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

PROVIDER_ID = "de_bayern"
PROVIDER_NAME = "Bayerisches Landesamt für Umwelt (LfU), Gewässerkundlicher Dienst Bayern (GKD)"

CRS_SUPPORT = "https://www.gkd.bayern.de/de/fluesse/wasserstand"
LICENSE_URL = "https://www.gkd.bayern.de/de/impressum"

VERIFIED_LICENSE = "Namensnennung 4.0 International (CC BY 4.0)"
VERIFIED_CITATION = "Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(PROVIDER_ID)),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_SUPPORT)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Bayerisches Landesamt für Umwelt (LfU), Gewässerkundlicher Dienst Bayern "
    "(https://www.gkd.bayern.de/), published via LfUMap.init river indexes (/de/fluesse/{abfluss,"
    "wasserstand,wassertemperatur}) and per-station Stammdaten pages under Creative Commons Attribution "
    "4.0 International ('Namensnennung 4.0 International (CC BY 4.0)', attribution: "
    "'Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de'). RivRetrieve exposes published "
    "station names, water-body names, drainage areas (Einzugsgebiet in km2), and gauge-zero elevations "
    "(Pegelnullpunktshöhe in m with verbatim vertical datum suffix) for hydrometric gauges; water-temperature-only "
    "Stammdaten pages omit Einzugsgebiet and Pegelnullpunktshöhe (publishing ground Geländehöhe instead, "
    "which is withheld from gauge-zero elevation) and carry no_metadata for those two roles."
)

HYDROMETRIC_METADATA_FIELDS: tuple[MetadataField, ...] = (
    MetadataField(
        "station_name",
        "station_name",
        source_scope="gkd_hydrometric_stammdaten",
        source_facts=(
            "source.station.lfumap_abfluss",
            "source.station.lfumap_wasserstand",
            "source.station.stammdaten_fields",
        ),
    ),
    MetadataField(
        "water_body_name",
        "water_body",
        source_scope="gkd_hydrometric_stammdaten",
        source_facts=(
            "source.station.lfumap_abfluss",
            "source.station.lfumap_wasserstand",
            "source.station.stammdaten_fields",
        ),
    ),
    MetadataField(
        "drainage_area",
        "drainage_area_km2",
        "km2",
        source_scope="gkd_hydrometric_stammdaten",
        source_facts=("source.station.stammdaten_fields",),
    ),
    MetadataField(
        "elevation",
        "gauge_zero_m",
        "m",
        source_scope="gkd_hydrometric_stammdaten",
        source_facts=("source.station.stammdaten_fields",),
        support_facts=("source.station.pegelnullpunkt_definition",),
        datum_field="gauge_zero_unit",
        datum_support=("source.station.pegelnullpunkt_definition",),
    ),
)

WT_ONLY_METADATA_FIELDS: tuple[MetadataField, ...] = (
    MetadataField(
        "station_name",
        "station_name",
        source_scope="gkd_temperature_stammdaten",
        source_facts=("source.station.lfumap_wassertemperatur", "source.station.wt_stammdaten_fields"),
    ),
    MetadataField(
        "water_body_name",
        "water_body",
        source_scope="gkd_temperature_stammdaten",
        source_facts=("source.station.lfumap_wassertemperatur", "source.station.wt_stammdaten_fields"),
    ),
)

STATION_METADATA_FIELDS: tuple[MetadataField, ...] = (
    *HYDROMETRIC_METADATA_FIELDS,
    *WT_ONLY_METADATA_FIELDS,
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.lfumap_abfluss",
        "source.station.lfumap_wasserstand",
        "source.station.lfumap_wassertemperatur",
        "source.station.stammdaten_fields",
        "source.station.wt_stammdaten_fields",
        "source.station.wt_download_eligibility",
    ),
    "product": (
        "source.station_product.daily_table_witnesses",
        "source.station_product.subdaily_table_witnesses",
        "source.product.download_methodology",
        "source.station.pegelnullpunkt_definition",
    ),
    "station_product": (
        "source.station.lfumap_abfluss",
        "source.station.lfumap_wasserstand",
        "source.station.lfumap_wassertemperatur",
        "source.station.wt_download_eligibility",
        "source.station_product.daily_table_witnesses",
        "source.station_product.subdaily_table_witnesses",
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
    """Bind selected official GKD Bayern source evidence and derived native table to catalogue facts."""
    if any(binding.source_id != PROVIDER_ID or binding.transformation is not None for binding in source_bindings):
        raise ValueError("GKD Bayern source bindings must directly identify selected acquisitions")
    facts = tuple(fact for binding in source_bindings for fact in binding.facts)
    required = {fact for group in _CATALOGUE_SOURCE_FACTS.values() for fact in group}
    required.update(("source.provider.license", "source.provider.citation"))
    if missing := required - set(facts):
        raise ValueError(f"Missing de_bayern source facts: {sorted(missing)!r}")
    if not any(statement.kind == "license" and statement.fact is not None for statement in statements):
        raise ValueError("de_bayern catalogue requires selected license evidence")
    if not any(statement.kind == "citation" and statement.fact is not None for statement in statements):
        raise ValueError("de_bayern catalogue requires selected citation evidence")

    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id=PROVIDER_ID,
        fact_universe=facts,
        native_table=native_identity,
        source_records=(
            SourceRecord(
                source_id=PROVIDER_ID,
                issuer="Bayerisches Landesamt für Umwelt (LfU)",
                operator="Gewässerkundlicher Dienst Bayern (GKD Bayern)",
                acquisitions=acquisitions,
                evidence=tuple(
                    EvidenceReference(
                        evidence_id=rec.recording_id,
                        description=f"Captured GKD Bayern public response from {rec.source_url}",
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
                name=f"RivRetrieve de_bayern {carrier} catalogue table derivation",
                external_inputs=tuple(ExternalFactReference(source_id=PROVIDER_ID, fact=fact) for fact in source_facts),
            ),
            fact_group=f"canonical_de_bayern_{carrier}",
        )
    provenance = complete_transformed_fact_universe(
        provenance,
        ("provider.license", "provider.citation"),
        transformation=Transformation(
            kind="derived_value",
            name="RivRetrieve de_bayern verbatim CC BY 4.0 and LfU attribution binding",
            external_inputs=(
                ExternalFactReference(source_id=PROVIDER_ID, fact="source.provider.license"),
                ExternalFactReference(source_id=PROVIDER_ID, fact="source.provider.citation"),
            ),
        ),
        fact_group="canonical_de_bayern_terms",
    )
    return complete_transformed_fact_universe(
        provenance,
        tuple(fact for fact in CATALOGUE_FACT_UNIVERSE if fact.startswith("provider.")),
        transformation=Transformation(
            kind="authored_constant",
            name="RivRetrieve de_bayern identity and live observation capabilities",
            external_inputs=(),
        ),
        fact_group="canonical_de_bayern_provider",
    )


NATIVE_TABLE_ACQUISITION_IDS = (
    "de-bayern-access-fluesse-map-abfluss",
    "de-bayern-access-fluesse-map-wasserstand",
    "de-bayern-access-fluesse-map-wassertemperatur",
    "de-bayern-catalogue-stammdaten-corpus",
    "de-bayern-catalogue-wt-download-corpus",
)

CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}

CATALOGUE_BUILD_DECLARATIONS: tuple[tuple[str, str | None], ...] = (
    ("maintenance/catalogue/de_bayern/official/selection.json", None),
    ("src/rivretrieve/_internal/providers/de_bayern/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/de_bayern/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    ("src/rivretrieve/_internal/providers/de_bayern/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    ("src/rivretrieve/_internal/providers/de_bayern/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/de_bayern/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/de_bayern/annotations.py", "DE_BAYERN_SERIES_SCHEMA"),
    ("src/rivretrieve/_internal/providers/de_bayern/series.py", "PRODUCT_SPECS"),
    ("src/rivretrieve/_internal/providers/de_bayern/series.py", "product_physical_facts"),
    ("src/rivretrieve/_internal/providers/de_bayern/series.py", "build_source_descriptions"),
    ("src/rivretrieve/_internal/providers/de_bayern/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/de_bayern/generate_catalogue.py", "read_catalogue_sources"),
    ("src/rivretrieve/_internal/providers/de_bayern/station_metadata.py", "project_station_metadata"),
)

__all__ = [
    "CATALOGUE_BUILD_DECLARATIONS",
    "CATALOGUE_SUPPORTING_INPUTS",
    "CRS_SUPPORT",
    "HYDROMETRIC_METADATA_FIELDS",
    "LICENSE_URL",
    "NATIVE_TABLE_ACQUISITION_IDS",
    "PROVIDER_ID",
    "PROVIDER_NAME",
    "STATION_CATALOGUE_ORIGINS",
    "STATION_METADATA_FIELDS",
    "STATION_METADATA_NOTICE",
    "VERIFIED_CITATION",
    "VERIFIED_LICENSE",
    "WT_ONLY_METADATA_FIELDS",
    "build_acquisition_provenance",
]
