"""Scoped v4 station metadata projection for Argentina SSRH SNIH (``ar_snih``)."""

from __future__ import annotations

from typing import Any

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import merge_scoped_station_metadata
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.ar_snih.origins import (
    FILTROS_JS_PROVINCIAS_METADATA_FIELDS,
    LEER_ESTACIONES_METADATA_FIELDS,
    LEER_LISTA_CUENCAS_METADATA_FIELDS,
    LEER_LISTA_REDES_METADATA_FIELDS,
    LEER_LISTA_SISTEMAS_METADATA_FIELDS,
)


def _lookup_scope_table(scoped: pl.DataFrame, column: str, target_name: str) -> NativeTable:
    if column not in scoped.columns:
        raise FatalContractError(f"ar_snih native table lacks lookup column {column!r}")
    return NativeTable(scoped.select("station_id", pl.col(column).alias(target_name), "retrieved_at"))


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project SNIH station attributes and official lookup labels into v4 wide metadata."""
    if stations.schema.get("station_id") != pl.String or (
        "provider_id" in stations.columns
        and stations.filter(pl.col("provider_id").is_null() | (pl.col("provider_id") != "ar_snih")).height
    ):
        raise FatalContractError("ar_snih station metadata requires canonical ar_snih station identities")
    identities = stations["station_id"].to_list()
    if any(not item for item in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("ar_snih station metadata has invalid or duplicate canonical identities")
    if "station_id" not in native.data.columns:
        raise FatalContractError("ar_snih native table lacks station_id")

    scoped = native.data.join(stations.select("station_id"), on="station_id", how="semi")
    if scoped.height != stations.height:
        raise FatalContractError("Canonical ar_snih station has no native metadata identity")

    origin = Field(NativeColumn("station_id"))
    estaciones_native = NativeTable(scoped)
    redes_native = _lookup_scope_table(scoped, "snih_leer_lista_redes.Descripcion", "Descripcion")
    sistemas_native = _lookup_scope_table(scoped, "snih_leer_lista_sistemas.Descripcion", "Descripcion")
    cuencas_native = _lookup_scope_table(scoped, "snih_leer_lista_cuencas.Nombre", "Nombre")
    provincias_native = _lookup_scope_table(scoped, "snih_filtros_js_provincias.Nombre", "Nombre")

    return merge_scoped_station_metadata(
        "ar_snih",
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
