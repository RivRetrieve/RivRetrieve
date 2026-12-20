"""Export an offline browser snapshot from approved packaged catalogue products.

The wire format stores station tuples, deduplicated physical-fact profiles, and
per-station fact-profile sets. Profiles retain knowledge states and segment
boundaries, but omit private evidence and per-series identifiers. Coordinates are
not rounded or reprojected. A listed station does not establish observation
availability.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable
from pathlib import Path
from time import perf_counter

import polars as pl

from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.source_series import catalogue_series
from rivretrieve._internal.discovery import _read_provider_metadata_frame
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.providers.registration import BulkStore, CatalogueOnly, load_manifest
from rivretrieve._internal.source_series import SourceSeries, admission

FACT_FIELDS = (
    "quantity",
    "frequency",
    "statistic",
    "temporal_support",
    "day_definition",
    "timestamp_anchor",
    "time_zone",
    "vertical_reference",
    "vertical_datum",
    "source_unit",
)


def encode_catalogue(providers: list[dict], stations: pl.DataFrame, series: Iterable[SourceSeries]) -> dict:
    """Compact metadata without changing identities, facts, unknowns or geometry.

    Parameters
    ----------
    providers
        Public capability records containing credential names, never values.
    stations
        Station summaries, including stations with no admitted observation series.
    series
        All catalogue series, including unsupported fact segments.

    Returns
    -------
    dict
        Version 3 wire data. Station tuples contain provider index, station ID,
        name, latitude, longitude, CRS, distinct nonblank water-body names in
        metadata order, and fact-set index. Name spelling is unchanged.
        ``fact_sets`` maps each index to a deduplicated list of physical-profile
        indices in ``facts`` for that station's catalogue series.
    """
    provider_indexes = {item["provider_id"]: index for index, item in enumerate(providers)}
    records = []
    station_indexes: dict[tuple[str, str], int] = {}
    if stations.height:
        wb_col = "water_body_names" if "water_body_names" in stations.columns else "water_body_name"
        s_cols = stations.select(
            "provider_id",
            "station_id",
            "station_name",
            "latitude",
            "longitude",
            "crs",
            wb_col,
        ).to_dict(as_series=False)
        for prov, sid, s_name, lat, lon, crs, wb_val in zip(
            s_cols["provider_id"],
            s_cols["station_id"],
            s_cols["station_name"],
            s_cols["latitude"],
            s_cols["longitude"],
            s_cols["crs"],
            s_cols[wb_col],
            strict=True,
        ):
            key = (prov, sid)
            if key in station_indexes:
                raise ValueError(f"Duplicate station identity: {key}")
            station_indexes[key] = len(records)
            if isinstance(wb_val, list):
                wb_names = list(dict.fromkeys(name for name in wb_val if isinstance(name, str) and name.strip()))
            elif isinstance(wb_val, str) and wb_val.strip():
                wb_names = [wb_val]
            else:
                wb_names = []
            records.append([provider_indexes[prov], sid, s_name, lat, lon, crs, wb_names])
    facts = []
    fact_indexes: dict[str, int] = {}
    segment_index_cache: dict[int, tuple[object, int]] = {}
    station_facts: list[set[int]] = [set() for _ in range(len(records))]
    for item in series:
        station_idx = station_indexes[(item.provider_id, item.station_id)]
        target = station_facts[station_idx]
        for segment in item.facts:
            seg_key = id(segment)
            cached_seg = segment_index_cache.get(seg_key)
            if cached_seg is None:
                profile = {
                    field: {"value": getattr(segment, field).value, "state": getattr(segment, field).state.value}
                    for field in FACT_FIELDS
                }
                profile["normalized_unit"] = segment.normalized_unit
                profile["admission"] = admission(segment).status
                key = json.dumps(profile, ensure_ascii=False, separators=(",", ":"))
                idx = fact_indexes.get(key)
                if idx is None:
                    idx = len(facts)
                    fact_indexes[key] = idx
                    facts.append(profile)
                segment_index_cache[seg_key] = (segment, idx)
            else:
                idx = cached_seg[1]
            target.add(idx)

    fact_sets: list[list[int]] = []
    fact_set_indexes: dict[tuple[int, ...], int] = {}
    for record, fact_set in zip(records, station_facts, strict=True):
        key = tuple(sorted(fact_set))
        set_idx = fact_set_indexes.get(key)
        if set_idx is None:
            set_idx = len(fact_sets)
            fact_set_indexes[key] = set_idx
            fact_sets.append(list(key))
        record.append(set_idx)

    return {"version": 3, "providers": providers, "facts": facts, "fact_sets": fact_sets, "stations": records}


def build_catalogue(output_path: Path) -> None:
    """Write public catalogue JSON offline, without resolving credentials or caches."""
    started = perf_counter()
    providers = []
    frames = []
    series = []
    for declared in load_manifest(BUILTIN_PROVIDER_IDS):
        declaration = declared.declaration
        artifact = load_packaged_catalogue_artifact(declaration.catalogue, on_issue="raise")
        if artifact.provider_info["provider_id"] != declared.provider_id:
            raise ValueError("Manifest and catalogue provider identities differ")
        providers.append(
            {
                "provider_id": declared.provider_id,
                "name": artifact.provider_info["name"],
                "retrieval": not isinstance(declaration.observations, CatalogueOnly),
                "bulk": isinstance(declaration.observations, BulkStore),
                "credentials": list(declaration.required_credentials),
            }
        )
        import rivretrieve as rr

        keys = artifact.stations.select("provider_id", "station_id")
        meta = _read_provider_metadata_frame(declared.provider_id, keys, include_extra=True, requested=None)
        field_rows = rr.metadata_fields(declared.provider_id)
        wb_extra_cols = [
            row["column"]
            for row in field_rows.iter_rows(named=True)
            if row["in_extra"]
            and (
                row["core_column"] == "water_body_name"
                or (
                    isinstance(row["support_fact"], str)
                    and row["support_fact"].startswith("metadata.water_body_name.")
                )
            )
            and row["column"] in meta.columns
        ]
        wb_extra_cols = sorted(wb_extra_cols)
        wb_lists: list[list[str]] = []
        if wb_extra_cols:
            for row in meta.select(wb_extra_cols).iter_rows():
                names: list[str] = []
                for cell in row:
                    if isinstance(cell, str) and cell.strip():
                        names.append(cell)
                    elif isinstance(cell, list):
                        names.extend(item for item in cell if isinstance(item, str) and item.strip())
                wb_lists.append(list(dict.fromkeys(names)))
        else:
            wb_lists = [
                [val] if isinstance(val, str) and val.strip() else []
                for val in meta["water_body_name"].to_list()
            ]
        frames.append(
            meta.select("provider_id", "station_id", "station_name", "latitude", "longitude", "crs").with_columns(
                pl.Series("water_body_names", wb_lists, dtype=pl.List(pl.String))
            )
        )
        members, _ = catalogue_series(artifact)
        series.extend(members)
    payload = encode_catalogue(providers, pl.concat(frames), series)
    content = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    print(
        f"Exported {len(payload['stations']):,} stations, "
        f"{len(payload['facts']):,} fact profiles, {len(payload['fact_sets']):,} fact sets; "
        f"{output_path.stat().st_size:,} bytes in {perf_counter() - started:.2f}s to {output_path}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "web/station-explorer/public/catalogue.json",
    )
    build_catalogue(parser.parse_args().output)
