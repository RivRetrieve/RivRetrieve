"""Authored acquisition identities stay distinct when response facts repeat."""

from dataclasses import replace
from datetime import UTC, datetime

import polars.testing as pt
import pytest

from rivretrieve._internal.driver import drive
from rivretrieve._internal.driver.reuse import _bind_acquisition_evidence
from rivretrieve._internal.engine import SourceCoordinates, WithIssues
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.store import StoreRoot, validate_store
from rivretrieve._internal.store.accumulation import _merge_records
from tests._planner_helpers import StaticAcquisitionPlanner
from tests.test_internal_driver import (
    _LEVEL_WINDOW_DECLARATIONS,
    _config,
    _parsed,
    _payload,
    _provenance,
    _request,
    _rows,
    _windows,
)


@pytest.mark.parametrize("failed", [False, True])
def test_reacquired_identical_parser_outcomes_keep_distinct_call_identity(tmp_path, failed):
    requested, fetched = _windows()
    request = _request(requested, ("station-1",))
    coordinates = SourceCoordinates({"parameter": "height"})
    config = _config(coordinates)
    rows = _rows("station-1", 12, 10.0)
    calls = []

    class Provider:
        window_declarations = _LEVEL_WINDOW_DECLARATIONS

        @staticmethod
        def _build_acquisition(_needs, _config):
            payload = _payload("station-1", coordinates, fetched)
            calls.append(payload.acquisition_id)
            return WithIssues((payload,))

        request_planner = StaticAcquisitionPlanner(_build_acquisition)

        def parse(self, payload, config):
            parsed = _parsed(rows.clear() if failed else rows, payload, config)
            outcome = parsed.outcomes[0].model_copy(
                update={
                    "retrieved_at": datetime(2026, 1, 5, tzinfo=UTC),
                    **({"status": OutcomeStatus.FAILED, "reason": "authored failure"} if failed else {}),
                }
            )
            snapshot = parsed.inventories[0].model_copy(
                update={
                    "evidence": ("retrieval-outcome:" + outcome.outcome_id,),
                }
            )
            issues = (
                (
                    Issue(
                        severity="warning",
                        code="source.request_failed",
                        message="authored failure",
                        details={"outcome_id": outcome.outcome_id},
                    ),
                )
                if failed
                else ()
            )
            return replace(parsed, outcomes=(outcome,), inventories=(snapshot,), issues=issues)

    provider = Provider()
    provider.config = config
    store = StoreRoot(tmp_path / "store")

    def run(cache):
        return drive(request, provider, provenance=_provenance(request), cache=cache, store=store)

    first = run("refresh")
    second = run("refresh")
    assert calls[0] != calls[1]
    assert first.outcomes[0].outcome_id != second.outcomes[0].outcome_id
    pt.assert_frame_equal(first.canonical_rows, second.canonical_rows)
    manifest = validate_store(store, request.provider_id).manifest
    assert len(manifest.outcomes) == 1
    assert manifest.outcomes[0].calls == (calls[-1],)
    if not failed:
        cached = run("reuse")
        assert len(calls) == 2
        pt.assert_frame_equal(cached.canonical_rows, second.canonical_rows)


