# Italy (Umbria) Regione Umbria Servizio Idrografico (`it_umbria`) — Step 4: Retrieval behavior

- **Program:** `RivRetrieve/RivRetrieve#1602` (tracked in `#870` as `- [ ] 🚧`)
- **Effort issue:** `RivRetrieve/RivRetrieve#1671` (**Italy (Umbria) port: 4. Retrieval behavior**)
- **Target branch:** `port/it-umbria` (**never `main`**; zero shared-engine edits)
- **Prior visions on `port/it-umbria`:**
  - Step 1 (`#1668`, closed): `planning/visions/2026-12-30-it-umbria-source-scope-and-access.md`
  - Step 2 (`#1669`, closed): `planning/visions/2026-12-30-it-umbria-station-catalogue-and-metadata.md`
  - Step 3 (`#1670`, closed): `planning/visions/2026-12-30-it-umbria-series-identity-and-physical-meaning.md`
- **Completion designation:** Implementing and verifying this vision on `port/it-umbria` (together with its paired `RivRetrieve/verification-evidence` `main` certification PR) completes Effort `#1671`. Program `#1602` remains open and tracker `#870` retains `- [ ] 🚧` until Step 8 final review and merge to `main`.

---

## 1. Objective and Why It Matters

Deliver the full `BulkStore` acquisition, transport, and certified streaming compilation layer for Italy (Umbria) Regione Umbria *Servizio Idrografico* (`it_umbria`) — without wiring public `ProviderPlugin` registration yet (`plugin.py` remains `CatalogueOnly()` until Step 5 `#1672`).

Because Regione Umbria's CKAN Datastore tables are frozen/truncated remnants while the Monday-regenerated daily `storico` ZIP archives contain the complete multi-decade hydrometric record (`1990–2026` discharge, `1985–2026` stage) — mixed with 5 non-river stations and `149,321` upstream `ID_TIPOLOGIA_SENSORE` fan-out / exact duplicate keys — the retrieval and compilation layer must:

1. Resolve both daily `storico` ZIP URLs resiliently from Regione Umbria's official CKAN v3 `package_show` API without hardcoding brittle resource UUIDs.
2. Stream-validate, filter, losslessly deduplicate, and certify both ZIPs into a revision-12 local observation store using RivRetrieve's shared `BulkStore` pipeline (`compile_store_batches` / `certify_store_batches`) with **zero shared-engine edits**.
3. Preserve exact accounting between raw publisher CSV records and emitted store rows (`SourceUnitCount`), preserve `"NA"` as `ValueState.PUBLISHED_NULL` and finite numeric extremes verbatim as `ValueState.PUBLISHED_VALUE`, and fail closed on any structural, multi-sensor, or conflicting-duplicate drift rather than silently corrupting hydrological records.

---

## 2. Repository and Empirical Context (Steps 1–3)

All retained originals required for Step 4 verification already exist in private collection **`it_umbria-access-2026-12-30-v1`** (GitHub release `503997796`, manifest SHA-256 `86cd8203b496c3b94dcc3809ee71a737676c2a7346c8c6ba9b17437fcc0631a9`, `RivRetrieve/verification-evidence` `main` at `4e4951ba26899b50688236fb4499c99b662cf410`). **No new live captures or GitHub Release collections are required for Step 4.**

Key established facts carried from Steps 1–3:

1. **Two daily `storico` ZIP archives only (`anno_corrente` excluded in v1):**
   - Discharge package: `servizio-idrografico-dati-idrometro-portata-storico` (`https://dati.regione.umbria.it/api/3/action/package_show?id=servizio-idrografico-dati-idrometro-portata-storico`) → `rilevazioni_idrometro_portata_storico_dati_giornalieri.zip` (`3,517,014 B`, `1` CSV member, `597,786` raw data rows across `43` stations, `1990-10-12..2026-12-12`).
   - Stage package: `servizio-idrografico-dati-idrometro-livello-storico` (`https://dati.regione.umbria.it/api/3/action/package_show?id=servizio-idrografico-dati-idrometro-livello-storico`) → `rilevazioni_idrometro_livello_storico_dati_giornalieri.zip` (`4,107,308 B`, `1` CSV member, `659,388` raw data rows across `57` stations: `52` kept river stations = `610,335` raw rows, `5` excluded non-river stations = `49,053` raw rows, `1985-01-01..2026-12-12`).
   - Step 1 verified that both `anno_corrente` daily CSVs (regenerated 10 seconds after `storico` in the same Monday `04:01Z–04:02Z` batch) are **100% strict subsets** of `storico` (`0` extra keys, `0` value diffs) and excluded them from v1. No cross-file overlap stitching is performed.
