"""validate_store : StoreRoot × ProviderId → ValidatedStore ⊎ StoreRefusal."""

from __future__ import annotations

import hashlib
import json
import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from functools import lru_cache
from importlib import resources
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, NewType, NoReturn, cast

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from rivretrieve._internal.acquisition_dependencies import source_call_dependencies
from rivretrieve._internal.coverage import CoverageInterval, RequestedInterval
from rivretrieve._internal.engine import ZoneValue
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.publication_identity import publication_identity_fields
from rivretrieve._internal.source_annotations import (
    OBSERVATION_STRUCTURAL_SCHEMA,
    AnnotationSchema,
    AnnotationScope,
    SeriesAnnotationTable,
    decode_observation_table_from_parquet,
    load_annotation_schema,
    load_series_annotations,
)
from rivretrieve._internal.source_series import (
    InventorySnapshot,
    OutcomeStatus,
    PhysicalFacts,
    RetrievalOutcome,
    SourceIdentity,
    SourceSeries,
    admission,
)
from rivretrieve._internal.store.compatibility import required_source_call_fields
from rivretrieve._internal.store.provenance import decode_source_call
from rivretrieve._internal.time_axis import TimeAxis, axis_time_expression, timestamp_on_axis

StoreRoot = NewType("StoreRoot", Path)
PartitionIdentifier = NewType("PartitionIdentifier", str)
ArtifactChecksum = NewType("ArtifactChecksum", str)
SourceSchemaFingerprint = NewType("SourceSchemaFingerprint", str)


class Disposition(StrEnum):
    RETAINED = "retained"
    RECONSTRUCTIBLE = "reconstructible"
    DELIBERATELY_DISCARDED = "deliberately_discarded"


@dataclass(frozen=True, slots=True)
class SourceColumn:
    name: str
    type: str


@dataclass(frozen=True, slots=True)
class SourceSchema:
    columns: tuple[SourceColumn, ...]
    fingerprint: SourceSchemaFingerprint


@dataclass(frozen=True, slots=True)
class SourceColumnDisposition:
    source_column: str
    disposition: Disposition
    reconstruction_rule: str | None
    rationale: str | None


@dataclass(frozen=True, slots=True)
class PublisherArtifact:
    url: str
    sha256: ArtifactChecksum


@dataclass(frozen=True, slots=True)
class StoreManifest:
    """Manifest of a compiled bulk store.

    Attributes
    ----------
    format_version : int
        Compiled layout revision, 12.
    provider_id : ProviderId
        Provider whose native observations are stored.
    compiler_version : str
        Software version used to compile the store.
    built_at : datetime
        UTC build instant.
    source_vintage : datetime.date or None
        Identifies the source publication state the store was compiled from.
        Its derivation depends on the provider: for example, the date of a
        dated publisher release, or the last date covered by the latest
        published period. ``None`` when the publisher supplies no established
        publication or coverage-end date (retrieval time, HTTP modification
        time, archive entry timestamps, and observed dates never substitute).
        It is not a freshness verdict. ``download`` passes it to the provider,
        which can refuse a new download whose published history would end earlier.
    publisher_artifact : PublisherArtifact
        First publisher artifact identity, retained for single-artifact access.
    publisher_artifacts : tuple[PublisherArtifact, ...]
        Ordered artifact URLs and SHA-256 checksums. These identify deleted inputs.
    source_schema : SourceSchema
        Native column names, types and schema fingerprint.
    source_column_dispositions : tuple[SourceColumnDisposition, ...]
        Retained, reconstructible or deliberately discarded fields and rationale.
    partition_row_counts : Mapping[PartitionIdentifier, int]
        Exact physical row counts keyed by product/year.
    annotation_schemas : tuple[AnnotationSchema, ...]
        Declared observation- and series-grain annotation schemas stored here.
    annotation_partition_row_counts : Mapping[PartitionIdentifier, int]
        Exact row counts keyed by annotation partition identifier.
    series_annotations : tuple[SeriesAnnotationTable, ...]
        Non-identity source-series annotation tables keyed by ``series_id``.
    """

    format_version: Literal[12]
    provider_id: ProviderId
    compiler_version: str
    built_at: datetime
    source_vintage: date | None
    publisher_artifact: PublisherArtifact
    publisher_artifacts: tuple[PublisherArtifact, ...]
    source_schema: SourceSchema
    source_column_dispositions: tuple[SourceColumnDisposition, ...]
    partition_row_counts: Mapping[PartitionIdentifier, int]
    series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    outcomes: tuple[RetrievalOutcome, ...] = ()
    issues: tuple[Issue, ...] = ()
    source_calls: tuple[dict[str, object], ...] = ()
    annotation_schemas: tuple[AnnotationSchema, ...] = ()
    annotation_partition_row_counts: Mapping[PartitionIdentifier, int] = field(default_factory=dict)
    series_annotations: tuple[SeriesAnnotationTable, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "partition_row_counts", MappingProxyType(dict(self.partition_row_counts)))
        object.__setattr__(
            self,
            "annotation_partition_row_counts",
            MappingProxyType(dict(self.annotation_partition_row_counts)),
        )

    @property
    def all_partition_row_counts(self) -> Mapping[PartitionIdentifier, int]:
        return MappingProxyType({**self.partition_row_counts, **self.annotation_partition_row_counts})


@dataclass(frozen=True, slots=True)
class AccumulatedStoreManifest:
    """Manifest of accumulated live parse output.

    Attributes
    ----------
    format_version : int
        Accumulated layout revision, 11.
    provider_id : ProviderId
        Provider whose native observations are stored.
    built_at : datetime
        UTC store write instant.
    coverage : tuple[CoverageInterval, ...]
        Successfully retrieved series intervals and source retrieval instants.
    partition_row_counts : Mapping[PartitionIdentifier, int]
        Exact physical row counts keyed by product/year.
    annotation_schemas : tuple[AnnotationSchema, ...]
        Declared observation- and series-grain annotation schemas stored here.
    annotation_partition_row_counts : Mapping[PartitionIdentifier, int]
        Exact row counts keyed by annotation partition identifier.
    series_annotations : tuple[SeriesAnnotationTable, ...]
        Non-identity source-series annotation tables keyed by ``series_id``.
    """

    format_version: Literal[11]
    provider_id: ProviderId
    built_at: datetime
    coverage: tuple[CoverageInterval, ...]
    partition_row_counts: Mapping[PartitionIdentifier, int]
    series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    outcomes: tuple[RetrievalOutcome, ...] = ()
    issues: tuple[Issue, ...] = ()
    source_calls: tuple[dict[str, object], ...] = ()
    annotation_schemas: tuple[AnnotationSchema, ...] = ()
    annotation_partition_row_counts: Mapping[PartitionIdentifier, int] = field(default_factory=dict)
    series_annotations: tuple[SeriesAnnotationTable, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "partition_row_counts", MappingProxyType(dict(self.partition_row_counts)))
        object.__setattr__(
            self,
            "annotation_partition_row_counts",
            MappingProxyType(dict(self.annotation_partition_row_counts)),
        )

    @property
    def all_partition_row_counts(self) -> Mapping[PartitionIdentifier, int]:
        return MappingProxyType({**self.partition_row_counts, **self.annotation_partition_row_counts})


@dataclass(frozen=True, slots=True)
class ValidatedStore:
    """A store whose manifest and physical partitions passed validation.

    Attributes
    ----------
    root : StoreRoot
        Resolved local store path.
    manifest : StoreManifest or AccumulatedStoreManifest
        Validated manifest. download returns a compiled StoreManifest.
    partition_files : Mapping[PartitionIdentifier, pathlib.Path]
        Read-only product/year partition paths.
    annotation_partition_files : Mapping[PartitionIdentifier, pathlib.Path]
        Read-only observation-annotation partition paths.
    """

    root: StoreRoot
    manifest: StoreManifest | AccumulatedStoreManifest
    partition_files: Mapping[PartitionIdentifier, Path]
    annotation_partition_files: Mapping[PartitionIdentifier, Path] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "partition_files", MappingProxyType(dict(self.partition_files)))
        object.__setattr__(self, "annotation_partition_files", MappingProxyType(dict(self.annotation_partition_files)))

    @property
    def all_partition_files(self) -> Mapping[PartitionIdentifier, Path]:
        return MappingProxyType({**self.partition_files, **self.annotation_partition_files})


