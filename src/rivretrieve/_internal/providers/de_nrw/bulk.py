"""Germany NRW LANUK OpenGeodata (``de_nrw``) multi-archive bulk download and two-pass streaming compilation.

Discovers catchment-decade ZIPs from ``hydro/q/index.json`` and
``hydro/w/index.json`` via ``discovery.discover_de_nrw_artifacts``, transfers
them in parallel with atomic cleanup on failure, and stream-compiles checked
``discharge`` and ``stage`` observations into a Revision-12 observation store
without unpacking all decades simultaneously:

- **Pass 1 (zero-spill in-memory scan):** validates ZIP members, deduplicates
  exact byte-identical repeated CSV members across decade ZIPs (failing closed
  on conflicting duplicate bytes), validates headers/rows/units, computes
  upfront ``ObservationBatchStream`` inventory counts and SHA-256 fingerprint,
  and establishes each ``(station_id, product_id)``'s invariant
  ``SourceSeries.facts`` timezone-segment set.
- **Pass 2 (bounded ``(product, decade)`` spill-and-yield):** spills only the
  active decade's non-duplicate rows to per-year spill files (max ``3.40 GB``),
  routes rows by parsed timestamp year, holds any cross-decade boundary year
  open until its final decade finishes while flushing all strictly earlier years
  immediately, sorts each year by ``station_id``, preserves within-CSV published
  duplicate timestamps verbatim per ``docs/design/observation-store-layout.md``,
  yields batches in strictly increasing ``(product, year)`` and non-decreasing
  ``station_id`` order, and unlinks each year spill file immediately after
  yielding.
"""

from __future__ import annotations

import hashlib
import tempfile
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Final, cast

import polars as pl

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.registration import (
    BulkProbe,
    BulkTransfer,
    DownloadedBulkArtifact,
)
from rivretrieve._internal.source_series import SourceSeries
from rivretrieve._internal.store import (
    ENGINE_COLUMN_TYPES,
    Disposition,
    NativeObservationBatch,
    ObservationBatchStream,
    SourceColumn,
    SourceColumnDisposition,
    SourceUnitContribution,
    SourceUnitCount,
    StoreCompileRequest,
    StoreRoot,
    ValidatedStore,
    ValueState,
    certify_store_batches,
    source_unit_inventory_fingerprint,
)
from rivretrieve._internal.store.bulk_io import (
    SpillClosingIterator,
    SpillHandlePool,
    iter_station_sorted_lines,
    transfer_artifacts_parallel,
)
from rivretrieve._internal.store.certification import compilation_transaction, verify_publisher_artifacts
from rivretrieve._internal.store.lifecycle import StoreTransaction
from rivretrieve._internal.store.resources import (
    CompilationPhase,
    CompilationResources,
    CompilationSpaceEstimate,
    FreeSpaceProbe,
    available_bytes,
    compiled_store_growth,
)

from .discovery import (
    BASELINE_CATCHMENT_PREFIXES,
    discover_de_nrw_artifacts,
    normalize_hydro_zip_url,
    parse_hydro_zip_filename,
)
from .plugin import PROVIDER_ID
from .series import (
    ParsedHydroCsvFilename,
    ProductName,
    UnitCode,
    parse_hydro_csv_filename,
    parse_hydro_csv_header,
    parse_hydro_csv_timestamp,
    parse_hydro_csv_value,
    physical_facts,
    source_series,
    validate_hydro_csv_row_columns,
)

DE_NRW_ROWS_PER_BATCH: Final[int] = 65_536
DE_NRW_SORT_ROWS_PER_FETCH: Final[int] = 16_384
DE_NRW_MAX_OPEN_SPILLS: Final[int] = 32

_POSIX_IFMT_MASK: Final[int] = 0o170000
_POSIX_IFLNK: Final[int] = 0o120000
_HASH_CHUNK_BYTES: Final[int] = 262_144
_TS_CACHE_LIMIT: Final[int] = 131_072

