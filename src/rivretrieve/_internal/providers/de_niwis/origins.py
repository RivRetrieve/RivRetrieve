"""Germany (Nationwide) BfG/LAWA NIWIS (``de_niwis``) catalogue origins and provenance declarations.

Coordinate CRS: NIWIS ``/api/daten/stammdaten`` publishes decimal-degree
``breite`` and ``laenge`` coordinates, but neither ``/api/redaktion/215`` (API
documentation), ``/api/redaktion/203`` (Glossar), ``/api/redaktion/207``
(Anwendungshandbuch, which mentions only map mouse coordinates in
``EPSG:3857``), nor the NIWIS frontend bundles declare a coordinate reference
system for those fields. Following RivRetrieve's strict CRS policy, the
catalogue preserves ``breite`` and ``laenge`` verbatim and publishes
``crs="unknown"`` via ``NotPublished``.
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
    NativeColumn,
    NotPublished,
    NullableFloatConversion,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

API_DOCS_URL = "https://niwis-online.de/api/redaktion/215"
GLOSSAR_URL = "https://niwis-online.de/api/redaktion/203"
DATENQUELLEN_URL = "https://niwis-online.de/api/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("breite"), NullableFloatConversion()),
    "longitude": Field(NativeColumn("laenge"), NullableFloatConversion()),
    "crs": NotPublished(Evidence(API_DOCS_URL)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Bundesanstalt für Gewässerkunde (BfG) / LAWA NIWIS "
    "(https://niwis-online.de/api/daten). NIWIS aggregates 395 curated surface-water gauges "
    "across 15 German jurisdictions (WSV Federal plus 14 Länder) under per-station open licences "
    "(dl-zero-de/2.0, dl-by-de/2.0 / dl-de/by-2-0, cc-by/4.0, and cc by-sa 3.0 on 10 gauges: "
    "all 9 Mecklenburg-Vorpommern DEMV gauges plus jointly operated DESM_DEXX581000 Mirow OP, "
    "which carry a ShareAlike requirement). Exact per-station lizenz, landcode, institution, and "
    "betreiber values are exposed in extra columns; note that the portal's DATENQUELLEN_UND_LIZENZEN "
    "prose cards print CC BY 2.0 for 10 states where /messstelle.lizenz states dl-zero-de/2.0 or "
    "dl-by-de/2.0 / dl-de/by-2-0 (all listed licences are open). Elevation exposes hoehePnp in metres "
    "as gauge-zero altitude (Pegelnullpunkt) above the station's verbatim hoehensystem vertical datum, "
    "not ground elevation. Agency remarks in bemerkung preserve the source string '0' verbatim on "
    "16 DENW (LANUV NRW) stations. Source names, datum labels, and absence states remain unchanged."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
        description="Station name from NIWIS /api/daten/stammdaten.",
        reference_url=API_DOCS_URL,
    ),
    StationMetadataField(
        "gewaesser",
        "String",
        core_column="water_body_name",
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
        description="Water body name (German: Gewässer) from NIWIS /api/daten/stammdaten.",
        reference_url=API_DOCS_URL,
    ),
    StationMetadataField(
        "ezgGroesse",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km²",
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
        support_facts=("source.station.ezg_groesse_unit",),
        description="Catchment area in square kilometres (German: EZG-Größe [km²]).",
        reference_url=GLOSSAR_URL,
    ),
    StationMetadataField(
        "hoehePnp",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        datum_field="hoehensystem",
        datum_dtype="String",
        datum_support=("source.station.pegelnullpunkt_unit_and_datum",),
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
        support_facts=("source.station.pegelnullpunkt_unit_and_datum",),
        description=(
            "Gauge-zero altitude (Pegelnullpunkt) in metres above the station's verbatim "
            "hoehensystem vertical datum, not ground elevation."
        ),
        reference_url=GLOSSAR_URL,
    ),
    StationMetadataField(
        "landcode",
        "String",
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
        description=(
            "German jurisdiction code (Bundesland or federal WSV): DEXX for federal waterways "
            "plus 14 state codes (such as DEBY, DENW, and DETH)."
        ),
        reference_url=DATENQUELLEN_URL,
    ),
    StationMetadataField(
        "lizenz",
        "String",
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
        description=(
            "Per-station open licence string published by NIWIS (dl-zero-de/2.0, dl-by-de/2.0, "
            "dl-de/by-2-0, cc-by/4.0, or ShareAlike cc by-sa 3.0 on 10 gauges)."
        ),
        reference_url=DATENQUELLEN_URL,
    ),
    StationMetadataField(
        "institution",
        "String",
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
        description="Originating federal or state water authority name (German: Institution), used for source attribution.",
        reference_url=DATENQUELLEN_URL,
    ),
    StationMetadataField(
        "betreiber",
        "String",
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
        description="Operating agency or regional office responsible for the gauge (German: Betreiber).",
        reference_url=GLOSSAR_URL,
    ),
    StationMetadataField(
        "gkz",
        "Int64",
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
    ),
    StationMetadataField(
        "lageGewaesser",
        "String",
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
    ),
    StationMetadataField(
        "bemerkung",
        "String",
        source_scope="niwis_stammdaten",
        source_facts=("source.station.messstelle_and_stammdaten",),
        description=(
            "Agency remarks on gauge regulation, hydrometric conditions, or site changes "
            "(German: Bemerkungen); preserves '0' verbatim on 16 DENW (LANUV NRW) stations."
        ),
        reference_url=API_DOCS_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = ("de-niwis-catalogue-2026-12-20",)

_CATALOGUE_SOURCE_FACTS = {
    "station": ("source.station.messstelle_and_stammdaten",),
    "product": (
        "source.product.niwis_daily_routes",
        "source.product.series_meaning_witnesses",
    ),
    "station_product": (
        "source.station.messstelle_and_stammdaten",
        "source.station_product.abfluss_membership",
        "source.station_product.wasserstand_membership",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Bundesanstalt für Gewässerkunde (BfG) / Bund/Länder-Arbeitsgemeinschaft Wasser (LAWA)",
    evidence_description="Selected official BfG/LAWA NIWIS recording from {source_url}",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.ezg_groesse_unit",
        "source.station.pegelnullpunkt_unit_and_datum",
        "source.provider.terms_nutzungsbedingungen",
        "source.provider.terms_datenquellen",
    ),
    terms_source_facts=(
        "source.provider.terms_nutzungsbedingungen",
        "source.provider.terms_datenquellen",
    ),
    required_statements=(StatementRequirement("terms", require_fact=True),),
    forbidden_statement_kinds=("license", "citation"),
    carrier_transformation_name=(
        "BfG/LAWA NIWIS source facts to canonical {carrier}; unestablished temporal facts remain source-silent"
    ),
    terms_transformation_name="Selected BfG/LAWA NIWIS multi-licence terms and attribution notice",
    provider_transformation_name=f"RivRetrieve {PROVIDER_ID} identity and offline catalogue capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official BfG/LAWA NIWIS evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "DE_NIWIS_OBSERVATION_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_product_rows"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "describe_associations"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
