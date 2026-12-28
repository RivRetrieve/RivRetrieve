"""Current evidence follows retained scope rather than acquisition history."""

from datetime import UTC, datetime, timedelta

import pytest

from rivretrieve._internal.coverage import CoverageInterval, RequestedInterval
from rivretrieve._internal.issues import Issue
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
)
from rivretrieve._internal.store.authority import compact_evidence, compact_inventories
from rivretrieve._internal.time_axis import TimeAxis

_START = datetime(2020, 1, 1)
_END = datetime(2020, 1, 31)


def _outcome(
    name,
    *,
    status=OutcomeStatus.SUCCESS,
    start=_START,
    end=_END,
    facts=("f",),
    series="s",
    axis=TimeAxis.NATIVE,
    keys=(),
):
    return RetrievalOutcome(
        outcome_id=name,
        series_id=series,
        station_id="a",
        product_id="q",
        window=SeriesWindow(start=start, end=end, axis=axis),
        status=status,
        facts_ids=facts,
        reason="failed acquisition" if status == OutcomeStatus.FAILED else None,
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
        calls=(name,),
        coverage="observations" if keys else "interval",
        observation_keys=keys,
    )


def _cover(item):
    return CoverageInterval(
        item.series_id,
        RequestedInterval(item.window.start, item.window.end, axis=item.window.axis),
        item.retrieved_at,
        item.outcome_id,
        item.facts_ids,
    )


def _issue(item):
    return Issue(
        severity="error",
        code="source.request_failed",
        message=item.reason,
        details={"outcome_id": item.outcome_id, "station_id": "a", "product_id": "q"},
    )


def _compact(outcomes, coverage=(), issues=()):
    return compact_evidence(
        coverage,
        outcomes,
        (),
        issues,
        tuple({"call_id": call} for call in dict.fromkeys(call for item in outcomes for call in item.calls)),
        new_outcome_ids=frozenset((outcomes[-1].outcome_id,)) if outcomes else frozenset(),
    )


def test_full_recovery_removes_failed_diagnosis_and_unsupported_success_history():
    old, failed, recovered = _outcome("old"), _outcome("fail", status=OutcomeStatus.FAILED), _outcome("new")
    current = _compact((old, failed, recovered), (_cover(recovered),), (_issue(failed),))
    assert current.outcomes == (recovered,)
    assert current.issues == ()
    assert current.source_calls == ({"call_id": "new"},)


def test_partial_recovery_retains_exact_failure_remainder_original_time_and_reason():
    failed = _outcome("fail", status=OutcomeStatus.FAILED)
    recovered = _outcome("new", end=datetime(2020, 1, 15))
    current = _compact((failed, recovered), (_cover(recovered),), (_issue(failed),))
    remaining = current.outcomes[0]
    assert remaining.status == OutcomeStatus.FAILED
    assert remaining.window.start == datetime(2020, 1, 15) + timedelta(microseconds=1)
    assert remaining.window.end == _END
    assert remaining.retrieved_at == failed.retrieved_at
    assert remaining.reason == failed.reason
    assert remaining.calls == failed.calls
    assert current.issues[0].details["outcome_id"] == remaining.outcome_id
    assert current.source_calls == ({"call_id": "fail"}, {"call_id": "new"})


def test_other_identity_facts_and_axis_do_not_recover_failure():
    failed = _outcome("fail", status=OutcomeStatus.FAILED)
    others = (
        _outcome("other-series", series="other"),
        _outcome("other-fact", facts=("other",)),
        _outcome("utc", axis=TimeAxis.UTC),
    )
    current = _compact((failed, *others), tuple(_cover(item) for item in others), (_issue(failed),))
    assert current.outcomes[0] == failed
    assert current.issues == (_issue(failed),)


def test_recovery_of_one_fact_keeps_other_fact_failure():
    failed = _outcome("fail", status=OutcomeStatus.FAILED, facts=("f", "g"))
    new = _outcome("new")
    current = _compact((failed, new), (_cover(new),), (_issue(failed),))
    assert current.outcomes[0].facts_ids == ("g",)
    assert current.outcomes[0].window == failed.window
    assert current.issues[0].details["facts_ids"] == ["g"]


def test_failed_refresh_retains_held_success_and_compacts_repeated_failure():
    held = _outcome("old")
    first = _outcome("failure-one", status=OutcomeStatus.FAILED)
    second = _outcome("failure-two", status=OutcomeStatus.FAILED)
    current = _compact((held, first, second), (_cover(held),), (_issue(first), _issue(second)))
    assert current.outcomes == (held, second)
    assert current.issues == (_issue(second),)
    assert current.source_calls == ({"call_id": "old"}, {"call_id": "failure-two"})


def test_rolling_keys_keep_older_absent_keys_and_drop_fully_replaced_acquisition():
    a, b = ("f", _START, "unknown"), ("f", datetime(2020, 1, 2), "unknown")
    old = _outcome("old", keys=(a, b))
    new = _outcome("new", keys=(a,))
    current = _compact((old, new))
    assert current.outcomes[0].observation_keys == (b,)
    assert current.outcomes[0].retrieved_at == old.retrieved_at
    assert current.outcomes[1] == new
    last = _outcome("last", keys=(b,))
    final = _compact((*current.outcomes, last))
    assert tuple(item.outcome_id for item in final.outcomes) == ("new", "last")


def test_interval_empty_success_replaces_snapshot_keys_only_on_established_axis():
    old = _outcome("old", keys=(("f", _START, "unknown"),))
    utc = _outcome("utc", status=OutcomeStatus.EMPTY, axis=TimeAxis.UTC)
    current = _compact((old, utc), (_cover(utc),))
    assert current.outcomes[0] == old
    native = _outcome("native", status=OutcomeStatus.EMPTY)
    final = _compact((old, native), (_cover(native),))
    assert final.outcomes == (native,)


def test_latest_inventory_scope_preserves_uncovered_windows_and_independent_access():
    def inventory(name, start, end, access="daily"):
        return InventorySnapshot(
            snapshot_id=name,
            scope=SeriesScope(station_ids=("a",)),
            members=("s",),
            completeness=InventoryCompleteness.COMPLETE,
            access=access,
            origin="response",
            evidence=(name,),
            window=SeriesWindow(start=start, end=end),
        )

    old = inventory("old", _START, _END)
    partial = inventory("partial", _START, datetime(2020, 1, 15))
    other = inventory("other", _START, _END, "instantaneous")
    assert compact_inventories((old, partial, other)) == (old, partial, other)
    new = inventory("new", _START, _END)
    assert compact_inventories((old, partial, other, new)) == (other, new)


def test_snapshot_does_not_establish_failure_interval_recovery():
    failed = _outcome("fail", status=OutcomeStatus.FAILED)
    snapshot = _outcome("snap", keys=(("f", _START, "unknown"),))
    current = _compact((failed, snapshot), issues=(_issue(failed),))
    assert current.outcomes[0] == failed
    assert current.issues == (_issue(failed),)


def test_unknown_facts_require_complete_inventory_for_the_recorded_failure_scope():
    from rivretrieve._internal.source_series import PhysicalPredicate, RestrictionKind, ScopeState

    failed = _outcome("fail", status=OutcomeStatus.FAILED, facts=())
    recovered = _outcome("new")
    scope = SeriesScope(
        station_ids=("a",),
        product_ids=("q",),
        restriction=RestrictionKind.EXPLICIT,
        series_ids=("s",),
        predicates=(PhysicalPredicate(field="quantity", value="discharge"),),
    )
    inventory = InventorySnapshot(
        snapshot_id="inventory",
        scope=scope,
        members=("s",),
        member_facts=(("s", ("f",)),),
        completeness=InventoryCompleteness.COMPLETE,
        access="daily",
        origin="response",
        evidence=("retrieval-outcome:new",),
        window=recovered.window,
        acquired_at=recovered.retrieved_at,
    )
    issue = _issue(failed).model_copy(
        update={"details": {"outcome_id": failed.outcome_id, "inventory_scope": scope.model_dump(mode="json")}}
    )
    retained = compact_evidence((_cover(recovered),), (failed, recovered), (), (issue,), ())
    assert retained.outcomes[0] == failed
    current = compact_evidence((_cover(recovered),), (failed, recovered), (inventory,), (issue,), ())
    assert current.outcomes == (recovered,)
    assert current.issues == ()
    narrower = inventory.model_copy(
        update={
            "scope": scope.model_copy(
                update={
                    "predicates": (
                        PhysicalPredicate(field="quantity", value="discharge"),
                        PhysicalPredicate(field="frequency", value="P1D"),
                    )
                }
            )
        }
    )
    assert compact_evidence((_cover(recovered),), (failed, recovered), (narrower,), (issue,), ()).outcomes[0] == failed
    broader_predicates = inventory.model_copy(update={"scope": scope.model_copy(update={"predicates": ()})})
    recovered_broader_pred = compact_evidence(
        (_cover(recovered),), (failed, recovered), (broader_predicates,), (issue,), ()
    )
    assert recovered_broader_pred.outcomes == (recovered,)
    assert recovered_broader_pred.issues == ()
    broader_all = inventory.model_copy(update={"scope": SeriesScope(station_ids=("a",), product_ids=("q",))})
    recovered_broader_all = compact_evidence((_cover(recovered),), (failed, recovered), (broader_all,), (issue,), ())
    assert recovered_broader_all.outcomes == (recovered,)
    assert recovered_broader_all.issues == ()
    empty_state = inventory.model_copy(update={"scope": scope.model_copy(update={"state": ScopeState.EMPTY})})
    assert (
        compact_evidence((_cover(recovered),), (failed, recovered), (empty_state,), (issue,), ()).outcomes[0] == failed
    )
    all_scope = SeriesScope(station_ids=("a",), product_ids=("q",))
    all_issue = _issue(failed).model_copy(
        update={"details": {"outcome_id": failed.outcome_id, "inventory_scope": all_scope.model_dump(mode="json")}}
    )
    explicit_inventory = inventory.model_copy(update={"scope": scope.model_copy(update={"predicates": ()})})
    assert (
        compact_evidence((_cover(recovered),), (failed, recovered), (explicit_inventory,), (all_issue,), ()).outcomes[0]
        == failed
    )


def test_padded_complete_inventory_recovers_covered_subinterval_and_partial_remainder():
    scope = SeriesScope(station_ids=("a",), product_ids=("q",))
    padded_window = SeriesWindow(start=datetime(2020, 1, 3), end=datetime(2020, 1, 12))
    failed = _outcome(
        "fail-req",
        status=OutcomeStatus.FAILED,
        start=datetime(2020, 1, 5),
        end=datetime(2020, 1, 10),
        facts=(),
    )
    recovered = _outcome("rec-req", start=datetime(2020, 1, 5), end=datetime(2020, 1, 10))
    padded_inventory = InventorySnapshot(
        snapshot_id="padded",
        scope=scope,
        members=("s",),
        member_facts=(("s", ("f",)),),
        completeness=InventoryCompleteness.COMPLETE,
        access="daily",
        origin="response",
        evidence=("source-call:rec-req",),
        window=padded_window,
        acquired_at=recovered.retrieved_at,
    )
    issue = _issue(failed).model_copy(
        update={"details": {"outcome_id": failed.outcome_id, "inventory_scope": scope.model_dump(mode="json")}}
    )
    full = compact_evidence(
        (_cover(recovered),),
        (failed, recovered),
        (padded_inventory,),
        (issue,),
        ({"call_id": "fail-req"}, {"call_id": "rec-req"}),
    )
    assert full.outcomes == (recovered,)
    assert full.issues == ()
    assert full.source_calls == ({"call_id": "rec-req"},)

    wide_failed = _outcome("fail-wide", status=OutcomeStatus.FAILED, facts=(), series=None)
    partial_rec = _outcome("rec-mid", start=datetime(2020, 1, 10), end=datetime(2020, 1, 20))
    wide_inventory = padded_inventory.model_copy(
        update={
            "snapshot_id": "wide-inv",
            "window": SeriesWindow(start=datetime(2019, 12, 30), end=datetime(2020, 2, 2)),
            "evidence": ("source-call:rec-mid",),
        }
    )
    wide_issue = _issue(wide_failed).model_copy(
        update={"details": {"outcome_id": wide_failed.outcome_id, "inventory_scope": scope.model_dump(mode="json")}}
    )
    partial = compact_evidence(
        (_cover(partial_rec),),
        (wide_failed, partial_rec),
        (wide_inventory,),
        (wide_issue,),
        ({"call_id": "fail-wide"}, {"call_id": "rec-mid"}),
    )
    remaining = tuple(item for item in partial.outcomes if item.status == OutcomeStatus.FAILED)
    assert tuple((item.window.start, item.window.end) for item in remaining) == (
        (_START, datetime(2020, 1, 10) - timedelta(microseconds=1)),
        (datetime(2020, 1, 20) + timedelta(microseconds=1), _END),
    )
    assert all(item.retrieved_at == wide_failed.retrieved_at for item in remaining)
    assert all(item.reason == wide_failed.reason for item in remaining)
    assert all(item.calls == wide_failed.calls for item in remaining)


