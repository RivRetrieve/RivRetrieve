"""Driver outcome demotion and inventory evidence closure invariants."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.driver import drive
from rivretrieve._internal.driver.ledger import _EvidenceLedger
from rivretrieve._internal.driver.reuse import _reconcile_acquired_inventories, _result_metadata
from rivretrieve._internal.engine import (
    ObservationRequest,
    Payload,
    RequestedWindow,
    SourceAcquisition,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError, Issue, apply_on_issue
from rivretrieve._internal.observations import ObservationResult
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.source_series import (
    ClippingAxis,
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RequestedSelector,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceIdentity,
    SourceSeries,
    known,
)
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.store.integrity import inspect_integrity
from tests._planner_helpers import StaticAcquisitionPlanner
from tests.test_internal_driver import (
    _LEVEL_WINDOW_DECLARATIONS,
    _config,
    _provenance,
    _rows,
)


def _series(series_id: str, *, unit: str = "cm", station: str = "station-1", product: str = "level") -> SourceSeries:
    fact = PhysicalFacts(
        facts_id=f"{series_id}:facts",
        quantity=known("stage", "test source definition"),
        source_unit=known(unit, "test source definition"),
        normalized_unit=unit,
        frequency=known("PT15M", "test source definition"),
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
    )
    return SourceSeries(
        series_id=series_id,
        provider_id="throwaway",
        station_id=station,
        product_id=product,
        identity=SourceIdentity(
            namespace="test-source",
            published_id=series_id,
            origin="response",
            evidence=("test payload",),
        ),
        variant=series_id,
        facts=(fact,),
    )


def _call_origin(call_id: str) -> SourceCallOrigin:
    return SourceCallOrigin(
        url=f"https://example.test/{call_id}",
        request_parameters={},
        status_code=200,
        retrieved_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
        content_type="application/json",
        source_path=UnknownOriginFact(),
        query=UnknownOriginFact(),
        attempts=1,
        acquisition_id=call_id,
    )


class _DirectlyCitedSelectorProvider:
    window_declarations = _LEVEL_WINDOW_DECLARATIONS

    def __init__(self, *, satisfied_by_second_chunk: bool, picked_series_id: str) -> None:
        self.coordinates = SourceCoordinates({"parameter": "height"})
        self.config = _config(self.coordinates)
        self.satisfied_by_second_chunk = satisfied_by_second_chunk
        self.picked_series_id = picked_series_id
        self.series = _series(picked_series_id, unit=self.config.products[ProductId("level")].unit.value)
        self.request_planner = StaticAcquisitionPlanner(self._build_acquisition)

    def _build_acquisition(self, needs, config) -> SourceAcquisition:
        del needs, config
        chunk1_window = SeriesWindow(start=datetime(2026, 1, 2), end=datetime(2026, 1, 2, 23, 59, 59, 999999))
        call1 = _call_origin("acq-chunk-1")
        req_outcome = RetrievalOutcome(
            outcome_id="provider-selector-no-match",
            series_id=None,
            station_id="station-1",
            product_id="level",
            window=chunk1_window,
            status=OutcomeStatus.NO_MATCH,
            reason="chunk 1 had no match for picked series",
            retrieved_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
            calls=("acq-chunk-1",),
            requested_selector=RequestedSelector(kind="series_id", value=self.picked_series_id),
        )
        req_issue = Issue(
            provider_id=ProviderId("throwaway"),
            severity="warning",
            code="source.no_match",
            message="chunk 1 had no match for picked series",
            details={"station_id": "station-1", "product_id": "level", "outcome_id": req_outcome.outcome_id},
        )
        inv1 = InventorySnapshot(
            snapshot_id="inv-chunk-1",
            scope=SeriesScope(provider_ids=("throwaway",), station_ids=("station-1",), product_ids=("level",)),
            members=(),
            completeness=InventoryCompleteness.COMPLETE,
            access="test source",
            origin="response",
            acquired_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
            window=chunk1_window,
            evidence=("source-call:acq-chunk-1", f"retrieval-outcome:{req_outcome.outcome_id}"),
        )
        if not self.satisfied_by_second_chunk:
            return SourceAcquisition(
                (),
                inventories=(inv1,),
                outcomes=(req_outcome,),
                issues=(req_issue,),
                calls=(call1,),
            )

        chunk2_fetch = _make_fetch_window(
            WindowEndpoint(2026, 1, 3, 0, 0, 0, 0),
            WindowEndpoint(2026, 1, 3, 23, 59, 59, 999999),
        )
        chunk2_window = SeriesWindow(start=datetime(2026, 1, 3), end=datetime(2026, 1, 3, 23, 59, 59, 999999))
        call2 = _call_origin("acq-chunk-2")
        payload2 = Payload(
            source_coordinates=self.coordinates,
            station_products=(("station-1", ProductId("level")),),
            fetch_window=chunk2_fetch,
            content=b"chunk-2",
            origin=call2,
            prerequisite_calls=(),
            acquisition_id="acq-chunk-2",
        )
        inv2 = InventorySnapshot(
            snapshot_id="inv-chunk-2",
            scope=SeriesScope(provider_ids=("throwaway",), station_ids=("station-1",), product_ids=("level",)),
            members=(self.series.series_id,),
            member_facts=((self.series.series_id, (self.series.facts[0].facts_id,)),),
            completeness=InventoryCompleteness.COMPLETE,
            access="test source",
            origin="response",
            acquired_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
            window=chunk2_window,
            evidence=("source-call:acq-chunk-2",),
        )
        return SourceAcquisition(
            (payload2,),
            series=(self.series,),
            inventories=(inv1, inv2),
            outcomes=(req_outcome,),
            issues=(req_issue,),
            calls=(call1,),
        )

    def parse(self, payload: Payload, config) -> ParsedSeries:
        del config
        rows = _rows("station-1", 12, 525.0).with_columns(
            pl.lit(datetime(2026, 1, 3, 12, 0)).alias("time"),
            pl.lit(self.series.series_id).alias("series_id"),
            pl.lit(self.series.facts[0].facts_id).alias("facts_id"),
        )
        window = SeriesWindow(
            start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
            end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        )
        outcome = RetrievalOutcome(
            outcome_id="chunk-2-success",
            series_id=self.series.series_id,
            station_id="station-1",
            product_id="level",
            window=window,
            status=OutcomeStatus.SUCCESS,
            facts_ids=(self.series.facts[0].facts_id,),
            retrieved_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
            calls=(payload.acquisition_id,),
        )
        return ParsedSeries(rows=rows, series=(self.series,), inventories=(), outcomes=(outcome,))


class _DanglingInventoryOutcomeProvider:
    window_declarations = _LEVEL_WINDOW_DECLARATIONS

    def __init__(self) -> None:
        self.coordinates = SourceCoordinates({"parameter": "height"})
        self.config = _config(self.coordinates)
        self.request_planner = StaticAcquisitionPlanner(self._build_acquisition)

    def _build_acquisition(self, needs, config) -> SourceAcquisition:
        del needs, config
        call = _call_origin("acq-dangling")
        inv = InventorySnapshot(
            snapshot_id="inv-dangling",
            scope=SeriesScope(provider_ids=("throwaway",), station_ids=("station-1",), product_ids=("level",)),
            members=(),
            completeness=InventoryCompleteness.COMPLETE,
            access="test source",
            origin="response",
            acquired_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
            window=SeriesWindow(start=datetime(2026, 1, 2), end=datetime(2026, 1, 2, 23, 59, 59, 999999)),
            evidence=("source-call:acq-dangling", "retrieval-outcome:does-not-exist"),
        )
        return SourceAcquisition((), inventories=(inv,), calls=(call,))

    def parse(self, payload: Payload, config) -> ParsedSeries:
        raise AssertionError("parse should not be called")


@pytest.mark.parametrize("cache_mode", ["bypass", "reuse"])
def test_directly_cited_requested_selector_outcome_demotes_when_unsatisfied(tmp_path: Path, cache_mode: str) -> None:
    picked_id = "picked-series-1"
    provider = _DirectlyCitedSelectorProvider(satisfied_by_second_chunk=False, picked_series_id=picked_id)
    store = StoreRoot(tmp_path / "store")
    request = ObservationRequest(
        provider_id=ProviderId("throwaway"),
        stations=("station-1",),
        products=(ProductId("level"),),
        window=RequestedWindow(
            WindowEndpoint(2026, 1, 2, 0, 0, 0, 0),
            WindowEndpoint(2026, 1, 2, 23, 59, 59, 999999),
        ),
        scope=SeriesScope(
            provider_ids=("throwaway",),
            station_ids=("station-1",),
            product_ids=("level",),
            restriction=RestrictionKind.EXPLICIT,
            series_ids=(picked_id,),
        ),
    )

    result = drive(request, provider, provenance=_provenance(request), cache=cache_mode, store=store)

    assert result.canonical_rows.is_empty()
    assert len(result.outcomes) == 1
    assert result.outcomes[0].status is OutcomeStatus.NO_MATCH
    assert result.outcomes[0].requested_selector == RequestedSelector(kind="series_id", value=picked_id)
    assert len(result.supporting_outcomes) == 1
    assert result.supporting_outcomes[0].outcome_id != result.outcomes[0].outcome_id
    assert result.supporting_outcomes[0].requested_selector == RequestedSelector(kind="series_id", value=picked_id)
    assert [issue.code for issue in result.issues] == ["source.no_match"]
    assert all(
        (issue.details or {}).get("outcome_id") != result.supporting_outcomes[0].outcome_id for issue in result.issues
    )
    if cache_mode == "reuse":
        sealed = inspect_integrity(store, ProviderId("throwaway"))
        assert len(sealed.store.manifest.outcomes) == 1
        assert sealed.store.manifest.outcomes[0].outcome_id == result.outcomes[0].outcome_id
        assert [item.outcome_id for item in sealed.supporting_outcomes] == [result.supporting_outcomes[0].outcome_id]


@pytest.mark.parametrize("cache_mode", ["bypass", "reuse"])
def test_directly_cited_requested_selector_outcome_remains_inert_when_satisfied(
    tmp_path: Path, cache_mode: str
) -> None:
    picked_id = "picked-series-2"
    provider = _DirectlyCitedSelectorProvider(satisfied_by_second_chunk=True, picked_series_id=picked_id)
    store = StoreRoot(tmp_path / "store")
    request = ObservationRequest(
        provider_id=ProviderId("throwaway"),
        stations=("station-1",),
        products=(ProductId("level"),),
        window=RequestedWindow(
            WindowEndpoint(2026, 1, 2, 0, 0, 0, 0),
            WindowEndpoint(2026, 1, 3, 23, 59, 59, 999999),
        ),
        scope=SeriesScope(
            provider_ids=("throwaway",),
            station_ids=("station-1",),
            product_ids=("level",),
            restriction=RestrictionKind.EXPLICIT,
            series_ids=(picked_id,),
        ),
    )

    result = drive(request, provider, provenance=_provenance(request), cache=cache_mode, store=store)

    assert result.canonical_rows["value"].to_list() == pytest.approx([5.25])
    assert [item.status for item in result.outcomes] == [OutcomeStatus.SUCCESS]
    assert result.outcomes[0].series_id == picked_id
    assert len(result.supporting_outcomes) == 1
    assert result.supporting_outcomes[0].requested_selector == RequestedSelector(kind="series_id", value=picked_id)
    assert result.issues == ()
    apply_on_issue(result.issues, "raise")
    if cache_mode == "reuse":
        sealed = inspect_integrity(store, ProviderId("throwaway"))
        assert [item.status for item in sealed.store.manifest.outcomes] == [OutcomeStatus.SUCCESS]
        assert len(sealed.store.manifest.coverage) == 1
        assert sealed.store.manifest.coverage[0].interval.start == datetime(2026, 1, 3, 0, 0)
        assert [item.outcome_id for item in sealed.supporting_outcomes] == [result.supporting_outcomes[0].outcome_id]


@pytest.mark.parametrize("cache_mode", ["bypass", "reuse"])
def test_unknown_inventory_retrieval_outcome_reference_still_raises(tmp_path: Path, cache_mode: str) -> None:
    provider = _DanglingInventoryOutcomeProvider()
    store = StoreRoot(tmp_path / "store")
    request = ObservationRequest(
        provider_id=ProviderId("throwaway"),
        stations=("station-1",),
        products=(ProductId("level"),),
        window=RequestedWindow(
            WindowEndpoint(2026, 1, 2, 0, 0, 0, 0),
            WindowEndpoint(2026, 1, 2, 23, 59, 59, 999999),
        ),
    )

    with pytest.raises(FatalContractError):
        drive(request, provider, provenance=_provenance(request), cache=cache_mode, store=store)


def test_conflicting_requested_selector_outcomes_in_ledger_raise() -> None:
    ledger = _EvidenceLedger()
    window = SeriesWindow(start=datetime(2026, 1, 2), end=datetime(2026, 1, 2, 23, 59, 59, 999999))
    first = RetrievalOutcome(
        outcome_id="conflict-id",
        series_id=None,
        station_id="station-1",
        product_id="level",
        window=window,
        status=OutcomeStatus.NO_MATCH,
        reason="reason-a",
        requested_selector=RequestedSelector(kind="series_id", value="s1"),
    )
    second = first.model_copy(update={"reason": "reason-b"})
    ledger.record_outcomes((first, second), fresh=True)
    scope = SeriesScope(
        provider_ids=("throwaway",),
        station_ids=("station-1",),
        product_ids=("level",),
        restriction=RestrictionKind.EXPLICIT,
        series_ids=("s1",),
    )
    with pytest.raises(FatalContractError, match="Conflicting acquisition outcome identities"):
        ledger.apply_finite_selector_assessments(ProviderId("throwaway"), [(scope, window)])


def test_conflicting_selector_and_non_selector_outcome_ids_in_ledger_raise() -> None:
    ledger = _EvidenceLedger()
    window = SeriesWindow(start=datetime(2026, 1, 2), end=datetime(2026, 1, 2, 23, 59, 59, 999999))
    selector_outcome = RetrievalOutcome(
        outcome_id="shared-conflict-id",
        series_id=None,
        station_id="station-1",
        product_id="level",
        window=window,
        status=OutcomeStatus.NO_MATCH,
        reason="no match",
        requested_selector=RequestedSelector(kind="series_id", value="s1"),
    )
    concrete_outcome = RetrievalOutcome(
        outcome_id="shared-conflict-id",
        series_id="s1",
        station_id="station-1",
        product_id="level",
        window=window,
        status=OutcomeStatus.SUCCESS,
        facts_ids=("s1:facts",),
    )
    ledger.record_outcomes((selector_outcome, concrete_outcome), fresh=True)
    scope = SeriesScope(
        provider_ids=("throwaway",),
        station_ids=("station-1",),
        product_ids=("level",),
        restriction=RestrictionKind.EXPLICIT,
        series_ids=("s1",),
    )
    with pytest.raises(FatalContractError, match="Conflicting acquisition outcome identities"):
        ledger.apply_finite_selector_assessments(ProviderId("throwaway"), [(scope, window)])


class _OutOfScopeAcquisitionOutcomeProvider:
    window_declarations = _LEVEL_WINDOW_DECLARATIONS

    def __init__(self) -> None:
        self.coordinates = SourceCoordinates({"parameter": "height"})
        self.config = _config(self.coordinates)
        unit = self.config.products[ProductId("level")].unit.value
        self.picked = _series("picked-series", unit=unit)
        self.other = _series("other-series", unit=unit)
        self.unreferenced_other = _series("unreferenced-other-series", unit=unit)
        self.calls_count = 0
        self.request_planner = StaticAcquisitionPlanner(self._build_acquisition)

    def _build_acquisition(self, needs, config) -> SourceAcquisition:
        del needs, config
        self.calls_count += 1
        fetch_window = _make_fetch_window(
            WindowEndpoint(2026, 1, 2, 0, 0, 0, 0),
            WindowEndpoint(2026, 1, 2, 23, 59, 59, 999999),
        )
        window = SeriesWindow(start=datetime(2026, 1, 2), end=datetime(2026, 1, 2, 23, 59, 59, 999999))
        call = _call_origin("acq-shared")
        payload = Payload(
            source_coordinates=self.coordinates,
            station_products=(("station-1", ProductId("level")),),
            fetch_window=fetch_window,
            content=b"shared-payload",
            origin=call,
            prerequisite_calls=(),
            acquisition_id="acq-shared",
        )
        cited_other_outcome = RetrievalOutcome(
            outcome_id="other-series-unsupported",
            series_id=self.other.series_id,
            station_id="station-1",
            product_id="level",
            window=window,
            status=OutcomeStatus.UNSUPPORTED,
            facts_ids=(self.other.facts[0].facts_id,),
            reason="other series uses unsupported datum",
            retrieved_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
            calls=("acq-shared",),
        )
        unreferenced_outcome = RetrievalOutcome(
            outcome_id="unreferenced-other-unsupported",
            series_id=self.unreferenced_other.series_id,
            station_id="station-1",
            product_id="level",
            window=SeriesWindow(start=datetime(2026, 1, 1), end=datetime(2026, 1, 1, 23, 59, 59, 999999)),
            status=OutcomeStatus.UNSUPPORTED,
            facts_ids=(self.unreferenced_other.facts[0].facts_id,),
            reason="outside window and unreferenced",
            retrieved_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
            calls=("acq-shared",),
        )
        inv = InventorySnapshot(
            snapshot_id="inv-shared",
            scope=SeriesScope(provider_ids=("throwaway",), station_ids=("station-1",), product_ids=("level",)),
            members=(self.picked.series_id, self.other.series_id),
            member_facts=(
                (self.picked.series_id, (self.picked.facts[0].facts_id,)),
                (self.other.series_id, (self.other.facts[0].facts_id,)),
            ),
            completeness=InventoryCompleteness.COMPLETE,
            access="test source",
            origin="response",
            acquired_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
            window=window,
            evidence=("source-call:acq-shared", f"retrieval-outcome:{cited_other_outcome.outcome_id}"),
        )
        return SourceAcquisition(
            (payload,),
            series=(self.picked, self.other, self.unreferenced_other),
            inventories=(inv,),
            outcomes=(cited_other_outcome, unreferenced_outcome),
        )

    def parse(self, payload: Payload, config) -> ParsedSeries:
        del config
        rows = _rows("station-1", 12, 310.0).with_columns(
            pl.lit(datetime(2026, 1, 2, 12, 0)).alias("time"),
            pl.lit(self.picked.series_id).alias("series_id"),
            pl.lit(self.picked.facts[0].facts_id).alias("facts_id"),
        )
        window = SeriesWindow(
            start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
            end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        )
        outcome = RetrievalOutcome(
            outcome_id="picked-series-success",
            series_id=self.picked.series_id,
            station_id="station-1",
            product_id="level",
            window=window,
            status=OutcomeStatus.SUCCESS,
            facts_ids=(self.picked.facts[0].facts_id,),
            retrieved_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
            calls=(payload.acquisition_id,),
        )
        return ParsedSeries(rows=rows, series=(self.picked,), inventories=(), outcomes=(outcome,))


@pytest.mark.parametrize("cache_mode", ["bypass", "reuse"])
def test_out_of_scope_acquisition_outcome_cited_by_inventory_demotes_to_supporting_outcomes(
    tmp_path: Path, cache_mode: str
) -> None:
    provider = _OutOfScopeAcquisitionOutcomeProvider()
    store = StoreRoot(tmp_path / "store")
    request = ObservationRequest(
        provider_id=ProviderId("throwaway"),
        stations=("station-1",),
        products=(ProductId("level"),),
        window=RequestedWindow(
            WindowEndpoint(2026, 1, 2, 0, 0, 0, 0),
            WindowEndpoint(2026, 1, 2, 23, 59, 59, 999999),
        ),
        scope=SeriesScope(
            provider_ids=("throwaway",),
            station_ids=("station-1",),
            product_ids=("level",),
            restriction=RestrictionKind.EXPLICIT,
            series_ids=(provider.picked.series_id,),
        ),
    )

    result = drive(request, provider, provenance=_provenance(request), cache=cache_mode, store=store)
    obs = ObservationResult(
        data=result.canonical_rows,
        source_series=result.source_series,
        inventories=result.inventories,
        outcomes=result.outcomes,
        supporting_outcomes=result.supporting_outcomes,
        scope=result.scope,
        provenance=result.provenance,
        issues=result.issues,
        receipts=result.receipts,
    )

    assert obs.data["value"].to_list() == pytest.approx([3.1])
    assert [item.series_id for item in obs.outcomes] == [provider.picked.series_id]
    assert [item.status for item in obs.outcomes] == [OutcomeStatus.SUCCESS]
    assert [item.series_id for item in obs.supporting_outcomes] == [provider.other.series_id]
    assert provider.other.series_id in {item.series_id for item in obs.source_series}
    assert provider.unreferenced_other.series_id not in {item.series_id for item in obs.supporting_outcomes}

    if cache_mode == "reuse":
        inspect_integrity(store, ProviderId("throwaway"))
        assert provider.calls_count == 1
        warm = drive(request, provider, provenance=_provenance(request), cache="reuse", store=store)
        assert provider.calls_count == 1
        assert warm.canonical_rows["value"].to_list() == pytest.approx([3.1])
        assert [item.series_id for item in warm.outcomes] == [provider.picked.series_id]
        assert [item.series_id for item in warm.supporting_outcomes] == [provider.other.series_id]


def test_result_metadata_detects_conflicting_outcome_ids() -> None:
    window = SeriesWindow(start=datetime(2026, 1, 2), end=datetime(2026, 1, 2, 23, 59, 59, 999999))
    first = RetrievalOutcome(
        outcome_id="dup-id",
        series_id=None,
        station_id="station-1",
        product_id="level",
        window=window,
        status=OutcomeStatus.NO_MATCH,
        reason="reason-1",
    )
    second = first.model_copy(update={"reason": "reason-2"})
    scope = SeriesScope(provider_ids=("throwaway",), station_ids=("station-1",), product_ids=("level",))
    with pytest.raises(FatalContractError, match="Conflicting acquisition outcome identities"):
        _result_metadata(scope, {}, [], [first, second])


def test_reconcile_omits_throwaway_requested_selector_no_match_but_keeps_other_links() -> None:
    window = SeriesWindow(start=datetime(2026, 1, 2), end=datetime(2026, 1, 2, 23, 59, 59, 999999))
    scope = SeriesScope(
        provider_ids=("throwaway",),
        station_ids=("station-1",),
        product_ids=("level",),
        restriction=RestrictionKind.EXPLICIT,
        series_ids=("s1",),
    )
    snapshot = InventorySnapshot(
        snapshot_id="inv-raw",
        scope=SeriesScope(provider_ids=("throwaway",), station_ids=("station-1",), product_ids=("level",)),
        members=(),
        completeness=InventoryCompleteness.COMPLETE,
        access="test source",
        origin="response",
        acquired_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
        window=window,
        evidence=("source-call:acq-1",),
    )
    selector_no_match = RetrievalOutcome(
        outcome_id="selector-no-match",
        series_id=None,
        station_id="station-1",
        product_id="level",
        window=window,
        status=OutcomeStatus.NO_MATCH,
        reason="no match",
        retrieved_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
        calls=("acq-1",),
        requested_selector=RequestedSelector(kind="series_id", value="s1"),
    )
    selector_unresolved = RetrievalOutcome(
        outcome_id="selector-unresolved",
        series_id=None,
        station_id="station-1",
        product_id="level",
        window=window,
        status=OutcomeStatus.UNRESOLVED,
        reason="upstream timeout",
        retrieved_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
        calls=("acq-1",),
        requested_selector=RequestedSelector(kind="series_id", value="s1"),
    )
    plain_no_match = RetrievalOutcome(
        outcome_id="plain-no-match",
        series_id=None,
        station_id="station-1",
        product_id="level",
        window=window,
        status=OutcomeStatus.NO_MATCH,
        reason="no series",
        retrieved_at=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
        calls=("acq-1",),
    )
    acquired = SourceAcquisition(
        (),
        inventories=(snapshot,),
        outcomes=(selector_no_match, selector_unresolved, plain_no_match),
    )

    reconciled = _reconcile_acquired_inventories(acquired, (), scope, window)

    assert len(reconciled) == 1
    evidence = set(reconciled[0].evidence)
    assert "source-call:acq-1" in evidence
    assert "retrieval-outcome:selector-no-match" not in evidence
    assert "retrieval-outcome:selector-unresolved" in evidence
    assert "retrieval-outcome:plain-no-match" in evidence