class StoreRefusalKind(StrEnum):
    INCOMPATIBLE = "incompatible"
    MALFORMED = "malformed"


@dataclass(frozen=True, slots=True)
class StoreRefusal:
    kind: StoreRefusalKind
    store: StoreRoot
    provider_id: ProviderId
    defect: str

    @property
    def rebuild_instruction(self) -> str:
        return f'rivretrieve.download("{self.provider_id}")'


class ObservationStoreRefusedError(FatalContractError):
    """Raised when an existing local observation store is malformed or incompatible.

    ``refusal`` records the kind (``malformed`` or ``incompatible``), the store
    path, the provider and the defect. The store is left in place. Rebuild a
    compiled store with ``download`` or remove an accumulated store with
    ``clear_cache``.
    """

    refusal: StoreRefusal

    def __init__(self, refusal: StoreRefusal) -> None:
        self.refusal = refusal
        label = refusal.kind.value.capitalize()
        message = (
            f'{label} observation store at "{refusal.store}": {refusal.defect}. '
            f"For a compiled store rebuild it with {refusal.rebuild_instruction}; "
            f'for an accumulated store clear it with rivretrieve.clear_cache("{refusal.provider_id}")'
        )
        super().__init__(message)


class _JSONObject(list[tuple[str, object]]):
    pass


class _DuplicateJSONKeyError(Exception):
    pass


def _reject_json_constant(value: str) -> NoReturn:
    raise ValueError(value)


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise _DuplicateJSONKeyError()
    return result


_PARTITION_FILE = re.compile(r"product=[^/=]+/year=[0-9]{4}/[^/]+\.parquet")
_ANN_PARTITION_FILE = re.compile(r"product=[^/=]+/year=[0-9]{4}/annotations=[^/]+/[^/]+\.parquet")
_PARTITION_DIRECTORY = re.compile(r"product=[^/=]+/year=[0-9]{4}")
_ANN_PARTITION_DIRECTORY = re.compile(r"product=[^/=]+/year=[0-9]{4}/annotations=[^/]+")
_REQUIRED_FIELD_NAMES = (
    "station_id",
    "time",
    "time_zone",
    "value",
    "value_state",
    "series_id",
    "facts_id",
    "source_unit",
)


def _refuse(
    kind: StoreRefusalKind,
    store: StoreRoot,
    provider_id: ProviderId,
    defect: str,
) -> NoReturn:
    raise ObservationStoreRefusedError(StoreRefusal(kind, store, provider_id, defect))


def _materialize_json(value: object, path: tuple[str, ...]) -> object:
    if isinstance(value, _JSONObject):
        result: dict[str, object] = {}
        for key, member in value:
            member_path = (*path, key)
            if key in result:
                raise ValueError(".".join(member_path))
            result[key] = _materialize_json(member, member_path)
        return result
    if isinstance(value, list):
        return [_materialize_json(member, (*path, str(index))) for index, member in enumerate(value)]
    return value


def _read_manifest_bytes(store: StoreRoot, provider_id: ProviderId) -> bytes:
    try:
        return (Path(store) / "manifest.json").read_bytes()
    except OSError:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "manifest.io:manifest.json")


def _parse_raw_manifest_bytes(manifest_bytes: bytes, store: StoreRoot, provider_id: ProviderId) -> dict[str, Any]:
    try:
        manifest_text = manifest_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "manifest.utf8:manifest.json")
    try:
        materialized = json.loads(
            manifest_text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except _DuplicateJSONKeyError:
        try:
            parsed = json.loads(
                manifest_text,
                object_pairs_hook=_JSONObject,
                parse_constant=_reject_json_constant,
            )
        except (json.JSONDecodeError, ValueError):
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "manifest.json:syntax")
        try:
            materialized = _materialize_json(parsed, ())
        except ValueError as error:
            _refuse(
                StoreRefusalKind.MALFORMED,
                store,
                provider_id,
                f"manifest.json:duplicate:{error}",
            )
    except (json.JSONDecodeError, ValueError):
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "manifest.json:syntax")
    if not isinstance(materialized, dict):
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "manifest.root:type")
    return cast(dict[str, Any], materialized)


def _read_raw_manifest(store: StoreRoot, provider_id: ProviderId) -> dict[str, Any]:
    return _parse_raw_manifest_bytes(_read_manifest_bytes(store, provider_id), store, provider_id)


def _check_revision(raw: dict[str, Any], store: StoreRoot, provider_id: ProviderId) -> None:
    if "format_version" not in raw:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "manifest.required:format_version")
    version = raw["format_version"]
    if type(version) is not int:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "manifest.type:format_version")
    if version not in (11, 12):
        _refuse(
            StoreRefusalKind.INCOMPATIBLE,
            store,
            provider_id,
            f"unsupported format revision {version!r}",
        )
    if (
        version == 11
        and isinstance(raw.get("source_calls"), list)
        and any(
            isinstance(call, dict) and "call_id" in call and field not in call
            for call in raw["source_calls"]
            for field in required_source_call_fields(str(provider_id))
        )
    ):
        _refuse(
            StoreRefusalKind.INCOMPATIBLE,
            store,
            provider_id,
            f"{provider_id} cache lacks required acquisition evidence; clear_cache before refreshing. "
            "Refresh creates new acquisition history, not restoration of the original calls.",
        )


def _schema_error_path(error: Any, raw: dict[str, Any]) -> str:
    path = tuple(str(part) for part in error.absolute_path)
    if error.validator == "required" and not path:
        missing = next(property_name for property_name in error.validator_value if property_name not in error.instance)
        return missing
    if path[:1] == ("source_column_dispositions",) and len(path) >= 2 and path[1].isdigit():
        item = raw["source_column_dispositions"][int(path[1])]
        if not isinstance(item, dict):
            return ".".join(path)
        subject = item.get("source_column")
        if item.get("disposition") == "reconstructible" and not item.get("reconstruction_rule"):
            return f"__disposition_reconstruction_rule__:{subject}"
        if item.get("disposition") == "deliberately_discarded" and not item.get("rationale"):
            return f"__disposition_rationale__:{subject}"
    return ".".join(path) if path else "root"


@lru_cache(maxsize=2)
def _manifest_schema_validator(format_version: int) -> Any:
    schema_resource = resources.files(__package__).joinpath("manifest.schema.json")
    schema = json.loads(schema_resource.read_text(encoding="utf-8"))
    if format_version == 11:
        schema = schema["$defs"]["accumulated"]
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _validate_manifest_schema(raw: dict[str, Any], store: StoreRoot, provider_id: ProviderId) -> None:
    validator = _manifest_schema_validator(raw["format_version"])
    errors = sorted(
        validator.iter_errors(raw),
        key=lambda error: (
            tuple(str(part) for part in error.absolute_path),
            str(error.validator),
            error.message,
        ),
    )
    if not errors:
        return
    error = errors[0]
    path = _schema_error_path(error, raw)
    if path.startswith("__disposition_reconstruction_rule__:"):
        defect = f"disposition.reconstruction_rule:{path.split(':', 1)[1]}"
    elif path.startswith("__disposition_rationale__:"):
        defect = f"disposition.rationale:{path.split(':', 1)[1]}"
    else:
        defect = f"manifest.{error.validator}:{path}"
    _refuse(StoreRefusalKind.MALFORMED, store, provider_id, defect)


