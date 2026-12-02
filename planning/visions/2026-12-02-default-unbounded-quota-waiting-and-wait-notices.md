# Default unbounded quota waiting and wait notices

Verified completion of this vision completes [#1193](https://github.com/RivRetrieve/RivRetrieve/issues/1193); publishing this vision alone does not.

This vision updates the bounded-default waiting choice made during the implementation of [discussion #1113](https://github.com/RivRetrieve/RivRetrieve/issues/1113) (`planning/visions/2026-11-28-shared-publisher-request-planning-policy-and-execution.md`, implemented in PR `#1128`).

## Outcome and why it matters

At `main` (`0de91ed0`), `OperatingRecommendation.max_quota_wait_seconds` defaults to `30.0` seconds (`src/rivretrieve/_internal/request_policy.py` L178, and `DEFAULT_SERVICE_POLICY` at L708). Because `ch_foen` (`ch_foen.bafu_graphql`) declares a rolling IP quota of 500 requests per 300 seconds alongside burst-friendly operating recommendations (`minimum_interval_seconds=0.1`, `max_in_flight=4`), the first 500 requests complete in roughly 100–150 seconds and request #501 immediately requires a ~150–200 second quota pause. Under the 30-second default cumulative allowance, `ProcessQuotaCoordinator` and `RequestScheduler` refuse the remaining queued requests with `QUOTA_WAIT_EXCEEDED` without sending them, turning a default archive download into a partial failure with thousands of `source.request_failed` warnings.

This blocks the `0.2.0` release, whose announcement demonstrates downloading the full Swiss FOEN daily-mean archive (reported in `#1193` as 702 series at 388 stations requiring 3,557 requests, completing in ~35.6 minutes with ~1,200 seconds of cumulative quota waiting when run with `max_quota_wait=7200`).

With this vision implemented:

- Callers following the documented default path (`rr.fetch(...)`, `rr.fetch_by_provider(...)`, `rr.download(...)`, and `record_observations`) receive the complete archive paced to the agency's published quota without needing to discover `max_quota_wait`.
- Small interactive requests retain their existing burst speed (no artificial slowdown of per-request pacing).
- Substantial quota pauses explain themselves at runtime via concise notices instead of appearing hung.
- Documentation accurately explains default quota waiting on large downloads, opt-in `max_quota_wait` caps, wait notices, and `KeyboardInterrupt` cancellation.

## Settled decisions

### 1. Unbounded default cumulative wait on known-reset quotas

- Change the base default `OperatingRecommendation.max_quota_wait_seconds` (and `DEFAULT_SERVICE_POLICY`) in `src/rivretrieve/_internal/request_policy.py` from `30.0` to unbounded (`None`), applying uniformly across `rr.fetch`, `rr.fetch_by_provider`, `rr.download`, `rr.policy`, and `record_observations` (including its CLI entrypoint).
- Keep existing provider pacing recommendations unchanged (including `ch_foen`'s `minimum_interval_seconds=0.1` and `max_in_flight=4`) so small requests remain fast.
- Apply `max_quota_wait` consistently to all quota waits whose reset timing is known—both declared rolling-window quotas (such as `ch_foen` 500/300 s, `lt_lhmt` 180/60 s and 20,000/86,400 s, and keyed `AccountQuotaAllowance` rules) and valid HTTP 429 `Retry-After` cooldowns—with no separate hidden single-pause ceiling.
- Keep non-429 retry delays (such as HTTP 503 with `Retry-After`) bounded by `max_retry_delay_seconds` (60 seconds by default).
- Keep fast failure (`QUOTA_EXHAUSTED`) when reset timing is unknown (such as `usgs_nwis.waterdata` `X-RateLimit-Remaining` reaching `edge_tolerance`, or HTTP 429 without `Retry-After` on a service with `reset_timing_known=False`), regardless of `max_quota_wait`.

### 2. Opt-in finite caps, explicit unbounded overrides, and JSON-safe representation

- Preserve existing policy precedence:
  `recommendation < env/.env (RIVRETRIEVE_MAX_QUOTA_WAIT) < RequestPolicy.max_quota_wait < ServicePolicyOverride.max_quota_wait < direct max_quota_wait argument`.
- Preserve `None` on call arguments, `RequestPolicy`, and `ServicePolicyOverride` as "not specified at this layer; inherit from lower precedence" (which now resolves to unbounded by default), and keep blank/whitespace `RIVRETRIEVE_MAX_QUOTA_WAIT` values treated as unset/inherit.
- Accept `math.inf` (and `"inf"` / `"unbounded"` in `RIVRETRIEVE_MAX_QUOTA_WAIT`, case-insensitively after trimming) as an explicit unbounded override, so callers who set a finite cap in `.env` or `RequestPolicy` can force a specific service or call back to unbounded. Continue rejecting negative numbers, `NaN`, and booleans. Ensure raw `max_quota_wait=math.inf` passed to `fetch`, `fetch_by_provider`, `download`, or `record_observations` normalizes to `None` before operation wait-budget construction as well as inside `resolve_service_policy`.
- Keep the existing operation-wide shared wait budget model: if any active service in a multi-service operation resolves to unbounded (`None`), the shared operation budget is unbounded (`None`), matching how `max(...)` previously selected the largest allowance across active services.
- Represent an unbounded resolved limit as `None` (never `float("inf")`) on `EffectiveServicePolicy.max_quota_wait_seconds`, internal wait-budget/diagnostics fields, and `Issue.details` (`quota_wait_limit_seconds`, `remaining_wait_seconds`), and ensure diagnostic `reason` strings format unbounded values cleanly across all producers. Storing `None` avoids `ValueError` in strict JSON encoders (`json.dumps(..., allow_nan=False)` in `src/rivretrieve/_internal/export_bundle.py`) and invalid `Infinity` tokens in store accumulation manifests (`src/rivretrieve/_internal/store/accumulation.py`).
- When an explicit finite `max_quota_wait` cap is exceeded, preserve existing partial-result isolation, `QUOTA_WAIT_EXCEEDED` failure reasons, and `on_issue` semantics, and include `max_quota_wait` by name in the diagnostic/issue text so callers know which setting to adjust.

### 3. Lightweight runtime quota-wait notices

- Emit concise, secret-free notices using Python's standard `logging` module under the `rivretrieve` logger hierarchy at `WARNING` level, without attaching a `NullHandler` to `rivretrieve` so unconfigured terminal and Jupyter sessions print the single-line notice to `stderr` via Python's `logging.lastResort` handler (avoiding `warnings.warn` source-frame noise and `-W error` breakage) while configured apps, pipelines, and tests can capture, reformat, or mute notices through standard `logging` (for example, `logging.getLogger("rivretrieve").setLevel(logging.ERROR)`).
- Add no new public parameters to `rr.fetch`, `rr.fetch_by_provider`, or `rr.download`. General progress reporting (bars, request counters, callbacks) is deferred past `0.2.0`.
- Keep fast/unpaused fetches and brief sub-second rolling-window trickle waits completely silent. Emit at most one notice per distinct substantial pause episode per service (for example, when a required quota wait reaches a multi-second threshold such as `>= 5.0` seconds), naming the service, quota rule or reason (such as a rolling window or `HTTP 429 Retry-After`), expected wait duration, and remaining `max_quota_wait` allowance when a finite cap is active. Never log credentials or secret-derived account values.

### 4. Documentation updates

- Update `docs/usage.md` (currently describing `max_quota_wait` as defaulting to 30 seconds and `Retry-After` guidance as stopping above `max_retry_delay_seconds`; clarify that HTTP 429 `Retry-After` obeys `max_quota_wait` while non-429 `Retry-After` remains bounded by `max_retry_delay_seconds`), `docs/providers/ch_foen.md` (replacing stale pre-`#1128` prose stating that >500 requests fail with HTTP 403 and RivRetrieve does not promise to wait), and public docstrings (`fetch`, `fetch_by_provider`, `download`, `policy`, `RequestPolicy`, `ServicePolicyOverride`, `EffectiveServicePolicy`) rendered into `docs/reference.md` via `mkdocstrings` so users know how default quota waiting behaves on large downloads, how to set an explicit finite `max_quota_wait` cap, what the wait notice means, and that waiting remains interruptible with `KeyboardInterrupt`.
- Follow `docs/AGENTS.md` prose guidelines for all documentation and docstring text.

## Scope boundaries and constraints

- **Unreleased `0.2.0` surface:** The latest released tag is `v0.1.6`; `max_quota_wait`, `RequestPolicy`, `ServicePolicyOverride`, `rr.policy()`, and `RIVRETRIEVE_MAX_QUOTA_WAIT` have not shipped yet and first release in `0.2.0`.
- **Process-local coordination:** Coordination guarantees remain strictly within one Python process (no cross-process or post-restart tracking).
- **Dependencies:** Add no new runtime dependencies (`tqdm` remains in `dependency-groups.dev` only).
- **Preserved invariants:** Preserve hard publisher restrictions, correctness/completeness bounds, source fidelity, partial-result isolation, secret-free diagnostics, and `KeyboardInterrupt` interruptibility while waiting.
- **Explicit exclusions:** General progress bars, download-rate UIs, or new progress-callback parameters on `fetch`/`fetch_by_provider`/`download` are out of scope for `0.2.0`.

## Relevant repository facts (inspected on `main` @ `0de91ed0`)

- `src/rivretrieve/_internal/request_policy.py`: defines `OperatingRecommendation.max_quota_wait_seconds = 30.0`, `DEFAULT_SERVICE_POLICY`, `_require_non_negative_finite`, `resolve_service_policy`, `EffectiveServicePolicy.max_quota_wait_seconds`, and `EffectivePolicy.to_polars()`. `ServicePolicyOverride` currently has only a one-line docstring.
- `src/rivretrieve/_internal/quota.py`: defines `CumulativeWaitBudget`, `QuotaDiagnostics`, and `ProcessQuotaCoordinator`. `WaitDecisionKind.QUOTA` waits enter the cumulative budget; `PACING` and `CONCURRENCY` waits do not. Unknown-reset exhaustion returns `QuotaRefused(wait_budget_exceeded=False)` independently of `max_quota_wait`. `QuotaDiagnostics` currently types `remaining_wait_seconds` and `quota_wait_limit_seconds` as `float` and formats `remaining` with `:.2f` across all wait/refusal diagnostics.
- `src/rivretrieve/_internal/execution.py`: `RequestScheduler.__init__` (L78–86) constructs a `CumulativeWaitBudget` via `max((policy.max_quota_wait_seconds ...))` when `wait_budget is None`. `RequestScheduler.iter_completed` defers `WaitDirective` tasks onto a wakeup heap (`self._deferred`) and completes `QuotaRefused` tasks immediately; on a burst of >500 `ch_foen` tasks, hundreds of tasks can enter `WaitDirective(QUOTA)` in a single pass, so wait-notice emission must debounce per pause episode rather than firing per deferred task.
- `src/rivretrieve/_internal/transport.py`: `HttpClient.__init__` (L662), `HttpClient._execute` (L868), and `build_publisher_transport` (L1937) construct `CumulativeWaitBudget` from `policy.max_quota_wait_seconds`. `_execute` (around L1042–1104) treats HTTP 429 `Retry-After` separately from other retry statuses, comparing against `max(max_retry_delay, wait_budget.limit_seconds)` and `wait_budget.would_exceed(...)`. With `wait_budget.limit_seconds` allowing `None`, HTTP 429 `Retry-After` must wait when unbounded instead of falling back to `max_retry_delay_seconds`, while non-429 `Retry-After` still obeys `max_retry_delay_seconds`.
- `src/rivretrieve/_internal/discovery.py` (`policy`, `fetch`, `fetch_by_provider`, `download`), `src/rivretrieve/_internal/bulk.py` (`_download`), and `src/rivretrieve/_internal/record_observations.py`: each computes an operation `budget_limit` from raw `max_quota_wait` and resolved `service_policies` (including `default=30.0` fallbacks in `discovery.py` L1339 and L1466 and `max(...)` calls over `pol.max_quota_wait_seconds`).
- `src/rivretrieve/_internal/driver.py`: `_source_failure_issue` (around L391–474) records `quota_wait_limit_seconds` and `remaining_wait_seconds` in `Issue.details` and formats `QUOTA_WAIT_EXCEEDED` messages.
- `src/rivretrieve/_internal/export_bundle.py` (L166) serializes `Issue` records with `json.dumps(..., allow_nan=False)`, and `src/rivretrieve/_internal/store/accumulation.py` (L334, L686, L1061) serializes manifests with `json.dumps(...)` without `allow_nan=False`.
- Providers declaring `QuotaRule`s today:
  - `ch_foen` (`ch_foen.bafu_graphql`): `500/300s` IP rolling window (`minimum_interval_seconds=0.1`, `max_in_flight=4`) plus dynamic 10,000-row overflow bisection in `src/rivretrieve/_internal/providers/ch_foen/official_fetch.py`.
  - `lt_lhmt` (`lt_lhmt.meteo_lt`): `180/60s` and `20,000/86,400s` IP rolling windows (`minimum_interval_seconds=0.35`, `max_in_flight=2`).
  - `usgs_nwis` (`usgs_nwis.waterdata`): `1,000/3,600s` keyed `SERVER_HEADER_GUIDED` (`reset_timing_known=False`) and anonymous `UNKNOWN`.
- No runtime `logging` calls currently exist under `src/rivretrieve/`.
- Existing tests referencing `max_quota_wait` or the `30.0` default include `tests/test_request_policy.py`, `tests/test_fetch.py`, `tests/test_quota_coordination.py`, `tests/test_shared_execution_scheduler.py`, `tests/test_transport_policy_and_streaming.py`, `tests/test_public_policy_wiring.py`, and `tests/test_bulk_streaming.py`.
- `scripts/generate_reference.py --check` checks `docs/_generated/reference-tables.md`; API signatures and docstrings in `docs/reference.md` are checked by `mkdocs build --strict` (also exercised by `tests/test_reference_contracts.py`).

## Evidence of completion

1. **Pre-fix live reproduction:** Reproduce the 30-second cutoff on a bounded live >500-request `ch_foen` workload before implementing the fix, recording the observed `quota_wait_exceeded` refusal behavior as requested in `#1193`.
2. **Deterministic offline/loopback coverage (`pytest --logic-only`):**
   - Default policy resolves `max_quota_wait_seconds` to `None` (unbounded) across `rr.policy()`, `rr.fetch()`, `rr.fetch_by_provider()`, `rr.download()`, `record_observations`, standalone `RequestScheduler(wait_budget=None)`, `HttpClient`, and `build_publisher_transport`, and waits cleanly across multiple rolling-window cycles.
   - Finite `max_quota_wait` enforcement works across every precedence layer (`RIVRETRIEVE_MAX_QUOTA_WAIT`, `RequestPolicy`, `ServicePolicyOverride`, direct call argument), emitting `QUOTA_WAIT_EXCEEDED` issues naming `max_quota_wait` while preserving already completed sibling results.
   - `math.inf` and environment `"inf"` / `"unbounded"` override a finite lower-precedence cap back to unbounded (including raw `max_quota_wait=math.inf` at public entry points); blank environment values remain unset/inherit; negative, `NaN`, and boolean inputs are rejected.
   - HTTP 429 `Retry-After` obeys `max_quota_wait` (waiting by default when unbounded, failing when a finite cap is exceeded), while non-429 `Retry-After` stays capped by `max_retry_delay_seconds`.
   - Unknown-reset quota exhaustion (`QUOTA_EXHAUSTED`) still fails fast under the unbounded default.
   - Strict JSON serialization (`to_bundle()` / `allow_nan=False`) and cache manifest serialization succeed on results carrying quota issues under the unbounded default.
   - Lightweight wait notices remain silent on unpaused fetches and brief sub-second waits, emit one secret-free `WARNING` log record per substantial pause episode per service (naming service, rule/reason, wait duration, and remaining cap when finite), remain interruptible via `KeyboardInterrupt`, and can be captured or muted via standard `logging`.
3. **Post-fix live verification:** Re-run a bounded >500-request `ch_foen` workload live against BAFU using default `rr.fetch(...)` (with no `max_quota_wait` argument; note that BAFU's 5-minute IP rolling window persists across consecutive runs on the same host) and confirm it completes cleanly across the rolling-window boundary, emits the quota-wait notice, and has zero HTTP 403 or `quota_wait_exceeded` failures (distinguishing unrelated `info` provenance notices such as `provenance.citation_not_established`).
4. **Documentation and repository checks:** `docs/usage.md`, `docs/providers/ch_foen.md`, public docstrings, and generated reference docs are updated and `uv run --frozen python scripts/generate_reference.py --check`, `uv run --frozen mkdocs build --strict` (and `tests/test_reference_contracts.py` / `tests/test_documentation.py`), `uv run --frozen ruff format --check`, `uv run --frozen ruff check`, `uv run --frozen ty check src`, and `uv run --frozen pytest --logic-only -n auto --dist worksteal` all pass.

## Implementation freedom

The exact logger name (for example, `rivretrieve.quota`), notice duration threshold (for example, `5.0` seconds), exact notice phrasing, internal debounce placement across scheduler/coordinator/transport, `EffectivePolicy.to_polars()` display value for unbounded (`None` vs. `"unbounded"`), and test organization remain with the implementing agent.
