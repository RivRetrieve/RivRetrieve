"""NRFA catalogue origins and reviewed station metadata fields."""

from datetime import datetime

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    EvidenceReference,
    FactBinding,
    MaterialIdentity,
    NativeTableIdentity,
    RecordingReference,
    SourceRecord,
    SourceStatement,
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
from rivretrieve._internal.catalogues.selected_provenance import complete_carrier_fact_groups
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

CRS_SUPPORT = "https://github.com/RivRetrieve/verification-evidence/blob/fd15877bab32fe6bdd20e60dce3cccaf6e0014a2/inventory/collections.json"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude")),
    "longitude": Field(NativeColumn("longitude")),
    "crs": Documented(DocumentedValue("EPSG:4326"), Evidence(CRS_SUPPORT)),
}

_NRFA_API_URL = "https://nrfaapps.ceh.ac.uk/nrfa/nrfa-api.html"
_NRFA_LOCATIONAL_URL = "https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/locational-information"
_NRFA_AUTHORITIES_URL = "https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/measuring-authorities"
_NRFA_HYDROMETRIC_AREAS_URL = "https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/hydrometric-areas"
_NRFA_BENCHMARK_URL = "https://nrfa.ceh.ac.uk/data/uk-benchmark-network"
_NRFA_NHMP_URL = "https://nrfa.ceh.ac.uk/nhmp"

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "name",
        "String",
        core_column="station_name",
        description="Gauging station name in the UK National River Flow Archive.",
        reference_url=_NRFA_API_URL,
    ),
    StationMetadataField(
        "river",
        "String",
        core_column="water_body_name",
        description="Name of the river monitored by the gauging station.",
        reference_url=_NRFA_API_URL,
    ),
    StationMetadataField(
        "catchment-area",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km²",
        support_facts=("source.station.metadata_definitions",),
        description="Catchment area draining to the gauging station in square kilometres.",
        reference_url=_NRFA_API_URL,
    ),
    StationMetadataField(
        "station-level",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        datum_field="station_altitude_datum",
        datum_dtype="String",
        datum_support=(
            "source.station.metadata_definitions",
            "source.station.regional_numbering",
            "source.station.uk_numbering",
            "source.station.uk_inventory",
        ),
        support_facts=("source.station.metadata_definitions", "source.station.altitude_location"),
        description=(
            "Station altitude in metres, generally taken from the banks of the gauging station "
            "above Ordnance Datum (Great Britain) or Malin Head (Northern Ireland)."
        ),
        reference_url=_NRFA_LOCATIONAL_URL,
    ),
    StationMetadataField(
        "location",
        "String",
        description="Name of the station location on the river.",
        reference_url=_NRFA_API_URL,
    ),
    StationMetadataField(
        "measuring-authority-id",
        "String",
        description="Identifier of the measuring authority responsible for providing river flow data to the NRFA.",
        reference_url=_NRFA_AUTHORITIES_URL,
    ),
    StationMetadataField(
        "measuring-authority-station-id",
        "String",
        description="Station identifier assigned by the measuring authority.",
        reference_url=_NRFA_AUTHORITIES_URL,
    ),
    StationMetadataField(
        "hydrometric-area",
        "Int64",
        description="UK hydrometric area number containing the station.",
        reference_url=_NRFA_HYDROMETRIC_AREAS_URL,
    ),
    StationMetadataField("opened", "String"),
    StationMetadataField("closed", "String"),
    StationMetadataField("station-type", "String"),
    StationMetadataField("factors-affecting-runoff", "String"),
    StationMetadataField(
        "benchmark",
        "Boolean",
        description="Whether the station belongs to the UK Benchmark Network of near-natural catchments.",
        reference_url=_NRFA_BENCHMARK_URL,
    ),
    StationMetadataField(
        "nhmp",
        "Boolean",
        description="Whether the station is included in the National Hydrological Monitoring Programme (NHMP).",
        reference_url=_NRFA_NHMP_URL,
    ),
    StationMetadataField("feh-pooling", "Boolean"),
    StationMetadataField("feh-qmed", "Boolean"),
    StationMetadataField("live-data", "Boolean"),
)

