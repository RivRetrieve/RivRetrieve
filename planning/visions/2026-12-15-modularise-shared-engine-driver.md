# Modularise Shared Engine Driver

**Associated issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1273 (completing this vision completes #1273).

## Outcome and Why It Matters

Replace the monolithic `src/rivretrieve/_internal/driver.py` (4,827 lines, including a 1,829-line `drive()` function) with a focused `src/rivretrieve/_internal/driver/` subpackage organized around its existing internal responsibilities. Keep `drive()` and `drive_store()` as thin top-level orchestration entry points delegating to explicit phase helpers.

The shared engine's stage seams in `docs/architecture.md` are well-defined, but `driver.py` currently combines provenance construction, reuse planning, inventory reconciliation, contribution composition, group acquisition/parse dispatch, and multi-phase orchestration in one file. Separating these responsibilities into focused submodules makes engine work faster to navigate, reason about, review, and test in isolation—for both humans and agents.

## Scope and Exclusions

- **In scope:** `src/rivretrieve/_internal/driver.py` → `src/rivretrieve/_internal/driver/` subpackage, plus updating internal callers and test imports/monkeypatches affected by the move.
- **Explicit exclusions:**
  - `src/rivretrieve/_internal/selection.py` (~3,581 lines) and `src/rivretrieve/_internal/discovery.py` (~2,507 lines) are separate future work.
  - No semantic or behavioral changes; this is a pure structural refactor.
  - Do not modify `src/rivretrieve/_internal/store/` contracts or leak store manifest internals into driver modules. (Issue #1159, observation-store manifest v13 redesign, is an open discussion with no active PRs and is scoped to `_internal/store/`; keeping the `store/` boundary untouched avoids collision.)
  - Do not split `tests/test_internal_driver.py` (2,533 lines) as part of this effort; update only imports, monkeypatch targets, and any targeted unit tests needed to cover newly exposed seams.

## Settled Decisions

1. **Subpackage layout (`src/rivretrieve/_internal/driver/`):**
   Convert `driver.py` into a subpackage matching `src/rivretrieve/_internal/store/` and `src/rivretrieve/_internal/catalogues/`. Organize submodules along the natural responsibility seams already present in `driver.py`:
   - **Provenance and call ordering** (currently L182–L390, L2580–L2686): `_origin_call`, `_attempt_call`, `_PayloadProvenance`, `_payload_calls`, `_provenance_with_payload_origins`, `_SourceResponseTransport`, `_provenance_with_calls`, `_order_support_calls`, `_calls_with_failed_acquisitions`, `_unique_calls`, and call-identity/dependency helpers.
   - **Reuse planning and inventory reconciliation** (currently L690–L1661): `_ReusePlan`, `_complete_inventory`, `_snapshot_matches`, `_bind_acquisition_evidence`, `_reconcile_acquired_inventories`, `_covered_facts`, `_explicit_reuse`, `_reusable_snapshot`, `_issue_in_scope`, `_held_outcomes`, `_inventory_in_request`, `_held_issues`, `_project_returned_evidence`, `_finite_selector_assessments`.
   - **Contribution composition and failure exclusion** (currently L1704–L2135): `_BypassContribution`, `_split_contribution`, `_compose_contributions`, `_combine_replacements`, `_combine_bypass_contributions`, `_authorize_fact_retirement`, `_exclude_failed_rows*`, `_failed_interval_scopes`, `_failure_affects`.
   - **Group acquisition and parse dispatch** (currently L2136–L2507): `_PairRetrieval`, `_AcquisitionIndex`, `_index_source_acquisition`, `_AcquiredGroup`, `_acquire_group`, `_finalize_fetched_windowed_inventory`, `_effective_pair_payload`, `_all_plans_interpreted`, `_snapshot_has_overlapping_failure`.
   - **Top-level orchestration and window/row helpers:** Decompose `drive()` (L2715–L4543) into explicit phase helpers while keeping `drive()` and `drive_store()` (L4546–L4827) as thin engine entry points, alongside the provider protocols (`SharedParseProvider`, `PlannedAcquisitionProvider`, `TransportWindowDeclarationProvider`) and narrow window/clipping/validation helpers (`_requested_interval`, `_padded_interval`, `_clip_native*`, `_exclude_native_intervals*`, `_require_fetch_window_contains_requested`, `_require_canonical_rows_within_requested`, `_source_failure_issue`).

2. **Clean module boundaries (no private re-export shims):**
   `src/rivretrieve/_internal/driver/__init__.py` exports only the real driver boundary (`drive`, `drive_store`, and the provider protocols). Do not carry compatibility re-export shims for moved private `_helpers` on `driver/__init__.py`. Migrate internal callers (`registry.py`, `discovery.py`) and tests to import from (and monkeypatch on) the owning submodules directly.

3. **Narrow, explicit dependencies:**
   Follow `AGENTS.md`: give each submodule and `drive()` phase helper a clear responsibility and pass only the explicit, narrow inputs and outputs its operations need rather than a broad configuration bag.

## Repository Facts Learned During Discovery

- **Internal `src/` callers of `rivretrieve._internal.driver`:**
  - `src/rivretrieve/_internal/registry.py` imports `PlannedAcquisitionProvider`, `_finite_selector_assessments`, `drive`, `drive_store`.
  - `src/rivretrieve/_internal/record_observations.py` imports `drive`.
  - `src/rivretrieve/_internal/discovery.py` imports `_padded_interval` (L1948) and `_unique_calls` (L2058).
- **Test coupling:**
  - ~55 test files import `drive`, `drive_store`, or provider protocols from `rivretrieve._internal.driver` (these remain valid unchanged via `driver/__init__.py`).
  - ~15 test files directly import or access moved private helpers (`_reusable_snapshot`, `_covered_facts`, `_padded_interval`, `_calls_with_failed_acquisitions`, `_order_support_calls`, `_combine_replacements`, `_bind_acquisition_evidence`, `_issue_in_scope`, `_source_failure_issue`, `_secret_call`, `_clip_native`, `_exclude_native_intervals`, `_requested_interval`, `_SourceResponseTransport`, `_require_canonical_rows_within_requested`, `_PairRetrieval`, `_acquire_group`, `_provenance_with_payload_origins`, `_public_issues`, `_issue_with_acquisition_references`).
  - 3 test files (`test_acquisition_composition.py`, `test_no_nve_request_planning.py`, `test_shared_source_request_planning.py`) rely on transitive re-exports from `driver.py` (`RowsSchema`, `filter_native_with_annotations_by_expr`, `RenderedWindow`, `RequestedInterval`, `_make_fetch_window`) and will need to import them from their actual owning modules.
  - 7 test files (`test_internal_driver.py`, `test_au_bom_interpretation_handoff.py`, `test_public_series_cache.py`, `test_internal_registry.py`, `test_shared_product_decoding.py`, `test_be_wal_retrieval.py`, `test_series_driver.py`) use `monkeypatch.setattr(driver_module, ...)` on `convert`, `assemble`, `accumulate`, `plan_windows`, `execute_planned_acquisition`, `ReceiptEntry`, `_FETCH_WINDOW_PADDING`, and `_acquire_group`.
- **Subtle driver internals:** `driver.py` currently captures module-level references `_REAL_EXECUTE_PLANNED_ACQUISITION = execute_planned_acquisition` and `_DEFAULT_CONVERT = convert` (L140–L142), and `drive()` uses nested closure helpers (`_record_definitions`, `_record_outcome`, `_record_outcomes`, `_index_inventory_snapshot`, `_record_inventories`, `_remap_inventory_evidence`, `_record_empty_pair_settlement`, `retain_held_successes`) mutating shared local state across phases.

## Constraints and Verification

- **Behavioral invariance:** Preserve all stage contracts, failure-isolation semantics, partial-result guarantees, provenance/receipt authorship, and store reuse/accumulation behavior.
- **Required checks:**
  - `uv run pytest --logic-only` passes with zero regressions.
  - `uv run ty check src` passes cleanly.
  - `uv run ruff check` and `uv run ruff format --check` pass cleanly.
- **Structural evidence of success:**
  - `src/rivretrieve/_internal/driver.py` is replaced by `src/rivretrieve/_internal/driver/` with cohesive submodules, no circular imports, and no private re-export shims in `__init__.py`.
  - `drive()` and `drive_store()` read as concise top-level phase pipelines rather than a 1,800-line monolith.

## Material Risks

- **Monkeypatch targeting:** Moving stage calls (`convert`, `assemble`, `accumulate`, `plan_windows`, `execute_planned_acquisition`, `ReceiptEntry`, `_FETCH_WINDOW_PADDING`, `_acquire_group`) into submodules will break `monkeypatch.setattr(driver_module, ...)` unless those tests are updated to patch the owning submodule (and any sentinel comparisons like `_REAL_EXECUTE_PLANNED_ACQUISITION` / `_DEFAULT_CONVERT` stay consistent with where calls happen). In particular, `_FETCH_WINDOW_PADDING` is read in `_padded_interval`, `drive()`, and `drive_store()`; keep a single owning binding (or pass it explicitly) rather than importing it by value across modules so patching does not silently miss callers.
- **Control-flow drift in `drive()`:** `drive()` has subtle ordering invariants around deferred windowed `COMPLETE` inventories, transaction-level failures restoring held concrete successes before admitting partial page rows, rolling-publication supersession, and per-payload annotation gating. Preserve these exact ordering invariants when extracting phase helpers.

## Left Open to the Implementing Agent

- Exact submodule filenames inside `src/rivretrieve/_internal/driver/` and whether helpers promoted to inter-module contracts within `driver/` drop their leading underscore.
- Exact phase-helper decomposition and state representation inside `drive()`.
- Delivery granularity: whether to land as one cohesive PR or two staged PRs (extract helper modules first, then decompose `drive()`).
