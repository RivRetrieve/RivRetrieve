"""compile_hydat : HydatCompileRequest × HYDATSQLite → ValidatedStore.
decode_hydat_batches : HYDATSQLite → ObservationBatchStream.

The compiler unpivots publisher monthly rows into native daily observations. It
preserves the publisher's values and quality cells; the shared store reader is the
only observation query path after the certified atomic publication succeeds.

Contributed by: Thiago von Däniken
"""

from __future__ import annotations

import calendar
import math
import sqlite3
import tempfile
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Final

import polars as pl

from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.ca_eccc.annotations import (
    CA_ECCC_DLY_FLOWS_SCHEMA,
    CA_ECCC_DLY_LEVELS_SCHEMA,
)
from rivretrieve._internal.providers.ca_eccc.series import source_series
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    AnnotationSchema,
    ObservationAnnotationTable,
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
from rivretrieve._internal.store.bulk_io import SpillClosingIterator
from rivretrieve._internal.store.certification import compilation_transaction, verify_publisher_artifact
from rivretrieve._internal.store.lifecycle import StoreTransaction
from rivretrieve._internal.store.resources import (
    CompilationPhase,
    CompilationResources,
    CompilationSpaceEstimate,
    FreeSpaceProbe,
    available_bytes,
    compiled_store_growth,
    resolve_sqlite_temp_directory,
)

PROVIDER_ID: Final = ProviderId("ca_eccc")
HYDAT_MONTHS_PER_BATCH: Final = 512


@dataclass(frozen=True, slots=True)
class HydatTable:
    table_name: str
    product_id: ProductId
    value_prefix: str
    symbol_prefix: str
    annotation_schema: AnnotationSchema


HYDAT_TABLES: Final = (
    HydatTable("DLY_FLOWS", ProductId("discharge_daily_mean"), "FLOW", "FLOW_SYMBOL", CA_ECCC_DLY_FLOWS_SCHEMA),
    HydatTable("DLY_LEVELS", ProductId("stage_daily_mean"), "LEVEL", "LEVEL_SYMBOL", CA_ECCC_DLY_LEVELS_SCHEMA),
)


def _hydat_columns(table: HydatTable) -> tuple[tuple[str, str], ...]:
    monthly = [
        ("STATION_NUMBER", "TEXT"),
        ("YEAR", "INTEGER"),
        ("MONTH", "INTEGER"),
    ]
    if table.table_name == "DLY_LEVELS":
        monthly.append(("PRECISION_CODE", "INTEGER"))
    monthly.extend(
        [
            ("FULL_MONTH", "INTEGER"),
            ("NO_DAYS", "INTEGER"),
            ("MONTHLY_MEAN", "DOUBLE"),
            ("MONTHLY_TOTAL", "DOUBLE"),
            ("FIRST_DAY_MIN", "INTEGER"),
            ("MIN", "DOUBLE"),
            ("FIRST_DAY_MAX", "INTEGER"),
            ("MAX", "DOUBLE"),
        ]
    )
    for day in range(1, 32):
        monthly.extend(((f"{table.value_prefix}{day}", "DOUBLE"), (f"{table.symbol_prefix}{day}", "TEXT")))
    return tuple(monthly)


HYDAT_SOURCE_SCHEMAS: Final = {table.table_name: _hydat_columns(table) for table in HYDAT_TABLES}


HYDAT_URL_TEMPLATE: Final = "https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/Hydat_sqlite3_{vintage}.zip"


@dataclass(frozen=True, slots=True)
class DownloadedHydat:
    """Identity of the publisher artifact produced by an explicit download."""

    path: Path
    url: str
    source_vintage: date


HeadProbe = Callable[[str], int]
ArtifactTransfer = Callable[[str, Path], None]


