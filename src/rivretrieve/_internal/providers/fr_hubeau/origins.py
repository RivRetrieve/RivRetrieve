"""France authority : NativeStationPartitions × FranceAvailability → AcquisitionProvenance (pure)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING

from rivretrieve._internal import catalogue_origins
from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    EvidenceReference,
    ExternalFactReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SemanticDigest,
    SourceRecord,
    SourceStatement,
    Transformation,
    complete_transformed_fact_universe,
)
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FACT_UNIVERSE
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

# Name mappings require genuine-input validation and owner disclosure approval
# before generated metadata can be packaged. Native presence is insufficient.
STATION_METADATA_NOTICE = (
    "Station metadata distributed by Hub’Eau through its hydrometry and river-temperature services "
    "(https://hubeau.eaufrance.fr/), used under the Etalab Open Licence "
    "(https://www.etalab.gouv.fr/licence-ouverte-open-licence). Hub’Eau distributes data from several "
    "producers; its role does not establish the original producer of every record. Source acquisition "
    "identities and dates remain in the catalogue provenance; acquisition dates are not asserted to be "
    "publisher last-update dates. RivRetrieve selected the declared source fields and encoded their "
    "values and absence states; source names remain unchanged. Processing and publication of this "
    "projection: RivRetrieve."
)

HYDROMETRY_SCOPE = "hydrometrie/referentiel/stations"
TEMPERATURE_SCOPE = "temperature/station"
SITE_SCOPE = "hydrometrie/referentiel/sites"
SITE_METADATA_FACT_PREFIX = "source.station.hubeau_site_metadata."
HYDROMETRY_METADATA_FACT = "source.station_inventory.hydrometry.metadata"
TEMPERATURE_METADATA_FACT = "source.station_inventory.temperature.metadata"
SITE_ASSOCIATION_FACT = "source.station_inventory.hydrometry.site_association"
HYDROMETRY_DEFINITION_FACT = "source.station.hubeau_hydrometry_metadata_definitions"
TEMPERATURE_DEFINITION_FACT = "source.station.hubeau_temperature_metadata_definitions"
STATION_DATUM_FACT = "source.station.hubeau_station_zero_point_datum_definition"
SITE_DATUM_FACT = "source.station.hubeau_site_altitude_datum_definition"
SITE_DEFINITION_FACT = "source.station.hubeau_site_metadata_definitions"
METADATA_TERMS_FACT = "source.provider.hubeau_station_metadata_reuse"

_HYDROMETRY_REF_URL = "https://hubeau.eaufrance.fr/page/api-hydrometrie"
_TEMPERATURE_REF_URL = "https://hubeau.eaufrance.fr/page/api-temperature-continu"

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField(
        "libelle_station",
        "String",
        core_column="station_name",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Common name of the hydrometric station within its measuring site.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "libelle_cours_eau",
        "String",
        core_column="water_body_name",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Full name of the watercourse associated with the hydrometric station.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "altitude_ref_alti_station",
        "Float64",
        core_column="elevation_m",
        source_unit="m",
        source_scope=HYDROMETRY_SCOPE,
        datum_field="code_systeme_alti_site",
        datum_dtype="Int64",
        datum_support=(STATION_DATUM_FACT,),
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Gauge-zero altitude in metres in the specified vertical reference system.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "code_site",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="National code uniquely identifying the parent hydrometric site.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "libelle_site",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Reference title of the parent hydrometric site.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "code_cours_eau",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="SANDRE watercourse code associated with the hydrometric station.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "type_station",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Hydrometric station category indicating the installed instrument type (such as LIMNI or DEB).",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "en_service",
        "Boolean",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Whether the hydrometric station is currently in service.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "date_ouverture_station",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Commissioning timestamp (UTC) when the hydrometric station began operating.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "date_fermeture_station",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Decommissioning timestamp (UTC) when the hydrometric station ceased operating.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "influence_locale_station",
        "Int64",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Code indicating local upstream or downstream hydraulic influence at the station.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "code_regime_station",
        "Int64",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Flow-regime code (1 to 3) specifying the regime to which station data qualification applies.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "code_finalite_station",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="SANDRE purpose code describing the hydrological role of the station.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "qualification_donnees_station",
        "Int64",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Overall data quality qualification code for the hydrometric station by flow regime.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "code_sandre_reseau_station",
        "List(String)",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="SANDRE codes of the monitoring networks collecting data from the station.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "code_commune_station",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="INSEE code of the commune where the hydrometric station is located.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "libelle_commune",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Full name of the commune where the hydrometric station is located.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "code_departement",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="INSEE code of the department where the hydrometric station is located.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "libelle_departement",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Full name of the department where the hydrometric station is located.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "code_region",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="INSEE code of the region where the hydrometric station is located.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "libelle_region",
        "String",
        source_scope=HYDROMETRY_SCOPE,
        source_facts=(HYDROMETRY_METADATA_FACT,),
        support_facts=(HYDROMETRY_DEFINITION_FACT,),
        description="Full name of the region where the hydrometric station is located.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "libelle_station",
        "String",
        core_column="station_name",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="SANDRE label of the river-temperature measuring station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "libelle_cours_eau",
        "String",
        core_column="water_body_name",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="SANDRE label of the hydrographic entity associated with the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "libelle_masse_eau",
        "String",
        core_column="water_body_name",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="Name of the water body associated with the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "altitude",
        "Float64",
        core_column=None,
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="Altitude of the characteristic point of the temperature station (unit and datum unspecified in API).",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "superficie_topo",
        "Float64",
        core_column=None,
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="Topographic catchment area of the temperature station (unit unspecified in API).",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "superficie_reelle",
        "Float64",
        core_column=None,
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="Actual catchment area of the temperature station (unit unspecified in API).",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "code_cours_eau",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="SANDRE code of the hydrographic entity associated with the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "code_troncon_hydro",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="SANDRE code of the hydrographic reach associated with the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "code_masse_eau",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="National water-body code associated with the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "code_eu_masse_eau",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="European water-body code associated with the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "code_bassin",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="National WFD (DCE) basin code for the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "libelle_bassin",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="Name of the WFD (DCE) basin for the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "code_eu_bassin",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description=None,
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "code_sous_bassin",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="European administrative WFD (DCE) sub-basin code for the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "libelle_sous_bassin",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="Name of the administrative WFD (DCE) sub-basin for the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "nature_station",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="SANDRE code for the nature of the temperature measuring station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "type_entite_hydro",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="SANDRE code for the type of hydrographic entity associated with the temperature station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "date_mise_en_service",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="Commissioning date of the temperature measuring station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "date_mise_hors_service",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="Decommissioning date of the temperature measuring station.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "code_commune",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="INSEE code of the commune to which the temperature station belongs.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "libelle_commune",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="Name of the commune to which the temperature station belongs.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "code_departement",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="INSEE code of the department to which the temperature station belongs.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "libelle_departement",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="Name of the department to which the temperature station belongs.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "code_region",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="INSEE code of the region to which the temperature station belongs.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "libelle_region",
        "String",
        source_scope=TEMPERATURE_SCOPE,
        source_facts=(TEMPERATURE_METADATA_FACT,),
        support_facts=(TEMPERATURE_DEFINITION_FACT,),
        description="INSEE name of the region to which the temperature station belongs.",
        reference_url=_TEMPERATURE_REF_URL,
    ),
    StationMetadataField(
        "altitude_site",
        "Float64",
        core_column=None,
        source_scope=SITE_SCOPE,
        source_facts=("source.station.hubeau_site_metadata", SITE_ASSOCIATION_FACT),
        support_facts=(SITE_DEFINITION_FACT,),
        description="Site altitude from the Hub'Eau hydrometric sites reference endpoint (unit unspecified in API).",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "code_systeme_alti_site",
        "Int64",
        core_column=None,
        source_scope=SITE_SCOPE,
        source_facts=("source.station.hubeau_site_metadata", SITE_ASSOCIATION_FACT),
        support_facts=(SITE_DATUM_FACT,),
        description="SANDRE vertical reference system code for the hydrometric site altitude.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "surface_bv",
        "Float64",
        core_column="drainage_area_km2",
        source_unit="km²",
        source_scope=SITE_SCOPE,
        source_facts=("source.station.hubeau_site_metadata", SITE_ASSOCIATION_FACT),
        support_facts=(SITE_DEFINITION_FACT,),
        description="Catchment drainage area of the hydrometric site in square kilometres.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
    StationMetadataField(
        "libelle_cours_eau",
        "String",
        core_column="water_body_name",
        source_scope=SITE_SCOPE,
        source_facts=("source.station.hubeau_site_metadata", SITE_ASSOCIATION_FACT),
        support_facts=(SITE_DEFINITION_FACT,),
        description="Full name of the watercourse associated with the hydrometric site.",
        reference_url=_HYDROMETRY_REF_URL,
    ),
)

if TYPE_CHECKING:
    from .generate_catalogue import FranceAvailability, NativeInventoryCapture

CODE_PROJECTION_31_AXIS_TRANSPOSITION = MappingProxyType(
    {"latitude": "longitude_station", "longitude": "latitude_station"}
)
CODE_PROJECTION_31_METROPOLITAN_BOUNDS = MappingProxyType(
    {"latitude": (42.4174, 49.989435), "longitude": (-0.616424, 5.593353)}
)


class Projection31PreconditionError(ValueError):
    """Projection-31 source columns do not have the evidenced transposition signature."""


class Projection31BoundsError(ValueError):
    """Corrected projection-31 coordinates remain outside evidenced bounds."""


def hydrometry_coordinates(native_row: Mapping[str, object]) -> tuple[object, object]:
    latitude = native_row["latitude_station"]
    longitude = native_row["longitude_station"]
    if native_row["code_projection"] != 31:
        return latitude, longitude
    if native_row["coordonnee_x_station"] != latitude or native_row["coordonnee_y_station"] != longitude:
        raise Projection31PreconditionError
    corrected_latitude = longitude
    corrected_longitude = latitude
    latitude_bounds = CODE_PROJECTION_31_METROPOLITAN_BOUNDS["latitude"]
    longitude_bounds = CODE_PROJECTION_31_METROPOLITAN_BOUNDS["longitude"]
    if not (
        isinstance(corrected_latitude, int | float)
        and isinstance(corrected_longitude, int | float)
        and latitude_bounds[0] <= corrected_latitude <= latitude_bounds[1]
        and longitude_bounds[0] <= corrected_longitude <= longitude_bounds[1]
    ):
        raise Projection31BoundsError
    return corrected_latitude, corrected_longitude


class HydrometryCoordinateConversion(catalogue_origins.FieldConversion):
    """Apply France's evidenced projection-31 axis correction to one coordinate."""

    __slots__ = ()

    @property
    def name(self) -> catalogue_origins.ConversionName:
        return catalogue_origins.ConversionName("fr_hubeau.projection_31_axis_correction")

    def apply(
        self,
        canonical_column: str,
        native_column: catalogue_origins.NativeColumn,
        native_row: Mapping[str, object],
    ) -> object:
        expected_native_column = {
            "latitude": "latitude_station",
            "longitude": "longitude_station",
        }.get(canonical_column)
        if expected_native_column is None:
            raise ValueError("Hubeau coordinate conversion is only defined for coordinates")
        if native_column != expected_native_column:
            raise ValueError(f"Hubeau {canonical_column} conversion requires native field {expected_native_column!r}")
        latitude, longitude = hydrometry_coordinates(native_row)
        return latitude if canonical_column == "latitude" else longitude


