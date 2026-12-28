"""accumulated store conformance : Manifest × ParseRows × Coverage → NativeStoreEffects."""

from __future__ import annotations

import json
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import polars as pl
import pytest
from jsonschema import Draft202012Validator, FormatChecker
from polars.testing import assert_frame_equal

from rivretrieve._internal.coverage import CoverageInterval, RequestedInterval, remainder
from rivretrieve._internal.engine import RowsSchema
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesWindow,
    SourceIdentity,
    SourceSeries,
    known,
    stable_id,
)
from rivretrieve._internal.store import ObservationStoreRefusedError, StoreQuery, StoreReader, StoreRoot, validate_store
from rivretrieve._internal.store.accumulation import StoreUpdate, SuccessfulReplacement, accumulate
from rivretrieve._internal.store.integrity import seal_store
from rivretrieve._internal.store.validation import AccumulatedStoreManifest

_ROOT = Path(__file__).parents[1]
_FIXTURES = _ROOT / "tests/test_data/source_series_store_conformance/accumulated"
_PROVIDER = ProviderId("fixture_live")
_PRODUCT = ProductId("level")
_T1 = datetime(2026, 9, 1, tzinfo=UTC)
_T2 = datetime(2026, 9, 2, tzinfo=UTC)


def _interval(start: str, end: str) -> RequestedInterval:
    return RequestedInterval(datetime.fromisoformat(start), datetime.fromisoformat(end))


def _coverage(start: str, end: str, retrieved: datetime = _T1, station: str = "a") -> CoverageInterval:
    return CoverageInterval(
        stable_id("controlled fixture", str(_PROVIDER), station, str(_PRODUCT)),
        _interval(start, end),
        retrieved,
        stable_id(start, end, retrieved.isoformat()),
    )


def _rows(times: list[datetime], values: list[float | None]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "station_id": ["a"] * len(times),
            "product_id": ["level"] * len(times),
            "time": times,
            "value": values,
            "time_zone": ["unknown"] * len(times),
            "series_id": [stable_id("controlled fixture", str(_PROVIDER), "a", str(_PRODUCT))] * len(times),
            "facts_id": [stable_id("controlled fixture", "level", "cm")] * len(times),
            "source_unit": ["cm"] * len(times),
        },
        schema=RowsSchema.polars_schema,
    )


def _rows_update(provider: ProviderId, rows: pl.DataFrame, coverage: CoverageInterval) -> StoreUpdate:
    facts = PhysicalFacts(
        facts_id=stable_id("controlled fixture", "level", "cm"),
        quantity=known("stage", "controlled fixture"),
        source_unit=known("cm", "controlled fixture"),
        normalized_unit="cm",
    )
    definition = SourceSeries(
        series_id=coverage.series_id,
        provider_id=str(provider),
        station_id="a",
        product_id="level",
        identity=SourceIdentity(namespace="controlled fixture", origin="mapping", evidence=("controlled fixture",)),
        facts=(facts,),
    )
    outcome = RetrievalOutcome(
        outcome_id=uuid4().hex,
        series_id=coverage.series_id,
        station_id="a",
        product_id="level",
        window=SeriesWindow(start=coverage.interval.start, end=coverage.interval.end),
        status=OutcomeStatus.EMPTY if rows.is_empty() else OutcomeStatus.SUCCESS,
        facts_ids=(facts.facts_id,),
        retrieved_at=coverage.retrieved_at,
    )
    coverage = CoverageInterval(coverage.series_id, coverage.interval, coverage.retrieved_at, outcome.outcome_id)
    return StoreUpdate((definition,), (), (outcome,), (SuccessfulReplacement(coverage, rows),))


def _accumulate_rows(store: StoreRoot, provider: ProviderId, rows: pl.DataFrame, coverage: CoverageInterval):
    return accumulate(store, provider, _rows_update(provider, rows, coverage))


def _coverage_shape(coverage):
    return tuple((item.series_id, item.interval, item.retrieved_at) for item in coverage)


def _read(store: Path) -> pl.DataFrame:
    return (
        StoreReader()
        .query(StoreQuery(StoreRoot(store), _PROVIDER, ("a",), (_PRODUCT,), datetime(2019, 1, 1), datetime(2022, 1, 1)))
        .rows
    )


def test_normative_schema_and_committed_conformance_stores(tmp_path: Path) -> None:
    schema = json.loads((_ROOT / "src/rivretrieve/_internal/store/manifest.schema.json").read_text())["$defs"][
        "accumulated"
    ]
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    valid = tmp_path / "valid_empty"
    shutil.copytree(_FIXTURES / "valid_empty", valid)
    seal_store(StoreRoot(valid), _PROVIDER)
    document = json.loads((valid / "manifest.json").read_text())
    validator.validate(document)
    manifest = validate_store(StoreRoot(valid), _PROVIDER).manifest
    assert isinstance(manifest, AccumulatedStoreManifest)
    assert manifest.coverage[0].interval == _interval("2020-01-01", "2020-01-31T23:59:59.999999")
    assert_frame_equal(_read(valid), pl.DataFrame(schema=RowsSchema.polars_schema))
    invalid = _FIXTURES / "invalid_coverage_order"
    with pytest.raises(ObservationStoreRefusedError, match="coverage.interval:0"):
        validate_store(StoreRoot(invalid), _PROVIDER)
    physical = tmp_path / "valid_native_rows"
    shutil.copytree(_FIXTURES / "valid_native_rows", physical)
    seal_store(StoreRoot(physical), _PROVIDER)
    validator.validate(json.loads((physical / "manifest.json").read_text()))
    assert_frame_equal(_read(physical), _rows([datetime(2020, 1, 1)] * 2 + [datetime(2020, 1, 2)], [12.4, 12.4, None]))
    with pytest.raises(ObservationStoreRefusedError, match="value_state.combination"):
        validate_store(StoreRoot(_FIXTURES / "invalid_published_blank"), _PROVIDER)
    document["coverage"][0]["retrieved_at"] = "2026-09-06T11:00:00.000000"
    assert list(validator.iter_errors(document))


def test_closed_interval_remainder_preserves_single_microsecond_holes() -> None:
    whole = _interval("2020-01-01", "2020-12-31T23:59:59.999999")
    held = _interval("2020-01-01", "2020-06-30T23:59:59.999999")
    assert remainder(whole, (held,)) == (_interval("2020-07-01", "2020-12-31T23:59:59.999999"),)
    point = datetime(2020, 3, 1)
    assert remainder(
        whole,
        (
            RequestedInterval(whole.start, point - timedelta(microseconds=1)),
            RequestedInterval(point + timedelta(microseconds=1), whole.end),
        ),
    ) == (RequestedInterval(point, point),)
    assert remainder(whole, (whole,)) == ()