def test_binding_remaps_inventory_and_explicit_issue_links():
    _, fetched = _windows()
    coordinates = SourceCoordinates({"parameter": "height"})
    parsed = _parsed(_rows("station-1", 12, 10.0), _payload("station-1", coordinates, fetched), _config(coordinates))
    original = parsed.outcomes[0]
    snapshot = parsed.inventories[0]
    snapshot = snapshot.model_copy(
        update={
            "evidence": (
                "retrieval-outcome:" + original.outcome_id,
                "source-inventory:" + snapshot.snapshot_id,
            )
        }
    )
    issue = Issue(
        severity="warning",
        code="source.request_failed",
        message="authored failure",
        details={"outcome_id": original.outcome_id, "snapshot_id": snapshot.snapshot_id},
    )
    outcomes, inventories, issues = _bind_acquisition_evidence((original,), (snapshot,), (issue,), ("authored-call",))
    assert outcomes[0].calls == ("authored-call",)
    assert inventories[0].evidence == (
        "retrieval-outcome:" + outcomes[0].outcome_id,
        "source-inventory:" + inventories[0].snapshot_id,
        "source-call:authored-call",
    )
    assert issues[0].details == {"outcome_id": outcomes[0].outcome_id, "snapshot_id": inventories[0].snapshot_id}
    assert outcomes[0].window == original.window
    assert outcomes[0].retrieved_at == original.retrieved_at
    with pytest.raises(FatalContractError, match="contradicts existing outcome_id"):
        _merge_records(outcomes, (outcomes[0].model_copy(update={"calls": ("other-call",)}),), "outcome_id")


@pytest.mark.parametrize("conflict", ["window", "facts", "status", "inventory"])
def test_binding_rejects_conflicting_raw_identity_before_projection(conflict):
    _, fetched = _windows()
    coordinates = SourceCoordinates({"parameter": "height"})
    parsed = _parsed(_rows("station-1", 12, 10.0), _payload("station-1", coordinates, fetched), _config(coordinates))
    outcome = parsed.outcomes[0]
    snapshot = parsed.inventories[0]
    outcomes = (outcome, outcome)
    inventories = (snapshot, snapshot)
    if conflict == "inventory":
        inventories = (snapshot, snapshot.model_copy(update={"access": "different authored access"}))
    else:
        updates = {
            "window": {"window": outcome.window.model_copy(update={"end": outcome.window.start})},
            "facts": {"facts_ids": ("different-authored-facts",)},
            "status": {"status": OutcomeStatus.EMPTY},
        }
        outcomes = (outcome, outcome.model_copy(update=updates[conflict]))
    with pytest.raises(FatalContractError, match="Acquisition contradicts existing"):
        _bind_acquisition_evidence(outcomes, inventories, (), ("one-authored-acquisition",))


def test_binding_accepts_identical_records_within_one_acquisition():
    _, fetched = _windows()
    coordinates = SourceCoordinates({"parameter": "height"})
    parsed = _parsed(_rows("station-1", 12, 10.0), _payload("station-1", coordinates, fetched), _config(coordinates))
    outcome = parsed.outcomes[0]
    snapshot = parsed.inventories[0]
    outcomes, inventories, _ = _bind_acquisition_evidence(
        (outcome, outcome), (snapshot, snapshot), (), ("one-authored-acquisition",)
    )
    assert outcomes[0] == outcomes[1]
    assert inventories[0] == inventories[1]


def test_auxiliary_overflow_call_retains_attempts_through_assembled_driver(tmp_path):
    from rivretrieve._internal.engine import SourceAcquisition
    from rivretrieve._internal.transport import TransportAttempt, TransportFailureCategory

    requested, fetched = _windows()
    request = _request(requested, ("station-1",))
    coordinates = SourceCoordinates({"parameter": "height"})
    config = _config(coordinates)
    payload = _payload("station-1", coordinates, fetched)
    attempts = (
        TransportAttempt(
            "retry",
            "https://example.test/overflow",
            {},
            datetime(2026, 1, 1, tzinfo=UTC),
            status_code=503,
            failure_category=TransportFailureCategory.HTTP_STATUS,
        ),
        TransportAttempt(
            "overflow", "https://example.test/overflow", {}, datetime(2026, 1, 1, tzinfo=UTC), status_code=200
        ),
    )
    parent = replace(
        payload.origin,
        url="https://example.test/overflow",
        attempts=2,
        attempt_traces=attempts,
        acquisition_id="parent-overflow",
    )
    payload = replace(payload, prerequisite_acquisition_ids=("parent-overflow",))
    sibling = replace(
        parent,
        url="https://example.test/failed-sibling",
        acquisition_id="failed-sibling",
        prerequisite_acquisition_ids=("parent-overflow",),
        attempt_traces=(),
        attempts=1,
    )

    class Provider:
        window_declarations = _LEVEL_WINDOW_DECLARATIONS
        request_planner = StaticAcquisitionPlanner(
            lambda _needs, _config: SourceAcquisition((payload,), calls=(parent, sibling))
        )

        def parse(self, payload, config):
            return _parsed(_rows("station-1", 12, 10.0), payload, config)

    provider = Provider()
    provider.config = config
    store = StoreRoot(tmp_path / "store")
    result = drive(request, provider, provenance=_provenance(request), cache="refresh", store=store)
    cached = drive(request, provider, provenance=_provenance(request), cache="reuse", store=store)
    assert not any(call["url"] == "https://example.test/failed-sibling" for call in cached.provenance.calls_made)
    assert any(call["url"] == "https://example.test/overflow" for call in cached.provenance.calls_made)
    parent_calls = [call for call in result.provenance.calls_made if call["url"] == "https://example.test/overflow"]
    assert len(parent_calls) == 1
    assert [(item["call_id"], item["status_code"]) for item in parent_calls[0]["attempt_traces"]] == [
        ("retry", 503),
        ("overflow", 200),
    ]
    assert all(outcome.status is not OutcomeStatus.FAILED for outcome in result.outcomes)