CRS_EVIDENCE_URL = (
    "https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations?code_station=1011000101&format=geojson"
)
TEMPERATURE_CRS_EVIDENCE_URL = "https://hubeau.eaufrance.fr/api/v1/temperature/station?size=2000&format=json"

HYDROMETRY_STATION_CATALOGUE_ORIGINS: dict[str, catalogue_origins.CatalogueOrigin] = {
    "provider_id": catalogue_origins.Authored(catalogue_origins.AuthoredValue(str(PROVIDER_ID))),
    "station_id": catalogue_origins.Field(catalogue_origins.NativeColumn("code_station")),
    "latitude": catalogue_origins.Field(
        catalogue_origins.NativeColumn("latitude_station"), HydrometryCoordinateConversion()
    ),
    "longitude": catalogue_origins.Field(
        catalogue_origins.NativeColumn("longitude_station"), HydrometryCoordinateConversion()
    ),
    "crs": catalogue_origins.Documented(
        catalogue_origins.DocumentedValue("EPSG:4326"),
        catalogue_origins.Evidence(CRS_EVIDENCE_URL),
    ),
}

TEMPERATURE_STATION_CATALOGUE_ORIGINS: dict[str, catalogue_origins.CatalogueOrigin] = {
    "provider_id": catalogue_origins.Authored(catalogue_origins.AuthoredValue(str(PROVIDER_ID))),
    "station_id": catalogue_origins.Field(catalogue_origins.NativeColumn("code_station")),
    "latitude": catalogue_origins.Field(
        catalogue_origins.NativeColumn("latitude"), catalogue_origins.FloatConversion()
    ),
    "longitude": catalogue_origins.Field(
        catalogue_origins.NativeColumn("longitude"), catalogue_origins.FloatConversion()
    ),
    "crs": catalogue_origins.Documented(
        catalogue_origins.DocumentedValue("EPSG:4326"),
        catalogue_origins.Evidence(TEMPERATURE_CRS_EVIDENCE_URL),
    ),
}

