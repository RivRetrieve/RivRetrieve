# Italy (Tuscany, SIR) Port — Step 5: Provider Integration (`it_sir`)

- **Associated Effort issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1518 (Step 5 of Program https://github.com/RivRetrieve/RivRetrieve/issues/361)
- **Target branch:** `port/it-sir` (never `main`)
- **Completion authority:** Implementing and verifying this vision on `port/it-sir` completes https://github.com/RivRetrieve/RivRetrieve/issues/1518. Leave https://github.com/RivRetrieve/RivRetrieve/issues/361 open and keep https://github.com/RivRetrieve/RivRetrieve/issues/870 at `- [ ] 🚧` until Step 8 merges to `main`.
- **Prior settled visions on `port/it-sir`:**
  - Step 1: `planning/visions/2026-12-21-it-sir-source-scope-and-access.md` (closed `#1514`)
  - Step 2: `planning/visions/2026-12-21-it-sir-station-catalogue-and-metadata.md` (closed `#1515`)
  - Step 3: `planning/visions/2026-12-22-it-sir-series-identity-and-physical-meaning.md` (closed `#1516`)
  - Step 4: `planning/visions/2026-12-22-it-sir-retrieval-behavior.md` (closed `#1517`)

---

## 1. Objective and Context

Steps 2–4 already built and verified the packaged Format v4 station catalogue (`223` stations in `stations.parquet`, of which `218` carry `370` station-product pairs across `discharge_daily`, `stage_daily`, and `stage_daily_historical`, plus `5` retained stations with zero listed archive products), the `it_sir.quality` observation annotation schema (`annotations.py`), series identity and physical facts (`series.py`), and the whole-record CSV retrieval config, request planner, and Polars parser (`config.py`, `fetch.py`, `parse.py`) on `port/it-sir` (`ef8efe3d`). However, `src/rivretrieve/_internal/providers/it_sir/declaration.py` was deliberately kept at `CatalogueOnly()` during Steps 2–4 so discovery worked while retrieval remained unexposed on the public API.

Step 5 promotes `it_sir` to a lazily loaded live built-in provider (`LiveStages`) so its catalogue, service policy, request planner, parser, and `it_sir.quality` annotations work end to end through RivRetrieve's public discovery and retrieval APIs (`rr.providers`, `rr.find`, `rr.products`, `rr.series`, `rr.metadata`, `rr.metadata_fields`, `rr.policy`, `rr.fetch`, `rr.fetch_by_provider`, `rr.annotations`, `result.to_polars(annotations=...)`, `rr.pick`, `rr.to_bundle`/`rr.from_bundle`, `rr.to_utc`, and persistent cache modes).

---

## 2. Settled Design Decisions

### 2.1 Lazy `LiveStages` Declaration (`src/rivretrieve/_internal/providers/it_sir/declaration.py`)
- Replace `CatalogueOnly()` with `LiveStages(stages_loader=_load_stages)`.
- `_load_stages()` must import `config`, `window_declarations`, `ItSirRequestPlanner`, and `parse` lazily inside the loader function and return a stage container class exposing:
  - `observation_source = "live"`
  - `config = _config()`
  - `window_declarations = _window_declarations()`
  - `request_planner = ItSirRequestPlanner()`
  - `parse = staticmethod(_parse)`
- Keep `declaration.py` strictly free of eager top-level imports of `config`, `fetch`, `parse`, or any maintainer-role module so discovery commands (`rr.providers()`, `rr.find()`, `rr.products()`) load only the declaration and packaged catalogue.
- Keep `required_credentials = ()` and `catalogue = Path(__file__).with_name("catalogue")`.
- `it_sir` is already registered in `src/rivretrieve/_internal/provider_manifest.py` (`BUILTIN_PROVIDER_IDS`); no manifest edit is needed unless verification uncovers an inconsistency.

### 2.2 Publisher Service Policies (`src/rivretrieve/_internal/providers/it_sir/declaration.py`)
- Update `_SIR_PORTAL_POLICY` (`service_id="it_sir.portal"`, `host_origins=("https://www.sir.toscana.it",)`):
  - Set `operations=("observations", "catalogue_capture")`.
  - Keep conservative overridable operating recommendations established in Steps 1–4: `minimum_interval_seconds=1.25`, `max_in_flight=1`.
  - Add an explicit `notes` field stating that Regione Toscana SIR publishes no numeric rate limit for `www.sir.toscana.it` archive downloads and that callers can adjust pacing via `RequestPolicy`, `ServicePolicyOverride`, or `RIVRETRIEVE_MAX_IN_FLIGHT` (matching the pattern used by `it_bolzano` and `bg_nimh`).
- Keep `_SIR_GEOSERVER_POLICY` (`service_id="it_sir.geoserver"`, `host_origins=("https://geo.sir.toscana.it",)`) at `operations=("catalogue_capture",)` because live observation retrieval only calls `https://www.sir.toscana.it/archivio/download.php`.

### 2.3 Parser Shared-Helper Alignment (`src/rivretrieve/_internal/providers/it_sir/parse.py`)
- Replace the local `_build_rows_frame` helper in `src/rivretrieve/_internal/providers/it_sir/parse.py` with the shared `build_rows_frame` helper from `rivretrieve._internal.provider_series`.
- Preserve exact row schema, column dtypes, `source_unit` (`"mc/s"` / `"m"`), `time_zone="unknown"`, `it_sir.quality` slot annotations, coverage windows, and error semantics from Step 4 with zero behavioral change.
- Run a one-off local synthetic live-parsing throughput sanity check on `it_sir` (e.g., century-scale CSV parsing latency and peak memory) without modifying the shared `ALL_WORKLOADS` registry in `tests/benchmarks/live_parsing.py`.

### 2.4 Generated Reference/Policy Tables & Coverage Map Sync
Promoting `declaration.py` from `CatalogueOnly()` to `LiveStages` and adding `"observations"` to `_SIR_PORTAL_POLICY.operations` immediately changes outputs checked by existing repository contract tests (`tests/test_documentation.py`, `tests/test_reference_contracts.py`, and `tests/test_coverage_map.py`). As anticipated by Step 4 vision Section 4, Step 5 must sync:
- `docs/_generated/reference-tables.md` and `docs/request-policies.md` by running `python scripts/generate_reference.py` (verifying `scripts/generate_reference.py --check` passes).
- `docs/scripts/coverage_map.py` (add `"it_sir": "ITA"` to `PROVIDER_COUNTRY`) and `README.md` (add the `it_sir` row with `218` selectable-series stations from `rr.as_frame(rr.find())` and update `thirty-one` → `thirty-two` providers so `tests/test_coverage_map.py` passes).

### 2.5 Public-API & Shared-Contract Test Coverage (Public Repo Only)
No new private `verification-evidence` captures or PR are required for Step 5; all recorded replay tests reuse the already-merged `maintenance/observations/it_sir/retrieval` binding in `RivRetrieve/verification-evidence` (`main` `de0b94a`).

1. **Add focused public-API integration suite `tests/test_it_sir_provider.py`** (source-independent, offline transport stubs + packaged catalogue):
   - **Lazy declaration import:** Verify in a fresh subprocess that importing `rivretrieve._internal.providers.it_sir.declaration` leaves `{m for m in sys.modules if m.startswith("rivretrieve._internal.providers.it_sir.")} == {"rivretrieve._internal.providers.it_sir.declaration"}` (so `config`, `fetch`, `parse`, `series`, `annotations`, `origins`, and `generate_catalogue` remain unloaded), and that accessing `declaration.observations.stages` loads the live stages cleanly.
   - **Public discovery & policy surface:** Verify `rr.providers()`, `rr.find(provider="it_sir", ...)`, `rr.products("it_sir")`, `rr.series(...)` (`370` series across `218` selectable stations), `rr.metadata(found, extra=True)` (`218` selectable stations), `rr.metadata_fields("it_sir")`, and `rr.policy("it_sir")` (including `ServicePolicyOverride` relaxation on `it_sir.portal`).
   - **Public retrieval across all three products:** Verify `rr.fetch` and `rr.fetch_by_provider` across `discharge_daily`, `stage_daily`, and `stage_daily_historical` (Italian decimal commas, canonical `m3/s` and `m` units alongside native `mc/s` and `m` `source_unit`, `time_zone="unknown"`, client-side date clipping, discontinuous internal gap `EMPTY` + `COMPLETE`, post-tail `UNRESOLVED`).
   - **Public annotations & narrowing:** Verify `rr.annotations(result)` and `result.to_polars(annotations=...)` expose `it_sir.quality` measured and unmeasured (`;;@`, `value;@`, `;;A`) slots and blank `"" -> None`, and verify `rr.pick` preserves data and identity cleanly.
   - **Bundle & cache round-trips:** Verify `rr.to_bundle` / `rr.from_bundle` preserves `data`, `source_series`, `outcomes`, `inventories`, and annotations; verify `cache="refresh"` followed by `cache="reuse"` performs zero second-call HTTP requests (confirming `ProviderConfig.cache = None` uses RivRetrieve's standard persistent cache); verify `cache="bypass"` re-fetches.
   - **UTC conversion refusal:** Verify `rr.to_utc(result)` raises `FatalContractError` on a non-empty `it_sir` result (and optionally on an unmeasured-slot-only result) because `it_sir` rows carry `time_zone="unknown"`.
   - **Failure & boundary isolation through `rr.fetch`:** Verify `0`-row header-only CSVs produce `OutcomeStatus.UNRESOLVED` + `InventoryCompleteness.INCOMPLETE`, malformed / `0`-byte non-CSV payloads emit `source.unsupported_structure`, and HTTP `500` on one station stays `OutcomeStatus.FAILED` without corrupting a sibling station's successful result in the same `rr.fetch` call.

2. **Enroll `it_sir` in four runtime shared contract test suites:**
   - `tests/test_boundary_probe_harness.py`: Add `(ProviderId("it_sir"), ProductId("discharge_daily"))`, `(ProviderId("it_sir"), ProductId("stage_daily"))`, and `(ProviderId("it_sir"), ProductId("stage_daily_historical"))` (mandatory once `declaration.py` promotes to `LiveStages`).
   - `tests/test_provider_service_policies.py`: Add `test_it_sir_service_policy_uses_overridable_recommendation` asserting `it_sir.portal` (`operations=("observations", "catalogue_capture")`, `1.25 s`, `max_in_flight=1`, `"no numeric rate limit"` in `notes`, overridable via `ServicePolicyOverride`) and `it_sir.geoserver` (`operations=("catalogue_capture",)`).
   - `tests/test_public_representative_source_series.py`: Enroll `it_sir` under `@pytest.mark.recorded("maintenance/observations/it_sir/retrieval")` replaying `TOS01004005` `discharge_daily` (`2023-08-27`..`2023-08-29`) through `rr.to_bundle`/`rr.from_bundle` -> `rr.fetch(..., cache="refresh", receipts=True)` -> `rr.fetch(..., cache="reuse", receipts=True)` -> `rr.to_bundle`/`rr.from_bundle`.
   - `tests/test_series_memoization.py`: Add memoization identity checks for `it_sir`'s `@lru_cache` helpers `product_facts` and `product_identity`, and confirm `source_series(...).facts[0]` and `source_series(...).identity` share identity across calls/stations.

---

## 3. Repository Facts & Constraints

- `it_sir` has no live capture CLI (`generate_catalogue.py` is offline-only over retained Step 1–2 recordings), so no `build_publisher_transport` capture CLI work is required.
- All runtime modules under `src/rivretrieve/_internal/providers/it_sir/` must remain free of direct HTTP client imports (`TID251` enforced by `ruff` and `tests/test_provider_architecture_contracts.py`).
- `tests/test_provider_architecture_contracts.py`, `tests/test_provider_declaration.py`, `tests/test_provider_service_policies.py`, `tests/test_public_policy_wiring.py`, and `tests/test_discovery.py` all run automatically over `BUILTIN_PROVIDER_IDS` and must pass without regressing any other provider.
- Do not modify packaged `catalogue/` artifacts in Step 5; catalogue rebuild parity stays unchanged from Step 3.

---

## 4. Observable Evidence of Success

1. `declaration.py` uses `LiveStages(stages_loader=_load_stages)` with lazy imports and updated `_SIR_PORTAL_POLICY`; `parse.py` delegates row-frame assembly to shared `provider_series.build_rows_frame`; `docs/_generated/reference-tables.md`, `docs/request-policies.md`, `docs/scripts/coverage_map.py`, and `README.md` are synced with the live capability.
2. Local validation passes cleanly on the candidate commit and post-merge on `port/it-sir`:
   - `pytest` on `tests/test_it_sir_provider.py`, `tests/test_it_sir_retrieval.py`, `tests/test_it_sir_series.py`, `tests/test_it_sir_catalogue.py`, `tests/test_boundary_probe_harness.py`, `tests/test_provider_service_policies.py`, `tests/test_provider_declaration.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_public_policy_wiring.py`, `tests/test_series_memoization.py`, `tests/test_discovery.py`, `tests/test_documentation.py`, `tests/test_coverage_map.py`, and `tests/test_reference_contracts.py`.
   - `python scripts/generate_reference.py --check`, `ruff check`, `ruff format --check`, and `ty check src/rivretrieve/_internal/providers/it_sir/`.
   - One-off local live-parsing throughput sanity check recorded in verification output.
3. Controlled `verify.py` certification passes against merged `RivRetrieve/verification-evidence` `main` (`de0b94a` or newer) covering both `tests/test_it_sir_retrieval_recorded.py` and `tests/test_public_representative_source_series.py` (with the `it_sir` parameter exercising `maintenance/observations/it_sir/retrieval` and private cohort `it_sir_retrieval`).
4. Independent adversarial review of the Step 5 PR passes with zero unresolved blocking findings, PR merges to `port/it-sir` (never `main`) with passing CI and `closingIssuesReferences == []`, and `#1518` is commented and explicitly closed (`COMPLETED`) only after post-merge verification on `port/it-sir`.

---

## 5. Explicit Exclusions (Deferred to Steps 6–8)

- **Step 6 (`#1519` — *Verification*):** Packaging and catalogue-snapshot test enrollments (`tests/test_package.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_station_metadata_packaging.py`, `tests/test_catalogue_lazy_pushdown.py`), `uv run python docs/scripts/metadata_fields.py --check`, live network verification probes against `www.sir.toscana.it`, and external/CAMELS observational comparison.
- **Step 7 (`#1520` — *User documentation*):** Expanding `docs/providers/it_sir.md` from its Step 2/3 catalogue-only stub to full live user documentation, updating `docs/README.md` / `mkdocs.yml` navigation, and refreshing generated coverage-map PNG figures.
- **Step 8 (`#1521` — *Final review*):** Final manual review stop gate, merge of `port/it-sir` to `main`, and updating `#870`.
