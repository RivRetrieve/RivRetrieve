"""Source-scoped Bavaria LfU GKD Bayern (``de_bayern``) station metadata projection."""

from __future__ import annotations

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_bayern.origins import (
    HYDROMETRIC_METADATA_FIELDS,
    PROVIDER_ID,
    WT_ONLY_METADATA_FIELDS,
)
from rivretrieve._internal.station_metadata import SOURCE_METADATA_SCHEMA, source_metadata_frame


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> pl.DataFrame:
    """Project verified GKD Bayern station attributes across hydrometric and WT-only Stammdaten partitions.

    Stations with an admitted ``wasserstand`` or ``abfluss`` series (``has_hydrometric_stammdaten == True``)
    expose ``station_name``, ``water_body``, ``drainage_area_km2`` (``Einzugsgebiet`` in ``km2``; ``--``
    preserved as ``source_null``), and ``gauge_zero_m`` + ``gauge_zero_unit`` (``Pegelnullpunktshöhe`` in
    ``m``; ``--`` preserved as ``source_null``). Water-temperature-only stations
    (``has_hydrometric_stammdaten == False``) expose ``station_name`` and ``water_body`` only, receiving
    ``no_metadata`` for ``drainage_area`` and ``elevation`` because temperature Stammdaten pages omit
    ``Einzugsgebiet`` and ``Pegelnullpunktshöhe`` (publishing ground ``Geländehöhe`` instead).
    """
    if stations.schema.get("station_id") != pl.String or (
        "provider_id" in stations.columns
        and stations.filter(pl.col("provider_id").is_null() | (pl.col("provider_id") != PROVIDER_ID)).height
    ):
        raise FatalContractError("de_bayern station metadata requires canonical de_bayern station identities")
    identities = stations["station_id"].to_list()
    if any(not item for item in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("de_bayern station metadata has invalid or duplicate canonical identities")
    required_cols = {"station_id", "has_hydrometric_stammdaten"}
    if not required_cols <= set(native.data.columns):
        raise FatalContractError("de_bayern native table lacks source-membership flags")

    scoped = native.data.join(stations.select("station_id"), on="station_id", how="semi")
    if scoped.height != stations.height:
        raise FatalContractError("Canonical de_bayern station has no native metadata identity")

    hydro_ids = scoped.filter(pl.col("has_hydrometric_stammdaten")).select("station_id")
    wt_only_ids = scoped.filter(~pl.col("has_hydrometric_stammdaten")).select("station_id")

    origin = Field(NativeColumn("station_id"))
    frames: list[pl.DataFrame] = []
    for partition_ids, fields in (
        (hydro_ids, HYDROMETRIC_METADATA_FIELDS),
        (wt_only_ids, WT_ONLY_METADATA_FIELDS),
    ):
        part_stations = stations.join(partition_ids, on="station_id", how="semi")
        if part_stations.height:
            frames.append(build_station_metadata(PROVIDER_ID, native, part_stations, origin, fields))

    combined = pl.concat(frames) if frames else pl.DataFrame(schema=SOURCE_METADATA_SCHEMA)
    keys = pl.DataFrame(
        {"provider_id": [PROVIDER_ID] * len(identities), "station_id": identities},
        schema={"provider_id": pl.String, "station_id": pl.String},
    )
    return source_metadata_frame(keys, combined)


__all__ = ["project_station_metadata"]
