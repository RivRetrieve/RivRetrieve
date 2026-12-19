# Germany (Rhineland-Palatinate) LfU RLP Wasserportal (`de_rlp`) — Step 5: Provider Integration

- **Effort issue:** [RivRetrieve/RivRetrieve#1356](https://github.com/RivRetrieve/RivRetrieve/issues/1356) — **implementing and verifying this vision completes `#1356`**.
- **Parent Program:** [RivRetrieve/RivRetrieve#1302](https://github.com/RivRetrieve/RivRetrieve/issues/1302) (do **not** close `#1302` or modify its assignee).
- **Target branches:** **`port/de-rlp`** (**never `main`**) for `RivRetrieve/RivRetrieve`, and **`main`** for `RivRetrieve/verification-evidence`.
- **Workflow reference:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#5-provider-integration) (Step 5 of 8; Step 8 `#1359` remains the manual-review stop gate).

---

## 1. Desired Outcome and Why It Matters

Promote the Germany (Rhineland-Palatinate) LfU RLP Wasserportal (`de_rlp`) provider on `port/de-rlp` from `CatalogueOnly()` to a live public provider via lazy `LiveStages`, wiring together the certified Step 2–3 catalogue, Step 4 `config.py`/`fetch.py`/`parse.py`, and the `de_rlp.restdienste` service policy so callers can discover, select, fetch, convert, cache, and inspect all four admitted products (`PTM_Q`, `PTM_W`, `P15_Q`, `P15_W`) end-to-end through the public RivRetrieve API (`rr.providers()`, `rr.policy()`, `rr.find()`, `rr.pick()`, `rr.series()`, `rr.fetch()`).

Completing Step 5 verifies the full public pipeline offline (using both synthetic unit tests in `RivRetrieve` and end-to-end offline replays against the retained Step 4 archive `de_rlp-retrieval-2026-12-19-v1` in `RivRetrieve/verification-evidence`) so Step 6 (`#1357`) can focus cleanly on live end-to-end verification against `restdienste.rlp-umwelt.de`.

---

## 2. Established Baseline from Steps 1–4

Steps 1–4 are merged on `port/de-rlp` (`4c1200ba`) and `RivRetrieve/verification-evidence` (`main`, `71d62c4`):

- **Prior visions:**
  - Step 1 (`#1352`): [`2026-12-18-de-rlp-source-scope-and-access.md`](./2026-12-18-de-rlp-source-scope-and-access.md)
  - Step 2 (`#1353`): [`2026-12-18-de-rlp-station-catalogue-and-metadata.md`](./2026-12-18-de-rlp-station-catalogue-and-metadata.md)
  - Step 3 (`#1354`): [`2026-12-18-de-rlp-series-identity-and-physical-meaning.md`](./2026-12-18-de-rlp-series-identity-and-physical-meaning.md)
  - Step 4 (`#1355`): [`2026-12-19-de-rlp-retrieval-behavior.md`](./2026-12-19-de-rlp-retrieval-behavior.md)
- **Packaged provider modules (`src/rivretrieve/_internal/providers/de_rlp/`):**
  - Already registered in `src/rivretrieve/_internal/provider_manifest.py` (`"de_rlp"`).
  - Certified format-v3 `catalogue/`: `138` gauges, `4` products (`P15_Q`, `P15_W`, `PTM_Q`, `PTM_W`), `552` `station_products` rows (`501` `available`, `51` `unknown`, `0` `unavailable`), all `552` series `admission = "supported"` (`m³/s` → `m3/s` `1.0`, `cm` → `m` `0.01`, `time_zone = SOURCE_SILENT`, per-station stage `vertical_datum` `128` `DHHN2016` / `4` `DHHN92` / `6` `SOURCE_SILENT`).
  - `config.py`, `fetch.py`, `parse.py`: per-station clock-free `GET /{resolution}/{parameter}/{station}` (`WindowRenderingVocabulary.NONE`, omitted `start=`/`end=`, `service_id = "de_rlp.restdienste"`, `response_meanings = {404: SourceResponseMeaning.NO_OBSERVATIONS}`), strict 5-field JSON validation (`source.unsupported_structure`), `time_zone = "unknown"`, preserved JSON `null`s and negative stage values, timezone-honest rolling coverage with `CALENDAR_DATE` full-day alignment for `PTM`.
  - `declaration.py`: currently `CatalogueOnly()` with `_RESTDIENSTE_POLICY` (`operations=("catalogue_capture",)`, `minimum_interval_seconds=1.0`, `max_in_flight=1`).
- **Retained private evidence (`RivRetrieve/verification-evidence` `main` at `71d62c4`):**
  - Step 4 archive `de_rlp-retrieval-2026-12-19-v1` (release `488986815`, 13 acquisitions / 26 members) wired into `inventory/collections.json`, `archive/test_bindings.py`, `verify.py` (`de_rlp_retrieval`), `tests/test_verify.py`, and `tests/source/test_de_rlp_retrieval.py` (which currently asserts `CatalogueOnly()`).

---

## 3. Settled Step 5 Integration Decisions

### 3.1 Lazy `LiveStages` & Service Policy (`declaration.py`)
- **Lazy stage registration (following `de_pegelonline/declaration.py` and `bg_nimh/declaration.py`):**
  - Replace `observations=CatalogueOnly()` with `observations=LiveStages(stages_loader=_load_stages)`.
  - Keep `declaration.py` strictly free of eager `config`, `fetch`, or `parse` imports so discovery commands load only catalogues and headers.
  - Inside `_load_stages()`, build a lightweight stages class exposing:
    - `observation_source = "live"`
    - `config = _config()`
    - `window_declarations = _window_declarations()`
    - `request_planner = DeRlpRequestPlanner()`
    - `parse = staticmethod(_parse)`
    - *(No `parse_group` is needed because `de_rlp` uses strictly per-station, single-consumer requests per Step 4.)*
- **Operating recommendation (`_RESTDIENSTE_POLICY`):**
  - Update `operations` from `("catalogue_capture",)` to `("observations", "catalogue_capture")`.
  - Keep the conservative operating recommendation unchanged: `minimum_interval_seconds = 1.0`, `max_in_flight = 1`, `timeout_seconds = 60.0` (explicit or default, matching `OperatingRecommendation`), remaining caller-overridable via `RequestPolicy`, `ServicePolicyOverride`, or `RIVRETRIEVE_MAX_IN_FLIGHT`.

### 3.2 Generated Documentation, Coverage Map, and `README.md`
- **Generated reference tables:** Regenerate `docs/_generated/reference-tables.md` and `docs/request-policies.md` via `scripts/generate_reference.py` so `de_rlp` transitions cleanly from `catalogue-only` to `live` and from `catalogue_capture` to `observations`, `catalogue_capture`. Verify `scripts/generate_reference.py --check` and `docs/scripts/metadata_fields.py --check` pass.
- **Coverage map:** Add `"de_rlp": "DEU"` to `PROVIDER_COUNTRY` in `docs/scripts/coverage_map.py`.
- **`README.md` provider table:**
  - Add the `de_rlp` row under Germany using `Country` = `Germany` (`| Germany | Landesamt für Umwelt Rheinland-Pfalz (LfU RLP), Wasserportal RLP | \`de_rlp\` | 138 | Open |`). Using `Germany` (not `Germany (Rhineland-Palatinate)`) is required by `tests/test_coverage_map.py` because both `de_pegelonline` and `de_rlp` map to `"DEU"` in `PROVIDER_COUNTRY` (matching `fr_hubeau` and `fr_hydroportail` both using `France`).
  - Update the provider-count sentence on line 22 (`twenty-nine different providers in twenty-eight countries` → `thirty different providers in twenty-eight countries`; Germany is already counted via `de_pegelonline`, so the country count stays twenty-eight).
  - Keep all `README.md` links absolute (preserving `test_readme_links_work_outside_the_repository`).
- **Explicitly deferred to Step 7 (`#1358`):** Updating the Step 2 placeholder provider guide (`docs/providers/de_rlp.md`), adding the `docs/README.md` index link, adding `tests/test_de_rlp_documentation.py`, and adding `tests/benchmarks/live_parsing.py`.

### 3.3 Public API Integration & Contract Tests (`RivRetrieve/RivRetrieve` → `port/de-rlp`)
1. **Repository contract updates:**
   - `tests/test_boundary_probe_harness.py`: add all four `(ProviderId("de_rlp"), ProductId(...))` entries (`P15_Q`, `P15_W`, `PTM_Q`, `PTM_W`) to the live observation product obligation set.
   - `tests/test_provider_service_policies.py`: add `test_de_rlp_service_policy_uses_overridable_recommendation` (matching `de_pegelonline` and `bg_nimh` on `port/de-rlp`) verifying `rr.policy("de_rlp")` defaults (`de_rlp.restdienste`, `("observations", "catalogue_capture")`, `1.0 s`, `max_in_flight = 1`) and `ServicePolicyOverride` overrides.
   - `tests/test_de_rlp_catalogue.py` and `tests/test_de_rlp_retrieval.py`: update the Step 2/4 assertions that previously checked `CatalogueOnly()` and `operations == ("catalogue_capture",)` to assert `LiveStages` and `("observations", "catalogue_capture")`.
2. **New public API test suite (`tests/test_de_rlp_public.py`):**
   - Exercise the full public RivRetrieve API offline using a stubbed `HttpClient` and isolated temporary `RIVRETRIEVE_CACHE_DIR`:
     - `rr.providers()` lists `de_rlp` (`access == "open"`, `credentials == []`), `declaration.observations` is `LiveStages`, and `declaration.py` imports remain lazy (`test_provider_architecture_contracts.py` stays green).
     - `rr.policy("de_rlp")` exposes `de_rlp.restdienste` with `("observations", "catalogue_capture")`, `1.0 s`, `max_in_flight = 1`.
     - `rr.find()` / `rr.pick()` / `rr.series()` / `rr.fetch(..., cache="reuse")` across `PTM_Q`, `PTM_W`, `P15_Q`, `P15_W`:
       - Canonical unit conversion (`cm` → `m` with factor `0.01` on `PTM_W`/`P15_W`; `m³/s` → `m3/s` with factor `1.0` on `PTM_Q`/`P15_Q`).
       - Explicit JSON `"Value": null` slots preserved distinctly from absent timestamps on `P15`.
       - Negative stage values (e.g., `-189.0 cm` → `-1.89 m`) preserved verbatim.
       - `time_zone == "unknown"` and `rr.to_utc(result)` refusal (`FatalContractError`, honoring Step 3 `time_zone = SOURCE_SILENT`).
       - Per-station `vertical_datum` (`"DHHN2016"`, `"DHHN92"`, or `None` with `vertical_datum_state == "source_silent"`) carried on `rr.series(result)` / `facts_id`.
       - Second `rr.fetch(..., cache="reuse")` call for the same covered window returns identical canonical rows with **zero** outbound HTTP requests.
       - Rolling-window requests spanning before retention or into the future emit disjoint `OutcomeStatus.UNRESOLVED` outcomes alongside covered `SUCCESS` observations (and full-day `CALENDAR_DATE` alignment on `PTM` without splitting the latest published day).
       - `HTTP 404` (`NO_OBSERVATIONS`) returns a failure outcome/issue (inspect with `on_issue="ignore"` or default `"warn"`, since `on_issue="raise"` raises `IssuePolicyError`) and is **not** cached as permanently `EMPTY` (a subsequent `rr.fetch(..., cache="reuse")` re-attempts the source rather than serving an empty cached interval).

### 3.4 Paired Offline Public Replay Upgrade (`RivRetrieve/verification-evidence` → `main`)
- Update `tests/source/test_de_rlp_retrieval.py` (following `il_iwa` Step 5 PR `#243`):
  - Promote the declaration assertion from `CatalogueOnly()` to `LiveStages` and assert `policy.operations == ("observations", "catalogue_capture")`, `minimum_interval_seconds == 1.0`, `max_in_flight == 1`, `timeout_seconds == 60.0`.
  - Add end-to-end public API offline replays (`rr.policy("de_rlp")`, `rr.find()`, `rr.pick()`, `rr.fetch(..., cache="reuse")`, `rr.to_utc()` refusal, offline cache reuse with zero HTTP calls, and `HTTP 404` non-caching) against the already-retained Step 4 archive `de_rlp-retrieval-2026-12-19-v1` (replaying `2718040300` `PTM_Q`/`P15_Q`, `2541057900` negative `PTM_W` `-189.0 cm` → `-1.89 m` and `747`-null `P15_Q`, and `2372060000` `HTTP 404`).
  - No new live network captures or new archive releases are required in Step 5.

---

## 4. Explicit Exclusions & Hard Invariants

- **Deferred to later steps:**
  - Step 6 (`#1357`): Live end-to-end verification against `restdienste.rlp-umwelt.de` and live-run evidence archive.
  - Step 7 (`#1358`): Dedicated provider documentation (`docs/providers/de_rlp.md`, `docs/README.md`, `tests/test_de_rlp_documentation.py`) and `tests/benchmarks/live_parsing.py`.
  - Step 8 (`#1359`): Manual-review stop gate before merging `port/de-rlp` into `main`.
- **Hard invariants:**
  - Every `RivRetrieve/RivRetrieve` PR targets **`port/de-rlp`**, never `main`.
  - Zero shared-engine or transport modifications.
  - Zero new live network captures during Step 5.
  - Never commit raw private capture bodies, HTTP receipts, `native.parquet`, or local filesystem paths into the public `RivRetrieve` repo, public PRs, or public issues.
  - Never include GitHub auto-closing keywords targeting `#1356` or `#1302` in PR titles, bodies, commit messages, or merge payloads; close `#1356` manually only after post-merge verification on both target branches.
  - No external agency correspondence without explicit maintainer authorization.

---

## 5. Externally Observable Evidence of Success

1. **Public integration (`RivRetrieve/RivRetrieve`, merged to `port/de-rlp`):**
   - `declaration.py` (including updated module docstring) uses lazy `LiveStages(stages_loader=_load_stages)` and `_RESTDIENSTE_POLICY` with `operations = ("observations", "catalogue_capture")`, `1.0 s`, `max_in_flight = 1`, `timeout_seconds = 60.0`.
   - `docs/_generated/reference-tables.md`, `docs/request-policies.md`, `docs/scripts/coverage_map.py`, and `README.md` are updated and pass `scripts/generate_reference.py --check`, `docs/scripts/metadata_fields.py --check`, `tests/test_documentation.py`, `tests/test_coverage_map.py`, and `tests/test_reference_contracts.py`.
   - `tests/test_de_rlp*.py`, `tests/test_boundary_probe_harness.py`, `tests/test_provider_service_policies.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_catalogue_lazy_pushdown.py`, `ruff check`, `ruff format --check`, and `ty check` all pass cleanly on merged `port/de-rlp`.
2. **Paired private replay (`RivRetrieve/verification-evidence`, merged to `main`):**
   - `tests/source/test_de_rlp_retrieval.py` passes offline against merged `port/de-rlp` (exercising both planner-level and full public `rr.fetch()` replays against `de_rlp-retrieval-2026-12-19-v1`), and `archive validate` (`161` collections) + `pytest tests/ -k "not source"` pass cleanly.
3. **Review, tracking, and handoff:**
   - Independent review approves both PRs before merge; CI is green and GitHub `closingIssuesReferences` is empty on both PRs.
   - Tracking issue `#870` updated (`Step 5 #1356 complete; ready for Step 6 #1357`, keeping `- [ ] 🚧`), concise public completion summary posted on `#1356`, `#1356` closed as `COMPLETED`, `#1302` left `OPEN`, disposable worktrees/branches cleaned up, and retained `port/de-rlp` checkout fast-forwarded cleanly for `/grill-me 1357`.

---

## 6. Open Implementation Choices

- **Public test organization:** Whether the synthetic offline public API tests live in a single `tests/test_de_rlp_public.py` or split into focused test modules (all exercising real public `rr.*` entrypoints with stubbed `HttpClient` and isolated `RIVRETRIEVE_CACHE_DIR`).
- **Exact `README.md` note formatting:** Keeping any Germany footnote consistent with existing `README.md` style while preserving `test_readme_links_work_outside_the_repository`.
