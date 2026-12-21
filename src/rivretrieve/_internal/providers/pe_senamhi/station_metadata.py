"""Exact-identity PHISIS enrichment and shared station metadata projection."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, cast

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import merge_scoped_station_metadata
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.pe_senamhi.origins import STATION_METADATA_FIELDS

DETAIL_FIELDS = ("waterBody", "waterBodyType", "automaticCode", "conventionalCode", "levelType")


def enrich_station_metadata(native: NativeTable, details: Sequence[Mapping[str, object]]) -> NativeTable:
    """Join detail water bodies and relationships only to matching primary codes.

    Registry coordinates, elevations and names remain authoritative. Relationship
    codes are preserved as source facts and do not propagate metadata to other stations.
    """
    rows = []
    identities = set(native.data["stationId"])
    seen = set()
    for payload in details:
        data = payload.get("data")
        if payload.get("status") is not True or not isinstance(data, dict):
            raise FatalContractError("PHISIS detail requires a successful station object")
        data = cast("dict[str, object]", data)
        code = data.get("code")
        if not isinstance(code, str) or code not in identities or code in seen:
            raise FatalContractError("PHISIS detail requires a distinct registry primary identity")
        seen.add(code)
        values = {name: data.get(name) for name in DETAIL_FIELDS}
        if any(value is not None and not isinstance(value, str) for value in values.values()):
            raise FatalContractError("PHISIS descriptive metadata must contain source strings or nulls")
        rows.append({"stationId": code, **values})
    supplementary = pl.DataFrame(rows, schema=pl.Schema(dict.fromkeys(("stationId", *DETAIL_FIELDS), pl.String)))
    return NativeTable(native.data.join(supplementary, on="stationId", how="left").sort("stationId"))


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Publish scoped station-registry and PHISIS-detail attributes with nulls intact."""
    origin = Field(NativeColumn("stationId"))
    registry_fields = tuple(field for field in STATION_METADATA_FIELDS if field.source_scope == "station_registry")
    phisis_fields = tuple(field for field in STATION_METADATA_FIELDS if field.source_scope == "phisis_detail")
    has_phisis = pl.any_horizontal([pl.col(name).is_not_null() for name in DETAIL_FIELDS])
    phisis_native = NativeTable(native.data.filter(has_phisis))
    return merge_scoped_station_metadata(
        "pe_senamhi",
        stations,
        (
            ("station_registry", native, origin, registry_fields),
            ("phisis_detail", phisis_native, origin, phisis_fields),
        ),
        include_source_scopes=True,
    )
