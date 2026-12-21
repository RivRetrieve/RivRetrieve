# Spain MITECO & CEDEX (*Anuario de Aforos*, `es_cedex`) — Step 8: Final Review, Alignment, and Merge Handoff

- **Associated issue:** [RivRetrieve/RivRetrieve#1458](https://github.com/RivRetrieve/RivRetrieve/issues/1458) (*Spain (CEDEX) port: 8. Final review*) — neutral reference; implementing this vision **does not close `#1458` or Program `#341`**, nor does it merge `port/es-cedex` into `main` or check off `#870`. Final merge into `main` and closure are intentionally left to `@CooperBigFoot` because of ongoing station-metadata work on `main`.
- **Program & tracker:** [RivRetrieve/RivRetrieve#341](https://github.com/RivRetrieve/RivRetrieve/issues/341) (Steps 1–7 `#1451`–`#1457` closed and merged on `port/es-cedex`); tracker [RivRetrieve/RivRetrieve#870](https://github.com/RivRetrieve/RivRetrieve/issues/870).
- **Target branch:** `port/es-cedex` (never commit directly to `main`, and never merge `port/es-cedex` into `main`).

## Outcome and Purpose

Complete an adversarial automated final review of the full `es_cedex` provider port on `port/es-cedex`, support Thiago Nascimento's (`@thiagovmdon`) hands-on personal manual review via a strictly private notebook outside `RivRetrieve`, fix any defects surfaced by either review on `port/es-cedex`, and then align `port/es-cedex` and `RivRetrieve/verification-evidence` with `origin/main`'s station-metadata conventions so an unmerged, fully verified pull request (`port/es-cedex` → `main`) is ready for `@CooperBigFoot` to merge.

This matters because:

1. Steps 1–7 were implemented and reviewed incrementally across seven separate PRs; Step 8 is the whole-provider adversarial audit that checks end-to-end consistency across code, packaged Format v4 catalogue, bulk store compilation/retrieval, tests, documentation, coverage map, and verification evidence.
2. The maintainer's manual verification focuses on real hydrological inspection (station table, coordinates, hydrographs for discharge and stage, annotations, local `E-STREAMS` comparison, and direct manual checks against the CEDEX website for stage and post-`2019-09-30` rows that `E-STREAMS` does not cover), while automated verification remains the implementing agent's responsibility.
3. While `port/es-cedex` was being built, `origin/main` advanced with station-metadata cutover and audit commits (`#1467`, `#1472`, `#1474`, `#1493`, `#1527`) and a uniform per-provider `declarations/<provider>/station_metadata.json` convention in `RivRetrieve/verification-evidence`. Aligning `port/es-cedex` cleanly after manual approval ensures Cooper receives a conflict-free, v4-compliant PR rather than a stale port branch.

## Starting Repository Facts (Verified 2026-12-21)

- **`port/es-cedex` HEAD:** `7cac1c2fa6c5a5295fa1f28c3981a41e99296759` — Steps 1–7 (`#1451`–`#1457`) complete (`1,508` stations across 10 basins, 2 daily bulk products `caudal` discharge in `m3/s` and `altura` stage in `m` with unknown vertical datum, ETRS89 UTM30N → WGS84 coordinates, `es_cedex.series` annotations, `docs/providers/es_cedex.md`, regenerated `docs/assets/coverage-map.png`, and `tests/test_es_cedex_documentation.py`).
- **`origin/main` divergence:** `e9a53c58` is 14 commits ahead of `port/es-cedex`, all from Cooper's v4 station-metadata cutover and audits (`#1463`, `#1467`, `#1470`, `#1472`, `#1473`, `#1474`, `#1478`, `#1493`, `#1527`). A read-only `git merge-tree` check identified 6 conflicting files when merging `origin/main` into `port/es-cedex`:
  - `docs/station-metadata.md`
  - `tests/test_catalogue_descriptor.py`
  - `tests/test_catalogue_lazy_pushdown.py`
  - `tests/test_catalogue_origin_certification.py`
  - `tests/test_station_metadata.py`
  - `tests/test_station_metadata_areas.py`
  Re-fetch `origin/main` during Phase B in case additional commits land before alignment.
- **`RivRetrieve/verification-evidence` (`origin/main` @ `fca9f09`):** Contains `declarations/es_cedex/catalogue.json`, `verification/es_cedex/catalogue.py`, `tests/source/test_es_cedex_catalogue.py`, `tests/source/test_es_cedex_verification.py` (wired in `verify.py`), `research/es-cedex-source-access.md`, `research/es-cedex-estreams-comparison.md`, and 4 maintainer-approved hydrograph PNGs. Every built-in provider on `RivRetrieve` `main` (31 providers) plus already-aligned port providers (`de_niwis` in `#280`, `is_imo`, `se_smhi`, `uk_ea`) now has `declarations/<provider>/station_metadata.json` and a registration in `archive/test_bindings.py`; `es_cedex` (alongside unaligned port branches such as `de_bayern`, `de_rlp`, `ie_epa`, and `il_iwa`) does not yet have `declarations/es_cedex/station_metadata.json`.
- **Live CEDEX DNS condition:** `ceh.cedex.es` has an upstream DNSSEC signing issue causing DNSSEC-validating institutional resolvers to return `SERVFAIL` (while non-validating/public resolvers resolve `ceh.cedex.es` → `193.145.66.14`). Do not modify system DNS or `/etc/hosts`. Re-check live reachability during Step 8; if `SERVFAIL` still persists, keep the single deferred live `rr.download("es_cedex")` check transparently documented rather than blocking manual review or handoff.

## Two-Phase Execution Plan and Settled Decisions

*Process note on ordering:* `docs/maintenance/provider-ports.md` normally brings `port/<provider>` up to date with `main` before Step 8 manual review. Here, the maintainer explicitly chose to run Phase A (adversarial audit and personal manual check) **before** `origin/main` alignment and defer alignment to Phase B, because `main` is actively landing station-metadata audit waves and `@CooperBigFoot` owns the final merge into `main`. If Phase B's station-metadata alignment alters any user-visible `es_cedex` metadata columns (for example, withholding free-text fields under `#1474`), surface and confirm that change with `@thiagovmdon` before opening the handoff PR.

### Phase A — Adversarial Final Review and Private Manual Notebook (on `port/es-cedex` before `origin/main` alignment)

1. **Automated adversarial final audit (agent-owned):**
   - Run a fresh independent adversarial review across the entire `port/es-cedex` diff against its merge-base with `main`, covering:
     - `src/rivretrieve/_internal/providers/es_cedex/` (adapter, bulk store compilation/reading, TLS static-RSA adapter wiring, catalogue generator, parser edge cases, error/issue handling, annotations, provenance, request policy);
     - shared registry/catalogue/store/CLI/docs wiring across `src/rivretrieve/`;
     - packaged Format v4 catalogue files (`metadata_fields.json`, `station_metadata.parquet`, `stations.parquet`, `products.parquet`, `station_products.parquet`, `source_series.parquet`, `physical_facts.parquet`, `series_claims.parquet`, `provenance*.parquet`, `croissant.json`, `format.json`, `provider.json`, `provenance.json`);
     - all `es_cedex` and shared contract test suites plus `docs/providers/es_cedex.md`, `docs/README.md`, `docs/usage.md`, `docs/station-metadata.md`, `README.md`, `mkdocs.yml`, and `docs/scripts/coverage_map.py`;
     - `RivRetrieve/verification-evidence` records, declarations, and verifier tests for `es_cedex`.
   - Fix any confirmed defects on `port/es-cedex` using test-first increments, keeping automated validation (full `pytest`, `ruff check`, controlled `verify.py`) strictly on the agent rather than offloading automated checks to the maintainer's notebook.

2. **Pre-compiled local `es_cedex` `BulkStore` for the private manual notebook:**
   - Because `es_cedex` is a `BulkStore` provider (`rr.fetch` reads only from the local compiled store under `RIVRETRIEVE_CACHE_DIR`) and `ceh.cedex.es` currently returns `SERVFAIL` on DNSSEC-validating institutional resolvers, pre-compile a local `es_cedex` store from the verified retained 2026-12-20 10-basin CSVs in `RivRetrieve/verification-evidence` collections `es_cedex-catalogue-2026-12-20-v1` and `es_cedex-afliq-2026-12-20-v1` into a dedicated local review cache directory **outside `RivRetrieve` and `RivRetrieve/verification-evidence`**.
   - Point the private notebook's setup cell (`RIVRETRIEVE_CACHE_DIR`) at that pre-compiled store so every interactive `rr.fetch` cell runs immediately, and include a clearly commented `rr.download("es_cedex")` cell that the maintainer can uncomment once `ceh.cedex.es` DNSSEC recovers or on another network.

3. **Private manual review notebook (`es_cedex_review.ipynb`):**
   - At Phase A start, obtain the maintainer's local paths (local review-notebooks workspace, separate private review-notebooks git repository, exemplar notebooks such as `de_niwis_review.ipynb` and `pl_imgw_review.ipynb`, and local `E-STREAMS` directory) from the maintainer or local session context; never record those local paths or private repository URLs in any public file.
   - Follow the maintainer's existing private review-notebook conventions (specifically matching recent Step 8 notebooks such as `de_niwis_review.ipynb` and `pl_imgw_review.ipynb`) and place `es_cedex_review.ipynb` **strictly outside `RivRetrieve` and `RivRetrieve/verification-evidence`**:
     - write and execute it in the maintainer's local review notebooks workspace (alongside the other `*_review.ipynb` notebooks used in JupyterLab);
     - copy the executed notebook into the maintainer's separate private review-notebooks git repository (`notebooks/es_cedex_review.ipynb`), leaving it **uncommitted** there until after the maintainer finishes his own manual edits and syncs it himself.
   - Keep the notebook lean and focused on **hands-on manual inspection** (no redundant automated test-suite boilerplate):
     - **Setup cell:** load `port/es-cedex`'s `src` onto `sys.path`, set `RIVRETRIEVE_CACHE_DIR` to the pre-compiled local store, print a concise provider/catalogue/policy summary, and include the commented `rr.download("es_cedex")` cell.
     - **Interactive manual playground (exact maintainer workflow):**
       - `metadata_df = rr.metadata(rr.find(provider="es_cedex"), extra=True).to_pandas()` followed by `metadata_df` for full table inspection;
       - editable `STATION`, `START`, `END` variables (with helpful commented station IDs spanning diverse basins, long historical records back to 1912, post-2019 years, `observ1` rating-curve notes such as Ebro `9111`, and Galicia Costa);
       - exact manual retrieval and quick-plot sequence: `rr.find(...)` → `rr.pick(...)` → `rr.fetch(..., cache="bypass")` → `rows` and `issues` count → `result.data.head(10)` → `result_df = result.data.to_pandas()[["time", "value"]].set_index("time")` → `result_df.plot()`, provided for both **daily mean discharge (`caudal`)** and **daily mean stage (`altura`)**, plus an interactive `rr.series(..., annotations=True)` check.
     - **Direct official CEDEX website URLs for manual cross-checking:** print clickable links to the CEDEX *Anuario de Aforos* portal (`https://ceh.cedex.es/anuarioaforos/default.asp`), basin download index (`https://ceh.cedex.es/anuarioaforos/demarcaciones.asp`), and the per-station CEDEX web query URL extracted from the retained `es_cedex-access-2026-12-20-v1` receipts (`es-cedex-estaf-datos-1080` and `es-cedex-estaf-datos-dia-1080-2010`, noting clearly whether the page is a direct GET query or stateful ASP form) right next to the manual stage (`altura`) and post-`2019-09-30` cells, so the maintainer can verify values that `E-STREAMS` does not cover directly against the official website.
     - **Local `E-STREAMS` interactive comparison:** read-only overlay against the maintainer's pre-existing local `E-STREAMS` copy (supplied by the maintainer locally; **never** download `E-STREAMS`, and **never** record its local path inside `RivRetrieve` or `RivRetrieve/verification-evidence`).
     - **Visual sanity-check panel & personal sign-off notes:** 10-basin spatial map of Spain (`1,508` stations), multi-basin discharge/stage overview plots, and concise review notes summarizing any adversarial audit findings, resolved fixes, explicit caveats (`altura` unknown vertical datum, Ebro `9111` post-2015 rating-curve revision, `1912`–`2022-09-30` temporal span, and the live DNSSEC deferral if still active).

4. **Maintainer manual-review pause:**
   - Stop after delivering the adversarial review summary and executed private notebook, and wait for `@thiagovmdon` to complete his hands-on checks in `es_cedex_review.ipynb` and confirm readiness (or specify adjustments to fix on `port/es-cedex` first).

### Phase B — Post-Manual-Check Alignment and Handoff to `@CooperBigFoot` (after maintainer approval of Phase A)

1. **Align `port/es-cedex` with `origin/main` and `#1467` / `#1472` / `#1474` station-metadata contracts:**
   - Fetch the latest `origin/main` and merge it into `port/es-cedex`.
   - Resolve the station-metadata documentation and shared test conflicts (`docs/station-metadata.md`, `tests/test_catalogue_descriptor.py`, `tests/test_catalogue_lazy_pushdown.py`, `tests/test_catalogue_origin_certification.py`, `tests/test_station_metadata.py`, `tests/test_station_metadata_areas.py`, and any newer conflicts), and semantically verify clean-merging files touched on both branches (such as `README.md`, `docs/_generated/reference-tables.md`, `docs/reference.md`, `docs/usage.md`, `src/rivretrieve/_internal/catalogues/artifact.py`, and `tests/test_documentation.py`).
   - Audit `es_cedex/origins.py`'s `STATION_METADATA_FIELDS` against `origin/main`'s `#1474` policies:
     - **Curated-subset policy:** review whether free-text note columns (`comentario`, `observ1` — already exposed via `es_cedex.series` annotations) should be withheld from `station_metadata` and recorded with reasons in `declarations/es_cedex/station_metadata.json`; confirm any user-visible `station_metadata` column change with `@thiagovmdon` before opening the handoff PR.
     - **Column-documentation policy:** populate concise plain-English `description` and official `reference_url` on `StationMetadataField` entries documented by CEDEX (e.g., `Descripción_Tablas_Mto.pdf`), refresh `docs/station-metadata.md` and `docs/providers/es_cedex.md` metadata prose as needed, and verify `uv run python docs/scripts/metadata_fields.py --check` passes.
   - Wire `("maintenance/catalogue/es_cedex/station_metadata.json", None)` into `es_cedex/origins.py`'s `CATALOGUE_BUILD_DECLARATIONS` and `"maintenance/catalogue/es_cedex/station_metadata.json"` into `tests/test_catalogue_origin_certification.py`'s `@pytest.mark.governing(...)` mark so `verify.py` selects the `station_metadata` private cohort.
2. **Add `es_cedex` per-provider v4 station-metadata review declaration in `RivRetrieve/verification-evidence` and rebuild packaged catalogue:**
   - Author `declarations/es_cedex/station_metadata.json` and register `es_cedex` in `archive/test_bindings.py` in `RivRetrieve/verification-evidence` following `#1467` (modeled on `de_niwis` `#280`), mapping every `es_cedex` core and extra station metadata field and every withheld field with exact evidence support facts.
   - Verify in `RivRetrieve/verification-evidence` with `tests/test_station_metadata_schema.py`, `tests/test_station_metadata_review.py`, and `tests/source/test_station_metadata_sources.py` (run via controlled `verify.py --reviewed-code-checkout`, which enforces strict `es_cedex` parity between `declarations/es_cedex/station_metadata.json` and `es_cedex/origins.py` prior to `es_cedex` joining `main`'s `BUILTIN_PROVIDERS`), obtain independent review, and merge the `verification-evidence` PR to `verification-evidence` `main`.
   - Rebuild `es_cedex`'s packaged Format v4 catalogue on `port/es-cedex` pinned to the merged `RivRetrieve/verification-evidence` `main` SHA so `catalogue/provenance.json` and `catalogue/metadata_fields.json` carry the finalized `station_metadata.json` declaration and descriptions.
3. **Post-alignment verification and independent review:**
   - Run the full `RivRetrieve` test suite (`pytest`), `ruff check`, `uv run python docs/scripts/metadata_fields.py --check`, and controlled `verify.py` (`es_cedex` catalogue, verification, and station-metadata source parity checks) on the aligned `port/es-cedex` branch with zero unexpected skips or failures.
   - Run an independent review of the Phase B alignment merge and `station_metadata.json` declaration and fix any findings.
   - Re-check whether `ceh.cedex.es` resolves cleanly on the active resolver; if reachable, run and record a live `rr.download("es_cedex")` smoke check; if DNSSEC `SERVFAIL` persists, document it explicitly in the handoff notes.
4. **Open unmerged handoff PR for `@CooperBigFoot` and record Step 8 status on `#1458`:**
   - Push `port/es-cedex` to `origin`.
   - Open an **unmerged** pull request from `port/es-cedex` → `main` for `@CooperBigFoot`, summarizing the complete `es_cedex` port, Step 8 adversarial & manual review outcomes, `origin/main` alignment, `station_metadata.json` parity, and any remaining live-DNS note. Use **neutral** issue references only (`Refs #341`, `Refs #1458` — never `Closes`, `Fixes`, or `Resolves`).
   - Post a concise Step 8 audit and handoff summary comment on `#1458`.

## Explicit Scope Boundaries and Hard Constraints

- **Never commit or upload any review notebook** to `RivRetrieve/RivRetrieve` or `RivRetrieve/verification-evidence`.
- **Never download `E-STREAMS`**, and **never write local filesystem paths** (to `E-STREAMS`, local caches, or private review repositories) into `RivRetrieve/RivRetrieve`, `RivRetrieve/verification-evidence`, or public GitHub issues/PRs.
- **Never merge `port/es-cedex` into `main`.** Cooper (`@CooperBigFoot`) owns the final merge into `main`.
- **Never close `#1458` or `#341`, and never tick `#870` (`- [ ] 🚧`).** Keep all issue states untouched unless explicitly requested later.
- **Never touch canonical root checkouts** or pre-existing worktrees; place all new agent checkouts under `<repo>/.worktrees/`.
- **Never alter system DNS, `/etc/hosts`, or bypass network/sandbox controls.**

## Externally Observable Evidence of Success

- **Phase A complete:**
  - Independent adversarial audit report covering `src/`, catalogue, tests, docs, coverage map, and `verification-evidence`, with all confirmed defects fixed test-first on `port/es-cedex` and verified (`pytest`, `ruff`, controlled `verify.py`).
  - Pre-compiled local `es_cedex` `BulkStore` outside `RivRetrieve` and executed private `es_cedex_review.ipynb` placed in the maintainer's local review workspace and copied (uncommitted) to his private review-notebooks repo, with zero untracked notebook or cache files inside `RivRetrieve` or `RivRetrieve/verification-evidence`.
  - Maintainer (`@thiagovmdon`) confirms his manual checks are complete.
- **Phase B complete:**
  - `port/es-cedex` cleanly merged with `origin/main` (0 commits behind at handoff) and `declarations/es_cedex/station_metadata.json` + binding verified on `RivRetrieve/verification-evidence` `main`.
  - Full `RivRetrieve` `pytest`, `ruff check`, and controlled `verify.py` pass on aligned `port/es-cedex`, with independent review of the alignment changes passing cleanly.
  - Unmerged PR (`port/es-cedex` → `main`) opened for `@CooperBigFoot` with neutral issue references only, Step 8 summary posted on `#1458`, and `#1458`, `#341`, `#870` left open/unchecked.

## Material Risks and Remaining Uncertainty

- **Institutional DNSSEC `SERVFAIL` for `ceh.cedex.es`:** Until CEDEX fixes its DNSSEC chain (or the check runs from an unaffected resolver), live `rr.download("es_cedex")` and opening `ceh.cedex.es` in a browser on DNSSEC-validating institutional resolvers will fail. Pre-compiling from verified retained 2026-12-20 CSVs unblocks the manual notebook, while the deferred live download remains transparently flagged for Cooper / post-DNSSEC confirmation.
- **Additional `origin/main` metadata commits before Phase B:** Because Cooper is actively landing station-metadata audit waves on `main`, additional files beyond the 6 conflicts seen at `e9a53c58` may need reconciliation when Phase B merges `origin/main` into `port/es-cedex`.
