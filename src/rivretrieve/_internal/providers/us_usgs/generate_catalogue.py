"""Build pure-WDFN USGS station discovery and packaged catalogue artifacts."""

from __future__ import annotations

import gzip
import hashlib
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    verified_provider_terms,
)
from rivretrieve._internal.catalogue_origins import Field, OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import (
    packaged_catalogue_artifact_from_components,
    validate_catalogue,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    PROVIDER_INFO_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
)
from rivretrieve._internal.catalogues.source_series import SourceDescriptions, decode_source_descriptions_parquet
from rivretrieve._internal.issues import FatalContractError

from .catalogue_series import modern_product, modern_source_descriptions, retain_source_descriptions
from .origins import (
    SELECTED_SOURCE_ROLES,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_NOTICE,
    default_provider_terms,
    selected_role_inputs,
    selected_station_metadata_fields,
)
from .plugin import PROVIDER_ID
from .station_metadata import project_modern_station_metadata

PROVIDER_NAME = "U.S. Geological Survey Water Data for the Nation (USGS WDFN)"


@dataclass(frozen=True)
class GeneratedUsUsgsCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    source_native: pl.DataFrame
    retained_series_ids: tuple[str, ...] = ()
    source_descriptions: SourceDescriptions | None = None


@dataclass(frozen=True)
class ProductDefinition:
    product_id: str
    observed_property: str
    frequency: str
    statistic: str
    period_type: str
    period_anchor: str
    canonical_unit: str
    param_code: str
    stat_code: str | None


PRODUCT_DEFINITIONS: tuple[ProductDefinition, ...] = (
    ProductDefinition(
        product_id="discharge_daily_mean",
        observed_property="discharge",
        frequency="P1D",
        statistic="mean",
        period_type="interval",
        period_anchor="unknown",
        canonical_unit="m3/s",
        param_code="00060",
        stat_code="00003",
    ),
    ProductDefinition(
        product_id="discharge_instantaneous",
        observed_property="discharge",
        frequency="unknown",
        statistic="instantaneous",
        period_type="instant",
        period_anchor="unknown",
        canonical_unit="m3/s",
        param_code="00060",
        stat_code=None,
    ),
    ProductDefinition(
        product_id="stage_daily_mean",
        observed_property="stage",
        frequency="P1D",
        statistic="mean",
        period_type="interval",
        period_anchor="unknown",
        canonical_unit="m",
        param_code="00065",
        stat_code="00003",
    ),
    ProductDefinition(
        product_id="stage_daily_max",
        observed_property="stage",
        frequency="P1D",
        statistic="max",
        period_type="interval",
        period_anchor="unknown",
        canonical_unit="m",
        param_code="00065",
        stat_code="00001",
    ),
    ProductDefinition(
        product_id="stage_daily_min",
        observed_property="stage",
        frequency="P1D",
        statistic="min",
        period_type="interval",
        period_anchor="unknown",
        canonical_unit="m",
        param_code="00065",
        stat_code="00002",
    ),
    ProductDefinition(
        product_id="stage_instantaneous",
        observed_property="stage",
        frequency="unknown",
        statistic="instantaneous",
        period_type="instant",
        period_anchor="unknown",
        canonical_unit="m",
        param_code="00065",
        stat_code=None,
    ),
)

_US_STATE_FIPS = frozenset(
    [
        "01",
        "02",
        "04",
        "05",
        "06",
        "08",
        "09",
        "10",
        "11",
        "12",
        "13",
        "15",
        "16",
        "17",
        "18",
        "19",
        "20",
        "21",
        "22",
        "23",
        "24",
        "25",
        "26",
        "27",
        "28",
        "29",
        "30",
        "31",
        "32",
        "33",
        "34",
        "35",
        "36",
        "37",
        "38",
        "39",
        "40",
        "41",
        "42",
        "44",
        "45",
        "46",
        "47",
        "48",
        "49",
        "50",
        "51",
        "53",
        "54",
        "55",
        "56",
    ]
)

_MODERN_STRING_METADATA_FIELDS: tuple[str, ...] = (
    "monitoring_location_name",
    "site_type_code",
    "site_type",
    "hydrologic_unit_code",
    "basin_code",
    "vertical_datum",
    "vertical_datum_name",
    "altitude_method_code",
    "altitude_method_name",
    "horizontal_positional_accuracy_code",
    "horizontal_position_method_code",
    "original_horizontal_datum",
    "country_code",
    "state_code",
    "state_name",
    "county_code",
    "county_name",
    "district_code",
    "time_zone_abbreviation",
    "uses_daylight_savings",
)