def _validate_source_contract(raw: dict[str, Any], store: StoreRoot, provider_id: ProviderId) -> None:
    columns = raw["source_schema"]["columns"]
    canonical = json.dumps(columns, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    fingerprint = f"sha256:{hashlib.sha256(canonical).hexdigest()}"
    if raw["source_schema"]["fingerprint"] != fingerprint:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "source_schema.fingerprint")

    names: set[str] = set()
    for column in columns:
        name = column["name"]
        if name in names:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"source_schema.duplicate:{name}")
        names.add(name)

    disposition_names: set[str] = set()
    for item in raw["source_column_dispositions"]:
        name = item["source_column"]
        if name in disposition_names:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"disposition.duplicate:{name}")
        disposition_names.add(name)
        disposition = item["disposition"]
        rule = item.get("reconstruction_rule")
        rationale = item.get("rationale")
        if disposition == "retained" and rule is not None:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"disposition.reconstruction_rule:{name}")
        if disposition == "retained" and rationale is not None:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"disposition.rationale:{name}")
        if disposition == "reconstructible" and (not rule or rationale is not None):
            defect = "reconstruction_rule" if not rule else "rationale"
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"disposition.{defect}:{name}")
        if disposition == "deliberately_discarded" and (not rationale or rule is not None):
            defect = "rationale" if not rationale else "reconstruction_rule"
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"disposition.{defect}:{name}")

    if disposition_names != names:
        missing = sorted(names - disposition_names)
        extra = sorted(disposition_names - names)
        _refuse(
            StoreRefusalKind.MALFORMED,
            store,
            provider_id,
            f"disposition.incomplete:missing={missing!r}:extra={extra!r}",
        )


def _discover_partitions(
    raw: dict[str, Any], store: StoreRoot, provider_id: ProviderId
) -> tuple[dict[PartitionIdentifier, Path], dict[PartitionIdentifier, Path]]:
    root = Path(store)
    try:
        parquet_paths = sorted(root.rglob("*.parquet"), key=lambda path: path.relative_to(root).as_posix())
    except OSError:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "partition.path:.")

    obs_by_directory: dict[Path, Path] = {}
    ann_by_directory: dict[Path, Path] = {}
    for path in parquet_paths:
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.path:{relative}")
        if _PARTITION_FILE.fullmatch(relative):
            obs_by_directory[path.parent] = path
        elif _ANN_PARTITION_FILE.fullmatch(relative):
            ann_by_directory[path.parent] = path
        else:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.path:{relative}")

    obs_directories: dict[PartitionIdentifier, Path] = {}
    ann_directories: dict[PartitionIdentifier, Path] = {}
    for path in parquet_paths:
        rel_dir = path.parent.relative_to(root).as_posix()
        if _PARTITION_DIRECTORY.fullmatch(rel_dir):
            obs_directories.setdefault(PartitionIdentifier(rel_dir), path.parent)
        else:
            ann_directories.setdefault(PartitionIdentifier(rel_dir), path.parent)

    try:
        canonical_directories = sorted(
            (
                path
                for path in root.glob("product=*/year=*")
                if (path.is_dir() or path.is_symlink())
                and _PARTITION_DIRECTORY.fullmatch(path.relative_to(root).as_posix())
            ),
            key=lambda path: path.relative_to(root).as_posix(),
        )
    except OSError:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "partition.path:.")

    for directory in canonical_directories:
        identifier = PartitionIdentifier(directory.relative_to(root).as_posix())
        if directory.is_symlink():
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.path:{identifier}")
        try:
            direct_files = sorted(path for path in directory.iterdir() if path.is_file() and path.suffix == ".parquet")
            subdirs = sorted(path for path in directory.iterdir() if path.is_dir() or path.is_symlink())
        except OSError:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.file_count:{identifier}")
        if len(direct_files) > 1:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.file_count:{identifier}")
        for subdir in subdirs:
            sub_rel = subdir.relative_to(root).as_posix()
            if subdir.is_symlink() or not _ANN_PARTITION_DIRECTORY.fullmatch(sub_rel):
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.path:{sub_rel}")
            try:
                sub_files = sorted(path for path in subdir.iterdir() if path.is_file() and path.suffix == ".parquet")
            except OSError:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.file_count:{sub_rel}")
            if len(sub_files) != 1:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.file_count:{sub_rel}")
            ann_directories[PartitionIdentifier(sub_rel)] = subdir
        if len(direct_files) == 0 and not subdirs:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.file_count:{identifier}")
        if len(direct_files) == 1:
            obs_directories[identifier] = directory

    manifest_keys = {PartitionIdentifier(key) for key in raw["partition_row_counts"]}
    actual_keys = set(obs_directories)
    if manifest_keys != actual_keys:
        _refuse(
            StoreRefusalKind.MALFORMED,
            store,
            provider_id,
            f"partition.key:expected={sorted(manifest_keys)!r};actual={sorted(actual_keys)!r}",
        )

    manifest_ann_keys = {PartitionIdentifier(key) for key in raw.get("annotation_partition_row_counts", {})}
    actual_ann_keys = set(ann_directories)
    if manifest_ann_keys != actual_ann_keys:
        _refuse(
            StoreRefusalKind.MALFORMED,
            store,
            provider_id,
            f"partition.key:expected={sorted(manifest_ann_keys)!r};actual={sorted(actual_ann_keys)!r}",
        )

    return (
        {identifier: obs_by_directory[directory] for identifier, directory in sorted(obs_directories.items())},
        {identifier: ann_by_directory[directory] for identifier, directory in sorted(ann_directories.items())},
    )


def _open_parquet(path: Path) -> pq.ParquetFile:
    return pq.ParquetFile(path)


def _is_utf8_string(data_type: pa.DataType) -> bool:
    return pa.types.is_string(data_type) or pa.types.is_large_string(data_type)


@dataclass(frozen=True, slots=True)
class _PreparedCoverageCheck:
    native_df: pl.DataFrame | None
    native_single: bool
    utc_df: pl.DataFrame | None
    utc_single: bool
    observed_keys_df: pl.DataFrame | None

    def check_batch(
        self,
        df: pl.DataFrame,
        identifier: PartitionIdentifier,
        store: StoreRoot,
        provider_id: ProviderId,
    ) -> None:
        if df.is_empty():
            return
        if self.native_df is None and self.utc_df is None and self.observed_keys_df is None:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"coverage.row:{identifier}")
        uncovered = df.select("series_id", "facts_id", "time", "time_zone")
        if self.native_df is not None:
            if self.native_single:
                joined = uncovered.join(self.native_df, on=["series_id", "facts_id"], how="left")
                uncovered = joined.filter(
                    pl.col("start").is_null() | (pl.col("time") < pl.col("start")) | (pl.col("time") > pl.col("end"))
                ).select("series_id", "facts_id", "time", "time_zone")
            else:
                joined = uncovered.sort("time").join_asof(
                    self.native_df,
                    left_on="time",
                    right_on="start",
                    by=["series_id", "facts_id"],
                    strategy="backward",
                    check_sortedness=False,
                )
                uncovered = joined.filter(pl.col("end").is_null() | (pl.col("time") > pl.col("end"))).select(
                    "series_id", "facts_id", "time", "time_zone"
                )
        if uncovered.height > 0 and self.utc_df is not None:
            with_utc = uncovered.with_columns(axis_time_expression(TimeAxis.UTC).alias("_utc_ts"))
            no_utc = with_utc.filter(pl.col("_utc_ts").is_null()).select("series_id", "facts_id", "time", "time_zone")
            has_utc = with_utc.filter(pl.col("_utc_ts").is_not_null())
            if has_utc.height > 0:
                if self.utc_single:
                    joined_utc = has_utc.join(self.utc_df, on=["series_id", "facts_id"], how="left")
                    bad_utc = joined_utc.filter(
                        pl.col("start").is_null()
                        | (pl.col("_utc_ts") < pl.col("start"))
                        | (pl.col("_utc_ts") > pl.col("end"))
                    ).select("series_id", "facts_id", "time", "time_zone")
                else:
                    joined_utc = has_utc.sort("_utc_ts").join_asof(
                        self.utc_df,
                        left_on="_utc_ts",
                        right_on="start",
                        by=["series_id", "facts_id"],
                        strategy="backward",
                        check_sortedness=False,
                    )
                    bad_utc = joined_utc.filter(pl.col("end").is_null() | (pl.col("_utc_ts") > pl.col("end"))).select(
                        "series_id", "facts_id", "time", "time_zone"
                    )
                uncovered = pl.concat([no_utc, bad_utc]) if no_utc.height > 0 else bad_utc
            else:
                uncovered = no_utc
        if uncovered.height > 0 and self.observed_keys_df is not None:
            uncovered = uncovered.join(
                self.observed_keys_df, on=["series_id", "facts_id", "time", "time_zone"], how="anti"
            )
        if uncovered.height > 0:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"coverage.row:{identifier}")


