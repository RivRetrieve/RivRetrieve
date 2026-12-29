"""Scoped v4 station metadata projection for Germany (Bavaria) LfU GKD Bayern (``de_bayern``)."""

from __future__ import annotations

from typing import Any

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import (
    merge_scoped_station_metadata,
    scope_native_station_metadata,
)
from rivretrieve._internal.issues import FatalContractError

from .origins import (
    HYDROMETRIC_METADATA_FIELDS,
    MAP_POINTER_METADATA_FIELDS,
    SHARED_STAMMDATEN_METADATA_FIELDS,
    WT_ONLY_METADATA_FIELDS,
)
from .plugin import PROVIDER_ID


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project GKD Bayern v4 station metadata across map-pointer, hydrometric, and WT-only scopes."""
    scoped = scope_native_station_metadata(
        str(PROVIDER_ID),
        native,
        stations,
        native_key="station_id",
        required_columns=("stammdaten_source",),
    )

    invalid_sources = set(scoped["stammdaten_source"].to_list()) - {"w", "q", "wt"}
    if invalid_sources:
        raise FatalContractError(f"Unexpected GKD Bayern stammdaten_source values: {sorted(invalid_sources)!r}")

    all_native = NativeTable(scoped)
    hydro_native = NativeTable(scoped.filter(pl.col("stammdaten_source") != "wt"))
    wt_only_native = NativeTable(scoped.filter(pl.col("stammdaten_source") == "wt"))
    origin = Field(NativeColumn("station_id"))

    return merge_scoped_station_metadata(
        str(PROVIDER_ID),
        stations,
        (
            ("gkd_map_pointer", all_native, origin, MAP_POINTER_METADATA_FIELDS),
            ("gkd_stammdaten", all_native, origin, SHARED_STAMMDATEN_METADATA_FIELDS),
            ("gkd_stammdaten_hydrometric", hydro_native, origin, HYDROMETRIC_METADATA_FIELDS),
            ("gkd_stammdaten_wassertemperatur", wt_only_native, origin, WT_ONLY_METADATA_FIELDS),
        ),
        include_source_scopes=True,
    )
