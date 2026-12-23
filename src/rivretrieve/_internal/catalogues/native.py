"""native table IO : SourceRows × RetrievedAt ↔ NativeTable."""

from __future__ import annotations

import math
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl

from rivretrieve._internal.issues import FatalContractError

type SourceRows = pl.DataFrame

RETRIEVED_AT_DTYPE = pl.Datetime(time_unit="us", time_zone="UTC")
PYPROJ_COORDINATE_ABS_TOL = 1e-12


@dataclass(frozen=True, slots=True)
class RetrievedAt:
    value: datetime

    def __post_init__(self) -> None:
        if self.value.utcoffset() != timedelta(0):
            raise FatalContractError("retrieved_at must be a timezone-aware UTC datetime")


@dataclass(frozen=True, slots=True)
class NativeTable:
    data: pl.DataFrame

    def __post_init__(self) -> None:
        if "retrieved_at" not in self.data.columns:
            raise FatalContractError("native table must contain retrieved_at")
        if self.data.schema["retrieved_at"] != RETRIEVED_AT_DTYPE:
            raise FatalContractError("native table retrieved_at must be a UTC microsecond datetime")
        if self.data["retrieved_at"].null_count() != 0:
            raise FatalContractError("native table retrieved_at must not contain nulls")


def stamp_native_table(source_rows: SourceRows, retrieved_at: RetrievedAt) -> NativeTable:
    if "retrieved_at" in source_rows.columns:
        raise FatalContractError("source rows contain reserved column retrieved_at")
    data = source_rows.with_columns(pl.lit(retrieved_at.value).cast(RETRIEVED_AT_DTYPE).alias("retrieved_at"))
    return NativeTable(data)


def read_native_table(
    path: Path | str,
    *,
    expected_sha256: str | None = None,
    expected_byte_size: int | None = None,
) -> NativeTable:
    """Read a native table after optional raw-byte identity verification.

    Parameters
    ----------
    path
        Repository or supplied native-table path.
    expected_sha256
        Exact expected SHA-256 of the file bytes. When supplied, verification
        occurs before Parquet parsing.
    expected_byte_size
        Exact expected file size. This supplements raw digest verification and
        is checked before Parquet parsing.

    Returns
    -------
    NativeTable
        Parsed table satisfying the native-table invariants.

    Raises
    ------
    FatalContractError
        If the bytes do not have the expected identity or cannot be parsed.
    """
    import hashlib
    import io

    source_path = Path(path)
    verified_bytes: bytes | None = None
    if expected_sha256 is not None or expected_byte_size is not None:
        try:
            verified_bytes = source_path.read_bytes()
        except OSError as exc:
            raise FatalContractError(f"Unable to read native table: {source_path}") from exc
        observed_sha256 = hashlib.sha256(verified_bytes).hexdigest()
        if expected_sha256 is not None and observed_sha256 != expected_sha256:
            raise FatalContractError(
                f"native table digest mismatch: expected {expected_sha256}, observed {observed_sha256}"
            )
        observed_byte_size = len(verified_bytes)
        if expected_byte_size is not None and observed_byte_size != expected_byte_size:
            raise FatalContractError(
                f"native table byte-size mismatch: expected {expected_byte_size}, observed {observed_byte_size}"
            )
    try:
        data = pl.read_parquet(io.BytesIO(verified_bytes) if verified_bytes is not None else source_path)
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise FatalContractError(f"Unable to read native table: {source_path}") from exc
    return NativeTable(data)


def write_native_table(table: NativeTable, path: Path | str) -> None:
    output_path = Path(path)
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        table.data.write_parquet(output_path)
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise FatalContractError(f"Unable to write native table: {output_path}") from exc


def frames_equivalent(
    left: pl.DataFrame,
    right: pl.DataFrame,
    *,
    approx_float_columns: Collection[str] = (),
    abs_tol: float = 0.0,
) -> bool:
    """Compare two DataFrames with exact parity except an optional absolute tolerance on named float columns."""
    if isinstance(abs_tol, bool) or not isinstance(abs_tol, int | float) or not math.isfinite(abs_tol) or abs_tol < 0.0:
        raise FatalContractError(f"abs_tol must be a finite non-negative float, got {abs_tol!r}")
    if left.columns != right.columns or left.schema != right.schema or left.height != right.height:
        return False
    approx_set = frozenset(approx_float_columns)
    if not approx_set:
        return left.equals(right, null_equal=True)
    for column in approx_set:
        if column not in left.schema:
            raise FatalContractError(f"Approximate comparison column {column!r} is absent from DataFrame schema")
        if not left.schema[column].is_float():
            raise FatalContractError(
                f"Approximate comparison column {column!r} must have a floating-point dtype, got {left.schema[column]}"
            )
    exact_columns = [column for column in left.columns if column not in approx_set]
    if exact_columns and not left.select(exact_columns).equals(right.select(exact_columns), null_equal=True):
        return False
    for column in approx_set:
        left_series = left[column]
        right_series = right[column]
        if not left_series.is_null().equals(right_series.is_null()):
            return False
        left_nan = left_series.is_nan().fill_null(False)
        right_nan = right_series.is_nan().fill_null(False)
        if not left_nan.equals(right_nan):
            return False
        valid_mask = left_series.is_not_null() & ~left_nan
        left_valid = left_series.filter(valid_mask)
        right_valid = right_series.filter(valid_mask)
        left_inf = left_valid.is_infinite()
        right_inf = right_valid.is_infinite()
        if not left_inf.equals(right_inf):
            return False
        if left_inf.any() and not left_valid.filter(left_inf).equals(right_valid.filter(right_inf)):
            return False
        finite_mask = ~left_inf
        left_finite = left_valid.filter(finite_mask)
        right_finite = right_valid.filter(finite_mask)
        if not left_finite.is_empty() and not bool(((left_finite - right_finite).abs() <= abs_tol).all()):
            return False
    return True
