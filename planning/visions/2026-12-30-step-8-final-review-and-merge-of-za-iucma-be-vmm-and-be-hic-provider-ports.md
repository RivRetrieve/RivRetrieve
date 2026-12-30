# Step 8 final review and merge of `za_iucma`, `be_vmm`, and `be_hic` provider ports

- **Provider ports tracker:** [RivRetrieve/RivRetrieve#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
- **Step 8 review issues & parent issues:**
  - `za_iucma`: Step 8 [RivRetrieve/RivRetrieve#1738](https://github.com/RivRetrieve/RivRetrieve/issues/1738) / parent [RivRetrieve/RivRetrieve#877](https://github.com/RivRetrieve/RivRetrieve/issues/877) / PR [RivRetrieve/RivRetrieve#1753](https://github.com/RivRetrieve/RivRetrieve/pull/1753) / archive PR [RivRetrieve/verification-evidence#330](https://github.com/RivRetrieve/verification-evidence/pull/330)
  - `be_vmm`: Step 8 [RivRetrieve/RivRetrieve#1715](https://github.com/RivRetrieve/RivRetrieve/issues/1715) / parent [RivRetrieve/RivRetrieve#1706](https://github.com/RivRetrieve/RivRetrieve/issues/1706) / PR [RivRetrieve/RivRetrieve#1754](https://github.com/RivRetrieve/RivRetrieve/pull/1754) / archive PR [RivRetrieve/verification-evidence#331](https://github.com/RivRetrieve/verification-evidence/pull/331)
  - `be_hic`: Step 8 [RivRetrieve/RivRetrieve#1724](https://github.com/RivRetrieve/RivRetrieve/issues/1724) / parent [RivRetrieve/RivRetrieve#349](https://github.com/RivRetrieve/RivRetrieve/issues/349) / PR [RivRetrieve/RivRetrieve#1755](https://github.com/RivRetrieve/RivRetrieve/pull/1755) (archive PRs `#319`, `#323`, `#324`, `#326`, `#329` already merged on `verification-evidence` `main`)
- **Verified baselines (2026-12-30):**
  - `RivRetrieve` `origin/main`: `ca52cfcf2ee1ee7a1fe96406386056493d787f0a`
  - `RivRetrieve` `origin/port/za-iucma`: `e62896ebf9d4be5d6c9406bb0178aa15f6261920` (0 behind / 6 ahead of `origin/main`)
  - `RivRetrieve` `origin/port/be-vmm`: `e6cfc0713dbc23881c5291564f6fd76dd3309aed` (0 behind / 5 ahead of `origin/main`)
  - `RivRetrieve` `origin/port/be-hic`: `8bb47c53585a4f37b68fa00cac6f9de35271e1dc` (0 behind / 8 ahead of `origin/main`)
  - `verification-evidence` `origin/main`: `fa49cf406cde93bcc8f3121fe75f04fe2712bca6`
  - `verification-evidence` `origin/port/za-iucma`: `2fc55f798133f0180bc629238c0d24619fef844f`
  - `verification-evidence` `origin/port/be-vmm`: `f31e3aeb1b2c9494e280ba9a2b1764ca70515a2b`
- **Precedent workflow:** [2026-12-22 Step 8 final review and merge of aligned provider ports](2026-12-22-step-8-final-review-and-merge-of-aligned-provider-ports.md) ([RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541))
- **Completion statement:** Independently auditing Steps 1–7, remediating and verifying all three provider ports, merging every green port onto `main` (and its companion `verification-evidence` PRs onto `verification-evidence` `main`), and completing tracker and issue housekeeping completes the Step 8 issues ([`#1738`](https://github.com/RivRetrieve/RivRetrieve/issues/1738), [`#1715`](https://github.com/RivRetrieve/RivRetrieve/issues/1715), [`#1724`](https://github.com/RivRetrieve/RivRetrieve/issues/1724)) and parent provider issues ([`#877`](https://github.com/RivRetrieve/RivRetrieve/issues/877), [`#1706`](https://github.com/RivRetrieve/RivRetrieve/issues/1706), [`#349`](https://github.com/RivRetrieve/RivRetrieve/issues/349)) for every merged port (or leaves an individual port's issues open with a clear blocker summary if held for maintainer escalation). Publishing this vision leaves all linked issues open.

## Problem and desired outcome

Three completed provider ports authored by Frederik (`kratzert`) — South Africa IUCMA (`za_iucma`, `#1753`), Belgium Flanders Waterinfo VMM (`be_vmm`, `#1754`), and Belgium Flanders Waterinfo HIC (`be_hic`, `#1755`) — have open PRs targeting `main` and await Step 8 final review and merge. None of the three branches modifies shared-engine code outside its own provider package under `src/rivretrieve/_internal/providers/<provider>/`.

**Desired outcome:** Systematically replay every step (Steps 1–7) of [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md) on `origin/main` across both `RivRetrieve` and `RivRetrieve/verification-evidence` for all three ports, fix clear defects directly on each `port/<provider>` branch (and companion archive branches where needed), verify all required offline and controlled checks pass, and sequentially merge every green port onto `main` end to end with full post-merge housekeeping.

## Scope and explicit exclusions

### In scope

| Port | Branch / Public PR | Step 8 / Parent issue | Companion archive state | Key scope summary |
|---|---|---|---|---|
| `za_iucma` | `port/za-iucma` / [#1753](https://github.com/RivRetrieve/RivRetrieve/pull/1753) | [#1738](https://github.com/RivRetrieve/RivRetrieve/issues/1738) / [#877](https://github.com/RivRetrieve/RivRetrieve/issues/877) | Open PR `verification-evidence#330` (`port/za-iucma`) | Anonymous `LiveStages`, 48 gauges, 3 discharge products (`discharge_12min_dws`, `discharge_12min_zednet`, `discharge_daily_merged`), adds South Africa (`ZAF`) |
| `be_vmm` | `port/be-vmm` / [#1754](https://github.com/RivRetrieve/RivRetrieve/pull/1754) | [#1715](https://github.com/RivRetrieve/RivRetrieve/issues/1715) / [#1706](https://github.com/RivRetrieve/RivRetrieve/issues/1706) | Open PR `verification-evidence#331` (`port/be-vmm`) | Anonymous `LiveStages`, 1,333 river gauges, 73 observed products (`Q`/`H`/`WT`), `be_vmm.quality` annotations |
| `be_hic` | `port/be-hic` / [#1755](https://github.com/RivRetrieve/RivRetrieve/pull/1755) | [#1724](https://github.com/RivRetrieve/RivRetrieve/issues/1724) / [#349](https://github.com/RivRetrieve/RivRetrieve/issues/349) | Already merged on `verification-evidence` `main` (`#319`, `#323`, `#324`, `#326`, `#329`) | Anonymous `LiveStages`, 259 surface-water gauges, 11 products (`Q`/`H`/`W`/`WT`), `be_hic.quality` & `be_hic.tide` annotations |

### Explicit exclusions

- **PR [#1758](https://github.com/RivRetrieve/RivRetrieve/pull/1758) (`feat/1673-it-umbria-verification` → `port/it-umbria`):** Targets an in-progress port branch (not `main`); out of scope.
- **`be_vmm` hydraulic-structure stations (`393` stations):** Confirmed excluded in v1 (`AOW_KUNSTWERK`, `AOW_SAMENWERKING_KUNSTWERKEN`, `PROVINCIES_KUNSTWERKEN`, `AOW_KUNSTWERKEN_IOT` — `389` stage + `8` discharge). Do not expand v1 scope to admit them; verify the exclusion is accurately documented in `docs/providers/be_vmm.md`.

## Settled decisions and constraints

### 1. Full Step 1–7 retracing audit (offline-first + controlled evidence)

Sync the local `verification-evidence` checkout cleanly to `origin/main` (or use a clean worktree) before auditing. Complete the Step 1–7 audit across all three ports before merging any port into `main` so recurring patterns and shared-file interactions are resolved consistently:

- **Step 1 (Source, scope & access):** Verify publisher identity, `ProviderPlugin` declaration (`LiveStages`, credentials, `countries`, `service_policies`), terms/licence/citation accuracy, and verbatim `verified_public_recording` `exact_text` parity against retained recordings. Check consistency across `provider.json`, the private research record, `docs/providers/<provider>.md`, and `#870`.
- **Step 2 (Station catalogue & metadata):** Verify reproducible catalogue build wiring (`catalogue_build.py` `CATALOGUE_PLUGIN`, `generate_catalogue.py`, `origins.py`), format v4 artifacts (`format.json` `provenance_sha256`, columnar Parquets, `metadata_fields.json`, `croissant.json`), `StationMetadataField` curation (verbatim native names, valid `core_column` / `QuantityParseRule` / `datum` rules, verified `description` + official `reference_url` or `None` when undocumented, snapshot-date notices for time-varying fields), `declarations/<provider>/station_metadata.json` parity, and `withheld_fields` justifications.
- **Step 3 (Series identity & physical meaning):** Verify `SourceIdentity` vs `PhysicalFacts`, native units and conversions, frequency/statistic definitions, temporal facts (`time_zone`, `label_time`, `day_definition`, DST/anchor checks), vertical reference/datum claims, missing-value encodings, `AnnotationSchema` and columnar `ObservationAnnotationTable` usage, and `UnsupportedSourceStructureError` vs `OutcomeStatus.UNSUPPORTED`.
- **Step 4 (Retrieval behavior):** Verify `WindowDeclaration` & `SourceRequestPlanner` contracts, window chunking/pagination/error handling, empty vs null vs failed-request isolation, completeness downgrading, and absence of hidden core-engine workarounds.
- **Step 5 (Provider integration):** Verify lazy `plugin.py` imports (no eager `fetch`, `parse`, `config`, or `catalogue_build` imports), `service_policies` and transport boundaries (`TID251`), columnar Polars parsers (`build_native_frame`, `build_rows_frame`, `parse_mapped_series` / `parse_mapped_group` / `parse_group` / explicit `parse`), shared contract alignment with `main`, and **zero** edits to shared-engine files under `src/` outside `src/rivretrieve/_internal/providers/<provider>/`.
- **Step 6 (Verification):** Verify retained replay tests across distinct routes, all-provider `test_catalogue_origin_certification.py` enrollment, `test_station_metadata_sources.py` parity, independent hydrological cross-checks (GRDC-Caravan comparisons with `n > 0` overlapping numeric pairs, plots, discrepancy investigations), deep historical-reach checks, shared test registry enrollments, and controlled `verify.py` acceptance records.
- **Step 7 (User documentation):** Verify `docs/AGENTS.md` compliance, shared provider-page layout verbatim (`Station metadata` and `Request policy` summary rows, exact 6-column `"What you can retrieve"` header), accurate caveats matching delivered behavior, and consistent updates across `README.md`, `docs/README.md`, `mkdocs.yml`, `docs/station-metadata.md`, `docs/request-policies.md`, `docs/_generated/reference-tables.md`, `docs/catalogue-provenance.md`, `docs/scripts/coverage_map.py`, and `docs/assets/coverage-map.png`.
- **Live HTTP probes:** Keep retracing offline against retained controlled evidence by default. Run a targeted live probe only if an audit finding uncovers missing, stale, or contradictory evidence that retained material cannot resolve.

### 2. Preliminary findings already surfaced (verify and remediate)

Discovery surfaced four concrete cross-branch and contract items that must be checked and resolved cleanly during the audit/remediation pass:

1. **`be_vmm` `countries` contract failure:** `port/be-vmm` declares `countries=("BEL", "NLD")` in `plugin.py`, which fails `tests/test_coverage_map.py` (`test_catalogue_counts_match_readme_and_observation_capabilities` asserts every built-in provider declares a single country code) and diverges from `be_hic` (which also includes a cross-border Dutch gauge) and all 43 built-in providers on `main`. Fix `be_vmm` to `countries=("BEL",)` (while keeping cross-border stations documented in `docs/providers/be_vmm.md` and station metadata) unless a deeper contract issue is uncovered.
2. **`README.md` Belgium country-label conflict:** `port/be-vmm` adds `Belgium (Flanders)` alongside `Belgium (Wallonia)`, whereas `port/be-hic` standardizes both `be_hic` and `be_wal` to `Belgium` (and updates `tests/test_be_wal_documentation.py`) to satisfy `tests/test_coverage_map.py`'s one-label-per-ISO-code rule. Harmonize the `Country` label consistently to `Belgium` across `be_hic`, `be_vmm`, and `be_wal`, keeping `tests/test_be_wal_documentation.py`, `tests/test_be_hic_documentation.py`, and `tests/test_be_vmm_documentation.py` aligned.
3. **`za_iucma` coverage map handling:** `port/za-iucma` adds South Africa (`ZAF`, increasing implemented countries from 33 to 34) and removes `ZAF` from `PLANNED_COUNTRY` in `docs/scripts/coverage_map.py`. Note that `docs/assets/coverage-map.png` is gitignored and rendered dynamically by `check-docs.yml` / `publish-pypi.yml` (per `docs/development-conventions.md`), yet `origin/main` still tracks `docs/assets/coverage-map.png` (refreshed on recent new-country merges). Verify `docs/scripts/coverage_map.py` renders `ZAF` cleanly, and update the currently tracked `docs/assets/coverage-map.png` (using `--world <path>` offline if needed) when `za_iucma` lands so the tracked asset does not go stale on `main` (without untracking unrelated repo files out of scope).
4. **Provenance commit reachability & companion `verification-evidence` PRs (`#330`, `#331`, `be_hic`):**
   - `port/za-iucma` and `port/be-vmm` pair with open `verification-evidence` PRs `#330` and `#331` (not yet merged to `verification-evidence` `main`). Audit and merge `#330` and `#331` onto `verification-evidence` `main` first (via merge commits, or rebuild each provider catalogue against the resulting merged `verification-evidence` `main` SHA) so every `catalogue/provenance.json` archive pin is a reachable ancestor of `verification-evidence` `main`.
   - `origin/port/be-hic`'s `catalogue/provenance.json` currently pins pre-squash commits in both `RivRetrieve` (`51ab4fd3...`, `cf9c1d25...`) and `verification-evidence` (`792c06ba...`) that are **not** ancestors of `port/be-hic` or `verification-evidence` `main` (orphaned when earlier PRs `#1740`, `#1743`, and `verification-evidence#324` were squash-merged). Rebuild/re-pin `be_hic`'s catalogue against reachable commits on `port/be-hic` and `verification-evidence` `main` and re-run controlled `verify.py` so `be_hic` matches every existing provider on `main`.
5. **`be_hic` `docs/catalogue-provenance.md` counts:** Unlike `port/za-iucma` and `port/be-vmm`, `origin/port/be-hic` did not update the provider/live counts in `docs/catalogue-provenance.md`; keep `docs/catalogue-provenance.md` accurate across all three sequential merges.

### 3. Remediation and escalation boundary

- **Fix clear defects directly:** Repair clear code, contract, test, catalogue/metadata, `verification-evidence` declaration/record, and documentation defects directly on each `port/<provider>` branch (and via PRs on `verification-evidence` first whenever archive inputs or declarations change, re-pinning the merged archive SHA in the provider catalogue). Agents are authorized to merge `verification-evidence` PRs (`#330`, `#331`, and any fix or acceptance-summary PRs) after independent agent review and passing archive checks.
- **Pause and escalate only on genuine blockers:** Hold **only the affected port** and escalate to the maintainer (without blocking unrelated green ports) if a port hits:
  - a substantive scope cut or addition/removal of published products;
  - an ambiguous physical or hydrological interpretation requiring maintainer judgment; or
  - missing mandatory source evidence that cannot be resolved cleanly.

### 4. Autonomous merge execution, history preservation, and verification bar

- **Autonomous end-to-end merge authorization:** Once the Step 1–7 audit, remediation, and required verification are green, agents are authorized to merge `verification-evidence` PRs and each green provider PR (`#1753`, `#1754`, `#1755`) onto `main` without a post-green human merge gate.
- **Preserve commit and merge history (never squash or rebase):** Sync `port/<provider>` branches with `origin/main` using **merge commits** (`git merge origin/main`) and merge port PRs — as well as companion `verification-evidence` PRs whose commits are pinned in `catalogue/provenance.json` — via **merge commits** (never squash or rebase; or, if an archive PR is not merge-committed, rebuild the provider catalogue against the merged `verification-evidence` `main` SHA) so every commit SHA pinned in `catalogue/provenance.json` remains a reachable ancestor of `main` in its owning repository.
- **Sequential merge and conflict hygiene:** Merge green ports sequentially into `main`. Before each merge, merge `origin/main` into `port/<provider>`, resolve shared-file conflicts (`README.md`, `docs/README.md`, `mkdocs.yml`, `docs/catalogue-provenance.md`, `docs/scripts/coverage_map.py`, `docs/assets/coverage-map.png`, `docs/station-metadata.md`, `docs/request-policies.md`, `docs/_generated/reference-tables.md`, and shared test registries), keep provider/country/live counts accurate (43 → 46 providers, 39 → 42 live + 4 bulk, 33 → 34 countries across all three merges), and regenerate generated docs (`uv run python docs/scripts/metadata_fields.py --write` and `uv run python scripts/generate_reference.py`).
- **Controlled `verify.py` vs offline re-verification bar:**
  - Run full controlled `verify.py` (provider tests + `--catalogue-inputs` origin certification + `test_station_metadata_sources.py`) against merged `verification-evidence` `main` commits and record sanitized acceptance summaries in `verification-evidence` for every port whose provider code, catalogue artifacts, or archive pin changes — covering `za_iucma` and `be_vmm` after `#330` and `#331` land on `verification-evidence` `main`, and `be_hic` after rebuilding/re-pinning its unreachable provenance SHAs.
  - For sync-only conflict merges (strictly resolving shared doc, generated-table, coverage-map, or mechanical shared-test registry conflicts where the port's own provider code, catalogue artifacts, and archive inputs did not change since a passing controlled `verify.py` run), rerun the full offline and doc-contract checks: `uv run pytest --logic-only`, `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run python docs/scripts/metadata_fields.py --check`, `uv run python scripts/generate_reference.py --check`, `tests/test_documentation.py`, `tests/test_coverage_map.py`, and `mkdocs build --strict` (where assets are available).
- **CI awareness (`check-docs.yml` and `test.yml` run on push to `main`):** PR CI only runs `check-lockfile.yml`. Verify `mkdocs.yml`, doc checks, and tests locally before each merge, and confirm both `check-docs.yml` and `test.yml` pass on `main` after each merge before proceeding to the next port.
- **Security and controlled-material boundary:** Follow `AGENTS.md` and `docs/maintenance/evidence.md`. Keep controlled source bodies, request details, credentials, private paths, and raw archive outputs strictly out of `RivRetrieve`, public issues, PRs, logs, caches, and distributions. Never weaken checks or modify `tests/typecheck/nominal_window_misuse.py`.

### 5. Post-merge housekeeping

For each merged port:
1. Update the provider ports tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) in place (fetching the latest body immediately before editing): remove `🚧`, tick `- [x]`, and record the merged PR number.
2. Post a concise Step 8 completion summary (following `github-writing`) and close the port's Step 8 issue (`#1738`, `#1715`, `#1724`) and parent provider issue (`#877`, `#1706`, `#349`).
3. Delete merged remote and local `port/<provider>` branches and remove clean agent-managed disposable worktrees under `.worktrees/` per checkout preservation policy.

## Observable completion

- All three ports (`za_iucma`, `be_vmm`, `be_hic`) have been independently audited across Steps 1–7 of `docs/maintenance/provider-ports.md` against both `RivRetrieve` and `verification-evidence`.
- Companion archive PRs (`verification-evidence#330`, `#331`, plus any fix/acceptance-summary PRs) for merged ports are merged onto `verification-evidence` `main`, with controlled `verify.py` acceptance verified against merged archive commits.
- Every green port is merged onto `main` via merge commit with passing `check-lockfile.yml`, passing post-merge `check-docs.yml` and `test.yml` on `main`, reachable `catalogue/provenance.json` commit pins in both repositories, `uv run pytest --logic-only`, `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run python docs/scripts/metadata_fields.py --check`, `uv run python scripts/generate_reference.py --check`, `tests/test_documentation.py`, `tests/test_coverage_map.py`, and updated `docs/assets/coverage-map.png` shading South Africa (`ZAF`).
- Any port held on a genuine blocker is clearly reported on its PR and Step 8 issue without blocking unrelated green ports.
- Tracker `#870`, Step 8 issues (`#1738`, `#1715`, `#1724`), and parent issues (`#877`, `#1706`, `#349`) accurately reflect merged/held state, and all temporary worktrees and merged port branches are cleaned up.

## Open to implementation

- Parallelization strategy and worktree layout under `.worktrees/` for the three independent Step 1–7 audits.
- Exact sequential merge order among `za_iucma`, `be_vmm`, and `be_hic`.
- Specific remediation changes needed for defects uncovered during the Step 1–7 audits.
