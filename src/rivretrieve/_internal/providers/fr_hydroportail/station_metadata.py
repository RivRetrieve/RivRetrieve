"""Station and parent-site metadata projection for France HydroPortail."""

from __future__ import annotations

import json
from typing import Any

import polars as pl

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.fr_hydroportail.origins import STATION_METADATA_FIELDS


def project_station_metadata(native: NativeTable, stations: pl.DataFrame) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Project verified station and parent-site discovery fields from the retained HydroPortail inventory."""
    required = {"bookmarkCode", "site_code", "label", "entityStatus", "site_json"}
    if not required <= set(native.data.columns):
        raise FatalContractError("fr_hydroportail native table lacks required station and site metadata columns")

    site_codes: list[str] = []
    site_labels: list[str] = []
    for row in native.data.select("bookmarkCode", "site_code", "site_json").iter_rows(named=True):
        raw_site = row["site_json"]
        if not isinstance(raw_site, str):
            raise FatalContractError("fr_hydroportail native site_json must be a JSON string")
        try:
            site_obj = json.loads(raw_site)
        except json.JSONDecodeError as error:
            raise FatalContractError("fr_hydroportail native site_json is malformed JSON") from error
        if not isinstance(site_obj, dict):
            raise FatalContractError("fr_hydroportail native site_json must decode to a JSON object")
        site_bookmark = site_obj.get("bookmarkCode")
        site_label = site_obj.get("label")
        if not isinstance(site_bookmark, str) or not site_bookmark.strip():
            raise FatalContractError("fr_hydroportail site_json lacks a nonblank bookmarkCode")
        if site_bookmark != row["site_code"]:
            raise FatalContractError("fr_hydroportail site_json bookmarkCode disagrees with site_code")
        if not isinstance(site_label, str):
            raise FatalContractError("fr_hydroportail site_json lacks a string label")
        site_codes.append(site_bookmark)
        site_labels.append(site_label)

    enriched = NativeTable(
        native.data.with_columns(
            pl.Series("site_bookmarkCode", site_codes, dtype=pl.String),
            pl.Series("site_label", site_labels, dtype=pl.String),
        )
    )
    return build_station_metadata_v4(
        "fr_hydroportail",
        enriched,
        stations,
        Field(NativeColumn("bookmarkCode")),
        STATION_METADATA_FIELDS,
    )