STATION_METADATA_NOTICE = (
    "Station metadata from the UK National River Flow Archive (UK Centre for Ecology & Hydrology). "
    "Station altitude generally describes the banks of the gauge, not stage zero. "
    "RivRetrieve preserves source values and names; the altitude datum association uses reviewed "
    "station numbering within the UK inventory."
)


_RECORDINGS = (
    (
        "api-help.html",
        "https://nrfaapps.ceh.ac.uk/nrfa/nrfa-api.html",
        "2026-12-21T18:49:59.795923+00:00",
        "b5f8bfa21ceeb69dda1d0d773f911eac3ce5a19d03bc323cdf54acadbfd2028e",
    ),
    (
        "station-number.html",
        "https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/station-number",
        "2026-12-21T18:50:00.885113+00:00",
        "a587f07f0edc19104b110b682e86f44446962db423bd33e6ba7b6a2a2a589576",
    ),
    (
        "locational-information.html",
        "https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/locational-information",
        "2026-12-21T18:50:00.334818+00:00",
        "f687a60b70aa8f1829e9d0508d35e93bd522e340c5b830c8ec47c7b46079908e",
    ),
    (
        "api-terms.html",
        "https://eidc.ceh.ac.uk/licences/nrfa-data-terms-and-conditions-for-api-access-to-time-series-data-and-metadata/",
        "2026-12-21T18:49:59.987693+00:00",
        "d1dd007ad2a9ec22daa4ad8bbc052c52d37ff281da5be6038e396c7989875532",
    ),
    (
        "hydrometric-areas.html",
        "https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/hydrometric-areas",
        "2026-12-21T18:50:01.201054+00:00",
        "b0643d9988a865f2df704a2a432ef35392e138bdb3dfe93a43abf4457f58f5b1",
    ),
    (
        "station-info.json",
        "https://nrfaapps.ceh.ac.uk/nrfa/ws/station-info?station=*&format=json-object&fields=id,name,river,location,lat-long,catchment-area,station-level,measuring-authority-id,measuring-authority-station-id,hydrometric-area,opened,closed,station-type,factors-affecting-runoff,benchmark,nhmp,feh-pooling,feh-qmed,live-data,data-summary",
        "2026-12-21T18:50:01.692697+00:00",
        "61ec340f7815dae010bc235aaea598563f1e027a73b81e0d01775def756f2051",
    ),
    (
        "station-ids.json",
        "https://nrfaapps.ceh.ac.uk/nrfa/ws/station-ids?format=json-object",
        "2026-12-21T18:50:01.533070+00:00",
        "3f8da8a47390468e422e2bdd1c07ccf2e29c86dd4ddec97f93f00d7a98c04639",
    ),
)
_INPUT_ROOT = f"maintenance/catalogue/{PROVIDER_ID}/inputs/"
_SERIES_IDENTITY_ROOT = f"maintenance/catalogue/{PROVIDER_ID}/series-identity/"
_SERIES_IDENTITY_RECORDINGS = (
    (
        "capture-03/annual-maximum.html",
        "https://nrfa.ceh.ac.uk/data/about-data/peak-flow-data/data-types/annual-maximum",
        "2026-11-16T10:24:47.139391+00:00",
        "e2ed4c1a279a79565a58645605890a78fdd03eeaf7076d3daec7afb792451300",
    ),
    (
        "capture-03/ratings-datums.html",
        "https://nrfa.ceh.ac.uk/data/about-data/peak-flow-data/data-types/ratings-datums",
        "2026-11-16T10:24:47.484847+00:00",
        "a12a89f004757cef780f1b50190fc7d4a03437d4e1d4779ab8b704d6cfe8a6d7",
    ),
    (
        "capture-04/derived-data-series.html",
        "https://nrfa.ceh.ac.uk/data/about-data/daily-flow-data/derived-data-series",
        "2026-11-16T10:57:13.635613+00:00",
        "19521732e88e1979347b9c7fe4523bda75782c91232f5965ea8f82f3daa70c64",
    ),
    (
        "capture-04/gauged-daily-flow-data.html",
        "https://nrfa.ceh.ac.uk/data/about-data/daily-flow-data/gauged-daily-flow-data",
        "2026-11-16T10:57:13.015196+00:00",
        "57560d2ad800f9ea31d99ea7e1c3041efd1312bb0d2f4fdbd825c247c0a2848c",
    ),
    (
        "capture-04/hydrometric-information.html",
        "https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/hydrometric-information",
        "2026-11-16T10:57:12.428213+00:00",
        "858b4271bb74139d0127e27b1adef4302fe8a23db7e0311cd3e13e30e88d19a2",
    ),
    (
        "capture-04/naturalised-flow-series.html",
        "https://nrfa.ceh.ac.uk/data/about-data/daily-flow-data/naturalised-flow-series",
        "2026-11-16T10:57:13.348444+00:00",
        "b97df8b3567604e4ce81912535659d14e0a455678ca2fd4bbe7d75bd0d372420",
    ),
    (
        "capture-04/nrfa-glossary.html",
        "https://nrfa.ceh.ac.uk/help/nrfa-glossary",
        "2026-11-16T10:57:12.718983+00:00",
        "6b0284f47ed1f6921a9d025102db625423ff03fbb61ca439d8ce6a8aae59f56f",
    ),
    (
        "capture-04/peaks-over-threshold-pot.html",
        "https://nrfa.ceh.ac.uk/data/about-data/peak-flow-data/data-types/peaks-over-threshold-pot",
        "2026-11-16T10:57:12.098209+00:00",
        "6b782276adaeaf4acc18cd03a1e5012ef8dfdfb392c24f33e1250e11823e665b",
    ),
)
NATIVE_TABLE_REPOSITORY_PATH = f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/catalogue/native.parquet"
NATIVE_TABLE_REVISION = "a6a49e3447329e9a78772e2194985a8a1e7297ab"
NATIVE_TABLE_SHA256 = "ccd87bcd2ae7ad1e61b4454d6925468bdb401be155e2ae7b8353e9a778f6420b"
NATIVE_TABLE_BYTE_SIZE = 223795


