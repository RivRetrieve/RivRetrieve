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
from rivretrieve._internal.catalogues.station_metadata import QuantityParseRule, StationMetadataField

from .plugin import PROVIDER_ID

FLUESSE_URL = "https://www.gkd.bayern.de/de/fluesse"
MAP_ABFLUSS_URL = "https://www.gkd.bayern.de/de/fluesse/abfluss"
MAP_WASSERSTAND_URL = "https://www.gkd.bayern.de/de/fluesse/wasserstand"
MAP_WASSERTEMPERATUR_URL = "https://www.gkd.bayern.de/de/fluesse/wassertemperatur"
IMPRESSUM_URL = "https://www.gkd.bayern.de/de/impressum"

VERIFIED_LICENSE = "Namensnennung 4.0 International (CC BY 4.0)"
VERIFIED_CITATION = "Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude"), FloatConversion()),
    "longitude": Field(NativeColumn("longitude"), FloatConversion()),
    "crs": NotPublished(Evidence(MAP_ABFLUSS_URL)),
}

MAP_POINTER_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "n",
        "String",
        core_column="station_name",
        source_scope="gkd_map_pointer",
        source_facts=(
            "source.station.lfumap_abfluss",
            "source.station.lfumap_wasserstand",
            "source.station.lfumap_wassertemperatur",
        ),
        description=(
            "Station name from the GKD Bayern river map index "
            "(wasserstand, else abfluss, else wassertemperatur for temperature-only sites)."
        ),
        reference_url=FLUESSE_URL,
    ),
    StationMetadataField(
        "g",
        "String",
        core_column="water_body_name",
        source_scope="gkd_map_pointer",
        source_facts=(
            "source.station.lfumap_abfluss",
            "source.station.lfumap_wasserstand",
            "source.station.lfumap_wassertemperatur",
        ),
        description=(
            "Water body name from the GKD Bayern river map index (matches Stammdaten Gewässer across all stations)."
        ),
        reference_url=FLUESSE_URL,
    ),
)

SHARED_STAMMDATEN_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Betreiber",
        "String",
        source_scope="gkd_stammdaten",
        source_facts=("source.station.stammdaten_fields", "source.station.wt_stammdaten_fields"),
        description="Responsible operating authority or agency for the gauging station (German: Betreiber).",
        reference_url=FLUESSE_URL,
    ),
    StationMetadataField(
        "Gemeinde",
        "String",
        source_scope="gkd_stammdaten",
        source_facts=("source.station.stammdaten_fields", "source.station.wt_stammdaten_fields"),
        description="Municipality where the gauging station is located (German: Gemeinde).",
        reference_url=FLUESSE_URL,
    ),
    StationMetadataField(
        "Landkreis",
        "String",
        source_scope="gkd_stammdaten",
        source_facts=("source.station.stammdaten_fields", "source.station.wt_stammdaten_fields"),
        description="Administrative district or independent city containing the station (German: Landkreis).",
        reference_url=FLUESSE_URL,
    ),
)

HYDROMETRIC_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Einzugsgebiet",
        "String",
        core_column="drainage_area_km2",
        source_unit="km2",
        parse_rule=QuantityParseRule(
            inline_suffix="km2",
            decimal_separator=",",
            thousands_separator=".",
        ),
        source_scope="gkd_stammdaten_hydrometric",
        source_facts=("source.station.stammdaten_fields",),
        support_facts=("source.station.stammdaten_fields",),
        description=(
            "Catchment area in square kilometres published in the hydrometric Stammdaten sheet "
            "(German decimal format with inline km2 unit; '--' when unpublished)."
        ),
        reference_url=MAP_ABFLUSS_URL,
    ),
    StationMetadataField(
        "gauge_zero_m",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        datum_field="gauge_zero_unit",
        datum_dtype="String",
        source_scope="gkd_stammdaten_hydrometric",
        source_facts=("source.station.stammdaten_fields",),
        support_facts=("source.station.pegelnullpunkt_definition",),
        datum_support=("source.station.pegelnullpunkt_definition",),
        description=(
            "Gauge-zero altitude (Pegelnullpunktshöhe) in metres parsed from the hydrometric "
            "Stammdaten sheet above the station's published vertical datum, not ground elevation."
        ),
        reference_url=MAP_WASSERSTAND_URL,
    ),
    StationMetadataField(
        "Pegelnullpunktshöhe",
        "String",
        source_unit="m",
        source_scope="gkd_stammdaten_hydrometric",
        source_facts=("source.station.stammdaten_fields",),
        support_facts=("source.station.pegelnullpunkt_definition",),
        description=(
            "Verbatim gauge-zero altitude string from the hydrometric Stammdaten sheet combining "
            "value, metre unit, and vertical datum (m NHN (DHHN2016), m NN (DHHN12), or "
            "m NN (Alt_System); '--' when unpublished)."
        ),
        reference_url=MAP_WASSERSTAND_URL,
    ),
    StationMetadataField(
        "Flusskilometer",
        "String",
        source_unit="km",
        source_scope="gkd_stammdaten_hydrometric",
        source_facts=("source.station.stammdaten_fields",),
        support_facts=("source.station.stammdaten_fields",),
        description=(
            "Verbatim river kilometre string along the watercourse from the hydrometric Stammdaten "
            "sheet (German decimal format with inline km unit; '--' when unpublished)."
        ),
        reference_url=MAP_WASSERSTAND_URL,
    ),
)

