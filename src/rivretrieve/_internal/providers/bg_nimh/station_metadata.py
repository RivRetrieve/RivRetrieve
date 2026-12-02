"""Shared station metadata projection for Bulgaria NIMH."""

from __future__ import annotations

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata
from rivretrieve._internal.providers.bg_nimh.origins import STATION_METADATA_FIELDS


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> pl.DataFrame:
    """Project reviewed NIMH station names and river names from the 2025 Hydrometric Register."""
    return build_station_metadata(
        "bg_nimh", native, stations, Field(NativeColumn("station_id")), STATION_METADATA_FIELDS
    )