def _prepare_coverage_check(
    intervals: Mapping[tuple[str, str, TimeAxis], list[tuple[datetime, datetime]]],
    observed_keys: set[tuple[Any, ...]],
) -> _PreparedCoverageCheck:
    interval_schema = {
        "series_id": pl.String,
        "facts_id": pl.String,
        "start": pl.Datetime("us"),
        "end": pl.Datetime("us"),
    }
    native_rows: list[tuple[str, str, datetime, datetime]] = []
    utc_rows: list[tuple[str, str, datetime, datetime]] = []
    native_keys = 0
    utc_keys = 0

    def _append_merged(
        target: list[tuple[str, str, datetime, datetime]],
        series_id: str,
        facts_id: str,
        spans: list[tuple[datetime, datetime]],
    ) -> None:
        ordered = sorted(spans)
        cur_start, cur_end = ordered[0]
        for start, end in ordered[1:]:
            if start <= cur_end:
                if end > cur_end:
                    cur_end = end
            else:
                target.append((series_id, facts_id, cur_start, cur_end))
                cur_start, cur_end = start, end
        target.append((series_id, facts_id, cur_start, cur_end))

    for (series_id, facts_id, axis), spans in intervals.items():
        if not spans:
            continue
        if axis is TimeAxis.NATIVE:
            native_keys += 1
            _append_merged(native_rows, series_id, facts_id, spans)
        elif axis is TimeAxis.UTC:
            utc_keys += 1
            _append_merged(utc_rows, series_id, facts_id, spans)
    native_single = len(native_rows) == native_keys
    utc_single = len(utc_rows) == utc_keys
    native_df = pl.DataFrame(native_rows, schema=interval_schema, orient="row") if native_rows else None
    if native_df is not None and not native_single:
        native_df = native_df.sort("start")
    utc_df = pl.DataFrame(utc_rows, schema=interval_schema, orient="row") if utc_rows else None
    if utc_df is not None and not utc_single:
        utc_df = utc_df.sort("start")
    observed_keys_df = (
        pl.DataFrame(
            list(observed_keys),
            schema={
                "series_id": pl.String,
                "facts_id": pl.String,
                "time": pl.Datetime("us"),
                "time_zone": pl.String,
            },
            orient="row",
        ).unique()
        if observed_keys
        else None
    )
    return _PreparedCoverageCheck(
        native_df=native_df,
        native_single=native_single,
        utc_df=utc_df,
        utc_single=utc_single,
        observed_keys_df=observed_keys_df,
    )


@dataclass(frozen=True, slots=True)
class _PreparedSeriesCheck:
    series_coords: Mapping[str, tuple[str, str]]
    supported_units: Mapping[tuple[str, str], str | None]

    def first_defect(self, df: pl.DataFrame, identifier: PartitionIdentifier, product: str) -> str | None:
        if df.is_empty():
            return None
        combos = df.select("station_id", "series_id", "facts_id", "source_unit").unique(maintain_order=True)
        for station_id, series_id, facts_id, source_unit in combos.iter_rows():
            coords = self.series_coords.get(series_id)
            if coords is None or coords != (station_id, product):
                return f"partition.series:{identifier}"
            expected_unit = self.supported_units.get((series_id, facts_id))
            if expected_unit is None or expected_unit != source_unit:
                return f"partition.facts:{identifier}"
        return None


def _prepare_series_check(
    definitions: Mapping[str, SourceSeries],
    *,
    admitted_by_facts_id: dict[str, bool] | None = None,
) -> _PreparedSeriesCheck:
    cache = {} if admitted_by_facts_id is None else admitted_by_facts_id
    series_coords: dict[str, tuple[str, str]] = {}
    supported_units: dict[tuple[str, str], str | None] = {}
    for sid, definition in definitions.items():
        series_coords[sid] = (definition.station_id, definition.product_id)
        for fact in definition.facts:
            is_supported = cache.get(fact.facts_id)
            if is_supported is None:
                is_supported = admission(fact).status == "supported"
                cache[fact.facts_id] = is_supported
            if is_supported:
                supported_units[(sid, fact.facts_id)] = fact.source_unit.value
    return _PreparedSeriesCheck(series_coords=series_coords, supported_units=supported_units)


def _validate_partition(
    identifier: PartitionIdentifier,
    path: Path,
    expected_rows: int,
    retained_columns: tuple[str, ...],
    source_columns: tuple[dict[str, str], ...],
    store: StoreRoot,
    provider_id: ProviderId,
    *,
    allowed_null_states: tuple[str, ...] = ("published_null", "published_blank"),
    series_check: _PreparedSeriesCheck | None = None,
    coverage_check: _PreparedCoverageCheck | None = None,
) -> str | None:
    try:
        parquet = _open_parquet(path)
        actual_rows = parquet.metadata.num_rows
    except (OSError, ValueError, pa.ArrowException):
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.parquet:{identifier}")
    if actual_rows != expected_rows:
        _refuse(
            StoreRefusalKind.MALFORMED,
            store,
            provider_id,
            f"partition.row_count:{identifier}:expected={expected_rows}:actual={actual_rows}",
        )

    schema = parquet.schema_arrow
    types_are_valid = len(schema) >= len(_REQUIRED_FIELD_NAMES) and (
        _is_utf8_string(schema[0].type)
        and pa.types.is_timestamp(schema[1].type)
        and schema[1].type.unit == "us"
        and schema[1].type.tz is None
        and _is_utf8_string(schema[2].type)
        and pa.types.is_float64(schema[3].type)
        and _is_utf8_string(schema[4].type)
    )
    names_are_valid = tuple(schema.names[: len(_REQUIRED_FIELD_NAMES)]) == _REQUIRED_FIELD_NAMES
    types_are_valid = types_are_valid and all(
        _is_utf8_string(schema[index].type) for index in range(5, min(len(schema), len(_REQUIRED_FIELD_NAMES)))
    )
    if not names_are_valid or not types_are_valid:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.schema:{identifier}")
    native_columns = tuple(column for column in retained_columns if column not in _REQUIRED_FIELD_NAMES)
    expected_names = (*_REQUIRED_FIELD_NAMES, *native_columns)
    source_types = {column["name"]: column["type"] for column in source_columns}
    type_checks = {
        "text": _is_utf8_string,
        "string": _is_utf8_string,
        "integer": pa.types.is_int64,
        "double": pa.types.is_float64,
        "float64": pa.types.is_float64,
        "timestamp[us]": lambda value: pa.types.is_timestamp(value) and value.unit == "us" and value.tz is None,
    }
    native_types_are_valid = all(
        source_types[name].lower() in type_checks and type_checks[source_types[name].lower()](schema.field(name).type)
        for name in native_columns
        if name in schema.names
    )
    if tuple(schema.names) != expected_names or not native_types_are_valid:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.schema:{identifier}")
    product = str(identifier).split("/", 1)[0].removeprefix("product=")
    partition_year = int(str(identifier).rsplit("year=", 1)[1])
    year_bounds = (
        (datetime(partition_year, 1, 1), datetime(partition_year, 12, 31, 23, 59, 59, 999999))
        if 1 <= partition_year <= 9999
        else None
    )
    last_station: bytes | None = None
    row_offset = 0
    first_series_defect: str | None = None
    if series_check is not None:
        batch_columns = [
            "station_id",
            "time",
            "time_zone",
            "value",
            "value_state",
            "series_id",
            "facts_id",
            "source_unit",
        ]
    elif coverage_check is not None:
        batch_columns = ["station_id", "time", "time_zone", "value", "value_state", "series_id", "facts_id"]
    else:
        batch_columns = ["station_id", "time", "time_zone", "value", "value_state"]
    try:
        batches = parquet.iter_batches(batch_size=65_536, columns=batch_columns)
        for batch in batches:
            if batch.num_rows == 0:
                continue
            df = cast(pl.DataFrame, pl.from_arrow(batch))
            for column_name in ("station_id", "time", "time_zone", "value_state"):
                if df[column_name].null_count() > 0:
                    _refuse(
                        StoreRefusalKind.MALFORMED,
                        store,
                        provider_id,
                        f"partition.nullability:{identifier}:{column_name}",
                    )
            station_col = df["station_id"]
            if (station_col.str.len_bytes() == 0).any():
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.station_id:{identifier}")
            first_station = station_col[0].encode("utf-8")
            if last_station is not None and last_station > first_station:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.order:{identifier}")
            if not station_col.is_sorted():
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.order:{identifier}")
            last_station = station_col[-1].encode("utf-8")
            if year_bounds is not None:
                bad_year = ~df["time"].is_between(year_bounds[0], year_bounds[1], closed="both")
            else:
                bad_year = df["time"].dt.year() != partition_year
            if bad_year.any():
                first_bad = int(bad_year.arg_true()[0])
                _refuse(
                    StoreRefusalKind.MALFORMED,
                    store,
                    provider_id,
                    f"partition.year:{identifier}:row={row_offset + first_bad}",
                )
            value_is_null = df["value"].is_null()
            state_col = df["value_state"]
            null_ok = (
                state_col == allowed_null_states[0]
                if len(allowed_null_states) == 1
                else state_col.is_in(allowed_null_states)
            )
            illegal = ~(((state_col == "published_value") & ~value_is_null) | (null_ok & value_is_null))
            if illegal.any():
                first_bad = int(illegal.arg_true()[0])
                _refuse(
                    StoreRefusalKind.MALFORMED,
                    store,
                    provider_id,
                    f"value_state.combination:{identifier}:row={row_offset + first_bad}",
                )
            if coverage_check is not None:
                coverage_check.check_batch(df, identifier, store, provider_id)
            if series_check is not None and first_series_defect is None:
                first_series_defect = series_check.first_defect(df, identifier, product)
            row_offset += df.height
    except (OSError, ValueError, pa.ArrowException, pl.exceptions.PolarsError):
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.parquet:{identifier}")
    return first_series_defect


