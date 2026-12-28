"""Synthetic publisher rows with authored stage controls for shared driver contracts."""

from dataclasses import replace
from datetime import datetime, timedelta

import polars as pl
import polars.testing as pt
import pytest

from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, WindowEndpoint, WithIssues
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.observations import ObservationProvenance
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.source_series import (
    EvidenceFact,
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    PhysicalPredicate,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    known,
)
from rivretrieve._internal.store import StoreReader, StoreRoot
from rivretrieve._internal.store.accumulation import StoreUpdate, accumulate
from tests._synthetic import (
    ScriptedTransport,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    live_hydro_spec,
    synthetic_json_document,
    synthetic_series_payload,
)


def _daily_observations(start: datetime, count: int) -> list[SyntheticObservationRow]:
    return [
        SyntheticObservationRow(
            time=start + timedelta(days=offset),
            value=100.0 + offset * 10.0,
            time_zone="unknown",
        )
        for offset in range(count)
    ]


def _daily_transport(start: datetime = datetime(2024, 1, 1), count: int = 7) -> ScriptedTransport:
    rows = _daily_observations(start, count)
    return ScriptedTransport(
        lambda _req: synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id="ts-s1-daily",
                    variant="ts-s1-daily",
                    observations=rows,
                )
            ]
        )
    )


class _DuplicatingPlanner:
    def __init__(self, inner) -> None:
        self._inner = inner

    def plan_lookups(self, needs, config):
        return self._inner.plan_lookups(needs, config)

    def plan_observations(self, needs, lookups, config):
        plan = self._inner.plan_observations(needs, lookups, config)
        second = tuple(
            replace(
                item,
                request=replace(item.request, params={**dict(item.request.params or {}), "page": "2"}),
            )
            for item in plan.requests
        )
        return replace(plan, requests=plan.requests + second)


