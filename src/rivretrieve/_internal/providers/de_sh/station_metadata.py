"""Scoped v4 station metadata projection for Germany (Schleswig-Holstein) LfU SH Pegel (``de_sh``)."""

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
    CKAN_LFU_METADATA_FIELDS,
    LLUR_STAMMDATEN_METADATA_FIELDS,
)
from .plugin import PROVIDER_ID


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project ``de_sh`` v4 station metadata across ``ckan_lfu`` and partial ``llur_stammdaten`` scopes."""
    scoped = scope_native_station_metadata(
        str(PROVIDER_ID),
        native,
        stations,
        native_key="station_id",
        required_columns=("has_llur_stammdaten",),
    )
    if scoped.schema.get("has_llur_stammdaten") != pl.Boolean or scoped["has_llur_stammdaten"].null_count() > 0:
        raise FatalContractError(f"{PROVIDER_ID} has_llur_stammdaten must be a non-null Boolean column")

    all_native = NativeTable(scoped)
    llur_native = NativeTable(scoped.filter(pl.col("has_llur_stammdaten")))
    origin = Field(NativeColumn("station_id"))

    return merge_scoped_station_metadata(
        str(PROVIDER_ID),
        stations,
        (
            ("ckan_lfu", all_native, origin, CKAN_LFU_METADATA_FIELDS),
            ("llur_stammdaten", llur_native, origin, LLUR_STAMMDATEN_METADATA_FIELDS),
        ),
        include_source_scopes=True,
    )