DE_NRW_SOURCE_COLUMNS: Final[tuple[SourceColumn, ...]] = (
    SourceColumn("hydro.station_name", "TEXT"),
    SourceColumn("hydro.station_no", "TEXT"),
    SourceColumn("hydro.dateTime", "TEXT"),
    SourceColumn("hydro.value", "TEXT"),
)
DE_NRW_SOURCE_DISPOSITIONS: Final[tuple[SourceColumnDisposition, ...]] = (
    SourceColumnDisposition(
        source_column="hydro.station_name",
        disposition=Disposition.RETAINED,
        reconstruction_rule=None,
        rationale=None,
    ),
    SourceColumnDisposition(
        source_column="hydro.station_no",
        disposition=Disposition.RECONSTRUCTIBLE,
        reconstruction_rule="Identical to station_id (exact ASCII digits, no surrounding whitespace).",
        rationale=None,
    ),
    SourceColumnDisposition(
        source_column="hydro.dateTime",
        disposition=Disposition.RECONSTRUCTIBLE,
        reconstruction_rule=(
            "Exact YYYY-MM-DDTHH:MM:SS+01:00 when time_zone == '+01:00', or "
            "YYYY-MM-DD HH:MM:SS when time_zone == 'unknown' (no surrounding whitespace)."
        ),
        rationale=None,
    ),
    SourceColumnDisposition(
        source_column="hydro.value",
        disposition=Disposition.RETAINED,
        reconstruction_rule=None,
        rationale=None,
    ),
)
DE_NRW_RETAINED_COLUMNS: Final[tuple[str, ...]] = ("hydro.station_name", "hydro.value")
_BATCH_SCHEMA: Final[dict[str, pl.DataType]] = {
    **ENGINE_COLUMN_TYPES,
    **dict.fromkeys(DE_NRW_RETAINED_COLUMNS, pl.String()),
}


def download_de_nrw_history(
    destination: Path,
    *,
    today: date,
    transfer: BulkTransfer,
    probe: BulkProbe | None = None,
    previous_source_vintage: date | None = None,
    max_in_flight: int = 1,
) -> tuple[DownloadedBulkArtifact, ...]:
    """Discover and download all LANUK NRW ``hydro/q/`` and ``hydro/w/`` catchment-decade ZIPs."""
    del today, probe, previous_source_vintage
    if type(max_in_flight) is not int or max_in_flight < 1:
        raise ValueError("max_in_flight must be a positive integer")
    base = Path(destination)
    if base.exists() or base.is_symlink():
        raise FileExistsError(f'publisher artifact destination already exists: "{base}"')
    if not base.parent.is_dir():
        raise FileNotFoundError(f'publisher artifact parent does not exist: "{base.parent}"')

    def read_index(url: str) -> bytes:
        with tempfile.TemporaryDirectory(prefix=".de-nrw-discovery-", dir=base.parent) as directory:
            target = Path(directory) / "index.json"
            transfer(url, target)
            return target.read_bytes()

    discovered = discover_de_nrw_artifacts(read_index, max_in_flight=max_in_flight)
    targets = tuple((base.with_name(f"{base.name}-{plan.filename}"), plan.url) for plan in discovered.artifacts)
    for target, _url in targets:
        if target.exists() or target.is_symlink():
            raise FileExistsError(f'publisher artifact destination already exists: "{target}"')

    def _transfer_one(target: Path, url: str) -> DownloadedBulkArtifact:
        try:
            transfer(url, target)
            if target.is_symlink() or not target.is_file() or target.stat().st_size <= 0:
                raise OSError(f"{PROVIDER_ID} transfer did not produce a non-empty file at {target.name}")
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return DownloadedBulkArtifact(path=target, url=url, source_vintage=None)

    try:
        return transfer_artifacts_parallel(targets, _transfer_one, max_in_flight=max_in_flight)
    except BaseException:
        for target, _url in targets:
            target.unlink(missing_ok=True)
        raise


@dataclass(frozen=True, slots=True)
class _ClassifiedArtifact:
    artifact: DownloadedBulkArtifact
    product_id: ProductName
    catchment_prefix: str
    start_year: int
    end_year: int
    filename: str

    @property
    def sort_key(self) -> tuple[str, int, int, str, str]:
        return (self.product_id, self.start_year, self.end_year, self.catchment_prefix, self.filename)


def _classify_artifact(artifact: DownloadedBulkArtifact) -> _ClassifiedArtifact:
    if artifact.source_vintage is not None:
        raise ValueError(f"{PROVIDER_ID} source_vintage must remain None (per-ZIP mtimes are not a release vintage)")
    product_id, catchment_prefix, start_year, end_year, filename = normalize_hydro_zip_url(artifact.url)
    name = artifact.path.name
    if not (name == filename or name.endswith(f"-{filename}")):
        raise ValueError(f"{PROVIDER_ID} artifact path {name!r} does not match URL basename {filename!r}")
    return _ClassifiedArtifact(
        artifact=artifact,
        product_id=product_id,
        catchment_prefix=catchment_prefix,
        start_year=start_year,
        end_year=end_year,
        filename=filename,
    )


