"""Station metadata for the Panama Canal Authority (``pa_acp``) from its portal and 2024 yearbook."""

from __future__ import annotations

from typing import Any

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import (
    merge_scoped_station_metadata,
    scope_native_station_metadata,
)

from .origins import PORTAL_METADATA_FIELDS, PORTAL_SCOPE, YEARBOOK_METADATA_FIELDS, YEARBOOK_SCOPE
from .plugin import PROVIDER_ID


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Credit portal and yearbook fields to separate scopes; only covered gauges carry the yearbook scope."""
    scoped = scope_native_station_metadata(
        str(PROVIDER_ID),
        native,
        stations,
        native_key="LocationIdentifier",
        required_columns=("in_yearbook_table_16",),
    )
    origin = Field(NativeColumn("LocationIdentifier"))
    return merge_scoped_station_metadata(
        str(PROVIDER_ID),
        stations,
        (
            (PORTAL_SCOPE, NativeTable(scoped), origin, PORTAL_METADATA_FIELDS),
            (
                YEARBOOK_SCOPE,
                NativeTable(scoped.filter(pl.col("in_yearbook_table_16"))),
                origin,
                YEARBOOK_METADATA_FIELDS,
            ),
        ),
    )