def test_accumulation_refresh_keeps_native_values_duplicates_and_other_windows(tmp_path: Path) -> None:
    store = StoreRoot(tmp_path / "store")
    january = _coverage("2020-01-01", "2020-01-31T23:59:59.999999")
    february = _coverage("2020-02-01", "2020-02-29T23:59:59.999999", _T2)
    first = _rows([datetime(2020, 1, 1)] * 2, [12.4, 12.4])
    second = _rows([datetime(2020, 2, 1)], [None])
    _accumulate_rows(store, _PROVIDER, first, january)
    _accumulate_rows(store, _PROVIDER, second, february)
    assert_frame_equal(_read(store), pl.concat([first, second]))
    status = StoreReader().status(store, _PROVIDER)
    assert _coverage_shape(status.coverage) == _coverage_shape((january, february))
    assert status.bytes_on_disk == sum(path.stat().st_size for path in store.rglob("*") if path.is_file())
    physical = pl.read_parquet(next(store.rglob("*.parquet")))
    assert physical["value"].to_list() == [12.4, 12.4, None]
    _accumulate_rows(store, _PROVIDER, first.head(1), january)
    assert_frame_equal(_read(store), pl.concat([second, first.head(1)]))
    _accumulate_rows(store, _PROVIDER, first.clear(), january)
    assert_frame_equal(_read(store), second)
    assert _coverage_shape(StoreReader().status(store, _PROVIDER).coverage) == _coverage_shape((february, january))


def test_refresh_splits_coverage_with_original_retrieval_instants(tmp_path: Path) -> None:
    store = StoreRoot(tmp_path / "store")
    empty = pl.DataFrame(schema=RowsSchema.polars_schema)
    _accumulate_rows(store, _PROVIDER, empty, _coverage("2020-01-01", "2020-01-31T23:59:59.999999"))
    _accumulate_rows(store, _PROVIDER, empty, _coverage("2020-01-10", "2020-01-20T23:59:59.999999", _T2))
    assert _coverage_shape(StoreReader().status(store, _PROVIDER).coverage) == _coverage_shape(
        (
            _coverage("2020-01-01", "2020-01-09T23:59:59.999999"),
            _coverage("2020-01-21", "2020-01-31T23:59:59.999999"),
            _coverage("2020-01-10", "2020-01-20T23:59:59.999999", _T2),
        )
    )


def test_failed_atomic_replacement_keeps_previous_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = StoreRoot(tmp_path / "store")
    rows = _rows([datetime(2020, 1, 1)], [12.4])
    coverage = _coverage("2020-01-01", "2020-01-31T23:59:59.999999")
    _accumulate_rows(store, _PROVIDER, rows, coverage)
    before = {p.relative_to(store): p.read_bytes() for p in store.rglob("*") if p.is_file()}
    rename = os.replace

    def fail_publish(path: Path, target: Path) -> None:
        if ".stage-" in Path(path).name and target == store:
            raise OSError("controlled publish failure")
        return rename(path, target)

    monkeypatch.setattr(os, "replace", fail_publish)
    with pytest.raises(OSError, match="controlled publish failure"):
        _accumulate_rows(store, _PROVIDER, rows.clear(), coverage)
    assert {p.relative_to(store): p.read_bytes() for p in store.rglob("*") if p.is_file()} == before
    assert [path.name for path in tmp_path.glob(".store.*")] == [".store.owner"]


def test_unknown_revision_and_overlapping_coverage_refuse_before_parquet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import rivretrieve._internal.store.validation as validation

    store = tmp_path / "store"
    shutil.copytree(_FIXTURES / "valid_empty", store)
    path = store / "manifest.json"
    doc = json.loads(path.read_text())
    doc["coverage"].append(doc["coverage"][0])
    path.write_text(json.dumps(doc))
    with pytest.raises(ObservationStoreRefusedError, match="coverage.overlap:"):
        validate_store(StoreRoot(store), _PROVIDER)

    def forbidden_open(path: Path) -> None:
        pytest.fail(f"opened {path}")

    monkeypatch.setattr(validation, "_open_parquet", forbidden_open)
    for version in (9, 99):
        doc["format_version"] = version
        path.write_text(json.dumps(doc))
        with pytest.raises(ObservationStoreRefusedError, match=f"unsupported format revision {version}"):
            validate_store(StoreRoot(store), _PROVIDER)