FRANCE_ORIGIN_DECLARATIONS = MappingProxyType(
    {
        "hydrometrie/referentiel/stations": HYDROMETRY_STATION_CATALOGUE_ORIGINS,
        "temperature/station": TEMPERATURE_STATION_CATALOGUE_ORIGINS,
    }
)

NATIVE_TABLE_SHA256 = "4ff9439d0abd7f479d17b2c608d923d7834ea3df084ed08a3af9cec1d35ab687"
NATIVE_TABLE_BYTE_SIZE = 1049930
NATIVE_TABLE_REVISION = "5dc8e480e426babe109c0467c5e0c374f92239c3"
NATIVE_TABLE_REPOSITORY_PATH = "src/rivretrieve/_internal/providers/fr_hubeau/catalogue/native.parquet"
NATIVE_TABLE_SEMANTIC_SHA256 = "f5c3d84a4e6674a1aa5e6b951576edf6bcbdf77867ab0e5c3ffe2f09adbf7322"
_TERMS_FILE = "fr_hubeau_terms_licence.html"
_TERMS_SHA256 = "82ff424acd31cdff38df4307bb8e8674d2cdc82659c99b4a117455cacd8d19cc"
_LICENSE = "La réutilisation des Jeux de données est régie par la licence ouverte Etalab, https://www.etalab.gouv.fr/licence-ouverte-open-licence. Les Jeux de données sont donc librement et gratuitement utilisables et réutilisables, y compris dans un but commercial."
_CITATION = "L'utilisateur de ces données doit néanmoins veiller à citer l'auteur des Jeux de données."


