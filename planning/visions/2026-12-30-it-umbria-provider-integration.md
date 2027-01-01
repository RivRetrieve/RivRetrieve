# Italy (Umbria) Regione Umbria Servizio Idrografico (`it_umbria`) — Step 5: Provider integration

- **Program:** `RivRetrieve/RivRetrieve#1602` (tracked in `#870` as `- [ ] 🚧`)
- **Effort issue:** `RivRetrieve/RivRetrieve#1672` (**Italy (Umbria) port: 5. Provider integration**)
- **Target branch:** `port/it-umbria` (**never `main`**; zero shared-engine edits)
- **Prior visions on `port/it-umbria`:**
  - Step 1 (`#1668`, closed): `planning/visions/2026-12-30-it-umbria-source-scope-and-access.md`
  - Step 2 (`#1669`, closed): `planning/visions/2026-12-30-it-umbria-station-catalogue-and-metadata.md`
  - Step 3 (`#1670`, closed): `planning/visions/2026-12-30-it-umbria-series-identity-and-physical-meaning.md`
  - Step 4 (`#1671`, closed): `planning/visions/2026-12-30-it-umbria-retrieval-behavior.md`
- **Completion designation:** Implementing and verifying this vision on `port/it-umbria` (together with its paired `RivRetrieve/verification-evidence` `main` certification PR) completes Effort `#1672`. Program `#1602` remains open and tracker `#870` retains `- [ ] 🚧` until Step 8 final review and merge to `main`.

---

## 1. Objective and Why It Matters

Promote Italy (Umbria) Regione Umbria *Servizio Idrografico* (`it_umbria`) from a `CatalogueOnly()` discovery stub to a fully integrated, auto-discovered built-in `BulkStore` provider callable end-to-end through RivRetrieve's public API (`rr.policy("it_umbria")`, `rr.download("it_umbria")`, `rr.cache_status("it_umbria")`, `rr.audit_cache("it_umbria")`, `rr.find(provider="it_umbria", ...)`, `rr.fetch(...)`, `rr.to_bundle` / `rr.from_bundle`, and `rr.clear_cache("it_umbria")`) — strictly inside `src/rivretrieve/_internal/providers/it_umbria/`, generated docs, and tests, with **zero shared-engine edits** and **no new live captures**.

Steps 1–4 already built and certified every underlying component on `port/it-umbria` (`a405bd4a`) and `RivRetrieve/verification-evidence` `main` (`f964cbe`):
- Step 1 (`#1668`): CC-BY 4.0 licence/attribution, `BulkStore` access decision, and retained `it_umbria-access-2026-12-30-v1` (release `503997796`, including both CKAN `package_show` JSONs and both complete daily `storico` ZIPs).
- Step 2 (`#1669`): Packaged Format v4 catalogue (`52` kept river stations, `5` excluded non-river stations `EXCLUDED_NON_RIVER_IDS`, `285` station-product pairs, `EPSG:4326`, curated `COMUNE`/`PROVINCIA`/`LOCALITA` metadata).
- Step 3 (`#1670`): `series.py` contracts across all 6 daily products (`discharge_daily_{avgday,min,max}` in `mc/s` → `m3/s`, `stage_daily_{avgday,min,max}` in `m`; `AVGDAY` `statistic=NOT_ESTABLISHED` → `"unknown"` because `AVGDAY` equals `(MINDAY + MAXDAY) / 2` on `99.93%` / `97.01%` of non-flat days; `SOURCE_SILENT` temporal & stage vertical facts; `"NA"` → `ValueState.PUBLISHED_NULL`; verbatim extremes).
- Step 4 (`#1671`): `config.py` (`ProviderConfig`, format version 12, `required_free_bytes=500_000_000`) and `bulk.py` (`IT_UMBRIA_BULK_POLICY`, dynamic CKAN `package_show` ZIP discovery `discover_it_umbria_artifacts`, parallel download `download_it_umbria_history`, certified streaming compilation `compile_it_umbria` / `decode_it_umbria_batches` verified across all `3,157,362` rows of both retained `storico` ZIPs).

Step 5 connects these certified components into the public `ProviderPlugin` runtime, updates `provider.json` `bulk_observations` and packaged Format v4 catalogue artifacts, syncs generated request-policy docs (plus a baseline `docs/providers/it_umbria.md` page so all documentation checks stay green), and verifies the full public API lifecycle end-to-end both offline and against the complete retained `storico` ZIPs.