def test_multi_member_and_multi_fact_inventory_recovers_only_full_intersection():
    scope = SeriesScope(station_ids=("a",), product_ids=("q",))
    failed = _outcome("fail-all", status=OutcomeStatus.FAILED, facts=(), series=None)
    issue = _issue(failed).model_copy(
        update={"details": {"outcome_id": failed.outcome_id, "inventory_scope": scope.model_dump(mode="json")}}
    )
    s1_f1 = _outcome("s1-f1", series="s1", facts=("f1",), start=_START, end=datetime(2020, 1, 20))
    s2_f2a = _outcome("s2-f2a", series="s2", facts=("f2a",), start=datetime(2020, 1, 5), end=datetime(2020, 1, 25))
    s2_f2b_1 = _outcome("s2-f2b-1", series="s2", facts=("f2b",), start=datetime(2020, 1, 5), end=datetime(2020, 1, 15))
    s2_f2b_2 = _outcome(
        "s2-f2b-2",
        series="s2",
        facts=("f2b",),
        start=datetime(2020, 1, 15) + timedelta(microseconds=1),
        end=datetime(2020, 1, 25),
    )
    inventory = InventorySnapshot(
        snapshot_id="multi",
        scope=scope,
        members=("s1", "s2"),
        member_facts=(("s1", ("f1",)), ("s2", ("f2a", "f2b"))),
        completeness=InventoryCompleteness.COMPLETE,
        access="daily",
        origin="response",
        evidence=("source-call:s1-f1",),
        window=SeriesWindow(start=_START, end=_END),
        acquired_at=s1_f1.retrieved_at,
    )
    successes = (s1_f1, s2_f2a, s2_f2b_1, s2_f2b_2)
    current = compact_evidence(
        tuple(_cover(item) for item in successes),
        (failed, *successes),
        (inventory,),
        (issue,),
        tuple({"call_id": item.outcome_id} for item in (failed, *successes)),
    )
    remaining = tuple(item for item in current.outcomes if item.status == OutcomeStatus.FAILED)
    assert tuple((item.window.start, item.window.end) for item in remaining) == (
        (_START, datetime(2020, 1, 5) - timedelta(microseconds=1)),
        (datetime(2020, 1, 20) + timedelta(microseconds=1), _END),
    )

    missing_member_facts = inventory.model_copy(
        update={"snapshot_id": "missing-facts", "member_facts": (("s1", ("f1",)),)}
    )
    unrecovered = compact_evidence(
        tuple(_cover(item) for item in successes),
        (failed, *successes),
        (missing_member_facts,),
        (issue,),
        tuple({"call_id": item.outcome_id} for item in (failed, *successes)),
    )
    assert unrecovered.outcomes[0] == failed


def test_unknown_retrieved_at_recovers_via_shared_source_call_or_new_empty_inventory_but_not_stale_inventory():
    scope = SeriesScope(station_ids=("a",), product_ids=("q",))
    failed = _outcome("fail-none", status=OutcomeStatus.FAILED, facts=()).model_copy(update={"retrieved_at": None})
    recovered = _outcome("rec-none").model_copy(update={"retrieved_at": None})
    issue = _issue(failed).model_copy(
        update={"details": {"outcome_id": failed.outcome_id, "inventory_scope": scope.model_dump(mode="json")}}
    )
    stale_inventory = InventorySnapshot(
        snapshot_id="stale",
        scope=scope,
        members=("s",),
        member_facts=(("s", ("f",)),),
        completeness=InventoryCompleteness.COMPLETE,
        access="daily",
        origin="response",
        evidence=("source-call:older-call",),
        window=recovered.window,
        acquired_at=None,
    )
    retained = compact_evidence(
        (_cover(recovered),),
        (failed, recovered),
        (stale_inventory,),
        (issue,),
        ({"call_id": "older-call"}, {"call_id": "fail-none"}, {"call_id": "rec-none"}),
    )
    assert retained.outcomes[0] == failed

    linked_inventory = stale_inventory.model_copy(
        update={"snapshot_id": "linked", "evidence": ("source-call:rec-none",)}
    )
    resolved = compact_evidence(
        (_cover(recovered),),
        (failed, recovered),
        (linked_inventory,),
        (issue,),
        ({"call_id": "fail-none"}, {"call_id": "rec-none"}),
    )
    assert resolved.outcomes == (recovered,)
    assert resolved.issues == ()

    empty_inventory = InventorySnapshot(
        snapshot_id="new-empty",
        scope=scope,
        members=(),
        completeness=InventoryCompleteness.COMPLETE,
        access="measure",
        origin="response",
        evidence=("source-call:empty-call",),
        window=SeriesWindow(start=datetime(2019, 12, 30), end=datetime(2020, 2, 2)),
        acquired_at=None,
    )
    absent = compact_evidence(
        (),
        (failed,),
        (empty_inventory,),
        (issue,),
        ({"call_id": "fail-none"}, {"call_id": "empty-call"}),
        new_inventory_ids=frozenset({"new-empty"}),
    )
    assert absent.outcomes == ()
    assert absent.issues == ()
    assert absent.source_calls == ({"call_id": "empty-call"},)

    sibling = compact_evidence(
        (),
        (failed,),
        (empty_inventory,),
        (issue,),
        ({"call_id": "fail-none"}, {"call_id": "empty-call"}),
        new_outcome_ids=frozenset({failed.outcome_id}),
        new_inventory_ids=frozenset({"new-empty"}),
    )
    assert sibling.outcomes == (failed,)
    assert sibling.issues == (issue,)


def test_inventory_dependencies_keep_support_without_reactivating_old_failure():
    scope = SeriesScope(station_ids=("a",), product_ids=("q",))
    old = InventorySnapshot(
        snapshot_id="old",
        scope=scope,
        members=("s",),
        completeness=InventoryCompleteness.COMPLETE,
        access="daily",
        origin="response",
        evidence=("retrieval-outcome:old-success",),
        window=SeriesWindow(start=_START, end=_END),
    )
    newer = old.model_copy(update={"snapshot_id": "new", "evidence": ("source-inventory:old",)})
    original = _outcome("old-success")
    failure = _outcome("failure", status=OutcomeStatus.FAILED)
    recovery = _outcome("recovery")
    current = compact_evidence(
        (_cover(recovery),),
        (original, failure, recovery),
        (old, newer),
        (_issue(failure),),
        ({"call_id": "old-success"}, {"call_id": "failure"}, {"call_id": "recovery"}),
    )
    assert current.inventories == (old, newer)
    assert current.outcomes == (recovery,)
    assert current.supporting_outcomes == (original,)
    assert current.issues == ()
    assert current.source_calls == ({"call_id": "old-success"}, {"call_id": "recovery"})


def test_unknown_identity_recovers_only_complete_acquired_scope_and_leaves_remainder():
    failed = _outcome("fail", status=OutcomeStatus.FAILED, facts=(), series=None)
    scope = SeriesScope(station_ids=("a",), product_ids=("q",))
    issue = _issue(failed).model_copy(
        update={"details": {"outcome_id": failed.outcome_id, "inventory_scope": scope.model_dump(mode="json")}}
    )
    recovered = _outcome("new", end=datetime(2020, 1, 15))
    inventory = InventorySnapshot(
        snapshot_id="known",
        scope=scope,
        members=("s",),
        member_facts=(("s", ("f",)),),
        completeness=InventoryCompleteness.COMPLETE,
        access="daily",
        origin="response",
        evidence=("retrieval-outcome:new",),
        window=recovered.window,
        acquired_at=recovered.retrieved_at,
    )
    current = compact_evidence((_cover(recovered),), (failed, recovered), (inventory,), (issue,), ())
    assert current.outcomes[0].window.start == recovered.window.end + timedelta(microseconds=1)
    assert current.outcomes[0].window.end == failed.window.end
    assert current.issues[0].details["original_outcome_id"] == failed.outcome_id
    incomplete = inventory.model_copy(
        update={"completeness": InventoryCompleteness.INCOMPLETE, "reason": "An identity remains unresolved"}
    )
    unchanged = compact_evidence((_cover(recovered),), (failed, recovered), (incomplete,), (issue,), ())
    assert unchanged.outcomes[0] == failed


def test_empty_complete_inventory_can_resolve_identity_unknown_failure():
    failed = _outcome("fail", status=OutcomeStatus.FAILED, facts=(), series=None)
    scope = SeriesScope(station_ids=("a",), product_ids=("q",))
    inventory = InventorySnapshot(
        snapshot_id="empty",
        scope=scope,
        members=(),
        completeness=InventoryCompleteness.COMPLETE,
        access="daily",
        origin="response",
        evidence=("published empty scope",),
        window=failed.window,
        acquired_at=failed.retrieved_at + timedelta(days=1),
    )
    current = compact_evidence((), (failed,), (inventory,), (_issue(failed),), ())
    assert current.outcomes == ()
    assert current.issues == ()
    assert current.inventories == (inventory,)


