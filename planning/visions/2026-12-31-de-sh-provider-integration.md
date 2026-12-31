# Germany (Schleswig-Holstein, LfU SH Pegel `de_sh`): Step 5 — Provider integration

- **Associated Effort issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1769 (this vision explicitly designates `#1769` for completion once all Step 5 deliverables, verification gates, and PR merge succeed on `port/de-sh`; publishing this vision alone leaves `#1769` open)
- **Parent Program:** https://github.com/RivRetrieve/RivRetrieve/issues/1301 (tracked in `#870`, which stays `- [ ] 🚧` until Step 8 merges `port/de-sh` into `main`)
- **Target branch:** `RivRetrieve/RivRetrieve` → **`port/de-sh`** (never `main`); no new `RivRetrieve/verification-evidence` captures or PR are required (reuse merged `RivRetrieve/verification-evidence@73f2a500`)
- **Prior completed Efforts:**
  - Step 1 (`#1774`, closed): `planning/visions/2026-12-31-de-sh-source-scope-and-access.md` (`8d5f54c8`), private PR `RivRetrieve/verification-evidence#340` (`f1f4024`), collection `de_sh-access-2026-12-31-v1` (release `505198415`).
  - Step 2 (`#1770`, closed): `planning/visions/2026-12-31-de-sh-station-catalogue-and-metadata.md` (`c726c332`), public PR `#1794` (`6f51ca8e`), private PR `RivRetrieve/verification-evidence#343` (`291b526f`), collection `de_sh-catalogue-native-2026-12-31-v1` (release `505253466`).
  - Step 3 (`#1775`, closed): `planning/visions/2026-12-31-de-sh-series-identity-and-physical-meaning.md` (`3437365a`), public PR `#1810` (`d1fc51ee`), private PR `RivRetrieve/verification-evidence#346` (`52189251`), collection `de_sh-series-2026-12-31-v1` (release `505349341`).
  - Step 4 (`#1776`, closed): `planning/visions/2026-12-31-de-sh-retrieval-behavior.md` (`5bf9dc27`), public PR `#1820` (`e3633ec6`), private PR `RivRetrieve/verification-evidence#350` (`73f2a500`), collection `de_sh-retrieval-2026-12-31-v1` (release `505474499`).

---

## 1. Desired outcome and why it matters

Steps 1–4 delivered `de_sh`'s certified Format v4 station catalogue (`514` stations, `735` station-product pairs across `abfluss` and `wasserstand`), its response-discovered 1:N series identity and physical-meaning module (`series.py` across `mw`, `ew`, `thw`, `tlw`), its slot-level observation annotation schemas (`annotations.py`), and its unwindowed static CSV retrieval planner and archive parser (`config.py`, `fetch.py`, `parse.py`) on `port/de-sh` (`e3633ec6`), while intentionally keeping `plugin.py` registered as `CatalogueOnly()` (`service_policies=()`).

