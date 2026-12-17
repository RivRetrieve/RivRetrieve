# Retire legacy live-runtime scaffolding and dead code

Remove unused legacy live-provider `fetch()` wrappers, finish replacing hardcoded `SourceRequestTarget` plumbing with the public planner helper from [#1240](https://github.com/RivRetrieve/RivRetrieve/issues/1240), and delete verified zero-caller runtime modules and helpers so the live runtime surface is clean before shared runtime helper extraction in [#1247](https://github.com/RivRetrieve/RivRetrieve/issues/1247).

This work is part of [Program #1239](https://github.com/RivRetrieve/RivRetrieve/issues/1239), grounded in [discussion #1245](https://github.com/RivRetrieve/RivRetrieve/issues/1245) and the audit in [#1214](https://github.com/RivRetrieve/RivRetrieve/issues/1214) (re-verified on `main` at `3af0bf30`, after [#1240](https://github.com/RivRetrieve/RivRetrieve/issues/1240), [#1243](https://github.com/RivRetrieve/RivRetrieve/issues/1243), and [#1244](https://github.com/RivRetrieve/RivRetrieve/issues/1244) landed). Implementing the changes below completes #1245; publishing this vision alone leaves #1245 open.

## Already completed on `main` (`3af0bf30`)

Two items originally noted in #1245 were already completed by #1240 and #1244 and require no further work:

- The 7 private `_merge_fetch_windows` imports are already migrated to public `merge_fetch_windows` (`src/rivretrieve/_internal/request_planning.py:473`).
- The 9 duplicated local `_request_target` helpers are already migrated to public `failure_targets_for_consumers` (`src/rivretrieve/_internal/request_planning.py:536`).

## Settled decisions and required changes

### 1. Retire all 26 legacy live-provider `def fetch(...)` wrappers

- **Repository fact:** All 26 live providers still define a module-level `def fetch(...)` wrapper (`src/rivretrieve/_internal/providers/ch_foen/official_fetch.py:263` and `fetch.py` in the other 25 live providers). None have any callers in `src/`. 24 providers have test references across 44 test files; only 2 (`be_wal`, `lt_lhmt`) have zero references anywhere:
  - 39 test files directly call a provider's `fetch()` wrapper.
  - 4 test files (`tests/test_at_ehyd_retrieval.py`, `tests/test_at_ehyd_retrieval_recorded.py`, `tests/test_ee_est_retrieval_recorded.py`, `tests/test_ie_opw_retrieval_recorded.py`) only attach a dead `fetch = staticmethod(fetch)` attribute to local test stage bundles.
  - `tests/test_source_singleton_contracts.py` is dedicated solely to testing the obsolete singleton guard on `ba_fhmzbih/fetch.py:130-131` (`BaFhmzbihRequestPlanner` already supports multi-station and multi-product batches).
- **Decision:** Delete all 26 `def fetch(...)` wrappers. Add a single generic planner-execution helper (e.g., `execute_planner_fetch`) in `tests/_planner_helpers.py` — which already holds test-only planner stubs — rather than shipping test-only convenience scaffolding in `src/rivretrieve/_internal/request_planning.py`.
- **Migration:**
  - Replace all direct test calls to provider `fetch()` (39 test files) with the shared test helper, passing a pre-configured planner instance where provider-specific options exist (for example, `ChFoenRequestPlanner(timestamp_precision=...)`).
  - Remove the dead `fetch = staticmethod(fetch)` imports/attributes in the 4 retrieval/recorded test files.
  - Delete `tests/test_source_singleton_contracts.py` as obsolete legacy-wrapper coverage.
  - Clean up any imports or `__all__` entries in provider modules that become unused after removing `fetch()`.

### 2. Finish migrating remaining hardcoded `SourceRequestTarget` plumbing

- **Decision:** Replace the 4 remaining direct `SourceRequestTarget(...)` instantiations across 3 live-provider planners with `failure_targets_for_consumers` from `src/rivretrieve/_internal/request_planning.py`:
  - `src/rivretrieve/_internal/providers/ch_foen/official_fetch.py:213`
  - `src/rivretrieve/_internal/providers/de_pegelonline/fetch.py:107`
  - `src/rivretrieve/_internal/providers/usgs_nwis/fetch.py:650, 670` (within `640-671`, preserving existing `t.members.values()` precedence via `explicit_targets` when present, falling back to `failure_targets_for_consumers((t.need,))` when `t.members` is empty).

### 3. Delete `decoders.py` outright

- **Repository fact:** `src/rivretrieve/_internal/decoders.py` has zero callers in `src/` and is exercised only by `tests/test_internal_decoders.py`. The canonical `UnsupportedSourceStructureError` contract was already settled and aligned across providers in #1240 and #1244.
- **Decision:** Delete `src/rivretrieve/_internal/decoders.py` and `tests/test_internal_decoders.py` outright rather than keeping or adapting unused wrappers. If genuine shared parsing duplication emerges later, it belongs in #1247.

### 4. Delete all 4 `issue_codes.py` modules

- **Repository fact:** Only 4/29 providers have an `issue_codes.py` module, and only 2 of their 27 enum members are used in `src/`:
  - `fr_hubeau/issue_codes.py` (0/6 used) and `lt_lhmt/issue_codes.py` (0/7 used): completely dead.
  - `br_ana/issue_codes.py` (1/8 used: `MISSING_DATA = "missing_data"` in `br_ana/parse.py:108, 192`).
  - `th_thaiwater/issue_codes.py` (1/6 used: `SOURCE_REQUEST_FAILED = "source_request_failed"` in `th_thaiwater/parse.py:73`, also imported in `tests/test_th_thaiwater_request_planning.py` and `tests/test_thaiwater_source_outcomes.py`).
  - The other 25/29 providers use plain canonical string literals.
- **Decision:** Delete all 4 `issue_codes.py` files. Inline the identical string literals `"missing_data"` in `br_ana/parse.py` and `"source_request_failed"` in `th_thaiwater/parse.py`, and update the two `th_thaiwater` test files to assert against `"source_request_failed"`.

### 5. Delete the 5 confirmed zero-caller runtime helpers

- Delete each verified zero-caller runtime helper (and any imports/exports left unused by its removal):
  - `src/rivretrieve/_internal/providers/no_nve/metadata.py:391` — `acquire_inventory`
  - `src/rivretrieve/_internal/providers/br_ana/inventory.py:299` — `source_inventory`
  - `src/rivretrieve/_internal/providers/fr_hubeau/fetch.py:443` — `next_url_from_response`
  - `src/rivretrieve/_internal/providers/usgs_nwis/catalogue_series.py:60` — `describe_catalogue` (`usgs_nwis/origins.py` and `usgs_nwis/generate_catalogue.py` use `retain_source_descriptions`, `modern_source_descriptions`, and `catalogue_claims`)
  - `src/rivretrieve/_internal/providers/ba_fhmzbih/parse.py:85` — `interpret_metadata_payload`, plus its unused re-export at `src/rivretrieve/_internal/providers/ba_fhmzbih/fetch.py:30`.
- **Test migration for `ba_fhmzbih`:** Repoint the two direct unit tests of `interpret_metadata_payload` — `tests/test_ba_fhmzbih_module.py:33-69` and `tests/test_provider_interpretation_adoption.py:323-330` — to exercise `interpret_metadata_group` (the actual runtime entry point) so coverage of canonical `source.unsupported_structure` failure emission and undeclared-product `FatalContractError` is preserved.

## Scope boundaries and exclusions

- **In scope:** The deletions, `SourceRequestTarget` call-site migrations, shared test helper in `tests/_planner_helpers.py`, test migrations, and cleanup of directly affected unused imports/`__all__` entries or contract tests.
- **Out of scope:** Behavioral changes to public APIs, provider wire formats, or emitted outcomes/issues; extracting new shared live-runtime helpers or memoization ([#1247](https://github.com/RivRetrieve/RivRetrieve/issues/1247)); `BulkStore` consolidation ([#1246](https://github.com/RivRetrieve/RivRetrieve/issues/1246)); offline catalogue tooling ([#1241](https://github.com/RivRetrieve/RivRetrieve/issues/1241), [#1242](https://github.com/RivRetrieve/RivRetrieve/issues/1242)); columnar parsing optimization ([#1248](https://github.com/RivRetrieve/RivRetrieve/issues/1248)); broad maintainer doc refreshes ([#1249](https://github.com/RivRetrieve/RivRetrieve/issues/1249)); and [#1236](https://github.com/RivRetrieve/RivRetrieve/issues/1236).

## Externally observable evidence of success

- Zero `def fetch(` definitions remain under `src/rivretrieve/_internal/providers/`, all 39 direct-caller test files pass via the shared helper in `tests/_planner_helpers.py`, the 4 dead `fetch = staticmethod(fetch)` stage-bundle attributes are removed, and obsolete `tests/test_source_singleton_contracts.py` is deleted.
- Zero direct `SourceRequestTarget(` instantiations remain in live-provider planners (`ch_foen`, `de_pegelonline`, `usgs_nwis` all use `failure_targets_for_consumers`).
- `src/rivretrieve/_internal/decoders.py`, `tests/test_internal_decoders.py`, all 4 `issue_codes.py` files, and all 5 listed dead helpers are absent from the repository, with `ba_fhmzbih` metadata failure and undeclared-product contract tests passing against `interpret_metadata_group`.
- `uv run pytest --logic-only`, `uv run ruff check`, and `uv run ty check src` all pass cleanly.

## Open to implementation

- Exact signature and parameter defaults of the generic planner-fetch helper in `tests/_planner_helpers.py`, provided it cleanly replaces all existing provider `fetch()` test calls without duplicating `ConsumerNeed` boilerplate across test files.
- Cleanup of any imports, helper aliases, or `__all__` entries that become unused once the targeted symbols are deleted.
