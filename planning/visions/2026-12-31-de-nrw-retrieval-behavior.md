# Vision: Germany (North Rhine-Westphalia) LANUK OpenGeodata (`de_nrw`) — Retrieval Behavior

- **Associated Effort:** [RivRetrieve/RivRetrieve#1779](https://github.com/RivRetrieve/RivRetrieve/issues/1779) (Step 4 of Program [RivRetrieve/RivRetrieve#461](https://github.com/RivRetrieve/RivRetrieve/issues/461), tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Target branch:** `port/de-nrw` in `RivRetrieve/RivRetrieve` (never `main`); any private evidence updates (none currently expected) target `main` in `RivRetrieve/verification-evidence`.
- **Prior completed visions on `port/de-nrw`:**
  - Step 1: `planning/visions/2026-12-31-de-nrw-source-scope-and-access.md` (PR `#1788`, `#1771` closed; evidence `de_nrw-access-2026-12-31-v1`, release `505210102`)
  - Step 2: `planning/visions/2026-12-31-de-nrw-station-catalogue-and-metadata.md` (PR `#1791` / `#1796`, `#1777` closed; evidence `de_nrw-catalogue-2026-12-31-v1` release `505245919` and `de_nrw-catalogue-native-2026-12-31-v1` release `505263215`, merged in `RivRetrieve/verification-evidence#344`)
  - Step 3: `planning/visions/2026-12-31-de-nrw-series-identity-and-physical-meaning.md` (PR `#1800` / `#1809`, `#1778` closed, `port/de-nrw` at `e431221b`; evidence `de_nrw-series-meaning-2026-12-31-v1` release `505349385`, merged in `RivRetrieve/verification-evidence#345` at `b8e6813a`)
- **Completion designation:** Implementing and verifying this vision completes Effort [#1779](https://github.com/RivRetrieve/RivRetrieve/issues/1779). Do not tick [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) to `[x]` (it remains `- [ ] 🚧` until Step 8 merges into `main`).

---

## 1. Objective and Why It Matters

Establish and implement the defensible, fail-closed `BulkStore` retrieval and streaming compilation contract for `de_nrw` (`hydro/q/` checked discharge and `hydro/w/` checked stage on `www.opengeodata.nrw.de`) inside `src/rivretrieve/_internal/providers/de_nrw/`, with **zero shared-engine edits**.

Steps 1–3 settled `BulkStore` as the access kind, certified the 251-station Format v4 catalogue, and locked down the 5 native `(product, unit)` `PhysicalFacts` and two-segment `time_zone` rules (`+01:00` primary, `SOURCE_SILENT` / `"unknown"` legacy naive fallback). Step 4 turns those facts into a working, bounded-disk, fail-closed discovery, download, and Revision-12 store compilation pipeline ready for Step 5 ([`#1781`](https://github.com/RivRetrieve/RivRetrieve/issues/1781)) to wire into `PLUGIN.observations`.

---

## 2. Scope Boundaries and Explicit Exclusions

- **In scope:**
  - `src/rivretrieve/_internal/providers/de_nrw/discovery.py`: strict discovery and completeness validation of `hydro/q/index.json` and `hydro/w/index.json`.
  - `src/rivretrieve/_internal/providers/de_nrw/config.py`: `ProviderConfig` declaring `discharge` and `stage` with `UnknownTemporalSupport()`, `ZoneValue("unknown")`, and Revision-12 `ObservationStoreConfig` with conservative `required_free_bytes`.
  - `src/rivretrieve/_internal/providers/de_nrw/bulk.py`: `download_de_nrw_history`, `DeNrwCompileRequest`, `compile_de_nrw`, and `decode_de_nrw_batches` wired through shared `compile_store_batches`, `certify_store_batches`, `compilation_transaction`, `verify_publisher_artifacts`, `CompilationResources`, and `bulk_io.py`.
  - Hardening in `src/rivretrieve/_internal/providers/de_nrw/series.py`: tighten `parse_hydro_csv_value` to reject Python numeric underscores (`"_" in text`) with `UnsupportedSourceStructureError`, and extend `source_series(...)` (e.g., `include_known_timezone: bool = True`) so naive-only stations can register `(naive,)` cleanly without affecting Step 3 catalogue certification.
  - Focused unit, failure-mode, and genuine retained-witness compilation tests (e.g., `tests/test_de_nrw_retrieval.py` or `tests/test_de_nrw_bulk.py`), covering normal multi-decade compilation, `NA` preservation, two-segment `time_zone`, duplicate handling, discovery/completeness guards, atomic download cleanup, and store read-back via `read_store`.
- **Explicit exclusions:**
  - **`plugin.py` remains `observations=CatalogueOnly()` during Step 4:** Wiring `BulkStore(config_loader=..., download=..., compile=...)` into `PLUGIN`, end-to-end public API integration (`rr.download("de_nrw")`, `rr.get_observations(...)`), and lazy-import plugin verification belong to Step 5 ([`#1781`](https://github.com/RivRetrieve/RivRetrieve/issues/1781)).
  - **Zero shared-engine changes:** Do not modify files outside `src/rivretrieve/_internal/providers/de_nrw/` and `tests/` on `port/de-nrw`. Verified during discovery that `ProviderConfig` (`UnknownTemporalSupport`), `BulkStore`, `store/compiler.py`, and `conversion.py` (per-`facts_id` multi-unit scaling and two-segment `time_zone` clipping) already satisfy every `de_nrw` requirement natively.
  - **`hygon/` (*Hydrologische Rohdaten*):** Excluded in Step 1 (`#1771`); no rolling raw stage or water temperature retrieval in v1.
  - **No new private archive publication expected:** Existing retained collections (`de_nrw-access-2026-12-31-v1`, `de_nrw-catalogue-2026-12-31-v1`, `de_nrw-series-meaning-2026-12-31-v1`) already retain `hydro/{q,w}/index.json`, all `262` ZIP Central Directories, and `7` genuine witness ZIPs (including *Gravenhorst-Ostfeld* naive + cross-decade duplicate, *Lippstadt 2* all-`NA`, *Hovestadt* `value[m]`, *Ahrhütte-Neuhof* `2010s`/`2020s` decade boundary + `2026` rows, and *Sieg* `l/s` + `mm`). Only upload new private evidence if implementation encounters an unretained upstream quirk.

---

## 3. Empirical Evidence Established During Discovery

An offline audit of all **262 retained `hydro/` ZIP Central Directories** (`de_nrw-catalogue-2026-12-31-v1`), `hydro/{q,w}/index.json` (`de_nrw-access-2026-12-31-v1`), and the **7 retained witness ZIPs** (`de_nrw-series-meaning-2026-12-31-v1`) established:

1. **Manifest structure (`hydro/q/index.json` & `hydro/w/index.json`):**
   - `hydro/q/index.json`: `16` catchment datasets (`*_Abfluesse_CSV`), `130` ZIPs; `hydro/w/index.json`: `16` catchment datasets (`*_Wasserstaende_CSV`), `132` ZIPs; total **`262` ZIPs**, `0` non-ZIP entries.
   - Each file entry has `{"name": "<Catchment>-NRW-<Q|W>_<YYYY>-<YYYY>_EPSG25832_CSV.zip", "size": "<bytes>", "timestamp": "<ISO8601-mtime>"}`.
   - `timestamp` is a per-ZIP server file-generation mtime (varying from `2026-06-19T01:27:17` on `Erft 1930-1939` to `2026-12-25T05:55:...` on other ZIPs), **not** a declared publisher vintage or coverage-end date.
2. **Archive scale and per-decade footprint (`2,837` CSVs across `262` ZIPs):**
   - Total compressed CSV payload: **`1,457,710,481` B (`1.458 GB`)**.
   - Total uncompressed CSV payload: **`18,932,385,031` B (`18.932 GB`)** (~`315M` rows).
   - Largest single ZIP uncompressed: `Ruhreinzugsgebiet-NRW-Q_2010-2019` (`712.9 MB`).
   - Largest single `(product, decade)` uncompressed: `W 2020-2029` (**`3.401 GB`** across `16` ZIPs), followed by `Q 2010-2019` (`2.903 GB`), `W 2010-2019` (`2.564 GB`), `Q 2000-2009` (`2.202 GB`), `Q 2020-2029` (`2.201 GB`), `W 2000-2009` (`1.822 GB`).
   - `0` empty ZIPs, `0` non-CSV members, `0` symlink members, `0` header-only CSVs (`uncompressed_size <= 80 B`), `0` CRLF or BOM files across witnesses, `0` quoted CSV rows.
3. **Decade boundaries, lagging CSV `year_range`, duplicates, and `NA` files:**
   - **Single duplicate CSV across all `2,837` entries:** `3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv` (`214 B`, `3` rows from `1900`–`1902`, `CRC32 0xfe151db6`) appears **byte-identically** in both `Emseinzugsgebiet-NRW-W_1900-1909` and `Emseinzugsgebiet-NRW-W_1910-1919`. All 3 rows fall in `1900`–`1902` (none in `1910`–`1919`).
   - **Zero other duplicates:** `0` other repeated CSV filenames across ZIPs, `0` overlapping `year_range`s between distinct CSV filenames for any `(station, product)`, `0` within-CSV or cross-ZIP duplicate timestamps across the 7 witness ZIPs, `0` unsorted CSVs, `0` `station_no != filename station_id` mismatches.
   - **Lagging CSV filename `year_range`:** `*_2020-2025_*.csv` files legitimately contain `2026` rows (up to `2026-12-24`) within `*_2020-2029_EPSG25832_CSV.zip`.
   - **Genuine all-`NA` CSVs:** Exist in the archive (e.g., `2783990000100_Lippstadt 2_2020-2025_Wasserstand_cm.csv` and `2784149100100_Siedlingsheide 2_2020-2025_Wasserstand_cm.csv`, `9` rows each, all `NA`), plus trailing `NA` rows on active stations (*Ahrhütte-Neuhof* `2026-11-01..2026-12-24`).

---

## 4. Settled Step 4 Contracts and Decisions

### 4.1 Dynamic `index.json` Discovery & Completeness Boundary
- Fetch `https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/q/index.json` and `.../hydro/w/index.json` exclusively through `BulkDownloadRequest.transfer` (zero direct HTTP client imports, satisfying `TID251`).
- Strictly validate both JSON manifests:
  - Require object root with non-empty `datasets` list; each dataset must have a matching suffix (`_Abfluesse_CSV` under `hydro/q/`, `_Wasserstaende_CSV` under `hydro/w/`) and a non-empty `files` list.
  - Each file entry must match `<Catchment>-NRW-<Q|W>_<YYYY>-<YYYY>_EPSG25832_CSV.zip` (matching the route's product `Q` vs `W` and a valid decade `start_year <= end_year`, `end_year - start_year == 9`), declare a positive integer byte `size`, and produce a unique canonical HTTPS URL; reject non-ZIP entries, path traversal, duplicate filenames/URLs, or malformed JSON with `ValueError`.
- **Completeness guard (settled):** Require all **16 known NRW catchment prefixes** (`Ahreinzugsgebiet`, `Diemeleinzugsgebiet`, `Edereinzugsgebiet`, `Emseinzugsgebiet`, `Erfteinzugsgebiet`, `Issel-Berkel-Vechteeinzugsgebiet`, `Lahneinzugsgebiet`, `Lippeeinzugsgebiet`, `Niers-u-Schwalmeinzugsgebiet`, `RheingrabenNord`, `Ruhreinzugsgebiet`, `Rureinzugsgebiet`, `Siegeinzugsgebiet-Oestl`, `Siegeinzugsgebiet-Westl`, `Weserzufluesse`, `Wuppereinzugsgebiet`) to be present in **both** `hydro/q/index.json` and `hydro/w/index.json` (catching truncated/partial upstream publishes), while **dynamically accepting new decades** (e.g., `2030-2039`) or additional valid catchment datasets without requiring code edits.
- **Atomic download:** Transfer all discovered ZIPs using `transfer_artifacts_parallel(..., max_in_flight=max_in_flight)` into unique paths derived from `destination`, verify every written file is a non-empty regular file (not a symlink), and unlink all downloaded files on any error.
- **`source_vintage = None`:** Per `store/validation.py` (`"retrieval time, HTTP modification time, archive entry timestamps, and observed dates never substitute"`), every `DownloadedBulkArtifact.source_vintage` and `StoreCompileRequest.source_vintage` remains `None`.
- **`PublisherServicePolicy`:** Retain the existing `de_nrw.opengeodata_nrw` policy in `plugin.py` (`minimum_interval_seconds=0.25`, `max_in_flight=2`, `stream_read_timeout_seconds=120.0`, `stream_chunk_bytes=262_144`, operations `("bulk_index", "bulk_download", "catalogue_capture")`).

### 4.2 Two-Pass Decade-by-Decade Streaming Compilation & Partition Ordering
- `DeNrwCompileRequest` validates the ordered non-empty `publisher_artifacts` tuple (unique canonical `hydro/{q,w}/` URLs, matching basenames, `source_vintage is None`, unique resolved paths, both `discharge` and `stage` present, and catchment completeness enforced at discovery; allow bounded multi-ZIP subsets in direct compiler unit/witness tests unless the full completeness flag is requested — keep request validation clean and explicit so unit tests with 2–7 genuine witness ZIPs work directly without bypassing core compile invariants).
- Because the full archive unpacks to **`18.93 GB`** while `ObservationBatchStream` requires upfront `expected_publisher_records`, `expected_emitted_rows`, and `expected_inventory_sha256` and `compile_store_batches` requires each station's `SourceSeries.facts` tuple to remain invariant across batches, `decode_de_nrw_batches` uses a **two-pass streaming pipeline** that never unpacks or spills all decades simultaneously:
  - **Pass 1 (zero-spill in-memory scan across all ZIPs in `(product, decade)` order):** Validate ZIP structure and CSV members, deduplicate exact byte-identical repeated CSV members `(product, member_filename) -> sha256` (fail closed on conflicting duplicate bytes), validate headers, row column counts, `station_no` parity, timestamps, values, and per-`(station_id, product)` unit consistency, compute upfront `expected_publisher_records`, `expected_emitted_rows`, and `expected_inventory_sha256` (excluding skipped byte-identical duplicates consistently from both inventory and emitted rows), and record each `(station_id, product)`'s complete observed timezone-segment set (`has_known_tz`, `has_naive_tz`) so `SourceSeries.facts` is fixed before the first batch is yielded.
  - **Pass 2 (bounded `(product, decade)` spill-and-yield pass):** Process strictly in `(product, decade)` order (`discharge` before `stage`, ascending decade). For each `(product, decade)` group, stream only that decade's non-duplicate CSV rows into per-year spill files via `SpillHandlePool`, routing every row by its **actual parsed timestamp year (`dt.year`)** rather than the lagging CSV filename `year_range`. Sort each year by `station_id` via `iter_station_sorted_lines`, verify zero duplicate `(station_id, product, timestamp)` rows per `(station_id, year)`, yield batches in strictly increasing `(product, year)` and non-decreasing `station_id` order with the invariant `SourceSeries` established in Pass 1, and unlink each year spill file immediately after yielding so peak temporary spill space stays bounded to one decade (max `3.40 GB` for `W 2020-2029`).
  - Track the highest emitted year per product; fail closed (`ValueError`) if a later decade ZIP contains any non-duplicate row whose `dt.year` falls into an already-emitted earlier year (which would violate `compile_store_batches`'s strictly increasing partition order).
  - Pre-check disk space with `CompilationResources` (`CompilationPhase.EXTRACTION` / `CompilationPhase.COMPILE`) and declare a conservative `required_free_bytes` floor in `config.py` (around `12 GB`, covering `1.46 GB` ZIP downloads + max `3.40 GB` decade spill/sort workspace + ~`3–5 GB` compiled Parquet store).

### 4.3 Duplicate CSV and Duplicate Timestamp Policy (Settled)
Following `nl_rws` / `si_arso` (exact-match dedup) and `es_cedex` / `pl_imgw` / `de_niwis` (fail-closed on conflict or duplicate timestamps):
- **Byte-identical repeated CSV members across decade ZIPs:** Track `(product, member_filename) -> sha256` across ZIPs. If an already-ingested `(product, member_filename)` reappears in a later decade ZIP with the **exact same SHA-256 bytes** (e.g., `3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv` in `Emseinzugsgebiet-NRW-W_1910-1919`), skip it cleanly without re-emitting its rows.
- **Conflicting duplicate CSV members:** If the same `(product, member_filename)` appears with **different SHA-256 bytes**, fail closed (`ValueError`).
- **Duplicate timestamps:** Fail closed (`ValueError`) on any duplicate `(station_id, product, timestamp)` row within a CSV or across distinct CSVs in the same year/station.
- **Unit consistency:** Fail closed (`ValueError`) if the same `(station_id, product)` ever declares conflicting native units across CSVs/decades.

### 4.4 Row Semantics, Validation, and Two-Segment `time_zone`
- Every ZIP member must be a non-directory, non-symlink `.csv` file matching `parse_hydro_csv_filename`; every ZIP must have at least one CSV member; every CSV must have a valid Step 3 header matching both the archive product (`discharge` vs `stage`) and filename unit (`parse_hydro_csv_header`), at least one data row (reject header-only CSVs), and strictly 4 columns (`validate_hydro_csv_row_columns`) with `station_no == filename station_id` and no NUL bytes.
- Every `NA` value row emits `value = None`, `value_state = ValueState.PUBLISHED_NULL.value` (preserving genuine all-`NA` CSVs such as *Lippstadt 2*); numeric values emit `value = float`, `value_state = ValueState.PUBLISHED_VALUE.value`; absent timestamps emit no row.
- Every ISO-8601 `+01:00` row emits `time_zone = "+01:00"` and `facts_id = physical_facts(product, unit_code, time_zone_known=True).facts_id`; every legacy space-separated naive row (`YYYY-MM-DD HH:MM:SS`) emits `time_zone = "unknown"` and `facts_id = physical_facts(product, unit_code, time_zone_known=False).facts_id`. Reject leading/trailing whitespace on `station_no` and `dateTime` cells during compilation so `RECONSTRUCTIBLE` rules remain strictly byte-exact. Using the complete segment set observed in Pass 1 and the extended `source_series(...)` helper in `series.py`, standard stations register `(primary,)`, mixed stations register `(primary, naive)`, and naive-only stations register `(naive,)` on their `SourceSeries` (and any station present in a downloaded archive compiles cleanly even if added by LANUK after Step 2's catalogue snapshot).
- Fail closed (`ValueError` / `UnsupportedSourceStructureError`) on bad ZIPs, unexpected headers, column count `!= 4`, `station_no` mismatch, non-`+01:00` offsets (`+02:00`, `Z`, etc.), comma decimals, underscore numerics (`"1_000"`), empty value tokens, or non-finite values (`NaN`/`Inf`).

### 4.5 Lossless `source_columns` Schema (Settled)
To satisfy `docs/design/observation-store-layout.md` (every raw `TEXT` cell whose exact formatting cannot be deterministically reconstructed must be `RETAINED`, matching `es_cedex`, `cl_dga`, and `pl_imgw`) while keeping the ~`315M`-row compiled store compact (~`3–5 GB`):
- `hydro.station_name` (`TEXT`): **`Disposition.RETAINED`** (low-cardinality dictionary-encoded station label per row).
- `hydro.station_no` (`TEXT`): **`Disposition.RECONSTRUCTIBLE`** — identical to engine `station_id` (no surrounding whitespace).
- `hydro.dateTime` (`TEXT`): **`Disposition.RECONSTRUCTIBLE`** — exact `YYYY-MM-DDTHH:MM:SS+01:00` when `time_zone == "+01:00"`, or `YYYY-MM-DD HH:MM:SS` when `time_zone == "unknown"` (no surrounding whitespace).
- `hydro.value` (`TEXT`): **`Disposition.RETAINED`** — verbatim raw CSV value string (e.g., `"-4"`, `"5.100"`, `"NA"`), preserving original decimal formatting alongside parsed `Float64` `value` and `value_state`.

### 4.6 `ProviderConfig` (`config.py`)
- `zone = ZoneValue("unknown")` (matching multi-segment/bulk providers; per-row `time_zone` and `PhysicalFacts` drive clipping and UTC conversion).
- `products`: `ProductId("discharge")` (`SourceCoordinates(DeNrwSourceCoordinates(...))`, `Unit.M3_S`, `UnknownTemporalSupport()`) and `ProductId("stage")` (`SourceCoordinates(DeNrwSourceCoordinates(...))`, `Unit.M`, `UnknownTemporalSupport()`).
- `cache = CacheConfig(store=ObservationStoreConfig(format_version=12, required_free_bytes=DE_NRW_REQUIRED_FREE_BYTES))`.

---

## 5. Externally Observable Evidence of Success

- `discovery.py`, `config.py`, `bulk.py`, and hardened `series.py` live exclusively under `src/rivretrieve/_internal/providers/de_nrw/`; `plugin.py` keeps `observations=CatalogueOnly()`; zero shared-engine files modified.
- Unit & contract tests pass offline (`--logic-only`), verifying:
  - `discover_de_nrw_artifacts` against retained-shape `hydro/{q,w}/index.json`: passes with all 16 catchments and dynamic extra decades/catchments; fails closed on missing baseline catchment, malformed JSON, non-ZIP entry, bad filename, non-positive size, or duplicate URL.
  - `download_de_nrw_history`: parallel download via `transfer`, non-empty regular-file check, atomic cleanup on failure, `source_vintage is None`.
  - `compile_de_nrw` / `decode_de_nrw_batches` + `read_store` round-trip:
    - Multi-unit `discharge` (`m³/s`, `l/s`) and `stage` (`cm`, `mm`, `m`) compilation and `convert()` scaling to `m3/s` / `m`.
    - Two-segment `time_zone` (`+01:00` + legacy naive `"unknown"` on *Gravenhorst-Ostfeld*).
    - Byte-identical duplicate CSV across adjacent decade ZIPs deduplicated cleanly; conflicting duplicate CSV (different bytes) fails closed; within-CSV and cross-CSV duplicate timestamps fail closed.
    - Lagging CSV filename `year_range` (`2020-2025` containing `2026` rows) partitioned into `year=2026`; out-of-order cross-decade regression fails closed.
    - All-`NA` CSVs and trailing `NA` rows preserved as `PUBLISHED_NULL` (`value=None`); absent timestamps emit no row.
    - Malformed ZIP, symlink member, non-CSV member, header-only CSV, `station_no` mismatch, non-`+01:00` offset, comma decimal, and underscore numeric (`"1_000"`) fail closed.
    - `SourceUnitInventoryHasher` / `certify_store_batches` single-pass certification passes cleanly (including exact source-unit reconciliation when byte-identical duplicate CSVs are skipped!).
- If retained witness ZIPs from `de_nrw-series-meaning-2026-12-31-v1` are exercised via controlled `verify.py` or a targeted private test, all `7` genuine witness ZIPs compile and seal cleanly into a Revision-12 store.
- `ruff check` (including `TID251` no direct HTTP imports), `docs/scripts/metadata_fields.py --check`, independent review, and `port/de-nrw` post-merge verification all pass; `#1779` is closed (`COMPLETED`) with a safe public handoff for Step 5 (`#1781`).

---

## 6. Material Remaining Uncertainty & Implementation Discretion

- **Unprobed `1920s–1940s` ZIPs:** Only `15` of `262` ZIPs were unpacked during Step 3 discovery. Any additional legacy naive timestamps in unprobed early decades are handled automatically by the two-segment `time_zone` rule; any unexpected cross-decade timestamp spill (e.g., a row in a `1960-1969` ZIP dated `1959`) or conflicting duplicate will fail closed during Step 5/6 full-archive compilation rather than silently corrupting the store.
- **Left to the implementing agent:** Exact batch size (`ROWS_PER_BATCH`), spill serialization format, exact `DE_NRW_REQUIRED_FREE_BYTES` constant (target ~`12 GB`), source-unit naming scheme (remembering that `certify_store_batches` reconciles `expected_publisher_records` / `expected_emitted_rows` against emitted rows, so skipped byte-identical duplicate CSVs must be excluded consistently from both the inventory count and emitted rows!), and internal helper decomposition.