2. **Station scope and exclusions (Step 2 `#1669`):**
   - Certified non-river stations excluded from `it_umbria` (`EXCLUDED_NON_RIVER_IDS`): `frozenset({"74200", "75000", "485300", "151800", "407200"})` (Lake Trasimeno: `74200` *Polvese 1*, `75000` *S.Savino*, `485300` *Monte del Lago*; hydroelectric canal: `151800` *Canale Medio Nera*; flood-retention basin: `407200` *Cassa Molino di Bagni*).
   - `74000` *Anguillara* is a kept flowing tributary inflow with daily discharge and stage.
3. **Series identity, physical facts, and duplicate structure (Step 3 `#1670`, `port/it-umbria` @ `c205b687`):**
   - Six products in `src/rivretrieve/_internal/providers/it_umbria/series.py`:
     - `discharge_daily_avgday` (`portata_storico:AVGDAY`, `statistic=NOT_ESTABLISHED` → `unknown`), `discharge_daily_max` (`KNOWN("max")`), `discharge_daily_min` (`KNOWN("min")`) — `source_unit="mc/s"`, `normalized_unit="m3/s"`.
     - `stage_daily_avgday` (`livello_storico:AVGDAY`, `statistic=NOT_ESTABLISHED` → `unknown`), `stage_daily_max` (`KNOWN("max")`), `stage_daily_min` (`KNOWN("min")`) — `source_unit="m"`, `normalized_unit="m"`.
   - Temporal facts: `frequency=KNOWN("P1D")`, `temporal_support=KNOWN("calendar_day")`, `clipping_axis=ClippingAxis.CALENDAR_DATE`, `label_time=None`, `day_definition`/`timestamp_anchor`/`time_zone=SOURCE_SILENT`. Stage vertical reference and datum: `SOURCE_SILENT`; discharge vertical: `NOT_ESTABLISHED`.
   - Zero `AnnotationSchema`; 1:1 `(station_id, product_id)` `SourceIdentity` (`variant=None`, namespace `it_umbria.ckan_storico.v1`).
   - Every kept station has strictly `1` `ID_SENSORE_DETTAGLIO` (`0` multi-sensor stations). `portata_storico` has `149,321` duplicate `(station_id, date)` keys (`93,433` differing only on `ID_TIPOLOGIA_SENSORE` across `8` stations + `55,888` byte-identical; `443,627` unique daily keys); `livello_storico` kept stations have `52` byte-identical duplicate keys (`0` conflicts across both archives).
   - Missing values use strictly literal `"NA"` (`33,501` discharge raw rows; `45,874` stage kept raw rows; `0` partial-null rows), preserved as `ValueState.PUBLISHED_NULL` (`value=None`). Finite numeric extremes (including negative discharge `-0.395 mc/s` at `496000` and stage spikes `-291.8 m` to `+2621.44 m`) are preserved verbatim as `ValueState.PUBLISHED_VALUE`.
4. **Shared `BulkStore` architecture (`src/rivretrieve/_internal/store/`):**
   - `compile_store_batches` and `certify_store_batches` (format version 12) independently reconcile `publisher_records` vs. `expected_emitted_rows` per `SourceUnitCount`, enforce strictly increasing UTF-8 `(product.encode("utf-8"), year)` and `station_id.encode("utf-8")` partition ordering, support `Disposition.DELIBERATELY_DISCARDED`, `Disposition.RECONSTRUCTIBLE`, and `Disposition.RETAINED`, and reuse `compilation_transaction`, `verify_publisher_artifacts`, `CompilationResources`, `SpillHandlePool`, `SpillClosingIterator`, and `iter_station_sorted_lines`.
   - Peer bulk-store exemplars on `port/it-umbria`: `src/rivretrieve/_internal/providers/cl_dga/{config,bulk,plugin}.py` (two-ZIP bulk history) and `src/rivretrieve/_internal/providers/es_cedex/{config,bulk,plugin}.py` (dynamic discovery via `BulkDownloadRequest.transfer` + multi-product fan-out compilation).
   - In `ProviderConfig`, `Daily` requires a `DailyLabelTime` instance (even when `PhysicalFacts.label_time` is `None` and `clipping_axis=ClippingAxis.CALENDAR_DATE`); all four existing `BulkStore` providers (`ca_eccc`, `cl_dga`, `es_cedex`, `pl_imgw`) declare `semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))`.

