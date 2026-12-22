# Italy (Tuscany, SIR) Port — Step 6: Verification (`it_sir`)

- **Associated Effort issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1519 (Step 6 of Program https://github.com/RivRetrieve/RivRetrieve/issues/361)
- **Target branches:**
  - `RivRetrieve/RivRetrieve`: `port/it-sir` (never `main`)
  - `RivRetrieve/verification-evidence`: `main`
- **Completion authority:** Implementing and verifying this vision across `RivRetrieve/verification-evidence` (`main`) and `RivRetrieve/RivRetrieve` (`port/it-sir`) completes https://github.com/RivRetrieve/RivRetrieve/issues/1519. Leave https://github.com/RivRetrieve/RivRetrieve/issues/361 open and keep https://github.com/RivRetrieve/RivRetrieve/issues/870 at `- [ ] 🚧` until Step 8 merges to `main`.
- **Prior settled visions on `port/it-sir`:**
  - Step 1: `planning/visions/2026-12-21-it-sir-source-scope-and-access.md` (closed `#1514`)
  - Step 2: `planning/visions/2026-12-21-it-sir-station-catalogue-and-metadata.md` (closed `#1515`)
  - Step 3: `planning/visions/2026-12-22-it-sir-series-identity-and-physical-meaning.md` (closed `#1516`)
  - Step 4: `planning/visions/2026-12-22-it-sir-retrieval-behavior.md` (closed `#1517`)
  - Step 5: `planning/visions/2026-12-22-it-sir-provider-integration.md` (closed `#1518`)

---

## 1. Objective and Context

Steps 2–5 delivered the packaged Format v4 catalogue (`223` stations in `stations.parquet`, `218` selectable stations carrying `370` station-product pairs across `discharge_daily`, `stage_daily`, and `stage_daily_historical`), `it_sir.quality` annotations, whole-record CSV retrieval, and lazy `LiveStages` integration on `port/it-sir` (`fa57762f`), backed by five retained collections in `RivRetrieve/verification-evidence` (`main` `64500fd`).

Step 6 verifies that both the packaged catalogue/metadata and live public-API observation retrieval agree with genuine source records, installed-wheel packaging contracts, historical depth, and an external observational benchmark — and records the verification evidence, hydrograph figure, and findings in `RivRetrieve/verification-evidence`.

---

## 2. Settled Design Decisions

### 2.1 External Observational Benchmark (`EStreams` `IT_TOS`, Local Read-Only)
- **Benchmark source (NEVER download):** Use the maintainer's existing local copy of **EStreams** (do Nascimento et al., 2024, Zenodo `10.5281/zenodo.13154470`) read-only at execution time. **Do not** download EStreams (or any other large benchmark archive) from the internet, **do not** commit external EStreams CSVs into either repository, and **do not** record local workstation filesystem paths or usernames in any committed file.
- **No `CAMELS-IT`:** Confirmed no standalone `CAMELS-IT` dataset exists on Zenodo/ESSD; EStreams `IT_TOS` (`78` Tuscany SIR gauges, `ITTO*` basin IDs carrying exact `TOS*` `gauge_id` values, `1950-09-01` to `2022-12-31`, last access `16 Jun 2023`, with per-station daily `q_mean` in `time_series_csv/estreams_timeseries_ITTO*.csv`) is the primary benchmark.
- **Cohort reconciliation:** Reconcile all `78` `IT_TOS` gauges against `it_sir`'s `223`-station (`119` `discharge_daily`) catalogue, explicitly accounting for any station that is unmatched, partner-owned/excluded in Step 2, or stage-only.
- **Reproducible 10-gauge random comparison:**
  - Draw a reproducible random sample of **10 matched `IT_TOS` gauges** using a fixed seed (recorded in the report) without selecting for agreement.
  - Retrieve live daily discharge (`discharge_daily`) through RivRetrieve's public `rr.find` / `rr.fetch(..., cache="bypass")` API (respecting `it_sir.portal` pacing).
  - Verify the exact unit of EStreams `q_mean` (`m3/s` vs specific runoff `mm/d` with explicit `area_estreams` conversion) directly from EStreams' own metadata/values before computing comparison metrics.
  - Require `n > 0` overlapping non-null daily pairs for every gauge counted in the comparison; report any matched gauge that returns no observations or zero overlapping non-null pairs separately rather than counting it toward the compared sample.
  - Preserve gaps without filtering, shifting, or fitting values to force agreement.
  - Generate hydrograph comparison figure(s) (`research/assets/it-sir-estreams-comparison.png`) with explicit units and preserved gaps, and investigate any meaningful discrepancies (e.g., `P` pre-validated revisions since `16 Jun 2023`, `@` sentinel rows, or area/unit conventions).

### 2.2 Live Public-API Probes & Historical Reach
Execute bounded live probes through RivRetrieve's public `rr.find` / `rr.fetch(..., cache="bypass")` API (retrying once on any cold/transient error before concluding absence):
- **All three supported products:** Verify live retrieval across `discharge_daily` (`idro_p`), `stage_daily` (`idro_l`), and `stage_daily_historical` (`idro_h12`), covering both automatic (`REG-TOS`) and traditional (`SIM-PI`/legacy) stations across distinct Tuscan river basins.
- **Earliest historical reach:** Test genuine live retrieval near earliest published depth on long-running stations — at least one pre-1950 `discharge_daily` station (e.g., `TOS10004860` reaching `1940` or earlier Arno/Ombrone/Serchio gauges) and at least one 1950s `stage_daily_historical` station (e.g., `TOS02004011` reaching `1951`) — verifying non-empty measured rows, expected units, and `it_sir.quality` annotations.
- **Boundary & lag behavior:** Verify live handling of a `0`-row header-only station (`OutcomeStatus.UNRESOLVED` + `InventoryCompleteness.INCOMPLETE`), a discontinuous internal gap (`OutcomeStatus.EMPTY` + `InventoryCompleteness.COMPLETE`), and recent `P` pre-validated rows plus post-tail `UNRESOLVED`.

### 2.3 Private `RivRetrieve/verification-evidence` Deliverables (`main`)
- Add `research/it-sir-estreams-comparison.md` and `research/assets/it-sir-estreams-comparison.png` documenting EStreams citation/version, `78`-gauge cohort reconciliation, fixed random seed, sampled gauges, comparison window, unit verification, per-gauge overlap (`n`), error metrics (bias, MAE, RMSE, max `|dQ|`, Pearson `r`), discrepancy analysis, and limitations.
- Append **Section 10 (Step 6 verification)** to `research/it-sir-source-access.md` summarizing the EStreams comparison, live 3-product and earliest-historical-reach probe results, and boundary checks. (Because the `verification-evidence` PR merges to `main` first so `verify.py` can certify against the merged archive SHA, record the final post-merge `verify.py` certification summary on the public `RivRetrieve` PR and `#1519` completion comment.)
- **No redundant Step 6 release collection:** Do **not** publish a new Step 6 GitHub Release collection unless live probes uncover a genuinely new structural edge case not already represented in Steps 1–4 (`it_sir-access-2026-12-21-v1`, `it_sir-catalogue-2026-12-21-v1`, `it_sir-catalogue-native-2026-12-21-v2`, `it_sir-series-2026-12-22-v1`, `it_sir-retrieval-2026-12-22-v1`). If a genuinely new edge case appears, archive it cleanly in a bounded Step 6 collection and register its binding/tests.
- Verify `tests/source/test_station_metadata_sources.py` passes dynamically for `it_sir` against `declarations/it_sir/station_metadata.json`.

### 2.4 Public `RivRetrieve/RivRetrieve` Shared Verification Enrollments (`port/it-sir`)
Enroll `it_sir` in the 6 remaining shared packaging, catalogue, and metadata verification suites (matching peer Italian providers `it_arpae`, `it_bolzano`, and `it_piemonte`):
1. `tests/test_package.py`:
   - Add `"it_sir": (370, 0, 0)` to `expected_station_products`.
   - Add `"it_sir"` to `provider_ids`.
   - Add `expected_provider_terms["it_sir"]` matching `src/rivretrieve/_internal/providers/it_sir/catalogue/provider.json` verbatim (`license` and `citation`).
2. `tests/test_packaging_carries_catalogues.py`:
   - Add `"it_sir"` to `_PROVENANCE_PROVIDER_IDS`.
3. `tests/test_station_metadata_packaging.py`:
   - Add `"it_sir"` to the packaged-metadata provider list and add installed-wheel `rr.metadata(..., extra=True)` spot checks covering at least one automatic WFS+catchment gauge (with `drainage_area_km2` from `sup_kmq` and `zero_idrometrico` in `extra=True`) and one traditional station (confirming expected null/populated metadata fields).
4. `tests/test_station_metadata_areas.py`:
   - Add `"it_sir": ("station_id", {"sup_kmq": "km2"})` to `SOURCE_FIELDS`.
   - Wire `it_sir` to `maintenance/catalogue/it_sir/official/native.parquet` (already bound in `RivRetrieve/verification-evidence` `archive/test_bindings.py`) in **both** the `@pytest.mark.parametrize` `marks=pytest.mark.derived(...)` chain and the `native_path` conditional inside `test_projection_preserves_every_native_scalar`.
5. `tests/test_catalogue_evidence.py`:
   - Add `"it_sir"` to `test_selected_metadata_publication_has_declared_source_lineage` (using shared `build_station_metadata_v4`), deduplicating `support = tuple(dict.fromkeys((*field.source_facts, *field.support_facts)))` to match `publication.py` and `tests/_provenance.py` (since `it_sir`'s `quota` and `sup_kmq` repeat their single provenance fact in both tuples, without modifying `origins.py`, `declarations/it_sir/station_metadata.json`, or packaged `catalogue/` artifacts).
   - Add `"it_sir"` to the Format v4 modern-provider exclusion sets in `test_historical_projection_preserves_sources_and_validates_metadata` and `test_historical_projection_rejects_changed_current_producer`.
6. `tests/test_catalogue_source_series.py`:
   - Add `"it_sir"` to `test_catalogue_fact_identity_includes_exact_facts_and_evidence`.

---

## 3. Repository Facts & Constraints

- Already enrolled and passing on `port/it-sir` (`fa57762f`): `tests/test_catalogue_origin_certification.py`, `tests/test_catalogue_lazy_pushdown.py` (`42 passed`), `docs/scripts/metadata_fields.py --check`, and `scripts/generate_reference.py --check`.
- `tests/benchmarks/catalogue_discovery.py` is skipped because discovery/catalogue layout did not change in Steps 5–6.
- Do not modify packaged `catalogue/` artifacts or runtime provider behavior unless live verification exposes an actual defect (if a defect is found, fix it test-first and record it clearly).
- Keep all private originals/paths out of public issues and `RivRetrieve/RivRetrieve`; merge `RivRetrieve/verification-evidence` PR to `main` first so combined controlled `verify.py` certifies against the merged archive SHA.

---

## 4. Observable Evidence of Success

1. **Private `verification-evidence` PR** merged to `main` containing `research/it-sir-estreams-comparison.md`, `research/assets/it-sir-estreams-comparison.png`, and Section 10 of `research/it-sir-source-access.md` (with `archive validate`, `pytest`, `ruff`, and `Check Lockfile` green and independent review clear).
2. **Local validation on `RivRetrieve` candidate commit (and post-merge on `port/it-sir`):**
   - `pytest --logic-only` on `tests/test_package.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_station_metadata_packaging.py`, `tests/test_station_metadata_areas.py`, `tests/test_catalogue_evidence.py`, `tests/test_catalogue_source_series.py`, `tests/test_catalogue_lazy_pushdown.py`, `tests/test_it_sir_provider.py`, `tests/test_it_sir_retrieval.py`, `tests/test_it_sir_series.py`, and `tests/test_it_sir_catalogue.py`.
   - `python docs/scripts/metadata_fields.py --check`, `python scripts/generate_reference.py --check`, `ruff check`, `ruff format --check`, and `ty check src/rivretrieve/_internal/providers/it_sir/`.
3. **Combined controlled `verify.py` certification** passes (`status: "passed"`) against the merged `RivRetrieve/verification-evidence` `main` SHA using `--reviewed-code-sha <REVIEWED_CODE_SHA> --reviewed-archive-sha <MERGED_ARCHIVE_SHA> --catalogue-inputs --reviewed-declaration-sha <REVIEWED_CODE_SHA> --tests -- tests/test_catalogue_origin_certification.py tests/test_station_metadata_areas.py tests/test_it_sir_retrieval_recorded.py tests/test_public_representative_source_series.py -k it_sir` (rebuilding and certifying the packaged `it_sir` catalogue artifact, executing `it_sir` recorded/derived/governing tests, and running private cohorts `it_sir`, `it_sir_retrieval`, and `station_metadata` — noting `test_station_metadata_sources.py` runs across all 32 providers without `-k` filtering).
4. **Independent adversarial reviews** pass with zero unresolved blocking findings on both PRs; public PR merges to `port/it-sir` (never `main`) with passing CI and `closingIssuesReferences == []`; `#1519` is commented and explicitly closed (`COMPLETED`) only after post-merge verification on `port/it-sir`.

---

## 5. Explicit Exclusions (Deferred to Steps 7–8)

- **Step 7 (`#1520` — *User documentation*):** Expanding `docs/providers/it_sir.md` from its catalogue-only stub to full live user documentation, updating `docs/README.md` / `mkdocs.yml` navigation, harmonizing `README.md`'s `it_sir` agency display label if desired, and refreshing coverage-map PNG figures.
- **Step 8 (`#1521` — *Final review*):** Manual-review stop gate, merge of `port/it-sir` to `main`, and updating `#870`.
