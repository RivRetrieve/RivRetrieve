# Fix `uk_nrfa` Cached-Reuse Test and Retention `requested_at` Contract

- **Associated issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1288
- **Completion relationship:** Implementing this vision completes issue #1288. Publishing this document leaves the issue open.

## Problem and Desired Outcome

`tests/test_uk_nrfa_retrieval.py::test_drive_shared_peak_prerequisite_receipts_partial_failures_and_store_reuse` fails deterministically during its second `cache="reuse"` phase with:

```text
AssertionError: Unexpected transport call on cached reuse: https://nrfaapps.ceh.ac.uk/nrfa/ws/station-info
```

The failure is a 30-day retention-clock time bomb caused by two interacting defects:

1. `uk_nrfa` declares `CacheConfig(max_retention=timedelta(days=30))` in `src/rivretrieve/_internal/providers/uk_nrfa/config.py` (per NRFA Terms clause 3.5). In `tests/test_uk_nrfa_retrieval.py`, `_ok_response()` hardcodes `retrieved_at=datetime(2026, 11, 16, 14, 0, tzinfo=UTC)`, while `test_drive_shared_peak_prerequisite_receipts_partial_failures_and_store_reuse` invokes `driver_module.drive(..., cache="reuse", store=store)` with `ObservationProvenance(source="test", provider_id=ProviderId("uk_nrfa"), request={})` (leaving `requested_at=None`).
2. `_load_store_state()` in `src/rivretrieve/_internal/driver/store_cache.py` silently falls back to `_SystemClock().utcnow()` when `provenance.requested_at is None` during retention evaluation.