def _parse_annotations_metadata(
    raw: dict[str, Any],
    store: StoreRoot,
    provider_id: ProviderId,
    definitions: Mapping[str, SourceSeries],
) -> tuple[
    tuple[AnnotationSchema, ...],
    dict[PartitionIdentifier, int],
    tuple[SeriesAnnotationTable, ...],
]:
    schemas: list[AnnotationSchema] = []
    schemas_by_id: dict[str, AnnotationSchema] = {}
    for index, entry in enumerate(raw.get("annotation_schemas", ())):
        try:
            schema = load_annotation_schema(entry)
        except (ValidationError, ValueError, TypeError) as error:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"annotation.schema:{index}:{error}")
        if schema.schema_id in schemas_by_id:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"annotation.schema_duplicate:{schema.schema_id}")
        schemas.append(schema)
        schemas_by_id[schema.schema_id] = schema

    ann_counts = {
        PartitionIdentifier(identifier): int(count)
        for identifier, count in raw.get("annotation_partition_row_counts", {}).items()
    }
    for identifier in ann_counts:
        schema_id = str(identifier).split("/", 2)[2].removeprefix("annotations=")
        schema = schemas_by_id.get(schema_id)
        if schema is None or schema.scope is not AnnotationScope.OBSERVATION:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"annotation.schema_missing:{identifier}")

    try:
        series_tables = load_series_annotations(raw.get("series_annotations", {}), schemas_by_id)
    except (ValidationError, FatalContractError, ValueError, TypeError) as error:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"annotation.series:{error}")
    for table in series_tables:
        for sid in table.rows["series_id"].to_list():
            if sid not in definitions:
                _refuse(
                    StoreRefusalKind.MALFORMED,
                    store,
                    provider_id,
                    f"annotation.series_id:{table.schema.schema_id}:{sid}",
                )
    return tuple(schemas), ann_counts, series_tables


def _validate_annotation_partitions(
    raw: dict[str, Any],
    obs_partitions: Mapping[PartitionIdentifier, Path],
    ann_partitions: Mapping[PartitionIdentifier, Path],
    checked_partitions: frozenset[PartitionIdentifier] | None,
    schemas_by_id: Mapping[str, AnnotationSchema],
    definitions: Mapping[str, SourceSeries],
    store: StoreRoot,
    provider_id: ProviderId,
    *,
    starts: Mapping[tuple[str, str, TimeAxis], list[datetime]] | None = None,
    intervals: Mapping[tuple[str, str, TimeAxis], list[tuple[datetime, datetime]]] | None = None,
    observed_keys: set[tuple[Any, ...]] | None = None,
    admitted_by_facts_id: dict[str, bool] | None = None,
) -> None:
    admitted_cache = {} if admitted_by_facts_id is None else admitted_by_facts_id
    for ann_id, path in ann_partitions.items():
        if checked_partitions is not None and ann_id not in checked_partitions:
            continue
        product_part, year_part, ann_part = str(ann_id).split("/", 2)
        product = product_part.removeprefix("product=")
        year = int(year_part.removeprefix("year="))
        schema_id = ann_part.removeprefix("annotations=")
        schema = schemas_by_id.get(schema_id)
        if schema is None or schema.scope is not AnnotationScope.OBSERVATION:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"annotation.schema:{ann_id}")
        try:
            frame = pl.read_parquet(path)
        except (OSError, ValueError, pa.ArrowException):
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.parquet:{ann_id}")
        expected_rows = raw["annotation_partition_row_counts"][str(ann_id)]
        if frame.height != expected_rows:
            _refuse(
                StoreRefusalKind.MALFORMED,
                store,
                provider_id,
                f"partition.row_count:{ann_id}:expected={expected_rows}:actual={frame.height}",
            )
        expected_schema: dict[str, pl.DataType] = {
            **OBSERVATION_STRUCTURAL_SCHEMA,
            "_occurrence_ordinal": pl.Int64(),
            **schema.polars_schema(),
        }
        if frame.columns != list(expected_schema) or any(
            frame.schema[col] != dtype for col, dtype in expected_schema.items()
        ):
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.schema:{ann_id}")
        for col_name in (*OBSERVATION_STRUCTURAL_SCHEMA, "_occurrence_ordinal"):
            if frame[col_name].null_count() > 0:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.nullability:{ann_id}:{col_name}")
        station_col = frame["station_id"]
        if (station_col.str.len_bytes() == 0).any():
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.station_id:{ann_id}")
        if not station_col.is_sorted():
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.order:{ann_id}")

        for idx, row in enumerate(
            frame.select(
                "station_id",
                "product_id",
                "series_id",
                "facts_id",
                "time",
                "time_zone",
                "measured",
                "_occurrence_ordinal",
            ).iter_rows()
        ):
            st, prod, sid, fid, ts, tz, measured, occ_ord = row
            if prod != product:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"annotation.product:{ann_id}:row={idx}")
            if ts.year != year:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.year:{ann_id}:row={idx}")
            try:
                ZoneValue(tz)
            except (ValueError, FatalContractError):
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"annotation.zone:{ann_id}:row={idx}")
            definition = definitions.get(sid)
            if definition is None or definition.station_id != st or definition.product_id != prod:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.series:{ann_id}")
            fact = next((item for item in definition.facts if item.facts_id == fid), None)
            if fact is None:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.facts:{ann_id}")
            is_supported = admitted_cache.get(fact.facts_id)
            if is_supported is None:
                is_supported = admission(fact).status == "supported"
                admitted_cache[fact.facts_id] = is_supported
            if not is_supported:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.facts:{ann_id}")
            if measured != (occ_ord >= 0) or (not measured and occ_ord != -1):
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"annotation.measured:{ann_id}:row={idx}")
            if (
                starts is not None
                and intervals is not None
                and observed_keys is not None
                and not any(
                    (axis_ts := timestamp_on_axis(ts, tz, axis)) is not None
                    and (pos := bisect_right(starts.get((sid, fid, axis), []), axis_ts) - 1) >= 0
                    and axis_ts <= intervals[(sid, fid, axis)][pos][1]
                    for axis in TimeAxis
                )
                and (sid, fid, ts, tz) not in observed_keys
            ):
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"coverage.row:{ann_id}")

        obs_id = PartitionIdentifier(f"{product_part}/{year_part}")
        obs_path = obs_partitions.get(obs_id)
        if obs_path is None:
            if frame["measured"].any():
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"annotation.measured_without_rows:{ann_id}")
        elif checked_partitions is None or obs_id in checked_partitions:
            try:
                obs_frame = (
                    pl.read_parquet(obs_path)
                    .select("station_id", "time", "time_zone", "value", "series_id", "facts_id", "source_unit")
                    .with_columns(pl.lit(product).alias("product_id"))
                )
            except (OSError, ValueError, pa.ArrowException):
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.parquet:{obs_id}")
            try:
                decode_observation_table_from_parquet(frame, schema, obs_frame)
            except FatalContractError:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"annotation.alignment:{ann_id}")