def download_hydat(
    destination: Path,
    *,
    today: date,
    probe: HeadProbe,
    transfer: ArtifactTransfer,
    max_back_days: int = 365,
    previous_source_vintage: date | None = None,
    max_in_flight: int = 1,
) -> DownloadedHydat:
    """Resolve and transfer the latest dated HYDAT release after shared consent checks.

    Public composition owns consent, disk-space refusal and the download operation. This source operation
    only knows HYDAT's dated URL vocabulary and transfers to the already-resolved
    publisher-artifact path supplied by the composition root. Missing releases
    (HTTP 404) allow an earlier date to be tried. Other HTTP failures stop the
    search. A release older than the previous certified store is refused before
    transfer, leaving that store unchanged.
    """
    if max_back_days < 0:
        raise ValueError("HYDAT probe horizon must be non-negative")
    if type(max_in_flight) is not int or max_in_flight < 1:
        raise ValueError("max_in_flight must be a positive integer")
    target = Path(destination)
    if target.exists() or target.is_symlink():
        raise FileExistsError(f'publisher artifact destination already exists: "{target}"')
    if not target.parent.is_dir():
        raise FileNotFoundError(f'publisher artifact parent does not exist: "{target.parent}"')

    def _accept_and_transfer(vintage: date, url: str) -> DownloadedHydat:
        if previous_source_vintage is not None and vintage < previous_source_vintage:
            raise ValueError(
                f"HYDAT release would regress from certified source vintage {previous_source_vintage} "
                f"to {vintage}; the previous store is unchanged"
            )
        try:
            transfer(url, target)
            if not target.is_file():
                raise OSError("HYDAT transfer returned without creating the artifact")
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return DownloadedHydat(path=target, url=url, source_vintage=vintage)

    if max_in_flight == 1:
        for days_back in range(max_back_days + 1):
            vintage = today - timedelta(days=days_back)
            url = HYDAT_URL_TEMPLATE.format(vintage=vintage.strftime("%Y%m%d"))
            status = probe(url)
            if 200 <= status < 300:
                return _accept_and_transfer(vintage, url)
            if status != 404:
                raise OSError(f"HYDAT release probe returned HTTP {status}: {url}")
        raise FileNotFoundError(f"no HYDAT release found within {max_back_days} days of {today.isoformat()}")

    from concurrent.futures import ThreadPoolExecutor

    offset = 0
    total = max_back_days + 1
    while offset < total:
        end = min(total, offset + max_in_flight)
        wave = [
            (
                vintage := today - timedelta(days=days_back),
                HYDAT_URL_TEMPLATE.format(vintage=vintage.strftime("%Y%m%d")),
            )
            for days_back in range(offset, end)
        ]
        with ThreadPoolExecutor(max_workers=len(wave)) as executor:
            futures = [(vintage, url, executor.submit(probe, url)) for vintage, url in wave]
            matched: tuple[date, str] | None = None
            try:
                for idx, (vintage, url, future) in enumerate(futures):
                    status = future.result()
                    if 200 <= status < 300:
                        matched = (vintage, url)
                        for _v, _u, remaining in futures[idx + 1 :]:
                            remaining.cancel()
                        break
                    if status != 404:
                        for _v, _u, remaining in futures[idx + 1 :]:
                            remaining.cancel()
                        raise OSError(f"HYDAT release probe returned HTTP {status}: {url}")
            except BaseException:
                for _v, _u, remaining in futures:
                    remaining.cancel()
                raise
        if matched is not None:
            return _accept_and_transfer(*matched)
        offset = end
    raise FileNotFoundError(f"no HYDAT release found within {max_back_days} days of {today.isoformat()}")


@dataclass(frozen=True, slots=True)
class HydatCompileRequest:
    """Publisher facts and resolved paths supplied by the composition root."""

    publisher_artifact: Path
    destination: StoreRoot
    publisher_url: str
    source_vintage: date
    built_at: datetime
    compiler_version: str
    transaction: StoreTransaction | None = None
    free_space_probe: FreeSpaceProbe = available_bytes

    def __post_init__(self) -> None:
        if not isinstance(self.source_vintage, date) or isinstance(self.source_vintage, datetime):
            raise ValueError("HYDAT compilation requires publisher-dated source_vintage values")


@dataclass(frozen=True, slots=True)
class _HydatSchema:
    source_columns: tuple[SourceColumn, ...]
    dispositions: tuple[SourceColumnDisposition, ...]
    retained_names: tuple[str, ...]
    columns_by_table: dict[str, tuple[str, ...]]


