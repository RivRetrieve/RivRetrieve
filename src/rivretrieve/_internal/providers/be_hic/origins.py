"""Belgium (Flanders) Waterinfo HIC (``be_hic``) source declarations for offline station discovery."""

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

HIC_PORTAL_URL = "https://hicws.vlaanderen.be/"
HIC_MANUAL_URL = "https://hicws.vlaanderen.be/Manual_for_the_use_of_webservices_HIC.pdf"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_no")),
    "latitude": Field(NativeColumn("station_latitude"), FloatConversion()),
    "longitude": Field(NativeColumn("station_longitude"), FloatConversion()),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(HIC_MANUAL_URL)),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Flanders Hydraulics Research — Hydrological Information Centre (HIC), "
    "Department of Mobility and Public Works (https://hicws.vlaanderen.be/). "
    "This metadata projection is excluded from RivRetrieve's MIT software licence. "
    "Curated non-PII station-and-basin discovery attributes from KiWIS getStationList "
    "(names, waterway/basin descriptors, station types, data owner/provider codes, "
    "pre-migration identifiers, TAW staff-gauge datum references, and tidal reference attributes) "
    "remain unchanged; HIC reserves all intellectual property rights and states data are intended "
    "for information and non-commercial purposes. "
    "Attribution: Flanders Hydraulics Research. Measurements and forecasts from the database of "
    "the Hydrological Information Centre [DATA]. [date of retrieval: dd/mm/jjjj]."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "station_name",
        "String",
        core_column="station_name",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Published HIC station display name (typically location and river/waterway).",
        reference_url=HIC_MANUAL_URL,
    ),
    StationMetadataField(
        "river_name",
        "String",
        core_column="water_body_name",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Published KiWIS river or navigable waterway name (null where HIC leaves river_name blank or '---').",
        reference_url=HIC_MANUAL_URL,
    ),
    StationMetadataField(
        "Portal_Bekken",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "Portal_Rivier",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "Portal_StationType",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "object_type",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Semicolon-delimited KiWIS station object-type tags (for example Surface water, Tidal station, Sediment station).",
        reference_url=HIC_MANUAL_URL,
    ),
    StationMetadataField(
        "dataowner",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "dataprovider",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "site_no",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "site_name",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "Stationsnummer_voor_migratie",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "Stationsnaam_voor_migratie",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "station_gauge_datum",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="HIC KiWIS staff-gauge datum reference in m TAW (0.0 on most stations; published water levels are directly referenced to 0 m TAW).",
        reference_url=HIC_PORTAL_URL,
    ),
    StationMetadataField(
        "station_gauge_datum_postfix",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
        description="Vertical datum postfix ('TAW', Tweede Algemene Waterpassing) for station_gauge_datum and water level series.",
        reference_url=HIC_PORTAL_URL,
    ),
    StationMetadataField(
        "Normaalpeil_H",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "TidalReferenceStation",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "TidalTimeDifferenceHW",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "TidalTimeDifferenceLW",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
    StationMetadataField(
        "station_timezone",
        "String",
        source_scope="kiwis_station_list",
        source_facts=("source.station.kiwis_station_list",),
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = ("hic-kiwis-getStationList-all",)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.kiwis_station_list",
        "source.station.documented_crs",
    ),
    "product": (
        "source.station_product.kiwis_tslist",
        "source.series.fields",
        "source.series.temporal_semantics",
        "source.series.stage_vertical_reference",
    ),
    "station_product": (
        "source.station.kiwis_station_list",
        "source.station_product.kiwis_tslist",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Flanders Hydraulics Research — Hydrological Information Centre (HIC)",
    evidence_description="Selected Waterinfo HIC KiWIS or legal recording",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.provider.terms",
        "source.provider.attribution",
        "source.series.annotations",
    ),
    required_statements=(
        StatementRequirement("terms", require_fact=False),
        StatementRequirement("citation", require_fact=False),
    ),
    carrier_transformation_name="Waterinfo HIC source facts to canonical {carrier}; unverified meanings remain unknown",
    terms_transformation_name="Selected HIC attribution; custom non-commercial/IP-reserved terms leave software license null",
    terms_source_facts=("source.provider.terms", "source.provider.attribution"),
    provider_transformation_name=f"RivRetrieve {PROVIDER_ID} provider identity and offline catalogue capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected Waterinfo HIC KiWIS evidence and native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "BE_HIC_QUALITY_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "BE_HIC_TIDE_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_product_rows"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "describe_associations"),
)
