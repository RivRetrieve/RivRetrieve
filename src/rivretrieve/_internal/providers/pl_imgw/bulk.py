"""compile_imgw : ImgwCompileRequest × IMGWArchive+ → ValidatedStore.
decode_imgw_batches : IMGWArchive+ → ObservationBatchStream.

The compiler expands every strict, headerless publisher CSV record into the three
native daily products. It retains the ten source cells byte-for-byte as decoded
text; the shared store reader is the only observation query path after publication.

Contributed by: Thiago von Däniken
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import tempfile
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Final, cast

import polars as pl

from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.pl_imgw.series import source_series
from rivretrieve._internal.providers.registration import DownloadedBulkArtifact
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
)
from rivretrieve._internal.store.bulk_io import (
    SpillClosingIterator,
    SpillHandlePool,
    iter_station_sorted_lines,
    transfer_artifacts_parallel,
)
from rivretrieve._internal.store.certification import compilation_transaction, verify_publisher_artifacts
from rivretrieve._internal.store.compiler import SourceUnitInventoryHasher
from rivretrieve._internal.store.lifecycle import StoreTransaction
from rivretrieve._internal.store.resources import (
    CompilationPhase,
    CompilationResources,
    CompilationSpaceEstimate,
    FreeSpaceProbe,
    available_bytes,
    compiled_store_growth,
)

PROVIDER_ID: Final = ProviderId("pl_imgw")
BASE_URL: Final = "https://danepubliczne.imgw.pl/data/dane_pomiarowo_obserwacyjne/dane_hydrologiczne/dobowe"
ANNUAL_URL_TEMPLATE: Final = BASE_URL + "/{year}/codz_{year}.zip"
MONTHLY_URL_TEMPLATE: Final = BASE_URL + "/{year}/codz_{year}_{month:02d}.zip"
FIRST_PUBLISHED_YEAR: Final = 1951


@dataclass(frozen=True, slots=True)
class ImgwArtifactPlan:
    """One exact official archive discovered in the publisher's index."""

    url: str
    filename: str


