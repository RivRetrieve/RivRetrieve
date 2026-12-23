# Cached failure recovery and diagnostic supersession

Associated issue: https://github.com/RivRetrieve/RivRetrieve/issues/1483.
Implementing this vision completes that issue.

## Desired outcome

When a cached live fetch fails and a later retrieval recovers the requested interval—either with successful observations, a successful empty answer, or a complete empty inventory establishing absence—cache publication must retire the superseded failure and its error issue. After full recovery:

- Repeated `cache="reuse"` and `cache="refresh"` calls return only the current successful outcome, with no lingering error issue from the superseded failure.
- `on_issue="raise"` succeeds instead of raising `IssuePolicyError` until `clear_cache()`.
- No dead padding-only failure fragments or orphaned failure calls remain in the store after the requested interval recovers.
- Partial recovery retires only the recovered sub-interval and retains the exact uncovered failure remainder with its original retrieval instant, reason, and calls.

This restores the documented cache contract in `docs/usage.md` ("After full recovery, reuse does not repeat the superseded failure") across all live providers—including the 27 live providers whose parsers emit `COMPLETE` `InventorySnapshot` records directly (such as `uk_ea` and `uk_nrfa`).

## Root causes established in the repository

Investigation of `#1483` on `main` established three interlocking shared-engine bugs plus one scope-asymmetry gap:

1. **All-or-nothing window check in `_inventory_recovery` (`src/rivretrieve/_internal/store/authority.py`):**
   - Transport failures (`FailedSourceRequest`) store `FAILED` outcomes with `facts_ids=()`, and malformed-body or unidentified failures store `series_id=None`, `facts_ids=()`. Direct outcome-to-outcome supersession intentionally skips these and delegates to `_inventory_recovery`.
   - For native-axis providers with fetch padding (default `±2` days) or coarser source windows (e.g. full-month windows), provider parsers emit a `COMPLETE` `InventorySnapshot` carrying the padded/coarse `fetch_window`, while `_admit_parsed_payloads` (`src/rivretrieve/_internal/driver/pair_execution.py`) clips native-axis observations, outcomes, and `CoverageInterval` records to the requested window.
   - `_inventory_recovery` currently checks `not remainder(inventory.window, covered)` across the entire `inventory.window`. Because coverage is clipped to the requested window, the padding endpoints appear uncovered, so `_inventory_recovery` returns `()` and never supersedes the failure. The same all-or-nothing check also blocks partial recovery whenever a `COMPLETE` inventory spans a wider window than the recovered coverage.
   - Existing tests for `no_nve` and `usgs_nwis` continuous did not trigger this because `no_nve` emits `fetched.inventories` (whose reconciled windows are clipped in `_reconcile_acquired_inventories`) and `usgs_nwis` continuous uses `TimeAxis.UTC` (whose admitted coverage is not clipped to the native requested window).

2. **Missing `inventory_scope` on malformed-body, parsed, and empty/no-response failure issues (`src/rivretrieve/_internal/driver/pair_execution.py`, `src/rivretrieve/_internal/driver/ledger.py`):**
   - `_record_group_transport_failure` and `_process_pair_acquisition_events` (for `FailedSourceRequest`) attach `"inventory_scope": pair_scope` to issue `details`, which `compact_evidence` reads into `diagnostic_scopes`.
   - However, `_record_group_acquisition` attaches `"inventory_scope"` only when `issue.code in {"source.inventory_unresolved", "source.request_failed"}`—omitting `"source.unsupported_structure"`, `"source.acquisition_incomplete"`, and any other failure codes emitted via `SubdivisionStep` or lookup callbacks (such as `uk_ea` malformed readings).
   - Likewise, `_admit_parsed_payloads` never attaches `"inventory_scope"` to failure issues in `parsed.issues` (affecting `uk_nrfa` and other parsers), and both the no-response `UNRESOLVED` fallback in `_process_pair_acquisition_events` and `record_empty_pair_settlement` in `src/rivretrieve/_internal/driver/ledger.py` omit `"inventory_scope"` and `"outcome_id"`.
   - Without `"inventory_scope"`, `diagnostic_scope` is `None`; `_inventory_recovery` then rejects every `COMPLETE` inventory that has physical predicates (e.g. `rr.find(..., quantity="discharge")`) or an explicit restriction (`rr.pick(..., series_id=...)`).

