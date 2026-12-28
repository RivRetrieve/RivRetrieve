"""Germany PEGELONLINE catalogue origins and acquisition provenance.

PEGELONLINE's
`stations.json?includeTimeseries=true&includeCharacteristicValues=true&includeTrmTimeseries=true`
response and terms-of-use page recording are retained in the private
`RivRetrieve/verification-evidence` archive under
`maintenance/catalogue/de_pegelonline/official/` alongside the derived 764-station
native table (`native.parquet`), matching the retained-input-receipt provenance
pattern.
"""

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
    ConstantCrsConversion,
    ConversionName,
    Field,
    NativeColumn,
)
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FACT_UNIVERSE
from rivretrieve._internal.catalogues.selected_provenance import complete_carrier_fact_groups
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

STATIONS_URL = (
    "https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations.json"
    "?includeTimeseries=true&includeCharacteristicValues=true&includeTrmTimeseries=true"
)
TERMS_URL = "https://pegelonline.wsv.de/gast/nutzungsbedingungen"

_CRS_FROM_COORDINATE_PRESENCE = ConstantCrsConversion(
    ConversionName("pegelonline_crs_from_coordinate_presence"),
    crs="EPSG:4326",
    on_missing="unknown",
)


STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("uuid")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Field(NativeColumn("latitude"), _CRS_FROM_COORDINATE_PRESENCE),
}

_PEGELONLINE_REST_DOC_URL = "https://www.pegelonline.wsv.de/webservice/dokuRestapi"

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "longname",
        "String",
        core_column="station_name",
        description="Full PEGELONLINE station name (up to 255 characters).",
        reference_url=_PEGELONLINE_REST_DOC_URL,
    ),
    StationMetadataField(
        "shortname",
        "String",
        description="Short PEGELONLINE station name (up to 40 characters).",
        reference_url=_PEGELONLINE_REST_DOC_URL,
    ),
    StationMetadataField(
        "water_longname",
        "String",
        core_column="water_body_name",
        description="Full name of the water body, flattened from water.longname.",
        reference_url=_PEGELONLINE_REST_DOC_URL,
    ),
    StationMetadataField(
        "water_shortname",
        "String",
        description="Short name of the water body, flattened from water.shortname.",
        reference_url=_PEGELONLINE_REST_DOC_URL,
    ),
    StationMetadataField(
        "number",
        "String",
        description="PEGELONLINE station number (German: Pegelnummer).",
        reference_url=_PEGELONLINE_REST_DOC_URL,
    ),
    StationMetadataField(
        "km",
        "Float64",
        source_unit="km",
        description="River kilometre along the waterway (German: Flusskilometer).",
        reference_url=_PEGELONLINE_REST_DOC_URL,
    ),
    StationMetadataField(
        "agency",
        "String",
        description="Operating waterway office or data-providing agency (German: Wasserstraßen- und Schifffahrtsamt or partner agency).",
        reference_url=_PEGELONLINE_REST_DOC_URL,
    ),
    StationMetadataField(
        "w_gauge_zero_value",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        datum_field="w_gauge_zero_unit",
        datum_dtype="String",
        datum_support=("source.station.gauge_zero",),
        support_facts=("source.station.gauge_zero",),
        description="Gauge-zero altitude (Pegelnullpunkt) of the W stage timeseries in metres above the published vertical datum, not ground elevation.",
        reference_url=_PEGELONLINE_REST_DOC_URL,
    ),
)

STATION_METADATA_NOTICE = (
    "Station metadata from WSV/GDWS's PEGELONLINE service "
    "(https://www.pegelonline.wsv.de/webservices/rest-api/v2). This RivRetrieve "
    "projection selected curated station-and-waterway discovery fields from the "
    "published station catalogue, retaining top-level keys verbatim and flattening "
    "nested water and W gaugeZero JSON objects with underscores (water_longname, "
    "water_shortname, w_gauge_zero_value, w_gauge_zero_unit). Core elevation_m "
    "exposes w_gauge_zero_value in metres (m) as the W timeseries gauge-zero "
    "altitude (Pegelnullpunkt) above the station's published geodetic vertical "
    "datum (w_gauge_zero_unit, such as m. ü. NHN, m. ü. NN, m ü. A., or mü.M.), "
    "not ground elevation. PEGELONLINE's terms page states the licence "
    "DL-DE->Zero-2.0 over information, products and services from the site "
    "with no origin-based exception."
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.native_identity",
        "source.station.native_geometry",
        "source.station.documented_crs",
    ),
    "product": ("source.product.native_timeseries_shortnames", "source.product.temporal_meaning"),
    "station_product": ("source.station.native_identity", "source.station_product.native_timeseries_listing"),
}

# Supports series.py's per-series SourceIdentity/PhysicalFacts evidence
# references (TIMESERIES_EVIDENCE/GAUGE_ZERO_EVIDENCE/EQUIDISTANCE_EVIDENCE)
# and the `elevation` metadata field's unit/datum facts
# (`STATION_METADATA_FIELDS`). Not canonical catalogue-table carriers, so these
# are declared and bound here without a complete_transformed_fact_universe
# transformation.
_SERIES_EVIDENCE_FACTS = (
    "source.station.timeseries_entry",
    "source.station.gauge_zero",
    "source.station.timeseries_equidistance",
)

