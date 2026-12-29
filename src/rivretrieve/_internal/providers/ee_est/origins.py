"""Estonia (`ee_est`) source declarations for offline station discovery.

Coordinate conversion: every retained station's `kesk_x`, `kesk_y` in
keskkonnaandmed.envir.ee `f_seirejaamad` (`seiretyyp == "HJ"`) is in Estonia's
official L-EST97 projection (`EPSG:3301`). Re-projecting all 60 inland river
stations to `EPSG:4326` and checking Estonia's bounding box confirmed this
numerically (`research/ee-est-source-access.md`, 2026-11-23).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass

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

LEST97_TO_WGS84_CONVERSION = PyprojCrsConversion(
    ConversionName("lest97_epsg3301_to_wgs84"),
    source_crs="EPSG:3301",
    target_crs="EPSG:4326",
    x_column=NativeColumn("kesk_x"),
    y_column=NativeColumn("kesk_y"),
)

_CRS_EVIDENCE = Evidence("https://keskkonnaandmed.envir.ee/f_seirejaamad")

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("kkr_kood")),
    "latitude": Field(NativeColumn("kesk_y"), LEST97_TO_WGS84_CONVERSION),
    "longitude": Field(NativeColumn("kesk_x"), LEST97_TO_WGS84_CONVERSION),
    "crs": Documented(DocumentedValue("EPSG:4326"), _CRS_EVIDENCE),
}

STATION_METADATA_NOTICE = (
    "Station metadata from the Estonian Environment Agency (Keskkonnaagentuur) across its "
    "keskkonnaandmed.envir.ee PostgREST registry (f_seirejaamad, seiretyyp=HJ: curated station "
    "identity, water-body, administrative, operational status, and river-mouth distance fields) "
    "and estmodel.envir.ee station list (catchment `area` in km2). Elevation is absent "
    "(`merepinnast` is null for all 60 stations in f_seirejaamad and absent in EstModel). "
    "Published under CC BY 4.0 with mandatory attribution under Keskkonnaseire seadus § 13(4)."
)

_KA_OPENAPI_URL = "https://keskkonnaandmed.envir.ee/"

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "nimi",
        "String",
        core_column="station_name",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        description="Monitoring station name in the Keskkonnaandmed f_seirejaamad registry.",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "veekogu_nimi",
        "String",
        core_column="water_body_name",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        description="Water-body name recorded in the Keskkonnaandmed f_seirejaamad registry.",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "kood",
        "String",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        description="Secondary or agency-specific station code (Muu kood) in f_seirejaamad.",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "veekogu_kkr_kood",
        "String",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        description="Estonian Environmental Register (KKR) code of the associated water body.",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "veekogu_tyyp_selg",
        "String",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        description="Water-body type description in Estonian (for example Jõgi, Oja, or Peakraav).",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "veekogum_nimi",
        "String",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        description="Water-body management unit (veekogum) name.",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "ehak_tekst",
        "String",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        description="Administrative location summary under Estonia's EHAK classification.",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "suudmest",
        "Float64",
        source_unit="km",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        support_facts=("source.station.suudmest_unit",),
        description="Distance from the river mouth in kilometres.",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "alg_kpv",
        "Date",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        description="Start date of station operation in f_seirejaamad.",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "lopp_kpv",
        "Date",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        description="End date of station operation in f_seirejaamad, when closed.",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "seisund",
        "String",
        source_scope="f_seirejaamad_hj",
        source_facts=("source.station.registry",),
        description="Operational status of the monitoring station in Estonian.",
        reference_url=_KA_OPENAPI_URL,
    ),
    StationMetadataField(
        "area",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="estmodel_stations",
        source_facts=("source.station.drainage_area",),
        support_facts=("source.station.drainage_area_unit",),
    ),
)

_CATALOGUE_SOURCE_FACTS = {
    "station": ("source.station.registry", "source.station.estmodel_registry"),
    "product": (
        "source.station_product.associations",
        "source.series.fields",
        "source.series.hourly_fields",
        "source.series.temporal_semantics",
        "source.series.stage_vertical_reference",
    ),
    "station_product": ("source.station_product.associations",),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Estonian Environment Agency (Keskkonnaagentuur)",
    evidence_description="Selected Keskkonnaagentuur catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.drainage_area",
        "source.station.drainage_area_unit",
        "source.station.suudmest_unit",
        "source.provider.terms",
        "source.provider.attribution",
        "source.series.annotations",
    ),
    carrier_transformation_name="Keskkonnaagentuur source facts to canonical {carrier}",
    terms_transformation_name="Selected Keskkonnaagentuur CC BY 4.0 terms and attribution",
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
    """Bind Keskkonnaagentuur originals and derived native table to catalogue facts."""
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


NATIVE_TABLE_ACQUISITION_IDS = ("estmodel-stations-500", "ka-f-seirejaamad-hj")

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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/annotations.py", "EE_EST_ESTMODEL_SCHEMA"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_product_rows"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "describe_associations"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
)
