# Step 8 final review and merge of Spain (Catalonia) ACA (`es_aca`)

- **Associated issue:** [RivRetrieve/RivRetrieve#1559](https://github.com/RivRetrieve/RivRetrieve/issues/1559)
- **Parent provider port issue:** [RivRetrieve/RivRetrieve#542](https://github.com/RivRetrieve/RivRetrieve/issues/542) (Steps 1–7 completed in `#1551`–`#1557`)
- **Open port pull request:** [RivRetrieve/RivRetrieve#1599](https://github.com/RivRetrieve/RivRetrieve/pull/1599) (`port/es-aca` → `main`)
- **Provider ports tracker:** [RivRetrieve/RivRetrieve#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
- **Precedent pattern:** [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (Program [#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423)) and [RivRetrieve/RivRetrieve#1590](https://github.com/RivRetrieve/RivRetrieve/issues/1590)
- **Verified starting baselines:**
  - `RivRetrieve` `origin/main` at `a17ff2ee206f30cc3ad1422b7d0d35c13ecefcd0` (42 built-in providers: 38 live + 4 bulk; 33 countries)
  - `RivRetrieve` `origin/port/es-aca` at `f197934289f663055e5cf14ef338238068b29d7d` (16 ahead, 1 behind `origin/main`; `MERGEABLE` / `CLEAN`)
  - `RivRetrieve/verification-evidence` `origin/main` at `f524253bf0a2e69247dd23931a6826739c40f0f7`
- **Completion statement:** Independently auditing `es_aca` across Steps 1–7 of `docs/maintenance/provider-ports.md`, remediating any clear defects on `port/es-aca` (and `RivRetrieve/verification-evidence` where needed), passing all local, documentation, CI, and controlled `verify.py` checks (with a sanitized acceptance summary archived in `verification-evidence`), merging PR [#1599](https://github.com/RivRetrieve/RivRetrieve/pull/1599) onto `main` via merge commit, and completing tracker, issue, and branch housekeeping completes [#1559](https://github.com/RivRetrieve/RivRetrieve/issues/1559) (and parent port [#542](https://github.com/RivRetrieve/RivRetrieve/issues/542)) — or leaves `#1559` and `#542` open with an explicit blocker report if review uncovers a genuine escalation blocker. Publishing this vision leaves `#1559` open.

## Problem and desired outcome

The Spain (Catalonia) *Agència Catalana de l'Aigua* (`es_aca`) provider port has completed Steps 1–7 on `port/es-aca`, passed manual notebook and ACA-portal review by `@thiagovmdon` (`2026-12-23`), and is open for final Step 8 review and merge in PR [#1599](https://github.com/RivRetrieve/RivRetrieve/pull/1599) (assigned to `@CooperBigFoot`).

**Desired outcome:** Perform a thorough, independent Step 8 review of `es_aca` retracing Steps 1–7 of `docs/maintenance/provider-ports.md` across both `RivRetrieve` and `RivRetrieve/verification-evidence` (matching the `#1541` / `#1423` review bar), fix any clear defects directly, archive a sanitized controlled `verify.py` acceptance record, merge `#1599` cleanly into `main` — bringing RivRetrieve to **43 built-in providers** (**39 live + 4 bulk**) across **33 countries** — and complete all post-merge housekeeping.

## Verified repository and archive facts

- **Provider scope on `port/es-aca`:** Anonymous `LiveStages` provider covering 91 `EA*` river gauging stations (310 station-product pairs: 88 `daily_discharge`, 89 `daily_stage`, 67 `5min_discharge`, 66 `5min_stage`) across Catalonia's internal river basins plus 3 non-overlapping ACA-operated Riu de Siurana gauges (`EA041`, `EA111`, `EA112`; reported 0 overlap with `es_cedex`). Uses three Catalan Open Data Socrata SODA 2.1 views (`hprm-xuw7` daily 2000–present; unified `mmzz-keb8` 1996–2009 + `9evs-b5nk` 2010–2019 5-minute) and OGC WFS `AIGUA:AIGUA_XARXES_CONTROL_AUTO` (`EPSG:25831` → `EPSG:4326`). Explicitly excludes `3yr3-vq6y`, `2bwe-vgpr`, reservoirs (`E01`–`E18`), water temperature, and SDIM.
- **Core-engine isolation (`#1576`):** Clean at baseline (`f1979342`). Outside `src/rivretrieve/_internal/providers/es_aca/`, `src/` touches only the three standard enrollment lines (`src/rivretrieve/_internal/provider_manifest.py`, `src/rivretrieve/_internal/catalogue_origins.py`, `src/rivretrieve/_internal/catalogues/artifact.py`).
- **Country coverage map:** Spain (`ESP`) is already shaded on `docs/assets/coverage-map.png` via `es_cedex`. Verify `es_aca` is enrolled cleanly in `PROVIDER_COUNTRY` in `docs/scripts/coverage_map.py`.
- **Archive state (`RivRetrieve/verification-evidence`):** `declarations/es_aca/catalogue.json`, `declarations/es_aca/station_metadata.json`, `research/es-aca-source-access.md`, `tests/source/test_es_aca_{catalogue,retrieval}.py`, `tests/test_es_aca_catalogue_evidence.py`, and `verification/es_aca/{__init__,catalogue,retrieval}.py` are merged on `origin/main` (`f524253b`). No `acceptance/` record for `es_aca` exists yet on `origin/main`, and the local sibling checkout is behind `origin/main` (sync cleanly or use an isolated checkout before running controlled verification).
- **External benchmark caveat:** PR `#1599` documents that no local CAMELS or E-STREAMS benchmark covers Catalonia's internal river basins (`es_cedex` covers inter-community basins outside ACA), so Step 6 relied on manual spot-checking against ACA's portal.
- **Tracker `#870` state:** The `es_aca` entry on `#870` still reflects the pre-Step-1 draft description (referencing `3yr3-vq6y` and SDIM `.xlsx` exports) with `- [ ] 🚧`; it must be updated in place on merge to `- [x]`, the delivered Socrata + WFS scope, and `merged in #1599`.
- **Active concurrent work (`#1600`):** Issue [#1600](https://github.com/RivRetrieve/RivRetrieve/issues/1600) (vision in `planning/visions/2026-12-23-polars-2-x-migration-se-smhi-fix-and-fresh-dependency-ci.md`) is actively being implemented in `.worktrees/visions/effort-1600-polars-2-se-smhi-ci`, migrating `main` to `polars>=2.1.0`, relaxing Polars-writer-footer Parquet byte comparisons in `tests/_catalogue.py` and `tests/test_catalogue_origin_certification.py`, and adding locked + freshly-resolved GitHub Actions `pytest --logic-only` CI. `es_aca` uses JSON/WFS with no `pl.read_csv` calls and no `src/` file overlap with `#1600`.

## Scope boundaries and explicit exclusions

### In scope
- Independent Step 1–7 retracing audit of `es_aca` (`port/es-aca` / PR `#1599` and its corresponding records in `RivRetrieve/verification-evidence`).
- Direct remediation of clear code, contract, test, catalogue/metadata, documentation, or `verification-evidence` defects uncovered during the audit.
- Synchronization of `port/es-aca` with `origin/main` (via merge commit), controlled `verify.py` verification, archival of the sanitized acceptance summary in `RivRetrieve/verification-evidence`, merge of `#1599` into `main` (via merge commit), and post-merge housekeeping (`#870`, `#1559`, `#542`, remote `port/es-aca` deletion, and cleanup of worktrees created by this effort).

### Explicit exclusions
- Modifying shared-engine code (`src/rivretrieve/` outside `src/rivretrieve/_internal/providers/es_aca/` and the three standard enrollment files).
- Touching or disturbing `.worktrees/visions/effort-1600-polars-2-se-smhi-ci` or any other pre-existing worktree/branch not created by this effort.
- Requiring a new external hydrological benchmark where none covers Catalonia's internal river basins.
- Designing package-wide numeric sentinel stripping (`#969`) or altering other providers.

## Settled decisions and constraints

### 1. Race-safe coordination with active `#1600`
- Start immediately in an isolated worktree under `.worktrees/visions/` without waiting for `#1600` and without disturbing `#1600`'s active worktree.
- Merge `#1599` as soon as it is green.
- If `#1600` lands on `main` before `#1599` merges, bring `port/es-aca` up to date with `origin/main` via **merge commit**, reconcile any shared test or CI overlap (such as `tests/test_catalogue_origin_certification.py` or Polars 2.x verification), and re-run the affected local, CI (locked + unlocked), and controlled `verify.py` checks under Polars 2.x before merging `#1599`.

### 2. Full offline-first Steps 1–7 retracing audit (matching `#1541`)
Independently verify every step of `docs/maintenance/provider-ports.md` across both `RivRetrieve` and `RivRetrieve/verification-evidence`:

- **Step 1 (Source, scope & access):** Verify publisher identity, anonymous `LiveStages` access, `robots.txt` `Crawl-delay: 1` basis, terms/licence/citation verbatim `verified_public_recording` `exact_text` parity against retained source recordings, documented exclusions (`3yr3-vq6y`, `2bwe-vgpr`, reservoirs, water temperature, SDIM), and consistency across `provider.json`, `research/es-aca-source-access.md`, `docs/providers/es_aca.md`, and `#870`.
- **Step 2 (Station catalogue & metadata):** Verify reproducible catalogue build wiring (`generate_catalogue.py`, `origins.py`), format v4 artifacts (`format.json` `provenance_sha256`, columnar Parquets, `metadata_fields.json`, `croissant.json`), WFS `EPSG:25831` → `EPSG:4326` reprojection and zero overlap with `es_cedex`, `StationMetadataField` curation (core `station_name` + 5 verbatim extras including `Superfície de conca drenada` with `source_unit=None`, no ad-hoc numeric sentinel masking per `#969`, verified descriptions/`reference_url`s or `None`), and parity with `declarations/es_aca/station_metadata.json` and `withheld_fields`.
- **Step 3 (Series identity & physical meaning):** Verify dynamic 1:N `SourceIdentity` (`variant=<codi_variable>`), continuous `_BDX` 5-minute identity across the `mmzz-keb8` / `9evs-b5nk` boundary, `PhysicalFacts` (`time_zone="unknown"`, units, frequency/statistic definitions), verbatim duplicate/outlier preservation, `es_aca.quality` (`nivell_qualitat`) `AnnotationSchema` and columnar `ObservationAnnotationTable`, and `UnsupportedSourceStructureError` vs `OutcomeStatus.UNSUPPORTED`.
- **Step 4 (Retrieval behavior):** Verify `WindowDeclaration` & `SourceRequestPlanner` contracts, pagination/subdivision stop policies and cycle handling, empty vs null vs failed-request isolation, completeness downgrading, and absence of hidden core-engine workarounds.
- **Step 5 (Provider integration):** Verify lazy `declaration.py` imports, `service_policies` (`es_aca.socrata`, `es_aca.sig_wfs`) and transport boundary (`TID251`), columnar Polars parsing (`build_native_frame` / `build_rows_frame`), shared contract alignment with `main`, shared test/registry enrollments (`tests/conftest.py`, `tests/_provenance.py`, `tests/test_catalogue_origin_certification.py`, etc.), and strict zero shared-engine diffs (`#1576`).
- **Step 6 (Verification):** Verify retained replay tests across distinct routes, all-provider origin certification, `test_station_metadata_sources.py` parity, historical-reach verification, the documented absence of a local CAMELS/E-STREAMS benchmark plus ACA-portal spot-check record (accepting that documented absence once verified rather than requiring a new benchmark), and controlled `verify.py` certification with a sanitized acceptance summary archived in `RivRetrieve/verification-evidence`.
- **Step 7 (User documentation):** Verify `docs/AGENTS.md` compliance, shared provider-page layout verbatim on `docs/providers/es_aca.md` (`Station metadata` and `Request policy` summary rows, exact 6-column `"What you can retrieve"` header), accurate caveats matching delivered behavior, and consistent updates across `README.md`, `docs/README.md`, `mkdocs.yml`, `docs/station-metadata.md`, `docs/request-policies.md`, `docs/_generated/reference-tables.md`, `docs/catalogue-provenance.md`, and `docs/scripts/coverage_map.py`.
- **Live HTTP probes:** Stay offline against retained controlled evidence by default. Run a targeted live HTTP probe only if the audit uncovers missing, stale, or contradictory evidence that retained material cannot resolve.

### 3. Autonomous remediation, merge authority, and escalation boundary
- **Fix clear defects directly:** Repair clear code, contract, test, catalogue/metadata, documentation, or `verification-evidence` defects directly on `port/es-aca` (and via reviewed, merged PRs on `RivRetrieve/verification-evidence` first whenever archive declarations/evidence change, re-pinning the merged archive SHA in the catalogue if rebuilt). Archive the sanitized controlled `verify.py` acceptance summary via a reviewed, merged PR on `RivRetrieve/verification-evidence`.
- **No post-green human merge gate:** Once all audit items, remediations, and required checks are green, agents are authorized to refresh PR `#1599`'s description if anything changed during review, merge `#1599` onto `main`, and complete all post-merge housekeeping end to end.
- **Pause and escalate only on genuine blockers:** Hold PR `#1599` and report the exact blocker on `#1559` without merging only if the audit uncovers:
  - a substantive scope change (adding or removing published products);
  - an ambiguous physical or hydrological interpretation requiring maintainer judgment;
  - missing mandatory source evidence that cannot be resolved cleanly; or
  - a requirement for a core-engine change (`#1576`).

### 4. Merge hygiene, verification bar, and post-merge housekeeping
- **Preserve commit and merge history (never rebase or squash):** Sync `port/es-aca` with `origin/main` using **merge commits** (`git merge origin/main`), and merge PR `#1599` into `main` via **merge commit** so packaged `catalogue/provenance.json` commit pins remain valid.
- **Required verification before merge:**
  - Local gates on updated `port/es-aca`: `uv run pytest --logic-only`, `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run python scripts/generate_reference.py --check`, `uv run python docs/scripts/metadata_fields.py --check`, `uv run mkdocs build --strict` (where station-explorer assets are available), and `tests/test_documentation.py`.
  - Controlled `verify.py` against merged `RivRetrieve/verification-evidence` `origin/main` covering `es_aca` catalogue origin certification, `es_aca` private source/retrieval tests, and all-provider `test_station_metadata_sources.py` (with sanitized acceptance summary archived in `verification-evidence`).
  - PR CI green (`check-lockfile.yml`, plus the new `#1600` locked/unlocked CI checks if `#1600` lands on `main` first).
- **Post-merge verification & housekeeping:**
  - Confirm `check-docs.yml` (and any newly landed `main` test CI from `#1600`) passes on `main` after `#1599` merges.
  - Update tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) in place (fetching the latest body immediately before editing): remove `🚧`, tick `- [x]`, update the summary to the delivered Socrata + WFS scope, and record `merged in #1599`.
  - Post concise `github-writing`-compliant completion summaries (recording merge SHA, verification results, and archive acceptance PR) and close [#1559](https://github.com/RivRetrieve/RivRetrieve/issues/1559) and [#542](https://github.com/RivRetrieve/RivRetrieve/issues/542).
  - Delete the merged remote `port/es-aca` branch and remove only clean disposable worktrees and merged local branches created by this effort (preserving `#1600` and any other pre-existing checkouts).

### 5. Security and hard boundaries
- Follow `AGENTS.md`, `docs/maintenance/provider-ports.md`, `docs/maintenance/evidence.md`, and `docs/AGENTS.md`.
- Keep controlled source material, private paths, credentials, and raw archive bodies strictly out of `RivRetrieve`, public issues, PRs, logs, caches, and distributions.
- Never weaken mandatory checks or modify `tests/typecheck/nominal_window_misuse.py`.

## Externally observable evidence of success

- Independent Step 1–7 audit findings (and any remediations) are verified clean across `RivRetrieve` (`port/es-aca`) and `RivRetrieve/verification-evidence`.
- PR [#1599](https://github.com/RivRetrieve/RivRetrieve/pull/1599) is merged into `main` via merge commit with zero unauthorized shared-engine diffs and passing PR + post-merge `main` CI (`check-lockfile.yml`, `check-docs.yml`, and `#1600` test CI if landed).
- Final `origin/main`-synced `port/es-aca` (verified identically on merged `main`, or re-run on `main` if any merge-time change occurs) passes `uv run pytest --logic-only`, `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run python scripts/generate_reference.py --check`, `uv run python docs/scripts/metadata_fields.py --check`, and controlled `verify.py` (with sanitized acceptance record merged in `RivRetrieve/verification-evidence`), reflecting **43 built-in providers** (**39 live + 4 bulk**) and **33 countries**.
- Tracker `#870` is ticked with accurate delivered scope and `#1599`; `#1559` and `#542` are closed with concise completion summaries; remote `port/es-aca` is deleted; and all worktrees created for this effort are audited and cleaned cleanly.

## Risks and uncertainties to check during execution

- **Concurrent `#1600` landing:** If `#1600` lands on `main` mid-review, `port/es-aca` will need a merge-commit sync against `origin/main` and fresh verification under Polars `>=2.1.0` (including verifying `tests/test_catalogue_origin_certification.py` reconciliation and the new unlocked CI check).
- **Undiscovered Step 1–7 defects:** The independent audit could surface defects in `es_aca` metadata curation, series/annotation semantics, pagination/error handling, `verification-evidence` declarations/recordings, or documentation requiring fixes and re-certification before merge — or a genuine escalation blocker that pauses merge.
- **Local `verification-evidence` checkout lag:** The sibling `verification-evidence` checkout is behind `origin/main` (`f524253b`) and must be synced cleanly (or cloned/worktreed cleanly) before running controlled `verify.py`.

## Open to implementation

- Exact isolated worktree path under `.worktrees/visions/` and audit parallelization strategy across Steps 1–7.
- Exact remediation commits (if any defects are uncovered) and acceptance-summary directory naming in `RivRetrieve/verification-evidence`.
