# Italy (Lombardy) `it_lombardia` — Step 6: Verification

- **Program:** [RivRetrieve/RivRetrieve#1305](https://github.com/RivRetrieve/RivRetrieve/issues/1305) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Effort issue:** [RivRetrieve/RivRetrieve#1698](https://github.com/RivRetrieve/RivRetrieve/issues/1698) (*Italy (Lombardy) port: 6. Verification*)
- **Completion scope:** Verified completion of the Step 6 deliverables across `RivRetrieve/verification-evidence` (`main`) and `RivRetrieve/RivRetrieve` (`port/it-lombardia`) below completes Effort `#1698` (marking `#1698` closed only); publishing this vision alone does not. Program `#1305` remains open and `#870` remains `- [ ] 🚧` until Step 8 (`#1700`) final review and merge to `main`.
- **Target branches:**
  - `RivRetrieve/RivRetrieve`: **`port/it-lombardia`** (never `main`; zero shared-engine edits). `port/it-lombardia` currently stands at `72ed0d86` (Step 5 PR `#1787`).
  - `RivRetrieve/verification-evidence`: **`main`** (currently `f1f40240`).
- **Prior completed Efforts:**
  - Step 1 (`#1693`, closed): [planning/visions/2026-12-30-it-lombardia-source-scope-and-access.md](2026-12-30-it-lombardia-source-scope-and-access.md) (PR `#1703`), `RivRetrieve/verification-evidence#320`.
  - Step 3 (`#1695`, closed): [planning/visions/2026-12-30-it-lombardia-series-identity-and-physical-meaning.md](2026-12-30-it-lombardia-series-identity-and-physical-meaning.md) (PR `#1739`), `RivRetrieve/verification-evidence#328`, `RivRetrieve/RivRetrieve#1749`.
  - Step 2 (`#1694`, closed): [planning/visions/2026-12-30-it-lombardia-station-catalogue-and-metadata.md](2026-12-30-it-lombardia-station-catalogue-and-metadata.md) (PR `#1756`), `RivRetrieve/verification-evidence#335`, `RivRetrieve/RivRetrieve#1762`.
  - Step 4 (`#1696`, closed): [planning/visions/2026-12-31-it-lombardia-retrieval-behavior.md](2026-12-31-it-lombardia-retrieval-behavior.md) (PR `#1766`), `RivRetrieve/verification-evidence#338`, `RivRetrieve/RivRetrieve#1768`.
  - Step 5 (`#1697`, closed): [planning/visions/2026-12-31-it-lombardia-provider-integration.md](2026-12-31-it-lombardia-provider-integration.md) (PR `#1785`), `RivRetrieve/RivRetrieve#1787`.
- **Reference guides:** Follow [Step 6 of the provider-port guide](../../docs/maintenance/provider-ports.md#6-verification), [Use a dedicated port branch](../../docs/maintenance/provider-ports.md#use-a-dedicated-port-branch), and [Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine).

---

## 1. Objective and Why It Matters

Establish end-to-end verification evidence that `it_lombardia` on `port/it-lombardia` faithfully retrieves, parses, converts, annotates, caches, and packages ARPA Lombardia hydrometric observations across all four admitted products and all seven Socrata SODA 2.1 tables (`1998–present`), backed by:

1. a compact retained genuine replay witness collection (`it_lombardia-verification-2026-12-31-v1`) covering every distinct route, earliest historical reach (`1998`), both decade handover seams, rolling live data, and empty settlement;
2. an independent observational benchmark comparison against the Lombardy subset of the `E-STREAMS` daily discharge dataset through RivRetrieve's public API;
3. public recorded replay tests (`tests/test_it_lombardia_recorded_public.py`) and private source-certification suites wired into `verify.py`, executed end to end against `port/it-lombardia`;
4. `docs/station-metadata.md` synchronization (`docs/scripts/metadata_fields.py --check`), cold-process discovery latency/memory benchmarking, and packaging/distribution checks.

---

## 2. Inherited Facts on `port/it-lombardia` (`72ed0d86`) & `RivRetrieve/verification-evidence` (`f1f40240`)

- **Runtime registration & scope:** `src/rivretrieve/_internal/providers/it_lombardia/plugin.py` registers lazy `LiveStages(stages_loader=_load_stages)` with `80` packaged stations and `230` station-product pairs (`80` `stage_validated`, `35` `discharge_validated`, `80` `stage_live`, `35` `discharge_live`).
- **Seven admitted Socrata SODA 2.1 views** (`https://www.dati.lombardia.it/resource/<view>.json`, defined in `src/rivretrieve/_internal/providers/it_lombardia/config.py`):
  - `stage_validated` (source `cm` → canonical `m`, fixed CET `+01:00`, `180`-day `capped-span`):
    - `1998-01-01..2010-12-31`: `xubc-puka`
    - `2011-01-01..2020-12-31`: `gsyu-uxt3`
    - `2021-01-01..present`: `3e8b-w7ay`
  - `discharge_validated` (source `m3/s`, fixed CET `+01:00`, `180`-day `capped-span`):
    - `1998-01-01..2010-12-31`: `3iu8-z7xf`
    - `2011-01-01..2020-12-31`: `rdbp-83r6`
    - `2021-01-01..present`: `ujnt-2rtf`
  - `stage_live` & `discharge_live` (rolling live table, `idoperatore='1'`, `statistic="mean"`, fixed CET `+01:00`):
    - `647i-nhxk`
- **Service policy (`it_lombardia.socrata`):** Hard publisher `Crawl-delay: 1` floor (`1.0 s`); anonymous tier `1.15 s` / `max_in_flight=1`; keyed tier (`IT_LOMBARDIA_APP_TOKEN` → `X-App-Token`) `1.0 s` / `max_in_flight=2`.
- **Settlement & sentinel semantics (`parse.py`, `series.py`):** Deterministic 1:1 `SourceSeries` per `(station, product)`. Empty windows settle cleanly as `OutcomeStatus.EMPTY` with `InventoryCompleteness.COMPLETE` and zero issues. On validated products, `stato="7"` (dry bed) is retained verbatim as measured while unmeasured quality codes (`160`, `201`, etc.) are preserved as `measured=False` slots in `it_lombardia.validated_observation` annotations. On live `647i-nhxk`, `-999 cm` (`-9.99 m`) is preserved on `stage_live` for measured status codes (`VA`, `VV`, `NI`), `-999` is masked as unmeasured on `discharge_live`, and `-9999` and unmeasured status codes (`NA`, `NV`, `NC`, `ND`) are masked on both.
- **Existing private evidence state:** `declarations/it_lombardia/catalogue.json` (`native_revision` `15f2e89ad6e18125cc430a225d5294f7e81e59d9`, reachable on `port/it-lombardia`), `declarations/it_lombardia/station_metadata.json`, and Step 1–4 collections (`access`, `series`, `catalogue`, `native`, `retrieval`) are already published and registered. `it_lombardia` does not yet have `tests/source/test_it_lombardia_catalogue.py`, `tests/source/test_it_lombardia_retrieval.py`, `maintenance/observations/it_lombardia/retrieval` bindings in `archive/test_bindings.py`, or `PRIVATE_TESTS` / `execute()` wiring in `verify.py`.
- **Station metadata docs check:** `docs/scripts/metadata_fields.py --check` currently fails on `port/it-lombardia` solely because `docs/station-metadata.md` has not yet been regenerated with `it_lombardia`'s `metadata_fields.json`.
- **Verified `E-STREAMS` Lombardy overlap:** Inspection of the local `E-STREAMS` dataset (`streamflow_gauges/estreams_gauging_stations.csv` and `streamflow/estreams_timeseries_streamflow_v02.csv`) confirmed **`20 / 35` active `it_lombardia` `discharge_validated` stations match 1:1** (`2` `IT_LOM` and `18` `IT_LOM_CONTACTFORM`; `18` within `<= 1.0 m`, plus `Cene Ponte` at `46 m` and `Vigevano SS494` at `141 m`, all with matching station names). All `20 / 20` have non-null daily `q_mean` (`m3/s`) records overlapping `1998–2022` (`3,001` to `8,821` daily values each, spanning `~0.07` to `~229 m3/s`).

---

## 3. Settled Step 6 Deliverables & Design Decisions

### 3.1 Compact Genuine Verification Collection (`RivRetrieve/verification-evidence` on `main`)

Capture politely (`User-Agent: RivRetrieve`, honoring `it_lombardia.socrata` pacing and `Crawl-delay: 1`) a compact set of exact runtime `ItLombardiaRequestPlanner` Socrata responses, package them into **`it_lombardia-verification-2026-12-31-v1`** under a `web/` subdirectory (paired raw `.body` + sanitized `.receipt.json` omitting `Set-Cookie` and any `X-App-Token`), publish to private GitHub Releases, verify SHA-256 byte parity via independent `archive fetch`, and immediately remove temporary local staging directories (`capture`, `prepared`, `fetched`, `published`).

The compact witness set must cover every distinct route and boundary:
1. **Earliest historical reach (`1998`):** genuine `stage_validated` (`xubc-puka`) and `discharge_validated` (`3iu8-z7xf`) captures reaching back to `1998` on a long-running station (e.g. `826` *Gavardo SP 116* or `871` *Olginate S.Maria Lavello*).
2. **`2010/2011` decade handover seam (`2010-12-31..2011-01-02`):** genuine paired captures across `xubc-puka` → `gsyu-uxt3` (`stage_validated`) and `3iu8-z7xf` → `rdbp-83r6` (`discharge_validated`), proving continuous `series_id` across Socrata decade views.
3. **`2020/2021` decade handover seam (`2020-12-31..2021-01-02`):** genuine paired captures across `gsyu-uxt3` → `3e8b-w7ay` (`stage_validated`) and `rdbp-83r6` → `ujnt-2rtf` (`discharge_validated`), completing coverage of all 6 validated archive views and proving continuous `series_id`.
4. **Rolling live `647i-nhxk` witness (`stage_live` + `discharge_live`):** genuine cross-product batched request (`idoperatore = '1'`) exercising canonical unit handling, `statistic="mean"`, `stato` / `idoperatore` observation annotations, and sentinel behavior where present.
5. **Empty / out-of-range witness:** genuine `HTTP 200 []` response (e.g. pre-1998 collapsed tail or pre-retention `647i-nhxk` query) proving `OutcomeStatus.EMPTY` + `InventoryCompleteness.COMPLETE` with zero issues.

Register `it_lombardia-verification-2026-12-31-v1` in `inventory/collections.json` (using `input_roots: {"research": "."}`, appending to `collections` without re-sorting existing entries, and registering `"it_lombardia-verification-2026-12-31-v1": ["it_lombardia"]` in `collection_providers`) and bind its `web` subdirectory to `maintenance/observations/it_lombardia/retrieval/web` under requirement `maintenance/observations/it_lombardia/retrieval` in `archive/test_bindings.py` (never binding an entire collection root).

**Archival scope decision:** Do **not** archive the multi-year 10-minute raw Socrata JSON payloads fetched for the `E-STREAMS` benchmark comparison inside the release tarball; retain the benchmark comparison report, hydrograph plot, and per-gauge numeric metrics in `RivRetrieve/verification-evidence/research/`.

### 3.2 Independent `E-STREAMS` Daily Discharge Comparison (`RivRetrieve/verification-evidence/research/`)

Run a bounded observational benchmark comparison against the local `E-STREAMS` dataset (`streamflow/estreams_timeseries_streamflow_v02.csv`, daily `q_mean` in `m3/s`) through RivRetrieve's public `rr.find` / `rr.pick` / `rr.fetch` API (polite pacing, isolated temporary cache cleaned up after completion):

- **Cohort & reproducible sample:** Start from the `20` confidently 1:1-matched Lombardy gauges (`2` `IT_LOM`, `18` `IT_LOM_CONTACTFORM`), filter to stations with non-null `E-STREAMS` daily observations inside **`2020-01-01..2021-12-31`** (2 years crossing the `2020/2021` `rdbp-83r6` → `ujnt-2rtf` decade handover), sort deterministically, and shuffle with `random.Random(20261231)` without selecting for agreement to draw **`10` compared gauges**.
- **Aggregation without distortion:** Retrieve sub-daily (`5-min` / `10-min`, fixed CET `+01:00`, `m3/s`) `discharge_validated` via `rr.fetch` and compute the daily arithmetic mean per `+01:00` calendar day with **no shifting, filtering, or fitting** to force agreement.
- **Strict numeric overlap requirement:** Null-against-null is never a comparison. Every gauge counted toward the `10`-gauge compared sample must compare actual numeric daily means against actual numeric `E-STREAMS` daily values (`n > 0` overlapping non-null numeric pairs on aligned calendar days). Any sampled matched station returning no numeric observations or zero overlapping non-null pairs in `2020-01-01..2021-12-31` must be reported separately as unavailable/non-overlapping and replaced from the seeded draw until `10` genuinely numeric-overlapping gauges are compared (or all eligible overlapping gauges if fewer than `10` exist).
- **Diagnostics & artifacts:**
  - Compute per-gauge overlap `n`, exact/tolerance match counts, bias, MAE, RMSE, max `|dQ|`, Pearson `r`, and lag `-1 / 0 / +1` MAE (verifying exact calendar-day alignment and canonical `m3/s` scaling).
  - Generate `research/assets/it-lombardia-estreams-comparison.png` plotting both hydrographs with explicit `m3/s` units and preserved gaps.
  - Author `research/it-lombardia-estreams-comparison.md` documenting dataset version (`E-STREAMS` `v02`), cohort reconciliation (`20 / 35`), sampling reproducibility, comparison method, per-gauge metrics, any excluded zero-overlap stations, comparison limitations (sub-daily-to-daily aggregation), and transparent upstream diagnosis of meaningful discrepancies (e.g. partial sub-daily coverage, quality-code masking, or post-2022 ARPA Lombardia rating-curve revisions).
  - Append Section 10 summarizing Step 6 verification, historical reach, `E-STREAMS` comparison, and discovery/packaging sign-off to `research/it-lombardia-source-access.md`.

### 3.3 Private Certification Tests & `verify.py` Wiring (`RivRetrieve/verification-evidence` on `main`)

- Add `tests/source/test_it_lombardia_catalogue.py` certifying the retained Step 1–3 catalogue/series evidence and native catalogue invariants.
- Add `tests/source/test_it_lombardia_retrieval.py` (`@pytest.mark.governing("maintenance/observations/it_lombardia/retrieval")`) certifying receipt/SHA-256/byte-size/JSON integrity and live-stage driver replay across all retained Step 6 verification captures (all 7 Socrata views, 1998 historical reach, both decade handovers, live `647i-nhxk`, empty `OutcomeStatus.EMPTY`, and zero-HTTP `cache="reuse"`), plus Step 4 retrieval probe invariants if bound.
- Wire `"it_lombardia"` and `"it_lombardia_retrieval"` into `verify.py` (`PRIVATE_TESTS` and `execute()` requirement triggers for `maintenance/catalogue/it_lombardia/official` and `maintenance/observations/it_lombardia/retrieval`), updating `tests/test_verify.py` and evidence-inventory tests to match.

### 3.4 Public Recorded Suite & Station Metadata Docs Sync (`RivRetrieve/RivRetrieve` on `port/it-lombardia`)

- Add `tests/test_it_lombardia_recorded_public.py` decorated with `@pytest.mark.recorded("maintenance/observations/it_lombardia/retrieval")` replaying genuine retained captures via `ReplayTransport` through public `rr.find` / `rr.pick` / `rr.fetch`, including:
  - `run_manifest_boundary_probes(...)` covering all four products (`stage_validated`, `discharge_validated`, `stage_live`, `discharge_live`);
  - earliest `1998` historical reach (`xubc-puka` and `3iu8-z7xf`);
  - `2010/2011` and `2020/2021` decade handover seams with continuous `series_id`;
  - live `647i-nhxk` cross-product annotations and sentinel preservation;
  - empty/out-of-range settlement (`OutcomeStatus.EMPTY`, `InventoryCompleteness.COMPLETE`);
  - `cache="reuse"` zero-HTTP round-trip with data/annotation parity and `receipts=True`.
- Regenerate `docs/station-metadata.md` via `docs/scripts/metadata_fields.py --write` so `docs/scripts/metadata_fields.py --check` passes cleanly on `port/it-lombardia`.

### 3.5 Controlled `verify.py` Execution & Non-Functional Sign-Off

- Run controlled `verify.py --tests` against the exact reviewed `port/it-lombardia` commit and `RivRetrieve/verification-evidence` `main` commit, verifying:
  - `tests/test_catalogue_origin_certification.py` (catalogue rebuild & `exact_text` origin parity),
  - `tests/test_it_lombardia_recorded_public.py`,
  - private `tests/source/test_station_metadata_sources.py`, `tests/source/test_it_lombardia_catalogue.py`, and `tests/source/test_it_lombardia_retrieval.py`.
- Immediately after inspecting `verify.py --output <dir>` logs and summaries, delete the six heavy ephemeral subdirectories (`cache`, `rivretrieve-environment`, `archive-environment`, `home`, `evidence`, `test-inputs`), retaining only lightweight JSON summaries and `.log` files (`< 1 MB`).
- Run and record results for:
  - `docs/scripts/metadata_fields.py --check`,
  - cold-process discovery latency and memory benchmark (`tests/benchmarks/catalogue_discovery.py`),
  - `tests/test_catalogue_lazy_pushdown.py`, `tests/test_offline_import.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_provider_plugin_contract.py` (with `PYTHONPATH=src`), `tests/test_it_lombardia_*.py`,
  - wheel/sdist packaging and distribution checks (`tests/test_package.py`),
  - `ruff check`, `ruff format --check`, and `ty check`.

---

## 4. Scope Boundaries & Explicit Exclusions

- **No shared-engine edits:** Keep all `RivRetrieve/RivRetrieve` changes confined to `tests/test_it_lombardia_recorded_public.py`, `docs/station-metadata.md`, and `port/it-lombardia` provider code/tests (if a genuine bug is surfaced during verification, fix it inside `src/rivretrieve/_internal/providers/it_lombardia/` only).
- **Target branch discipline:** All `RivRetrieve/RivRetrieve` PRs target **`port/it-lombardia`** (never `main`); `RivRetrieve/verification-evidence` PRs target **`main`**.
- **Deferred to Step 7 (`#1699`):** `README.md`, provider coverage map, and remaining user-facing documentation updates (`tests/test_coverage_map.py` and `tests/test_reference_contracts.py` remain expected to wait for Step 7).
- **Deferred to Step 8 (`#1700`):** Manual-review stop gate, final merge to `main`, Program `#1305` closure, and `#870` tracker tick.
- **Public/private hygiene:** Never paste private archive response bodies, receipts, internal archive paths, or local filesystem paths into public GitHub issues, PRs, or public test files.

---

## 5. Open to Implementation & Material Risks

- **Left to implementation:** Specific witness station/date selections for the `1998` historical-reach and `2010/2011` / `2020/2021` decade-seam captures (confirming non-empty rows exist on live Socrata before retaining), exact assertion structure inside `test_it_lombardia_recorded_public.py` and the two private test modules, and exact hydrograph figure styling.
- **Material risks to watch during implementation:**
  - **Sub-daily completeness & daily-mean sensitivity:** ARPA Lombardia publishes sub-daily (`5-min` / `10-min`) observations while `E-STREAMS` publishes daily means. Partial days or unmeasured validated quality codes (e.g. `160`, `201`, `255`) can produce modest daily-mean differences even when timestamps and units align; inspect and document such days transparently rather than filtering or shifting values.
  - **Live `647i-nhxk` rolling window:** Step 1/4 evidence verified that `647i-nhxk` actually retains an observed `~7`-month rolling window (`2026-06-01..2026-12-31` as of `2026-12-31`, despite portal text saying *"nel mese in corso"*). Use a recent 1–2 day window for the live witness capture (checking whether `-999` / unmeasured `stato` rows appear organically, supplemented by Step 4/5 unit tests if not), and ensure any pre-retention empty probe on `647i-nhxk` falls safely prior to its current rolling floor (or use a pre-1998 collapsed archive tail).
  - **Socrata cold-query timeouts on `1998` archive tables:** Older decade tables (`xubc-puka`, `3iu8-z7xf`) can occasionally respond slowly on first query; retry politely with bounded backoff before concluding data is absent.
