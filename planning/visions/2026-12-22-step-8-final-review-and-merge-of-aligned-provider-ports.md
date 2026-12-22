# Step 8 final review and merge of aligned provider ports

- **Associated issue:** [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541)
- **Program:** [RivRetrieve/RivRetrieve#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423) (follows completed alignment Effort [#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432))
- **Provider ports tracker:** [RivRetrieve/RivRetrieve#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
- **Verified baselines:**
  - `RivRetrieve` `origin/main` at `454148cdeaf7ebd8a25242fa0e194fcdefda4d57`
  - `verification-evidence` `origin/main` at `64500fd4701e15701656ecc6d46fa655ddf4c3b7`
- **Completion statement:** Landing the core-engine isolation rule in `docs/maintenance/provider-ports.md`, independently auditing Steps 1–7 and remediating/verifying all seven in-scope provider ports, merging every green port onto `main`, and completing tracker and issue housekeeping completes [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (or leaves `#1541` open with explicit blocker reports if any individual port must be held for maintainer escalation). Publishing this vision leaves `#1541` open.

## Problem and desired outcome

Seven completed provider ports — six recently aligned to v4 station metadata under [#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432) (`ar_snih`, `de_bayern`, `de_rlp`, `il_iwa`, `is_imo`, `lv_lvgmc`) plus `uk_ea` (whose Steps 6 and 7 finished on `port/uk-ea`, and whose Step 8 review responsibility has been transferred from `@thiagovmdon`) — were authored primarily by colleagues using agents and now await final Step 8 review and merge onto `main`.

Inspection before this effort also surfaced a boundary violation: `port/de-bayern` directly edited shared core engine files (`src/rivretrieve/_internal/engine.py` and `src/rivretrieve/_internal/window_planning.py`) to add `WindowDeclaration.start_extension`. Provider ports must not modify core engine code directly.

**Desired outcome:**
1. Codify a hard rule in `docs/maintenance/provider-ports.md` on `main` prohibiting provider ports from modifying core engine code.
2. Systematically double-check all seven in-scope ports by retracing Steps 1–7 of `docs/maintenance/provider-ports.md` across both `RivRetrieve` and `verification-evidence`, fix clear defects directly, re-verify until green, and merge all green ports onto `main` end to end with full post-merge housekeeping.

## Scope and per-provider visions (progressive discovery)

Read the shared rules, audit checklist, and merge policy in this document first, then follow each port's linked vision for its verified branch state, archive pointers, and port-specific Step 1–7 focus areas.

| Port | Branch / Public PR | Author | Step 8 / Parent issue | Current state vs `origin/main` (`454148cd`) | Per-provider vision |
|---|---|---|---|---|---|
| `ar_snih` | `port/ar-snih` / [#1371](https://github.com/RivRetrieve/RivRetrieve/pull/1371) (Draft) | Frederik (`kratzert`) | [#1351](https://github.com/RivRetrieve/RivRetrieve/issues/1351) / [#729](https://github.com/RivRetrieve/RivRetrieve/issues/729) | `c802e13f`, 0 behind / 9 ahead | [ar_snih Step 8](2026-12-22-ar-snih-step-8-final-review-and-merge.md) |
| `de_bayern` | `port/de-bayern` / [#1317](https://github.com/RivRetrieve/RivRetrieve/pull/1317) | Thiago (`thiagovmdon`) | [#1226](https://github.com/RivRetrieve/RivRetrieve/issues/1226) / [#876](https://github.com/RivRetrieve/RivRetrieve/issues/876) | `84fff902`, 0 behind / 43 ahead; **edits `engine.py` & `window_planning.py`** | [de_bayern Step 8](2026-12-22-de-bayern-step-8-final-review-and-merge.md) |
| `de_rlp` | `port/de-rlp` / [#1418](https://github.com/RivRetrieve/RivRetrieve/pull/1418) | Thiago (`thiagovmdon`) | [#1359](https://github.com/RivRetrieve/RivRetrieve/issues/1359) / [#1302](https://github.com/RivRetrieve/RivRetrieve/issues/1302) | `3d603ec8`, 0 behind / 19 ahead | [de_rlp Step 8](2026-12-22-de-rlp-step-8-final-review-and-merge.md) |
| `il_iwa` | `port/il-iwa` / [#1412](https://github.com/RivRetrieve/RivRetrieve/pull/1412) | Thiago (`thiagovmdon`) | [#1316](https://github.com/RivRetrieve/RivRetrieve/issues/1316) / [#382](https://github.com/RivRetrieve/RivRetrieve/issues/382) | `2d74e28a`, 0 behind / 17 ahead | [il_iwa Step 8](2026-12-22-il-iwa-step-8-final-review-and-merge.md) |
| `is_imo` | `port/is-imo` / [#1497](https://github.com/RivRetrieve/RivRetrieve/pull/1497) | Thiago (`thiagovmdon`) | [#1395](https://github.com/RivRetrieve/RivRetrieve/issues/1395) / [#1299](https://github.com/RivRetrieve/RivRetrieve/issues/1299) | `69da2c88`, 0 behind / 23 ahead | [is_imo Step 8](2026-12-22-is-imo-step-8-final-review-and-merge.md) |
| `lv_lvgmc` | `port/lv-lvgmc` / [#1370](https://github.com/RivRetrieve/RivRetrieve/pull/1370) | Frederik (`kratzert`) | [#1327](https://github.com/RivRetrieve/RivRetrieve/issues/1327) / [#1300](https://github.com/RivRetrieve/RivRetrieve/issues/1300) | `dcfffe49`, 0 behind / 11 ahead | [lv_lvgmc Step 8](2026-12-22-lv-lvgmc-step-8-final-review-and-merge.md) |
| `uk_ea` | `port/uk-ea` (PR to `main` not yet open) | Simon (`simonmoulds`) | [#598](https://github.com/RivRetrieve/RivRetrieve/issues/598) / [#346](https://github.com/RivRetrieve/RivRetrieve/issues/346) | `ab9f165b`, **7 behind** / 53 ahead | [uk_ea Step 8](2026-12-22-uk-ea-step-8-final-review-and-merge.md) |

### Explicit exclusions

- **`ie_epa` (`port/ie-epa`, [#875](https://github.com/RivRetrieve/RivRetrieve/issues/875) / [#1112](https://github.com/RivRetrieve/RivRetrieve/issues/1112)):** Remains deferred on v3 station metadata and listed in `verification-evidence`'s `IN_FLIGHT_PORTS` while blocked by Ireland EPA's Azure WAF JS challenge. Do not touch `ie_epa` or bypass the WAF.
- **Other active ports (`de_niwis`, `es_aca`, `es_cedex`, `it_sir`, `se_smhi`):** Outside `#1541`.
- **Package-wide numeric placeholder stripping ([#969](https://github.com/RivRetrieve/RivRetrieve/issues/969)):** Out of scope; preserve numeric placeholders verbatim per current v4 policy.
- **Cache-recovery failure reporting bug ([#1483](https://github.com/RivRetrieve/RivRetrieve/issues/1483)):** Separate core issue; keep `uk_ea`'s workaround note while `#1483` remains open.

## Settled decisions and constraints

### 1. Hard core-engine isolation rule in `docs/maintenance/provider-ports.md`

- Land a small, dedicated documentation PR on `main` first updating `docs/maintenance/provider-ports.md`:
  - State explicitly as a hard boundary rule that provider ports must **not** modify core engine code (`src/rivretrieve/` outside the provider's own package and standard provider registration/manifest/catalogue-origin wiring).
  - Require that whenever a provider port needs new shared-engine functionality, the contributor/agent must open a separate GitHub issue for the core capability, design/review/merge that feature separately on `main`, and only then align and resume the port.
  - Tighten Step 4's existing wording (*"Identify necessary shared-engine changes rather than hiding them in source code"*) so agents cannot interpret it as license to implement core-engine changes inside a `port/<provider>` branch.
- **One-time grandfather check for `de_bayern`:** Verified inspection confirms that among the seven in-scope ports, **only** `port/de-bayern` modifies core engine files (`src/rivretrieve/_internal/engine.py` and `src/rivretrieve/_internal/window_planning.py`, adding `WindowDeclaration.start_extension`). Audit that 24-line change and its engine/window-planning tests strictly for API cleanliness, invariants, edge cases, and test coverage.
  - If it is clean and sound, grandfather it in `#1317` for this merge while enforcing the new hard rule for all future ports.
  - If it has design or correctness flaws that make it unclean or unsafe, do **not** merge `de_bayern`; hold `de_bayern` and escalate / open a dedicated core issue while continuing with the other six ports.

### 2. Full Step 1–7 retracing audit (offline + controlled evidence)

For each of the seven ports, independently retrace every step of `docs/maintenance/provider-ports.md` across `RivRetrieve` and `verification-evidence` (first syncing the local `verification-evidence` checkout to `origin/main`):

- **Step 1 (Source, scope & access):** Verify publisher identity, access kind (`LiveStages` / `BulkStore` / `CatalogueOnly`), credentials/auth claims, terms/licence/citation accuracy, and verbatim `verified_public_recording` `exact_text` parity against retained source recordings. Check for contradictions between `provider.json`, the research record, `docs/providers/<provider>.md`, and `#870`.
- **Step 2 (Station catalogue & metadata):** Verify reproducible catalogue build wiring (`generate_catalogue.py`, `origins.py`), format v4 artifacts (`format.json` `provenance_sha256`, columnar Parquets, `metadata_fields.json`, `croissant.json`), `StationMetadataField` curation (exact verbatim native names, valid `core_column` / `QuantityParseRule` / `datum` rules, verified `description` + official `reference_url` or `None` when undocumented, snapshot-date notices for time-varying status fields), `declarations/<provider>/station_metadata.json` parity, and `withheld_fields` justifications.
- **Step 3 (Series identity & physical meaning):** Verify `SourceIdentity` vs `PhysicalFacts`, native units and conversions, frequency/statistic definitions, temporal facts (`time_zone`, `label_time`, `day_definition`, DST/multi-region checks), missing-value encodings, `AnnotationSchema` and columnar `ObservationAnnotationTable` usage, and `UnsupportedSourceStructureError` vs `OutcomeStatus.UNSUPPORTED`.
- **Step 4 (Retrieval behavior):** Verify `WindowDeclaration` & `SourceRequestPlanner` contracts, pagination/subdivision stop policies and cycle handling, empty vs null vs failed-request isolation, rolling retention/caps, completeness downgrading, and absence of hidden core-engine workarounds.
- **Step 5 (Provider integration):** Verify lazy `declaration.py` imports, `service_policies` and transport boundaries (`TID251`), columnar Polars parsers (`build_native_frame`, `build_rows_frame`, `parse_mapped_series` / `parse_mapped_group` / `parse_group` / explicit `parse`), shared contract alignment with `main`, and zero unauthorized edits to core engine files.
- **Step 6 (Verification):** Verify retained replay tests across distinct routes, all-provider `test_catalogue_origin_certification.py` enrollment, `test_station_metadata_sources.py` parity, independent hydrological cross-checks (CAMELS / E-STREAMS / Caravan / GRDC or documented absence; `n > 0` overlapping numeric pairs, plots, investigation of discrepancies), historical-reach checks, and controlled `verify.py` acceptance records.
- **Step 7 (User documentation):** Verify `docs/AGENTS.md` compliance, shared provider-page layout verbatim (`Station metadata` and `Request policy` summary rows, exact 6-column `"What you can retrieve"` header), accurate caveats matching delivered behavior, and consistent updates across `README.md`, `docs/README.md`, `mkdocs.yml`, `docs/station-metadata.md`, `docs/request-policies.md`, `docs/_generated/reference-tables.md`, `docs/catalogue-provenance.md`, `docs/scripts/coverage_map.py` (`PROVIDER_COUNTRY`, plus `RESEARCHED_COUNTRY` where applicable), and `docs/assets/coverage-map.png` (visual map shading changes only when a newly implemented country lands: `il_iwa` [`ISR`], `is_imo` [`ISL`], and `lv_lvgmc` [`LVA`]; `ARG`, `DEU`, and `GBR` are already shaded on `main`).
- **Live HTTP probes:** Keep retracing offline against retained controlled evidence by default. Only run a targeted live probe if an audit finding uncovers missing, stale, or contradictory evidence that retained material cannot resolve.

### 3. Remediation and escalation boundary

- **Fix clear defects directly:** Agents repair clear code, contract, test, catalogue/metadata, `verification-evidence` declaration/record, and documentation defects directly on the respective `port/<provider>` branch (and via PRs on `verification-evidence` first whenever archive inputs/declarations change, re-pinning the merged archive SHA in the provider catalogue). Agents are authorized to merge `verification-evidence` PRs for sanitized acceptance summaries and clear defect fixes after independent agent review and passing archive checks (no post-green human gate).
- **Pause and escalate only on genuine blockers:** Hold **only the affected port** and escalate to the maintainer (without blocking unrelated green ports) if a port hits:
  - a substantive scope cut or removal/addition of published products;
  - an ambiguous physical or hydrological interpretation requiring maintainer judgment;
  - missing mandatory source evidence that cannot be resolved cleanly; or
  - an unclean or unsound `WindowDeclaration.start_extension` change on `de_bayern`.

### 4. Autonomous end-to-end execution, sequencing, and merge authorization

- **No post-green human merge gate:** Once agents complete the Step 1–7 audit, apply fixes, and confirm all required checks are green, agents are explicitly authorized to merge the prerequisite `docs/maintenance/provider-ports.md` rule PR, `verification-evidence` acceptance/fix PRs, and each green port PR into `main` end to end.
- **Audit-first cadence:** Complete the Step 1–7 audit across all seven ports before merging so recurring agent patterns (across authors or shared docs/tests) are identified and fixed consistently.
- **PR readiness:**
  - Un-draft `ar_snih` PR [#1371](https://github.com/RivRetrieve/RivRetrieve/pull/1371) once clean and verified.
  - Open the `port/uk-ea` → `main` PR for `uk_ea` after syncing `port/uk-ea` with `main` and completing audit/fixes/verification (recording on [#598](https://github.com/RivRetrieve/RivRetrieve/issues/598) that Step 8 review ownership was transferred from `@thiagovmdon`).
- **Preserve commit and merge history (never rebase or squash):** Sync `port/<provider>` branches with `origin/main` using **merge commits** (`git merge origin/main`), never `git rebase`, and merge port PRs via merge commits (never squash or rebase) so catalogue `provenance.json` commit pins remain intact.
- **Merge order and conflict-resolution hygiene:**
  1. Merge the `docs/maintenance/provider-ports.md` core-engine hard rule PR into `main` first.
  2. If `de_bayern`'s `start_extension` passes core review cleanly, merge `de_bayern` (`#1317`) first among the seven ports so all remaining six ports align with the updated shared engine once.
  3. Merge the remaining green ports sequentially into `main`. Before each merge, bring `port/<provider>` up to date with `origin/main` via merge commit, resolve shared-file conflicts (`provider_manifest.py`, `catalogue_origins.py`, `catalogues/artifact.py`, `README.md`, `docs/README.md`, `mkdocs.yml`, `docs/station-metadata.md`, `docs/request-policies.md`, `docs/_generated/reference-tables.md`, `docs/catalogue-provenance.md`, `docs/scripts/coverage_map.py`, `docs/assets/coverage-map.png`, `tests/conftest.py`, `tests/_provenance.py`, `tests/test_catalogue_origin_certification.py`, and other shared test files), keep provider, country, and live-provider counts accurate (total providers 31 → 38, countries 28 → 31 as `il_iwa`, `is_imo`, `lv_lvgmc` land, live providers 28 → 35), and regenerate generated docs (`uv run python docs/scripts/metadata_fields.py --write` and `uv run python scripts/generate_reference.py`) and `docs/assets/coverage-map.png` (`uv run python docs/scripts/coverage_map.py --out docs/assets/coverage-map.png`, using `--world <path>` offline; required whenever `il_iwa`, `is_imo`, or `lv_lvgmc` adds a newly shaded country, and verify `PROVIDER_COUNTRY` resolves cleanly without `KeyError` on every port).
- **SWE-best-practice re-verification bar:**
  - **Archive checkout and `verify.py` mechanics:** Sync the local `verification-evidence` checkout cleanly to `origin/main` (or use a clean worktree/clone if dirty or absent) and follow `verification-evidence/README.md` for exact `verify.py` (`--catalogue-inputs` and `--tests`) flags and restricted output-directory requirements.
  - **When controlled `verify.py` is required:** Run full controlled `verify.py` (provider tests + `--catalogue-inputs` origin certification + `test_station_metadata_sources.py`) against merged archive revisions and record sanitized acceptance summaries in `verification-evidence` for every port whose own provider code, catalogue artifacts, archive pin, or affected core-engine behavior changed during this effort (this includes `uk_ea` after its sync with `main`, every port remediated during the audit, and `de_bayern` if modified).
  - **When source-independent + doc verification suffices on sync-only merges:** When syncing a port strictly to resolve shared-registry, generated-doc, map, or mechanical shared-test (`tests/conftest.py`, `tests/_provenance.py`, `tests/test_catalogue_origin_certification.py`) conflicts — where the port's own provider code, catalogue artifacts, and archive inputs did not change since its passing controlled `verify.py` run (and note that `de_bayern`'s `start_extension=None` default leaves the other six ports' engine behavior unaffected) — rerun the full source-independent and doc-contract checks: `uv run pytest --logic-only`, `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run python docs/scripts/metadata_fields.py --check`, `uv run python scripts/generate_reference.py --check`, `tests/test_documentation.py`, and `docs/scripts/coverage_map.py` provider-country validation.
  - **CI awareness (`check-docs.yml` runs on `push` to `main`):** Repository PR CI runs `check-lockfile.yml` only — it does **not** run tests, lint, type-checking, or `mkdocs build --strict`. Verify `mkdocs.yml` / `docs/hooks.py` integrity locally before merging (`mkdocs build --strict` where station-explorer assets are available, plus `tests/test_documentation.py`), and confirm `check-docs.yml` passes on `main` after each merge before proceeding to the next port.
- **Security and controlled-material boundary:** Follow `AGENTS.md` and `docs/maintenance/evidence.md`. Keep controlled source material, private paths, credentials, and raw archive bodies strictly out of `RivRetrieve`, public issues, PRs, logs, caches, and distributions. Never weaken checks or modify `tests/typecheck/nominal_window_misuse.py`.

### 5. Post-merge housekeeping

For each merged port:
1. Update the provider ports tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) in place (fetching the latest body immediately before editing): remove `🚧`, tick `- [x]`, and record the merged PR number.
2. Post a concise Step 8 completion summary (following `github-writing` rules) and close the port's Step 8 issue (`#1351`, `#1226`, `#1359`, `#1316`, `#1395`, `#1327`, `#598`) and parent provider issue (`#729`, `#876`, `#1302`, `#382`, `#1299`, `#1300`, `#346`) where all Efforts are complete.
3. Clean up merged branches and temporary worktrees per repository policy (confirming merged remote `port/<provider>` branches are deleted once merged into `main`).
4. Update [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) with the per-port outcomes, merged PRs, and any archive PRs; close `#1541` once all seven in-scope ports are merged (or keep it open with a clear blocker summary for any escalated port).

## Observable completion

- `docs/maintenance/provider-ports.md` on `main` enforces the hard prohibition against provider ports modifying core engine code.
- Every one of the seven ports has been independently audited across Steps 1–7 of `docs/maintenance/provider-ports.md` against both `RivRetrieve` and `verification-evidence`.
- Every green port is merged cleanly onto `main` (preserving merge history) with passing `uv.lock` PR CI, passing post-merge `check-docs.yml` on `main`, `uv run pytest --logic-only`, `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run python docs/scripts/metadata_fields.py --check`, `uv run python scripts/generate_reference.py --check`, accurate `docs/assets/coverage-map.png` (reflecting newly shaded countries `ISR`, `ISL`, `LVA`), and passing controlled `verify.py` acceptance records where required.
- Any port held on a genuine blocker is clearly reported on `#1541` and its Step 8 issue without blocking unrelated green ports.
- Tracker `#870`, Step 8 issues, parent provider issues, and `#1541` accurately reflect final merged/held state, and all temporary worktrees and merged implementation/port branches are audited and cleaned per repository policy.

## Open to implementation

- Parallelization strategy for the seven independent Step 1–7 audits (e.g., isolated worktrees below `.worktrees/`).
- Exact wording and placement of the hard core-engine isolation rule in `docs/maintenance/provider-ports.md`.
- Exact merge order among the six non-engine-touching ports after `de_bayern`.
- Specific remediation changes needed for defects uncovered during the Step 1–7 audits.