def test_public_repeated_utc_refresh_retains_only_current_acquisitions(synthetic_provider):
    import json

    import rivretrieve as rr
    from tests._synthetic import (
        SyntheticObservationRow,
        http_failure,
        json_response,
        live_hydro_spec,
        synthetic_json_document,
        synthetic_series_payload,
    )

    spec = live_hydro_spec(
        "zz_auth_utc",
        license_text="Open synthetic test license",
        citation_text="Synthetic test citation",
    )
    stamp = datetime(2026, 9, 20, tzinfo=UTC)
    state = {"failed_first": False, "failed_second": False, "value": 10.0, "calls": 0}

    class _UtcSpanTransport:
        def __init__(self, series_published_id: str) -> None:
            self._pub = series_published_id

        def send(self, request):
            index = state["calls"] % 2
            state["calls"] += 1
            if (state["failed_first"] and index == 0) or (state["failed_second"] and index == 1):
                raise http_failure(request, status_code=503)
            params = dict(request.params or {})
            begin = datetime.fromisoformat(str(params["start"]).removesuffix("Z"))
            end = datetime.fromisoformat(str(params["end"]).removesuffix("Z"))
            if index == 0:
                obs_time = end + timedelta(hours=3)
                tz = "+03:00"
            else:
                obs_time = begin - timedelta(hours=5)
                tz = "-05:00"
            doc = synthetic_json_document(
                [
                    synthetic_series_payload(
                        station_id="S1",
                        product_id="discharge_instantaneous",
                        published_id=self._pub,
                        variant=self._pub,
                        observations=[
                            SyntheticObservationRow(time=obs_time, value=state["value"] + index, time_zone=tz)
                        ],
                    )
                ]
            )
            return json_response(doc, request, retrieved_at=stamp)

    from dataclasses import replace

    from rivretrieve._internal.request_planning import ObservationPlan
    from tests._synthetic import SyntheticRequestPlanner, build_live_stages

    class _PreservingPlanner(SyntheticRequestPlanner):
        def plan_observations(self, needs, lookups, config):
            plan = super().plan_observations(needs, lookups, config)
            by_pair = {(n.station, n.product): n for n in needs}
            requests = []
            for req in plan.requests:
                updated = []
                for consumer in req.consumers:
                    orig = by_pair.get((consumer.station, consumer.product))
                    if (
                        orig is not None
                        and orig.scope.restriction is RestrictionKind.EXPLICIT
                        and len(orig.scope.series_ids) == 1
                        and not orig.scope.variants
                    ):
                        updated.append(
                            replace(
                                consumer,
                                scope=orig.scope.model_copy(
                                    update={
                                        "station_ids": (consumer.station,),
                                        "product_ids": (str(consumer.product),),
                                    }
                                ),
                            )
                        )
                    else:
                        updated.append(consumer)
                requests.append(replace(req, consumers=tuple(updated)))
            return ObservationPlan(requests=tuple(requests), finalize=plan.finalize)

    base_stages = build_live_stages(spec)
    stages = replace(
        base_stages,
        request_planner=_PreservingPlanner(spec, service_id=f"{spec.provider_id}.api"),
    )
    mounted = synthetic_provider.mount_live(spec, stages=stages)
    selected = rr.find(provider=str(mounted.provider_id), station="S1", quantity="discharge")
    continuous = next(item for item in selected.series if item.product_id == "discharge_instantaneous")
    selected = rr.pick(selected, series_id=continuous.series_id)
    synthetic_provider.bind_transport(_UtcSpanTransport(str(continuous.identity.published_id)))

    manifest_path = mounted.store_root / "manifest.json"
    counts = []
    for day in range(20, 24):
        stamp = datetime(2026, 9, day, tzinfo=UTC)
        state["value"] = float(day)
        rr.fetch(selected, start="2002-01-05", end="2003-02-01", cache="refresh", on_issue="raise")
        document = json.loads(manifest_path.read_text())
        counts.append(
            (
                len(document["outcomes"]),
                len(document["inventories"]),
                len(document["source_calls"]),
                len(document["issues"]),
            )
        )
    assert counts == [counts[0]] * 4
    assert counts[-1][0] == 2
    assert counts[-1][2:] == (2, 0)
    assert all(call.get("call_id") or call.get("acquisition_id") for call in document["source_calls"])
    state["failed_first"] = state["failed_second"] = True
    failure_counts = []
    for day in range(24, 27):
        stamp = datetime(2026, 9, day, tzinfo=UTC)
        partial = rr.fetch(selected, start="2002-01-05", end="2003-02-01", cache="refresh", on_issue="ignore")
        assert partial.data.height == 2
        document = json.loads(manifest_path.read_text())
        failure_counts.append(
            (
                len(document["outcomes"]),
                len(document["inventories"]),
                len(document["source_calls"]),
                len(document["issues"]),
            )
        )
    assert failure_counts == [failure_counts[0]] * 3
    assert failure_counts[-1][0] == 4
    assert failure_counts[-1][2:] == (4, 2)
    supporting = [item for item in document["outcomes"] if item["status"] == "success"]
    assert {item["retrieved_at"] for item in supporting} == {"2026-09-23T00:00:00Z"}
    state["failed_first"] = state["failed_second"] = False
    stamp = datetime(2026, 9, 27, tzinfo=UTC)
    rr.fetch(selected, start="2002-01-05", end="2003-02-01", cache="refresh", on_issue="raise")
    document = json.loads(manifest_path.read_text())
    assert len(document["outcomes"]) == len(document["source_calls"]) == 2
    assert document["issues"] == []


def test_referenced_attempt_keeps_its_acquisition_prerequisites_and_retries():
    outcome = _outcome("attempt")
    calls = (
        {"acquisition_id": "payload", "url": "https://example.invalid/credential"},
        {"call_id": "retry", "acquisition_id": "payload", "status_code": 503},
        {"call_id": "attempt", "acquisition_id": "payload", "status_code": 200},
        {"call_id": "old", "acquisition_id": "superseded", "status_code": 200},
        {"acquisition_id": "superseded", "url": "https://example.invalid/credential"},
    )
    current = compact_evidence((_cover(outcome),), (outcome,), (), (), calls)
    assert current.source_calls == calls[:3]


def test_inventory_only_call_dependency_keeps_metadata_acquisition_without_outcomes():
    inventory = InventorySnapshot(
        snapshot_id="metadata",
        scope=SeriesScope(station_ids=("a",)),
        members=(),
        completeness=InventoryCompleteness.COMPLETE,
        access="daily",
        origin="response",
        evidence=("source-call:metadata-call",),
    )
    call = {"call_id": "metadata-call", "url": "https://example.invalid/metadata"}
    current = compact_evidence((), (), (inventory,), (), (call, {"call_id": "old-metadata"}))
    assert current.source_calls == (call,)


