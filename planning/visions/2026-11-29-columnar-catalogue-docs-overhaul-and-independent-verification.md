# Columnar catalogue documentation overhaul and independent verification

This vision implements Step 2 of the columnar catalogue overhaul, tracked in [issue #1137](https://github.com/RivRetrieve/RivRetrieve/issues/1137), following Step 1 ([issue #1134](https://github.com/RivRetrieve/RivRetrieve/issues/1134)) on the dedicated integration branch `feat/1134-columnar-catalogue` (**not** `main`). Publishing this document alone does not finish #1137 or #1134 or start implementation.

Implementing this vision completes Step 2 on `feat/1134-columnar-catalogue` and finishes the overhaul by opening **one PR** from `feat/1134-columnar-catalogue` into `main` requesting and tagging `@kratzert` as reviewer. Merge authority to `main` is withheld: do **not** merge into `main`; keep #1134 and #1137 open until `@kratzert` reviews and merges that PR into `main` (the final PR into `main` carries closing references for both #1134 and #1137).

## Context on `feat/1134-columnar-catalogue`

Step 1 (#1134), defined in [the Step 1 vision](2026-11-29-columnar-catalogue-storage-predicate-pushdown-and-decoupled-provenance.md), landed on `feat/1134-columnar-catalogue` through PR #1140 (22 built-in providers plus `za_dws`) and PR #1141 (syncing `origin/main` at `d10e3a76` and porting `uk_nrfa`), leaving `feat/1134-columnar-catalogue` at `56d2034e` with:

- **23 built-in providers** (`uk_nrfa` included) plus unmanifested `za_dws` (**24 packaged v3 catalogues** total), untouched `**/provenance*` files, and unchanged `uv.lock`;
- v3 columnar catalogues (`physical_facts.parquet`, `source_series.parquet`, `format.json` v3 with `provenance_sha256`, regenerated `croissant.json`, removed `source_series.json`), `provider.json` terms parity with `verified_catalogue_terms(provenance)`, lazy provider declarations, Polars predicate pushdown, Polars-backed `_Selection` with narrowed pushdown semantics, decoupled `rr.provenance(provider)` and `rr.bundle_provenance(content)`, and v6 archival bundles (`to_bundle(..., include_provenance=True)`);
- only minimal CI-green documentation edits ([reference.md](../../docs/reference.md) and [catalogue-evidence.md](../../docs/catalogue-evidence.md)) and `--logic-only` verification (which deselects `@pytest.mark.recorded(...)` tests, including [test_documentation_examples.py](../../tests/test_documentation_examples.py), [test_camels_documentation.py](../../tests/test_camels_documentation.py), most provider documentation suites, and [test_catalogue_origin_certification.py](../../tests/test_catalogue_origin_certification.py)).

A fresh, independent agent (not the Step 1 implementer) now audits Step 1 end-to-end, executes the full documentation overhaul, confirms every documented code snippet runs as documented, and opens the final review PR into `main`.

## Scope and boundaries

- **Target branch for Step 2 work:** `feat/1134-columnar-catalogue` (merge into `main` is strictly withheld).
- **In scope:**
  1. Independent audit, verification (public + private-archive recorded suites), and direct defect fixing for Step 1 on `feat/1134-columnar-catalogue`.
  2. Comprehensive overhaul of user, API, architecture, evidence, provenance, example, and maintainer documentation, keeping `README.md` simple and lean.
  3. Execution and output verification of every Python code snippet across `README.md` and `docs/` (all 91 unique tracked blocks across `README.md` and `docs/**/*.md`, excluding the generated `docs/index.md` mirror of `README.md`, plus every added or updated block).
  4. Syncing with `origin/main` if needed, re-verifying, and opening the single final PR from `feat/1134-columnar-catalogue` into `main` requesting and tagging `@kratzert`.
- **Explicitly excluded:**
  - Issue #602 (typed/provider-specific `station_metadata.parquet` redesign) remains out of scope.
  - Do not expand `README.md` with new provenance or catalogue-internal documentation; keep it focused for newcomers and fix it only if any existing statement or snippet is inaccurate.
  - Do not modify `**/provenance*` files for unchanged catalogues unless an actual defect requires it (escalate before touching certified provenance files).

## Part 1 — Fresh independent audit and verification pass

Independently review and re-verify Step 1 on `feat/1134-columnar-catalogue` against every settled decision, acceptance criterion, and pitfall in [the Step 1 vision](2026-11-29-columnar-catalogue-storage-predicate-pushdown-and-decoupled-provenance.md):

1. **Packaged v3 catalogue & metadata integrity (all 24 catalogues: 23 built-in + `za_dws`):**
   - Confirm `format.json` uses `catalogue_format_version: 3` with `provenance_sha256`, `physical_facts.parquet` and `source_series.parquet` exist, zero `source_series.json` files remain, and `**/provenance*` and `uv.lock` remain unaltered relative to `origin/main`.
   - Confirm exact `provider.json` (`license`, `citation`) parity with `verified_catalogue_terms(provenance)` across all 24 packaged catalogues.
   - Confirm valid `croissant.json` descriptors (`mlcroissant` validation and SHA-256/byte-size consistency) across all 24 catalogues (note that [tests/test_catalogue_descriptor.py](../../tests/test_catalogue_descriptor.py) currently checks `BUILTIN_PROVIDER_IDS` (23), so verify `za_dws/catalogue/croissant.json` explicitly as well).
2. **Layer 1 structural I/O & pushdown invariants:**
   - Audit [tests/test_catalogue_lazy_pushdown.py](../../tests/test_catalogue_lazy_pushdown.py) and the implementation in `src/rivretrieve/_internal/` against every Layer 1 requirement and pitfall in the Step 1 vision:
     - Zero-catalogue-load verbs (`providers()`, `policy()`, `cache_status()`, `clear_cache()`, `audit_cache()`, `recover_cache()`, `download()` pre-checks) open zero catalogue data or provenance files.
     - `products(provider=...)` reads only `products.parquet` for the target provider(s).
     - Single-provider `find(provider=...)` and targeted `find(...)` open zero unrelated provider files, zero `provenance*` files, and prune non-matching providers via `physical_facts.parquet` without opening their `stations`, `station_products`, or `source_series` Parquets.
     - `fetch(...)` opens zero `provenance*` files and zero unrelated provider files.
     - `metadata(selection)` pushes `station_id` filtering into `scan_parquet`.
     - `find(series_id=...)` works accurately on product-wide providers (`au_bom`, `br_ana`, etc.).
     - Synthetic in-memory registry providers (`_registry.register(...)` / `_DEFAULT_PROVIDER_REGISTRATION_ENABLED`) work without reintroducing eager built-in catalogue loading.
     - Narrowed pushdown semantics hold (physically filtered selections retain only matching series, inventories, and stations associated with those matching series; unresolved explicit `variant`/`series_id` routes still reach the publisher; unfiltered `find(provider=...)` retains all stations of that provider).
     - Bundle v6 semantics hold: default `to_bundle(...)` embeds zero provenance relation tables; `to_bundle(..., include_provenance=True)` embeds validated Profile 3 files returning from `rr.bundle_provenance(content)` (failing explicitly if requested where packaged provenance is unavailable); `from_bundle()` validates offline without loading archival provenance tables and rejects v5 and earlier bundles.
3. **Layer 2 cold-process benchmark suite:**
   - Re-run [tests/benchmarks/catalogue_discovery.py](../../tests/benchmarks/catalogue_discovery.py) fresh via `--baseline-repo` against a temporary `origin/main` checkout (placed under `.worktrees/` per checkout policy and removed after verification) across all 23 built-in providers, and confirm every target budget in the Step 1 vision holds relative to the `origin/main` baseline.
4. **Public + private-archive test suites & wheel packaging:**
   - Public checks: `uv run --frozen pytest --logic-only`, `uv run --frozen ruff format --check`, `uv run --frozen ruff check`, `uv run --frozen ty check src`, `uv run --frozen python scripts/generate_reference.py --check`, wheel build (`uv build`) and installed-wheel offline discovery ([tests/test_packaging_carries_catalogues.py](../../tests/test_packaging_carries_catalogues.py)).
   - Private-archive recorded checks: execute the `@pytest.mark.recorded(...)` suites (documentation examples, provider replays, and [tests/test_catalogue_origin_certification.py](../../tests/test_catalogue_origin_certification.py)) using the local `verification-evidence` checkout following [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md). Report any genuinely unavailable archive input as blocked rather than weakening assertions.
   - Documentation site checks: [docs/scripts/generate_station_catalogue.py](../../docs/scripts/generate_station_catalogue.py), [docs/scripts/coverage_map.py](../../docs/scripts/coverage_map.py), [tests/test_documentation.py](../../tests/test_documentation.py), [tests/test_reference_contracts.py](../../tests/test_reference_contracts.py), and `uv run --frozen mkdocs build --strict` (checking `docs/hooks.py` prerequisites explicitly; note any missing local secret such as `VITE_CARTO_BASEMAP_API_KEY` for `web/station-explorer` while still verifying every build step available locally).
5. **Defect-fix authority:**
   - If the audit finds clear defects, missing structural invariants, docstring/API mismatches, or vision-conformance gaps in Step 1's code, fix them directly on `feat/1134-columnar-catalogue` with regression tests and summarize every finding and fix in the final PR.
   - Stop and escalate to the user only if a finding requires changing a settled public API or architectural decision from the Step 1 vision.

## Part 2 — Comprehensive documentation overhaul and executable snippet guarantee

Update all user and maintainer documentation following [docs/AGENTS.md](../../docs/AGENTS.md) and the public NumPy docstring rules in [AGENTS.md](../../AGENTS.md):

- **[README.md](../../README.md):** Keep simple and lean; do not add new provenance/catalogue-internal sections. Verify its two existing Python snippets execute cleanly and edit only if factually inaccurate.
- **[docs/usage.md](../../docs/usage.md):**
  - Add clear explanations and runnable examples for on-demand `rr.provenance(provider)`, archival exports via `rr.to_bundle(..., include_provenance=True)`, and reading archived evidence offline via `rr.bundle_provenance(content)`.
  - Clarify that default `to_bundle()` retains lightweight provenance identity and header fingerprint rather than full `CatalogueEvidence`, and update the retired-bundle-format note from "version 4 and earlier" to **version 5 and earlier** (matching v6 enforcement in [export_bundle.py](../../src/rivretrieve/_internal/export_bundle.py)).
  - Explain narrowed physical-filter selection behavior where users rely on `rr.series(selection)` or `.locations`.
- **[docs/reference.md](../../docs/reference.md), source docstrings, and [docs/_generated/reference-tables.md](../../docs/_generated/reference-tables.md):**
  - Audit all new and updated public functions, configuration types, and returned types (`provenance`, `bundle_provenance`, `to_bundle`, `from_bundle`, `_Selection`, `ObservationProvenance`, `catalogue_provenance_sha256`, `find`, `pick`, `products`, `metadata`, `providers`, `policy`) so NumPy docstrings, signatures, units/constraints, failure behavior, and generated reference tables match runtime behavior.
- **[docs/architecture.md](../../docs/architecture.md):**
  - Replace stale discovery/selection/provenance prose (including the claim that a selection carries "acquired catalogue evidence") with accurate documentation of per-provider v3 columnar catalogues, lazy loading / zero-catalogue-load verbs, Polars predicate pushdown, Polars-backed `_Selection` and narrowed pushdown semantics, rectified `provider.json` terms, decoupled `CatalogueEvidence` (`rr.provenance()` / `rr.bundle_provenance()`), CI-vs-runtime validation boundaries, and bundle format v6.
- **[docs/catalogue-evidence.md](../../docs/catalogue-evidence.md):**
  - Replace stale `source_series.json` references with v3 columnar files (`physical_facts.parquet`, `source_series.parquet`, `format.json` v3), and document on-demand `rr.provenance()` and `rr.bundle_provenance()` validation contracts.
- **[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md):**
  - Update the committed catalogue artifact list to cover v3 files (`format.json`, `physical_facts.parquet`, `source_series.parquet`, `series_claims.parquet`, `station_metadata.parquet`, `products.parquet`, `stations.parquet`, `station_products.parquet`, `provider.json`, `provenance.json`, five `provenance_*.parquet` files, `croissant.json`).
  - Replace the stale Python `acquisition_provenance` section with decoupled `rr.provenance()`, `rr.bundle_provenance()`, and `catalogue_provenance_sha256`, and document `provider.json` vs. `verified_catalogue_terms` parity.
- **[docs/examples/camels-us.md](../../docs/examples/camels-us.md):**
  - Clarify the `rr.to_bundle(result)` note so readers understand default bundles preserve selection/result data and lightweight provenance identity, while `include_provenance=True` archives full catalogue evidence.
- **[docs/maintenance/provider-ports.md](../../docs/maintenance/provider-ports.md) and [docs/maintenance/testing.md](../../docs/maintenance/testing.md):**
  - Document v3 columnar catalogue generation, lazy provider declarations (`LiveStages(stages_loader=...)` avoiding eager `fetch`/`parse` imports and `croissant.json` reads at discovery time), `provider.json` terms parity enforcement, and the two-layer catalogue testing pattern (Layer 1 structural I/O invariants + Layer 2 cold-process benchmarks).
- **Provider pages (`docs/providers/*.md`) and supporting guides ([docs/station-metadata.md](../../docs/station-metadata.md), `CONTEXT.md`):**
  - Audit for broken links, stale API/terminology references, or behavioral drift caused by the overhaul and fix real discrepancies.

### Executable code-snippet guarantee

Every Python code snippet in `README.md` and `docs/` (all 91 unique tracked blocks across `README.md` and `docs/**/*.md`, excluding the generated `docs/index.md` mirror, plus every added or updated block) must be **actually run and confirmed working with accurate displayed output**:

1. **Automated recorded & offline doc suites:** Run all existing doc test suites with `verification-evidence` ([tests/test_documentation.py](../../tests/test_documentation.py), [tests/test_supporting_documentation.py](../../tests/test_supporting_documentation.py), [tests/test_documentation_examples.py](../../tests/test_documentation_examples.py), [tests/test_camels_documentation.py](../../tests/test_camels_documentation.py), and all 16 existing `tests/test_*_documentation.py` suites).
2. **Automated CI coverage for new/edited offline snippets:** Add `--logic-only` executable test coverage for all new/edited offline examples (`rr.provenance()`, `rr.bundle_provenance()`, `to_bundle(..., include_provenance=True)`, etc.) so regressions are caught automatically.
3. **Verification of the 7 provider pages without dedicated doc test files (`au_bom`, `ba_fhmzbih`, `br_ana`, `cz_chmi`, `dk_vanda`, `fi_syke`, `fr_hydroportail`) and remaining standalone snippets:**
   - Run every offline discovery/selection/metadata portion deterministically against packaged v3 catalogues.
   - Run every `fetch()` snippet using matching retained recordings in `verification-evidence` where exact matches already exist (e.g., `br_ana` `15400000` `2020-01-10`..`2020-01-12` and `fr_hydroportail` `Y251002001` `2020-01-01`..`2020-01-02`, plus any others matched in the archive) and live execution against open-access publisher APIs for the remaining open providers (`au_bom`, `ba_fhmzbih`, `cz_chmi`, `dk_vanda`, `fi_syke`).
   - Fix any broken API calls, aged-out rolling date windows, or drifted output comments so copied snippets work as documented.
   - Record an explicit per-page snippet verification ledger (how each page's blocks were executed and verified; if an external live agency endpoint is temporarily unreachable or aged out, report cleanly rather than fabricating output).

## Part 3 — Final PR handoff to `main`

1. Land all Step 2 audit fixes, documentation updates, and doc/verification tests on `feat/1134-columnar-catalogue`.
2. If `origin/main` has advanced during Step 2, merge `origin/main` cleanly into `feat/1134-columnar-catalogue` and re-verify before opening the final PR.
3. Open **one PR** from `feat/1134-columnar-catalogue` into `main`:
   - Request `@kratzert` as reviewer and tag `@kratzert` in the PR body.
   - Include closing keywords for both #1134 and #1137 in the PR body so both issues stay open during review and auto-close only when `@kratzert` merges into `main`.
   - Organize the PR body for reviewability: a concise review guide (core engine/API changes, v3 catalogue migrations, tests/benchmarks, docs overhaul), explicit summary of intentional breaking changes (`acquisition_provenance` removal, bundle v5 → v6, narrowed pushdown semantics, runtime cross-provider validation removal), independent audit findings and fixes, the fresh 23-provider Layer 2 benchmark table, and the per-page snippet execution verification summary.
4. **Do not merge into `main`.**

## Risks and operational constraints

- **Public PyPI lockfile:** Keep `uv.lock` on public PyPI URLs and pass `--frozen` to `uv` commands when operating behind a package mirror.
- **Private archive hygiene:** Keep all controlled `verification-evidence` material and credentials out of public commits, logs, caches, artifacts, and PR descriptions.
- **External live & build prerequisites:** Open-access live fetches for the 5 uncovered provider docs without exact matching archive recordings can hit transient service outages or aged-out rolling windows (e.g., `ba_fhmzbih`). Local `mkdocs build --strict` via [docs/hooks.py](../../docs/hooks.py) checks for generated `docs/assets/coverage-map.png` and `docs/assets/station-explorer/{index.html,catalogue.json}` (building the station explorer requires `VITE_CARTO_BASEMAP_API_KEY`; note explicitly if unavailable locally while still verifying `generate_station_catalogue.py`, `coverage_map.py`, link/anchor checks, and mkdocs build).
- **Implementation discretion:** Exact prose organization and examples for updated documentation pages (within [docs/AGENTS.md](../../docs/AGENTS.md)), whether to add permanent recorded doc test files for `br_ana` and `fr_hydroportail` alongside direct verification of the other 5 uncovered provider pages, and internal commit/PR sequencing on `feat/1134-columnar-catalogue` prior to opening the final PR into `main`.
