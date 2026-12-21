# Spain: MITECO & CEDEX Anuario de Aforos (`es_cedex`) — retrieval behavior

Establish Step 4 of the `es_cedex` provider port: deliver the minimal
shared-engine host-origin-scoped TLS cipher compatibility required to reach
`ceh.cedex.es` through RivRetrieve's pooled transport, implement and test
deterministic dynamic edition and 10-basin CSV URL discovery/normalization,
verify live transport reachability against `ceh.cedex.es` through
`build_publisher_transport`, and record the complete, evidence-backed
multi-artifact `BulkStore` retrieval, compilation, completeness, and failure
contract for Step 5.

Verified completion of the Step 4 work below completes
[#1454](https://github.com/RivRetrieve/RivRetrieve/issues/1454), Step 4 of
[Program #341](https://github.com/RivRetrieve/RivRetrieve/issues/341) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 4 of the provider-port guide](../../docs/maintenance/provider-ports.md#4-retrieval-behavior),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md),
[docs/design/observation-store-layout.md](../../docs/design/observation-store-layout.md),
and the completed prior visions:
- [Step 1 — source, scope and access](2026-12-20-es-cedex-source-scope-and-access.md) ([#1451](https://github.com/RivRetrieve/RivRetrieve/issues/1451))
- [Step 2 — station catalogue and metadata](2026-12-20-es-cedex-station-catalogue-and-metadata.md) ([#1452](https://github.com/RivRetrieve/RivRetrieve/issues/1452))
- [Step 3 — series identity and physical meaning](2026-12-21-es-cedex-series-identity-and-physical-meaning.md) ([#1453](https://github.com/RivRetrieve/RivRetrieve/issues/1453))

In `RivRetrieve/RivRetrieve`, target `port/es-cedex` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
target `main` and extend the single continuing private research record
`research/es-cedex-source-access.md` (currently at `732afd11`, PR `#271`).

## Repository baseline and shared-engine facts

At the close of Step 3 (`port/es-cedex` at `43ab5f85`, PR `#1494`), the
packaged Format v4 `es_cedex` catalogue (`1,508` stations, `1,428` `caudal` +
`1,404` `altura` available pairs), certified `PhysicalFacts`
(`es_cedex/series.py`, `admission == "supported"`, `ClippingAxis.CALENDAR_DATE`,
`SOURCE_SILENT` temporal/vertical states, fail-closed `classify_afliq_row`),
and `SERIES`-scope `AnnotationSchema` (`es_cedex/annotations.py`,
`es_cedex.series` carrying `anuario_edition`, `observ1`, `comentario`) are
merged on `port/es-cedex`, with `declaration.py` still set to `CatalogueOnly()`.

Engine inspection on `port/es-cedex` established:
- **Existing `BulkStore` capabilities ready for reuse in Step 5:**
  - Multi-artifact download & verification (`src/rivretrieve/_internal/bulk.py`,
    `store/bulk_io.py:transfer_artifacts_parallel`,
    `store/certification.py:verify_publisher_artifacts`, `certify_store_batches`),
    exemplified by `providers/cl_dga/bulk.py`.
  - Dynamic HTML index discovery via `BulkDownloadRequest.transfer` into a
    scoped temporary directory (zero provider-local HTTP clients, compliant
    with `TID251`), exemplified by `providers/pl_imgw/bulk.py`.
  - Native `AnnotationScope.SERIES` compilation and querying in
    `store/compiler.py` (`AnnotationBundle.series_tables` and
    `ObservationBatchStream.series_annotations`) and `store/reader.py`, so
    `es_cedex.series` needs no store-engine changes.
  - `ClippingAxis.CALENDAR_DATE` with unknown/`source_silent` temporal facts
    and naive calendar-date carriers, matching `cl_dga` precedent.
- **Single shared-engine gap to resolve in Step 4:**
  - `src/rivretrieve/_internal/transport.py` (`_RequestsSession`) currently
    mounts a stock `HTTPAdapter(pool_connections=16, pool_maxsize=32)` with
    default OpenSSL ciphers. Against `ceh.cedex.es`, default OpenSSL 3.5.6
    fails immediately with `ConnectionResetError(54)` because CEDEX only
    negotiates static RSA TLSv1.2 (`AES256-GCM-SHA384`).
  - Step 1 (`es-cedex-tls-handshake-probe`) proved that setting cipher list
    `DEFAULT:AES256-GCM-SHA384` succeeds on **both** OpenSSL 3.5.6 and macOS
    LibreSSL 2.8.3 without `@SECLEVEL=1` (which fails on LibreSSL with
    `No cipher can be selected`). Because `TID251` forbids provider-local HTTP
    clients, shared transport must support host-origin-scoped TLS cipher
    compatibility.

## Settled Step 4 decisions and deliverables

### 1. Shared-engine host-origin-scoped TLS cipher compatibility (delivered in Step 4)
Implement minimal, host-scoped TLS cipher compatibility in
`src/rivretrieve/_internal/request_policy.py` and
`src/rivretrieve/_internal/transport.py` rather than deferring an untested
transport dependency to Step 5:
- Add an optional, publisher-declared TLS cipher specification on
  `PublisherServicePolicy` (propagated to `EffectiveServicePolicy` — **not**
  overridable via caller `ServicePolicyOverride` or environment variables).
  Validate non-empty ASCII cipher string syntax fail-closed (rejecting
  whitespace/control characters or unsafe `@SECLEVEL=0` lowering).
- In `transport.py` (`_RequestsSession` when constructed with a
  `service_policy`), mount a custom `HTTPAdapter` subclass **strictly on the
  policy's declared `https://` `host_origins` prefixes** (e.g.,
  `https://ceh.cedex.es/`, using `requests.Session`'s longest-prefix mount
  precedence).
- Configure the adapter's `ssl.SSLContext` via `ssl.create_default_context()`
  (respecting `requests` / `certifi` CA verification, `TLSv1.2` minimum
  version, `verify_mode = ssl.CERT_REQUIRED`, `check_hostname = True`) and
  apply `set_ciphers(...)` only on that host-scoped adapter. Unrelated hosts
  continue using the default `https://` adapter with stock OpenSSL ciphers.
- Works uniformly across live `HttpClient`, `BulkStore` (`bulk.py`
  `_RealHttpClient`), and `build_publisher_transport(resolve_service_policy(...))`.
- Update `_CEDEX_PORTAL_POLICY` in
  `src/rivretrieve/_internal/providers/es_cedex/declaration.py` to declare
  `DEFAULT:AES256-GCM-SHA384` for `https://ceh.cedex.es`, keeping
  `observations=CatalogueOnly()` and Step 2's `DEFAULT_SERVICE_POLICY.recommendations`
  during Step 4 (deferring bulk-download `stream_read_timeout_seconds` /
  `stream_chunk_bytes` overrides and the matching hand-written prose update at
  `docs/request-policies.md:174-178` to Step 5 when `BulkStore` is wired).
  Regenerate `docs/request-policies.md` via `scripts/generate_reference.py` if
  rendered policy tables change, and update `docs/reference.md`
  (`EffectiveServicePolicy` members) if a new public attribute is exposed on
  `EffectiveServicePolicy`. Do **not** rebuild `es_cedex/catalogue/` (Step 3
  catalogue artifacts remain unchanged because `declaration.py` is not in
  `CATALOGUE_BUILD_DECLARATIONS`).

### 2. Dynamic edition and 10-basin URL discovery & normalization (delivered in Step 4)
Implement a pure, offline-testable discovery module
`src/rivretrieve/_internal/providers/es_cedex/discovery.py` (zero HTTP client
imports, compliant with `TID251`) plus unit tests in
`tests/test_es_cedex_discovery.py` that Step 5's `BulkStore` downloader will
call directly:
- **Entry point:** `https://ceh.cedex.es/anuarioaforos/demarcaciones.asp`.
- **Expected basin set (all 10 required):** `galicia-costa`
  (`GALICIA COSTA_csv.asp`), `cantabrico` (`CANTABRICO_csv.asp`), `duero`
  (`DUERO_csv.asp`), `ebro` (`EBRO_csv.asp`), `guadalquivir`
  (`GUADALQUIVIR_csv.asp`), `guadiana` (`GUADIANA_csv.asp`), `jucar`
  (`JUCAR_csv.asp`), `mino-sil` (`MINO_SIL.asp` — omits `_csv`), `segura`
  (`SEGURA_csv.asp`), and `tajo` (`TAJO_csv.asp`).
- **Per-basin targets (`20` files total — `10` `estaf.csv` + `10` `afliq.csv`):**
  Extract both the `estaf.csv` and `afliq.csv` links from each basin's index
  page.
- **Deterministic URL normalization:**
  - Decode HTML bytes (`iso-8859-1` / `cp1252` fallback-free consistent with
    CEDEX ASP pages; fail closed on malformed or empty pages).
  - Replace Windows backslash (`\`) separators with `/`.
  - Rewrite host `ceh-flumen64.cedex.es` → `ceh.cedex.es` (avoiding 20
    redundant `301` redirects and ensuring all requests hit the declared
    `https://ceh.cedex.es` policy origin directly).
  - Percent-encode spaces (`GALICIA%20COSTA`) and non-ASCII UTF-8 characters
    (`MI%C3%91O-SIL`) in path segments while preserving valid ASCII path
    characters.
  - Require exact `https://ceh.cedex.es/anuarioaforos/anuario-YYYY-YYYY/<BASIN>/(estaf|afliq).csv`
    origin and path structure (refuse off-origin hosts, `http://`, query
    strings, path traversal, or unexpected filenames).
- **Fail-closed edition & completeness checks:**
  - Parse the verbatim edition identifier (`YYYY-YYYY`, e.g., `"2021-2022"`)
    from each artifact's `anuario-YYYY-YYYY` path segment.
  - Fail closed (`ValueError`, matching `pl_imgw/bulk.py` and `cl_dga/bulk.py`
    bulk-download contracts) if any of the 10 expected basins is missing or
    duplicated, if any basin lacks either `estaf.csv` or `afliq.csv`, if
    discovered `anuario-YYYY-YYYY` editions disagree across any of the 20
    artifacts, or if an unrecognized basin page appears unexpectedly without
    matching the 10-basin contract.

### 3. Settled `BulkStore` acquisition, vintage, drift, and fidelity contract (for Step 5)
Record the full retrieval and compilation contract in
`research/es-cedex-source-access.md` (in `RivRetrieve/verification-evidence`)
so Step 5 (`#1455`) implements it without re-researching:
- **20-artifact download (`10` `estaf.csv` + `10` `afliq.csv`, ~`460.7 MB` total):**
  - Download both `estaf.csv` (`0.35 MB` total) and `afliq.csv` (`460.36 MB`
    total) for all 10 basins through `BulkDownloadRequest.transfer` (using
    scoped temp-file HTML fetches for `demarcaciones.asp` + the 10 basin ASP
    pages, followed by `transfer_artifacts_parallel` with conservative
    concurrency/pacing respecting `aviso_legal.htm` — e.g., `max_in_flight=2`,
    `minimum_interval_seconds=0.5`, `stream_read_timeout_seconds=120.0`,
    `stream_chunk_bytes=262_144`, verified empirically during Step 4 live
    probes).
  - Do not rely on `HEAD`-only staleness skips (`BulkProbe`) to skip partial
    downloads; `rr.download("es_cedex")` performs a clean, complete 20-file
    snapshot acquisition and atomic store replacement via `store_transaction`.
  - Pairing `estaf.csv` with `afliq.csv` ensures `es_cedex.series` annotations
    (`anuario_edition`, `observ1`, `comentario`) and station-membership
    validation always match the live downloaded edition.
- **`StoreManifest.source_vintage = None` + verbatim `anuario_edition`:**
  - Keep `StoreManifest.source_vintage = None` (matching `cl_dga` precedent;
    never substitute retrieval date, HTTP `Last-Modified`, or hydrological-year
    closing date `YYYY-09-30` for a publication date).
  - Record the exact discovered edition string (e.g. `"2021-2022"`) in
    `es_cedex.series` `anuario_edition`, with exact normalized URLs and SHA-256
    digests for all 20 artifacts recorded in `StoreManifest.publisher_artifacts`.
- **Edition rollover & unknown-station handling:**
  - Always fail closed on missing/duplicate basins, cross-basin edition
    mismatch, malformed CSV headers/encoding (`iso-8859-1`, semicolon `;`),
    truncated files, duplicate `(indroea, fecha)` keys, or true orphans
    present in `afliq.csv` but absent from that same downloaded edition's
    `estaf.csv`.
  - If a future CEDEX edition (e.g., `2022–2023`) adds a valid river station
    present in both its `estaf.csv` and `afliq.csv` before RivRetrieve's
    packaged catalogue is refreshed, compile it cleanly into the local store
    rather than breaking `rr.download("es_cedex")` (while offline `rr.find`
    continues serving the packaged catalogue's stations until refreshed).
- **Source-column fidelity, clipping, completeness, and empty/failure boundaries:**
  - Reuse Step 3's `classify_afliq_row`, `physical_facts`, `source_series`, and
    `build_series_annotations` (`es_cedex.series`).
  - Preserve `afliq.csv` source columns (`indroea`, `fecha`, `altura`, `caudal`)
    per `docs/design/observation-store-layout.md` (`indroea` reconstructible
    from `station_id`; raw `fecha`, `altura`, `caudal` text preserved/disposed
    explicitly).
  - Calendar-date selection (`ClippingAxis.CALENDAR_DATE`) over naive midnight
    date carriers with `SOURCE_SILENT` temporal/vertical states: inclusive
    calendar-date bounds across leap days, year boundaries, and hydrological
    years (`1912-01-01`..`2022-09-30` in edition `2021–2022`).
  - Preserve strict revision-12 `BulkStore` distinctions
    (`docs/design/observation-store-layout.md`, matching `cl_dga/bulk.py` and
    `pl_imgw/bulk.py`, superseding Step 3's live-parser `measured = False`
    phrasing because `es_cedex` uses `BulkStore` with no observation-grain
    annotation schema):
    1. **Published empty cell (`""`):** emit a present physical row with
       `value_state = ValueState.PUBLISHED_BLANK` and `value = None` (returned
       with `value = null` in `ObservationResult.data`), preserving all
       stage-only (`578,021`), discharge-only (`2,170,097`), and dual-empty
       (`142,071`) `afliq.csv` rows verbatim across both `caudal` and `altura`
       products (zero `ValueState.PUBLISHED_NULL` rows, since Step 3 proved `0`
       numeric sentinels).
    2. **Absent calendar date:** no row published for `(indroea, fecha)`; no
       physical row emitted (distinguishable from `published_blank` via row
       absence; never gap-filled).
    3. **Empty station/window selection:** valid empty result from a validated
       store (e.g., date window outside a station's published dates or an
       unavailable product), never treated as a failure.
    4. **Acquisition/integrity/schema failure:** HTTP non-2xx, TLS/network
       reset, truncated stream, missing basin, edition mismatch, bad header,
       invalid date/number, duplicate key, or orphan station — fails closed
       without replacing any previously committed valid store.
  - Bounded-memory streaming compilation (`SpillHandlePool` /
    `iter_station_sorted_lines` / `certify_store_batches` /
    `verify_publisher_artifacts`) with pre-download `required_free_bytes`
    admission sized conservatively for the `~460.7 MB` raw CSV set plus
    temporary spill and Parquet output.

## Scope boundaries and explicit exclusions

- **In Step 4 (`#1454`):**
  - Host-origin-scoped TLS cipher compatibility in shared `request_policy.py`
    and `transport.py` + unit tests.
  - `es_cedex/declaration.py` policy update (still `CatalogueOnly()`) +
    `docs/request-policies.md` regeneration if changed.
  - Pure `es_cedex/discovery.py` + unit tests (`tests/test_es_cedex_discovery.py`)
    exercised against both unit fixtures and the Step 1 retained HTML shapes.
  - Live transport & discovery probe against `ceh.cedex.es` using RivRetrieve's
    real `build_publisher_transport(resolve_service_policy(...))` verifying TLS
    handshake, `demarcaciones.asp` + 10 basin pages → 20 normalized URLs, and
    bounded `HEAD` reachability/pacing (no full 460 MB re-download needed
    because all 10 `estaf.csv` and 10 `afliq.csv` files are already retained in
    `es_cedex-catalogue-2026-12-20-v1` and `es_cedex-afliq-2026-12-20-v1`).
  - Continuing Step 4 section in `research/es-cedex-source-access.md` in
    `RivRetrieve/verification-evidence` documenting the verified contract,
    probe results, and Step 5 handoff.
- **Out of Step 4 (deferred to Steps 5–8):**
  - `es_cedex/config.py`, `es_cedex/bulk.py` streaming downloader/compiler, and
    switching `declaration.py` from `CatalogueOnly()` to `BulkStore(...)`
    (Step 5, `#1455`).
  - Rebuilding `es_cedex/catalogue/` (not affected by Step 4).
  - Stratified 10-basin observational verification & E-STREAMS comparison
    (Step 6, `#1456`).
  - User documentation `docs/providers/es_cedex.md` (Step 7, `#1457`).
  - Manual review and merge of `port/es-cedex` into `main` (Step 8, `#1458`).
  - Out-of-scope routes/networks (stateful ASP form, lagging MITECO IDE zip,
    canals, reservoirs, evaporimetric stations, monthly/annual tables).

## Verification and completion criteria

Step 4 is complete when all of the following are verified on merged targets:
1. **Shared transport & `es_cedex` discovery tests pass offline on `port/es-cedex`:**
   - Unit tests verify host-origin-scoped TLS adapter mounting (applied only to
     declared `https://` `host_origins`, preserving `CERT_REQUIRED` /
     `check_hostname=True` / `TLSv1.2+`, rejecting caller overrides and unsafe
     cipher strings, leaving unrelated hosts untouched).
   - `tests/test_es_cedex_discovery.py` verifies `demarcaciones.asp` + 10-basin
     HTML parsing, `MINO_SIL.asp`, `ceh-flumen64.cedex.es` → `ceh.cedex.es`,
     `\` → `/`, space/`Ñ` percent-encoding, 20-artifact edition consistency,
     and all fail-closed error cases.
   - `tests/test_internal_transport.py`,
     `tests/test_transport_policy_and_streaming.py`,
     `tests/test_request_policy.py`, `tests/test_provider_service_policies.py`,
     `tests/test_public_policy_wiring.py`, `tests/test_reference_contracts.py`,
     `tests/test_es_cedex_catalogue.py`, `tests/test_es_cedex_series.py`,
     `tests/test_documentation.py`, `tests/test_provider_architecture_contracts.py`,
     and `ruff check` all pass cleanly.
2. **Live shared-transport probe succeeds against `ceh.cedex.es`:**
   - Executing `build_publisher_transport(resolve_service_policy(...))` against
     `https://ceh.cedex.es/anuarioaforos/demarcaciones.asp` + the 10 basin ASP
     pages + `HEAD` checks on the 20 normalized URLs succeeds cleanly on
     OpenSSL 3.5.6 with zero `ConnectionResetError(54)` errors, zero
     `429`/`5xx` throttling, and `20/20` `HTTP 200` responses.
3. **Private research record updated and merged (`RivRetrieve/verification-evidence` `main`):**
   - `research/es-cedex-source-access.md` extended with the Step 4 retrieval,
     TLS transport, URL discovery, 20-artifact compilation, `source_vintage = None`,
     edition-drift, completeness, and failure contract plus live probe summary;
     `archive validate`, `ruff check`, and `pytest` pass; PR independently
     reviewed and merged to `main`.
4. **Public Step 4 PR independently reviewed and merged onto `port/es-cedex`:**
   - PR targets `port/es-cedex` (never `main`), uses neutral `Refs #1454`,
     passes CI and independent review, and is merged onto `port/es-cedex`.
5. **Handoff & issue hygiene:**
   - Safe public Step 4 completion summary and Step 5 handoff posted on `#1454`
     (no private originals, local paths, or usernames); `#1454` closed
     (`--reason completed`); `#870` status note updated to Steps 1–4 complete /
     next Step 5 `#1455` while keeping `- [ ] 🚧`; Program `#341` kept `OPEN`.
   - Stop at the Step 4 handoff; do not begin Step 5 (`#1455`).
