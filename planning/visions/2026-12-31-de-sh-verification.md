# Germany (Schleswig-Holstein, LfU SH Pegel `de_sh`): Step 6 — Verification

- **Associated Effort issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1773 (this vision explicitly designates `#1773` for completion once all Step 6 deliverables, verification gates, and PR merges succeed on `port/de-sh` and `RivRetrieve/verification-evidence` `main`; publishing this vision alone leaves `#1773` open)
- **Parent Program:** https://github.com/RivRetrieve/RivRetrieve/issues/1301 (tracked in `#870`, which stays `- [ ] 🚧` until Step 8 merges `port/de-sh` into `main`)
- **Target branches:**
  - `RivRetrieve/verification-evidence` → **`main`** (Step 6 private collection, private certification suites, `verify.py` cohort wiring, and E-STREAMS comparison report + hydrograph figure)
  - `RivRetrieve/RivRetrieve` → **`port/de-sh`** (never `main`; public recorded-replay suite and shared verification enrollments)
- **Prior completed Efforts:**
  - Step 1 (`#1774`, closed): `planning/visions/2026-12-31-de-sh-source-scope-and-access.md` (`8d5f54c8`), private PR `RivRetrieve/verification-evidence#340` (`f1f4024`), collection `de_sh-access-2026-12-31-v1` (release `505198415`).
  - Step 2 (`#1770`, closed): `planning/visions/2026-12-31-de-sh-station-catalogue-and-metadata.md` (`c726c332`), public PR `#1794` (`6f51ca8e`), private PR `RivRetrieve/verification-evidence#343` (`291b526f`), collection `de_sh-catalogue-native-2026-12-31-v1` (release `505253466`).
  - Step 3 (`#1775`, closed): `planning/visions/2026-12-31-de-sh-series-identity-and-physical-meaning.md` (`3437365a`), public PR `#1810` (`d1fc51ee`), private PR `RivRetrieve/verification-evidence#346` (`52189251`), collection `de_sh-series-2026-12-31-v1` (release `505349341`).
  - Step 4 (`#1776`, closed): `planning/visions/2026-12-31-de-sh-retrieval-behavior.md` (`5bf9dc27`), public PR `#1820` (`e3633ec6`), private PR `RivRetrieve/verification-evidence#350` (`73f2a500`), collection `de_sh-retrieval-2026-12-31-v1` (release `505474499`).
  - Step 5 (`#1769`, closed): `planning/visions/2026-12-31-de-sh-provider-integration.md` (`e5ad8697`), public PR `#1825` (`a7bb9702`).

---

## 1. Desired outcome and why it matters

Steps 1–5 delivered `de_sh` as a lazily loaded live built-in provider (`LiveStages`) on `port/de-sh` (`a7bb9702`) backed by its certified Format v4 station catalogue (`514` stations, `735` station-product pairs across `abfluss` and `wasserstand`), dual-host `PublisherServicePolicy` (`de_sh.hsi` and `de_sh.opendata`), response-discovered 1:N series identity (`mw`, `ew`, `thw`, `tlw`), slot-level QA annotations (`de_sh.abfluss_observations`, `de_sh.wasserstand_observations`), and offline/recorded tests.

Step 6 independently certifies that both `de_sh`'s code behavior and its adopted source meanings are correct within scope under [Step 6 of `docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#6-verification), [`docs/maintenance/testing.md`](../../docs/maintenance/testing.md), and [`docs/maintenance/evidence.md`](../../docs/maintenance/evidence.md):

1. End-to-end live verification and reproducible observational cross-checking of `rr.fetch` daily discharge against the local **E-STREAMS** (`DE_SH`) benchmark dataset plus an explicit earliest-available-record historical reach check back to `1984-11-01`.
2. Full `RivRetrieve/verification-evidence` private certification parity (`de_sh-verification-2026-12-31-v1`, `verify.py` private-cohort wiring for `"de_sh"` and `"de_sh_retrieval"`, `tests/source/test_station_metadata_sources.py` against `declarations/de_sh/station_metadata.json`, and the benchmark report + hydrograph figure).
3. Public `port/de-sh` verification enrollments (`tests/test_de_sh_recorded_public.py`, `tests/test_station_metadata_packaging.py`, `tests/test_live_numeric_values.py`), packaging/wheel/pushdown/catalogue-origin certification checks, and cold-process discovery timings.

---

## 2. Settled design decisions

