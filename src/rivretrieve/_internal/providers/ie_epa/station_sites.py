"""Load each catalogue station's HydroNet regional folder from the packaged ``station_sites.json``.

HydroNet file URLs include a regional folder (``site_no``) that the station
number alone does not determine. The catalogue packages the folder for every
station; this module verifies the file against its descriptor digest and the
catalogue's stations before the request planner uses it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

import polars as pl

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.ie_epa.fetch import path_segment

SITES_FILE = "station_sites.json"


def _verified_sites(catalogue: Path) -> Mapping[str, str]:
    """Verify packaged ``station_sites.json`` against its ``croissant.json`` digest and decode it."""
    try:
        descriptor = json.loads((catalogue / "croissant.json").read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"ie_epa catalogue descriptor unreadable: {exc}") from exc
    if not isinstance(descriptor, dict) or not isinstance(distribution := descriptor.get("distribution"), list):
        raise FatalContractError("ie_epa catalogue descriptor lacks distribution list")
    entries = {
        entry["contentUrl"]: entry
        for entry in distribution
        if isinstance(entry, dict) and isinstance(entry.get("contentUrl"), str)
    }
    file_entry = entries.get(SITES_FILE)
    expected_digest = file_entry.get("sha256") if file_entry is not None else None
    if not isinstance(expected_digest, str) or not expected_digest:
        raise FatalContractError(f"ie_epa catalogue descriptor lacks {SITES_FILE} digest")
    try:
        payload = (catalogue / SITES_FILE).read_bytes()
    except OSError as exc:
        raise FatalContractError(f"ie_epa {SITES_FILE} unreadable: {exc}") from exc
    actual_digest = hashlib.sha256(payload).hexdigest()
    if actual_digest != expected_digest:
        raise FatalContractError(
            f"ie_epa {SITES_FILE} checksum mismatch: expected {expected_digest}, got {actual_digest}"
        )
    try:
        decoded = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"ie_epa {SITES_FILE} invalid JSON: {exc}") from exc
    if not isinstance(decoded, dict) or not decoded:
        raise FatalContractError(f"ie_epa {SITES_FILE} must decode to a non-empty JSON object")
    return {
        path_segment(station_id, "station_id"): path_segment(site_no, f"{SITES_FILE} site_no for {station_id!r}")
        for station_id, site_no in decoded.items()
    }


def load_station_sites(catalogue: Path) -> Mapping[str, str]:
    """Load every catalogue station's regional folder (``site_no``).

    Raises
    ------
    FatalContractError
        When ``station_sites.json`` is missing, differs from its descriptor
        digest, holds a folder that is not a plain path segment, or does not
        name exactly the catalogue's stations.
    """
    sites = _verified_sites(catalogue)
    stations = set(pl.read_parquet(catalogue / "stations.parquet", columns=["station_id"])["station_id"].to_list())
    if set(sites) != stations:
        missing = sorted(stations - set(sites))[:5]
        extra = sorted(set(sites) - stations)[:5]
        raise FatalContractError(
            f"ie_epa {SITES_FILE} must name exactly the catalogue stations: missing {missing!r}, extra {extra!r}"
        )
    return MappingProxyType(dict(sites))