def test_source_acquisition_failure_outcome_clipping_and_remapping_across_pairs():
    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.driver.acquisition import _acquire_group, _PairRetrieval
    from rivretrieve._internal.driver.ledger import _EvidenceLedger
    from rivretrieve._internal.driver.pair_execution import _record_group_acquisition
    from rivretrieve._internal.engine import SourceAcquisition
    from rivretrieve._internal.primitives import ProductId
    from rivretrieve._internal.source_series import (
        InventoryCompleteness,
        InventorySnapshot,
        PhysicalPredicate,
        RetrievalOutcome,
        SeriesScope,
        SeriesWindow,
    )
    from rivretrieve._internal.time_axis import TimeAxis

    p1_interval = RequestedInterval(datetime(2024, 5, 1), datetime(2024, 5, 3, 23, 59, 59, 999999))
    p2_interval = RequestedInterval(datetime(2024, 5, 10), datetime(2024, 5, 12, 23, 59, 59, 999999))
    p1_scope = SeriesScope(
        provider_ids=("throwaway",),
        station_ids=("s1",),
        product_ids=("level",),
        predicates=(PhysicalPredicate(field="quantity", value="stage"),),
    )
    p2_scope = SeriesScope(
        provider_ids=("throwaway",),
        station_ids=("s2",),
        product_ids=("level",),
        predicates=(PhysicalPredicate(field="frequency", value="P1D"),),
    )
    group = (
        _PairRetrieval(
            "s1",
            ProductId("level"),
            p1_scope,
            (),
            p1_interval,
            SeriesWindow(start=p1_interval.start, end=p1_interval.end),
            None,
            None,
            (),
        ),
        _PairRetrieval(
            "s2",
            ProductId("level"),
            p2_scope,
            (),
            p2_interval,
            SeriesWindow(start=p2_interval.start, end=p2_interval.end),
            None,
            None,
            (),
        ),
    )
    padded_p1 = SeriesWindow(start=datetime(2024, 4, 29), end=datetime(2024, 5, 5, 23, 59, 59))
    padded_p2 = SeriesWindow(start=datetime(2024, 5, 8), end=datetime(2024, 5, 14, 23, 59, 59))
    utc_win = SeriesWindow(start=datetime(2024, 4, 29), end=datetime(2024, 5, 5), axis=TimeAxis.UTC)
    outside_win = SeriesWindow(start=datetime(2024, 4, 1), end=datetime(2024, 4, 5))

    p1_failed = RetrievalOutcome(
        outcome_id="p1-malformed",
        series_id=None,
        station_id="s1",
        product_id="level",
        window=padded_p1,
        status=OutcomeStatus.FAILED,
        reason="malformed body",
    )
    p1_utc = RetrievalOutcome(
        outcome_id="p1-utc",
        series_id=None,
        station_id="s1",
        product_id="level",
        window=utc_win,
        status=OutcomeStatus.FAILED,
        reason="utc failure",
    )
    p1_outside = RetrievalOutcome(
        outcome_id="p1-outside",
        series_id=None,
        station_id="s1",
        product_id="level",
        window=outside_win,
        status=OutcomeStatus.FAILED,
        reason="outside failure",
    )
    p1_nomatch = RetrievalOutcome(
        outcome_id="p1-nomatch",
        series_id=None,
        station_id="s1",
        product_id="level",
        window=padded_p1,
        status=OutcomeStatus.NO_MATCH,
        reason="no measure",
    )
    p2_unresolved = RetrievalOutcome(
        outcome_id="p2-unresolved",
        series_id=None,
        station_id="s2",
        product_id="level",
        window=padded_p2,
        status=OutcomeStatus.UNRESOLVED,
        reason="missing metadata",
    )
    inv_child = InventorySnapshot(
        snapshot_id="inv-child",
        scope=p1_scope,
        members=(),
        completeness=InventoryCompleteness.INCOMPLETE,
        access="readings",
        origin="response",
        window=padded_p1,
        evidence=("retrieval-outcome:p1-malformed",),
        reason="malformed body",
    )
    inv_parent = InventorySnapshot(
        snapshot_id="inv-parent",
        scope=p1_scope,
        members=(),
        completeness=InventoryCompleteness.INCOMPLETE,
        access="readings",
        origin="response",
        window=padded_p1,
        evidence=("source-inventory:inv-child",),
        reason="depends on child",
    )
    issues = (
        Issue(
            severity="error",
            code="source.unsupported_structure",
            message="malformed body",
            details={
                "station_id": "s1",
                "product_id": "level",
                "outcome_id": "p1-malformed",
                "snapshot_id": "inv-child",
            },
        ),
        Issue(
            severity="warning",
            code="source.acquisition_incomplete",
            message="missing metadata",
            details={"station_id": "s2", "product_id": "level"},
        ),
        Issue(
            severity="info",
            code="source.quality",
            message="source note",
            details={"station_id": "s2", "product_id": "level"},
        ),
    )
    acquired = SourceAcquisition(
        (),
        inventories=(inv_child, inv_parent),
        outcomes=(p1_failed, p1_utc, p1_outside, p1_nomatch, p2_unresolved),
        issues=issues,
    )
    group_state = _acquire_group(acquired, group)
    ledger = _EvidenceLedger()
    _record_group_acquisition(group_state, group, ledger=ledger, non_payload_calls=[])

    by_reason = {item.reason: item for item in ledger.outcomes}
    clipped_p1 = by_reason["malformed body"]
    assert clipped_p1.window == SeriesWindow(start=p1_interval.start, end=p1_interval.end)
    assert clipped_p1.outcome_id != "p1-malformed"
    assert by_reason["utc failure"] == p1_utc
    assert by_reason["outside failure"] == p1_outside
    assert by_reason["no measure"] == p1_nomatch
    clipped_p2 = by_reason["missing metadata"]
    assert clipped_p2.window == SeriesWindow(start=p2_interval.start, end=p2_interval.end)
    assert clipped_p2.outcome_id != "p2-unresolved"

    assert group_state.fetched_index.non_empty_outcomes == tuple(ledger.outcomes)
    assert isinstance(group_state.acquisition, SourceAcquisition)
    assert group_state.acquisition.outcomes == tuple(ledger.outcomes)
    assert clipped_p1 in group_state.group_unidentified_failure_outcomes
    assert clipped_p2 in group_state.group_unidentified_failure_outcomes

    recorded_invs = {inv.reason: inv for inv in ledger.inventories}
    remapped_child = recorded_invs["malformed body"]
    remapped_parent = recorded_invs["depends on child"]
    assert remapped_child.evidence == (f"retrieval-outcome:{clipped_p1.outcome_id}",)
    assert remapped_parent.evidence == (f"source-inventory:{remapped_child.snapshot_id}",)
    assert group_state.remapped_fetched_inventory_ids["inv-child"] == remapped_child.snapshot_id
    assert group_state.remapped_fetched_inventory_ids["inv-parent"] == remapped_parent.snapshot_id

    issues_by_code = {issue.code: issue for issue in ledger.all_issues}
    assert issues_by_code["source.unsupported_structure"].details["outcome_id"] == clipped_p1.outcome_id
    assert issues_by_code["source.unsupported_structure"].details["snapshot_id"] == remapped_child.snapshot_id
    assert issues_by_code["source.unsupported_structure"].details["inventory_scope"] == p1_scope.model_dump(mode="json")
    assert issues_by_code["source.acquisition_incomplete"].details["inventory_scope"] == p2_scope.model_dump(
        mode="json"
    )
    assert "inventory_scope" not in (issues_by_code["source.quality"].details or {})


