"""VandA source declarations for offline station discovery.

Coordinate conversion: every retained station's `location.srid` was checked
and found to be uniformly `"25832"` (ETRS89 / UTM zone 32N); re-projecting all
1,565 river stations to EPSG:4326 and checking against Denmark's bounding box
confirmed this numerically (research/dk-vanda-source-access.md, 2026-11-09),
rather than trusting the field's name alone. VandA does not publish latitude
and longitude directly, so this conversion is RivRetrieve's own computation
from the source-stated SRID, not a source-documented geographic coordinate.
"""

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
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    NativeColumn,
    PyprojCrsConversion,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

_UTM32_TO_WGS84 = PyprojCrsConversion(
    ConversionName("utm32n_etrs89_to_wgs84"),
    source_crs="EPSG:25832",
    target_crs="EPSG:4326",
    x_column=NativeColumn("x"),
    y_column=NativeColumn("y"),
)


# location.srid=25832 on every retained station; re-projected to EPSG:4326 and
# numerically verified against Denmark's bounding box
# (research/dk-vanda-source-access.md, 2026-11-09).
_CRS_EVIDENCE = Evidence("https://vandah.miljoeportal.dk/api/stations")

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("stationId")),
    "latitude": Field(NativeColumn("y"), _UTM32_TO_WGS84),
    "longitude": Field(NativeColumn("x"), _UTM32_TO_WGS84),
    "crs": Documented(DocumentedValue("EPSG:4326"), _CRS_EVIDENCE),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Miljøstyrelsen's VandA service, distributed through the Miljøportal platform "
    "(https://vandah.miljoeportal.dk/api). This RivRetrieve projection selected the fields below from the "
    "published station registry; source names and absence remain unchanged. Danmarks Miljøportal's own "
    "open-data catalogue record states this dataset (and its API distribution) is licensed CC0 (see the "
    "continuing research record's 'Terms and attribution: resolved' section)."
)

_SWAGGER_URL = "https://vandah.miljoeportal.dk/api/swagger/index.html"

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="Station name in the VandA station registry.",
        reference_url=_SWAGGER_URL,
    ),
    StationMetadataField(
        "catchmentAreaKm2",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        support_facts=("source.station.catchment_area_unit",),
        description="Catchment area (oplandsareal) of the hydrometric station in square kilometres.",
        reference_url=_SWAGGER_URL,
    ),
    StationMetadataField(
        "stationOwnerName",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="Name of the organisation that owns the station.",
        reference_url=_SWAGGER_URL,
    ),
    StationMetadataField(
        "stationOwnerCvr",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="Danish CVR business register number of the station owner.",
        reference_url=_SWAGGER_URL,
    ),
    StationMetadataField(
        "operatorName",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="Name of the organisation operating the station.",
        reference_url=_SWAGGER_URL,
    ),
    StationMetadataField(
        "operatorCvr",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="Danish CVR business register number of the station operator.",
        reference_url=_SWAGGER_URL,
    ),
    StationMetadataField(
        "operatorStationId",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="Station identifier assigned by the field operator.",
        reference_url=_SWAGGER_URL,
    ),
    StationMetadataField(
        "oldStationNumber",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="Legacy station number recorded in VandA.",
        reference_url=_SWAGGER_URL,
    ),
    StationMetadataField(
        "stationUid",
        "String",
        source_scope="station_registry",
        source_facts=("source.station.registry",),
        description="VandA station GUID identifier.",
        reference_url=_SWAGGER_URL,
    ),
)


_CATALOGUE_SOURCE_FACTS = {
    "station": ("source.station.registry",),
    "product": ("source.station_product.associations",),
    "station_product": ("source.station_product.associations",),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Miljøstyrelsen (Danish Environmental Protection Agency)",
    evidence_description="Selected VandA catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.catchment_area_unit",
        "source.provider.terms",
        "source.provider.attribution",
        "source.series.fields",
    ),
    carrier_transformation_name="VandA source facts to canonical {carrier}; unsupported meanings remain unknown",
    terms_transformation_name="Selected VandA attribution; no inferred license",
    terms_source_facts=("source.provider.terms", "source.provider.attribution"),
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
    """Bind original source evidence and a retained derivative to catalogue facts.

    Terms of use are established directly from Danmarks Miljøportal's own
    open-data catalogue record (Effort #800, step 5; see
    research/dk-vanda-source-access.md's "Terms and attribution: resolved
    (2026-11-14)" section in the evidence repository): CC0, stated at both
    dataset and API-distribution level. Callers must still bind
    ``source.provider.terms``/``source.provider.attribution`` to an acquisition
    that records what was actually checked, not invent a statement. An empty
    ``statements`` tuple correctly yields an unknown license rather than one
    this port has not verified.
    """
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


# Existing acquisition fact materialised in the retained native table.
# This declares derived-input support, not preservation of original responses.
NATIVE_TABLE_ACQUISITION_IDS = ("dk-vanda-catalogue-stations",)

CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}
CATALOGUE_BUILD_DECLARATIONS = (
    (f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "series_mappings"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "stage_identity"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "stage_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