---

## 3. Settled Step 4 Contract and Decisions

### 3.1 Dynamic CKAN Discovery, Download, and `source_vintage` Policy

Implement CKAN discovery and bulk download in `src/rivretrieve/_internal/providers/it_umbria/bulk.py` (`discover_it_umbria_artifacts`, `download_it_umbria_history`):

- **Dynamic CKAN `package_show` discovery:**
  - Query the two stable CKAN v3 `package_show` endpoints through the caller-supplied `BulkDownloadRequest.transfer` callback (writing into a temporary directory under `destination.parent`, matching `es_cedex/bulk.py`; zero direct HTTP client imports inside provider modules per `TID251`):
    1. `https://dati.regione.umbria.it/api/3/action/package_show?id=servizio-idrografico-dati-idrometro-portata-storico`
    2. `https://dati.regione.umbria.it/api/3/action/package_show?id=servizio-idrografico-dati-idrometro-livello-storico`
  - Fail closed (`ValueError`) unless each JSON payload decodes cleanly as UTF-8 JSON with `success is True`, `result.resources` is a list, and **exactly one** resource matches:
    - `format` (case-insensitive stripped) equals `"ZIP"`,
    - parsed `url` has `scheme == "https"`, `netloc == "dati.regione.umbria.it"`, no fragment/credentials, and final path segment equal to the exact expected filename:
      - `rilevazioni_idrometro_portata_storico_dati_giornalieri.zip` (discharge)
      - `rilevazioni_idrometro_livello_storico_dati_giornalieri.zip` (stage)
  - Reject missing, duplicate/ambiguous, non-HTTPS, or off-host resource URLs.
- **Parallel ZIP download and failure hygiene:**
  - Validate `max_in_flight` is a positive `int`, `destination` does not already exist (nor symlink), and `destination.parent` exists.
  - Download both resolved ZIPs into `destination.with_name(f"{destination.name}-{filename}")` using shared `transfer_artifacts_parallel(..., max_in_flight=max_in_flight)`.
  - For each target, verify the resulting file is a regular non-symlink file with `st_size > 0`; on any failure (including partial multi-file failure), unlink all partially created target files before re-raising.
- **`source_vintage=None`:**
  - Return two ordered `DownloadedBulkArtifact` items `(portata, livello)` with `source_vintage=None` (matching `cl_dga` and `es_cedex`). CKAN `last_modified` timestamps are automated file-upload timestamps and must not substitute for an established hydrological publication vintage (`StoreManifest` contract).

### 3.2 `PublisherServicePolicy` and `ProviderConfig`

- **`PublisherServicePolicy` (`IT_UMBRIA_BULK_POLICY` in `bulk.py` or `config.py`, ready for Step 5 plugin wiring):**
  - `service_id = "it_umbria.ckan_bulk"`
  - `host_origins = ("https://dati.regione.umbria.it",)`
  - `operations = ("bulk_index", "bulk_download")`
  - `recommendations = OperatingRecommendation(minimum_interval_seconds=0.5, max_in_flight=2, stream_read_timeout_seconds=120.0, stream_chunk_bytes=262_144, reason=...)`
  - Polite operating baseline consistent with `robots.txt` (empty `Disallow:`, `Access-Control-Allow-Origin: *`), Step 1's zero-throttling captures, and peer bulk providers (`cl_dga`, `es_cedex`).