### 2.1 Bounded E-STREAMS (`DE_SH`) observational comparison & historical reach probe

- **Local benchmark dataset:** Use the local E-STREAMS dataset at `/Users/nascimth/Documents/data/EStreams` (do not re-download E-STREAMS):
  - `streamflow_gauges/estreams_gauging_stations.csv`
  - `streamflow_gauges/estreams_streamflow_catalogue.csv` (`provider_id == "DE_SH"`, `code_basins == "DESH"`, `234` gauges, `1984-11-01` to `2023-09-16`, sourced from `umweltportal.schleswig-holstein.de`, last access `2023-12-12`)
  - `time_series_csv/estreams_timeseries_DESH*.csv` (`q_mean` in `m3/s`, directly matching `de_sh` `abfluss` canonical `m3/s` with no unit conversion required)
- **Cohort reconciliation (established during grill):**
  - All **`221 / 221` (`100.0%`)** packaged `de_sh` `abfluss` stations match E-STREAMS `DESH` gauges by exact 6-digit `gauge_id` (`213 / 221` within `< 50 m`, `8 / 221` with a `~597 m` coordinate shift likely reflecting historical datum offset; `13` additional `1146xx` E-STREAMS gauges are absent from the 2026-12-31 `Pegel_Stammdaten` snapshot).
  - **`145 / 221`** matched gauges have E-STREAMS `time_series_csv` records overlapping the 10-year comparison window `2013-01-01..2022-12-31`.
- **Reproducible 10-gauge sample (`2013-01-01..2022-12-31`, `seed=20261231`):**
  - Draw `10` gauges reproducibly with `random.Random(20261231)` from the sorted `145`-gauge eligible pool without selecting for agreement.
  - Retrieve each sampled gauge live end to end through RivRetrieve's public `rr.find` / `rr.fetch` API (isolated temporary cache, polite serial `de_sh.hsi` pacing `>= 1.0 s` / `max_in_flight=1`) and retain the genuine raw `hsi-sh.de` CSV responses and HTTP receipts in private collection `de_sh-verification-2026-12-31-v1`.
  - Every gauge counted in the comparison must compare actual numeric observations on aligned dates (`n > 0` overlapping non-null daily pairs). Any matched draw returning no observations or zero overlapping non-null pairs in `2013-01-01..2022-12-31` must be reported separately as unavailable or non-overlapping rather than counted toward the compared sample (and if needed, document the exact draw/replacement rule transparently without selecting for agreement).
- **Diagnostics & plotting (no shifting, filtering, or fitting):**
  - Compute per-gauge overlap `n`, exact agreement (`|dQ| < 1e-4`), `<= 0.01 m3/s`, bias, MAE, RMSE, max `|dQ|`, Pearson `r`, and lag `-1 / 0 / +1` day MAE to verify calendar-day alignment.
  - Plot a multi-panel hydrograph figure comparing `rr.fetch` vs. E-STREAMS with explicit `m3/s` units and preserved gaps (`research/assets/de-sh-estreams-comparison.png`).
  - Investigate any meaningful discrepancies (e.g., revision differences between December 2023 E-STREAMS and 2026-12-31 live LfU SH CSVs, provisional `abfluss_status == 0` vs. validated `1`, or datum/station edge cases) without shifting, filtering, or fitting values.
- **Earliest-available-record historical reach probe:**
  - Compare each sampled gauge's earliest retrieved `rr.fetch` timestamp against both E-STREAMS `start_date` and LfU SH CKAN `temporal_start` metadata.
  - Execute a genuine live `rr.fetch` historical reach check against a far-back window near the source's claimed earliest depth (`1984-11-01..1984-12-31`) on at least one long-running `1984`-start station (retrying before concluding unavailability if a transient error occurs, and retaining the capture + receipt in `de_sh-verification-2026-12-31-v1`).
  - Explicitly inspect and note whether LfU SH advertises any older pre-1984 or separate lower-frequency/manual product alongside the continuous CSV archive (`mw`/`ew`/`thw`/`tlw`).
- **Semantic discipline:** Do not promote any `SOURCE_SILENT` physical fact (`abfluss` `time_zone="unknown"`, `day_definition`, `temporal_support`, stage `vertical_reference` / `vertical_datum`) based on E-STREAMS agreement; `rr.to_utc()` on `abfluss` must continue refusing with `FatalContractError`.