---

## 2. Repository Context and Contracts

1. **Lazy `BulkStore` registration (`tests/test_provider_architecture_contracts.py` & `docs/maintenance/provider-ports.md`):**
   - Built-in providers are discovered automatically from `src/rivretrieve/_internal/providers/<provider>/plugin.py` (`PLUGIN = ProviderPlugin(...)`); no central manifest edit is required.
   - `plugin.py` must stay free of eager imports from `bulk.py`, `config.py`, and maintainer modules (`catalogue_build.py`, `generate_catalogue.py`, `origins.py`), passing lazy callables through `BulkStore(config_loader=..., download=..., compile=...)`.
   - `test_registry_matches_declared_provider_kinds()` verifies that every `BulkStore` provider declares non-empty `service_policies`, registers in `rr.policy()`, binds `_store_config` and `_bulk_operations`, and keeps `_stages is None`.
   - Peer `BulkStore` plugin exemplars on `port/it-umbria`: `src/rivretrieve/_internal/providers/cl_dga/plugin.py` and `src/rivretrieve/_internal/providers/es_cedex/plugin.py`.
2. **`provider.json` `bulk_observations` convention across all four existing `BulkStore` providers (`ca_eccc`, `cl_dga`, `es_cedex`, `pl_imgw`):**
   - All active `BulkStore` providers set `provider_info["bulk_observations"]` to `"true: explicit download compiles ... into a local native observation store; retrieval reads that store without network access or implicit download; no authentication required"`.
   - Currently `src/rivretrieve/_internal/providers/it_umbria/generate_catalogue.py:306` still sets `"bulk_observations": "none"`, and `RivRetrieve/verification-evidence` `tests/source/test_it_umbria_catalogue.py:330` asserts `catalogue.provider_info["bulk_observations"] == "none"`.
3. **Documentation generation and link contracts (`scripts/generate_reference.py` & `tests/test_documentation.py`):**
   - Once `PLUGIN.service_policies` includes `IT_UMBRIA_BULK_POLICY`, `scripts/generate_reference.py` writes `| [\`it_umbria\`](providers/it_umbria.md) | \`it_umbria.ckan_bulk\` | public | \`bulk_index\`, \`bulk_download\` | 0.5 s | 2 | none | none |` into `docs/request-policies.md`.
   - `tests/test_documentation.py` enforces:
     - `test_generated_service_policies_table_is_current()` (table matches `scripts/generate_reference.py`),
     - `test_documentation_local_links_and_python_syntax()` (every local Markdown link resolves, including `providers/it_umbria.md`),
     - `test_provider_pages_document_request_policy_consistently()` (every built-in provider has `docs/providers/<provider_id>.md` containing a single `| Request policy |` table row with `` `rr.policy("<provider_id>")` `` and `](../request-policies.md#policies-by-provider)` and no legacy `../usage.md#request-policies-and-rate-limits` link).
   - `docs/request-policies.md` prose above the generated table currently states a stale count (`50` built-in services, whereas the existing table already has `53` rows covering `52` unique services because `us_usgs.waterdata` has `anonymous` and `keyed` rows); adding `it_umbria.ckan_bulk` brings the table to **`53` unique built-in services across `54` rows** and increases the streaming-defaults list from **four** to **five** services (adding `it_umbria.ckan_bulk` to both the `120.0 s` `stream_read_timeout_seconds` list and the `262,144`-byte `stream_chunk_bytes` list).
   - Two existing test assertions hardcode the service-policy table row count (`tests/test_documentation.py:249` and `tests/test_reference_contracts.py:238`, both currently `53` → must update to `54`).
   - `tests/test_reference_contracts.py` builds MkDocs with `strict=True`, which requires any file added under `docs/providers/` (`docs/providers/it_umbria.md`) to appear under `nav: -> Providers:` in `mkdocs.yml`.
   - `tests/test_coverage_map.py` (`test_catalogue_counts_match_readme_and_observation_capabilities`) dynamically compares non-`CatalogueOnly` plugins against `README.md` and `docs/scripts/coverage_map.py`; because `README.md` and the coverage map remain deferred to Step 7 (`#1674`), that single test is intentionally deferred to Step 7 rather than enrolling `it_umbria` in public coverage maps prematurely.
