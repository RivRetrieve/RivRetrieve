"""Panama Canal Authority (``pa_acp``) catalogue origins and provenance declarations.

The portal does not name the coordinate system of ``LocX`` and ``LocY``. The
``EPSG:4326`` label rests on indirect support: ACP's 2024 yearbook states that
the coordinates of its hydrometeorological stations are referenced to WGS84.
Portal positions are used unchanged, including where the yearbook differs.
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
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    FloatConversion,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID
from .series import DAILY_EXPORT_FACT, DAILY_YEARBOOK_FACT, EXPORT_FACT, LISTING_FACT

PORTAL_URL = "https://panama.aquaticinformatics.net/"
YEARBOOK_URL = "https://pancanal.com/wp-content/uploads/2021/09/Anuario-Hidrologico-2024.pdf"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("LocationIdentifier")),
    "latitude": Field(NativeColumn("LocY"), FloatConversion()),
    "longitude": Field(NativeColumn("LocX"), FloatConversion()),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(YEARBOOK_URL)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from the Autoridad del Canal de Panamá (ACP). "
    "This metadata projection is excluded from RivRetrieve's MIT software licence. "
    "Station names and positions are from ACP's AQUARIUS WebPortal "
    f"({PORTAL_URL}); river names and drainage areas are from Table 16 of ACP's "
    "Anuario Hidrológico 2024, which covers nine of the 14 gauges. "
    "The portal does not name its coordinate system; the EPSG:4326 label rests on the yearbook's "
    "statement that ACP's station coordinates are referenced to WGS84. "
    "ACP's terms, quoted in Spanish in the catalogue's provenance, restrict reuse and require ACP's prior "
    "express authorization for commercial or profit-making use. RivRetrieve treats those terms "
    "as covering the portal; ACP has not confirmed this."
)

PORTAL_SCOPE = "aquarius_webportal"
YEARBOOK_SCOPE = "anuario_2024"

PORTAL_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Location",
        "String",
        core_column="station_name",
        source_scope=PORTAL_SCOPE,
        source_facts=("source.station.portal_locations",),
        description="Station name as published in ACP's portal, including missing accents.",
        reference_url=PORTAL_URL,
    ),
)
YEARBOOK_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "Río o Lago o Mar",
        "String",
        core_column="water_body_name",
        source_scope=YEARBOOK_SCOPE,
        source_facts=("source.station.yearbook_table_16",),
        description="River on which the gauge stands, from Table 16 of ACP's Anuario Hidrológico 2024.",
        reference_url=YEARBOOK_URL,
    ),
    StationMetadataField(
        "Área de drenaje",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km²",
        source_scope=YEARBOOK_SCOPE,
        source_facts=("source.station.yearbook_table_16",),
        support_facts=("source.station.yearbook_area_unit",),
        description="Drainage area in km² from Table 16 of ACP's Anuario Hidrológico 2024.",
        reference_url=YEARBOOK_URL,
    ),
)
STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (*PORTAL_METADATA_FIELDS, *YEARBOOK_METADATA_FIELDS)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "pa-acp-catalogue-locations-2026-12-31",
    "pa-acp-catalogue-yearbook-2026-12-31",
)

SERIES_FACTS = (LISTING_FACT, EXPORT_FACT, DAILY_EXPORT_FACT, DAILY_YEARBOOK_FACT)

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Autoridad del Canal de Panamá (ACP)",
    evidence_description="Selected official ACP recording from {source_url}",
    carrier_source_facts={
        "station": (
            "source.station.portal_locations",
            "source.station.yearbook_table_16",
            "source.station.yearbook_wgs84",
        ),
        "product": SERIES_FACTS,
        "station_product": ("source.series.portal_series_lists",),
    },
    extra_required_facts=("source.station.yearbook_area_unit", "source.provider.terms"),
    terms_source_facts=("source.provider.terms",),
    required_statements=(StatementRequirement("terms", require_fact=True),),
    forbidden_statement_kinds=("license", "citation"),
    carrier_transformation_name=(
        "ACP source facts to canonical {carrier}; monthly discharge remains provisional and coverage unestablished"
    ),
    terms_transformation_name="ACP terms of use; no licence or data citation request found",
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
    """Bind the selected ACP recordings and native table to catalogue facts."""
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


_PACKAGE = f"src/rivretrieve/_internal/providers/{PROVIDER_ID}"
CATALOGUE_BUILD_DECLARATIONS: tuple[tuple[str, str | None], ...] = (
    (f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"{_PACKAGE}/origins.py", "build_acquisition_provenance"),
    (f"{_PACKAGE}/origins.py", "STATION_METADATA_FIELDS"),
    (f"{_PACKAGE}/origins.py", "STATION_METADATA_NOTICE"),
    (f"{_PACKAGE}/station_metadata.py", "project_station_metadata"),
    (f"{_PACKAGE}/series.py", "listed_series"),
    (f"{_PACKAGE}/series.py", "describe_series"),
    (f"{_PACKAGE}/generate_catalogue.py", "ADMITTED_GAUGES"),
    (f"{_PACKAGE}/generate_catalogue.py", "build_catalogue"),
    (f"{_PACKAGE}/generate_catalogue.py", "read_catalogue_sources"),
)