### 2.2 Private `RivRetrieve/verification-evidence` Step 6 deliverables (PR into `main`)

Follow the Step 6 structure established by `de_bw` (`RivRetrieve/verification-evidence#336`, `408702c`) and `it_lombardia` (`104ca13`):

1. **Private archive collection `de_sh-verification-2026-12-31-v1`:**
   - Capture genuine live `hsi-sh.de` CSV responses and receipts for the 10-gauge E-STREAMS comparison cohort plus the earliest-available-record historical reach probe (deduplicating any station that appears in both).
   - Publish `de_sh-verification-2026-12-31-v1` to `RivRetrieve/verification-evidence` GitHub Releases via `archive intake` / `archive publish`, verify byte-for-byte SHA-256 parity across all members via `archive fetch`, and immediately delete local staging directories (`capture`, `prepared`, `fetched`, `published`).
   - Register `de_sh-verification-2026-12-31-v1` in `inventory/collections.json` (using `ensure_ascii=False`) and bind its `web/` directory under `maintenance/observations/de_sh/retrieval/verification_web` in `archive/test_bindings.py`.
2. **Private source certification tests & `verify.py` cohort wiring:**
   - Add `tests/source/test_de_sh_catalogue.py` certifying the packaged `de_sh` catalogue build, station counts (`514` stations, `735` station-product pairs), Null-Island handling (`114511`), LLUR supplement coverage (`465/514`), and metadata lineage against retained Step 1–2 evidence.
   - Add `tests/source/test_de_sh_retrieval.py` certifying retained Step 1, Step 3, Step 4, and Step 6 captures across all 4 LKN.SH regional offices (`Kiel`, `Husum`, `Itzehoe`, `Flintbek`) + full-name LKN.SH coastal/estuarine gauges, both products (`abfluss`, `wasserstand`), all 4 `valueType`s (`mw`, `ew`, `thw`, `tlw`), slot-level QA annotations (including unmeasured `"null"` slots), `HTTP 404` HTML witnesses, query-parameter invariance, and the E-STREAMS cohort + historical reach witnesses.
   - Add `tests/test_de_sh_catalogue_evidence.py` validating `de_sh` catalogue declarations and archive test bindings.
   - Wire `"de_sh"` (`test_de_sh_catalogue.py`) and `"de_sh_retrieval"` (`test_de_sh_retrieval.py`) into `verify.py` (`PRIVATE_TESTS` and `private_cohorts`) and update `tests/test_verify.py` accordingly.
   - Verify `tests/source/test_station_metadata_sources.py` passes against `declarations/de_sh/station_metadata.json`.
3. **Private research report & figure:**
   - Add `research/de-sh-estreams-comparison.md` and `research/assets/de-sh-estreams-comparison.png` documenting E-STREAMS provenance, `221 / 221` cohort reconciliation, 10-gauge comparison table (with lag `-1/0/+1` MAE), historical reach probe results back to `1984-11-01`, packaging/wheel/pushdown sign-off, cold-process discovery timings, and explicit caveats/limitations.
   - Append a concise Step 6 summary section to `research/de-sh-source-access.md` linking `de_sh-verification-2026-12-31-v1` and `research/de-sh-estreams-comparison.md`.

### 2.3 Public `RivRetrieve` Step 6 test enrollments & verification checks (PR into `port/de-sh`)

Keep `src/` and packaged `catalogue/` untouched unless Step 6 uncovers a genuine defect (in which case stop, document the finding, and fix cleanly without shared-engine drift):

1. **Add `tests/test_de_sh_recorded_public.py`** (`@pytest.mark.recorded("maintenance/observations/de_sh/retrieval")`, reusing `reuse_packaged_catalogues`):
   - Replay genuine retained captures from `access_web`, `series_web`, `retrieval_web`, and `verification_web` through RivRetrieve's public `rr.find`, `rr.pick`, `rr.fetch`, `rr.fetch_by_provider`, `rr.annotations`, `result.to_polars(annotations=...)`, `rr.to_utc`, `rr.to_bundle`, `rr.from_bundle`, and cache modes (`refresh`/`reuse`/`bypass`).
   - Cover all 4 LKN.SH regional offices (`Kiel`, `Husum`, `Itzehoe`, `Flintbek`) + full-name LKN.SH, both products (`abfluss` in `m3/s` with `time_zone="unknown"` and `rr.to_utc` refusal; `wasserstand` `cm` → `m` with `time_zone="+01:00"` and `rr.to_utc` success), all 4 variants (`mw`, `ew`, `thw`, `tlw`), slot-level QA annotations (measured and `"null"` unmeasured slots), `HTTP 404` HTML failure isolation alongside a successful sibling, and boundary probes (using `tests/_boundary_probes.py` where applicable).
   - Replay at least a representative subset (or all 10) of the retained `verification_web` E-STREAMS cohort captures + earliest-record `1984` probe through `rr.fetch`, verifying exact timestamps, values, and `Accept: text/csv,*/*` header.
