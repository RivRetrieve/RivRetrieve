# Germany (Baden-Württemberg) LUBW (`de_bw`) — Step 6: Verification

- **Associated issue:** [RivRetrieve/RivRetrieve#1690](https://github.com/RivRetrieve/RivRetrieve/issues/1690) (*Germany (Baden-Württemberg) port: 6. Verification*). Delivering and verifying the outcomes below on `port/de-bw` and `RivRetrieve/verification-evidence` `main` completes `#1690`.
- **Program context:** Part of [RivRetrieve/RivRetrieve#884](https://github.com/RivRetrieve/RivRetrieve/issues/884) (tracked in [RivRetrieve/RivRetrieve#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)). `#884` stays open and `#870` stays `- [ ] 🚧` after Step 6 completes.
- **Target branches:**
  - `RivRetrieve/RivRetrieve`: **`port/de-bw`** (never `main`; base commit `214f3403e837e74ba8d209ba29d81ea80bdc1dbb` after Step 5 PR `#1757`).
  - `RivRetrieve/verification-evidence`: **`main`** (at `fa49cf406cde93bcc8f3121fe75f04fe2712bca6` or newer).
- **Prior completed visions (on `port/de-bw`):**
  - Step 1 (`#1685`): [`planning/visions/2026-12-30-de-bw-source-scope-and-access.md`](2026-12-30-de-bw-source-scope-and-access.md)
  - Step 2 (`#1686`): [`planning/visions/2026-12-30-de-bw-station-catalogue-and-metadata.md`](2026-12-30-de-bw-station-catalogue-and-metadata.md)
  - Step 3 (`#1687`): [`planning/visions/2026-12-30-de-bw-series-identity-and-physical-meaning.md`](2026-12-30-de-bw-series-identity-and-physical-meaning.md)
  - Step 4 (`#1688`): [`planning/visions/2026-12-30-de-bw-retrieval-behavior.md`](2026-12-30-de-bw-retrieval-behavior.md)
  - Step 5 (`#1689`): [`planning/visions/2026-12-30-de-bw-provider-integration.md`](2026-12-30-de-bw-provider-integration.md)

## Objective

Complete **Step 6: Verification** per [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#6-verification), [`docs/maintenance/testing.md`](../../docs/maintenance/testing.md), and [`docs/maintenance/evidence.md`](../../docs/maintenance/evidence.md) for the live-wired `de_bw` (LUBW UDO 4.0) provider. Certify both code behavior and adopted source meanings with genuine retained evidence across:

1. **Public and private recorded-replay certification** against genuine retained LUBW UDO 4.0 HTTP captures covering all four products, Step 4 boundary probes, all parsing/caching edge cases, and multi-decade historical reach (`1922` on `105` *Kirchen-Hausen*).
2. **Reproducible observational benchmark comparison** against the Baden-Württemberg (`DE_BW`) subset of the local **E-STREAMS** dataset (`/Users/nascimth/Documents/data/EStreams`), fetched end-to-end through RivRetrieve's public `rr.fetch(...)` API without shifting, filtering, or fitting, with genuine live captures archived in a new private Step 6 verification collection.
3. **Catalogue origin, station-metadata, packaging, isolation, and cold-process discovery sign-off**, executed under controlled `verify.py --catalogue-inputs` and documented in the private verification record.

## Repository facts established before Step 6

- **`de_bw` live state on `port/de-bw` (`214f3403`):**
  - `255` admitted river gauges (`253` with `EPSG:4326` coordinates; `8` `(Add.)` stations including `76167` *Bleibach-WKA (Add.)*; `3` Bodensee lake-level gauges excluded), `4` products (`daily_discharge`, `daily_stage`, `15min_discharge`, `15min_stage`), `1,020` `station_products`, Format v4 catalogue with `provenance.json` and `station_metadata.parquet`.
  - `de_bw/plugin.py` exposes lazy `LiveStages(stages_loader=_load_stages)` and `_UDO_POLICY` (`service_id="de_bw.udo"`, `host_origins=("https://umweltdaten.lubw.baden-wuerttemberg.de",)`, `operations=("observations", "catalogue_capture")`, `minimum_interval_seconds=1.0`, `max_in_flight=1`, `timeout_seconds=60.0`).
  - `time_zone`, `day_definition`, `temporal_support`, `timestamp_anchor`, and stage `vertical_reference` / `vertical_datum` remain `SOURCE_SILENT` (`rows["time_zone"] == "unknown"`, `rr.to_utc()` refuses with `FatalContractError`).
  - `provider.json` records `license = null` and verbatim UIS citation (`UIS-Nutzungsvereinbarung`), so `rr.fetch(...)` emits the expected `info` issue `provenance.license_not_established`.
- **Existing retained collections in `RivRetrieve/verification-evidence` (`main`):**
  - `de_bw-access-2026-12-30-v1` (release `504050491`): full `1922–2026` daily `Q`/`W` and 15-min `Q`/`W` on `105` *Kirchen-Hausen*, daily `Q` plus empty `HTTP 200` daily `W` and 15-min `Q` on `76167` *Bleibach-WKA (Add.)*, empty unknown station `999999`, terms/robots/workbook captures.
  - `de_bw-catalogue-native-2026-12-30-v1` (release `504118571`): Format v4 `native.parquet`.
  - `de_bw-series-meaning-2026-12-30-v1` (release `504280250`): multi-station witnesses for `3329` *Konstanz / Rhein* and `76191` *Hauenstein / Rhein* (`>= 1,000 m³/s` without thousands dots, `-999` sentinels), `1137` *Lontal / Lone* (daily & 15-min valid negative stages, `"- 0,..."`, leading-space strings), `76170` *Calmbach-Mitte / Große Enz* (`-999` sentinels, `33` non-sentinel negative discharge values, leading-space strings), and CSV/intraday-mutation witnesses on `105`.
  - `de_bw-retrieval-2026-12-30-v1` (release `504501964`): bound at `maintenance/observations/de_bw/retrieval/web`; retains all 5 Step 4 boundary probes (`HTTP 400` bad station alpha, wire-identical `HTTP 200` `values: []` on `parameter-id=99` and unknown `999999` 15-min `Q`, ignored `filter.jahr=2026` returning full `1922–2026` history on `105`, and repeated `filter.messstellen-id=105&filter.messstellen-id=3329` honoring only `105`).
  - `verify.py` currently runs `"de_bw": ("de_bw", ("test_de_bw_catalogue.py", "test_de_bw_series_meaning.py"))` on `maintenance/catalogue/de_bw/official`, and does **not** yet have a `de_bw_retrieval` private cohort or public `tests/test_de_bw_recorded_public.py`.
- **Local E-STREAMS `DE_BW` benchmark dataset (`/Users/nascimth/Documents/data/EStreams`):**
  - `streamflow_gauges/estreams_gauging_stations.csv` contains **`227` `gauge_provider == "DE_BW"` basins** (`DEBW0167..DEBW0393`, `time_series_csv/estreams_timeseries_DEBW*.csv`, `streamflow/estreams_timeseries_streamflow_v02.csv`), sourced from `https://udo.lubw.baden-wuerttemberg.de/public/` (last access `2023-12-12`, temporal span `1909-04-01` to `2023-10-10`), publishing daily mean discharge `q_mean` (`m3/s`, identical canonical unit to `daily_discharge`).
  - `E-STREAMS` stores `"<Station> <Gewässer>"` in `gauge_name` (not numeric `Messstellennummer`) plus `(lat, lon)`. Preliminary reconciliation of the `227` basins against `de_bw`'s `255` packaged stations matched `225` within `< 250 m` across `224` unique `de_bw` stations (including `DEBW0328` ↔ `105` *Kirchen-Hausen / Donau* at `2.1 m`, `1922-11-01..2023-10-10`, plus `1` duplicate station match to inspect) and `2` exact-name gauges `~550 m` away (`DEBW0234` *Rottweil / Neckar* at `562.3 m` and `DEBW0269` *Oppenweiler / Murr* at `542.2 m`); full 1:1 reconciliation is required in Section 1.

## Settled Step 6 Requirements

### 1. Reproducible E-STREAMS `DE_BW` Benchmark Comparison & Historical Depth Check

- **Full cohort reconciliation:** Reconcile all `227` `E-STREAMS` `DE_BW` basins against `de_bw`'s `255` packaged stations by exact normalized `<station_name> <water_body_name>` and coordinate distance, explicitly verifying 1:1 uniqueness (inspecting and reporting any duplicate station match, missing coordinate, or >`250 m` coordinate offset transparently rather than silently dropping gauges).
- **Reproducible 10-gauge random sample:**
  - From the confident 1:1 matched `DE_BW` gauges with non-null `E-STREAMS` observations in **`2013-01-01..2022-12-31`** (10 full calendar years prior to E-STREAMS's `2023-10-10` end date), draw a reproducible, non-cherry-picked random sample of **`10` gauges** (for example `random.Random(20261231)`).
  - Retrieve all `10` sampled gauges live end-to-end through RivRetrieve's public `rr.find` / `rr.pick` / `rr.fetch(..., cache="reuse")` API using `de_bw.udo`'s polite `1.0 s` / `max_in_flight=1` pacing, and capture the genuine raw LUBW UDO HTTP responses (and receipts) for retention in `de_bw-verification-2026-12-31-v1`.
  - Compare `daily_discharge` (`m3/s`) number-by-number against `E-STREAMS` `q_mean` (`m3/s`) over `2013-01-01..2022-12-31` **without shifting, filtering, or fitting**. Require `n > 0` overlapping non-null daily pairs per counted gauge (any matched gauge with zero overlap must be reported separately as unavailable/non-overlapping, not counted toward the 10-gauge sample).
  - Report per-gauge overlap count `n`, exact/near-exact agreement (`< 1e-4` and `<= 0.01 m3/s`), bias, MAE, RMSE, max `|dQ|`, and Pearson `r`, plus lag `-1 / 0 / +1` alignment verification.
  - Plot multi-panel hydrographs comparing `rr.fetch()` vs `E-STREAMS` with preserved gaps and save to `research/assets/de-bw-estreams-comparison.png` in `RivRetrieve/verification-evidence`.
- **Historical reach verification (`1922` and per-gauge earliest available dates):**
  - Verify genuine multi-decade historical retrieval near claimed station depth: confirm earliest-available non-null date on each of the 10 sampled gauges (UDO `tagesmittelwert` returns full history in one `GET`), and explicitly verify retrieval back to **`1922-11-01`** on `105` (*Kirchen-Hausen / Donau*, `DEBW0328`) against both the retained genuine recording and E-STREAMS's `1922` record (`streamflow/estreams_timeseries_streamflow_v02.csv`).
- **Transparent upstream discrepancy policy:**
  - Investigate any meaningful divergence between LUBW UDO and E-STREAMS (e.g., post-2023 rating-curve revisions, rounding, or provisional vs finalized rows) transparently in the report.
  - Note clearly that E-STREAMS covers daily discharge only (`q_mean`); daily stage, 15-min stage, and 15-min discharge are independently certified against genuine retained LUBW captures.
  - Do **not** promote any `SOURCE_SILENT` physical fact (`time_zone`, `day_definition`, `temporal_support`, `timestamp_anchor`, stage `vertical_reference`/`vertical_datum`) on the basis of benchmark agreement.

### 2. Private Step 6 Verification Collection & `RivRetrieve/verification-evidence` Certification (`main`)

- **New private collection (`de_bw-verification-2026-12-31-v1`):**
  - Stage, validate, and publish the genuine LUBW UDO HTTP captures for the 10 reproducibly sampled E-STREAMS `DE_BW` gauges (daily `Q`) via `archive` CLI to GitHub Releases on `RivRetrieve/verification-evidence`, register in `inventory/collections.json`, run `archive validate`, verify exact SHA-256 byte parity via `archive fetch`, and immediately delete local staging directories (`capture`, `prepared`, `fetched`, `published`).
- **Test bindings (`archive/test_bindings.py`):**
  - Keep `maintenance/observations/de_bw/retrieval` bound to `de_bw-retrieval-2026-12-30-v1` (`web/`) and add bindings under `maintenance/observations/de_bw/retrieval/` for the Step 1 (`de_bw-access-2026-12-30-v1`), Step 3 (`de_bw-series-meaning-2026-12-30-v1`), and Step 6 (`de_bw-verification-2026-12-31-v1`) genuine observation captures (e.g., `access_web/`, `series_web/`, `verification_web/`) so both public and private recorded-replay tests receive all genuine captures cleanly through `retained_evidence_root`.
- **Private source-certification tests & `verify.py` cohort wiring:**
  - Add `tests/source/test_de_bw_retrieval.py` (following `test_de_rlp_retrieval.py` and `test_be_hic_verification.py`) marked `@pytest.mark.governing("maintenance/observations/de_bw/retrieval")`, certifying:
    - Live `PLUGIN` declaration (`LiveStages`, `de_bw.udo` policy defaults).
    - SHA-256, byte size, and HTTP status parity across all Step 4 boundary probes (`HTTP 400` alpha station, byte-identical `HTTP 200` `values: []` probes, ignored `filter.jahr`, repeated `filter.messstellen-id`) and all 10 Step 6 genuine verification captures.
    - Replay through `de_bw` live stages (`driver.drive` / public `rr.fetch`) verifying exact row counts, null counts, earliest historical timestamps, `time_zone == "unknown"`, and `OutcomeStatus` values on genuine retained captures.
  - Wire `"de_bw_retrieval": ("de_bw", ("test_de_bw_retrieval.py",))` into `PRIVATE_TESTS` and trigger it when `"maintenance/observations/de_bw/retrieval"` is in `public_requirements` in `verify.py`, updating `tests/test_verify.py` accordingly.
  - Extend `tests/test_de_bw_catalogue_evidence.py` as needed for collection/binding coverage.
- **Private reports:**
  - Author `research/de-bw-estreams-comparison.md` (linking `research/assets/de-bw-estreams-comparison.png`) covering cohort reconciliation, 10-gauge benchmark metrics, historical-depth check (`1922` on `105` + sampled gauges), packaging/isolation test results, cold-process discovery timings, and limitations/caveats.
  - Append **Section 8 (Step 6 — Verification, E-STREAMS benchmark, and packaging/discovery sign-off)** to `research/de-bw-source-access.md`.

### 3. Public Recorded-Replay Certification (`RivRetrieve/RivRetrieve`, `port/de-bw`)

- Add `tests/test_de_bw_recorded_public.py` (following `tests/test_de_rlp_recorded_public.py`), decorated with `@pytest.mark.recorded("maintenance/observations/de_bw/retrieval")`, replaying genuine retained LUBW captures end-to-end through `rr.find` / `rr.pick` / `rr.series` / `rr.metadata` / `rr.fetch` / `rr.to_utc` with strict exact-request matching (method, URL, params, headers) and independent raw-JSON decoding (verifying timestamps, values, null slots, and units together):
  - **All 4 products on `105` (*Kirchen-Hausen*):** exact `series_id`/`facts_id` parity with catalogue, `m³/s` → `m3/s` and `cm` → `m`, `time_zone == "unknown"`, `rr.to_utc()` refusal (`FatalContractError`), expected `provenance.license_not_established` info issue, **1922 historical-depth retrieval** (`1922-11-01..1922-12-31`), historical daily `cache="reuse"` returning identical rows with **0** outbound HTTP requests, and rolling 5-day 15-min coverage outcomes (`SUCCESS` inside observed range, `UNRESOLVED` outside).
  - **Genuine multi-station edge cases:**
    - `1137` (*Lontal / Lone*): daily & 15-min stage `cm -> m`, valid negative stage readings (`-3.79 cm` → `-0.0379 m`, `-13.6 cm` → `-0.136 m`), `"- 0,..."` space-after-minus strings, and leading-space decimals.
    - `76170` (*Calmbach-Mitte / Große Enz*): `"-999"` sentinels preserved as `None` on their timestamps alongside valid non-sentinel negative discharge values (`-171 m3/s`) and leading-space strings.
    - `3329` (*Konstanz / Rhein*) or `76191` (*Hauenstein / Rhein*): `>= 1,000 m³/s` without thousands dots (`"1080"`, `"1270"`) and `"-999"` sentinels.
    - `76167` (*Bleibach-WKA (Add.)*): `(Add.)` station name preserved verbatim, non-empty `daily_discharge`, plus genuine empty `HTTP 200` `values: []` on unmeasured `daily_stage` and `15min_discharge` classifying as `OutcomeStatus.UNRESOLVED` and never caching as `EMPTY` (subsequent `cache="reuse"` re-queries).
  - **Genuine Step 6 multi-station JSON replay:** Replay genuine retained JSON captures from `de_bw-verification-2026-12-31-v1` end-to-end through `rr.fetch(..., cache="reuse")`, confirming exact timestamp/value/null parity against the raw JSON payloads and zero-HTTP historical cache reuse. (Non-JSON or planner-rejected boundary captures — specifically Step 3's CSV intraday-mutation witnesses `de-bw-series-daily-105-q-csv` / `de-bw-series-15min-105-q-csv` and Step 4's `filter.messstellen-id=abc` `HTTP 400` / `filter.jahr=2026` / repeated-station probes — remain certified in private `tests/source/test_de_bw_retrieval.py` rather than strict `rr.fetch` JSON replay.)

### 4. Catalogue, Station-Metadata, Packaging, Isolation, and Cold-Process Discovery Sign-Off

Run and verify on merged `port/de-bw` + `RivRetrieve/verification-evidence` `main`:
- **Controlled `verify.py --catalogue-inputs`** covering:
  - `tests/test_catalogue_origin_certification.py` (including `verified_public_recording` `exact_text` parity)
  - `tests/test_station_metadata_areas.py`
  - `tests/test_de_bw_recorded_public.py`
  - `de_bw` and `de_bw_retrieval` private cohorts (and `tests/source/test_station_metadata_sources.py` against `declarations/de_bw/station_metadata.json`)
  - Immediately clean all heavy ephemeral subdirectories inside the `verify.py` output directory after inspecting logs and summaries.
- **Public checks on `port/de-bw`:**
  - `docs/scripts/metadata_fields.py --check` and `scripts/generate_reference.py --check`
  - `tests/test_de_bw_public.py`, `tests/test_de_bw_retrieval.py`, `tests/test_de_bw_series.py`, `tests/test_de_bw_catalogue.py`, `tests/test_provider_service_policies.py`, `tests/test_provider_plugin_contract.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_catalogue_lazy_pushdown.py`
  - All 4 packaging and isolation suites (`--logic-only`): `tests/test_packaging_carries_catalogues.py`, `tests/test_packaging_excludes_catalogue_build_inputs.py`, `tests/test_distribution_isolation.py`, `tests/test_station_metadata_packaging.py`
  - Cold-process `tests/benchmarks/catalogue_discovery.py` plus a dedicated cold-process `de_bw` discovery timing check (`find + metadata + series`), recorded in `research/de-bw-estreams-comparison.md`.
  - `ruff check`, `ruff format --check`, and `ty check src/rivretrieve/_internal/providers/de_bw`.

## Scope Boundaries & Explicit Exclusions

- **Zero edits to `src/`** (neither shared-engine modules nor `src/rivretrieve/_internal/providers/de_bw/`) and **zero catalogue mutations** unless Step 6 uncovers a genuine RivRetrieve defect (if a genuine bug is found, fix only the proven defect within `de_bw/`, add a regression test, and document it explicitly).
- **Privacy boundary:** Keep all raw LUBW captures, receipts, E-STREAMS comparison tables/figures, and private verification artifacts strictly inside `RivRetrieve/verification-evidence` (never commit private data into `RivRetrieve/RivRetrieve` or public issue comments). The local `/Users/nascimth/Documents/data/EStreams` pointer above is for local Step 6 execution only (matching prior `de_bayern` / `nl_rws` verification visions) and must **not** be propagated into committed `RivRetrieve` code, tests, catalogue artifacts, GitHub issues/PRs, or `verification-evidence` reports.
- **Deferred to Step 7 (`#1691`):** `docs/providers/de_bw.md`, `docs/README.md`, `tests/test_de_bw_documentation.py`, and the remaining Step 7 provider-page / service-count / strict-MkDocs documentation checks.
- **Deferred to Step 8 (`#1692`):** Final review and manual merge gate into `main`.

## Deliverables & Completion Criteria

Step 6 (`#1690`) is complete when:
1. **Private verification PR (`RivRetrieve/verification-evidence` → `main`, independently reviewed & merged):** publishes `de_bw-verification-2026-12-31-v1`, updates `archive/test_bindings.py`, `verify.py` (`de_bw_retrieval` cohort), and `tests/test_verify.py`, adds `tests/source/test_de_bw_retrieval.py` (and extends `tests/test_de_bw_catalogue_evidence.py`), and adds `research/de-bw-estreams-comparison.md`, `research/assets/de-bw-estreams-comparison.png`, and Section 8 of `research/de-bw-source-access.md`.
2. **Public verification PR (`RivRetrieve/RivRetrieve` → `port/de-bw`, independently reviewed & merged):** adds `tests/test_de_bw_recorded_public.py` (with zero `src/` edits unless a genuine defect is proven).
3. **Post-merge verification on merged `port/de-bw` + `verification-evidence` `main`:** controlled `verify.py --catalogue-inputs` (including `test_de_bw_recorded_public.py`, `test_catalogue_origin_certification.py`, `test_station_metadata_areas.py`, `de_bw` + `de_bw_retrieval` private cohorts, and `test_station_metadata_sources.py`), packaging/isolation suites, metadata/reference checks, and cold-process discovery check all pass cleanly.
4. **Public handoff:** Post a concise, safe public Step 6 summary on [RivRetrieve/RivRetrieve#1690](https://github.com/RivRetrieve/RivRetrieve/issues/1690), close `#1690` (`COMPLETED`), and confirm `#884` remains open and `#870` stays `- [ ] 🚧`. Stop at Step 6 handoff; do not begin Step 7.