def _classify_path(path: Path) -> tuple[ProductName, str, int, int, str]:
    name = path.name
    # Strip optional "<prefix>-" added by download_de_nrw_history or tests.
    first_match: tuple[ProductName, str, int, int, str] | None = None
    for idx in range(len(name)):
        candidate = name[idx:]
        if idx == 0 or name[idx - 1] == "-":
            try:
                product_id, catchment, start_year, end_year = parse_hydro_zip_filename(candidate)
            except ValueError:
                continue
            parsed = (product_id, catchment, start_year, end_year, candidate)
            if catchment in BASELINE_CATCHMENT_PREFIXES:
                return parsed
            if first_match is None:
                first_match = parsed
    if first_match is not None:
        return first_match
    raise ValueError(f"{PROVIDER_ID} artifact path {name!r} does not contain a valid hydro ZIP filename")


@dataclass(frozen=True, slots=True)
class DeNrwCompileRequest:
    """Validated inputs for compiling LANUK NRW ``hydro/`` ZIP archives into one Revision-12 store."""

    publisher_artifacts: tuple[DownloadedBulkArtifact, ...]
    destination: StoreRoot
    built_at: datetime
    compiler_version: str
    transaction: StoreTransaction | None = None
    free_space_probe: FreeSpaceProbe = available_bytes
    require_complete_catchments: bool = False

    def __post_init__(self) -> None:
        if not self.publisher_artifacts:
            raise ValueError(f"{PROVIDER_ID} compilation requires at least one publisher artifact")
        seen_paths: set[Path] = set()
        seen_urls: set[str] = set()
        catchments_by_product: dict[ProductName, set[str]] = {"discharge": set(), "stage": set()}
        for item in self.publisher_artifacts:
            classified = _classify_artifact(item)
            resolved = item.path.resolve()
            if resolved in seen_paths:
                raise ValueError(f"Duplicate {PROVIDER_ID} publisher artifact path: {item.path.name!r}")
            seen_paths.add(resolved)
            if item.url in seen_urls:
                raise ValueError(f"Duplicate {PROVIDER_ID} publisher artifact URL: {item.url!r}")
            seen_urls.add(item.url)
            catchments_by_product[classified.product_id].add(classified.catchment_prefix)
        if self.require_complete_catchments:
            for product_id in ("discharge", "stage"):
                missing = sorted(BASELINE_CATCHMENT_PREFIXES - catchments_by_product[product_id])
                if missing:
                    raise ValueError(
                        f"{PROVIDER_ID} compilation is missing baseline {product_id} catchment(s): {missing!r}"
                    )


def compile_de_nrw(request: DeNrwCompileRequest) -> ValidatedStore:
    """Certify and publish the ordered LANUK NRW ``hydro/`` ZIP archives into one Revision-12 store."""
    classified = sorted((_classify_artifact(item) for item in request.publisher_artifacts), key=lambda c: c.sort_key)
    ordered_artifacts = tuple(item.artifact for item in classified)

    with compilation_transaction(request.destination, request.transaction) as transaction:
        artifact_paths = tuple(Path(item.path) for item in ordered_artifacts)
        verified = verify_publisher_artifacts(
            tuple((item.path, item.url) for item in ordered_artifacts),
            transaction.root,
        )
        provenance = tuple(item.provenance for item in verified)
        compile_request = StoreCompileRequest(
            destination=request.destination,
            provider_id=PROVIDER_ID,
            compiler_version=request.compiler_version,
            built_at=request.built_at,
            source_vintage=None,
            publisher_artifact=provenance[0],
            publisher_artifacts=provenance,
            source_columns=DE_NRW_SOURCE_COLUMNS,
            source_column_dispositions=DE_NRW_SOURCE_DISPOSITIONS,
        )
        resources = CompilationResources(PROVIDER_ID, transaction.workspace, request.free_space_probe)
        return certify_store_batches(
            compile_request,
            artifact_paths,
            lambda paths: decode_de_nrw_batches(paths, workspace=transaction.workspace, resources=resources),
            transaction=transaction,
            verified_artifacts=verified,
        )


def _validate_zip_members(archive: zipfile.ZipFile, *, label: str) -> list[zipfile.ZipInfo]:
    infos = sorted(archive.infolist(), key=lambda item: item.filename.encode("utf-8"))
    if not infos:
        raise ValueError(f"{PROVIDER_ID} ZIP archive {label!r} contains no members")
    seen_names: set[str] = set()
    for info in infos:
        if info.is_dir():
            raise ValueError(f"{PROVIDER_ID} ZIP archive {label!r} contains unexpected directory {info.filename!r}")
        mode = (info.external_attr >> 16) & _POSIX_IFMT_MASK
        if mode == _POSIX_IFLNK:
            raise ValueError(f"{PROVIDER_ID} refused symlink member {info.filename!r} in ZIP {label!r}")
        if "/" in info.filename or "\\" in info.filename or not info.filename.endswith(".csv"):
            raise ValueError(f"{PROVIDER_ID} ZIP archive {label!r} contains unsupported member {info.filename!r}")
        if info.filename in seen_names:
            raise ValueError(f"{PROVIDER_ID} ZIP archive {label!r} contains duplicate member {info.filename!r}")
        seen_names.add(info.filename)
    return infos


