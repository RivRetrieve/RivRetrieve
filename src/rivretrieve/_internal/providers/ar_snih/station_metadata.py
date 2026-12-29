"""Scoped v4 station metadata projection for Argentina SSRH SNIH (``ar_snih``)."""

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
    FILTROS_JS_PROVINCIAS_METADATA_FIELDS,
    LEER_ESTACIONES_METADATA_FIELDS,
    LEER_LISTA_CUENCAS_METADATA_FIELDS,
    LEER_LISTA_REDES_METADATA_FIELDS,
    LEER_LISTA_SISTEMAS_METADATA_FIELDS,
)
from .plugin import PROVIDER_ID


def _lookup_scope_table(scoped: pl.DataFrame, column: str, target_name: str) -> NativeTable:
    if column not in scoped.columns:
        raise FatalContractError(f"{PROVIDER_ID} native table lacks lookup column {column!r}")
    return NativeTable(scoped.select("station_id", pl.col(column).alias(target_name), "retrieved_at"))


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project SNIH station attributes and official lookup labels into v4 wide metadata."""
    scoped = scope_native_station_metadata(str(PROVIDER_ID), native, stations, native_key="station_id")

    origin = Field(NativeColumn("station_id"))
    estaciones_native = NativeTable(scoped)
    redes_native = _lookup_scope_table(scoped, "snih_leer_lista_redes.Descripcion", "Descripcion")
    sistemas_native = _lookup_scope_table(scoped, "snih_leer_lista_sistemas.Descripcion", "Descripcion")
    cuencas_native = _lookup_scope_table(scoped, "snih_leer_lista_cuencas.Nombre", "Nombre")
    provincias_native = _lookup_scope_table(scoped, "snih_filtros_js_provincias.Nombre", "Nombre")

    return merge_scoped_station_metadata(
        str(PROVIDER_ID),
        stations,
        (
            ("snih_leer_estaciones", estaciones_native, origin, LEER_ESTACIONES_METADATA_FIELDS),
            ("snih_leer_lista_redes", redes_native, origin, LEER_LISTA_REDES_METADATA_FIELDS),
            ("snih_leer_lista_sistemas", sistemas_native, origin, LEER_LISTA_SISTEMAS_METADATA_FIELDS),
            ("snih_leer_lista_cuencas", cuencas_native, origin, LEER_LISTA_CUENCAS_METADATA_FIELDS),
            ("snih_filtros_js_provincias", provincias_native, origin, FILTROS_JS_PROVINCIAS_METADATA_FIELDS),
        ),
        include_source_scopes=False,
    )