@pytest.mark.parametrize("with_observations", [False, True])
def test_public_repeated_metadata_origins_have_bounded_explicit_dependencies(
    with_observations,
    synthetic_provider,
):
    import json
    from dataclasses import replace

    import rivretrieve as rr
    from rivretrieve._internal.engine import SourceCallOrigin, UnknownOriginFact
    from rivretrieve._internal.request_planning import (
        LookupFailureOutcome,
        LookupFailureResult,
        ObservationPlan,
        PlannedLookup,
        ResolvedLookup,
    )
    from rivretrieve._internal.source_annotations import AnnotationField, AnnotationSchema, AnnotationScope
    from rivretrieve._internal.source_series import RestrictionKind, stable_id
    from rivretrieve._internal.transport import (
        HttpMethod,
        TransportFailure,
        TransportFailureReason,
        TransportRequest,
    )
    from tests._synthetic import (
        SyntheticCatalogueSpec,
        SyntheticObservationRow,
        SyntheticRequestPlanner,
        SyntheticSeriesSpec,
        SyntheticStationSpec,
        build_live_stages,
        daily_discharge_product,
        json_response,
        synthetic_json_document,
        synthetic_series_payload,
    )

    provider_id = "zz_meta_deps"
    versions = ("1", "2")
    product = daily_discharge_product(
        source_unit="m3/s",
        time_zone="+00:00",
        namespace=f"{provider_id}.version",
        published_id="1",
    )
    spec = SyntheticCatalogueSpec(
        provider_id=provider_id,
        name="Synthetic Metadata Agency",
        license_text="Open synthetic test license",
        citation_text="Synthetic test citation",
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
        products=(product,),
        series=tuple(
            SyntheticSeriesSpec(
                station_id="S1",
                product_id="discharge_daily_mean",
                published_id=version,
                variant=version,
                namespace=f"{provider_id}.version",
                origin="catalogue",
            )
            for version in versions
        ),
    )
    ann_schema = AnnotationSchema(
        schema_id=f"{provider_id}.observations",
        provider_id=provider_id,
        scope=AnnotationScope.OBSERVATION,
        fields=(
            AnnotationField(name="quality", dtype="Int64", description="Quality code."),
            AnnotationField(name="correction", dtype="Int64", description="Correction flag."),
        ),
    )

    class _MetadataPlanner(SyntheticRequestPlanner):
        def plan_lookups(self, needs, config):
            product_spec = self._spec.product_by_id("discharge_daily_mean")
            lookups = []
            for need in needs:
                scope = SeriesScope(
                    provider_ids=(provider_id,),
                    station_ids=(need.station,),
                    product_ids=(str(need.product),),
                )
                requested_window = SeriesWindow(
                    start=datetime.fromisoformat(need.fetch_window.start.isoformat()),
                    end=datetime.fromisoformat(need.fetch_window.end.isoformat()),
                )

                def _on_response(response, consumers, acquisition_id, cfg, _scope=scope, _window=requested_window):
                    del consumers, cfg
                    definitions = tuple(
                        entry.source_series(provider_id, product_spec).model_copy(
                            update={
                                "identity": entry.identity(provider_id, product_spec).model_copy(
                                    update={"origin": "response"}
                                )
                            }
                        )
                        for entry in self._spec.resolved_series()
                    )
                    snapshot = InventorySnapshot(
                        snapshot_id=stable_id(provider_id, "series-census", acquisition_id),
                        scope=_scope,
                        members=tuple(item.series_id for item in definitions),
                        member_facts=tuple(
                            (item.series_id, tuple(f.facts_id for f in item.facts)) for item in definitions
                        ),
                        completeness=InventoryCompleteness.COMPLETE,
                        access="Synthetic Series census",
                        origin="response",
                        acquired_at=response.retrieved_at,
                        window=_window,
                        evidence=(f"source-call:{acquisition_id}",),
                    )
                    return ResolvedLookup(
                        value=versions,
                        acquisition_id=acquisition_id,
                        series=definitions,
                        inventories=(snapshot,),
                    )

                def _on_failure(
                    failure,
                    request,
                    consumers,
                    call_id,
                    acquisition_id,
                    _need=need,
                    _scope=scope,
                    _window=requested_window,
                ):
                    del consumers, call_id
                    unknown = UnknownOriginFact()
                    status = getattr(failure, "status_code", None)
                    origin = SourceCallOrigin(
                        request.url,
                        dict(request.params or {}),
                        status if status is not None else unknown,
                        unknown,
                        unknown,
                        unknown,
                        unknown,
                        acquisition_id=acquisition_id,
                    )
                    return LookupFailureOutcome(
                        inventories=(
                            InventorySnapshot(
                                snapshot_id=stable_id(provider_id, "series-census-fail", acquisition_id),
                                scope=_scope,
                                members=(),
                                completeness=InventoryCompleteness.INCOMPLETE,
                                access="Synthetic Series census",
                                origin="response",
                                acquired_at=None,
                                window=_window,
                                evidence=(f"source-call:{acquisition_id}",),
                                reason="Series metadata lookup failed",
                            ),
                        ),
                        outcomes=(
                            RetrievalOutcome(
                                outcome_id=stable_id(provider_id, "series-census-fail", acquisition_id),
                                series_id=None,
                                station_id=_need.station,
                                product_id=str(_need.product),
                                window=_window,
                                status=OutcomeStatus.UNRESOLVED,
                                reason="Series metadata lookup failed",
                                calls=(acquisition_id,),
                            ),
                        ),
                        issues=(
                            Issue(
                                severity="warning",
                                code="source.inventory_unresolved",
                                message="Series metadata lookup failed",
                                provider_id=ProviderId(provider_id),
                                details={
                                    "station_id": _need.station,
                                    "product_id": str(_need.product),
                                },
                            ),
                        ),
                        calls=(origin,),
                    )

                lookups.append(
                    PlannedLookup(
                        key=("series", need.station, need.product),
                        consumers=(need,),
                        request=TransportRequest(
                            HttpMethod.GET,
                            "https://example.test/Series",
                            {"station_id": need.station, "product_id": str(need.product)},
                        ),
                        source_coordinates=config.products[need.product].coordinates,
                        fetch_window=need.fetch_window,
                        service_id=self._service_id,
                        on_response=_on_response,
                        on_failure=_on_failure,
                    )
                )
            return tuple(lookups)

        def plan_observations(self, needs, lookups, config):
            expanded = []
            lookup_failed = False
            for need in needs:
                lookup = lookups.get((("series", need.station, need.product), need.station, need.product))
                if isinstance(lookup, LookupFailureResult):
                    lookup_failed = True
                    target_versions = versions
                    known_series = need.known_series
                else:
                    assert isinstance(lookup, ResolvedLookup)
                    target_versions = tuple(lookup.value)
                    known_series = lookup.series
                for version in target_versions:
                    expanded.append(
                        replace(
                            need,
                            scope=need.scope.model_copy(
                                update={
                                    "restriction": RestrictionKind.EXPLICIT,
                                    "variants": (version,),
                                    "series_ids": (),
                                }
                            ),
                            known_series=known_series,
                        )
                    )
            plan = super().plan_observations(tuple(expanded), lookups, config)
            if not lookup_failed:
                return plan

            def _finalize(acquired):
                return replace(
                    acquired,
                    inventories=tuple(
                        item.model_copy(
                            update={
                                "completeness": InventoryCompleteness.INCOMPLETE,
                                "reason": "Series metadata lookup failed",
                            }
                        )
                        for item in acquired.inventories
                    ),
                )

            return ObservationPlan(requests=plan.requests, finalize=_finalize)

    stamp = datetime(2026, 9, 20, tzinfo=UTC)
    requests = []
    metadata_failed = False

    class _Transport:
        def send(self, request):
            requests.append(request)
            if request.url.endswith("/Series"):
                if metadata_failed:
                    raise TransportFailure(request, TransportFailureReason.RETRY_EXHAUSTED, 3, status_code=503)
                return json_response({"versions": list(versions)}, request, retrieved_at=stamp)
            assert request.url.endswith("/Observations")
            variant = str((request.params or {})["variant"])
            observations = (
                [
                    SyntheticObservationRow(
                        time=datetime(2025, 7, 10),
                        value=float(stamp.day),
                        time_zone="+00:00",
                        annotations={"quality": stamp.day, "correction": 1},
                    )
                ]
                if with_observations
                else []
            )
            doc = synthetic_json_document(
                [
                    synthetic_series_payload(
                        station_id="S1",
                        product_id="discharge_daily_mean",
                        published_id=variant,
                        variant=variant,
                        observations=observations,
                    )
                ]
            )
            return json_response(doc, request, retrieved_at=stamp)

    base = build_live_stages(spec, base_url="https://example.test/Observations", annotation_schema=ann_schema)
    stages = replace(
        base,
        request_planner=_MetadataPlanner(
            spec, service_id=f"{provider_id}.api", base_url="https://example.test/Observations"
        ),
    )
    mounted = synthetic_provider.mount_live(spec, stages=stages, transport=_Transport())
    selected = rr.find(
        provider=str(mounted.provider_id),
        station="S1",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    manifest_path = mounted.store_root / "manifest.json"
    counts = []
    metadata_id = ""
    for day in range(20, 24):
        stamp = datetime(2026, 9, day, tzinfo=UTC)
        result = rr.fetch(selected, start="2025-07-10", end="2025-07-10", cache="refresh", on_issue="raise")
        assert result.data.height == (len(versions) if with_observations else 0)
        document = json.loads(manifest_path.read_text())
        counts.append(
            (
                len(document["inventories"]),
                len(document["outcomes"]),
                len(document["source_calls"]),
                len(document["issues"]),
            )
        )
        metadata_calls = [call for call in document["source_calls"] if call["url"].endswith("/Series")]
        assert len(metadata_calls) == 1
        metadata_id = metadata_calls[0]["call_id"]
        assert any("source-call:" + metadata_id in item["evidence"] for item in document["inventories"])
        assert metadata_calls[0]["retrieved_at"]["value"].startswith(f"2026-09-{day}")
        observation_calls = [call for call in document["source_calls"] if call["url"].endswith("/Observations")]
        assert len(observation_calls) == len(versions)
        active_calls = {identity for item in document["outcomes"] for identity in item["calls"]}
        assert all(call["call_id"] in active_calls for call in observation_calls)
        if with_observations:
            assert result.issues == ()
            assert document["issues"] == []
            assert rr.annotations(result, schema=f"{provider_id}.observations").select(
                "quality", "correction"
            ).rows() == [(day, 1)] * len(versions)

    assert counts == [counts[0]] * 4
    assert len(requests) == 4 * (len(versions) + 1)

    metadata_failed = True
    failed_ids = []
    failed_counts = []
    for day in range(24, 27):
        stamp = datetime(2026, 9, day, tzinfo=UTC)
        result = rr.fetch(selected, start="2025-07-10", end="2025-07-10", cache="refresh", on_issue="ignore")
        assert any(issue.code == "source.inventory_unresolved" for issue in result.issues)
        document = json.loads(manifest_path.read_text())
        metadata_calls = [call for call in document["source_calls"] if call["url"].endswith("/Series")]
        failed_metadata = [call for call in metadata_calls if call["retrieved_at"].get("status") == "unknown"]
        assert len(failed_metadata) == 1
        assert len(metadata_calls) <= 2
        current_id = failed_metadata[0]["call_id"]
        assert not set(failed_ids).intersection(call["call_id"] for call in metadata_calls)
        failed_ids.append(current_id)
        inventory_calls = {
            reference.removeprefix("source-call:")
            for item in document["inventories"]
            for reference in item["evidence"]
            if reference.startswith("source-call:")
        }
        assert {call["call_id"] for call in metadata_calls}.issubset(inventory_calls)
        assert all(call["call_id"] in {metadata_id, current_id} for call in metadata_calls)
        failed_counts.append(
            (
                len(document["inventories"]),
                len(document["outcomes"]),
                len(document["source_calls"]),
                len(document["issues"]),
            )
        )
    assert len(set(failed_ids)) == 3
    assert failed_counts == [failed_counts[0]] * 3
    metadata_failed = False
    stamp = datetime(2026, 9, 27, tzinfo=UTC)
    recovered = rr.fetch(selected, start="2025-07-10", end="2025-07-10", cache="refresh", on_issue="raise")
    assert not any(issue.code == "source.inventory_unresolved" for issue in recovered.issues)
    document = json.loads(manifest_path.read_text())
    assert not set(failed_ids).intersection(call.get("call_id") for call in document["source_calls"])


def test_independent_diagnoses_from_one_acquisition_do_not_supersede_each_other():
    unsupported = _outcome("unsupported", status=OutcomeStatus.FAILED).model_copy(
        update={
            "status": OutcomeStatus.UNSUPPORTED,
            "reason": "Conflicting source values",
            "calls": ("one-acquisition",),
        }
    )
    unresolved = unsupported.model_copy(
        update={
            "outcome_id": "unresolved",
            "status": OutcomeStatus.UNRESOLVED,
            "reason": "Transaction could not establish successful interval",
        }
    )
    current = _compact((unsupported, unresolved))
    assert current.outcomes == (unsupported, unresolved)


def test_unaccepted_success_cannot_remove_active_diagnosis():
    failed = _outcome("failed", status=OutcomeStatus.FAILED)
    unaccepted = _outcome("unaccepted")
    current = _compact((failed, unaccepted), issues=(_issue(failed),))
    assert current.outcomes == (failed,)
    assert current.issues == (_issue(failed),)


def test_success_resolves_diagnosis_only_over_its_retained_coverage_fragments():
    from dataclasses import replace

    failed = _outcome("failed", status=OutcomeStatus.FAILED)
    success = _outcome("successful-response")
    fragment = replace(_cover(success), interval=RequestedInterval(datetime(2020, 1, 10), datetime(2020, 1, 20)))
    current = _compact((failed, success), (fragment,), (_issue(failed),))
    unresolved = tuple(item for item in current.outcomes if item.status == OutcomeStatus.FAILED)
    assert tuple((item.window.start, item.window.end) for item in unresolved) == (
        (_START, datetime(2020, 1, 10) - timedelta(microseconds=1)),
        (datetime(2020, 1, 20) + timedelta(microseconds=1), _END),
    )


def test_partial_recovery_keeps_inventory_acquisition_dependency_separate_from_active_diagnosis(tmp_path):
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.store import StoreRoot
    from rivretrieve._internal.store.accumulation import StoreUpdate, accumulate
    from tests.test_accumulated_store import _coverage, _rows, _rows_update

    provider = ProviderId("fixture_live")
    store = StoreRoot(tmp_path / "store")
    seed = _rows_update(provider, _rows([_START], [1.0]), _coverage("2020-01-01", "2020-01-31"))
    accumulate(store, provider, seed)
    failed = seed.outcomes[0].model_copy(
        update={
            "outcome_id": "failed-acquisition",
            "status": OutcomeStatus.FAILED,
            "reason": "Authored source failure",
            "calls": ("failed-call",),
        }
    )
    scope = SeriesScope(provider_ids=(str(provider),), station_ids=("a",), product_ids=("level",))
    inventory = InventorySnapshot(
        snapshot_id="incomplete-month",
        scope=scope,
        members=(failed.series_id,),
        member_facts=((failed.series_id, failed.facts_ids),),
        completeness=InventoryCompleteness.INCOMPLETE,
        reason=failed.reason,
        access="daily",
        origin="response",
        window=failed.window,
        evidence=("retrieval-outcome:failed-acquisition",),
    )
    issue = Issue(
        severity="error",
        code="source.request_failed",
        message=failed.reason,
        details={"outcome_id": failed.outcome_id, "inventory_scope": scope.model_dump(mode="json")},
    )
    accumulate(store, provider, StoreUpdate((), (inventory,), (failed,), (), (issue,), ({"call_id": "failed-call"},)))
    fresh = _rows_update(
        provider,
        _rows([datetime(2020, 1, 15)], [2.0]),
        _coverage("2020-01-10", "2020-01-20", datetime(2026, 9, 3, tzinfo=UTC)),
    )
    new_inventory = inventory.model_copy(
        update={
            "snapshot_id": "recovered-middle",
            "window": fresh.outcomes[0].window,
            "completeness": InventoryCompleteness.COMPLETE,
            "reason": None,
            "evidence": ("retrieval-outcome:" + fresh.outcomes[0].outcome_id,),
        }
    )
    result = accumulate(
        store, provider, StoreUpdate(fresh.series, (new_inventory,), fresh.outcomes, fresh.replacements)
    )
    failures = tuple(item for item in result.outcomes if item.status == OutcomeStatus.FAILED)
    assert len(failures) == 2
    assert all(not item.window.start <= datetime(2020, 1, 15) <= item.window.end for item in failures)
    assert inventory in result.inventories

    from rivretrieve._internal.driver.reuse import _issue_in_scope, _reusable_snapshot
    from rivretrieve._internal.issues import apply_on_issue
    from rivretrieve._internal.store.integrity import inspect_integrity

    sealed = inspect_integrity(store, provider)
    assert sealed.supporting_outcomes == (failed,)
    assert failed.outcome_id not in {item.outcome_id for item in result.outcomes}
    # The narrower inventory cannot replace knowledge of the whole month.
    assert _reusable_snapshot(result, scope, fresh.outcomes[0].window) is not None
    middle = RequestedInterval(datetime(2020, 1, 10), datetime(2020, 1, 20))
    active_issues = tuple(
        item
        for item in result.issues
        if _issue_in_scope(item, "a", "level", (failed.series_id,), interval=middle, outcomes=result.outcomes)
    )
    assert active_issues == ()
    apply_on_issue(active_issues, "raise")
    reused = accumulate(store, provider, StoreUpdate((), (), (), ()))
    assert reused.outcomes == result.outcomes
    assert inspect_integrity(store, provider).supporting_outcomes == (failed,)

    complete = _rows_update(
        provider, _rows([_START], [3.0]), _coverage("2020-01-01", "2020-01-31", datetime(2026, 9, 4, tzinfo=UTC))
    )
    full_inventory = new_inventory.model_copy(
        update={
            "snapshot_id": "recovered-month",
            "window": failed.window,
            "evidence": ("retrieval-outcome:" + complete.outcomes[0].outcome_id,),
        }
    )
    final = accumulate(
        store, provider, StoreUpdate(complete.series, (full_inventory,), complete.outcomes, complete.replacements)
    )
    assert final.outcomes == complete.outcomes
    assert final.inventories == (full_inventory,)
    assert final.issues == ()
    assert inspect_integrity(store, provider).supporting_outcomes == ()
    assert not any(call.get("call_id") == "failed-call" for call in final.source_calls)


def test_support_only_outcome_never_becomes_an_active_diagnosis_and_releases_with_inventory():
    failed = _outcome("historical-failure", status=OutcomeStatus.FAILED)
    inventory = InventorySnapshot(
        snapshot_id="held",
        scope=SeriesScope(station_ids=("a",)),
        members=(),
        completeness=InventoryCompleteness.INCOMPLETE,
        reason="Historical acquisition incomplete",
        access="daily",
        origin="response",
        evidence=("retrieval-outcome:historical-failure",),
    )
    current = compact_evidence(
        (), (), (inventory,), (), ({"call_id": failed.outcome_id},), supporting_outcomes=(failed,)
    )
    assert current.outcomes == ()
    assert current.issues == ()
    assert current.supporting_outcomes == (failed,)
    assert current.source_calls == ({"call_id": failed.outcome_id},)
    complete = inventory.model_copy(
        update={
            "snapshot_id": "complete",
            "completeness": InventoryCompleteness.COMPLETE,
            "reason": None,
            "evidence": ("new independent acquired inventory",),
        }
    )
    compacted = compact_evidence((), (), (inventory, complete), (), current.source_calls, supporting_outcomes=(failed,))
    assert compacted.supporting_outcomes == ()
    assert compacted.source_calls == ()


def test_conflicting_support_and_active_acquisition_id_refuses():
    import pytest

    from rivretrieve._internal.issues import FatalContractError

    original = _outcome("identity")
    changed = original.model_copy(update={"retrieved_at": original.retrieved_at + timedelta(days=1)})
    with pytest.raises(FatalContractError, match="Conflicting current"):
        compact_evidence((), (changed,), (), (), (), supporting_outcomes=(original,))


def test_simultaneous_same_status_diagnoses_survive_until_next_acquisition():
    first = _outcome("first-call", status=OutcomeStatus.FAILED).model_copy(
        update={"reason": "First independent failure"}
    )
    second = _outcome("second-call", status=OutcomeStatus.FAILED).model_copy(
        update={"reason": "Second independent failure"}
    )
    together = compact_evidence(
        (),
        (first, second),
        (),
        (_issue(first), _issue(second)),
        ({"call_id": first.outcome_id}, {"call_id": second.outcome_id}),
        new_outcome_ids=frozenset((first.outcome_id, second.outcome_id)),
    )
    assert together.outcomes == (first, second)
    assert together.issues == (_issue(first), _issue(second))
    latest = _outcome("latest", status=OutcomeStatus.FAILED)
    refreshed = compact_evidence(
        (),
        (*together.outcomes, latest),
        (),
        (*together.issues, _issue(latest)),
        (*together.source_calls, {"call_id": latest.outcome_id}),
        new_outcome_ids=frozenset((latest.outcome_id,)),
    )
    assert refreshed.outcomes == (latest,)
    assert refreshed.issues == (_issue(latest),)


def test_anonymous_persisted_call_is_refused_rather_than_archived_forever():
    import pytest

    from rivretrieve._internal.issues import FatalContractError

    with pytest.raises(FatalContractError, match="explicit call or acquisition identity"):
        compact_evidence((), (), (), (), ({"url": "https://example.invalid/no-acquisition-link"},))


def test_complete_inventory_does_not_resolve_observation_failure_sharing_its_prerequisite():
    metadata = _outcome("metadata", status=OutcomeStatus.FAILED, facts=(), series=None).model_copy(
        update={"status": OutcomeStatus.UNRESOLVED, "calls": ("census",)}
    )
    observation = _outcome("observations", status=OutcomeStatus.FAILED).model_copy(
        update={"status": OutcomeStatus.UNRESOLVED, "calls": ("census",)}
    )
    metadata_issue = _issue(metadata).model_copy(update={"code": "source.inventory_unresolved"})
    observation_issue = _issue(observation)
    old = InventorySnapshot(
        snapshot_id="old",
        scope=SeriesScope(station_ids=("a",), product_ids=("q",)),
        members=("s",),
        member_facts=(("s", ("f",)),),
        completeness=InventoryCompleteness.INCOMPLETE,
        reason=metadata.reason,
        access="daily",
        origin="response",
        evidence=("source-call:census",),
        window=metadata.window,
    )
    new = old.model_copy(
        update={
            "snapshot_id": "new",
            "completeness": InventoryCompleteness.COMPLETE,
            "reason": None,
            "evidence": ("source-call:new-census",),
        }
    )
    current = compact_evidence(
        (),
        (metadata, observation),
        (old, new),
        (metadata_issue, observation_issue),
        ({"call_id": "census"}, {"call_id": "new-census"}),
        new_inventory_ids=frozenset(("new",)),
    )
    assert current.outcomes == (observation,)
    assert current.issues == (observation_issue,)
    held_only = compact_evidence(
        (), (metadata,), (old, new), (metadata_issue,), ({"call_id": "census"}, {"call_id": "new-census"})
    )
    assert held_only.outcomes == (metadata,)


def test_sibling_complete_inventory_cannot_erase_new_inventory_failure():
    metadata = _outcome("metadata", status=OutcomeStatus.FAILED, facts=(), series=None).model_copy(
        update={"status": OutcomeStatus.UNRESOLVED, "calls": ("census",)}
    )
    issue = _issue(metadata).model_copy(update={"code": "source.inventory_unresolved"})
    old = InventorySnapshot(
        snapshot_id="old",
        scope=SeriesScope(station_ids=("a",), product_ids=("q",)),
        members=("s",),
        member_facts=(("s", ("f",)),),
        completeness=InventoryCompleteness.INCOMPLETE,
        reason=metadata.reason,
        access="daily",
        origin="response",
        evidence=("source-call:census",),
        window=metadata.window,
    )
    new = old.model_copy(
        update={
            "snapshot_id": "new",
            "completeness": InventoryCompleteness.COMPLETE,
            "reason": None,
            "evidence": ("source-call:new-census",),
        }
    )
    current = compact_evidence(
        (),
        (metadata,),
        (old, new),
        (issue,),
        ({"call_id": "census"}, {"call_id": "new-census"}),
        new_inventory_ids=frozenset(("new",)),
        new_outcome_ids=frozenset((metadata.outcome_id,)),
    )
    assert current.outcomes == (metadata,)
    assert current.issues == (issue,)


def test_acquisition_linked_source_notes_follow_retained_support_without_interpreting_codes():
    old, fresh = _outcome("old"), _outcome("fresh")
    old_note = Issue(
        severity="info",
        code="source.quality",
        message="Published code A",
        details={"acquisition_ids": ("old",), "source_quality_code": "A"},
    )
    fresh_note = old_note.model_copy(
        update={"message": "Published code B", "details": {"acquisition_ids": ("fresh",), "source_quality_code": "B"}}
    )
    calls = ({"call_id": "old"}, {"call_id": "fresh"})
    current = compact_evidence((_cover(fresh),), (old, fresh), (), (old_note, fresh_note), calls)
    assert current.issues == (fresh_note,)
    assert current.source_calls == calls[1:]
    from dataclasses import replace

    held_part = replace(_cover(old), interval=RequestedInterval(_START, datetime(2020, 1, 14)))
    new_part = replace(_cover(fresh), interval=RequestedInterval(datetime(2020, 1, 15), _END))
    partial = compact_evidence((held_part, new_part), (old, fresh), (), (old_note, fresh_note), calls)
    assert partial.issues == (old_note, fresh_note)


def test_support_only_failure_issue_never_reactivates_through_retained_call():
    failed = _outcome("old-failure", status=OutcomeStatus.FAILED)
    inventory = InventorySnapshot(
        snapshot_id="inventory",
        scope=SeriesScope(),
        members=(),
        completeness=InventoryCompleteness.INCOMPLETE,
        reason="Acquisition support",
        access="daily",
        origin="response",
        evidence=("retrieval-outcome:old-failure",),
    )
    current = compact_evidence(
        (), (), (inventory,), (_issue(failed),), ({"call_id": "old-failure"},), supporting_outcomes=(failed,)
    )
    assert current.supporting_outcomes == (failed,)
    assert current.issues == ()


def test_acquisition_notes_keep_active_fragments_once_and_never_support_only():
    failed = _outcome("failed", status=OutcomeStatus.FAILED)
    recovered = _outcome("recovered", start=datetime(2020, 1, 10), end=datetime(2020, 1, 20))
    issue = Issue(
        severity="info",
        code="source.quality",
        message="Uninterpreted source vocabulary",
        details={"acquisition_ids": (failed.outcome_id,), "source_code": "raw"},
    )
    current = compact_evidence(
        (_cover(recovered),), (failed, recovered), (), (issue,), ({"call_id": "failed"}, {"call_id": "recovered"})
    )
    fragments = tuple(item.outcome_id for item in current.outcomes if item.status == OutcomeStatus.FAILED)
    assert len(fragments) == 2
    assert len(current.issues) == 1
    assert current.issues[0].details == {"acquisition_ids": (failed.outcome_id,), "source_code": "raw"}
    inventory = InventorySnapshot(
        snapshot_id="history",
        scope=SeriesScope(),
        members=(),
        completeness=InventoryCompleteness.INCOMPLETE,
        reason="Original acquisition",
        access="daily",
        origin="response",
        evidence=("retrieval-outcome:failed",),
    )
    historical = compact_evidence(
        (), (), (inventory,), (issue,), ({"call_id": "failed"},), supporting_outcomes=(failed,)
    )
    assert historical.issues == ()


def test_issue_acquisition_links_follow_retry_aliases_but_not_support_only():
    outcome = _outcome("final-attempt")
    note = Issue(
        severity="info",
        code="source.quality",
        message="Published vocabulary",
        details={"acquisition_ids": ("first-attempt", "unrelated")},
    )
    calls = (
        {"call_id": "first-attempt", "acquisition_id": "payload"},
        {"call_id": "final-attempt", "acquisition_id": "payload"},
        {"call_id": "unrelated"},
    )
    current = compact_evidence((_cover(outcome),), (outcome,), (), (note,), calls)
    assert current.issues[0].details["acquisition_ids"] == ("first-attempt",)
    assert current.source_calls == calls[:2]


@pytest.mark.parametrize("historical_is_active", [True, False])
def test_projection_closes_intact_inventory_dependencies_without_activating_support(historical_is_active):
    from rivretrieve._internal.store.authority import CurrentEvidence, project_evidence

    active = _outcome("success")
    historical = _outcome("historical", status=OutcomeStatus.FAILED).model_copy(update={"calls": ("last-attempt",)})
    unrelated = _outcome("unrelated", series="other")
    original = InventorySnapshot(
        snapshot_id="original",
        scope=SeriesScope(station_ids=("a",)),
        members=(),
        completeness=InventoryCompleteness.INCOMPLETE,
        reason="Original census was incomplete",
        access="daily",
        origin="response",
        evidence=("retrieval-outcome:historical",),
    )
    empty = original.model_copy(
        update={
            "snapshot_id": "complete-empty",
            "completeness": InventoryCompleteness.COMPLETE,
            "reason": None,
            "evidence": ("source-inventory:original", "source-call:inventory-call"),
        }
    )
    unrelated_inventory = empty.model_copy(update={"snapshot_id": "unrelated", "evidence": ("authored",)})
    calls = (
        {"acquisition_id": "historical-payload", "url": "https://example.test/auth"},
        {"call_id": "first-attempt", "acquisition_id": "historical-payload"},
        {"call_id": "last-attempt", "acquisition_id": "historical-payload"},
        {"call_id": "inventory-call"},
        {"call_id": "success"},
        {"call_id": "unrelated"},
    )
    note = Issue(
        severity="info",
        code="source.note",
        message="Source count",
        details={"count": 7, "acquisition_ids": ("success",)},
    )
    historical_note = note.model_copy(update={"details": {"count": 9, "acquisition_ids": ("first-attempt",)}})
    unbound = Issue(severity="info", code="source.terms", message="Terms unknown")
    evidence = CurrentEvidence(
        (active, historical, unrelated) if historical_is_active else (active, unrelated),
        (original, empty, unrelated_inventory),
        (_issue(historical), historical_note, note, unbound),
        calls,
        () if historical_is_active else (historical,),
    )
    selected = project_evidence(
        evidence, outcome_ids=frozenset({"success"}), inventory_ids=frozenset({"complete-empty"})
    )
    assert selected.outcomes == (active,)
    assert selected.supporting_outcomes == (historical,)
    assert selected.inventories == (original, empty)
    assert selected.source_calls == calls[:5]
    assert selected.issues == (note, unbound)
    assert empty.members == ()


@pytest.mark.parametrize("reference", ["source-inventory:missing", "retrieval-outcome:missing", "source-call:missing"])
def test_projection_refuses_missing_inventory_dependencies(reference):
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.store.authority import CurrentEvidence, project_evidence

    inventory = InventorySnapshot(
        snapshot_id="selected",
        scope=SeriesScope(),
        members=(),
        completeness=InventoryCompleteness.COMPLETE,
        access="daily",
        origin="response",
        evidence=(reference,),
    )
    with pytest.raises(FatalContractError, match="unknown"):
        project_evidence(
            CurrentEvidence((), (inventory,), (), ()), outcome_ids=frozenset(), inventory_ids=frozenset({"selected"})
        )


@pytest.mark.parametrize("replacement", [False, True])
def test_directed_prerequisites_follow_only_surviving_acquisitions(replacement):
    old, new = _outcome("dat-old"), _outcome("dat-new")
    calls = (
        {"call_id": "html-old"},
        {"call_id": "dat-old", "prerequisite_acquisition_ids": ("html-old",)},
        {"call_id": "unrelated", "prerequisite_acquisition_ids": ("html-old",)},
        {"call_id": "html-new"},
        {"call_id": "dat-new", "prerequisite_acquisition_ids": ("html-new",)},
        {"call_id": "html-unrelated"},
        {"call_id": "dat-unrelated", "prerequisite_acquisition_ids": ("html-unrelated",)},
    )
    calls = tuple({**call, "url": "https://example.test/shared"} for call in calls)
    coverage = (_cover(new),) if replacement else (_cover(old), _cover(new))
    current = compact_evidence(coverage, (old, new), (), (), calls)
    expected = ("html-new", "dat-new") if replacement else ("html-old", "dat-old", "html-new", "dat-new")
    assert tuple(call["call_id"] for call in current.source_calls) == expected


def test_support_call_does_not_revive_superseded_acquisition_issue():
    old, new = _outcome("old", status=OutcomeStatus.FAILED), _outcome("new")
    issue = Issue(
        severity="warning", code="source.test", message="old support warning", details={"acquisition_ids": ("old",)}
    )
    calls = ({"call_id": "old"}, {"call_id": "new", "prerequisite_acquisition_ids": ("old",)})
    current = compact_evidence((_cover(new),), (old, new), (), (_issue(old), issue), calls)
    assert current.source_calls == calls
    assert current.outcomes == (new,)
    assert current.issues == ()


@pytest.mark.parametrize("dependencies", [("missing",), ("dat",), ("html", "html"), ("",), "html", ["html"]])
def test_invalid_prerequisite_references_are_fatal_even_when_unretained(dependencies):
    from rivretrieve._internal.issues import FatalContractError

    with pytest.raises(FatalContractError, match="[Pp]rerequisite"):
        compact_evidence(
            (),
            (),
            (),
            (),
            (
                {"call_id": "html"},
                {"call_id": "dat", "prerequisite_acquisition_ids": dependencies},
            ),
        )


def test_cyclic_acquisition_prerequisites_are_fatal():
    from rivretrieve._internal.issues import FatalContractError

    with pytest.raises(FatalContractError, match="[Pp]rerequisite"):
        compact_evidence(
            (),
            (),
            (),
            (),
            (
                {"call_id": "a", "prerequisite_acquisition_ids": ("b",)},
                {"call_id": "b", "prerequisite_acquisition_ids": ("a",)},
            ),
        )


def test_prerequisite_acquisition_retains_retry_and_credential_aliases_without_siblings():
    outcome = _outcome("dat-attempt")
    calls = (
        {"acquisition_id": "html", "response_disposition": "withheld"},
        {"call_id": "html-retry", "acquisition_id": "html"},
        {"call_id": "html-success", "acquisition_id": "html"},
        {"call_id": "dat-attempt", "acquisition_id": "dat", "prerequisite_acquisition_ids": ("html",)},
        {"call_id": "other-dat", "prerequisite_acquisition_ids": ("html",)},
    )
    current = compact_evidence((_cover(outcome),), (outcome,), (), (), calls)
    assert current.source_calls == calls[:-1]


def test_retry_alias_cannot_stand_in_for_a_prerequisite_acquisition_identity():
    from rivretrieve._internal.issues import FatalContractError

    with pytest.raises(FatalContractError, match="unknown acquisition"):
        compact_evidence(
            (),
            (),
            (),
            (),
            (
                {"call_id": "html-attempt", "acquisition_id": "html"},
                {"call_id": "dat", "prerequisite_acquisition_ids": ("html-attempt",)},
            ),
        )


def test_source_call_support_is_transitive_and_does_not_modify_active_roots():
    from rivretrieve._internal.acquisition_dependencies import source_call_support

    calls = (
        {"call_id": "entry"},
        {"call_id": "html", "prerequisite_acquisition_ids": ("entry",)},
        {"call_id": "attempt", "acquisition_id": "dat", "prerequisite_acquisition_ids": ("html",)},
        {"call_id": "unrelated", "prerequisite_acquisition_ids": ("html",)},
    )
    roots = {"attempt"}
    assert source_call_support(calls, roots) == {"attempt", "dat", "html", "entry"}
    assert roots == {"attempt"}


def test_request_projection_retains_directed_support_without_activating_its_diagnostics():
    from rivretrieve._internal.store.authority import CurrentEvidence, project_evidence

    active = _outcome("dat-attempt")
    prerequisite = _outcome("html-retry", status=OutcomeStatus.FAILED)
    calls = (
        {"call_id": "entry"},
        {"acquisition_id": "html", "response_disposition": "withheld"},
        {"call_id": "html-retry", "acquisition_id": "html", "prerequisite_acquisition_ids": ("entry",)},
        {"call_id": "html-success", "acquisition_id": "html", "prerequisite_acquisition_ids": ("entry",)},
        {"call_id": "dat-attempt", "acquisition_id": "dat", "prerequisite_acquisition_ids": ("html",)},
        {"call_id": "sibling", "prerequisite_acquisition_ids": ("html",)},
    )
    note = Issue(
        severity="warning",
        code="source.test",
        message="prerequisite diagnosis",
        details={"acquisition_ids": ("html-retry",)},
    )
    evidence = CurrentEvidence((prerequisite, active), (), (_issue(prerequisite), note), calls)
    projected = project_evidence(evidence, outcome_ids=frozenset({active.outcome_id}), inventory_ids=frozenset())
    assert projected.outcomes == (active,)
    assert projected.supporting_outcomes == ()
    assert projected.issues == ()
    assert projected.source_calls == calls[:-1]


def _build_recovery_stages(spec, *, with_lookup: bool):
    import json
    from dataclasses import replace

    from rivretrieve._internal.engine import RowsSchema, SourceCallOrigin, UnknownOriginFact
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.request_planning import (
        FailedSourceRequest,
        LookupFailureOutcome,
        LookupFailureResult,
        ObservationPlan,
        PlannedLookup,
        ResolvedLookup,
        failure_targets_for_consumers,
    )
    from rivretrieve._internal.source_series import ParsedSeries, stable_id
    from rivretrieve._internal.transport import HttpMethod, TransportRequest
    from tests._synthetic import SyntheticRequestPlanner, build_live_stages

    base = build_live_stages(spec)

    class _RecoveryPlanner(SyntheticRequestPlanner):
        def plan_lookups(self, needs, config):
            if not with_lookup:
                return ()
            lookups = []
            for need in needs:
                scope = SeriesScope(
                    provider_ids=(spec.provider_id,),
                    station_ids=(need.station,),
                    product_ids=(str(need.product),),
                )
                req_window = SeriesWindow(
                    start=datetime.fromisoformat(need.fetch_window.start.isoformat()),
                    end=datetime.fromisoformat(need.fetch_window.end.isoformat()),
                )

                def _on_response(response, consumers, acquisition_id, cfg):
                    del response, consumers, cfg
                    return ResolvedLookup(value="present", acquisition_id=acquisition_id)

                def _on_failure(
                    failure,
                    request,
                    consumers,
                    call_id,
                    acquisition_id,
                    _need=need,
                    _scope=scope,
                    _window=req_window,
                ):
                    del call_id
                    status = getattr(failure, "status_code", None)
                    if status == 404:
                        unknown = UnknownOriginFact()
                        resp = getattr(failure, "response", None)
                        retrieved_at = resp.retrieved_at if resp is not None else unknown
                        origin = SourceCallOrigin(
                            request.url,
                            dict(request.params or {}),
                            404,
                            retrieved_at,
                            unknown,
                            unknown,
                            unknown,
                            acquisition_id=acquisition_id,
                        )
                        snapshot = InventorySnapshot(
                            snapshot_id=stable_id(spec.provider_id, _need.station, str(_need.product), acquisition_id),
                            scope=_scope,
                            members=(),
                            completeness=InventoryCompleteness.COMPLETE,
                            access="measure",
                            origin="response",
                            acquired_at=resp.retrieved_at if resp is not None else None,
                            window=_window,
                            evidence=(f"source-call:{acquisition_id}",),
                        )
                        outcome = RetrievalOutcome(
                            outcome_id=stable_id(acquisition_id, _need.station, str(_need.product), "no_match"),
                            series_id=None,
                            station_id=_need.station,
                            product_id=str(_need.product),
                            window=_window,
                            status=OutcomeStatus.NO_MATCH,
                            reason="Measure not found",
                            calls=(acquisition_id,),
                            retrieved_at=resp.retrieved_at if resp is not None else None,
                        )
                        issue = Issue(
                            severity="info",
                            code="source.no_match",
                            message="Measure not found",
                            provider_id=ProviderId(spec.provider_id),
                            details={"station_id": _need.station, "product_id": str(_need.product)},
                        )
                        return LookupFailureOutcome(
                            inventories=(snapshot,),
                            outcomes=(outcome,),
                            issues=(issue,),
                            calls=(origin,),
                        )
                    return tuple(
                        FailedSourceRequest(
                            stable_id(acquisition_id, target.station_id, target.product_id, target.series_id),
                            target,
                            _window,
                            request,
                            failure,
                            call_id=acquisition_id,
                        )
                        for target in failure_targets_for_consumers(consumers)
                    )

                lookups.append(
                    PlannedLookup(
                        key=("measure", need.station, need.product),
                        consumers=(need,),
                        request=TransportRequest(
                            HttpMethod.GET,
                            "https://example.test/measure",
                            {"station_id": need.station, "product_id": str(need.product)},
                        ),
                        source_coordinates=config.products[need.product].coordinates,
                        fetch_window=need.fetch_window,
                        service_id=self._service_id,
                        on_response=_on_response,
                        on_failure=_on_failure,
                    )
                )
            return tuple(lookups)

        def plan_observations(self, needs, lookups, config):
            prereq_by_pair: dict[tuple[str, object], tuple[str, ...]] = {}
            if with_lookup:
                present = []
                for need in needs:
                    lookup = lookups.get((("measure", need.station, need.product), need.station, need.product))
                    if isinstance(lookup, LookupFailureResult):
                        continue
                    if isinstance(lookup, ResolvedLookup):
                        if lookup.value == "absent":
                            continue
                        prereq_by_pair[(need.station, need.product)] = (lookup.acquisition_id,)
                    present.append(need)
                if not present:
                    return ObservationPlan()
                active_needs = tuple(present)
            else:
                active_needs = needs
            plan = super().plan_observations(active_needs, lookups, config)
            by_pair = {(n.station, n.product): n for n in active_needs}
            requests = []
            for req in plan.requests:
                updated = []
                prereqs: list[str] = list(req.prerequisite_acquisition_ids)
                for consumer in req.consumers:
                    for pid in prereq_by_pair.get((consumer.station, consumer.product), ()):
                        if pid not in prereqs:
                            prereqs.append(pid)
                    orig = by_pair.get((consumer.station, consumer.product))
                    if (
                        orig is not None
                        and orig.scope.restriction is RestrictionKind.EXPLICIT
                        and len(orig.scope.series_ids) == 1
                        and not orig.scope.variants
                    ):
                        updated.append(
                            replace(
                                consumer,
                                scope=orig.scope.model_copy(
                                    update={
                                        "station_ids": (consumer.station,),
                                        "product_ids": (str(consumer.product),),
                                    }
                                ),
                            )
                        )
                    else:
                        updated.append(consumer)
                requests.append(replace(req, consumers=tuple(updated), prerequisite_acquisition_ids=tuple(prereqs)))
            return ObservationPlan(requests=tuple(requests), finalize=plan.finalize)

    def _tolerant_parse(payload, config):
        import polars as pl

        station, product = payload.station_products[0]
        window = SeriesWindow(
            start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
            end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
            axis=payload.acquisition_axis,
        )
        retrieved_at = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
        explicit_series = (
            payload.known_series[0]
            if payload.scope is not None
            and payload.scope.restriction is RestrictionKind.EXPLICIT
            and len(payload.known_series) == 1
            else None
        )
        try:
            doc = json.loads(payload.content.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            outcome = RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, station, str(product), "malformed"),
                series_id=explicit_series.series_id if explicit_series is not None else None,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.FAILED,
                reason="Malformed publisher response body",
                calls=(payload.acquisition_id,),
                retrieved_at=retrieved_at,
            )
            issue = Issue(
                severity="error",
                code="source.unsupported_structure",
                message="Malformed publisher response body",
                provider_id=ProviderId(spec.provider_id),
                details={"station_id": station, "product_id": str(product)},
            )
            return ParsedSeries(
                rows=pl.DataFrame(schema=RowsSchema.polars_schema),
                series=(explicit_series,) if explicit_series is not None else (),
                inventories=(),
                outcomes=(outcome,),
                issues=(issue,),
            )
        if isinstance(doc, dict) and doc.get("truncated"):
            outcome = RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, station, str(product), "truncated"),
                series_id=None,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.FAILED,
                reason="Publisher row limit reached",
                calls=(payload.acquisition_id,),
                retrieved_at=retrieved_at,
            )
            issue = Issue(
                severity="error",
                code="source.acquisition_incomplete",
                message="Publisher row limit reached",
                provider_id=ProviderId(spec.provider_id),
                details={"station_id": station, "product_id": str(product)},
            )
            return ParsedSeries(
                rows=pl.DataFrame(schema=RowsSchema.polars_schema),
                series=(),
                inventories=(),
                outcomes=(outcome,),
                issues=(issue,),
            )
        return base.parse(payload, config)

    return replace(
        base,
        request_planner=_RecoveryPlanner(spec, service_id=f"{spec.provider_id}.api"),
        parse=_tolerant_parse,
    )