def test_one_batch_reads_and_writes_affected_partition_once(tmp_path, monkeypatch):
    store = StoreRoot(tmp_path / "store")
    first = _rows([datetime(2020, 1, 1), datetime(2020, 2, 1)], [1.0, 2.0])
    _accumulate_rows(store, _PROVIDER, first, _coverage("2020-01-01", "2020-12-31"))
    additions = tuple(
        _rows_update(
            _PROVIDER,
            _rows([datetime(2020, month, 1)] * 2, [3.0, 3.0]),
            _coverage(f"2020-{month:02d}-01", f"2020-{month:02d}-28", _T2),
        )
        for month in (1, 2)
    )
    update = StoreUpdate(
        additions[0].series,
        (),
        tuple(item.outcomes[0] for item in additions),
        tuple(item.replacements[0] for item in additions),
    )
    read, write = pl.read_parquet, pl.DataFrame.write_parquet
    reads, writes = [], []

    def track_read(path, *args, **kwargs):
        reads.append(Path(path))
        return read(path, *args, **kwargs)

    def track_write(frame, path, *args, **kwargs):
        writes.append(Path(path))
        return write(frame, path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(pl, "read_parquet", track_read)
        patch.setattr(pl.DataFrame, "write_parquet", track_write)
        accumulate(store, _PROVIDER, update)
    assert len(reads) == len(writes) == 1
    expected = pl.concat([item.replacements[0].rows for item in additions])
    assert_frame_equal(_read(store), expected)


def test_metadata_only_update_opens_no_observations_and_preserves_hardlink_identity(tmp_path, monkeypatch):
    import rivretrieve._internal.store.integrity as integrity
    import rivretrieve._internal.store.validation as validation

    store = StoreRoot(tmp_path / "store")
    _accumulate_rows(store, _PROVIDER, _rows([datetime(2020, 1, 1)], [1.0]), _coverage("2020-01-01", "2020-12-31"))
    path = next(store.rglob("*.parquet"))
    inode = path.stat().st_ino
    digest = integrity._digest

    def forbidden(*args, **kwargs):
        pytest.fail("Metadata-only update opened observation data")

    def metadata_digest(path):
        if path.suffix == ".parquet":
            forbidden()
        return digest(path)

    with monkeypatch.context() as patch:
        patch.setattr(pl, "read_parquet", forbidden)
        patch.setattr(pl.DataFrame, "write_parquet", forbidden)
        patch.setattr(validation, "_open_parquet", forbidden)
        patch.setattr(integrity, "_digest", metadata_digest)
        accumulate(store, _PROVIDER, StoreUpdate((), (), (), ()))
    assert next(store.rglob("*.parquet")).stat().st_ino == inode
    integrity.inspect_integrity(store, _PROVIDER)


def test_small_update_never_reads_unrelated_partition_and_bounds_support(tmp_path, monkeypatch):
    import rivretrieve._internal.store.integrity as integrity
    import rivretrieve._internal.store.validation as validation

    store = StoreRoot(tmp_path / "store")
    for year in (2020, 2021):
        _accumulate_rows(
            store, _PROVIDER, _rows([datetime(year, 1, 1)], [1.0]), _coverage(f"{year}-01-01", f"{year}-12-31")
        )
    unrelated = next((store / "product=level/year=2021").glob("*.parquet"))
    inode = unrelated.stat().st_ino
    digest, opened = integrity._digest, validation._open_parquet

    def check_digest(path):
        assert "year=2021" not in str(path)
        return digest(path)

    def check_open(path):
        assert "year=2021" not in str(path)
        return opened(path)

    with monkeypatch.context() as patch:
        patch.setattr(integrity, "_digest", check_digest)
        patch.setattr(validation, "_open_parquet", check_open)
        for _ in range(4):
            manifest = _accumulate_rows(
                store, _PROVIDER, _rows([datetime(2020, 1, 1)], [2.0]), _coverage("2020-01-01", "2020-12-31", _T2)
            )
    assert unrelated.stat().st_ino == inode
    assert len(manifest.outcomes) == len(manifest.coverage) == 2


def test_failed_linked_update_preserves_readable_previous_generation(tmp_path, monkeypatch):
    import rivretrieve._internal.store.integrity as integrity

    store = StoreRoot(tmp_path / "store")
    rows = _rows([datetime(2020, 1, 1)], [1.0])
    _accumulate_rows(store, _PROVIDER, rows, _coverage("2020-01-01", "2020-12-31"))
    write = Path.write_text
    failure = OSError("authored late metadata disk failure")

    def fail_manifest(path, *args, **kwargs):
        if path.name == "manifest.json" and ".stage-" in str(path):
            raise failure
        return write(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", fail_manifest)
        with pytest.raises(OSError) as caught:
            accumulate(store, _PROVIDER, StoreUpdate((), (), (), ()))
    assert caught.value is failure
    integrity.inspect_integrity(store, _PROVIDER)
    assert_frame_equal(_read(store), rows)


def test_compaction_cannot_hide_invalid_unreferenced_stage_outcome(tmp_path):
    store = StoreRoot(tmp_path / "store")
    update = _rows_update(_PROVIDER, _rows([datetime(2020, 1, 1)], [1.0]), _coverage("2020-01-01", "2020-12-31"))
    invalid = update.outcomes[0].model_copy(update={"facts_ids": ("unknown-fact",)})
    with pytest.raises(ObservationStoreRefusedError, match="outcome.facts"):
        accumulate(store, _PROVIDER, StoreUpdate(update.series, (), (invalid,), ()))
    assert not store.exists()


def test_failed_update_cannot_bless_preexisting_ctime_only_corruption(tmp_path):
    store = StoreRoot(tmp_path / "store")
    for year in (2019, 2020, 2021):
        _accumulate_rows(
            store, _PROVIDER, _rows([datetime(year, 1, 1)], [1.0]), _coverage(f"{year}-01-01", f"{year}-12-31")
        )
    partition = next((store / "product=level/year=2021").glob("*.parquet"))
    before = partition.stat()
    content = bytearray(partition.read_bytes())
    content[len(content) // 2] ^= 1
    partition.write_bytes(content)
    os.utime(partition, ns=(before.st_atime_ns, before.st_mtime_ns))
    seal = (store / "integrity.json").read_bytes()
    for _ in range(2):
        with pytest.raises(ObservationStoreRefusedError, match="digest"):
            # Reuse links healthy 2019 before encountering corrupt 2021.
            _accumulate_rows(
                store, _PROVIDER, _rows([datetime(2020, 1, 1)], [2.0]), _coverage("2020-01-01", "2020-12-31", _T2)
            )
        assert (store / "integrity.json").read_bytes() == seal


@pytest.mark.parametrize("years", [(2020, 2021), (2020, 2021, 2022)])
def test_rolling_snapshot_reuses_untouched_year_with_original_acquisition(tmp_path, monkeypatch, years):
    from dataclasses import replace

    import rivretrieve._internal.store.integrity as integrity
    import rivretrieve._internal.store.validation as validation

    def snapshot(times, values, start, end, acquired):
        rows = _rows(times, values)
        update = _rows_update(_PROVIDER, rows, _coverage(start, end, acquired))
        outcome = update.outcomes[0].model_copy(
            update={
                "coverage": "observations",
                "observation_keys": tuple(rows.select("facts_id", "time", "time_zone").iter_rows()),
            }
        )
        return replace(update, outcomes=(outcome,))

    store = StoreRoot(tmp_path / "store")
    times = [datetime(2020, 12, 31), *(datetime(year, 1, 1) for year in years[1:])]
    initial = snapshot(times, [1.0] * len(times), "2020-12-31", f"{years[-1]}-01-01", _T1)
    accumulate(store, _PROVIDER, initial)
    original = initial.outcomes[0]
    held = next((store / "product=level/year=2020").glob("*.parquet"))
    inode = held.stat().st_ino

    def guard(operation):
        def checked(path, *args, **kwargs):
            assert "year=2020" not in str(path), "Untouched snapshot partition was read, hashed or copied"
            return operation(path, *args, **kwargs)

        return checked

    with monkeypatch.context() as patch:
        patch.setattr(integrity, "_digest", guard(integrity._digest))
        patch.setattr(validation, "_open_parquet", guard(validation._open_parquet))
        patch.setattr(pl, "read_parquet", guard(pl.read_parquet))
        patch.setattr(shutil, "copyfile", guard(shutil.copyfile))
        for index, year in enumerate(years[1:], 1):
            manifest = accumulate(
                store,
                _PROVIDER,
                snapshot(
                    [datetime(year, 1, 1)],
                    [float(index + 1)],
                    f"{year}-01-01",
                    f"{year}-01-02",
                    _T1 + timedelta(days=index),
                ),
            )
            retained = next(item for item in manifest.outcomes if original.observation_keys[0] in item.observation_keys)
            assert retained.model_dump(exclude={"outcome_id", "observation_keys"}) == original.model_dump(
                exclude={"outcome_id", "observation_keys"}
            )
            assert retained.retrieved_at == _T1
            assert held.stat().st_ino == inode

    assert_frame_equal(_read(store), _rows(times, [float(index + 1) for index in range(len(times))]))
    integrity.audit_store(store, _PROVIDER)


@pytest.mark.parametrize(
    "defect", ["time", "calls", "window", "foreign_id", "rewritten_id", "missing_key", "extra_key"]
)
def test_rolling_snapshot_reuse_rejects_changed_acquisition_or_key_support(tmp_path, defect):
    from dataclasses import replace

    from rivretrieve._internal.store import PartitionIdentifier
    from rivretrieve._internal.store.authority import retained_snapshot_outcome
    from rivretrieve._internal.store.integrity import _preserves_support, inspect_integrity

    store = StoreRoot(tmp_path / "store")
    rows = _rows([datetime(2020, 12, 31), datetime(2021, 1, 1)], [1.0, 2.0])
    update = _rows_update(_PROVIDER, rows, _coverage("2020-12-31", "2021-01-01"))
    original = update.outcomes[0].model_copy(
        update={
            "coverage": "observations",
            "observation_keys": tuple(rows.select("facts_id", "time", "time_zone").iter_rows()),
        }
    )
    accumulate(store, _PROVIDER, replace(update, outcomes=(original,)))
    previous = inspect_integrity(store, _PROVIDER).store
    retained = retained_snapshot_outcome(original, original.observation_keys[:1])
    if defect == "time":
        retained = retained.model_copy(update={"retrieved_at": _T2})
    elif defect == "calls":
        retained = retained.model_copy(update={"calls": ("other-acquisition",)})
    elif defect == "window":
        retained = retained.model_copy(
            update={"window": original.window.model_copy(update={"start": original.window.start - timedelta(days=1)})}
        )
    elif defect == "foreign_id":
        retained = retained.model_copy(update={"outcome_id": "unrelated-acquisition"})
    elif defect == "rewritten_id":
        retained = retained.model_copy(update={"outcome_id": original.outcome_id})
    elif defect == "missing_key":
        retained = retained_snapshot_outcome(original, original.observation_keys[1:])
    else:
        extra = (original.observation_keys[0][0], datetime(2020, 12, 30), "unknown")
        retained = retained_snapshot_outcome(original, (*original.observation_keys[:1], extra))
    candidate = replace(previous, manifest=replace(previous.manifest, outcomes=(retained,)))
    with pytest.raises(ObservationStoreRefusedError, match="reuse_observations"):
        _preserves_support(previous, candidate, {PartitionIdentifier("product=level/year=2020")})


@pytest.mark.parametrize("references", [("unknown",), ("dat",)])
def test_persisted_acquisition_prerequisites_refuse_unknown_or_self_links(tmp_path, references):
    from rivretrieve._internal.store.provenance import encode_source_call

    store = StoreRoot(tmp_path / "store")
    _accumulate_rows(store, _PROVIDER, _rows([datetime(2020, 1, 1)], [1.0]), _coverage("2020-01-01", "2020-01-02"))
    path = store / "manifest.json"
    document = json.loads(path.read_text())
    document["source_calls"] = [encode_source_call({"call_id": "dat", "prerequisite_acquisition_ids": references})]
    path.write_text(json.dumps(document))
    with pytest.raises(ObservationStoreRefusedError, match="source_call.prerequisites"):
        seal_store(store, _PROVIDER)


def test_mlit_legacy_call_requires_clear_cache_without_relabeling_history(tmp_path):
    from rivretrieve._internal.store.provenance import encode_source_call

    provider = ProviderId("jp_mlit")
    store = StoreRoot(tmp_path / "store")
    _accumulate_rows(store, provider, _rows([datetime(2020, 1, 1)], [1.0]), _coverage("2020-01-01", "2020-01-02"))
    path = store / "manifest.json"
    document = json.loads(path.read_text())
    document["source_calls"] = [encode_source_call({"call_id": "old-dat", "retrieved_at": _T1})]
    path.write_text(json.dumps(document))
    before = path.read_bytes()
    with pytest.raises(ObservationStoreRefusedError, match="clear_cache before refreshing") as raised:
        seal_store(store, provider)
    assert raised.value.refusal.kind.value == "incompatible"
    assert path.read_bytes() == before
    # Other providers do not lose compatibility merely because the optional field is absent.
    document["provider_id"] = str(_PROVIDER)
    for series in document["series"]:
        series["provider_id"] = str(_PROVIDER)
    path.write_text(json.dumps(document))
    seal_store(store, _PROVIDER)


def _synthetic_utc_span_transport(series_published_id: str):
    from tests._synthetic import (
        DEFAULT_RETRIEVED_AT,
        SyntheticObservationRow,
        json_response,
        synthetic_json_document,
        synthetic_series_payload,
    )

    class _SyntheticUtcSpans:
        def __init__(self) -> None:
            self.calls: list[object] = []
            self.value = 10.0

        def send(self, request):
            index = len(self.calls) % 2
            self.calls.append(request)
            params = dict(request.params or {})
            begin = datetime.fromisoformat(str(params["start"]).removesuffix("Z"))
            end = datetime.fromisoformat(str(params["end"]).removesuffix("Z"))
            if index == 0:
                stamp = end + timedelta(hours=3)
                tz = "+03:00"
            else:
                stamp = begin - timedelta(hours=5)
                tz = "-05:00"
            body = synthetic_json_document(
                [
                    synthetic_series_payload(
                        station_id="S1",
                        product_id="discharge_instantaneous",
                        published_id=series_published_id,
                        variant=series_published_id,
                        observations=[
                            SyntheticObservationRow(time=stamp, value=self.value + index, time_zone=tz),
                        ],
                    )
                ]
            )
            return json_response(body, request, retrieved_at=DEFAULT_RETRIEVED_AT)

    return _SyntheticUtcSpans()


def test_copied_native_cache_audit_reuse_selective_subsequent_read_and_update(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider,
) -> None:
    import rivretrieve as rr
    import rivretrieve._internal.discovery as discovery
    import rivretrieve._internal.store.integrity as integrity
    import rivretrieve._internal.store.validation as validation
    from tests._synthetic import forbidden_transport, live_hydro_spec

    spec = live_hydro_spec("zz_copied_cache")
    mounted = synthetic_provider.mount_live(spec)
    provider_name = str(mounted.provider_id)
    origin_cache = tmp_path / "origin"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(origin_cache))

    selected = rr.find(provider=provider_name, station="S1", quantity="discharge")
    continuous = next(item for item in selected.series if item.product_id == "discharge_instantaneous")
    selected = rr.pick(selected, series_id=continuous.series_id)

    transport = _synthetic_utc_span_transport(str(continuous.identity.published_id))
    synthetic_provider.bind_transport(transport)

    early = rr.fetch(
        selected,
        start="1997-01-05",
        end="1998-02-01",
        cache="reuse",
        receipts=True,
        on_issue="raise",
    )
    first = rr.fetch(
        selected,
        start="2002-01-05",
        end="2003-02-01",
        cache="reuse",
        receipts=True,
        on_issue="raise",
    )
    expected_reuse = rr.fetch(
        selected,
        start="2002-01-05",
        end="2003-02-01",
        cache="reuse",
        receipts=True,
        on_issue="raise",
    )
    assert len(transport.calls) == 4
    origin_store = origin_cache / provider_name / "store"
    original_sealed = integrity.inspect_integrity(StoreRoot(origin_store), mounted.provider_id)

    audit_cache_dir = tmp_path / "copied_for_audit"
    shutil.copytree(origin_store, audit_cache_dir / provider_name / "store")
    for name, item in original_sealed.files.items():
        assert (audit_cache_dir / provider_name / "store" / name).stat().st_ino != item.inode
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(audit_cache_dir))
    synthetic_provider.bind_transport(forbidden_transport("source HTTP must not be called"))
    audited = rr.audit_cache(provider_name)
    assert audited.generation_id == original_sealed.generation_id
    assert audited.partitions_checked == 2
    assert audited.rows_checked == 4

    reuse_cache_dir = tmp_path / "copied_for_reuse"
    relocated_store = reuse_cache_dir / provider_name / "store"
    shutil.copytree(origin_store, relocated_store)
    for name, item in original_sealed.files.items():
        assert (relocated_store / name).stat().st_ino != item.inode
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(reuse_cache_dir))
    reused = rr.fetch(
        selected,
        start="2002-01-05",
        end="2003-02-01",
        cache="reuse",
        receipts=True,
        on_issue="raise",
    )
    assert_frame_equal(reused.data, expected_reuse.data)
    assert reused.provenance.served_intervals == expected_reuse.provenance.served_intervals
    assert reused.provenance.calls_made == expected_reuse.provenance.calls_made == first.provenance.calls_made
    assert reused.provenance.retrieved_at == expected_reuse.provenance.retrieved_at == first.provenance.retrieved_at
    assert reused.outcomes == expected_reuse.outcomes
    assert reused.source_series == expected_reuse.source_series
    assert reused.inventories == expected_reuse.inventories
    assert rr.cache_status(provider_name).generation_id == original_sealed.generation_id

    real_digest, real_open = integrity._digest, validation._open_parquet

    def guard_1998(operation):
        def checked(path, *args, **kwargs):
            assert "year=1998" not in str(path), "Unselected partition was scanned after restoration"
            return operation(path, *args, **kwargs)

        return checked

    with monkeypatch.context() as patch:
        patch.setattr(integrity, "_digest", guard_1998(real_digest))
        patch.setattr(validation, "_open_parquet", guard_1998(real_open))
        second_reuse = rr.fetch(
            selected,
            start="2002-01-05",
            end="2003-02-01",
            cache="reuse",
            receipts=True,
            on_issue="raise",
        )
    assert_frame_equal(second_reuse.data, expected_reuse.data)

    inode_1998 = next((relocated_store / "product=discharge_instantaneous/year=1998").glob("*.parquet")).stat().st_ino
    transport.value = 25.0
    with monkeypatch.context() as patch:
        patch.setattr(discovery, "HttpClient", lambda *args, **kwargs: transport)
        patch.setattr(integrity, "_digest", guard_1998(real_digest))
        patch.setattr(validation, "_open_parquet", guard_1998(real_open))
        refreshed = rr.fetch(
            selected,
            start="2002-01-05",
            end="2003-02-01",
            cache="refresh",
            on_issue="raise",
        )
    assert len(transport.calls) == 6
    assert refreshed.data.height == 2
    assert (
        next((relocated_store / "product=discharge_instantaneous/year=1998").glob("*.parquet")).stat().st_ino
        == inode_1998
    )

    reused_early = rr.fetch(
        selected,
        start="1997-01-05",
        end="1998-02-01",
        cache="reuse",
        receipts=True,
        on_issue="raise",
    )
    assert_frame_equal(reused_early.data, early.data)
    assert reused_early.provenance.served_intervals[0].retrieved_at == early.provenance.retrieved_at
    assert rr.audit_cache(provider_name).partitions_checked == len(original_sealed.store.partition_files)


