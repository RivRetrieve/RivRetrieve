"""South Tyrol (``it_bolzano``) source declarations for offline river station discovery."""

from __future__ import annotations

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    ExternalFactReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
    Transformation,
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
    CanonicalCompletion,
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

VERIFIED_LICENSE = "Creative Commons CC0 1.0 Universale - Public Domain Dedication (CC0 1.0)"

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("station_id")),
    "latitude": Field(NativeColumn("latitude"), FloatConversion()),
    "longitude": Field(NativeColumn("longitude"), FloatConversion()),
    "crs": Documented(
        DocumentedValue("EPSG:4326"),
        Evidence("https://geoservices.buergernetz.bz.it/services/meteo/v1/stations?coord_sys=EPSG:4326"),
    ),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Provincia Autonoma di Bolzano – Alto Adige / Autonome Provinz Bozen – Südtirol "
    "(Agenzia per la Protezione civile — Ufficio Idrologia e dighe), published under CC0 1.0 "
    "(Creative Commons CC0 1.0 Universale - Public Domain Dedication). "
    "Combines 52 active river-gauging ('*PG') stations from the Open Meteo Data v1/stations endpoint "
    "(source_scope='v1_stations', exposing verbatim NAME_I, NAME_D, NAME_L, NAME_E, and ALT in metres) "
    "with 3 retired '*PG' stations (22330PG, 36750PG, 91850PG) retained as distinct station IDs from "
    "the official WFS p_bz-Hydrology:GaugingStations layer (source_scope='wfs_gauging_stations', "
    "exposing verbatim NAME_IT, NAME_DE, NAME_LD, NAME_EN, and ELEVATION in metres) together with "
    "source_scopes. Non-overlapping scopes preserve a single scalar station_name and elevation_m per "
    "gauge in core view while exposing German, Ladin, and English names in extra=True. "
    "No vertical datum is stated in the source API or WFS metadata (API docs state only 'metri sul livello "
    "del mare' / 'Meter über dem Meeresspiegel'). Station 14750PG (Adige – Stava) carries the verbatim source "
    "value ALT=0 (and WFS ELEVATION=0), and retired station 22330PG carries the literal WFS string "
    "NAME_EN='NULL'; both are preserved unchanged without synthesis. Active v1/stations ALT differs from "
    "WFS ELEVATION on 37 of 52 active stations by up to 14.0 m; active rows expose v1/stations ALT."
)

_V1_API_DOC_IT_URL = (
    "https://data.civis.bz.it/de/dataset/1512fa49-3e97-40d7-9bdb-2fc76c9efe3c/"
    "resource/54aaa7f3-5bd2-4fe5-a242-75dd15c21c49/download/dokumentationopendatameteoitmm.pdf"
)
_WFS_CKAN_URL = "https://daten.buergernetz.bz.it/de/dataset/stazioni-idrometriche"

V1_STATIONS_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "NAME_I",
        "String",
        core_column="station_name",
        source_scope="v1_stations",
        source_facts=("source.station.v1_stations",),
        description="Italian station name in Open Meteo Data v1/stations (falls back to NAME_D when unavailable).",
        reference_url=_V1_API_DOC_IT_URL,
    ),
    StationMetadataField(
        "NAME_D",
        "String",
        source_scope="v1_stations",
        source_facts=("source.station.v1_stations",),
        description="German station name in Open Meteo Data v1/stations.",
        reference_url=_V1_API_DOC_IT_URL,
    ),
    StationMetadataField(
        "NAME_L",
        "String",
        source_scope="v1_stations",
        source_facts=("source.station.v1_stations",),
        description="Ladin station name in Open Meteo Data v1/stations (falls back to NAME_D when unavailable).",
        reference_url=_V1_API_DOC_IT_URL,
    ),
    StationMetadataField(
        "NAME_E",
        "String",
        source_scope="v1_stations",
        source_facts=("source.station.v1_stations",),
        description="English station name in Open Meteo Data v1/stations (falls back to NAME_D when unavailable).",
        reference_url=_V1_API_DOC_IT_URL,
    ),
    StationMetadataField(
        "ALT",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="v1_stations",
        source_facts=("source.station.v1_stations",),
        support_facts=("source.product.api_documentation",),
        description="Station elevation in metres above sea level in Open Meteo Data v1/stations (no named vertical datum).",
        reference_url=_V1_API_DOC_IT_URL,
    ),
)