def test_parsed_failure_issues_receive_inventory_scope_without_mutating_notes_or_explicit_scope(tmp_path):
    from rivretrieve._internal.source_series import PhysicalPredicate, RetrievalOutcome, SeriesScope, SeriesWindow

    requested, fetched = _windows()
    explicit_scope = SeriesScope(
        provider_ids=("throwaway",),
        station_ids=("station-1",),
        product_ids=("level",),
        predicates=(PhysicalPredicate(field="quantity", value="stage"),),
    )
    request = replace(_request(requested, ("station-1",)), scope=explicit_scope)
    coordinates = SourceCoordinates({"parameter": "height"})
    config = _config(coordinates)
    custom_scope = SeriesScope(provider_ids=("throwaway",), station_ids=("station-1",), product_ids=("level",))

    class Provider:
        window_declarations = _LEVEL_WINDOW_DECLARATIONS
        request_planner = StaticAcquisitionPlanner(
            lambda _needs, _config: WithIssues((_payload("station-1", coordinates, fetched),))
        )

        def parse(self, payload, config):
            parsed = _parsed(_rows("station-1", 12, 10.0).clear(), payload, config)
            win = SeriesWindow(
                start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
                end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
            )
            o_id = RetrievalOutcome(
                outcome_id="fail-by-id",
                series_id=None,
                station_id="station-1",
                product_id="level",
                window=win,
                status=OutcomeStatus.FAILED,
                reason="bad structure",
            )
            o_fb = RetrievalOutcome(
                outcome_id="unsupported-by-fallback",
                series_id=None,
                station_id="station-1",
                product_id="level",
                window=win,
                status=OutcomeStatus.UNSUPPORTED,
                reason="unsupported unit",
            )
            o_keep = RetrievalOutcome(
                outcome_id="fail-explicit-scope",
                series_id=None,
                station_id="station-1",
                product_id="level",
                window=win,
                status=OutcomeStatus.FAILED,
                reason="explicit scope failure",
            )
            issues = (
                Issue(
                    severity="error",
                    code="source.unsupported_structure",
                    message="bad structure",
                    details={"station_id": "station-1", "product_id": "level", "outcome_id": "fail-by-id"},
                ),
                Issue(
                    severity="warning",
                    code="source.unsupported_unit",
                    message="unsupported unit",
                    details={"station_id": "station-1", "product_id": "level"},
                ),
                Issue(
                    severity="error",
                    code="source.unsupported_structure",
                    message="explicit scope failure",
                    details={
                        "station_id": "station-1",
                        "product_id": "level",
                        "outcome_id": "fail-explicit-scope",
                        "inventory_scope": custom_scope.model_dump(mode="json"),
                    },
                ),
                Issue(
                    severity="info",
                    code="source.quality",
                    message="quality flag note",
                    details={"station_id": "station-1", "product_id": "level"},
                ),
            )
            return replace(parsed, series=(), inventories=(), outcomes=(o_id, o_fb, o_keep), issues=issues)

    provider = Provider()
    provider.config = config
    result = drive(request, provider, provenance=_provenance(request), cache="bypass", store=StoreRoot(tmp_path / "s"))
    by_msg = {issue.message: issue for issue in result.issues}
    assert by_msg["bad structure"].details["inventory_scope"] == explicit_scope.model_dump(mode="json")
    assert by_msg["unsupported unit"].details["inventory_scope"] == explicit_scope.model_dump(mode="json")
    assert by_msg["explicit scope failure"].details["inventory_scope"] == custom_scope.model_dump(mode="json")
    assert "inventory_scope" not in (by_msg["quality flag note"].details or {})


