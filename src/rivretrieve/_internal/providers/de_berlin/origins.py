"""Germany (Berlin) Wasserportal Berlin (``de_berlin``) catalogue origins, metadata, and provenance declarations.

Coordinate conversion: ``tabelle_ow`` publishes projected UTM Zone 33N coordinates
(``rechtswert``, ``hochwert``; ``Projektion = UTM 33N``) across all 118 hosted
hydrometric stations (sub-meter floating-point precision on WSV gauges).
``PyprojCrsConversion`` reprojects ``(rechtswert, hochwert)`` from ``EPSG:32633``
to ``EPSG:4326``, and ``ConstantCrsConversion`` assigns ``crs="EPSG:4326"``.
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
    ConstantCrsConversion,
    ConversionName,
    Field,
    NativeColumn,
    PyprojCrsConversion,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

PROVIDER_NAME = "Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU) — Wasserportal Berlin"

WASSERPORTAL_URL = "https://wasserportal.berlin.de/"
TABELLE_OW_URL = "https://wasserportal.berlin.de/start.php?anzeige=tabelle_ow&messanzeige=ms_all"
GETTING_DATA_PDF_URL = "https://wasserportal.berlin.de/download/wasserportal_berlin_getting_data.pdf"
CKAN_PACKAGE_URL = "https://datenregister.berlin.de/api/3/action/package_show?id=wasserportal-berlin"
DL_DE_BY_2_0_URL = "https://www.govdata.de/dl-de/by-2-0"

VERIFIED_LICENSE = "dl-de/by-2-0"
VERIFIED_TERMS = (
    "(1) Jede Nutzung ist unter den Bedingungen dieser „Datenlizenz Deutschland – Namensnennung – "
    'Version 2.0" zulässig.'
)
VERIFIED_CITATION = "Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]"

_X_COL = NativeColumn("rechtswert")
_Y_COL = NativeColumn("hochwert")

_UTM33_TO_WGS84 = PyprojCrsConversion(
    ConversionName("utm33_epsg32633_to_wgs84"),
    source_crs="EPSG:32633",
    target_crs="EPSG:4326",
    x_column=_X_COL,
    y_column=_Y_COL,
    require_complete_pair=True,
    strict_numeric=True,
)
_UTM33_CRS = ConstantCrsConversion(
    ConversionName("utm33_epsg32633_to_wgs84_crs"),
    crs="EPSG:4326",
    coordinate_columns=(_X_COL, _Y_COL),
    on_missing="unknown",
    require_complete_pair=True,
    strict_numeric=True,
)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(_Y_COL, _UTM33_TO_WGS84),
    "longitude": Field(_X_COL, _UTM33_TO_WGS84),
    "crs": Field(_X_COL, _UTM33_CRS),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt "
    "(SenMVKU), Wasserportal Berlin (https://wasserportal.berlin.de/; technical operation by "
    "Senatsverwaltung für Stadtentwicklung, Bauen und Wohnen), published under Datenlizenz "
    "Deutschland – Namensnennung – Version 2.0 (dl-de/by-2-0; attribution: "
    "'Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]'). Covers 118 hosted "
    "surface-water stations (65 Land Berlin ows gauges, 12 Land Berlin owq water-temperature "
    "stations, 40 WSV federal waterway wws/wdf gauges, and 1 Land Mecklenburg-Vorpommern wws/wdf "
    "gauge, 5811000 Bolt OP), all in UTM 33N (EPSG:32633) reprojected to EPSG:4326 with zero "
    "outliers. Excludes 14 external-link Land Brandenburg (GK4) rows, 56 Probenahme (opq) rows, "
    "and 39 Badegewässerqualität (bgqs) rows. Core elevation_m and elevation_datum reflect "
    "gauge-zero altitude (Pegelnullpunkt in m +NHN, not ground elevation) on all 106 stage gauges "
    "and are null on the 12 owq water-temperature-only stations; drainage_area_km2 is null "
    "because neither Wasserportal Berlin nor Berlin's GDI WFS publishes catchment area. "
    "40 WSV gauges overlap de_pegelonline (adding multi-decade daily history beyond PEGELONLINE's "
    "rolling window) and 1 Land Berlin gauge overlaps de_niwis."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Messstellenname",
        "String",
        core_column="station_name",
        source_scope="wasserportal_tabelle_ow",
        source_facts=("source.station.tabelle_ow",),
        description="Official station name from Wasserportal Berlin's surface-water station table (tabelle_ow).",
        reference_url=TABELLE_OW_URL,
    ),
    StationMetadataField(
        "Gewässer",
        "String",
        core_column="water_body_name",
        source_scope="wasserportal_tabelle_ow",
        source_facts=("source.station.tabelle_ow",),
        description="Official German water-body name (Gewässer) from Wasserportal Berlin's station table.",
        reference_url=TABELLE_OW_URL,
    ),
    StationMetadataField(
        "Pegelnullpunkt (m +NHN)",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        datum_field="pegelnullpunkt_datum",
        datum_dtype="String",
        source_scope="wasserportal_tabelle_ow",
        source_facts=("source.station.station_info",),
        support_facts=("source.station.pegelnullpunkt_nhn",),
        datum_support=("source.station.pegelnullpunkt_nhn",),
        description=(
            "Gauge-zero altitude (Pegelnullpunkt) in metres above Normalhöhennull (NHN) from each "
            "stage gauge's station info page (gauge zero, not ground elevation); null on the 12 "
            "owq water-temperature-only stations."
        ),
        reference_url=WASSERPORTAL_URL,
    ),
    StationMetadataField(
        "Betreiber",
        "String",
        source_scope="wasserportal_tabelle_ow",
        source_facts=("source.station.tabelle_ow",),
        description=(
            "Operating authority published in Wasserportal Berlin's station table "
            "(Land Berlin, WSV, or Land Mecklenburg-Vorpommern)."
        ),
        reference_url=TABELLE_OW_URL,
    ),
    StationMetadataField(
        "Ausprägung",
        "String",
        source_scope="wasserportal_tabelle_ow",
        source_facts=("source.station.tabelle_ow",),
        description=(
            "Station hydrometric classification published in Wasserportal Berlin's station table "
            "(Wasserstand, Wasserstand | Durchfluss, Online-Messstelle, or Messstation)."
        ),
        reference_url=TABELLE_OW_URL,
    ),
    StationMetadataField(
        "Flusskilometer",
        "Float64",
        source_scope="wasserportal_tabelle_ow",
        source_facts=("source.station.tabelle_ow",),
        description=(
            "River stationing value (Flusskilometer) from Wasserportal Berlin's station table "
            "(blank and 'keine Angabe' mapped to null; no explicit unit suffix is printed in the header)."
        ),
        reference_url=TABELLE_OW_URL,
    ),
    StationMetadataField(
        "Messstellenstatus",
        "String",
        source_scope="wasserportal_tabelle_ow",
        source_facts=("source.station.tabelle_ow",),
        description=(
            "Operational status published for Land Berlin stations (Aktiv, Inaktiv, Defekt, "
            "Inbetriebnahme); null on WSV and Land Mecklenburg-Vorpommern rows."
        ),
        reference_url=TABELLE_OW_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "de-berlin-access-2026-12-31",
    "de-berlin-catalogue-2026-12-31",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.tabelle_ow",
        "source.station.station_info",
    ),
    "product": (
        "source.product.wasserportal_routes",
        "source.product.series_meaning_witnesses",
    ),
    "station_product": (
        "source.station.tabelle_ow",
        "source.station_product.messwerte_membership",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU)",
    operator="Senatsverwaltung für Stadtentwicklung, Bauen und Wohnen — Wasserportal Berlin",
    evidence_description="Selected official Wasserportal Berlin / Berlin Open Data / GovData recording from {source_url}",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.pegelnullpunkt_nhn",
        "source.provider.license_dl_de_by",
        "source.provider.citation_ckan",
    ),
    terms_source_facts=(
        "source.provider.license_dl_de_by",
        "source.provider.citation_ckan",
    ),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("terms", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    carrier_transformation_name="Wasserportal Berlin source facts to canonical {carrier}",
    terms_transformation_name="Selected Wasserportal Berlin dl-de/by-2-0 licence and CKAN attribution",
    provider_transformation_name="RivRetrieve de_berlin provider identity and Step 2 catalogue capabilities",
)


def build_acquisition_provenance(
    *,
    native_table: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...],
) -> AcquisitionProvenance:
    """Build complete ``de_berlin`` catalogue provenance from verified retained recordings."""
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_table,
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "DE_BERLIN_OBSERVATION_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_product_rows"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "describe_associations"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