@pytest.mark.parametrize(
    "defect,match",
    [
        ("corrupt_unselected_partition", "digest"),
        ("missing_unselected_partition", "inventory"),
        ("extra_unselected_file", "unlisted_or_unsafe"),
        ("semantic_unselected_partition", "coverage.row"),
    ],
)
def test_copied_native_cache_verifies_unselected_partitions_before_acceptance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    defect: str,
    match: str,
    synthetic_provider,
) -> None:
    import rivretrieve as rr
    from tests._synthetic import forbidden_transport, live_hydro_spec
    from tests.store.test_integrity import _resign

    spec = live_hydro_spec("zz_copied_verify")
    mounted = synthetic_provider.mount_live(spec)
    provider_name = str(mounted.provider_id)
    origin_cache = tmp_path / "origin"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(origin_cache))

    selected = rr.find(provider=provider_name, station="S1", quantity="discharge")
    continuous = next(item for item in selected.series if item.product_id == "discharge_instantaneous")
    selected = rr.pick(selected, series_id=continuous.series_id)

    transport = _synthetic_utc_span_transport(str(continuous.identity.published_id))
    synthetic_provider.bind_transport(transport)
    rr.fetch(selected, start="1998-01-05", end="1999-02-01", cache="reuse", on_issue="raise")
    rr.fetch(selected, start="2002-01-05", end="2003-02-01", cache="reuse", on_issue="raise")

    origin_store = origin_cache / provider_name / "store"
    if defect == "semantic_unselected_partition":
        part_1999 = next((origin_store / "product=discharge_instantaneous/year=1999").glob("*.parquet"))
        pl.read_parquet(part_1999).with_columns(pl.lit("missing-fact").alias("facts_id")).write_parquet(part_1999)
        _resign(origin_store)

    copied_cache = tmp_path / "copied"
    relocated_store = copied_cache / provider_name / "store"
    shutil.copytree(origin_store, relocated_store)
    part_1999 = next((relocated_store / "product=discharge_instantaneous/year=1999").glob("*.parquet"))
    if defect == "corrupt_unselected_partition":
        data = bytearray(part_1999.read_bytes())
        data[len(data) // 2] ^= 1
        part_1999.write_bytes(data)
    elif defect == "missing_unselected_partition":
        part_1999.unlink()
    elif defect == "extra_unselected_file":
        (part_1999.parent / "extra.parquet").write_bytes(b"extra")

    before_seal = (relocated_store / "integrity.json").read_bytes()
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(copied_cache))
    synthetic_provider.bind_transport(forbidden_transport("must not fall back to source HTTP"))
    with pytest.raises(ObservationStoreRefusedError, match=match):
        rr.fetch(selected, start="2002-01-05", end="2003-02-01", cache="reuse", on_issue="raise")
    assert (relocated_store / "integrity.json").read_bytes() == before_seal


