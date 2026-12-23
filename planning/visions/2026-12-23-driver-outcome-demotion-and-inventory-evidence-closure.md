# Driver Outcome Demotion and Inventory Evidence Closure

Associated issue: [RivRetrieve/RivRetrieve#1626](https://github.com/RivRetrieve/RivRetrieve/issues/1626). Implementing this vision completes `#1626` (the follow-up `v0.3.2` patch release is tracked separately after this fix lands on `main`).

## Outcome and why it matters

Fetching an explicitly narrowed selection (`rr.pick(..., series_id=[...])` or `variant=[...]`) must never crash with `FatalContractError: Inventory references an unknown acquisition outcome` when one or more provider chunks return empty, nor leak duplicate active selector-assessment outcomes into accumulated cache stores.

Today, any provider whose acquisition emits `RetrievalOutcome` records carrying `requested_selector` alongside a `COMPLETE` inventory (most visibly `es_aca` on any empty chunk, and potentially `usgs_nwis` when an overlapping `COMPLETE` inventory exists), or any provider emitting out-of-scope concrete-`series_id` outcomes via `SourceAcquisition.outcomes`, can trip a referential-integrity crash in `project_evidence` on `cache="bypass"` or cold `cache="reuse"` (regardless of `receipts`), and can persist duplicate active `NO_MATCH`/`UNRESOLVED` outcomes in accumulated stores.

Fixing the root cause in the shared engine driver closes this entire class of failure across all current and future providers while keeping `project_evidence`, `compact_evidence`, and store metadata validation strictly intact.

## Repository facts established during investigation

These verified findings refine the initial root-cause hypothesis in `#1626` so the implementing agent does not chase the wrong filter:

1. **`_result_metadata` did not drop `es_aca`'s `series_id=None` outcome.**
   In `src/rivretrieve/_internal/driver/reuse.py` (`_result_metadata`), `item.series_id is None` is explicitly retained whenever `(item.station_id, ProductId(item.product_id)) in requested_pairs`.
2. **The direct trigger of `#1626` is `_finite_selector_assessments` mutating `ledger.outcomes` without demotion.**
   - For an empty chunk under an explicit `series_id` or `variant` scope, `es_aca`'s `build_consumer_settlement` (`src/rivretrieve/_internal/providers/es_aca/parse.py`) emits an empty `COMPLETE` `InventorySnapshot` plus a `NO_MATCH` `RetrievalOutcome` with `requested_selector=RequestedSelector(...)`.
   - `_record_group_acquisition` (`src/rivretrieve/_internal/driver/pair_execution.py`) records `fetched_index.non_empty_outcomes` directly into both `ledger.outcomes` and `ledger.fresh_outcomes`.
   - `_reconcile_acquired_inventories` (`src/rivretrieve/_internal/driver/reuse.py`) attaches `'retrieval-outcome:<outcome_id>'` for every time-overlapping outcome in `scoped_outcomes` to the reconciled `InventorySnapshot.evidence` (and in multi-chunk fetches, a merged `COMPLETE` inventory references the chunk inventories).
   - Next, `drive()` (`src/rivretrieve/_internal/driver/orchestration.py`) runs `_finite_selector_assessments` (`src/rivretrieve/_internal/driver/reuse.py`), whose opening lines unconditionally strip every `item.requested_selector is not None` record from `ledger.outcomes` in-place:
     - It does **not** move stripped outcomes into `ledger.supporting_outcomes` candidates, leaving dangling `'retrieval-outcome:...'` links on the reconciled inventories.
     - It does **not** remove stripped outcomes from `ledger.fresh_outcomes`, causing `_publish_accumulated_store` / `accumulate()` to persist **duplicate active `NO_MATCH`/`UNRESOLVED` outcomes** (both the provider's original outcome and `_finite_selector_assessments`'s replacement) into the cache store.
     - It does **not** update `ledger.outcomes_by_pair`.
   - On single-chunk empty requests, `_finite_selector_assessments` mints a new synthetic `NO_MATCH` with a different `outcome_id` (and `calls=()`). On multi-chunk (data + empty) requests, the picked `series_id` is already represented by the non-empty chunk's `SUCCESS`, so no replacement is generated. In both cases, `_project_returned_evidence` -> `project_evidence` (`src/rivretrieve/_internal/store/authority.py`) walks `retained_inventories`, encounters the deleted `'retrieval-outcome:<id>'` in neither `outcomes` nor `supporting_outcomes` (nor `held` on `bypass`/cold `reuse`), and raises `FatalContractError`.
   - On a subsequent warm `cache="reuse"` read in the multi-chunk case, `accumulate()` had already succeeded (because `ledger.fresh_outcomes` still held the stripped outcome) and `compact_evidence` demoted it into `supporting_outcomes`, which is why the failure appears only on `cache="bypass"` and cold `cache="reuse"`.
3. **Sibling gap in `_result_metadata` and `_record_group_acquisition`:**
   - Unlike `parsed.outcomes`—which `_admit_parsed_payloads` (`src/rivretrieve/_internal/driver/pair_execution.py`) filters by window and `pair_scope` and explicitly moves inventory-referenced unadmitted outcomes into `ledger.supporting_outcomes` (tested by `tests/test_padding_inventory_support.py`)—`SourceAcquisition.outcomes` (`fetched.outcomes`) enter `ledger.outcomes` unfiltered, get cited by reconciled inventories, and are later filtered by `_result_metadata` without forwarding excluded outcomes as `supporting_outcomes` candidates to `_project_returned_evidence`.
4. **Provider audit:**
   - Only `es_aca` (`src/rivretrieve/_internal/providers/es_aca/parse.py`) and `usgs_nwis` (`src/rivretrieve/_internal/providers/usgs_nwis/fetch.py`) currently emit `RetrievalOutcome` records with `requested_selector` set, and both have lower-level acquisition unit tests explicitly asserting that behavior (`tests/test_es_aca_retrieval.py` and `tests/test_usgs_observation_acquisition.py`).
   - Multiple providers (`es_aca`, `usgs_nwis`, `be_wal`, `ee_est`, `se_smhi`, `is_imo`) emit acquisition-level outcomes via `ChainFinalization` or plan `finalize` hooks that flow through `SourceAcquisition.outcomes`.
   - Other outcome-mutating paths in `drive()` and `drive_store()` (`_compose_contributions` in `contributions.py`, `_publish_accumulated_store` in `store_cache.py`, and `drive_store` in `orchestration.py`) were checked and do not orphan inventory references.

## Settled decisions and root-level scope

The fix lives **entirely in the shared engine driver** (`src/rivretrieve/_internal/driver/`). It enforces one uniform outcome-demotion invariant across `drive()`: whenever the driver removes or excludes a recorded outcome from active `outcomes`, it must cleanly demote that outcome so retained inventories remain closed and stale active outcomes do not leak into the store.

1. **Demote replaced `requested_selector` outcomes cleanly in `_finite_selector_assessments` / `_EvidenceLedger`:**
   - Remove stripped `requested_selector` outcomes from `ledger.outcomes`, `ledger.fresh_outcomes`, and `ledger.outcomes_by_pair`.
   - Preserve stripped outcomes as `supporting_outcomes` candidates (for both `_project_returned_evidence` and `_publish_accumulated_store`) so `project_evidence` and `compact_evidence` retain them **if and only if** a retained inventory cites them (directly or transitively), and prune them otherwise.
2. **Close scope/pair-filtered outcomes after `_result_metadata`:**
   - Supply any outcome present in `ledger.outcomes` that `_result_metadata` excludes from `retained_outcomes` as a `supporting_outcomes` candidate to `_project_returned_evidence` (which calls `project_evidence`, already computing exact transitive closure over `retained_inventories` and dropping unreferenced records).
3. **Avoid linking throwaway `requested_selector` `NO_MATCH` outcomes in `_reconcile_acquired_inventories`:**
   - `_reconcile_acquired_inventories` never uses `NO_MATCH` outcomes in its completeness or coverage checks (`SUCCESS`, `EMPTY`, `FAILED`, `UNSUPPORTED`, and `UNRESOLVED` drive those checks).
   - Do not attach `'retrieval-outcome:<id>'` references for `OutcomeStatus.NO_MATCH` outcomes carrying `requested_selector is not None` onto reconciled `InventorySnapshot.evidence`—those outcomes are unconditionally replaced whole-window by `_finite_selector_assessments`.
   - Keep all `SUCCESS`, `EMPTY`, `FAILED`, `UNSUPPORTED`, and `UNRESOLVED` links (including `requested_selector` failures/unresolved diagnostics) and raw `source-call:` provenance intact.
   - Because decision (1) also demotes stripped `requested_selector` outcomes to `supporting_outcomes` candidates, even if a provider directly attaches a `'retrieval-outcome:...'` reference to its own `InventorySnapshot.evidence`, the driver still closes it cleanly without crashing.

## Scope boundaries and explicit exclusions

- **In scope:** Shared driver fix in `src/rivretrieve/_internal/driver/` (`ledger.py`, `reuse.py`, `orchestration.py`, and related driver helpers as needed) plus logic-only regression tests covering both the general driver invariant and `es_aca` single-chunk/multi-chunk reproducers.
- **Explicitly excluded:**
  - **No provider-specific workarounds** in `es_aca`, `usgs_nwis`, or other provider packages; existing provider acquisition tests (`tests/test_es_aca_retrieval.py`, `tests/test_usgs_observation_acquisition.py`) must remain green without altering provider contracts.
  - **No weakening of authority or store validation** in `project_evidence`, `compact_evidence`, or `_validate_metadata`. Genuine dangling `'retrieval-outcome:...'` references must still raise `FatalContractError`.
  - **No `v0.3.2` release changes** (version bump in `pyproject.toml`/`uv.lock`, tags, or release artifacts). Release `0.3.2` is a separate follow-up step once this fix is merged to `main`.

## Constraints

- **Source fidelity and separation of concerns:** `supporting_outcomes` must remain strictly separate from active `outcomes`, row coverage, and caller `on_issue` policy, matching `docs/design/observation-store-layout.md` and `tests/test_padding_inventory_support.py`. Never fabricate `EMPTY` outcomes or `SourceSeries` definitions for unobserved `response`-origin `series_id`s.
- **Store consistency:** Accumulated stores must not retain duplicate active `NO_MATCH` or `UNRESOLVED` outcomes for the same selector when `_finite_selector_assessments` replaces a provider-emitted `requested_selector` outcome.
- **Testing & checks:** Follow `AGENTS.md`—use `uv run --frozen` (rewriting `uv.lock` only if dependencies change, which should not occur), pass `uv run pytest --logic-only`, `uv run ruff format --check`, `uv run ruff check`, and `uv run ty check src`.

## Externally observable evidence of success

1. **`es_aca` single-chunk empty window** with `rr.pick(..., series_id=[<concrete_response_id>])` (and `variant=[...]`) across `cache="bypass"` and cold `cache="reuse"` (`receipts=False` and `receipts=True`):
   - Returns an `ObservationResult` with 0 rows instead of raising `FatalContractError`.
   - Active `outcomes` contains one whole-window `OutcomeStatus.NO_MATCH` carrying the `requested_selector`; `supporting_outcomes` is empty `()`; `issues` carries one `source.no_match` warning; `provenance.calls_made` retains the HTTP call via the `COMPLETE` empty inventory's `source-call:` evidence.
   - In `cache="reuse"`, the committed store manifest holds one `NO_MATCH` outcome (no duplicate active `NO_MATCH`) and passes store integrity inspection.
2. **`es_aca` multi-chunk window (1 non-empty chunk + 1 empty chunk, in either order)** with `rr.pick(..., series_id=[<concrete_response_id>])` across `cache="bypass"` and cold/warm `cache="reuse"` (`receipts=False` and `receipts=True`):
   - Returns all observations from the non-empty chunk(s) without raising `FatalContractError`.
   - Active `outcomes` contains `OutcomeStatus.SUCCESS` for the observed chunk; `supporting_outcomes` is empty `()`; `issues` is empty `()` (succeeds even with `on_issue="raise"`).
   - A subsequent warm `cache="reuse"` call over the same window serves the full window with zero network requests.
3. **General shared-driver invariants (synthetic logic-only provider tests):**
   - A provider emitting a `requested_selector` outcome that is *directly* cited by its own `InventorySnapshot.evidence` succeeds without `FatalContractError`, demotes the replaced outcome to `supporting_outcomes`, does not duplicate it as an active outcome in `cache="reuse"`, and keeps `supporting_outcomes` inert with respect to `on_issue` and coverage.
   - A provider emitting an out-of-scope concrete-`series_id` outcome in `SourceAcquisition.outcomes` that is cited by a retained inventory succeeds under an explicit `SeriesScope` without `FatalContractError`, with the excluded outcome demoted to `supporting_outcomes` (and its `SourceSeries` definition retained so `ObservationResult` validation passes).
   - A genuinely unknown `'retrieval-outcome:...'` reference in an inventory still raises `FatalContractError`.
4. **Full quality gates:** `uv run pytest --logic-only`, `uv run ruff check`, `uv run ruff format --check`, and `uv run ty check src` all pass.

## Open to implementation

- Exact helper factoring and signatures across `src/rivretrieve/_internal/driver/ledger.py`, `reuse.py`, and `orchestration.py` (for instance, whether `_finite_selector_assessments` receives the ledger or returns replaced outcomes alongside generated ones, and how supporting-outcome candidates are deduplicated before `_project_returned_evidence` and `_publish_accumulated_store`).
- Exact placement of new logic-only tests across existing driver/store contract test modules and `tests/test_es_aca_retrieval.py`.
