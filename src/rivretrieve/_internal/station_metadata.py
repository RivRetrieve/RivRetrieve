"""Core station metadata schemas, validation, and field-catalog contracts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import polars as pl

from rivretrieve._internal.catalogues._metadata_v3_shim import (
    ATTRIBUTE_ROLES as ATTRIBUTE_ROLES,
)
from rivretrieve._internal.catalogues._metadata_v3_shim import (
    SOURCE_DATUM_DTYPES as SOURCE_DATUM_DTYPES,
)
from rivretrieve._internal.catalogues._metadata_v3_shim import (
    SOURCE_METADATA_SCHEMA as SOURCE_METADATA_SCHEMA,
)
from rivretrieve._internal.catalogues._metadata_v3_shim import (
    SOURCE_SCALAR_DTYPES as SOURCE_SCALAR_DTYPES,
)
from rivretrieve._internal.catalogues._metadata_v3_shim import (
    STATION_METADATA_SCHEMA as STATION_METADATA_SCHEMA,
)
from rivretrieve._internal.catalogues._metadata_v3_shim import (
    metadata_support_fact as metadata_support_fact,
)
from rivretrieve._internal.catalogues._metadata_v3_shim import (
    source_metadata_frame as source_metadata_frame,
)
from rivretrieve._internal.catalogues._metadata_v3_shim import (
    split_inline_quantity as split_inline_quantity,
)
from rivretrieve._internal.catalogues._metadata_v3_shim import (
    station_metadata_frame as station_metadata_frame,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_annotations import parse_polars_dtype

CORE_METADATA_SCHEMA = pl.Schema(
    {
        "provider_id": pl.String,
        "station_id": pl.String,
        "station_name": pl.String,
        "water_body_name": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "crs": pl.String,
        "drainage_area_km2": pl.Float64,
        "elevation_m": pl.Float64,
        "elevation_datum": pl.String,
    }
)

CORE_METADATA_STORAGE_SCHEMA = pl.Schema(
    {
        "provider_id": pl.String,
        "station_id": pl.String,
        "station_name": pl.String,
        "water_body_name": pl.String,
        "drainage_area_km2": pl.Float64,
        "elevation_m": pl.Float64,
        "elevation_datum": pl.String,
    }
)

CORE_METADATA_STORAGE_COLUMNS: tuple[str, ...] = tuple(CORE_METADATA_STORAGE_SCHEMA.names())
SOURCE_SCOPES_COLUMN = "source_scopes"

METADATA_FIELDS_SCHEMA = pl.Schema(
    {
        "provider_id": pl.String,
        "column": pl.String,
        "source_field": pl.String,
        "core_column": pl.String,
        "in_extra": pl.Boolean,
        "dtype": pl.String,
        "source_unit": pl.String,
        "datum": pl.String,
        "datum_column": pl.String,
        "source_scope": pl.String,
        "support_fact": pl.String,
        "datum_support_fact": pl.String,
        "description": pl.String,
        "reference_url": pl.String,
    }
)

METADATA_FIELD_CATALOG_KEYS: tuple[str, ...] = tuple(METADATA_FIELDS_SCHEMA.names())
METADATA_FIELD_CATALOG_FILENAME = "metadata_fields.json"

CORE_DATUM_DTYPES: frozenset[str] = frozenset(
    {
        "String",
        "Int8",
        "Int16",
        "Int32",
        "Int64",
        "UInt8",
        "UInt16",
        "UInt32",
        "UInt64",
    }
)

AREA_UNIT_TO_KM2: dict[str, float] = {
    "km2": 1.0,
    "km²": 1.0,
    "km^2": 1.0,
    "square kilometre": 1.0,
    "square kilometer": 1.0,
    "sq mi": 2.589988110336,
    "mi2": 2.589988110336,
    "mi²": 2.589988110336,
    "mi^2": 2.589988110336,
    "m2": 1e-6,
    "m²": 1e-6,
    "m^2": 1e-6,
    "ha": 0.01,
}

LENGTH_UNIT_TO_M: dict[str, float] = {
    "m": 1.0,
    "metre": 1.0,
    "meter": 1.0,
    "feet": 0.3048,
    "foot": 0.3048,
    "ft": 0.3048,
    "cm": 0.01,
    "km": 1000.0,
}

CORE_COLUMN_SET: frozenset[str] = frozenset(CORE_METADATA_SCHEMA.names())
ALLOWED_CORE_TARGETS: frozenset[str] = frozenset(
    {
        "station_name",
        "water_body_name",
        "drainage_area_km2",
        "elevation_m",
        "elevation_datum",
    }
)


def empty_core_metadata_frame() -> pl.DataFrame:
    """Return an empty DataFrame with the ten-column shared core schema."""
    return pl.DataFrame(schema=CORE_METADATA_SCHEMA)


def empty_metadata_fields_frame() -> pl.DataFrame:
    """Return an empty DataFrame with the field-guide schema."""
    return pl.DataFrame(schema=METADATA_FIELDS_SCHEMA)


def metadata_fields_frame_from_catalog(catalog: Sequence[Mapping[str, Any]]) -> pl.DataFrame:
    """Validate and materialize a field-guide DataFrame from catalog entry mappings."""
    if not catalog:
        return empty_metadata_fields_frame()
    rows: list[dict[str, Any]] = []
    seen_columns: set[tuple[str, str]] = set()
    for entry in catalog:
        if not isinstance(entry, Mapping):
            raise FatalContractError("Packaged metadata field catalog entry must be a mapping")
        extra_keys = set(entry.keys()) - set(METADATA_FIELD_CATALOG_KEYS)
        missing_keys = set(METADATA_FIELD_CATALOG_KEYS) - set(entry.keys())
        if extra_keys or missing_keys:
            raise FatalContractError(
                f"Packaged metadata field catalog entry keys mismatch: missing={sorted(missing_keys)}, extra={sorted(extra_keys)}"
            )
        provider_id = entry["provider_id"]
        column = entry["column"]
        source_field = entry["source_field"]
        in_extra = entry["in_extra"]
        dtype = entry["dtype"]
        core_column = entry["core_column"]
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise FatalContractError("Packaged metadata field catalog requires nonblank provider_id")
        if not isinstance(column, str) or not column.strip():
            raise FatalContractError("Packaged metadata field catalog requires nonblank column")
        if not isinstance(source_field, str) or not source_field.strip():
            raise FatalContractError("Packaged metadata field catalog requires nonblank source_field")
        if type(in_extra) is not bool:
            raise FatalContractError("Packaged metadata field catalog requires boolean in_extra")
        try:
            canonical_dtype, _ = parse_polars_dtype(dtype)
        except ValueError as exc:
            raise FatalContractError(f"Packaged metadata field catalog has unsupported dtype {dtype!r}") from exc
        if canonical_dtype != dtype:
            raise FatalContractError(
                f"Packaged metadata field catalog dtype {dtype!r} is not canonical ({canonical_dtype!r})"
            )
        if core_column is not None and core_column not in ALLOWED_CORE_TARGETS:
            raise FatalContractError(f"Packaged metadata field catalog has invalid core_column {core_column!r}")
        key = (provider_id, column)
        if key in seen_columns:
            raise FatalContractError(f"Duplicate metadata field catalog column {column!r} for {provider_id!r}")
        seen_columns.add(key)
        rows.append(dict(entry))
    return pl.DataFrame(rows, schema=METADATA_FIELDS_SCHEMA)


def validate_v4_metadata_table(
    provider_id: str,
    table: pl.DataFrame,
    catalog: Sequence[Mapping[str, Any]],
    *,
    expected_stations: pl.DataFrame | None = None,
    exact_stations: bool = False,
) -> pl.DataFrame:
    """Validate a v4 wide station_metadata table against its field catalog and optional station keys."""
    if not provider_id:
        raise FatalContractError("Station metadata requires a nonblank provider_id")
    fields_df = metadata_fields_frame_from_catalog(catalog)
    if fields_df.height and set(fields_df["provider_id"].to_list()) != {provider_id}:
        raise FatalContractError("Packaged metadata field catalog provider_id mismatch")
    expected_extra_schema: dict[str, pl.DataType] = {}
    for entry in catalog:
        if entry["in_extra"]:
            _, resolved_dt = parse_polars_dtype(entry["dtype"])
            expected_extra_schema[str(entry["column"])] = resolved_dt
    expected_columns = [*CORE_METADATA_STORAGE_COLUMNS, *expected_extra_schema.keys()]
    if table.columns != expected_columns:
        raise FatalContractError(
            f"Packaged v4 station metadata columns mismatch: expected {expected_columns}, got {table.columns}"
        )
    expected_schema: dict[str, pl.DataType] = {
        **CORE_METADATA_STORAGE_SCHEMA,
        **expected_extra_schema,
    }
    for col_name, expected_dtype in expected_schema.items():
        if table.schema[col_name] != expected_dtype:
            raise FatalContractError(
                f"Packaged v4 station metadata column {col_name!r} has dtype {table.schema[col_name]}, expected {expected_dtype}"
            )
    if table.height:
        if table["provider_id"].null_count() > 0 or set(table["provider_id"].to_list()) != {provider_id}:
            raise FatalContractError("Packaged v4 station metadata has invalid provider_id values")
        if (
            table["station_id"].null_count() > 0
            or (table["station_id"] == "").any()
            or table["station_id"].n_unique() != table.height
        ):
            raise FatalContractError("Packaged v4 station metadata has invalid or duplicate station_id values")
    if expected_stations is not None:
        required_keys = expected_stations.select("provider_id", "station_id").unique()
        if required_keys.height:
            missing = required_keys.join(
                table.select("provider_id", "station_id"), on=["provider_id", "station_id"], how="anti"
            )
            if missing.height:
                raise FatalContractError("Selected station is absent from packaged station metadata")
        if exact_stations and table.height != required_keys.height:
            raise FatalContractError("Packaged v4 station metadata contains identities outside the canonical catalogue")
        if exact_stations and table.height:
            extra = table.select("provider_id", "station_id").join(
                required_keys, on=["provider_id", "station_id"], how="anti"
            )
            if extra.height:
                raise FatalContractError(
                    "Packaged v4 station metadata contains identities outside the canonical catalogue"
                )
    return table


def assemble_core_metadata_frame(
    selected_keys: pl.DataFrame,
    storage_frame: pl.DataFrame,
    locations: pl.DataFrame,
    *,
    extra_columns: Sequence[str] = (),
) -> pl.DataFrame:
    """Join canonical geometry and selected v4 metadata columns in deterministic schema order."""
    keys = selected_keys.select("provider_id", "station_id").unique().sort("provider_id", "station_id")
    if keys.is_empty():
        if not extra_columns:
            return empty_core_metadata_frame()
        extra_schema = {col: storage_frame.schema[col] for col in extra_columns}
        return pl.DataFrame(schema={**dict(CORE_METADATA_SCHEMA.items()), **extra_schema})

    if locations.height:
        loc = (
            locations.select("provider_id", "station_id", "latitude", "longitude", "crs")
            .unique(subset=["provider_id", "station_id"], keep="last")
            .with_columns(
                pl.col("latitude").cast(pl.Float64),
                pl.col("longitude").cast(pl.Float64),
                pl.col("crs").cast(pl.String),
            )
        )
    else:
        loc = pl.DataFrame(
            schema={
                "provider_id": pl.String,
                "station_id": pl.String,
                "latitude": pl.Float64,
                "longitude": pl.Float64,
                "crs": pl.String,
            }
        )

    cols_to_join = [*CORE_METADATA_STORAGE_COLUMNS, *extra_columns]
    meta = storage_frame.select(cols_to_join)
    joined = keys.join(meta, on=["provider_id", "station_id"], how="left", maintain_order="left").join(
        loc, on=["provider_id", "station_id"], how="left", maintain_order="left"
    )
    ordered = [*CORE_METADATA_SCHEMA.names(), *extra_columns]
    return joined.select(ordered)