def test_public_lookup_provider_cached_http_failure_recovers_cleanly(tmp_path, monkeypatch, synthetic_provider):
    import json

    import rivretrieve as rr
    from tests._synthetic import (
        ScriptedTransport,
        SyntheticCatalogueSpec,
        SyntheticObservationRow,
        SyntheticStationSpec,
        daily_discharge_product,
        http_failure,
        json_response,
        synthetic_json_document,
        synthetic_series_payload,
    )

    spec = SyntheticCatalogueSpec(
        provider_id="zz_lookup_rec",
        name="Synthetic Lookup Recovery Agency",
        license_text="Open synthetic test license",
        citation_text="Synthetic test citation",
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
        products=(daily_discharge_product(source_unit="m3/s", time_zone="+00:00", published_id="Q"),),
    )
    state = {"readings_status": 400, "measure_status": 200}

    def _handle(request):
        if request.url.endswith("/measure"):
            if state["measure_status"] == 400:
                return http_failure(request, status_code=400)
            if state["measure_status"] == 404:
                return json_response({"error": "not found"}, request, status_code=404)
            return json_response({"items": [{"id": "Q"}]}, request, status_code=200)
        if state["readings_status"] == 400:
            return http_failure(request, status_code=400)
        return synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id="Q",
                    variant="Q",
                    observations=[SyntheticObservationRow(time=datetime(2024, 5, 2), value=2.5, time_zone="+00:00")],
                )
            ]
        )

    transport = ScriptedTransport(_handle)
    mounted = synthetic_provider.mount_live(
        spec,
        stages=_build_recovery_stages(spec, with_lookup=True),
        transport=transport,
    )
    selection = rr.find(
        provider=str(mounted.provider_id),
        station="S1",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )

    failed = rr.fetch(selection, start="2024-05-01", end="2024-05-03", cache="reuse", on_issue="ignore")
    assert [item.status for item in failed.outcomes] == [OutcomeStatus.FAILED]
    assert [issue.code for issue in failed.issues] == ["source.request_failed"]

    state["readings_status"] = 200
    recovered = rr.fetch(selection, start="2024-05-01", end="2024-05-03", cache="reuse", on_issue="raise")
    assert recovered.data["value"].to_list() == [2.5]
    assert [item.status for item in recovered.outcomes] == [OutcomeStatus.SUCCESS]
    assert recovered.issues == ()

    transport.calls.clear()
    reused = rr.fetch(selection, start="2024-05-01", end="2024-05-03", cache="reuse", on_issue="raise")
    assert transport.calls == []
    assert reused.data["value"].to_list() == [2.5]
    assert [item.status for item in reused.outcomes] == [OutcomeStatus.SUCCESS]
    assert reused.issues == ()

    refreshed = rr.fetch(selection, start="2024-05-01", end="2024-05-03", cache="refresh", on_issue="raise")
    assert refreshed.data["value"].to_list() == [2.5]
    assert [item.status for item in refreshed.outcomes] == [OutcomeStatus.SUCCESS]
    assert refreshed.issues == ()

    document = json.loads((mounted.store_root / "manifest.json").read_text())
    assert [item["status"] for item in document["outcomes"]] == ["success"]
    assert document["issues"] == []
    assert not any(call.get("status_code") == 400 for call in document["source_calls"])

    absence_dir = tmp_path / "absence"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(absence_dir))
    state["measure_status"] = 400
    failed_measure = rr.fetch(selection, start="2024-05-01", end="2024-05-03", cache="reuse", on_issue="ignore")
    assert [item.status for item in failed_measure.outcomes] == [OutcomeStatus.FAILED]
    assert [issue.code for issue in failed_measure.issues] == ["source.request_failed"]

    state["measure_status"] = 404
    absent = rr.fetch(selection, start="2024-05-01", end="2024-05-03", cache="reuse", on_issue="ignore")
    assert [item.status for item in absent.outcomes] == [OutcomeStatus.NO_MATCH]
    assert [issue.code for issue in absent.issues] == ["source.no_match"]
    absence_manifest = json.loads((absence_dir / f"{spec.provider_id}/store/manifest.json").read_text())
    assert [item["status"] for item in absence_manifest["outcomes"]] == ["no_match"]
    assert not any(issue["code"] == "source.request_failed" for issue in absence_manifest["issues"])
    assert not any(call.get("status_code") == 400 for call in absence_manifest["source_calls"])