- **`src/rivretrieve/_internal/providers/it_umbria/config.py`:**
  - `ProviderConfig` with `zone=ZoneValue("unknown")`, all 6 products:
    - `discharge_daily_avgday`, `discharge_daily_min`, `discharge_daily_max` → `Unit.M3_S`, `semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))`, coordinates referencing `portata_storico` ZIP filename and column (`AVGDAY` / `MINDAY` / `MAXDAY`).
    - `stage_daily_avgday`, `stage_daily_min`, `stage_daily_max` → `Unit.M`, `semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))`, coordinates referencing `livello_storico` ZIP filename and column (`AVGDAY` / `MINDAY` / `MAXDAY`).
  - `cache = CacheConfig(store=ObservationStoreConfig(format_version=12, required_free_bytes=IT_UMBRIA_REQUIRED_FREE_BYTES))` with a conservative, archive-proportional `IT_UMBRIA_REQUIRED_FREE_BYTES` (e.g., `500_000_000` bytes covering ~7.6 MB compressed ZIPs, ~120 MB uncompressed CSVs, ~120 MB spill/sort workspace, and compiled Parquet store with >3x margin).

### 3.3 Station Filtering During Compilation

- **Exclude the 5 certified non-river stations (`EXCLUDED_NON_RIVER_IDS`):**
  - Skip rows whose `ID_STAZIONE` is in `frozenset({"74200", "75000", "485300", "151800", "407200"})` from emitted observation rows (while still counting raw scanned lines in `publisher_records` and validating structural row/header integrity).
- **Allow future valid non-excluded stations:**
  - Do **not** reject stations outside the packaged 52-station catalogue snapshot; any newly added non-excluded station in a future Monday `storico` ZIP compiles cleanly into the local store (matching `cl_dga` and `ca_eccc`, while `rr.find()` offline discovery continues to be governed by the audited 52-station packaged catalogue).

### 3.4 Streaming Compilation, Lossless Deduplication, and Certification

Implement `ItUmbriaCompileRequest`, `compile_it_umbria`, and `decode_it_umbria_batches` in `src/rivretrieve/_internal/providers/it_umbria/bulk.py`:

- **Compile request validation (`ItUmbriaCompileRequest`):**
  - Requires exactly `2` distinct `DownloadedBulkArtifact` entries (one discharge ZIP, one stage ZIP — validated by filename suffix and canonical HTTPS `dati.regione.umbria.it` URL), `source_vintage=None` on both, and distinct resolved paths.
  - Compiles through `compilation_transaction`, `verify_publisher_artifacts`, `CompilationResources` (`CompilationPhase.EXTRACTION` and `CompilationPhase.COMPILE`), and `certify_store_batches`.
- **Archive and row validation (fail-closed):**
  - Each ZIP must contain strictly `1` non-directory, non-symlink `.csv` member (reject multi-member ZIPs, directories, symlinks, invalid ZIPs).
  - Decode as UTF-8 (allowing UTF-8 BOM on the header line; reject NUL bytes, invalid UTF-8, empty or header-only files, ragged/truncated rows, or headers missing any of the 16 required `storico` columns).
  - Enforce exact `STRUMENTO == "Idrometro"`, `TIPO_STRUMENTO` (`"Portata"` / `"Idrometro"`), and `UNITA_MISURA` (`"mc/s"` / `"m"`).
  - Enforce valid calendar dates `(ANNO, MESE, GIORNO)`, non-blank `ID_STAZIONE`, non-blank `ID_SENSORE_DETTAGLIO`, and strictly **one** distinct `ID_SENSORE_DETTAGLIO` per kept `station_id` across the entire archive (fail closed on multi-sensor stations, whether on disjoint or overlapping dates).
  - Parse `AVGDAY`, `MINDAY`, and `MAXDAY` strictly: literal `"NA"` (after strip) → `(None, ValueState.PUBLISHED_NULL.value)`; finite floats → `(float(token), ValueState.PUBLISHED_VALUE.value)` verbatim (no filtering or clipping of negative discharge or extreme stage spikes); any other non-numeric or non-finite (`NaN`/`Inf`) token fails closed.
