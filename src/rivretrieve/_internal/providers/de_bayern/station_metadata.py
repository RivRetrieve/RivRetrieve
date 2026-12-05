"""Hydrometric vs. water-temperature-only station metadata projection for ``de_bayern``."""

from __future__ import annotations

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_bayern.origins import (
    HYDROMETRIC_METADATA_FIELDS,
    WT_ONLY_METADATA_FIELDS,
)
from rivretrieve._internal.station_metadata import SOURCE_METADATA_SCHEMA, source_metadata_frame


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> pl.DataFrame:
    """Project GKD Bayern station metadata while keeping WT-only gauges distinct from hydrometric ones.

    Hydrometric gauges (``stammdaten_source`` in ``{"wasserstand", "abfluss"}``) expose
    ``station_name``, ``water_body_name``, ``drainage_area``, and ``elevation``
    (``Pegelnullpunktshöhe`` with verbatim datum label; ``--`` becomes ``source_null``).
    Water-temperature-only gauges (``stammdaten_source == "wt"``) expose ``station_name`` and
    ``water_body_name`` only, emitting ``no_metadata`` for ``drainage_area`` and ``elevation``
    so ground elevation (``Geländehöhe``) is never mixed with gauge-zero height.
    """
    if stations.schema.get("station_id") != pl.String or (
        "provider_id" in stations.columns
        and stations.filter(pl.col("provider_id").is_null() | (pl.col("provider_id") != "de_bayern")).height
    ):
        raise FatalContractError("GKD Bayern station metadata requires canonical de_bayern station identities")
    identities = stations["station_id"].to_list()
    if any(not item for item in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("GKD Bayern station metadata has invalid or duplicate canonical identities")
    required_cols = {"station_id", "stammdaten_source"}
    if not required_cols <= set(native.data.columns):
        raise FatalContractError("GKD Bayern native table lacks required station_id / stammdaten_source columns")

    scoped = native.data.join(stations.select("station_id"), on="station_id", how="semi")
    if scoped.height != stations.height:
        raise FatalContractError("Canonical GKD Bayern station has no native metadata identity")

    invalid_sources = set(scoped["stammdaten_source"].to_list()) - {"w", "q", "wt"}
    if invalid_sources:
        raise FatalContractError(f"Unexpected GKD Bayern stammdaten_source values: {sorted(invalid_sources)!r}")

    hydro_ids = scoped.filter(pl.col("stammdaten_source") != "wt").select("station_id")
    wt_only_ids = scoped.filter(pl.col("stammdaten_source") == "wt").select("station_id")
    hydro_stations = stations.join(hydro_ids, on="station_id", how="semi")
    wt_only_stations = stations.join(wt_only_ids, on="station_id", how="semi")

    origin = Field(NativeColumn("station_id"))
    hydro_meta = (
        build_station_metadata("de_bayern", native, hydro_stations, origin, HYDROMETRIC_METADATA_FIELDS)
        if hydro_stations.height
        else pl.DataFrame(schema=SOURCE_METADATA_SCHEMA)
    )
    wt_only_meta = (
        build_station_metadata("de_bayern", native, wt_only_stations, origin, WT_ONLY_METADATA_FIELDS)
        if wt_only_stations.height
        else pl.DataFrame(schema=SOURCE_METADATA_SCHEMA)
    )
    combined = pl.concat([hydro_meta, wt_only_meta])
    keys = pl.DataFrame(
        {"provider_id": ["de_bayern"] * len(identities), "station_id": identities},
        schema={"provider_id": pl.String, "station_id": pl.String},
    )
    return source_metadata_frame(keys, combined)
