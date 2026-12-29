"""Spain MITECO & CEDEX Anuario de Aforos (``es_cedex``) multi-artifact bulk download and streaming compilation.

Discovers and downloads all 20 river-station CSVs (10 ``estaf.csv`` + 10
``afliq.csv``) via ``discovery.discover_cedex_artifacts`` and
``BulkDownloadRequest.transfer``, then stream-validates and compiles all daily
``altura`` (stage, ``m``) and ``caudal`` (discharge, ``m3/s``) rows into a
revision-12 observation store with ``es_cedex.series`` ``SERIES``-scope
annotations.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Final, Literal

import polars as pl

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

from .annotations import build_series_annotations
from .config import AFLIQ_HEADER
from .discovery import (
    EXPECTED_BASIN_INDEX_PAGES,
    discover_cedex_artifacts,
    normalize_cedex_csv_url,
)
from .plugin import PROVIDER_ID
from .series import physical_facts, source_series

ES_CEDEX_ROWS_PER_BATCH: Final[int] = 65_536
ES_CEDEX_SORT_ROWS_PER_FETCH: Final[int] = 16_384
ES_CEDEX_MAX_OPEN_SPILLS: Final[int] = 64

_EXPECTED_BASIN_SLUGS: Final[tuple[str, ...]] = tuple(sorted(EXPECTED_BASIN_INDEX_PAGES.values()))
_EXPECTED_ARTIFACT_KEYS: Final[tuple[tuple[str, Literal["afliq", "estaf"]], ...]] = tuple(
    (slug, table) for slug in _EXPECTED_BASIN_SLUGS for table in ("afliq", "estaf")
)
_SORTED_PRODUCTS: Final[tuple[tuple[Literal["altura", "caudal"], int], ...]] = (
    ("altura", 2),
    ("caudal", 3),
)
_NUM_RE: Final[re.Pattern[str]] = re.compile(r"^-?[0-9]+(?:\.[0-9]+)?$")

ES_CEDEX_SOURCE_COLUMNS: Final[tuple[SourceColumn, ...]] = (
    SourceColumn("afliq.indroea", "TEXT"),
    SourceColumn("afliq.fecha", "TEXT"),
    SourceColumn("afliq.altura", "TEXT"),
    SourceColumn("afliq.caudal", "TEXT"),
)
ES_CEDEX_SOURCE_DISPOSITIONS: Final[tuple[SourceColumnDisposition, ...]] = (
    SourceColumnDisposition(
        source_column="afliq.indroea",
        disposition=Disposition.RECONSTRUCTIBLE,
        reconstruction_rule="Identical to station_id.",
        rationale=None,
    ),
    SourceColumnDisposition(
        source_column="afliq.fecha",
        disposition=Disposition.RETAINED,
        reconstruction_rule=None,
        rationale=None,
    ),
    SourceColumnDisposition(
        source_column="afliq.altura",
        disposition=Disposition.RETAINED,
        reconstruction_rule=None,
        rationale=None,
    ),
    SourceColumnDisposition(
        source_column="afliq.caudal",
        disposition=Disposition.RETAINED,
        reconstruction_rule=None,
        rationale=None,
    ),
)
ES_CEDEX_RETAINED_COLUMNS: Final[tuple[str, ...]] = ("afliq.fecha", "afliq.altura", "afliq.caudal")
_BATCH_SCHEMA: Final[dict[str, pl.DataType]] = {
    **ENGINE_COLUMN_TYPES,
    **dict.fromkeys(ES_CEDEX_RETAINED_COLUMNS, pl.String()),
}


def download_es_cedex_history(
    destination: Path,
    *,
    today: date,
    transfer: BulkTransfer,
    probe: BulkProbe | None = None,
    previous_source_vintage: date | None = None,
    max_in_flight: int = 1,
) -> tuple[DownloadedBulkArtifact, ...]:
    """Discover and download all 20 CEDEX basin CSVs (10 ``estaf.csv`` + 10 ``afliq.csv``)."""
    del today, probe, previous_source_vintage
    if type(max_in_flight) is not int or max_in_flight < 1:
        raise ValueError("max_in_flight must be a positive integer")
    base = Path(destination)
    if base.exists() or base.is_symlink():
        raise FileExistsError(f'publisher artifact destination already exists: "{base}"')
    if not base.parent.is_dir():
        raise FileNotFoundError(f'publisher artifact parent does not exist: "{base.parent}"')

    def read_page(url: str) -> bytes:
        with tempfile.TemporaryDirectory(prefix=".es-cedex-discovery-", dir=base.parent) as directory:
            target = Path(directory) / "index.html"
            transfer(url, target)
            return target.read_bytes()

    discovered = discover_cedex_artifacts(read_page, max_in_flight=max_in_flight)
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


def _classify_artifact_spec(
    artifact: DownloadedBulkArtifact,
) -> tuple[str, Literal["afliq", "estaf"], str]:
    if artifact.source_vintage is not None:
        raise ValueError(f"{PROVIDER_ID} source_vintage must remain None (annual hydrological-year edition is undated)")
    normalized_url, edition, table = normalize_cedex_csv_url(artifact.url)
    if normalized_url != artifact.url:
        raise ValueError(f"{PROVIDER_ID} artifact URL must be canonicalized: {artifact.url!r}")
    name = artifact.path.name
    matched_slug: str | None = None
    for slug in _EXPECTED_BASIN_SLUGS:
        if name.endswith(f"-{slug}-{table}.csv") or name == f"{slug}-{table}.csv":
            matched_slug = slug
            break
    if matched_slug is None:
        raise ValueError(f"{PROVIDER_ID} artifact filename {name!r} does not match <basin>-{table}.csv")
    normalize_cedex_csv_url(artifact.url, expected_basin_slug=matched_slug)
    return matched_slug, table, edition


@dataclass(frozen=True, slots=True)
class EsCedexCompileRequest:
    """Validated inputs for compiling the 20 CEDEX river-station CSV artifacts into one store."""

    publisher_artifacts: tuple[DownloadedBulkArtifact, ...]
    destination: StoreRoot
    built_at: datetime
    compiler_version: str
    transaction: StoreTransaction | None = None
    free_space_probe: FreeSpaceProbe = available_bytes

    def __post_init__(self) -> None:
        if len(self.publisher_artifacts) != 20:
            raise ValueError(
                f"{PROVIDER_ID} compilation requires exactly 20 publisher artifacts (10 estaf + 10 afliq), "
                f"got {len(self.publisher_artifacts)}"
            )
        seen_keys: set[tuple[str, Literal["afliq", "estaf"]]] = set()
        seen_paths: set[Path] = set()
        editions: set[str] = set()
        for artifact in self.publisher_artifacts:
            slug, table, edition = _classify_artifact_spec(artifact)
            key = (slug, table)
            if key in seen_keys:
                raise ValueError(f"Duplicate {PROVIDER_ID} artifact for basin={slug!r} table={table!r}")
            seen_keys.add(key)
            resolved = artifact.path.resolve()
            if resolved in seen_paths:
                raise ValueError(f"Duplicate {PROVIDER_ID} publisher artifact path: {artifact.path.name!r}")
            seen_paths.add(resolved)
            editions.add(edition)
        if seen_keys != set(_EXPECTED_ARTIFACT_KEYS):
            missing = sorted(set(_EXPECTED_ARTIFACT_KEYS) - seen_keys)
            raise ValueError(f"{PROVIDER_ID} compilation is missing required artifacts: {missing!r}")
        if len(editions) != 1:
            raise ValueError(
                f"{PROVIDER_ID} compilation found conflicting editions across artifacts: {sorted(editions)!r}"
            )


def compile_es_cedex(request: EsCedexCompileRequest) -> ValidatedStore:
    """Certify and publish the 20 CEDEX basin CSV artifacts into one revision-12 observation store."""
    classified: dict[tuple[str, Literal["afliq", "estaf"]], DownloadedBulkArtifact] = {}
    edition = ""
    for artifact in request.publisher_artifacts:
        slug, table, item_edition = _classify_artifact_spec(artifact)
        classified[(slug, table)] = artifact
        edition = item_edition
    ordered_artifacts = tuple(classified[key] for key in _EXPECTED_ARTIFACT_KEYS)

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
            source_columns=ES_CEDEX_SOURCE_COLUMNS,
            source_column_dispositions=ES_CEDEX_SOURCE_DISPOSITIONS,
        )
        resources = CompilationResources(PROVIDER_ID, transaction.workspace, request.free_space_probe)
        return certify_store_batches(
            compile_request,
            artifact_paths,
            lambda paths: decode_es_cedex_batches(
                paths,
                edition=edition,
                workspace=transaction.workspace,
                resources=resources,
            ),
            transaction=transaction,
            verified_artifacts=verified,
        )


def _clean_optional_text(raw: str | None) -> str | None:
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped if stripped else None


def _parse_estaf_files(
    estaf_by_basin: dict[str, Path],
) -> tuple[dict[str, set[str]], dict[str, tuple[str | None, str | None]]]:
    estaf_ids_by_basin: dict[str, set[str]] = {}
    notes_by_station: dict[str, tuple[str | None, str | None]] = {}

    for slug in _EXPECTED_BASIN_SLUGS:
        path = estaf_by_basin[slug]
        raw_bytes = path.read_bytes()
        if b"\x00" in raw_bytes:
            raise ValueError(f"NUL byte is not permitted in {PROVIDER_ID} {slug}/estaf.csv")
        text = raw_bytes.decode("iso-8859-1")
        reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=";")
        if not reader.fieldnames:
            raise ValueError(f"Empty {PROVIDER_ID} {slug}/estaf.csv")
        required = {"indroea", "observ1", "comentario"}
        missing_cols = sorted(required - set(reader.fieldnames))
        if missing_cols:
            raise ValueError(f"{PROVIDER_ID} {slug}/estaf.csv is missing required columns {missing_cols!r}")
        basin_ids: set[str] = set()
        for row in reader:
            sid = (row.get("indroea") or "").strip()
            if not sid or not (sid.isascii() and sid.isdigit()):
                raise ValueError(f"Invalid indroea {row.get('indroea')!r} in {PROVIDER_ID} {slug}/estaf.csv")
            if sid in notes_by_station:
                raise ValueError(f"Duplicate indroea {sid!r} in {PROVIDER_ID} estaf.csv (basin {slug!r})")
            basin_ids.add(sid)
            notes_by_station[sid] = (
                _clean_optional_text(row.get("observ1")),
                _clean_optional_text(row.get("comentario")),
            )
        if not basin_ids:
            raise ValueError(f"Header-only {PROVIDER_ID} {slug}/estaf.csv has zero station rows")
        estaf_ids_by_basin[slug] = basin_ids

    return estaf_ids_by_basin, notes_by_station


def _parse_afliq_line(line: str, label: str) -> list[str]:
    if "\x00" in line:
        raise ValueError(f"NUL byte is not permitted in {PROVIDER_ID} {label}")
    if '"' in line:
        try:
            return next(csv.reader([line], delimiter=";", strict=True))
        except csv.Error as error:
            raise ValueError(f"Malformed CSV quoting in {PROVIDER_ID} {label}: {error}") from error
    return line.split(";")


def _parse_afliq_date(
    raw: str,
    cache: dict[str, tuple[int, int, datetime]],
    *,
    label: str,
) -> tuple[int, int, datetime]:
    cached = cache.get(raw)
    if cached is not None:
        return cached
    cleaned = raw.strip()
    if len(cleaned) != 10 or cleaned[2] != "/" or cleaned[5] != "/":
        raise ValueError(f"Invalid {PROVIDER_ID} fecha {raw!r} in {label}")
    day_s, month_s, year_s = cleaned[:2], cleaned[3:5], cleaned[6:10]
    if not (
        day_s.isascii()
        and day_s.isdigit()
        and month_s.isascii()
        and month_s.isdigit()
        and year_s.isascii()
        and year_s.isdigit()
    ):
        raise ValueError(f"Invalid {PROVIDER_ID} fecha {raw!r} in {label}")
    year_i, month_i, day_i = int(year_s), int(month_s), int(day_s)
    dt_val = datetime(year_i, month_i, day_i)
    parsed = (year_i, dt_val.toordinal(), dt_val)
    if len(cache) < 65_536:
        cache[raw] = parsed
    return parsed


def _parse_afliq_value(raw: str, column: str, label: str) -> tuple[float | None, str]:
    token = raw.strip()
    if not token:
        return None, ValueState.PUBLISHED_BLANK.value
    if _NUM_RE.match(token) is None:
        raise ValueError(f"Non-standard {PROVIDER_ID} {column} value {raw!r} in {label}")
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(f"Non-finite {PROVIDER_ID} {column} value {raw!r} in {label}")
    return value, ValueState.PUBLISHED_VALUE.value


@dataclass(slots=True)
class _YearSpillState:
    path: Path
    row_count: int = 0
    bytes_written: int = 0
    hasher: hashlib._Hash = field(default_factory=hashlib.sha256)
    sorted_by_station: bool = True
    last_station_key: bytes | None = None
    unit_name: str = ""


def _extract_station_key(line: str) -> bytes:
    sep = line.find(";")
    if sep > 0:
        return line[:sep].strip().encode("ascii")
    return _parse_afliq_line(line, "spill")[0].strip().encode("ascii")


def _new_empty_batch_columns() -> dict[str, list[object]]:
    return {name: [] for name in _BATCH_SCHEMA}


def decode_es_cedex_batches(
    paths: Path | tuple[Path, ...],
    *,
    edition: str,
    workspace: Path | None = None,
    resources: CompilationResources | None = None,
) -> ObservationBatchStream:
    """Stream-validate and decode the 20 CEDEX CSV artifacts into sorted revision-12 batches."""
    ordered = paths if isinstance(paths, tuple) else (paths,)
    if len(ordered) != 20:
        raise ValueError(f"{PROVIDER_ID} decode requires 20 ordered artifact paths, got {len(ordered)}")

    afliq_by_basin: dict[str, Path] = {}
    estaf_by_basin: dict[str, Path] = {}
    for (slug, table), path in zip(_EXPECTED_ARTIFACT_KEYS, ordered, strict=True):
        if table == "afliq":
            afliq_by_basin[slug] = path
        else:
            estaf_by_basin[slug] = path

    total_raw_bytes = sum(path.stat().st_size for path in afliq_by_basin.values())
    parent_dir = workspace or ordered[0].parent
    if resources is not None:
        resources.check(CompilationSpaceEstimate(CompilationPhase.EXTRACTION, total_raw_bytes))

    estaf_ids_by_basin, notes_by_station = _parse_estaf_files(estaf_by_basin)

    spill_dir = tempfile.TemporaryDirectory(prefix=".es-cedex-spill-", dir=parent_dir)
    spill_root = Path(spill_dir.name)
    date_cache: dict[str, tuple[int, int, datetime]] = {}
    years: dict[int, _YearSpillState] = {}
    emitted_stations: set[str] = set()
    pool = SpillHandlePool(ES_CEDEX_MAX_OPEN_SPILLS)

    try:
        for slug in _EXPECTED_BASIN_SLUGS:
            label = f"{slug}/afliq.csv"
            allowed_ids = estaf_ids_by_basin[slug]
            prev_ord_by_sid: dict[str, int] = {}
            basin_rows = 0

            with afliq_by_basin[slug].open("rb") as raw_handle:
                header_bytes = raw_handle.readline()
                if not header_bytes:
                    raise ValueError(f"Empty {PROVIDER_ID} {label}")
                if b"\x00" in header_bytes:
                    raise ValueError(f"NUL byte is not permitted in {PROVIDER_ID} {label}")
                header_line = header_bytes.rstrip(b"\r\n").decode("iso-8859-1")
                header = tuple(_parse_afliq_line(header_line, label))
                if header != AFLIQ_HEADER:
                    raise ValueError(f"Unexpected header in {PROVIDER_ID} {label}: {header!r}")

                for raw_line in raw_handle:
                    if b"\x00" in raw_line:
                        raise ValueError(f"NUL byte is not permitted in {PROVIDER_ID} {label}")
                    line = raw_line.rstrip(b"\r\n").decode("iso-8859-1")
                    fields = _parse_afliq_line(line, label)
                    if len(fields) != 4:
                        raise ValueError(
                            f"Malformed row in {PROVIDER_ID} {label}: expected 4 columns, got {len(fields)}"
                        )

                    sid = fields[0].strip()
                    if not sid or not (sid.isascii() and sid.isdigit()):
                        raise ValueError(f"Invalid indroea {fields[0]!r} in {PROVIDER_ID} {label}")
                    if sid not in allowed_ids:
                        raise ValueError(
                            f"Orphan indroea {sid!r} in {PROVIDER_ID} {label} absent from {slug}/estaf.csv"
                        )

                    year, d_ord, _ = _parse_afliq_date(fields[1], date_cache, label=label)
                    prev_ord = prev_ord_by_sid.get(sid)
                    if prev_ord is not None and d_ord == prev_ord:
                        raise ValueError(f"Duplicate (indroea={sid!r}, fecha={fields[1]!r}) in {PROVIDER_ID} {label}")
                    if prev_ord is None or d_ord > prev_ord:
                        prev_ord_by_sid[sid] = d_ord

                    _parse_afliq_value(fields[2], "altura", label)
                    _parse_afliq_value(fields[3], "caudal", label)

                    emitted_stations.add(sid)
                    basin_rows += 1

                    state = years.get(year)
                    if state is None:
                        state = _YearSpillState(path=spill_root / f"afliq-{year:04d}.csv")
                        years[year] = state

                    station_key = sid.encode("ascii")
                    if state.last_station_key is not None and station_key < state.last_station_key:
                        state.sorted_by_station = False
                    state.last_station_key = station_key

                    normalized_line = f"{sid};{fields[1]};{fields[2]};{fields[3]}\n"
                    encoded_bytes = normalized_line.encode("utf-8")
                    state.hasher.update(encoded_bytes)
                    state.row_count += 1
                    state.bytes_written += len(encoded_bytes)
                    pool.append_line(state.path, normalized_line)

            if basin_rows == 0:
                raise ValueError(f"Header-only {PROVIDER_ID} {label} has zero observation rows")
    except BaseException:
        pool.close_all()
        spill_dir.cleanup()
        raise
    else:
        pool.close_all()

    try:
        for year, state in years.items():
            state.unit_name = f"afliq/{year:04d}/{state.hasher.hexdigest()[:16]}"

        sorted_years = sorted(years)
        total_records = sum(years[y].row_count for y in sorted_years)
        expected_emitted_rows = total_records * len(_SORTED_PRODUCTS)
        sorted_units = sorted((years[y].unit_name, years[y].row_count, years[y].row_count * 2) for y in sorted_years)
        inventory_sha256 = source_unit_inventory_fingerprint(sorted_units)

        if resources is not None:
            max_unsorted_bytes = max(
                (years[y].bytes_written for y in sorted_years if not years[y].sorted_by_station),
                default=0,
            )
            sort_workspace = (3 * max_unsorted_bytes + 1) // 2
            output_bytes = max(16 * expected_emitted_rows, total_raw_bytes // 2)
            growth = compiled_store_growth(CompilationPhase.COMPILE, len(sorted_units) * 2, output_bytes)
            resources.check(CompilationSpaceEstimate(CompilationPhase.COMPILE, growth + sort_workspace))

        series_ann_rows: list[dict[str, str | None]] = []
        for sid in sorted(emitted_stations):
            observ1, comentario = notes_by_station[sid]
            for product_id, _ in _SORTED_PRODUCTS:
                series_ann_rows.append(
                    {
                        "series_id": source_series(sid, product_id, origin="mapping").series_id,
                        "anuario_edition": edition,
                        "observ1": observ1,
                        "comentario": comentario,
                    }
                )
        series_annotations = (build_series_annotations(series_ann_rows),)
    except BaseException:
        spill_dir.cleanup()
        raise

    def batches() -> Iterator[NativeObservationBatch]:
        for prod_idx, (product_id, value_col_idx) in enumerate(_SORTED_PRODUCTS):
            is_first_product = prod_idx == 0
            is_last_product = prod_idx == len(_SORTED_PRODUCTS) - 1
            facts = physical_facts(product_id)
            source_unit_value = facts.source_unit.value
            facts_id = facts.facts_id
            series_cache: dict[str, SourceSeries] = {}

            for year in sorted_years:
                state = years[year]
                columns = _new_empty_batch_columns()
                new_series: list[SourceSeries] = []
                batch_len = 0
                unit_registered = False
                current_station: str | None = None
                seen_ordinals_for_station: set[int] = set()

                def _flush(
                    count: int,
                    *,
                    _state: _YearSpillState = state,
                    _register: bool = is_first_product,
                ) -> NativeObservationBatch:
                    nonlocal columns, new_series, unit_registered
                    units_tuple = (
                        (SourceUnitCount(_state.unit_name, _state.row_count, _state.row_count * 2),)
                        if (_register and not unit_registered)
                        else ()
                    )
                    if _register:
                        unit_registered = True
                    batch = NativeObservationBatch(
                        rows=pl.DataFrame(columns, schema=_BATCH_SCHEMA),
                        source_units=units_tuple,
                        source_contributions=(SourceUnitContribution(_state.unit_name, count),),
                        series=tuple(new_series),
                    )
                    columns = _new_empty_batch_columns()
                    new_series = []
                    return batch

                try:
                    for line in iter_station_sorted_lines(
                        state.path,
                        sorted_by_station=state.sorted_by_station,
                        sort_dir=spill_root,
                        extract_station_key=_extract_station_key,
                        batch_size=ES_CEDEX_SORT_ROWS_PER_FETCH,
                        fetch_size=ES_CEDEX_SORT_ROWS_PER_FETCH,
                    ):
                        fields = _parse_afliq_line(line, f"spill/{year:04d}")
                        sid = fields[0]
                        _, d_ord, timestamp = _parse_afliq_date(fields[1], date_cache, label=f"spill/{year:04d}")
                        if is_first_product:
                            if sid != current_station:
                                current_station = sid
                                seen_ordinals_for_station = {d_ord}
                            elif d_ord in seen_ordinals_for_station:
                                raise ValueError(
                                    f"Duplicate (indroea={sid!r}, fecha={fields[1]!r}) in {PROVIDER_ID} year {year:04d}"
                                )
                            else:
                                seen_ordinals_for_station.add(d_ord)

                        entry = series_cache.get(sid)
                        if entry is None:
                            entry = source_series(sid, product_id, origin="mapping")
                            series_cache[sid] = entry
                            new_series.append(entry)

                        numeric_value, value_state = _parse_afliq_value(
                            fields[value_col_idx], product_id, f"spill/{year:04d}"
                        )
                        columns["product"].append(product_id)
                        columns["station_id"].append(sid)
                        columns["time"].append(timestamp)
                        columns["time_zone"].append("unknown")
                        columns["value"].append(numeric_value)
                        columns["value_state"].append(value_state)
                        columns["series_id"].append(entry.series_id)
                        columns["facts_id"].append(facts_id)
                        columns["source_unit"].append(source_unit_value)
                        columns["afliq.fecha"].append(fields[1])
                        columns["afliq.altura"].append(fields[2])
                        columns["afliq.caudal"].append(fields[3])

                        batch_len += 1
                        if batch_len >= ES_CEDEX_ROWS_PER_BATCH:
                            count = batch_len
                            batch_len = 0
                            yield _flush(count)
                    if batch_len > 0:
                        count = batch_len
                        batch_len = 0
                        yield _flush(count)
                finally:
                    if is_last_product:
                        state.path.unlink(missing_ok=True)

    return ObservationBatchStream(
        observed_source_columns=ES_CEDEX_SOURCE_COLUMNS,
        batches=SpillClosingIterator(batches(), spill_dir.cleanup),
        expected_publisher_records=total_records,
        expected_emitted_rows=expected_emitted_rows,
        expected_inventory_sha256=inventory_sha256,
        series_annotations=series_annotations,
    )


__all__ = [
    "ES_CEDEX_RETAINED_COLUMNS",
    "ES_CEDEX_ROWS_PER_BATCH",
    "ES_CEDEX_SOURCE_COLUMNS",
    "ES_CEDEX_SOURCE_DISPOSITIONS",
    "PROVIDER_ID",
    "EsCedexCompileRequest",
    "compile_es_cedex",
    "decode_es_cedex_batches",
    "download_es_cedex_history",
]