def test_reuse_preserves_response_identity_when_failed_update_supplies_mapping_identity(tmp_path: Path) -> None:
    from dataclasses import replace

    from rivretrieve._internal.store.integrity import inspect_integrity

    store = StoreRoot(tmp_path / "store")
    rows = _rows([datetime(2020, 1, 1)], [1.0])
    coverage = _coverage("2020-01-01", "2020-12-31")
    first = _rows_update(_PROVIDER, rows, coverage)
    response_series = first.series[0].model_copy(
        update={
            "identity": SourceIdentity(
                namespace="controlled fixture",
                published_id="1",
                description="Bruto",
                origin="response",
                evidence=("response",),
            )
        }
    )
    accumulate(store, _PROVIDER, replace(first, series=(response_series,)))

    mapping_series = response_series.model_copy(
        update={
            "identity": SourceIdentity(
                namespace="controlled fixture",
                published_id="1",
                description=None,
                origin="mapping",
                evidence=("mapping",),
            )
        }
    )
    failed_outcome = RetrievalOutcome(
        outcome_id="failed-refresh",
        series_id=response_series.series_id,
        station_id="a",
        product_id="level",
        window=first.outcomes[0].window,
        status=OutcomeStatus.FAILED,
        reason="source unavailable",
    )
    manifest = accumulate(store, _PROVIDER, StoreUpdate((mapping_series,), (), (failed_outcome,), ()))
    retained = next(item for item in manifest.series if item.series_id == response_series.series_id)
    assert retained.identity.origin == "response"
    assert retained.identity.description == "Bruto"
    inspect_integrity(store, _PROVIDER)