WT_ONLY_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Geländehöhe",
        "String",
        source_unit="m",
        source_scope="gkd_stammdaten_wassertemperatur",
        source_facts=("source.station.wt_stammdaten_fields",),
        support_facts=("source.station.wt_stammdaten_fields",),
        description=(
            "Verbatim ground elevation string from the water-temperature-only Stammdaten sheet "
            "(metres above historic NN, m ü. NN); kept separate from core elevation_m because "
            "it is ground height rather than gauge-zero altitude."
        ),
        reference_url=MAP_WASSERTEMPERATUR_URL,
    ),
    StationMetadataField(
        "Beobachtet seit",
        "String",
        source_scope="gkd_stammdaten_wassertemperatur",
        source_facts=("source.station.wt_stammdaten_fields",),
        description=(
            "Year observations began as published on the water-temperature-only Stammdaten sheet "
            "(German: Beobachtet seit; null when blank)."
        ),
        reference_url=MAP_WASSERTEMPERATUR_URL,
    ),
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    *MAP_POINTER_METADATA_FIELDS,
    *SHARED_STAMMDATEN_METADATA_FIELDS,
    *HYDROMETRIC_METADATA_FIELDS,
    *WT_ONLY_METADATA_FIELDS,
)

STATION_METADATA_NOTICE = (
    "Station metadata from Bayerisches Landesamt für Umwelt (LfU) Gewässerkundlicher Dienst Bayern "
    "(https://www.gkd.bayern.de/de/fluesse), captured on 2026-12-04. Station names (n) and water bodies (g) "
    "come from the river map index (wasserstand, else abfluss, else wassertemperatur for temperature-only sites), "
    "and Betreiber, Gemeinde, and Landkreis come from every station's Stammdaten HTML sheet. Hydrometric gauges "
    "(gkd_stammdaten_hydrometric in source_scopes) populate core drainage_area_km2 from Einzugsgebiet (with '--' "
    "mapped to null in core and preserved verbatim in extra=True; three canal or bypass gauges publish '0,00 km2' "
    "verbatim) and core elevation_m and elevation_datum from Pegelnullpunktshöhe (gauge-zero altitude above "
    "m NHN (DHHN2016), m NN (DHHN12), or m NN (Alt_System), not ground elevation), alongside verbatim Flusskilometer. "
    "Water-temperature-only stations (gkd_stammdaten_wassertemperatur in source_scopes) leave core drainage_area_km2, "
    "elevation_m, and elevation_datum null and expose verbatim Geländehöhe (ground height in m ü. NN) and "
    "Beobachtet seit in extra=True. Download-Daten are licensed under CC BY 4.0 "
    "(Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de)."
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
    provider_id=str(PROVIDER_ID),
    issuer="Bayerisches Landesamt für Umwelt (LfU)",
    operator="Gewässerkundlicher Dienst Bayern (https://www.gkd.bayern.de/)",
    evidence_description="Selected official GKD Bayern catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    carrier_transformation_name="GKD Bayern source facts to canonical {carrier}",
    terms_transformation_name="Selected GKD Bayern /de/impressum CC BY 4.0 Download-Daten licence and LfU attribution",
    provider_transformation_name=f"RivRetrieve {PROVIDER_ID} identity and capabilities",
    fact_group_prefix=f"canonical_{PROVIDER_ID}",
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
    (f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py", "project_station_metadata"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_identity"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_series"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "describe_station_products"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_station_codes"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "write_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