2. **Enroll `de_sh` in remaining shared verification suites:**
   - `tests/test_station_metadata_packaging.py`: add installed-wheel `rr.metadata(rr.find(provider="de_sh", ...), extra=True)` assertions across representative stations covering active LLUR-matched (`drainage_area_km2`, `pnp`, `pnp_gueltig_ab`, `betriebsstatus`, `contact_name`, `elevation_m is None`, `elevation_datum is None`), retired (`stillgelegtAm`), non-LLUR (`source_scopes == ["ckan_lfu"]`), and Null-Island (`114511`, null coordinates) cases.
   - `tests/test_live_numeric_values.py`: add `de_sh` parser numeric precision and fail-closed mutation tests (matching the suite's `BAD` matrix of `huge_integer`, `large_exponent`, `nan`, `infinity`, `negative_infinity` alongside finite, `0`, and `"null"` unmeasured slots) in native source units for both `abfluss` (`m3/s`) and `wasserstand` (`cm`, including high-datum values such as `2675 cm`; end-to-end `cm` → `m` conversion is certified in `tests/test_de_sh_recorded_public.py`).
3. **Run all public Step 6 verification & benchmark gates:**
   - `tests/test_catalogue_origin_certification.py` (including `verified_public_recording` `exact_text` parity), `tests/test_catalogue_lazy_pushdown.py`, `tests/test_catalogue_evidence.py`, `tests/test_package.py`, `tests/test_station_metadata_packaging.py`, `tests/test_packaging_excludes_catalogue_build_inputs.py`, `tests/test_station_metadata_areas.py`, `tests/test_live_numeric_values.py`, `tests/test_provider_plugin_contract.py`, `tests/test_provider_service_policies.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_series_memoization.py`, and `tests/test_public_representative_source_series.py -k de_sh`.
   - `docs/scripts/metadata_fields.py --check` and `scripts/generate_reference.py --check`.
   - Cold-process discovery benchmark (`tests/benchmarks/catalogue_discovery.py` + dedicated cold-process `de_sh` `find + metadata + series` timing & RSS over 5 runs), recording observed numbers in `research/de-sh-estreams-comparison.md`.

---

## 3. Scope boundaries and explicit exclusions

- **In scope (Step 6, `#1773`):**
  - `RivRetrieve/verification-evidence` (`main`): collection `de_sh-verification-2026-12-31-v1`, `inventory/collections.json`, `archive/test_bindings.py`, `tests/source/test_de_sh_catalogue.py`, `tests/source/test_de_sh_retrieval.py`, `tests/test_de_sh_catalogue_evidence.py`, `verify.py`, `tests/test_verify.py`, `research/de-sh-estreams-comparison.md`, `research/assets/de-sh-estreams-comparison.png`, and `research/de-sh-source-access.md`.
  - `RivRetrieve/RivRetrieve` (`port/de-sh`): `tests/test_de_sh_recorded_public.py`, `tests/test_station_metadata_packaging.py`, and `tests/test_live_numeric_values.py`.
- **Out of scope (deferred to Steps 7–8):**
  - **Step 7 (`#1771`):** `docs/providers/de_sh.md`, `docs/README.md`, `mkdocs.yml`, `README.md`, `docs/scripts/coverage_map.py`, and `tests/test_de_sh_documentation.py`.
  - **Step 8 (`#1772`):** manual final review stop gate, merge of `port/de-sh` into `main`, and updating `#870`.
  - Any shared-engine changes outside `src/rivretrieve/_internal/providers/de_sh/` and `tests/`, or any unprompted `src/` / packaged `catalogue/` edits.
  - Any leakage of private retained bodies/receipts or `research/` contents into public PRs or GitHub issue comments.

---

## 4. Externally observable evidence of success

1. `de_sh-verification-2026-12-31-v1` is published on `RivRetrieve/verification-evidence` GitHub Releases with verified `100%` SHA-256 byte parity via `archive fetch` and local staging deleted.
2. Independent review passes on the `RivRetrieve/verification-evidence` PR and it merges into `main`; `tests/test_verify.py`, `tests/test_de_sh_catalogue_evidence.py`, and `tests/source/test_station_metadata_sources.py` pass cleanly.
3. E-STREAMS (`DE_SH`) comparison report (`research/de-sh-estreams-comparison.md`) and hydrograph figure (`research/assets/de-sh-estreams-comparison.png`) document the reproducible `10`-gauge `2013-01-01..2022-12-31` cohort (every counted gauge having `n > 0` overlapping non-null pairs, with any unavailable/non-overlapping draw reported separately), lag `-1/0/+1` MAE check, earliest-record `1984` reach check, and cold-process discovery timings.
4. On candidate and post-merge `port/de-sh`:
   - `ruff format --check`, `ruff check`, `ty check` (`src/rivretrieve/_internal/providers/de_sh`, `tests/test_de_sh_*.py`, zero new diagnostics on edited shared test files), `scripts/generate_reference.py --check`, and `docs/scripts/metadata_fields.py --check` pass.
   - Local `--logic-only` pytest passes across `tests/test_de_sh_*.py`, `tests/test_catalogue_origin_certification.py`, `tests/test_catalogue_lazy_pushdown.py`, `tests/test_catalogue_evidence.py`, `tests/test_package.py`, `tests/test_station_metadata_packaging.py`, `tests/test_packaging_excludes_catalogue_build_inputs.py`, `tests/test_station_metadata_areas.py`, `tests/test_live_numeric_values.py`, `tests/test_provider_plugin_contract.py`, `tests/test_provider_service_policies.py`, `tests/test_provider_architecture_contracts.py`, and `tests/test_series_memoization.py`.
   - Zero shared-engine edits (`git diff --name-only origin/main..HEAD -- src/` stays strictly inside `src/rivretrieve/_internal/providers/de_sh/`).
5. Controlled `verify.py --catalogue-inputs` and `verify.py --tests` (executing `tests/test_catalogue_origin_certification.py`, `tests/test_de_sh_provider.py`, `tests/test_de_sh_retrieval.py`, `tests/test_de_sh_series.py`, `tests/test_de_sh_catalogue.py`, `tests/test_de_sh_recorded_public.py`, and `tests/test_public_representative_source_series.py` with `-k de_sh` — covering governed catalogue rebuild + `verified_public_recording` `exact_text` parity, triggering private cohorts `"de_sh"` and `"de_sh_retrieval"` plus `"station_metadata"` / `test_station_metadata_sources.py`) pass (`status: "passed"`) against merged `RivRetrieve/verification-evidence` `main` and post-merge `port/de-sh` (with heavy ephemeral `verify.py` subdirs pruned immediately after inspection).
6. Independent code review passes on the `RivRetrieve` PR (`baseRefName == "port/de-sh"`, `closingIssuesReferences == []`), PR squash-merges into `port/de-sh`, post-merge target verification passes, `#1773` receives a safe public handoff comment and is closed (`COMPLETED`), `#870` remains `- [ ] 🚧`, and disposable worktrees are removed.

---

## 5. Open implementation details & risks

- **Reversible implementation choices:** exact helper layout inside `tests/test_de_sh_recorded_public.py`, exact 10 stations yielded by `random.Random(20261231)` on the sorted `145`-station eligible pool, and exact matplotlib subplot styling for `research/assets/de-sh-estreams-comparison.png`.
- **Known source nuances to watch during live comparison:**
  - Active `abfluss` CSVs frequently exhibit rating-curve validation lag (some ending in 2023–2025 rather than 2026), which should still overlap `2013–2022` cleanly; any station whose live CSV returns `HTTP 404` or `0` overlapping non-null rows must be reported separately rather than counted.
  - `8 / 221` E-STREAMS `DESH` gauges show a `~597 m` coordinate shift relative to `de_sh`'s `EPSG:4326` coordinates; because matching uses exact 6-digit `gauge_id` (`100%` unique) corroborated by station/river names, document that datum offset transparently in the cohort reconciliation section.
  - Pre-existing Step 7 doc tests (`test_documentation.py`, `test_coverage_map.py`, `test_reference_contracts.py` mkdocs/provider-page checks) remain deferred to Step 7 (`#1771`).