def _parse_csv_year_range(year_range: str, *, label: str) -> tuple[int, int]:
    start_s, end_s = year_range.split("-", 1)
    start_y, end_y = int(start_s), int(end_s)
    if start_y > end_y:
        raise ValueError(f"{PROVIDER_ID} invalid CSV year range {year_range!r} in {label!r}")
    return start_y, end_y


def _select_active_zip_members(
    infos: list[zipfile.ZipInfo], *, product_id: ProductName, label: str
) -> list[tuple[zipfile.ZipInfo, ParsedHydroCsvFilename]]:
    """Select active CSV members inside one ZIP, deduplicating nested same-start-year rollovers.

    When LANUK's New-Year rollover leaves both a stale snapshot (e.g. ``2020-2025``)
    and its wider superseding file (e.g. ``2020-2026``) for the same station inside one
    decade ZIP, keep only the widest-end-year member. Fail closed on different start
    years, duplicate ranges, or unit conflicts.
    """
    grouped: dict[str, list[tuple[zipfile.ZipInfo, ParsedHydroCsvFilename]]] = {}
    for info in infos:
        parsed_name = parse_hydro_csv_filename(info.filename)
        if parsed_name.product_id != product_id:
            raise ValueError(
                f"{PROVIDER_ID} CSV member {info.filename!r} in {label!r} "
                f"targets {parsed_name.product_id!r}, expected {product_id!r}"
            )
        grouped.setdefault(parsed_name.station_id, []).append((info, parsed_name))

    selected: list[tuple[zipfile.ZipInfo, ParsedHydroCsvFilename]] = []
    for station_id, members in grouped.items():
        if len(members) == 1:
            selected.append(members[0])
            continue
        units = {parsed.source_unit for _info, parsed in members}
        if len(units) != 1:
            raise ValueError(
                f"{PROVIDER_ID} conflicting units for station {station_id!r} inside ZIP {label!r}: {sorted(units)!r}"
            )
        by_start: dict[int, list[tuple[int, zipfile.ZipInfo, ParsedHydroCsvFilename]]] = {}
        for info, parsed in members:
            start_y, end_y = _parse_csv_year_range(parsed.year_range, label=f"{label}:{info.filename}")
            by_start.setdefault(start_y, []).append((end_y, info, parsed))

        winners: list[tuple[int, int, zipfile.ZipInfo, ParsedHydroCsvFilename]] = []
        for start_y, entries in sorted(by_start.items()):
            end_years = [end_y for end_y, _info, _parsed in entries]
            if len(set(end_years)) != len(end_years):
                names = [info.filename for _end_y, info, _parsed in entries]
                raise ValueError(
                    f"{PROVIDER_ID} duplicate CSV year range for station {station_id!r} inside ZIP {label!r}: {names!r}"
                )
            best_end, best_info, best_parsed = max(entries, key=lambda item: item[0])
            winners.append((start_y, best_end, best_info, best_parsed))

        for prev, curr in zip(winners, winners[1:], strict=False):
            if curr[0] <= prev[1]:
                raise ValueError(
                    f"{PROVIDER_ID} overlapping non-nested CSV year ranges for station {station_id!r} "
                    f"inside ZIP {label!r}: {prev[2].filename!r} vs {curr[2].filename!r}"
                )
        selected.extend((info, parsed) for _s, _e, info, parsed in winners)

    selected.sort(key=lambda item: item[0].filename.encode("utf-8"))
    return selected


def _hash_zip_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> str:
    digest = hashlib.sha256()
    with archive.open(info, "r") as stream:
        while chunk := stream.read(_HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _decode_csv_line(raw_line: bytes, *, label: str) -> str:
    if b"\x00" in raw_line:
        raise ValueError(f"NUL byte is not permitted in {PROVIDER_ID} CSV {label!r}")
    stripped = raw_line[:-1] if raw_line.endswith(b"\n") else raw_line
    if stripped.endswith(b"\r"):
        stripped = stripped[:-1]
    if b"\r" in stripped:
        raise ValueError(f"Embedded CR byte is not permitted in {PROVIDER_ID} CSV {label!r}")
    try:
        return stripped.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"Invalid UTF-8 in {PROVIDER_ID} CSV {label!r}") from error


