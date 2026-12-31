# Vision: Germany (North Rhine-Westphalia) LANUK OpenGeodata (`de_nrw`) — Verification

- **Associated Effort:** [RivRetrieve/RivRetrieve#1782](https://github.com/RivRetrieve/RivRetrieve/issues/1782) (Step 6 of Program [RivRetrieve/RivRetrieve#461](https://github.com/RivRetrieve/RivRetrieve/issues/461), tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Target branches:** `port/de-nrw` in `RivRetrieve/RivRetrieve` (never `main`); `main` in `RivRetrieve/verification-evidence`.
- **Prior completed visions on `port/de-nrw`:**
  - Step 1: `planning/visions/2026-12-31-de-nrw-source-scope-and-access.md` (PR `#1788`, `#1771` closed)
  - Step 2: `planning/visions/2026-12-31-de-nrw-station-catalogue-and-metadata.md` (PR `#1791` / `#1796`, `#1777` closed)
  - Step 3: `planning/visions/2026-12-31-de-nrw-series-identity-and-physical-meaning.md` (PR `#1800` / `#1809`, `#1778` closed; `RivRetrieve/verification-evidence#345` merged at `b8e6813a`)
  - Step 4: `planning/visions/2026-12-31-de-nrw-retrieval-behavior.md` (PR `#1814` / `#1816`, `#1779` closed)
  - Step 5: `planning/visions/2026-12-31-de-nrw-provider-integration.md` (PR `#1821` / `#1823`, `#1781` closed, `port/de-nrw` at `45d15765`)
- **Completion designation:** Implementing and verifying this vision completes Effort [#1782](https://github.com/RivRetrieve/RivRetrieve/issues/1782). Do not tick [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) to `[x]` (it remains `- [ ] 🚧` until Step 8 merges into `main`).

---

## 1. Objective and Why It Matters

Verify both `de_nrw`'s implemented `BulkStore` behavior and its adopted source meanings end-to-end against genuine live archives, genuine retained witness archives, and independent **E-STREAMS** observations (`/Users/nascimth/Documents/data/EStreams`), and finalize `provider.json["bulk_observations"]` so Step 7 ([`#1783`](https://github.com/RivRetrieve/RivRetrieve/issues/1783)) is strictly documentation-only.

Steps 1–5 established the Format v4 catalogue, Step 3 `PhysicalFacts`, two-pass decade-bounded `BulkStore` compiler, and lazy `PLUGIN` wiring with offline/synthetic + 8-ZIP witness tests. Step 6 closes the remaining verification gaps before documentation and manual review: proving all `262` live ZIPs compile cleanly through public `rr.download("de_nrw")`, validating independent hydrological parity against E-STREAMS (`228` exact `DENW` overlaps spanning `1909–2023`), wiring permanent retained-witness replay certification into `verify.py`, and verifying packaging, lazy pushdown, and cold-process discovery budgets.

---

## 2. Scope Boundaries and Explicit Exclusions

- **In scope (`RivRetrieve/verification-evidence` → `main`):**
  - Add `tests/source/test_de_nrw_verification.py` and wire `"de_nrw": ("de_nrw", ("test_de_nrw_verification.py",))` into `verify.py`'s `PRIVATE_TESTS` + `maintenance/catalogue/de_nrw/official` cohort trigger (matching `es_cedex`).
  - Retain the independent E-STREAMS `DENW` comparison report (`research/de-nrw-estreams-comparison.md`), hydrograph/scatter figures (`research/assets/de-nrw-estreams-*.png`), and Step 6 verification section in `research/de-nrw-source-access.md`.
  - Only publish a new private witness collection if full live `rr.download("de_nrw")` surfaces a previously unretained upstream quirk that requires a permanent retained witness.
- **In scope (`RivRetrieve/RivRetrieve` → `port/de-nrw`, zero shared-engine edits):**
  - Update `src/rivretrieve/_internal/providers/de_nrw/generate_catalogue.py` `provider_info["bulk_observations"]` from `"none"` to `"true: ..."` (matching `es_cedex`), and calibrate `DE_NRW_REQUIRED_FREE_BYTES` in `de_nrw/config.py` if full live download/compile measurements warrant adjustment (plus any bounded bugfix + regression test in `de_nrw/` if full live compilation uncovers an unprobed upstream quirk).
  - Rebuild and recertify Format v4 `src/rivretrieve/_internal/providers/de_nrw/catalogue/` via controlled `verify.py --catalogue-inputs` against the merged `RivRetrieve/verification-evidence` `main` revision.
  - Execute and record full offline `--logic-only` suites, `tests/test_catalogue_lazy_pushdown.py`, all 4 wheel/sdist packaging & isolation suites, `docs/scripts/metadata_fields.py --check`, `ruff check`, and `tests/benchmarks/catalogue_discovery.py`.
- **Explicit exclusions:**
  - **Zero shared-engine edits** on `port/de-nrw` (changes stay strictly inside `src/rivretrieve/_internal/providers/de_nrw/` and `tests/`).
  - **User documentation & README counts:** `docs/providers/de_nrw.md`, `README.md`, `docs/scripts/coverage_map.py`, and `docs/_generated/reference-tables.md` belong to **Step 7 ([`#1783`](https://github.com/RivRetrieve/RivRetrieve/issues/1783))** (a failure in `tests/test_coverage_map.py` solely from unwritten Step 7 docs is expected and deferred by design, matching `es_cedex`).
  - **`hygon/` (*Hydrologische Rohdaten*):** Excluded from v1.

---

## 3. Settled Verification Contracts and Workstreams

### 3.1 Full Live `rr.download("de_nrw")` End-to-End Run & Calibration
- Run the real public `rr.download("de_nrw")` across all `262` live `hydro/{q,w}/` ZIPs (`1900–2026`, all `16` catchments) into a temporary scratch `RIVRETRIEVE_CACHE_DIR` outside source checkouts (`56 GiB` free locally), followed by `rr.audit_cache("de_nrw")`.
- Measure and record in `research/de-nrw-source-access.md`:
  - Total download + compile wall time, total verified rows, total compiled series, partition count, peak transient disk usage, and final compiled Revision-12 Parquet store byte size.
  - Calibrate `DE_NRW_REQUIRED_FREE_BYTES` in `de_nrw/config.py` against measured peak footprint (maintaining comfortable safety margin).
- If any unprobed `1920s–2020s` ZIP triggers a fail-closed error in `bulk.py` or `series.py`, inspect the raw upstream bytes directly:
  - Distinguish a genuine source edge case (fix in `de_nrw/`, add regression test + retained witness if appropriate) from a genuine malformed upstream file (document transparently).
- Delete the temporary scratch `RIVRETRIEVE_CACHE_DIR` store immediately after completing the E-STREAMS + historical-reach checks (per workspace disk-hygiene rules).

### 3.2 Independent E-STREAMS `DENW` Comparison & Century-Scale Reach
Using the local E-STREAMS dataset at `/Users/nascimth/Documents/data/EStreams` (do not re-download):
- **Full cohort reconciliation:** Reconcile all **`228` exact 13-digit `DENW` gauge_id matches** (`estreams_gauging_stations.csv`, `270` `DENW` rows total) against `de_nrw`'s `251` packaged stations — checking station coordinates (haversine distance), drainage area (`EZG` vs `area_official`), and record start/end spans.
- **Reproducible 10-gauge daily comparison (`2014–2023`):**
  - Draw a reproducible random sample (`random.Random(20261231)`) of **10 overlapping `DENW` gauges** with actual numeric observations (`n > 0` overlapping non-null daily pairs in `2014–2023`, stratified across catchments and including at least one `l/s` gauge if present among overlapping `DENW` stations; any sampled station with zero overlap is reported separately and not counted toward the 10 compared gauges).
  - Retrieve sub-daily discharge via public `rr.fetch(...)` from the live-compiled store, aggregate per `+01:00` local calendar date using both **simple arithmetic daily mean** and **time-weighted trapezoidal daily mean**, and compare against E-STREAMS daily discharge (`time_series_csv/estreams_timeseries_DENW*.csv`) on aligned timestamps with preserved gaps (checking Pearson `r`, MAE, RMSE, bias, and lag-0 vs ±1 day correlation).
  - Investigate and explain any material discrepancies without filtering, shifting, or fitting values to force agreement.
- **Century-scale historical reach check:**
  - Retrieve and verify a long-running overlapping `DENW` gauge near its earliest claimed `1910s` record (`1909–1919`) through public `rr.fetch(...)` against E-STREAMS, plus verify *Gravenhorst-Ostfeld* (`3448310000300`, `1900–1902` naive stage) through public `rr.fetch(...)` on the live-compiled store.
- **Retained artifacts (`RivRetrieve/verification-evidence` → `main`):**
  - `research/de-nrw-estreams-comparison.md` (dataset version, station/date selection seed, reconciliation table, 10-gauge metrics, century-reach metrics, discrepancy notes, and limitations).
  - `research/assets/de-nrw-estreams-overview.png` and detail/historical-reach hydrograph + scatter plots (`research/assets/de-nrw-estreams-*.png`), with explicit units (`m³/s`) and preserved gaps.

### 3.3 Private Retained-Witness Replay Certification (`verification-evidence`)
- Add `tests/source/test_de_nrw_verification.py` marked `@pytest.mark.governing("maintenance/catalogue/de_nrw/official", "maintenance/catalogue/de_nrw/official/selection.json")` and register `"de_nrw": ("de_nrw", ("test_de_nrw_verification.py",))` in `verify.py` (`PRIVATE_TESTS` + `maintenance/catalogue/de_nrw/official` cohort hook, matching `es_cedex`).
- Independently verify receipt SHA-256 digests and replay already-retained genuine recordings (`access_web/` `hydro/q/index.json`, `hydro/w/index.json`, `Emseinzugsgebiet-NRW-W_1900-1909` + `series_meaning_web/` 7 witness ZIPs) through:
  - `discover_de_nrw_artifacts` (asserting `262` ZIPs = `130` Q + `132` W and all `16` baseline catchments).
  - `compile_de_nrw` → `rr.audit_cache("de_nrw")` → `rr.find` / `rr.fetch(..., receipts=True)` / `rr.series` on a stratified witness cohort covering all `5` native units (`m³/s`, `l/s`, `cm`, `mm`, `m`), *Gravenhorst-Ostfeld* byte-identical duplicate naive CSV (`-4 cm` → `-0.04 m`, `time_zone="unknown"`), *Lippstadt 2* all-`NA` (`PUBLISHED_NULL`), *Hovestadt* `value[m]`, *Ahrhütte-Neuhof* `2010s`/`2020s` decade boundary + `2026` rows, and *Sieg* `l/s` + `mm` — comparing timestamps, values, units, and retained raw `hydro.value` strings against **independently parsed raw CSV rows** (not `de_nrw` parser code).
- Keep the witness compilation inside `test_de_nrw_verification.py` fast (e.g., slicing verified witness dates/rows from verified retained ZIPs or compiling the compact non-Lippe witnesses + a verified slice of `Lippe 2020s` so `verify.py` completes cleanly within ~10–20 seconds while still verifying every full retained ZIP's receipt SHA-256!).

### 3.4 `provider.json["bulk_observations"]` Finalization & Catalogue Recertification
- Update `src/rivretrieve/_internal/providers/de_nrw/generate_catalogue.py`:
  - Set `"bulk_observations"` to a clear factual string matching `es_cedex`: `"true: explicit download compiles LANUK NRW's 16-catchment hydro/q and hydro/w decade ZIP archives into a local native observation store; retrieval reads that store without network access or implicit download; no authentication required"`.
- Rebuild and commit the updated Format v4 `src/rivretrieve/_internal/providers/de_nrw/catalogue/` (`provider.json`, `croissant.json`, provenance tables, `format.json`) via controlled `verify.py --catalogue-inputs` against the merged `RivRetrieve/verification-evidence` `main` SHA.
- Run and record:
  - Controlled `verify.py --catalogue-inputs --tests -- tests/test_catalogue_origin_certification.py tests/test_station_metadata_areas.py -k de_nrw` (which also executes `tests/source/test_de_nrw_verification.py` + `49` private station-metadata tests!).
  - Full offline `--logic-only` test suites (confirming zero regressions; documenting any Step 7-deferred `test_coverage_map.py` failure if applicable).
  - Installed wheel/sdist packaging & isolation suites (`tests/test_distribution_isolation.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_packaging_excludes_catalogue_build_inputs.py`, `tests/test_station_metadata_packaging.py`).
  - `tests/test_catalogue_lazy_pushdown.py`, `docs/scripts/metadata_fields.py --check`, `ruff check`, and `tests/benchmarks/catalogue_discovery.py`.
- Immediately clean up heavy ephemeral `verify.py` subdirectories (`cache`, `rivretrieve-environment`, `archive-environment`, `home`, `evidence`, `test-inputs`, `catalogue-products`, `tmp`, `pytest-tmp`, `private-pytest-tmp`) per workspace disk-hygiene rules.

---

## 4. Externally Observable Evidence of Success

- `RivRetrieve/verification-evidence` PR merged into `main` with `tests/source/test_de_nrw_verification.py`, `verify.py` wiring, `research/de-nrw-estreams-comparison.md`, `research/assets/de-nrw-estreams-*.png`, and Step 6 notes in `research/de-nrw-source-access.md` (passing `archive validate`, `pytest -q`, `ruff check`, independent review, and `Check Lockfile`).
- Full live `rr.download("de_nrw")` (`262` ZIPs) + `rr.audit_cache("de_nrw")` succeeded cleanly, 10-gauge E-STREAMS `DENW` comparison (`n > 0` overlapping pairs per gauge) and `1910s` century-scale reach check completed and documented, and temporary scratch store deleted.
- `RivRetrieve/RivRetrieve` PR merged into `port/de-nrw` (zero shared-engine edits) with updated `provider.json["bulk_observations"]`, calibrated `DE_NRW_REQUIRED_FREE_BYTES` (if adjusted), rebuilt Format v4 `catalogue/`, passing controlled `verify.py --catalogue-inputs` (including `test_de_nrw_verification.py`), passing `--logic-only` + packaging/isolation + lazy-pushdown + `metadata_fields.py --check` + `ruff check`, recorded `catalogue_discovery.py` timings, independent review, merged target verification, and `#1782` closed (`COMPLETED`).

---

## 5. Material Remaining Uncertainty

- **Unprobed `1920s–2020s` ZIPs (~`247` of `262`):** Full live `rr.download("de_nrw")` is specifically designed to expose any hidden encoding, duplicate, whitespace, or cross-decade quirk in unprobed archives before Step 8. Any real quirk discovered during Step 6 will be inspected from raw bytes and handled transparently before closing `#1782`.
- **Sub-daily → daily aggregation variance against E-STREAMS:** Because LANUK `hydro/q/` publishes 5–15 min + irregular breakpoint series while E-STREAMS publishes daily means (and LANUK periodically re-checks rating curves), small differences between arithmetic and time-weighted daily means and post-2023 QC revisions are expected and will be documented honestly rather than smoothed away.
