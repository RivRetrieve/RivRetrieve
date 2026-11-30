"""Source-scoped Italy (Emilia-Romagna) ARPAE-SIMC station metadata projection."""

from __future__ import annotations

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.it_arpae.origins import PROVIDER_ID, STATION_METADATA_FIELDS
from rivretrieve._internal.station_metadata import source_metadata_frame


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> pl.DataFrame:
    """Project verified ARPAE-SIMC station name, subbasin water-body name, and elevation (m)."""
    if stations.schema.get("station_id") != pl.String or (
        "provider_id" in stations.columns
        and stations.filter(pl.col("provider_id").is_null() | (pl.col("provider_id") != PROVIDER_ID)).height
    ):
        raise FatalContractError("it_arpae station metadata requires canonical it_arpae station identities")
    identities = stations["station_id"].to_list()
    if any(not item for item in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("it_arpae station metadata has invalid or duplicate canonical identities")
    origin = Field(NativeColumn("station_id"))
    projected = build_station_metadata(PROVIDER_ID, native, stations, origin, STATION_METADATA_FIELDS)
    keys = pl.DataFrame(
        {"provider_id": [PROVIDER_ID] * len(identities), "station_id": identities},
        schema={"provider_id": pl.String, "station_id": pl.String},
    )
    return source_metadata_frame(keys, projected)


__all__ = ["project_station_metadata"]
