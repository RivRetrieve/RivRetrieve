"""Italy (Umbria) Regione Umbria Servizio Idrografico (``it_umbria``) bulk discovery, download, and compilation."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import tempfile
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Final, Literal
from urllib.parse import urlsplit  # noqa: TID251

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

from .config import IT_UMBRIA_LIVELLO_FILENAME, IT_UMBRIA_PORTATA_FILENAME
from .plugin import (
    IT_UMBRIA_ALLOWED_HOST as IT_UMBRIA_ALLOWED_HOST,
)
from .plugin import (
    IT_UMBRIA_BULK_POLICY as IT_UMBRIA_BULK_POLICY,
)
from .plugin import (
    IT_UMBRIA_SERVICE_ID as IT_UMBRIA_SERVICE_ID,
)
from .plugin import PROVIDER_ID
from .series import (
    EXCLUDED_NON_RIVER_IDS,
    STORICO_HEADER,
    ArchiveKind,
    product_facts,
    source_series,
)

IT_UMBRIA_PORTATA_PACKAGE_URL: Final[str] = (
    "https://dati.regione.umbria.it/api/3/action/package_show?id=servizio-idrografico-dati-idrometro-portata-storico"
)
IT_UMBRIA_LIVELLO_PACKAGE_URL: Final[str] = (
    "https://dati.regione.umbria.it/api/3/action/package_show?id=servizio-idrografico-dati-idrometro-livello-storico"
)

IT_UMBRIA_ROWS_PER_BATCH: Final[int] = 32_768
IT_UMBRIA_SORT_ROWS_PER_FETCH: Final[int] = 8_192
IT_UMBRIA_MAX_OPEN_SPILLS: Final[int] = 64

_POSIX_IFMT_MASK: Final[int] = 0o170000
_POSIX_IFLNK: Final[int] = 0o120000

_PACKAGE_SPECS: Final[tuple[tuple[ArchiveKind, str, str], ...]] = (
    ("portata", IT_UMBRIA_PORTATA_PACKAGE_URL, IT_UMBRIA_PORTATA_FILENAME),
    ("livello", IT_UMBRIA_LIVELLO_PACKAGE_URL, IT_UMBRIA_LIVELLO_FILENAME),
)

_EXPECTED_METADATA: Final[dict[ArchiveKind, tuple[str, str, str]]] = {
    "portata": ("Idrometro", "Portata", "mc/s"),
    "livello": ("Idrometro", "Idrometro", "m"),
}

# Strictly increasing UTF-8 product_id order required by compile_store_batches:
# avgday < max < min. Each entry maps (product_id, retained_tuple_value_index).
_SORTED_PRODUCTS_BY_ARCHIVE: Final[dict[ArchiveKind, tuple[tuple[str, int], ...]]] = {
    "portata": (
        ("discharge_daily_avgday", 8),
        ("discharge_daily_max", 10),
        ("discharge_daily_min", 9),
    ),
    "livello": (
        ("stage_daily_avgday", 8),
        ("stage_daily_max", 10),
        ("stage_daily_min", 9),
    ),
}

_RETAINED_FIELD_NAMES: Final[tuple[str, ...]] = (
    "ID_SENSORE_DETTAGLIO",
    "COMUNE",
    "NOME_STAZIONE",
    "LATITUDINE",
    "LONGITUDINE",
    "ANNO",
    "MESE",
    "GIORNO",
    "AVGDAY",
    "MINDAY",
    "MAXDAY",
)


def _build_archive_schema(
    prefix: str,
    *,
    archive_kind: ArchiveKind,
) -> tuple[tuple[SourceColumn, ...], tuple[SourceColumnDisposition, ...], tuple[str, ...]]:
    _, expected_tipo, expected_unit = _EXPECTED_METADATA[archive_kind]
    product_group = "discharge_daily_*" if archive_kind == "portata" else "stage_daily_*"
    columns: list[SourceColumn] = []
    dispositions: list[SourceColumnDisposition] = []
    retained: list[str] = []
    for name in STORICO_HEADER:
        qualified = f"{prefix}.{name}"
        columns.append(SourceColumn(qualified, "TEXT"))
        if name == "ID_STAZIONE":
            dispositions.append(
                SourceColumnDisposition(
                    source_column=qualified,
                    disposition=Disposition.RECONSTRUCTIBLE,
                    reconstruction_rule=f"Identical to station_id on {product_group} rows.",
                    rationale=None,
                )
            )
        elif name == "STRUMENTO":
            dispositions.append(
                SourceColumnDisposition(
                    source_column=qualified,
                    disposition=Disposition.RECONSTRUCTIBLE,
                    reconstruction_rule=f"Constant 'Idrometro' on {product_group} rows.",
                    rationale=None,
                )
            )
        elif name == "TIPO_STRUMENTO":
            dispositions.append(
                SourceColumnDisposition(
                    source_column=qualified,
                    disposition=Disposition.RECONSTRUCTIBLE,
                    reconstruction_rule=f"Constant {expected_tipo!r} on {product_group} rows.",
                    rationale=None,
                )
            )
        elif name == "UNITA_MISURA":
            dispositions.append(
                SourceColumnDisposition(
                    source_column=qualified,
                    disposition=Disposition.RECONSTRUCTIBLE,
                    reconstruction_rule=f"Constant {expected_unit!r} matching {product_group} source_unit.",
                    rationale=None,
                )
            )
        elif name == "ID_TIPOLOGIA_SENSORE":
            dispositions.append(
                SourceColumnDisposition(
                    source_column=qualified,
                    disposition=Disposition.DELIBERATELY_DISCARDED,
                    reconstruction_rule=None,
                    rationale=(
                        "Undocumented upstream join key differing across collapsed identical duplicate rows "
                        "on 8 discharge stations with zero numeric or NA value conflicts."
                    ),
                )
            )
        else:
            dispositions.append(
                SourceColumnDisposition(
                    source_column=qualified,
                    disposition=Disposition.RETAINED,
                    reconstruction_rule=None,
                    rationale=None,
                )
            )
            retained.append(qualified)
    return tuple(columns), tuple(dispositions), tuple(retained)


_PORTATA_COLS, _PORTATA_DISPS, _PORTATA_RETAINED_COLUMNS = _build_archive_schema(
    "portata_storico",
    archive_kind="portata",
)
_LIVELLO_COLS, _LIVELLO_DISPS, _LIVELLO_RETAINED_COLUMNS = _build_archive_schema(
    "livello_storico",
    archive_kind="livello",
)

IT_UMBRIA_SOURCE_COLUMNS: Final[tuple[SourceColumn, ...]] = _PORTATA_COLS + _LIVELLO_COLS
IT_UMBRIA_SOURCE_DISPOSITIONS: Final[tuple[SourceColumnDisposition, ...]] = _PORTATA_DISPS + _LIVELLO_DISPS
IT_UMBRIA_RETAINED_COLUMNS: Final[tuple[str, ...]] = _PORTATA_RETAINED_COLUMNS + _LIVELLO_RETAINED_COLUMNS

_BATCH_SCHEMA: Final[dict[str, pl.DataType]] = {
    **ENGINE_COLUMN_TYPES,
    **dict.fromkeys(IT_UMBRIA_RETAINED_COLUMNS, pl.String()),
}


@dataclass(frozen=True, slots=True)
class ItUmbriaArtifactPlan:
    """One verified daily ``storico`` ZIP artifact resolved from CKAN ``package_show``."""

    archive_kind: ArchiveKind
    filename: str
    url: str


def _validate_umbria_zip_url(url: str, *, expected_filename: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "https":
        raise ValueError(f"{PROVIDER_ID} ZIP URL must use HTTPS: {url!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{PROVIDER_ID} ZIP URL must not contain credentials: {url!r}")
    if parsed.netloc != IT_UMBRIA_ALLOWED_HOST:
        raise ValueError(f"{PROVIDER_ID} ZIP URL host must be {IT_UMBRIA_ALLOWED_HOST!r}: {url!r}")
    if parsed.fragment:
        raise ValueError(f"{PROVIDER_ID} ZIP URL must not contain a fragment: {url!r}")
    if parsed.path.rsplit("/", 1)[-1] != expected_filename:
        raise ValueError(f"{PROVIDER_ID} ZIP URL filename mismatch (expected {expected_filename!r}): {url!r}")
    return url


def _resolve_package_zip_url(payload_bytes: bytes, *, expected_filename: str, package_url: str) -> str:
    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{PROVIDER_ID} CKAN package_show response is not valid UTF-8 JSON: {package_url}") from error
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ValueError(f"{PROVIDER_ID} CKAN package_show did not report success=true: {package_url}")
    result = payload.get("result")
    resources = result.get("resources") if isinstance(result, dict) else None
    if not isinstance(resources, list):
        raise ValueError(f"{PROVIDER_ID} CKAN package_show lacks a resource list: {package_url}")

    matches: list[str] = []
    for item in resources:
        if not isinstance(item, dict):
            continue
        fmt = str(item.get("format") or "").strip().upper()
        raw_url = str(item.get("url") or "").strip()
        if not raw_url:
            continue
        candidate_name = urlsplit(raw_url).path.rsplit("/", 1)[-1]
        if fmt == "ZIP" and candidate_name == expected_filename:
            matches.append(_validate_umbria_zip_url(raw_url, expected_filename=expected_filename))
    if len(matches) != 1:
        raise ValueError(
            f"{PROVIDER_ID} CKAN package_show expected exactly 1 matching ZIP resource for "
            f"{expected_filename!r}, found {len(matches)}: {package_url}"
        )
    return matches[0]


def discover_it_umbria_artifacts(
    read_json: Callable[[str], bytes],
    *,
    max_in_flight: int = 1,
) -> tuple[ItUmbriaArtifactPlan, ...]:
    """Resolve both daily ``storico`` ZIP URLs dynamically from CKAN ``package_show``."""
    if type(max_in_flight) is not int or max_in_flight < 1:
        raise ValueError("max_in_flight must be a positive integer")
    plans: list[ItUmbriaArtifactPlan] = []
    for archive_kind, package_url, filename in _PACKAGE_SPECS:
        payload = read_json(package_url)
        resolved_url = _resolve_package_zip_url(payload, expected_filename=filename, package_url=package_url)
        plans.append(ItUmbriaArtifactPlan(archive_kind=archive_kind, filename=filename, url=resolved_url))
    return tuple(plans)


def download_it_umbria_history(
    destination: Path,
    *,
    today: date,
    transfer: BulkTransfer,
    probe: BulkProbe | None = None,
    previous_source_vintage: date | None = None,
    max_in_flight: int = 1,
) -> tuple[DownloadedBulkArtifact, ...]:
    """Discover and download both Regione Umbria daily ``storico`` ZIP archives."""
    del today, probe, previous_source_vintage
    if type(max_in_flight) is not int or max_in_flight < 1:
        raise ValueError("max_in_flight must be a positive integer")
    base = Path(destination)
    if base.exists() or base.is_symlink():
        raise FileExistsError(f'publisher artifact destination already exists: "{base}"')
    if not base.parent.is_dir():
        raise FileNotFoundError(f'publisher artifact parent does not exist: "{base.parent}"')

    def _read_package_json(url: str) -> bytes:
        with tempfile.TemporaryDirectory(prefix=".it-umbria-discovery-", dir=base.parent) as directory:
            target = Path(directory) / "package_show.json"
            transfer(url, target)
            return target.read_bytes()

    plans = discover_it_umbria_artifacts(_read_package_json, max_in_flight=max_in_flight)
    targets = tuple((base.with_name(f"{base.name}-{plan.filename}"), plan.url) for plan in plans)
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


def _classify_artifact(artifact: DownloadedBulkArtifact) -> Literal["portata", "livello"]:
    if artifact.source_vintage is not None:
        raise ValueError(f"{PROVIDER_ID} source_vintage must remain None")
    name = artifact.path.name
    if name.endswith(IT_UMBRIA_PORTATA_FILENAME):
        _validate_umbria_zip_url(artifact.url, expected_filename=IT_UMBRIA_PORTATA_FILENAME)
        return "portata"
    if name.endswith(IT_UMBRIA_LIVELLO_FILENAME):
        _validate_umbria_zip_url(artifact.url, expected_filename=IT_UMBRIA_LIVELLO_FILENAME)
        return "livello"
    raise ValueError(
        f"{PROVIDER_ID} artifact filename {name!r} does not match "
        f"{IT_UMBRIA_PORTATA_FILENAME!r} or {IT_UMBRIA_LIVELLO_FILENAME!r}"
    )


@dataclass(frozen=True, slots=True)
class ItUmbriaCompileRequest:
    """Validated inputs for compiling both Regione Umbria daily ``storico`` ZIP archives."""

    publisher_artifacts: tuple[DownloadedBulkArtifact, ...]
    destination: StoreRoot
    built_at: datetime
    compiler_version: str
    transaction: StoreTransaction | None = None
    free_space_probe: FreeSpaceProbe = available_bytes

    def __post_init__(self) -> None:
        if len(self.publisher_artifacts) != 2:
            raise ValueError(
                f"{PROVIDER_ID} compilation requires 2 publisher artifacts (portata and livello), "
                f"got {len(self.publisher_artifacts)}"
            )
        seen_kinds: set[ArchiveKind] = set()
        seen_paths: set[Path] = set()
        for artifact in self.publisher_artifacts:
            kind = _classify_artifact(artifact)
            if kind in seen_kinds:
                raise ValueError(f"Duplicate {PROVIDER_ID} {kind} artifact")
            seen_kinds.add(kind)
            resolved = artifact.path.resolve()
            if resolved in seen_paths:
                raise ValueError(f"Duplicate {PROVIDER_ID} publisher artifact path: {artifact.path.name!r}")
            seen_paths.add(resolved)


def compile_it_umbria(request: ItUmbriaCompileRequest) -> ValidatedStore:
    """Certify and publish both Regione Umbria daily ``storico`` ZIPs into one revision-12 store."""
    by_kind = {_classify_artifact(item): item for item in request.publisher_artifacts}
    ordered = (by_kind["portata"], by_kind["livello"])

    with compilation_transaction(request.destination, request.transaction) as transaction:
        artifact_paths = tuple(Path(item.path) for item in ordered)
        verified = verify_publisher_artifacts(
            tuple((item.path, item.url) for item in ordered),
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
            source_columns=IT_UMBRIA_SOURCE_COLUMNS,
            source_column_dispositions=IT_UMBRIA_SOURCE_DISPOSITIONS,
        )
        resources = CompilationResources(PROVIDER_ID, transaction.workspace, request.free_space_probe)
        return certify_store_batches(
            compile_request,
            artifact_paths,
            lambda paths: decode_it_umbria_batches(paths, workspace=transaction.workspace, resources=resources),
            transaction=transaction,
            verified_artifacts=verified,
        )


def _validate_single_csv_member(path: Path, *, archive_kind: ArchiveKind) -> zipfile.ZipInfo:
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
    except zipfile.BadZipFile as error:
        raise ValueError(f"{PROVIDER_ID} {archive_kind} payload is not a valid ZIP archive") from error
    if len(infos) != 1 or infos[0].is_dir() or not infos[0].filename.lower().endswith(".csv"):
        names = [info.filename for info in infos]
        raise ValueError(f"Expected single CSV member in {PROVIDER_ID} {archive_kind} ZIP, found {names!r}")
    mode = (infos[0].external_attr >> 16) & _POSIX_IFMT_MASK
    if mode == _POSIX_IFLNK:
        raise ValueError(f"Refused symlink member {infos[0].filename!r} in {PROVIDER_ID} {archive_kind} ZIP")
    return infos[0]


def _parse_value_token(raw: str, *, column: str, archive_kind: ArchiveKind, line_no: int) -> tuple[float | None, str]:
    token = raw.strip()
    if token == "NA":
        return None, ValueState.PUBLISHED_NULL.value
    if not token or "_" in token or not token.isascii():
        raise ValueError(f"{PROVIDER_ID} {archive_kind} non-numeric {column} {raw!r} at line {line_no}")
    try:
        numeric = float(token)
    except ValueError as error:
        raise ValueError(f"{PROVIDER_ID} {archive_kind} non-numeric {column} {raw!r} at line {line_no}") from error
    if not math.isfinite(numeric):
        raise ValueError(f"{PROVIDER_ID} {archive_kind} non-finite {column} {raw!r} at line {line_no}")
    return numeric, ValueState.PUBLISHED_VALUE.value


def _parse_calendar_date(
    year_raw: str,
    month_raw: str,
    day_raw: str,
    cache: dict[tuple[str, str, str], tuple[int, int, int, datetime]],
    *,
    archive_kind: ArchiveKind,
    line_no: int,
) -> tuple[int, int, int, datetime]:
    key = (year_raw, month_raw, day_raw)
    cached = cache.get(key)
    if cached is not None:
        return cached
    if not (
        year_raw.isascii()
        and year_raw.isdigit()
        and month_raw.isascii()
        and month_raw.isdigit()
        and day_raw.isascii()
        and day_raw.isdigit()
    ):
        raise ValueError(
            f"{PROVIDER_ID} {archive_kind} invalid calendar date ({year_raw!r}, {month_raw!r}, {day_raw!r}) "
            f"at line {line_no}"
        )
    try:
        y_i, m_i, d_i = int(year_raw), int(month_raw), int(day_raw)
        dt_val = datetime(y_i, m_i, d_i)
    except ValueError as error:
        raise ValueError(
            f"{PROVIDER_ID} {archive_kind} invalid calendar date ({year_raw!r}, {month_raw!r}, {day_raw!r}) "
            f"at line {line_no}"
        ) from error
    parsed = (y_i, m_i, d_i, dt_val)
    if len(cache) < 65_536:
        cache[key] = parsed
    return parsed


def _encode_spill_line(station_id: str, retained: tuple[str, ...]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow((station_id, *retained))
    return buf.getvalue()


def _parse_spill_line(line: str) -> list[str]:
    if '"' in line:
        return next(csv.reader([line], strict=True))
    return line.split(",")


def _extract_station_key(line: str) -> bytes:
    if line and line[0] != '"':
        sep = line.find(",")
        if sep > 0:
            return line[:sep].encode("utf-8")
    return _parse_spill_line(line)[0].encode("utf-8")


@dataclass(slots=True)
class _YearSpillState:
    path: Path
    publisher_records: int = 0
    kept_unique_rows: int = 0
    bytes_written: int = 0
    hasher: hashlib._Hash = field(default_factory=hashlib.sha256)
    sorted_by_station: bool = True
    last_station_key: bytes | None = None
    unit_name: str = ""


def _spill_storico_archive(
    archive_path: Path,
    *,
    member: str,
    archive_kind: ArchiveKind,
    spill_dir: Path,
    pool: SpillHandlePool,
    date_cache: dict[tuple[str, str, str], tuple[int, int, int, datetime]],
) -> dict[int, _YearSpillState]:
    expected_strumento, expected_tipo, expected_unit = _EXPECTED_METADATA[archive_kind]
    expected_header_set = set(STORICO_HEADER)
    years: dict[int, _YearSpillState] = {}
    sensor_by_station: dict[str, str] = {}
    seen_digest_by_key: dict[tuple[str, int, int, int], bytes] = {}
    raw_row_count = 0
    kept_row_count = 0

    with zipfile.ZipFile(archive_path) as archive, archive.open(member) as raw_stream:
        raw_header = raw_stream.readline()
        if not raw_header:
            raise ValueError(f"Empty {PROVIDER_ID} {archive_kind} CSV member {member!r}")
        if b"\x00" in raw_header:
            raise ValueError(f"NUL byte is not permitted in {PROVIDER_ID} {archive_kind} CSV")
        try:
            header_text = raw_header.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ValueError(f"Invalid UTF-8 header in {PROVIDER_ID} {archive_kind} CSV") from error
        header = [col.strip() for col in next(csv.reader([header_text], strict=True))]
        if len(header) != len(STORICO_HEADER) or set(header) != expected_header_set:
            raise ValueError(
                f"Unexpected header in {PROVIDER_ID} {archive_kind} CSV: got {header!r}, expected {list(STORICO_HEADER)!r}"
            )
        col_index = {name: idx for idx, name in enumerate(header)}
        i_sensor = col_index["ID_SENSORE_DETTAGLIO"]
        i_stazione = col_index["ID_STAZIONE"]
        i_strumento = col_index["STRUMENTO"]
        i_tipo = col_index["TIPO_STRUMENTO"]
        i_unit = col_index["UNITA_MISURA"]
        i_anno = col_index["ANNO"]
        i_mese = col_index["MESE"]
        i_giorno = col_index["GIORNO"]
        i_avg = col_index["AVGDAY"]
        i_min = col_index["MINDAY"]
        i_max = col_index["MAXDAY"]
        retained_indices = tuple(col_index[name] for name in _RETAINED_FIELD_NAMES)

        text_stream = io.TextIOWrapper(raw_stream, encoding="utf-8", errors="strict", newline="")
        reader = csv.reader(text_stream, strict=True)
        try:
            for line_no, fields in enumerate(reader, start=2):
                if not fields:
                    continue
                if any("\x00" in cell for cell in fields):
                    raise ValueError(f"NUL byte is not permitted in {PROVIDER_ID} {archive_kind} CSV at line {line_no}")
                if any("\n" in cell or "\r" in cell for cell in fields):
                    raise ValueError(
                        f"Embedded newline or carriage return is not permitted in {PROVIDER_ID} {archive_kind} CSV "
                        f"at line {line_no}"
                    )
                if len(fields) != len(STORICO_HEADER):
                    raise ValueError(
                        f"Ragged row in {PROVIDER_ID} {archive_kind} CSV at line {line_no}: "
                        f"got {len(fields)} columns, expected {len(STORICO_HEADER)}"
                    )
                raw_row_count += 1

                sid = fields[i_stazione].strip()
                if not sid:
                    raise ValueError(f"{PROVIDER_ID} {archive_kind} blank ID_STAZIONE at line {line_no}")

                y_i, m_i, d_i, _ = _parse_calendar_date(
                    fields[i_anno].strip(),
                    fields[i_mese].strip(),
                    fields[i_giorno].strip(),
                    date_cache,
                    archive_kind=archive_kind,
                    line_no=line_no,
                )

                state = years.get(y_i)
                if state is None:
                    state = _YearSpillState(path=spill_dir / f"{archive_kind}-{y_i:04d}.csv")
                    years[y_i] = state
                state.publisher_records += 1

                if sid in EXCLUDED_NON_RIVER_IDS:
                    continue

                if fields[i_strumento].strip() != expected_strumento:
                    raise ValueError(
                        f"{PROVIDER_ID} {archive_kind} unexpected STRUMENTO {fields[i_strumento]!r} at line {line_no}"
                    )
                if fields[i_tipo].strip() != expected_tipo:
                    raise ValueError(
                        f"{PROVIDER_ID} {archive_kind} unexpected TIPO_STRUMENTO {fields[i_tipo]!r} at line {line_no}"
                    )
                if fields[i_unit].strip() != expected_unit:
                    raise ValueError(
                        f"{PROVIDER_ID} {archive_kind} unexpected UNITA_MISURA {fields[i_unit]!r} at line {line_no}"
                    )

                sensor_id = fields[i_sensor].strip()
                if not sensor_id:
                    raise ValueError(
                        f"{PROVIDER_ID} {archive_kind} blank ID_SENSORE_DETTAGLIO for station {sid!r} at line {line_no}"
                    )
                prev_sensor = sensor_by_station.get(sid)
                if prev_sensor is None:
                    sensor_by_station[sid] = sensor_id
                elif prev_sensor != sensor_id:
                    raise ValueError(
                        f"{PROVIDER_ID} {archive_kind} station {sid!r} carries multiple ID_SENSORE_DETTAGLIO values: "
                        f"{prev_sensor!r} vs {sensor_id!r} at line {line_no}"
                    )

                _parse_value_token(fields[i_avg], column="AVGDAY", archive_kind=archive_kind, line_no=line_no)
                _parse_value_token(fields[i_min], column="MINDAY", archive_kind=archive_kind, line_no=line_no)
                _parse_value_token(fields[i_max], column="MAXDAY", archive_kind=archive_kind, line_no=line_no)

                retained_tuple = tuple(fields[idx] for idx in retained_indices)
                row_digest = hashlib.sha256(
                    json.dumps(retained_tuple, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                ).digest()
                dedup_key = (sid, y_i, m_i, d_i)
                prev_digest = seen_digest_by_key.get(dedup_key)
                if prev_digest is not None:
                    if prev_digest != row_digest:
                        raise ValueError(
                            f"{PROVIDER_ID} {archive_kind} conflicting duplicate for station {sid!r} "
                            f"on {y_i:04d}-{m_i:02d}-{d_i:02d} at line {line_no}"
                        )
                    continue
                seen_digest_by_key[dedup_key] = row_digest

                station_key = sid.encode("utf-8")
                if state.last_station_key is not None and station_key < state.last_station_key:
                    state.sorted_by_station = False
                state.last_station_key = station_key

                spill_line = _encode_spill_line(sid, retained_tuple)
                encoded_bytes = spill_line.encode("utf-8")
                state.hasher.update(encoded_bytes)
                state.kept_unique_rows += 1
                state.bytes_written += len(encoded_bytes)
                pool.append_line(state.path, spill_line)
                kept_row_count += 1
        except (UnicodeDecodeError, csv.Error) as error:
            raise ValueError(f"Malformed UTF-8 or CSV in {PROVIDER_ID} {archive_kind} CSV: {error}") from error

    if raw_row_count == 0:
        raise ValueError(f"Header-only {PROVIDER_ID} {archive_kind} CSV member {member!r} has no observation rows")
    if kept_row_count == 0:
        raise ValueError(f"{PROVIDER_ID} {archive_kind} CSV member {member!r} has no kept river observation rows")

    for year, state in years.items():
        state.unit_name = f"{archive_kind}/{year:04d}/{state.hasher.hexdigest()[:16]}"
    return years


def _new_empty_batch_columns() -> dict[str, list[object]]:
    return {name: [] for name in _BATCH_SCHEMA}


def decode_it_umbria_batches(
    paths: Path | tuple[Path, ...],
    *,
    workspace: Path | None = None,
    resources: CompilationResources | None = None,
) -> ObservationBatchStream:
    """Stream-validate, filter, deduplicate, and decode both daily ``storico`` ZIPs into sorted batches."""
    ordered = paths if isinstance(paths, tuple) else (paths,)
    if len(ordered) != 2:
        raise ValueError(f"{PROVIDER_ID} decode requires both portata and livello ZIP paths")
    portata_path, livello_path = ordered
    portata_info = _validate_single_csv_member(portata_path, archive_kind="portata")
    livello_info = _validate_single_csv_member(livello_path, archive_kind="livello")
    uncompressed_bytes = portata_info.file_size + livello_info.file_size

    parent_dir = workspace or portata_path.parent
    if resources is not None:
        resources.check(CompilationSpaceEstimate(CompilationPhase.EXTRACTION, uncompressed_bytes))

    spill_dir = tempfile.TemporaryDirectory(prefix=".it-umbria-spill-", dir=parent_dir)
    spill_root = Path(spill_dir.name)
    date_cache: dict[tuple[str, str, str], tuple[int, int, int, datetime]] = {}
    pool = SpillHandlePool(IT_UMBRIA_MAX_OPEN_SPILLS)
    try:
        portata_years = _spill_storico_archive(
            portata_path,
            member=portata_info.filename,
            archive_kind="portata",
            spill_dir=spill_root,
            pool=pool,
            date_cache=date_cache,
        )
        livello_years = _spill_storico_archive(
            livello_path,
            member=livello_info.filename,
            archive_kind="livello",
            spill_dir=spill_root,
            pool=pool,
            date_cache=date_cache,
        )
    except BaseException:
        pool.close_all()
        spill_dir.cleanup()
        raise
    else:
        pool.close_all()

    try:
        all_states = [*portata_years.values(), *livello_years.values()]
        total_publisher_records = sum(state.publisher_records for state in all_states)
        total_emitted_rows = sum(state.kept_unique_rows * 3 for state in all_states)
        sorted_units = sorted(
            (state.unit_name, state.publisher_records, state.kept_unique_rows * 3) for state in all_states
        )
        inventory_sha256 = source_unit_inventory_fingerprint(sorted_units)

        if resources is not None:
            max_unsorted_bytes = max(
                (state.bytes_written for state in all_states if not state.sorted_by_station),
                default=0,
            )
            sort_workspace = (3 * max_unsorted_bytes + 1) // 2
            output_bytes = max(24 * total_emitted_rows, uncompressed_bytes // 2)
            growth = compiled_store_growth(CompilationPhase.COMPILE, len(sorted_units) * 3, output_bytes)
            resources.check(CompilationSpaceEstimate(CompilationPhase.COMPILE, growth + sort_workspace))
    except BaseException:
        spill_dir.cleanup()
        raise

    zero_row_units = tuple(
        SourceUnitCount(state.unit_name, state.publisher_records, 0)
        for state in all_states
        if state.kept_unique_rows == 0
    )

    def batches() -> Iterator[NativeObservationBatch]:
        pending_zero = list(zero_row_units)
        archive_configs: tuple[
            tuple[ArchiveKind, dict[int, _YearSpillState], tuple[str, ...], tuple[str, ...]], ...
        ] = (
            ("portata", portata_years, _PORTATA_RETAINED_COLUMNS, _LIVELLO_RETAINED_COLUMNS),
            ("livello", livello_years, _LIVELLO_RETAINED_COLUMNS, _PORTATA_RETAINED_COLUMNS),
        )
        for archive_kind, year_map, active_retained_cols, null_retained_cols in archive_configs:
            products = _SORTED_PRODUCTS_BY_ARCHIVE[archive_kind]
            active_years = [year for year in sorted(year_map) if year_map[year].kept_unique_rows > 0]
            for prod_idx, (product_id, retained_val_idx) in enumerate(products):
                is_first_product = prod_idx == 0
                is_last_product = prod_idx == len(products) - 1
                facts = product_facts(product_id)
                source_unit_value = facts.source_unit.value
                facts_id = facts.facts_id
                series_cache: dict[str, SourceSeries] = {}

                for year in active_years:
                    state = year_map[year]
                    columns = _new_empty_batch_columns()
                    new_series: list[SourceSeries] = []
                    batch_len = 0
                    unit_registered = False

                    def _flush(
                        count: int,
                        *,
                        _state: _YearSpillState = state,
                        _register: bool = is_first_product,
                    ) -> NativeObservationBatch:
                        nonlocal columns, new_series, unit_registered
                        declared_units: list[SourceUnitCount] = []
                        if pending_zero:
                            declared_units.extend(pending_zero)
                            pending_zero.clear()
                        if _register and not unit_registered:
                            declared_units.append(
                                SourceUnitCount(
                                    _state.unit_name,
                                    _state.publisher_records,
                                    _state.kept_unique_rows * 3,
                                )
                            )
                            unit_registered = True
                        batch = NativeObservationBatch(
                            rows=pl.DataFrame(columns, schema=_BATCH_SCHEMA),
                            source_units=tuple(declared_units),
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
                            batch_size=IT_UMBRIA_SORT_ROWS_PER_FETCH,
                            fetch_size=IT_UMBRIA_SORT_ROWS_PER_FETCH,
                        ):
                            fields = _parse_spill_line(line)
                            sid = fields[0]
                            retained = fields[1:]
                            _, _, _, timestamp = _parse_calendar_date(
                                retained[5].strip(),
                                retained[6].strip(),
                                retained[7].strip(),
                                date_cache,
                                archive_kind=archive_kind,
                                line_no=0,
                            )
                            numeric_value, value_state = _parse_value_token(
                                retained[retained_val_idx],
                                column=_RETAINED_FIELD_NAMES[retained_val_idx],
                                archive_kind=archive_kind,
                                line_no=0,
                            )

                            entry = series_cache.get(sid)
                            if entry is None:
                                entry = source_series(sid, product_id)
                                series_cache[sid] = entry
                                new_series.append(entry)

                            columns["product"].append(product_id)
                            columns["station_id"].append(sid)
                            columns["time"].append(timestamp)
                            columns["time_zone"].append("unknown")
                            columns["value"].append(numeric_value)
                            columns["value_state"].append(value_state)
                            columns["series_id"].append(entry.series_id)
                            columns["facts_id"].append(facts_id)
                            columns["source_unit"].append(source_unit_value)
                            for col_name, cell in zip(active_retained_cols, retained, strict=True):
                                columns[col_name].append(cell)
                            for col_name in null_retained_cols:
                                columns[col_name].append(None)

                            batch_len += 1
                            if batch_len >= IT_UMBRIA_ROWS_PER_BATCH:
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
        observed_source_columns=IT_UMBRIA_SOURCE_COLUMNS,
        batches=SpillClosingIterator(batches(), spill_dir.cleanup),
        expected_publisher_records=total_publisher_records,
        expected_emitted_rows=total_emitted_rows,
        expected_inventory_sha256=inventory_sha256,
    )


__all__ = [
    "IT_UMBRIA_ALLOWED_HOST",
    "IT_UMBRIA_BULK_POLICY",
    "IT_UMBRIA_LIVELLO_FILENAME",
    "IT_UMBRIA_LIVELLO_PACKAGE_URL",
    "IT_UMBRIA_MAX_OPEN_SPILLS",
    "IT_UMBRIA_PORTATA_FILENAME",
    "IT_UMBRIA_PORTATA_PACKAGE_URL",
    "IT_UMBRIA_RETAINED_COLUMNS",
    "IT_UMBRIA_ROWS_PER_BATCH",
    "IT_UMBRIA_SERVICE_ID",
    "IT_UMBRIA_SORT_ROWS_PER_FETCH",
    "IT_UMBRIA_SOURCE_COLUMNS",
    "IT_UMBRIA_SOURCE_DISPOSITIONS",
    "PROVIDER_ID",
    "ItUmbriaArtifactPlan",
    "ItUmbriaCompileRequest",
    "compile_it_umbria",
    "decode_it_umbria_batches",
    "discover_it_umbria_artifacts",
    "download_it_umbria_history",
]
