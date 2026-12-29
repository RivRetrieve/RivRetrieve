"""Scoped station metadata projection for South Tyrol (``it_bolzano``)."""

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
    V1_STATIONS_METADATA_FIELDS,
    WFS_GAUGING_STATIONS_METADATA_FIELDS,
)
from .plugin import PROVIDER_ID


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project active v1/stations and retired WFS GaugingStations metadata with explicit source_scopes."""
    scoped = scope_native_station_metadata(
        str(PROVIDER_ID),
        native,
        stations,
        native_key="station_id",
        required_columns=("source_register",),
    )

    invalid_registers = scoped.filter(~pl.col("source_register").is_in(["v1_stations", "wfs_gauging_stations"]))
    if invalid_registers.height:
        raise FatalContractError(f"{PROVIDER_ID} native table contains an unsupported source_register")

    active_native = NativeTable(scoped.filter(pl.col("source_register") == "v1_stations"))
    retired_native = NativeTable(scoped.filter(pl.col("source_register") == "wfs_gauging_stations"))
    origin = Field(NativeColumn("station_id"))

    return merge_scoped_station_metadata(
        str(PROVIDER_ID),
        stations,
        (
            ("v1_stations", active_native, origin, V1_STATIONS_METADATA_FIELDS),
            ("wfs_gauging_stations", retired_native, origin, WFS_GAUGING_STATIONS_METADATA_FIELDS),
        ),
        include_source_scopes=True,
    )
