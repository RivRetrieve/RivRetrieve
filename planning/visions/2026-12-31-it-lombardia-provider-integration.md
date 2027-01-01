# Italy (Lombardy) `it_lombardia` — Step 5: Provider integration

- **Program:** [RivRetrieve/RivRetrieve#1305](https://github.com/RivRetrieve/RivRetrieve/issues/1305) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Effort issue:** [RivRetrieve/RivRetrieve#1697](https://github.com/RivRetrieve/RivRetrieve/issues/1697) (*Italy (Lombardy) port: 5. Provider integration*)
- **Completion scope:** Verified completion of the Step 5 deliverables and bounded live smoke check below completes Effort `#1697` (marking `#1697` closed only); publishing this vision alone does not. Program `#1305` remains open and `#870` remains `- [ ] 🚧` until Step 8 final review and merge to `main`.
- **Target branch:**
  - `RivRetrieve/RivRetrieve`: **`port/it-lombardia`** (never `main`; zero shared-engine edits). `port/it-lombardia` currently stands at `f35bb519` (Step 4 PR `#1768`), containing all Step 2–4 runtime modules and Format v4 catalogue artifacts under `src/rivretrieve/_internal/providers/it_lombardia/` (`__init__.py` docstring-only, `plugin.py` currently `CatalogueOnly()` with two-tier `it_lombardia.socrata` `PublisherServicePolicy`, `series.py`, `config.py`, `fetch.py`, `parse.py`, `origins.py`, `catalogue_build.py`, `generate_catalogue.py`, and `catalogue/` including croissant-verified `sensor_ids.json`).
- **Prior completed Efforts:**
  - Step 1 (`#1693`, closed): [planning/visions/2026-12-30-it-lombardia-source-scope-and-access.md](2026-12-30-it-lombardia-source-scope-and-access.md) (PR `#1703`), `RivRetrieve/verification-evidence#320`.
  - Step 3 (`#1695`, closed): [planning/visions/2026-12-30-it-lombardia-series-identity-and-physical-meaning.md](2026-12-30-it-lombardia-series-identity-and-physical-meaning.md) (PR `#1739`), `RivRetrieve/verification-evidence#328`, `RivRetrieve/RivRetrieve#1749`.
  - Step 2 (`#1694`, closed): [planning/visions/2026-12-30-it-lombardia-station-catalogue-and-metadata.md](2026-12-30-it-lombardia-station-catalogue-and-metadata.md) (PR `#1756`), `RivRetrieve/verification-evidence#335`, `RivRetrieve/RivRetrieve#1762`.
  - Step 4 (`#1696`, closed): [planning/visions/2026-12-31-it-lombardia-retrieval-behavior.md](2026-12-31-it-lombardia-retrieval-behavior.md) (PR `#1766`), `RivRetrieve/verification-evidence#338`, `RivRetrieve/RivRetrieve#1768`.
- **Reference guides:** Follow [Step 5 of the provider-port guide](../../docs/maintenance/provider-ports.md#5-provider-integration), [Use a dedicated port branch](../../docs/maintenance/provider-ports.md#use-a-dedicated-port-branch), and [Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine).

---

## 1. Objective and Why It Matters

Connect `it_lombardia`'s already-implemented Format v4 catalogue, semantic layer (`series.py`), and Socrata SODA 2.1 retrieval modules (`config.py`, `fetch.py`, `parse.py`, `it_lombardia.socrata` `PublisherServicePolicy`) into RivRetrieve's public discovery and observation APIs via lazy `LiveStages` in `plugin.py`, verified with an offline public-API integration suite and a bounded live `rr.fetch(...)` smoke run against `https://www.dati.lombardia.it`.

Currently `plugin.py` keeps `observations=CatalogueOnly()` (by design from Steps 2 and 4), so `rr.find(provider="it_lombardia")` works while `rr.fetch(...)` is not yet wired. Step 5 completes live runtime integration across all four products (`stage_validated`, `stage_live`, `discharge_validated`, `discharge_live`) with zero shared-engine edits, leaving Step 6 (`#1698`) cleanly focused on retained-evidence certification and external EStreams comparison and Step 7 (`#1699`) on user documentation.

---

## 2. Settled Design Decisions & Integration Contract

### 2.1 Full 4-Product Lazy `LiveStages` Wiring (`plugin.py`)

Update `src/rivretrieve/_internal/providers/it_lombardia/plugin.py` (following `src/rivretrieve/_internal/providers/it_arpae/plugin.py` and `es_aca/plugin.py`):

- Replace `CatalogueOnly()` with `LiveStages(stages_loader=_load_stages)` activating all four products (`stage_validated`, `stage_live`, `discharge_validated`, `discharge_live`) at once.
- `_load_stages()` lazily imports `config`, `window_declarations`, `ItLombardiaRequestPlanner`, `load_sensor_ids`, `parse`, and `parse_group` ONLY when observation stages are loaded:
  - Loads `sensor_ids = load_sensor_ids(_CATALOGUE_DIR)` once (verified against `catalogue/croissant.json` digest).
  - Binds `sensor_ids` into `ItLombardiaRequestPlanner(sensor_ids=sensor_ids)` and thin wrappers `_bound_parse(payload, cfg)` and `_bound_parse_group(payload, pair_payloads, cfg)` matching the shared driver's `PlannedAcquisitionProvider` / `SharedParseProvider` signatures (`parse.py`'s `parse` and `parse_group` take keyword-only `sensor_ids=...` and read `known_series` directly from `Payload.known_series`).
  - Returns a `_Stages` class exposing `observation_source = "live"`, `config`, `window_declarations`, `request_planner`, `parse`, and `parse_group`.
- Keep `plugin.py` completely free of eager top-level imports of `config`, `fetch`, `parse`, `series`, `origins`, `catalogue_build`, or `generate_catalogue`, and keep `__init__.py` docstring-only so cold discovery/metadata/policy calls never import runtime or maintainer modules.
- Preserve existing `optional_credentials=("IT_LOMBARDIA_APP_TOKEN",)`, `CredentialHeaderBinding("IT_LOMBARDIA_APP_TOKEN", "X-App-Token", ("https://www.dati.lombardia.it",))`, and `service_policies=(_SOCRATA_POLICY,)` unchanged.
- Update the existing `assert isinstance(PLUGIN.observations, CatalogueOnly)` check in `tests/test_it_lombardia_retrieval.py` to `assert isinstance(PLUGIN.observations, LiveStages)`.

### 2.2 Offline Public-API Integration Test Suite (`tests/test_it_lombardia_integration.py`)

Add `tests/test_it_lombardia_integration.py` (following `tests/test_es_aca_integration.py`, using `pytest.mark.usefixtures("reuse_packaged_catalogues")` and an injected offline stub `HttpClient` with zero network access):

1. **Public discovery, policy, and lazy-import boundary:**
   - `rr.providers()` lists `it_lombardia` with `required_credentials == []`, `optional_credentials == ["IT_LOMBARDIA_APP_TOKEN"]`, and `access == "open (anonymous)"` when `IT_LOMBARDIA_APP_TOKEN` is unset (isolating env/`.env` via `monkeypatch.delenv` + `chdir(tmp_path)`) or `"open (keyed)"` when set.
   - `rr.products(provider="it_lombardia")` returns all 4 products (`stage_validated`, `stage_live`, `discharge_validated`, `discharge_live`).
   - `rr.find(provider="it_lombardia")` yields `80` unique stations and `230` station-product rows; `rr.metadata(sel, extra=True)` yields `80` rows with `station_name`, `provincia`, and extra-only `quota`.
   - `rr.policy("it_lombardia", auth_tier=AuthTier.ANONYMOUS)` resolves `it_lombardia.socrata` at `1.15 s` / `max_in_flight=1`, `rr.policy("it_lombardia", auth_tier=AuthTier.KEYED)` resolves `1.0 s` / `max_in_flight=2`, and both tiers reject `< 1.0 s` overrides with `PolicyViolationError`.
   - Fresh-subprocess check (`PYTHONPATH=src`) verifying that `rr.providers()`, `rr.policy("it_lombardia")`, `rr.find(provider="it_lombardia")`, `rr.metadata(sel)`, `rr.metadata_fields("it_lombardia")`, `rr.describe("it_lombardia")`, and `rr.provenance("it_lombardia")` load `plugin.py` without importing `config`, `fetch`, `parse`, `series`, `origins`, `catalogue_build`, or `generate_catalogue`.
2. **Multi-decade validated `rr.fetch(...)`, unit conversion, annotations, cache reuse & store integrity:**
   - End-to-end `rr.fetch(...)` spanning disjoint archive decade tables (`xubc-puka` + `gsyu-uxt3` + `3e8b-w7ay` for `stage_validated` and/or `3iu8-z7xf` + `rdbp-83r6` + `ujnt-2rtf` for `discharge_validated`).
   - Verify `cm` → `m` stage conversion, `m3/s` discharge verbatim preservation, fixed `+01:00` CET timestamps, `stato="7"` dry-bed zero retained in `result.data` and `result.to_polars(annotations=True)` (measured rows only), and unmeasured quality codes (`160`, `201`, etc.) excluded from `result.data` and `result.to_polars(annotations=True)` while reported in `rr.annotations(result)` summary (`unmeasured_count`) and preserved as `measured=False` slots in `rr.annotations(result, schema="it_lombardia.validated_observation")`.
   - Verify `cache="reuse"` serves a repeat `rr.fetch(...)` with zero HTTP calls and exact data/annotation parity, and verify `StoreRoot` integrity (`inspect_integrity`).
3. **Cross-product live `647i-nhxk` `rr.fetch(...)` & sentinel rules:**
   - End-to-end `rr.fetch(...)` requesting `stage_live` + `discharge_live` together on the same window, verifying one batched `647i-nhxk` request with `idsensore IN (...)` and `idoperatore = '1'`.
   - Verify `-999 cm` (`-9.99 m`) is preserved on `stage_live` when `stato="VA"`, `-999` is masked as unmeasured on `discharge_live`, `-9999` and `stato="NA"` are masked as unmeasured on both, `rr.series(result)` reports `statistic="mean"`, `result.to_polars(annotations=True)` attaches `stato` and `idoperatore` onto measured rows, and `rr.annotations(result, schema="it_lombardia.live_observation")` preserves both measured rows and `measured=False` unmeasured slots.
4. **Optional credential header binding (`IT_LOMBARDIA_APP_TOKEN` → `X-App-Token`):**
   - Verify through public `rr.fetch(...)` (using a stubbed sender on real `HttpClient` or credential-header verification) that when `IT_LOMBARDIA_APP_TOKEN` is set in the environment, `X-App-Token` is sent to `https://www.dati.lombardia.it` and the keyed policy tier (`1.0 s` / `max_in_flight=2`) is selected, and when unset, no `X-App-Token` header is sent and the anonymous tier (`1.15 s` / `max_in_flight=1`) applies.
5. **Multi-page `:id` keyset pagination, empty windows, and failure isolation:**
   - Verify multi-page `:id` keyset pagination through `rr.fetch(...)` returns complete combined observations and annotations.
   - Verify pre-1998 collapsed archive queries and pre-retention `647i-nhxk` `[]` responses settle cleanly as `OutcomeStatus.EMPTY` with `InventoryCompleteness.COMPLETE` and zero issues.
   - Verify failure isolation: when one batch/station fails (e.g., transport failure, HTTP `400`, malformed JSON, or repeated `:id` cursor cycle) while another independent batch in the same `rr.fetch(...)` succeeds, the successful station-product's observations and annotations are still delivered intact while the failing batch reports `FAILED`/`UNRESOLVED` and its error issue without leaking partial rows.

### 2.3 Bounded Live `rr.fetch(...)` Smoke Verification (One-Off During Step 5 Verification)

After offline tests pass, execute a bounded one-off live smoke script (not committed as a network-dependent pytest test) calling the public `rr.fetch(...)` API directly against `https://www.dati.lombardia.it` (honoring `Crawl-delay: 1`, using a temporary cache directory):
- Query all four products (`stage_validated`, `discharge_validated`, `stage_live`, `discharge_live`) for 1–2 co-located active stations (e.g., station `871` *Pavia Ponte Coperto* / `818` *Cremona*) over a 2-day validated window (e.g., `2024-01-01..2024-01-02`) and a 2-day recent live window (e.g., `2026-12-28..2026-12-29`).
- Verify non-empty canonical observations (`unit == "m"` for stage, `unit == "m3/s"` for discharge, `time_zone == "+01:00"`), populated observation annotations (`it_lombardia.validated_observation` / `it_lombardia.live_observation`), zero issues, and a zero-HTTP second `rr.fetch(..., cache="reuse")` hit.
- Delete the temporary cache directory and any scratch smoke script immediately after recording the observed smoke verification results in the PR summary.

---

## 3. Verification Criteria

Before merging the Step 5 PR into `port/it-lombardia` and closing `#1697`:
1. All targeted and contract pytest suites pass with `PYTHONPATH=src`:
   - `tests/test_it_lombardia_integration.py`
   - `tests/test_it_lombardia_retrieval.py`
   - `tests/test_it_lombardia_series.py`
   - `tests/test_it_lombardia_catalogue.py`
   - `tests/test_provider_service_policies.py`
   - `tests/test_provider_plugin_contract.py`
   - `tests/test_provider_declaration.py`
   - `tests/test_provider_architecture_contracts.py`
   - `tests/test_boundary_probe_harness.py`
   - `tests/test_catalogue_descriptor.py`
   - `tests/test_catalogue_lazy_pushdown.py`
   - `tests/test_package.py` (excluding retained-evidence-only test)
   *(Note: `tests/test_coverage_map.py` and `tests/test_reference_contracts.py` validate `README.md` / generated `docs/` tables against all `LiveStages` providers and are intentionally deferred until Step 7 `#1699` updates user documentation.)*
2. `ruff check`, `ruff format --check`, and `ty check` pass cleanly across all touched files and `src/rivretrieve/_internal/providers/it_lombardia/`.
3. Bounded live `rr.fetch(...)` smoke verification succeeds across all 4 products against live `https://www.dati.lombardia.it` with zero issues and verified `cache="reuse"`.
4. Independent code and test review passes with no unresolved blocking findings.
5. Target-branch verification on `port/it-lombardia` passes after merge, disposable worktrees/branches are removed, and Effort `#1697` only is closed.

---

## 4. Explicit Exclusions & Guardrails

- **No shared-engine edits:** Zero changes outside `src/rivretrieve/_internal/providers/it_lombardia/` and `tests/`.
- **No `verification-evidence` or `docs/` edits in Step 5:** Retained-evidence replay certification (`test_it_lombardia_recorded_public.py`, `verify.py`), `RivRetrieve/verification-evidence` retrieval tests, and EStreams benchmark comparison belong to Step 6 (`#1698`); user documentation belongs to Step 7 (`#1699`).
- **Branch and issue discipline:** Target `port/it-lombardia` only (never `main`); never use `Closes`/`Fixes`/`Resolves` in PRs or commits; keep `#1305` open and `#870` at `- [ ] 🚧`.

---

## 5. Open to Implementation

- Exact helper names, test grouping, and synthetic fixture payloads in `tests/test_it_lombardia_integration.py`.
- Exact 1–2 active stations and 2-day windows used in the one-off live smoke verification run.