def compile_hydat(request: HydatCompileRequest) -> ValidatedStore:
    """Certify and publish one complete HYDAT SQLite artifact.

    Success atomically replaces the previous store and deletes the SQLite artifact.
    Pre-commit failures restore both. A typed post-commit cleanup failure keeps the
    validated new store authoritative and reports residue.

    Disk estimates require the default SQLite VFS and SQLITE_TMPDIR/TMPDIR set
    before Python starts, then left unchanged for the process lifetime. SQLite can
    cache its initial environment; late changes are unsupported by the estimate.
    """
    with compilation_transaction(request.destination, request.transaction) as transaction:
        artifact = Path(request.publisher_artifact)
        schema = _declared_schema()
        verified = verify_publisher_artifact(artifact, request.publisher_url, transaction.root)
        compile_request = StoreCompileRequest(
            destination=request.destination,
            provider_id=PROVIDER_ID,
            compiler_version=request.compiler_version,
            built_at=request.built_at,
            source_vintage=request.source_vintage,
            publisher_artifact=verified.provenance,
            source_columns=schema.source_columns,
            source_column_dispositions=schema.dispositions,
        )
        resources = CompilationResources(
            PROVIDER_ID, transaction.workspace, request.free_space_probe, resolve_sqlite_temp_directory()
        )
        return certify_store_batches(
            compile_request,
            artifact,
            lambda path: decode_hydat_batches(
                _require_single_path(path), schema, workspace=transaction.workspace, resources=resources
            ),
            transaction=transaction,
            verified_artifacts=(verified,),
        )


def _extract_sqlite_once(
    artifact: Path,
    *,
    workspace: Path | None,
    resources: CompilationResources | None,
) -> tuple[Path, int, Callable[[], None]]:
    if not zipfile.is_zipfile(artifact):
        return artifact, artifact.stat().st_size, lambda: None
    with zipfile.ZipFile(artifact) as archive:
        members = [name for name in archive.namelist() if Path(name).suffix.lower() == ".sqlite3"]
        if len(members) != 1:
            raise ValueError(f"HYDAT ZIP must contain exactly one SQLite member; found {members!r}")
        expanded = archive.getinfo(members[0]).file_size
        if resources is not None:
            resources.check(CompilationSpaceEstimate(CompilationPhase.EXTRACTION, expanded))
        temp_dir = tempfile.TemporaryDirectory(prefix="rivretrieve-hydat-", dir=workspace or artifact.parent)
        try:
            destination = Path(temp_dir.name) / "Hydat.sqlite3"
            with archive.open(members[0]) as source, destination.open("wb") as target:
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
        except BaseException:
            temp_dir.cleanup()
            raise
        return destination, expanded, temp_dir.cleanup


