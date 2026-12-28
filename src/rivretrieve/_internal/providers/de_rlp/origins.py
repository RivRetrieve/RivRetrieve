"""Germany (Rhineland-Palatinate) LfU RLP Wasserportal (``de_rlp``) catalogue origins and provenance declarations.

Coordinate conversion: LfU RLP's REST ``/P/info/messstellen`` endpoint publishes
projected grid coordinates ``rechtswert`` (easting) and ``hochwert`` (northing),
explicitly documented on ``/service/testseite-rest`` as ``UTM32 (EPSG:25832)``.
``PyprojCrsConversion`` reprojects ``(rechtswert, hochwert)`` from ``EPSG:25832``
to ``EPSG:4326`` and ``ConstantCrsConversion`` assigns ``crs="EPSG:4326"`` when
coordinates are present (all 138 stations reproject cleanly inside
Rhineland-Palatinate with 0 outliers).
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

_UTM32_TO_WGS84 = PyprojCrsConversion(
    ConversionName("utm32_epsg25832_to_wgs84"),
    source_crs="EPSG:25832",
    target_crs="EPSG:4326",
    x_column=NativeColumn("rechtswert"),
    y_column=NativeColumn("hochwert"),
    require_complete_pair=True,
    strict_numeric=True,
)
_UTM32_CRS = ConstantCrsConversion(
    ConversionName("utm32_epsg25832_to_wgs84_crs"),
    crs="EPSG:4326",
    coordinate_columns=(NativeColumn("rechtswert"), NativeColumn("hochwert")),
    on_missing="unknown",
    require_complete_pair=True,
    strict_numeric=True,
)


STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("hochwert"), _UTM32_TO_WGS84),
    "longitude": Field(NativeColumn("rechtswert"), _UTM32_TO_WGS84),
    "crs": Field(NativeColumn("rechtswert"), _UTM32_CRS),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Landesamt für Umwelt Rheinland-Pfalz (LfU RLP), Wasserportal RLP "
    "(https://wasserportal.rlp-umwelt.de) and REST API v01 "
    "(https://restdienste.rlp-umwelt.de/webservices/lfu/v01/P/info/messstellen). "
    "Wasserportal's site-wide licence page (/service/lizenz-und-quellenangaben) declares "
    "Creative Commons Attribution 4.0 International (CC BY 4.0) with required attribution to "
    "Landesamt für Umwelt RLP (older/draft portal pages still carry an unfilled [LIZENZ] placeholder "
    "on /service/testseite-rest and an older Datenzentrale WWV notice on /wasserportal-rlp/nutzungsbedingungen). "
    "Core columns expose station name (messstelle), water-body name (gewaesser), and gauge-zero altitude "
    "(Pegelnullpunkt, parsed from pnp into core elevation_m in metres and core elevation_datum via pnp_value_m "
    "and pnp_datum); extra=True exposes the verbatim source pnp string. Explicit vertical datums (DHHN2016, "
    "DHHN92) are preserved verbatim while four unstated (-) datum markers map to null elevation_datum while "
    "remaining verbatim in pnp. Station 2698070000 (Burgen 2, Baybach) publishes pnp='88977(DHHN2016)' "
    "(apparent upstream missing decimal comma for 88,977 m); 88977.0 is preserved verbatim in elevation_m and "
    "'88977(DHHN2016)' verbatim in pnp without silent modification."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "messstelle",
        "String",
        core_column="station_name",
        source_scope="rest_v01_messstellen",
        source_facts=("source.station.messstellen_registry",),
    ),
    StationMetadataField(
        "gewaesser",
        "String",
        core_column="water_body_name",
        source_scope="rest_v01_messstellen",
        source_facts=("source.station.messstellen_registry",),
    ),
    StationMetadataField(
        "pnp_value_m",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        datum_field="pnp_datum",
        datum_dtype="String",
        source_scope="rest_v01_messstellen",
        source_facts=("source.station.messstellen_registry",),
        support_facts=("source.station.pegelnullpunkt",),
        datum_support=("source.station.pegelnullpunkt",),
        description=(
            "Gauge-zero altitude (Pegelnullpunkt) in metres above the published vertical datum, "
            "parsed from pnp (gauge zero, not ground elevation)."
        ),
    ),
    StationMetadataField(
        "pnp",
        "String",
        source_scope="rest_v01_messstellen",
        source_facts=("source.station.messstellen_registry",),
        support_facts=("source.station.pegelnullpunkt",),
        description=(
            "Verbatim LfU RLP gauge-zero (Pegelnullpunkt) string combining the altitude value in "
            "metres and its parenthetical vertical datum."
        ),
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "de-rlp-messstellen-2026-12-18",
    "de-rlp-ptm-membership-2026-12-18",
    "de-rlp-p15-membership-2026-12-18",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.messstellen_registry",
        "source.station.utm32_coordinates",
        "source.station.pegelnullpunkt",
    ),
    "product": (
        "source.product.rest_v01_routes",
        "source.product.series_meaning_witnesses",
    ),
    "station_product": (
        "source.station.messstellen_registry",
        "source.station.pegelnullpunkt",
        "source.product.series_meaning_witnesses",
        "source.station_product.ptm_q_membership",
        "source.station_product.ptm_w_membership",
        "source.station_product.p15_q_membership",
        "source.station_product.p15_w_membership",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Landesamt für Umwelt Rheinland-Pfalz (LfU RLP)",
    operator="Wasserportal RLP / restdienste.rlp-umwelt.de",
    evidence_description="Selected official LfU RLP Wasserportal REST v01 catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=("source.provider.license", "source.provider.terms"),
    required_statements=(
        StatementRequirement("license", require_fact=True),
        StatementRequirement("terms", require_fact=True),
    ),
    forbidden_statement_kinds=("citation",),
    carrier_transformation_name="LfU RLP REST v01 source facts to canonical {carrier}; unestablished temporal and P15 statistic facts remain source_silent",
    terms_transformation_name="Selected Wasserportal RLP site-wide CC BY 4.0 licence and attribution template",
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
    """Bind selected official LfU RLP evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "build_source_descriptions"),
)
