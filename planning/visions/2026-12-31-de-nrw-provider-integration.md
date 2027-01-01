# Vision: Germany (North Rhine-Westphalia) LANUK OpenGeodata (`de_nrw`) — Provider Integration

- **Associated Effort:** [RivRetrieve/RivRetrieve#1781](https://github.com/RivRetrieve/RivRetrieve/issues/1781) (Step 5 of Program [RivRetrieve/RivRetrieve#461](https://github.com/RivRetrieve/RivRetrieve/issues/461), tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Target branch:** `port/de-nrw` in `RivRetrieve/RivRetrieve` (never `main`); no `RivRetrieve/verification-evidence` edits are expected (existing `main` revision `b8e6813a` already certifies `de_nrw`).
- **Prior completed visions on `port/de-nrw`:**
  - Step 1: `planning/visions/2026-12-31-de-nrw-source-scope-and-access.md` (PR `#1788`, `#1771` closed)
  - Step 2: `planning/visions/2026-12-31-de-nrw-station-catalogue-and-metadata.md` (PR `#1791` / `#1796`, `#1777` closed)
  - Step 3: `planning/visions/2026-12-31-de-nrw-series-identity-and-physical-meaning.md` (PR `#1800` / `#1809`, `#1778` closed; `RivRetrieve/verification-evidence#345` merged at `b8e6813a`)
  - Step 4: `planning/visions/2026-12-31-de-nrw-retrieval-behavior.md` (PR `#1814` / `#1816`, `#1779` closed, `port/de-nrw` at `f4dcc9ca`)
- **Completion designation:** Implementing and verifying this vision completes Effort [#1781](https://github.com/RivRetrieve/RivRetrieve/issues/1781). Do not tick [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) to `[x]` (it remains `- [ ] 🚧` until Step 8 merges into `main`).

---

## 1. Objective and Why It Matters

Connect `de_nrw`'s completed Step 2–4 components (certified Format v4 catalogue, Step 3 `PhysicalFacts`, Step 4 `discovery.py`, `config.py`, and two-pass streaming `bulk.py`) into RivRetrieve's public discovery and observation APIs through lazy `BulkStore` registration in `src/rivretrieve/_internal/providers/de_nrw/plugin.py`, with **zero shared-engine edits**.

Until Step 5, `de_nrw` remains `CatalogueOnly()` so discovery works offline while observation retrieval is disabled. Wiring `BulkStore` into `PLUGIN` activates the full public workflow (`rr.download("de_nrw")`, `rr.cache_status`, `rr.audit_cache`, `rr.find`, `rr.fetch`, `rr.series`, `rr.to_bundle` / `rr.from_bundle`, `rr.clear_cache`) and proves end-to-end public-API correctness, lazy-import isolation, and failure isolation ahead of Step 6's live & EStreams verification.

---

## 2. Scope Boundaries and Explicit Exclusions

- **In scope:**
  - `src/rivretrieve/_internal/providers/de_nrw/plugin.py`: replace `observations=CatalogueOnly()` with lazy `BulkStore(config_loader=_load_config, download=_download, compile=_compile)` matching the `es_cedex/plugin.py` and `cl_dga/plugin.py` pattern.
  - End-to-end public-API integration, lazy-import, failure-isolation, and Step 4 defensive follow-up tests (`tests/test_de_nrw_integration.py` or extending `tests/test_de_nrw_retrieval.py`).
  - Controlled `verify.py --catalogue-inputs` regression check against `RivRetrieve/verification-evidence` `main` (`b8e6813a`) confirming Step 3 catalogue certification and private source tests remain green after switching `PLUGIN.observations` to `BulkStore`.
- **Explicit exclusions:**
  - **Zero shared-engine edits:** Do not modify files outside `src/rivretrieve/_internal/providers/de_nrw/` and `tests/` on `port/de-nrw`. Verified in `driver/orchestration.py` (`drive_store`) that compiled-store selection reads `manifest.series` directly and filters by `scope.matches_facts(fact)`, so two-segment `+01:00` and legacy naive `"unknown"` rows work through `rr.fetch(...)` natively.
  - **Live full-archive download & EStreams hydrological verification:** Belong to **Step 6 ([`#1782`](https://github.com/RivRetrieve/RivRetrieve/issues/1782))** (using local EStreams at `/Users/nascimth/Documents/data/EStreams`).
  - **User-facing documentation (`docs/providers/de_nrw.md`):** Belongs to **Step 7 ([`#1783`](https://github.com/RivRetrieve/RivRetrieve/issues/1783))**.
  - **`hygon/` (*Hydrologische Rohdaten*):** Excluded from v1.

---

## 3. Settled Integration Contracts

### 3.1 Lazy `BulkStore` Registration (`src/rivretrieve/_internal/providers/de_nrw/plugin.py`)
- Replace `CatalogueOnly()` with `BulkStore(config_loader=_load_config, download=_download, compile=_compile)`:
  - `_load_config() -> ProviderConfig`: lazily imports `from .config import config` and returns `config`.
  - `_download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]`: lazily imports `from . import bulk` and delegates to `bulk.download_de_nrw_history(request.destination, today=request.today, probe=request.probe, transfer=request.transfer, previous_source_vintage=request.previous_source_vintage, max_in_flight=request.max_in_flight)`.
  - `_compile(request: BulkCompileRequest) -> ValidatedStore`: lazily imports `from . import bulk`, rejects any non-`None` `request.source_vintage` with `ValueError`, and calls `bulk.compile_de_nrw(bulk.DeNrwCompileRequest(publisher_artifacts=request.publisher_artifacts, destination=request.destination, built_at=request.built_at, compiler_version=request.compiler_version, transaction=request.transaction, free_space_probe=request.free_space_probe, require_complete_catchments=True))`.
- **Lazy-import boundary:** `plugin.py` MUST NOT eagerly import `bulk`, `config`, `discovery`, `series`, `catalogue_build`, `generate_catalogue`, or `origins` at module load time (use `if TYPE_CHECKING:` for `ProviderConfig` and `ValidatedStore`). Discovery verbs (`rr.providers`, `rr.find`, `rr.policy`) must load only `plugin.py` and the packaged Format v4 catalogue.
- **Service policy:** Keep the existing `_OPENGEODATA_POLICY` (`service_id="de_nrw.opengeodata_nrw"`, `host_origins=("https://www.opengeodata.nrw.de",)`, `operations=("bulk_index", "bulk_download", "catalogue_capture")`, `minimum_interval_seconds=0.25`, `max_in_flight=2`, `stream_read_timeout_seconds=120.0`, `stream_chunk_bytes=262_144`).

### 3.2 End-to-End Public-API & Defensive Test Coverage
Add focused offline tests (`tests/test_de_nrw_integration.py` and/or `tests/test_de_nrw_retrieval.py`) exercising:
1. **Full public `BulkStore` lifecycle (mocked `HttpClient` across all 16 baseline catchments):**
   - `rr.download("de_nrw")` → `rr.cache_status("de_nrw")` (`StorePresence.PRESENT`, `source_vintage is None`) → `rr.audit_cache("de_nrw")` → `rr.find(provider="de_nrw", ...)` → `rr.fetch(..., receipts=True, on_issue="raise")` → `rr.series(res)` → `rr.to_bundle` / `rr.from_bundle` → `rr.clear_cache("de_nrw")` (`StorePresence.ABSENT`).
   - Verify multi-unit conversion (`m³/s`, `l/s` → `m3/s`; `cm`, `mm`, `m` → `m`), negative stage preservation, `PUBLISHED_NULL` (`NA`) rows, and `StoreExcerptReceipt` parity (`ReceiptAuthorship.STORE_EXCERPT`, `source_vintage is None`, verbatim retained `hydro.station_name` and `hydro.value`).
2. **Two-segment `time_zone` filtering through public `rr.fetch`:**
   - Unfiltered `rr.find(provider="de_nrw", station="3448310000300", quantity="stage")` retrieves legacy naive `"unknown"` rows (and `+01:00` rows if present).
   - `rr.find(provider="de_nrw", station="3448310000300", quantity="stage", time_zone="+01:00")` restricts returned facts strictly to `+01:00` (excluding naive `"unknown"` rows).
3. **Failure isolation & store lifecycle guards:**
   - Missing compiled store (`RIVRETRIEVE_CACHE_DIR` empty): `rr.fetch(..., on_issue=policy)` across `raise`, `warn`, and `ignore` emits `bulk.store_missing` + `OutcomeStatus.UNRESOLVED` with zero network calls and zero directory creation.
   - Empty date window on a present store returns `OutcomeStatus.EMPTY` (not a failure).
   - `rr.fetch(..., cache="refresh")` explicitly raises `FatalContractError` pointing to `rivretrieve.download("de_nrw")`.
   - Failed refresh (`HTTP 503` during a second `rr.download("de_nrw")`) raises `FatalContractError` while preserving the existing committed valid store intact.
   - Non-`None` `source_vintage` passed to `plugin._compile` raises `ValueError`.
4. **Cold lazy-import isolation:**
   - Verify (e.g., via fresh subprocess or `sys.modules` audit) that importing `de_nrw.plugin` and running `rr.find(provider="de_nrw")` / `rr.policy("de_nrw")` does not load `de_nrw.bulk`, `de_nrw.config`, `de_nrw.discovery`, `de_nrw.catalogue_build`, `de_nrw.generate_catalogue`, or `de_nrw.origins`.
5. **Step 4 review follow-up defensive tests:**
   - `DeNrwCompileRequest` errors on empty `publisher_artifacts`, duplicate path, duplicate URL, and non-`None` `source_vintage`.
   - `discovery.py` errors on malformed JSON and duplicate ZIP filename across datasets.
   - `bulk.py` rejection of surrounding whitespace on `station_no`, same-timestamp mixed-timezone (`+01:00` vs naive) duplicate rows, and abandoned-iterator SQLite + spill-directory cleanup (matching `test_es_cedex_bulk.py`).

---

## 4. Externally Observable Evidence of Success

- `src/rivretrieve/_internal/providers/de_nrw/plugin.py` registers `PLUGIN.observations` as lazy `BulkStore(config_loader=..., download=..., compile=...)` with zero shared-engine changes and zero eager runtime/offline imports.
- All `de_nrw` tests and cross-provider offline `--logic-only` suites (`test_package.py`, `test_provider_service_policies.py`, `test_catalogue_lazy_pushdown.py`, `test_frequency.py`, `test_station_metadata_areas.py`, `test_catalogue_evidence.py`, `test_bulk_series_outcomes.py`, `test_source_series_bulk.py`, `test_missing_bulk_outcomes.py`) pass.
- `ruff check` (including `TID251`) and `docs/scripts/metadata_fields.py --check` pass.
- Controlled `verify.py --catalogue-inputs` against `RivRetrieve/verification-evidence` `main` (`b8e6813a`) passes (`test_catalogue_origin_certification.py` + `test_station_metadata_areas.py` `-k de_nrw` + `49/49` private source tests), with heavy ephemeral `verify.py` directories cleaned immediately after inspection.
- Independent review passes, PR merges into `port/de-nrw`, merged target is verified, and `#1781` is closed (`COMPLETED`) with a safe public handoff for Step 6 (`#1782`).

---

## 5. Material Remaining Uncertainty

- None for Step 5's offline integration boundary. Live full-network 262-ZIP compilation timing/footprint and independent hydrological parity against EStreams (`/Users/nascimth/Documents/data/EStreams`) are explicitly scoped to Step 6 (`#1782`).