def test_public_direct_provider_cached_http_failure_recovers_cleanly(synthetic_provider):
    import json

    import rivretrieve as rr
    from tests._synthetic import (
        ScriptedTransport,
        SyntheticCatalogueSpec,
        SyntheticObservationRow,
        SyntheticStationSpec,
        daily_discharge_product,
        http_failure,
        synthetic_json_document,
        synthetic_series_payload,
    )

    spec = SyntheticCatalogueSpec(
        provider_id="zz_direct_rec",
        name="Synthetic Direct Recovery Agency",
        license_text="Open synthetic test license",
        citation_text="Synthetic test citation",
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
        products=(
            daily_discharge_product(product_id="gdf", source_unit="m3/s", time_zone="+00:00", published_id="gdf"),
        ),
    )
    state = {"fail": True}

    def _handle(request):
        if state["fail"]:
            return http_failure(request, status_code=400)
        return synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="gdf",
                    published_id="gdf",
                    variant="gdf",
                    observations=[SyntheticObservationRow(time=datetime(2020, 1, 2), value=12.5, time_zone="+00:00")],
                )
            ]
        )

    transport = ScriptedTransport(_handle)
    mounted = synthetic_provider.mount_live(
        spec,
        stages=_build_recovery_stages(spec, with_lookup=False),
        transport=transport,
    )
    selection = rr.pick(rr.find(provider=str(mounted.provider_id), station="S1"), variant="gdf")

    failed = rr.fetch(selection, start="2020-01-01", end="2020-01-05", cache="reuse", on_issue="ignore")
    assert [item.status for item in failed.outcomes] == [OutcomeStatus.FAILED]
    assert [issue.code for issue in failed.issues] == ["source.request_failed"]

    state["fail"] = False
    recovered = rr.fetch(selection, start="2020-01-01", end="2020-01-05", cache="reuse", on_issue="raise")
    assert recovered.data["value"].to_list() == [12.5]
    assert [item.status for item in recovered.outcomes] == [OutcomeStatus.SUCCESS]
    assert recovered.issues == ()

    transport.calls.clear()
    reused = rr.fetch(selection, start="2020-01-01", end="2020-01-05", cache="reuse", on_issue="raise")
    assert transport.calls == []
    assert reused.data["value"].to_list() == [12.5]
    assert [item.status for item in reused.outcomes] == [OutcomeStatus.SUCCESS]
    assert reused.issues == ()

    refreshed = rr.fetch(selection, start="2020-01-01", end="2020-01-05", cache="refresh", on_issue="raise")
    assert refreshed.data["value"].to_list() == [12.5]
    assert [item.status for item in refreshed.outcomes] == [OutcomeStatus.SUCCESS]
    assert refreshed.issues == ()

    document = json.loads((mounted.store_root / "manifest.json").read_text())
    assert [item["status"] for item in document["outcomes"]] == ["success"]
    assert document["issues"] == []
    assert not any(call.get("status_code") == 400 for call in document["source_calls"])