- **Lossless duplicate collapse vs. conflict failure:**
  - When a kept `(station_id, obs_date)` appears multiple times within an archive (including `ID_TIPOLOGIA_SENSORE` join fan-out across the 8 discharge stations and exact duplicate lines), collapse duplicates **only when all 11 retained columns match identically** (after stripping consistent with CSV representation; specifically `ID_SENSORE_DETTAGLIO`, `COMUNE`, `NOME_STAZIONE`, `LATITUDINE`, `LONGITUDINE`, `ANNO`, `MESE`, `GIORNO`, `AVGDAY`, `MINDAY`, `MAXDAY`).
  - Fail closed immediately if any duplicate `(station_id, obs_date)` differs on any value, `NA`-vs-value state, sensor ID, or retained station/date field.
- **Exact `SourceUnitCount` reconciliation & partition order:**
  - Partition spill units by `(archive_kind, year)` using shared `SpillHandlePool`, `SpillClosingIterator`, and `iter_station_sorted_lines`.
  - For each `(archive_kind, year)` unit:
    - `publisher_records` = exact raw CSV data lines scanned for that `(archive_kind, year)` (including excluded non-river rows and collapsed identical duplicates).
    - `expected_emitted_rows` = `3 × deduplicated_kept_daily_rows` emitted across the 3 products for that `(archive_kind, year)`.
    - Note: if a `(archive_kind, year)` partition contains only excluded non-river rows (`deduplicated_kept_daily_rows == 0`), it has `expected_emitted_rows == 0` and must still be accounted for cleanly in `SourceUnitCount` / `expected_publisher_records` without emitting empty batches! (Verify whether `livello_storico` has any excluded-only years; handle both cases cleanly.)
  - Emit partitions in strictly increasing UTF-8 `(product.encode("utf-8"), year)` order and strictly non-decreasing `station_id.encode("utf-8")` order within each partition (required by `compile_store_batches`):
    - Discharge: `discharge_daily_avgday`, `discharge_daily_max`, `discharge_daily_min`
    - Stage: `stage_daily_avgday`, `stage_daily_max`, `stage_daily_min`
    (Note alphabetical order: `avgday` < `max` < `min`!)
  - Register each `(archive_kind, year)` `SourceUnitCount` once on the first product of that archive (`*_avgday`) and emit `SourceUnitContribution` across all three products so `SUM(emitted_rows) == expected_emitted_rows == 3 × deduplicated_kept_daily_rows`.
- **Exact `SourceColumnDisposition` (32 prefixed columns: `portata_storico.<COL>` and `livello_storico.<COL>`):**
  - `Disposition.RECONSTRUCTIBLE` (4 per archive):
    - `ID_STAZIONE`: identical to `station_id`
    - `STRUMENTO`: constant `"Idrometro"`
    - `TIPO_STRUMENTO`: constant `"Portata"` (`discharge_*`) / `"Idrometro"` (`stage_*`)
    - `UNITA_MISURA`: constant `"mc/s"` (`discharge_*`) / `"m"` (`stage_*`), matching `source_unit`
  - `Disposition.DELIBERATELY_DISCARDED` (1 per archive):
    - `ID_TIPOLOGIA_SENSORE`: explicit rationale noting it is an undocumented upstream join key differing across collapsed identical duplicate rows on 8 discharge stations with zero value conflicts.
  - `Disposition.RETAINED` (11 per archive — 22 total retained `pl.String()` columns on `NativeObservationBatch`, populated for the active archive's products and `None` for the other archive's products, matching `cl_dga/bulk.py`):
    - `ID_SENSORE_DETTAGLIO`, `COMUNE`, `NOME_STAZIONE`, `LATITUDINE`, `LONGITUDINE`, `ANNO`, `MESE`, `GIORNO`, `AVGDAY`, `MINDAY`, `MAXDAY`.

---

## 4. Scope Boundaries and Explicit Exclusions

- **Target branch:** `port/it-umbria` only (**never `main`**).
- **Zero shared-engine edits:** No changes outside `src/rivretrieve/_internal/providers/it_umbria/`, `tests/`, and `RivRetrieve/verification-evidence` (`verification/`, `tests/`, `research/`).
- **Deferred to Step 5 (`#1672`):**
  - Changing `src/rivretrieve/_internal/providers/it_umbria/plugin.py` from `CatalogueOnly()` to `BulkStore(...)` and registering `IT_UMBRIA_BULK_POLICY` on `PLUGIN.service_policies`.
  - Updating `generate_catalogue.py` / `catalogue/provider.json` `bulk_observations` from `"none"` to `"true: ..."` and rebuilding packaged `catalogue/*` for bulk-enabled status.
  - End-to-end public `rr.download("it_umbria")` / `rr.get(...)` integration tests and `docs/request-policies.md` regeneration.