def _parse_manifest(
    raw: dict[str, Any],
    *,
    metadata: _ValidatedManifestMetadata | None = None,
    annotation_schemas: tuple[AnnotationSchema, ...] = (),
    annotation_partition_row_counts: Mapping[PartitionIdentifier, int] | None = None,
    series_annotations: tuple[SeriesAnnotationTable, ...] = (),
) -> StoreManifest:
    source_schema = raw["source_schema"]
    manifest_metadata = metadata.manifest_fields() if metadata is not None else _metadata(raw)
    return StoreManifest(
        format_version=12,
        provider_id=ProviderId(raw["provider_id"]),
        compiler_version=raw["compiler_version"],
        built_at=datetime.fromisoformat(raw["built_at"].removesuffix("Z") + "+00:00"),
        source_vintage=date.fromisoformat(raw["source_vintage"]) if raw["source_vintage"] is not None else None,
        publisher_artifact=(
            PublisherArtifact(raw["publisher_artifact"]["url"], ArtifactChecksum(raw["publisher_artifact"]["sha256"]))
            if "publisher_artifact" in raw
            else PublisherArtifact(
                raw["publisher_artifacts"][0]["url"], ArtifactChecksum(raw["publisher_artifacts"][0]["sha256"])
            )
        ),
        publisher_artifacts=tuple(
            PublisherArtifact(item["url"], ArtifactChecksum(item["sha256"]))
            for item in (raw.get("publisher_artifacts") or [raw["publisher_artifact"]])
        ),
        source_schema=SourceSchema(
            columns=tuple(SourceColumn(column["name"], column["type"]) for column in source_schema["columns"]),
            fingerprint=SourceSchemaFingerprint(source_schema["fingerprint"]),
        ),
        source_column_dispositions=tuple(
            SourceColumnDisposition(
                source_column=item["source_column"],
                disposition=Disposition(item["disposition"]),
                reconstruction_rule=item.get("reconstruction_rule"),
                rationale=item.get("rationale"),
            )
            for item in raw["source_column_dispositions"]
        ),
        partition_row_counts={
            PartitionIdentifier(identifier): count for identifier, count in raw["partition_row_counts"].items()
        },
        annotation_schemas=annotation_schemas,
        annotation_partition_row_counts=annotation_partition_row_counts or {},
        series_annotations=series_annotations,
        **manifest_metadata,
    )


def validate_store(store: StoreRoot, provider_id: ProviderId) -> ValidatedStore:
    """Check every semantic rule, including unsealed compiler staging tables."""
    return _validate_store_contents(store, provider_id)


def _validate_store_contents(
    store: StoreRoot,
    provider_id: ProviderId,
    checked_partitions: frozenset[PartitionIdentifier] | None = None,
    *,
    raw_manifest: dict[str, Any] | None = None,
) -> ValidatedStore:
    validated, _ = _validate_store_contents_with_metadata(
        store,
        provider_id,
        checked_partitions,
        raw_manifest=raw_manifest,
    )
    return validated


def _validate_store_contents_with_metadata(
    store: StoreRoot,
    provider_id: ProviderId,
    checked_partitions: frozenset[PartitionIdentifier] | None = None,
    *,
    raw_manifest: dict[str, Any] | None = None,
    validated_metadata: _ValidatedManifestMetadata | None = None,
) -> tuple[ValidatedStore, _ValidatedManifestMetadata]:
    try:
        return _validate_contents_with_metadata(
            store,
            provider_id,
            checked_partitions,
            raw_manifest=raw_manifest,
            validated_metadata=validated_metadata,
        )
    except (OSError, pa.ArrowException) as error:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"partition.parquet:{error}")


def _validate_contents(
    store: StoreRoot,
    provider_id: ProviderId,
    checked_partitions: frozenset[PartitionIdentifier] | None,
) -> ValidatedStore:
    validated, _ = _validate_contents_with_metadata(store, provider_id, checked_partitions)
    return validated


def _validate_contents_with_metadata(
    store: StoreRoot,
    provider_id: ProviderId,
    checked_partitions: frozenset[PartitionIdentifier] | None,
    *,
    raw_manifest: dict[str, Any] | None = None,
    validated_metadata: _ValidatedManifestMetadata | None = None,
) -> tuple[ValidatedStore, _ValidatedManifestMetadata]:
    # A subset is only used by integrity.py after proving unchanged support.
    raw = _read_raw_manifest(store, provider_id) if raw_manifest is None else raw_manifest
    if validated_metadata is None:
        _check_revision(raw, store, provider_id)
        stored_provider = raw.get("provider_id")
        identity = publication_identity_fields((stored_provider,)) if isinstance(stored_provider, str) else {}
        for field_name, expected in identity.items():
            if raw.get(field_name) != expected:
                _refuse(StoreRefusalKind.INCOMPATIBLE, store, provider_id, f"{field_name}:expected {expected}")
        _validate_manifest_schema(raw, store, provider_id)
        if raw["provider_id"] != str(provider_id):
            _refuse(StoreRefusalKind.INCOMPATIBLE, store, provider_id, f"manifest.provider_id:{raw['provider_id']!r}")
        metadata = _validate_metadata(raw, store, provider_id)
    else:
        metadata = validated_metadata
    definitions = {item.series_id: item for item in metadata.series}
    ann_schemas, ann_counts, ser_tables = _parse_annotations_metadata(raw, store, provider_id, definitions)
    schemas_by_id = {item.schema_id: item for item in ann_schemas}
    if raw["format_version"] == 11:
        validated = _validate_accumulated(
            raw,
            store,
            provider_id,
            checked_partitions,
            metadata=metadata,
            definitions=definitions,
            ann_schemas=ann_schemas,
            ann_counts=ann_counts,
            ser_tables=ser_tables,
        )
        return validated, metadata
    _validate_source_contract(raw, store, provider_id)
    partition_files, ann_partition_files = _discover_partitions(raw, store, provider_id)
    retained_columns = tuple(
        item["source_column"]
        for item in raw["source_column_dispositions"]
        if item["disposition"] == Disposition.RETAINED
    )
    checked_files = {
        key: path for key, path in partition_files.items() if checked_partitions is None or key in checked_partitions
    }
    admitted_facts = dict(metadata.admitted_facts)
    series_check = _prepare_series_check(definitions, admitted_by_facts_id=admitted_facts) if checked_files else None
    first_series_defect: str | None = None
    for identifier, path in checked_files.items():
        defect = _validate_partition(
            identifier,
            path,
            raw["partition_row_counts"][identifier],
            retained_columns,
            tuple(raw["source_schema"]["columns"]),
            store,
            provider_id,
            series_check=series_check,
        )
        if first_series_defect is None and defect is not None:
            first_series_defect = defect
    if first_series_defect is not None:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, first_series_defect)
    _validate_annotation_partitions(
        raw,
        partition_files,
        ann_partition_files,
        checked_partitions,
        schemas_by_id,
        definitions,
        store,
        provider_id,
        admitted_by_facts_id=admitted_facts,
    )
    manifest = _parse_manifest(
        raw,
        metadata=metadata,
        annotation_schemas=ann_schemas,
        annotation_partition_row_counts=ann_counts,
        series_annotations=ser_tables,
    )
    return (
        ValidatedStore(
            root=store,
            manifest=manifest,
            partition_files=partition_files,
            annotation_partition_files=ann_partition_files,
        ),
        metadata,
    )


