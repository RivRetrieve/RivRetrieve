"""Latvia LVĢMC (``lv_lvgmc``) catalogue origins and acquisition provenance.

Retained originals live in the private ``RivRetrieve/verification-evidence``
archive under ``maintenance/catalogue/lv_lvgmc/official/`` alongside the
derived 74-station native table (``native.parquet``).

``NAME`` (``station_name``) and verbatim ``BEGIN_DATE`` are exposed in v4
station metadata. ``END_DATE`` is withheld as a constant documented
active-station sentinel (``3999.12.31 23:59:00``) across all 74 retained
stations in the 2025-03-31 / 2026-12-18 snapshot. ``ELEVATION`` from
``hidro_stacijas.csv`` is intentionally withheld and kept verbatim only in
``native.parquet``: cross-checking against LVĢMC's own ``na_hidro_stacijas``
and ``pris_stations`` on 2026-12-18 showed all seven below-sea-level inland
stations lost their minus sign in ``hidro_stacijas.csv`` (``HD073410``,
``HD073424``, ``HD073552``, ``HD073808``, ``HD073809``, ``HD073810``,
``HD073813``), two further stations differed (``HD073400``, ``HD073721``),
and no named vertical datum is stated.
"""

from __future__ import annotations

from datetime import datetime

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
from rivretrieve._internal.catalogues.selected_provenance import complete_carrier_fact_groups
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .config import (
    DATASET_URL,
    PACKAGE_SHOW_URL,
    PARAMETERS_CSV_URL,
    STATIONS_CSV_URL,
    STATIONS_RESOURCE_URL,
)
from .plugin import PROVIDER_ID

# hidro_stacijas resource description explicitly states:
#   Geogr1 – WGS84 longitude; Geogr2 – WGS84 latitude.
_CRS_EVIDENCE = Evidence(STATIONS_RESOURCE_URL)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("STATION_ID")),
    "latitude": Field(NativeColumn("GEOGR2")),
    "longitude": Field(NativeColumn("GEOGR1")),
    "crs": Documented(DocumentedValue("EPSG:4326"), _CRS_EVIDENCE),
}

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "NAME",
        "String",
        core_column="station_name",
        description="Hydrological station name.",
        reference_url=STATIONS_RESOURCE_URL,
    ),
    StationMetadataField(
        "BEGIN_DATE",
        "String",
        description=(
            "Hydrological station operating start date as published verbatim "
            "(YYYY.MM.DD HH:MM:SS, no stated time zone; all retained stations "
            "carry 00:00:00 and this does not indicate coverage in the rolling "
            "365-day observation archive)."
        ),
        reference_url=STATIONS_RESOURCE_URL,
    ),
)

STATION_METADATA_NOTICE = (
    'Station metadata from VSIA "Latvijas Vides, ģeoloģijas un meteoroloģijas centrs" '
    f"(LVĢMC) published under CC0-1.0 on Latvia's Open Data Portal ({DATASET_URL}), "
    "from hidro_stacijas.csv (last modified 2025-03-31, retrieved 2026-12-18). "
    "The 74 retained HD* stations are LVĢMC inland surface-water stations covering rivers, "
    "lakes, and reservoirs; the 10 coastal sea stations (SEHL/SEDUT) are excluded, and "
    "hidro_stacijas.csv publishes no water-body name, water-body type, or drainage-area column. "
    "BEGIN_DATE is preserved verbatim as YYYY.MM.DD HH:MM:SS with no stated time zone "
    "(all 74 stations carry 00:00:00) and records the station operating start date rather than "
    "coverage in the rolling 365-day observation archive. END_DATE is withheld because all 74 "
    "retained stations carry LVĢMC's documented active-station sentinel 3999.12.31 23:59:00 "
    "in this snapshot. ELEVATION is withheld because seven below-sea-level inland stations lack "
    "minus signs in hidro_stacijas.csv relative to LVĢMC's archive and PRIS station tables, "
    "two further stations differ in value, and no named vertical datum is stated."
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.native_identity",
        "source.station.native_geometry",
        "source.station.documented_crs",
    ),
    "product": (
        "source.product.parameter_definitions",
        "source.product.temporal_semantics",
        "source.product.stage_vertical_reference",
    ),
    "station_product": (
        "source.station.native_identity",
        "source.station_product.associations",
    ),
}

NATIVE_TABLE_REVISION = "435273899cdbb703246e9fe1fff284cd43f615c3"
NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (f"{PROVIDER_ID}-stations-csv",)