def test_accumulate_scans_accepted_keys_only_for_observation_coverage_outcomes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_scans: list[tuple[int, ...]] = []
    orig_select = pl.DataFrame.select

    def spy_select(self: pl.DataFrame, *exprs: object, **named_exprs: object) -> pl.DataFrame:
        result = orig_select(self, *exprs, **named_exprs)
        if (
            not named_exprs
            and len(exprs) == 3
            and all(isinstance(item, str) for item in exprs)
            and exprs == ("facts_id", "time", "time_zone")
        ):
            key_scans.append((self.height,))
        return result

    monkeypatch.setattr(pl.DataFrame, "select", spy_select)

    # 1. Interval-coverage update must bypass accepted_keys scan completely
    interval_store = StoreRoot(tmp_path / "interval_store")
    rows_interval = _rows([datetime(2020, 1, 1), datetime(2020, 1, 2)], [1.0, 2.0])
    interval_manifest = _accumulate_rows(
        interval_store, _PROVIDER, rows_interval, _coverage("2020-01-01", "2020-01-02")
    )
    assert key_scans == []
    assert interval_manifest.outcomes[0].coverage == "interval"
    assert interval_manifest.outcomes[0].observation_keys == ()
    assert_frame_equal(_read(interval_store), rows_interval)

    # 2. Mixed update: one interval replacement + one observation-coverage replacement + one unretained snapshot
    mixed_store = StoreRoot(tmp_path / "mixed_store")
    rows_a = _rows([datetime(2020, 1, 1), datetime(2020, 1, 2)], [1.0, 2.0])
    cov_a = _coverage("2020-01-01", "2020-01-02", station="a")
    upd_a = _rows_update(_PROVIDER, rows_a, cov_a)

    series_b_id = stable_id("controlled fixture", str(_PROVIDER), "b", str(_PRODUCT))
    facts = upd_a.series[0].facts[0]
    series_b = SourceSeries(
        series_id=series_b_id,
        provider_id=str(_PROVIDER),
        station_id="b",
        product_id="level",
        identity=SourceIdentity(namespace="controlled fixture", origin="mapping", evidence=("controlled fixture",)),
        facts=(facts,),
    )
    rows_b = rows_a.with_columns(pl.lit("b").alias("station_id"), pl.lit(series_b_id).alias("series_id")).head(1)
    cov_b = _coverage("2020-01-01", "2020-01-02", station="b")
    out_b = RetrievalOutcome(
        outcome_id="obs-outcome-b",
        series_id=series_b_id,
        station_id="b",
        product_id="level",
        window=SeriesWindow(start=cov_b.interval.start, end=cov_b.interval.end),
        status=OutcomeStatus.SUCCESS,
        facts_ids=(facts.facts_id,),
        retrieved_at=_T1,
        coverage="observations",
        observation_keys=tuple(rows_b.select("facts_id", "time", "time_zone").iter_rows()),
    )
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.source_series import InventoryCompleteness, InventorySnapshot, SeriesScope
    from rivretrieve._internal.store.integrity import inspect_integrity

    rewritten_id = stable_id("obs-outcome-unretained", "unretained-observations")
    out_unretained = RetrievalOutcome(
        outcome_id="obs-outcome-unretained",
        series_id=series_b_id,
        station_id="b",
        product_id="level",
        window=SeriesWindow(start=cov_b.interval.start, end=cov_b.interval.end),
        status=OutcomeStatus.SUCCESS,
        facts_ids=(facts.facts_id,),
        retrieved_at=_T2,
        coverage="observations",
        observation_keys=((facts.facts_id, datetime(2020, 1, 2), "unknown"),),
    )
    inv_unretained = InventorySnapshot(
        snapshot_id="inv-unretained",
        scope=SeriesScope(provider_ids=(str(_PROVIDER),), station_ids=("b",), product_ids=("level",)),
        members=(series_b_id,),
        completeness=InventoryCompleteness.COMPLETE,
        access="controlled fixture",
        origin="response",
        acquired_at=_T2,
        window=SeriesWindow(start=cov_b.interval.start, end=cov_b.interval.end),
        evidence=(f"retrieval-outcome:{rewritten_id}",),
    )
    key_scans.clear()

    manifest_mixed = accumulate(
        mixed_store,
        _PROVIDER,
        StoreUpdate(
            (upd_a.series[0], series_b),
            (inv_unretained,),
            (upd_a.outcomes[0], out_b, out_unretained),
            (
                upd_a.replacements[0],
                SuccessfulReplacement(CoverageInterval(series_b_id, cov_b.interval, _T1, out_b.outcome_id), rows_b),
            ),
        ),
    )
    # Only the 1-row observation-coverage replacement is scanned (twice: accepted_keys + snapshot check);
    # the 2-row interval-coverage replacement is never scanned.
    assert key_scans == [(1,), (1,)]
    by_id = {item.outcome_id: item for item in manifest_mixed.outcomes}
    assert out_b.outcome_id in by_id
    assert by_id[out_b.outcome_id].observation_keys == out_b.observation_keys
    supporting = {item.outcome_id: item for item in inspect_integrity(mixed_store, _PROVIDER).supporting_outcomes}
    assert rewritten_id in supporting
    assert supporting[rewritten_id].observation_keys == ()

    # Mismatched replacement against observations-coverage outcome triggers unretained-observations rewrite -> FatalContractError
    mismatch_store = StoreRoot(tmp_path / "mismatch_store")
    rows_mismatch = rows_b.slice(0, 0)
    out_mismatch = RetrievalOutcome(
        outcome_id="obs-outcome-mismatch",
        series_id=series_b_id,
        station_id="b",
        product_id="level",
        window=SeriesWindow(start=cov_b.interval.start, end=cov_b.interval.end),
        status=OutcomeStatus.SUCCESS,
        facts_ids=(facts.facts_id,),
        retrieved_at=_T1,
        coverage="observations",
        observation_keys=out_b.observation_keys,
    )
    with pytest.raises(FatalContractError, match="explicit successful concrete-series outcome"):
        accumulate(
            mismatch_store,
            _PROVIDER,
            StoreUpdate(
                (series_b,),
                (),
                (out_mismatch,),
                (
                    SuccessfulReplacement(
                        CoverageInterval(series_b_id, cov_b.interval, _T1, out_mismatch.outcome_id), rows_mismatch
                    ),
                ),
            ),
        )