def _parse_ts_cached(
    raw_ts: str,
    cache: dict[str, tuple[int, datetime, str, bool]],
    *,
    label: str,
) -> tuple[int, datetime, str, bool]:
    cached = cache.get(raw_ts)
    if cached is not None:
        return cached
    if raw_ts != raw_ts.strip():
        raise ValueError(f"{PROVIDER_ID} surrounding whitespace on dateTime {raw_ts!r} in {label!r}")
    parsed = parse_hydro_csv_timestamp(raw_ts)
    result = (parsed.naive_local.year, parsed.naive_local, parsed.time_zone, parsed.time_zone_known)
    if len(cache) < _TS_CACHE_LIMIT:
        cache[raw_ts] = result
    return result


@dataclass(slots=True)
class _YearInventory:
    row_count: int = 0
    bytes_written: int = 0
    hasher: hashlib._Hash = field(default_factory=hashlib.sha256)
    unit_name: str = ""


@dataclass(slots=True)
class _YearSpill:
    path: Path
    row_count: int = 0
    bytes_written: int = 0
    sorted_by_station: bool = True
    last_station_key: bytes | None = None


def _extract_spill_station_key(line: str) -> bytes:
    sep = line.find(";")
    return line[:sep].encode("ascii")


def _new_empty_batch_columns() -> dict[str, list[object]]:
    return {name: [] for name in _BATCH_SCHEMA}


