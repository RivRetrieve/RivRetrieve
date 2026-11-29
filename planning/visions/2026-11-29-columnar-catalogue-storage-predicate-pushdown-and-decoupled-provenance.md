# Columnar catalogue storage, predicate pushdown, and decoupled provenance

RivRetrieve will replace eager, all-provider in-memory catalogue loading and unpushed Pydantic materialization with columnar Parquet catalogues, Polars predicate pushdown, a Polars-backed selection representation, and explicit on-demand provenance access.

This vision implements the confirmed Step 1 direction for [issue #1134](https://github.com/RivRetrieve/RivRetrieve/issues/1134) on the dedicated integration branch `feat/1134-columnar-catalogue` (branched from `main` at `ebe8bddd`), **not** `main`. Publishing this document alone does not finish #1134 or start implementation. Merge authority to `main` is withheld: Step 1 implementation lands on `feat/1134-columnar-catalogue` and keeps #1134 open. A separate comprehensive documentation overhaul and fresh independent post-implementation verification pass is tracked in [issue #1137](https://github.com/RivRetrieve/RivRetrieve/issues/1137), blocked until Step 1 lands and is verified on `feat/1134-columnar-catalogue`. Step 2 also lands on `feat/1134-columnar-catalogue` and finishes the full overhaul by opening a PR from `feat/1134-columnar-catalogue` into `main` requesting `kratzert` as reviewer.

## Problem and desired outcome

Today, the first call to almost any public entry point (`providers`, `policy`, `products`, `find`, `fetch`, `fetch_by_provider`, `download`, `cache_status`, `clear_cache`, `audit_cache`, `recover_cache`) eagerly imports all built-in provider declarations and loads every provider's entire packaged catalogue into memory via `register_manifest()` ([registration.py](../../src/rivretrieve/_internal/providers/registration.py)) and `load_packaged_catalogue_artifact()` ([artifact.py](../../src/rivretrieve/_internal/catalogues/artifact.py)).

Measured locally on `main` prior to `si_arso` (`751b814c`, 21 built-in providers, ~75 MB on disk; `origin/main` at `ebe8bddd` now has 22 built-in providers including `si_arso` plus unmanifested `za_dws`):

- Loading all built-in catalogues adds **~960 MB RSS** locally (~632 MB and 44 s in #1134's reproduction), driven primarily by:
  - large `source_series.json` files (~52 MB on disk across providers; 30 MB for `usgs_nwis` expanding to +246 MB of Pydantic objects, 11 MB for `ch_foen`, 6 MB for `dk_vanda`, 2 MB each for `ee_est` and `pe_senamhi`);
  - full provenance graphs and runtime validation (`br_ana` +104 MB across 107k facts / 107k bindings / 426k external inputs, `fr_hubeau` +90 MB, `si_arso` 3.28 MB `provenance.json`, `au_bom` +103 MB temporary Python set overhead in `validate_catalogue_locators`).
- Even after loading, `_find()` ([selection.py](../../src/rivretrieve/_internal/selection.py)) strips physical and identity predicates before materializing `SourceSeries` and `InventorySnapshot` Pydantic objects. A global `rr.find(quantity="discharge", frequency="P1D")` + `rr.series(...)` reaches **3.49 GB RSS (+3.38 GB delta)** and ~9.7 s by materializing 479,858 `known_series`, 504,742 `inventories`, and 95,516 `locations` when only 126,238 series match.
- `rr.to_bundle()` on a single `br_ana` station produces a **1.86 MB ZIP** because it serializes all 426,662 provenance edges as JSON inside `manifest.json`.

Per-provider lazy loading alone would only fix small single-provider queries like `rr.find(provider="ee_est")`; it would still load hundreds of megabytes for single-station USGS queries, cross-provider station lookups, and multi-GB global queries.

The target architecture must make **every** discovery, inspection, and startup workload fast and low-memory:

- **Zero-catalogue verbs** (`providers()`, `policy()`, `cache_status()`, `clear_cache()`, `audit_cache()`, `recover_cache()`, and `download()` pre-checks) open zero catalogue data or provenance files.
- **Minimal-file verbs** (`products(provider=...)`) read only `products.parquet` for the target provider(s).
- **Targeted discovery** (`find(provider="ee_est")`, `find(provider="usgs_nwis", station="07374000", quantity="discharge", frequency="P1D")`, `find(station="07374000")`, `metadata(...)`) scans only matching providers, rows, and columns via Polars `scan_parquet` predicate pushdown.
- **Global filtered discovery** (`find(quantity="discharge", frequency="P1D")` → `series(...)` → `pick(...)`) stays compact in memory (columnar Polars representation) and fast end-to-end.
- **Bundles** stay tiny and fast by default while offering opt-in archival provenance retention.

## Scope boundaries and exclusions

- **In scope (Step 1):**
  - Packaged catalogue format v3 migration across all **22 built-in providers** on `origin/main` (`ebe8bddd`) **plus unmanifested `za_dws`** (23 packaged catalogues total).
  - Columnar storage replacing `source_series.json`, updated `format.json` (version 3), updated `croissant.json`, and updated shared publication/descriptor builders ([publication.py](../../src/rivretrieve/_internal/catalogues/publication.py), [descriptor.py](../../src/rivretrieve/_internal/catalogues/descriptor.py)).
  - Rectification of `provider.json` `license` and `citation` against `verified_catalogue_terms(provenance)` across all packaged catalogues, with CI and build-time enforcement.
  - Predicate-pushdown query engine for `find()`, `pick()`, `products()`, and `metadata()`, plus zero-catalogue-load paths for `providers()`, `policy()`, `fetch()`/`fetch_by_provider()`, and cache/bulk verbs.
  - Polars-backed `_Selection`, narrowed pushdown semantics, explicit `rr.provenance()` and `rr.bundle_provenance()`, and bundle format v6.
  - Deterministic structural I/O & pushdown tests plus a reproducible cold-process benchmark suite (`tests/benchmarks/catalogue_discovery.py`).
  - Minimal docstring and documentation updates strictly required to keep CI (`mkdocs build --strict`, API reference rendering in `docs/reference.md`, doctests, doc-drift checks) passing.
- **Explicitly excluded:**
  - **Issue #602 (typed / provider-specific station metadata)** is out of scope because `station_metadata.parquet` is independent of `find()`'s discovery path. Keep `station_metadata.parquet`'s schema and `rr.metadata()`'s output contract unchanged; only add `scan_parquet` `station_id` pushdown to `rr.metadata()`.
  - **Comprehensive user-facing documentation rewrite and independent post-implementation audit** are deferred to [issue #1137](https://github.com/RivRetrieve/RivRetrieve/issues/1137), which starts against `feat/1134-columnar-catalogue` only after Step 1 lands and passes verification there.
  - **Private-archive native-table rebuilds** are not required: re-encoding `source_series.json` to Parquet and rectifying `provider.json` against `verified_catalogue_terms(provenance)` uses only certified data already committed in the repository. `provenance.json` and the five `provenance_*.parquet` files remain untouched.

## Delivery, branching, and review authority

- **Target branch:** `feat/1134-columnar-catalogue` (do **not** target or merge into `main`).
- **Zero merges to `main`:** Merge authority to `main` is explicitly withheld across vision publication, Step 1 (#1134), and Step 2 (#1137). Keep `main` untouched until the final maintainer-reviewed merge.
- **Step 1 (#1134) completion boundary:** Deliver all Step 1 code, migrated v3 catalogues, deterministic structural tests, and cold-process benchmarks through independently reviewed PR(s) merged into `feat/1134-columnar-catalogue`, and verify all acceptance criteria on `feat/1134-columnar-catalogue`. Keep #1134 open (do not mark #1134 finished or merge into `main` from Step 1); once verified on `feat/1134-columnar-catalogue`, report Step 1 ready so a fresh independent agent can execute #1137 against `feat/1134-columnar-catalogue`.
- **Step 2 (#1137) and final review handoff:** After Step 1 is verified on `feat/1134-columnar-catalogue`, another independent agent executes the documentation overhaul and fresh verification pass (#1137) on `feat/1134-columnar-catalogue`, and finishes the full overhaul by opening a PR from `feat/1134-columnar-catalogue` into `main` with `kratzert` requested as reviewer. Human approval and merge of that PR into `main` finishes #1134 and #1137.

## Settled architectural decisions

### 1. Per-provider columnar catalogue format (v3)

- Keep providers independent and self-contained under `src/rivretrieve/_internal/providers/<provider_id>/catalogue/`. Do not introduce a merged cross-provider binary catalogue file that creates merge conflicts across active provider-port PRs or breaks per-provider `croissant.json` descriptors.
- Replace `source_series.json` with columnar Parquet files (separating the tiny `physical_facts` table from the series descriptions table) and bump `catalogue_format_version` from `2` to `3` in `format.json`. Migrate all 23 packaged catalogues (22 built-in + `za_dws`) and remove legacy v2 runtime fallback.
- Across the 21 providers measured at `751b814c`, there are only **198** unique `PhysicalFacts` total (2–48 per provider; `si_arso` adds 21). Filtering each provider's tiny `physical_facts` table on physical predicates prunes non-matching providers in microseconds before opening any station, station-product, series, or claim Parquet files.
- Regenerate `croissant.json` for every migrated catalogue so `distribution` `FileObject` entries (SHA-256 digests, byte sizes, media types) and `mlcroissant` validation remain valid in CI. Like `source_series.json` and `series_claims.parquet` today, the new v3 Parquet file(s) may be declared as `distribution` `FileObject` entries without requiring new `cr:RecordSet` entries.

### 2. Rectify `provider.json` terms and enforce CI parity

- On `main` (`ebe8bddd`), 7 providers have `provider.json` `license`/`citation` values that disagree with `verified_catalogue_terms(provenance)` ([terms.py](../../src/rivretrieve/_internal/catalogues/terms.py)):
  - `ca_eccc`, `cz_chmi`, `fr_hubeau`, `lt_lhmt`, and `usgs_nwis` store `null` in `provider.json` even though `verified_catalogue_terms` establishes verbatim license and citation strings.
  - `cl_dga` and `pe_senamhi` store hand-written `citation` text in `provider.json` even though `verified_catalogue_terms` returns `citation=None` (their verified source statements have `kind="terms"`, not `kind="citation"`, so runtime `_ProviderHandle.info()` was already returning `citation=None`).
  - `si_arso` already matches `verified_catalogue_terms`.
- Rectify `provider.json` across all packaged catalogues so `license` and `citation` equal `verified_catalogue_terms(provenance)`.
- Enforce this exact equality in both `build_catalogue_metadata` and CI tests. At runtime, `fetch()` / `ProviderInfo` reads `license` and `citation` directly from `provider.json` without opening provenance files.

### 3. Validation boundary: CI/build vs. runtime hot path

- Full cross-table referential validation, SHA-256 digest checks, row-locator completeness checks (`validate_catalogue_locators` against `stations` and `station_products`), provenance-DAG cycle/closure checks, and full-manifest checks belong in CI/build tests, explicit `load_packaged_catalogue_artifact()`, and `rr.provenance()`. `rr.bundle_provenance()` validates the Profile 3 provenance files embedded in an archival bundle (`provenance.json` and the five `provenance_*.parquet` tables—header schema, SHA-256 file digests, DAG closure, and recorded absence markers) without requiring full packaged `stations.parquet`/`station_products.parquet` tables.
- Normal runtime query paths validate only the format version and schema boundary of the slices actually read. Remove the runtime eager all-provider manifest validation behavior (where a corrupt catalogue for provider X refuses a query scoped to unrelated provider Y) while preserving full-manifest integrity checks in CI.

### 4. Predicate pushdown and Polars-backed `_Selection`

- Push `provider`, physical predicates (`quantity`, `frequency`, `statistic`, `temporal_support`, `day_definition`, `timestamp_anchor`, `time_zone`, `vertical_reference`, `vertical_datum`), `station`, `variant`, and `series_id` down into provider pruning and Polars `scan_parquet` scans across `physical_facts`, `source_series`, `station_products`, `stations`, and `series_claims`.
- Push `station_id` filtering into `rr.metadata(selection)` via `scan_parquet` on `station_metadata.parquet` and `stations.parquet`.
- Back `_Selection` internally with compact Polars DataFrames so `find()`, `pick()`, `series()`, `as_frame()`, `metadata()`, `map()`, and `fetch()` operate without eagerly constructing hundreds of thousands of Pydantic `SourceSeries`, `InventorySnapshot`, and `StationLocation` objects.
- Keep `.series`, `.known_series`, `.inventories`, and `.locations` working as on-demand properties computed from the internal frames.
- **Narrowed pushdown semantics:** Physically filtered selections retain only matching series, inventories, and the stations associated with those retained matching series (consistent with current station derivation from matching series/station-products rather than `unavailable` entries) instead of carrying unrelated quantities/frequencies in `known_series` or `locations`. Preserve the existing exception for unresolved explicit `variant` / `series_id` restrictions: retain matching physical+coordinate routes so `fetch()` still queries the publisher for unlisted variants/IDs. Unfiltered `find(provider=...)` retains all stations of that provider in `locations`.

### 5. Decoupled provenance API (intentional small breaking change)

- Remove embedded `CatalogueEvidence` (`acquisition_provenance`) from `_Selection` and `ObservationProvenance` ([observations.py](../../src/rivretrieve/_internal/observations.py)). Retain lightweight catalogue identity and terms (`provider_id`, `catalogue_version`, `license`, `citation`, and a compact SHA-256 fingerprint of the provider's `provenance.json` header metadata).
- Expose two explicit public functions on `rivretrieve`:
  - `rr.provenance(provider: str) -> CatalogueEvidence` (mirroring `rr.describe(provider)` over `BUILTIN_PROVIDER_IDS`, raising `UnknownProviderError` otherwise): loads and validates that built-in provider's Profile 3 `CatalogueEvidence` (including `validate_catalogue_locators` against `stations` and `station_products`) on demand from disk.
  - `rr.bundle_provenance(content: bytes) -> dict[str, CatalogueEvidence]`: extracts and validates archived Profile 3 `CatalogueEvidence` directly from archival bundle bytes (returning `{}` for bundles exported without provenance).
- Keep Profile 3 `CatalogueEvidence` schemas, normalized relations, and offline `resolve_evidence` unchanged ([docs/catalogue-evidence.md](../../docs/catalogue-evidence.md)).

### 6. Exported bundle format (v5 → v6)

- Bump [export_bundle.py](../../src/rivretrieve/_internal/export_bundle.py) from bundle version `5` to `6`.
- Add `include_provenance: bool = False` to `rr.to_bundle(value, *, include_provenance: bool = False)`:
  - Default (`include_provenance=False`): store only lightweight provenance identity and provenance header fingerprint—no 5-table provenance dump.
  - Opt-in (`include_provenance=True`): load each referenced built-in provider's `provenance.json` and five `provenance_*.parquet` files on demand from disk and embed them as archival JSON/Parquet entries in the ZIP for long-term offline reproducibility (failing explicitly rather than silently dropping provenance if requested for a source whose packaged provenance is unavailable).
- `rr.from_bundle(content)` remains offline-independent from installed catalogues and fast/memory-light: it never eagerly decodes embedded archival provenance tables (researchers read them via `rr.bundle_provenance(content)`).
- Store selection `series`, `inventories`, and `locations` as Parquet inside the v6 ZIP (rather than large JSON arrays in `manifest.json`) so global selection bundles are also compact and fast.

## Acceptance criteria and benchmarks

Use a two-layer verification bar following [tests/benchmarks/accumulation.py](../../tests/benchmarks/accumulation.py) and [docs/maintenance/testing.md](../../docs/maintenance/testing.md).

### Layer 1 — Deterministic structural invariants (hard `pytest` assertions)

- `providers()`, `policy()`, `cache_status()`, `clear_cache()`, `audit_cache()`, `recover_cache()`, and `download()` pre-checks open **0** catalogue data or provenance files.
- `products(provider="ee_est")` opens only `ee_est/catalogue/products.parquet`.
- Single-provider `find(provider=...)` opens **0** files from other providers and **0** `provenance*` files.
- Targeted `find(provider="usgs_nwis", station="07374000", quantity="discharge", frequency="P1D")` opens **0** other-provider files, **0** `provenance*` files, and materializes no unmatched `stage` rows.
- Selective physical queries (e.g., `find(quantity="temperature")`) prune providers with zero matching `PhysicalFacts` without opening their `stations`, `station_products`, or `source_series` Parquets.
- `fetch(...)` opens **0** `provenance*` files and **0** unrelated provider files.
- `metadata(selection)` pushes `station_id` filtering into `scan_parquet`.
- Default `to_bundle(...)` embeds **0** provenance relation tables; `to_bundle(..., include_provenance=True)` embeds exact `provenance.json` + five Parquet tables validated and returned by `rr.bundle_provenance(content)`, while `from_bundle()` does not load them.
- CI verifies full-manifest integrity, `provider.json` vs. `verified_catalogue_terms(provenance)` parity, `mlcroissant` descriptor validity, installed-wheel offline discovery, and `uv run pytest --logic-only`, `ruff`, `ty check src`, and `mkdocs build --strict`.

### Layer 2 — Reproducible cold-process benchmark suite

Add `tests/benchmarks/catalogue_discovery.py` measuring cold subprocesses (after `import rivretrieve`) for wall-clock time, delta RSS, file opens, bundle size, and packaged catalogue disk size, comparing before vs. after on the same hardware. Baseline measurements on `main` (`751b814c`, macOS) and required improvement targets:

| Workload (cold process after `import rivretrieve`) | `main` baseline (`751b814c`) | Target budget |
|---|---:|---|
| `providers()` | 3.16 s, +962 MB RSS | < 50 MB delta RSS, > 10× faster |
| `policy()` | *(added at `ebe8bddd`; eager load)* | < 50 MB delta RSS, > 10× faster |
| `products(provider="ee_est")` | 3.02 s, +987 MB RSS | < 50 MB delta RSS, > 10× faster |
| `find(provider="ee_est")` | 3.01 s, +959 MB RSS | < 50 MB delta RSS, > 10× faster |
| `find(usgs_nwis, station="07374000", discharge, P1D)` | 3.07 s, +961 MB RSS | < 50 MB delta RSS, > 10× faster |
| `find(station="07374000")` (cross-provider) | 3.05 s, +997 MB RSS | < 50 MB delta RSS, > 10× faster |
| `find+metadata(usgs_nwis, station="07374000")` | 3.48 s, +1,049 MB RSS | < 50 MB delta RSS, > 10× faster |
| `find(usgs_nwis, discharge, P1D)` | 4.84 s, +1,421 MB RSS | > 10× delta RSS reduction, > 5× faster |
| `find(discharge, P1D)` → `series(...)` → `pick(...)` | 9.67 s, +3,380 MB RSS | < 250 MB delta RSS (> 12×), > 5–10× faster |
| `to_bundle` + `from_bundle` (1-station `br_ana`, default) | 3.36 s, +991 MB, **1.86 MB ZIP** | < 20 KB ZIP (~100× smaller), < 50 MB delta RSS |
| Packaged catalogue size on disk (built-in providers) | ~75 MB (~52 MB JSON at `751b814c`; ~85 MB / ~55 MB JSON at `ebe8bddd`) | > 50% size reduction vs. `ebe8bddd` |

## Key pitfalls and implementation discretion

- **Pitfalls to handle explicitly:**
  - `find(series_id=...)` on product-wide providers (`au_bom`, `br_ana`, etc.) where `series_id` is derived by hashing `(provider_id, station_id, identity_key)` rather than stored per-station in `source_series.json`: ensure `series_id` lookup remains exact without breaking template compactness or inflating disk size.
  - Tests that register synthetic in-memory providers via `_registry.register(...)` or monkeypatch `_DEFAULT_PROVIDER_REGISTRATION_ENABLED`: ensure synthetic providers continue to work seamlessly through the same discovery/query boundary without reintroducing eager loading of built-in providers.
  - Tests that asserted `selection.known_series` or `selection.locations` retained non-matching physical series, or asserted raw `provider.json` values for the 7 drifted providers, or tested runtime cross-provider refusal in `register_manifest`: update those tests deliberately to match the settled contracts while preserving all genuine source-fidelity and CI integrity checks.
  - Importing all 22 `declaration.py` modules transitively pulls in provider `fetch.py`/`parse.py` modules, and `ee_est/declaration.py` and `usgs_nwis/declaration.py` eagerly read and SHA-256-verify `croissant.json`, `station_codes.json`, and `monitoring_locations.json` at import time when constructing `_Stages`. Keep lightweight provider metadata (`provider_id`, credentials, service policies, bulk/live kind) cheap to inspect without importing heavy runtime retrieval modules or opening per-provider catalogue JSON files until execution actually needs them.
- **Left to the implementing agent:**
  - Exact Parquet column schemas, sort orders, and row-group sizes for `physical_facts` and `source_series` tables (including template-join vs. pre-expanded storage tradeoffs).
  - Internal catalogue-store / query-engine abstraction, registry wiring, and internal `CatalogProvenance` / `CatalogueReader` alignment ([results.py](../../src/rivretrieve/_internal/results.py), [catalogue_reader.py](../../src/rivretrieve/_internal/catalogue_reader.py)).
  - Exact bundle v6 internal ZIP member layout, selection Parquet schemas, and whether the provenance header SHA-256 fingerprint is exposed as an explicit field on `_Selection`/`ObservationProvenance` (updating `docs/reference.md` if public) or carried internally/in bundles.
  - Commit and PR sequencing within Step 1 (targeting `feat/1134-columnar-catalogue`).