@pytest.mark.parametrize("provider_mode", ["with_lookup", "direct"])
@pytest.mark.parametrize("selection_kind", ["filtered", "explicit"])
def test_public_malformed_body_recovery_across_filtered_and_explicit_selections(
    provider_mode, selection_kind, synthetic_provider
):
    import json

    import rivretrieve as rr
    from tests._synthetic import (
        ScriptedTransport,
        SyntheticCatalogueSpec,
        SyntheticObservationRow,
        SyntheticStationSpec,
        daily_discharge_product,
        json_response,
        synthetic_json_document,
        synthetic_series_payload,
    )

    state = {"malformed": True}
    if provider_mode == "with_lookup":
        spec = SyntheticCatalogueSpec(
            provider_id="zz_malformed_lookup",
            name="Synthetic Malformed Lookup Agency",
            license_text="Open synthetic test license",
            citation_text="Synthetic test citation",
            stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
            products=(daily_discharge_product(source_unit="m3/s", time_zone="+00:00", published_id="Q"),),
        )

        def _handle(request):
            if request.url.endswith("/measure"):
                return json_response({"items": [{"id": "Q"}]}, request, status_code=200)
            if state["malformed"]:
                return json_response(b"<html>bad</html>", request, status_code=200, content_type="text/html")
            return synthetic_json_document(
                [
                    synthetic_series_payload(
                        station_id="S1",
                        product_id="discharge_daily_mean",
                        published_id="Q",
                        variant="Q",
                        observations=[
                            SyntheticObservationRow(time=datetime(2024, 5, 2), value=3.25, time_zone="+00:00")
                        ],
                    )
                ]
            )

        mounted = synthetic_provider.mount_live(
            spec,
            stages=_build_recovery_stages(spec, with_lookup=True),
            transport=ScriptedTransport(_handle),
        )
        filtered = rr.find(
            provider=str(mounted.provider_id), station="S1", quantity="discharge", frequency="P1D", statistic="mean"
        )
        selection = (
            filtered if selection_kind == "filtered" else rr.pick(filtered, series_id=filtered.series[0].series_id)
        )
        start, end = "2024-05-01", "2024-05-03"
        expected_values = [3.25]
    else:
        spec = SyntheticCatalogueSpec(
            provider_id="zz_malformed_direct",
            name="Synthetic Malformed Direct Agency",
            license_text="Open synthetic test license",
            citation_text="Synthetic test citation",
            stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
            products=(
                daily_discharge_product(
                    product_id="gdf",
                    source_unit="m3/s",
                    time_zone="+00:00",
                    published_id="gdf",
                    native_coordinate="gdf",
                ),
                daily_discharge_product(
                    product_id="ndf",
                    source_unit="m3/s",
                    time_zone="+00:00",
                    published_id="ndf",
                    native_coordinate="ndf",
                ),
            ),
        )

        def _handle(request):
            product = str((request.params or {})["product_id"])
            if state["malformed"]:
                return json_response(b"", request, status_code=200, content_type="application/json")
            value = 10.5 if product == "gdf" else 11.2
            return synthetic_json_document(
                [
                    synthetic_series_payload(
                        station_id="S1",
                        product_id=product,
                        published_id=product,
                        variant=product,
                        observations=[
                            SyntheticObservationRow(time=datetime(2020, 1, 2), value=value, time_zone="+00:00")
                        ],
                    )
                ]
            )

        mounted = synthetic_provider.mount_live(
            spec,
            stages=_build_recovery_stages(spec, with_lookup=False),
            transport=ScriptedTransport(_handle),
        )
        filtered = rr.find(
            provider=str(mounted.provider_id), station="S1", quantity="discharge", frequency="P1D", statistic="mean"
        )
        if selection_kind == "filtered":
            selection = filtered
            expected_values = [10.5, 11.2]
        else:
            gdf_id = next(item.series_id for item in filtered.series if item.product_id == "gdf")
            selection = rr.pick(filtered, series_id=gdf_id)
            expected_values = [10.5]
        start, end = "2020-01-01", "2020-01-05"

    failed = rr.fetch(selection, start=start, end=end, cache="reuse", on_issue="ignore")
    assert any(item.status is OutcomeStatus.FAILED for item in failed.outcomes)
    assert any(issue.code == "source.unsupported_structure" for issue in failed.issues)

    state["malformed"] = False
    recovered = rr.fetch(selection, start=start, end=end, cache="reuse", on_issue="raise")
    assert sorted(recovered.data["value"].to_list()) == expected_values
    assert all(item.status is OutcomeStatus.SUCCESS for item in recovered.outcomes)
    assert recovered.issues == ()

    reused = rr.fetch(selection, start=start, end=end, cache="reuse", on_issue="raise")
    assert sorted(reused.data["value"].to_list()) == expected_values
    assert all(item.status is OutcomeStatus.SUCCESS for item in reused.outcomes)
    assert reused.issues == ()

    document = json.loads((mounted.store_root / "manifest.json").read_text())
    assert all(item["status"] == "success" for item in document["outcomes"])
    assert len(document["outcomes"]) == len(expected_values)
    assert document["issues"] == []
    if provider_mode == "with_lookup":
        assert not any(call.get("content_type") == "text/html" for call in document["source_calls"])
        assert len(document["source_calls"]) == 2
    else:
        assert len(document["source_calls"]) == len(expected_values)


