# Core-engine safety, pagination invariants and unsupported-structure contract

Fix shared engine safety defects and settle the core contracts that downstream efforts in [Program #1239](https://github.com/RivRetrieve/RivRetrieve/issues/1239) depend on. This work is grounded in [discussion #1240](https://github.com/RivRetrieve/RivRetrieve/issues/1240) and the triple-checked provider audit in [#1214](https://github.com/RivRetrieve/RivRetrieve/issues/1214) (verified on `main` at `551e1cbc`). Implementing the shared-engine changes below delivers #1240 as scoped; publishing this vision alone leaves #1240 open.

## Settled contracts and required changes

1. **Canonical `UnsupportedSourceStructureError` contract (`src/rivretrieve/_internal/provider_series.py:140-152`)**
   - Malformed or structurally unexpected source payloads map to `OutcomeStatus.FAILED` with `Issue(severity="error", code="source.unsupported_structure", ...)`.
   - `OutcomeStatus.UNSUPPORTED` remains reserved for validly parsed source series whose physical facts (quantity, unit, datum, or admission) are not supported.
   - Update `provider_series.py` (which backs the 7 mapped providers `ba_fhmzbih`, `cz_chmi`, `fr_hubeau`, `fr_hydroportail`, `lt_lhmt`, `pe_senamhi`, `th_thaiwater`, plus `dk_vanda` `discharge` and `temperature`) to emit `OutcomeStatus.FAILED` + `source.unsupported_structure`. Update directly impacted mapped-provider tests and core documentation (`docs/architecture.md` / relevant docstrings) to reflect the settled contract.

2. **Premature `COMPLETE` inventories (`src/rivretrieve/_internal/driver.py:3159-3163`)**
   - `_record_inventories(fetched.inventories, fresh=True)` currently runs before per-payload `parse()` (`driver.py:3480-3510`), allowing windowed `COMPLETE` snapshots from `fetched.inventories` to survive overlapping post-parse failures and poison cache/authority checks.
   - Prevent windowed `COMPLETE` snapshots in `fetched.inventories` from surviving an overlapping post-parse failure, matching the downgrade invariant already applied to `parsed.inventories` at `driver.py:3547-3571`.
   - Preserve windowless metadata-lookup inventories (such as `no_nve`'s `/Series` listing) and keep `_reconcile_acquired_inventories` plus `source-inventory:` dependency integrity intact (`tests/test_source_acquisition_inventory.py`, `src/rivretrieve/_internal/store/authority.py:95-103`, `driver.py:690-704`).

3. **Duplicate `FAILED` + `UNRESOLVED` on request failures (`src/rivretrieve/_internal/request_planning.py:709-746, 1032-1046`)**
   - Default `UNRESOLVED` emission for stopped or failed paginated groups currently checks only `not suppress_unresolved`, ignoring `page_acq.failed_requests` / `bucket.failed_requests`. Because `driver.py:3365-3375` converts each `FailedSourceRequest` into `OutcomeStatus.FAILED`, affected consumers receive both `FAILED` and `UNRESOLVED`.
   - Suppress default `UNRESOLVED` emission for any consumer already covered by a `FailedSourceRequest`, while continuing to emit `UNRESOLVED` for uncovered consumers.

4. **Explicit `BatchPaginationSpec` stop policy (`src/rivretrieve/_internal/request_planning.py:276-307`)**
   - Replace the two interacting booleans (`sanitize_on_stop`, `emit_unresolved_on_stop`) with an explicit stop-policy enum or literal (default: sanitize partial pages and emit default `UNRESOLVED` for non-failed consumers; non-default modes such as sanitize-only or preserve-partial require `finalize_chain is not None`).
   - Update the 4 existing paginated providers (`fr_hubeau`, `it_arpae`, `usgs_nwis`, `fi_syke`) and scheduler tests (`tests/test_shared_execution_scheduler.py:912-947`) as required by the new signature.
   - Note: `fi_syke` currently sets `sanitize_on_stop=False, emit_unresolved_on_stop=False` with `finalize_chain=None`, which becomes invalid under the new contract; move `fi_syke` onto the default stop policy here (do not add a temporary `finalize_chain` to preserve silent-stop) and update its directly impacted silent-stop test expectations in `tests/test_provider_interpretation_adoption.py` (full `fi_syke` parse, cycle, and boolean-coercion fixes remain in #1243). `usgs_nwis` already provides `finalize_chain` returning `ChainFinalization(suppress_default_unresolved=True)`.

5. **Stopped paginated pages with empty `interpretations={}` (`src/rivretrieve/_internal/request_planning.py:632-643`)**
   - When `step.stop_reason is not None` and `not step.interpretations`, emit empty `InterpretedPayload` entries for all consumers so `driver.py:3480-3486` does not fall back to `provider.parse()` and emit conflicting outcomes or duplicate issues (the `it_arpae` Eve page-2+ hazard).
   - Preserve fallback to `provider.parse()` on non-stopped pages with `interpretations={}`.

6. **Deduplication equality for `pagination` / `subdivision` specs (`src/rivretrieve/_internal/request_planning.py:1347-1359`)**
   - Keep strict value-equality checks on `pagination` and `subdivision` so per-request closures that capture a single consumer cannot silently merge and drop sibling consumers (the `ch_foen` hazard).
   - Improve mismatch diagnostics (naming the mismatched `pagination` / `subdivision` spec and closure-dedup hazard) without relaxing equality; provider-local refactors and any stateless spec helpers for `ch_foen`, `usgs_nwis`, and `it_arpae` remain in #1243 and #1244.

7. **Safe `retain_bytes=False` byte wiping (`src/rivretrieve/_internal/page_acquisition.py:134-135`)**
   - Wipe `content=b""` only when `not retain_bytes` **and** the page actually produced an interpretation.
   - Repository fact: `_execute_paginated_group._step` (`request_planning.py:644-650`) returns `PageStep(parsed=None, ...)` while recording per-pair interpretations in `page_interpretations`, so `acquire_pages` requires an explicit interpretation signal rather than checking only `step.parsed is not None`. Also note `driver.py:3024` currently passes `retain_bytes=True`, so tests must exercise `retain_bytes=False` directly.

8. **Public shared planning helpers (`src/rivretrieve/_internal/request_planning.py:459, 519-535`)**
   - Expose `merge_fetch_windows` and scope-aware `failure_targets_for_consumers` publicly. Retain thin private aliases (`_merge_fetch_windows`, `_failure_targets_for_consumers`) if needed until downstream efforts migrate provider call sites.

9. **Safe bulk batch-stream closing (`src/rivretrieve/_internal/store/compiler.py:587, 751-757`, `src/rivretrieve/_internal/store/certification.py:481, 562-565`)**
   - Close `stream.batches` and `expected_stream.batches` in `finally` guarded with `getattr(batches, "close", None)`. Do not use bare `contextlib.closing(...)`, because plain iterators (such as `iter(list)` in tests) lack `.close()`.

## Scope boundaries and exclusions

- **In scope:** Core engine modules (`driver.py`, `request_planning.py`, `page_acquisition.py`, `provider_series.py`, `store/compiler.py`, `store/certification.py`), core docs/docstrings where contracts changed, and the minimum directly impacted callers and tests required by those contract and signature changes.
- **Out of scope:**
  - Provider-local crash, truncation, and cache-corruption fixes in [#1243](https://github.com/RivRetrieve/RivRetrieve/issues/1243) (`fi_syke` uncaught `parse()`/cycle/bool, `it_arpae` page-1 isolation, `dk_vanda` stage snapshots, `uk_nrfa`, `be_wal`/`bg_nimh`/`si_arso`/`no_nve`/`au_bom`/`ch_foen`/`ee_est`).
  - Provider batch-isolation, window-rendering, and outcome-contract alignments in [#1244](https://github.com/RivRetrieve/RivRetrieve/issues/1244) (`ba_fhmzbih` local `_metadata_failure`, `ch_foen` missing `Issue`, provider `_merge_fetch_windows`/`_request_target` call-site migrations).
  - Legacy live-runtime retirement ([#1245](https://github.com/RivRetrieve/RivRetrieve/issues/1245)), `BulkStore` provider fixes ([#1246](https://github.com/RivRetrieve/RivRetrieve/issues/1246)), shared live helpers ([#1247](https://github.com/RivRetrieve/RivRetrieve/issues/1247)), and [#1236](https://github.com/RivRetrieve/RivRetrieve/issues/1236).

## Externally observable evidence of success

- Focused logic-only tests (developed test-first) covering every contract and fix above, including negative and edge cases:
  - `provider_series.py` emitting `OutcomeStatus.FAILED` + `source.unsupported_structure` on `UnsupportedSourceStructureError` while preserving `OutcomeStatus.UNSUPPORTED` for unadmitted physical facts.
  - Windowed `fetched.inventories` downgraded to `INCOMPLETE` on overlapping post-parse failure, while windowless metadata-lookup inventories remain intact and reconciled with valid `source-inventory:` references.
  - Per-consumer `failed_requests` suppressing duplicate `UNRESOLVED` while leaving uncovered consumers `UNRESOLVED`.
  - `BatchPaginationSpec` rejecting silent-stop configurations without `finalize_chain` and accepting valid stop policies.
  - Stopped paginated pages with `interpretations={}` suppressing `driver.py` fallback `provider.parse()`, while non-stopped pages with `interpretations={}` still fall back.
  - Strict deduplication mismatch behavior on differing `pagination` / `subdivision` specs.
  - `acquire_pages(..., retain_bytes=False)` preserving raw bytes when uninterpreted and wiping bytes when interpreted (both single-page `step.parsed` and paginated per-pair interpretations).
  - Public `merge_fetch_windows` and `failure_targets_for_consumers` behavior.
  - `compile_store_batches` and `_verify_streamed_read_back` closing closable batch iterators on consumer error and succeeding on plain iterators lacking `.close()`.
- Clean verification runs:
  - `uv run pytest --logic-only`
  - `uv run ruff check`
  - `uv run ruff format --check`
  - `uv run ty check src`

## Left to implementation

- Exact enum/literal name and member names for the `BatchPaginationSpec` stop policy.
- Exact mechanism for signaling from `_execute_paginated_group._step` to `acquire_pages` that a page was interpreted when `retain_bytes=False`.
- Exact helper factoring in `driver.py` for deferring or downgrading windowed `fetched.inventories` without breaking `source-inventory:` provenance links.
