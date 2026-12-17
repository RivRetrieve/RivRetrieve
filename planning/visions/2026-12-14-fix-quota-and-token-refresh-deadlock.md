# Fix Quota and Token Refresh Deadlock

- **Associated issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1236
- **Completion relationship:** Implementing this vision completes issue #1236. Publishing this document leaves the issue open.

## Problem and Desired Outcome

`RequestScheduler` (formerly `SharedExecutionScheduler` in `#1236`) pre-acquires `ProcessQuotaCoordinator` `max_in_flight` leases before dispatching worker threads via `use_pregranted_lease`. When a provider combines `RequestScheduler` with `CredentialExchangeTransport` (currently `br_ana`, and any future credential-exchange provider), a classic **AB / BA lock-order inversion** can permanently deadlock whenever a bearer token must be acquired or refreshed while other tasks hold unconsumed pre-granted leases on the same `service_id`:

- **Order A → B:** Worker threads dispatched by `RequestScheduler` hold an unconsumed `LeaseGrant` (`max_in_flight` slot) and block waiting on `ExchangeTokenCache.lock_for(key)` in `CredentialExchangeTransport._acquire_or_checkout()`.
- **Order B → A:** The refreshing worker holds `ExchangeTokenCache.lock_for(key)` and calls `_acquire()` → `HttpClient._execute()` → `coordinator.acquire()`, blocking for a `max_in_flight` slot after its own pre-granted lease was already consumed and released.

This occurs in two verified scenarios:

1. **HTTP `401` token refresh** (the `#1236` production hang): Worker 1 consumes and releases `grant_1` on `401`; `RequestScheduler` immediately pre-grants that slot to Worker 3; Worker 1 acquires `lock_for(key)`; Workers 2 and 3 block on `lock_for(key)` while holding all `max_in_flight` slots; Worker 1 blocks inside `coordinator.acquire()`.
2. **Retryable auth-exchange failure (`503` / timeout) on cold start or refresh**, even with `max_in_flight = 1`: Worker 1 acquires `lock_for(key)`, consumes `grant_1` on attempt 1 of `_acquire()`, and releases `grant_1` on failure; `RequestScheduler` hands the free slot to Worker 2; Worker 2 blocks on `lock_for(key)` while holding the slot; Worker 1 blocks on attempt 2 inside `coordinator.acquire()`.

Because `max_in_flight` contention returns `WaitDecisionKind.CONCURRENCY` (`src/rivretrieve/_internal/quota.py:498-499`, `574-582`), which is a non-quota wait that does not consult or consume `CumulativeWaitBudget` (`max_quota_wait`), either scenario hangs indefinitely regardless of `max_quota_wait` (until `cancel_event` is set).

**Desired outcome:** Make this lock-order inversion structurally impossible for `br_ana` and all future credential-exchange providers while preserving `max_in_flight`, pacing, and rolling-window quota fidelity.

## Settled Decisions

1. **Enforce a single lock order (never hold a quota lease while waiting on token refresh):**
   - In `CredentialExchangeTransport._acquire_or_checkout()` (`src/rivretrieve/_internal/authentication.py`), perform a fast-path `self._cache.checkout(self._cache_key, self.clock.monotonic())` before acquiring `lock_for(key)`. Because `checkout()` only acquires `ExchangeTokenCache._lock` (never held across I/O), valid cached tokens keep their pre-granted lease untouched and proceed directly to `_send_acquired()`.
   - On a cache miss or refresh, release any unconsumed thread-local pre-granted lease on the current worker thread before blocking on `lock_for(key)`. Once `lock_for(key)` is acquired and the token is refreshed or checked out, subsequent `HttpClient._execute()` calls acquire a normal lease via `coordinator.acquire()`.

2. **Roll back unused pre-granted leases cleanly in `ProcessQuotaCoordinator`:**
   - Extend the pre-granted lease handoff in `src/rivretrieve/_internal/quota.py` (`_PregrantedLeaseHolder` / `use_pregranted_lease`) so a worker thread can release an unconsumed pre-granted lease directly, marking the holder consumed so `RequestScheduler._execute_task()`'s `finally:` block (`src/rivretrieve/_internal/execution.py`) does not double-release it.
   - Releasing an **unused** pre-granted lease (one that never initiated an HTTP attempt) must undo its unused reservation in `ProcessQuotaCoordinator`—decrementing `in_flight` and rolling back any rolling-window attempt timestamps, `in_flight_seqs` / `starts_since_snapshot`, and restoring the prior `last_started_at` (when not superseded by a newer start, rather than unconditionally clearing to `None`)—so abandoned pre-grants do not burn quota, inject phantom pacing delays, or erase pacing against an earlier real request.