- **Deferred to Steps 6–7 (`#1673`–`#1674`):** CAMELS-IT / external observational verification, `README.md` / coverage-map / user-facing docs (including early-January rollover lag caveat).
- **Excluded in v1:** `anno_corrente` daily CSVs, monthly/annual CSVs, CKAN Datastore routes, water temperature, meteorological datasets, and the 5 non-river stations.

---

## 5. Two-Phase Delivery and Verification Plan

### Phase A — `RivRetrieve/verification-evidence` (`main` PR, independently reviewed & merged first)

No new live captures or GitHub Release collections needed (`it_umbria-access-2026-12-30-v1` release `503997796` already retains both CKAN `package_show` JSONs and both complete daily `storico` ZIPs).

1. Extend `tests/source/test_it_umbria_catalogue.py` (or add a bound `tests/source/test_it_umbria_bulk.py` registered in `archive/test_bindings.py` and `verify.py` `PRIVATE_TESTS` — reusing existing `it_umbria-access-2026-12-30-v1`) to certify:
   - `discover_it_umbria_artifacts` and `download_it_umbria_history` against the retained CKAN `package_show` JSONs and retained `storico` ZIPs (exact resolved HTTPS URLs, `source_vintage=None`, non-empty files).
   - Full `compile_it_umbria` streaming certification across **both complete retained `storico` ZIPs** (`597,786` raw discharge rows + `659,388` raw stage rows) into a temporary `StoreRoot`:
     - Verify `ValidatedStore` manifest (`format_version == 12`, `source_vintage is None`, all 32 `source_columns` and `source_column_dispositions`, exact partition counts matching `3 × deduplicated_kept_daily_rows` across all 6 products, zero rows for the 5 excluded non-river stations, `43` discharge stations and `52` stage stations).
     - Verify `StoreReader` read-back parity on representative stations (`77000` fan-out witness, `496000` negative discharge `-0.395 mc/s`, `451200` negative stage `-291.8 m`, upper stage spike `+2621.44 m`, `913200` `Elenco`-missing station, `"NA"` `PUBLISHED_NULL` preservation, and `facts_id` parity against `catalogue.source_descriptions`).
2. Extend `research/it-umbria-source-access.md` with **Section 9 (Step 4: Retrieval behavior, CKAN discovery, and streaming bulk-store compilation)** recording exact compiled counts, `SourceUnitCount` reconciliation, `SourceColumnDisposition` rationale, and remaining Step 5–7 handoffs.
3. Pass `ruff format --check`, `ruff check`, `ty check`, `python -m archive validate`, `pytest -q`, independent review, and merge into `verification-evidence` `main`.

### Phase B — `RivRetrieve/RivRetrieve` (`port/it-umbria` PR, independently reviewed & merged after Phase A)