_MODERN_FLOAT_METADATA_FIELDS: tuple[str, ...] = (
    "drainage_area",
    "contributing_drainage_area",
    "altitude",
    "altitude_accuracy",
)

MODERN_STATION_SCHEMA = pl.Schema(
    {
        "agency_code": pl.String,
        "monitoring_location_number": pl.String,
        "station_id": pl.String,
        "monitoring_location_id": pl.String,
        "id": pl.String,
        **dict.fromkeys(_MODERN_STRING_METADATA_FIELDS, pl.String),
        **dict.fromkeys(_MODERN_FLOAT_METADATA_FIELDS, pl.Float64),
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "crs": pl.String,
        "retrieved_at": pl.Datetime(time_unit="us", time_zone="UTC"),
    }
)


def _required_native_string(value: object, column: str) -> str:
    if not isinstance(value, str) or not value or value.isspace():
        raise FatalContractError(f"USGS native row has blank required {column}")
    return value


def _optional_modern_string(value: object, column: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise FatalContractError(f"Modern monitoring-location {column} must be a string or null")
    return value


def _optional_modern_float(value: object, column: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise FatalContractError(f"Modern monitoring-location {column} must be a finite number or null")
    return float(value)


def read_modern_metadata(directory: Path) -> tuple[list[dict[str, object]], list[dict[str, Any]]]:
    """Verify exact publisher bytes and every link in both saved metadata chains."""
    from urllib.parse import parse_qs, urlsplit  # noqa: TID251

    features: list[dict[str, object]] = []
    receipts: list[dict[str, Any]] = []
    for parameter in ("00060", "00065"):
        completion = json.loads((directory / f"metadata-{parameter}-completion.json").read_text())
        required = {"status", "pages", "features"}
        optional = {"parameter_code", "reason", "active_filter", "sorting", "last_url"}
        if (
            not isinstance(completion, dict)
            or not required <= completion.keys()
            or completion.keys() - required - optional
            or completion["status"] != "complete"
            or type(completion["pages"]) is not int
            or completion["pages"] < 1
            or type(completion["features"]) is not int
            or completion["features"] < 0
            or ("active_filter" in completion and completion["active_filter"] is not None)
            or ("sorting" in completion and completion["sorting"] is not False)
            or ("parameter_code" in completion and completion["parameter_code"] != parameter)
            or ("reason" in completion and not isinstance(completion["reason"], str))
        ):
            raise FatalContractError("Modern metadata must include complete unsorted discontinued records")
        expected: str | None = (
            f"https://api.waterdata.usgs.gov/ogcapi/v1/collections/time-series-metadata/items"
            f"?f=json&parameter_code={parameter}&limit=10000"
        )
        count = 0
        seen: set[str] = set()
        for index in range(completion["pages"]):
            if expected is None or expected in seen:
                raise FatalContractError("Modern metadata pagination terminates early or repeats a request")
            parsed = urlsplit(expected)
            query = parse_qs(parsed.query, keep_blank_values=True)
            if (
                parsed.scheme != "https"
                or parsed.netloc != "api.waterdata.usgs.gov"
                or parsed.path != "/ogcapi/v1/collections/time-series-metadata/items"
                or parsed.fragment
                or query.get("f") != ["json"]
                or query.get("parameter_code") != [parameter]
                or query.get("limit") != ["10000"]
                or set(query) - {"f", "parameter_code", "limit", "cursor"}
                or ("cursor" in query and (len(query["cursor"]) != 1 or not query["cursor"][0]))
            ):
                raise FatalContractError("Modern metadata pagination changes requested scope")
            seen.add(expected)
            stem = f"metadata-{parameter}-{index:04d}"
            receipt = json.loads((directory / f"{stem}.receipt.json").read_text())
            raw = gzip.decompress((directory / f"{stem}.json.gz").read_bytes())
            if receipt["status"] != 200 or receipt["url"] != expected or receipt["final_url"] != expected:
                raise FatalContractError("Modern metadata receipt breaks the publisher pagination chain")
            if len(raw) != receipt["bytes"] or hashlib.sha256(raw).hexdigest() != receipt["sha256"]:
                raise FatalContractError("Modern metadata bytes do not match their receipt")
            page = json.loads(raw)
            if page["type"] != "FeatureCollection" or page["numberReturned"] != len(page["features"]):
                raise FatalContractError("Malformed modern metadata feature collection")
            links = [link["href"] for link in page["links"] if link["rel"] == "next"]
            if len(links) > 1:
                raise FatalContractError("Ambiguous modern metadata pagination")
            expected = links[0] if links else None
            for feature in page["features"]:
                properties = feature["properties"]
                if feature["id"] != properties["id"] or properties["parameter_code"] != parameter:
                    raise FatalContractError("Modern metadata contradicts requested identity or parameter")
                features.append(properties)
            count += len(page["features"])
            receipts.append(receipt)
        if (
            expected is not None
            or count != completion["features"]
            or ("last_url" in completion and receipts[-1]["url"] != completion["last_url"])
        ):
            raise FatalContractError("Modern metadata chain is incomplete")
    return features, receipts


def read_monitoring_locations(manifest_path: Path) -> tuple[list[dict[str, object]], list[dict[str, Any]]]:
    """Verify explicitly selected modern location response bodies and receipts."""
    from urllib.parse import parse_qs, urlsplit  # noqa: TID251

    requests = json.loads(manifest_path.read_text())
    if not isinstance(requests, list):
        raise FatalContractError("Monitoring-location selection must be an array")
    features: list[dict[str, object]] = []
    receipts: list[dict[str, Any]] = []
    seen: set[str] = set()
    expected_url: str | None = None
    batch_ids: set[str] = set()
    batch_seen: set[str] = set()
    batch_pages = 0
    for request in requests:
        paths = []
        for key in ("body", "receipt"):
            relative = Path(request[key])
            if relative.is_absolute() or ".." in relative.parts:
                raise FatalContractError("Monitoring-location inputs require safe relative paths")
            paths.append(manifest_path.parent / relative)
        body_path, receipt_path = paths
        receipt = json.loads(receipt_path.read_text())
        url = receipt["url"]
        parsed = urlsplit(url)
        base = "/ogcapi/v1/collections/monitoring-locations/items"
        query = parse_qs(parsed.query)
        identities = query.get("id", [parsed.path.removeprefix(base + "/")])[0].split(",")
        if (
            not isinstance(identities, list)
            or not identities
            or any(not isinstance(item, str) or not item for item in identities)
            or len(set(identities)) != len(identities)
        ):
            raise FatalContractError("Monitoring-location request identities must be distinct")
        if (
            parsed.scheme != "https"
            or parsed.netloc != "api.waterdata.usgs.gov"
            or not (parsed.path == base or parsed.path.startswith(base + "/"))
        ):
            raise FatalContractError("Monitoring-location request has an unsupported source URL")
        if query.get("f") != ["json"]:
            raise FatalContractError("Monitoring-location request URL contradicts selected identities")
        try:
            offset = int(query.get("offset", ["0"])[0])
        except ValueError as exc:
            raise FatalContractError("Monitoring-location offset is invalid") from exc
        if expected_url is None:
            if offset != 0:
                raise FatalContractError("Monitoring-location chain must start at offset zero")
            batch_ids = set(identities)
            batch_seen = set()
            batch_pages = 0
        elif url != expected_url:
            raise FatalContractError("Monitoring-location receipt breaks the publisher chain")
        batch_pages += 1
        if batch_pages > len(batch_ids) + 1:
            raise FatalContractError("Monitoring-location pagination exceeds selected identities plus terminal page")
        raw = gzip.decompress(body_path.read_bytes())
        if (
            receipt.get("status") != 200
            or receipt.get("url") != url
            or receipt.get("final_url") != url
            or receipt.get("bytes") != len(raw)
            or receipt.get("sha256") != hashlib.sha256(raw).hexdigest()
        ):
            raise FatalContractError("Monitoring-location bytes or request do not match their receipt")
        page: dict[str, Any] = json.loads(raw)
        if page.get("type") == "Feature":
            page = {"type": "FeatureCollection", "features": [page], "numberReturned": 1, "links": []}
        if (
            page.get("type") != "FeatureCollection"
            or not isinstance(page.get("features"), list)
            or page.get("numberReturned") != len(page["features"])
        ):
            raise FatalContractError("Monitoring-location batch is malformed or incomplete")
        returned = [_required_native_string(item.get("id"), "monitoring-location id") for item in page["features"]]
        if len(returned) != len(set(returned)) or not set(returned) <= batch_ids or seen.intersection(returned):
            raise FatalContractError("Monitoring-location response identities do not resolve exactly")
        seen.update(returned)
        batch_seen.update(returned)
        links = [link["href"] for link in page.get("links", []) if link.get("rel") == "next"]
        if len(links) > 1:
            raise FatalContractError("Monitoring-location pagination is ambiguous")
        expected_url = links[0] if links else None
        if expected_url is not None:
            following = urlsplit(expected_url)
            next_query = parse_qs(following.query)
            try:
                next_offset = int(next_query.get("offset", ["0"])[0])
            except ValueError as exc:
                raise FatalContractError("Monitoring-location next offset is invalid") from exc
            if (
                following.scheme != parsed.scheme
                or following.netloc != parsed.netloc
                or following.path != parsed.path
                or following.fragment
                or {key: value for key, value in next_query.items() if key != "offset"}
                != {key: value for key, value in query.items() if key != "offset"}
                or next_offset <= offset
            ):
                raise FatalContractError("Monitoring-location next link changes identity or fails to advance")
        elif batch_seen != batch_ids:
            raise FatalContractError("Monitoring-location terminal batch identities do not resolve exactly")
        features.extend(page["features"])
        receipts.append(receipt)
    if expected_url is not None:
        raise FatalContractError("Monitoring-location publisher chain is incomplete")
    if not receipts:
        raise FatalContractError("Monitoring-location selection is empty")
    return features, receipts


def build_modern_stations(
    features: Iterable[dict[str, object]],
    series_locations: set[str],
    *,
    baseline_locations: Mapping[str, str],
    retrieved_at: RetrievedAt,
    retained_locations: tuple[str, ...] = (),
) -> tuple[NativeTable, StationCatalog]:
    """Select USGS-operated modern locations with supported series in the declared geography."""
    rows: list[dict[str, object]] = []
    seen: set[str] = set()
    selected = series_locations | set(retained_locations) | set(baseline_locations.values())
    for feature in features:
        location = feature.get("id")
        properties = cast("dict[str, Any]", feature.get("properties"))
        if feature.get("type") != "Feature" or not isinstance(location, str) or not isinstance(properties, dict):
            raise FatalContractError("Malformed modern monitoring-location feature")
        if location not in selected:
            continue
        agency = _required_native_string(properties.get("agency_code"), "agency_code")
        number = _required_native_string(properties.get("monitoring_location_number"), "monitoring_location_number")
        if location != f"{agency}-{number}" or properties.get("id", location) != location or location in seen:
            raise FatalContractError("Modern monitoring-location identity is inconsistent or duplicated")
        seen.add(location)
        if agency != "USGS":
            continue
        if location not in retained_locations:
            country = properties.get("country_code")
            if not isinstance(country, str) or not country:
                raise FatalContractError("Modern monitoring-location lacks source country_code")
            if country != "US":
                continue
            state = properties.get("state_code")
            if state in {"60", "66", "69", "72", "74", "78"}:
                continue
            if not isinstance(state, str) or state not in _US_STATE_FIPS:
                raise FatalContractError("Modern monitoring-location has unresolved source state_code")
        metadata_values: dict[str, object] = {
            column: _optional_modern_string(properties.get(column), column) for column in _MODERN_STRING_METADATA_FIELDS
        }
        metadata_values.update(
            {column: _optional_modern_float(properties.get(column), column) for column in _MODERN_FLOAT_METADATA_FIELDS}
        )
        latitude = longitude = None
        if "geometry" not in feature:
            raise FatalContractError("Modern monitoring-location has no geometry field")
        geometry = cast("dict[str, Any] | None", feature["geometry"])
        if geometry is not None:
            if not isinstance(geometry, dict) or geometry.get("type") != "Point":
                raise FatalContractError("Modern monitoring-location geometry must be Point or null")
            coordinates = geometry.get("coordinates")
            if (
                not isinstance(coordinates, list)
                or len(coordinates) < 2
                or any(
                    isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                    for v in coordinates[:2]
                )
            ):
                raise FatalContractError("Modern monitoring-location has invalid coordinates")
            longitude, latitude = coordinates[:2]
            if not -180 <= longitude <= 180 or not -90 <= latitude <= 90:
                raise FatalContractError("Modern monitoring-location coordinates are outside WGS84 bounds")
        rows.append(
            {
                "agency_code": agency,
                "monitoring_location_number": number,
                "monitoring_location_id": location,
                "id": location,
                **metadata_values,
                "latitude": latitude,
                "longitude": longitude,
                "crs": "unknown" if geometry is None else "EPSG:4326",
                "retrieved_at": retrieved_at.value,
            }
        )
    if selected - seen:
        raise FatalContractError("Modern monitoring-location features are missing selected series identities")
    counts: dict[str, int] = {}
    for row in rows:
        number = str(row["monitoring_location_number"])
        counts[number] = counts.get(number, 0) + 1
    baseline_by_location = {location: station for station, location in baseline_locations.items()}
    if len(baseline_by_location) != len(baseline_locations) or any(
        not isinstance(station, str)
        or not isinstance(location, str)
        or station not in (location, location.partition("-")[2])
        for station, location in baseline_locations.items()
    ):
        raise FatalContractError("Invalid baseline monitoring-location mapping")
    for row in rows:
        location, number = str(row["monitoring_location_id"]), str(row["monitoring_location_number"])
        row["station_id"] = baseline_by_location.get(
            location, number if counts[number] == 1 and number not in baseline_locations else location
        )
    if len({row["station_id"] for row in rows}) != len(rows):
        raise FatalContractError("Canonical station identities collide")
    native = NativeTable(pl.DataFrame(rows, schema=MODERN_STATION_SCHEMA).sort("station_id"))
    stations = native.data.select(
        pl.lit(str(PROVIDER_ID)).alias("provider_id"),
        "station_id",
        "latitude",
        "longitude",
        "crs",
    )
    return native, stations


def build_products() -> ProductCatalog:
    rows = [
        product_row(
            PROVIDER_ID,
            defn.product_id,
            f"{defn.param_code}:{defn.stat_code}" if defn.stat_code else defn.param_code,
            observed_property=defn.observed_property,
            unit=defn.canonical_unit,
            frequency=defn.frequency,
            statistic=defn.statistic,
            period_type=defn.period_type,
            period_anchor=defn.period_anchor,
        )
        for defn in PRODUCT_DEFINITIONS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_provider_info(
    catalogue_date: date,
    *,
    terms: Mapping[str, str] | None = None,
) -> dict[str, object]:
    resolved_terms = default_provider_terms() if terms is None else terms
    return {
        "provider_id": PROVIDER_ID,
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": (
            "true: requests per station-product pair; "
            "modern daily and continuous endpoints selected by product; "
            "partial failures reported as recoverable issues"
        ),
        "catalogue_version": catalogue_date.isoformat(),
        "license": resolved_terms.get("license"),
        "citation": resolved_terms.get("citation"),
    }


def validate_generated_catalogue(
    provider_info: dict[str, object],
    products: ProductCatalog,
    stations: StationCatalog,
    station_products: StationProductCatalog,
    *,
    acquisition_provenance: AcquisitionProvenance | None = None,
) -> None:
    if acquisition_provenance is not None:
        packaged_catalogue_artifact_from_components(
            provider_info,
            products,
            stations,
            station_products,
            acquisition_provenance=acquisition_provenance,
            on_issue="raise",
        )
        return
    validate_catalogue(
        pl.DataFrame([provider_info], schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema),
        PROVIDER_INFO_CATALOG_SCHEMA,
        on_issue="raise",
    )
    validate_catalogue(products, PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(stations, STATION_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(station_products, STATION_PRODUCT_CATALOG_SCHEMA, on_issue="raise")


def build_modern_catalogue(
    features: Sequence[dict[str, object]],
    location_features: Iterable[dict[str, object]],
    *,
    baseline_locations: Mapping[str, str],
    retrieved_at: RetrievedAt,
    historical_features: Sequence[dict[str, object]] = (),
    retained_series_ids: tuple[str, ...] = (),
    retained_locations: tuple[str, ...] = (),
    origins: OriginDeclarations | None = None,
    acquisition_provenance: AcquisitionProvenance | None = None,
) -> GeneratedUsUsgsCatalogue:
    """Build stations and all supported published series from modern source records."""
    selected_historical = [item for item in historical_features if item.get("id") in retained_series_ids]
    selected: set[str] = set()
    for item in [*features, *selected_historical]:
        if modern_product(item) is not None:
            location = item.get("monitoring_location_id")
            if not isinstance(location, str) or not location:
                raise FatalContractError("Modern source series has no monitoring-location identity")
            selected.add(location)
    native, stations = build_modern_stations(
        location_features,
        selected,
        baseline_locations=baseline_locations,
        retrieved_at=retrieved_at,
        retained_locations=retained_locations,
    )
    enforce_catalogue_origins(PROVIDER_ID, STATION_CATALOGUE_ORIGINS if origins is None else origins, native, stations)
    locations = dict(native.data.select("station_id", "monitoring_location_id").iter_rows())
    descriptions = modern_source_descriptions(features, locations)
    if retained_series_ids:
        descriptions = retain_source_descriptions(
            descriptions,
            modern_source_descriptions(selected_historical, locations),
            retained_series_ids,
            locations,
        )
    available = {(item.station_id, item.product_id) for item in descriptions.descriptions}
    vintage = retrieved_at.value.date()
    rows = []
    for station in stations["station_id"]:
        for definition in PRODUCT_DEFINITIONS:
            present = (station, definition.product_id) in available
            rows.append(
                {
                    "provider_id": PROVIDER_ID,
                    "station_id": station,
                    "product_id": definition.product_id,
                    "availability": "available" if present else "unavailable",
                    "availability_reason": (
                        "Modern metadata UTC range bounds are not physical observation support"
                        if present
                        else "No matching series in the complete modern metadata snapshot"
                    ),
                    "published_record_start_date": None,
                    "published_record_end_date": None,
                    "last_catalogue_check": vintage,
                }
            )
    station_products = pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema).sort(
        "station_id", "product_id"
    )
    products = build_products()
    provider_info = build_provider_info(vintage)
    validate_generated_catalogue(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=acquisition_provenance,
    )
    return GeneratedUsUsgsCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        source_native=native.data,
        retained_series_ids=retained_series_ids,
        source_descriptions=descriptions,
    )


def write_catalogue(
    catalogue: GeneratedUsUsgsCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs | None = None,
    native_table: NativeTable | None = None,
    acquisition_provenance: AcquisitionProvenance | None = None,
) -> None:
    """Write a pure-WDFN USGS catalogue from explicit adopted inputs, native table and provenance."""
    if catalogue.source_descriptions is None:
        raise FatalContractError("Modern USGS publication requires complete modern metadata")
    if build_inputs is None or native_table is None:
        raise FatalContractError("Catalogue publication requires explicit build_inputs and native_table")
    if acquisition_provenance is None:
        raise FatalContractError("Catalogue publication requires explicit acquisition_provenance")
    if catalogue.retained_series_ids:
        selected_role_inputs(acquisition_provenance, "retained_historical_metadata")

    prov_terms = verified_provider_terms(
        acquisition_provenance.source_records,
        acquisition_provenance.fact_bindings,
        acquisition_provenance.withheld_facts,
    )
    provider_info_doc = {
        **catalogue.provider_info,
        "license": prov_terms.get("license"),
        "citation": prov_terms.get("citation"),
    }
    locations = dict(catalogue.source_native.select("station_id", "monitoring_location_id").iter_rows())
    descriptions = catalogue.source_descriptions
    provenance = acquisition_provenance

    station_origin = STATION_CATALOGUE_ORIGINS["station_id"]
    if not isinstance(station_origin, Field):
        raise FatalContractError("USGS metadata requires a native station identity field")
    metadata_fields = selected_station_metadata_fields(provenance)
    station_metadata, metadata_field_catalog = project_modern_station_metadata(
        native_table, catalogue.stations, metadata_fields
    )

    def _verify_source_descriptions(metadata: Mapping[str, bytes]) -> None:
        if (
            decode_source_descriptions_parquet(
                metadata["physical_facts.parquet"],
                metadata["source_series.parquet"],
                provider_id=descriptions.provider_id,
            )
            != descriptions
        ):
            raise FatalContractError("Source-description encoding changed source definitions")

    publish_catalogue_dir(
        Path(out_dir),
        provider_info=provider_info_doc,
        products=catalogue.products,
        stations=catalogue.stations,
        station_products=catalogue.station_products,
        provenance=provenance,
        origins=(STATION_CATALOGUE_ORIGINS,),
        source_descriptions=descriptions,
        catalogue_claims=None,
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=metadata_fields,
        station_metadata=station_metadata,
        metadata_field_catalog=metadata_field_catalog,
        metadata_implementation=(
            f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py",
            "project_modern_station_metadata",
        ),
        station_metadata_notice=STATION_METADATA_NOTICE,
        transformation_implementations={
            f"selected_{role}": (
                f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py",
                "build_modern_acquisition_provenance",
            )
            for role in SELECTED_SOURCE_ROLES
        },
        extra_files={
            "monitoring_locations.json": (json.dumps(locations, sort_keys=True, separators=(",", ":")) + "\n").encode()
        },
        verify_metadata=_verify_source_descriptions,
    )


def main(argv: Sequence[str] | None = None) -> int:
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(CATALOGUE_PLUGIN, argv)


if __name__ == "__main__":
    raise SystemExit(main())
