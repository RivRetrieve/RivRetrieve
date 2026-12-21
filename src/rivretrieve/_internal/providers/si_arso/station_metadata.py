"""Source-scoped Slovenia ARSO station metadata projection."""

from __future__ import annotations

from typing import Any

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import merge_scoped_station_metadata
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.si_arso.origins import (
    DROPDOWN_METADATA_FIELDS,
    Q_STATS_METADATA_FIELDS,
    SPISEK_METADATA_FIELDS,
)


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project verified ARSO station attributes across ``Spisek``, ``Q_stats``, and dropdown partitions.

    Stations in ``Spisek vodomernih postaj_okt2019.xlsx`` (617 of 619) expose
    ``VODOMERNA POSTAJA``, ``VODOTOK``, and ``ZALEDJE - F (km2)`` (preserving documented
    indeterminable-catchment codes ``88888.88`` and ``99999.99`` verbatim). Station
    ``2070`` (absent from ``Spisek``, rescued from ``Q2000_obdobne_stat.xlsx``)
    exposes ``Postaja``, ``Vodotok``, and ``F (km2)``. Legacy station ``6310``
    (absent from both ``Spisek`` and ``Q6000``) exposes dropdown ``dropdown_postaja``
    and ``dropdown_vodotok`` and omits drainage-area scopes. All stations leave
    ``elevation_m`` null because ARSO ``KOTA "0"`` mixes gauge-zero epochs (with
    unspecified inland vertical datum) and relative/ground elevations.
    """
    if stations.schema.get("station_id") != pl.String or (
        "provider_id" in stations.columns
        and stations.filter(pl.col("provider_id").is_null() | (pl.col("provider_id") != "si_arso")).height
    ):
        raise FatalContractError("si_arso station metadata requires canonical si_arso station identities")
    identities = stations["station_id"].to_list()
    if any(not item for item in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("si_arso station metadata has invalid or duplicate canonical identities")
    required_cols = {"sifra", "in_spisek", "in_q_stats"}
    if not required_cols <= set(native.data.columns):
        raise FatalContractError("si_arso native table lacks source-membership flags")

    scoped = native.data.join(stations.select(pl.col("station_id").alias("sifra")), on="sifra", how="semi")
    if scoped.height != stations.height:
        raise FatalContractError("Canonical si_arso station has no native metadata identity")

    spisek_native = NativeTable(scoped.filter(pl.col("in_spisek")))
    q_only_native = NativeTable(scoped.filter(~pl.col("in_spisek") & pl.col("in_q_stats")))
    dd_only_native = NativeTable(scoped.filter(~pl.col("in_spisek") & ~pl.col("in_q_stats")))
    origin = Field(NativeColumn("sifra"))

    return merge_scoped_station_metadata(
        "si_arso",
        stations,
        (
            ("spisek_vodomernih_postaj", spisek_native, origin, SPISEK_METADATA_FIELDS),
            ("q_obdobne_stat", q_only_native, origin, Q_STATS_METADATA_FIELDS),
            ("pov_arhiv_dropdown", dd_only_native, origin, DROPDOWN_METADATA_FIELDS),
        ),
        include_source_scopes=True,
    )