SITE_METADATA_ROOT = "maintenance/catalogue/station_metadata/sources/fr_hubeau/sites"
SITE_METADATA_MANIFEST_SHA256 = "066fdcee31a53a21b5d680bb78926c76b94522cd1f6559a432e1ad0c527aa537"
SITE_METADATA_LINEAGE_SHA256 = "dad2ff48c605991456f1b5abc78757704392e79d8e924870d496599c16c41584"

HYDROMETRY_METADATA_REFERENCE = RecordingReference(
    recording_id="fr_hubeau-hydrometry-api-docs",
    repository_path="maintenance/catalogue/station_metadata/sources/fr_hubeau/hydrometry-api-docs/body",
    source_url="https://hubeau.eaufrance.fr/api/v2/hydrometrie/api-docs",
    retrieved_at=datetime.fromisoformat("2026-10-04T10:21:06.396725+00:00"),
    media_type="application/json",
    sha256="98217f1a8987d44682480dd2325482b81fee08de5311163d6eacc6ac883f92af",
)

TEMPERATURE_METADATA_REFERENCE = RecordingReference(
    recording_id="fr_hubeau-temperature-api-docs",
    repository_path="maintenance/catalogue/station_metadata/sources/fr_hubeau/temperature-api-docs/body",
    source_url="https://hubeau.eaufrance.fr/api/v1/temperature/api-docs",
    retrieved_at=datetime.fromisoformat("2026-10-04T10:21:06.913791+00:00"),
    media_type="application/json",
    sha256="797506a9cf78fbba29fb82eca71ac278d7fe84bd90aa4552ac79a71752c059ef",
)

METADATA_TERMS_REFERENCE = RecordingReference(
    recording_id="fr_hubeau-hubeau-current-terms",
    repository_path="maintenance/catalogue/station_metadata/sources/fr_hubeau/hubeau-current-terms/body",
    source_url="https://hubeau.eaufrance.fr/page/conditions-generales",
    retrieved_at=datetime.fromisoformat("2026-10-04T10:25:13.720572+00:00"),
    media_type="text/html; charset=UTF-8",
    sha256="a7bcaa263eac40389f73cdfe03d2ec98363287f9742fab3386f6e6194ef54324",
)

_PUBLICATION_DOCUMENTS = (
    (
        "fr_hubeau_hydrometrie",
        "Hydrometry distribution and network roles",
        "tests/test_data/fr_hubeau_hydrometrie.html",
        "https://hubeau.eaufrance.fr/page/api-hydrometrie",
        "2026-09-13T17:56:22.140907+00:00",
        "text/html; charset=UTF-8",
        "0fac4526c51ea72921747e23726024359991c25fb5781b32bc368c9cc9ded509",
    ),
)