def test_public_limit_reached_recovery_leaves_no_padding_fragments(synthetic_provider):
    import json

    import rivretrieve as rr
    from tests._synthetic import (
        ScriptedTransport,
        SyntheticCatalogueSpec,
        SyntheticObservationRow,
        SyntheticStationSpec,
        instantaneous_discharge_product,
        json_response,
        synthetic_json_document,
        synthetic_series_payload,
    )

    spec = SyntheticCatalogueSpec(
        provider_id="zz_limit_rec",
        name="Synthetic Limit Recovery Agency",
        license_text="Open synthetic test license",
        citation_text="Synthetic test citation",
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
        products=(
            instantaneous_discharge_product(
                product_id="discharge_15min", source_unit="m3/s", time_zone="+00:00", published_id="Q15"
            ),
        ),
    )
    state = {"crowded": True}

    def _handle(request):
        if request.url.endswith("/measure"):
            return json_response({"items": [{"id": "Q15"}]}, request, status_code=200)
        if state["crowded"]:
            return {"truncated": True, "series": []}
        return synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_15min",
                    published_id="Q15",
                    variant="Q15",
                    observations=[
                        SyntheticObservationRow(time=datetime(2024, 5, 2, 9, 0), value=1.5, time_zone="+00:00")
                    ],
                )
            ]
        )

    mounted = synthetic_provider.mount_live(
        spec,
        stages=_build_recovery_stages(spec, with_lookup=True),
        transport=ScriptedTransport(_handle),
    )
    selection = rr.find(provider=str(mounted.provider_id), station="S1", quantity="discharge")

    failed = rr.fetch(selection, start="2024-05-01", end="2024-05-03T23:59:59", cache="reuse", on_issue="ignore")
    assert any(item.status is OutcomeStatus.FAILED for item in failed.outcomes)
    assert any(issue.code == "source.acquisition_incomplete" for issue in failed.issues)

    state["crowded"] = False
    recovered = rr.fetch(selection, start="2024-05-01", end="2024-05-03T23:59:59", cache="reuse", on_issue="raise")
    assert recovered.data["value"].to_list() == [1.5]
    assert [item.status for item in recovered.outcomes] == [OutcomeStatus.SUCCESS]
    assert recovered.issues == ()

    document = json.loads((mounted.store_root / "manifest.json").read_text())
    assert [item["status"] for item in document["outcomes"]] == ["success"]
    assert document["issues"] == []


@pytest.mark.parametrize("provider_mode", ["with_lookup", "direct"])
def test_public_broader_scope_fetch_retires_narrower_cached_failure(provider_mode, synthetic_provider):
    import rivretrieve as rr
    from tests._synthetic import (
        ScriptedTransport,
        SyntheticCatalogueSpec,
        SyntheticObservationRow,
        SyntheticStationSpec,
        daily_discharge_product,
        daily_stage_product,
        http_failure,
        json_response,
        synthetic_json_document,
        synthetic_series_payload,
    )

    state = {"fail": True}
    if provider_mode == "with_lookup":
        spec = SyntheticCatalogueSpec(
            provider_id="zz_broad_lookup",
            name="Synthetic Broad Lookup Agency",
            license_text="Open synthetic test license",
            citation_text="Synthetic test citation",
            stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
            products=(
                daily_discharge_product(source_unit="m3/s", time_zone="+00:00", published_id="Q"),
                daily_stage_product(source_unit="m", time_zone="+00:00", published_id="H"),
            ),
        )

        def _handle(request):
            if request.url.endswith("/measure"):
                return json_response({"items": [{"id": "ok"}]}, request, status_code=200)
            if state["fail"]:
                return http_failure(request, status_code=400)
            product = str((request.params or {})["product_id"])
            val = 4.5 if product == "discharge_daily_mean" else 1.2
            pub = "Q" if product == "discharge_daily_mean" else "H"
            return synthetic_json_document(
                [
                    synthetic_series_payload(
                        station_id="S1",
                        product_id=product,
                        published_id=pub,
                        variant=pub,
                        observations=[
                            SyntheticObservationRow(time=datetime(2024, 5, 2), value=val, time_zone="+00:00")
                        ],
                    )
                ]
            )

        transport = ScriptedTransport(_handle)
        mounted = synthetic_provider.mount_live(
            spec,
            stages=_build_recovery_stages(spec, with_lookup=True),
            transport=transport,
        )
        start, end = "2024-05-01", "2024-05-03"
        expected_values = [4.5]
    else:
        spec = SyntheticCatalogueSpec(
            provider_id="zz_broad_direct",
            name="Synthetic Broad Direct Agency",
            license_text="Open synthetic test license",
            citation_text="Synthetic test citation",
            stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
            products=(
                daily_discharge_product(
                    product_id="gdf",
                    source_unit="m3/s",
                    time_zone="+00:00",
                    published_id="gdf",
                    native_coordinate="gdf",
                ),
                daily_discharge_product(
                    product_id="ndf",
                    source_unit="m3/s",
                    time_zone="+00:00",
                    published_id="ndf",
                    native_coordinate="ndf",
                ),
                daily_stage_product(source_unit="m", time_zone="+00:00", published_id="H"),
            ),
        )

        def _handle(request):
            if state["fail"]:
                return http_failure(request, status_code=400)
            product = str((request.params or {})["product_id"])
            val = 10.5 if product == "gdf" else 11.2 if product == "ndf" else 2.1
            pub = "H" if product == "stage_daily_mean" else product
            return synthetic_json_document(
                [
                    synthetic_series_payload(
                        station_id="S1",
                        product_id=product,
                        published_id=pub,
                        variant=pub,
                        observations=[
                            SyntheticObservationRow(time=datetime(2020, 1, 2), value=val, time_zone="+00:00")
                        ],
                    )
                ]
            )

        transport = ScriptedTransport(_handle)
        mounted = synthetic_provider.mount_live(
            spec,
            stages=_build_recovery_stages(spec, with_lookup=False),
            transport=transport,
        )
        start, end = "2020-01-01", "2020-01-05"
        expected_values = [10.5, 11.2]

    narrow = rr.find(
        provider=str(mounted.provider_id), station="S1", quantity="discharge", frequency="P1D", statistic="mean"
    )
    broad = rr.find(provider=str(mounted.provider_id), station="S1")

    failed = rr.fetch(narrow, start=start, end=end, cache="reuse", on_issue="ignore")
    assert all(item.status is OutcomeStatus.FAILED for item in failed.outcomes)
    assert all(issue.code == "source.request_failed" for issue in failed.issues)

    state["fail"] = False
    rr.fetch(broad, start=start, end=end, cache="reuse", on_issue="raise")

    transport.calls.clear()
    reused = rr.fetch(narrow, start=start, end=end, cache="reuse", on_issue="raise")
    assert len(transport.calls) == 0
    assert sorted(reused.data["value"].to_list()) == expected_values
    assert all(item.status is OutcomeStatus.SUCCESS for item in reused.outcomes)
    assert reused.issues == ()
