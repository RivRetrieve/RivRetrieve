"""live cache : ScriptedSourceCalls × CacheMode × RequestedWindow → ObservationResult × StoreEffects."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import rivretrieve as rr
from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import Payload, ProviderConfig
from rivretrieve._internal.issues import FatalContractError, Issue, IssuePolicyError
from rivretrieve._internal.observations import ReceiptAuthorship
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.source_series import OutcomeStatus, ParsedSeries
from rivretrieve._internal.store import ObservationStoreRefusedError, StoreReader, StoreRoot
from rivretrieve._internal.store.accumulation import StoreUpdate, accumulate
from rivretrieve._internal.store.lifecycle import StoreLifecycleError
from tests._synthetic import (
    ScriptedTransport,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    forbidden_transport,
    http_failure,
    live_hydro_spec,
    refused_transport,
    synthetic_json_document,
    synthetic_series_payload,
)

_PROVIDER = "zz_live_cache"
_NAMESPACE = f"{_PROVIDER}.time_series_id"
_PRODUCT = ProductId("discharge_instantaneous")
_START = datetime(2010, 6, 1, 5)
_END = datetime(2010, 6, 2, 4, 59, 59)
_MIDPOINT = datetime(2010, 6, 1, 17)


def _daily_observations(start: datetime, days: int) -> list[SyntheticObservationRow]:
    return [
        SyntheticObservationRow(start + timedelta(days=offset), 100.0 + offset * 5.0, "unknown")
        for offset in range(days)
    ]


def _instant_observations(
    start: datetime = datetime(2010, 5, 30, 5, 0),
    hours: int = 192,
) -> list[SyntheticObservationRow]:
    return [
        SyntheticObservationRow(start + timedelta(hours=offset), 200.0 + offset * 1.5, "+00:00")
        for offset in range(hours)
    ]


def _instant_document(
    rows: list[SyntheticObservationRow] | None = None,
) -> dict[str, object]:
    return synthetic_json_document(
        [
            synthetic_series_payload(
                station_id="S1",
                product_id="discharge_instantaneous",
                published_id="ts-s1-inst",
                variant="ts-s1-inst",
                namespace=_NAMESPACE,
                time_zone="+00:00",
                observations=_instant_observations() if rows is None else rows,
            )
        ]
    )


def _daily_document(station_id: str, published_id: str) -> dict[str, object]:
    return synthetic_json_document(
        [
            synthetic_series_payload(
                station_id=station_id,
                product_id="discharge_daily_mean",
                published_id=published_id,
                variant=published_id,
                namespace=_NAMESPACE,
                observations=_daily_observations(datetime(2024, 1, 1), 7),
            )
        ]
    )


def _bytes(store: Path) -> dict[str, bytes]:
    return {path.relative_to(store).as_posix(): path.read_bytes() for path in store.rglob("*") if path.is_file()}


def _limit_parse_hook(limit: int):
    def _hook(parsed: ParsedSeries, _payload: Payload, _config: ProviderConfig) -> ParsedSeries:
        return replace(
            parsed,
            rows=parsed.rows.filter(pl.col("time").is_between(_START, _END)).head(limit),
            outcomes=tuple(
                item.model_copy(update={"outcome_id": item.outcome_id + f"/test-limit-{limit}"})
                for item in parsed.outcomes
            ),
        )

    return _hook


def test_public_daily_repeat_is_local_bypass_untouched_and_daily_axis(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    transport = ScriptedTransport(lambda _req: _daily_document("S1", "ts-s1-daily"))
    synthetic_provider.mount_live(live_hydro_spec(_PROVIDER, source_unit="ft3/s"), transport=transport)
    selection = rr.pick(
        rr.find(provider=_PROVIDER, quantity="discharge", frequency="P1D", statistic="mean"), station="S1"
    )
    first = rr.fetch(selection, start="2024-01-01", end="2024-01-07", cache="reuse", receipts=True)
    assert len(transport.calls) == 1
    second = rr.fetch(selection, start="2024-01-01T12:00", end="2024-01-07T13:00", cache="reuse", receipts=True)
    assert len(transport.calls) == 1
    assert_frame_equal(first.data, second.data)
    assert second.provenance.calls_made == first.provenance.calls_made
    assert len(second.provenance.served_intervals) == 1
    assert second.receipts.entries[0].authorship is ReceiptAuthorship.STORE_EXCERPT
    assert first.receipts.entries[0].authorship is ReceiptAuthorship.PUBLISHER_PAYLOAD
    status = rr.cache_status(_PROVIDER)
    assert status.bytes_on_disk > 0
    assert status.coverage[0].interval == RequestedInterval(
        datetime(2024, 1, 1), datetime(2024, 1, 7, 23, 59, 59, 999999)
    )
    disk = pl.read_parquet(next(status.store.rglob("*.parquet")))
    assert disk["value"][0] != first.data["value"][0]
    assert disk.schema["time"] == pl.Datetime("us")
    before = _bytes(status.store)
    bypass = rr.fetch(selection, start="2024-01-01", end="2024-01-07", receipts=True)
    assert len(transport.calls) == 2
    assert_frame_equal(first.data, bypass.data)
    assert _bytes(status.store) == before
    assert bypass.provenance.served_intervals == ()
    assert all(entry.authorship is ReceiptAuthorship.PUBLISHER_PAYLOAD for entry in bypass.receipts.entries)
    removed = rr.clear_cache(_PROVIDER)
    assert removed.bytes_freed == status.bytes_on_disk
    assert not rr.cache_status(_PROVIDER).exists


def test_padded_acquisition_reuses_rows_outside_the_initial_result_window(
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    transport = ScriptedTransport(lambda _req: _instant_document())
    mounted = synthetic_provider.mount_live(live_hydro_spec(_PROVIDER), transport=transport)
    store = tmp_path / "store"
    first = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_MIDPOINT - timedelta(microseconds=1),
        store=store,
    )
    acquired = mounted.drive(products=(_PRODUCT,), start=_START, end=_END, store=store)
    assert len(transport.calls) == 1
    expected = mounted.drive(products=(_PRODUCT,), start=_START, end=_END, cache="bypass", store=store)
    assert_frame_equal(acquired.canonical_rows.sort("time"), expected.canonical_rows.sort("time"))
    assert acquired.canonical_rows.height > first.canonical_rows.height
    assert acquired.provenance.served_intervals
    assert all(entry.authorship is ReceiptAuthorship.STORE_EXCERPT for entry in acquired.receipts.entries)
    repeated = mounted.drive(products=(_PRODUCT,), start=_START, end=_END, store=store)
    assert len(transport.calls) == 2
    assert_frame_equal(repeated.canonical_rows.sort("time"), expected.canonical_rows.sort("time"))
    extended_end = _END + timedelta(days=3)
    extended = mounted.drive(products=(_PRODUCT,), start=_START, end=extended_end, store=store)
    assert len(transport.calls) == 3
    assert extended.provenance.served_intervals == ()
    assert all(entry.authorship is ReceiptAuthorship.PUBLISHER_PAYLOAD for entry in extended.receipts.entries)
    expected_extended = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=extended_end,
        cache="bypass",
        store=store,
    )
    assert_frame_equal(extended.canonical_rows.sort("time"), expected_extended.canonical_rows.sort("time"))


def test_failed_reacquisition_retains_held_success_with_original_vintage(
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_live(
        live_hydro_spec(_PROVIDER),
        transport=ScriptedTransport(lambda _req: _instant_document()),
    )
    store = tmp_path / "store"
    held = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_MIDPOINT - timedelta(microseconds=1),
        store=store,
    )
    before = {key: value for key, value in _bytes(store).items() if key.endswith(".parquet")}
    expected = mounted.drive(products=(_PRODUCT,), start=_START, end=_END, cache="bypass", store=store)
    partial = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_END,
        transport=refused_transport(),
        cache="refresh",
        store=store,
    )
    assert_frame_equal(partial.canonical_rows, expected.canonical_rows)
    assert partial.provenance.served_intervals
    assert partial.provenance.served_intervals[0].retrieved_at == held.provenance.retrieved_at
    assert len(partial.issues) == 1
    assert partial.issues[0].severity == "error"
    assert {key: value for key, value in _bytes(store).items() if key.endswith(".parquet")} == before
    assert any(
        item.status is OutcomeStatus.FAILED
        for item in StoreReader().status(StoreRoot(store), mounted.provider_id).manifest.outcomes
    )


@pytest.mark.parametrize("remaining", [8, 0])
def test_refresh_replaces_with_fewer_parse_rows_and_empty_answers_are_covered(
    tmp_path: Path,
    remaining: int,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_live(
        live_hydro_spec(_PROVIDER),
        transport=ScriptedTransport(lambda _req: _instant_document()),
    )
    store = tmp_path / "store"
    first = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_END,
        store=store,
        parse_hook=_limit_parse_hook(10),
    )
    assert first.canonical_rows.height == 10
    refreshed = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_END,
        cache="refresh",
        store=store,
        parse_hook=_limit_parse_hook(remaining),
    )
    assert refreshed.canonical_rows.height == remaining
    held = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_END,
        transport=refused_transport(),
        store=store,
    )
    assert_frame_equal(held.canonical_rows, refreshed.canonical_rows)
    assert held.issues == ()
    assert StoreReader().status(StoreRoot(store), mounted.provider_id).coverage


def test_served_intervals_retain_separate_retrieval_instants(
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    base_transport = ScriptedTransport(lambda _req: _instant_document())
    later_transport = base_transport.with_time_shift(timedelta(days=1))
    mounted = synthetic_provider.mount_live(live_hydro_spec(_PROVIDER), transport=base_transport)
    store = StoreRoot(tmp_path / "store")
    mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_MIDPOINT - timedelta(microseconds=1),
        store=store,
    )
    mounted.drive(
        products=(_PRODUCT,),
        start=_MIDPOINT,
        end=_END,
        transport=later_transport,
        cache="refresh",
        store=store,
    )
    status = StoreReader().status(store, mounted.provider_id)
    result = mounted.drive(
        products=(_PRODUCT,),
        start=_START - timedelta(days=2),
        end=_END,
        transport=refused_transport(),
        store=store,
    )
    assert tuple(item.retrieved_at for item in result.provenance.served_intervals) == tuple(
        item.retrieved_at for item in status.coverage
    )
    assert len(result.provenance.served_intervals) == 2
    assert "freshness" not in result.provenance.model_dump_json()


def test_unknown_revision_refuses_before_transport(
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_live(
        live_hydro_spec(_PROVIDER),
        transport=ScriptedTransport(lambda _req: _instant_document()),
    )
    store = tmp_path / "store"
    mounted.drive(products=(_PRODUCT,), start=_START, end=_END, store=store)
    path = store / "manifest.json"
    document = json.loads(path.read_text())
    document["format_version"] = 99
    path.write_text(json.dumps(document))
    probe = ScriptedTransport(lambda _req: _instant_document())
    with pytest.raises(ObservationStoreRefusedError, match="unsupported format revision 99"):
        mounted.drive(products=(_PRODUCT,), start=_START, end=_END, transport=probe, store=store)
    assert probe.calls == []


def test_interrupted_publication_refuses_before_source_call(
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_live(live_hydro_spec(_PROVIDER))
    store = tmp_path / "store"
    accumulate(StoreRoot(store), mounted.provider_id, StoreUpdate((), (), (), ()))
    residue = tmp_path / ".store.backup-interrupted"
    store.rename(residue)
    before = _bytes(residue)

    with pytest.raises(StoreLifecycleError, match="interrupted or active work"):
        mounted.drive(
            products=(_PRODUCT,),
            start=_START,
            end=_END,
            transport=forbidden_transport("interrupted publication reached source transport"),
            store=store,
        )
    assert not store.exists()
    assert _bytes(residue) == before


def test_failed_refresh_does_not_replace_held_concrete_values(
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_live(
        live_hydro_spec(_PROVIDER),
        transport=ScriptedTransport(lambda _req: _instant_document()),
    )
    store = tmp_path / "store"
    held = mounted.drive(products=(_PRODUCT,), start=_START, end=_END, store=store)
    before = {key: value for key, value in _bytes(store).items() if key.endswith(".parquet")}
    result = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_END,
        transport=refused_transport(),
        cache="refresh",
        store=store,
    )
    assert_frame_equal(result.canonical_rows, held.canonical_rows)
    assert result.provenance.served_intervals[0].retrieved_at == held.provenance.retrieved_at
    assert len(result.issues) == 1
    assert {key: value for key, value in _bytes(store).items() if key.endswith(".parquet")} == before
    reused = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_END,
        transport=refused_transport(),
        store=store,
    )
    assert_frame_equal(reused.canonical_rows, held.canonical_rows)
    assert any(item.status is OutcomeStatus.FAILED for item in reused.outcomes)


@pytest.mark.parametrize("defect", ["zone", "product"])
def test_invalid_parse_rows_even_in_padding_do_not_modify_store(
    tmp_path: Path,
    defect: str,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_live(
        live_hydro_spec(_PROVIDER),
        transport=ScriptedTransport(lambda _req: _instant_document()),
    )

    def _corrupt_padding(parsed: ParsedSeries, _payload: Payload, _config: ProviderConfig) -> ParsedSeries:
        field, value = ("time_zone", "not a zone") if defect == "zone" else ("product_id", "undeclared")
        return replace(
            parsed,
            rows=parsed.rows.with_columns(
                pl.when(pl.col("time") < _START).then(pl.lit(value)).otherwise(pl.col(field)).alias(field)
            ),
        )

    store = tmp_path / "store"
    with pytest.raises((ValueError, FatalContractError)):
        mounted.drive(
            products=(_PRODUCT,),
            start=_START,
            end=_END,
            store=store,
            parse_hook=_corrupt_padding,
        )
    assert not store.exists()


def test_successful_series_is_written_before_public_issue_policy_raises(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    transport = ScriptedTransport(lambda _req: _daily_document("S1", "ts-s1-daily")).when_param(
        "station_id", "S2", lambda req: http_failure(req, status_code=503)
    )
    synthetic_provider.mount_live(live_hydro_spec(_PROVIDER), transport=transport)
    selection = rr.pick(
        rr.find(provider=_PROVIDER, quantity="discharge", frequency="P1D", statistic="mean"),
        station=["S1", "S2"],
    )
    with pytest.raises(IssuePolicyError):
        rr.fetch(selection, start="2024-01-01", end="2024-01-07", cache="reuse", on_issue="raise")
    status = rr.cache_status(_PROVIDER)
    definitions = {item.series_id: item for item in status.manifest.series}
    assert tuple(definitions[item.series_id].station_id for item in status.coverage) == ("S1",)


@pytest.mark.parametrize("declared_failure", [False, True])
def test_error_issue_preserves_success_but_declared_failure_refuses_rows(
    tmp_path: Path,
    declared_failure: bool,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    """Engine WithIssues contract for error issues with and without declared failure outcomes."""
    transport = ScriptedTransport(lambda _req: _instant_document())
    mounted = synthetic_provider.mount_live(live_hydro_spec(_PROVIDER), transport=transport)

    def _issue_hook(parsed: ParsedSeries, _payload: Payload, _config: ProviderConfig) -> ParsedSeries:
        return replace(
            parsed,
            outcomes=tuple(
                item.model_copy(update={"status": OutcomeStatus.FAILED, "reason": "Authored source failure"})
                for item in parsed.outcomes
            )
            if declared_failure
            else parsed.outcomes,
            issues=(
                *parsed.issues,
                Issue(
                    severity="error",
                    code="contract_test.parse_error",
                    message="Authored stage issue for the engine WithIssues contract test",
                    provider_id=mounted.provider_id,
                ),
            ),
        )

    store = tmp_path / "store"
    result = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_END,
        store=store,
        parse_hook=_issue_hook,
    )
    assert result.canonical_rows.is_empty() is declared_failure
    assert len(transport.calls) == 1
    assert any(issue.code == "contract_test.parse_error" for issue in result.issues)
    manifest = StoreReader().status(StoreRoot(store), mounted.provider_id).manifest
    assert bool(manifest.coverage) is not declared_failure
    if declared_failure:
        assert not list(store.rglob("*.parquet"))
        assert any(item.status is OutcomeStatus.FAILED for item in manifest.outcomes)
    else:
        assert any(item.status is OutcomeStatus.SUCCESS for item in manifest.outcomes)


def test_unsupported_refetch_retains_covered_native_success_with_its_vintage(
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_live(
        live_hydro_spec(_PROVIDER),
        transport=ScriptedTransport(lambda _req: _instant_document()),
    )
    store = tmp_path / "store"
    held = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_MIDPOINT - timedelta(microseconds=1),
        store=store,
    )
    malformed_rows = list(_instant_observations())
    malformed_rows[0] = replace(malformed_rows[0], value="not-a-number")
    malformed_transport = ScriptedTransport(lambda _req: _instant_document(malformed_rows))

    expected = mounted.drive(products=(_PRODUCT,), start=_START, end=_END, cache="bypass", store=store)
    result = mounted.drive(
        products=(_PRODUCT,),
        start=_START,
        end=_END,
        transport=malformed_transport,
        cache="refresh",
        store=store,
    )
    assert_frame_equal(result.canonical_rows, expected.canonical_rows)
    assert any(item.status is OutcomeStatus.UNSUPPORTED for item in result.outcomes)
    assert result.provenance.served_intervals
    assert result.provenance.served_intervals[0].retrieved_at == held.provenance.retrieved_at
