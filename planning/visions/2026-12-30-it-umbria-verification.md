# Italy (Umbria) Regione Umbria Servizio Idrografico (`it_umbria`) — Step 6: Verification

- **Program:** `RivRetrieve/RivRetrieve#1602` (tracked in `#870` as `- [ ] 🚧`)
- **Effort issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1673 (**Italy (Umbria) port: 6. Verification**)
- **Target branches:**
  - `RivRetrieve/RivRetrieve`: `port/it-umbria` (**never `main`**; zero shared-engine edits)
  - `RivRetrieve/verification-evidence`: `main`
- **Prior settled visions on `port/it-umbria`:**
  - Step 1 (`#1668`, closed): `planning/visions/2026-12-30-it-umbria-source-scope-and-access.md`
  - Step 2 (`#1669`, closed): `planning/visions/2026-12-30-it-umbria-station-catalogue-and-metadata.md`
  - Step 3 (`#1670`, closed): `planning/visions/2026-12-30-it-umbria-series-identity-and-physical-meaning.md`
  - Step 4 (`#1671`, closed): `planning/visions/2026-12-30-it-umbria-retrieval-behavior.md`
  - Step 5 (`#1672`, closed): `planning/visions/2026-12-30-it-umbria-provider-integration.md`
- **Completion designation:** Implementing and verifying this vision across `RivRetrieve/verification-evidence` (`main`) and `RivRetrieve/RivRetrieve` (`port/it-umbria`) completes https://github.com/RivRetrieve/RivRetrieve/issues/1673. Program `#1602` remains `OPEN` and tracker `#870` retains `- [ ] 🚧` until Step 8 final review and merge to `main`.

---

## 1. Objective and Why It Matters