def test_accumulated_validation_opens_each_partition_once_and_caches_fact_admissions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import rivretrieve._internal.store.validation as validation

    store = StoreRoot(tmp_path / "store")
    facts = PhysicalFacts(
        facts_id=stable_id("controlled fixture", "level", "cm"),
        quantity=known("stage", "controlled fixture"),
        source_unit=known("cm", "controlled fixture"),
        normalized_unit="cm",
    )
    series_items = []
    outcomes = []
    replacements = []
    for station in ("a", "b"):
        sid = stable_id("controlled fixture", str(_PROVIDER), station, str(_PRODUCT))
        series_items.append(
            SourceSeries(
                series_id=sid,
                provider_id=str(_PROVIDER),
                station_id=station,
                product_id="level",
                identity=SourceIdentity(
                    namespace="controlled fixture", origin="mapping", evidence=("controlled fixture",)
                ),
                facts=(facts,),
            )
        )
        for year in (2020, 2021):
            start = datetime(year, 1, 1)
            end = datetime(year, 12, 31, 23, 59, 59, 999999)
            oid = f"out-{station}-{year}"
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=oid,
                    series_id=sid,
                    station_id=station,
                    product_id="level",
                    window=SeriesWindow(start=start, end=end),
                    status=OutcomeStatus.SUCCESS,
                    facts_ids=(facts.facts_id,),
                    retrieved_at=_T1,
                )
            )
            rows = pl.DataFrame(
                {
                    "station_id": [station] * 5,
                    "product_id": ["level"] * 5,
                    "time": [datetime(year, 1, day) for day in range(1, 6)],
                    "value": [1.0, 2.0, 3.0, 4.0, 5.0],
                    "time_zone": ["unknown"] * 5,
                    "series_id": [sid] * 5,
                    "facts_id": [facts.facts_id] * 5,
                    "source_unit": ["cm"] * 5,
                },
                schema=RowsSchema.polars_schema,
            )
            replacements.append(
                SuccessfulReplacement(CoverageInterval(sid, RequestedInterval(start, end), _T1, oid), rows)
            )

    accumulate(store, _PROVIDER, StoreUpdate(tuple(series_items), (), tuple(outcomes), tuple(replacements)))

    opens: list[Path] = []
    orig_open = validation._open_parquet
    admissions: list[str] = []
    orig_admission = validation.admission

    def spy_open(path: Path):
        opens.append(path)
        return orig_open(path)

    def spy_admission(fact: PhysicalFacts):
        admissions.append(fact.facts_id)
        return orig_admission(fact)

    monkeypatch.setattr(validation, "_open_parquet", spy_open)
    monkeypatch.setattr(validation, "admission", spy_admission)

    validated = validate_store(store, _PROVIDER)
    assert len(validated.partition_files) == 2
    assert len(opens) == 2
    assert len(admissions) == 1


def test_accumulated_validation_multi_interval_utc_and_precedence_controls(tmp_path: Path) -> None:
    from rivretrieve._internal.time_axis import TimeAxis

    facts = PhysicalFacts(
        facts_id=stable_id("controlled fixture", "level", "cm"),
        quantity=known("stage", "controlled fixture"),
        source_unit=known("cm", "controlled fixture"),
        normalized_unit="cm",
    )
    facts_utc = PhysicalFacts(
        facts_id=stable_id("controlled fixture", "level", "cm", "utc"),
        quantity=known("stage", "controlled fixture"),
        source_unit=known("cm", "controlled fixture"),
        normalized_unit="cm",
        time_zone=known("+02:00", "controlled fixture"),
    )
    sid = stable_id("controlled fixture", str(_PROVIDER), "a", str(_PRODUCT))
    definition = SourceSeries(
        series_id=sid,
        provider_id=str(_PROVIDER),
        station_id="a",
        product_id="level",
        identity=SourceIdentity(namespace="controlled fixture", origin="mapping", evidence=("controlled fixture",)),
        facts=(facts, facts_utc),
    )

    # 1. Disjoint native intervals + UTC fixed-offset interval + observed_keys together
    store = StoreRoot(tmp_path / "multi_axis")
    cov1 = CoverageInterval(
        sid, RequestedInterval(datetime(2020, 1, 1), datetime(2020, 1, 5, 23, 59, 59)), _T1, "o1", (facts.facts_id,)
    )
    cov2 = CoverageInterval(
        sid, RequestedInterval(datetime(2020, 1, 10), datetime(2020, 1, 12, 23, 59, 59)), _T1, "o2", (facts.facts_id,)
    )
    cov_utc = CoverageInterval(
        sid,
        RequestedInterval(datetime(2020, 2, 1, 0, 0), datetime(2020, 2, 1, 2, 0), axis=TimeAxis.UTC),
        _T1,
        "o3",
        (facts_utc.facts_id,),
    )
    cov_obs = CoverageInterval(
        sid, RequestedInterval(datetime(2020, 3, 1), datetime(2020, 3, 5)), _T1, "o4", (facts.facts_id,)
    )
    out1 = RetrievalOutcome(
        outcome_id="o1",
        series_id=sid,
        station_id="a",
        product_id="level",
        window=SeriesWindow(start=cov1.interval.start, end=cov1.interval.end),
        status=OutcomeStatus.SUCCESS,
        facts_ids=(facts.facts_id,),
        retrieved_at=_T1,
    )
    out2 = RetrievalOutcome(
        outcome_id="o2",
        series_id=sid,
        station_id="a",
        product_id="level",
        window=SeriesWindow(start=cov2.interval.start, end=cov2.interval.end),
        status=OutcomeStatus.SUCCESS,
        facts_ids=(facts.facts_id,),
        retrieved_at=_T1,
    )
    out_utc = RetrievalOutcome(
        outcome_id="o3",
        series_id=sid,
        station_id="a",
        product_id="level",
        window=SeriesWindow(start=cov_utc.interval.start, end=cov_utc.interval.end, axis=TimeAxis.UTC),
        status=OutcomeStatus.SUCCESS,
        facts_ids=(facts_utc.facts_id,),
        retrieved_at=_T1,
    )
    obs_key = (facts.facts_id, datetime(2020, 3, 2, 12, 0), "America/Toronto")
    out_obs = RetrievalOutcome(
        outcome_id="o4",
        series_id=sid,
        station_id="a",
        product_id="level",
        window=SeriesWindow(start=cov_obs.interval.start, end=cov_obs.interval.end),
        status=OutcomeStatus.SUCCESS,
        facts_ids=(facts.facts_id,),
        retrieved_at=_T1,
        coverage="observations",
        observation_keys=(obs_key,),
    )
    valid_rows = pl.DataFrame(
        {
            "station_id": ["a"] * 4,
            "product_id": ["level"] * 4,
            "time": [
                datetime(2020, 1, 2),
                datetime(2020, 1, 11),
                datetime(2020, 2, 1, 3, 0),  # +02:00 -> 01:00 UTC (inside 00:00..02:00 UTC)
                datetime(2020, 3, 2, 12, 0),
            ],
            "value": [1.0, 2.0, 3.0, 4.0],
            "time_zone": ["unknown", "unknown", "+02:00", "America/Toronto"],
            "series_id": [sid] * 4,
            "facts_id": [facts.facts_id, facts.facts_id, facts_utc.facts_id, facts.facts_id],
            "source_unit": ["cm"] * 4,
        },
        schema=RowsSchema.polars_schema,
    )
    accumulate(
        store,
        _PROVIDER,
        StoreUpdate(
            (definition,),
            (),
            (out1, out2, out_utc, out_obs),
            (
                SuccessfulReplacement(cov1, valid_rows.slice(0, 1)),
                SuccessfulReplacement(cov2, valid_rows.slice(1, 1)),
                SuccessfulReplacement(cov_utc, valid_rows.slice(2, 1)),
                SuccessfulReplacement(cov_obs, valid_rows.slice(3, 1)),
            ),
        ),
    )
    validate_store(store, _PROVIDER)

    part = next(store.rglob("*.parquet"))
    orig_df = pl.read_parquet(part)

    # Gap between disjoint native intervals must be rejected as coverage.row
    gap_df = orig_df.with_columns(
        pl.when(pl.col("time") == datetime(2020, 1, 2))
        .then(pl.lit(datetime(2020, 1, 7)))
        .otherwise(pl.col("time"))
        .alias("time")
    )
    gap_df.write_parquet(part)
    with pytest.raises(ObservationStoreRefusedError, match="coverage.row"):
        validate_store(store, _PROVIDER)

    # Outside UTC interval (+02:00 at 04:01 -> 02:01 UTC) must be rejected as coverage.row
    utc_out_df = orig_df.with_columns(
        pl.when(pl.col("time") == datetime(2020, 2, 1, 3, 0))
        .then(pl.lit(datetime(2020, 2, 1, 4, 1)))
        .otherwise(pl.col("time"))
        .alias("time")
    )
    utc_out_df.write_parquet(part)
    with pytest.raises(ObservationStoreRefusedError, match="coverage.row"):
        validate_store(store, _PROVIDER)

    # Non-fixed zone on UTC-only interval (covered neither by native nor observed_keys) -> coverage.row
    named_tz_df = orig_df.with_columns(
        pl.when(pl.col("time") == datetime(2020, 2, 1, 3, 0))
        .then(pl.lit("America/Toronto"))
        .otherwise(pl.col("time_zone"))
        .alias("time_zone")
    )
    named_tz_df.write_parquet(part)
    with pytest.raises(ObservationStoreRefusedError, match="coverage.row"):
        validate_store(store, _PROVIDER)

    # Unknown facts_id fails coverage.row BEFORE partition.facts
    unknown_fact_df = orig_df.with_columns(pl.lit("unknown-facts").alias("facts_id"))
    unknown_fact_df.write_parquet(part)
    with pytest.raises(ObservationStoreRefusedError, match="coverage.row"):
        validate_store(store, _PROVIDER)

    # Wrong source_unit (coverage matches, series matches, facts unit contradicts) -> partition.facts
    bad_unit_df = orig_df.with_columns(pl.lit("mm").alias("source_unit"))
    bad_unit_df.write_parquet(part)
    with pytest.raises(ObservationStoreRefusedError, match="partition.facts"):
        validate_store(store, _PROVIDER)

    # Contradictory station_id (coverage matches, series_id belongs to station 'a' not 'z') -> partition.series
    bad_station_df = orig_df.with_columns(pl.lit("z").alias("station_id"))
    bad_station_df.write_parquet(part)
    with pytest.raises(ObservationStoreRefusedError, match="partition.series"):
        validate_store(store, _PROVIDER)


