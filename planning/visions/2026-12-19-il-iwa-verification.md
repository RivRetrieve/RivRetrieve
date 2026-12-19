# Vision: Israel Water Authority (`il_iwa`) — Step 6 Verification

- **Effort issue:** [RivRetrieve/RivRetrieve#1314](https://github.com/RivRetrieve/RivRetrieve/issues/1314) ("Israel port: 6. Verification")
- **Program issue:** [RivRetrieve/RivRetrieve#382](https://github.com/RivRetrieve/RivRetrieve/issues/382) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Target branch:** `port/il-iwa` (**never `main`** until Step 8 [#1316](https://github.com/RivRetrieve/RivRetrieve/issues/1316) manual review approves the completed port)
- **Private evidence repository:** `RivRetrieve/verification-evidence` (PRs target `main`)
- **Depends on:**
  - Step 1 ([#1309](https://github.com/RivRetrieve/RivRetrieve/issues/1309)): `planning/visions/2026-12-17-il-iwa-source-scope-and-access.md`
  - Step 2 ([#1310](https://github.com/RivRetrieve/RivRetrieve/issues/1310)): `planning/visions/2026-12-18-il-iwa-station-catalogue-and-metadata.md`
  - Step 3 ([#1311](https://github.com/RivRetrieve/RivRetrieve/issues/1311)): `planning/visions/2026-12-18-il-iwa-series-identity-and-physical-meaning.md`
  - Step 4 ([#1312](https://github.com/RivRetrieve/RivRetrieve/issues/1312)): `planning/visions/2026-12-18-il-iwa-retrieval-behavior.md`
  - Step 5 ([#1313](https://github.com/RivRetrieve/RivRetrieve/issues/1313)): `planning/visions/2026-12-18-il-iwa-provider-integration.md`

Implementing and verifying this vision completes Effort #1314 only. It does **not** complete Program #382, Step 7 user documentation ([#1315](https://github.com/RivRetrieve/RivRetrieve/issues/1315)), or Step 8 final review and `main` alignment ([#1316](https://github.com/RivRetrieve/RivRetrieve/issues/1316)).

---

## Goal and Context

Following [Step 6: Verification](../../docs/maintenance/provider-ports.md#6-verification), [testing.md](../../docs/maintenance/testing.md), and [evidence.md](../../docs/maintenance/evidence.md), this effort establishes independent, reproducible verification evidence that the integrated `il_iwa` provider behaves accurately end to end within its agreed scope:

1. Genuine live retrieval works across far-back historical reach (`1943/1944`+) and distinct Israeli hydrological regimes, and retained captures replay cleanly through the public API including cache reuse.
2. Daily discharge retrieved through RivRetrieve's public API agrees sensibly (without shifting, filtering, or fitting) with an independent published observational benchmark (**Caravan extension Israel, Version 4**).
3. All shared library contracts—catalogue origin certification and offline rebuild, lazy declarations and Parquet predicate pushdown, cold-process discovery, and installed wheel/sdist distributions—pass cleanly on `port/il-iwa`.

---

## Current Repository State (Baseline: `port/il-iwa` `6e57d33a`, `verification-evidence` `682b6f2`)

- **Registered provider & admitted scope:** `il_iwa` is registered with lazy `LiveStages(stages_loader=_load_stages)` and unified `_DATA_GOV_IL_POLICY` (`operations=("observations", "lookup", "catalogue_capture")`, `minimum_interval_seconds=1.0`, `max_in_flight=1`, `timeout_seconds=60.0`, `page_size=10_000`, `batch_size=25`, no hard source restrictions) in `src/rivretrieve/_internal/providers/il_iwa/declaration.py`.
- **Admitted products (5 products across 3 CKAN packages, all `variant=None`):**
  - `level_discharge_daily_discharge` (`level_discharge`, `LD[0..7]` covering `1943/1944..2023/2024`, `P1D`, `mean`, `m3/s`, `ClippingAxis.CALENDAR_DATE`). Shares one `series_id` per station with two `facts_id` values across time because `LD[1]` (`1960–1980`) spells the Hebrew source unit `"מטר קוב/שניה"` (`level_discharge_ld1_physical_facts()`) while `LD[0]` and `LD[2..7]` spell `"מ''ק/שניה"`. Observation annotations (`il_iwa.level_discharge`) preserve `daily_volume_m3`, `hydrological_year`, and unmeasured null slots.
  - `hidrograph_event_discharge` and `hidrograph_event_stage` (`hidrograph`, `HG[0..3]`, instantaneous breakpoints, `m3/s` and `m`, `ClippingAxis.SOURCE_TIMESTAMP`, `il_iwa.hidrograph` annotations preserving `data_type` (`מדודים` measured vs `משוחזרים` reconstructed), `flow_type` (`תקין` normal vs `גאות` flood), and `record_type` segment jumps).
  - `maxdischarge_annual_peak_discharge` (`P1Y`, `statistic="max"`, `m3/s`) and `maxdischarge_annual_peak_stage` (`P1Y`, `statistic=None` / `SOURCE_SILENT`, `m` — stage concurrent with annual peak discharge rather than guaranteed annual maximum stage) (`maxdischarge_yearlyvolume`, single CKAN resource, `ClippingAxis.SOURCE_TIMESTAMP`, `il_iwa.maxdischarge_yearlyvolume` annotations).
- **Catalogue & provenance:** `459` `hydro_station` identities (`458` with `EPSG:2039` → `EPSG:4326` coordinates; `17141` null coordinates; `248` stations with `availability="available"` across admitted products and `211` with `availability="unknown"`). `provider.json` intentionally sets `license: null` (with verbatim `kind="terms"` Hebrew Data.Gov.il licence text) while populating `citation` verbatim from the publisher's attribution clause (`"בשימוש במידע, עליך לציין את מקור המידע."`, `kind="citation"`); because `license` is `null`, `rr.fetch(...)` emits informational `Issue(severity="info", code="provenance.license_not_established")`.
- **Unestablished source semantics (must remain `SOURCE_SILENT` / `unknown`):** `time_zone` (`rr.to_utc()` raises `FatalContractError` naming `il_iwa`), `day_definition`, `vertical_reference`, and `vertical_datum` (notably Jordan–Deganya `31198` reports below-sea-level stage around `-212 m`).
- **Existing archive collections in `RivRetrieve/verification-evidence`:**
  - `il_iwa-access-2026-12-17-v1` (Step 1 package/resource metadata & verbatim Hebrew terms)
  - `il_iwa-catalogue-2026-12-18-v1` and `il_iwa-catalogue-native-2026-12-18-v1` (Step 2 exhaustive catalogue captures & `native.parquet`)
  - `il_iwa-series-meaning-2026-12-18-v1` (Step 3 semantic witnesses across `LD`, `HG`, and `MX`)
  - `il_iwa-retrieval-2026-12-18-v1` (Step 4 boundary, multi-station/multi-HY batch, 3-page `HG[3]` pagination, empty-response, and HTTP 404 captures)
- **Already-enrolled verification suites:**
  - `tests/test_catalogue_origin_certification.py` (full offline `il_iwa` catalogue rebuild & `verified_public_recording` verbatim `exact_text` parity)
  - `tests/test_il_iwa_recorded_public.py` (public `rr.find`/`rr.pick`/`rr.fetch` replay of Step 3–4 captures)
  - `tests/test_packaging_carries_catalogues.py`, `tests/test_boundary_probe_harness.py`, `tests/test_provider_service_policies.py`
  - `RivRetrieve/verification-evidence`: `verify.py` cohorts `il_iwa` (`tests/source/test_il_iwa_catalogue.py`) and `il_iwa_retrieval` (`tests/source/test_il_iwa_retrieval.py`), plus continuing research record `research/il-iwa-source-access.md`.

---

## Settled Scope and Design Decisions

### 1. Live end-to-end probes, far-back historical reach, and new verification archive collection

Execute genuine live requests against `data.gov.il` through RivRetrieve's public API (`rr.find` / `rr.pick` / `rr.fetch`, respecting `_DATA_GOV_IL_POLICY` serial `>= 1.0 s` pacing and `User-Agent: RivRetrieve`) and retain the original HTTP bodies and terminal receipts in a new `RivRetrieve/verification-evidence` collection (e.g., `il_iwa-verification-2026-12-19-v1`, dated on capture day):

- **Far-back historical reach (per `provider-ports.md`):**
  - Check earliest-available hydrological depth for at least one long-running station in `LD[0]` (`1943/1944`–`1959/1960`), retrieving genuine values near the start of the published `level_discharge` archive rather than only modern overlap windows.
  - Check earliest-available reach in `HG[0]` (`hidrograph` earliest resource) for a long-running station, and check whether `maxdischarge_yearlyvolume` reaches earlier than `level_discharge` or `hidrograph` on long-running stations (recording any earlier coverage gap or older-product finding in `research/il-iwa-source-access.md`).
  - If a far-back live request hits a transient error or cold-query timeout, retry before concluding data is absent.
- **Multi-regime hydrological stratification:**
  - Verify live retrieval across Israel's distinct hydrological regimes (Israel uses a single national time zone, so stratification is hydrological/geographic rather than multi-TZ):
    - **Northern karst / Jordan headwaters & below-sea-level basin:** e.g., Dan (`30131`) and/or Jordan–Deganya (`31198`, confirming below-sea-level stage ~`-212 m`).
    - **Mediterranean coastal / central wadi:** e.g., Keziv (`2105`) and/or Sorek–Yesodot (`18131`, Sorek basin).
    - **Arid southern ephemeral wadi:** e.g., Shlomo–Eilat (`60190`, Eilat / southern Arava wadis, confirming intermittent zero flows `0.0`, published nulls, and unmeasured slot annotations).
  - Dry-run or capture directly via RivRetrieve's own transport request shape so retained captures are 100% replayable through `rr.fetch(...)` without synthetic request mangling.
- **Retained verification collection bindings:**
  - Register the new collection in `RivRetrieve/verification-evidence` (`inventory/collections.json`, `archive/test_bindings.py`, and `verify.py` if a new scope or extended `maintenance/observations/il_iwa/retrieval` binding is used).

### 2. Recorded public replay & cache reuse (`tests/test_il_iwa_recorded_public.py` and `verification-evidence`)

Extend `tests/test_il_iwa_recorded_public.py` (and `RivRetrieve/verification-evidence`'s `tests/source/test_il_iwa_retrieval.py`) to cover the newly retained genuine verification captures:

- **Far-back & multi-regime replay:** Replay the retained `LD[0]` (`1943/1944`-era), `HG[0]` early-event, and arid/karst/below-sea-level live captures end to end through `rr.find` / `rr.pick` / `rr.fetch`, verifying `series_id`, `facts_id`, timestamps, canonical values/units, and observation annotations together (never comparing values detached from timestamps or identities).
- **Recorded cache round-trip (`cache="refresh"` → `cache="reuse"`):** Verify on genuine retained captures that a second `rr.fetch(..., cache="reuse")` issues **0 HTTP requests** and returns identical `series_id`, `facts_id`, values, and observation annotations for:
  - Single-product retrieval (`level_discharge_daily_discharge`),
  - Co-acquired multi-product `hidrograph` retrieval (`hidrograph_event_discharge` + `hidrograph_event_stage`), and
  - Co-acquired multi-product `maxdischarge_yearlyvolume` retrieval (`maxdischarge_annual_peak_discharge` + `maxdischarge_annual_peak_stage`).

### 3. Bounded observational comparison against local Caravan-IL (Version 4)

- **Local dataset (external, read-only, never committed):**
  - Read the maintainer's existing local copy at **`/Users/nascimth/Documents/data/Caravan_extension_Israel_Ver4`** directly. Do **not** download Caravan-IL automatically and never commit any raw Caravan-IL files, caches, or derived data tables to either `RivRetrieve` or `RivRetrieve/verification-evidence`.
  - Inspect and record the exact dataset metadata, version (`Ver4`), file layout, station ID format, catchment area column/units, streamflow column/units, and date range directly from the local directory (referencing the published Zenodo dataset *Caravan extension Israel — Israel dataset for large-sample hydrology*, Efrat Morin, Hebrew University of Jerusalem, DOI `10.5281/zenodo.7758516`, and noting if Ver4 carries a distinct version DOI or README statement).
- **Confident station matching:**
  - Match Caravan-IL catchments confidently against `il_iwa`'s `459`-station packaged catalogue using station IDs (if IWA numeric IDs are embedded in Caravan's `gauge_id`), corroborated by station names, WGS84 coordinates, and catchment area (`drainage_area`). Explicitly record any Caravan-IL gauges that do not match an `il_iwa` catalogue station or have notable coordinate/area discrepancies (such as karst headwaters where `hydro_station` reports `99999` or shared-area flags).
- **Reproducible random sampling & strict `n > 0` rule:**
  - Select a bounded overlapping multi-year comparison window (e.g., 2–3 recent hydrological years inside the overlap between Caravan-IL and `il_iwa`'s `level_discharge` coverage ending `2023/2024`).
  - Draw a reproducible random sample (fixed seed, never selected for agreement) targeting **10 matched gauges** that each have actual overlapping non-null daily discharge observations (`n > 0` aligned non-null numeric pairs) in the comparison window.
  - Any sampled matched station that returns no observations or zero overlapping non-null pairs in the window is **not** counted toward the 10 compared gauges and must be reported separately as unavailable or non-overlapping.
- **Public API retrieval & honest number-by-number comparison:**
  - Retrieve `il_iwa` daily discharge (`level_discharge_daily_discharge`) live strictly through RivRetrieve's public API (`rr.find` / `rr.pick` / `rr.fetch`, respecting `1.0 s` serial pacing; retain the comparison's live HTTP captures in the verification collection or document exact capture/retrieval provenance).
  - Perform explicit, documented unit conversion on Caravan-IL specific discharge (if published in `mm/d`: `Q_caravan [m3/s] = streamflow [mm/d] * area_km2 / 86.4` using Caravan-IL's own published catchment area, verifying rounding quantum effects; if volumetric `m3/s` is also/instead present, use it directly and document).
  - Join on aligned calendar dates (`YYYY-MM-DD`) and compare without filtering, shifting, or fitting values to force agreement. Report per-gauge overlap count `n`, gap alignment, Pearson `r`, MAE, RMSE, bias, and max `|dQ|`.
  - Investigate any meaningful discrepancies (checking `il_iwa.level_discharge` observation annotations such as `daily_volume_m3` and unmeasured null slots, cross-referencing `il_iwa.hidrograph` `data_type` `"מדודים"` vs `"משוחזרים"` where relevant, and comparing catchment areas between `hydro_station` and Caravan-IL/HydroBASINS) to distinguish genuine parser/unit/date bugs from upstream data-version, area-normalization, or reconstructed-record differences.
- **Hydrographs, retention, and straight-through gate:**
  - Plot hydrograph comparisons for all 10 compared gauges showing both RivRetrieve (`il_iwa`) and Caravan-IL with clear units (`m³/s`) and preserved gaps.
  - Retain the standalone write-up `research/il-iwa-caravan-il-comparison.md` (recording dataset version/path note without leaking unnecessary local paths into public issues, tested `RivRetrieve` commit SHA, matching table, random seed, sample, non-overlapping exclusions, date window, unit conversion, metrics, discrepancy diagnosis, far-back historical reach findings, and limitations) and figure asset(s) under `research/assets/` in `RivRetrieve/verification-evidence`, cross-linked from `research/il-iwa-source-access.md`.
  - **Review gate (settled with maintainer):** If all automated checks pass and the 10-gauge Caravan-IL comparison shows no genuine defects or unexplained anomalies, **proceed straight through Step 6 PR review and merge** (leaving final visual inspection of the archived figures for Step 8 `#1316`). If a genuine bug or unexplained discrepancy appears, pause and report it clearly to the maintainer before merging.

### 4. Shared contracts, installed distribution, and cold-process discovery verification

- **Source-independent test suite:** Run full `pytest --logic-only` (explicitly confirming `tests/test_catalogue_lazy_pushdown.py`, `tests/test_catalogue_evidence_api.py`, all `tests/test_il_iwa_*.py`, `tests/test_boundary_probe_harness.py`, `tests/test_provider_service_policies.py`, `tests/test_documentation.py`, `tests/test_reference_contracts.py`, and `tests/test_coverage_map.py`).
- **Installed wheel & sdist verification:** Run `tests/test_packaging_carries_catalogues.py`, `tests/test_packaging_excludes_catalogue_build_inputs.py`, `tests/test_distribution_isolation.py`, and `tests/test_station_metadata_packaging.py` to confirm `il_iwa`'s packaged catalogue ships cleanly in built distributions, works offline, and excludes private/build inputs.
- **Cold-process discovery benchmark:** Run `tests/benchmarks/catalogue_discovery.py` on `port/il-iwa` and record cold-process latency, peak RSS, and zero-provenance-touch confirmation in the Step 6 verification record.
- **No `live_parsing.py` edits (settled with maintainer):** Keep `tests/benchmarks/live_parsing.py` untouched, matching the 14 other live providers not enrolled in that one-off `#1248` refactor benchmark.
- **Controlled `verify.py` certification:** Run `RivRetrieve/verification-evidence`'s `verify.py` against exact reviewed commits in both repositories covering:
  - `tests/test_catalogue_origin_certification.py` (offline `il_iwa` catalogue rebuild + verbatim `verified_public_recording` `exact_text` parity),
  - `tests/test_il_iwa_recorded_public.py`, and
  - `RivRetrieve/verification-evidence` `tests/source/test_il_iwa_catalogue.py` and `tests/source/test_il_iwa_retrieval.py`.
- **Lint & type checks:** `ruff format --check`, `ruff check`, `ty check`, and `scripts/generate_reference.py --check`.

---

## Constraints and Explicit Exclusions

- **No silent semantic promotion:** Never promote `time_zone`, `day_definition`, `vertical_reference`, `vertical_datum`, `license`, or `maxdischarge_annual_peak_stage` `statistic` from `SOURCE_SILENT` / `null` to `KNOWN` on the basis of numeric agreement with Caravan-IL.
- **Verification, not new features:** Do not alter `il_iwa` runtime implementation (`fetch.py`, `parse.py`, `series.py`, `declaration.py`, `generate_catalogue.py`) unless Step 6 uncovers a genuine defect. If a genuine defect is uncovered, surface it explicitly (and pause for maintainer direction if non-trivial).
- **Privacy & public boundaries:** Never commit raw Caravan-IL files, private HTTP bodies, or local machine paths into `RivRetrieve` source code, tests, packaged catalogues, or public GitHub issue/PR comments. Keep detailed evidence, figures, and Caravan-IL metrics in `RivRetrieve/verification-evidence`, posting only a safe summary on `#1314`.
- **Branch & issue discipline:** All `RivRetrieve/RivRetrieve` PRs target **`port/il-iwa`** (never `main`). Never close Program `#382` or modify its `CooperBigFoot` assignee. Close only `#1314` (`--reason completed`) after verified post-merge checks, and update only `il_iwa`'s line on tracker `#870`.
- **Out of scope (deferred):**
  - Step 7 ([#1315](https://github.com/RivRetrieve/RivRetrieve/issues/1315)): Authoring/finalizing narrative user documentation in `docs/providers/il_iwa.md`.
  - Step 8 ([#1316](https://github.com/RivRetrieve/RivRetrieve/issues/1316)): Aligning `port/il-iwa` with `main`, re-running affected verification, and handing off for Thiago Nascimento's manual review and final merge to `main`.

---

## Evidence of Success

1. New verification archive collection (e.g., `il_iwa-verification-2026-12-19-v1`) published and bound in `RivRetrieve/verification-evidence`, retaining genuine live far-back (`1943/1944` `LD[0]`, earliest `HG[0]`, `maxdischarge_yearlyvolume`) and multi-regime captures.
2. `tests/test_il_iwa_recorded_public.py` and `RivRetrieve/verification-evidence` `tests/source/test_il_iwa_retrieval.py` verify the new far-back/multi-regime captures and recorded `cache="refresh"` → `cache="reuse"` (0 HTTP calls) across single-product and co-acquired multi-product fetches.
3. Bounded Caravan-IL (Ver4) comparison completed across 10 reproducible randomly sampled matched gauges with `n > 0` overlapping non-null daily discharge pairs (any non-overlapping sampled gauges reported separately), with hydrograph plots and `research/il-iwa-caravan-il-comparison.md` retained in `RivRetrieve/verification-evidence` and cross-linked in `research/il-iwa-source-access.md`.
4. Full `pytest --logic-only`, installed wheel/sdist packaging suites, `test_catalogue_lazy_pushdown.py`, `test_catalogue_evidence_api.py`, `tests/benchmarks/catalogue_discovery.py`, `ruff`, `ty`, `scripts/generate_reference.py --check`, and controlled `verify.py` (including full `test_catalogue_origin_certification.py` rebuild) all pass on the reviewed commits.
5. Independent PR review approves both PRs (`RivRetrieve/RivRetrieve` -> `port/il-iwa` and `RivRetrieve/verification-evidence` -> `main`), both merge cleanly, post-merge checks pass on `port/il-iwa`, `#870` advances to `Step 6 #1314 complete; ready for Step 7 #1315`, and `#1314` is closed as `COMPLETED`.

---

## Known Risks and Open Implementation Details

- **Caravan-IL Ver4 schema & area normalization:** Exact directory layout, ID prefix convention, streamflow units (`mm/d` vs `m3/s`), rounding precision, and date range must be inspected directly from `/Users/nascimth/Documents/data/Caravan_extension_Israel_Ver4`. Area-normalization differences between Caravan-IL/HydroBASINS and `hydro_station` (`שטח היקוות`)—or inclusion/exclusion of `"משוחזרים"` (reconstructed) records—may explain scale or gap differences and must be diagnosed honestly rather than masked.
- **Transient CKAN latency/cold queries on far-back `LD[0]`/`HG[0]`:** Serial pacing (`>= 1.0 s`) has shown zero `HTTP 409` across ~150+ requests in Steps 1–4, but far-back queries can still experience transient slowness; retry before concluding missing data.
- **Worktree Python path isolation:** When running local tests in a worktree where `.venv` has an editable install pointing at another branch, ensure `PYTHONPATH=src` (or isolated venv/wheel install) resolves `port/il-iwa`'s `src/`.
- **Reversible choices left to implementation:** Exact random seed, exact overlapping multi-year Caravan-IL window, specific long-running station(s) probed for earliest `LD[0]`/`HG[0]`/`MX` reach, whether new verification captures extend `maintenance/observations/il_iwa/retrieval` or bind a sibling scope, and hydrograph figure layout (multi-panel grid vs individual PNGs).
