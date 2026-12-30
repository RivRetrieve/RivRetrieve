"""South Africa (Inkomati-Usuthu) IUCMA Water DSS (`za_iucma`) catalogue origins and provenance.

Coordinate CRS: all 48 flow gauges in ``IUCMA/FlowGauges``
(``GET /Dashboard/ApiGet/DashboardDataTable?...&dashboard_table=DashboardGIS&gis_path=IUCMA/FlowGauges``)
carry WKT ``MULTIPOINT((lon lat))`` geometries with explicit ``"srid": 4326``
(``EPSG:4326``, WGS84). Both the raw WKT ``geometry`` string and integer
``srid`` are preserved verbatim in ``native.parquet`` and projected to canonical
``latitude``, ``longitude``, and ``crs`` via typed ``FieldConversion`` classes.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping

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
    FieldConversion,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID as _PROVIDER_ID

PROVIDER_ID = str(_PROVIDER_ID)
PROVIDER_NAME = "Inkomati-Usuthu Catchment Management Agency (IUCMA)"

WATERDSS_TIMESERIES_URL = "https://riverops.iucma.co.za/dashboard/timeseriesview"
WATERDSS_API_BASE_URL = "https://riverops.iucma.co.za/Dashboard/ApiGet/DashboardDataTable"

_WKT_MULTIPOINT_RE = re.compile(
    r"^MULTIPOINT\s*\(\(\s*([-+]?\d+(?:\.\d+)?)\s+([-+]?\d+(?:\.\d+)?)\s*\)\)$",
    re.ASCII,
)


def parse_wkt_multipoint(value: object, canonical_column: str) -> float:
    """Extract canonical ``longitude`` or ``latitude`` from a WKT ``MULTIPOINT((lon lat))`` string."""
    if canonical_column not in {"latitude", "longitude"}:
        raise ValueError(f"WKT MULTIPOINT conversion only applies to latitude/longitude, got {canonical_column!r}")
    if not isinstance(value, str):
        raise ValueError(f"Expected WKT MULTIPOINT string, got {type(value).__name__}")
    match = _WKT_MULTIPOINT_RE.fullmatch(value.strip())
    if match is None:
        raise ValueError(f"Invalid WKT MULTIPOINT geometry: {value!r}")
    lon = float(match.group(1))
    lat = float(match.group(2))
    if not (math.isfinite(lon) and math.isfinite(lat)):
        raise ValueError(f"Non-finite WKT MULTIPOINT coordinates: {value!r}")
    return lon if canonical_column == "longitude" else lat


class WktMultipointCoordinateConversion(FieldConversion):
    """Extract decimal WGS84 latitude/longitude from verbatim WKT ``MULTIPOINT((lon lat))``."""

    __slots__ = ()

    @property
    def name(self) -> ConversionName:
        return ConversionName("za_iucma_wkt_multipoint")

    def apply(
        self,
        canonical_column: str,
        native_column: NativeColumn,
        native_row: Mapping[str, object],
    ) -> object:
        if native_column != NativeColumn("geometry"):
            raise ValueError(f"WKT MULTIPOINT conversion requires native column 'geometry', got {native_column!r}")
        return parse_wkt_multipoint(native_row[str(native_column)], canonical_column)


class SridToEpsgCrsConversion(FieldConversion):
    """Map verbatim integer ``srid`` (``4326``) from ``IUCMA/FlowGauges`` to ``EPSG:4326``."""

    __slots__ = ()

    @property
    def name(self) -> ConversionName:
        return ConversionName("za_iucma_srid_to_epsg")

    def apply(
        self,
        canonical_column: str,
        native_column: NativeColumn,
        native_row: Mapping[str, object],
    ) -> object:
        if canonical_column != "crs":
            raise ValueError(f"SRID conversion only applies to crs, got {canonical_column!r}")
        if native_column != NativeColumn("srid"):
            raise ValueError(f"SRID conversion requires native column 'srid', got {native_column!r}")
        value = native_row[str(native_column)]
        if type(value) is not int or value != 4326:
            raise ValueError(f"Unsupported IUCMA Water DSS srid value: {value!r}")
        return "EPSG:4326"


WKT_MULTIPOINT_CONVERSION = WktMultipointCoordinateConversion()
SRID_TO_EPSG_CONVERSION = SridToEpsgCrsConversion()

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(PROVIDER_ID)),
    "station_id": Field(NativeColumn("feature_id")),
    "latitude": Field(NativeColumn("geometry"), WKT_MULTIPOINT_CONVERSION),
    "longitude": Field(NativeColumn("geometry"), WKT_MULTIPOINT_CONVERSION),
    "crs": Field(NativeColumn("srid"), SRID_TO_EPSG_CONVERSION),
}

STATION_METADATA_NOTICE = (
    "Station metadata from the Inkomati-Usuthu Catchment Management Agency (IUCMA) Water DSS "
    "portal (https://riverops.iucma.co.za/), operated by EkoSource. Covers all 48 flow gauging "
    "stations in IUCMA/FlowGauges with native EPSG:4326 (srid=4326) WKT MULTIPOINT geometry, "
    "incorporating DWS Real-time, IUCMA Zednet Real-time, and MergedTS/Flow discharge series. "
    "Includes dam-outflow and canal gauges carrying DWS H-codes verbatim in feature_name. "
    "Core water_body_name, drainage_area_km2, elevation_m, and elevation_datum are null because "
    "WaterDSSWeb does not publish standalone river-name, catchment-area, or gauge-elevation fields. "
    "No open-data licence or prescribed citation text is published on riverops.iucma.co.za or "
    "iucma.co.za; license and citation remain null."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "feature_name",
        "String",
        core_column="station_name",
        source_scope="waterdss_gis_flowgauges",
        source_facts=("source.station.gis_flowgauges",),
        description=(
            "Official IUCMA Water DSS flow-gauge name from IUCMA/FlowGauges "
            "(typically '<River> at <Location>' or dam-outflow/canal description)."
        ),
        reference_url=WATERDSS_TIMESERIES_URL,
    ),
    StationMetadataField(
        "sub_basin",
        "String",
        core_column=None,
        source_scope="waterdss_jstree",
        source_facts=("source.station_product.jstree_links",),
        description=(
            "Inkomati-Usuthu Water Management Area sub-basin group in IUCMA Water DSS "
            "(Crocodile, Inkomati, Sabie-Sand, or Usuthu)."
        ),
        reference_url=WATERDSS_TIMESERIES_URL,
    ),
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "za-iucma-v2-gis-flowgauges",
    "za-iucma-v2-jstree",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": ("source.station.gis_flowgauges",),
    "product": (
        "source.station_product.jstree_links",
        "source.series.physical_meaning",
        "source.series.temporal_semantics",
    ),
    "station_product": (
        "source.station.gis_flowgauges",
        "source.station_product.jstree_links",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=PROVIDER_ID,
    issuer=PROVIDER_NAME,
    operator="EkoSource (IUCMA Water DSS / WaterDSSWeb)",
    evidence_description="Selected official IUCMA Water DSS (v2) source recording",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=("source.provider.terms_absence",),
    forbidden_statement_kinds=("license", "citation"),
    carrier_transformation_name=(
        "IUCMA Water DSS v2 source facts to canonical {carrier}; unestablished meanings remain unknown"
    ),
    terms_transformation_name=(
        "Selected IUCMA terms-absence recordings; no published open-data licence or prescribed citation"
    ),
    terms_source_facts=("source.provider.terms_absence",),
    provider_transformation_name=(
        f"RivRetrieve {PROVIDER_ID} identity and live WaterDSSWeb v2 observation capabilities"
    ),
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official IUCMA Water DSS v2 recordings and native table to catalogue facts."""
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


CATALOGUE_BUILD_DECLARATIONS: tuple[tuple[str, str | None], ...] = (
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "catalogue_source_descriptions"),
)

CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}