def build_acquisition_provenance() -> AcquisitionProvenance:
    recordings = tuple(
        RecordingReference(
            recording_id=filename,
            repository_path=root + filename,
            source_url=url,
            retrieved_at=datetime.fromisoformat(instant),
            media_type="application/json" if filename.endswith(".json") else "text/html",
            sha256=digest,
        )
        for root, group in ((_INPUT_ROOT, _RECORDINGS), (_SERIES_IDENTITY_ROOT, _SERIES_IDENTITY_RECORDINGS))
        for filename, url, instant, digest in group
    )
    acquisitions = tuple(
        AcquisitionRecord(
            acquisition_id=recording.recording_id,
            method="http_request",
            instant_type="retrieval",
            description="Retained NRFA station inventory or supporting source documentation",
            requested_from=(recording.source_url,),
            retrieved_at_start=recording.retrieved_at,
            recording_ids=(recording.recording_id,),
        )
        for recording in recordings
    ) + (
        AcquisitionRecord(
            acquisition_id="crs-clarification",
            method="corroborating_receipt",
            instant_type="private_redacted_corroborating_receipt",
            description="Retained NRFA clarification of station-info horizontal coordinates; correspondence content withheld",
            requested_from=(CRS_SUPPORT,),
            material=MaterialIdentity(
                filename="crs-clarification.eml",
                byte_count=112974,
                sha256="11ef1113b0b6f18579ce949cc970f5e4be89670b7e9d4afb9a1b1f0f9138deb9",
            ),
        ),
    )
    source_facts = {
        "station-info.json": ("source.station.native_metadata", "source.station_product.advertised_associations"),
        "station-ids.json": ("source.station.uk_inventory",),
        "api-help.html": ("source.station.metadata_definitions", "source.product.quantity_units"),
        "locational-information.html": ("source.station.altitude_location",),
        "station-number.html": ("source.station.regional_numbering",),
        "hydrometric-areas.html": ("source.station.uk_numbering",),
        "api-terms.html": ("source.provider.terms", "source.provider.attribution"),
        "crs-clarification": ("source.station.documented_crs",),
        "capture-04/gauged-daily-flow-data.html": ("source.product.daily_flow_semantics",),
        "capture-04/naturalised-flow-series.html": ("source.product.naturalised_flow_semantics",),
        "capture-04/derived-data-series.html": ("source.product.monthly_flow_semantics",),
        "capture-03/annual-maximum.html": ("source.product.amax_semantics",),
        "capture-04/peaks-over-threshold-pot.html": ("source.product.pot_semantics",),
        "capture-04/hydrometric-information.html": ("source.product.stage_gauge_reference",),
        "capture-03/ratings-datums.html": ("source.product.peak_stage_datums",),
        "capture-04/nrfa-glossary.html": ("source.product.stage_and_gauging_terms",),
    }
    pid = str(PROVIDER_ID)
    bindings = tuple(
        FactBinding(fact_group=acquisition, facts=facts, source_id=pid, acquisition_id=acquisition)
        for acquisition, facts in source_facts.items()
    )
    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id=pid,
        native_table=NativeTableIdentity(
            location_kind="retained",
            repository_path=NATIVE_TABLE_REPOSITORY_PATH,
            revision=NATIVE_TABLE_REVISION,
            sha256=NATIVE_TABLE_SHA256,
            byte_size=NATIVE_TABLE_BYTE_SIZE,
        ),
        source_records=(
            SourceRecord(
                source_id=pid,
                issuer="UK Centre for Ecology & Hydrology",
                operator="UK National River Flow Archive",
                acquisitions=acquisitions,
                evidence=tuple(
                    EvidenceReference(
                        evidence_id=recording.recording_id,
                        description="Retained NRFA source support",
                        recording=recording,
                    )
                    for recording in recordings
                ),
                statements=(
                    SourceStatement(
                        kind="license",
                        exact_text=(
                            "Click-Through Licence for Access to UK National River Flow Archive Data "
                            "Available from the UK Centre for Ecology & Hydrology"
                        ),
                        recording_id="api-terms.html",
                        fact="source.provider.terms",
                    ),
                    SourceStatement(
                        kind="citation",
                        exact_text="Data from the UK National River Flow Archive",
                        recording_id="api-terms.html",
                        fact="source.provider.attribution",
                    ),
                ),
            ),
        ),
        fact_bindings=bindings,
        fact_universe=tuple(fact for facts in source_facts.values() for fact in facts),
    )
    support = {
        "station": ("source.station.native_metadata", "source.station.uk_inventory", "source.station.documented_crs"),
        "product": (
            "source.product.quantity_units",
            "source.product.daily_flow_semantics",
            "source.product.naturalised_flow_semantics",
            "source.product.monthly_flow_semantics",
            "source.product.amax_semantics",
            "source.product.pot_semantics",
            "source.product.stage_gauge_reference",
            "source.product.peak_stage_datums",
            "source.product.stage_and_gauging_terms",
        ),
        "station_product": ("source.station_product.advertised_associations",),
        "provider": ("source.provider.terms", "source.provider.attribution", "source.station.uk_inventory"),
    }
    return complete_carrier_fact_groups(
        provenance,
        source_id=pid,
        carrier_source_facts=support,
        transformation_name_template="NRFA source support to {carrier} catalogue; snapshot associations and unknown bounds",
        fact_group_prefix="canonical",
    )


NATIVE_TABLE_ACQUISITION_IDS = ("station-info.json", "station-ids.json")
CATALOGUE_SUPPORTING_INPUTS = {
    "source.station.documented_crs": (_INPUT_ROOT + "crs-clarification.eml",),
}
CATALOGUE_BUILD_DECLARATIONS = (
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "prepare_native_table"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "product_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "series_identity"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "describe_catalogue"),
)
