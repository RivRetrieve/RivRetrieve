"""Germany (Bavaria) LfU GKD Bayern (``de_bayern``) catalogue origins and provenance declarations.

``LfUMap.init`` embeds decimal-degree ``lat`` and ``lon`` coordinates for every river station,
but neither the map HTML nor ``assets/js/maps.js`` states a coordinate reference system for
those coordinates. Following RivRetrieve's strict CRS policy, the catalogue preserves the
coordinates and publishes ``crs`` as ``unknown`` (``NotPublished``).
"""

from __future__ import annotations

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
    Evidence,
    Field,
    FloatConversion,
    NativeColumn,
    NotPublished,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import MetadataField

MAP_ABFLUSS_URL = "https://www.gkd.bayern.de/de/fluesse/abfluss"
MAP_WASSERSTAND_URL = "https://www.gkd.bayern.de/de/fluesse/wasserstand"
MAP_WASSERTEMPERATUR_URL = "https://www.gkd.bayern.de/de/fluesse/wassertemperatur"
IMPRESSUM_URL = "https://www.gkd.bayern.de/de/impressum"

VERIFIED_LICENSE = "Namensnennung 4.0 International (CC BY 4.0)"
VERIFIED_CITATION = "Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue("de_bayern")),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude"), FloatConversion()),
    "longitude": Field(NativeColumn("longitude"), FloatConversion()),
    "crs": NotPublished(Evidence(MAP_ABFLUSS_URL)),
}

WT_ONLY_METADATA_FIELDS: tuple[MetadataField, ...] = (
    MetadataField(
        "station_name",
        "station_name",
        source_scope="gkd_map_pointer",
        source_facts=(
            "source.station.lfumap_abfluss",
            "source.station.lfumap_wasserstand",
            "source.station.lfumap_wassertemperatur",
        ),
    ),
    MetadataField(
        "water_body_name",
        "water_body",
        source_scope="gkd_map_pointer",
        source_facts=(
            "source.station.lfumap_abfluss",
            "source.station.lfumap_wasserstand",
            "source.station.lfumap_wassertemperatur",
        ),
    ),
)

HYDROMETRIC_METADATA_FIELDS: tuple[MetadataField, ...] = (
    *WT_ONLY_METADATA_FIELDS,
    MetadataField(
        "drainage_area",
        "drainage_area_km2",
        source_unit="km2",
        source_scope="gkd_stammdaten_hydrometric",
        source_facts=("source.station.stammdaten_fields",),
        support_facts=("source.station.stammdaten_fields",),
    ),
    MetadataField(
        "elevation",
        "gauge_zero_m",
        source_unit="m",
        datum_field="gauge_zero_unit",
        source_scope="gkd_stammdaten_hydrometric",
        source_facts=("source.station.stammdaten_fields",),
        support_facts=("source.station.pegelnullpunkt_definition",),
        datum_support=("source.station.pegelnullpunkt_definition",),
    ),
)

STATION_METADATA_FIELDS: tuple[MetadataField, ...] = HYDROMETRIC_METADATA_FIELDS

STATION_METADATA_NOTICE = (
    "Station metadata from Bayerisches Landesamt für Umwelt (LfU) Gewässerkundlicher Dienst Bayern "
    "(https://www.gkd.bayern.de/de/fluesse). Station names and water bodies come from the canonical "
    "hydrometric map index (wasserstand, else abfluss, else wassertemperatur for temperature-only sites). "
    "For hydrometric gauges, Einzugsgebiet (km2) and Pegelnullpunktshöhe (m, with verbatim published "
    "datum label such as m NHN (DHHN2016), m NN (DHHN12), or m NN (Alt_System)) are parsed from German "
    "decimal/thousands formatting in Stammdaten HTML into typed Float64 values with '--' mapped to "
    "source_null; raw HTML strings are preserved in native.parquet. Elevation exposes gauge-zero altitude "
    "(Pegelnullpunktshöhe), not ground elevation. Water-temperature-only stations receive no_metadata "
    "for drainage_area and elevation (Geländehöhe is withheld). Download-Daten are licensed under "
    "CC BY 4.0 (Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de)."
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "de-bayern-access-fluesse-map-abfluss",
    "de-bayern-access-fluesse-map-wasserstand",
    "de-bayern-access-fluesse-map-wassertemperatur",
    "de-bayern-catalogue-wt-download-corpus",
    "de-bayern-catalogue-stammdaten-corpus",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.lfumap_abfluss",
        "source.station.lfumap_wasserstand",
        "source.station.lfumap_wassertemperatur",
        "source.station.wt_download_eligibility",
        "source.station.stammdaten_fields",
        "source.station.wt_stammdaten_fields",
        "source.station.pegelnullpunkt_definition",
    ),
    "product": (
        "source.product.download_methodology",
        "source.product.series_meaning_witnesses",
        "source.station_product.daily_table_witnesses",
        "source.station_product.subdaily_table_witnesses",
    ),
    "station_product": (
        "source.station.lfumap_abfluss",
        "source.station.lfumap_wasserstand",
        "source.station.lfumap_wassertemperatur",
        "source.station.wt_download_eligibility",
        "source.product.series_meaning_witnesses",
        "source.station_product.daily_table_witnesses",
        "source.station_product.subdaily_table_witnesses",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id="de_bayern",
    issuer="Bayerisches Landesamt für Umwelt (LfU)",
    operator="Gewässerkundlicher Dienst Bayern (https://www.gkd.bayern.de/)",
    evidence_description="Selected official GKD Bayern catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    carrier_transformation_name="GKD Bayern source facts to canonical {carrier}",
    terms_transformation_name="Selected GKD Bayern /de/impressum CC BY 4.0 Download-Daten licence and LfU attribution",
    provider_transformation_name="RivRetrieve de_bayern identity and capabilities",
    fact_group_prefix="canonical_de_bayern",
    extra_required_facts=("source.provider.license", "source.provider.citation"),
    required_statements=(
        StatementRequirement("license", require_fact=False),
        StatementRequirement("citation", require_fact=False),
    ),
    terms_fallback_facts=("source.provider.license", "source.provider.citation"),
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind verified GKD Bayern originals and derived native table to catalogue facts."""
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
    ("maintenance/catalogue/de_bayern/official/selection.json", None),
    ("src/rivretrieve/_internal/providers/de_bayern/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/de_bayern/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    ("src/rivretrieve/_internal/providers/de_bayern/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    ("src/rivretrieve/_internal/providers/de_bayern/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/de_bayern/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/de_bayern/station_metadata.py", "project_station_metadata"),
    ("src/rivretrieve/_internal/providers/de_bayern/series.py", "PRODUCT_SPECS"),
    ("src/rivretrieve/_internal/providers/de_bayern/series.py", "physical_facts"),
    ("src/rivretrieve/_internal/providers/de_bayern/series.py", "source_identity"),
    ("src/rivretrieve/_internal/providers/de_bayern/series.py", "source_series"),
    ("src/rivretrieve/_internal/providers/de_bayern/generate_catalogue.py", "describe_station_products"),
    ("src/rivretrieve/_internal/providers/de_bayern/generate_catalogue.py", "build_station_codes"),
    ("src/rivretrieve/_internal/providers/de_bayern/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/providers/de_bayern/generate_catalogue.py", "write_catalogue"),
    ("src/rivretrieve/_internal/providers/de_bayern/generate_catalogue.py", "read_catalogue_sources"),
)