Step 5 promotes `de_sh` to a lazily loaded live built-in provider (`LiveStages`) under [Step 5 of `docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#5-provider-integration) so its packaged catalogue, dual-host service policies, request planner, Polars CSV parser, and slot-level QA annotations work end to end through RivRetrieve's public discovery and retrieval APIs (`rr.providers`, `rr.find`, `rr.products`, `rr.series`, `rr.metadata`, `rr.metadata_fields`, `rr.policy`, `rr.fetch`, `rr.fetch_by_provider`, `rr.annotations`, `result.to_polars(annotations=...)`, `rr.pick`, `rr.to_bundle`/`rr.from_bundle`, `rr.to_utc`, and persistent cache modes).

---

## 2. Settled design decisions

### 2.1 Lazy `LiveStages` registration (`src/rivretrieve/_internal/providers/de_sh/plugin.py`)

- Replace `CatalogueOnly()` with `LiveStages(stages_loader=_load_stages)`.
- `_load_stages()` imports `config`, `window_declarations`, `DeShRequestPlanner`, and `parse` strictly lazily inside the loader function and returns a stage container exposing:
  - `observation_source = "live"`
  - `config = _config()`
  - `window_declarations = _window_declarations()`
  - `request_planner = DeShRequestPlanner()`
  - `parse = staticmethod(_parse)`
- Keep `plugin.py` strictly free of eager top-level imports of `config`, `fetch`, `parse`, `series`, `annotations`, `origins`, `station_metadata`, `generate_catalogue`, or `catalogue_build` so discovery calls load only the plugin header and packaged catalogue.
- Keep `countries=("DEU",)`, `catalogue=Path(__file__).with_name("catalogue")`, `required_credentials=()`, and `optional_credentials=()`.
- `de_sh` is already discovered dynamically by `provider_discovery.py` (`BUILTIN_PROVIDER_IDS` has `47` providers including `de_sh`); no shared manifest or shared-engine edit is needed.

### 2.2 Dual-host `PublisherServicePolicy` declarations (`plugin.py`, `config.py`, `fetch.py`)

Move the service-policy constants and definitions directly into `src/rivretrieve/_internal/providers/de_sh/plugin.py` (never importing `config.py` eagerly from `plugin.py`):

- Define `SERVICE_ID: Final[str] = f"{PROVIDER_ID}.hsi"` (`"de_sh.hsi"`) and `OPENDATA_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.opendata"` (`"de_sh.opendata"`) in `plugin.py`.
- Remove the Step 4 temporary `HSI_SERVICE_POLICY` and `SERVICE_ID` definitions from `config.py`; have `fetch.py` import `SERVICE_ID` directly from `.plugin` (matching `de_rlp` and `de_niwis`), updating `tests/test_de_sh_retrieval.py` accordingly so it imports/asserts against `plugin.py`'s service policies.
- Attach both `PublisherServicePolicy` entries on `PLUGIN.service_policies`:
  1. **`de_sh.hsi`** (`host_origins=("https://hsi-sh.de",)`, `operations=("observations",)`):
     - Overridable conservative `OperatingRecommendation(minimum_interval_seconds=1.0, max_in_flight=1, timeout_seconds=60.0, reason=...)` with explicit `notes` stating that `hsi-sh.de` returns `HTTP 404` on `/robots.txt` and publishes no numeric rate limit, and callers may adjust pacing via `RequestPolicy`, `ServicePolicyOverride`, or `RIVRETRIEVE_MAX_IN_FLIGHT`.
  2. **`de_sh.opendata`** (`host_origins=("https://opendata.schleswig-holstein.de",)`, `operations=("catalogue_capture",)`):
     - Hard `min_interval_restriction=(10.0, ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION, "opendata.schleswig-holstein.de/robots.txt declares Crawl-delay: 10 for User-agent: *.", ("https://opendata.schleswig-holstein.de/robots.txt",))`.
     - Conservative `OperatingRecommendation(minimum_interval_seconds=10.5, max_in_flight=1, reason=...)` honoring the `Crawl-delay: 10` directive (matching `es_aca/plugin.py`'s `Crawl-delay` pattern).

### 2.3 Shared parser helper alignment, series memoization, & throughput check (`parse.py`, `series.py`)

- Replace the local `_build_rows_frame` helper in `parse.py` with the shared `build_rows_frame` helper from `rivretrieve._internal.provider_series`.
- Preserve exact `RowsSchema` columns/dtypes, `source_unit` (`"m3/s"` / `"cm"`), `time_zone` (`"unknown"` / `"+01:00"`), slot annotations, archive coverage windows, and error semantics with zero behavioral change.
- Add bounded `@lru_cache` memoization to `placeholder_identity` (`maxsize=8`) and `series_identity` (`maxsize=16`) in `src/rivretrieve/_internal/providers/de_sh/series.py` alongside the existing `@lru_cache` on `placeholder_physical_facts` and `physical_facts` (zero semantic or catalogue-output change; keeps `source_series(...)` identity objects shared across calls/stations per Step 5 guidance).
- Run a one-off local synthetic live-parsing throughput sanity check (e.g., 42-year `~57,000`-row tidal CSV parsing latency and peak memory) without modifying the shared `ALL_WORKLOADS` registry in `tests/benchmarks/live_parsing.py`.
- Confirm all modules under `src/rivretrieve/_internal/providers/de_sh/` remain `TID251`-clean (`generate_catalogue.py` is offline-only with zero direct HTTP client imports).

### 2.4 Generated reference & policy tables sync

Promoting `plugin.py` to `LiveStages` and attaching `service_policies` immediately changes outputs checked by `scripts/generate_reference.py --check`:

- Run `python scripts/generate_reference.py` to update `docs/_generated/reference-tables.md` and `docs/request-policies.md` and verify `scripts/generate_reference.py --check` passes.
- Keep `docs/providers/de_sh.md`, `docs/README.md`, `mkdocs.yml`, `README.md`, and `docs/scripts/coverage_map.py` untouched in Step 5 (cleanly deferred to Step 7 `#1771`).

### 2.5 Public-API integration & runtime shared-contract tests

No new private `verification-evidence` captures or PR are needed; recorded replay reuses merged `maintenance/observations/de_sh/retrieval` at `RivRetrieve/verification-evidence@73f2a500`.

1. **Add focused public-API integration suite `tests/test_de_sh_provider.py`** (offline transport stubs + packaged catalogue):
   - **Fresh-subprocess lazy import check:** verify importing `rivretrieve._internal.providers.de_sh.plugin` leaves only `rivretrieve._internal.providers.de_sh.plugin` loaded under `rivretrieve._internal.providers.de_sh.*` (no `config`, `fetch`, `parse`, `series`, `annotations`, `origins`, `station_metadata`, `generate_catalogue`, or `catalogue_build`), and that accessing `PLUGIN.observations.stages` loads the live stages cleanly.
   - **Public discovery, metadata, & policy surface:** verify `rr.providers()`, `rr.find(provider="de_sh", ...)`, `rr.products("de_sh")`, `rr.series(...)` (offline response-origin placeholders), `rr.metadata(..., extra=True)`, `rr.metadata_fields("de_sh")`, and `rr.policy("de_sh")` (both `de_sh.hsi` and `de_sh.opendata`, including `ServicePolicyOverride` relaxation on `de_sh.hsi` and `PolicyViolationError` when weakening `de_sh.opendata` below `10.0 s`).
   - **End-to-end public retrieval (`rr.fetch`, `rr.fetch_by_provider`) across both products:**
     - `abfluss`: native `m3/s` → canonical `m3/s`, `time_zone="unknown"`, client-side date clipping, and `rr.to_utc(result)` refusing with `FatalContractError` because `abfluss` rows carry `time_zone="unknown"`.
     - `wasserstand`: native `cm` → canonical `m` (`0.01` conversion factor, `source_unit="cm"`), `time_zone="+01:00"`, and `rr.to_utc(result)` succeeding (`+01:00` → UTC, e.g., `2020-05-01 00:00:00+01:00` → `2020-04-30 23:00:00+00:00`).
     - Dynamic 1:N `mw`+`ew` (`114488`) and tidal `thw`+`tlw` (`110046`) discovery + `rr.pick(result, variant=...)` narrowing.
     - `rr.annotations(result)` and `result.to_polars(annotations=...)` preserving measured and `"null"` unmeasured slots (`abfluss_status` / `wasserstand_status`).
   - **Bundle & cache round-trips:** verify `rr.to_bundle`/`rr.from_bundle` preserves `data`, `source_series`, `outcomes`, `inventories`, and annotations; verify `cache="refresh"` followed by `cache="reuse"` issues zero second-call HTTP requests and `cache="bypass"` re-fetches.
   - **Boundary & failure isolation through `rr.fetch`:** verify header-only `0`-row CSV produces `OutcomeStatus.UNRESOLVED` + `InventoryCompleteness.INCOMPLETE`, malformed CSV emits `source.unsupported_structure`, and `HTTP 404` on one station (exercising the real `FailedSourceRequest` / `HttpClient(sender=...)` or `TransportFailure(..., reason=HTTP_STATUS, status_code=404)` path) stays `OutcomeStatus.FAILED` (with no leaked offline placeholder `SourceSeries`) while preserving a sibling station's successful result in the same `rr.fetch` call.
2. **Enroll `de_sh` in runtime shared-contract suites:**
   - `tests/test_provider_service_policies.py`: add `test_de_sh_service_policies_split_hsi_recommendation_and_opendata_crawl_delay` verifying `de_sh.hsi` (overridable `1.0 s` / `max_in_flight=1`) and `de_sh.opendata` (`catalogue_capture`, `Crawl-delay: 10`), and add `("de_sh", "de_sh.opendata", ServicePolicyOverride(minimum_interval_seconds=5.0))` to `test_hard_service_restrictions_reject_weakening_overrides`. Confirm `test_builtin_providers_all_registered_in_rr_policy` passes (`47` providers).
   - `tests/test_provider_plugin_contract.py`: add `"de_sh"` to `expected_migrated`.
   - `tests/test_series_memoization.py`: add `@lru_cache` identity checks for `de_sh`'s `placeholder_physical_facts`, `physical_facts`, `placeholder_identity`, and `series_identity`, confirming shared identity across calls/stations.
   - `tests/test_public_representative_source_series.py`: enroll `de_sh` under `@pytest.mark.recorded("maintenance/observations/de_sh/retrieval")` replaying `114069` `abfluss` (`rr.find(provider="de_sh", station="114069", quantity="discharge")`, with zero direct `rivretrieve._internal.providers.de_sh.*` imports in that file, matching `test_provider_architecture_contracts.py`, and honoring `Accept: text/csv,*/*` in the replay stub) through `rr.to_bundle`/`rr.from_bundle` → `rr.fetch(..., cache="refresh", receipts=True)` → `rr.fetch(..., cache="reuse", receipts=True)` → `rr.to_bundle`/`rr.from_bundle`.

---

## 3. Scope boundaries and explicit exclusions

- **In scope (Step 5, `#1769`):** `de_sh/plugin.py`, `de_sh/config.py`, `de_sh/fetch.py`, `de_sh/parse.py`, `de_sh/series.py` (memoization decorators on `placeholder_identity` / `series_identity`), `docs/_generated/reference-tables.md`, `docs/request-policies.md`, `tests/test_de_sh_provider.py`, `tests/test_de_sh_retrieval.py` (policy import alignment), and runtime shared-contract enrollments (`test_provider_service_policies.py`, `test_provider_plugin_contract.py`, `test_series_memoization.py`, `test_public_representative_source_series.py`).
- **Out of scope (deferred to Steps 6–8):**
  - **Step 6 (`#1773`):** packaging/wheel/pushdown/catalogue-snapshot verification enrollments, live network verification probes against `hsi-sh.de`, and independent E-STREAMS hydrological cross-checks (`/Users/nascimth/Documents/data/EStreams`).
  - **Step 7 (`#1771`):** `docs/providers/de_sh.md`, `docs/README.md`, `mkdocs.yml`, `README.md`, and `docs/scripts/coverage_map.py` (plus generated coverage-map PNGs).
  - **Step 8 (`#1772`):** manual final review stop gate, merge of `port/de-sh` into `main`, and updating `#870`.
  - Any shared-engine changes outside `src/rivretrieve/_internal/providers/de_sh/`, `tests/`, and the two generated reference/policy tables, or any edits to packaged `catalogue/` artifacts.

---

## 4. Externally observable evidence of success

1. `plugin.py` uses `LiveStages(stages_loader=_load_stages)` with lazy imports and both `de_sh.hsi` and `de_sh.opendata` policies; `parse.py` uses shared `provider_series.build_rows_frame`; `docs/_generated/reference-tables.md` and `docs/request-policies.md` pass `scripts/generate_reference.py --check`.
2. Local validation passes cleanly on candidate and post-merge `port/de-sh`:
   - `ruff format --check`, `ruff check`, `ty check` on `src/rivretrieve/_internal/providers/de_sh` and all added/modified test files (`tests/test_de_sh_*.py`, `tests/test_provider_service_policies.py`, `tests/test_provider_plugin_contract.py`, `tests/test_series_memoization.py`, `tests/test_public_representative_source_series.py`), `docs/scripts/metadata_fields.py --check`, and `scripts/generate_reference.py --check`.
   - Local `--logic-only` pytest across `tests/test_de_sh_provider.py`, `tests/test_de_sh_retrieval.py`, `tests/test_de_sh_series.py`, `tests/test_de_sh_catalogue.py`, `tests/test_boundary_probe_harness.py`, `tests/test_provider_service_policies.py`, `tests/test_provider_plugin_contract.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_public_policy_wiring.py`, `tests/test_series_memoization.py`, and `tests/test_catalogue_descriptor.py -k de_sh`.
   - Zero shared-engine modifications (`git diff --name-only origin/main..HEAD -- src/` stays strictly inside `src/rivretrieve/_internal/providers/de_sh/`).
   - One-off local synthetic live-parsing throughput sanity check recorded in verification summary.
3. Controlled `verify.py --tests` passes (`status: "passed"`) against merged `RivRetrieve/verification-evidence` `main` (`73f2a500`) covering `tests/test_de_sh_retrieval.py`, `tests/test_de_sh_series.py`, and `tests/test_public_representative_source_series.py -k de_sh`.
4. Independent code review passes with zero blocking findings, PR squash-merges into **`port/de-sh`** (never `main`) with `closingIssuesReferences == []`, post-merge target verification passes on fetched `port/de-sh`, `#1769` receives a safe public handoff comment and is closed (`COMPLETED`), `#870` remains `- [ ] 🚧`, and disposable worktrees are cleaned up.

---

## 5. Open implementation details & risks

- **Reversible details left to the implementer:** exact offline transport stub helpers in `tests/test_de_sh_provider.py` and the date slice used in `test_public_representative_source_series.py` for `114069` `abfluss` (e.g., `2020-01-01`..`2020-01-05`).
- **Pre-existing Step 7 test gates:** `tests/test_documentation.py`, `tests/test_coverage_map.py`, and `tests/test_reference_contracts.py` (mkdocs/provider-page checks) are expected to remain deferred until Step 7 adds `docs/providers/de_sh.md`, `README.md`, and `docs/scripts/coverage_map.py`; `scripts/generate_reference.py --check` itself must pass in Step 5.
