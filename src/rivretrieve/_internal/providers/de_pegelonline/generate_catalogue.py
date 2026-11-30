"""Germany PEGELONLINE (`de_pegelonline`) station catalogue builder.

Builds the v3 packaged catalogue artifacts (`provider.json`, `products.parquet`,
`stations.parquet`, `station_products.parquet`, `station_metadata.parquet`,
`source_series.parquet`, `physical_facts.parquet`, `series_claims.parquet`,
`provenance*.parquet`, `provenance.json`, `croissant.json`, `format.json`) from
one retained snapshot of PEGELONLINE's REST API v2
`stations.json?includeTimeseries=true&includeCharacteristicValues=true&includeTrmTimeseries=true`
response and terms-of-use recording in `RivRetrieve/verification-evidence`
(`maintenance/catalogue/de_pegelonline/official/`).

Stations whose `timeseries` contain none of the five hydrological products
(`W`, `Q`, `WT`, `TRM`, `TRM_WT`) are excluded when deriving `native.parquet`,
leaving 764 hydrological stations from the 787 raw API entries.

`de_pegelonline` is a built-in provider enrolled in
`ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`; `build_catalogue()` and `main --out`
both require explicit retained-input provenance and verification against the
private archive receipt.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputReceipt,
    RetainedInputReference,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
from rivretrieve._internal.catalogues.inputs import verify_retained_input_files
from rivretrieve._internal.catalogues.native import (
    NativeTable,
    RetrievedAt,
    read_native_table,
    stamp_native_table,
    write_native_table,
)
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    PROVIDER_INFO_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
    validate_catalogue,
)
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.de_pegelonline.origins import STATIONS_URL

ATTESTED_STATIONS_RETRIEVED_AT = datetime(2026, 11, 24, 20, 8, 8, tzinfo=UTC)
ATTESTED_TERMS_RETRIEVED_AT = datetime(2026, 11, 24, 17, 27, 46, tzinfo=UTC)
ATTESTED_LICENSE_TEXT = (
    "Informationen, Produkte oder Dienste, die Sie von dieser Website erhalten, dürfen übernommen werden. "
    "Dies geschieht auf der Grundlage der Lizenz DL-DE->Zero-2.0"
)

PROVIDER_ID = ProviderId("de_pegelonline")
PROVIDER_NAME = (
    "Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV) / "
    "Generaldirektion Wasserstraßen und Schifffahrt (GDWS), PEGELONLINE"
)

# Native timeseries shortname -> RivRetrieve observed_property. `TRM`/`TRM_WT`
# are the scheduled ("Terminwerte") reading variants of `W`/`WT` respectively;
# each keeps its own distinct product_id, never folded into the raw series it
# accompanies (step 2 vision). `WV`, `F`, `T`, and the other scheduled variants
# this source publishes for out-of-scope parameters (`TRM_LT`, `TRM_DFH`) stay
# out of scope entirely.
PRODUCTS: dict[str, str] = {
    "W": "stage",
    "Q": "discharge",
    "WT": "water_temperature",
    "TRM": "stage",
    "TRM_WT": "water_temperature",
}
# W merges three vertical-datum regimes (cm/m+NN/m+PNP) under one product_id,
# so its catalogue-level unit is genuinely unknown; TRM and TRM_WT each use one
# fixed native unit across every witnessed station (confirmed from a complete
# live fetch: 120/120 TRM series are "cm", 2/2 TRM_WT series are "°C"), so no
# such ambiguity applies to them.
PRODUCT_UNITS: dict[str, str] = {"W": "unknown", "Q": "m3/s", "WT": "degC", "TRM": "cm", "TRM_WT": "degC"}

TIMESERIES_STRUCT = pl.Struct({"shortname": pl.String, "unit": pl.String, "equidistance": pl.Int64})
NATIVE_SCHEMA = pl.Schema(
    {
        "uuid": pl.String,
        "number": pl.String,
        "shortname": pl.String,
        "longname": pl.String,
        "km": pl.Float64,
        "agency": pl.String,
        "remark": pl.String,
        "longitude": pl.Float64,
        "latitude": pl.Float64,
        "water_shortname": pl.String,
        "water_longname": pl.String,
        "w_unit": pl.String,
        "w_gauge_zero_value": pl.Float64,
        # `gaugeZero.unit` text (e.g. "m. ü. NN"), distinct from `w_unit` (the
        # W timeseries' own native unit, cm/m+NN/m+PNP): step 5's `describe_*`
        # catalogue builder needs this as `series.source_series()`'s
        # `gauge_zero_unit` argument (series.py's cm/m+PNP vertical-datum text).
        "w_gauge_zero_unit": pl.String,
        "timeseries": pl.List(TIMESERIES_STRUCT),
    }
)


def _rows(payload: object) -> list[dict[str, object]]:
    if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
        raise FatalContractError("PEGELONLINE stations response must be a list of station objects")
    return cast("list[dict[str, object]]", payload)


def _required_str(source: dict[str, object], field: str, *, context: str = "station") -> str:
    value = source.get(field)
    if not isinstance(value, str) or not value.strip():
        raise FatalContractError(f"PEGELONLINE {context} requires a nonblank '{field}'")
    return value


def _optional_float(source: dict[str, object], field: str, *, context: str = "station") -> float | None:
    value = source.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FatalContractError(f"PEGELONLINE {context} field '{field}' must be numeric or absent")
    return float(value)


def _optional_int(source: dict[str, object], field: str, *, context: str = "station") -> int | None:
    value = source.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise FatalContractError(f"PEGELONLINE {context} field '{field}' must be an integer or absent")
    return value


def station_native_table(payload: object, *, retrieved_at: RetrievedAt) -> NativeTable:
    """Flatten PEGELONLINE's station catalogue into one row per station.

    Preserves every station-level native field verbatim (including all timeseries
    shortnames, units and equidistance minute counts, not only the three products
    in scope) plus the `W` timeseries' own native unit (`cm`/`m+NN`/`m+PNP`) and
    `gaugeZero.value`/`gaugeZero.unit`, flattened into top-level scalar columns so
    the shared station-metadata mechanism can expose them. A station publishes at
    most one `W` timeseries (checked below); this does not hold generally for
    other shortnames, which stay in the nested `timeseries` list unflattened.
    """
    rows = _rows(payload)
    parsed: list[dict[str, object]] = []
    seen_uuids: set[str] = set()
    for row in rows:
        uuid = _required_str(row, "uuid")
        if uuid in seen_uuids:
            raise FatalContractError("PEGELONLINE station uuid is not unique")
        seen_uuids.add(uuid)

        number = _required_str(row, "number")
        shortname = _required_str(row, "shortname")
        longname = _required_str(row, "longname")
        agency = _required_str(row, "agency")
        km = _optional_float(row, "km")
        remark = row.get("remark")
        if remark is not None and not isinstance(remark, str):
            raise FatalContractError("PEGELONLINE station 'remark' must be a string when present")
        longitude = _optional_float(row, "longitude")
        latitude = _optional_float(row, "latitude")
        if (longitude is None) != (latitude is None):
            raise FatalContractError("PEGELONLINE station must publish both coordinates or neither")

        water = row.get("water")
        if not isinstance(water, dict):
            raise FatalContractError("PEGELONLINE station requires a 'water' object")
        water = cast("dict[str, object]", water)
        water_shortname = _required_str(water, "shortname", context="station water")
        water_longname = _required_str(water, "longname", context="station water")

        timeseries_raw = row.get("timeseries")
        if not isinstance(timeseries_raw, list):
            raise FatalContractError("PEGELONLINE station requires a 'timeseries' list")
        timeseries: list[dict[str, object]] = []
        seen_shortnames: set[str] = set()
        w_unit: str | None = None
        w_gauge_zero_value: float | None = None
        w_gauge_zero_unit: str | None = None
        for entry in timeseries_raw:
            if not isinstance(entry, dict):
                raise FatalContractError("PEGELONLINE timeseries entry must be an object")
            entry = cast("dict[str, object]", entry)
            ts_shortname = _required_str(entry, "shortname", context="timeseries")
            ts_unit = _required_str(entry, "unit", context="timeseries")
            ts_equidistance = _optional_int(entry, "equidistance", context="timeseries")
            if ts_shortname in seen_shortnames:
                raise FatalContractError("PEGELONLINE station has duplicate timeseries shortnames")
            seen_shortnames.add(ts_shortname)
            timeseries.append({"shortname": ts_shortname, "unit": ts_unit, "equidistance": ts_equidistance})
            if ts_shortname == "W":
                w_unit = ts_unit
                gauge_zero = entry.get("gaugeZero")
                if gauge_zero is not None:
                    if not isinstance(gauge_zero, dict):
                        raise FatalContractError("PEGELONLINE gaugeZero must be an object or null")
                    gauge_zero = cast("dict[str, object]", gauge_zero)
                    w_gauge_zero_value = _optional_float(gauge_zero, "value", context="gaugeZero")
                    if w_gauge_zero_value is None:
                        raise FatalContractError("PEGELONLINE gaugeZero requires a numeric 'value' when present")
                    w_gauge_zero_unit = _required_str(gauge_zero, "unit", context="gaugeZero")

        if not any(entry["shortname"] in PRODUCTS for entry in timeseries):
            continue

        parsed.append(
            {
                "uuid": uuid,
                "number": number,
                "shortname": shortname,
                "longname": longname,
                "km": km,
                "agency": agency,
                "remark": remark,
                "longitude": longitude,
                "latitude": latitude,
                "water_shortname": water_shortname,
                "water_longname": water_longname,
                "w_unit": w_unit,
                "w_gauge_zero_value": w_gauge_zero_value,
                "w_gauge_zero_unit": w_gauge_zero_unit,
                "timeseries": timeseries,
            }
        )
    frame = pl.DataFrame(parsed, schema=NATIVE_SCHEMA).sort("uuid")
    return stamp_native_table(frame, retrieved_at)


def build_products() -> ProductCatalog:
    rows = [
        {
            "provider_id": str(PROVIDER_ID),
            "product_id": shortname,
            "observed_property": observed_property,
            "frequency": "unknown",
            "statistic": "unknown",
            "period_type": "unknown",
            "period_anchor": "unknown",
            "unit": PRODUCT_UNITS[shortname],
            "native_id": shortname,
        }
        for shortname, observed_property in PRODUCTS.items()
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_stations(native_table: NativeTable) -> StationCatalog:
    return (
        native_table.data.select(
            pl.lit(str(PROVIDER_ID)).alias("provider_id"),
            pl.col("uuid").alias("station_id"),
            "latitude",
            "longitude",
            pl.when(pl.col("latitude").is_null()).then(pl.lit("unknown")).otherwise(pl.lit("EPSG:4326")).alias("crs"),
        )
        .sort("station_id")
        .cast(STATION_CATALOG_SCHEMA.polars_schema)
    )


def build_station_products(native_table: NativeTable, checked_on: date) -> StationProductCatalog:
    rows = []
    for station in native_table.data.iter_rows(named=True):
        present = {entry["shortname"] for entry in station["timeseries"]}
        for shortname in PRODUCTS:
            available = shortname in present
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": station["uuid"],
                    "product_id": shortname,
                    "availability": "available" if available else "unknown",
                    "availability_reason": (
                        "PEGELONLINE station catalogue lists this timeseries"
                        if available
                        else "PEGELONLINE station catalogue does not list this timeseries for this station"
                    ),
                    "published_record_start_date": None,
                    "published_record_end_date": None,
                    "last_catalogue_check": checked_on,
                }
            )
    return pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema).with_columns(
        pl.col("availability").cast(AvailabilityDtype)
    )


def describe_station_products(native_table: NativeTable) -> SourceDescriptions:
    """Describe every witnessed de_pegelonline source identity and its established facts.

    Iterates every station and hydrological timeseries published in the native
    table and calls `series.source_series(...)` with that station's native
    `unit` and `equidistance` for the timeseries entry, plus the station's
    `W` `gaugeZero.unit` text. `gauge_zero_unit` is only consulted for the two
    stage products, `W` and `TRM` (`TRM` never publishes its own `gaugeZero`).
    Witnessed stations that share one identical identity and physical-fact
    segment are grouped under one description.
    """
    from rivretrieve._internal.catalogues.source_series import SourceDescription
    from rivretrieve._internal.providers.de_pegelonline.series import QUANTITIES, source_series
    from rivretrieve._internal.source_series import PhysicalFacts, SourceIdentity

    grouped: dict[tuple[str, SourceIdentity, tuple[PhysicalFacts, ...]], list[str]] = {}
    for row in native_table.data.iter_rows(named=True):
        station_id = row["uuid"]
        gauge_zero_unit = row["w_gauge_zero_unit"]
        for entry in row["timeseries"]:
            product_id = entry["shortname"]
            if product_id not in QUANTITIES:
                continue
            series = source_series(
                station_id,
                product_id,
                unit=entry["unit"],
                equidistance=entry["equidistance"],
                gauge_zero_unit=gauge_zero_unit,
                origin="catalogue",
            )
            grouped.setdefault((product_id, series.identity, series.facts), []).append(station_id)

    descriptions = [
        SourceDescription(
            product_id=product_id,
            station_ids=tuple(sorted(station_list)),
            identity_key=(identity.namespace, identity.published_id),
            native_coordinate=product_id,
            identity=identity,
            facts=facts,
        )
        for (product_id, identity, facts), station_list in sorted(
            grouped.items(),
            key=lambda item: (
                item[0][0],
                item[0][1].namespace,
                item[0][1].published_id or "",
                tuple(fact.facts_id for fact in item[0][2]),
            ),
        )
    ]
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=tuple(descriptions))


def build_provider_info(
    checked_on: date,
    *,
    license: str | None = "DL-DE->Zero-2.0",
    citation: str | None = None,
) -> dict[str, object]:
    return {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": True,
        "live_products": True,
        "live_station_products": True,
        "bulk_observations": "none",
        "catalogue_version": checked_on.isoformat(),
        "license": license,
        "citation": citation,
    }


@dataclass(frozen=True)
class GeneratedDePegelonlineCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    source_descriptions: SourceDescriptions
    acquisition_provenance: AcquisitionProvenance | None = None
    station_metadata: pl.DataFrame | None = None


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    acquisition_provenance: AcquisitionProvenance,
    station_metadata: pl.DataFrame | None = None,
) -> GeneratedDePegelonlineCatalogue:
    """Assemble the official PEGELONLINE catalogue tables from one retained native snapshot."""
    if native_table.data.is_empty():
        raise FatalContractError("de_pegelonline native table must not be empty")
    if acquisition_provenance is None or acquisition_provenance.provider_id != str(PROVIDER_ID):
        raise FatalContractError("de_pegelonline catalogue requires its selected acquisition provenance")
    maximum_retrieved_at = native_table.data["retrieved_at"].max()
    if not isinstance(maximum_retrieved_at, datetime):
        raise FatalContractError("de_pegelonline native table has no valid retrieved_at values")
    checked_on = maximum_retrieved_at.date()
    products = build_products()
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)
    station_products = build_station_products(native_table, checked_on)
    statements = {
        statement.kind: statement.exact_text
        for source in acquisition_provenance.source_records
        for statement in source.statements
    }
    provider_info = build_provider_info(
        checked_on,
        license=statements.get("license"),
        citation=statements.get("citation"),
    )
    source_descriptions = describe_station_products(native_table)

    validate_generated_catalogue(provider_info, products, stations, station_products, acquisition_provenance)
    return GeneratedDePegelonlineCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        source_descriptions=source_descriptions,
        acquisition_provenance=acquisition_provenance,
        station_metadata=station_metadata,
    )


def validate_generated_catalogue(
    provider_info: dict[str, object],
    products: ProductCatalog,
    stations: StationCatalog,
    station_products: StationProductCatalog,
    acquisition_provenance: AcquisitionProvenance,
) -> None:
    provider_info_df = pl.DataFrame([provider_info], schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema)
    validate_catalogue(provider_info_df, PROVIDER_INFO_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(products, PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(stations, STATION_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(station_products, STATION_PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=acquisition_provenance,
        on_issue="raise",
    )


def refresh_native_table_from_live(*, retrieved_at: RetrievedAt) -> NativeTable:
    return station_native_table(_read_live_json(STATIONS_URL), retrieved_at=retrieved_at)


def refresh_native_table_from_fixture(fixture_path: Path | str, *, retrieved_at: RetrievedAt) -> NativeTable:
    return station_native_table(_read_fixture_json(Path(fixture_path)), retrieved_at=retrieved_at)


def _read_fixture_json(path: Path) -> list[object]:
    try:
        with path.open(encoding="utf-8") as file:
            value = json.load(file)
    except OSError as exc:
        raise FatalContractError(f"Unable to read PEGELONLINE catalogue fixture: {path}") from exc
    except json.JSONDecodeError as exc:
        raise FatalContractError(f"PEGELONLINE catalogue fixture is not valid JSON: {path}") from exc
    if not isinstance(value, list):
        raise FatalContractError("PEGELONLINE catalogue fixture must contain a JSON array")
    return cast("list[object]", value)


def _read_live_json(url: str) -> list[object]:
    from rivretrieve._internal.providers.de_pegelonline.declaration import _PEGELONLINE_REST_POLICY
    from rivretrieve._internal.request_policy import resolve_service_policy
    from rivretrieve._internal.transport import (
        HttpMethod,
        TransportFailure,
        TransportRequest,
        build_publisher_transport,
        close_transport,
    )

    transport = build_publisher_transport(
        resolve_service_policy(_PEGELONLINE_REST_POLICY, provider_ids=(str(PROVIDER_ID),))
    )
    try:
        response = transport.send(TransportRequest(method=HttpMethod.GET, url=url))
        if response.status_code < 200 or response.status_code >= 300:
            raise FatalContractError(f"PEGELONLINE live request failed with HTTP {response.status_code}")
        value = json.loads(response.content)
    except (OSError, TransportFailure) as exc:
        raise FatalContractError("PEGELONLINE live request failed") from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise FatalContractError("PEGELONLINE live response is not valid JSON") from exc
    finally:
        close_transport(transport)
    if not isinstance(value, list):
        raise FatalContractError("PEGELONLINE live response must contain a JSON array")
    return cast("list[object]", value)


def write_core_catalogue_files(catalogue: GeneratedDePegelonlineCatalogue, out_dir: Path | str) -> Path:
    """Write the four `REQUIRED_ARTIFACT_FILES` (the minimum packaged catalogue).

    Shared by the CLI's `--out` mode and `write_catalogue`'s fuller publication
    path, so both ways of invoking this builder write identical core files
    rather than two independently maintained copies of the same four writes.
    """
    output_path = Path(out_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    with (output_path / "provider.json").open("w", encoding="utf-8") as file:
        json.dump(catalogue.provider_info, file, sort_keys=True, separators=(",", ":"))
        file.write("\n")
    catalogue.products.write_parquet(output_path / "products.parquet")
    catalogue.stations.write_parquet(output_path / "stations.parquet")
    catalogue.station_products.write_parquet(output_path / "station_products.parquet")
    return output_path


def write_catalogue(
    catalogue: GeneratedDePegelonlineCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs | None = None,
    native_table: NativeTable | None = None,
) -> None:
    """Write the packaged v3 catalogue tables, provenance, and Croissant descriptor."""
    from rivretrieve._internal.catalogues.artifact import REQUIRED_ARTIFACT_FILES
    from rivretrieve._internal.catalogues.publication import build_catalogue_metadata
    from rivretrieve._internal.providers.de_pegelonline.origins import (
        STATION_CATALOGUE_ORIGINS,
        STATION_METADATA_FIELDS,
        STATION_METADATA_NOTICE,
    )

    if build_inputs is None or native_table is None:
        raise FatalContractError("Catalogue publication requires explicit build_inputs and native_table")
    if catalogue.acquisition_provenance is None:
        raise FatalContractError("Catalogue publication requires explicit acquisition provenance")

    output_path = write_core_catalogue_files(catalogue, out_dir)
    metadata = build_catalogue_metadata(
        catalogue.acquisition_provenance,
        (STATION_CATALOGUE_ORIGINS,),
        {name: (output_path / name).read_bytes() for name in REQUIRED_ARTIFACT_FILES},
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=STATION_METADATA_FIELDS,
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
    )
    for name, content in metadata.items():
        (output_path / name).write_bytes(content)


@dataclass(frozen=True)
class CatalogueSources:
    """Verified retained inputs and derived provenance for an offline build."""

    native_table: NativeTable
    checked_on: date
    provenance: AcquisitionProvenance


def _read_verified_input_bytes(
    evidence_root: Path,
    selected: Mapping[str, RetainedInputReference],
    rel_path: str,
) -> tuple[bytes, str, int]:
    member = selected.get(rel_path)
    if member is None:
        raise FatalContractError(f"de_pegelonline build requires retained input {rel_path!r} in input receipt")
    raw = (evidence_root / rel_path).read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    byte_size = len(raw)
    if sha256 != member.sha256 or byte_size != member.byte_size:
        raise FatalContractError(f"de_pegelonline retained input {rel_path!r} sha256/byte_size disagrees with receipt")
    return raw, sha256, byte_size


def read_catalogue_sources(
    evidence_root: Path,
    *,
    input_receipt: object,
) -> CatalogueSources:
    """Read and verify retained `de_pegelonline` stations, terms, and native table offline."""
    from rivretrieve._internal.providers.de_pegelonline import origins

    if not isinstance(input_receipt, RetainedInputReceipt):
        raise FatalContractError("de_pegelonline catalogue build requires a RetainedInputReceipt")

    verify_retained_input_files(input_receipt, evidence_root)
    selected = {item.consumer_path: item for item in input_receipt.inputs}

    native_rel = "maintenance/catalogue/de_pegelonline/official/native.parquet"
    stations_rel = "maintenance/catalogue/de_pegelonline/official/stations.json"
    terms_rel = "maintenance/catalogue/de_pegelonline/official/terms.html"

    native_member = selected.get(native_rel)
    if native_member is None:
        raise FatalContractError("de_pegelonline build requires native.parquet in input receipt")
    retained_native = read_native_table(
        evidence_root / native_rel,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )

    stations_bytes, stations_sha256, _ = _read_verified_input_bytes(evidence_root, selected, stations_rel)
    terms_bytes, terms_sha256, _ = _read_verified_input_bytes(evidence_root, selected, terms_rel)

    try:
        stations_doc = json.loads(stations_bytes)
    except (ValueError, UnicodeDecodeError) as error:
        raise FatalContractError("de_pegelonline retained stations.json could not be decoded") from error
    if not isinstance(stations_doc, list):
        raise FatalContractError("de_pegelonline retained stations.json must contain a JSON array")

    recomputed_native = station_native_table(
        cast("list[object]", stations_doc),
        retrieved_at=RetrievedAt(ATTESTED_STATIONS_RETRIEVED_AT),
    )
    if not recomputed_native.data.equals(retained_native.data):
        raise FatalContractError("de_pegelonline recomputed native table differs from retained native.parquet")

    try:
        terms_text = html.unescape(re.sub(r"<[^>]+>", " ", terms_bytes.decode("utf-8")))
    except UnicodeDecodeError as error:
        raise FatalContractError("de_pegelonline retained terms.html must be UTF-8 encoded") from error
    normalized_terms = " ".join(terms_text.split())
    if ATTESTED_LICENSE_TEXT not in normalized_terms:
        raise FatalContractError("de_pegelonline retained terms.html is missing the expected DL-DE->Zero-2.0 statement")

    if retained_native.data.is_empty():
        raise FatalContractError("de_pegelonline native table must not be empty")
    maximum_retrieved_at = retained_native.data["retrieved_at"].max()
    if not isinstance(maximum_retrieved_at, datetime):
        raise FatalContractError("de_pegelonline native table has no valid retrieved_at values")
    checked_on = maximum_retrieved_at.date()

    stations_recording = RecordingReference(
        recording_id="de_pegelonline-stations",
        repository_path=stations_rel,
        source_url=STATIONS_URL,
        retrieved_at=ATTESTED_STATIONS_RETRIEVED_AT,
        media_type="application/json",
        sha256=stations_sha256,
    )
    terms_recording = RecordingReference(
        recording_id="de_pegelonline-terms",
        repository_path=terms_rel,
        source_url=origins.TERMS_URL,
        retrieved_at=ATTESTED_TERMS_RETRIEVED_AT,
        media_type="text/html; charset=utf-8",
        sha256=terms_sha256,
    )
    provenance = origins.build_acquisition_provenance(
        stations_retrieved_at=ATTESTED_STATIONS_RETRIEVED_AT,
        native_identity=NativeTableIdentity(
            location_kind="retained",
            repository_path=native_rel,
            revision=native_member.archive_revision,
            sha256=native_member.sha256,
            byte_size=native_member.byte_size,
        ),
        terms_recording=terms_recording,
        license_exact_text=ATTESTED_LICENSE_TEXT,
        stations_recording=stations_recording,
    )
    return CatalogueSources(native_table=retained_native, checked_on=checked_on, provenance=provenance)


def main(argv: Sequence[str] | None = None) -> int:
    """Derive `native.parquet` or compose an offline packaged catalogue outside source checkouts."""
    from rivretrieve._internal.providers.de_pegelonline.origins import STATION_CATALOGUE_ORIGINS

    parser = argparse.ArgumentParser(description="Generate de_pegelonline native or packaged catalogue artifacts.")
    source = parser.add_mutually_exclusive_group(required=False)
    source.add_argument("--fixture", type=Path, help="Path to a PEGELONLINE stations.json fixture.")
    source.add_argument("--live", action="store_true", help="Fetch the live PEGELONLINE stations endpoint.")
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("--out", type=Path, help="New output directory outside source checkouts.")
    destination.add_argument("--native-out", type=Path, help="Output path for the derived native Parquet table.")
    parser.add_argument("--retrieved-at", type=lambda value: RetrievedAt(datetime.fromisoformat(value)))
    parser.add_argument("--evidence-root", type=Path, help="Retained archive root for offline catalogue builds.")
    parser.add_argument("--input-receipt", type=Path, help="RetainedInputReceipt JSON for offline catalogue builds.")
    parser.add_argument("--build-inputs", type=Path, help="CatalogueBuildInputs JSON for offline catalogue builds.")
    args = parser.parse_args(argv)

    if args.native_out is not None:
        if not (args.fixture is not None or args.live):
            parser.error("--native-out requires --fixture or --live")
        if args.retrieved_at is None:
            parser.error("--retrieved-at is required with --native-out")
        if args.evidence_root is not None or args.input_receipt is not None or args.build_inputs is not None:
            parser.error("--native-out cannot be combined with --evidence-root/--input-receipt/--build-inputs")
        native = (
            refresh_native_table_from_live(retrieved_at=args.retrieved_at)
            if args.live
            else refresh_native_table_from_fixture(args.fixture, retrieved_at=args.retrieved_at)
        )
        write_native_table(native, args.native_out)
        return 0

    if args.fixture is not None or args.live or args.retrieved_at is not None:
        parser.error("--out cannot be combined with --fixture, --live, or --retrieved-at")
    if args.evidence_root is None or args.input_receipt is None or args.build_inputs is None:
        parser.error("--out requires --evidence-root, --input-receipt, and --build-inputs")

    output = args.out.resolve()
    evidence_root = args.evidence_root.resolve(strict=True)
    if (
        (output.exists() and any(output.iterdir()))
        or output.is_relative_to(evidence_root)
        or evidence_root.is_relative_to(output)
    ):
        raise FatalContractError("de_pegelonline catalogue output must be a new path separate from retained inputs")
    if any((parent / ".git").exists() for parent in (output, *output.parents)):
        raise FatalContractError("de_pegelonline catalogue output must stay outside source checkouts")

    receipt = RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
    sources = read_catalogue_sources(evidence_root, input_receipt=receipt)
    catalogue = build_catalogue(
        sources.native_table,
        STATION_CATALOGUE_ORIGINS,
        acquisition_provenance=sources.provenance,
    )
    write_catalogue(
        catalogue,
        output,
        build_inputs=CatalogueBuildInputs.model_validate_json(args.build_inputs.read_bytes()),
        native_table=sources.native_table,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