class _ImgwDirectoryIndex(HTMLParser):
    """Read the publisher's Apache index without accepting an arbitrary HTML page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.titles: list[str] = []
        self.headings: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.closed: set[str] = set()
        self.text = ""
        self.href: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"img", "hr", "br", "meta", "link", "input"}:
            return
        if tag in {"title", "h1", "a"}:
            self.text = ""
        if tag == "a":
            hrefs = [value for name, value in attrs if name == "href"]
            if len(hrefs) != 1 or not hrefs[0] or self.href is not None:
                raise ValueError("IMGW directory index has a malformed link")
            self.href = hrefs[0]
        self.stack.append(tag)

    def handle_data(self, data: str) -> None:
        if self.stack and self.stack[-1] in {"title", "h1", "a"}:
            self.text += data

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack.pop() != tag:
            raise ValueError("IMGW directory index has malformed HTML structure")
        self.closed.add(tag)
        if tag == "title":
            self.titles.append(self.text.strip())
        elif tag == "h1":
            self.headings.append(self.text.strip())
        elif tag == "a":
            if self.href is None:
                raise ValueError("IMGW directory index has a malformed link")
            self.links.append((self.href, self.text.strip()))
            self.href = None


def _imgw_directory_entries(content: bytes, url: str) -> tuple[str, ...]:
    """Validate an exact source index and return its unambiguous relative entries."""
    index = _ImgwDirectoryIndex()
    try:
        index.feed(content.decode("utf-8", errors="strict"))
        index.close()
    except UnicodeError as error:
        raise ValueError("IMGW directory index is not UTF-8 HTML") from error
    path = "/" + url.split("/", 3)[3].rstrip("/")
    identity = f"Index of {path}"
    if (
        index.stack
        or index.titles != [identity]
        or index.headings != [identity]
        or not {"html", "body", "table"}.issubset(index.closed)
    ):
        raise ValueError(f"IMGW directory index identity or structure is invalid: {url}")
    entries: list[str] = []
    seen: set[str] = set()
    parent = path.rsplit("/", 1)[0] + "/"
    for href, label in index.links:
        if href in seen:
            raise ValueError(f"IMGW directory index has a duplicate link: {href}")
        seen.add(href)
        if re.fullmatch(r"\?C=[NMSD];O=[AD]", href):
            continue
        if href == parent and label == "Parent Directory":
            continue
        if href != label or re.fullmatch(r"[A-Za-z0-9_.-]+/?", href) is None:
            raise ValueError(f"IMGW directory index has an unsupported link: {href}")
        entries.append(href)
    return tuple(entries)


def discover_imgw_artifacts(
    *,
    today: date,
    read_index: Callable[[str], bytes],
    first_year: int,
    max_in_flight: int = 1,
) -> tuple[ImgwArtifactPlan, ...]:
    """Discover continuous daily publication, not calendar-implied availability.

    The notice promises regeneration in monthly form but gives no precedence for
    coexisting editions. An exclusive annual or monthly listing is supported;
    overlapping editions are refused rather than selected or deduplicated.
    """
    if type(max_in_flight) is not int or max_in_flight < 1:
        raise ValueError("max_in_flight must be a positive integer")
    if not 1 < first_year <= today.year + (today.month >= 11):
        raise ValueError("IMGW publication starting year is invalid")
    root_url = BASE_URL + "/"
    entries = _imgw_directory_entries(read_index(root_url), root_url)
    years: list[int] = []
    for entry in entries:
        if entry in {"UWAGA.txt", "CODZ_publiczne_format.txt", "ZJAW_publiczne_format.txt"}:
            continue
        if re.fullmatch(r"[0-9]{4}/", entry) is None:
            raise ValueError(f"IMGW publication index contains an unsupported entry: {entry}")
        year = int(entry[:-1])
        if year < 2 or year > today.year + (today.month >= 11):
            raise ValueError(f"IMGW publication index contains an implausible year: {entry}")
        if year >= first_year:
            years.append(year)
    sorted_years = sorted(years)
    if max_in_flight == 1 or len(sorted_years) <= 1:
        year_entries = [
            (
                year,
                f"{BASE_URL}/{year}/",
                _imgw_directory_entries(read_index(f"{BASE_URL}/{year}/"), f"{BASE_URL}/{year}/"),
            )
            for year in sorted_years
        ]
    else:
        from concurrent.futures import ThreadPoolExecutor

        def _read_year(y: int) -> tuple[int, str, tuple[str, ...]]:
            url = f"{BASE_URL}/{y}/"
            return y, url, _imgw_directory_entries(read_index(url), url)

        with ThreadPoolExecutor(max_workers=min(max_in_flight, len(sorted_years))) as executor:
            futures = [executor.submit(_read_year, year) for year in sorted_years]
            year_entries = [future.result() for future in futures]

    planned: list[ImgwArtifactPlan] = []
    previous = first_year * 12
    for year, url, names in year_entries:
        periods: list[tuple[tuple[int, ...], str]] = []
        for name in names:
            # ZJAW describes a separate phenomena product, not daily CODZ values.
            if name == "UWAGA.txt" or re.fullmatch(r"zjaw_[0-9]{4}(?:_[0-9]{2})?\.zip", name):
                continue
            if _ARTIFACT_NAME.fullmatch(name) is None:
                raise ValueError(f"IMGW publication index contains an unsupported daily archive: {name}")
            artifact_year, months = _imgw_artifact_period(Path(name))
            if artifact_year != year:
                raise ValueError(f"IMGW archive disagrees with its publication directory: {name}")
            if _imgw_period_source_vintage((year, months)) > today:
                raise ValueError(f"IMGW archive declares an unfinished publication period: {name}")
            periods.append((months, name))
        for months, name in sorted(periods):
            start = year * 12 + months[0]
            if start <= previous:
                raise ValueError(f"IMGW publication periods overlap ambiguously: {name}")
            if start != previous + 1:
                raise ValueError(f"IMGW published history has a gap before {name}")
            planned.append(ImgwArtifactPlan(url + name, name))
            previous = year * 12 + months[-1]
    if not planned:
        raise ValueError("IMGW publication index contains no supported daily history")
    return tuple(planned)


# The publisher files are headerless. These stable names describe their positional
# schema without translating or coalescing any cell.
_SOURCE_FIELDS: Final = (
    "station_code",
    "station_name",
    "river_name",
    "hydrological_year",
    "month_indicator",
    "day",
    "level_cm",
    "flow_m3s",
    "temperature_c",
    "calendar_month",
)
IMGW_SOURCE_COLUMNS: Final = tuple(SourceColumn(f"IMGW_DAILY.{name}", "TEXT") for name in _SOURCE_FIELDS)
IMGW_SOURCE_DISPOSITIONS: Final = tuple(
    SourceColumnDisposition(column.name, Disposition.RETAINED, None, None) for column in IMGW_SOURCE_COLUMNS
)
_RETAINED_NAMES: Final = tuple(column.name for column in IMGW_SOURCE_COLUMNS)
_BATCH_SCHEMA: Final[dict[str, pl.DataType]] = {
    **ENGINE_COLUMN_TYPES,
    **dict.fromkeys(_RETAINED_NAMES, pl.String()),
}

_PRODUCT_COLUMNS: Final = (
    (ProductId("stage_daily"), 6, frozenset({9999.0})),
    (ProductId("discharge_daily"), 7, frozenset({99999.999})),
    (ProductId("water_temperature_daily"), 8, frozenset({99.9})),
)
_SORTED_PRODUCTS: Final = tuple(sorted(_PRODUCT_COLUMNS, key=lambda item: str(item[0])))


@dataclass(frozen=True, slots=True)
class DownloadedImgw:
    """Identity of one explicitly downloaded publisher archive."""

    path: Path
    url: str

    @property
    def source_vintage(self) -> date:
        basename = Path(self.url.rsplit("/", 1)[-1]).name
        return _imgw_period_source_vintage(_imgw_artifact_period(Path(basename)))


ArtifactTransfer = Callable[[str, Path], None]


def _imgw_period_source_vintage(period: tuple[int, tuple[int, ...]]) -> date:
    """Return the last date covered by the publisher-labelled hydrological period."""
    import calendar

    year, months = period
    last_month = months[-1]
    calendar_year = year - 1 if last_month <= 2 else year
    calendar_month = last_month + 10 if last_month <= 2 else last_month - 2
    return date(calendar_year, calendar_month, calendar.monthrange(calendar_year, calendar_month)[1])


def download_imgw_history(
    destination: Path,
    *,
    today: date,
    transfer: ArtifactTransfer,
    first_year: int | None = None,
    max_in_flight: int = 1,
) -> tuple[DownloadedImgw, ...]:
    """Download the complete currently listed history into unique artifact paths.

    The listing must be continuous within its published extent. Its coverage end
    may precede that of a previously downloaded snapshot.
    """
    import tempfile

    if type(max_in_flight) is not int or max_in_flight < 1:
        raise ValueError("max_in_flight must be a positive integer")
    base = Path(destination)

    def read_index(url: str) -> bytes:
        # Own only a unique scratch directory; never overwrite recovery inputs.
        with tempfile.TemporaryDirectory(prefix=".imgw-publication-", dir=base.parent) as directory:
            target = Path(directory) / "index.html"
            transfer(url, target)
            return target.read_bytes()

    planned = discover_imgw_artifacts(
        today=today,
        read_index=read_index,
        first_year=FIRST_PUBLISHED_YEAR if first_year is None else first_year,
        max_in_flight=max_in_flight,
    )
    targets = tuple((base.with_name(f"{base.name}-{item.filename}"), item.url) for item in planned)
    for target, _url in targets:
        if target.exists() or target.is_symlink():
            raise FileExistsError(f'publisher artifact destination already exists: "{target}"')

    def _transfer_one(target: Path, url: str) -> DownloadedImgw:
        try:
            transfer(url, target)
            if not target.is_file():
                raise OSError(f"IMGW transfer returned without creating {target.name}")
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return DownloadedImgw(target, url)

    return transfer_artifacts_parallel(targets, _transfer_one, max_in_flight=max_in_flight)


@dataclass(frozen=True, slots=True)
class ImgwCompileRequest:
    """First-artifact identity, aggregate vintage, and resolved compilation inputs."""

    publisher_artifact: Path
    destination: StoreRoot
    publisher_url: str
    source_vintage: date
    built_at: datetime
    compiler_version: str
    publisher_artifacts: tuple[DownloadedBulkArtifact | DownloadedImgw, ...] = ()
    transaction: StoreTransaction | None = None
    free_space_probe: FreeSpaceProbe = available_bytes

    def __post_init__(self) -> None:
        artifacts = self.publisher_artifacts or (DownloadedImgw(self.publisher_artifact, self.publisher_url),)
        first = artifacts[0]
        if (first.path, first.url) != (self.publisher_artifact, self.publisher_url):
            raise ValueError("singular IMGW artifact must equal the first plural artifact")
        paths = [item.path.resolve() for item in artifacts]
        urls = [item.url for item in artifacts]
        if len(paths) != len(set(paths)):
            raise ValueError("duplicate publisher artifact path")
        if len(urls) != len(set(urls)):
            raise ValueError("duplicate publisher artifact URL")
        covered: set[tuple[int, int]] = set()
        previous: tuple[int, int] | None = None
        expected_vintages: list[date] = []
        for item in artifacts:
            basename = Path(item.url.rsplit("/", 1)[-1]).name
            if not basename or not item.path.name.endswith(basename):
                raise ValueError("IMGW artifact path and URL basename disagree")
            year, months = _imgw_artifact_period(Path(basename))
            expected_url = (
                MONTHLY_URL_TEMPLATE.format(year=year, month=months[0])
                if len(months) == 1
                else ANNUAL_URL_TEMPLATE.format(year=year)
            )
            if item.url != expected_url:
                raise ValueError("IMGW artifact URL is not the exact official period template")
            expected_vintage = _imgw_period_source_vintage((year, months))
            if item.source_vintage != expected_vintage:
                raise ValueError("IMGW source vintage must equal the publisher-labelled coverage end")
            expected_vintages.append(expected_vintage)
            interval = tuple((year, month) for month in months)
            if previous is not None and interval[0] <= previous:
                raise ValueError("IMGW publisher artifacts are out of period order or overlap")
            if previous is not None:
                previous_ordinal = previous[0] * 12 + previous[1]
                next_ordinal = interval[0][0] * 12 + interval[0][1]
                if next_ordinal != previous_ordinal + 1:
                    raise ValueError("IMGW publisher artifact periods must be contiguous")
            if covered.intersection(interval):
                raise ValueError("IMGW publisher artifact coverage overlaps")
            covered.update(interval)
            previous = interval[-1]
        if self.source_vintage != max(expected_vintages):
            raise ValueError("IMGW aggregate source vintage must equal the latest artifact coverage end")


def compile_imgw(request: ImgwCompileRequest) -> ValidatedStore:
    """Certify and publish the ordered IMGW archives as one store."""
    with compilation_transaction(request.destination, request.transaction) as transaction:
        downloaded = request.publisher_artifacts or (
            DownloadedImgw(Path(request.publisher_artifact), request.publisher_url),
        )
        artifacts = tuple(Path(item.path) for item in downloaded)
        verified = verify_publisher_artifacts(
            tuple((Path(item.path), item.url) for item in downloaded),
            transaction.root,
        )
        provenance = tuple(item.provenance for item in verified)
        compile_request = StoreCompileRequest(
            destination=request.destination,
            provider_id=PROVIDER_ID,
            compiler_version=request.compiler_version,
            built_at=request.built_at,
            source_vintage=request.source_vintage,
            publisher_artifact=provenance[0],
            publisher_artifacts=provenance,
            source_columns=IMGW_SOURCE_COLUMNS,
            source_column_dispositions=IMGW_SOURCE_DISPOSITIONS,
        )
        resources = CompilationResources(PROVIDER_ID, transaction.workspace, request.free_space_probe)
        return certify_store_batches(
            compile_request,
            artifacts,
            lambda paths: decode_imgw_batches(paths, workspace=transaction.workspace, resources=resources),
            transaction=transaction,
            verified_artifacts=verified,
        )


IMGW_ROWS_PER_BATCH: Final = 65_536
IMGW_SORT_ROWS_PER_FETCH: Final = 1_024
_ARTIFACT_NAME = re.compile(r"codz_(?P<year>[0-9]{4})(?:_(?P<month>[0-9]{2}))?\.zip$")


@dataclass(slots=True)
class _ImgwYearSpillState:
    year: int
    path: Path
    row_count: int = 0
    bytes_written: int = 0
    sorted_by_station: bool = True
    last_station_key: bytes | None = None


def _validated_zip_csv_size(path: Path) -> int:
    artifact = Path(path)
    if not artifact.is_file():
        raise FileNotFoundError(f'IMGW publisher artifact does not exist: "{artifact}"')
    try:
        with zipfile.ZipFile(artifact) as archive:
            members = sorted(
                (info for info in archive.infolist() if not info.is_dir()),
                key=lambda info: info.filename.encode("utf-8"),
            )
            if len(members) != 1 or Path(members[0].filename).suffix.lower() != ".csv":
                raise ValueError("IMGW ZIP archive must contain exactly one CSV member")
            return members[0].file_size
    except zipfile.BadZipFile as error:
        raise ValueError("IMGW publisher artifact is not a valid ZIP") from error


def _extract_spill_station_key(line: str) -> bytes:
    return cast(str, json.loads(line)[0]).encode("utf-8")


def _iter_spilled_year_records(
    state: _ImgwYearSpillState,
    sort_dir: Path,
    *,
    persist_sorted: bool,
) -> Iterator[list[object]]:
    if state.sorted_by_station or not persist_sorted:
        for line in iter_station_sorted_lines(
            state.path,
            sorted_by_station=state.sorted_by_station,
            sort_dir=sort_dir,
            extract_station_key=_extract_spill_station_key,
            batch_size=IMGW_ROWS_PER_BATCH,
            fetch_size=IMGW_SORT_ROWS_PER_FETCH,
        ):
            yield cast(list[object], json.loads(line))
        return

    sorted_path = sort_dir / f"imgw-{state.year:04d}.sorted.jsonl"
    completed = False
    try:
        with sorted_path.open("w", encoding="utf-8", newline="") as handle:
            for line in iter_station_sorted_lines(
                state.path,
                sorted_by_station=False,
                sort_dir=sort_dir,
                extract_station_key=_extract_spill_station_key,
                batch_size=IMGW_ROWS_PER_BATCH,
                fetch_size=IMGW_SORT_ROWS_PER_FETCH,
            ):
                handle.write(line + "\n")
                yield cast(list[object], json.loads(line))
        completed = True
    finally:
        if completed:
            state.path.unlink(missing_ok=True)
            state.path = sorted_path
            state.sorted_by_station = True
        else:
            sorted_path.unlink(missing_ok=True)


def _new_empty_batch_columns() -> dict[str, list[object]]:
    return {name: [] for name in _BATCH_SCHEMA}


def decode_imgw_batches(
    paths: Path | tuple[Path, ...],
    *,
    workspace: Path | None = None,
    resources: CompilationResources | None = None,
) -> ObservationBatchStream:
    """decode_imgw_batches : IMGWArchive+ → ObservationBatchStream."""
    ordered = paths if isinstance(paths, tuple) else (paths,)
    periods = tuple(_imgw_artifact_period(path) for path in ordered)
    expanded = sum(_validated_zip_csv_size(path) for path in ordered)
    if resources is not None:
        resources.check(CompilationSpaceEstimate(CompilationPhase.EXTRACTION, expanded))

    spill_dir = tempfile.TemporaryDirectory(prefix=".pl-imgw-spill-", dir=workspace or ordered[0].parent)
    spill_root = Path(spill_dir.name)
    years: dict[int, _ImgwYearSpillState] = {}
    inventory_hasher = SourceUnitInventoryHasher()
    total_records = 0

    try:
        with SpillHandlePool() as pool:
            for artifact_index, (path, period) in enumerate(zip(ordered, periods, strict=True)):
                artifact_records = 0
                for ordinal, source in enumerate(_iter_imgw_raw_records(path), start=1):
                    station, calendar_year, calendar_month, day, product_values = _parse_and_validate_record(
                        source, path.name, ordinal, expected_period=period
                    )
                    unit = _imgw_source_unit(artifact_index, ordinal, source)
                    inventory_hasher.update(unit.source_unit, unit.publisher_records, unit.expected_emitted_rows)
                    state = years.get(calendar_year)
                    if state is None:
                        state = _ImgwYearSpillState(
                            year=calendar_year, path=spill_root / f"imgw-{calendar_year:04d}.jsonl"
                        )
                        years[calendar_year] = state
                    station_key = station.encode("utf-8")
                    if state.last_station_key is not None and station_key < state.last_station_key:
                        state.sorted_by_station = False
                    state.last_station_key = station_key

                    spill_line = (
                        json.dumps(
                            [station, unit.source_unit, calendar_month, day, *product_values, *source],
                            separators=(",", ":"),
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                    pool.append_line(state.path, spill_line)
                    state.row_count += 1
                    state.bytes_written += len(spill_line.encode("utf-8"))
                    artifact_records += 1
                    total_records += 1
                if artifact_records == 0:
                    raise ValueError("IMGW publisher artifact contains no logical CSV records")

        expected_rows = total_records * len(_SORTED_PRODUCTS)
        inventory_sha256 = inventory_hasher.hexdigest()
        if resources is not None:
            max_unsorted_bytes = max(
                (state.bytes_written for state in years.values() if not state.sorted_by_station),
                default=0,
            )
            sorting = (3 * max_unsorted_bytes + 1) // 2
            output = 24 * expected_rows + 3 * max(0, expanded - 80 * total_records)
            growth = compiled_store_growth(CompilationPhase.COMPILE, total_records, output)
            resources.check(CompilationSpaceEstimate(CompilationPhase.COMPILE, growth + sorting))
    except BaseException:
        spill_dir.cleanup()
        raise

    sorted_years = sorted(years)
    last_product_idx = len(_SORTED_PRODUCTS) - 1

    def batches() -> Iterator[NativeObservationBatch]:
        for product_idx, (product, _val_idx, _sentinels) in enumerate(_SORTED_PRODUCTS):
            product_str = str(product)
            series_cache: dict[str, SourceSeries] = {}
            is_first_product = product_idx == 0
            is_last_product = product_idx == last_product_idx
            val_offset = 4 + 2 * product_idx
            state_offset = 5 + 2 * product_idx

            for year in sorted_years:
                state = years[year]
                columns = _new_empty_batch_columns()
                units: list[SourceUnitCount] = []
                contributions: Counter[str] = Counter()
                seen_stations: set[str] = set()
                batch_len = 0
                try:
                    for record in _iter_spilled_year_records(
                        state,
                        spill_root,
                        persist_sorted=is_first_product,
                    ):
                        station = cast(str, record[0])
                        unit_id = cast(str, record[1])
                        cal_month = cast(int, record[2])
                        day = cast(int, record[3])
                        definition = series_cache.get(station)
                        if definition is None:
                            definition = source_series(station, product_str)
                            series_cache[station] = definition
                        seen_stations.add(station)
                        facts = definition.facts[0]

                        columns["product"].append(product_str)
                        columns["station_id"].append(station)
                        columns["time"].append(datetime(year, cal_month, day))
                        columns["time_zone"].append("unknown")
                        columns["value"].append(record[val_offset])
                        columns["value_state"].append(record[state_offset])
                        columns["series_id"].append(definition.series_id)
                        columns["facts_id"].append(facts.facts_id)
                        columns["source_unit"].append(facts.source_unit.value)
                        for col_name, cell in zip(_RETAINED_NAMES, record[10:], strict=True):
                            columns[col_name].append(cell)

                        if is_first_product:
                            units.append(SourceUnitCount(unit_id, 1, len(_SORTED_PRODUCTS)))
                        contributions[unit_id] += 1
                        batch_len += 1
                        if batch_len == IMGW_ROWS_PER_BATCH:
                            yield NativeObservationBatch(
                                pl.DataFrame(columns, schema=_BATCH_SCHEMA),
                                tuple(units),
                                tuple(
                                    SourceUnitContribution(name, count) for name, count in sorted(contributions.items())
                                ),
                                tuple(series_cache[st] for st in sorted(seen_stations)),
                            )
                            columns = _new_empty_batch_columns()
                            units = []
                            contributions = Counter()
                            seen_stations = set()
                            batch_len = 0
                    if batch_len > 0:
                        yield NativeObservationBatch(
                            pl.DataFrame(columns, schema=_BATCH_SCHEMA),
                            tuple(units),
                            tuple(SourceUnitContribution(name, count) for name, count in sorted(contributions.items())),
                            tuple(series_cache[st] for st in sorted(seen_stations)),
                        )
                finally:
                    if is_last_product:
                        state.path.unlink(missing_ok=True)

    return ObservationBatchStream(
        IMGW_SOURCE_COLUMNS,
        SpillClosingIterator(batches(), spill_dir.cleanup),
        total_records,
        expected_rows,
        inventory_sha256,
    )


def _imgw_source_unit(artifact_index: int, ordinal: int, source: tuple[str, ...]) -> SourceUnitCount:
    encoded = json.dumps(source, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    record_sha = hashlib.sha256(encoded).hexdigest()
    identity = f"{artifact_index:06d}:{ordinal:012d}:{record_sha}"
    return SourceUnitCount(identity, 1, len(_SORTED_PRODUCTS))


def _imgw_artifact_period(path: Path) -> tuple[int, tuple[int, ...]]:
    match = _ARTIFACT_NAME.search(path.name)
    if match is None:
        raise ValueError(f"IMGW artifact name does not declare its publication period: {path.name}")
    year = int(match.group("year"))
    if year < 2:
        raise ValueError(f"IMGW artifact has invalid hydrological year: {path.name}")
    month_text = match.group("month")
    if month_text is None:
        return year, tuple(range(1, 13))
    month = int(month_text)
    if month < 1 or month > 12:
        raise ValueError(f"IMGW artifact has invalid hydrological month: {path.name}")
    return year, (month,)


def _iter_imgw_raw_records(path: Path):
    import itertools

    artifact = Path(path)
    if not artifact.is_file():
        raise FileNotFoundError(f'IMGW publisher artifact does not exist: "{artifact}"')
    try:
        with zipfile.ZipFile(artifact) as archive:
            members = sorted(
                (info for info in archive.infolist() if not info.is_dir()),
                key=lambda info: info.filename.encode("utf-8"),
            )
            if len(members) != 1 or Path(members[0].filename).suffix.lower() != ".csv":
                raise ValueError("IMGW ZIP archive must contain exactly one CSV member")
            info = members[0]
            period_match = _ARTIFACT_NAME.search(artifact.name)
            assert period_match is not None
            declared_archive = period_match.group(0)
            expected_member = Path(declared_archive).with_suffix(".csv").name
            if Path(info.filename).name != expected_member:
                raise ValueError("IMGW ZIP member name does not match the publisher artifact period")
            with archive.open(info) as probe:
                encoding = "utf-8-sig" if probe.read(3).startswith(b"\xef\xbb\xbf") else "cp1250"
            with archive.open(info) as raw:
                text = io.TextIOWrapper(cast(Any, raw), encoding=encoding, errors="strict", newline="")
                first = text.readline()
                if not first:
                    return
                delimiter = ";" if ";" in first else ","
                lines = itertools.chain((first,), text)
                reader = csv.reader(lines, delimiter=delimiter, strict=True)
                for line_number, record in enumerate(reader, start=1):
                    if not record or (len(record) == 1 and record[0] == ""):
                        continue
                    if delimiter == "," and len(record) == 1:
                        record = next(csv.reader((record[0],), delimiter=",", strict=True))
                    if len(record) != len(_SOURCE_FIELDS):
                        raise ValueError(
                            f"IMGW member {info.filename!r} row {line_number} has {len(record)} source columns; expected {len(_SOURCE_FIELDS)}"
                        )
                    yield tuple(record)
    except zipfile.BadZipFile as error:
        raise ValueError("IMGW publisher artifact is not a valid ZIP") from error


def _parse_and_validate_record(
    source: tuple[str, ...],
    member: str,
    ordinal: int,
    *,
    expected_period: tuple[int, tuple[int, ...]] | None = None,
) -> tuple[str, int, int, int, list[object]]:
    station = source[0].strip()
    if not station:
        raise ValueError(f"IMGW member {member!r} row {ordinal} has a blank station code")
    hydrological_year = _integer(source[3], member, ordinal, "hydrological_year")
    hydrological_month = _integer(source[4], member, ordinal, "month_indicator")
    if expected_period is not None:
        expected_year, expected_months = expected_period
        if hydrological_year != expected_year or hydrological_month not in expected_months:
            raise ValueError(
                f"IMGW filename publication period disagrees with hydrological year/month in {member!r} row {ordinal}"
            )
    if not 1 <= hydrological_month <= 12:
        raise ValueError(f"IMGW member {member!r} row {ordinal} has invalid month_indicator")
    day = _integer(source[5], member, ordinal, "day")
    calendar_month = (hydrological_month + 9) % 12 + 1
    if source[9].strip() and _integer(source[9], member, ordinal, "calendar_month") != calendar_month:
        raise ValueError(f"IMGW member {member!r} row {ordinal} has inconsistent month indicators")
    calendar_year = hydrological_year - 1 if hydrological_month <= 2 else hydrological_year
    try:
        datetime(calendar_year, calendar_month, day)
    except ValueError as error:
        raise ValueError(f"IMGW member {member!r} row {ordinal} has an invalid calendar date") from error
    product_values: list[object] = []
    for _product, value_index, null_sentinels in _SORTED_PRODUCTS:
        value, state = _native_value(source[value_index], member, ordinal, _SOURCE_FIELDS[value_index], null_sentinels)
        product_values.append(value)
        product_values.append(state)
    return station, calendar_year, calendar_month, day, product_values


def _integer(raw: str, member: str, ordinal: int, field: str) -> int:
    try:
        return int(raw.strip())
    except ValueError as error:
        raise ValueError(f"IMGW member {member!r} row {ordinal} has invalid {field}") from error


def _native_value(
    raw: str,
    member: str,
    ordinal: int,
    field: str,
    null_sentinels: frozenset[float],
) -> tuple[float | None, str]:
    stripped = raw.strip()
    if stripped == "":
        return None, ValueState.PUBLISHED_BLANK.value
    try:
        value = float(stripped)
    except ValueError as error:
        raise ValueError(f"IMGW member {member!r} row {ordinal} has non-numeric {field}") from error
    if not math.isfinite(value):
        raise ValueError(f"IMGW member {member!r} row {ordinal} has non-finite {field}")
    if value in null_sentinels:
        return None, ValueState.PUBLISHED_NULL.value
    return value, ValueState.PUBLISHED_VALUE.value
