# Spain: MITECO & CEDEX Anuario de Aforos (`es_cedex`) — provider integration

Establish Step 5 of the `es_cedex` provider port: wire Spain's MITECO & CEDEX
*Anuario de Aforos* into RivRetrieve's public discovery, explicit bulk download,
streaming revision-12 compilation, observation retrieval, and `SERIES`-scope
annotation APIs (`rr.download("es_cedex")`, `rr.fetch(...)`,
`rr.series(result, annotations=True)`, `rr.cache_status("es_cedex")`,
`rr.clear_cache("es_cedex")`).

Verified completion of the Step 5 work below completes
[#1455](https://github.com/RivRetrieve/RivRetrieve/issues/1455), Step 5 of
[Program #341](https://github.com/RivRetrieve/RivRetrieve/issues/341) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 5 of the provider-port guide](../../docs/maintenance/provider-ports.md#5-provider-integration),
[docs/design/observation-store-layout.md](../../docs/design/observation-store-layout.md),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed prior visions:
- [Step 1 — source, scope and access](2026-12-20-es-cedex-source-scope-and-access.md) ([#1451](https://github.com/RivRetrieve/RivRetrieve/issues/1451))
- [Step 2 — station catalogue and metadata](2026-12-20-es-cedex-station-catalogue-and-metadata.md) ([#1452](https://github.com/RivRetrieve/RivRetrieve/issues/1452))
- [Step 3 — series identity and physical meaning](2026-12-21-es-cedex-series-identity-and-physical-meaning.md) ([#1453](https://github.com/RivRetrieve/RivRetrieve/issues/1453))
- [Step 4 — retrieval behavior](2026-12-21-es-cedex-retrieval-behavior.md) ([#1454](https://github.com/RivRetrieve/RivRetrieve/issues/1454))

In `RivRetrieve/RivRetrieve`, target `port/es-cedex` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
target `main` (currently at `29227cf`, PR `#275`) and merge any evidence/test
updates **before** regenerating the packaged Format v4 `es_cedex/catalogue/`
artifacts so `provenance.json` pins a permanent merged archive revision.

## Repository baseline

At the close of Step 4 (`port/es-cedex` at `eddf5dd4`, PR `#1501`), the
following building blocks are merged and verified on `port/es-cedex`:
- `src/rivretrieve/_internal/request_policy.py` & `transport.py`: host-origin-scoped
  `tls_ciphers` support (`_HostTlsHttpAdapter` mounted strictly on declared
  `https://` `host_origins` prefixes with `DEFAULT_CA_BUNDLE_PATH`, `TLSv1.2+`,
  `CERT_REQUIRED`, `check_hostname = True`), verified live against
  `ceh.cedex.es` (`31/31` HTTPS requests `HTTP 200` on OpenSSL 3.5.6).
- `src/rivretrieve/_internal/providers/es_cedex/`:
  - `catalogue/`: Format v4 catalogue (`1,508` stations, `1,428` `caudal` +
    `1,404` `altura` available pairs, `admission == "supported"`,
    `SOURCE_SILENT` temporal/vertical states; currently `bulk_observations == "none"`).
  - `series.py`: `PRODUCT_SPECS`, `physical_facts`, `source_series`,
    `catalogue_product_rows`, `describe_associations`, and fail-closed
    `classify_afliq_row`.
  - `annotations.py`: `ES_CEDEX_SERIES_SCHEMA` (`es_cedex.series`,
    `AnnotationScope.SERIES`, fields `anuario_edition`, `observ1`, `comentario`)
    and `build_series_annotations`.
  - `discovery.py`: pure, `TID251`-clean `demarcaciones.asp` → 10 basin ASP
    pages → 20 normalized `estaf.csv`/`afliq.csv` URL discovery and validation.
  - `declaration.py`: currently `CatalogueOnly()` with `tls_ciphers="DEFAULT:AES256-GCM-SHA384"`.
- Shared multi-artifact `BulkStore` exemplars on `port/es-cedex`:
  `providers/cl_dga/` (`declaration.py`, `config.py`, `bulk.py`) and
  `providers/pl_imgw/` (`declaration.py`, `config.py`, `bulk.py`), plus
  `store/compiler.py` (`ObservationBatchStream.series_annotations`),
  `store/certification.py` (`compilation_transaction`,
  `verify_publisher_artifacts`, `certify_store_batches`), and
  `store/bulk_io.py` (`SpillHandlePool`, `SpillClosingIterator`,
  `iter_station_sorted_lines`, `transfer_artifacts_parallel`).

## Settled Step 5 deliverables

### 1. Provider configuration and lazy `BulkStore` declaration
- **Create `src/rivretrieve/_internal/providers/es_cedex/config.py`:**
  - Declare `config: Final[ProviderConfig]` with `zone=ZoneValue("unknown")`,
    products `ProductId("caudal")` (`Unit.M3_S`) and `ProductId("altura")`
    (`Unit.M`), both with `Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))`,
    and `CacheConfig(store=ObservationStoreConfig(format_version=12, required_free_bytes=...))`.
  - Calibrate `required_free_bytes` empirically from the full-scale 10-basin
    smoke compilation (sizing conservatively for the `~460.7 MB` raw CSV set
    plus spill files, temporary sort workspace, and compiled Parquet store).
- **Update `src/rivretrieve/_internal/providers/es_cedex/declaration.py`:**
  - Switch `observations` from `CatalogueOnly()` to lazy
    `BulkStore(config_loader=_load_config, download=_download, compile=_compile)`.
  - Keep `declaration.py` free of eager `config`, `bulk`, or `discovery`
    imports so discovery commands stay fast and lazy
    (`tests/test_catalogue_lazy_pushdown.py`,
    `tests/test_provider_architecture_contracts.py`).
  - Update `_CEDEX_PORTAL_POLICY`:
    - `operations=("bulk_index", "bulk_download", "catalogue_capture")`
    - `recommendations=OperatingRecommendation(minimum_interval_seconds=0.5, max_in_flight=2, stream_read_timeout_seconds=120.0, stream_chunk_bytes=262_144, reason=...)`
    - Preserve `host_origins=("https://ceh.cedex.es",)` and
      `tls_ciphers="DEFAULT:AES256-GCM-SHA384"`.
  - Maintain zero HTTP client or `urllib` imports anywhere inside
    `src/rivretrieve/_internal/providers/es_cedex/` (`TID251`).

### 2. Multi-artifact downloader and streaming revision-12 compiler (`es_cedex/bulk.py`)
Create `src/rivretrieve/_internal/providers/es_cedex/bulk.py` reusing Step 3's
`series.py` / `annotations.py` and Step 4's `discovery.py`:
- **Downloader (`download_es_cedex_history`):**
  - Read `demarcaciones.asp` and the 10 basin ASP index pages via
    `BulkDownloadRequest.transfer` into a scoped temporary directory under
    `destination.parent` (following `pl_imgw/bulk.py` precedent; zero local HTTP
    clients) and delegate parsing/normalization to
    `discovery.discover_cedex_artifacts(read_page, max_in_flight=max_in_flight)`.
  - Download all **20 artifacts** (`10` `estaf.csv` + `10` `afliq.csv`) to
    unique non-existing paths derived from `destination` via
    `transfer_artifacts_parallel(..., max_in_flight=max_in_flight)`.
  - Clean up partial files on any error, verify every downloaded file is a
    non-symlink regular non-empty file, ignore `BulkProbe` (full 20-file
    atomic snapshot replacement via `store_transaction`), and emit
    `DownloadedBulkArtifact(path=..., url=..., source_vintage=None)`.
- **Compiler request validation (`EsCedexCompileRequest`):**
  - Reject any non-`None` `source_vintage` (keeping `StoreManifest.source_vintage = None`,
    matching `cl_dga` precedent).
  - Require exact 20 unique artifact paths matching all 10 basins ×
    `("afliq", "estaf")`, validate every URL via
    `discovery.normalize_cedex_csv_url`, and enforce one consistent
    `anuario_edition` (`YYYY-YYYY`) across all 20 artifacts.
- **Metadata & orphan validation (10 `estaf.csv` files):**
  - Parse all 10 `estaf.csv` files (`iso-8859-1`, semicolon `;`, rejecting NUL
    bytes and malformed/missing required columns `indroea`, `observ1`,
    `comentario`).
  - Build the live-edition station set and verbatim trimmed
    `(observ1, comentario)` map per `indroea`, failing closed on duplicate
    `indroea` across or within basins or non-digit station codes.
- **Single-pass spill, validation, and streaming compilation (10 `afliq.csv` files):**
  - Verify all 20 publisher artifacts through `verify_publisher_artifacts`
    inside `compilation_transaction`, and check free-space estimates via
    `CompilationResources` across extraction/spill and compile phases.
  - Stream-scan all 10 `afliq.csv` files (`iso-8859-1`, semicolon `;`, strict
    header `indroea;fecha;altura;caudal`, rejecting NUL bytes and empty
    header-only files):
    - Validate every row strictly (`4` columns, valid numeric `indroea`, valid
      `DD/MM/YYYY` calendar date, finite plain dot-decimal or empty `altura`
      and `caudal`, matching `series.classify_afliq_row` semantics — zero
      sentinel filtering, preserving `0.0` discharge, negative stage, and
      extreme flood values verbatim).
    - Fail closed on any orphan `indroea` absent from that same edition's
      downloaded `estaf.csv` files, and fail closed on duplicate
      `(indroea, fecha)` keys (preserving `afliq.csv`'s primary-key invariant).
    - Compile valid river stations present in both the live downloaded
      `estaf.csv` and `afliq.csv` even if a future edition adds a station not
      yet in RivRetrieve's packaged catalogue.
    - Spill validated lines partitioned by calendar year using
      `SpillHandlePool` (`SpillClosingIterator` cleanup guaranteed on both
      success and error), tracking per-year station ordering and unit digests.
  - Stream sorted batches into `certify_store_batches` in strictly increasing
    `(product, year)` partition order (`altura` then `caudal`, sorted by
    `station_id` within each `(product, year)` via `iter_station_sorted_lines`):
    - **Source columns & dispositions (`docs/design/observation-store-layout.md`):**
      - `afliq.indroea` (`TEXT`, `Disposition.RECONSTRUCTIBLE`,
        `"Identical to station_id."`)
      - `afliq.fecha` (`TEXT`, `Disposition.RETAINED`)
      - `afliq.altura` (`TEXT`, `Disposition.RETAINED`)
      - `afliq.caudal` (`TEXT`, `Disposition.RETAINED`)
    - **Revision-12 value states & 1:2 emission:** Every `afliq.csv` row emits
      both an `altura` row and a `caudal` row
      (`expected_emitted_rows == 2 * expected_publisher_records`):
      - Non-empty finite value → `ValueState.PUBLISHED_VALUE` with parsed float.
      - Empty cell (`""`) → `ValueState.PUBLISHED_BLANK` with `value = None`
        (returned as `value = null` in `ObservationResult.data`, distinct from
        absent calendar dates; zero `ValueState.PUBLISHED_NULL` rows).
      - Absent calendar dates → no row emitted.
    - **Series identities & `es_cedex.series` annotations:**
      - Construct `SourceSeries` via `series.source_series(station_id, product_id, origin="mapping")`
        (matching packaged `source_series.parquet` `series_id` and `facts_id`
        exactly, with `time_zone="unknown"` and naive midnight `datetime(Y, M, D)`
        carrier).
      - Build `ES_CEDEX_SERIES_SCHEMA` (`es_cedex.series`) via
        `annotations.build_series_annotations(...)` for every `(station_id, product_id)`
        series present in `afliq.csv` (omitting stations with zero `afliq.csv`
        rows so `_merge_compiled_series_annotations` validates 1:1 against
        emitted series definitions), supplying verbatim `anuario_edition`,
        `observ1`, and `comentario`, and pass it through
        `ObservationBatchStream.series_annotations`.

### 3. Packaged catalogue `bulk_observations` capability and generated docs
- **Update `RivRetrieve/verification-evidence` FIRST (merged to `main`):**
  - Update `tests/source/test_es_cedex_catalogue.py` so `bulk_observations`
    asserts `str(catalogue.provider_info["bulk_observations"]).startswith("true:")`
    (matching `cl_dga` / `ca_eccc` / `pl_imgw`), and append a concise Step 5
    entry to `research/es-cedex-source-access.md` (recording the calibrated
    10-basin smoke compilation metrics).
  - Merge that PR to `verification-evidence` `main` before regenerating the
    packaged `catalogue/` so `provenance.json` pins a permanent merged
    `archive_revision` SHA.
- **Update `es_cedex/generate_catalogue.py` & regenerate Format v4 `catalogue/` (2-commit discipline):**
  - Change `provider_info["bulk_observations"]` from `"none"` to:
    `"true: explicit download compiles the publisher's 10-basin estaf.csv and afliq.csv archives into a local native observation store; retrieval reads that store without network access or implicit download; no authentication required"`.
  - **Commit 1** on `effort/1455-es-cedex-integration`: `config.py`, `bulk.py`,
    `declaration.py`, `generate_catalogue.py`, regenerated
    `docs/_generated/reference-tables.md` (`catalogue-only` → `bulk store`) and
    `docs/request-policies.md` (table + lines 174–178 streaming defaults prose
    updated from `three services` to `four services` adding
    `es_cedex.cedex_portal`), and `tests/test_es_cedex_bulk.py` + builder test
    updates in `tests/test_es_cedex_catalogue.py`. Do **not** amend Commit 1
    after generating the catalogue.
  - Run controlled `verify.py --catalogue-inputs` against Commit 1 + permanent
    merged `verification-evidence` `main`, generate candidate `catalogue/`
    outside source checkouts, inspect changed files (expecting only
    `provider.json`, `provenance.json`, `format.json`, `croissant.json` to
    change; zero disclosure hits), adopt into
    `src/rivretrieve/_internal/providers/es_cedex/catalogue/`, and update
    packaged assertions in `tests/test_es_cedex_catalogue.py` as **Commit 2**.
  - Merge the `RivRetrieve` PR into `port/es-cedex` using **`--merge`** so
    Commit 1 remains a permanent ancestor of `port/es-cedex`.

## Scope boundaries and explicit exclusions

- **In Step 5 (`#1455`):**
  - `es_cedex/config.py`, `es_cedex/bulk.py`, `es_cedex/declaration.py`
    (`BulkStore`), `es_cedex/generate_catalogue.py` (`bulk_observations`),
    regenerated Format v4 `es_cedex/catalogue/`, `docs/_generated/reference-tables.md`,
    `docs/request-policies.md`, `tests/test_es_cedex_bulk.py`, updated
    `tests/test_es_cedex_catalogue.py`, and `verification-evidence` updates.
  - Full-scale 10-basin (`460.7 MB`, `17,481,590` rows) smoke compilation
    against the retained `verification-evidence` CSVs staged outside source
    checkouts (cleaned up before completion).
- **Out of Step 5 (deferred to Steps 6–8):**
  - Formal stratified 10-basin verification tests, earliest-available
    historical reach certification, and bounded `E-STREAMS` / regional
    observational comparison (`n > 0` overlapping pairs) (Step 6, `#1456`).
  - Complete user-facing provider guide `docs/providers/es_cedex.md`
    (Step 7, `#1457`).
  - Final manual review and merge of `port/es-cedex` into `main` (Step 8, `#1458`).

## Verification and completion criteria

Step 5 is complete when all of the following are verified on merged targets:
1. **Offline unit and end-to-end bulk integration tests pass (`tests/test_es_cedex_bulk.py` & `tests/test_es_cedex_catalogue.py`):**
   - Multi-basin `rr.download("es_cedex")` → `rr.cache_status("es_cedex")` →
     `rr.fetch(...)` → `rr.series(result, annotations=True)` →
     `rr.clear_cache("es_cedex")` round-trip (using fake/recorded transfer
     injections, zero network).
   - Verifies exact `series_id`/`facts_id` agreement with packaged catalogue,
     `es_cedex.series` annotations (`anuario_edition`, `observ1`, `comentario`)
     on `rr.series(result, annotations=True)`, `ValueState.PUBLISHED_BLANK`
     (`value = null`) vs. absent calendar dates, empty date-window /
     unavailable-product selections, `ClippingAxis.CALENDAR_DATE` inclusive
     clipping across leap days and hydrological-year boundaries, and resilient
     compilation of a new-edition station absent from packaged `stations.parquet`.
   - Verifies fail-closed errors (missing/duplicate basin, edition mismatch,
     orphan `afliq.csv` station, duplicate `(indroea, fecha)` key, malformed
     header/date/number, truncated/empty CSV) leave any prior committed valid
     store intact.
2. **Repository contract, lazy-declaration, policy, and documentation suites pass:**
   - `tests/test_provider_architecture_contracts.py`,
     `tests/test_catalogue_lazy_pushdown.py`,
     `tests/test_provider_service_policies.py`,
     `tests/test_public_policy_wiring.py`, `tests/test_documentation.py`,
     `tests/test_reference_contracts.py`, `tests/test_catalogue_descriptor.py`,
     `tests/test_catalogue_evidence.py`, `tests/test_es_cedex_series.py`,
     `tests/test_es_cedex_discovery.py`, and `ruff check` all pass cleanly.
3. **Full-scale 10-basin (`460.7 MB`, `17.48M` rows) smoke compilation succeeds:**
   - Compiles the complete retained 10-basin snapshot (`20` files) into a
     scratch directory outside source checkouts, verifies `34,963,180` emitted
     rows, records compile duration, peak memory, and compiled store size
     (confirming `required_free_bytes` calibration), verifies real `rr.fetch`
     + `rr.series(result, annotations=True)` across all 10 basins (including
     stage-only, discharge-only, negative stage, zero discharge, and `8 A 8`
     `comentario` stations), and removes the temporary store after verification.
4. **Controlled `verify.py --catalogue-inputs` passes against Commit 2 + merged `verification-evidence` `main` (zero skips):**
   - Passes `tests/test_catalogue_origin_certification.py` (including the
     network-free rebuild proof), `tests/test_station_metadata_areas.py`,
     `tests/test_catalogue_descriptor.py` (`-k es_cedex`), and private
     `tests/source/test_es_cedex_catalogue.py`.
5. **Independent review, merge, target verification, and handoff:**
   - Both PRs (`verification-evidence` → `main` and `RivRetrieve` →
     `port/es-cedex` with `--merge`) pass CI and independent review, use
     neutral `Refs #1455` references, and are verified on merged targets
     (Confirming Commit 1 is an ancestor of `port/es-cedex`).
   - Safe public completion summary and Step 6 handoff posted on `#1455`;
     `#1455` closed (`--reason completed`); `#870` updated to Steps 1–5
     complete / next Step 6 `#1456` while keeping `- [ ] 🚧`; Program `#341`
     kept `OPEN`; disposable worktrees and temporary compiled stores cleaned up.
   - Stop at the Step 5 handoff; do not begin Step 6 (`#1456`).