4. **Private evidence reuse (`RivRetrieve/verification-evidence` `main` @ `f964cbe`):**
   - Collection `it_umbria-access-2026-12-30-v1` (release `503997796`), `it_umbria-catalogue-2026-12-30-v1` (release `504058819`), and `it_umbria-native-2026-12-30-v1` (release `504081077`) already retain all raw originals and derived inputs needed for Step 5. **No new live captures or GitHub Releases are required.**

---

## 3. Settled Step 5 Contract and Decisions

### 3.1 Lazy `BulkStore` Wiring in `plugin.py` and Policy Ownership

- Move the `IT_UMBRIA_SERVICE_ID` (`"it_umbria.ckan_bulk"`) and `IT_UMBRIA_BULK_POLICY` definitions from `bulk.py` into `src/rivretrieve/_internal/providers/it_umbria/plugin.py` (importing only `OperatingRecommendation` and `PublisherServicePolicy` from `rivretrieve._internal.request_policy`, keeping `plugin.py` free of eager `bulk`, `config`, or maintainer imports).
- Re-export `IT_UMBRIA_SERVICE_ID` and `IT_UMBRIA_BULK_POLICY` from `bulk.py` (importing from `.plugin`, matching `PROVIDER_ID`) so existing Step 4 callers and tests (`bulk.IT_UMBRIA_BULK_POLICY`, `bulk.IT_UMBRIA_SERVICE_ID`) remain compatible.
- Upgrade `PLUGIN` in `plugin.py` from `CatalogueOnly()` to:
  - `observations=BulkStore(config_loader=_load_config, download=_download, compile=_compile)` where:
    - `_load_config()` lazily imports `from .config import config` and returns `config`.
    - `_download(request: BulkDownloadRequest)` lazily imports `from . import bulk` and delegates to `bulk.download_it_umbria_history(request.destination, today=request.today, probe=request.probe, transfer=request.transfer, previous_source_vintage=request.previous_source_vintage, max_in_flight=request.max_in_flight)`.
    - `_compile(request: BulkCompileRequest)` lazily imports `from . import bulk`, rejects non-`None` `request.source_vintage` with `ValueError`, and delegates to `bulk.compile_it_umbria(bulk.ItUmbriaCompileRequest(...))`.
  - `service_policies=(IT_UMBRIA_BULK_POLICY,)`
  - `required_credentials=()`

### 3.2 `provider.json` `bulk_observations` and Packaged Format v4 Catalogue Rebuild

- Update `src/rivretrieve/_internal/providers/it_umbria/generate_catalogue.py` `provider_info["bulk_observations"]` from `"none"` to:
  ```text
  true: explicit download compiles the publisher's historical daily discharge and stage ZIP archives into a local native observation store; retrieval reads that store without network access or implicit download; no authentication required
  ```
- Update the corresponding assertion in `RivRetrieve/verification-evidence` (`tests/source/test_it_umbria_catalogue.py`) in Phase A first.
- Rebuild and certify packaged Format v4 `src/rivretrieve/_internal/providers/it_umbria/catalogue/*` via controlled `verify.py --catalogue-inputs` against the merged Phase A `verification-evidence` `main` SHA so `rr.providers()` and `catalogue/provider.json` immediately reflect live `BulkStore` support.

### 3.3 Generated Policy Docs and Baseline `docs/providers/it_umbria.md`

- Run `scripts/generate_reference.py` to sync `docs/_generated/reference-tables.md` and `docs/request-policies.md`.
- Update the prose paragraphs in `docs/request-policies.md` above the generated table:
  - Update built-in service count to `53` built-in services (`54` rows in the generated table, since `us_usgs.waterdata` has both `anonymous` and `keyed` rows).
  - Update the streaming-defaults note from `four services` to `five services`, adding `it_umbria.ckan_bulk` to both the `120.0 s` list (alongside `ca_eccc.hydat`, `cl_dga.mop_bulk`, `es_cedex.cedex_portal`, and `pl_imgw.danepubliczne`) and the `262,144`-byte list (alongside `ca_eccc.hydat`, `cl_dga.mop_bulk`, and `es_cedex.cedex_portal`).
