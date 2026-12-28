"""Australia BoM source declarations for offline river station discovery."""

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
    ConversionName,
    Field,
    MappedCrsConversion,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

# BoM's station_georefsystem names each station's own survey datum. Geographic
# datums (WGS84, GDA94, AGD66) are copied straight into station_latitude/
# station_longitude with no reprojection -- confirmed live on 2026-11-02 by
# comparing station_latitude/longitude against the separate station_local_x/y
# fields across stations on different georefsystem values. Projected datums
# (MGA/AMG zone) are inverse-projected into geographic coordinates on the same
# underlying datum (MGA -> GDA94, AMG -> AGD66), a standard, documented
# Australian geodetic convention, not a source-stated fact about any one
# station. Unrecognised or absent labels ("---") stay "unknown", never guessed.
_GEOREFSYSTEM_TO_EPSG = {
    "WGS84": "EPSG:4326",
    "WGS84 (3D)": "EPSG:4326",
    "GDA94 2D": "EPSG:4283",
    "GDA94 3D": "EPSG:4283",
    "AGD66": "EPSG:4202",
}


def _epsg_for_georefsystem(value: str) -> str:
    if value in _GEOREFSYSTEM_TO_EPSG:
        return _GEOREFSYSTEM_TO_EPSG[value]
    if value.startswith("MGA Zone"):
        return "EPSG:4283"
    if value.startswith("AMG Zone"):
        return "EPSG:4202"
    return "unknown"


GEOREFSYSTEM_TO_EPSG_CONVERSION = MappedCrsConversion(
    ConversionName(f"{PROVIDER_ID}.georefsystem_to_epsg"),
    mapping=_GEOREFSYSTEM_TO_EPSG,
    prefix_mapping=(("MGA Zone", "EPSG:4283"), ("AMG Zone", "EPSG:4202")),
    allow_none=True,
    on_unmapped="unknown",
)


STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_no")),
    "latitude": Field(NativeColumn("station_latitude")),
    "longitude": Field(NativeColumn("station_longitude")),
    "crs": Field(NativeColumn("station_georefsystem"), GEOREFSYSTEM_TO_EPSG_CONVERSION),
}

STATION_METADATA_NOTICE = (
    "Station metadata from the Bureau of Meteorology's Water Data Online KiWIS service "
    "(waterdata.bom.gov.au). BoM's Water Data Online portal states its material is licensed "
    "under the Creative Commons Attribution Australia Licence unless otherwise noted; BoM's "
    "general copyright page separately prefers the attribution: 'Bureau of Meteorology, "
    "© Commonwealth of Australia. Licensed from the Commonwealth of Australia under a "
    "Creative Commons Attribution 4.0 International licence.' Source station metadata values "
    "remain unchanged; this metadata projection is produced by RivRetrieve."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField("station_name", "String", core_column="station_name"),
    StationMetadataField("station_longname", "String"),
    StationMetadataField("station_georefsystem", "String"),
    StationMetadataField("site_no", "String"),
    StationMetadataField("DATA_OWNER", "String"),
    StationMetadataField("DATA_OWNER_NAME", "String"),
    StationMetadataField("WDTF_REGULATION", "String"),
    StationMetadataField("REGULATION_NAME", "String"),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = ("station_lists",)

# Canonical catalogue facts this provider must bind, grouped by the catalogue
# schema prefix they close (CATALOGUE_FACT_UNIVERSE = provider.* | product.* |
# station.* | station_product.*).
_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.station_list",
        "source.station.georefsystem_documented",
    ),
    "product": (
        "source.product.timeseries_list_units",
        "source.product.parameter_type_list",
    ),
    "station_product": ("source.station_product.timeseries_list_witnessed",),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Bureau of Meteorology (Commonwealth of Australia)",
    operator="Water Data Online, KiWIS web service",
    evidence_description="Selected official BoM Water Data Online catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=("source.provider.license", "source.provider.citation"),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("citation", require_fact=True),
    ),
    carrier_transformation_name="BoM source facts to canonical {carrier}; unestablished facts remain unknown",
    terms_transformation_name="Selected BoM Water Data Online licence and attribution statements",
    provider_transformation_name="RivRetrieve Australia BoM identity and capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official BoM source evidence and derived native table to catalogue facts.

    Acquisitions and exact statements come from the verified selection. BoM does
    not document a time zone name, a stage vertical datum, or whether quality
    codes carry a redistribution implication; these remain unknown in canonical
    catalogue products rather than being inferred here.
    """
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
    (f"maintenance/catalogue/{PROVIDER_ID}/official/catalogue.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/catalogue_series.py", "describe_catalogue"),
)
