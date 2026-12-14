"""Shared BulkStore artifact hashing, parallel transfer, bounded spilling, and station sorting."""

from __future__ import annotations

import hashlib
import sqlite3
from collections import OrderedDict
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import TracebackType
from typing import IO, Final

from rivretrieve._internal.store.validation import ArtifactChecksum

DEFAULT_MAX_OPEN_SPILLS: Final[int] = 64
DEFAULT_SORT_BATCH_SIZE: Final[int] = 4_096
DEFAULT_SORT_FETCH_SIZE: Final[int] = 4_096
_HASH_CHUNK_BYTES: Final[int] = 1024 * 1024


def file_sha256(path: Path) -> ArtifactChecksum:
    """Compute the canonical SHA-256 checksum of a file in bounded chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_HASH_CHUNK_BYTES):
            digest.update(chunk)
    return ArtifactChecksum(f"sha256:{digest.hexdigest()}")


def transfer_artifacts_parallel[T](
    targets: Sequence[tuple[Path, str]],
    transfer_one: Callable[[Path, str], T],
    *,
    max_in_flight: int = 1,
) -> tuple[T, ...]:
    """Transfer artifacts sequentially or in parallel with atomic cleanup on failure."""
    if type(max_in_flight) is not int or max_in_flight < 1:
        raise ValueError("max_in_flight must be a positive integer")
    if max_in_flight == 1 or len(targets) <= 1:
        downloaded: list[T] = []
        try:
            for target, url in targets:
                downloaded.append(transfer_one(target, url))
        except BaseException:
            for target, _url in targets:
                target.unlink(missing_ok=True)
            raise
        return tuple(downloaded)

    results: list[T | None] = [None] * len(targets)
    try:
        with ThreadPoolExecutor(max_workers=min(max_in_flight, len(targets))) as executor:
            futures = [(idx, executor.submit(transfer_one, target, url)) for idx, (target, url) in enumerate(targets)]
            for idx, future in futures:
                results[idx] = future.result()
    except BaseException:
        for target, _url in targets:
            target.unlink(missing_ok=True)
        raise
    return tuple(item for item in results if item is not None)


class SpillHandlePool:
    """Bounded LRU file-handle pool for multi-year UTF-8 spill files."""

    def __init__(self, max_open: int = DEFAULT_MAX_OPEN_SPILLS) -> None:
        self._max_open = max_open
        self._handles: OrderedDict[Path, IO[str]] = OrderedDict()

    def append_line(self, path: Path, line: str) -> None:
        handle = self._handles.get(path)
        if handle is None:
            if len(self._handles) >= self._max_open:
                _old_path, old_handle = self._handles.popitem(last=False)
                old_handle.close()
            handle = path.open("a", encoding="utf-8", newline="")
            self._handles[path] = handle
        else:
            self._handles.move_to_end(path)
        handle.write(line)

    def close_all(self) -> None:
        while self._handles:
            _path, handle = self._handles.popitem(last=False)
            handle.close()

    def __enter__(self) -> SpillHandlePool:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close_all()


class SpillClosingIterator[T]:
    """Close an inner iterator before running spill directory cleanup."""

    def __init__(self, inner: Iterator[T], cleanup: Callable[[], None]) -> None:
        self._inner = inner
        self._cleanup = cleanup
        self._closed = False

    def __iter__(self) -> Iterator[T]:
        return self

    def __next__(self) -> T:
        try:
            return next(self._inner)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            close_fn = getattr(self._inner, "close", None)
            if close_fn is not None:
                close_fn()
        finally:
            self._cleanup()

    def __del__(self) -> None:
        self.close()


def iter_station_sorted_lines(
    spill_path: Path,
    *,
    sorted_by_station: bool,
    sort_dir: Path,
    extract_station_key: Callable[[str], bytes],
    batch_size: int = DEFAULT_SORT_BATCH_SIZE,
    fetch_size: int = DEFAULT_SORT_FETCH_SIZE,
) -> Iterator[str]:
    """Yield UTF-8 lines ordered by station key and source sequence without temp B-trees."""
    if sorted_by_station:
        with spill_path.open("r", encoding="utf-8", newline="") as handle:
            for line in handle:
                yield line.rstrip("\n")
        return

    sort_db = sort_dir / f"{spill_path.stem}.sort.sqlite"
    connection = sqlite3.connect(sort_db)
    try:
        connection.execute("PRAGMA journal_mode = OFF")
        connection.execute("PRAGMA synchronous = OFF")
        connection.execute("PRAGMA temp_store = FILE")
        connection.execute(
            "CREATE TABLE rows "
            "(station_key BLOB NOT NULL, seq INTEGER NOT NULL, line TEXT NOT NULL, "
            "PRIMARY KEY (station_key, seq)) WITHOUT ROWID"
        )
        batch: list[tuple[bytes, int, str]] = []
        with spill_path.open("r", encoding="utf-8", newline="") as handle:
            for seq, raw_line in enumerate(handle):
                line = raw_line.rstrip("\n")
                batch.append((extract_station_key(line), seq, line))
                if len(batch) >= batch_size:
                    connection.executemany("INSERT INTO rows (station_key, seq, line) VALUES (?, ?, ?)", batch)
                    batch.clear()
            if batch:
                connection.executemany("INSERT INTO rows (station_key, seq, line) VALUES (?, ?, ?)", batch)
                batch.clear()
        connection.commit()
        cursor = connection.execute("SELECT line FROM rows ORDER BY station_key, seq")
        while fetched := cursor.fetchmany(fetch_size):
            for (line,) in fetched:
                yield line
    finally:
        connection.close()
        sort_db.unlink(missing_ok=True)