1. Add `src/rivretrieve/_internal/providers/it_umbria/config.py` and `src/rivretrieve/_internal/providers/it_umbria/bulk.py` (keeping `series.py`'s Step 3 public API intact and `plugin.py` as `CatalogueOnly()`).
2. Add comprehensive offline unit tests in `tests/test_it_umbria_bulk.py` (developed test-first) covering:
   - CKAN `package_show` discovery happy path + fail-closed cases (invalid JSON, `success=false`, missing resource, duplicate matching ZIPs, non-HTTPS/off-host URL, wrong filename).
   - `download_it_umbria_history` parallel transfer, `source_vintage=None`, destination-exists / symlink / empty-file rejection, and partial-download cleanup on failure.
   - `ItUmbriaCompileRequest` validation (wrong artifact count, non-`None` vintage, unexpected URL/filename, duplicate paths).
   - `compile_it_umbria` & `decode_it_umbria_batches` end-to-end streaming compilation + `StoreReader` read-back:
     - All 6 products in strict UTF-8 `(product, year)` order (`avgday`, `max`, `min`), `source_unit` (`mc/s` / `m`), `time_zone="unknown"`, `ValueState.PUBLISHED_VALUE` & `ValueState.PUBLISHED_NULL` (`"NA"`), verbatim negative/extreme values, and all 22 retained source columns + 4 reconstructible + 1 deliberately discarded per archive.
     - Exact `ID_TIPOLOGIA_SENSORE` join fan-out & identical-duplicate collapse with exact `SourceUnitCount` accounting (`publisher_records` vs `expected_emitted_rows`).
     - Exclusion of `EXCLUDED_NON_RIVER_IDS` (including a year containing only excluded rows) while permitting additional valid non-excluded river stations.
     - Fail-closed rejection of conflicting duplicate values, conflicting retained metadata on duplicates, multi-`ID_SENSORE_DETTAGLIO` stations (disjoint and overlapping dates), blank sensor/station IDs, bad/multi-member/symlink ZIPs, NUL bytes, wrong unit/instrument/header, invalid dates, non-`"NA"`/non-finite tokens, and insufficient free-space probes.
3. Pass `ruff format --check`, `ruff check`, `ty check src/rivretrieve/_internal/providers/it_umbria`, `docs/scripts/metadata_fields.py --check`, offline test suite (`test_it_umbria_bulk.py`, `test_it_umbria_series.py`, `test_it_umbria_catalogue.py`, and shared architecture/contract tests), and controlled `verify.py --catalogue-inputs` against merged Phase A `verification-evidence` `main` (purging the 6 heavy ephemeral subdirectories immediately after inspecting summaries/logs).
4. Pass independent review, merge into **`port/it-umbria`**, run target-branch verification on merged `port/it-umbria`, clean up disposable worktrees/branches, post public Step 4 handoff on `#1671`, and close `#1671` (`COMPLETED`).

---

## 6. Externally Observable Evidence of Success

- `src/rivretrieve/_internal/providers/it_umbria/{config,bulk}.py` and `tests/test_it_umbria_bulk.py` exist on `port/it-umbria` with zero shared-engine changes and `plugin.py` still `CatalogueOnly()`.
- `download_it_umbria_history` resolves both `storico` ZIP URLs dynamically from retained CKAN `package_show` payloads and rejects tampered/off-host/ambiguous responses.
- `compile_it_umbria` compiles the complete retained `portata_storico` and `livello_storico` ZIPs into a sealed revision-12 `ValidatedStore` passing `certify_store_batches` and `StoreReader` read-back parity across all 6 products and 52 kept stations (`0` rows from the 5 excluded non-river stations).
- All static checks (`ruff`, `ty`), offline tests, and controlled target-branch `verify.py --catalogue-inputs` (including private full-archive compilation certification) pass on merged `port/it-umbria`.
- Effort `#1671` is closed (`COMPLETED`) with a safe public handoff pointing to Step 5 (`grill-me 1672`); `#1602` remains `OPEN` and `#870` remains `- [ ] 🚧`.

---

## 7. Material Risks, Limitations, and Implementation Discretion

- **Calendar-year rollover risk:** Step 1 observed `storico` covering `2026-01-01..2026-12-12` alongside `anno_corrente`, but Regione Umbria's early-January rollover timing has not been observed live. Documenting a possible early-January lag caveat belongs to Step 7 user docs; if `storico` ever stops including current-year rows, a future follow-up can revisit `anno_corrente`.
- **Future non-river stations:** Because compilation filters only the 5 certified `EXCLUDED_NON_RIVER_IDS` rather than hardcoding a frozen 52-station allowlist, a future non-river gauge added upstream would compile until a catalogue maintenance refresh adds it to `EXCLUDED_NON_RIVER_IDS`. Offline discovery (`rr.find()`) remains strictly limited to the audited 52-station catalogue.
- **Open to implementation:** Internal spill batch sizes (`ROWS_PER_BATCH`, `SORT_ROWS_PER_FETCH`, `MAX_OPEN_SPILLS`), exact helper decomposition between `series.py` and `bulk.py` (preserving `series.py`'s existing Step 3 public exports), and whether the private Step 4 certification test lives in `tests/source/test_it_umbria_catalogue.py` or a dedicated `tests/source/test_it_umbria_bulk.py`.