- Update the two hardcoded service-policy table row-count assertions from `53` to `54` in `tests/test_documentation.py` and `tests/test_reference_contracts.py`.
- Add a minimal, truthful baseline provider page at `docs/providers/it_umbria.md` and register its 1-line entry under `nav: -> Providers:` in `mkdocs.yml` so both `tests/test_documentation.py` (`test_documentation_local_links_and_python_syntax`, `test_provider_pages_document_request_policy_consistently`) and `tests/test_reference_contracts.py` (MkDocs `strict=True`) pass cleanly:
  - Standard summary table (`Provider: it_umbria`, `Country: Italy`, `Published by: Regione Umbria — Servizio Idrografico`, `Quantities`, `Stations in the catalogue: 52`, `Station metadata` linking `../station-metadata.md#fields-by-provider`, `Credentials: None`, `Request policy` referencing `` `rr.policy("it_umbria")` `` and `[Policies by provider](../request-policies.md#policies-by-provider)`, `Access`, `Terms` referencing CC-BY 4.0 and verbatim Italian attribution instruction, `Agency documentation`).
  - Concise factual sections on `BulkStore` usage (`rr.download("it_umbria")` + `rr.find` / `rr.fetch`), `AVGDAY` midrange semantics (`discharge_daily_avgday` / `stage_daily_avgday` with `statistic="unknown"`, excluded from `statistic="mean"`), temporal/vertical silence (`time_zone="unknown"`, no published vertical datum), and CC-BY 4.0 terms/citation — without claiming live-verified example outputs or duplicating Step 7's full user-guide polish.
- Verify `docs/scripts/metadata_fields.py --check` stays clean.

### 3.4 End-to-End Public API Test Coverage

- **Public offline integration tests (`tests/test_it_umbria_bulk.py` or a new `tests/test_it_umbria_integration.py`, plus `tests/test_it_umbria_catalogue.py` update):**
  - End-to-end public API lifecycle against a patched HTTP client and temporary `RIVRETRIEVE_CACHE_DIR` (`monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", ...)`, mirroring `tests/test_cl_dga_bulk.py` and `tests/test_es_cedex_bulk.py`):
    1. `rr.policy("it_umbria")` returns `it_umbria.ckan_bulk` with exact settled operating recommendation defaults (`0.5 s`, `max_in_flight=2`, `120.0 s`, `262,144 B`) and `rr.providers()` reports `it_umbria` with the `"true: ..."` `bulk_observations` description.
    2. `rr.cache_status("it_umbria")` starts `ABSENT` → `rr.download("it_umbria")` resolves both CKAN `package_show` endpoints and compiles both ZIPs → `rr.cache_status("it_umbria")` reports valid committed store (`source_vintage is None`) → `rr.audit_cache("it_umbria")` verifies exact compiled row count.
    3. `rr.find(provider="it_umbria", statistic="mean")` returns empty (protecting users from `AVGDAY` midrange conflation), while `rr.find(provider="it_umbria", station=..., product=...)` discovers `discharge_daily_{avgday,min,max}` and `stage_daily_{avgday,min,max}`.
    4. `rr.fetch(..., receipts=True, on_issue="raise")` reads from the compiled local store offline without network access:
       - Converts discharge `mc/s` → `m3/s` (factor `1.0`) and preserves stage `m`.
       - Preserves literal `"NA"` rows as `PUBLISHED_NULL` (`value=None`) distinctly from absent dates outside record span (empty window returns empty `ObservationResult` cleanly).
       - Preserves verbatim extremes (`-0.395 m3/s` discharge, `-291.8 m` / `+2621.44 m` stage), `time_zone="unknown"`, and CC-BY 4.0 licence/citation provenance.
       - Confirms excluded non-river stations (`74200`, `151800`, etc.) are not discoverable or returned.
    5. `rr.from_bundle(rr.to_bundle(result))` round-trips cleanly.
    6. `rr.fetch(..., cache="refresh")` fails closed on `BulkStore` (matching `cl_dga` / `es_cedex` contract).
    7. Failed `rr.download("it_umbria")` (simulated network/archive error on re-download) leaves the previously committed store intact and readable.
    8. `rr.clear_cache("it_umbria")` transitions `rr.cache_status("it_umbria").presence` back to `StorePresence.ABSENT`.
  - Lazy-import check confirming importing `rivretrieve._internal.providers.it_umbria.plugin` does not eagerly import `bulk`, `config`, `generate_catalogue`, or `catalogue_build`, and `plugin._compile` rejects non-`None` `source_vintage`.
