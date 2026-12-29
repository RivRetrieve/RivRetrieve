"""Build the station-own HydroPortail catalogue from its public entity search."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Literal, cast
from urllib.parse import parse_qsl, urlencode, urlsplit  # noqa: TID251 -- catalogue build URL composition, no transport

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    EvidenceReference,
    MaterialIdentity,
    NativeTableIdentity,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, frames_equivalent, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
)
from rivretrieve._internal.issues import FatalContractError

from .plugin import PROVIDER_ID

PRODUCTS = ("discharge_instantaneous", "stage_instantaneous")
Product = Literal["discharge_instantaneous", "stage_instantaneous"]
HistoricalStatus = Literal[
    "available",
    "empty_in_both_history_windows",
    "history_check_failed",
    "recent_window_empty_history_unchecked",
]
HistoricalBasis = Literal[
    "publisher_count",
    "historical_positive_witness",
    "two_exact_windows_empty",
    "preserved_history_failure",
    "replacement_window_failure_prior_empty_claim_unverified",
]
_PRODUCT_METRICS = {
    "discharge_instantaneous": "Q",
    "stage_instantaneous": "H",
}
_SKIPPED_PRESPLIT_PRODUCTS = frozenset(
    {
        "discharge_daily_mean",
        "discharge_daily_max",
        "stage_daily_max",
        "water_temperature_reported",
    }
)
_SKIPPED_PRESPLIT_STATUSES = frozenset({"available", "empty_no_data_published"})


@dataclass(frozen=True)
class AvailabilityAcquisition:
    http_status: int
    material: MaterialIdentity
    media_type: str
    method: Literal["http_request"]
    receipt_id: str | None
    reference: str
    requested_from: tuple[str]
    retrieved_at_start: datetime
    role: Literal["publisher_count", "historical_check"]

    def __post_init__(self) -> None:
        if self.retrieved_at_start.utcoffset() is None:
            raise ValueError("availability acquisition requires a zoned retrieval instant")
        if type(self.material.byte_count) is not int or self.material.byte_count <= 0:
            raise ValueError("availability material requires a positive byte count")
        for location in (self.reference, self.material.filename):
            for part in location.split("!"):
                path = PurePosixPath(part)
                if path.is_absolute() or ".." in path.parts or not part:
                    raise ValueError("availability material reference must be relative")
        if "!" in self.reference:
            archive, member = self.reference.split("!", 1)
            if not archive.endswith(".tar.xz") or member != f"bodies/{self.receipt_id}.body":
                raise ValueError("availability receipt member mismatch")
            expected = self.reference
        else:
            if not self.reference.endswith(".receipt.json"):
                raise ValueError("availability sidecar reference required")
            expected = self.reference.removesuffix(".receipt.json") + ".body"
        if self.material.filename != expected:
            raise ValueError("availability material does not match receipt reference")
        if not self.media_type.strip() or (self.receipt_id is not None and not self.receipt_id.strip()):
            raise ValueError("availability acquisition identity is blank")


@dataclass(frozen=True)
class HistoricalPairAvailability:
    acquisitions: tuple[AvailabilityAcquisition, ...]
    availability: Literal["available", "unknown"]
    basis: HistoricalBasis
    code_station: str
    product_id: Product
    published_count_or_new_witness_points: int
    status: HistoricalStatus

    def __post_init__(self) -> None:
        if not self.code_station or not self.acquisitions:
            raise ValueError("availability requires station and acquisitions")
        count = self.published_count_or_new_witness_points
        if count < 0 or self.availability != ("available" if self.status == "available" else "unknown"):
            raise ValueError("availability conclusion mismatch")
        metric = _PRODUCT_METRICS[self.product_id]
        windows = []
        for index, acquisition in enumerate(self.acquisitions):
            expected_role = "publisher_count" if index == 0 else "historical_check"
            if acquisition.role != expected_role:
                raise ValueError("availability acquisition order/role mismatch")
            parsed = urlsplit(acquisition.requested_from[0])
            entries = parse_qsl(parsed.query, keep_blank_values=True)
            query = dict(entries)
            if parsed.scheme != "https" or parsed.fragment or len(entries) != len(query):
                raise ValueError("invalid availability request URL")
            if index == 0:
                expected_query = {
                    "code_entite": self.code_station,
                    "size": "1",
                    "fields": "code_station",
                    "grandeur_hydro": metric,
                }
                if (
                    parsed.netloc != "hubeau.eaufrance.fr"
                    or parsed.path != "/api/v2/hydrometrie/observations_tr"
                    or query != expected_query
                ):
                    raise ValueError("publisher count station/product request mismatch")
                if acquisition.http_status not in (200, 206):
                    raise ValueError("publisher count acquisition must succeed")
            else:
                if (
                    parsed.netloc != "hydro.eaufrance.fr"
                    or parsed.path != f"/stationhydro/ajax/{self.code_station}/series"
                ):
                    raise ValueError("historical station route mismatch")
                if (
                    query.get("hydro_series[simpleAndInterpolatedAndHourlyVariable]") != metric
                    or query.get("hydro_series[statusData]") != "raw"
                    or query.get("hydro_series[variableType]") != "simple_and_interpolated_and_hourly_variable"
                ):
                    raise ValueError("historical source product mismatch")
                expected_keys = {
                    "hydro_series[startAt]",
                    "hydro_series[endAt]",
                    "hydro_series[variableType]",
                    "hydro_series[simpleAndInterpolatedAndHourlyVariable]",
                    "hydro_series[statusData]",
                }
                if set(query) != expected_keys:
                    raise ValueError("unexpected historical request parameters")
                window = (query["hydro_series[startAt]"], query["hydro_series[endAt]"])
                if datetime.strptime(window[0], "%d/%m/%Y") > datetime.strptime(window[1], "%d/%m/%Y"):
                    raise ValueError("historical request bounds reversed")
                windows.append(window)
                if acquisition.http_status != 200 and not 400 <= acquisition.http_status <= 599:
                    raise ValueError("historical acquisition status invalid")
        history = self.acquisitions[1:]
        if not history:
            status = "available" if count else "recent_window_empty_history_unchecked"
            if self.status != status or self.basis != "publisher_count":
                raise ValueError("publisher count conclusion mismatch")
        elif self.basis == "historical_positive_witness":
            if (
                count <= 0
                or self.status != "available"
                or len(history) != 1
                or history[0].http_status != 200
                or windows[0][0] != windows[0][1]
            ):
                raise ValueError("historical positive witness mismatch")
        else:
            if (
                count != 0
                or len(history) < 2
                or set(windows) != {("01/06/2026", "08/06/2026"), ("01/06/2023", "08/06/2023")}
            ):
                raise ValueError("historical two-window conclusion mismatch")
            successes = sum(a.http_status == 200 for a in history)
            if successes == len(history) and len(history) != 2:
                raise ValueError("duplicate successful historical windows")
            status = "empty_in_both_history_windows" if successes == len(history) else "history_check_failed"
            basis = (
                "two_exact_windows_empty"
                if successes == len(history)
                else (
                    "preserved_history_failure"
                    if successes == 0
                    else "replacement_window_failure_prior_empty_claim_unverified"
                )
            )
            if self.status != status or self.basis != basis:
                raise ValueError("historical failed/empty distinction mismatch")


@dataclass(frozen=True)
class AvailabilitySummary:
    available: int
    by_status: Mapping[HistoricalStatus, int]
    pairs: int
    stations: int
    unknown: int


@dataclass(frozen=True)
class HistoricalAvailability:
    native_table: MaterialIdentity
    pairs: tuple[HistoricalPairAvailability, ...]
    research_head: str
    schema_version: Literal[1]
    scope: str
    summary: AvailabilitySummary

    def __post_init__(self) -> None:
        keys = {(r.code_station, r.product_id) for r in self.pairs}
        statuses = Counter(r.status for r in self.pairs)
        available = statuses["available"]
        if len(keys) != len(self.pairs):
            raise ValueError("duplicate station/product availability")
        if (
            self.summary.pairs != len(keys)
            or self.summary.stations != len({k[0] for k in keys})
            or self.summary.available != available
            or self.summary.unknown != len(keys) - available
            or self.summary.by_status != dict(statuses)
        ):
            raise ValueError("availability ledger accounting mismatch")
        if (
            not self.scope.strip()
            or len(self.research_head) != 40
            or any(c not in "0123456789abcdef" for c in self.research_head)
        ):
            raise ValueError("availability ledger scope/revision invalid")


def _object(value: object, required: tuple[str, ...], optional: tuple[str, ...] = ()) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError("availability document component must be an object")
    document = cast("dict[str, object]", value)
    if not set(required) <= set(document) or not set(document) <= set(required) | set(optional):
        raise ValueError("availability document component has unexpected or absent fields")
    return document


def _string(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("availability field must be a string")
    return value


def _integer(value: object) -> int:
    if type(value) is not int:
        raise ValueError("availability field must be a non-boolean integer")
    return value


def _array(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError("availability field must be an array")
    return cast("list[object]", value)


def _choice[T: str](value: object, choices: tuple[T, ...]) -> T:
    for choice in choices:
        if isinstance(value, str) and value == choice:
            return choice
    raise ValueError("availability field is outside the declared vocabulary")


def _material(value: object) -> MaterialIdentity:
    raw = _object(value, ("filename", "byte_count", "sha256"))
    return MaterialIdentity(
        filename=_string(raw["filename"]), byte_count=_integer(raw["byte_count"]), sha256=_string(raw["sha256"])
    )


def _acquisition(value: object) -> AvailabilityAcquisition:
    raw = _object(
        value,
        (
            "http_status",
            "material",
            "media_type",
            "method",
            "reference",
            "requested_from",
            "retrieved_at_start",
            "role",
        ),
        ("receipt_id",),
    )
    requests = _array(raw["requested_from"])
    if len(requests) != 1:
        raise ValueError("availability acquisition must name exactly one request")
    return AvailabilityAcquisition(
        http_status=_integer(raw["http_status"]),
        material=_material(raw["material"]),
        media_type=_string(raw["media_type"]),
        method=_choice(raw["method"], ("http_request",)),
        receipt_id=None if "receipt_id" not in raw or raw["receipt_id"] is None else _string(raw["receipt_id"]),
        reference=_string(raw["reference"]),
        requested_from=(_string(requests[0]),),
        retrieved_at_start=datetime.fromisoformat(_string(raw["retrieved_at_start"])),
        role=_choice(raw["role"], ("publisher_count", "historical_check")),
    )


def parse_historical_pair_availability(value: object) -> HistoricalPairAvailability:
    """Parse one HydroPortail instantaneous row from the pre-split reviewed ledger."""
    raw = _object(
        value,
        (
            "acquisitions",
            "availability",
            "basis",
            "code_station",
            "product_id",
            "published_count_or_new_witness_points",
            "status",
        ),
    )
    return HistoricalPairAvailability(
        acquisitions=tuple(_acquisition(item) for item in _array(raw["acquisitions"])),
        availability=_choice(raw["availability"], ("available", "unknown")),
        basis=_choice(
            raw["basis"],
            (
                "publisher_count",
                "historical_positive_witness",
                "two_exact_windows_empty",
                "preserved_history_failure",
                "replacement_window_failure_prior_empty_claim_unverified",
            ),
        ),
        code_station=_string(raw["code_station"]),
        product_id=_choice(raw["product_id"], PRODUCTS),
        published_count_or_new_witness_points=_integer(raw["published_count_or_new_witness_points"]),
        status=_choice(
            raw["status"],
            (
                "available",
                "empty_in_both_history_windows",
                "history_check_failed",
                "recent_window_empty_history_unchecked",
            ),
        ),
    )


def decode_availability(document: str | bytes) -> HistoricalAvailability:
    """Decode HydroPortail instantaneous rows from the pre-split reviewed ledger."""
    raw = _object(
        json.loads(document), ("native_table", "pairs", "research_head", "schema_version", "scope", "summary")
    )
    summary = _object(raw["summary"], ("available", "by_status", "pairs", "stations", "unknown"))
    by_status = summary["by_status"]
    if not isinstance(by_status, dict):
        raise ValueError("availability status accounting must be an object")
    if _integer(raw["schema_version"]) != 1:
        raise ValueError("unsupported availability ledger revision")
    raw_by_status = {_string(key): _integer(count) for key, count in cast("dict[str, object]", by_status).items()}
    seen_keys: set[tuple[str, str]] = set()
    all_stations: set[str] = set()
    all_statuses: Counter[str] = Counter()
    hydro_pairs: list[HistoricalPairAvailability] = []
    for item in _array(raw["pairs"]):
        row = _object(
            item,
            (
                "acquisitions",
                "availability",
                "basis",
                "code_station",
                "product_id",
                "published_count_or_new_witness_points",
                "status",
            ),
        )
        station = _string(row["code_station"])
        product = _string(row["product_id"])
        key = (station, product)
        if not station or key in seen_keys:
            raise ValueError("duplicate station/product availability")
        seen_keys.add(key)
        all_stations.add(station)
        if product in PRODUCTS:
            parsed_pair = parse_historical_pair_availability(row)
            hydro_pairs.append(parsed_pair)
            all_statuses[parsed_pair.status] += 1
        elif product in _SKIPPED_PRESPLIT_PRODUCTS:
            skipped_status = _string(row["status"])
            skipped_availability = _choice(row["availability"], ("available", "unknown"))
            if skipped_status not in _SKIPPED_PRESPLIT_STATUSES or (skipped_availability == "available") != (
                skipped_status == "available"
            ):
                raise ValueError("skipped pre-split pair has invalid status conclusion")
            all_statuses[skipped_status] += 1
        else:
            raise ValueError("availability field is outside the declared vocabulary")
    total_available = all_statuses["available"]
    if (
        _integer(summary["pairs"]) != len(seen_keys)
        or _integer(summary["stations"]) != len(all_stations)
        or _integer(summary["available"]) != total_available
        or _integer(summary["unknown"]) != len(seen_keys) - total_available
        or raw_by_status != dict(all_statuses)
    ):
        raise ValueError("availability ledger accounting mismatch")
    hydro_statuses = Counter(pair.status for pair in hydro_pairs)
    hydro_available = hydro_statuses["available"]
    return HistoricalAvailability(
        native_table=_material(raw["native_table"]),
        pairs=tuple(hydro_pairs),
        research_head=_string(raw["research_head"]),
        schema_version=1,
        scope=_string(raw["scope"]),
        summary=AvailabilitySummary(
            available=hydro_available,
            by_status=MappingProxyType(dict(hydro_statuses)),
            pairs=len(hydro_pairs),
            stations=len({pair.code_station for pair in hydro_pairs}),
            unknown=len(hydro_pairs) - hydro_available,
        ),
    )


@dataclass(frozen=True)
class StationProductAvailability:
    station_id: str
    product_id: str
    status: Literal["history_unchecked", "available", "empty_in_both_history_windows", "history_check_failed"]
    acquisitions: tuple[AvailabilityAcquisition, ...] = ()
    witness_points: int | None = None

    def __post_init__(self) -> None:
        if not self.station_id or self.product_id not in PRODUCTS:
            raise ValueError("invalid HydroPortail station/product")
        if any(a.role != "historical_check" for a in self.acquisitions):
            raise ValueError("HydroPortail availability cannot use Hub’Eau counts")
        if self.status == "history_unchecked":
            if self.acquisitions or self.witness_points is not None:
                raise ValueError("unchecked history cannot carry observation conclusions")
        elif not self.acquisitions:
            raise ValueError("checked history requires acquisitions")
        if self.status == "available" and (self.witness_points is None or self.witness_points <= 0):
            raise ValueError("availability requires positive native witness")

    @property
    def reason(self) -> str:
        return {
            "history_unchecked": "HydroPortail public station membership; raw Q/H observation history unchecked.",
            "available": "HydroPortail raw station series has a dated positive historical witness; no continuity assertion.",
            "empty_in_both_history_windows": "HydroPortail raw station series was empty in the two recorded request windows; other history unknown.",
            "history_check_failed": "HydroPortail raw station history request failed; retained successful empty scopes do not establish absence.",
        }[self.status]


def project_availability(
    station_ids: tuple[str, ...], historical: HistoricalAvailability
) -> tuple[StationProductAvailability, ...]:
    prior = {(p.code_station, p.product_id): p for p in historical.pairs if p.product_id in PRODUCTS}
    result = []
    for station in station_ids:
        for product in PRODUCTS:
            old = prior.get((station, product))
            history = tuple(a for a in old.acquisitions if a.role == "historical_check") if old else ()
            if not history:
                result.append(StationProductAvailability(station, product, "history_unchecked"))
            elif old is not None and old.basis == "historical_positive_witness":
                result.append(
                    StationProductAvailability(
                        station, product, "available", history, old.published_count_or_new_witness_points
                    )
                )
            else:
                status = (
                    "history_check_failed"
                    if any(a.http_status != 200 for a in history)
                    else "empty_in_both_history_windows"
                )
                result.append(StationProductAvailability(station, product, status, history))
    return tuple(result)


def decode_inventory(body: bytes, retrieved_at: RetrievedAt) -> NativeTable:
    """Preserve full codes, published parent relationship and station coordinates."""
    sites = json.loads(body)
    if not isinstance(sites, list) or not sites:
        raise ValueError("HydroPortail search must contain a nonempty site array")
    rows = []
    sites_seen: set[str] = set()
    stations_seen: set[str] = set()
    for site in sites:
        if not isinstance(site, dict) or site.get("entityType") != "site":
            raise ValueError("invalid native site")
        site_id = site.get("bookmarkCode")
        if not isinstance(site_id, str) or not site_id.strip() or site_id in sites_seen:
            raise ValueError("missing or duplicate native site code")
        sites_seen.add(site_id)
        stations = site.get("stations")
        if not isinstance(stations, list):
            raise ValueError("native site stations must be an array")
        for station in stations:
            if not isinstance(station, dict) or station.get("entityType") != "station":
                raise ValueError("invalid native station")
            station_id = station.get("bookmarkCode")
            if not isinstance(station_id, str) or not station_id.strip() or station_id in stations_seen:
                raise ValueError("missing or duplicate native station code")
            stations_seen.add(station_id)
            if (
                not isinstance(station.get("label"), str)
                or station.get("entityStatus") not in {"active", "closed", "inactive"}
                or type(station.get("isEntityAccessLimited")) is not bool
            ):
                raise ValueError("invalid native station metadata")
            coordinates = station.get("coordinates")
            if not isinstance(coordinates, dict) or not {"x", "y"} <= coordinates.keys():
                raise ValueError("native station coordinates must be an object")
            x, y = coordinates.get("x"), coordinates.get("y")
            for value, bound in ((x, 180), (y, 90)):
                if value is not None and (
                    type(value) not in (int, float) or not math.isfinite(value) or abs(value) > bound
                ):
                    raise ValueError("invalid native geographic coordinate")
            rows.append(
                {
                    "bookmarkCode": station_id,
                    "site_code": site_id,
                    "label": station.get("label"),
                    "entityStatus": station.get("entityStatus"),
                    "x": x,
                    "y": y,
                    "station_json": json.dumps(station, ensure_ascii=False, separators=(",", ":")),
                    "site_json": json.dumps(
                        {k: v for k, v in site.items() if k != "stations"}, ensure_ascii=False, separators=(",", ":")
                    ),
                }
            )
    if not rows:
        raise ValueError("native inventory has no stations")
    return stamp_native_table(
        pl.DataFrame(rows).with_columns(pl.col("x", "y").cast(pl.Float64)).sort("bookmarkCode"), retrieved_at
    )


def read_inventory(body_path: Path, receipt_path: Path) -> tuple[NativeTable, dict]:
    body = body_path.read_bytes()
    receipt = json.loads(receipt_path.read_bytes())
    if (
        receipt["status"] != 200
        or receipt["bytes"] != len(body)
        or receipt["sha256"] != hashlib.sha256(body).hexdigest()
    ):
        raise ValueError("native inventory acquisition identity mismatch")
    return decode_inventory(body, RetrievedAt(datetime.fromisoformat(receipt["retrieved_at"]))), receipt


@dataclass(frozen=True)
class GeneratedHydroportailCatalogue:
    provider_info: dict[str, object]
    products: pl.DataFrame
    stations: pl.DataFrame
    station_products: pl.DataFrame
    acquisition_provenance: AcquisitionProvenance
    public_artifact: PackagedCatalogArtifact
    origins: OriginDeclarations


def build_products() -> pl.DataFrame:
    from .config import SERIES_MAPPINGS

    return pl.DataFrame(
        [
            product_row(PROVIDER_ID, p, "Q" if p.startswith("discharge") else "H", SERIES_MAPPINGS[p].physical_facts())
            for p in PRODUCTS
        ],
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    )


def build_stations(native: NativeTable) -> pl.DataFrame:
    return native.data.select(
        pl.lit(PROVIDER_ID).alias("provider_id"),
        pl.col("bookmarkCode").alias("station_id"),
        pl.col("y").alias("latitude"),
        pl.col("x").alias("longitude"),
        pl.lit("EPSG:4326").alias("crs"),
    ).cast(STATION_CATALOG_SCHEMA.polars_schema)


def build_catalogue(
    native: NativeTable,
    origins: OriginDeclarations,
    historical: HistoricalAvailability,
    receipt: dict,
    documents: tuple[EvidenceReference, ...],
    native_identity: NativeTableIdentity,
    *,
    native_bytes: bytes,
) -> GeneratedHydroportailCatalogue:
    from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components

    from .origins import build_acquisition_provenance

    pairs = project_availability(tuple(native.data["bookmarkCode"].to_list()), historical)
    stations = build_stations(native)
    enforce_catalogue_origins(PROVIDER_ID, origins, native, stations)
    if (
        hashlib.sha256(native_bytes).hexdigest() != native_identity.sha256
        or len(native_bytes) != native_identity.byte_size
        or not frames_equivalent(pl.read_parquet(BytesIO(native_bytes)), native.data)
    ):
        raise ValueError("native table differs from committed acquisition identity")

    products = build_products()
    acquired = datetime.fromisoformat(receipt["retrieved_at"])
    station_products = pl.DataFrame(
        [
            {
                "provider_id": PROVIDER_ID,
                "station_id": p.station_id,
                "product_id": p.product_id,
                "availability": "available" if p.status == "available" else "unknown",
                "availability_reason": p.reason,
                "published_record_start_date": None,
                "published_record_end_date": None,
                "last_catalogue_check": max((a.retrieved_at_start for a in p.acquisitions), default=acquired).date(),
            }
            for p in pairs
        ],
        schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema,
    )
    provider: dict[str, object] = {
        "provider_id": PROVIDER_ID,
        "name": "HydroPortail",
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "true: station-own Q/H source variants; independent source failures retained",
        "catalogue_version": acquired.date().isoformat(),
        "license": None,
        "citation": None,
    }
    provenance = build_acquisition_provenance(
        native, pairs, receipt, documents, native_identity, receipt["url"] + "?" + urlencode(receipt["params"])
    )
    artifact = packaged_catalogue_artifact_from_components(
        provider, products, stations, station_products, acquisition_provenance=provenance, on_issue="raise"
    )
    return GeneratedHydroportailCatalogue(provider, products, stations, station_products, provenance, artifact, origins)


def write_catalogue(
    catalogue: GeneratedHydroportailCatalogue,
    out: Path,
    *,
    build_inputs: CatalogueBuildInputs | None = None,
    native_table: NativeTable | None = None,
) -> None:
    """Write a catalogue using adopted build inputs and its verified native table."""
    from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
    from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions

    from .config import VARIANTS, series_mapping
    from .origins import STATION_METADATA_FIELDS, STATION_METADATA_NOTICE
    from .station_metadata import project_station_metadata

    if build_inputs is None or native_table is None:
        raise FatalContractError("Catalogue publication requires explicit build_inputs and native_table")

    artifact = catalogue.public_artifact
    station_metadata, field_catalog = project_station_metadata(native_table, artifact.stations)
    publish_catalogue_dir(
        out,
        provider_info=artifact.provider_info,
        products=artifact.products,
        stations=artifact.stations,
        station_products=artifact.station_products,
        provenance=catalogue.acquisition_provenance,
        origins=(catalogue.origins,),
        source_descriptions=SourceDescriptions(
            provider_id=str(PROVIDER_ID),
            descriptions=tuple(
                SourceDescription(
                    product_id=product,
                    native_coordinate="Q" if product == "discharge_instantaneous" else "H",
                    identity=series_mapping(product, variant).identity(),
                    variant=variant,
                    facts=(series_mapping(product, variant).physical_facts(),),
                )
                for product in PRODUCTS
                for variant in VARIANTS
            ),
        ),
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=STATION_METADATA_FIELDS,
        station_metadata=station_metadata,
        metadata_field_catalog=field_catalog,
        metadata_implementation=(
            f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py",
            "project_station_metadata",
        ),
        station_metadata_notice=STATION_METADATA_NOTICE,
        provider_json_bytes=(json.dumps(artifact.provider_info, ensure_ascii=False) + "\n").encode("utf-8"),
    )


def main(argv: list[str] | None = None) -> int:
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN, EVIDENCE_DIR, GOVERNING_EVIDENCE_PATH
    from .origins import NATIVE_TABLE_REVISION

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--native-revision", required=True)
    parser.add_argument(
        "--evidence-root",
        "--repository-root",
        dest="evidence_root",
        type=Path,
        required=True,
        help="External retained inputs in their repository-relative layout (--repository-root is an alias).",
    )
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--availability-ledger", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--build-inputs", type=Path, help="Reviewed adopted catalogue build inputs JSON.")
    args = parser.parse_args(argv)
    if args.build_inputs is None:
        parser.error("--out requires --build-inputs")
    evidence_root = args.evidence_root.resolve(strict=True)
    if args.native_revision != NATIVE_TABLE_REVISION:
        raise FatalContractError(f"--native-revision must match {NATIVE_TABLE_REVISION!r}")
    if args.evidence.resolve() != (evidence_root / EVIDENCE_DIR).resolve():
        raise FatalContractError(f"--evidence must resolve to {EVIDENCE_DIR!r} under --evidence-root")
    if args.availability_ledger.resolve() != (evidence_root / GOVERNING_EVIDENCE_PATH).resolve():
        raise FatalContractError(
            f"--availability-ledger must resolve to {GOVERNING_EVIDENCE_PATH!r} under --evidence-root"
        )
    return run_catalogue_cli(
        CATALOGUE_PLUGIN,
        [
            "--evidence-root",
            str(args.evidence_root),
            "--native",
            str(args.native),
            "--out",
            str(args.out),
            "--build-inputs",
            str(args.build_inputs),
        ],
    )


if __name__ == "__main__":
    raise SystemExit(main())