3. **Preserve existing provider policy and scheduler boundaries:**
   - Keep `br_ana.hidroweb` as a single shared policy (`max_in_flight = 2`, `minimum_interval_seconds = 0.5`, `operations = ("observations", "auth_exchange")`) in `src/rivretrieve/_internal/providers/br_ana/declaration.py`. Do **not** split `auth_exchange` into a separate `service_id` or weaken `max_in_flight = 2`.
   - Keep `RequestScheduler` auth-agnostic. Do **not** couple scheduler dispatch logic to `CredentialExchangeTransport` or `ExchangeTokenCache`.
   - Keep the default unbounded `max_quota_wait` (`None`) unchanged.

## Verified Repository Facts

- `SharedExecutionScheduler` referenced in `#1236` is now `RequestScheduler` in `src/rivretrieve/_internal/execution.py:133-474`; `_execute_task` binds pre-granted leases with `use_pregranted_lease(grant)` at lines `236-249`.
- `_PregrantedLeaseHolder`, `use_pregranted_lease`, and `take_pregranted_lease` live in `src/rivretrieve/_internal/quota.py:698-727`. Currently `_PregrantedLeaseHolder` stores only `grant` and `consumed` (no coordinator reference or release hook).
- `CredentialExchangeTransport._acquire_or_checkout()` and `send()` live in `src/rivretrieve/_internal/authentication.py:289-382`. `ExchangeTokenCache._key_locks` is the only lock in `src/` held across a network/transport call.
- `HttpClient._execute()` consumes a pre-granted lease on `attempt == 1` (`src/rivretrieve/_internal/transport.py:894-895`), falls back to `coordinator.acquire(...)` at lines `896-904`, and releases `grant` in `finally:` at lines `988-990`.
- `br_ana` is currently the only provider declaring `credential_exchange` (`src/rivretrieve/_internal/providers/br_ana/declaration.py:39-69`).

## Scope Boundaries and Exclusions

- **In scope:** Pre-granted lease release and unused-reservation rollback in `quota.py`, `execution.py`, and `authentication.py`, plus deterministic regression tests and type/lint/test verification.
- **Explicitly out of scope:**
  - Changing `br_ana`'s `PublisherServicePolicy` (`max_in_flight`, `minimum_interval_seconds`, or `operations`).
  - Changing the default `max_quota_wait` policy.
  - Adding auth-awareness to `RequestScheduler`.
  - Modifying secret-redaction, `SecretCallTrace`, or single-flight semantics of `CredentialExchangeTransport`.

## Constraints and Open Implementation Choices

- Preserve all existing secret-redaction, single-flight token acquisition, cancellation (`cancel_event` / `KeyboardInterrupt`), `SecretCallTrace`, and `QuotaCoordinator` protocol contracts (including custom/test `QuotaCoordinator` implementations that may only implement the existing protocol methods).
- During a brief token refresh (roughly once per hour for `br_ana`), `RequestScheduler` may dispatch up to `min(_pool_size, max_pending_results)` workers that drop their unused leases and wait on `lock_for(key)` before serializing through `coordinator.acquire()`; this is bounded and transient and is accepted as part of keeping `RequestScheduler` auth-agnostic.
- **Open to the implementing agent:**
  - Exact helper/method naming in `quota.py` (for example `release_pregranted_lease()` and an unused-grant rollback method on `ProcessQuotaCoordinator`).
  - Whether `_acquire_or_checkout()` drops an unconsumed pre-granted lease unconditionally on cache miss before acquiring `lock_for(key)` (strictest uniform lock order) or only when `lock_for(key).acquire(blocking=False)` is contended (allowing an uncontended refresher to reuse its pre-granted lease on attempt 1).
  - Exact placement of new unit tests across `tests/test_shared_execution_scheduler.py`, `tests/test_quota_coordination.py`, and `tests/test_internal_authentication.py`.

## Externally Observable Evidence of Success

1. **Deterministic `401` refresh regression test:** With `ProcessQuotaCoordinator`, a service policy having `max_in_flight=2` and unbounded `max_quota_wait_seconds=None`, `CredentialExchangeTransport` seeded with a locally valid (unexpired) cached token that the server rejects with HTTP `401`, and 3+ tasks submitted to `RequestScheduler` (barrier-synchronized so Workers 2 and 3 enter `_acquire_or_checkout()` after Worker 1 releases `grant_1` on `401`), all tasks complete without hanging, without raising `QuotaExceededError`, and with at most 2 concurrent requests in flight at any time.
2. **Deterministic auth-exchange retry regression test:** With `max_in_flight=1` (and `max_in_flight=2`) and a retryable `503` on attempt 1 of `_acquire()`, queued tasks in `RequestScheduler` complete cleanly without deadlocking.
3. **Unused-lease rollback test:** Releasing an unused pre-granted lease restores `in_flight`, does not consume a rolling-window quota attempt or `starts_since_snapshot` count, does not double-release in `RequestScheduler._execute_task()`, and does not impose a phantom pacing delay when no newer start occurred.
4. **Full local checks pass:** `uv run pytest --logic-only`, `uv run ruff check`, and `uv run ty check src`.
