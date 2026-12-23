from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

from rivretrieve._internal.catalogues.native import (
    PYPROJ_COORDINATE_ABS_TOL,
    NativeTable,
    RetrievedAt,
    frames_equivalent,
    read_native_table,
    stamp_native_table,
    write_native_table,
)
from rivretrieve._internal.issues import FatalContractError


def test_stamp_native_table_preserves_source_rows_and_appends_retrieval_instant() -> None:
    source = pl.DataFrame({"providerKey": [2, 1], "sourceValue": ["b", "a"]})
    instant = datetime(2026, 8, 1, 18, 31, 8, tzinfo=UTC)

    table = stamp_native_table(source, RetrievedAt(instant))

    expected = source.with_columns(
        pl.lit(instant).cast(pl.Datetime(time_unit="us", time_zone="UTC")).alias("retrieved_at")
    )
    pl_testing.assert_frame_equal(table.data, expected)


@pytest.mark.parametrize(
    "value",
    [
        datetime(2026, 8, 1, 18, 31, 8),
        datetime(2026, 8, 1, 20, 31, 8, tzinfo=timezone(timedelta(hours=2))),
    ],
)
def test_retrieved_at_rejects_naive_or_non_utc_datetime(value: datetime) -> None:
    with pytest.raises(FatalContractError):
        RetrievedAt(value)


def test_stamp_native_table_rejects_reserved_source_column() -> None:
    source = pl.DataFrame({"retrieved_at": ["source-owned"]})

    with pytest.raises(FatalContractError):
        stamp_native_table(source, RetrievedAt(datetime(2026, 8, 1, tzinfo=UTC)))


@pytest.mark.parametrize(
    "data",
    [
        pl.DataFrame({"code": ["a"]}),
        pl.DataFrame(
            {"retrieved_at": [datetime(2026, 8, 1, tzinfo=UTC), None]},
            schema={"retrieved_at": pl.Datetime(time_unit="us", time_zone="UTC")},
        ),
        pl.DataFrame({"retrieved_at": ["2026-08-01T00:00:00Z"]}),
        pl.DataFrame(
            {"retrieved_at": [datetime(2026, 8, 1)]},
            schema={"retrieved_at": pl.Datetime(time_unit="us")},
        ),
    ],
)
def test_native_table_rejects_invalid_retrieved_at_column(data: pl.DataFrame) -> None:
    with pytest.raises(FatalContractError):
        NativeTable(data)


def test_native_table_parquet_round_trip(tmp_path: Path) -> None:
    source = pl.DataFrame({"source": ["a", "b"], "measurement": [1.5, 2.5]})
    table = stamp_native_table(
        source,
        RetrievedAt(datetime(2026, 8, 1, 18, 31, 8, tzinfo=UTC)),
    )
    path = tmp_path / "nested" / "native.parquet"

    write_native_table(table, path)
    restored = read_native_table(path)

    pl_testing.assert_frame_equal(restored.data, table.data)


