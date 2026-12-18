# Israel Water Authority (`il_iwa`) — Step 5: Provider Integration

- **Effort issue:** [RivRetrieve/RivRetrieve#1313](https://github.com/RivRetrieve/RivRetrieve/issues/1313) (part of Program [RivRetrieve/RivRetrieve#382](https://github.com/RivRetrieve/RivRetrieve/issues/382), tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Completion semantics:** Implementing and verifying this vision completes `#1313` (Step 5 of 8) on **`port/il-iwa`** and leaves Program `#382` open. Publishing this vision document alone leaves `#1313` open.
- **Target branches:**
  - Public code and tests: **`port/il-iwa`** (**never `main`**; Step 8 `#1316` is the manual-review stop gate).
  - Companion private verification updates: `RivRetrieve/verification-evidence` `main`.

---

## 1. Objective & Why It Matters

Promote Israel Water Authority (`il_iwa`) from Step 2–4 `CatalogueOnly()` discovery to live `LiveStages` observation retrieval so users can discover, select, and fetch all five in-scope `il_iwa` products through RivRetrieve's standard public APIs (`rr.find`, `rr.pick`, `rr.fetch`, `rr.series`, `result.to_polars(annotations=...)`, `rr.policy("il_iwa")`, and `rr.to_utc`) without altering Step 2–4 catalogue artifacts, physical facts, or acquisition semantics.

---

## 2. Baseline Repository State

At `port/il-iwa` commit `56051749` (following Steps 1–4 `#1309`–`#1312`) and `RivRetrieve/verification-evidence` `main` commit `96b34ea`:

- **Manifest & catalogue registration already complete:**
  - `il_iwa` is enrolled in `src/rivretrieve/_internal/provider_manifest.py` (`BUILTIN_PROVIDER_IDS`), `src/rivretrieve/_internal/catalogue_origins.py`, and `src/rivretrieve/_internal/catalogues/artifact.py`.
  - Packaged format-v3 catalogue at `src/rivretrieve/_internal/providers/il_iwa/catalogue/` covers `459` `hydro_station` rows (`248` selectable across `5` products) and already sets `"bulk_observations": "none"` in `provider.json` — **no catalogue rebuild or recertification is required** in Step 5 unless a contract test uncovers a real defect.
- **Retrieval modules already implemented and verified against retained captures (`drive()` + `StoreRoot`):**
  - `src/rivretrieve/_internal/providers/il_iwa/series.py`: `PRODUCT_SPECS`, `physical_facts`, `level_discharge_ld1_physical_facts`, `source_series`, `source_series_for_facts`, `validate_station_id` (ASCII digits).
  - `src/rivretrieve/_internal/providers/il_iwa/annotations.py`: `IL_IWA_LEVEL_DISCHARGE_SCHEMA`, `IL_IWA_HIDROGRAPH_SCHEMA`, `IL_IWA_MAXDISCHARGE_SCHEMA`.
  - `src/rivretrieve/_internal/providers/il_iwa/config.py`: `ProviderConfig` (`ZoneValue("unknown")`, `Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))` on `level_discharge_daily_discharge`, `Instant()` on `hidrograph_*`, `UnknownTemporalSupport()` on `maxdischarge_*`) and zero-padded `ProductWindowDeclarations` (`fetch_padding=timedelta(0)`).
  - `src/rivretrieve/_internal/providers/il_iwa/fetch.py`: `IlIwaRequestPlanner` with `_SERVICE_ID = "il_iwa.data_gov_il"`, reading `page_size` and `batch_size` from `effective_service_policy(_SERVICE_ID)`, deduplicated `package_show` lookups, route-clamped `fetch_window` per period resource, `BatchSelector` multi-station/multi-HY CKAN array `filters`, shared Q+H `hidrograph` chains, and consolidated terminal-page `BatchPaginationSpec` (`PaginationStopPolicy.SANITIZE_AND_UNRESOLVED`).
  - `src/rivretrieve/_internal/providers/il_iwa/parse.py`: `parse`, `parse_group`, `parse_package_resources`, `resolve_package_lookup`, `decode_ckan_page`, verbatim segment-boundary preservation, unmeasured (`null`) annotation slots, closed-resource `coverage="interval"` + `COMPLETE`, and open-ended slot-bounded `coverage="interval"` + disjoint `UNRESOLVED` tails + `INCOMPLETE`.
  - `src/rivretrieve/_internal/providers/il_iwa/generate_catalogue.py`: strictly offline builder (`--input-root`); no live capture HTTP CLI exists inside `il_iwa`.
- **Dual-facts `reuse_known_series` compatibility verified:**
  - `source_series.py:reuse_known_series` matches prior facts by `_physical_fact_signature` and preserves distinct facts (`LD[1]` `מטר קוב/שניה` alongside catalogue primary `מ''ק/שניה`) under the same `series_id`. Selecting `level_discharge_daily_discharge` via `rr.find`/`rr.pick(sel, series_id=...)` and fetching across `LD[1]` and `LD[6]` admits both `facts_id`s cleanly under one `series_id`.
- **Retained evidence collections bound under `maintenance/observations/il_iwa/retrieval`:**
  - `il_iwa-access-2026-12-17-v1` (`access_web`), `il_iwa-series-meaning-2026-12-18-v1` (`series_meaning_web`), and `il_iwa-retrieval-2026-12-18-v1` (`retrieval_web`), wired to private cohort `il_iwa_retrieval` (`tests/source/test_il_iwa_retrieval.py`) in `RivRetrieve/verification-evidence/verify.py`.

---

## 3. Settled Design Decisions

### 3.1 Lazy `LiveStages` Declaration (`declaration.py`)
Update `src/rivretrieve/_internal/providers/il_iwa/declaration.py` to switch from `CatalogueOnly()` to `LiveStages(stages_loader=_load_stages)`:

- `_load_stages()` imports `config`, `window_declarations`, `IlIwaRequestPlanner`, `parse`, and `parse_group` **lazily inside the loader function** and returns a stage container class exposing:
  - `observation_source = "live"`
  - `config = _config()`
  - `window_declarations = _window_declarations()`
  - `request_planner = IlIwaRequestPlanner()`
  - `parse = staticmethod(_parse)`
  - `parse_group = staticmethod(_parse_group)`
- Module import of `il_iwa.declaration` (and discovery calls such as `rr.providers()`, `rr.find(provider="il_iwa")`, `rr.policy("il_iwa")`) **must not** eagerly import `il_iwa.config`, `il_iwa.fetch`, `il_iwa.parse`, or `il_iwa.series`.
- `required_credentials` remains `()` (anonymous public CKAN API).

### 3.2 Unified `il_iwa.data_gov_il` Service Policy (`declaration.py`) & Planner Limit Fix (`fetch.py`)
Update `_DATA_GOV_IL_POLICY` (`PublisherServicePolicy`) in `declaration.py`:

- `service_id = "il_iwa.data_gov_il"`
- `host_origins = ("https://data.gov.il",)`
- `operations = ("observations", "lookup", "catalogue_capture")` (matching `no_nve` for CKAN metadata lookup + observations + catalogue capture)
- `recommendations = OperatingRecommendation(...)`:
  - `minimum_interval_seconds = 1.0`
  - `max_in_flight = 1`
  - `timeout_seconds = 60.0`
  - `page_size = 10_000`
  - `batch_size = 25`
  - `reason = "Conservative RivRetrieve operating recommendation for data.gov.il CKAN Action API requests."`
- **No hard `*_restriction` fields:** `data.gov.il` publishes no numeric rate limit and returned `0` `HTTP 409` responses across ~150+ serial probes in Steps 1–4 (`0.3–0.8 s` per 10k-row CKAN query). Keeping all five parameters as `OperatingRecommendation` ensures they appear transparently in `rr.policy("il_iwa")` and remain caller-overridable via `RequestPolicy` / `ServicePolicyOverride`.
- **Honor `policy.batch_size` directly in `fetch.py` (`IlIwaRequestPlanner._effective_limits()`):** Replace `min(self.max_station_batch, policy.batch_size)` at `fetch.py:482–486` with `policy.batch_size` directly when set (matching `policy.page_size` and peer planners `au_bom`, `no_nve`, `usgs_nwis`), so caller overrides above `25` via `ServicePolicyOverride(batch_size=...)` are not silently clamped back to `25`.
- Keep concise `notes` documenting that `data.gov.il` publishes no numeric rate limit for `/api/3/action/` and that `e.data.gov.il` CSV downloads and portal HTML pages return CloudFront `HTTP 403` to automated HTTP clients.

### 3.3 Shared Contract Registration, Mechanical Capability Sync, & Test Updates (Public `RivRetrieve`)
1. **`tests/test_boundary_probe_harness.py`:** Register all 5 `il_iwa` `(ProviderId("il_iwa"), ProductId(...))` obligations in `test_manifest_declarations_define_every_observation_product_obligation()` (required for every `LiveStages` provider):
   - `hidrograph_event_discharge`
   - `hidrograph_event_stage`
   - `level_discharge_daily_discharge`
   - `maxdischarge_annual_peak_discharge`
   - `maxdischarge_annual_peak_stage`
2. **Mechanical live-capability sync required by shared contract tests** (matching prior Step 5 PRs `ie_opw`, `ee_est`, `nl_rws`, `dk_vanda`, `de_bayern`):
   - Regenerate `docs/_generated/reference-tables.md` (`catalogue-only` → `live`) and `docs/request-policies.md` (`observations`, `lookup`, `catalogue_capture`; `batch 25; page 10,000`) via `scripts/generate_reference.py` so `test_documentation.py` and `test_reference_contracts.py` stay green.
   - Update `docs/scripts/coverage_map.py` (move `"ISR": "Israel"` from `RESEARCHED_COUNTRY` to `PROVIDER_COUNTRY["il_iwa"] = "ISR"`) and `README.md` (promote Israel / `il_iwa` from coming-soon to supported with **`248`** selectable stations matching `rr.as_frame(rr.find())`, with footnote noting `459` total catalogue identities) so `test_coverage_map.py::test_catalogue_counts_match_readme_and_observation_capabilities` stays green.
3. **`tests/test_il_iwa_retrieval.py` & `tests/test_provider_service_policies.py`:**
   - Update the Step 4 `CatalogueOnly` assertion in `tests/test_il_iwa_retrieval.py` to assert `LiveStages` (and verify `_load_stages()` satisfies the live stage protocol), and optionally refresh the stale `# 5. Provider info: CatalogueOnly` comment in `tests/test_il_iwa_catalogue.py`.
   - Add a dedicated `test_il_iwa_service_policy_uses_overridable_recommendation()` test in `tests/test_provider_service_policies.py` (matching peer providers `ie_opw`, `de_pegelonline`, `nl_rws`, `it_arpae`, `bg_nimh`).
4. **New `tests/test_il_iwa_public.py` (synthetic offline public-API tests, no retained bytes):**
   - **Discovery & lazy-import isolation:** Verify in a fresh subprocess (or clean `sys.modules` check) that importing `il_iwa.declaration` and running `rr.providers()`, `rr.find(provider="il_iwa")`, and `rr.policy("il_iwa")` does **not** import `il_iwa.fetch`, `il_iwa.parse`, or `il_iwa.config`.
   - **Service policy & overrides:** Verify `rr.policy("il_iwa")` exposes `il_iwa.data_gov_il` with `operations=("observations", "lookup", "catalogue_capture")`, `minimum_interval_seconds=1.0`, `max_in_flight=1`, `timeout_seconds=60.0`, `page_size=10_000`, `batch_size=25`, and verify `RequestPolicy(services={"il_iwa.data_gov_il": ServicePolicyOverride(...)})` resolves overridden pacing/concurrency/timeout/page_size/batch_size via `rr.policy("il_iwa", policy=...)`. Verify `page_size` and `batch_size` (including values `> 25`, e.g., on `maxdischarge_yearlyvolume`) take effect at runtime in `rr.fetch(..., policy=...)` (note: monkeypatching `discovery.HttpClient` bypasses transport-level pacing/timeout coordination in `discovery.py:1349–1372`, so test transport-level pacing only via `rr.policy(...)` or a real `HttpClient(sender=...)` if desired, and remember `level_discharge` additionally bounds `safe_batch = min(batch_cap, max(1, page_size // (366 * years_est)))`).
   - **Public end-to-end `rr.find` -> `rr.pick` -> `rr.fetch` -> `rr.series` -> `result.to_polars(annotations=...)`:**
     - `level_discharge_daily_discharge`: dual-facts across `LD[1]` (`מטר קוב/שניה`) + `LD[6]` (`מ''ק/שניה`) under one `series_id`, `il_iwa.level_discharge` observation annotations (`daily_volume_m3`, `hydrological_year`), closed-resource offline `cache="reuse"` (`0` HTTP calls on repeat), open-ended `LD[7]` unmeasured (`null`) annotation preservation & non-reusable `cache="reuse"`, and sibling-resource failure isolation (`LD[6]` survives when `LD[7]` fails with `502`).
     - `hidrograph_event_discharge` + `hidrograph_event_stage`: co-requested shared single-chain multi-page fetch, verbatim segment-boundary duplicate timestamps, `il_iwa.hidrograph` annotations (`data_type`, `flow_type`, `record_type`, `hydrological_year`), and below-sea-level negative stage preservation.
     - `maxdischarge_annual_peak_discharge` + `maxdischarge_annual_peak_stage`: multi-station batched Q+H fetch, undated dry-year anchoring (`YYYY-10-01 00:00:00`), and `il_iwa.maxdischarge_yearlyvolume` annotations (`peak_date`, `peak_time`, `annual_volume_mcm`, `notes`, `hydrological_year`).
   - **Temporal caveat & error boundaries:**
     - `rr.to_utc(result)` raises `FatalContractError` on `time_zone="unknown"` (`EvidenceState.SOURCE_SILENT`, per `src/rivretrieve/_internal/utc.py:135–156`).
     - Unknown station selection (`UnknownStationError`) and `cache="bypass"` / `cache="refresh"` / `cache="reuse"` behavior.
5. **New `tests/test_il_iwa_recorded_public.py` (`@pytest.mark.recorded("maintenance/observations/il_iwa/retrieval")`):**
   - Replays retained Step 1 (`package_show`), Step 3 (`LD[1]` `2105` `1966/1967`, `LD[6]` `2105` `2019/2020`, `LD[7]` `30131`, `HG[3]` `30131`, `HG[0]` `31198`), and Step 4 (`LD[7]` `[2105, 30131]` batch, `LD[7]`/`HG[3]` empty future HY, 3-page `18131` `HG[3]` `29,925`-row chain, `maxdischarge` `[2105, 30131]` batch, HTTP 404 invalid resource) through the **public** `rr.find` / `rr.pick` / `rr.fetch` / `rr.series` / `result.to_polars(annotations=...)` APIs completely offline (patching `discovery.HttpClient`, matching `tests/test_at_ehyd_recorded_public.py`).
   - Verifies exact `series_id` parity between `rr.series(sel)` and `result.data`, dual `facts_id` parity on `LD[1]` vs `LD[6]`, `1,095` measured + `365` unmeasured slots on `LD[7]` batch, `730` unmeasured days on `LD[7]` `30131`, `29,925` raw rows across 3 shared pages on `HG[3]` `18131`, `5.078` + `4.694` segment-boundary jump on `30131`, `-212.85 m` stage on `31198`, and HTTP 404 fail-closed outcome.

### 3.4 Companion Private Evidence Update (`RivRetrieve/verification-evidence`)
Update `tests/source/test_il_iwa_retrieval.py`:
- Flip the `CatalogueOnly` assertion to assert `isinstance(decl_mod.declaration.observations, reg_mod.LiveStages)` and assert `il_iwa.data_gov_il` policy fields (`operations == ("observations", "lookup", "catalogue_capture")`, `minimum_interval_seconds == 1.0`, `max_in_flight == 1`, `page_size == 10_000`, `batch_size == 25`).
- Add a public-API replay section exercising `rr.find`, `rr.pick`, `rr.fetch`, `rr.series`, and `result.to_polars(annotations=...)` against retained captures (following `tests/source/test_de_bayern_retrieval.py`), keeping the existing Step 4 probe SHA-256, `LD[0..7]` boundary, and driver checks intact.

---

## 4. Scope Boundaries & Explicit Exclusions

- **Excluded from Step 5 (`#1313`):**
  - **Step 6 (`#1314` — Verification):** Live network end-to-end smoke probes through `rr.fetch`, cross-provider benchmark/wheel audits (`tests/benchmarks/live_parsing.py`, wheel sidecar checks), and any external observational dataset (CAMELS) comparison.
  - **Step 7 (`#1315` — User documentation):** Expanding and finalizing the narrative provider guide `docs/providers/il_iwa.md` (which already exists from Steps 2–3; `docs/station-metadata.md` already contains the `il_iwa` row and passes `test_metadata_fields_cli_check_and_mutual_exclusion` when run against the worktree package) and adding `tests/test_il_iwa_documentation.py` if applicable.
  - **Step 8 (`#1316` — Final review):** Alignment with `main` and manual-review stop gate for maintainer review.
  - **Catalogue rebuild:** Do not modify `src/rivretrieve/_internal/providers/il_iwa/catalogue/*` unless a genuine shared-contract failure requires it.
- **Hard constraints:**
  - Every `RivRetrieve` PR targets **`port/il-iwa`** (never `main`).
  - Zero raw HTTP client imports inside provider modules (`TID251`), zero custom `User-Agent` headers, zero raw retained bytes or local machine paths in `RivRetrieve`, and zero auto-closing keywords in PR/commit metadata.

---

## 5. Externally Observable Evidence of Success

1. `declaration.py` uses lazy `LiveStages(stages_loader=_load_stages)` and unified `_DATA_GOV_IL_POLICY`; `fetch.py` honors `policy.batch_size` directly; `rr.providers()`, `rr.find(provider="il_iwa")`, and `rr.policy("il_iwa")` do not import `fetch`, `parse`, or `config`.
2. `ruff format --check`, `ruff check` (including `TID251`), and `ty check --extra-search-path src src/rivretrieve/_internal/providers/il_iwa` pass with zero errors.
3. Public offline test suites pass cleanly (running against the worktree `src` package, e.g. `PYTHONPATH=src` or `uv run`):
   - `pytest --logic-only tests/test_il_iwa_public.py tests/test_il_iwa_retrieval.py tests/test_il_iwa_retrieval_recorded.py tests/test_il_iwa_recorded_public.py tests/test_il_iwa_series.py tests/test_il_iwa_catalogue.py tests/test_boundary_probe_harness.py tests/test_provider_service_policies.py tests/test_provider_architecture_contracts.py tests/test_provider_declaration.py tests/test_catalogue_lazy_pushdown.py tests/test_discovery.py tests/test_documentation.py tests/test_coverage_map.py tests/test_reference_contracts.py`
4. Controlled `verify.py` passes against the committed SHAs of both repositories for:
   - Step 5 public + recorded + private governing replay (`--tests tests/test_il_iwa_public.py tests/test_il_iwa_retrieval.py tests/test_il_iwa_retrieval_recorded.py tests/test_il_iwa_recorded_public.py`, triggering private `tests/source/test_il_iwa_retrieval.py`), and
   - Step 3 catalogue-origin parity (`--catalogue-inputs --tests -- tests/test_catalogue_origin_certification.py -k il_iwa`).
5. Independent PR review approves both PRs (`RivRetrieve/verification-evidence` -> `main`, `RivRetrieve/RivRetrieve` -> `port/il-iwa`), CI checks pass, both PRs are merged, post-merge checks pass on `port/il-iwa`, `#870` is updated (`Step 5 #1313 complete; ready for Step 6 #1314`), and `#1313` is closed cleanly (`COMPLETED`) with `#382` untouched.