def build_acquisition_provenance(
    *,
    hydrometry_station_ids: tuple[str, ...],
    temperature_station_ids: tuple[str, ...],
    availability: FranceAvailability,
    native_capture: NativeInventoryCapture | None = None,
) -> AcquisitionProvenance:
    """Bind official publication separately from original measurement authorship."""
    station_ids = hydrometry_station_ids + temperature_station_ids
    if not station_ids or len(set(station_ids)) != len(station_ids):
        raise ValueError("Hub’Eau provenance requires unique station identifiers")
    terms = RecordingReference(
        recording_id="fr_hubeau_terms",
        repository_path=f"tests/test_data/{_TERMS_FILE}",
        source_url="https://hubeau.eaufrance.fr/page/conditions-generales",
        retrieved_at=datetime.fromisoformat("2026-08-20T15:39:10Z"),
        media_type="text/html; charset=UTF-8",
        sha256=_TERMS_SHA256,
    )
    temperature = RecordingReference(
        recording_id="fr_hubeau_temperature_openapi",
        repository_path="tests/test_data/fr_hubeau_temperature_openapi.json",
        source_url="https://hubeau.eaufrance.fr/api/v1/temperature/api-docs",
        retrieved_at=datetime.fromisoformat("2026-09-02T14:50:55.466790Z"),
        media_type="application/json",
        sha256="797506a9cf78fbba29fb82eca71ac278d7fe84bd90aa4552ac79a71752c059ef",
    )
    evidence: dict[str, list[EvidenceReference]] = {
        "fr_hubeau": [
            EvidenceReference(
                evidence_id="fr_hubeau_terms", description="Hub'Eau general conditions section 5.1.3", recording=terms
            ),
            EvidenceReference(
                evidence_id="fr_hubeau_temperature_openapi",
                description="Official temperature API contract for chronique result fields",
                recording=temperature,
            ),
        ],
    }
    acquisitions: dict[str, list[AcquisitionRecord]] = {
        "fr_hubeau": [
            AcquisitionRecord(
                acquisition_id="hydrometry_catalogue_capture_2026_08_02",
                method="http_campaign",
                instant_type="retrieval",
                description="Seven complete Hub’Eau hydrometry referential pages, 6,454 rows; station identity and location, not historical measurement authorship",
                requested_from=tuple(
                    f"https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations?size=1000&page={page}&format=json"
                    for page in range(1, 8)
                ),
                retrieved_at_start=datetime.fromisoformat("2026-08-02T17:32:58Z"),
            ),
            AcquisitionRecord(
                acquisition_id="temperature_catalogue_capture_2026_08_02",
                method="http_request",
                instant_type="retrieval",
                description="Complete Hub’Eau temperature station response, 869 rows; station identity and location, not historical measurement authorship",
                requested_from=("https://hubeau.eaufrance.fr/api/v1/temperature/station?size=2000&format=json",),
                retrieved_at_start=datetime.fromisoformat("2026-08-02T17:33:34Z"),
            ),
            AcquisitionRecord(
                acquisition_id="temperature_semantics_openapi_2026_09_02",
                method="http_request",
                instant_type="retrieval",
                description="Official temperature API contract without stated temporal support",
                requested_from=(temperature.source_url,),
                retrieved_at_start=temperature.retrieved_at,
                recording_ids=(temperature.recording_id,),
            ),
            AcquisitionRecord(
                acquisition_id="general_conditions_capture_2026_08_20",
                method="http_request",
                instant_type="retrieval",
                description="Hub’Eau general conditions; naming a publisher does not resolve requested dataset-author credit",
                requested_from=(terms.source_url,),
                retrieved_at_start=terms.retrieved_at,
                recording_ids=(terms.recording_id,),
            ),
            AcquisitionRecord(
                acquisition_id="observation_transport",
                method="runtime_http_request",
                instant_type="runtime",
                description="Official Hub’Eau publication of station daily hydrometry and reported temperature; original measurement authorship remains unestablished",
                requested_from=(
                    "https://hubeau.eaufrance.fr/api/v2/hydrometrie/obs_elab?code_entite={station}&grandeur_hydro_elab={metric}",
                    "https://hubeau.eaufrance.fr/api/v1/temperature/chronique?code_station={station}",
                ),
            ),
        ],
    }
    if native_capture is not None:
        acquisitions["fr_hubeau"][:2] = [native_capture.hydrometry, native_capture.temperature]
        evidence["fr_hubeau"].extend(native_capture.evidence)
    bindings: list[FactBinding] = []

    def bind(group: str, facts: tuple[str, ...], source: str, acquisition: str) -> None:
        bindings.append(FactBinding(fact_group=group, facts=facts, source_id=source, acquisition_id=acquisition))

    for identifier, scope, path, url, instant, media_type, digest in _PUBLICATION_DOCUMENTS:
        source = "fr_hubeau"
        recording = RecordingReference(
            recording_id=identifier,
            repository_path=path,
            source_url=url,
            retrieved_at=datetime.fromisoformat(instant),
            media_type=media_type,
            sha256=digest,
        )
        evidence[source].append(EvidenceReference(evidence_id=identifier, description=scope, recording=recording))
        acquisitions[source].append(
            AcquisitionRecord(
                acquisition_id=identifier,
                method="http_request",
                instant_type="retrieval",
                description=scope + "; official publication does not establish all historical measurement authorship",
                requested_from=(url,),
                retrieved_at_start=recording.retrieved_at,
                recording_ids=(identifier,),
            )
        )
        bind(identifier, (f"source.publication.{identifier}",), source, identifier)
    bind(
        "terms_statements",
        ("source.hubeau.license_statement", "source.hubeau.citation_statement"),
        "fr_hubeau",
        "general_conditions_capture_2026_08_20",
    )
    bind(
        "hydrometry_platform_and_product_external",
        ("source.provider.platform", "source.product.hydrometry_api_semantics"),
        "fr_hubeau",
        "fr_hubeau_hydrometrie",
    )
    bind(
        "temperature_product_external",
        ("source.product.temperature_api_semantics",),
        "fr_hubeau",
        "temperature_semantics_openapi_2026_09_02",
    )
    bind("observation_transport", ("source.observation.transport",), "fr_hubeau", "observation_transport")
    for partition, ids, acquisition in (
        (
            "hydrometry",
            hydrometry_station_ids,
            native_capture.hydrometry.acquisition_id if native_capture else "hydrometry_catalogue_capture_2026_08_02",
        ),
        (
            "temperature",
            temperature_station_ids,
            native_capture.temperature.acquisition_id if native_capture else "temperature_catalogue_capture_2026_08_02",
        ),
    ):
        bind(
            acquisition,
            (f"source.station_inventory.{partition}.identity_location_crs",)
            + tuple(f"source.station.{station}.identity_location_crs" for station in ids),
            "fr_hubeau",
            acquisition,
        )
    bindings.append(
        FactBinding(
            fact_group="canonical_station_identity_geometry",
            facts=("station.station_id", "station.latitude", "station.longitude", "station.crs"),
            source_id=None,
            acquisition_id=None,
            transformation=Transformation(
                name="Hub’Eau native station fields with independently evidenced coordinate correction",
                external_inputs=tuple(
                    ExternalFactReference(
                        source_id="fr_hubeau", fact=f"source.station_inventory.{partition}.identity_location_crs"
                    )
                    for partition in ("hydrometry", "temperature")
                ),
            ),
        )
    )
    for pair in availability.pairs:
        external = []
        for index, acquisition in enumerate(pair.acquisitions):
            source = "fr_hubeau"
            if acquisition.role != "publisher_count":
                raise ValueError("Hub’Eau availability cannot use another publication service")
            identifier = f"availability_{pair.code_station}_{pair.product_id}_{index}"
            fact = f"source.availability.{pair.code_station}.{pair.product_id}.{index}"
            acquisitions[source].append(
                AcquisitionRecord(
                    acquisition_id=identifier,
                    method=acquisition.method,
                    instant_type="retrieval",
                    description=f"{acquisition.role}; HTTP {acquisition.http_status}; {pair.status}; {pair.basis}. Availability only, not numerical values or continuous history.",
                    requested_from=acquisition.requested_from,
                    retrieved_at_start=acquisition.retrieved_at_start,
                    material=acquisition.material,
                )
            )
            bind(identifier, (fact,), source, identifier)
            external.append(ExternalFactReference(source_id=source, fact=fact))
        if not external:
            external.append(
                ExternalFactReference(
                    source_id="fr_hubeau", fact=f"source.station.{pair.code_station}.identity_location_crs"
                )
            )
        bindings.append(
            FactBinding(
                fact_group=f"availability:{pair.code_station}:{pair.product_id}",
                facts=(f"station_product:{pair.code_station}:{pair.product_id}.availability",),
                source_id=None,
                acquisition_id=None,
                transformation=Transformation(
                    name="dated station-product availability conclusion", external_inputs=tuple(external)
                ),
            )
        )
    for source, acquisition_id, products in (
        (
            "fr_hubeau",
            "observation_transport",
            {"discharge_daily_mean", "discharge_daily_max", "stage_daily_max", "water_temperature_reported"},
        ),
    ):
        bind(
            f"observation_publication:{source}",
            tuple(
                f"source.observation.{pair.code_station}.{pair.product_id}.values_quality"
                for pair in availability.pairs
                if pair.product_id in products
            ),
            source,
            acquisition_id,
        )
    sources = (
        SourceRecord(
            source_id="fr_hubeau",
            issuer="Hub’Eau",
            operator="OFB / Service Central Vigicrues / BRGM, éditeurs Hub’Eau",
            acquisitions=tuple(acquisitions["fr_hubeau"]),
            evidence=tuple(evidence["fr_hubeau"]),
            statements=(
                SourceStatement(
                    kind="license",
                    exact_text=_LICENSE,
                    recording_id=terms.recording_id,
                    fact="source.hubeau.license_statement",
                ),
                SourceStatement(
                    kind="citation",
                    exact_text=_CITATION,
                    recording_id=terms.recording_id,
                    fact="source.hubeau.citation_statement",
                ),
            ),
        ),
    )
    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id=str(PROVIDER_ID),
        native_table=native_capture.native_table
        if native_capture
        else NativeTableIdentity(
            repository_path=NATIVE_TABLE_REPOSITORY_PATH,
            revision=NATIVE_TABLE_REVISION,
            sha256=NATIVE_TABLE_SHA256,
            byte_size=NATIVE_TABLE_BYTE_SIZE,
            semantic_digest=SemanticDigest(
                name="fr_hubeau.native_table_content_sha256", sha256=NATIVE_TABLE_SEMANTIC_SHA256
            ),
        ),
        source_records=sources,
        fact_bindings=tuple(bindings),
        fact_universe=tuple(fact for binding in bindings for fact in binding.facts),
    )
    return complete_transformed_fact_universe(
        provenance,
        CATALOGUE_FACT_UNIVERSE,
        transformation=Transformation(
            name="fr_hubeau external facts to RivRetrieve canonical catalogue carriers",
            external_inputs=(
                ExternalFactReference(source_id="fr_hubeau", fact="source.provider.platform"),
                ExternalFactReference(source_id="fr_hubeau", fact="source.product.hydrometry_api_semantics"),
                ExternalFactReference(source_id="fr_hubeau", fact="source.product.temperature_api_semantics"),
            ),
        ),
    )