3. **Unclipped native-axis failure outcomes on `SourceAcquisition.outcomes` (`src/rivretrieve/_internal/driver/pair_execution.py`):**
   - `FailedSourceRequest` and `parsed.outcomes` clip overlapping native-axis failure windows to the requested interval, whereas `_record_group_acquisition` records `fetched_index.non_empty_outcomes` directly without clipping.
   - Failures emitted on `SourceAcquisition.outcomes` with padded fetch windows (such as `uk_ea`'s `SubdivisionStep` malformed-body or limit-reached outcomes) therefore store failures covering the `±2` day padding. Once the requested window recovers, subtracting the clipped coverage would leave two dead padding-only failure fragments and retain the old failed source call in `manifest.json`.

4. **Asymmetry between cache reuse and failure retirement for broader scopes:**
   - Reuse (`_snapshot_matches` in `src/rivretrieve/_internal/driver/reuse.py`) treats a strictly broader `COMPLETE` inventory (`RestrictionKind.ALL` and `inventory.scope.predicates ⊆ requested_scope.predicates`) as sufficient to serve a narrower query from cache.
   - Failure retirement (`_inventory_recovery` in `src/rivretrieve/_internal/store/authority.py`) currently requires exact `inventory.scope == diagnostic_scope`. As a result, recovering via a broader unfiltered fetch allows subsequent narrower `cache="reuse"` queries to serve cached data while repeating the old failure.
   - Note that `tests/test_cache_authority.py::test_unknown_facts_require_complete_inventory_for_the_recorded_failure_scope` currently asserts that an inventory with `predicates=()` fails to retire a failure scoped to `predicates=(quantity="discharge",)`—even naming that variable `narrower` despite empty predicates being strictly broader.

## Settled decisions and requirements

### 1. Sub-interval recovery intersection in `_inventory_recovery`
- Compute the recovered intervals of a qualifying `COMPLETE` inventory as the intersection of `inventory.window` with the interval coverage of *every* `(member, fact)` pair in the inventory on `inventory.window.axis` (`inventory.window ∩ ⋂_{(m, f)} covered(m, f)`).
- Preserve absence-based recovery:
  - When `inventory.members` is empty (`()`), the qualifying `COMPLETE` inventory recovers all of `inventory.window` (subject to scope and freshness checks).
  - When `item.series_id is not None` and `item.series_id not in inventory.members`, a qualifying `COMPLETE` inventory for the failure's scope establishes that `item.series_id` has no matching record over `inventory.window` (for example, a failed `uk_ea` measure lookup followed by HTTP 404 `"No results found"` with `members=()`), and therefore retires `item` over `inventory.window` rather than skipping it.
- Never treat a member present in `inventory.members` that is absent from `inventory.member_facts` or carries an empty facts tuple as covered.
- Preserve freshness guarding against pre-failure inventories, and close two gaps where `retrieved_at` is unknown (`None`):
  - Recognize shared `source-call:` evidence between a `COMPLETE` inventory and a later successful outcome in `later`.
  - Recognize `inventory.snapshot_id in new_inventory_ids and item.outcome_id not in new_outcome_ids` (using the `new_inventory_ids` / `new_outcome_ids` already passed to `compact_evidence`) so a newly acquired `COMPLETE` empty inventory can retire an earlier transport failure (`retrieved_at=None`) even when no `_SUCCESS` outcome exists in `later`, while still preventing sibling failures in the same update or pre-failure inventories from retiring anything.

### 2. Broad-to-narrow scope subsumption aligned with `_snapshot_matches`
- When `diagnostic_scope` is present, a `COMPLETE` inventory matches for recovery when:
  - `inventory.scope.state is ScopeState.ACTIVE`,
  - `inventory.scope.provider_ids == diagnostic_scope.provider_ids`, `inventory.scope.station_ids == (item.station_id,)`, and `inventory.scope.product_ids == (item.product_id,)` (matching `_snapshot_matches`),
  - `set(inventory.scope.predicates).issubset(diagnostic_scope.predicates)`, and
  - either `inventory.scope.restriction is RestrictionKind.ALL`, or `inventory.scope` matches `diagnostic_scope`'s explicit restriction (`restriction`, `series_ids`, `variants`).
- A truly narrower inventory—such as one carrying extra physical predicates not present on `diagnostic_scope`, or an `EXPLICIT` inventory for an `ALL` failure—must **not** retire the failure.
- When `diagnostic_scope` is `None`, retain the conservative guard: an inventory with non-empty predicates must not match, and an `EXPLICIT` inventory matches only via the existing `requested_selector` check.
- Update `test_unknown_facts_require_complete_inventory_for_the_recorded_failure_scope` so it verifies both directions clearly: an inventory with extra predicates (genuinely narrower) is rejected, while a broader inventory with fewer/no predicates (covering all members and facts) retires the failure.

### 3. Consistent `inventory_scope` propagation for failure issues
- Attach `"inventory_scope"` consistently across all shared-driver failure-issue paths without mutating non-failure informational/quality issues:
  - `_record_group_acquisition`: attach `"inventory_scope"` (via `_acquisition_issue_scope`) for issues with `code in {"source.inventory_unresolved", "source.request_failed"}` and for any other issue associated with a `FAILED`/`UNSUPPORTED`/`UNRESOLVED` outcome in `fetched.outcomes`—matching by `details["outcome_id"]` when present, or by the same `(message == outcome.reason, station_id, product_id, series_id)` fallback used in `compact_evidence` (covering `source.unsupported_structure`, `source.acquisition_incomplete`, etc.).
  - `_admit_parsed_payloads`: attach `"inventory_scope": pair_scope` to parsed issues associated with `FAILED`/`UNSUPPORTED`/`UNRESOLVED` outcomes (by `outcome_id` or the same fallback rule, without overwriting an explicit `inventory_scope` if already present, and without touching non-failure notes).
  - `_process_pair_acquisition_events` (no-response `UNRESOLVED` fallback) and `src/rivretrieve/_internal/driver/ledger.py::record_empty_pair_settlement` (`UNRESOLVED` settlement): attach `"inventory_scope": pair_scope` and `"outcome_id": outcome.outcome_id` to the emitted `source.inventory_unresolved` issue.

### 4. Clip overlapping native-axis `SourceAcquisition` failure outcomes
- When recording `FAILED`, `UNSUPPORTED`, or `UNRESOLVED` outcomes from `SourceAcquisition.outcomes` (`fetched_index.non_empty_outcomes`), clip **overlapping native-axis** (`TimeAxis.NATIVE`) outcome windows to the pair's requested interval (`plan.interval`).
- Apply explicit, separate rules for the two edge cases:
  - Leave `TimeAxis.UTC` outcomes unclipped (matching `parsed.outcomes`, since UTC acquisitions carry their exact UTC bounds).
  - Keep wholly non-overlapping failures unclipped (matching `FailedSourceRequest`) rather than silently dropping them.
- When clipping changes an outcome's `window` and `outcome_id`, replace `group_state.acquisition` and rebuild `group_state.fetched_index` in addition to remapping all references to that `outcome_id` across `fetched.issues` (`details["outcome_id"]`), `fetched.inventories` (`retrieval-outcome:<id>`), `group_failure_outcomes_*`, and deferred inventory finalization so `_reconcile_and_finalize_group` and `_reconcile_acquired_inventories` never cite stale pre-clip IDs.

## Constraints and exclusions

- **Publication remains the sole owner of supersession:** Do not add read-time re-compaction or failure filtering on `cache="reuse"`. Consistent with `docs/design/observation-store-layout.md` and `src/rivretrieve/_internal/driver/store_cache.py`, committed manifests are read as published; any pre-existing store already affected before this fix clears on the next `cache="refresh"` or `clear_cache()`.
- **No change to cached rows or store format:** Keep native-axis rows and `CoverageInterval` records clipped to the requested window. Do not bump the accumulated store format revision.
- **Preserve all authority soundness boundaries:**
  - Different series identities, physical facts, or time axes must never supersede one another.
  - `INCOMPLETE` inventories and `coverage="observations"` rolling snapshots must never retire interval failures.
  - Sibling failures in the same update must not erase each other; failed refreshes must preserve held successful observations and coverage at their original retrieval instants.
  - Support-only outcomes (`supporting_outcomes`) must never become active diagnostics or trigger `on_issue`.
- **No provider-specific workarounds:** All fixes belong in the shared engine/store layer (`store/authority.py`, `driver/pair_execution.py`, and `driver/ledger.py`), not per-provider patches.

## Externally observable evidence of success

Implementation is complete when all source-independent checks (`uv run pytest --logic-only`, `uv run ruff check`, `uv run ruff format --check`, `uv run ty check src`) pass and automated tests cover:

1. **Unit coverage in `tests/test_cache_authority.py`:**
   - A `COMPLETE` inventory with a padded/wider window retires a failure over the covered sub-interval (both full recovery of a requested window inside padded bounds and partial recovery of a wider failure leaving exact remainder fragments).
   - Multi-member / multi-fact inventories recover only the intersection where *every* `(member, fact)` has interval coverage.
   - Unknown `retrieved_at` (`None`) still recovers when a `COMPLETE` inventory and later outcome share a `source-call:` reference, while an older pre-failure inventory still does not.
   - Scope subsumption: a broader `COMPLETE` inventory (`ALL` / subset of predicates) retires a narrower failure; a truly narrower inventory (extra predicates or `EXPLICIT` against `ALL`) does not.
   - Empty-member `COMPLETE` inventory recovery continues to pass.

2. **Public end-to-end cache recovery tests (synthetic transport through `rr.fetch`):**
   - Reproducing `#1483` on live providers with padded windows (including `uk_ea` and `uk_nrfa`):
     - Step 1: `rr.fetch(..., cache="reuse", on_issue="ignore")` with HTTP 400 records `failed` + `source.request_failed`.
     - Step 2: source recovers; repeat `cache="reuse"` returns observations, only the successful outcome, and no issues.
     - Step 3: repeat `cache="reuse"`, `cache="refresh"`, and `on_issue="raise"`—all succeed cleanly without `IssuePolicyError`, and `manifest.json` retains no stale failure outcomes, issues, or failed calls.
   - Malformed response body (`source.unsupported_structure`) on **filtered** (`quantity=...`, `frequency=...`, `statistic=...`) and **explicit** (`series_id=...`) selections for both `SubdivisionStep`-based (`uk_ea`) and `parse()`-based (`uk_nrfa`) failure paths recovers completely with zero leftover padding-only failure fragments in `manifest.json`.
   - Broader-scope recovery: a failed filtered fetch followed by a successful unfiltered `cache="reuse"` fetch retires the narrower failure so repeating the filtered query with `cache="reuse", on_issue="raise"` succeeds from cache with no error issue.

## Risks and edge cases to watch

- **Outcome ID remapping on clipped `SourceAcquisition.outcomes`:** `_record_group_acquisition` runs before per-pair processing; if a group has multiple station-product pairs, clipping each outcome must use that outcome's own pair interval (`plan.interval`). Replacing `group_state.acquisition` and rebuilding `group_state.fetched_index` alongside remapping `fetched.issues`, `fetched.inventories`, `deferred_*_inventories`, and `ledger.unadmitted_outcome_ids` / `supporting_outcomes` ensures `_reconcile_acquired_inventories` and manifest validation never see dangling `retrieval-outcome:` or `issue.details["outcome_id"]` references.
- **Unadmitted/non-overlapping outcomes:** Ensure clipping does not accidentally drop or corrupt `NO_MATCH` outcomes or failures whose window does not overlap the requested interval.
- **Closed microsecond interval arithmetic:** Use exact closed-interval arithmetic (for example via the existing `remainder` primitive in `src/rivretrieve/_internal/coverage.py`) so adjacent or overlapping coverage intervals join seamlessly without off-by-1-microsecond gaps.
