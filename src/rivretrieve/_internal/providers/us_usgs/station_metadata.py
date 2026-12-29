"""Project USGS Water Data OGC monitoring-locations station metadata."""

from __future__ import annotations

from typing import Any

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField, build_station_metadata_v4
from rivretrieve._internal.issues import FatalContractError

from .plugin import PROVIDER_ID


def project_modern_station_metadata(
    modern_native: NativeTable,
    stations: pl.DataFrame,
    fields: tuple[StationMetadataField, ...],
) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project curated USGS OGC monitoring-locations metadata for USGS-operated gauges."""
    if any(field.source_scope is not None for field in fields):
        raise FatalContractError("USGS modern station metadata uses single-scope monitoring-locations fields")
    if "agency_code" not in modern_native.data.columns:
        raise FatalContractError("USGS modern station native table requires agency_code")
    matched = modern_native.data.join(stations.select("station_id"), on="station_id", how="semi")
    if matched.filter(pl.col("agency_code").is_null() | (pl.col("agency_code") != "USGS")).height:
        raise FatalContractError("USGS modern station metadata permits only USGS agency_code records")
    return build_station_metadata_v4(
        str(PROVIDER_ID), modern_native, stations, Field(NativeColumn("station_id")), fields
    )