def station_metadata_fields(recording_ids: tuple[str, ...]) -> tuple[StationMetadataField, ...]:
    """Bind site values to their selected responses and native station-to-site links."""
    if not recording_ids or len(set(recording_ids)) != len(recording_ids) or any(not item for item in recording_ids):
        raise ValueError("Hub’Eau site metadata requires distinct selected recording identities")
    site_facts = tuple(SITE_METADATA_FACT_PREFIX + item for item in recording_ids)
    return tuple(
        replace(field, source_facts=(*site_facts, SITE_ASSOCIATION_FACT)) if field.source_scope == SITE_SCOPE else field
        for field in STATION_METADATA_FIELDS
    )


def with_station_metadata_sources(
    provenance: AcquisitionProvenance, site_recordings: tuple[RecordingReference, ...]
) -> AcquisitionProvenance:
    """Add source-specific definitions and distinct retained site-response events.

    Site URLs identify the public retrieval context, not exact replay requests.
    Exact batch filters and requests remain in the private originals and receipts.
    Neither equal endpoints nor equal bytes merge distinct recorded events.
    """
    station_metadata_fields(tuple(item.recording_id for item in site_recordings))
    sources = list(provenance.source_records)
    source_index = next(index for index, source in enumerate(sources) if source.source_id == "fr_hubeau")
    source = sources[source_index]
    acquisitions = list(source.acquisitions)
    evidence = list(source.evidence)
    bindings = []
    for partition, facts in (
        ("hydrometry", (HYDROMETRY_METADATA_FACT, SITE_ASSOCIATION_FACT)),
        ("temperature", (TEMPERATURE_METADATA_FACT,)),
    ):
        original = next(
            binding
            for binding in provenance.fact_bindings
            if f"source.station_inventory.{partition}.identity_location_crs" in binding.facts
        )
        bindings.append(
            FactBinding(
                fact_group=f"hubeau_{partition}_native_metadata",
                facts=facts,
                source_id=original.source_id,
                acquisition_id=original.acquisition_id,
            )
        )
    for recording, facts, description in (
        (
            HYDROMETRY_METADATA_REFERENCE,
            (HYDROMETRY_DEFINITION_FACT, STATION_DATUM_FACT, SITE_DEFINITION_FACT, SITE_DATUM_FACT),
            "Original Hub’Eau hydrometry station/site field definitions; surface_bv is described as “Superficie du BV en kmÂ²”",
        ),
        (
            TEMPERATURE_METADATA_REFERENCE,
            (TEMPERATURE_DEFINITION_FACT,),
            "Original Hub’Eau temperature station field definitions; no separate elevation/area unit is established",
        ),
        (
            METADATA_TERMS_REFERENCE,
            (METADATA_TERMS_FACT,),
            "Original Hub’Eau dataset reuse conditions; publisher identity does not establish every original data author",
        ),
    ):
        acquisitions.append(
            AcquisitionRecord(
                acquisition_id=recording.recording_id,
                method="http_request",
                instant_type="retrieval",
                description=description,
                requested_from=(recording.source_url,),
                retrieved_at_start=recording.retrieved_at,
                recording_ids=(recording.recording_id,),
            )
        )
        evidence.append(
            EvidenceReference(evidence_id=recording.recording_id, description=description, recording=recording)
        )
        bindings.append(
            FactBinding(
                fact_group=recording.recording_id,
                facts=facts,
                source_id="fr_hubeau",
                acquisition_id=recording.recording_id,
            )
        )
    description = (
        "Filtered Hub’Eau site response. The public endpoint gives retrieval context, not an exact replay URL. "
        "Exact batch filters and requests remain in the privately retained original response and receipt."
    )
    for recording in site_recordings:
        if recording.source_url != "https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/sites":
            raise ValueError("Hub’Eau site response public context must omit private batch filters")
        acquisitions.append(
            AcquisitionRecord(
                acquisition_id=recording.recording_id,
                method="http_request",
                instant_type="retrieval",
                description=description,
                requested_from=(recording.source_url,),
                retrieved_at_start=recording.retrieved_at,
                recording_ids=(recording.recording_id,),
            )
        )
        evidence.append(
            EvidenceReference(evidence_id=recording.recording_id, description=description, recording=recording)
        )
        bindings.append(
            FactBinding(
                fact_group=recording.recording_id,
                facts=(SITE_METADATA_FACT_PREFIX + recording.recording_id,),
                source_id="fr_hubeau",
                acquisition_id=recording.recording_id,
            )
        )
    sources[source_index] = SourceRecord.model_validate(
        {
            **source.model_dump(mode="python"),
            "acquisitions": tuple(acquisitions),
            "evidence": tuple(evidence),
        }
    )
    return AcquisitionProvenance.model_validate(
        {
            **provenance.model_dump(mode="python"),
            "source_records": tuple(sources),
            "fact_bindings": (*provenance.fact_bindings, *bindings),
            "fact_universe": (*provenance.fact_universe, *(fact for binding in bindings for fact in binding.facts)),
        }
    )


