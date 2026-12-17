# `de_bayern` Step 8: Final Review Alignment, Helper Cleanup, Manual Verification Notebook, and Draft PR Handoff

## Context and Links

- **Associated Step 8 issue:** [RivRetrieve/RivRetrieve#1226](https://github.com/RivRetrieve/RivRetrieve/issues/1226) (*Germany (Bavaria) port: 8. Final review*). **This vision does NOT complete or close `#1226` or `#876`, does NOT merge `port/de-bayern` into `main`, and does NOT tick `[x]` on `#870`.** It delivers the aligned, cleaned-up, re-verified `port/de-bayern` branch, an executed manual verification notebook in Thiago's personal review-notebooks repository, and a **Draft PR (`port/de-bayern` -> `main`)** assigned to `thiagovmdon`. After Thiago completes his personal manual checks and review, he will assign a final maintainer reviewer before any merge into `main`.
- **Program issue:** [RivRetrieve/RivRetrieve#876](https://github.com/RivRetrieve/RivRetrieve/issues/876) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)). All seven prerequisite Efforts (`#1219` through `#1225`) are closed (`COMPLETED`) and merged onto `port/de-bayern`.
- **Target branch and merge policy:** All Step 8 preparation PRs (including this vision PR and the alignment/cleanup PR) target **`port/de-bayern` (never `main`)** and merge via **`--merge` (never `--squash`)** using neutral issue references (`Refs #1226`, `Refs #876`). The final handoff PR targets `main` as a **Draft PR** and is **never merged** by this workflow.
- **Personal review-notebooks repository:** [thiagovmdon/rivretrieve-review-notebooks](https://github.com/thiagovmdon/rivretrieve-review-notebooks) (local sibling checkout `rivretrieve-review-notebooks/`). **Never commit or push any notebook into `RivRetrieve/RivRetrieve`.**

## Desired Outcome

Bring `port/de-bayern` fully up to date with `origin/main` (which moved 43 commits ahead since `port/de-bayern` branched from `eadc3f3c`), adopt both the mandatory contract updates (`#1228`, `#1263`, `#1284`, `#1291`, `#1296`) and the full shared-helper cleanup (`#1263`, `#1265`, `#1267`), re-verify the complete provider end to end (including controlled `verify.py` public/doc + origin certification runs and a fresh executed manual review notebook), and deliver a clean **Draft PR (`port/de-bayern` -> `main`)** assigned to `thiagovmdon` for personal review before final maintainer assignment.

## Starting State and Key Repository Facts

- **`port/de-bayern` HEAD (`77a90fd1`, after Step 7 `#1295`):** Complete `de_bayern` `LiveStages` provider (`593` stations, `4,940` available series across `12` admitted products), full user guide (`docs/providers/de_bayern.md`), recorded public suite (`tests/test_de_bayern_recorded_public.py`), and executable documentation suite (`tests/test_de_bayern_documentation.py`).
- **`origin/main` HEAD (`3a8be0e9`, `v0.2.1` `#1297`; fetch fresh `origin/main` before starting):** `43` commits ahead of merge-base `eadc3f3c`. Read-only alignment audit confirmed:
  - **Only 1 textual merge conflict:** `tests/test_catalogue_lazy_pushdown.py` (`#1228` removed `za_dws` placeholder -> `30` built-in providers total, `list(BUILTIN_PROVIDER_IDS)`).
  - **`#1284` (`fd4291ab`):** Enforces `verify_provenance_statement_recordings(...)` in `test_catalogue_origin_certification.py` and in every provider's `generate_catalogue.py::read_catalogue_sources`. `de_bayern`'s `provider.json` and `provenance.json` already contain exact verbatim substrings of `/de/impressum`, so no terms/licence wording change is needed.
  - **`#1263` (`639e12c3`) & `#1265` (`e2330123`):** Consolidated offline catalogue publication, station metadata, origins, and provenance helpers (`catalogues/inputs.py`, `catalogues/publication.py`, `catalogues/verified_json.py`, `catalogues/station_metadata.py`, `catalogues/selected_provenance.py`). Introduces two silent post-merge semantic breakages if left unaddressed:
    1. `tests/test_catalogue_evidence.py:231` (`test_selected_metadata_publication_has_declared_source_lineage`) allowlists custom `station_metadata.py` executors only for `{"at_ehyd", "pe_senamhi"}` and needs `"de_bayern"` added (because `de_bayern/station_metadata.py::project_station_metadata` preserves `no_metadata` on the 25 water-temperature-only gauges).
    2. `tests/test_catalogue_origin_certification.py:164-175` dropped the explicit `station_metadata=sources.station_metadata` argument for `bg_nimh`/`cl_dga`, which would silently drop `station_metadata` for `de_bayern` unless `de_bayern/generate_catalogue.py::build_catalogue` defaults to `project_station_metadata(native_table, stations)` when `station_metadata is None` (matching `at_ehyd/generate_catalogue.py`).
  - **`#1267` (`7db38c88`):** Added `build_rows_frame` / `build_native_frame` in `src/rivretrieve/_internal/provider_series.py`. `de_bayern/parse.py` is already columnar Polars and can adopt `build_rows_frame` cleanly.
  - **`#1291` (`bffc931e`):** Centralised provider request-policy documentation into `docs/request-policies.md`, requires every provider page to carry a `| Request policy |` row directly after `| Credentials |` containing `` `rr.policy("de_bayern")` `` and `](../request-policies.md#policies-by-provider)` without repeating RivRetrieve operating-recommendation defaults (`1.0 s`, `max_in_flight=1`) in body prose, and hardcodes `35` service rows in `tests/test_documentation.py:198` and `tests/test_reference_contracts.py:238` (needs `35 -> 36`).
  - **`#1296` (`9037d786`):** Added `docs/scripts/metadata_fields.py --check`; `de_bayern`'s row in `docs/station-metadata.md` already matches verbatim.
  - **Zero-impact commits:** `#1275` (`_internal/driver`, unused by `de_bayern`), `#1285` (mlcroissant scan bounds), `#1288` (retention `requested_at`), `#1272`, `#1277`, `#1290`, `#1297`.
- **Evidence repo baseline (`RivRetrieve/verification-evidence` `main` at `4fe8579`):** Holds all 7 audited/bound `de_bayern` collections (`101 / 101` retrieval captures) and `acceptance/2026-12-16-de-bayern-verification/`.
- **Review notebooks workspace:** Sibling directories `RivRetrieve-review/` and `rivretrieve-review-notebooks/` exist alongside `RivRetrieve/`. All 29 other built-in providers have `<provider>_review.ipynb` in `rivretrieve-review-notebooks/notebooks/`; `de_bayern_review.ipynb` does not exist yet.

## Scope and Settled Decisions

### 1. Align `port/de-bayern` with Fresh `origin/main` and Complete Shared-Helper Cleanup

Deliver via a reviewed PR targeting **`port/de-bayern`** (merged via `--merge`):

- **Merge fresh `origin/main` into `port/de-bayern`** and resolve `tests/test_catalogue_lazy_pushdown.py` (`test_all_30_packaged_catalogues_v3_and_terms_parity`, `list(BUILTIN_PROVIDER_IDS)`, `30` providers, no `za_dws`).
- **Mandatory `#1284` verbatim source-statement check:** Call `verify_provenance_statement_recordings(provenance, evidence_root)` inside `de_bayern/generate_catalogue.py::read_catalogue_sources`.
- **Mandatory `#1263` semantic fixes:**
  - Add `"de_bayern"` to `{"at_ehyd", "de_bayern", "pe_senamhi"}` in `tests/test_catalogue_evidence.py`.
  - Default-compute `project_station_metadata(native_table, stations)` inside `de_bayern/generate_catalogue.py::build_catalogue` when `station_metadata is None`.
- **Mandatory `#1291` request-policy documentation alignment:**
  - Update `docs/providers/de_bayern.md`: add `| Request policy |` directly after `| Credentials |` with `` `rr.policy("de_bayern")` `` and `[Policies by provider](../request-policies.md#policies-by-provider)`, and remove repeated RivRetrieve operating-recommendation defaults (`1.0 s`, `max_in_flight=1`) from body prose while retaining the factual F5 BIG-IP WAF, chunking, and `cache="reuse"` notes.
  - Run `scripts/generate_reference.py --write` to refresh `docs/_generated/reference-tables.md` and `docs/request-policies.md`.
  - Update hardcoded service-row count `35 -> 36` in `tests/test_documentation.py` and `tests/test_reference_contracts.py`.
- **Full `#1263` / `#1265` / `#1267` shared-helper cleanup in `src/rivretrieve/_internal/providers/de_bayern/`:**
  - `generate_catalogue.py`: adopt `read_original_recording`, `read_selection_document`, `guard_catalogue_output_dir` (`catalogues/inputs.py`), and `publish_catalogue_dir(..., extra_files={"station_codes.json": ...})` (`catalogues/publication.py`).
  - `config.py`: adopt `load_verified_catalogue_json` (`catalogues/verified_json.py`) in `load_station_codes`.
  - `station_metadata.py`: adopt `merge_scoped_metadata` (`catalogues/station_metadata.py`) while preserving exact `no_metadata` behavior on the 25 water-temperature-only gauges.
  - `origins.py`: adopt `build_selected_acquisition_provenance` (`catalogues/selected_provenance.py`).
  - `parse.py`: adopt `build_rows_frame` (`provider_series.py`, `#1267`).
  - Confirm via `tests/test_catalogue_origin_certification.py -k de_bayern --catalogue-inputs` that the rebuilt catalogue matches the committed packaged catalogue cleanly (rebuild and re-certify only if a helper change genuinely updates a derived file, surfacing any diff plainly in the PR).

### 2. Re-Verify Complete Provider on Aligned `port/de-bayern`

- Run **both** controlled `verify.py` passes against clean committed checkouts (`RivRetrieve` aligned code SHA `C`, `RivRetrieve/verification-evidence` `main` SHA `A`):
  1. **Public/recorded/doc suite:** `tests/test_de_bayern_recorded_public.py tests/test_de_bayern_documentation.py tests/test_de_bayern_public.py tests/test_de_bayern_retrieval.py tests/test_de_bayern_catalogue.py tests/test_de_bayern_series.py` (unfiltered by `-k`, triggering private `tests/source/test_de_bayern_retrieval.py`).
  2. **Origin certification suite:** `tests/test_catalogue_origin_certification.py -k de_bayern --catalogue-inputs --reviewed-declaration-sha <C>` (including `#1284` verbatim source-statement verification + private `tests/source/test_de_bayern_catalogue.py`).
- Run wheel packaging (`tests/test_packaging_carries_catalogues.py`), lazy pushdown (`tests/test_catalogue_lazy_pushdown.py`), `tests/test_provider_service_policies.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_documentation.py`, `tests/test_supporting_documentation.py`, `tests/test_docs_workflow.py`, `docs/scripts/metadata_fields.py --check`, `scripts/generate_reference.py --check`, `ruff check src tests`, `ty check src`, and full `pytest --logic-only`.
- Record the aligned controlled `verify.py` summaries in `RivRetrieve/verification-evidence` under `acceptance/2026-12-17-de-bayern-alignment/` (via an independently reviewed PR to `verification-evidence` `main`, leaving prior acceptance records intact) and delete multi-GB temporary `verify.py` scratch directories after inspecting results.

### 3. Build, Execute, and Push Manual Verification Notebook (`de_bayern_review.ipynb`)

- **Hard isolation rule:** Keep notebooks strictly outside `RivRetrieve/RivRetrieve`. Never stage, commit, or push any `.ipynb` into `RivRetrieve`.
- Author and execute `de_bayern_review.ipynb` in the local `RivRetrieve-review/notebooks/` checkout against the **aligned `port/de-bayern` code** using strictly polite serial pacing (`>= 1.5 s`, `max_in_flight=1`, ~6 to 8 total live GETs; halt immediately with zero WAF bypass attempts if GKD Bayern returns `Request Rejected`):
  - Offline catalogue inspection (`stations`, `products`, `series`, `metadata`, `provenance`, `policy("de_bayern")`, lazy pushdown).
  - Live retrieval covering discharge (`11944004`), stage (`cm -> m`, `vertical_datum`, negative stage at `10039802`), water temperature (`10091008`), `de_bayern.series` (`is_virtual_gauge`, `operator`, including a `(virtuell)` gauge such as `16005703`), century-scale historical reach (`24022003` *Schweinfurt Neuer Hafen* `1900-1904`), `cache="reuse"`, bundle save/load round-trip, and hydrograph plots.
  - Live raw-HTML-table vs `rivretrieve` value-by-value spot-check on 2 to 3 stations, plus a concise summary referencing the Step 6 E-STREAMS (`DE_BY`) 10-gauge benchmark comparison.
- Sync the executed notebook into `rivretrieve-review-notebooks/notebooks/de_bayern_review.ipynb`, add its entry to `rivretrieve-review-notebooks/README.md`, verify `origin` points to `https://github.com/thiagovmdon/rivretrieve-review-notebooks.git` (asking Thiago if anything differs), and push to `thiagovmdon/rivretrieve-review-notebooks`.

### 4. Deliver Draft PR (`port/de-bayern` -> `main`) and Assign `#1226`

- Open a **Draft PR (`port/de-bayern` -> `main`)** in `RivRetrieve/RivRetrieve` assigned to `thiagovmdon`, using strictly neutral references (`Refs #1226`, `Refs #876`, zero auto-closing keywords).
- Include a concise handoff summary covering:
  - Which `origin/main` contracts and shared helpers were adopted (`#1228`, `#1263`, `#1265`, `#1267`, `#1284`, `#1291`, `#1296`).
  - Complete verification summary (aligned code/archive SHAs, controlled `verify.py` results, wheel/pushdown/doc/lint/typecheck/`--logic-only` results).
  - Link to `de_bayern_review.ipynb` in `thiagovmdon/rivretrieve-review-notebooks`.
  - Explicit stop-gate note: ready for Thiago's personal manual checks and review, after which Thiago will assign a final maintainer reviewer before any merge into `main`.
- Assign `#1226` to `thiagovmdon` and post a short neutral handoff comment linking the Draft PR and notebook (leaving `#1226` and `#876` `OPEN`), and update `#870`'s status note to reference the open Draft PR while keeping `- [ ] 🚧` unticked.

## Constraints and Explicit Exclusions

- **NEVER merge `port/de-bayern` into `main`** in this workflow.
- **NEVER close `#1226` or `#876`**, and **NEVER tick `- [x]` on `#870`**.
- **NEVER commit or push notebooks into `RivRetrieve/RivRetrieve`** (only to `thiagovmdon/rivretrieve-review-notebooks`).
- **NEVER bypass GKD Bayern's F5 BIG-IP WAF** or `robots.txt`; if WAF triggers during notebook execution, halt live cells immediately and report the block plainly.
- **Zero local user-home paths** in committed code, docs, acceptance records, GitHub PRs/issues, or pushed notebooks.

## Externally Observable Evidence of Success

1. Alignment and shared-helper cleanup PR merged onto `port/de-bayern` via `--merge` after independent code review (`APPROVE`), with `port/de-bayern` cleanly containing latest `origin/main`.
2. Both controlled `verify.py` passes (public/recorded/doc + origin certification with `#1284` verbatim checks), wheel packaging, lazy pushdown, `test_provider_service_policies.py`, `test_provider_architecture_contracts.py`, `test_documentation.py`, `test_supporting_documentation.py`, `metadata_fields.py --check`, `generate_reference.py --check`, `ruff`, `ty`, and full `pytest --logic-only` pass cleanly on aligned `port/de-bayern`, with acceptance summaries merged to `RivRetrieve/verification-evidence` `main`.
3. Executed `de_bayern_review.ipynb` pushed to `thiagovmdon/rivretrieve-review-notebooks` (and listed in its `README.md`) with zero notebooks committed to `RivRetrieve/RivRetrieve`.
4. **Draft PR (`port/de-bayern` -> `main`)** open and assigned to `thiagovmdon`, `#1226` assigned to `thiagovmdon` and linked, `#1226` and `#876` remain `OPEN`, `#870` keeps `- [ ] 🚧` noting the Draft PR, and all disposable worktrees/scratch dirs are cleaned up.

## Material Risks and Guardrails

- **Shared-helper refactor subtly altering catalogue bytes:** Because `#1263`/`#1265` refactor `generate_catalogue.py`, `station_metadata.py`, and `origins.py`, run `tests/test_catalogue_origin_certification.py -k de_bayern --catalogue-inputs` immediately after refactoring to prove zero unintended catalogue/provenance drift.
- **WAF recurrence during live notebook execution:** Keep live notebook requests minimal (~6 to 8 GETs) and strictly serial (`>= 1.5 s`, `max_in_flight=1`); stop immediately if `Request Rejected` appears.
- **Concurrent `main` movement:** Fetch fresh `origin/main` right before merging and confirm zero remaining conflicts or stale generated tables before opening the Draft PR.