def test_no_response_and_empty_pair_unresolved_issues_carry_scope_and_outcome_id(tmp_path):
    from rivretrieve._internal.driver.ledger import _EvidenceLedger
    from rivretrieve._internal.engine import SourceAcquisition
    from rivretrieve._internal.primitives import ProductId, ProviderId
    from rivretrieve._internal.source_series import (
        InventoryCompleteness,
        InventorySnapshot,
        PhysicalPredicate,
        SeriesScope,
        SeriesWindow,
    )

    requested, _ = _windows()
    pair_scope = SeriesScope(
        provider_ids=("throwaway",),
        station_ids=("station-1",),
        product_ids=("level",),
        predicates=(PhysicalPredicate(field="quantity", value="stage"),),
    )
    request = replace(_request(requested, ("station-1",)), scope=pair_scope)
    config = _config(SourceCoordinates({"parameter": "height"}))

    class EmptyProvider:
        window_declarations = _LEVEL_WINDOW_DECLARATIONS
        request_planner = StaticAcquisitionPlanner(lambda _needs, _config: SourceAcquisition(()))

        def parse(self, payload, config):
            raise AssertionError("No payload should be parsed")

    provider = EmptyProvider()
    provider.config = config
    result = drive(request, provider, provenance=_provenance(request), cache="bypass", store=StoreRoot(tmp_path / "s"))
    unresolved_outcome = next(item for item in result.outcomes if item.status is OutcomeStatus.UNRESOLVED)
    unresolved_issue = next(item for item in result.issues if item.code == "source.inventory_unresolved")
    assert unresolved_issue.details["outcome_id"] == unresolved_outcome.outcome_id
    assert unresolved_issue.details["inventory_scope"] == pair_scope.model_dump(mode="json")

    ledger = _EvidenceLedger()
    win = SeriesWindow(start=datetime(2024, 5, 1), end=datetime(2024, 5, 3))
    ledger.record_empty_pair_settlement(
        ProviderId("throwaway"), "station-1", ProductId("level"), pair_scope, win, datetime(2026, 1, 1, tzinfo=UTC)
    )
    assert len(ledger.outcomes) == 1
    assert ledger.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert ledger.all_issues[0].code == "source.inventory_unresolved"
    assert ledger.all_issues[0].details["outcome_id"] == ledger.outcomes[0].outcome_id
    assert ledger.all_issues[0].details["inventory_scope"] == pair_scope.model_dump(mode="json")

    settled_ledger = _EvidenceLedger()
    settled_ledger.record_inventories(
        (
            InventorySnapshot(
                snapshot_id="complete-empty",
                scope=pair_scope,
                members=(),
                completeness=InventoryCompleteness.COMPLETE,
                access="readings",
                origin="response",
                window=win,
                evidence=("source-call:c1",),
            ),
        )
    )
    settled_ledger.record_empty_pair_settlement(
        ProviderId("throwaway"), "station-1", ProductId("level"), pair_scope, win, datetime(2026, 1, 1, tzinfo=UTC)
    )
    assert settled_ledger.outcomes[0].status is OutcomeStatus.NO_MATCH
    assert settled_ledger.all_issues[0].code == "source.no_match"
    assert settled_ledger.all_issues[0].details == {"station_id": "station-1", "product_id": "level"}