NATIVE_TABLE_REVISION = "39076af9e49b1733496918d22ead37a874873d08"
NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (f"{PROVIDER_ID}-stations-catalogue",)


def build_acquisition_provenance(
    *,
    stations_retrieved_at: datetime,
    native_identity: NativeTableIdentity,
    terms_recording: RecordingReference,
    license_exact_text: str,
    stations_recording: RecordingReference | None = None,
) -> AcquisitionProvenance:
    """Build closed de_pegelonline acquisition provenance for the station catalogue.

    Parameters
    ----------
    stations_retrieved_at
        When the retained native table's one `stations.json` response was fetched.
    native_identity
        Byte identity of the retained native table (`native.parquet`).
    terms_recording
        Retained recording of PEGELONLINE's terms-of-use page.
    license_exact_text
        The exact licence sentence quoted from `terms_recording`'s retained bytes.
    stations_recording
        Optional retained recording reference for the `stations.json` snapshot.

    Returns
    -------
    AcquisitionProvenance
        Closed source and canonical fact bindings for the four catalogue tables.
    """
    stations_acquisition_id = f"{PROVIDER_ID}-stations-catalogue"
    terms_acquisition_id = f"{PROVIDER_ID}-terms"
    license_fact = f"source.{PROVIDER_ID}.license_statement"
    # Some source facts are shared across more than one canonical carrier group
    # (e.g. native station identity underlies both `station` and
    # `station_product`); bind each exactly once here, and let each carrier's
    # transformation below reference it again as an external input.
    source_facts = tuple(dict.fromkeys(fact for group in _CATALOGUE_SOURCE_FACTS.values() for fact in group))
    fact_universe = (*source_facts, *_SERIES_EVIDENCE_FACTS, license_fact)
    source_bindings = (
        FactBinding(
            fact_group=stations_acquisition_id,
            facts=source_facts,
            source_id=str(PROVIDER_ID),
            acquisition_id=stations_acquisition_id,
        ),
        FactBinding(
            fact_group=f"{stations_acquisition_id}-series-evidence",
            facts=_SERIES_EVIDENCE_FACTS,
            source_id=str(PROVIDER_ID),
            acquisition_id=stations_acquisition_id,
        ),
        FactBinding(
            fact_group=terms_acquisition_id,
            facts=(license_fact,),
            source_id=str(PROVIDER_ID),
            acquisition_id=terms_acquisition_id,
        ),
    )
    stations_record = AcquisitionRecord(
        acquisition_id=stations_acquisition_id,
        method="http_request",
        instant_type="retrieval",
        description="Complete PEGELONLINE station catalogue, including timeseries, characteristic values, and TRM timeseries",
        requested_from=(STATIONS_URL,),
        retrieved_at_start=stations_retrieved_at,
        recording_ids=(stations_recording.recording_id,) if stations_recording is not None else (),
    )
    evidence_refs: list[EvidenceReference] = []
    if stations_recording is not None:
        evidence_refs.append(
            EvidenceReference(
                evidence_id=stations_recording.recording_id,
                description="Complete PEGELONLINE station catalogue JSON snapshot",
                recording=stations_recording,
            )
        )
    evidence_refs.append(
        EvidenceReference(
            evidence_id=terms_recording.recording_id,
            description="PEGELONLINE terms-of-use page: licence DL-DE->Zero-2.0 over site information, "
            "products and services, with no origin-based exception",
            recording=terms_recording,
        )
    )
    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id=str(PROVIDER_ID),
        native_table=native_identity,
        source_records=(
            SourceRecord(
                source_id=str(PROVIDER_ID),
                issuer="Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV) / "
                "Generaldirektion Wasserstraßen und Schifffahrt (GDWS)",
                operator="PEGELONLINE (ITZBund)",
                acquisitions=(
                    stations_record,
                    AcquisitionRecord(
                        acquisition_id=terms_acquisition_id,
                        method="http_request",
                        instant_type="retrieval",
                        description="PEGELONLINE terms-of-use page recording",
                        requested_from=(terms_recording.source_url,),
                        retrieved_at_start=terms_recording.retrieved_at,
                        recording_ids=(terms_recording.recording_id,),
                    ),
                ),
                evidence=tuple(evidence_refs),
                statements=(
                    SourceStatement(
                        kind="license",
                        exact_text=license_exact_text,
                        recording_id=terms_recording.recording_id,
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
        transformation_name_template="PEGELONLINE source facts to canonical {carrier}; statistic and periods remain unknown",
        fact_group_prefix=f"canonical_{PROVIDER_ID}",
    )
    provenance = complete_transformed_fact_universe(
        provenance,
        ("provider.license", "provider.citation"),
        transformation=Transformation(
            name="Selected PEGELONLINE licence statement; no established citation wording",
            external_inputs=(ExternalFactReference(source_id=str(PROVIDER_ID), fact=license_fact),),
        ),
        fact_group=f"canonical_{PROVIDER_ID}_terms",
    )
    return complete_transformed_fact_universe(
        provenance,
        tuple(fact for fact in CATALOGUE_FACT_UNIVERSE if fact.startswith("provider.")),
        transformation=Transformation(
            name=f"RivRetrieve {PROVIDER_ID} identity and live-catalogue capabilities",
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

# Additional retained declarations used by these source facts; not original-body claims.
CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {}