def build_acquisition_provenance(
    *,
    stations_retrieved_at: datetime,
    native_identity: NativeTableIdentity,
    stations_recording: RecordingReference,
    parameters_recording: RecordingReference,
    package_recording: RecordingReference,
    associations_recording: RecordingReference,
    license_exact_text: str,
) -> AcquisitionProvenance:
    """Build closed acquisition provenance for the ``lv_lvgmc`` station catalogue."""
    stations_acq = f"{PROVIDER_ID}-stations-csv"
    params_acq = f"{PROVIDER_ID}-parameters-csv"
    package_acq = f"{PROVIDER_ID}-package-show"
    assoc_acq = f"{PROVIDER_ID}-archive-associations"
    license_fact = f"source.{PROVIDER_ID}.license_statement"

    station_facts = _CATALOGUE_SOURCE_FACTS["station"]
    param_facts = ("source.product.parameter_definitions",)
    doc_facts = ("source.product.temporal_semantics", "source.product.stage_vertical_reference", license_fact)
    assoc_facts = ("source.station_product.associations",)
    fact_universe = (*station_facts, *param_facts, *doc_facts, *assoc_facts)

    source_bindings = (
        FactBinding(
            fact_group=stations_acq,
            facts=station_facts,
            source_id=str(PROVIDER_ID),
            acquisition_id=stations_acq,
        ),
        FactBinding(
            fact_group=params_acq,
            facts=param_facts,
            source_id=str(PROVIDER_ID),
            acquisition_id=params_acq,
        ),
        FactBinding(
            fact_group=package_acq,
            facts=doc_facts,
            source_id=str(PROVIDER_ID),
            acquisition_id=package_acq,
        ),
        FactBinding(
            fact_group=assoc_acq,
            facts=assoc_facts,
            source_id=str(PROVIDER_ID),
            acquisition_id=assoc_acq,
        ),
    )

    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id=str(PROVIDER_ID),
        native_table=native_identity,
        source_records=(
            SourceRecord(
                source_id=str(PROVIDER_ID),
                issuer='VSIA "Latvijas Vides, ģeoloģijas un meteoroloģijas centrs" (LVĢMC)',
                operator="Latvijas Atvērto datu portāls (data.gov.lv, VDAA / VARAM)",
                acquisitions=(
                    AcquisitionRecord(
                        acquisition_id=stations_acq,
                        method="http_request",
                        instant_type="retrieval",
                        description="LVĢMC hydrological stations CSV (hidro_stacijas.csv)",
                        requested_from=(STATIONS_CSV_URL,),
                        retrieved_at_start=stations_retrieved_at,
                        recording_ids=(stations_recording.recording_id,),
                    ),
                    AcquisitionRecord(
                        acquisition_id=params_acq,
                        method="http_request",
                        instant_type="retrieval",
                        description="LVĢMC hydrological parameter definitions CSV (hidro_parametri.csv)",
                        requested_from=(PARAMETERS_CSV_URL,),
                        retrieved_at_start=parameters_recording.retrieved_at,
                        recording_ids=(parameters_recording.recording_id,),
                    ),
                    AcquisitionRecord(
                        acquisition_id=package_acq,
                        method="http_request",
                        instant_type="retrieval",
                        description="CKAN package_show metadata carrying CC0-1.0 licence and resource descriptions",
                        requested_from=(PACKAGE_SHOW_URL,),
                        retrieved_at_start=package_recording.retrieved_at,
                        recording_ids=(package_recording.recording_id,),
                    ),
                    AcquisitionRecord(
                        acquisition_id=assoc_acq,
                        method="http_request",
                        instant_type="retrieval",
                        description="CKAN DataStore SQL distinct (STATION_ID, ABBREVIATION) census of hidro_arhiva_dati",
                        requested_from=(associations_recording.source_url,),
                        retrieved_at_start=associations_recording.retrieved_at,
                        recording_ids=(associations_recording.recording_id,),
                    ),
                ),
                evidence=(
                    EvidenceReference(
                        evidence_id=stations_recording.recording_id,
                        description="hidro_stacijas.csv (84 hydrological stations; 74 HD* inland retained)",
                        recording=stations_recording,
                    ),
                    EvidenceReference(
                        evidence_id=parameters_recording.recording_id,
                        description="hidro_parametri.csv (LIMEN, WTEMD, SEHL, SEDUT units and descriptions)",
                        recording=parameters_recording,
                    ),
                    EvidenceReference(
                        evidence_id=package_recording.recording_id,
                        description="CKAN package_show JSON for hidrometeorologiskie-noverojumi (CC0-1.0 licence, UTC interval-end and gauge-zero documentation)",
                        recording=package_recording,
                    ),
                    EvidenceReference(
                        evidence_id=associations_recording.recording_id,
                        description="CKAN DataStore SQL station-parameter membership snapshot in hidro_arhiva_dati",
                        recording=associations_recording,
                    ),
                ),
                statements=(
                    SourceStatement(
                        kind="license",
                        exact_text=license_exact_text,
                        recording_id=package_recording.recording_id,
                        fact=license_fact,
                    ),
                ),
            ),
        ),
        fact_bindings=source_bindings,
        fact_universe=fact_universe,
    )
    provenance = complete_carrier_fact_groups(
        provenance,
        source_id=str(PROVIDER_ID),
        carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
        transformation_name_template="LVĢMC data.gov.lv source facts to canonical {carrier}; rolling archive record bounds remain unknown",
        fact_group_prefix=f"canonical_{PROVIDER_ID}",
    )
    provenance = complete_transformed_fact_universe(
        provenance,
        ("provider.license", "provider.citation"),
        transformation=Transformation(
            name="Selected LVĢMC CC0-1.0 licence statement; no mandatory citation wording published",
            external_inputs=(ExternalFactReference(source_id=str(PROVIDER_ID), fact=license_fact),),
        ),
        fact_group=f"canonical_{PROVIDER_ID}_terms",
    )
    return complete_transformed_fact_universe(
        provenance,
        tuple(fact for fact in CATALOGUE_FACT_UNIVERSE if fact.startswith("provider.")),
        transformation=Transformation(
            name=f"RivRetrieve {PROVIDER_ID} identity and offline-catalogue capabilities",
            kind="authored_constant",
            external_inputs=(),
        ),
        fact_group=f"canonical_{PROVIDER_ID}_provider",
    )


CATALOGUE_BUILD_DECLARATIONS = (
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "describe_station_products"),
)

CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}