def decode_de_nrw_batches(
    paths: Path | tuple[Path, ...],
    *,
    workspace: Path | None = None,
    resources: CompilationResources | None = None,
) -> ObservationBatchStream:
    """Two-pass streaming validation and decade-bounded compilation of LANUK NRW ``hydro/`` ZIPs."""
    raw_paths = paths if isinstance(paths, tuple) else (paths,)
    if not raw_paths:
        raise ValueError(f"{PROVIDER_ID} decode requires at least one ZIP artifact path")

    # Classify and sort into deterministic (product, start_year, end_year, catchment, filename) order.
    indexed: list[tuple[tuple[str, int, int, str, str], ProductName, int, int, Path]] = []
    for path in raw_paths:
        artifact_path = Path(path)
        if not artifact_path.is_file():
            raise FileNotFoundError(f'{PROVIDER_ID} publisher artifact does not exist: "{artifact_path}"')
        product_id, catchment, start_year, end_year, filename = _classify_path(artifact_path)
        indexed.append(
            ((product_id, start_year, end_year, catchment, filename), product_id, start_year, end_year, artifact_path)
        )
    indexed.sort(key=lambda item: item[0])

    # Group artifacts by (product_id, start_year, end_year) in strictly increasing order.
    decade_groups: list[tuple[ProductName, int, int, list[tuple[int, Path]]]] = []
    group_map: dict[tuple[ProductName, int, int], list[tuple[int, Path]]] = {}
    for artifact_idx, (_key, product_id, start_year, end_year, artifact_path) in enumerate(indexed):
        group_key = (product_id, start_year, end_year)
        bucket = group_map.get(group_key)
        if bucket is None:
            bucket = []
            group_map[group_key] = bucket
            decade_groups.append((product_id, start_year, end_year, bucket))
        bucket.append((artifact_idx, artifact_path))

    # --- PASS 1: zero-spill in-memory streaming validation, dedup, inventory, and series segments ---
    seen_csv_sha256: dict[tuple[ProductName, str], str] = {}
    skipped_duplicates: set[tuple[int, str]] = set()
    unit_by_station_product: dict[tuple[str, ProductName], UnitCode] = {}
    tz_flags_by_station_product: dict[tuple[str, ProductName], list[bool]] = {}  # [has_known, has_naive]
    year_inventory: dict[tuple[ProductName, int], _YearInventory] = {}
    max_decade_uncompressed = 0
    ts_cache: dict[str, tuple[int, datetime, str, bool]] = {}
    decade_years_by_group: list[set[int]] = []
    decade_year_bytes_by_group: list[dict[int, int]] = []

    for product_id, _start_year, _end_year, group_artifacts in decade_groups:
        decade_uncompressed = 0
        decade_years: set[int] = set()
        decade_year_bytes: dict[int, int] = {}

        for artifact_idx, artifact_path in group_artifacts:
            try:
                zf = zipfile.ZipFile(artifact_path)
            except zipfile.BadZipFile as error:
                raise ValueError(
                    f"{PROVIDER_ID} publisher artifact {artifact_path.name!r} is not a valid ZIP"
                ) from error

            with zf:
                infos = _validate_zip_members(zf, label=artifact_path.name)
                for info, parsed_name in _select_active_zip_members(
                    infos, product_id=product_id, label=artifact_path.name
                ):
                    csv_key = (product_id, info.filename)
                    prior_sha = seen_csv_sha256.get(csv_key)
                    if prior_sha is not None:
                        dup_sha = _hash_zip_member(zf, info)
                        if dup_sha != prior_sha:
                            raise ValueError(
                                f"{PROVIDER_ID} conflicting duplicate CSV member {info.filename!r} "
                                f"in {artifact_path.name!r}"
                            )
                        skipped_duplicates.add((artifact_idx, info.filename))
                        continue

                    decade_uncompressed += info.file_size
                    station_id = parsed_name.station_id
                    unit_code = parsed_name.source_unit
                    sp_key = (station_id, product_id)
                    prev_unit = unit_by_station_product.get(sp_key)
                    if prev_unit is not None and prev_unit != unit_code:
                        raise ValueError(
                            f"{PROVIDER_ID} conflicting units for ({station_id!r}, {product_id!r}): "
                            f"{prev_unit!r} vs {unit_code!r}"
                        )
                    unit_by_station_product[sp_key] = unit_code
                    tz_flags = tz_flags_by_station_product.get(sp_key)
                    if tz_flags is None:
                        tz_flags = [False, False]
                        tz_flags_by_station_product[sp_key] = tz_flags

                    member_hasher = hashlib.sha256()
                    label = f"{artifact_path.name}:{info.filename}"
                    row_count = 0
                    with zf.open(info, "r") as raw_stream:
                        header_bytes = raw_stream.readline()
                        if not header_bytes:
                            raise ValueError(f"Empty {PROVIDER_ID} CSV member {label!r}")
                        member_hasher.update(header_bytes)
                        header_line = _decode_csv_line(header_bytes, label=label)
                        parse_hydro_csv_header(
                            header_line,
                            expected_product_id=product_id,
                            expected_unit_code=unit_code,
                        )
                        for raw_line in raw_stream:
                            member_hasher.update(raw_line)
                            line = _decode_csv_line(raw_line, label=label)
                            if not line:
                                raise ValueError(f"Blank line in {PROVIDER_ID} CSV member {label!r}")
                            station_name, station_no, raw_ts, raw_val = validate_hydro_csv_row_columns(line.split(";"))
                            if station_no != station_no.strip():
                                raise ValueError(f"{PROVIDER_ID} surrounding whitespace on station_no in {label!r}")
                            if station_no != station_id:
                                raise ValueError(
                                    f"{PROVIDER_ID} station_no {station_no!r} disagrees with filename "
                                    f"station_id {station_id!r} in {label!r}"
                                )
                            year, _naive_dt, _tz_str, tz_known = _parse_ts_cached(raw_ts, ts_cache, label=label)
                            parse_hydro_csv_value(raw_val)

                            decade_years.add(year)
                            if tz_known:
                                tz_flags[0] = True
                            else:
                                tz_flags[1] = True

                            inv_key = (product_id, year)
                            inv = year_inventory.get(inv_key)
                            if inv is None:
                                inv = _YearInventory()
                                year_inventory[inv_key] = inv
                            spill_line = f"{station_id};{unit_code};{raw_ts};{raw_val};{station_name}\n"
                            encoded = spill_line.encode("utf-8")
                            inv.hasher.update(encoded)
                            inv.row_count += 1
                            inv.bytes_written += len(encoded)
                            decade_year_bytes[year] = decade_year_bytes.get(year, 0) + len(encoded)
                            row_count += 1

                    if row_count == 0:
                        raise ValueError(f"Header-only {PROVIDER_ID} CSV member {label!r} has zero observation rows")
                    seen_csv_sha256[csv_key] = member_hasher.hexdigest()

        if decade_uncompressed > max_decade_uncompressed:
            max_decade_uncompressed = decade_uncompressed
        decade_years_by_group.append(decade_years)
        decade_year_bytes_by_group.append(decade_year_bytes)

    if not year_inventory:
        raise ValueError(f"{PROVIDER_ID} archive set contains zero observation rows")

    # Compute the earliest year present in any later decade group of the same product so
    # cross-decade boundary spill years (e.g. 1950 rows inside 1940-1949 ZIPs) stay open
    # until their final decade finishes while all strictly earlier years flush immediately.
    flush_before_year_by_group: list[int | None] = [None] * len(decade_groups)
    suffix_min_year_by_product: dict[ProductName, int | None] = {"discharge": None, "stage": None}
    for group_idx in range(len(decade_groups) - 1, -1, -1):
        product_id = decade_groups[group_idx][0]
        flush_before_year_by_group[group_idx] = suffix_min_year_by_product[product_id]
        years = decade_years_by_group[group_idx]
        if years:
            group_min = min(years)
            current_min = suffix_min_year_by_product[product_id]
            suffix_min_year_by_product[product_id] = group_min if current_min is None else min(current_min, group_min)

    max_active_spill_bytes = 0
    active_bytes_by_product: dict[ProductName, dict[int, int]] = {"discharge": {}, "stage": {}}
    for group_idx, (product_id, _sy, _ey, _ga) in enumerate(decade_groups):
        active_map = active_bytes_by_product[product_id]
        for yr, byte_len in decade_year_bytes_by_group[group_idx].items():
            active_map[yr] = active_map.get(yr, 0) + byte_len
        current_active = sum(active_map.values())
        if current_active > max_active_spill_bytes:
            max_active_spill_bytes = current_active
        cutoff = flush_before_year_by_group[group_idx]
        for yr in [y for y in active_map if cutoff is None or y < cutoff]:
            del active_map[yr]

    for (product_id, year), inv in year_inventory.items():
        inv.unit_name = f"{product_id}/{year:04d}/{inv.hasher.hexdigest()[:16]}"

    total_rows = sum(inv.row_count for inv in year_inventory.values())
    sorted_units = sorted((inv.unit_name, inv.row_count, inv.row_count) for inv in year_inventory.values())
    inventory_sha256 = source_unit_inventory_fingerprint(sorted_units)

    # Pre-build invariant SourceSeries per (station_id, product_id) from Pass 1's complete segment set.
    series_by_key: dict[tuple[str, ProductName], SourceSeries] = {}
    for (station_id, product_id), unit_code in unit_by_station_product.items():
        has_known, has_naive = tz_flags_by_station_product[(station_id, product_id)]
        series_by_key[(station_id, product_id)] = source_series(
            station_id,
            product_id,
            unit_code,
            include_known_timezone=has_known,
            include_naive_timezone=has_naive,
        )

    parent_dir = workspace or indexed[0][4].parent
    if resources is not None:
        resources.check(CompilationSpaceEstimate(CompilationPhase.EXTRACTION, max_decade_uncompressed))
        max_year_bytes = max((inv.bytes_written for inv in year_inventory.values()), default=0)
        sort_workspace = (3 * max_year_bytes + 1) // 2
        output_bytes = max(32 * total_rows, sum(inv.bytes_written for inv in year_inventory.values()) // 3)
        growth = compiled_store_growth(CompilationPhase.COMPILE, len(sorted_units), output_bytes)
        resources.check(
            CompilationSpaceEstimate(
                CompilationPhase.COMPILE,
                growth + max(max_decade_uncompressed, max_active_spill_bytes) + sort_workspace,
            )
        )

    spill_dir = tempfile.TemporaryDirectory(prefix=".de-nrw-spill-", dir=parent_dir)
    spill_root = Path(spill_dir.name)

    # --- PASS 2: bounded (product, decade) spill-and-yield ---
    def batches() -> Iterator[NativeObservationBatch]:
        emitted_series_ids: set[str] = set()
        facts_id_cache: dict[tuple[ProductName, UnitCode, bool], tuple[str, str]] = {}

        def _facts_meta(product_id: ProductName, unit_code: UnitCode, tz_known: bool) -> tuple[str, str]:
            key = (product_id, unit_code, tz_known)
            cached = facts_id_cache.get(key)
            if cached is not None:
                return cached
            facts = physical_facts(product_id, unit_code, time_zone_known=tz_known)
            if facts.source_unit.value is None:
                raise FatalContractError(f"{PROVIDER_ID} physical_facts missing source_unit for {key!r}")
            val = (facts.facts_id, facts.source_unit.value)
            facts_id_cache[key] = val
            return val

        active_spills_by_product: dict[ProductName, dict[int, _YearSpill]] = {"discharge": {}, "stage": {}}
        for group_idx, (product_id, _start_year, _end_year, group_artifacts) in enumerate(decade_groups):
            decade_spills = active_spills_by_product[product_id]
            pool = SpillHandlePool(DE_NRW_MAX_OPEN_SPILLS)
            try:
                for artifact_idx, artifact_path in group_artifacts:
                    with zipfile.ZipFile(artifact_path) as zf:
                        infos = _validate_zip_members(zf, label=artifact_path.name)
                        for info, parsed_name in _select_active_zip_members(
                            infos, product_id=product_id, label=artifact_path.name
                        ):
                            if (artifact_idx, info.filename) in skipped_duplicates:
                                continue
                            station_id = parsed_name.station_id
                            unit_code = parsed_name.source_unit
                            station_key = station_id.encode("ascii")
                            label = f"{artifact_path.name}:{info.filename}"
                            with zf.open(info, "r") as raw_stream:
                                raw_stream.readline()  # Header already verified in Pass 1.
                                for raw_line in raw_stream:
                                    line = _decode_csv_line(raw_line, label=label)
                                    station_name, _station_no, raw_ts, raw_val = validate_hydro_csv_row_columns(
                                        line.split(";")
                                    )
                                    year, _naive_dt, _tz_str, _tz_known = _parse_ts_cached(
                                        raw_ts, ts_cache, label=label
                                    )
                                    spill = decade_spills.get(year)
                                    if spill is None:
                                        spill = _YearSpill(path=spill_root / f"{product_id}-{year:04d}.csv")
                                        decade_spills[year] = spill
                                    if spill.last_station_key is not None and station_key < spill.last_station_key:
                                        spill.sorted_by_station = False
                                    spill.last_station_key = station_key
                                    spill_line = f"{station_id};{unit_code};{raw_ts};{raw_val};{station_name}\n"
                                    pool.append_line(spill.path, spill_line)
                                    spill.row_count += 1
                                    spill.bytes_written += len(spill_line.encode("utf-8"))
            finally:
                pool.close_all()

            cutoff = flush_before_year_by_group[group_idx]
            ready_years = sorted(yr for yr in decade_spills if cutoff is None or yr < cutoff)
            for year in ready_years:
                spill = decade_spills.pop(year)
                inv = year_inventory[(product_id, year)]
                columns = _new_empty_batch_columns()
                new_series: list[SourceSeries] = []
                batch_len = 0
                unit_registered = False

                def _flush(count: int, *, _inv: _YearInventory = inv) -> NativeObservationBatch:
                    nonlocal columns, new_series, unit_registered
                    units_tuple = (
                        (SourceUnitCount(_inv.unit_name, _inv.row_count, _inv.row_count),)
                        if not unit_registered
                        else ()
                    )
                    unit_registered = True
                    batch = NativeObservationBatch(
                        rows=pl.DataFrame(columns, schema=_BATCH_SCHEMA),
                        source_units=units_tuple,
                        source_contributions=(SourceUnitContribution(_inv.unit_name, count),),
                        series=tuple(new_series),
                    )
                    columns = _new_empty_batch_columns()
                    new_series = []
                    return batch

                try:
                    for line in iter_station_sorted_lines(
                        spill.path,
                        sorted_by_station=spill.sorted_by_station,
                        sort_dir=spill_root,
                        extract_station_key=_extract_spill_station_key,
                        batch_size=DE_NRW_SORT_ROWS_PER_FETCH,
                        fetch_size=DE_NRW_SORT_ROWS_PER_FETCH,
                    ):
                        station_id, unit_code_raw, raw_ts, raw_val, station_name = line.split(";", 4)
                        unit_code = cast("UnitCode", unit_code_raw)
                        _yr, naive_dt, tz_str, tz_known = _parse_ts_cached(
                            raw_ts, ts_cache, label=f"{product_id}/{year:04d}"
                        )

                        entry = series_by_key[(station_id, product_id)]
                        if entry.series_id not in emitted_series_ids:
                            emitted_series_ids.add(entry.series_id)
                            new_series.append(entry)

                        facts_id, source_unit_value = _facts_meta(product_id, unit_code, tz_known)
                        numeric_value = parse_hydro_csv_value(raw_val)
                        value_state = (
                            ValueState.PUBLISHED_NULL.value
                            if numeric_value is None
                            else ValueState.PUBLISHED_VALUE.value
                        )

                        columns["product"].append(product_id)
                        columns["station_id"].append(station_id)
                        columns["time"].append(naive_dt)
                        columns["time_zone"].append(tz_str)
                        columns["value"].append(numeric_value)
                        columns["value_state"].append(value_state)
                        columns["series_id"].append(entry.series_id)
                        columns["facts_id"].append(facts_id)
                        columns["source_unit"].append(source_unit_value)
                        columns["hydro.station_name"].append(station_name)
                        columns["hydro.value"].append(raw_val)

                        batch_len += 1
                        if batch_len >= DE_NRW_ROWS_PER_BATCH:
                            count = batch_len
                            batch_len = 0
                            yield _flush(count)
                    if batch_len > 0:
                        count = batch_len
                        batch_len = 0
                        yield _flush(count)
                finally:
                    spill.path.unlink(missing_ok=True)

    return ObservationBatchStream(
        observed_source_columns=DE_NRW_SOURCE_COLUMNS,
        batches=SpillClosingIterator(batches(), spill_dir.cleanup),
        expected_publisher_records=total_rows,
        expected_emitted_rows=total_rows,
        expected_inventory_sha256=inventory_sha256,
    )


__all__ = [
    "DE_NRW_RETAINED_COLUMNS",
    "DE_NRW_ROWS_PER_BATCH",
    "DE_NRW_SOURCE_COLUMNS",
    "DE_NRW_SOURCE_DISPOSITIONS",
    "PROVIDER_ID",
    "DeNrwCompileRequest",
    "compile_de_nrw",
    "decode_de_nrw_batches",
    "download_de_nrw_history",
]
