"""certify_store_batches : Artifact+ × StreamingSourceDecoder × StoreCompileRequest → ValidatedStore.

Certified compilation proves source closure and staged read-back equality before it
replaces the only surviving observation store and deletes the publisher artifact.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import cast

import polars as pl
import pyarrow.parquet as pq
from polars.testing import assert_frame_equal

from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    SeriesAnnotationTable,
)
from rivretrieve._internal.source_series import SourceSeries
from rivretrieve._internal.store.bulk_io import file_sha256
from rivretrieve._internal.store.compiler import (
    NativeStoreRows,
    ObservationBatchStream,
    StoreCompileRequest,
    StreamingCompileEvidence,
    _close_batch_stream,
    compile_store,
    compile_store_batches,
    row_group_digest,
)
from rivretrieve._internal.store.integrity import SealedStore, inspect_integrity, verify_files
from rivretrieve._internal.store.lifecycle import (
    StorePostCommitCleanupError as StorePostCommitCleanupError,
)
from rivretrieve._internal.store.lifecycle import (
    StoreTransaction,
    store_transaction,
)
from rivretrieve._internal.store.reader import StoreQuery, StoreReader
from rivretrieve._internal.store.validation import (
    PublisherArtifact,
    SourceColumn,
    StoreRoot,
    ValidatedStore,
    validate_store,
)


@dataclass(frozen=True, slots=True)
class SourceUnitCount:
    """Inventory facts for one unique publisher-record range."""

    source_unit: str
    publisher_records: int
    expected_emitted_rows: int


@dataclass(frozen=True, slots=True)
class SourceUnitContribution:
    """Rows actually emitted for one previously declared source unit."""

    source_unit: str
    emitted_rows: int


@dataclass(frozen=True, slots=True)
class NativeStoreMaterialization:
    """Decoded rows plus facts that cannot be recovered after compilation."""

    rows: NativeStoreRows | pl.DataFrame
    observed_source_columns: tuple[SourceColumn, ...]
    source_units: tuple[SourceUnitCount, ...]
    series: tuple[SourceSeries, ...] = ()
    annotations: AnnotationBundle = field(default_factory=AnnotationBundle.empty)


class StoreCertificationError(RuntimeError):
    """The publisher artifact or staged store failed certification."""


SourceDecoder = Callable[[Path], NativeStoreMaterialization]
StreamingSourceDecoder = Callable[[Path | tuple[Path, ...]], ObservationBatchStream]
StoreWriter = Callable[[StoreCompileRequest, NativeStoreRows | pl.DataFrame], ValidatedStore]


@contextmanager
def compilation_transaction(
    destination: StoreRoot, transaction: StoreTransaction | None = None
) -> Generator[StoreTransaction]:
    """Reuse explicit ownership or open one publication transaction."""
    from rivretrieve._internal.store.lifecycle import StoreLifecycleError
    from rivretrieve._internal.store.remote import RemoteStoreRoot, RemoteStoreTransaction, remote_store_transaction

    if isinstance(destination, RemoteStoreRoot):
        if transaction is not None:
            if not isinstance(transaction, RemoteStoreTransaction) or transaction.root != destination:
                raise StoreLifecycleError(f"Transaction does not own store root: {destination}")
            if transaction.committed:
                raise ValueError("Cannot compile into an already committed transaction")
            transaction.workspace.mkdir(exist_ok=True)
            yield cast(StoreTransaction, transaction)
        else:
            with remote_store_transaction(destination) as acquired:
                acquired.workspace.mkdir(exist_ok=True)
                yield cast(StoreTransaction, acquired)
        return
    if transaction is not None:
        transaction.lease.check(Path(destination))
        if transaction.committed:
            raise ValueError("Cannot compile into an already committed transaction")
        transaction.workspace.mkdir(exist_ok=True)
        yield transaction
    else:
        with store_transaction(Path(destination)) as acquired:
            acquired.workspace.mkdir(exist_ok=True)
            yield acquired


def _publish_certified(transaction: StoreTransaction, request: StoreCompileRequest) -> ValidatedStore:
    def validate(stage: Path) -> SealedStore:
        sealed = inspect_integrity(StoreRoot(stage), request.provider_id)
        verify_files(sealed, tuple(sealed.store.all_partition_files))
        return sealed

    staged = cast(SealedStore, transaction.publish(validate)).store
    return replace(
        staged,
        root=StoreRoot(transaction.root),
        partition_files={
            identifier: transaction.root / path.relative_to(transaction.stage)
            for identifier, path in staged.partition_files.items()
        },
        annotation_partition_files={
            identifier: transaction.root / path.relative_to(transaction.stage)
            for identifier, path in staged.annotation_partition_files.items()
        },
    )


def certify_store(
    request: StoreCompileRequest,
    publisher_artifact: Path,
    decode: SourceDecoder,
    *,
    writer: StoreWriter = compile_store,
    reader: StoreReader | None = None,
    transaction: StoreTransaction | None = None,
) -> ValidatedStore:
    """Certify exact source equality, publish, then delete the supplied artifact.

    Pre-commit failures leave the artifact and previous store intact. Artifact
    deletion and old-generation cleanup failures after publication report the new
    authoritative store and remaining paths through StorePostCommitCleanupError.
    """
    with compilation_transaction(request.destination, transaction) as active:
        artifact = Path(publisher_artifact)
        if request.publisher_artifacts:
            raise StoreCertificationError("non-streaming certification accepts exactly one publisher artifact")
        _check_artifact(artifact, active.root, request.publisher_artifact)
        decoded = decode(artifact)
        if decoded.series:
            request = replace(request, series=decoded.series)
        if not decoded.annotations.is_empty:
            request = replace(request, annotations=decoded.annotations)
        _check_source(decoded, request)
        staged_request = replace(request, destination=StoreRoot(active.stage))
        writer(staged_request, decoded.rows)
        _verify_read_back(
            active.stage,
            request,
            pl.DataFrame(decoded.rows),
            reader or StoreReader(),
            expected_annotations=request.annotations,
        )
        active.register_cleanup((artifact,))
        validated = _publish_certified(active, request)
        artifact.unlink()
        return validated


@dataclass(frozen=True, slots=True)
class VerifiedPublisherArtifact:
    """A publisher artifact path validated outside the store with its SHA-256 provenance."""

    path: Path
    provenance: PublisherArtifact


def _check_artifact_path(artifact: Path, destination: Path) -> Path:
    from rivretrieve._internal.store.remote import RemoteStoreRoot

    if not artifact.is_file():
        raise FileNotFoundError(f'publisher artifact does not exist: "{artifact}"')
    resolved_artifact = artifact.resolve()
    if not isinstance(destination, RemoteStoreRoot):
        resolved_destination = destination.resolve()
        if resolved_artifact == resolved_destination or resolved_destination in resolved_artifact.parents:
            raise ValueError("publisher artifact must be outside the observation store")
    return resolved_artifact


def verify_publisher_artifact(artifact: Path, url: str, destination: Path) -> VerifiedPublisherArtifact:
    """Validate artifact containment and compute its SHA-256 provenance once."""
    resolved = _check_artifact_path(Path(artifact), destination)
    return VerifiedPublisherArtifact(
        path=resolved,
        provenance=PublisherArtifact(url=url, sha256=file_sha256(resolved)),
    )


def verify_publisher_artifacts(
    items: Sequence[tuple[Path, str]],
    destination: Path,
) -> tuple[VerifiedPublisherArtifact, ...]:
    """Validate and hash a sequence of publisher artifacts once inside a transaction."""
    return tuple(verify_publisher_artifact(path, url, destination) for path, url in items)


def _check_artifact(artifact: Path, destination: Path, expected_artifact: object) -> None:
    resolved = _check_artifact_path(artifact, destination)
    actual = file_sha256(resolved)
    expected = expected_artifact
    if not hasattr(expected, "sha256"):
        raise TypeError("expected publisher artifact provenance is malformed")
    if actual != expected.sha256:
        raise StoreCertificationError(
            f"publisher artifact checksum mismatch: expected {expected.sha256}; actual {actual}"
        )


def _check_source(decoded: NativeStoreMaterialization, request: StoreCompileRequest) -> None:
    if not decoded.source_units:
        raise StoreCertificationError("materialization must reconcile at least one complete source unit")
    names = [unit.source_unit for unit in decoded.source_units]
    if any(not name for name in names) or len(set(names)) != len(names):
        raise StoreCertificationError("source-unit counts require unique non-empty names")
    if any(unit.publisher_records < 0 or unit.expected_emitted_rows < 0 for unit in decoded.source_units):
        raise StoreCertificationError("source-unit counts must be non-negative")
    emitted = sum(unit.expected_emitted_rows for unit in decoded.source_units)
    if emitted != pl.DataFrame(decoded.rows).height:
        raise StoreCertificationError(
            f"source-unit emitted rows differ from materialization: expected={emitted}; actual={pl.DataFrame(decoded.rows).height}"
        )
    declared = request.source_columns
    observed = decoded.observed_source_columns
    if observed != declared:
        declared_by_name = {column.name: column.type for column in declared}
        observed_by_name = {column.name: column.type for column in observed}
        undeclared = [name for name in observed_by_name if name not in declared_by_name]
        absent = [name for name in declared_by_name if name not in observed_by_name]
        retyped = [
            name
            for name in observed_by_name.keys() & declared_by_name.keys()
            if observed_by_name[name] != declared_by_name[name]
        ]
        raise StoreCertificationError(
            "observed source schema is not declaration-closed: "
            f"undeclared={undeclared!r}; absent={absent!r}; retyped={retyped!r}; "
            f"declared_order={[column.name for column in declared]!r}; "
            f"observed_order={[column.name for column in observed]!r}"
        )


def _assert_series_tables_equal(
    actual_tables: dict[str, SeriesAnnotationTable],
    expected_tables: dict[str, SeriesAnnotationTable],
    label: str,
) -> None:
    if set(actual_tables) != set(expected_tables):
        raise StoreCertificationError(
            f"{label} series annotation schemas differ: expected={sorted(expected_tables)!r}; actual={sorted(actual_tables)!r}"
        )
    for schema_id, expected_table in expected_tables.items():
        actual_table = actual_tables[schema_id]
        if actual_table.schema != expected_table.schema:
            raise StoreCertificationError(f"{label} series annotation schema differs for {schema_id!r}")
        try:
            assert_frame_equal(
                actual_table.rows,
                expected_table.rows,
                check_row_order=False,
                check_column_order=True,
                check_exact=True,
            )
        except AssertionError as error:
            raise StoreCertificationError(f"{label} series annotations differ for {schema_id!r}: {error}") from error


def _verify_read_back(
    stage: Path,
    request: StoreCompileRequest,
    expected: pl.DataFrame,
    reader: StoreReader,
    *,
    expected_annotations: AnnotationBundle | None = None,
) -> None:
    validated = validate_store(StoreRoot(stage), request.provider_id)
    actual_counts = dict(validated.manifest.partition_row_counts)
    expected_counts: dict[str, int] = {}
    with_year = expected.with_columns(pl.col("time").dt.year().alias("__year"))
    for key, partition in with_year.partition_by(["product", "__year"], as_dict=True).items():
        product, year = key
        expected_counts[f"product={product}/year={year:04d}"] = partition.height
    if actual_counts != expected_counts:
        raise StoreCertificationError(
            f"staged partition counts differ from decoded rows: expected={expected_counts!r}; actual={actual_counts!r}"
        )

    bundle = expected_annotations or AnnotationBundle.empty()
    actual_ann_counts = {str(key): value for key, value in validated.manifest.annotation_partition_row_counts.items()}
    expected_ann_counts: dict[str, int] = {}
    for schema_id, table in bundle.observation_tables.items():
        if table.row_count == 0:
            continue
        ann_with_year = table.rows.with_columns(pl.col("time").dt.year().alias("__year"))
        for key, partition in ann_with_year.partition_by(["product_id", "__year"], as_dict=True).items():
            product, year = key
            expected_ann_counts[f"product={product}/year={year:04d}/annotations={schema_id}"] = partition.height
    if actual_ann_counts != expected_ann_counts:
        raise StoreCertificationError(
            f"staged annotation partition counts differ: expected={expected_ann_counts!r}; actual={actual_ann_counts!r}"
        )

    manifest_series = {table.schema.schema_id: table for table in validated.manifest.series_annotations}
    expected_series = {schema_id: table for schema_id, table in bundle.series_tables.items() if table.row_count > 0}
    _assert_series_tables_equal(manifest_series, expected_series, "staged manifest")

    product_values = list(expected.get_column("product").unique().to_list())
    station_values = list(expected.get_column("station_id").unique().to_list())
    times = [expected.get_column("time").min(), expected.get_column("time").max()]
    for table in bundle.observation_tables.values():
        if table.row_count == 0:
            continue
        product_values.extend(table.rows.get_column("product_id").unique().to_list())
        station_values.extend(table.rows.get_column("station_id").unique().to_list())
        times.append(table.rows.get_column("time").min())
        times.append(table.rows.get_column("time").max())
    products = tuple(ProductId(value) for value in dict.fromkeys(product_values))
    stations = tuple(dict.fromkeys(station_values))
    datetimes = [value for value in times if isinstance(value, datetime)]
    if not datetimes:
        raise StoreCertificationError("materialized time bounds are not datetimes")
    start = min(datetimes)
    end = max(datetimes)
    query = StoreQuery(
        store=StoreRoot(stage),
        provider_id=request.provider_id,
        stations=stations,
        products=products,
        start=start,
        end=end,
    )
    read_result = reader.query(query)
    actual = read_result.physical_rows.select(expected.columns)
    try:
        assert_frame_equal(
            actual,
            expected,
            check_row_order=False,
            check_column_order=True,
            check_exact=True,
        )
    except AssertionError as error:
        raise StoreCertificationError(f"staged store read-back differs from decoded rows: {error}") from error

    expected_obs = {schema_id: table for schema_id, table in bundle.observation_tables.items() if table.row_count > 0}
    actual_obs = {
        schema_id: table
        for schema_id, table in read_result.annotations.observation_tables.items()
        if table.row_count > 0
    }
    if set(actual_obs) != set(expected_obs):
        raise StoreCertificationError(
            f"staged annotation schemas differ from read-back: expected={sorted(expected_obs)!r}; actual={sorted(actual_obs)!r}"
        )
    expected_obs_values = expected.get_column("value").to_list()
    actual_obs_values = read_result.rows.get_column("value").to_list()
    for schema_id, expected_table in expected_obs.items():
        actual_table = actual_obs[schema_id]
        if actual_table.schema != expected_table.schema:
            raise StoreCertificationError(f"staged annotation schema differs on read-back for {schema_id!r}")
        expected_linked = expected_table.rows.with_columns(
            pl.Series(
                "_obs_value",
                [None if idx is None else expected_obs_values[idx] for idx in expected_table.measurement_indices],
                dtype=pl.Float64,
            )
        )
        actual_linked = actual_table.rows.with_columns(
            pl.Series(
                "_obs_value",
                [None if idx is None else actual_obs_values[idx] for idx in actual_table.measurement_indices],
                dtype=pl.Float64,
            )
        )
        try:
            assert_frame_equal(
                actual_linked,
                expected_linked,
                check_row_order=False,
                check_column_order=True,
                check_exact=True,
            )
        except AssertionError as error:
            raise StoreCertificationError(
                f"staged store annotation read-back differs for {schema_id!r}: {error}"
            ) from error
    actual_series = {
        schema_id: table for schema_id, table in read_result.annotations.series_tables.items() if table.row_count > 0
    }
    _assert_series_tables_equal(actual_series, expected_series, "staged read-back")


def certify_store_batches(
    request: StoreCompileRequest,
    publisher_artifact: Path | tuple[Path, ...],
    decode: StreamingSourceDecoder,
    *,
    transaction: StoreTransaction | None = None,
    verified_artifacts: tuple[VerifiedPublisherArtifact, ...] | None = None,
) -> ValidatedStore:
    """Certify a complete streamed source snapshot through the shared lifecycle."""
    with compilation_transaction(request.destination, transaction) as active:
        artifacts = (
            tuple(Path(item) for item in publisher_artifact)
            if isinstance(publisher_artifact, tuple)
            else (Path(publisher_artifact),)
        )
        expected_artifacts = request.all_publisher_artifacts
        if len(artifacts) != len(expected_artifacts):
            raise StoreCertificationError("publisher artifact path and provenance counts differ")
        if verified_artifacts is None:
            for artifact, expected in zip(artifacts, expected_artifacts, strict=True):
                _check_artifact(artifact, active.root, expected)
        else:
            if len(verified_artifacts) != len(artifacts):
                raise StoreCertificationError("verified publisher artifact count differs from supplied artifacts")
            for artifact, expected, verified in zip(artifacts, expected_artifacts, verified_artifacts, strict=True):
                resolved = _check_artifact_path(artifact, active.root)
                if verified.path != resolved or verified.provenance != expected:
                    raise StoreCertificationError("verified publisher artifact does not match request provenance")
        source_paths = artifacts if len(artifacts) > 1 else artifacts[0]
        decoded = decode(source_paths)
        if decoded.observed_source_columns != request.source_columns:
            _close_batch_stream(decoded.batches)
            raise StoreCertificationError("observed source schema is not declaration-closed")
        staged_request = replace(request, destination=StoreRoot(active.stage))
        evidence = compile_store_batches(staged_request, decoded)
        _verify_streamed_read_back(active.stage, request, evidence)
        active.register_cleanup(artifacts)
        validated = _publish_certified(active, request)
        for artifact in artifacts:
            artifact.unlink()
        return validated


def _verify_streamed_read_back(
    stage: Path,
    request: StoreCompileRequest,
    evidence: StreamingCompileEvidence,
) -> None:
    """Verify every staged Parquet row group and manifest table against compile-pass digests."""
    sealed = inspect_integrity(StoreRoot(stage), request.provider_id)
    verify_files(sealed, tuple(sealed.store.all_partition_files))
    actual_counts = {str(key): value for key, value in sealed.store.manifest.partition_row_counts.items()}
    if actual_counts != dict(evidence.partition_row_counts):
        raise StoreCertificationError(
            f"staged partition counts differ from streamed rows: expected={dict(evidence.partition_row_counts)!r}; "
            f"actual={actual_counts!r}"
        )
    actual_ann_counts = {
        str(key): value for key, value in sealed.store.manifest.annotation_partition_row_counts.items()
    }
    if actual_ann_counts != dict(evidence.annotation_partition_row_counts):
        raise StoreCertificationError(
            "staged annotation partition counts differ from streamed rows: "
            f"expected={dict(evidence.annotation_partition_row_counts)!r}; actual={actual_ann_counts!r}"
        )
    if tuple(evidence.partition_row_counts) != tuple(evidence.partition_row_group_rows) or tuple(
        evidence.partition_row_counts
    ) != tuple(evidence.partition_row_group_digests):
        raise StoreCertificationError("compile evidence partition keys are inconsistent")
    if tuple(evidence.annotation_partition_row_counts) != tuple(evidence.annotation_partition_row_group_rows) or tuple(
        evidence.annotation_partition_row_counts
    ) != tuple(evidence.annotation_partition_row_group_digests):
        raise StoreCertificationError("compile evidence annotation partition keys are inconsistent")

    for identifier, expected_digests in evidence.partition_row_group_digests.items():
        expected_rows = evidence.partition_row_group_rows[identifier]
        if len(expected_rows) != len(expected_digests):
            raise StoreCertificationError(f"compile evidence row-group count mismatch for {identifier}")
        part_path = stage / identifier / "part-0.parquet"
        if not part_path.is_file():
            raise StoreCertificationError(f"staged store lacks partition file: {identifier}")
        parquet_file = pq.ParquetFile(part_path)
        if parquet_file.num_row_groups != len(expected_digests):
            raise StoreCertificationError(
                f"staged store row-group count differs for {identifier}: "
                f"expected={len(expected_digests)}; actual={parquet_file.num_row_groups}"
            )
        for index, (expected_height, expected_digest) in enumerate(zip(expected_rows, expected_digests, strict=True)):
            actual = cast(pl.DataFrame, pl.from_arrow(parquet_file.read_row_group(index)))
            if actual.height != expected_height or row_group_digest(actual) != expected_digest:
                raise StoreCertificationError(
                    f"staged store read-back differs from streamed rows: {identifier} row_group={index}"
                )

    for ann_identifier, expected_ann_digests in evidence.annotation_partition_row_group_digests.items():
        expected_ann_rows = evidence.annotation_partition_row_group_rows[ann_identifier]
        if len(expected_ann_rows) != len(expected_ann_digests):
            raise StoreCertificationError(f"compile evidence annotation row-group count mismatch for {ann_identifier}")
        ann_path = stage / ann_identifier / "rows.parquet"
        if not ann_path.is_file():
            raise StoreCertificationError(f"staged store lacks annotation partition file: {ann_identifier}")
        ann_pf = pq.ParquetFile(ann_path)
        if ann_pf.num_row_groups != len(expected_ann_digests):
            raise StoreCertificationError(
                f"staged store annotation row-group count differs for {ann_identifier}: "
                f"expected={len(expected_ann_digests)}; actual={ann_pf.num_row_groups}"
            )
        for ann_idx, (expected_height, expected_digest) in enumerate(
            zip(expected_ann_rows, expected_ann_digests, strict=True)
        ):
            actual_ann = cast(pl.DataFrame, pl.from_arrow(ann_pf.read_row_group(ann_idx)))
            if actual_ann.height != expected_height or row_group_digest(actual_ann) != expected_digest:
                raise StoreCertificationError(
                    f"staged store annotation read-back differs: {ann_identifier} row_group={ann_idx}"
                )

    manifest_series = {table.schema.schema_id: table for table in sealed.store.manifest.series_annotations}
    _assert_series_tables_equal(manifest_series, dict(evidence.series_annotations), "staged manifest")
