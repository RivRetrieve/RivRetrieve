"""Project station metadata within its approved issuing-agency scope."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import RETRIEVED_AT_DTYPE, NativeTable
from rivretrieve._internal.catalogues.station_metadata import (
    StationMetadataField,
    merge_scoped_station_metadata,
)
from rivretrieve._internal.issues import FatalContractError

MODERN_SCOPE = "monitoring_locations"
LEGACY_SITEFILE_SCOPE = "legacy_sitefile"
LEGACY_SITEFILE_USGS_SCOPE = "legacy_sitefile_usgs"


def _agreed_scope_table(
    selected: pl.DataFrame,
    scope_fields: tuple[StationMetadataField, ...],
) -> NativeTable:
    schema: dict[str, pl.DataType] = {"station_id": pl.String(), "retrieved_at": RETRIEVED_AT_DTYPE}
    for field in scope_fields:
        schema[field.source_field] = field.polars_dtype
        if field.datum_field is not None:
            assert field.datum_polars_dtype is not None
            schema[field.datum_field] = field.datum_polars_dtype

    agreed_frames: list[pl.DataFrame] = []
    agreed_station_ids: set[str] = set()
    for field in scope_fields:
        alternatives = _field_alternatives(selected, field)
        unique_ids = alternatives.group_by("station_id").len().filter(pl.col("len") == 1).select("station_id")
        agreed = alternatives.join(unique_ids, on="station_id", how="semi")
        agreed_frames.append(agreed)
        agreed_station_ids.update(agreed["station_id"].to_list())

    if not agreed_station_ids:
        return NativeTable(pl.DataFrame(schema=schema))

    retrieved_at = selected["retrieved_at"][0] if selected.height else datetime(1970, 1, 1, tzinfo=UTC)
    combined = pl.DataFrame({"station_id": sorted(agreed_station_ids)}, schema={"station_id": pl.String}).with_columns(
        pl.lit(retrieved_at).cast(RETRIEVED_AT_DTYPE).alias("retrieved_at")
    )
    for agreed in agreed_frames:
        combined = combined.join(agreed, on="station_id", how="left")
    return NativeTable(combined.select(list(schema)).cast(pl.Schema(schema)))


def project_modern_station_metadata(
    modern_native: NativeTable,
    legacy_native: NativeTable,
    stations: pl.DataFrame,
    fields: tuple[StationMetadataField, ...],
) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project modern names with legacy quantities for matching agency and number.

    Canonical station IDs retain baseline identities and distinguish agency collisions.
    Legacy drainage areas require an exact agency-and-number match; elevations
    additionally require USGS issuance. Modern null names remain null even when a
    legacy name exists. Conflicting legacy fields are omitted; exact agreements
    remain exposed. Elevation requires agreement on both altitude and datum.
    Source strings are compared without normalization.
    """
    allowed_scopes = {MODERN_SCOPE, LEGACY_SITEFILE_SCOPE, LEGACY_SITEFILE_USGS_SCOPE}
    if any(field.source_scope not in allowed_scopes for field in fields):
        raise FatalContractError("USGS station metadata requires explicit approved source scopes")

    matched = legacy_native.data.join(
        modern_native.data.select("agency_code", "monitoring_location_number", "station_id"),
        left_on=["agency_cd", "site_no"],
        right_on=["agency_code", "monitoring_location_number"],
        how="inner",
        validate="m:1",
    )
    origin = Field(NativeColumn("station_id"))
    scoped_sources: list[tuple[str, NativeTable, Field, tuple[StationMetadataField, ...]]] = []

    modern_fields = tuple(field for field in fields if field.source_scope == MODERN_SCOPE)
    if modern_fields:
        scoped_sources.append((MODERN_SCOPE, modern_native, origin, modern_fields))

    legacy_fields = tuple(field for field in fields if field.source_scope == LEGACY_SITEFILE_SCOPE)
    if legacy_fields:
        scoped_sources.append(
            (LEGACY_SITEFILE_SCOPE, _agreed_scope_table(matched, legacy_fields), origin, legacy_fields)
        )

    usgs_fields = tuple(field for field in fields if field.source_scope == LEGACY_SITEFILE_USGS_SCOPE)
    if usgs_fields:
        usgs_matched = matched.filter(pl.col("agency_cd") == "USGS")
        scoped_sources.append(
            (LEGACY_SITEFILE_USGS_SCOPE, _agreed_scope_table(usgs_matched, usgs_fields), origin, usgs_fields)
        )

    return merge_scoped_station_metadata("usgs_nwis", stations, scoped_sources, include_source_scopes=True)


def _field_alternatives(matched: pl.DataFrame, field: StationMetadataField) -> pl.DataFrame:
    columns = list(
        dict.fromkeys(["station_id", field.source_field, *([field.datum_field] if field.datum_field else [])])
    )
    return matched.select(columns).unique()


def legacy_metadata_conflicts(
    modern_native: NativeTable,
    legacy_native: NativeTable,
    fields: tuple[StationMetadataField, ...],
) -> tuple[tuple[str, str], ...]:
    """Identify omitted quantity fields, including disagreeing elevation datums."""
    matched = legacy_native.data.join(
        modern_native.data.select("agency_code", "monitoring_location_number", "station_id"),
        left_on=["agency_cd", "site_no"],
        right_on=["agency_code", "monitoring_location_number"],
        how="inner",
        validate="m:1",
    )
    conflicts = []
    for field in fields:
        if field.source_scope not in (LEGACY_SITEFILE_SCOPE, LEGACY_SITEFILE_USGS_SCOPE):
            continue
        selected = (
            matched.filter(pl.col("agency_cd") == "USGS")
            if field.source_scope == LEGACY_SITEFILE_USGS_SCOPE
            else matched
        )
        counts = _field_alternatives(selected, field).group_by("station_id").len()
        conflicts.extend((station, field.source_field) for station in counts.filter(pl.col("len") > 1)["station_id"])
    return tuple(sorted(conflicts))
