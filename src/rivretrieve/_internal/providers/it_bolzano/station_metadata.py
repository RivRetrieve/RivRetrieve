"""Scoped station metadata projection for South Tyrol (``it_bolzano``)."""

from __future__ import annotations

from typing import Any

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import merge_scoped_station_metadata
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.it_bolzano.origins import (
    V1_STATIONS_METADATA_FIELDS,
    WFS_GAUGING_STATIONS_METADATA_FIELDS,
)


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project active v1/stations and retired WFS GaugingStations metadata with explicit source_scopes."""
    if stations.schema.get("station_id") != pl.String or (
        "provider_id" in stations.columns
        and stations.filter(pl.col("provider_id").is_null() | (pl.col("provider_id") != "it_bolzano")).height
    ):
        raise FatalContractError("it_bolzano station metadata requires canonical it_bolzano station identities")
    identities = stations["station_id"].to_list()
    if any(not item for item in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("it_bolzano station metadata has invalid or duplicate canonical identities")
    if "source_register" not in native.data.columns or "station_id" not in native.data.columns:
        raise FatalContractError("it_bolzano native table lacks station_id or source_register")

    scoped = native.data.join(stations.select("station_id"), on="station_id", how="semi")
    if scoped.height != stations.height:
        raise FatalContractError("Canonical it_bolzano station has no native metadata identity")

    invalid_registers = scoped.filter(~pl.col("source_register").is_in(["v1_stations", "wfs_gauging_stations"]))
    if invalid_registers.height:
        raise FatalContractError("it_bolzano native table contains an unsupported source_register")

    active_native = NativeTable(scoped.filter(pl.col("source_register") == "v1_stations"))
    retired_native = NativeTable(scoped.filter(pl.col("source_register") == "wfs_gauging_stations"))
    origin = Field(NativeColumn("station_id"))

    return merge_scoped_station_metadata(
        "it_bolzano",
        stations,
        (
            ("v1_stations", active_native, origin, V1_STATIONS_METADATA_FIELDS),
            ("wfs_gauging_stations", retired_native, origin, WFS_GAUGING_STATIONS_METADATA_FIELDS),
        ),
        include_source_scopes=True,
    )