Independently verify that the integrated Italy (Umbria) Regione Umbria *Servizio Idrografico* (`it_umbria`) `BulkStore` provider on `port/it-umbria` (`0457d154`) agrees with:
1. Genuine live downloads from `dati.regione.umbria.it` through the public `rr.download("it_umbria")` → `rr.audit_cache("it_umbria")` → `rr.find` → `rr.fetch` pipeline, including earliest historical depth (`1985` stage / `1990` discharge) and latest `2026` tail across all 6 daily products;
2. An independent external observational benchmark (**EStreams** v1.0 `IT_UMB`, covering all `12 / 12` Umbria gauges sourced from Regione Umbria's *Annali Idrologici*); and
3. All remaining shared bulk-store, plugin-contract, and installed-wheel station-metadata packaging verification suites — with **zero shared-engine edits**.

Steps 1–5 already delivered and certified the packaged Format v4 catalogue (`52` kept river stations, `5` excluded non-river stations `EXCLUDED_NON_RIVER_IDS`, `285` station-product pairs across 6 daily products `discharge_daily_{avgday,min,max}` and `stage_daily_{avgday,min,max}`, `EPSG:4326`, curated `COMUNE`/`PROVINCIA`/`LOCALITA` metadata), `AVGDAY` midrange handling (`statistic=NOT_ESTABLISHED` → `"unknown"`), `SOURCE_SILENT` temporal and stage vertical facts, `BulkStore` compilation (`3,157,362` certified rows on retained Step 1 ZIPs), lazy `plugin.py` wiring, and `RivRetrieve/verification-evidence` certification (`main` `881a713`).

---

## 2. Settled Design Decisions

### 2.1 External Observational Benchmark (`EStreams` v1.0 `IT_UMB`, Local Read-Only)

- **Benchmark source (NEVER download):** Read the maintainer's existing local read-only copy of **EStreams** v1.0 (do Nascimento et al., 2024, *Scientific Data* 11:879, Zenodo DOI `10.5281/zenodo.13154470`) at execution time. **Do not** download EStreams (or any other large benchmark archive) from the internet, **do not** commit external EStreams CSVs into either repository, and **do not** record local workstation filesystem paths or usernames in any committed file.
- **No `CAMELS-IT`:** Confirmed no standalone `CAMELS-IT` dataset exists on Zenodo/ESSD; EStreams `IT_UMB` is the primary regional benchmark covering Umbria.
- **Full `12 / 12` cohort reconciliation and comparison (zero subsampling):**
  - EStreams `IT_UMB` (`ITUM0274`–`ITUM0285`, sourced from `https://annali.regione.umbria.it`, last access `22 May 2023`, daily `q_mean` in `m3/s` in `time_series_csv/estreams_timeseries_ITUM*.csv`) contains exactly `12` gauges.
  - All `12 / 12` `IT_UMB` gauges already reconcile 1-to-1 with `it_umbria`'s packaged catalogue at `0.0 m` coordinate distance, exact `station_name` parity, and `has_Q = True`:
    - `ITUM0274` (`512887`) → `45300` *Ponte Nuovo di Torgiano* (`1925–2022`)
    - `ITUM0275` (`512889`) → `77000` *Ponte Bettona* (`1994–2022`)
    - `ITUM0276` (`512885`) → `77200` *S.Lucia* (`1929–2022`)
    - `ITUM0277` (`512849`) → `77300` *Petrignano* (`1994–2022`)
    - `ITUM0278` (`513035`) → `151700` *Torreorsina* (`1996–2022`)
    - `ITUM0279` (`513000`) → `152100` *Ponte Rosciano* (`1996–2022`)
    - `ITUM0280` (`513031`) → `168000` *Pierantonio* (`1996–2022`)
    - `ITUM0281` (`513039`) → `168200` *Vallo di Nera* (`1996–2022`)
    - `ITUM0282` (`513002`) → `168400` *Nocera Scalo* (`2006–2021`)
    - `ITUM0283` (`515864`) → `354100` *Monte Molino* (`1996–2022`)
    - `ITUM0284` (`512846`) → `354200` *Ponte Felcino* (`1927–2022`)
    - `ITUM0285` (`512868`) → `354500` *Cannara* (`1994–2022`)
  - Because `IT_UMB` has only `12` gauges total, compare **all `12 / 12` gauges** against the live-downloaded `it_umbria` store (no random subsampling needed; zero selection for agreement).
- **Direct comparison and `[min, max]` midrange diagnostic:**
  - Verify EStreams `q_mean` units (`m3/s`) directly against `it_umbria`'s `m3/s` discharge output without shifting, filtering, or fitting values to force agreement.
  - Require `n > 0` overlapping non-null daily pairs on aligned calendar dates for every gauge counted in the comparison; report any gauge with zero overlapping non-null pairs separately rather than counting it toward the compared sample.
  - Because `dati.regione.umbria.it`'s `AVGDAY` equals `(MINDAY + MAXDAY) / 2` on `99.93%` of non-flat discharge days while EStreams `IT_UMB` was compiled from `annali.regione.umbria.it`, compute and report **both**:
    1. Direct error metrics comparing `discharge_daily_avgday` against EStreams `q_mean` (overlap `n`, exact `< 1e-4`, bias, MAE, RMSE, max `|dQ|`, Pearson `r`); and
    2. `[discharge_daily_min, discharge_daily_max]` enclosure rate (fraction of overlapping days where `MINDAY <= q_mean <= MAXDAY`), investigating whether EStreams `q_mean` reflects true daily arithmetic mean from *Annali Idrologici* vs. `AVGDAY` midrange, plus any rating-curve revisions, post-May-2023 updates, or gap differences.
  - **Contract boundary:** Regardless of how closely `discharge_daily_avgday` tracks EStreams `q_mean`, do **not** promote `discharge_daily_avgday` to `statistic="mean"` or promote any `SOURCE_SILENT` / `unknown` physical fact on the basis of benchmark agreement.
- **Hydrograph figure and historical-scope note:**
  - Save paired hydrograph comparison figure(s) (`research/assets/it-umbria-estreams-comparison.png`) in `RivRetrieve/verification-evidence` with explicit units (`m3/s`) and preserved gaps.
  - Explicitly note as an open historical-scope observation (per `docs/maintenance/provider-ports.md#6-verification`) that Regione Umbria's *Annali Idrologici* (`annali.regione.umbria.it`) extend back to `1925–1929` on three gauges (`45300` `1925`, `354200` `1927`, `77200` `1929`), whereas the open-data `dati.regione.umbria.it` `storico` ZIPs begin in `1990` (discharge) and `1985` (stage).

### 2.2 Live Public-API & Historical-Reach Verification

Execute a bounded live verification against `dati.regione.umbria.it` through RivRetrieve's public API using an isolated temporary `RIVRETRIEVE_CACHE_DIR`:
1. Run live `rr.download("it_umbria")` → `rr.cache_status("it_umbria")` → `rr.audit_cache("it_umbria")`, confirming live CKAN `package_show` discovery, streaming download, and revision-12 store compilation succeed cleanly without errors (retrying once on any transient/cold HTTP error before concluding failure).
2. Query all 6 daily products (`discharge_daily_{avgday,min,max}`, `stage_daily_{avgday,min,max}`) offline from the live-compiled store via `rr.find` / `rr.fetch(..., on_issue="raise")` across:
   - **Earliest historical reach:** longest-running `portata_storico` station(s) starting in `1990` and longest-running `livello_storico` station(s) starting in `1985`, verifying non-empty measured rows, expected units (`m3/s`, `m`), `time_zone="unknown"`, and CC-BY 4.0 provenance.
   - **Latest tail (`2026`):** recent `2026` dates across discharge and stage stations, noting any updates or row-count delta since the `2026-12-30` Step 1 capture.
   - **Missing-value and boundary fidelity:** preserved `"NA"` `PUBLISHED_NULL` rows (`value=None`), `rr.find(provider="it_umbria", statistic="mean")` empty, and excluded non-river station rejection (`UnknownStationError`).
3. **No redundant private archive release:** Reuse existing retained collections `it_umbria-access-2026-12-30-v1` (release `503997796`), `it_umbria-catalogue-2026-12-30-v1` (release `504058819`), and `it_umbria-native-2026-12-30-v1` (release `504081077`). Do **not** publish a new private GitHub Release collection in `RivRetrieve/verification-evidence` unless live probing uncovers a genuinely new structural edge case not already represented in Steps 1–4.

### 2.3 Private `RivRetrieve/verification-evidence` Deliverables (`main`, merged first)

- Add `research/it-umbria-estreams-comparison.md` and `research/assets/it-umbria-estreams-comparison.png` documenting EStreams v1.0 citation/provenance, `12 / 12` cohort reconciliation, full `12`-gauge metrics (direct `AVGDAY` comparison + `[MINDAY, MAXDAY]` bracket rate), discrepancy analysis, historical-scope note (`1925–1929` *Annali* vs. `1985`/`1990` open-data ZIPs), and limitations.
- Append **Section 11 (Step 6 verification)** to `research/it-umbria-source-access.md` summarizing the live `rr.download("it_umbria")` / `audit_cache` check, earliest historical reach (`1985` stage / `1990` discharge) and `2026` tail checks, and the `12 / 12` EStreams `IT_UMB` benchmark findings.
- Update `tests/test_it_umbria_catalogue_evidence.py` with Step 6 record assertions.
- Verify `tests/source/test_station_metadata_sources.py` passes dynamically for `it_umbria` against `declarations/it_umbria/station_metadata.json`.

### 2.4 Public `RivRetrieve/RivRetrieve` Shared Verification Enrollments (`port/it-umbria`, NEVER `main`)

Enroll `it_umbria` in the **5 remaining shared test suites** (zero shared-engine edits):
1. `tests/test_bulk_catalogue_unknown_anchors.py`: add `"it_umbria"` to the parametrized provider list verifying that `timestamp_anchor.value is None` (`SOURCE_SILENT`) maps to `period_anchor == "unknown"` across both generator and packaged products. Because `test_bulk_catalogue_unknown_anchors.py` invokes `generate_catalogue.build_products()` (or `_build_products()`) for `representation="generator"`, extract a pure `build_products()` helper from `build_catalogue()` in maintainer module `src/rivretrieve/_internal/providers/it_umbria/generate_catalogue.py` (zero changes to runtime provider code, shared-engine code, or packaged `catalogue/` artifacts).
2. `tests/test_missing_bulk_outcomes.py`: cover `it_umbria` in the shared missing-store outcome contract (verifying `bulk.store_missing`, `OutcomeStatus.UNRESOLVED`, zero network requests, and zero implicit cache creation across `on_issue` policies `"raise"`, `"warn"`, `"ignore"`, handling `it_umbria`'s 3 daily discharge products cleanly).
3. `tests/store/test_shared_publication.py`: add `"it_umbria"` to `test_public_download_owns_transfer_compile_and_workspace`, verifying transactional workspace ownership, `ACTIVE` lock refusal of `clear_store`, and compile-failure rollback in the shared bulk publication contract.
4. `tests/test_provider_plugin_contract.py`: add `"it_umbria"` to `expected_migrated` alongside peer providers (`es_cedex`, `it_sir`, etc.).
5. `tests/test_station_metadata_packaging.py`: add installed-wheel offline `rr.metadata(..., extra=True)` spot checks for `it_umbria` covering `25300` (*Ponticelli*: clean `COMUNE == "CITTA' DELLA PIEVE"`, `PROVINCIA == "PG"`, `LOCALITA == "PONTICELLI"`, null core `water_body_name`/`elevation_m`/`drainage_area_km2`) and `913200` (*Terria di Contra*, absent from `Elenco Stazioni`: `COMUNE == "FERENTILLO"`, `PROVINCIA is None`, `LOCALITA is None`).

---

## 3. Repository Facts & Constraints

- **Already enrolled and passing on `port/it-umbria` (`0457d154`):** `tests/test_package.py` (`"it_umbria": (285, 0, 0)` + verbatim `expected_provider_terms`), `tests/test_packaging_carries_catalogues.py` (dynamic over `BUILTIN_PROVIDER_IDS`), `tests/test_station_metadata_areas.py` (`"it_umbria": ("station_id", {})` + dynamic `BUILTIN_PROVIDER_IDS`), `tests/test_catalogue_evidence.py`, `tests/test_catalogue_source_series.py` (dynamic over `BUILTIN_PROVIDER_IDS`), `tests/test_catalogue_origin_certification.py`, `tests/test_catalogue_lazy_pushdown.py`, `docs/scripts/metadata_fields.py --check`, and `scripts/generate_reference.py --check`.
- **Zero shared-engine edits:** Do not modify shared-engine files or `scripts/`, and do not modify packaged `catalogue/` artifacts or runtime provider code (beyond extracting the pure `build_products()` helper in maintainer module `generate_catalogue.py` for `test_bulk_catalogue_unknown_anchors.py`) unless live verification uncovers an actual defect (if found, fix test-first and record clearly).
- **No cold-process discovery benchmark:** `tests/benchmarks/catalogue_discovery.py` is skipped because discovery and catalogue layout did not change in Steps 5–6.
- **Privacy and disk hygiene:** Keep private originals, local paths (including the local EStreams path), usernames, receipts, and logs out of public issues and both repositories; purge heavy ephemeral `verify.py` subdirectories immediately after inspecting summaries/logs.

---

## 4. Two-Phase Delivery and Observable Evidence of Success

### Phase A — `RivRetrieve/verification-evidence` (`main` PR, independently reviewed & merged first)
1. Execute the live `rr.download("it_umbria")` / historical-reach probe and the `12 / 12` EStreams `IT_UMB` comparison script in scratch.
2. Commit `research/it-umbria-estreams-comparison.md`, `research/assets/it-umbria-estreams-comparison.png`, Section 11 of `research/it-umbria-source-access.md`, and updated `tests/test_it_umbria_catalogue_evidence.py`.
3. Validate with `ruff format --check`, `ruff check`, `ty check archive tests/test_it_umbria_catalogue_evidence.py`, `python -B -m archive validate --catalogue inventory/collections.json`, `pytest -q tests/test_it_umbria_catalogue_evidence.py`, independent review (`APPROVE`), and squash-merge into `main`.

### Phase B — `RivRetrieve/RivRetrieve` (`port/it-umbria` PR, independently reviewed & merged after Phase A)
1. Extract the pure `build_products()` helper in `src/rivretrieve/_internal/providers/it_umbria/generate_catalogue.py` and add the 5 shared test enrollments (`test_bulk_catalogue_unknown_anchors.py`, `test_missing_bulk_outcomes.py`, `tests/store/test_shared_publication.py`, `test_provider_plugin_contract.py`, `test_station_metadata_packaging.py`).
2. Validate locally (and post-merge on `port/it-umbria`):
   - `ruff format --check`, `ruff check`, `ty check src/rivretrieve/_internal/providers/it_umbria`, `docs/scripts/metadata_fields.py --check`.
   - Offline tests: `tests/test_bulk_catalogue_unknown_anchors.py`, `tests/test_missing_bulk_outcomes.py`, `tests/store/test_shared_publication.py`, `tests/test_provider_plugin_contract.py`, `tests/test_station_metadata_packaging.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_package.py -k "not evidence"`, `tests/test_catalogue_evidence.py`, `tests/test_catalogue_source_series.py`, `tests/test_catalogue_lazy_pushdown.py`, `tests/test_it_umbria_*.py`, `tests/test_documentation.py`, and `tests/test_reference_contracts.py`.
3. Run combined controlled `verify.py --catalogue-inputs` against merged Phase A `verification-evidence` `main` SHA covering `tests/test_catalogue_origin_certification.py tests/test_station_metadata_areas.py -k it_umbria` (and dynamically triggering `tests/source/test_it_umbria_catalogue.py` + `tests/source/test_station_metadata_sources.py`), confirming `status: "passed"` both on the PR branch and post-merge on `port/it-umbria`.
4. Pass independent review (`APPROVE`), merge into **`port/it-umbria`** (never `main`), verify on merged `port/it-umbria`, clean up disposable Step 6 checkouts/branches, post a safe public handoff on `#1673`, and close `#1673` (`COMPLETED`).

---

## 5. Explicit Exclusions (Deferred to Steps 7–8)

- **Step 7 (`#1674` — *User documentation*):** Full user-facing polish in `docs/providers/it_umbria.md` (including live-verified worked examples and the early-January rollover lag caveat), `README.md`, `docs/README.md`, `docs/scripts/coverage_map.py`, and `tests/test_coverage_map.py::test_catalogue_counts_match_readme_and_observation_capabilities`.
- **Step 8 (`#1675` — *Final review*):** Manual-review stop gate, alignment with `main`, merge of `port/it-umbria` to `main`, and updating `#870`.

---

## 6. Open to Implementation

- Exact multi-panel figure layout and zoom window(s) in `research/assets/it-umbria-estreams-comparison.png`, provided all reported tabular metrics cover full overlapping spans and hydrographs display explicit units (`m3/s`) with preserved gaps.
- Exact parameterization structure in `tests/test_missing_bulk_outcomes.py` so `it_umbria`'s 3 daily discharge products are tested cleanly alongside existing single-product bulk entries.
