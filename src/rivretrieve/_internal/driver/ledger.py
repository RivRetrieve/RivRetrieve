"""Per-request mutable evidence ledger shared across live driver phases."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from rivretrieve._internal.driver.reuse import _snapshot_matches
from rivretrieve._internal.driver.windows import _merge_definitions
from rivretrieve._internal.issues import Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.source_series import (
    InventorySnapshot,
    OutcomeStatus,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
)


def _remap_inventory_list(
    items: list[InventorySnapshot],
    remapped_ids: Mapping[str, str],
    allowed_snapshot_ids: set[str],
) -> None:
    if not remapped_ids or not allowed_snapshot_ids:
        return
    for idx, snapshot in enumerate(items):
        if snapshot.snapshot_id not in allowed_snapshot_ids:
            continue
        remapped_evidence = tuple(
            "source-inventory:"
            + remapped_ids.get(reference.removeprefix("source-inventory:"), reference.removeprefix("source-inventory:"))
            if reference.startswith("source-inventory:")
            else reference
            for reference in snapshot.evidence
        )
        if remapped_evidence != snapshot.evidence:
            items[idx] = snapshot.model_copy(update={"evidence": remapped_evidence})


@dataclass(slots=True)
class _EvidenceLedger:
    """Indexed series definitions, inventories, outcomes, and diagnostics for one drive invocation."""

    definitions: dict[str, SourceSeries] = field(default_factory=dict)
    definitions_by_pair: dict[tuple[str, str], dict[str, SourceSeries]] = field(default_factory=dict)
    fresh_definitions: dict[str, SourceSeries] = field(default_factory=dict)
    inventories: list[InventorySnapshot] = field(default_factory=list)
    inventories_by_pair: dict[tuple[str, str], list[InventorySnapshot]] = field(default_factory=dict)
    global_inventories: list[InventorySnapshot] = field(default_factory=list)
    fresh_inventories: list[InventorySnapshot] = field(default_factory=list)
    outcomes: list[RetrievalOutcome] = field(default_factory=list)
    outcomes_by_pair: dict[tuple[str, str], list[RetrievalOutcome]] = field(default_factory=dict)
    fresh_outcomes: list[RetrievalOutcome] = field(default_factory=list)
    supporting_outcomes: list[RetrievalOutcome] = field(default_factory=list)
    unadmitted_outcome_ids: set[str] = field(default_factory=set)
    all_issues: list[Issue] = field(default_factory=list)
    issue_acquisitions: dict[int, tuple[str, ...]] = field(default_factory=dict)

    def record_definitions(self, additions: tuple[SourceSeries, ...], *, fresh: bool = False) -> None:
        if not additions:
            return
        _merge_definitions(self.definitions, additions)
        for item in additions:
            self.definitions_by_pair.setdefault((item.station_id, item.product_id), {})[item.series_id] = (
                self.definitions[item.series_id]
            )
        if fresh:
            _merge_definitions(self.fresh_definitions, additions)

    def record_outcome(self, item: RetrievalOutcome, *, fresh: bool = False) -> None:
        self.outcomes.append(item)
        self.outcomes_by_pair.setdefault((item.station_id, item.product_id), []).append(item)
        if fresh:
            self.fresh_outcomes.append(item)

    def record_outcomes(
        self, items: tuple[RetrievalOutcome, ...] | list[RetrievalOutcome], *, fresh: bool = False
    ) -> None:
        if not items:
            return
        self.outcomes.extend(items)
        for item in items:
            self.outcomes_by_pair.setdefault((item.station_id, item.product_id), []).append(item)
        if fresh:
            self.fresh_outcomes.extend(items)

    def _index_inventory_snapshot(self, item: InventorySnapshot, *, prepend: bool = False) -> None:
        if len(item.scope.station_ids) == 1 and len(item.scope.product_ids) == 1:
            target = self.inventories_by_pair.setdefault((item.scope.station_ids[0], item.scope.product_ids[0]), [])
        else:
            target = self.global_inventories
        if prepend:
            target.insert(0, item)
        else:
            target.append(item)

    def record_inventories(
        self,
        items: tuple[InventorySnapshot, ...] | list[InventorySnapshot],
        *,
        prepend: bool = False,
        fresh: bool = False,
    ) -> None:
        if not items:
            return
        if prepend:
            self.inventories[:0] = list(items)
            for item in reversed(items):
                self._index_inventory_snapshot(item, prepend=True)
        else:
            self.inventories.extend(items)
            for item in items:
                self._index_inventory_snapshot(item, prepend=False)
        if fresh:
            self.fresh_inventories.extend(items)

    def remap_inventory_evidence(
        self,
        remapped_ids: Mapping[str, str],
        allowed_snapshot_ids: set[str],
    ) -> None:
        if not remapped_ids or not allowed_snapshot_ids:
            return
        _remap_inventory_list(self.inventories, remapped_ids, allowed_snapshot_ids)
        _remap_inventory_list(self.fresh_inventories, remapped_ids, allowed_snapshot_ids)
        _remap_inventory_list(self.global_inventories, remapped_ids, allowed_snapshot_ids)
        for pair_list in self.inventories_by_pair.values():
            _remap_inventory_list(pair_list, remapped_ids, allowed_snapshot_ids)

    def record_empty_pair_settlement(
        self,
        provider_id: ProviderId,
        station: str,
        product: ProductId,
        pair_scope: SeriesScope,
        pair_window: SeriesWindow,
        requested_at: datetime | None,
    ) -> None:
        settled = any(
            _snapshot_matches(item, pair_scope, pair_window)
            for item in (*self.inventories_by_pair.get((station, str(product)), ()), *self.global_inventories)
        )
        status = OutcomeStatus.NO_MATCH if settled else OutcomeStatus.UNRESOLVED
        reason = (
            "The acquired source inventory contains no matching series"
            if settled
            else "The acquired inventory cannot settle the requested source scope"
        )
        outcome = RetrievalOutcome(
            outcome_id=stable_id(
                str(provider_id),
                station,
                str(product),
                pair_scope.model_dump_json(),
                pair_window.model_dump_json(),
                str(requested_at),
            ),
            series_id=None,
            station_id=station,
            product_id=str(product),
            window=pair_window,
            status=status,
            reason=reason,
        )
        self.record_outcome(outcome, fresh=True)
        details: dict[str, object] = {"station_id": station, "product_id": str(product)}
        if not settled:
            details["outcome_id"] = outcome.outcome_id
            details["inventory_scope"] = pair_scope.model_dump(mode="json")
        self.all_issues.append(
            Issue(
                severity="warning",
                code="source.no_match" if settled else "source.inventory_unresolved",
                message=reason,
                details=details,
                provider_id=provider_id,
            )
        )
