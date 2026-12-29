"""Slovenia ARSO source declarations for offline river station discovery.

Coordinate conversion: ARSO publishes national grid coordinates ``GKY`` (easting)
and ``GKX`` (northing) in Slovene National Grid ``D48 / Gauss-Kruger`` (``EPSG:3912``;
explicitly labelled ``GKY (D48)`` / ``GKX (D48)`` in ARSO's statutory ZDMHS
``Register-infrastrukture-ARSO.pdf`` and ``Spisek vodomernih postaj_okt2019.xlsx``).
Pre-computed ``LON``/``LAT`` columns in ``Spisek`` and ``Program_2021`` carry a
systematic ~370–440 m eastward datum-shift error and are never used; instead,
``PyprojCrsConversion`` transforms ``(gky, gkx)`` via ``EPSG:3912 -> EPSG:4326``
(verified against ARSO's real-time ``hidro_podatki_zadnji.xml`` ``wgs84_*`` tags
to < 0.7 m). Seven legacy archive gauges without published coordinates in any
ARSO inventory keep ``latitude=None``, ``longitude=None``, and ``crs="unknown"``.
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

_D48GK_TO_WGS84 = PyprojCrsConversion(
    ConversionName("d48gk_epsg3912_to_wgs84"),
    source_crs="EPSG:3912",
    target_crs="EPSG:4326",
    x_column=NativeColumn("gky"),
    y_column=NativeColumn("gkx"),
    require_complete_pair=True,
    strict_numeric=True,
)
_D48GK_CRS = ConstantCrsConversion(
    ConversionName("d48gk_to_wgs84_crs"),
    crs="EPSG:4326",
    coordinate_columns=(NativeColumn("gky"), NativeColumn("gkx")),
    on_missing="unknown",
    require_complete_pair=True,
    strict_numeric=True,
)


STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("sifra")),
    "latitude": Field(NativeColumn("gkx"), _D48GK_TO_WGS84),
    "longitude": Field(NativeColumn("gky"), _D48GK_TO_WGS84),
    "crs": Field(NativeColumn("gky"), _D48GK_CRS),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Agencija Republike Slovenije za okolje (ARSO), published through the ARSO "
    "hydrological archive (https://vode.arso.gov.si/hidarhiv/) and listed on Open Data Slovenia "
    "(https://podatki.gov.si/) under Creative Commons Attribution 4.0 International (CC BY 4.0) with "
    "required attribution to Agencija Republike Slovenije za okolje (ARSO). RivRetrieve selected the "
    "declared station metadata fields (preserving documented ARSO indeterminable-catchment codes "
    "88888.88 and 99999.99 verbatim as native values); source strings and absence states remain unchanged."
)

_ARSO_ARCHIVE_URL = "https://vode.arso.gov.si/hidarhiv/"

SPISEK_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "VODOMERNA POSTAJA",
        "String",
        core_column="station_name",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        description="Gauging station name in the ARSO Spisek vodomernih postaj workbook.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "VODOTOK",
        "String",
        core_column="water_body_name",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        description="Watercourse name in the ARSO Spisek vodomernih postaj workbook.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "ZALEDJE - F (km2)",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        support_facts=(
            "source.station.spisek_legenda_sentinels",
            "source.station.program_2021_sentinels",
        ),
        description="Catchment area in square kilometres from ARSO Spisek (88888.88 and 99999.99 indicate indeterminable area per LEGENDA).",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "STACIONAŽA (km)",
        "Float64",
        source_unit="km",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        description="River chainage (distance along the watercourse) in kilometres from ARSO Spisek.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "AKTIVNOST",
        "String",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        description="Station operational status code in ARSO Spisek (D for active, N for inactive or decommissioned).",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "H_od",
        "Int64",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        description="First year with water-level (H) data in the ARSO database per Spisek LEGENDA.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "H_do",
        "Int64",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        description="Last year with water-level (H) data in the ARSO database per Spisek LEGENDA.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "Q_od",
        "Int64",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        description="First year with discharge (Q) data in the ARSO database per Spisek LEGENDA.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "Q_do",
        "Int64",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        description="Last year with discharge (Q) data in the ARSO database per Spisek LEGENDA.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "T_od",
        "Int64",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        description="First year with water-temperature (T) data in the ARSO database per Spisek LEGENDA.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "T_do",
        "Int64",
        source_scope="spisek_vodomernih_postaj",
        source_facts=("source.station.spisek_registry",),
        description="Last year with water-temperature (T) data in the ARSO database per Spisek LEGENDA.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
)

Q_STATS_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Postaja",
        "String",
        core_column="station_name",
        source_scope="q_obdobne_stat",
        source_facts=("source.station.q_stats_rescue",),
        description="Station name in the ARSO periodic discharge-statistics workbook.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "Vodotok",
        "String",
        core_column="water_body_name",
        source_scope="q_obdobne_stat",
        source_facts=("source.station.q_stats_rescue",),
        description="Watercourse name in the ARSO periodic discharge-statistics workbook.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "F (km2)",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="q_obdobne_stat",
        source_facts=("source.station.q_stats_rescue",),
        support_facts=(
            "source.station.spisek_legenda_sentinels",
            "source.station.program_2021_sentinels",
        ),
        description="Catchment area in square kilometres from the ARSO periodic discharge-statistics workbook.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "Stacionaža (km)",
        "Float64",
        source_unit="km",
        source_scope="q_obdobne_stat",
        source_facts=("source.station.q_stats_rescue",),
        description="River chainage in kilometres from the ARSO periodic discharge-statistics workbook.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
)

DROPDOWN_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "dropdown_postaja",
        "String",
        core_column="station_name",
        source_scope="pov_arhiv_dropdown",
        source_facts=("source.station.hidarhiv_dropdown",),
        description="Station label from the ARSO hydrological archive dropdown selector.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
    StationMetadataField(
        "dropdown_vodotok",
        "String",
        core_column="water_body_name",
        source_scope="pov_arhiv_dropdown",
        source_facts=("source.station.hidarhiv_dropdown",),
        description="Watercourse label from the ARSO hydrological archive dropdown selector.",
        reference_url=_ARSO_ARCHIVE_URL,
    ),
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    *SPISEK_METADATA_FIELDS,
    *Q_STATS_METADATA_FIELDS,
    *DROPDOWN_METADATA_FIELDS,
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "si-arso-hidarhiv-dropdown",
    "si-arso-spisek-okt2019",
    "si-arso-q-stats-workbooks",
    "si-arso-register-infrastrukture",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.hidarhiv_dropdown",
        "source.station.spisek_registry",
        "source.station.q_stats_rescue",
        "source.station.register_infrastrukture",
        "source.station.spisek_legenda_sentinels",
        "source.station.program_2021_sentinels",
        "source.station.d48gk_crs",
    ),
    "product": (
        "source.station_product.archive_daily_witnesses",
        "source.station_product.archive_monthly_extremes_witnesses",
        "source.station_product.amp_telemetry_witnesses",
        "source.product.archive_methodology",
        "source.product.monthly_extremes_units_and_definitions",
        "source.product.amp_operational_semantics",
        "source.station.gauge_zero_definition",
    ),
    "station_product": (
        "source.station.hidarhiv_dropdown",
        "source.station_product.archive_daily_witnesses",
        "source.station_product.archive_monthly_extremes_witnesses",
        "source.station_product.amp_telemetry_witnesses",
    ),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Agencija Republike Slovenije za okolje (ARSO)",
    operator="Urad za meteorologijo, hidrologijo in oceanografijo (ZDMHS)",
    evidence_description="Selected official Slovenia ARSO catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=("source.provider.license", "source.provider.citation"),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    carrier_transformation_name="ARSO source facts to canonical {carrier}; unestablished temporal/datum meanings remain unknown",
    terms_transformation_name="Selected OPSI CC BY 4.0 license and ARSO attribution terms",
    provider_transformation_name=f"RivRetrieve {PROVIDER_ID} identity and live observation capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official ARSO source evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_series"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py", "project_station_metadata"),
)
