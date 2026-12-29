"""Endpoint-scoped eHYD station metadata projection."""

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

from .origins import OWF_METADATA_FIELDS, PEGEL_AKTUELL_METADATA_FIELDS
from .plugin import PROVIDER_ID


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project verified owf and Pegel Aktuell attributes without turning union padding into source_null.

    Stations absent from ``owf`` omit the ``messstellen_owf`` and ``owf_stammdaten``
    scopes in ``source_scopes``. All stations leave ``elevation_m`` null because
    Stammdaten ``Pegelnullpunkt`` is a multi-row temporal datum history and ``mpua04``
    lacks an independently declared unit or vertical datum.
    """
    scoped = scope_native_station_metadata(
        str(PROVIDER_ID),
        native,
        stations,
        native_key="hzbnr",
        required_columns=("in_owf", "in_pegel_aktuell"),
    )
    if scoped.filter(~(pl.col("in_owf") | pl.col("in_pegel_aktuell"))).height:
        raise FatalContractError("eHYD station must belong to at least one selected registry")

    owf_native = NativeTable(scoped.filter(pl.col("in_owf")))
    pa_native = NativeTable(scoped.filter(pl.col("in_pegel_aktuell")))
    origin = Field(NativeColumn("hzbnr"))
    messstellen_fields = tuple(field for field in OWF_METADATA_FIELDS if field.source_scope == "messstellen_owf")
    stammdaten_fields = tuple(field for field in OWF_METADATA_FIELDS if field.source_scope == "owf_stammdaten")

    return merge_scoped_station_metadata(
        str(PROVIDER_ID),
        stations,
        (
            ("messstellen_owf", owf_native, origin, messstellen_fields),
            ("owf_stammdaten", owf_native, origin, stammdaten_fields),
            ("pegel_aktuell", pa_native, origin, PEGEL_AKTUELL_METADATA_FIELDS),
        ),
        include_source_scopes=True,
    )