- **Private full-archive public API certification (`RivRetrieve/verification-evidence`):**
  - Update `tests/source/test_it_umbria_catalogue.py` `bulk_observations` assertion to the exact new `"true: ..."` string.
  - Extend `tests/source/test_it_umbria_catalogue.py` (within `test_bulk_discovery_download_and_certified_store_compilation` or a sibling `@pytest.mark.governing` test bound to `it_umbria-access-2026-12-30-v1`) to execute the **public `rr.download("it_umbria")` → `rr.find` → `rr.fetch` pipeline** against the complete retained CKAN `package_show` JSONs and complete `storico` ZIPs (with `RIVRETRIEVE_CACHE_DIR` pointed at `tmp_path` and patched transport returning the retained bytes):
    - Verify `rr.audit_cache("it_umbria").rows_checked == 3_157_362`.
    - Verify `rr.find(provider="it_umbria", statistic="mean")` is empty.
    - Verify `rr.fetch` on witness stations (`77000` fan-out witness, `496000` negative discharge `-0.395 m3/s`, `451200` negative stage `-291.8 m`, upper stage spike `+2621.44 m`, `913200` `Elenco`-missing station) returns normalized `m3/s` / `m` units, `time_zone="unknown"`, preserved `"NA"` null rows, exact deduplicated row counts matching `Step3SeriesTruth`, and verified CC-BY 4.0 licence & verbatim Italian citation on `result.provenance`.
  - Append **Section 10 (Step 5: Provider integration and end-to-end public API certification)** to `research/it-umbria-source-access.md` and update `tests/test_it_umbria_catalogue_evidence.py`.

---

## 4. Scope Boundaries and Explicit Exclusions

- **Target branch:** `port/it-umbria` only (**never `main`**).
- **Zero shared-engine edits:** No changes to `src/rivretrieve/_internal/{bulk,client,driver,engine,registry,selection,store,transport,...}.py` or `scripts/`.
- **No new live captures or GitHub Releases:** Reuse existing collections `it_umbria-access-2026-12-30-v1`, `it_umbria-catalogue-2026-12-30-v1`, and `it_umbria-native-2026-12-30-v1`.
- **Deferred to Step 6 (`#1673`):** External/CAMELS-IT or independent observational verification, historical-depth live spot checks, and cross-provider parity checks.
- **Deferred to Step 7 (`#1674`):** Full user-facing documentation polish in `docs/providers/it_umbria.md` (including live-checked worked examples and the early-January rollover lag caveat), `README.md`, `docs/README.md`, and coverage-map updates (`docs/scripts/coverage_map.py` and `tests/test_coverage_map.py::test_catalogue_counts_match_readme_and_observation_capabilities`, which intentionally remains deferred until `README.md` and the coverage map enroll `it_umbria` in Step 7).

---

## 5. Two-Phase Delivery and Verification Plan

### Phase A — `RivRetrieve/verification-evidence` (`main` PR, independently reviewed & merged first)

1. Update `tests/source/test_it_umbria_catalogue.py` (`bulk_observations` `"true: ..."` assertion + full-archive public `rr.download` / `rr.audit_cache` / `rr.find` / `rr.fetch` verification against retained Step 1 originals).
2. Append Section 10 to `research/it-umbria-source-access.md` and update `tests/test_it_umbria_catalogue_evidence.py`.
3. Validate with `ruff format --check`, `ruff check`, `ty check`, `python -m archive validate`, `pytest -q tests/test_it_umbria_catalogue_evidence.py`, live `verify.py --catalogue-inputs` against the local Step 5 public branch, independent review, and merge into `verification-evidence` `main`.

### Phase B — `RivRetrieve/RivRetrieve` (`port/it-umbria` PR, independently reviewed & merged after Phase A)