def test_accumulated_validation_multi_batch_global_row_index(tmp_path: Path) -> None:
    store = StoreRoot(tmp_path / "large")
    n = 65_540
    times = [datetime(2020, 1, 1) + timedelta(minutes=i) for i in range(n)]
    rows = _rows(times, [1.0] * n)
    _accumulate_rows(store, _PROVIDER, rows, _coverage("2020-01-01", "2020-12-31T23:59:59.999999"))

    part = next(store.rglob("*.parquet"))
    df = pl.read_parquet(part)
    # Defect in second batch (row 65537): wrong year
    bad_year = (
        df.with_row_index("_i")
        .with_columns(
            pl.when(pl.col("_i") == 65_537).then(pl.lit(datetime(2019, 1, 1))).otherwise(pl.col("time")).alias("time")
        )
        .drop("_i")
    )
    bad_year.write_parquet(part)
    with pytest.raises(ObservationStoreRefusedError, match="partition.year:product=level/year=2020:row=65537"):
        validate_store(store, _PROVIDER)

    # Defect in second batch (row 65538): illegal value_state combination
    bad_vs = (
        df.with_row_index("_i")
        .with_columns(
            pl.when(pl.col("_i") == 65_538)
            .then(pl.lit(None, dtype=pl.Float64))
            .otherwise(pl.col("value"))
            .alias("value")
        )
        .drop("_i")
    )
    bad_vs.write_parquet(part)
    with pytest.raises(ObservationStoreRefusedError, match="value_state.combination:product=level/year=2020:row=65538"):
        validate_store(store, _PROVIDER)


def test_accumulated_validation_coalesces_nested_and_overlapping_intervals(tmp_path: Path) -> None:
    from rivretrieve._internal.store.validation import PartitionIdentifier, _prepare_coverage_check
    from rivretrieve._internal.time_axis import TimeAxis

    intervals = {
        ("s1", "f_nat", TimeAxis.NATIVE): [
            (datetime(2020, 3, 1), datetime(2020, 4, 1)),
            (datetime(2020, 1, 1), datetime(2020, 12, 31, 23, 59, 59)),
        ],
        ("s1", "f_utc", TimeAxis.UTC): [
            (datetime(2020, 3, 1), datetime(2020, 5, 1)),
            (datetime(2020, 2, 1), datetime(2020, 8, 1, 23, 59, 59)),
        ],
    }
    check = _prepare_coverage_check(intervals, set())
    valid_df = pl.DataFrame(
        {
            "series_id": ["s1", "s1", "s1"],
            "facts_id": ["f_nat", "f_utc", "f_nat"],
            "time": [datetime(2020, 6, 1), datetime(2020, 6, 15), datetime(2020, 3, 15)],
            "time_zone": ["unknown", "+00:00", "unknown"],
        }
    )
    store = StoreRoot(tmp_path / "nested_cov")
    check.check_batch(valid_df, PartitionIdentifier("product=level/year=2020"), store, _PROVIDER)

    out_of_range_df = pl.DataFrame(
        {
            "series_id": ["s1"],
            "facts_id": ["f_utc"],
            "time": [datetime(2020, 9, 1)],
            "time_zone": ["+00:00"],
        }
    )
    with pytest.raises(ObservationStoreRefusedError, match="coverage.row"):
        check.check_batch(out_of_range_df, PartitionIdentifier("product=level/year=2020"), store, _PROVIDER)
