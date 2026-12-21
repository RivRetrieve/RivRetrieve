# `es_cedex` Verification

Associated issue: [RivRetrieve/RivRetrieve#1456](https://github.com/RivRetrieve/RivRetrieve/issues/1456) (Program [RivRetrieve/RivRetrieve#341](https://github.com/RivRetrieve/RivRetrieve/issues/341)).

Implementing this vision completes issue `#1456` once all shared-contract, distribution, benchmark, live-download, retained-witness, and observational-comparison checks pass, the maintainer approves the 10 comparison hydrographs at the visual review gate, the verification record and assets are merged into `RivRetrieve/verification-evidence` (`main`), the test additions are merged into `RivRetrieve/RivRetrieve` (`port/es-cedex`), and `#1456` is reconciled. Program `#341` remains `OPEN`, tracker `#870` remains `- [ ] 🚧`, and Steps 7–8 (`#1457`, `#1458`) remain open.

## Goal and Context

Steps 1–5 (`#1451`–`#1455`) delivered the Spain MITECO & CEDEX *Anuario de Aforos* (`es_cedex`) provider on `port/es-cedex` (HEAD `5e93be58` after PR `#1507`) with companion evidence on `RivRetrieve/verification-evidence` `main` (`603f11ba` after PR `#277`):

- **Packaged catalogue & series:** Format v4 catalogue covering `1,508` river stations across 10 Spanish demarcations (`EPSG:25830` → `EPSG:4326` from `xetrs89`/`yetrs89`, `1,428` `caudal` daily discharge series in `m³/s`, `1,404` `altura` daily stage series in `m`, `0` orphans).
- **Bulk store integration:** Lazy revision-12 `BulkStore` (`src/rivretrieve/_internal/providers/es_cedex/{declaration,config,discovery,series,annotations,bulk}.py`) downloading 20 per-basin CSVs (`10` `estaf.csv` + `10` `afliq.csv`, `~460.7 MB`) over host-scoped `tls_ciphers="DEFAULT:AES256-GCM-SHA384"` on `https://ceh.cedex.es`, compiling `ValueState.PUBLISHED_VALUE` and `ValueState.PUBLISHED_BLANK` (`value = None`) rows while omitting absent dates, carrying `source_vintage = None` and `es_cedex.series` (`AnnotationScope.SERIES`: `anuario_edition`, `observ1`, `comentario`), with `ES_CEDEX_REQUIRED_FREE_BYTES = 2_500_000_000`.
- **Retained 2026-12-20 archive collections (`RivRetrieve/verification-evidence`):** `es_cedex-access-2026-12-20-v1`, `es_cedex-catalogue-2026-12-20-v1` (10 `estaf.csv`), `es_cedex-afliq-2026-12-20-v1` (10 `afliq.csv`), and `es_cedex-catalogue-native-2026-12-20-v1`.

Step 6 verifies the complete integration end to end against genuine live and retained source evidence following [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#6-verification), [`docs/maintenance/testing.md`](../../docs/maintenance/testing.md), and [`docs/maintenance/evidence.md`](../../docs/maintenance/evidence.md).

## Repository Facts Learned During Discovery

- **Already enrolled on `port/es-cedex`:** `es_cedex` is enrolled in `tests/test_catalogue_origin_certification.py` (all-provider rebuild and `verified_public_recording` `exact_text` parity), `tests/test_catalogue_lazy_pushdown.py`, `tests/test_catalogue_evidence.py`, `tests/test_catalogue_descriptor.py`, `tests/test_discovery.py`, `tests/test_internal_catalogue_origins.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_station_metadata_packaging.py`, `tests/test_station_metadata_areas.py`, and controlled `verify.py --catalogue-inputs`.
- **Shared-contract and bulk-test gaps on `port/es-cedex`:**
  - `es_cedex` is not yet enrolled in `tests/test_package.py`, `tests/test_missing_bulk_outcomes.py`, `tests/test_bulk_catalogue_unknown_anchors.py`, `tests/test_boundary_probe_harness.py` (which currently fails on `port/es-cedex` `5e93be58` because `es_cedex` is in `BUILTIN_PROVIDER_IDS` with `BulkStore` — this is an existing enrollment gap, not a new regression), or `tests/store/test_shared_publication.py` (`test_public_download_owns_transfer_compile_and_workspace`).
  - `tests/test_es_cedex_bulk.py` currently has 3 broad tests (covering basic existing-base-target refusal and sequential partial cleanup) compared with `tests/test_cl_dga_bulk.py` (11 focused tests additionally covering symlink and pre-existing per-artifact target refusal, concurrent download ordering and concurrent partial cleanup, compile-time `free_space_probe` / `InsufficientPreparationSpaceError`, single-pass `file_sha256` hashing, source-column dispositions, and multi-batch unsorted spill replay with abandoned SQLite cleanup).
  - `tests/test_bulk_catalogue_unknown_anchors.py` currently calls `generate_catalogue.build_products()`, whereas `es_cedex/generate_catalogue.py` defines `_build_products()` (and is revision-pinned in `catalogue/provenance.json`).
- **Live download not yet run end to end:** Step 4 probed live discovery (`31/31` `HTTP 200`) and Step 5 smoke-compiled the full 10-basin corpus (`34,963,180` rows, `153.46 MB` store) from retained CSVs, but a full live `rr.download("es_cedex")` through the public API has not yet been executed.
- **Observational benchmark (`E-STREAMS`, `ES_CEDEX`):** The maintainer holds a local copy of **E-STREAMS** (do Nascimento et al., 2024) containing `1,440` `ES_CEDEX` gauges (`ES000001`–`ES001440`, matching exact CEDEX `indroea` codes in `gauge_id`, sourced from CEDEX *Anuario de Aforos 2019–2020*, daily discharge in `m³/s` spanning `1912-01-01` to `2019-09-30`, plus `lat`, `lon`, `elevation`, `area_official`, `area_estreams`, `start_date`, `end_date`). E-STREAMS `ES_CEDEX` is non-redistributable (`license_redistribution: '-'`) and does not include stage (`altura`).

## Settled Decisions and Deliverables

### 1. Fresh Live `rr.download("es_cedex")` and Cache Audit

- Run one fresh live `rr.download("es_cedex")` into a temporary local cache directory outside both repositories (`RIVRETRIEVE_CACHE_DIR`), verifying `>= 2.5 GB` free space beforehand.
- Run `rr.audit_cache("es_cedex")` and verify store integrity, row/series/artifact counts, `source_vintage = None`, and `es_cedex.series` annotations.
- Compare the 20 live-downloaded CSV SHA-256 digests and sizes against the retained 2026-12-20 archive collections (`es_cedex-catalogue-2026-12-20-v1` and `es_cedex-afliq-2026-12-20-v1`), recording exact parity or any upstream byte/edition drift.
- Drive all E-STREAMS comparison and historical-reach queries strictly through RivRetrieve's public API (`rr.find`, `rr.pick`, `rr.fetch`) against this live-downloaded store. Delete the temporary store outside Git once verification and review conclude.

### 2. E-STREAMS (`ES_CEDEX`) Cohort Reconciliation, 10-Basin Comparison, Historical Reach, and Availability-Gain Report

- **Local benchmark access:** Use the maintainer's local E-STREAMS dataset (ask the maintainer for the local path if not provided in the implementing session). Read it strictly as local private working input; never commit raw E-STREAMS files or record any local filesystem path in either repository, PRs, visions, or public issues.
- **Full-cohort reconciliation (`1,440` vs `1,508`):** Account for every `ES_CEDEX` gauge in E-STREAMS against `es_cedex`'s `1,508`-station packaged catalogue — exact `indroea` matches, unmatched gauges on both sides, coordinate distances, and `suprest` vs `area_official` differences.
- **Basin-stratified 10-gauge daily comparison (`m³/s`):**
  - Draw a reproducible random sample of **10 gauges — 1 per demarcation across all 10 Spanish basins** — using a fixed seed (never selecting for agreement).
  - Every counted gauge must compare actual numeric daily discharge against actual numeric daily discharge on aligned calendar dates (`n > 0` overlapping non-null pairs). Any sampled gauge with zero overlapping non-null pairs or missing observations must be reported separately rather than counted toward the 10 compared gauges.
  - Join on calendar date (`YYYY-MM-DD`) in native `m³/s` (explicit unit conversion factor `1.0`) with gaps preserved. Never filter, shift, or fit values to force agreement.
  - Investigate any meaningful discrepancies directly against genuine `afliq.csv` rows to distinguish RivRetrieve parser/compiler defects from genuine CEDEX historical revisions between the 2019–2020 and 2021–2022 editions.
- **Historical reach verification:** Explicitly verify public-API `rr.fetch` retrieval near earliest-available historical depth (`1912-01-01`, earliest `1911–1912` hydrological year) on long-running station(s), as well as end-of-edition coverage (`2022-09-30`), rather than probing only the E-STREAMS overlap window.
- **Maintainer personal availability-gain summary (conversation-only output):** Alongside the hydrographs, compute and report directly in conversation (not committed to public `RivRetrieve` files or public issues) how availability changes from E-STREAMS `ES_CEDEX` (2019–2020) to `es_cedex` (2021–2022):
  - Net station gains/losses (new stations, matched stations, E-STREAMS-only stations; discharge vs stage-only vs empty).
  - Net added non-null daily discharge observations (including end-date extension from `2019-09-30` to `2022-09-30` and any historical backfills or removals), overall and per demarcation.
  - Newly accessible daily stage (`altura`) station and observation counts (absent from E-STREAMS).
- **Mandatory maintainer visual review gate:**
  - Generate clear paired hydrographs covering all 10 sampled basins (overview + zoomed/detailed panels with explicit `NaN` gap preservation, following the `research/assets/cl-dga-*.png` / `pl-imgw-*.png` / `it-piemonte-*.png` precedent).
  - **Pause and present the hydrographs, per-gauge metrics/discrepancy findings, and the personal availability-gain summary to the maintainer for explicit visual sign-off** before finalizing the `RivRetrieve/verification-evidence` PR and closing `#1456`.

### 3. Stratified 10-Basin Retained-CSV Witness Replay and Evidence Retention (`RivRetrieve/verification-evidence` → `main`)

- Because E-STREAMS covers discharge (`caudal`) only, add a source-verification test in `RivRetrieve/verification-evidence` (e.g. `tests/source/test_es_cedex_verification.py`, wired into `verify.py`'s `PRIVATE_TESTS` and `tests/test_verify.py` — for instance inside the existing `"es_cedex"` cohort triggered by `"maintenance/catalogue/es_cedex/official"`, which already binds all 10 retained `estaf.csv` and all 10 retained `afliq.csv` in `archive/test_bindings.py`, with any supporting helper under `verification/es_cedex/`) that verifies compiled `es_cedex` `rr.fetch` outputs against independently read raw semicolon-separated rows from the retained 2026-12-20 `estaf.csv` and `afliq.csv` files across **all 10 demarcations**.
- The stratified replay must check identities, timestamps, values, states, and annotations together, covering:
  - Daily discharge (`caudal`, `m³/s`) and daily stage (`altura`, `m`), including zero discharge, high/peak discharge, and negative stage.
  - Published empty cells (`ValueState.PUBLISHED_BLANK` → `value = None`) versus omitted absent calendar dates.
  - Earliest-available `1912-01-01` (`1911–1912` hydrological year) rows and `2022-09-30` end-of-edition rows.
  - `es_cedex.series` (`AnnotationScope.SERIES`) fields (`anuario_edition`, `observ1`, `comentario`, including hydrological-day notes where present).
- Retain the comparison write-up in `research/es-cedex-estreams-comparison.md` (cross-linked from `research/es-cedex-source-access.md`) and approved figure PNG(s) in `research/assets/`, documenting dataset provenance, live download date and SHA-256 parity check, tested `RivRetrieve` commit SHA, cohort reconciliation, seed and stratified sample, per-gauge metrics, discrepancy analysis, historical-reach results, visual review approval date, and limitations.
- Update `research/es-cedex-source-access.md` with the Step 6 verification summary (shared tests, wheel/sdist checks, cold-process discovery benchmark metrics, controlled `verify.py` outcomes, live download parity, and cross-link to the E-STREAMS comparison).

### 4. Shared Contract Enrollment, Bulk Test Parity, Distribution Checks, Benchmark, and Controlled `verify.py` (`RivRetrieve` → `port/es-cedex`)

- Enroll `es_cedex` in:
  - `tests/test_package.py` (`expected_station_products`, `provider_ids`, `expected_provider_terms`)
  - `tests/test_missing_bulk_outcomes.py`
  - `tests/test_bulk_catalogue_unknown_anchors.py` (adapt the test itself to resolve `build_products` or `_build_products` so `es_cedex/generate_catalogue.py` and `catalogue/provenance.json` remain untouched)
  - `tests/test_boundary_probe_harness.py`
  - `tests/store/test_shared_publication.py` (`test_public_download_owns_transfer_compile_and_workspace`)
- Expand `tests/test_es_cedex_bulk.py` toward `tests/test_cl_dga_bulk.py` parity:
  - Single-pass artifact hashing (`file_sha256` called once per artifact — 20 calls — without double-hashing)
  - Compile-time disk-space preflight rejection (`free_space_probe` / `InsufficientPreparationSpaceError` with `ES_CEDEX_REQUIRED_FREE_BYTES`)
  - Refusal of symlink and pre-existing per-artifact (`<dest>-<basin>-*.csv`) download targets
  - Concurrent download ordering preservation and concurrent partial cleanup on failure
  - Source-column dispositions and compile-request validation
  - Multi-batch unsorted spill replay and abandoned SQLite handle cleanup
- Run and record:
  - Source-independent suite (`pytest --logic-only`) and `ruff check`
  - Installed wheel and sdist-wheel distribution checks (`tests/test_distribution_isolation.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_packaging_excludes_catalogue_build_inputs.py`, `tests/test_station_metadata_packaging.py`)
  - Lazy declaration imports and columnar pushdown (`tests/test_catalogue_lazy_pushdown.py`)
  - Cold-process discovery latency and memory (`tests/benchmarks/catalogue_discovery.py`)
  - Controlled `verify.py --catalogue-inputs` (which runs the `es_cedex` `PRIVATE_TESTS` cohort, including `tests/source/test_es_cedex_catalogue.py` and the new `tests/source/test_es_cedex_verification.py`) against the reviewed Step 6 `RivRetrieve` commit and merged `verification-evidence` `main` (zero skips on requested checks).

## Scope Boundaries and Constraints

- **Target branches:** All `RivRetrieve/RivRetrieve` PRs target **`port/es-cedex`** (never `main`); `RivRetrieve/verification-evidence` PRs target **`main`**.
- **No silent runtime mutations:** Do not modify `es_cedex` runtime code or packaged catalogue artifacts unless verification uncovers a genuine defect. If a defect is found, surface it clearly alongside the hydrographs and resolve or track it explicitly (updating `catalogue/provenance.json` only if runtime/catalogue code genuinely changes).
- **No semantic promotion from benchmark agreement:** Do not promote any `unknown` or `SOURCE_SILENT` physical facts (`temporal_support`, `day_definition`, `timestamp_anchor`, `time_zone`, and for `altura`, `vertical_reference` and `vertical_datum`; plus `label_time = None`) to `known` on the basis of E-STREAMS numeric agreement (`statistic = "mean"` is already certified `KNOWN` from Step 3).
- **Privacy and disclosure:** Never commit raw E-STREAMS files, compiled bulk stores, private source recordings, or local filesystem paths to either repository, PRs, visions, or public issues.
- **Explicit exclusions:** Do not author Step 7 user documentation (`docs/providers/es_cedex.md`, `#1457`), do not perform Step 8 `main` alignment/final review (`#1458`), do not close Program `#341`, and do not tick `- [x]` in tracker `#870` (keep `- [ ] 🚧`, updating only the status text once `#1456` closes).

## Evidence of Success

- Live `rr.download("es_cedex")` completes cleanly, passes `rr.audit_cache("es_cedex")`, and its 20 artifact digests are compared against the 2026-12-20 retained archive.
- All `1,440` E-STREAMS `ES_CEDEX` stations are reconciled against the `1,508`-station catalogue; 10 basin-stratified gauges (1 per demarcation, each with `n > 0` overlapping non-null daily `m³/s` pairs) are compared honestly with discrepancies diagnosed against genuine `afliq.csv` rows, historical reach verified back to `1912-01-01` (`1911–1912` hydrological year), and the availability-gain summary delivered in conversation.
- Maintainer explicitly approves the 10 comparison hydrographs at the visual review gate.
- `RivRetrieve/verification-evidence` (`main`) retains `tests/source/test_es_cedex_verification.py` (passing across all 10 basins), `research/es-cedex-estreams-comparison.md`, `research/assets/es-cedex-estreams-*.png`, and the Step 6 section in `research/es-cedex-source-access.md`.
- `RivRetrieve/RivRetrieve` (`port/es-cedex`) passes `pytest --logic-only`, `ruff check`, wheel/sdist distribution isolation checks, `test_catalogue_lazy_pushdown.py`, `catalogue_discovery.py` benchmark, and controlled `verify.py` (with zero skips on requested checks) after enrolling `es_cedex` in the shared contract tests and expanding `tests/test_es_cedex_bulk.py`.
- `#1456` is closed as `COMPLETED` with a safe public handoff summary pointing to Step 7 (`#1457`).

## Known Risks and Open Implementation Details

- **2019–2020 vs 2021–2022 edition drift:** E-STREAMS captured the 2019–2020 CEDEX *Anuario* (`end_date = 2019-09-30`), whereas `es_cedex` downloads the current 2021–2022 edition (`2022-09-30`). Genuine CEDEX historical revisions or station additions/retirements between editions may produce localized differences and must be verified against raw `afliq.csv` rows before attributing cause.
- **Live portal availability / upstream rollover:** `ceh.cedex.es` can occasionally reset connections or roll over to a newer edition; if live SHA-256 digests differ from 2026-12-20, diagnose and record the exact diff rather than assuming parity.
- **Pre-existing unrelated skip in `verification-evidence`:** `tests/test_si_arso_catalogue_evidence.py` may require `openpyxl` locally; report any unrelated environment skip transparently rather than conflating it with `es_cedex` results.
- **Reversible choices left to implementation:** Fixed random seed for the 10-basin draw, zoom-window dates, hydrograph panel layout (e.g. 10-panel overview plus detailed zoom sheets), and helper module layout under `verification/es_cedex/`.