Once wall-clock UTC crossed `2026-12-16T14:00:00Z` (30 days after `2026-11-16T14:00:00Z`), the first `drive(...)` call computed `retention_cutoff = now - 30d > 2026-11-16T14:00:00Z`, causing `_publish_accumulated_store()` to immediately evict station `82001`'s freshly written entries (leaving only station `999999`'s failed outcomes, which have `retrieved_at=None`, in the manifest). The subsequent `cache="reuse"` call therefore found no reusable snapshot for `82001` and issued a live `/station-info` lookup against `no_call_transport`. This also explains why earlier runs before `2026-12-16T14:00:00Z` (such as the worktree run at `2f7aa11b` noted in issue #1288) passed while runs after that instant fail deterministically.

**Desired outcome:** `test_drive_shared_peak_prerequisite_receipts_partial_failures_and_store_reuse` is independent of wall-clock time and passes permanently, and the internal driver enforces an explicit, timezone-aware `provenance.requested_at` whenever retention evaluation applies instead of silently discovering wall-clock time.

## Verified Repository Facts

- `src/rivretrieve/_internal/providers/uk_nrfa/config.py` (`lines 69-81`) configures `cache=CacheConfig(max_retention=timedelta(days=30))`. `uk_nrfa` is currently the only provider declaring `max_retention`.
- `src/rivretrieve/_internal/driver/orchestration.py` (`lines 284-285`) already enforces an explicit composition-boundary guard for caching: `if cache != "bypass" and store is None: raise FatalContractError("Caching requires a resolved store path")`.
- `src/rivretrieve/_internal/driver/store_cache.py` (`lines 80-88`) computes `retention_cutoff` when `cache != "bypass" and config.cache is not None and config.cache.max_retention is not None`. It currently falls back to `_SystemClock().utcnow()` if `provenance.requested_at is None`, then checks `if reference_now.tzinfo is None: raise FatalContractError("Retention evaluation requires a timezone-aware requested_at instant")`.
- `src/rivretrieve/_internal/driver/store_cache.py` (`lines 436-440`) runs `evict_expired_retention(...)` right after `accumulate(...)` when `retention_cutoff is not None and manifest_has_expired_retention(published, retention_cutoff)`.
- Every production caller of `drive()` respects the composition boundary:
  - `src/rivretrieve/_internal/registry.py` (`lines 309-329`) always resolves `requested_at = _SystemClock().utcnow()` and passes it via `ObservationProvenance(requested_at=requested_at, ...)`.
  - `src/rivretrieve/_internal/record_observations.py` (`lines 194-206`) calls `drive()` with the default `cache="bypass"` (no store or retention evaluation).
- Audit of all other `uk_nrfa` and cache-retention tests:
  - `tests/test_uk_nrfa_public.py` pins `_SystemClock.utcnow` via `_install_mock_env`.
  - `tests/test_uk_nrfa_retrieval_evidence.py` (`test_recorded_public_thirty_day_cache_reuse_and_expiry_with_pinned_clock`) pins `_SystemClock.utcnow`.
  - `tests/test_public_representative_source_series.py` (`uk_nrfa` branch) pins `_SystemClock.utcnow`.
  - `tests/test_cache_retention.py` passes explicit `requested_at=now` in `_drive(...)` and pins `_SystemClock.utcnow` in `test_registry_drive_uses_system_clock_for_requested_at`.
  - `tests/test_uk_nrfa_boundary_probe.py` and the other `drive()` calls in `tests/test_uk_nrfa_retrieval.py` (`lines 717, 739`) use default `cache="bypass"`.
  - `tests/test_uk_nrfa_retrieval.py` (`lines 896-904` and `964-971`) was the sole unpinned `cache != "bypass"` test site.

## Settled Decisions

1. **Pin `requested_at` in `tests/test_uk_nrfa_retrieval.py`:**
   - Use a shared timezone-aware UTC timestamp constant aligned with `_ok_response()`'s `retrieved_at` (`datetime(2026, 11, 16, 14, 0, tzinfo=UTC)`) and pass explicit `requested_at` in `ObservationProvenance(...)` for both `drive(..., cache="reuse", store=store)` calls in `test_drive_shared_peak_prerequisite_receipts_partial_failures_and_store_reuse`, keeping the reuse call within the 30-day retention window.

2. **Require explicit timezone-aware `provenance.requested_at` for retention evaluation in `src/rivretrieve/_internal/driver/store_cache.py`:**
   - Remove the `_SystemClock().utcnow()` fallback in `_load_store_state()`.
   - When `cache != "bypass"` and `config.cache is not None` and `config.cache.max_retention is not None`, raise `FatalContractError("Retention evaluation requires a timezone-aware requested_at instant")` if `provenance.requested_at` is `None`, has `tzinfo is None`, or has `utcoffset() is None`.
   - This enforces `AGENTS.md`'s composition-boundary and no-default-substitution rules ("Lower-level operations receive resolved dependencies instead of discovering application state themselves"; "Do not substitute defaults for required inputs") and prevents future retention-bounded providers or tests from introducing silent wall-clock time bombs.

3. **Add contract regression coverage in `tests/test_cache_retention.py`:**
   - Verify that calling `drive(..., cache="reuse", store=...)` (and/or `cache="refresh"`) on a provider declaring `max_retention` raises `FatalContractError` when `provenance.requested_at` is `None` or timezone-naive (and when `tzinfo` yields `utcoffset() is None`, if exercised).
   - Verify that `cache="bypass"` on a `max_retention` provider continues to succeed with `provenance.requested_at=None`.

## Scope Boundaries and Exclusions

- **In scope:**
  - `tests/test_uk_nrfa_retrieval.py` (deterministic `requested_at` pinning).
  - `src/rivretrieve/_internal/driver/store_cache.py` (removing `_SystemClock` fallback in `_load_store_state` and enforcing timezone-aware `requested_at`).
  - `tests/test_cache_retention.py` (contract tests for missing/naive `requested_at` under `max_retention`).
- **Explicitly out of scope:**
  - Changing `uk_nrfa`'s 30-day `CacheConfig.max_retention` policy, NRFA retention eviction logic in `store/accumulation.py`, or public `rr.fetch` / `registry.py` clock resolution.
  - Modifying `record_observations.py` or other providers.
  - Adding global clock fixtures or monkeypatching `_SystemClock` inside `test_uk_nrfa_retrieval.py` where explicit `requested_at` is directly passed to `drive()`.

## Constraints and Open Implementation Choices

- Follow `AGENTS.md`: use `uv` exclusively (pass `--frozen` / `--isolated --frozen` if behind a mirror and keep `uv.lock` unchanged).
- **Open to the implementing agent:**
  - Exact constant naming/placement in `tests/test_uk_nrfa_retrieval.py`, and whether to pass `requested_at` on the file's other `cache="bypass"` `drive()` calls (`lines 720, 742`) for consistency.
  - Exact test function names, parametrization, and whether to cover both `cache="reuse"` and `cache="refresh"` in `tests/test_cache_retention.py`.

## Externally Observable Evidence of Success

1. **Issue #1288 reproducer passes regardless of wall-clock date:**
   - `uv run --isolated --frozen pytest --logic-only tests/test_uk_nrfa_retrieval.py::test_drive_shared_peak_prerequisite_receipts_partial_failures_and_store_reuse -q --tb=short` passes with zero transport calls on the `cache="reuse"` phase.
2. **Driver retention contract enforced:**
   - Direct `drive(..., cache="reuse", store=...)` calls on a `max_retention` provider raise `FatalContractError` when `provenance.requested_at` is `None` or timezone-naive, while `cache="bypass"` with `requested_at=None` continues to succeed.
   - Public `rr.fetch` / `rr.fetch_by_provider` calls continue to resolve `requested_at` via `registry.py` and pass all existing retention tests.
3. **Suite and static checks pass:**
   - `uv run pytest --logic-only` (or `uv run --isolated --frozen pytest --logic-only` if needed), `uv run ruff check`, `uv run ruff format --check`, and `uv run ty check src`.
