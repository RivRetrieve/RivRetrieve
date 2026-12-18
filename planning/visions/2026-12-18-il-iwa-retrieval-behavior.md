# Israel Water Authority (`il_iwa`) — Step 4: Retrieval Behavior

- **Effort issue:** [RivRetrieve/RivRetrieve#1312](https://github.com/RivRetrieve/RivRetrieve/issues/1312) — **implementing and verifying this vision completes `#1312`** (publishing this vision alone leaves `#1312` open).
- **Parent Program:** [RivRetrieve/RivRetrieve#382](https://github.com/RivRetrieve/RivRetrieve/issues/382) (do **not** close `#382` or modify its assignee).
- **Target branches:** **`port/il-iwa`** (**never `main`**) for `RivRetrieve/RivRetrieve`, and `main` for `RivRetrieve/verification-evidence`.
- **Workflow reference:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#4-retrieval-behavior) (Step 4 of 8; Step 8 `#1316` remains the manual-review stop gate).

---

## 1. Desired Outcome and Why It Matters

Deliver an empirically grounded, tested observation retrieval stack (`config.py`, `fetch.py`, `parse.py`) for all five admitted Israel Water Authority (`il_iwa`) products on `port/il-iwa`, backed by a bounded Step 4 live retrieval probe campaign archived in `RivRetrieve/verification-evidence`, without silently losing rows, misclassifying failures as empty answers, or freezing unpublished future years as permanently empty in the local store.

Keep `src/rivretrieve/_internal/providers/il_iwa/declaration.py` registered as **`CatalogueOnly()`** during `#1312`. Public `LiveStages` activation, `provider.json` capability updates, and end-to-end public `rr.fetch` integration belong to Step 5 (`#1313`).

---

## 2. Established Baseline from Steps 1–3

Steps 1 (`#1309`), 2 (`#1310`), and 3 (`#1311`) are merged on `port/il-iwa` (commit `eac658fb`) and `RivRetrieve/verification-evidence` (`main`, commit `11e7b8a`):

- **Access route & pacing:** Anonymous HTTPS JSON via `https://data.gov.il/api/3/action/` (`package_show`, `datastore_search`), relying on RivRetrieve's engine `User-Agent` (providers must not set a custom `User-Agent` header; `transport.py` injects `TRANSPORT_POLICY.user_agent`). Conservative operating recommendation on `il_iwa.data_gov_il`: `minimum_interval_seconds=1.0`, `max_in_flight=1`. Direct `e.data.gov.il` CSV downloads and `data.gov.il` HTML pages return CloudFront `HTTP 403`; `datastore_search_sql` returns HTML `404` on `FROM` queries. Zero `HTTP 409` responses were observed across 120+ serial requests in Steps 1–3.
- **No shared-engine changes required:** `request_policy.py` already supports per-service `retryable_status_codes` (default `{408, 429, 500, 502, 503, 504}`), and `request_planning.py` provides `SourceRequestPlanner`, `PlannedLookup`, `BatchSelector`, and `BatchPaginationSpec`.
- **Five admitted products (`series.py`, `SOURCE_NAMESPACE = "il_iwa.data_gov_il"`, `variant = None`, `Admission(status="supported", factor=1.0, offset=0.0)`):**
  1. `level_discharge_daily_discharge` (`level_discharge`, 8 period resources `עד 1960` through `2020 ואילך`, `180` available stations): daily mean discharge (`P1D`, `mean`, `ClippingAxis.CALENDAR_DATE`). Resource `LD[1]` (`1960 עד 1980`, `0cffea1d-3213-4345-9dcc-0bd97820f3b7`) uses alternate Hebrew headers `נפח יומי (מטר קוב)` and `ספיקה יומית ממוצעת (מטר קוב/שניה)`; the other 7 resources use `מ''ק` and `מ''ק/שניה`. `UNIT_CODE_DEFINITIONS` already exposes `"מטר קוב/שניה"` → `"m3/s"`.
  2. `hidrograph_event_discharge` (`195` available stations) & `hidrograph_event_stage` (`182` available stations) (`hidrograph`, 4 period resources `עד סוף שנה הידרולוגית 1999/2000` through `משנה הידרולוגית 2019/2020 ואילך`): irregular instantaneous breakpoints (`frequency=SOURCE_SILENT`, `statistic="instantaneous"`, `temporal_support="instantaneous"`, `timestamp_anchor="measurement_time"`, `ClippingAxis.SOURCE_TIMESTAMP`). Segment boundaries (`סיום קטע` / `התחלת קטע` sharing a timestamp) can genuinely disagree in both `Q` and `H` and must be preserved verbatim. Single busy stations (e.g., `18131`) reach ~30k rows inside `HG[3]`.
  3. `maxdischarge_annual_peak_discharge` (`247` available stations) & `maxdischarge_annual_peak_stage` (`220` available stations) (`maxdischarge_yearlyvolume`, 1 resource `fe88ac88-8c30-4b33-9ea8-ea6a050e0951`, `7,564` rows total): hydrological-year annual peak discharge (`P1Y`, `max`, `timestamp_anchor="start"`) and concurrent stage (`P1Y`, `statistic=SOURCE_SILENT`, `timestamp_anchor="start"`), `ClippingAxis.SOURCE_TIMESTAMP`. Rows anchor to `YYYY-10-01 00:00:00` derived from `שנה הידרולוגית` so all `365` undated dry-year `Q == 0` rows remain intact.
- **Three observation `AnnotationSchema`s (`annotations.py`):** `il_iwa.level_discharge`, `il_iwa.hidrograph`, and `il_iwa.maxdischarge_yearlyvolume`, sharing one `HYDROLOGICAL_YEAR_FIELD` (`hydrological_year`, `String`).
- **Temporal & vertical invariants:** `time_zone`, `day_definition`, `vertical_reference`, and `vertical_datum` remain explicitly `EvidenceState.SOURCE_SILENT` (Step 3 confirmed non-DST timestamp `24/03/2023 02:35:00` on `30131`, `-212.85 m` stage on `31198`, exact `00:00–24:00` trapezoidal volume agreement, and `0` cross-resource boundary overlaps).
- **Single private research record:** Continue updating `RivRetrieve/verification-evidence`'s `research/il-iwa-source-access.md` rather than starting a second document.

---

## 3. Settled Step 4 Decisions

### 3.1 Dynamic `package_show` Resource Discovery & Hydrological-Year Routing
- Run one deduplicated `PlannedLookup` (`GET https://data.gov.il/api/3/action/package_show?id=<package>`) per requested package per fetch transaction (following `at_ehyd/fetch.py`'s `PlannedLookup(..., resolve_payload=...)` pattern, with `emit_payload=True`, `window_in_identity=False`).
- Dynamically inspect every resource with `datastore_active == True` in `result.resources` and parse its Hebrew period bounds:
  - `level_discharge`: closed periods (`עד YYYY`, `YYYY עד YYYY`) and open-ended latest period (`YYYY ואילך`), mapping each period to its exact hydrological-year interval (e.g., `2015 עד 2020` covers up through `2019/2020` ending `2020-09-30 23:59:59.999999`; `2020 ואילך` starts at `2020/2021` on `2020-10-01 00:00:00`, verified with zero overlap in Step 3; confirm earlier decade boundaries in Step 4 probes so no boundary hydrological year is ever missed or misrouted).
  - `hidrograph`: `עד סוף שנה הידרולוגית YYYY/YYYY`, `משנה הידרולוגית YYYY/YYYY ועד YYYY/YYYY`, and `משנה הידרולוגית YYYY/YYYY ואילך`.
  - `maxdischarge_yearlyvolume`: single active DataStore resource (fail closed if `0` or `>1` unexpected active DataStore resources appear).
- **Fail closed on unrecognized resource structure:** If `package_show` returns an unrecognized Hebrew period label on a `datastore_active == True` resource, or lacks any active DataStore resource, emit a structured `OutcomeStatus.FAILED` with `source.unsupported_structure` rather than silently skipping the resource.
- **No `series_id` coupling:** `il_iwa`'s `series_id` is fixed in `series.py` strictly from `("il_iwa", station_id, "il_iwa.data_gov_il", native_id)`. `package_show` resolves only routing coordinates (`resource_id` and closed/open period bounds), so offline catalogue, local store, and live responses always share identical `series_id` values even if IWA splits `2020 ואילך` or replaces a resource UUID.

### 3.2 Request Granularity, Multi-Product Sharing, and Multi-Station Batching
- **Shared multi-product decoding within a package:** Co-requested discharge and stage products on `hidrograph` (`hidrograph_event_discharge` + `hidrograph_event_stage`) and `maxdischarge_yearlyvolume` (`maxdischarge_annual_peak_discharge` + `maxdischarge_annual_peak_stage`) share one `datastore_search` request chain decoded once per page (no duplicate network calls for Q and H). Because `request_planning.py` skips `PlannedObservationRequest.interpret_group` when `pagination` is set, paginated requests run shared single-decode parsing inside `BatchPaginationSpec.step_chain`, delegating to the same shared decode helper exposed as `parse_group` for `SharedParseProvider` / single-page replay.
- **Probe CKAN JSON array `filters` before choosing batching vs. per-station:**
  - In the bounded Step 4 live probes, verify whether `data.gov.il` CKAN `datastore_search` supports JSON array values inside `filters` for both stations (`{"זיהוי תחנה": [2105, 30131]}`) and hydrological years (`{"שנה הידרולוגית": ["2022/2023", "2023/2024"]}`), and verify exact pagination/`total` behavior on array-filtered requests.
  - **If array `filters` are supported:** Pack lightweight multi-station requests on `maxdischarge_yearlyvolume` and bounded-window `level_discharge` using `BatchSelector` with conservative row budgets (analogous to `fr_hubeau/fetch.py`), while keeping high-volume `hidrograph` **per-station** (filtered to overlapping hydrological years when array `filters` work, or queried per overlapping resource).
  - **If array `filters` are rejected or unreliable:** Fall back cleanly to per-station `datastore_search` chains across all three packages (still sharing Q + H via single-decode parsing and routing only overlapping period resources).

### 3.3 Window Declaration, Config, Pagination, and Completeness
- Declare `WindowDeclaration(WindowGranularity("none"), WindowRenderingVocabulary.NONE, StopConvention.INCLUSIVE, fetch_padding=timedelta(0))` on all five products (valid because `il_iwa` operates strictly on native wall-clock/calendar dates with `time_zone=SOURCE_SILENT`; omitting `fetch_padding=timedelta(0)` triggers the engine's default ±2-day padding, which would spill Oct 1 / Sep 30 queries into adjacent hydrological years and resources). Configure `ProviderConfig(zone=ZoneValue("unknown"), ...)` with per-product `semantics` matching Step 3 (`UnknownTemporalSupport()` for `level_discharge_daily_discharge` and `maxdischarge_*`, `Instant()` for `hidrograph_*`). The planner inspects `need.fetch_window` directly to select overlapping hydrological years (`YYYY/YYYY+1`, Oct 1 – Sep 30) and period resources without shifting caller bounds, while the shared engine clips returned observations to `RequestedWindow` using each product's `ClippingAxis`.
- Paginate `datastore_search` through `BatchPaginationSpec` (`sort=_id asc`, deterministic `limit` and `offset`, cycle detection via `on_cycle`, completeness verification against CKAN's `result.total` when `total_was_estimated` is false or until `len(records) < limit`, and default `PaginationStopPolicy.SANITIZE_AND_UNRESOLVED` so stopped, cyclic, or truncated chains never emit partial rows as complete).
- **Consolidated multi-page emission for `coverage="observations"`:** Because `driver/contributions.py` and `store/accumulation.py` forbid overlapping observation keys across separate `coverage="observations"` outcomes in the same acquisition (and a `hidrograph` segment-boundary duplicate timestamp can straddle a page boundary on `HG[3]`), paginated `coverage="observations"` chains must accumulate decoded page rows/annotations in `BatchPaginationSpec`'s `chain_state`, emit empty `ParsedSeries` on intermediate pages (keeping `page_interpreted=True`), and emit **one consolidated `ParsedSeries` and single `coverage="observations"` outcome** on the terminal page.
- Use module-level specs or frozen dataclass handlers (never per-request closures) so `SourceRequestPlanner` deduplication value-equality invariants hold.

### 3.4 Hybrid Coverage, Disjoint Windows, and Local-Store Caching Semantics
- **Closed historical period resources** (`level_discharge` resources with an explicit upper bound, currently `LD[0..6]` through `2019/2020`, and `hidrograph` resources with an explicit upper bound, currently `HG[0..2]` through `2018/2019`):
  - Clamp `outcome.window` and `InventorySnapshot.window` to the intersection of the requested window and that resource's contiguous microsecond-closed hydrological-year span (`YYYY-10-01 00:00:00` through `(YYYY+1)-09-30 23:59:59.999999`, so adjacent resources stitch seamlessly at 1 µs in `driver/reuse.py`).
  - Emit `coverage="interval"`, `InventoryCompleteness.COMPLETE`, and per-resource `member_facts=((series_id, (active_facts_id,)),)` (so `LD[1]`'s alternate `מטר קוב/שניה` `facts_id` and `LD[0,2..7]`'s `מ''ק/שניה` `facts_id` are tracked truthfully for offline `cache="reuse"`), recording genuine empty periods as `OutcomeStatus.EMPTY`.
- **Open-ended latest resources** (`LD[7]` `2020 ואילך`, `HG[3]` `2019/2020 ואילך`, and single-resource `maxdischarge_yearlyvolume`):
  - Clamp `outcome.window` and `InventorySnapshot.window` to `[max(requested_start, resource_lower_bound), requested_end]` so open-ended outcomes are strictly **disjoint** from closed historical resources (preventing an `UNRESOLVED` open-ended outcome from stripping valid closed-resource rows or downgrading closed-resource `COMPLETE` inventories in multi-resource queries).
  - Emit `coverage="observations"` (with explicit `observation_keys`) and `InventoryCompleteness.INCOMPLETE` so returned observations cache cleanly in the local store while unpublished future hydrological years (`2024/2025+`) remain re-fetchable rather than frozen as permanently empty.
  - When an open-ended resource returns `records == []` (`0` rows, `0` unmeasured slots), emit `OutcomeStatus.UNRESOLVED` over its clamped disjoint window; when it returns only `null`-value rows (`0` finite measured rows, `>0` unmeasured annotation slots), emit `OutcomeStatus.EMPTY` with `coverage="observations"` and `InventoryCompleteness.INCOMPLETE` so unmeasured annotations are preserved without freezing interval coverage.

### 3.5 Columnar Parsing, Unmeasured Annotation Slots, `LD[1]` Headers, and Outcome Classification
- **Columnar Polars parsing (`parse.py`):** Build observation frames via `build_native_frame` / `build_rows_frame` with empty-input short-circuits and parallel typed column lists (no row-wise `list[dict]` frame construction), calling `reuse_known_series` so catalogue fact IDs are preserved. Inspect CKAN `result.fields` even when `records == []` to validate required columns and distinguish `LD[1]` vs. standard `level_discharge` headers on empty responses.
- **Unmeasured annotation slots:** Keep `ObservationResult.data` strictly finite measured values, and emit published `null`-value rows as unmeasured observation annotation slots via `ObservationAnnotationTable.from_slot_rows` (`measured=False`, `measurement_indices=None`) across all three schemas (`il_iwa.level_discharge`, `il_iwa.hidrograph`, `il_iwa.maxdischarge_yearlyvolume`), preserving published null-day rows, null-stage segment-boundary qualifiers, and null-discharge annual-peak rows/notes without altering `ObservationResult.data`.
- **Segment boundaries & `maxdischarge` anchoring:** Preserve `hidrograph` segment-boundary duplicate timestamps verbatim (`סיום קטע` / `התחלת קטע`). Anchor `maxdischarge_yearlyvolume` rows to `YYYY-10-01 00:00:00` derived from `שנה הידרולוגית` (`DD/MM/YYYY` / `HH:MM:SS` kept verbatim in `peak_date` / `peak_time` annotations).
- **`LD[1]` (`1960 עד 1980`) alternate Hebrew headers:** Parse `ספיקה יומית ממוצעת (מטר קוב/שניה)` and `נפח יומי (מטר קוב)` alongside the standard `מ''ק/שניה` / `מ''ק` columns, exposing a **separate** helper in `series.py` (e.g., `level_discharge_ld1_physical_facts()`) backed by `UNIT_CODE_DEFINITIONS["מטר קוב/שניה"]` → `"m3/s"` under the same `series_id`. Keep existing `physical_facts(spec)` and `build_source_descriptions(...)` outputs unchanged so Step 3 `CATALOGUE_BUILD_DECLARATIONS` parity stays green without recertifying the catalogue in Step 4.
- **Empty vs. failure classification:**
  - Valid HTTP `200` `success == True` with `records == []` → `OutcomeStatus.EMPTY` (on closed interval-covered resources) or `OutcomeStatus.UNRESOLVED` (on open-ended observation-only resources, clamped disjoint from closed resources); valid HTTP `200` `success == True` with only `null`-value rows → `OutcomeStatus.EMPTY` (preserving unmeasured annotation slots, `coverage="interval"` / `COMPLETE` on closed resources vs. `coverage="observations"` / `INCOMPLETE` on open-ended resources).
  - HTTP non-`200` (including CloudFront `403`), `success != True`, malformed JSON, missing required columns in `result.fields`, unrecognized period labels, or unparseable dates/numbers → `OutcomeStatus.FAILED` with `source.unsupported_structure` (or transport failure issue), isolated per request chain so sibling stations/resources remain intact.
- **Retry & rate-limit behavior:** Reuse shared transport retry (`retryable_status_codes = {408, 429, 500, 502, 503, 504}`). Add `409` to `il_iwa.data_gov_il` only if empirically observed as a transient retryable error in Step 4 probes. (Update `validate_station_id` in `series.py` to require `clean.isascii() and clean.isdigit()`.)

---

## 4. Bounded Step 4 Empirical Probe Campaign (`RivRetrieve/verification-evidence`)

Run a bounded, polite serial live probe campaign against `https://data.gov.il/api/3/action/` (`>= 1.25 s` spacing, `User-Agent: RivRetrieve`), archive it via `archive intake` + `archive publish` as `il_iwa-retrieval-2026-12-18-v1`, register it in `inventory/collections.json` and `archive/test_bindings.py`, verify byte-identical via independent `archive fetch`, and append a verified Step 4 section to `research/il-iwa-source-access.md`.

Probes must settle and retain concrete witnesses for:
1. **CKAN JSON array `filters`:** Multi-station filter (`{"זיהוי תחנה": [2105, 30131]}` on `maxdischarge_yearlyvolume` and `{"זיהוי תחנה הידרומטרית": [2105, 30131]}` on `LD[7]`) and multi-hydrological-year filter (`{"שנה הידרולוגית": ["2021/2022", "2022/2023"]}` on `LD[7]` and `HG[3]`).
2. **Exact `level_discharge` decade-boundary ownership:** Verify which resource owns boundary hydrological years across `LD[0..6]` (e.g., `1959/1960` vs `1960/1961`, `1979/1980` vs `1980/1981`, `1989/1990` vs `1990/1991`, `2014/2015` vs `2015/2016`) so Hebrew `YYYY עד YYYY` routing never drops or double-queries a boundary year.
3. **Multi-page `limit`/`offset` pagination (`sort=_id asc`):** Two consecutive pages on a high-volume station (`18131` in `HG[3]`, `29,925` rows) verifying exact `total`, `total_was_estimated`, `_links.next`, non-overlapping `_id` progression, and safe page size.
4. **Empty & error responses:** Out-of-range future hydrological year (e.g., `2025/2026` on `LD[7]` and `HG[3]`), non-existent station ID (`999999999`), and invalid `resource_id` / malformed filter response (confirming HTTP status code and CKAN JSON error envelope).
5. **Transient `HTTP 409` / pacing observation:** Record status codes and elapsed timings across all Step 4 probes.

---

## 5. Scope Boundaries and Explicit Exclusions

- **In scope for `#1312`:** Bounded Step 4 live probes & archive registration (`il_iwa-retrieval-2026-12-18-v1`), `research/il-iwa-source-access.md` Step 4 section, `src/rivretrieve/_internal/providers/il_iwa/{config,fetch,parse}.py` (plus minor `series.py` `LD[1]` facts helper and `isascii()` tightening), synthetic unit & assembled internal driver/store tests (`tests/test_il_iwa_retrieval.py`), and private recorded replay tests in `RivRetrieve/verification-evidence`.
- **Explicitly out of scope (deferred to later Efforts):**
  - **Step 5 (`#1313`):** Wiring `LiveStages(stages_loader=...)` in `declaration.py`, adding `"observations"`/`"lookup"` to `service_policies` and updating `provider.json` (`bulk_observations`), and public `rr.fetch(...)` integration.
  - **Steps 6–8 (`#1314`–`#1316`):** Live observation verification against independent oracles, final provider documentation/benchmarks, and manual maintainer review into `main`.
- **Hard invariants:**
  - Every `RivRetrieve/RivRetrieve` PR targets **`port/il-iwa`**, never `main`.
  - Never import raw HTTP clients (`httpx`, `urllib`, `requests`) inside provider retrieval code (`TID251` lint boundary); use RivRetrieve's `TransportRequest` / `SourceRequestPlanner`.
  - Never commit raw retained capture bodies, receipts, or local machine paths into `RivRetrieve`, public PRs, or public issues.
  - Never include `Closes`/`Fixes`/`Resolves` keywords in PR titles, bodies, commit messages, or merge payloads; close `#1312` explicitly only after post-merge verification on target branches.

---

## 6. Externally Observable Evidence of Success

1. **Private evidence (`RivRetrieve/verification-evidence`, merged to `main`):**
   - `il_iwa-retrieval-2026-12-18-v1` published, registered in `inventory/collections.json` and `archive/test_bindings.py` (`archive validate` passes), and independently verified byte-identical via `archive fetch`.
   - `research/il-iwa-source-access.md` updated with verified Step 4 probe results (array `filters` behavior, decade-boundary ownership, pagination, empty/error envelopes, pacing/status counts).
   - Private source replay test(s) verify `config.py`, `fetch.py`, and `parse.py` against retained Step 1/3/4 captures without network access.
2. **Public retrieval implementation (`RivRetrieve/RivRetrieve`, merged to `port/il-iwa`):**
   - `src/rivretrieve/_internal/providers/il_iwa/{config,fetch,parse}.py` implemented with `declaration.py` still `CatalogueOnly()`.
   - Synthetic unit and assembled internal driver/store tests (`tests/test_il_iwa_retrieval.py`) verify:
     - Deduplicated `package_show` `PlannedLookup`, Hebrew period routing, and fail-closed behavior on unrecognized resource names.
     - Shared Q + H `parse_group` decoding (and `BatchSelector` multi-station packing if Step 4 probes confirm array `filters`).
     - Multi-page `BatchPaginationSpec` progression, cycle detection, and `SANITIZE_AND_UNRESOLVED` on mid-chain failure or truncation.
     - Hybrid coverage (`interval` on closed historical resources with offline `cache="reuse"`, `observations` on open-ended latest resources & `maxdischarge_yearlyvolume` keeping post-2024 tails re-fetchable).
     - Unmeasured annotation slots (`from_slot_rows`) for published nulls, verbatim segment-boundary duplicate timestamps, `LD[1]` `מטר קוב/שניה` header parsing under the same `series_id`, `maxdischarge` `YYYY-10-01` anchoring, and empty-vs-failure isolation.
   - Controlled `verify.py` passes on the Step 4 private replay cohort + `pytest --logic-only` (all applicable suites), `ruff check` (including `TID251`), `ruff format --check`, and `ty check src/rivretrieve/_internal/providers/il_iwa` pass cleanly.
3. **Review, tracking, and handoff:**
   - Independent review approves both PRs before merge; CI is green with `closingIssuesReferences: []`.
   - Tracking issue `#870` updated (`Step 4 #1312 complete; ready for Step 5 #1313`), safe public handoff posted on `#1312`, `#1312` closed as `COMPLETED`, disposable worktrees removed, and `port/il-iwa` checkout fast-forwarded cleanly for `grill-me 1313`.

---

## 7. Material Uncertainties Carried into Step 4 Probes

- **CKAN JSON array `filters` support on `data.gov.il`:** Standard CKAN DataStore supports list-valued `filters` (`IN (...)`), but `data.gov.il`'s WAF/proxy must be probed live before committing to `BatchSelector` multi-station and multi-hydrological-year filtering (with a clean fallback to per-station queries already specified).
- **Exact `level_discharge` decade-boundary resource ownership:** `LD[6]` (`2015 עד 2020`) vs `LD[7]` (`2020 ואילך`) was verified in Step 3 (`2019/2020` in `LD[6]`, `2020/2021` in `LD[7]`); earlier `YYYY עד YYYY` transitions (`1960`, `1980`, `1990`, `2000`, `2010`, `2015`) must be verified empirically in Step 4 so the Hebrew period parser has zero off-by-one hydrological-year errors.
- **Page size (`limit`) and row budget:** Optimal `limit` (e.g., `10_000` vs `32_000`) and conservative `BatchSelector` row budget will be set from Step 4 live probe response sizes and latency timings.
