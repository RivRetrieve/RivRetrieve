"""Unit tests for shared BulkStore I/O, sorting, hashing, and row-group digest helpers."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

import polars as pl
import pyarrow.parquet as pq
import pytest

from rivretrieve._internal.store.bulk_io import (
    SpillClosingIterator,
    SpillHandlePool,
    file_sha256,
    iter_station_sorted_lines,
    transfer_artifacts_parallel,
)
from rivretrieve._internal.store.compiler import (
    ENGINE_COLUMN_TYPES,
    ENGINE_INPUT_COLUMNS,
    SourceUnitInventoryHasher,
    row_group_digest,
    source_unit_inventory_fingerprint,
)


def test_file_sha256_streams_exact_digest(tmp_path: Path) -> None:
    payload = b"rivretrieve-bulk-payload-" * 100_000
    target = tmp_path / "artifact.bin"
    target.write_bytes(payload)
    expected = f"sha256:{hashlib.sha256(payload).hexdigest()}"
    assert str(file_sha256(target)) == expected


def test_transfer_artifacts_parallel_preserves_order_and_rolls_back(tmp_path: Path) -> None:
    targets = (
        (tmp_path / "a.zip", "https://example.test/a.zip"),
        (tmp_path / "b.zip", "https://example.test/b.zip"),
    )
    with pytest.raises(ValueError, match="max_in_flight"):
        transfer_artifacts_parallel(targets, lambda p, u: (p, u), max_in_flight=0)

    barrier = threading.Barrier(2, timeout=5.0)
    second_done = threading.Event()

    def concurrent_transfer(path: Path, url: str) -> tuple[Path, str]:
        barrier.wait()
        if url.endswith("/a.zip"):
            assert second_done.wait(timeout=5.0)
        else:
            second_done.set()
        path.write_bytes(url.encode("ascii"))
        return path, url

    results = transfer_artifacts_parallel(targets, concurrent_transfer, max_in_flight=2)
    assert results == targets
    assert all(path.is_file() for path, _ in targets)

    fail_targets = (
        (tmp_path / "c.zip", "https://example.test/c.zip"),
        (tmp_path / "d.zip", "https://example.test/d.zip"),
    )
    fail_barrier = threading.Barrier(2, timeout=5.0)

    def failing_transfer(path: Path, url: str) -> Path:
        fail_barrier.wait()
        path.write_bytes(b"partial")
        if url.endswith("/d.zip"):
            raise OSError("transfer aborted")
        return path

    with pytest.raises(OSError, match="transfer aborted"):
        transfer_artifacts_parallel(fail_targets, failing_transfer, max_in_flight=2)
    assert all(not path.exists() for path, _ in fail_targets)


def test_spill_handle_pool_bounds_open_handles_and_appends(tmp_path: Path) -> None:
    paths = [tmp_path / f"year-{idx}.txt" for idx in range(5)]
    with SpillHandlePool(max_open=2) as pool:
        for round_idx in range(3):
            for idx, path in enumerate(paths):
                pool.append_line(path, f"{round_idx}-{idx}\n")
                assert len(pool._handles) <= 2
    assert len(pool._handles) == 0
    for idx, path in enumerate(paths):
        assert path.read_text(encoding="utf-8").splitlines() == [f"0-{idx}", f"1-{idx}", f"2-{idx}"]


def test_spill_closing_iterator_closes_inner_before_cleanup() -> None:
    events: list[str] = []

    def inner():
        try:
            yield 1
            yield 2
        finally:
            events.append("inner-closed")

    iterator = SpillClosingIterator(inner(), lambda: events.append("cleanup"))
    assert next(iterator) == 1
    iterator.close()
    iterator.close()
    assert events == ["inner-closed", "cleanup"]


def test_iter_station_sorted_lines_skips_sqlite_when_sorted_and_avoids_temp_btree_when_unsorted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sorted_spill = tmp_path / "sorted.txt"
    sorted_spill.write_text("01,a\n02,b\n", encoding="utf-8")

    def forbid_connect(*args, **kwargs):
        raise AssertionError("SQLite must not open for already-sorted input")

    monkeypatch.setattr(sqlite3, "connect", forbid_connect)
    assert list(
        iter_station_sorted_lines(
            sorted_spill,
            sorted_by_station=True,
            sort_dir=tmp_path,
            extract_station_key=lambda line: line.split(",", 1)[0].encode("utf-8"),
        )
    ) == ["01,a", "02,b"]

    monkeypatch.undo()

    unsorted_spill = tmp_path / "unsorted.txt"
    unsorted_spill.write_text("02,first\n01,a\n02,second\n01,b\n", encoding="utf-8")

    plans: list[tuple[object, ...]] = []
    fetch_sizes: list[int] = []
    real_connect = sqlite3.connect

    class TrackedCursor:
        def __init__(self, cursor: sqlite3.Cursor) -> None:
            self._cursor = cursor

        def fetchmany(self, size: int):
            fetch_sizes.append(size)
            return self._cursor.fetchmany(size)

    class TrackedConnection(sqlite3.Connection):
        def execute(self, sql: str, *args):
            if sql.startswith("SELECT line FROM rows"):
                plans.extend(super().execute("EXPLAIN QUERY PLAN " + sql).fetchall())
                return TrackedCursor(super().execute(sql, *args))
            return super().execute(sql, *args)

    monkeypatch.setattr(
        sqlite3, "connect", lambda *args, **kwargs: real_connect(*args, factory=TrackedConnection, **kwargs)
    )

    result = list(
        iter_station_sorted_lines(
            unsorted_spill,
            sorted_by_station=False,
            sort_dir=tmp_path,
            extract_station_key=lambda line: line.split(",", 1)[0].encode("utf-8"),
            batch_size=2,
            fetch_size=2,
        )
    )
    assert result == ["01,a", "01,b", "02,first", "02,second"]
    assert plans and not any("TEMP B-TREE" in str(row[-1]).upper() for row in plans)
    assert set(fetch_sizes) == {2}
    assert not list(tmp_path.glob("*.sort.sqlite"))


def test_engine_schema_constants_and_inventory_hasher_match_fingerprint() -> None:
    assert tuple(ENGINE_COLUMN_TYPES) == ENGINE_INPUT_COLUMNS
    units = (("u1", 1, 3), ("u2", 2, 6), ("u3", 1, 1))
    hasher = SourceUnitInventoryHasher()
    for name, records, rows in units:
        hasher.update(name, records, rows)
    assert hasher.hexdigest() == source_unit_inventory_fingerprint(units)


def test_row_group_digest_round_trips_parquet_and_detects_mutations(tmp_path: Path) -> None:
    frame = pl.DataFrame(
        {
            "station_id": ["01", "02", "03"],
            "time": [datetime(2020, 1, 1), datetime(2020, 1, 2), datetime(2020, 1, 3)],
            "value": [1.5, None, -0.0],
            "flag": [True, False, None],
            "count": [10, None, 30],
            "note": ["ab", "", None],
            "day": [date(2020, 1, 1), None, date(2020, 1, 3)],
        },
        schema={
            "station_id": pl.String(),
            "time": pl.Datetime("us"),
            "value": pl.Float64(),
            "flag": pl.Boolean(),
            "count": pl.Int64(),
            "note": pl.String(),
            "day": pl.Date(),
        },
    )
    path = tmp_path / "part-0.parquet"
    table = frame.to_arrow()
    with pq.ParquetWriter(path, table.schema, compression="zstd", write_statistics=True) as writer:
        writer.write_table(table, row_group_size=table.num_rows)
    reloaded = pl.from_arrow(pq.ParquetFile(path).read_row_group(0))
    assert isinstance(reloaded, pl.DataFrame)

    base = row_group_digest(frame)
    assert row_group_digest(reloaded) == base
    assert row_group_digest(frame.with_columns(pl.lit([1.5, None, 1.0]).alias("value"))) != base
    assert row_group_digest(frame.with_columns(pl.Series("note", ["ab", None, None], dtype=pl.String))) != base
    assert row_group_digest(frame.with_columns(pl.Series("note", ["a", "b", None], dtype=pl.String))) != base
    assert row_group_digest(frame.select(list(reversed(frame.columns)))) != base
    assert row_group_digest(frame.reverse()) != base
    assert row_group_digest(frame.with_columns(pl.col("count").cast(pl.Int32))) != base
