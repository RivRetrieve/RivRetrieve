"""Hydrology API station metadata projection that keeps multi-valued names unpublished."""

from __future__ import annotations

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata, merge_scoped_metadata
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.uk_ea.origins import STATION_METADATA_FIELDS

#: Native count of published values for each name field, as read from the listing.
PUBLISHED_VALUE_COUNTS = {
    "station_name": "label_published_count",
    "water_body_name": "riverName_published_count",
}


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> pl.DataFrame:
    """Project listing metadata, publishing no value where a station gives several names.

    The shared projection holds one native string per station and field. A station
    that publishes two or more ``label`` or ``riverName`` values receives
    ``no_metadata`` for that role, never a chosen, joined or encoded value and never
    ``source_null``. A station that publishes no value keeps ``source_null``.
    """
    missing = {"notation", *PUBLISHED_VALUE_COUNTS.values()} - set(native.data.columns)
    if missing:
        raise FatalContractError("uk_ea native table lacks published-value counts for station names")
    metadata = build_station_metadata(
        "uk_ea", native, stations, Field(NativeColumn("notation")), STATION_METADATA_FIELDS
    )
    for role, count_column in PUBLISHED_VALUE_COUNTS.items():
        field = next(field.source_field for field in STATION_METADATA_FIELDS if field.attribute_role == role)
        counts = native.data.select("notation", field, count_column)
        if counts.filter((pl.col(count_column) == 1) != pl.col(field).is_not_null()).height:
            raise FatalContractError(f"uk_ea native {field} disagrees with its published-value count")
        withheld = counts.filter(pl.col(count_column) > 1)["notation"]
        metadata = metadata.filter(
            ~((pl.col("attribute_role") == role) & pl.col("station_id").is_in(withheld.to_list()))
        )
    return merge_scoped_metadata("uk_ea", stations, (metadata,))