def _validate_accumulated(
    raw: dict[str, Any],
    store: StoreRoot,
    provider_id: ProviderId,
    checked_partitions: frozenset[PartitionIdentifier] | None = None,
    *,
    metadata: _ValidatedManifestMetadata | None = None,
    definitions: Mapping[str, SourceSeries] | None = None,
    ann_schemas: tuple[AnnotationSchema, ...] = (),
    ann_counts: Mapping[PartitionIdentifier, int] | None = None,
    ser_tables: tuple[SeriesAnnotationTable, ...] = (),
) -> ValidatedStore:
    manifest_metadata = metadata.manifest_fields() if metadata is not None else _metadata(raw)
    series_definitions = (
        definitions if definitions is not None else {item.series_id: item for item in manifest_metadata["series"]}
    )
    coverage: list[CoverageInterval] = []
    outcomes = {item.outcome_id: item for item in manifest_metadata["outcomes"]}
    for index, item in enumerate(raw["coverage"]):
        try:
            record = CoverageInterval(
                item["series_id"],
                RequestedInterval(
                    datetime.fromisoformat(item["start"]),
                    datetime.fromisoformat(item["end"]),
                    axis=TimeAxis(item["axis"]),
                ),
                datetime.fromisoformat(item["retrieved_at"]) if item["retrieved_at"] is not None else None,
                item["outcome_id"],
                tuple(item["facts_ids"]),
            )
        except (ValueError, TypeError):
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"coverage.interval:{index}")
        outcome = outcomes.get(record.outcome_id)
        if (
            outcome is None
            or outcome.series_id != record.series_id
            or outcome.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
            or outcome.coverage != "interval"
            or outcome.window.axis is not record.interval.axis
            or outcome.window.start > record.interval.start
            or outcome.window.end < record.interval.end
            or outcome.retrieved_at != record.retrieved_at
            or not record.facts_ids
            or not set(record.facts_ids).issubset(outcome.facts_ids)
        ):
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"coverage.outcome:{index}")
        coverage.append(record)
    intervals: dict[tuple[str, str, TimeAxis], list[tuple[datetime, datetime]]] = defaultdict(list)
    interval_indices: dict[tuple[str, str, TimeAxis, datetime, datetime], int] = {}
    for index, record in enumerate(coverage):
        for facts_id in record.facts_ids:
            key = (record.series_id, facts_id, record.interval.axis)
            span = (record.interval.start, record.interval.end)
            intervals[key].append(span)
            interval_indices[(*key, *span)] = index
    for key, spans in intervals.items():
        spans.sort()
        for left, right in zip(spans, spans[1:], strict=False):
            if left[1] >= right[0]:
                index = max(interval_indices[(*key, *left)], interval_indices[(*key, *right)])
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"coverage.overlap:{index}")
    starts = {key: [span[0] for span in spans] for key, spans in intervals.items()}
    observed_keys = {
        (outcome.series_id, *key)
        for outcome in outcomes.values()
        if outcome.coverage == "observations" and outcome.status is OutcomeStatus.SUCCESS
        for key in outcome.observation_keys
    }
    partitions, ann_partitions = _discover_partitions(raw, store, provider_id)
    checked_files = {
        key: path for key, path in partitions.items() if checked_partitions is None or key in checked_partitions
    }
    admitted_facts = dict(metadata.admitted_facts) if metadata is not None else {}
    if checked_files:
        coverage_check = _prepare_coverage_check(intervals, observed_keys)
        series_check = _prepare_series_check(series_definitions, admitted_by_facts_id=admitted_facts)
        first_series_defect: str | None = None
        for identifier, path in checked_files.items():
            defect = _validate_partition(
                identifier,
                path,
                raw["partition_row_counts"][identifier],
                (),
                (),
                store,
                provider_id,
                allowed_null_states=("published_null",),
                series_check=series_check,
                coverage_check=coverage_check,
            )
            if first_series_defect is None and defect is not None:
                first_series_defect = defect
        if first_series_defect is not None:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, first_series_defect)
    schemas_by_id = {item.schema_id: item for item in ann_schemas}
    _validate_annotation_partitions(
        raw,
        partitions,
        ann_partitions,
        checked_partitions,
        schemas_by_id,
        series_definitions,
        store,
        provider_id,
        starts=starts,
        intervals=intervals,
        observed_keys=observed_keys,
        admitted_by_facts_id=admitted_facts,
    )
    manifest = AccumulatedStoreManifest(
        format_version=11,
        provider_id=provider_id,
        built_at=datetime.fromisoformat(raw["built_at"].removesuffix("Z") + "+00:00"),
        coverage=tuple(coverage),
        partition_row_counts={PartitionIdentifier(key): value for key, value in raw["partition_row_counts"].items()},
        annotation_schemas=ann_schemas,
        annotation_partition_row_counts=ann_counts or {},
        series_annotations=ser_tables,
        **manifest_metadata,
    )
    return ValidatedStore(
        root=store,
        manifest=manifest,
        partition_files=partitions,
        annotation_partition_files=ann_partitions,
    )


@dataclass(frozen=True, slots=True)
class _ValidatedManifestMetadata:
    series: tuple[SourceSeries, ...]
    inventories: tuple[InventorySnapshot, ...]
    outcomes: tuple[RetrievalOutcome, ...]
    issues: tuple[Issue, ...]
    source_calls: tuple[dict[str, object], ...]
    supporting_outcomes: tuple[RetrievalOutcome, ...]
    admitted_facts: Mapping[str, bool] = field(default_factory=dict)

    def manifest_fields(self) -> dict[str, Any]:
        return {
            "series": self.series,
            "inventories": self.inventories,
            "outcomes": self.outcomes,
            "issues": self.issues,
            "source_calls": self.source_calls,
        }


def _supporting_outcomes(raw: dict[str, Any]) -> tuple[RetrievalOutcome, ...]:
    return tuple(RetrievalOutcome.model_validate(item) for item in raw.get("supporting_outcomes", ()))


def _validate_series_list(raw_series: Sequence[object]) -> tuple[SourceSeries, ...]:
    identity_cache: dict[str, SourceIdentity] = {}
    facts_cache: dict[str, PhysicalFacts] = {}
    validated: list[SourceSeries] = []
    for item in raw_series:
        if type(item) is not dict:
            validated.append(SourceSeries.model_validate(item))
            continue
        item_dict = cast(dict[str, Any], item)
        raw_identity = item_dict.get("identity")
        raw_facts = item_dict.get("facts")
        if type(raw_identity) is not dict or type(raw_facts) is not list:
            validated.append(SourceSeries.model_validate(item_dict))
            continue
        try:
            ident_key = json.dumps(raw_identity, sort_keys=True, separators=(",", ":"), allow_nan=False)
            identity = identity_cache.get(ident_key)
            if identity is None:
                identity = SourceIdentity.model_validate(raw_identity)
                identity_cache[ident_key] = identity
            parsed_facts: list[PhysicalFacts] = []
            for fact_item in cast(list[object], raw_facts):
                if type(fact_item) is not dict:
                    raise TypeError("fact item must be a dict")
                fact_key = json.dumps(fact_item, sort_keys=True, separators=(",", ":"), allow_nan=False)
                fact = facts_cache.get(fact_key)
                if fact is None:
                    fact = PhysicalFacts.model_validate(fact_item)
                    facts_cache[fact_key] = fact
                parsed_facts.append(fact)
            validated.append(
                SourceSeries.model_validate({**item_dict, "identity": identity, "facts": tuple(parsed_facts)})
            )
        except (ValidationError, ValueError, TypeError):
            validated.append(SourceSeries.model_validate(item_dict))
    return tuple(validated)