def decode_hydat_batches(
    path: Path,
    declared_schema: _HydatSchema | None = None,
    *,
    workspace: Path | None = None,
    resources: CompilationResources | None = None,
) -> ObservationBatchStream:
    """decode_hydat_batches : HYDATSQLite → ObservationBatchStream."""
    artifact = Path(path)
    schema = declared_schema or _declared_schema()
    batch_schema = _hydat_batch_schema(schema)
    sqlite_path, expanded, cleanup = _extract_sqlite_once(artifact, workspace=workspace, resources=resources)
    try:
        expected_records, expected_rows, inventory_sha256 = _expected_hydat_inventory(sqlite_path, schema)
        if resources is not None:
            output = max(24 * expected_rows, (expanded + 1) // 2)
            growth = compiled_store_growth(CompilationPhase.COMPILE, expected_records, output)
            sorting = (3 * expanded + 1) // 2
            resources.check(CompilationSpaceEstimate(CompilationPhase.COMPILE, growth, sorting))
    except BaseException:
        cleanup()
        raise

    def batches() -> Iterator[NativeObservationBatch]:
        observed = _inspect_schema(sqlite_path)
        if observed.source_columns != schema.source_columns:
            raise ValueError("HYDAT source schema changed between declaration and decoding")
        connection = _open_read_only(sqlite_path)
        try:
            for table in HYDAT_TABLES:
                quoted = _quote_identifier(table.table_name)
                columns = _new_hydat_columns(batch_schema)
                symbols: list[str | None] = []
                precision_codes: list[int | None] | None = [] if table.table_name == "DLY_LEVELS" else None
                seen_stations: set[str] = set()
                series_cache: dict[str, SourceSeries] = {}
                units: list[SourceUnitCount] = []
                contributions: list[SourceUnitContribution] = []
                for source_row in _iter_hydat_source_rows(connection, quoted):
                    native = dict(source_row)
                    rowid = native.pop("__rivretrieve_rowid")
                    expected = calendar.monthrange(native["YEAR"], native["MONTH"])[1]
                    before = len(columns["station_id"])
                    _unpivot_month(
                        table, native, schema, columns, symbols, precision_codes, seen_stations, series_cache
                    )
                    actual = len(columns["station_id"]) - before
                    source_unit = f"{table.table_name}:rowid={rowid:012d}"
                    units.append(SourceUnitCount(source_unit, 1, expected))
                    contributions.append(SourceUnitContribution(source_unit, actual))
                    if len(units) == HYDAT_MONTHS_PER_BATCH:
                        frame = pl.DataFrame(columns, schema=batch_schema)
                        yield NativeObservationBatch(
                            frame,
                            tuple(units),
                            tuple(contributions),
                            tuple(series_cache[station] for station in sorted(seen_stations)),
                            annotations=_hydat_annotation_bundle(table, frame, symbols, precision_codes),
                        )
                        columns = _new_hydat_columns(batch_schema)
                        symbols = []
                        precision_codes = [] if table.table_name == "DLY_LEVELS" else None
                        seen_stations = set()
                        units = []
                        contributions = []
                if columns["station_id"]:
                    frame = pl.DataFrame(columns, schema=batch_schema)
                    yield NativeObservationBatch(
                        frame,
                        tuple(units),
                        tuple(contributions),
                        tuple(series_cache[station] for station in sorted(seen_stations)),
                        annotations=_hydat_annotation_bundle(table, frame, symbols, precision_codes),
                    )
        finally:
            connection.close()

    return ObservationBatchStream(
        schema.source_columns,
        SpillClosingIterator(batches(), cleanup),
        expected_records,
        expected_rows,
        inventory_sha256,
    )


def _iter_hydat_source_rows(connection: sqlite3.Connection, quoted_table: str):
    return connection.execute(
        f"SELECT rowid AS __rivretrieve_rowid, * FROM {quoted_table} ORDER BY YEAR, STATION_NUMBER, MONTH, rowid"
    )


def _expected_hydat_inventory(sqlite_path: Path, schema: _HydatSchema) -> tuple[int, int, str]:
    """Inventory exact monthly row identities independently from emission."""
    records = 0
    rows = 0
    observed = _inspect_schema(sqlite_path)
    if observed.source_columns != schema.source_columns:
        raise ValueError("HYDAT source schema changed before expected-cell census")
    connection = _open_read_only(sqlite_path)
    try:

        def units():
            nonlocal records, rows
            for table in HYDAT_TABLES:
                quoted = _quote_identifier(table.table_name)
                query = f"SELECT rowid, YEAR, MONTH FROM {quoted} ORDER BY rowid"
                for rowid, year, month in connection.execute(query):
                    try:
                        expected = calendar.monthrange(year, month)[1]
                    except (TypeError, ValueError, OverflowError) as error:
                        raise ValueError(f"{table.table_name} has an invalid year/month") from error
                    records += 1
                    rows += expected
                    yield f"{table.table_name}:rowid={rowid:012d}", 1, expected

        inventory_sha256 = source_unit_inventory_fingerprint(units())
    finally:
        connection.close()
    return records, rows, inventory_sha256


def _require_single_path(path: Path | tuple[Path, ...]) -> Path:
    if not isinstance(path, Path):
        raise TypeError("HYDAT compilation requires exactly one publisher artifact")
    return path


def _hydat_batch_schema(schema: _HydatSchema) -> dict[str, pl.DataType]:
    retained_set = set(schema.retained_names)
    return {
        **ENGINE_COLUMN_TYPES,
        **{
            column.name: _polars_source_type(column.type)
            for column in schema.source_columns
            if column.name in retained_set
        },
    }


def _new_hydat_columns(batch_schema: dict[str, pl.DataType]) -> dict[str, list[object]]:
    return {name: [] for name in batch_schema}


def _polars_source_type(declared: str) -> pl.DataType:
    if declared == "TEXT":
        return pl.String()
    if declared == "INTEGER":
        return pl.Int64()
    if declared == "DOUBLE":
        return pl.Float64()
    raise ValueError(f"unsupported HYDAT SQLite type: {declared}")


def _unpivot_month(
    table: HydatTable,
    source: dict[str, object],
    schema: _HydatSchema,
    columns: dict[str, list[object]],
    symbols: list[str | None],
    precision_codes: list[int | None] | None,
    seen_stations: set[str],
    series_cache: dict[str, SourceSeries],
) -> int:
    station = source["STATION_NUMBER"]
    year = source["YEAR"]
    month = source["MONTH"]
    no_days = source["NO_DAYS"]
    if not isinstance(station, str) or not station:
        raise ValueError(f"{table.table_name} has an invalid STATION_NUMBER")
    if type(year) is not int or type(month) is not int or type(no_days) is not int:
        raise TypeError(f"{table.table_name} YEAR, MONTH and NO_DAYS must be SQLite integers")
    precision_code: int | None = None
    if table.table_name == "DLY_LEVELS":
        raw_precision = source["PRECISION_CODE"]
        if raw_precision is not None and type(raw_precision) is not int:
            raise TypeError("DLY_LEVELS.PRECISION_CODE must be an SQLite integer or null")
        precision_code = raw_precision
    try:
        valid_days = calendar.monthrange(year, month)[1]
    except (ValueError, OverflowError) as error:
        raise ValueError(f"{table.table_name} has an invalid year/month") from error

    for day in range(valid_days + 1, 32):
        value_tail = source[f"{table.value_prefix}{day}"]
        symbol_tail = source[f"{table.symbol_prefix}{day}"]
        if value_tail is not None or symbol_tail is not None:
            raise ValueError(
                f"{table.table_name} has a non-null value/symbol cell after the calendar month at day {day}"
            )

    product_str = str(table.product_id)
    definition = series_cache.get(station)
    if definition is None:
        definition = source_series(station, product_str)
        series_cache[station] = definition
    seen_stations.add(station)
    facts = definition.facts[0]

    day_times: list[datetime] = []
    day_values: list[float | None] = []
    day_states: list[str] = []
    day_symbols: list[str | None] = []
    for day in range(1, valid_days + 1):
        raw_value = source[f"{table.value_prefix}{day}"]
        if raw_value is None:
            value: float | None = None
            value_state = ValueState.PUBLISHED_NULL.value
        elif isinstance(raw_value, str) and raw_value == "":
            value = None
            value_state = ValueState.PUBLISHED_BLANK.value
        elif isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
            raise TypeError(f"{table.table_name}.{table.value_prefix}{day} is not numeric, null, or blank")
        else:
            value = float(raw_value)
            if not math.isfinite(value):
                raise ValueError(
                    f"{table.table_name}.{table.value_prefix}{day} has a non-finite numeric observation "
                    f"for station {station!r}, year {year}, month {month}"
                )
            value_state = ValueState.PUBLISHED_VALUE.value
        raw_symbol = source[f"{table.symbol_prefix}{day}"]
        if raw_symbol is not None and not isinstance(raw_symbol, str):
            raise TypeError(f"{table.table_name}.{table.symbol_prefix}{day} must be SQLite text or null")
        day_times.append(datetime(year, month, day))
        day_values.append(value)
        day_states.append(value_state)
        day_symbols.append(raw_symbol)

    columns["product"].extend([product_str] * valid_days)
    columns["station_id"].extend([station] * valid_days)
    columns["time"].extend(day_times)
    columns["time_zone"].extend(["unknown"] * valid_days)
    columns["value"].extend(day_values)
    columns["value_state"].extend(day_states)
    columns["series_id"].extend([definition.series_id] * valid_days)
    columns["facts_id"].extend([facts.facts_id] * valid_days)
    columns["source_unit"].extend([facts.source_unit.value] * valid_days)

    prefix = f"{table.table_name}."
    for qualified in schema.retained_names:
        if qualified.startswith(prefix):
            columns[qualified].extend([source[qualified[len(prefix) :]]] * valid_days)
        else:
            columns[qualified].extend([None] * valid_days)

    symbols.extend(day_symbols)
    if precision_codes is not None:
        precision_codes.extend([precision_code] * valid_days)
    return valid_days


def _hydat_annotation_bundle(
    table: HydatTable,
    frame: pl.DataFrame,
    symbols: list[str | None],
    precision_codes: list[int | None] | None,
) -> AnnotationBundle:
    ann_schema = table.annotation_schema
    columns: dict[str, list[object]] = {"symbol": list(symbols)}
    if precision_codes is not None:
        columns["precision_code"] = list(precision_codes)
    obs_table = ObservationAnnotationTable.from_measured_rows(
        schema=ann_schema,
        rows=frame.rename({"product": "product_id"}),
        columns=columns,
    )
    return AnnotationBundle(observation_tables={ann_schema.schema_id: obs_table})


def _declared_schema() -> _HydatSchema:
    source_columns: list[SourceColumn] = []
    dispositions: list[SourceColumnDisposition] = []
    retained: list[str] = []
    by_table: dict[str, tuple[str, ...]] = {}
    for table in HYDAT_TABLES:
        observed = HYDAT_SOURCE_SCHEMAS[table.table_name]
        names = tuple(name for name, _type in observed)
        by_table[table.table_name] = names
        for name, declared_type in observed:
            qualified = f"{table.table_name}.{name}"
            source_columns.append(SourceColumn(qualified, declared_type))
            if name in {"STATION_NUMBER", "YEAR", "MONTH"} or (
                name.startswith(table.value_prefix) and name[len(table.value_prefix) :].isdigit()
            ):
                dispositions.append(
                    SourceColumnDisposition(
                        source_column=qualified,
                        disposition=Disposition.RECONSTRUCTIBLE,
                        reconstruction_rule=(
                            "Recover exactly from product, station_id, time, value and value_state; "
                            "group rows by the retained monthly native cells."
                        ),
                        rationale=None,
                    )
                )
            elif name.startswith(table.symbol_prefix) and name[len(table.symbol_prefix) :].isdigit():
                dispositions.append(
                    SourceColumnDisposition(
                        source_column=qualified,
                        disposition=Disposition.RECONSTRUCTIBLE,
                        reconstruction_rule=(
                            f"Recover valid calendar day cells verbatim from symbol in annotations={table.annotation_schema.schema_id} "
                            "matched by station_id and time; out-of-calendar day slots after calendar.monthrange(YEAR, MONTH)[1] are NULL."
                        ),
                        rationale=None,
                    )
                )
            elif table.table_name == "DLY_LEVELS" and name == "PRECISION_CODE":
                dispositions.append(
                    SourceColumnDisposition(
                        source_column=qualified,
                        disposition=Disposition.RECONSTRUCTIBLE,
                        reconstruction_rule=(
                            "Recover verbatim from precision_code in annotations=ca_eccc.dly_levels "
                            "grouped by station_id, time.year and time.month."
                        ),
                        rationale=None,
                    )
                )
            else:
                dispositions.append(SourceColumnDisposition(qualified, Disposition.RETAINED, None, None))
                retained.append(qualified)
    return _HydatSchema(tuple(source_columns), tuple(dispositions), tuple(retained), by_table)


def _inspect_schema(path: Path) -> _HydatSchema:
    declared = _declared_schema()
    connection = _open_read_only(path)
    try:
        for table in HYDAT_TABLES:
            info = connection.execute(f"PRAGMA table_info({_quote_identifier(table.table_name)})").fetchall()
            if not info:
                raise ValueError(f"HYDAT table {table.table_name!r} does not exist")
            observed = tuple((str(row["name"]), str(row["type"]).upper() or "NONE") for row in info)
            expected = HYDAT_SOURCE_SCHEMAS[table.table_name]
            if observed != expected:
                raise ValueError(
                    f"HYDAT table {table.table_name!r} source schema is not declaration-closed: "
                    f"expected={expected!r}; observed={observed!r}"
                )
    finally:
        connection.close()
    return declared


def _open_read_only(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(f'HYDAT publisher artifact does not exist: "{path}"')
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA schema_version").fetchone()
    except BaseException:
        connection.close()
        raise
    return connection


def _quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'
