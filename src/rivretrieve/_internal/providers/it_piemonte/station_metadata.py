"""Scoped station metadata projection for Italy (Piedmont) ARPA Piemonte (``it_piemonte``)."""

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
    FLORA_METADATA_FIELDS,
    METEOIDRO_METADATA_FIELDS,
    RISCHI_NATURALI_METADATA_FIELDS,
)
from .plugin import PROVIDER_ID


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project verbatim scoped station metadata across MeteoIdro, Rischi Naturali, and FLORA."""
    scoped = scope_native_station_metadata(
        str(PROVIDER_ID),
        native,
        stations,
        native_key="station_id",
        required_columns=("source_registry", "flora_comune"),
    )

    valid_registries = ["meteoidro", "rischi_naturali", "flora"]
    if scoped.filter(~pl.col("source_registry").is_in(valid_registries)).height:
        raise FatalContractError(f"{PROVIDER_ID} native table contains an unsupported source_registry")

    meteoidro_native = NativeTable(scoped.filter(pl.col("source_registry") == "meteoidro"))
    rt_native = NativeTable(scoped.filter(pl.col("source_registry") == "rischi_naturali"))
    flora_frame = scoped.filter(pl.col("source_registry") == "flora").drop("comune").rename({"flora_comune": "comune"})
    flora_native = NativeTable(flora_frame)
    origin = Field(NativeColumn("station_id"))

    return merge_scoped_station_metadata(
        str(PROVIDER_ID),
        stations,
        (
            ("meteoidro", meteoidro_native, origin, METEOIDRO_METADATA_FIELDS),
            ("rischi_naturali", rt_native, origin, RISCHI_NATURALI_METADATA_FIELDS),
            ("flora", flora_native, origin, FLORA_METADATA_FIELDS),
        ),
        include_source_scopes=True,
    )