def _metadata(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "series": _validate_series_list(raw["series"]),
        "inventories": tuple(InventorySnapshot.model_validate(item) for item in raw["inventories"]),
        "outcomes": tuple(RetrievalOutcome.model_validate(item) for item in raw["outcomes"]),
        "issues": tuple(Issue.model_validate(item) for item in raw["issues"]),
        "source_calls": tuple(decode_source_call(item) for item in raw["source_calls"]),
    }


def _validate_metadata(raw: dict[str, Any], store: StoreRoot, provider_id: ProviderId) -> _ValidatedManifestMetadata:
    try:
        metadata = _metadata(raw)
        support = _supporting_outcomes(raw)
    except (ValidationError, ValueError, TypeError) as error:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"series.metadata:{error}")
    try:
        source_call_dependencies(metadata["source_calls"])
    except FatalContractError as error:
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"source_call.prerequisites:{error}")
    definitions = {item.series_id: item for item in metadata["series"]}
    if len(definitions) != len(metadata["series"]) or any(
        item.provider_id != provider_id for item in definitions.values()
    ):
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "series.identity")
    facts: dict[str, object] = {}
    for definition in definitions.values():
        for fact in definition.facts:
            existing = facts.get(fact.facts_id)
            if existing is not None and existing is not fact and existing != fact:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "series.facts_conflict")
            facts[fact.facts_id] = fact
    snapshots: set[str] = set()
    for snapshot in metadata["inventories"]:
        if snapshot.snapshot_id in snapshots or len(set(snapshot.members)) != len(snapshot.members):
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "inventory.identity")
        snapshots.add(snapshot.snapshot_id)
        if any(member not in definitions for member in snapshot.members):
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "inventory.member")
        if snapshot.member_facts:
            member_facts = dict(snapshot.member_facts)
            if len(member_facts) != len(snapshot.member_facts) or set(member_facts) != set(snapshot.members):
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "inventory.member_facts")
            for member, fact_ids in snapshot.member_facts:
                allowed = {fact.facts_id for fact in definitions[member].facts}
                if not fact_ids or len(set(fact_ids)) != len(fact_ids) or not set(fact_ids).issubset(allowed):
                    _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "inventory.member_facts")
    outcomes: set[str] = set()
    admitted_facts: dict[str, bool] = {}
    for outcome in (*metadata["outcomes"], *support):
        if not outcome.outcome_id or outcome.outcome_id in outcomes:
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "outcome.identity")
        outcomes.add(outcome.outcome_id)
        if outcome.series_id is not None:
            definition = definitions.get(outcome.series_id)
            if definition is None or (definition.station_id, definition.product_id) != (
                outcome.station_id,
                outcome.product_id,
            ):
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "outcome.series")
            allowed = {fact.facts_id for fact in definition.facts}
            if any(fact_id not in allowed for fact_id in outcome.facts_ids):
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "outcome.facts")
            if outcome.status in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                for fact in definition.facts:
                    if fact.facts_id in outcome.facts_ids:
                        is_supported = admitted_facts.get(fact.facts_id)
                        if is_supported is None:
                            is_supported = admission(fact).status == "supported"
                            admitted_facts[fact.facts_id] = is_supported
                        if not is_supported:
                            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "outcome.admission")

    call_ids: set[str] = set()
    for index, call in enumerate(metadata["source_calls"]):
        for field_name in ("call_id", "acquisition_id"):
            identifier = call.get(field_name)
            if identifier is None:
                continue
            if not isinstance(identifier, str) or not identifier.strip():
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"source_call.identity:{index}:{field_name}")
            call_ids.add(identifier)
    for outcome in (*metadata["outcomes"], *support):
        if any(reference not in call_ids for reference in outcome.calls):
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"outcome.calls:{outcome.outcome_id}")
    for snapshot in metadata["inventories"]:
        for reference in snapshot.evidence:
            if reference.startswith("source-call:") and reference.removeprefix("source-call:") not in call_ids:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"inventory.source_call:{snapshot.snapshot_id}")
            if (
                reference.startswith("source-inventory:")
                and reference.removeprefix("source-inventory:") not in snapshots
            ):
                _refuse(
                    StoreRefusalKind.MALFORMED, store, provider_id, f"inventory.source_inventory:{snapshot.snapshot_id}"
                )
            if (
                reference.startswith("retrieval-outcome:")
                and reference.removeprefix("retrieval-outcome:") not in outcomes
            ):
                _refuse(
                    StoreRefusalKind.MALFORMED,
                    store,
                    provider_id,
                    f"inventory.retrieval_outcome:{snapshot.snapshot_id}",
                )

    dependencies = {
        reference.removeprefix("retrieval-outcome:")
        for snapshot in metadata["inventories"]
        for reference in snapshot.evidence
        if reference.startswith("retrieval-outcome:")
    }
    if any(item.outcome_id not in dependencies for item in support):
        _refuse(StoreRefusalKind.MALFORMED, store, provider_id, "supporting_outcome.unreferenced")
    active_outcomes = {item.outcome_id for item in metadata["outcomes"]}
    aliases: dict[str, set[str]] = defaultdict(set)
    for call in metadata["source_calls"]:
        identities = {call[field] for field in ("call_id", "acquisition_id") if call.get(field) is not None}
        for identity in identities:
            aliases[identity].update(identities)
    active_calls = {reference for item in metadata["outcomes"] for reference in item.calls}
    pending_calls = list(active_calls)
    while pending_calls:
        for alias in aliases[pending_calls.pop()]:
            if alias not in active_calls:
                active_calls.add(alias)
                pending_calls.append(alias)
    for index, issue in enumerate(metadata["issues"]):
        if (
            issue.details is not None
            and "_source_details_state" in issue.details
            and (issue.details["_source_details_state"] != "none" or "acquisition_ids" not in issue.details)
        ):
            _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"issue.context:{index}")
        if issue.details is not None and "outcome_id" in issue.details:
            reference = issue.details["outcome_id"]
            if not isinstance(reference, str) or reference not in active_outcomes:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"issue.outcome:{index}")
        if issue.details is not None and "acquisition_ids" in issue.details:
            references = issue.details["acquisition_ids"]
            if (
                not isinstance(references, list | tuple)
                or not references
                or any(not isinstance(reference, str) or reference not in active_calls for reference in references)
                or len(set(references)) != len(references)
            ):
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, f"issue.acquisitions:{index}")
    return _ValidatedManifestMetadata(
        series=metadata["series"],
        inventories=metadata["inventories"],
        outcomes=metadata["outcomes"],
        issues=metadata["issues"],
        source_calls=metadata["source_calls"],
        supporting_outcomes=support,
        admitted_facts=admitted_facts,
    )


def _validate_series_partitions(
    definitions: Mapping[str, SourceSeries],
    partitions: Mapping[PartitionIdentifier, Path],
    store: StoreRoot,
    provider_id: ProviderId,
) -> None:
    if not partitions:
        return
    series_check = _prepare_series_check(definitions)
    for identifier, path in partitions.items():
        product = str(identifier).split("/", 1)[0].removeprefix("product=")
        for batch in _open_parquet(path).iter_batches(
            batch_size=65_536, columns=["station_id", "series_id", "facts_id", "source_unit"]
        ):
            if batch.num_rows == 0:
                continue
            defect = series_check.first_defect(cast(pl.DataFrame, pl.from_arrow(batch)), identifier, product)
            if defect is not None:
                _refuse(StoreRefusalKind.MALFORMED, store, provider_id, defect)
