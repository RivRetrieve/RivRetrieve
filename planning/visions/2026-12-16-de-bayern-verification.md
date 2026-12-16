# Germany (Bavaria) LfU GKD Bayern (`de_bayern`) — Step 6: Verification

**Program:** [RivRetrieve/RivRetrieve#876](https://github.com/RivRetrieve/RivRetrieve/issues/876) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
**Effort issue:** [RivRetrieve/RivRetrieve#1224](https://github.com/RivRetrieve/RivRetrieve/issues/1224) — delivering this vision completes `#1224` (leaving `#876` open for Step 7 `#1225`).
**Target branch & merge policy:** All `RivRetrieve/RivRetrieve` PRs target **`port/de-bayern` (never `main`)** and merge via **`--merge` (never `--squash`)**. Evidence updates in `RivRetrieve/verification-evidence` target `main`.

## Outcome

Establish independent, reproducible verification evidence that `de_bayern`'s shipped public API (`rr.find`, `rr.pick`, `rr.series`, `rr.metadata`, `rr.fetch`, `rr.annotations`, persistent cache reuse) and adopted physical/identity semantics behave accurately across all 12 admitted products, deep historical reach, multi-region DST behavior, wheel packaging, lazy catalogue pushdown, cold-process discovery performance, and a live number-by-number observational comparison against the local **E-STREAMS** dataset (`DE_BY`).

This step executes [Step 6: Verification](../../docs/maintenance/provider-ports.md#6-verification) on top of Step 5 (`#1223`, merged on `port/de-bayern` at `89c23789` and `verification-evidence` `main` at `56d2f206`), replacing stale superseded `2026-12-04` leads (`#1212`/`#1217`) with fresh verified evidence produced through our delivered public API.

## Starting State & Key Repository Facts

- **`port/de-bayern` HEAD (`89c23789`, Step 5 `#1237`):**
  - `de_bayern` is registered as lazy `LiveStages` with unified `PublisherServicePolicy(service_id="de_bayern.gkd", host_origins=("https://www.gkd.bayern.de",), operations=("observations", "catalogue_capture"), recommendations=OperatingRecommendation(minimum_interval_seconds=1.0, max_in_flight=1, timeout_seconds=120.0, ...))` and 17 packaged catalogue artifacts pinned to `RivRetrieve/verification-evidence` `main` `56d2f206`.
  - `tests/test_catalogue_origin_certification.py` already rebuilds and certifies `de_bayern`'s 17 packaged artifacts offline under `verify.py --catalogue-inputs`.
  - `tests/test_packaging_carries_catalogues.py` already lists `"de_bayern"` in `_PROVENANCE_PROVIDER_IDS` (checking the 15 canonical files + `provenance.json`, though not yet asserting `station_codes.json` in the built wheel).
  - `tests/test_de_bayern_public.py` tests the public API against synthetic HTML stubs, whereas all **26 other live built-in providers** in `BUILTIN_PROVIDER_IDS` (`27` `LiveStages` including `de_bayern`, plus `3` `BulkStore`) already have `@pytest.mark.recorded` replay tests (`11` using `tests/test_<provider>_recorded_public.py`, e.g., `tests/test_it_arpae_recorded_public.py` and `tests/test_ee_est_recorded_public.py`), leaving `de_bayern` as the only live built-in provider without `@pytest.mark.recorded` public-API replay tests.
- **Evidence repo baseline (`RivRetrieve/verification-evidence` `main` at `56d2f206`):**
  - Holds 6 audited `de_bayern` collections (`de_bayern-access-2026-12-04-v1`, `de_bayern-access-2026-12-04-v2`, `de_bayern-catalogue-2026-12-04-v1`, `de_bayern-catalogue-native-2026-12-05-v1`, `de_bayern-retrieval-2026-12-04-v1`, `de_bayern-series-meaning-2026-12-07-v1`, plus preserved legacy `de_bayern-catalogue-native-2026-12-04-v1`) covering `77 / 77` audited retrieval captures across all 12 admitted products.
  - Contains stale leads from the superseded `2026-12-04` single-PR run (`#1212`/`#1217`):
    - `research/de-bayern-camels-comparison.md` and `research/assets/de-bayern-camels-de-comparison.png` — run via internal modules on superseded `2026-12-04` code and still claiming empty tables produce `OutcomeStatus.UNRESOLVED` (the delivered Step 4–5 contract is `OutcomeStatus.EMPTY`).
    - `acceptance/2026-12-04-de-bayern-verification/` — cites superseded revision `81689d1d` and superseded `de_bayern-catalogue-native-2026-12-04-v1`.
- **Live GKD Bayern WAF status (`2026-12-16`):** A single polite read-only `GET` to `https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/muenchen-16005701/jahreswerte/tabelle?beginn=01.06.2024&ende=02.06.2024` returned `HTTP 200` (`37,732 B`) with a valid `<table class="tblsort">` and real discharge observations, confirming the `2026-12-07` F5 BIG-IP WAF block has cleared.
- **Local E-STREAMS dataset (`DE_BY`):**
  - Station metadata: `/Users/nascimth/Documents/data/EStreams/streamflow_gauges/estreams_gauging_stations.csv`
  - Time-series CSVs: `/Users/nascimth/Documents/data/EStreams/time_series_csv/estreams_timeseries_DEBY*.csv`
  - Direct inspection confirmed **`494`** exact 1-to-1 `gauge_id` matches with `de_bayern`'s `529` admitted daily discharge stations (`gauge_provider == "DE_BY"`, date span `1900-01-01` to `2023-08-19`; earliest matched gauge `24022003` *Schweinfurt Neuer Hafen* on *Main* from `1900-01-01`).
  - **Privacy hygiene:** Never copy local `/Users/...` filesystem paths into committed `RivRetrieve` code, catalogue artifacts, GitHub issues/PRs, or `verification-evidence` reports.

## Settled Decisions & Scope

### 1. Live WAF Requirement & Bounded Live Verification Batch (`de_bayern-verification-2026-12-16-v1`)

- **Hard gate:** Live WAF clearance is required to complete `#1224`. Run all live requests strictly through polite serial pacing (`>= 1.0 s`, `max_in_flight=1`, zero `robots.txt`-disallowed URLs). If GKD Bayern's F5 BIG-IP WAF returns `Request Rejected` during Step 6 execution, stop immediately with **zero** bypass attempts and report `#1224` as blocked.
- Capture and archive the following bounded live batch in a new `RivRetrieve/verification-evidence` collection `de_bayern-verification-2026-12-16-v1` (bodies + full HTTP receipts, zero deletion of prior collections):
  1. **Live E-STREAMS (`DE_BY`) 10-gauge comparison:**
     - Draw a reproducible random sample (explicit fixed seed, never selecting for agreement) of `10` gauges from the `494` exact-matched `DE_BY` stations that have E-STREAMS CSV observations overlapping a bounded multi-year window (e.g., `2018-01-01..2022-12-31`, one 5-year daily chunk per gauge = `10` live `rr.fetch()` calls).
     - Retrieve daily mean discharge (`discharge_daily_mean`) through RivRetrieve's public `rr.fetch()` API (capturing exact HTTP responses + receipts alongside `rr.fetch()` execution so the identical live responses are archived and replayable).
     - Verify E-STREAMS version and `q_mean` units explicitly from the local E-STREAMS metadata/documentation before comparing; apply explicit unit conversion if needed, and never filter, shift, or fit values to force agreement.
     - **Strict `n > 0` rule:** Every gauge counted toward the 10-gauge comparison must compare actual non-null numeric observations from `rr.fetch()` against actual non-null E-STREAMS values on aligned dates (`n > 0` overlapping pairs). Report any matched gauge returning no data or zero overlap separately rather than counting it in the compared sample.
     - Compute per-gauge metrics (`n`, Pearson `r`, MAE, RMSE, bias, max `|dQ|`, and gap alignment), generate multi-panel hydrograph comparison figures with explicit units and preserved gaps, and investigate any notable discrepancies (such as post-E-STREAMS rating-curve revisions or rounding differences).
  2. **Deep historical reach near earliest published date:**
     - Run a live `rr.fetch()` against the earliest matched E-STREAMS Bavarian station near its claimed record start (`24022003` *Schweinfurt Neuer Hafen* on *Main*, `1900-01-01..1904-12-31`, retrying transient cold-query failures before concluding data is absent) and archive the capture, complementing our already-retained `1901–1905` Kempten `11402001` daily Q (`1,826` rows) and `1980` Kempten sub-daily Q (`192` rows) captures. If live probing (after retry) reveals GKD's `/jahreswerte/tabelle` for `24022003` starts later than `1900-01-01`, record that truthfully and verify `EMPTY` or the actual earliest valued window rather than assuming `1900–1904` rows exist.
     - Note whether GKD Bayern exposes any older lower-frequency manual product beyond `/jahreswerte/tabelle` (documenting it as an open scope question if observed).
  3. **Step 4's two deferred low-risk live wire checks:**
     - One live 32-calendar-day (`start_extension=timedelta(days=1)` on a 31-day chunk, e.g. `2024-05-31..2024-07-01`) sub-daily `/messwerte/tabelle` capture confirming untruncated row delivery across a full chunk.
     - One live reversed/invalid date-parameter probe (e.g., `beginn=10.06.2024&ende=01.06.2024`) documenting GKD Bayern's raw HTML error behavior (which `DeBayernRequestPlanner` never generates).

### 2. Recorded Public-API Verification Suite in `RivRetrieve` (`tests/test_de_bayern_recorded_public.py`)

Follow the standard peer-provider convention (`tests/test_it_arpae_recorded_public.py`, `tests/test_ee_est_recorded_public.py`):

- Add `tests/test_de_bayern_recorded_public.py` marked `@pytest.mark.recorded("maintenance/observations/de_bayern/retrieval")` replaying genuine retained captures end to end through `rr.find`, `rr.pick(..., series_id=[...])`, `rr.fetch`, `rr.series`, and `rr.annotations`, checking exact request URL + query parameters, identities (`series_id`, `facts_id`, `published_id`), timestamps, canonical units/values, and annotations together:
  - **All 12 admitted products** across multiple stations (`discharge_daily_{mean,max,min}`, `discharge_subdaily`, `stage_daily_{mean,max,min}`, `stage_subdaily`, `temperature_daily_{mean,max,min}`, `temperature_subdaily`), including co-fetched daily single-GET sharing and `stage` `cm → m` conversion with preserved per-station `vertical_datum`.
  - **Persistent cache reuse** (`cache="reuse"`): verify a second `rr.fetch` on genuine retained captures issues zero extra transport calls and preserves identical `series_id`, `facts_id`, values, and `de_bayern.series` annotations.
  - **Deep historical reach** (live `24022003` *Schweinfurt Neuer Hafen* `1900–1904` capture — asserting valued rows or `EMPTY` according to what GKD actually returns — plus retained `1901–1905` Kempten daily Q and `1980` Kempten sub-daily Q).
  - **32-calendar-day sub-daily chunk continuity** using the newly captured 32-day live capture (confirming untruncated rows and `start_extension` clipping).
  - **Multi-region DST transitions** (spring-forward `01:45 → 04:00` jump and autumn-fallback `92` rows, verbatim `OutcomeStatus.SUCCESS`, `coverage="interval"`, zero synthetic DST warnings).
  - **`"--"` published nulls** (`value=None` preserved on daily `1966` max/min and sub-daily water temperature) and **negative stage** (`-53 cm → -0.53 m` on `10039802`).
  - **Affirmative `EMPTY` vs. WAF `FAILED`:** empty `<table class="tblsort">` (`1850`) → `OutcomeStatus.EMPTY` with zero issues; genuine retained F5 WAF `Request Rejected` body (`error-missing-station-99999999`, whose receipt records HTTP `406`, replayed under HTTP `200` as in `tests/source/test_de_bayern_retrieval.py`) → `OutcomeStatus.FAILED` with `source.unsupported_structure`.

### 3. Packaging, Pushdown, Benchmark, and Controlled `verify.py` Certification

- Extend `tests/test_packaging_carries_catalogues.py` to also assert `"station_codes.json" in packaged_names` for `de_bayern` in the built wheel, and run `tests/test_packaging_carries_catalogues.py` cleanly without network access.
- Run and verify `tests/test_catalogue_lazy_pushdown.py` (confirming `de_bayern` obeys lazy declaration and columnar pushdown contracts).
- Run `tests/benchmarks/catalogue_discovery.py` and record cold-process latency, peak RSS, and zero-provenance-touch verification (including `de_bayern` in the all-provider workloads) in Section 10 of `research/de-bayern-source-access.md`.
- Run the two standard controlled `verify.py` passes against clean committed checkouts (`RivRetrieve` SHA `C`, `verification-evidence` `main` SHA `A`) so all `de_bayern` public, private-source, and origin-certification suites pass without pulling unrelated providers:
  1. **`controlled-public-summary.json`:** `tests/test_de_bayern_recorded_public.py tests/test_de_bayern_public.py tests/test_de_bayern_retrieval.py tests/test_de_bayern_catalogue.py tests/test_de_bayern_series.py` (unfiltered by `-k` so every test in `test_de_bayern_public.py` and `test_de_bayern_recorded_public.py` executes; triggers `private-source-tests` for `tests/source/test_de_bayern_retrieval.py`).
  2. **`controlled-origin-public-summary.json`:** `tests/test_catalogue_origin_certification.py -k de_bayern` with `--catalogue-inputs --reviewed-declaration-sha <C>` (triggers `private-source-tests` for `tests/source/test_de_bayern_catalogue.py`).

### 4. Non-Circular Sequencing & `RivRetrieve/verification-evidence` Reconciliation

To avoid circular SHA pinning between `verification-evidence`, `RivRetrieve`, and `acceptance/` summaries:

1. **`verification-evidence` PR 1 → `main` (establishes verified archive SHA `A`):**
   - Publish `de_bayern-verification-2026-12-16-v1` (live captures + E-STREAMS comparison outputs/figures), register it in `inventory/collections.json`, bind its live retrieval captures under a distinct subdirectory of `maintenance/observations/de_bayern/retrieval/` (e.g., `step6_web`, avoiding collision with `access_web` and `verification_web`) in `archive/test_bindings.py`, and update `tests/test_de_bayern_catalogue_evidence.py` (`ALL_COLLECTIONS` / `BOUND_COLLECTIONS`).
   - Update `tests/source/test_de_bayern_retrieval.py` to also audit receipts and HTML structures for all new captures in `de_bayern-verification-2026-12-16-v1`.
   - Author `research/de-bayern-estreams-comparison.md` and `research/assets/de-bayern-estreams-comparison.png` documenting the E-STREAMS version, `494`-gauge cohort reconciliation, reproducible 10-gauge sample, per-gauge metrics, hydrograph plots, discrepancies, and historical-reach findings.
   - Reconcile the stale `2026-12-04` `research/de-bayern-camels-comparison.md` lead: clearly mark it superseded by `research/de-bayern-estreams-comparison.md` and flag/correct its inaccurate `OutcomeStatus.UNRESOLVED` empty-table claim (keeping all archived collections intact).
   - Append **Section 10** to `research/de-bayern-source-access.md` (free of em-dashes `\u2014` and spaced double-hyphens ` -- `) summarizing all Step 6 live captures, E-STREAMS comparison results, historical reach, 32-day/malformed-date findings, wheel/pushdown/benchmark results, and remaining limitations.
   - Independently review and merge this PR to `main` (establishing archive SHA `A`).
2. **`RivRetrieve` PR → `port/de-bayern` (establishes verified code SHA `C`):**
   - Add `tests/test_de_bayern_recorded_public.py`, the wheel `station_codes.json` assertion in `tests/test_packaging_carries_catalogues.py`, and any explicit bug fix only if live verification uncovered one (if `de_bayern` catalogue code/origins changed, re-certify the packaged catalogue against `A`).
   - Run both controlled `verify.py` passes (Section 3) at `(C, A)`, plus wheel packaging, lazy pushdown, discovery benchmark, `generate_reference.py --check`, `ruff`, `ty`, and `pytest --logic-only`.
   - Independently review and merge to `port/de-bayern` via `--merge`.
3. **`verification-evidence` follow-up acceptance PR → `main`:**
   - Commit `acceptance/2026-12-16-de-bayern-verification/` (`README.md`, `controlled-public-summary.json`, `controlled-origin-public-summary.json`) pinning the exact verified `(C, A)` SHAs from Step 2 (leaving `acceptance/2026-12-04-de-bayern-verification/` intact as historical record). Independently review and merge to `main`.

## Explicit Exclusions (Deferred to Steps 7–8)

- **No new provider features or silent behavior changes:** Step 6 verifies delivered behavior; only fix a genuine bug if live verification uncovers one, surfacing it plainly in the PR and research record.
- **No full user documentation (`docs/providers/de_bayern.md`):** End-user guide, worked examples, and caveats belong to **Step 7 (`#1225`)**.
- **No merge to `main`:** Final alignment and merge of `port/de-bayern` to `main` belong to **Step 8**.
- **No `CAMELS-DE` download or re-run:** Local **E-STREAMS** (`DE_BY`) is the agreed Step 6 observational benchmark.

## Externally Observable Evidence of Success

1. `de_bayern-verification-2026-12-16-v1` published via `archive intake` / `archive publish` and merged to `RivRetrieve/verification-evidence` `main` (archive SHA `A`) alongside `research/de-bayern-estreams-comparison.md` + figure, reconciled `research/de-bayern-camels-comparison.md`, Section 10 of `research/de-bayern-source-access.md`, updated `tests/test_de_bayern_catalogue_evidence.py`, and updated `tests/source/test_de_bayern_retrieval.py`, independently reviewed (`APPROVE`).
2. `tests/test_de_bayern_recorded_public.py` covers all 12 admitted products, cache reuse, deep historical reach (`24022003` live probe + `1901–1905` + `1980`), 32-day sub-daily capture, DST, `--` nulls, negative stage, and `EMPTY`/WAF `FAILED`, passing both controlled `verify.py` passes (`controlled-public-summary.json` and `controlled-origin-public-summary.json`) at `(C, A)` across all `de_bayern` collections. Clean up temporary `verify.py` scratch directories after inspecting results.
3. `tests/test_packaging_carries_catalogues.py` (including wheel `station_codes.json` assertion for `de_bayern`), `tests/test_catalogue_lazy_pushdown.py`, `tests/benchmarks/catalogue_discovery.py`, `scripts/generate_reference.py --check`, `ruff check`, `ty check src`, and full `pytest --logic-only` pass cleanly.
4. Independent code review approves the `RivRetrieve/RivRetrieve` PR targeting `port/de-bayern`, merged via `--merge` with neutral issue references, followed by the `acceptance/2026-12-16-de-bayern-verification/` PR merged to `RivRetrieve/verification-evidence` `main` pinning `(C, A)` (`#1224` closed `COMPLETED` upon verified target delivery; `#876` remains open; tracker `#870` updated).

## Material Risks & Guardrails

- **WAF recurrence during live batch:** Keep live requests strictly serial (`>= 1.0 s`) and minimal (~13 total live GETs: 10 E-STREAMS gauges + 1 historical `1900` probe + 1 32-day sub-daily probe + 1 malformed-date probe). If WAF triggers, halt immediately with zero bypass attempts and report `#1224` blocked.
- **E-STREAMS unit / revision differences:** Verify E-STREAMS `q_mean` units from its official metadata before computing metrics; preserve discrepancies truthfully (post-2023 LfU rating-curve revisions or rounding differences) without adjusting or filtering observations.
- **Clean-checkout requirement for `verify.py`:** Always run `verify.py` against clean committed checkouts (`python -B`, no `.venv`/`__pycache__`) and remove multi-GB scratch outputs afterwards.
