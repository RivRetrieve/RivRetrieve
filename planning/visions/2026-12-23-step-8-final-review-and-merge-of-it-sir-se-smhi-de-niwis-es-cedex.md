# Step 8 final review and merge of aligned provider ports (`it_sir`, `se_smhi`, `de_niwis`, `es_cedex`)

- **Associated issue:** [RivRetrieve/RivRetrieve#1590](https://github.com/RivRetrieve/RivRetrieve/issues/1590)
- **Program:** [RivRetrieve/RivRetrieve#1588](https://github.com/RivRetrieve/RivRetrieve/issues/1588) (follows completed alignment Effort [#1589](https://github.com/RivRetrieve/RivRetrieve/issues/1589))
- **Precedent pattern:** [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (under Program [#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423))
- **Provider ports tracker:** [RivRetrieve/RivRetrieve#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
- **Verified starting baselines:**
  - `RivRetrieve` `origin/main` at `30fbf10f1310a8c6cba38b0917d4aef8c0dc8dbf` (38 built-in providers: 35 live + 3 bulk; 31 countries)
  - `RivRetrieve/verification-evidence` `origin/main` at `bdd74b9f2d91d07d364ce36f097e7c3b8856b3a6` (`#1589` declarations/native collections merged in `#304` at `11e5d45fd255b4fd3dce2e2e0763aa2ff60f0e3b`, `#1589` controlled `verify.py` acceptance summaries archived in `#305` at `fb5a972c9e5530571bb1e03060545c01f3b51eba`)
- **Completion statement:** Fixing the pre-existing `uk_ea` `NotPublished` CRS evidence receipt gap across `verification-evidence` and `RivRetrieve` `main`, completing focused Step 8 merge-readiness and delta reviews across all four aligned provider ports, merging every green port sequentially onto `main`, and completing tracker, issue, and branch housekeeping completes [#1590](https://github.com/RivRetrieve/RivRetrieve/issues/1590) — and completes Program [#1588](https://github.com/RivRetrieve/RivRetrieve/issues/1588) once all four ports land cleanly (or leaves `#1590` and `#1588` open with explicit blocker reports if any port must be held for maintainer escalation). Publishing this vision leaves `#1590` open.

## Problem and desired outcome

Four open provider-port pull requests (`it_sir`, `se_smhi`, `de_niwis`, `es_cedex`) have already received colleague manual inspection (`@thiagovmdon`) and just completed full Steps 1–7 retracing, v4 station-metadata alignment, independent review, local quality gates, and controlled `verify.py` certification in Effort [#1589](https://github.com/RivRetrieve/RivRetrieve/issues/1589) (`planning/visions/2026-12-22-audit-and-align-open-provider-port-branches.md`). All four branches are cleanly merged with `origin/main` (`30fbf10f`) and `MERGEABLE` / `CLEAN`, awaiting final Step 8 review and sequential landing onto `main` ahead of `v0.3.0`.

Separately, `#1589` surfaced a pre-existing `main` certification gap: `uk_ea` declares `NotPublished` CRS (`https://environment.data.gov.uk/hydrology/doc/reference`) without a corresponding row in `RivRetrieve/verification-evidence`'s `declarations/catalogue_origins/evidence_receipts.json`, leaving the all-provider receipt check (`test_receipt_discovery_schema_order_urls_and_statuses_fail_closed` in `tests/test_catalogue_origin_certification.py`) out of sync with `main` (which also still lists retired `jp_mlit` and omits the already-archived in-progress `ie_epa` and `de_niwis` receipt rows).

**Desired outcome:**
1. Fix the pre-existing `uk_ea` `NotPublished` CRS evidence receipt gap across `RivRetrieve/verification-evidence` and `RivRetrieve` `main` so all-provider origin-receipt certification passes cleanly on `main`.
2. Perform a focused Step 8 merge-readiness and delta review on each of the four aligned provider ports, remediate any clear defects directly, and sequentially merge every green port onto `main` — reaching **42 built-in providers** (**38 live + 4 bulk**) across **33 countries** (adding `SWE` and `ESP` on `docs/assets/coverage-map.png`).
3. Reconcile tracker `#870`, Step 8 issues, parent provider issues, `#1590`, Program `#1588`, and merged branches cleanly.

## Scope boundaries and explicit exclusions

### In scope

1. **Prerequisite `uk_ea` `NotPublished` CRS receipt fix:**
   - `RivRetrieve/verification-evidence`: add the `uk_ea` `NotPublished` CRS receipt entry in `declarations/catalogue_origins/evidence_receipts.json` (and associated test-data capture/binding) backed by `uk_ea`'s already-retained Environment Agency Hydrology API reference recording (`maintenance/catalogue/uk_ea/official/access_web/uk-ea-hydrology-reference.body`, already cited in `src/rivretrieve/_internal/providers/uk_ea/catalogue/provenance.json`). `uk_ea`'s packaged catalogue does not need rebuilding.
   - `RivRetrieve` `main`: land a small PR updating `tests/test_catalogue_origin_certification.py` for `uk_ea`'s receipt assertions (and syncing the retired `jp_mlit` row plus the already-archived in-progress `ie_epa` and `de_niwis` rows on `main`, with `de_niwis` promoting out of `in_progress_port_evidence` into `_not_published_keys()` when `#1511` merges) so `test_receipt_discovery_schema_order_urls_and_statuses_fail_closed`, `test_receipt_capture_digest`, and `test_receipt_provider_specific_url_bindings_and_attested_exceptions` pass cleanly on `main`.
2. **Strictly these four aligned provider-port PRs:**

| Port | Branch / Open PR | Step 8 / Port issue | Kind / Country impact | Verified branch head (`origin/main @ 30fbf10f`) | Key `#1589` delta & Step 8 focus |
|---|---|---|---|---|---|
| `es_cedex` | `port/es-cedex` / [#1540](https://github.com/RivRetrieve/RivRetrieve/pull/1540) | [#1458](https://github.com/RivRetrieve/RivRetrieve/issues/1458) / [#341](https://github.com/RivRetrieve/RivRetrieve/issues/341) | **Bulk** / **`ESP` (new)** | `a45a117a6b14f872b5490512fd96e000b81cc7e6` | One-time grandfathered host-scoped `tls_ciphers` in `request_policy.py` & `transport.py` (pre-`#1576` exception per `#1588`, with tightened `proxy_manager_for` typing & proxy `ssl_context` test); 9 extra fields (`comentario`/`observ1` PII-audited); provenance pinned to `7e29565f`; upstream `ceh.cedex.es` DNSSEC `SERVFAIL` note. |
| `it_sir` | `port/it-sir` / [#1585](https://github.com/RivRetrieve/RivRetrieve/pull/1585) | [#1521](https://github.com/RivRetrieve/RivRetrieve/issues/1521) / [#361](https://github.com/RivRetrieve/RivRetrieve/issues/361) | Live / `ITA` (existing) | `c56c3549acb59baec766957162dba06d1ba6567a` | Zero shared-engine diffs; 4 extra fields (`gc` withheld); `quota` / `elevation_m` preserves 61 agency `0.0` values verbatim (`#969`); `(43.0, 11.0)` spatial masking intact; pinned to `11e5d45f`. |
| `se_smhi` | `port/se-smhi` / [#1570](https://github.com/RivRetrieve/RivRetrieve/pull/1570) | [#1491](https://github.com/RivRetrieve/RivRetrieve/issues/1491) / [#359](https://github.com/RivRetrieve/RivRetrieve/issues/359) | Live / **`SWE` (new)** | `4fc84221c5847b70957d81fa91e3d7ea5d8b86a5` | Zero shared-engine diffs; enrolled in `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`; 5 extra fields (`elevation_m` unmapped); `catchmentSize` preserves 203 `-9999.0` and 1 `0.0` (`90050`) verbatim (`#969`); `(0.0, 0.0)` spatial nulling intact; pinned to `11e5d45f`. |
| `de_niwis` | `port/de-niwis` / [#1511](https://github.com/RivRetrieve/RivRetrieve/pull/1511) | [#1444](https://github.com/RivRetrieve/RivRetrieve/issues/1444) / [#1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375) | Live / `DEU` (existing) | `d1b8524804afca1ae7bb0629e6bd25c5ce4247fd` | Zero shared-engine diffs; 7 extra fields (`urlInstitution`/`urlBetreiber`/`urlMessstelle` withheld; `bemerkung` PII-audited, `'0'` on 16 `DENW` stations verbatim); `gkz`/`lageGewaesser` docs left `None`; pinned to `11e5d45f`; note `#1444` has 0 comments (manual approval by `@thiagovmdon` is recorded in PR `#1511` body). |

### Explicit exclusions

- `es_aca` (`#542`, still in Steps 6–8 on `port/es-aca`).
- `#1411`, `#1483`, designing the package-wide numeric sentinel mechanism (`#969`), and cutting the `v0.3.0` release.
- Rebuilding `uk_ea`'s packaged catalogue or modifying `uk_ea` provider code beyond the `NotPublished` CRS evidence receipt and `tests/test_catalogue_origin_certification.py` assertions.

## Settled decisions and constraints

### 1. Focused Step 8 merge-readiness and delta review

Effort `#1589` already retraced Steps 1–7, passed independent agent review, and passed local and controlled `verify.py` certification across all four branches, on top of `@thiagovmdon`'s prior manual inspections. Do **not** redo a full line-by-line Steps 1–7 audit from scratch unless a delta finding exposes a wider defect. Instead, perform a focused Step 8 merge-readiness and delta review on each port covering:
- All `#1589` delta edits (verbatim numeric metadata preservation and caveats on `it_sir`/`se_smhi`, withheld fields and newly authored `StationMetadataField` descriptions/URLs on `de_niwis`, and the grandfathered host-scoped `tls_ciphers` implementation, typing, and tests on `es_cedex`).
- Step 8 contract boundaries: zero unauthorized shared-engine diffs (`#1576`, with only `es_cedex`'s grandfathered `tls_ciphers` exception), shared test registry completeness across `tests/` (including checking `de_niwis`'s omission from `tests/conftest.py`'s `selected_supporting_inputs` allowlist — `de_niwis/generate_catalogue.py` defines `selected_supporting_inputs(..., require_receipt=False)` like `si_arso`, so verify whether `de_niwis` belongs in `tests/conftest.py` or has no capture receipts), provider doc consistency, and `docs/assets/coverage-map.png` accuracy.
- Refreshing stale pre-`#1589` PR descriptions on `#1585`, `#1570`, `#1511`, and `#1540` before/at merge so merged PR bodies accurately state the delivered extra-field counts, aligned SHAs, provider/country counts, and verification summaries (for example, `#1511` currently still cites pre-alignment `918ffd24`, 10 extra columns including URLs, and 32 providers).

### 2. Autonomous end-to-end execution and escalation boundary

- **No post-green human merge gate:** Agents are explicitly authorized to fix clear code, test, catalogue/metadata, documentation, or `verification-evidence` defects directly (merging reviewed `verification-evidence` PRs first whenever archive declarations/receipts/acceptance records change), merge the prerequisite `uk_ea` CRS receipt PR onto `main`, merge each green provider-port PR sequentially onto `main`, and complete all tracker, issue, and branch housekeeping end to end.
- **Pause and escalate only on genuine blockers:** Hold **only the affected port** and escalate to the maintainer (without blocking unrelated green ports) if review uncovers:
  - a substantive scope cut or removal/addition of published products;
  - an ambiguous physical or hydrological interpretation requiring maintainer judgment;
  - missing mandatory source evidence that cannot be resolved cleanly; or
  - a design or correctness flaw in `es_cedex`'s grandfathered host-scoped `tls_ciphers` changes.

### 3. Sequencing, merge hygiene, and SWE verification bar

- **Preserve commit and merge history (never rebase or squash):** Sync `port/<provider>` branches with `origin/main` using **merge commits** (`git merge origin/main`) and merge port PRs via merge commits (never squash or rebase) so catalogue `provenance.json` commit pins remain valid.
- **Merge order:**
  1. Land the `uk_ea` `NotPublished` CRS receipt fix first (`RivRetrieve/verification-evidence` PR merged first, followed by the small `RivRetrieve` `main` PR updating `tests/test_catalogue_origin_certification.py` and verified green via controlled `verify.py`).
  2. Merge **`es_cedex` (`#1540`)** first among the four provider ports so the remaining three ports sync once against the grandfathered `request_policy.py` / `transport.py` `tls_ciphers` changes (`tls_ciphers` defaults to `None`, leaving live-provider behavior unchanged).
  3. Merge **`it_sir` (`#1585`)**, **`se_smhi` (`#1570`)**, and **`de_niwis` (`#1511`)** sequentially onto `main` (resolving shared-registry, test, generated-doc, count, and map conflicts on each branch before merging). Note that `de_niwis`'s `tests/test_catalogue_origin_certification.py` receipt assertions will reconcile cleanly with the `uk_ea` CRS receipt update already on `main`.
- **Per-merge synchronization:** Before each port merge, bring `port/<provider>` up to date with `origin/main` via merge commit, keep built-in provider / country / live / bulk counts accurate at every step (`38 → 39 → 40 → 41 → 42` providers; `35 → 38` live, `3 → 4` bulk; `31 → 33` countries as `ESP` and `SWE` land), regenerate generated docs (`uv run python docs/scripts/metadata_fields.py --write` and `uv run python scripts/generate_reference.py`), and regenerate `docs/assets/coverage-map.png` (`uv run python docs/scripts/coverage_map.py --out docs/assets/coverage-map.png`, using `--world <path>` offline) when `es_cedex` (`ESP`) and `se_smhi` (`SWE`) land (verifying `PROVIDER_COUNTRY` resolves cleanly on every port).
- **Verification bar (SWE best practices, matching `#1541`):**
  - **Sync-only merges:** When a merge strictly resolves shared-registry, count, generated-doc, coverage-map, or mechanical shared-test conflicts without changing that port's own provider code, catalogue artifacts, or archive pin since `#1589`'s passing controlled `verify.py` run, run the full local and documentation suite on the updated branch before merging:
    - `uv run pytest --logic-only`
    - `uv run ruff format --check` and `uv run ruff check`
    - `uv run ty check src`
    - `uv run python scripts/generate_reference.py --check`
    - `uv run python docs/scripts/metadata_fields.py --check`
    - `uv run mkdocs build --strict` (where station-explorer assets are present) and `tests/test_documentation.py`
  - **Controlled `verify.py` required when evidence or code changes:** Run controlled `verify.py` against merged `RivRetrieve/verification-evidence` revisions (and archive sanitized acceptance summaries in `verification-evidence`) for:
    1. the prerequisite `uk_ea` CRS receipt fix on `main` (verifying `test_receipt_discovery_schema_order_urls_and_statuses_fail_closed` and `test_receipt_capture_digest` pass across all enrolled providers);
    2. any port whose provider code, catalogue artifacts, or archive pin changes during `#1590` review/remediation; and
    3. post-`de_niwis` all-provider origin-receipt certification on `main` (run after `de_niwis` lands and promotes out of `in_progress_port_evidence` into `_not_published_keys()`, or on final `main` once all ports are merged).
  - **CI awareness:** PR CI runs `check-lockfile.yml` only; `check-docs.yml` runs on `push` to `main` for docs/src/scripts changes (its path filter excludes `tests/**`, so it will not fire on the `tests/`-only prerequisite `uk_ea` receipt PR). Verify `check-lockfile.yml` passes on each PR and wait for `check-docs.yml` on `main` to pass after each **port** merge before proceeding to the next port.
  - **`es_cedex` live DNSSEC note:** Do **not** gate `#1540` on upstream `ceh.cedex.es` DNSSEC recovery. All 20 retained 2026-12-20 CSVs already compiled and passed `rr.audit_cache('es_cedex')` and controlled `verify.py` offline; preserve the DNSSEC note accurately in `docs/providers/es_cedex.md` and the Step 8 completion summary.

### 4. Post-merge housekeeping and checkout hygiene

- **Tracker `#870`:** For each merged port, fetch the latest body immediately before editing (`gh issue view 870 --json body`), remove `🚧`, tick `- [x]`, and record the merged PR number (keeping edits strictly scoped to that provider's line).
- **Step 8 and parent port issues:** Post concise completion summaries (following `github-writing` rules) and close each port's Step 8 issue and parent issue once merged:
  - `es_cedex`: `#1458`, `#341`
  - `it_sir`: `#1521`, `#361`
  - `se_smhi`: `#1491`, `#359`
  - `de_niwis`: `#1444` (explicitly noting `@thiagovmdon`'s manual approval recorded in PR `#1511` since `#1444` currently has 0 comments), `#1375`
- **Effort `#1590` and Program `#1588`:** Update `#1590` with the per-port merge SHAs, `uk_ea` CRS receipt PRs, archive acceptance PRs, and final `main` verification summary, then close `#1590`. Once all four ports land cleanly, update Program `#1588`'s Effort checkboxes (`#1589` and `#1590`), post a concise completion summary, and close `#1588`.
- **Branches and pre-existing worktrees:** Delete merged remote `port/<provider>` branches after each confirmed merge. Note an important repository fact discovered during planning: four clean worktrees from Effort `#1589` currently exist under `.worktrees/visions/effort-1589-{de-niwis,es-cedex,it-sir,se-smhi}` with the local `port/<provider>` branches checked out. Follow repository checkout-preservation policy carefully — do not blindly delete checkouts created by another run without respecting ownership/preservation rules, and account for those already-checked-out local branch refs when setting up `#1590` worktrees (for example, using detached-HEAD worktrees pushing explicitly to `origin/port/<provider>` or cleanly coordinating branch refs, and reporting any retained pre-existing checkouts in the final audit).

### 5. Security and hard boundaries

- Follow `AGENTS.md`, `docs/maintenance/provider-ports.md`, `docs/maintenance/evidence.md`, and `docs/AGENTS.md`.
- Keep controlled source material, private paths, credentials, and raw archive bodies strictly out of `RivRetrieve`, public issues, PRs, logs, caches, and distributions.
- Never weaken mandatory checks or modify `tests/typecheck/nominal_window_misuse.py`.

## Observable completion

- `RivRetrieve/verification-evidence` and `RivRetrieve` `main` include the `uk_ea` `NotPublished` CRS receipt entry and synchronized `tests/test_catalogue_origin_certification.py` assertions, verified green via controlled `verify.py`.
- All four ports (`es_cedex`, `it_sir`, `se_smhi`, `de_niwis`) have completed focused Step 8 merge-readiness and delta reviews, refreshed PR descriptions, and sequential merge-commit landings onto `main` (or any port hitting a genuine blocker is explicitly held and reported without blocking unrelated green ports).
- Final `main` cleanly passes `uv run pytest --logic-only`, `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run python scripts/generate_reference.py --check`, `uv run python docs/scripts/metadata_fields.py --check`, `check-docs.yml` on `main`, and final controlled `verify.py` origin-receipt/remediation checks — reflecting **42 built-in providers** (**38 live + 4 bulk**), **33 countries**, and updated `docs/assets/coverage-map.png` (`ESP` and `SWE` shaded).
- Tracker `#870`, Step 8 issues (`#1458`, `#1521`, `#1491`, `#1444`), parent port issues (`#341`, `#361`, `#359`, `#1375`), `#1590`, and Program `#1588` reflect the final merged state, merged remote `port/<provider>` branches are cleaned up, and all checkouts created during `#1590` are audited and cleaned per repository policy.

## Risks and uncertainties to check during execution

- **All-provider `evidence_receipts.json` reconciliation:** Landing the `uk_ea` CRS receipt fix on `main` first will intentionally touch lines in `tests/test_catalogue_origin_certification.py` adjacent to `de_niwis`'s `NotPublished` CRS receipt changes; reconcile those cleanly during the `de_niwis` sync merge and verify the combined receipt test suite via controlled `verify.py`.
- **Pre-existing `.worktrees/visions/effort-1589-*` checkouts:** Because those four clean worktrees currently hold `port/de-niwis`, `port/es-cedex`, `port/it-sir`, and `port/se-smhi` checked out, `git worktree add` cannot attach the same local branch name a second time without detaching or coordinating branch refs.
- **Potential delta defects:** Focused review of `#1589`'s unmasked metadata edits (`it_sir`/`se_smhi`), `de_niwis` descriptions/withheld fields, or `es_cedex` `tls_ciphers` could still surface a clear defect requiring a targeted fix and fresh controlled `verify.py` run before merge.

## Open to implementation

- Exact merge order among `it_sir`, `se_smhi`, and `de_niwis` after `es_cedex`.
- Worktree layout (below `.worktrees/`) and parallelization strategy for the four focused Step 8 delta reviews.
- Exact `verification-evidence` test-data capture path and PR grouping for the `uk_ea` CRS receipt entry and any post-remediation acceptance summaries.