def test_multiple_real_payloads_preserve_all_native_rows_on_reuse(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    transport = _daily_transport()
    mounted = synthetic_provider.mount_live(live_hydro_spec(), transport=transport)
    duplicated_stages = replace(mounted.stages, request_planner=_DuplicatingPlanner(mounted.stages.request_planner))

    def run():
        return mounted.drive(
            start=datetime(2024, 1, 1),
            end=datetime(2024, 1, 7),
            cache="reuse",
            stages=duplicated_stages,
        )

    fresh = run()
    assert fresh.canonical_rows.height == 14
    assert fresh.canonical_rows.unique().height == 7
    assert fresh.canonical_rows.group_by(fresh.canonical_rows.columns).len()["len"].to_list() == [2] * 7
    calls = len(transport.calls)
    assert calls == 2
    reused = run()
    pt.assert_frame_equal(reused.canonical_rows, fresh.canonical_rows)
    assert len(transport.calls) == calls


def test_partial_success_only_covers_its_reported_interval(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    def _partial_window(parsed, payload, config):
        del payload, config
        window = SeriesWindow(start=datetime(2024, 1, 1), end=datetime(2024, 1, 1, 12))
        return replace(parsed, outcomes=tuple(item.model_copy(update={"window": window}) for item in parsed.outcomes))

    mounted = synthetic_provider.mount_live(
        live_hydro_spec(),
        transport=_daily_transport(),
        parse_hook=_partial_window,
    )
    result = mounted.drive(
        start=datetime(2024, 1, 1),
        end=datetime(2024, 1, 7),
        cache="reuse",
    )
    assert result.canonical_rows.height == 7
    assert StoreReader().status(mounted.store_root, mounted.provider_id).coverage[0].interval.end == datetime(
        2024, 1, 1, 12
    )


def test_driver_refuses_converted_rows_outside_fact_defined_window(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    import rivretrieve._internal.driver.orchestration as driver_orchestration

    original = driver_orchestration.convert

    def leaking(*args, **kwargs):
        result = original(*args, **kwargs)
        return WithIssues(result.value.with_columns(pl.lit(datetime(2024, 1, 8)).alias("time")), result.issues)

    monkeypatch.setattr(driver_orchestration, "convert", leaking)
    mounted = synthetic_provider.mount_live(live_hydro_spec(), transport=_daily_transport())
    with pytest.raises(FatalContractError, match="outside.*requested|outside.*Requested"):
        mounted.drive(
            start=datetime(2024, 1, 1),
            end=datetime(2024, 1, 7),
            cache="bypass",
        )


def test_reuse_filters_rows_by_their_actual_fact_segment(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    def _revise_statistic(parsed, payload, config):
        del payload, config
        revised = tuple(
            item.model_copy(
                update={
                    "facts": tuple(
                        fact.model_copy(
                            update={
                                "facts_id": fact.facts_id + "/minimum",
                                "statistic": known("minimum", "authored source-fact revision"),
                            }
                        )
                        for fact in item.facts
                    )
                }
            )
            for item in parsed.series
        )
        return replace(
            parsed,
            series=revised,
            rows=parsed.rows.with_columns((pl.col("facts_id") + "/minimum").alias("facts_id")),
            inventories=tuple(
                snapshot.model_copy(
                    update={
                        "member_facts": tuple(
                            (member, tuple(key + "/minimum" for key in facts))
                            for member, facts in snapshot.member_facts
                        )
                    }
                )
                for snapshot in parsed.inventories
            ),
            outcomes=tuple(
                item.model_copy(
                    update={
                        "outcome_id": item.outcome_id + "/minimum",
                        "facts_ids": tuple(key + "/minimum" for key in item.facts_ids),
                    }
                )
                for item in parsed.outcomes
            ),
        )

    transport = _daily_transport()
    mounted = synthetic_provider.mount_live(live_hydro_spec(), transport=transport)
    request = ObservationRequest(
        mounted.provider_id,
        ("S1",),
        (ProductId("discharge_daily_mean"),),
        RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2024, 1, 7)),
        ),
    )

    mounted.drive(start=datetime(2024, 1, 1), end=datetime(2024, 1, 7), cache="reuse")
    mounted.drive(
        start=datetime(2024, 1, 1),
        end=datetime(2024, 1, 7),
        cache="refresh",
        parse_hook=_revise_statistic,
    )
    precise = replace(
        request,
        scope=SeriesScope(
            provider_ids=(str(mounted.provider_id),),
            station_ids=("S1",),
            product_ids=("discharge_daily_mean",),
            predicates=(PhysicalPredicate(field="statistic", value="mean"),),
        ),
    )
    calls = len(transport.calls)
    result = drive(
        precise,
        mounted.stages,  # type: ignore[arg-type]
        provenance=ObservationProvenance(source=mounted.spec.name, provider_id=mounted.provider_id),
        transport=transport,
        cache="reuse",
        store=mounted.store_root,
    )
    assert len(transport.calls) == calls
    assert result.canonical_rows.is_empty()
    assert any(item.status.value == "no_match" for item in result.outcomes)
    assert not result.provenance.served_intervals


def test_explicit_failed_unknown_facts_do_not_satisfy_cache_reuse(tmp_path):
    from rivretrieve._internal.driver.reuse import _reusable_snapshot
    from tests.test_source_series_store import _definition

    definition = _definition("unsupported")
    fact = definition.facts[0].model_copy(update={"source_unit": EvidenceFact(), "normalized_unit": None})
    definition = definition.model_copy(update={"facts": (fact,)})
    scope = SeriesScope(
        provider_ids=("fixture_live",),
        station_ids=("a",),
        product_ids=("level",),
        restriction=RestrictionKind.EXPLICIT,
        series_ids=(definition.series_id,),
    )
    window = SeriesWindow(start=datetime(2024, 1, 1), end=datetime(2024, 1, 2))
    snapshot = InventorySnapshot(
        snapshot_id="unsupported",
        scope=scope,
        members=(definition.series_id,),
        completeness=InventoryCompleteness.INCOMPLETE,
        access="authored source answer",
        origin="response",
        window=window,
        evidence=("source unit remains unknown",),
        reason="Inventory is incomplete",
    )
    manifest = accumulate(
        StoreRoot(tmp_path / "store"), ProviderId("fixture_live"), StoreUpdate((definition,), (snapshot,), (), ())
    )
    assert _reusable_snapshot(manifest, scope, window) is None


@pytest.mark.parametrize(
    "defect",
    [
        "duplicate_id",
        "overlapping_success",
        "overlapping_empty",
        "touching_windows",
        "overlapping_failed",
        "overlapping_unsupported",
        "failed_before_success",
        "duplicate_unsuccessful_id",
    ],
)
def test_driver_refuses_ambiguous_payload_outcomes_before_any_store_write(
    monkeypatch: pytest.MonkeyPatch,
    defect: str,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    import rivretrieve._internal.driver.store_cache as driver_store_cache

    parsed_counts: list[int] = []
    writes: list[bool] = []
    real_accumulate = driver_store_cache.accumulate

    def tracked_accumulate(*args, **kwargs):
        writes.append(True)
        return real_accumulate(*args, **kwargs)

    monkeypatch.setattr(driver_store_cache, "accumulate", tracked_accumulate)

    def _ambiguous_parse(parsed, payload, config):
        del payload, config
        parsed_counts.append(parsed.rows.height)
        original = parsed.outcomes[0]
        first = original.model_copy(
            update={
                "window": SeriesWindow(start=datetime(2024, 1, 1), end=datetime(2024, 1, 1, 12)),
            }
        )
        if defect in ("failed_before_success", "duplicate_unsuccessful_id"):
            first = first.model_copy(update={"status": OutcomeStatus.FAILED, "reason": "Reported source failure"})
        second = first.model_copy(
            update={
                "outcome_id": first.outcome_id
                if defect in ("duplicate_id", "duplicate_unsuccessful_id")
                else first.outcome_id + ":overlap",
                "status": {
                    "overlapping_empty": OutcomeStatus.EMPTY,
                    "overlapping_failed": OutcomeStatus.FAILED,
                    "overlapping_unsupported": OutcomeStatus.UNSUPPORTED,
                    "duplicate_unsuccessful_id": OutcomeStatus.UNSUPPORTED,
                }.get(defect, OutcomeStatus.SUCCESS),
                "reason": "Conflicting source status"
                if defect in ("overlapping_failed", "overlapping_unsupported", "duplicate_unsuccessful_id")
                else None,
                "window": SeriesWindow(
                    start=datetime(
                        2024,
                        1,
                        1,
                        13
                        if defect in ("duplicate_id", "duplicate_unsuccessful_id")
                        else 12
                        if defect == "touching_windows"
                        else 6,
                    ),
                    end=datetime(2024, 1, 1, 18),
                ),
            }
        )
        return replace(parsed, outcomes=(first, second))

    mounted = synthetic_provider.mount_live(
        live_hydro_spec(),
        transport=_daily_transport(start=datetime(2023, 12, 30), count=11),
        parse_hook=_ambiguous_parse,
    )
    with pytest.raises(FatalContractError, match="outcome|Outcome"):
        mounted.drive(
            start=datetime(2024, 1, 1),
            end=datetime(2024, 1, 7, 23, 59, 59, 999999),
            cache="reuse",
        )
    assert parsed_counts == [11], (
        "The eleven native rows in the original padded response must reach the provider parser"
    )
    assert writes == [], "Invalid parse metadata must be refused before the durable write path"
    assert not mounted.store_root.exists()


@pytest.mark.parametrize(
    "case",
    [
        "duplicate_rows",
        "different_facts",
        "different_series",
        "disjoint_windows",
        "unknown_failure",
        "unsuccessful_overlap",
    ],
)
def test_driver_preserves_independent_rows_and_nonconflicting_payload_outcomes(
    case: str,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    def _independent_parse(parsed, payload, config):
        del payload, config
        outcome = parsed.outcomes[0]
        definition = parsed.series[0]
        if case == "unknown_failure":
            failure = RetrievalOutcome(
                outcome_id="unknown-series-failure",
                series_id=None,
                station_id=outcome.station_id,
                product_id=outcome.product_id,
                window=outcome.window,
                status=OutcomeStatus.FAILED,
                reason="An unidentified independent source series failed",
            )
            return replace(parsed, outcomes=(outcome, failure))
        if case == "unsuccessful_overlap":
            first = outcome.model_copy(
                update={"status": OutcomeStatus.UNSUPPORTED, "reason": "Mixed source definitions"}
            )
            second = outcome.model_copy(
                update={
                    "outcome_id": outcome.outcome_id + ":failed",
                    "status": OutcomeStatus.FAILED,
                    "reason": "Independent failure report",
                }
            )
            return replace(parsed, outcomes=(first, second))
        if case == "duplicate_rows":
            return replace(parsed, rows=pl.concat([parsed.rows, parsed.rows]))
        if case == "disjoint_windows":
            first = outcome.model_copy(
                update={
                    "window": SeriesWindow(start=datetime(2024, 1, 1), end=datetime(2024, 1, 1, 12)),
                }
            )
            second = outcome.model_copy(
                update={
                    "outcome_id": outcome.outcome_id + ":later",
                    "window": SeriesWindow(
                        start=datetime(2024, 1, 1, 12, 0, 0, 1),
                        end=datetime(2024, 1, 7, 23, 59, 59, 999999),
                    ),
                }
            )
            return replace(parsed, outcomes=(first, second))
        if case == "different_facts":
            fact = definition.facts[0].model_copy(update={"facts_id": definition.facts[0].facts_id + ":revision"})
            definitions = (definition.model_copy(update={"facts": (*definition.facts, fact)}),)
            additional = parsed.rows.with_columns(pl.lit(fact.facts_id).alias("facts_id"))
            second = outcome.model_copy(
                update={"outcome_id": outcome.outcome_id + ":revision", "facts_ids": (fact.facts_id,)}
            )
            inventories = parsed.inventories
        else:
            other = definition.model_copy(update={"series_id": definition.series_id + ":independent"})
            definitions = (*parsed.series, other)
            additional = parsed.rows.with_columns(pl.lit(other.series_id).alias("series_id"))
            second = outcome.model_copy(
                update={"outcome_id": outcome.outcome_id + ":independent", "series_id": other.series_id}
            )
            inventories = tuple(
                snapshot.model_copy(update={"members": (*snapshot.members, other.series_id)})
                for snapshot in parsed.inventories
            )
        return replace(
            parsed,
            rows=pl.concat([parsed.rows, additional]),
            series=definitions,
            inventories=inventories,
            outcomes=(outcome, second),
        )

    mounted = synthetic_provider.mount_live(
        live_hydro_spec(),
        transport=_daily_transport(),
        parse_hook=_independent_parse,
    )
    result = mounted.drive(
        start=datetime(2024, 1, 1),
        end=datetime(2024, 1, 7, 23, 59, 59, 999999),
        cache="reuse",
    )
    failed_scope = case in ("unknown_failure", "unsuccessful_overlap")
    assert result.canonical_rows.height == (0 if failed_scope else 7 if case == "disjoint_windows" else 14)
    assert mounted.store_root.exists()
    if failed_scope:
        manifest = StoreReader().status(mounted.store_root, mounted.provider_id).manifest
        assert manifest is not None
        assert manifest.coverage == ()
        assert not list(mounted.store_root.rglob("*.parquet"))
        if case == "unknown_failure":
            assert any(item.series_id is None and item.status is OutcomeStatus.FAILED for item in result.outcomes)
            assert any(item.status is OutcomeStatus.SUCCESS for item in result.outcomes)
            assert not any(item.status is OutcomeStatus.EMPTY for item in result.outcomes)
        else:
            assert {item.status for item in result.outcomes} == {OutcomeStatus.UNSUPPORTED, OutcomeStatus.FAILED}
    if case == "duplicate_rows":
        pt.assert_frame_equal(result.canonical_rows.head(7), result.canonical_rows.tail(7))