def station_metadata_supporting_inputs(provenance: AcquisitionProvenance) -> dict[str, tuple[str, ...]]:
    """Bind each response's own receipt and the selected request-set identities."""
    paths: dict[str, tuple[str, ...]] = dict(CATALOGUE_SUPPORTING_INPUTS)
    for source in provenance.source_records:
        if source.source_id != "fr_hubeau":
            continue
        for item in source.evidence:
            recording = item.recording
            if recording.repository_path.startswith(SITE_METADATA_ROOT + "/"):
                paths[SITE_METADATA_FACT_PREFIX + recording.recording_id] = (
                    f"{SITE_METADATA_ROOT}/documents.json",
                    f"{SITE_METADATA_ROOT}/lineage.json",
                    str(PurePosixPath(recording.repository_path).with_name("receipt.json")),
                )
    return paths


# Existing acquisition facts materialised in the retained native table.
# This declares derived-input support, not preservation of original responses.
NATIVE_TABLE_ACQUISITION_IDS = ("hydrometry_catalogue_capture_2026_09_21", "temperature_catalogue_capture_2026_09_21")


# Authored catalogue, physical-fact and support declarations selected at build time.
# Non-source paths identify explicit authored inputs in the restricted handoff.
# Their code references resolve to the reviewed private declaration owner.
CATALOGUE_BUILD_DECLARATIONS = (
    ("maintenance/catalogue/fr_hubeau/station_metadata.json", None),
    ("src/rivretrieve/_internal/providers/fr_hubeau/origins.py", "build_acquisition_provenance"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/origins.py", "NATIVE_TABLE_ACQUISITION_IDS"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/origins.py", "CATALOGUE_SUPPORTING_INPUTS"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/origins.py", "STATION_METADATA_FIELDS"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/origins.py", "STATION_METADATA_NOTICE"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/origins.py", "with_station_metadata_sources"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/origins.py", "station_metadata_fields"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/origins.py", "station_metadata_supporting_inputs"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/station_metadata.py", "read_station_metadata_sources"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/station_metadata.py", "project_station_metadata"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/generate_catalogue.py", "build_catalogue"),
    ("src/rivretrieve/_internal/assembly.py", "assemble"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/config.py", "config"),
    ("src/rivretrieve/_internal/providers/fr_hubeau/config.py", "SERIES_MAPPINGS"),
    ("maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz", None),
    ("maintenance/catalogue/fr_hubeau/inventory/native_capture.json", None),
)


# Additional retained declarations used by these source facts; not original-body claims.
CATALOGUE_SUPPORTING_INPUTS = {
    HYDROMETRY_DEFINITION_FACT: (
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/hydrometry-api-docs/body",
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/hydrometry-api-docs/receipt.json",
    ),
    STATION_DATUM_FACT: (
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/hydrometry-api-docs/body",
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/hydrometry-api-docs/receipt.json",
    ),
    SITE_DEFINITION_FACT: (
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/hydrometry-api-docs/body",
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/hydrometry-api-docs/receipt.json",
    ),
    SITE_DATUM_FACT: (
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/hydrometry-api-docs/body",
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/hydrometry-api-docs/receipt.json",
    ),
    TEMPERATURE_DEFINITION_FACT: (
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/temperature-api-docs/body",
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/temperature-api-docs/receipt.json",
    ),
    METADATA_TERMS_FACT: (
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/hubeau-current-terms/body",
        "maintenance/catalogue/station_metadata/sources/fr_hubeau/hubeau-current-terms/receipt.json",
    ),
}
