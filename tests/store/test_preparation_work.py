"""Deterministic preparation work and scratch bounds, without national inputs."""

import pytest

from rivretrieve._internal.providers.pl_imgw import bulk as imgw
from rivretrieve._internal.store import compiler
from tests.store.certification_support import artifact_and_request, rows


def test_imgw_reconciliation_keys_bound_repeated_path_storage() -> None:
    source = ("1", "S", "R", "2022", "03", "01", "100", "1", "2", "1")
    short = imgw._imgw_source_unit(0, 1, source)
    assert len(short.source_unit) == 84
    assert short.publisher_records == 1
    assert short.expected_emitted_rows == 3
    assert short != imgw._imgw_source_unit(1, 1, source)
    assert short != imgw._imgw_source_unit(0, 2, source)
    assert short != imgw._imgw_source_unit(0, 1, (*source[:-1], ""))


def test_reconciliation_journal_does_not_duplicate_text_keys(tmp_path, monkeypatch) -> None:
    from rivretrieve._internal.store import (
        NativeObservationBatch,
        ObservationBatchStream,
        SourceUnitContribution,
        SourceUnitCount,
        source_unit_inventory_fingerprint,
    )

    _artifact, request = artifact_and_request(tmp_path)
    original = compiler._record_source_units
    schemas = []

    def record(database, units):
        original(database, units)
        schemas.append(database.execute("SELECT sql FROM sqlite_master WHERE name='source_units'").fetchone()[0])

    monkeypatch.setattr(compiler, "_record_source_units", record)
    batch = NativeObservationBatch(rows(), (SourceUnitCount("one", 1, 1),), (SourceUnitContribution("one", 1),))
    compiler.compile_store_batches(
        request,
        ObservationBatchStream(
            request.source_columns,
            (batch,),
            1,
            1,
            source_unit_inventory_fingerprint((("one", 1, 1),)),
        ),
    )
    assert schemas and all("WITHOUT ROWID" in schema for schema in schemas)


def test_imgw_single_pass_parses_each_cell_once_and_rejects_invalid_later_product(tmp_path, monkeypatch) -> None:
    import zipfile

    artifact = tmp_path / "codz_2022_03.zip"
    with zipfile.ZipFile(artifact, "w") as archive:
        archive.writestr("codz_2022_03.csv", "1;S;R;2022;03;01;100;1;2;1\r\n")
    original = imgw._native_value
    cells = []

    def decode(raw, *args):
        cells.append(raw)
        return original(raw, *args)

    monkeypatch.setattr(imgw, "_native_value", decode)
    emitted = list(imgw.decode_imgw_batches(artifact).batches)
    assert len(emitted) == 3
    assert sorted(cells) == ["1", "100", "2"]
    with zipfile.ZipFile(artifact, "w") as archive:
        archive.writestr("codz_2022_03.csv", "1;S;R;2022;03;01;100;1;NaN;1\r\n")
    with pytest.raises(ValueError, match="finite"):
        imgw.decode_imgw_batches(artifact)


@pytest.mark.parametrize("archive_count", [1, 4])
def test_shared_station_sort_bounds_fetched_rows_and_cleans_temp_db(tmp_path, monkeypatch, archive_count) -> None:
    import sqlite3

    from rivretrieve._internal.store.bulk_io import iter_station_sorted_lines

    fetch_sizes = []
    original_connect = sqlite3.connect

    class Cursor:
        def __init__(self, cursor):
            self.cursor = cursor

        def fetchmany(self, size):
            fetch_sizes.append(size)
            return self.cursor.fetchmany(size)

    class Connection:
        def __init__(self, *args, **kwargs):
            self.connection = original_connect(*args, **kwargs)

        def execute(self, sql):
            return Cursor(self.connection.execute(sql))

        def __getattr__(self, name):
            return getattr(self.connection, name)

    monkeypatch.setattr(sqlite3, "connect", Connection)
    spill = tmp_path / "spill.txt"
    lines = [f"{i},payload-{i}" for i in range(6)]
    spill.write_text("\n".join(lines) + "\n", encoding="utf-8")
    sort_dirs = [tmp_path / f"sort-{idx}" for idx in range(archive_count)]
    for d in sort_dirs:
        d.mkdir()
    iterators = [
        iter_station_sorted_lines(
            spill,
            sorted_by_station=False,
            sort_dir=d,
            extract_station_key=lambda ln: ln.split(",", 1)[0].encode("utf-8"),
            batch_size=4,
            fetch_size=2,
        )
        for d in sort_dirs
    ]
    try:
        for iterator in iterators:
            assert next(iterator) == lines[0]
        assert fetch_sizes == [2] * archive_count
        for iterator in iterators:
            assert list(iterator) == lines[1:]
        assert set(fetch_sizes) == {2}
    finally:
        for iterator in iterators:
            iterator.close()
    assert all(not list(d.iterdir()) for d in sort_dirs)


def test_streamed_certification_decodes_source_once(tmp_path, monkeypatch) -> None:
    from rivretrieve._internal.store import (
        NativeObservationBatch,
        ObservationBatchStream,
        SourceUnitContribution,
        SourceUnitCount,
        certify_store_batches,
        source_unit_inventory_fingerprint,
        validation,
    )

    artifact, request = artifact_and_request(tmp_path)
    original = validation._validate_partition
    validated = []
    decoded = []

    def validate(*args, **kwargs):
        validated.append(args[0])
        return original(*args, **kwargs)

    def decode(path):
        decoded.append(path.read_bytes())
        return ObservationBatchStream(
            request.source_columns,
            (NativeObservationBatch(rows(), (SourceUnitCount("one", 1, 1),), (SourceUnitContribution("one", 1),)),),
            1,
            1,
            source_unit_inventory_fingerprint((("one", 1, 1),)),
        )

    monkeypatch.setattr(validation, "_validate_partition", validate)
    certify_store_batches(request, artifact, decode)
    assert validated == ["product=discharge/year=1998"]
    assert decoded == [b"publisher fixture bytes"]


def test_shared_station_sort_uses_managed_ordering_index(tmp_path, monkeypatch) -> None:
    import sqlite3

    from rivretrieve._internal.store.bulk_io import iter_station_sorted_lines

    plans = []
    original = sqlite3.connect

    class Connection(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.startswith("SELECT line"):
                plans.extend(super().execute("EXPLAIN QUERY PLAN " + sql).fetchall())
            return super().execute(sql, *args)

    monkeypatch.setattr(sqlite3, "connect", lambda path: original(path, factory=Connection))
    spill = tmp_path / "spill.txt"
    spill.write_text("2,a\n0,b\n1,c\n", encoding="utf-8")
    result = list(
        iter_station_sorted_lines(
            spill,
            sorted_by_station=False,
            sort_dir=tmp_path,
            extract_station_key=lambda ln: ln.split(",", 1)[0].encode("utf-8"),
        )
    )
    assert [ln.split(",", 1)[0] for ln in result] == ["0", "1", "2"]
    assert plans and not any("TEMP B-TREE" in row[-1].upper() for row in plans)