1. Implement `plugin.py` (`BulkStore`, `IT_UMBRIA_BULK_POLICY`), `bulk.py` re-export, `generate_catalogue.py` `bulk_observations` update, baseline `docs/providers/it_umbria.md`, `mkdocs.yml` nav entry, row-count updates (`53` → `54`) in `tests/test_documentation.py` and `tests/test_reference_contracts.py`, and offline public API tests (`tests/test_it_umbria_bulk.py` / `tests/test_it_umbria_catalogue.py`).
2. Rebuild and certify Format v4 `src/rivretrieve/_internal/providers/it_umbria/catalogue/*` via controlled `verify.py --catalogue-inputs` against merged Phase A `verification-evidence` `main` (purging the heavy ephemeral directories immediately after inspecting summaries/logs).
3. Sync `docs/_generated/reference-tables.md` and `docs/request-policies.md` (`scripts/generate_reference.py`) and update `docs/request-policies.md` service count (`53` built-in services) and streaming-defaults prose (`five services`).
4. Pass `ruff format --check`, `ruff check`, `ty check src/rivretrieve/_internal/providers/it_umbria`, `docs/scripts/metadata_fields.py --check`, `tests/test_documentation.py`, `tests/test_reference_contracts.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_provider_plugin_contract.py`, `tests/test_provider_service_policies.py`, `tests/test_boundary_probe_harness.py`, `tests/test_package.py` (non-evidence checks), `tests/test_catalogue_lazy_pushdown.py`, `tests/test_frequency.py`, `tests/test_it_umbria_*.py`, and final controlled `verify.py --catalogue-inputs` (certifying both private source tests and public catalogue-origin checks).
5. Pass independent review, merge into **`port/it-umbria`**, run target-branch verification on merged `port/it-umbria`, clean up disposable worktrees/branches, post public Step 5 handoff on `#1672`, and close `#1672` (`COMPLETED`).

---

## 6. Externally Observable Evidence of Success

- `rr.policy("it_umbria")` returns `it_umbria.ckan_bulk` with exact Step 4 operating defaults, and `rr.providers()` reports `it_umbria` with `"true: ..."` `bulk_observations`.
- `rr.download("it_umbria")` → `rr.cache_status("it_umbria")` → `rr.audit_cache("it_umbria")` → `rr.find` → `rr.fetch` works end-to-end offline (and against the complete `3,157,362`-row retained `storico` ZIPs in `verification-evidence`) with normalized `m3/s` / `m` units, preserved `"NA"` `PUBLISHED_NULL` rows, `statistic="mean"` isolation from `AVGDAY`, CC-BY 4.0 provenance, bundle round-trip, `cache="refresh"` refusal, rollback safety on failed re-download, and `rr.clear_cache("it_umbria")`.
- `tests/test_provider_architecture_contracts.py`, `tests/test_provider_plugin_contract.py`, `tests/test_provider_service_policies.py`, `tests/test_boundary_probe_harness.py`, `tests/test_documentation.py`, `tests/test_reference_contracts.py`, `tests/test_it_umbria_*.py`, static checks (`ruff`, `ty`), and target-branch `verify.py --catalogue-inputs` all pass on merged `port/it-umbria` with zero shared-engine edits. (`tests/test_coverage_map.py::test_catalogue_counts_match_readme_and_observation_capabilities` stays deferred to Step 7 `#1674` alongside `README.md` and `docs/scripts/coverage_map.py`.)
- Effort `#1672` is closed (`COMPLETED`) with a safe public handoff pointing to Step 6 (`grill-me 1673`); `#1602` remains `OPEN` and `#870` remains `- [ ] 🚧`.

---

## 7. Material Risks and Implementation Discretion

- **Documentation test coupling:** `tests/test_documentation.py` runs `ast.parse` on every Python block in `docs/providers/*.md` and validates all local links and heading anchors. Any code block in baseline `docs/providers/it_umbria.md` must be valid Python, and every relative link/anchor must exist.
- **Open to implementation:** Exact prose layout of baseline `docs/providers/it_umbria.md` (within `test_documentation.py` contracts), whether public API lifecycle tests extend `tests/test_it_umbria_bulk.py` or live in a dedicated `tests/test_it_umbria_integration.py`, and whether the private full-archive `rr.download`/`rr.fetch` check extends `test_bulk_discovery_download_and_certified_store_compilation` or adds a sibling governing test in `tests/source/test_it_umbria_catalogue.py`.
