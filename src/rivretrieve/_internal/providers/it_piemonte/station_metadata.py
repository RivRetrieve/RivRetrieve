"""Scoped station metadata projection for Italy (Piedmont) ARPA Piemonte (``it_piemonte``)."""

from __future__ import annotations

from typing import Any

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import merge_scoped_station_metadata
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.it_piemonte.origins import (
    FLORA_METADATA_FIELDS,
    METEOIDRO_METADATA_FIELDS,
    RISCHI_NATURALI_METADATA_FIELDS,
)


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project verbatim scoped station metadata across MeteoIdro, Rischi Naturali, and FLORA."""
    if stations.schema.get("station_id") != pl.String or (
        "provider_id" in stations.columns
        and stations.filter(pl.col("provider_id").is_null() | (pl.col("provider_id") != "it_piemonte")).height
    ):
        raise FatalContractError("it_piemonte station metadata requires canonical it_piemonte station identities")
    identities = stations["station_id"].to_list()
    if any(not item for item in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("it_piemonte station metadata has invalid or duplicate canonical identities")
    required = {"station_id", "source_registry", "flora_comune"}
    if not required <= set(native.data.columns):
        raise FatalContractError("it_piemonte native table lacks required scoped registry columns")

    scoped = native.data.join(stations.select("station_id"), on="station_id", how="semi")
    if scoped.height != stations.height:
        raise FatalContractError("Canonical it_piemonte station has no native metadata identity")

    valid_registries = ["meteoidro", "rischi_naturali", "flora"]
    if scoped.filter(~pl.col("source_registry").is_in(valid_registries)).height:
        raise FatalContractError("it_piemonte native table contains an unsupported source_registry")

    meteoidro_native = NativeTable(scoped.filter(pl.col("source_registry") == "meteoidro"))
    rt_native = NativeTable(scoped.filter(pl.col("source_registry") == "rischi_naturali"))
    flora_frame = scoped.filter(pl.col("source_registry") == "flora").drop("comune").rename({"flora_comune": "comune"})
    flora_native = NativeTable(flora_frame)
    origin = Field(NativeColumn("station_id"))

    return merge_scoped_station_metadata(
        "it_piemonte",
        stations,
        (
            ("meteoidro", meteoidro_native, origin, METEOIDRO_METADATA_FIELDS),
            ("rischi_naturali", rt_native, origin, RISCHI_NATURALI_METADATA_FIELDS),
            ("flora", flora_native, origin, FLORA_METADATA_FIELDS),
        ),
        include_source_scopes=True,
    )