def test_frames_equivalent_with_float_tolerance_accepts_within_tol_and_rejects_violations() -> None:
    base = pl.DataFrame(
        {
            "station_id": ["s1", "s2", "s3", "s4"],
            "latitude": [59.123456789012, None, float("nan"), 60.0],
            "longitude": [24.987654321098, None, float("nan"), 25.0],
            "elevation": [10.0, 20.0, 30.0, 40.0],
        }
    )
    within = pl.DataFrame(
        {
            "station_id": ["s1", "s2", "s3", "s4"],
            "latitude": [59.123456789012 + 1.4e-14, None, float("nan"), 60.0 - 5e-13],
            "longitude": [24.987654321098 - 1.4e-14, None, float("nan"), 25.0 + 1e-12],
            "elevation": [10.0, 20.0, 30.0, 40.0],
        }
    )
    assert frames_equivalent(
        base, within, approx_float_columns=("latitude", "longitude"), abs_tol=PYPROJ_COORDINATE_ABS_TOL
    )
    assert not frames_equivalent(base, within)

    beyond = base.with_columns(
        pl.when(pl.col("station_id") == "s1")
        .then(pl.col("latitude") + 2e-12)
        .otherwise(pl.col("latitude"))
        .alias("latitude")
    )
    assert not frames_equivalent(
        base, beyond, approx_float_columns=("latitude", "longitude"), abs_tol=PYPROJ_COORDINATE_ABS_TOL
    )

    null_mismatch = base.with_columns(
        pl.when(pl.col("station_id") == "s2").then(0.0).otherwise(pl.col("latitude")).alias("latitude")
    )
    assert not frames_equivalent(
        base, null_mismatch, approx_float_columns=("latitude", "longitude"), abs_tol=PYPROJ_COORDINATE_ABS_TOL
    )

    nan_vs_finite = base.with_columns(
        pl.when(pl.col("station_id") == "s3").then(0.0).otherwise(pl.col("latitude")).alias("latitude")
    )
    assert not frames_equivalent(
        base, nan_vs_finite, approx_float_columns=("latitude", "longitude"), abs_tol=PYPROJ_COORDINATE_ABS_TOL
    )

    nan_vs_null = base.with_columns(
        pl.when(pl.col("station_id") == "s3").then(None).otherwise(pl.col("latitude")).alias("latitude")
    )
    assert not frames_equivalent(
        base, nan_vs_null, approx_float_columns=("latitude", "longitude"), abs_tol=PYPROJ_COORDINATE_ABS_TOL
    )

    one_ulp_exact_col = base.with_columns(
        pl.when(pl.col("station_id") == "s1")
        .then(math.nextafter(10.0, math.inf))
        .otherwise(pl.col("elevation"))
        .alias("elevation")
    )
    assert not frames_equivalent(
        base, one_ulp_exact_col, approx_float_columns=("latitude", "longitude"), abs_tol=PYPROJ_COORDINATE_ABS_TOL
    )

    assert not frames_equivalent(
        base,
        base.select(["longitude", "latitude", "station_id", "elevation"]),
        approx_float_columns=("latitude", "longitude"),
        abs_tol=PYPROJ_COORDINATE_ABS_TOL,
    )
    assert not frames_equivalent(
        base,
        base.reverse(),
        approx_float_columns=("latitude", "longitude"),
        abs_tol=PYPROJ_COORDINATE_ABS_TOL,
    )
    assert not frames_equivalent(
        base,
        base.with_columns(pl.col("latitude").cast(pl.Float32)),
        approx_float_columns=("latitude", "longitude"),
        abs_tol=PYPROJ_COORDINATE_ABS_TOL,
    )

    inf_pos = pl.DataFrame({"x": [math.inf, -math.inf]})
    inf_neg = pl.DataFrame({"x": [-math.inf, math.inf]})
    assert frames_equivalent(inf_pos, inf_pos, approx_float_columns=("x",), abs_tol=1e-12)
    assert not frames_equivalent(inf_pos, inf_neg, approx_float_columns=("x",), abs_tol=1e-12)

    empty = base.clear()
    assert frames_equivalent(
        empty, empty, approx_float_columns=("latitude", "longitude"), abs_tol=PYPROJ_COORDINATE_ABS_TOL
    )

    with pytest.raises(FatalContractError):
        frames_equivalent(base, base, approx_float_columns=("missing_col",), abs_tol=1e-12)
    with pytest.raises(FatalContractError):
        frames_equivalent(base, base, approx_float_columns=("station_id",), abs_tol=1e-12)
    with pytest.raises(FatalContractError):
        frames_equivalent(base, base, approx_float_columns=("latitude",), abs_tol=-1e-12)
    with pytest.raises(FatalContractError):
        frames_equivalent(base, base, approx_float_columns=("latitude",), abs_tol=math.nan)