WFS_GAUGING_STATIONS_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "NAME_IT",
        "String",
        core_column="station_name",
        source_scope="wfs_gauging_stations",
        source_facts=("source.station.wfs_gauging_stations",),
    ),
    StationMetadataField(
        "NAME_DE",
        "String",
        source_scope="wfs_gauging_stations",
        source_facts=("source.station.wfs_gauging_stations",),
    ),
    StationMetadataField(
        "NAME_LD",
        "String",
        source_scope="wfs_gauging_stations",
        source_facts=("source.station.wfs_gauging_stations",),
    ),
    StationMetadataField(
        "NAME_EN",
        "String",
        source_scope="wfs_gauging_stations",
        source_facts=("source.station.wfs_gauging_stations",),
    ),
    StationMetadataField(
        "ELEVATION",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope="wfs_gauging_stations",
        source_facts=("source.station.wfs_gauging_stations",),
        support_facts=("source.station.ckan_gauging_stations",),
        description="Retired station elevation in metres above sea level from the WFS GaugingStations layer (no named vertical datum).",
        reference_url=_WFS_CKAN_URL,
    ),
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    *V1_STATIONS_METADATA_FIELDS,
    *WFS_GAUGING_STATIONS_METADATA_FIELDS,
)

NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (
    "it-bolzano-v1-stations",
    "it-bolzano-wfs-gauging-stations",
    "it-bolzano-v1-sensors",
    "it-bolzano-unlisted-census-witnesses",
)

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.v1_stations",
        "source.station.wfs_gauging_stations",
    ),
    "product": (
        "source.product.v1_sensors",
        "source.product.sensor_type_catalogue",
        "source.product.api_documentation",
    ),
    "station_product": (
        "source.station.v1_stations",
        "source.station.wfs_gauging_stations",
        "source.product.v1_sensors",
        "source.station_product.unlisted_census_witnesses",
    ),
}

_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer=(
        "Provincia Autonoma di Bolzano – Alto Adige / Autonome Provinz Bozen – Südtirol — "
        "Agenzia per la Protezione civile (Ufficio Idrologia e dighe)"
    ),
    operator="Informatica Alto Adige S.p.A. / Südtiroler Informatik AG (geoservices.buergernetz.bz.it)",
    evidence_description="Selected official Provincia Autonoma di Bolzano source ({source_url})",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=(
        "source.station.crs_epsg4326",
        "source.station.ckan_gauging_stations",
        "source.provider.license",
        "source.provider.terms",
    ),
    required_statements=(StatementRequirement("license", require_fact=True),),
    forbidden_statement_kinds=("citation",),
    pre_carrier_completions=(
        CanonicalCompletion(
            facts=("station.crs",),
            transformation=Transformation(
                name=(
                    "Active v1/stations LONG/LAT verified against EPSG:25832 -> EPSG:4326; "
                    "3 retired WFS GaugingStations reprojected from EPSG:25832 to EPSG:4326"
                ),
                external_inputs=(
                    ExternalFactReference(source_id=str(PROVIDER_ID), fact="source.station.crs_epsg4326"),
                    ExternalFactReference(source_id=str(PROVIDER_ID), fact="source.station.wfs_gauging_stations"),
                ),
            ),
            fact_group=f"canonical_{PROVIDER_ID}_crs",
        ),
    ),
    carrier_transformation_name="Provincia Autonoma di Bolzano source facts to canonical {carrier}",
    terms_transformation_name=(
        "CC0 1.0 Public Domain Dedication (dati.gov.it / data.civis.bz.it) and unvalidated raw-data "
        "disclaimer (Open Meteo Data API documentation); no mandatory citation under CC0 1.0"
    ),
    terms_source_facts=("source.provider.license", "source.provider.terms"),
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
    """Bind selected official South Tyrol source evidence and derived native table to catalogue facts."""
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
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py", "project_station_metadata"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "read_catalogue_sources"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "PRODUCT_SPECS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "physical_facts"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/series.py", "source_series"),
)
