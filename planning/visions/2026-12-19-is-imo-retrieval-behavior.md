# Iceland: Icelandic Meteorological Office (`is_imo`) — retrieval behavior

Establish the live observation acquisition contract, static Zarr v2 chunk
pruning, zero-new-dependency Blosc1-LZ4 decoding, `site_no` addressing,
error/empty semantics, and operational pacing for the Icelandic Meteorological
Office (*Veðurstofa Íslands*, `is_imo`) on `port/is-imo`. A fresh implementing
agent can build, verify, and test the complete `is_imo` request planner,
decoder, and parser stack without modifying shared engine code, ready for Step 5
(`#1392`) to switch `declaration.py` from `CatalogueOnly()` to live
`LiveStages` registration.

Verified completion of the Step 4 work below completes
[#1391](https://github.com/RivRetrieve/RivRetrieve/issues/1391), Step 4 of
[Program #1299](https://github.com/RivRetrieve/RivRetrieve/issues/1299)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 4 of the provider-port guide](../../docs/maintenance/provider-ports.md#4-retrieval-behavior),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed visions for
[Step 1](2026-12-19-is-imo-source-scope-and-access.md) (`#1388`),
[Step 2](2026-12-19-is-imo-station-catalogue-and-metadata.md) (`#1389`), and
[Step 3](2026-12-19-is-imo-series-identity-and-physical-meaning.md) (`#1390`).

In `RivRetrieve/RivRetrieve`, target `port/is-imo` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's `main` branch and archive-intake conventions.

## Verified source behavior and repository facts

Step 4 builds directly on the merged Step 1–3 code on `port/is-imo`
(`5b3d147d`, `src/rivretrieve/_internal/providers/is_imo/{annotations,declaration,generate_catalogue,origins,series}.py`)
and the retained private archive collections in `RivRetrieve/verification-evidence`
(`5038a140`: `is_imo-access-2026-12-19-v1`, `is_imo-catalogue-native-2026-12-19-v1`,
`is_imo-series-2026-12-19-v1`). The following wire and repository facts were
verified before authoring:

- **Deterministic Zarr v2 URL structure (198/198 public series, 0 exceptions):**
  Every public river station-product (`67` stations, `external_web_visible == true`,
  excluding non-river stations `V459` and `V416`) lives at:
  `https://vedurstofa.wiskiweb.kisters.cloud/internet/timeseries/{site_no}/{station_no}/{stationparameter_name.replace('.', '_')}/{ts_shortname}/`
  Every station maps 1:1 to a single `site_no` (`0` conflicts), **but** `21/67`
  mappings are non-trivial and case-sensitive on S3/CloudFront (for example
  `V289 -> vhm162`, `V543 -> vhm107`, `V579 -> vhm107`, `V669 -> VHM669`).
  Stations sharing a `site_no` still have completely disjoint Zarr directories
  and `series_id`s because `station_no` is part of the path.
- **Zarr v2 layout and chunk distribution:**
  Each store contains:
  - `.zattrs`: JSON object declaring `"columns": ["data", "quality"]`,
    `"aggregations"` (UI hints with no separate Zarr sub-arrays), and optionally
    `"ts_spacing": null` (omitted on some stores such as `V10`). **Note:**
    `.zattrs` does **not** carry `station_no`, `stationparameter_name`,
    `ts_shortname`, or `unit_symbol` — those metadata fields are published in
    the three IMO filter Parquets (`surface_water_discharge.parquet`,
    `surface_water_level.parquet`, `surface_water_temperature.parquet`).
  - `time/.zarray`: Zarr v2 (`zarr_format == 2`, `dtype="<i8"`, UTC Unix epoch
    seconds, `chunks=[250000]`, `shape=[N]`, `fill_value=0`).
  - `data/.zarray`: Zarr v2 (`zarr_format == 2`, `dtype="<f8"`, `chunks=[250000,
    2]`, `shape=[N, 2]`, `fill_value=0.0`, column `0` = value, column `1` =
    quality key).
  - Chunk files `time/{i}` and `data/{i}.0`. Across sampled series, chunk counts
    range from `1` (`V669` `W/Cmd_L_SK`: `12,370` rows) up to **`29` chunks**
    (`V414` `W/Cmd_L_LB_S1`: `7,059,597` rows; `W/Cmd_L_LB_S2`: `7,032,422` rows).
- **Blosc1-LZ4 wire behavior (`flags=0x21`, `typesize=8`, `blocksize=1048576`):**
  Verified across `1,042,332` decoded rows (6 stations, 5 product families):
  - Full blocks (`blen == blocksize`) are byte-shuffled and split into `typesize`
    (`8`) LZ4 sub-streams; multithreaded encoding writes `bstarts` **out of order**
    (never assume `bstarts[i+1]` ends block `i`).
  - Trailing partial blocks (`blen < blocksize`) are stored as a single
    byte-shuffled LZ4 stream (not split).
  - Unshuffling must run per block, not across the concatenated buffer.
  - Final Zarr chunks are padded to `chunks[0]` (`250,000`) with `fill_value` (`0`
    / `0.0`); decoders must slice to `min(chunks[0], shape[0] - i * chunks[0])`.
  - Every decoded chunk had strictly ascending timestamps (`diff > 0`), zero
    `NaN`, and zero `±Inf`.
  - `pyproject.toml` declares `pyarrow>=24.0.0` and `polars` as direct
    dependencies (`numpy` is only transitive and is not imported directly under
    `src/rivretrieve/`). `pyarrow.Codec("lz4_raw")` + Python stdlib (`struct`,
    `bytearray`/`memoryview` stride slice unshuffling `out[b::typesize] = ...`)
    + `pyarrow`/`polars` decodes every chunk cleanly with **zero new runtime
    dependencies** and no direct `numpy` import.
- **CloudFront SPA fallback vs. empty stores:**
  Missing URLs under `vedurstofa.wiskiweb.kisters.cloud` return **`HTTP 200`
  `text/html`** (the web app HTML shell), **not** `HTTP 404`. By contrast, the
  `11` genuinely empty series (`unavailable` in the catalogue) return valid JSON
  `time/.zarray` (`shape=[0]`) and `data/.zarray` (`shape=[0, 2]`) with no `0`/
  `0.0` chunk files.
- **No server-side date filtering, caps, rolling retention, or revision history:**
  IMO publishes static full-record Zarr snapshots updated in place (e.g., `vhm235`
  grew from `593,366` to `593,381` rows between Step 1 and Step 3). There is no
  server-side date parameter, no rolling retention cutoff, no server-side
  `/P1D/` or `/PT1H/` Zarr sub-array, and no revision-history API.
- **Zero shared-engine changes required:**
  RivRetrieve's existing `SourceRequestPlanner`, `PlannedLookup`, and
  `BatchPaginationSpec` (`init_chain` + `step_chain` + `finalize_chain` in
  `src/rivretrieve/_internal/request_planning.py`) support stateful multi-step
  chunk pruning and per-chunk interpretation directly.
- **Architecture and catalogue certification touchpoints:**
  - `src/rivretrieve/_internal/catalogues/descriptor.py` already recognizes
    `"station_codes.json"` automatically when present in `extra_files`.
  - `tests/test_catalogue_descriptor.py` (lines ~52, ~100 for `station_codes.json`,
    plus adding `"is_imo": "maintenance/catalogue/is_imo/official/native.parquet"`
    at line ~456) and `tests/test_catalogue_origin_certification.py` (lines ~1868
    and ~1895) carry explicit provider allowlists that must include `"is_imo"`.
  - `tests/test_provider_architecture_contracts.py` enforces two important
    invariants: (1) runtime modules (`fetch.py`, `config.py`, `parse.py`,
    `series.py`) must never import from `MAINTAINER_ROLES` (`generate_catalogue.py`)
    — move `EXCLUDED_NON_RIVER_STATIONS` out of `generate_catalogue.py` into
    `series.py` (re-exporting it from `generate_catalogue.py`); (2) `*/fetch.py`
    must not catch `TransportFailure`/`CredentialExchangeError` or branch on
    `.status_code` — detect CloudFront SPA fallbacks strictly via `content_type`
    and/or payload bytes.

## Settled Step 4 retrieval contract

### 1. Selectors and `site_no` addressing

- **Packaged verified `station_codes.json`:** Publish a deterministic
  `station_codes.json` mapping `station_id -> site_no` for all `67` catalogued
  river stations in `src/rivretrieve/_internal/providers/is_imo/catalogue/` via
  `publish_catalogue_dir(..., extra_files={"station_codes.json": ...})` (asserting
  non-null, non-empty `site_no` for every station in `generate_catalogue.py`),
  verified against `croissant.json` SHA-256 via `load_verified_catalogue_json`
  (matching `ee_est` and `it_arpae`). Expose the verified loader without adding
  eager runtime imports to `declaration.py`, and re-certify the packaged
  catalogue via controlled `verify.py --catalogue-inputs`.
- **Deduplicated live filter-Parquet fallback for uncatalogued stations:**
  - Requests targeting known excluded non-river stations (`V459`, `V416`)
    short-circuit directly to `NO_MATCH` without issuing any HTTP request.
  - When a request names any other `station_id` absent from packaged
    `station_codes.json`, resolve it via a `PlannedLookup` against the matching
    live filter Parquet (`surface_water_discharge.parquet`,
    `surface_water_level.parquet`, or `surface_water_temperature.parquet`),
    keyed so multiple uncatalogued stations sharing a parameter family download
    the Parquet **at most once** per run.
  - Match the exact `(station_no, stationparameter_name, ts_shortname)` row with
    `external_web_visible == true` (excluding non-river stations): emit
    `NO_MATCH` + `InventorySnapshot` if absent, hidden, or present only under a
    different product; validate `unit_symbol` strictly against `spec.source_unit`
    (blank/missing → `FAILED` `source.unsupported_structure`; any non-blank
    `unit_symbol != spec.source_unit` → `UNSUPPORTED`, see Section 4).
- **1:1 station-product isolation:** Each `(station_id, product_id)` targets its
  own static Zarr store and `series_id`, preventing multi-station batch blast
  radius or 1:N series ambiguity. If a *catalogued* station requests a product
  it does not publish and CloudFront serves `HTTP 200 text/html` on `.zattrs`,
  that response intentionally settles as `FAILED` (`source.unsupported_structure`),
  never silently as `EMPTY`.

### 2. Windowing, Zarr metadata validation, and empty-store short-circuit

- **`config.py` declarations:** Configure all `11` products on fixed UTC
  (`ZoneValue("+00:00")`) with `UnknownTemporalSupport()` and
  `WindowDeclaration(granularity=WindowGranularity("iso-instant"), rendering=WindowRenderingVocabulary.ISO_INSTANT, stop_convention=StopConvention.INCLUSIVE, fetch_padding=timedelta(0))`
  (preserving Step 3 `normalized_unit` values — `m3/s`, `m`, `cm`, `degC` — so
  `cm -> m` stays strictly in `Admission`). Setting `fetch_padding=timedelta(0)`
  ensures `need.fetch_window` matches the exact requested UTC window
  `[req_start, req_end]` rather than RivRetrieve's default ±2-day padding,
  preventing both needless boundary-chunk downloads and `cache="reuse"`
  attestation mismatches.
- **Zarr metadata validation and empty-store short-circuit:** Because
  `SourceRequestPlanner` executes a single `plan_lookups` round (used by
  uncatalogued stations for the deduplicated live filter Parquet) before
  `plan_observations`, every resolved `(station, product)` validates `.zattrs`,
  `time/.zarray`, and `data/.zarray` before fetching any chunk (either uniformly
  at the head of the `BatchPaginationSpec` chain — which short-circuits
  immediately on `.zattrs` errors without fetching `.zarray` files — or via
  `plan_lookups` for catalogued stations and inside the chain for uncatalogued
  stations):
  - Validate `.zattrs` is a JSON object passing Step 3
    `validate_zarr_group_attrs` (`columns == ["data", "quality"]`, allowing
    `"ts_spacing"` to be `None` or omitted as observed on `V10`).
  - Validate Zarr v2 metadata on `time/.zarray` (`zarr_format == 2`, `dtype ==
    "<i8"`, 1-D `shape=[N]`, `chunks=[C]` with `C > 0`, Blosc1-LZ4 compressor)
    and `data/.zarray` (`zarr_format == 2`, `dtype == "<f8"`, 2-D `shape=[N, 2]`,
    `chunks=[C, 2]`, matching `N` and `C`, Blosc1-LZ4 compressor).
  - If `N == 0`, settle immediately as authoritative **`EMPTY`** with an
    `InventorySnapshot` and **zero** chunk fetches.

### 3. Binary-search chunk pruning and Blosc1-LZ4 decoding

- **Stateful `BatchPaginationSpec` chunk pruning:** For `N > 0` (`num_chunks =
  ceil(N / C)`), drive chunk acquisition with a module-level or frozen-dataclass
  `BatchPaginationSpec` (no per-request closures, preserving
  `SourceRequestIdentity` value equality), default
  `PaginationStopPolicy.SANITIZE_AND_UNRESOLVED`, `finalize_chain`, and cycle
  protection (`on_cycle`):
  - **Binary-search `time/i` chunks** using `need.fetch_window` (`[req_start,
    req_end]`, aligned by `fetch_padding=timedelta(0)`) to locate the exact
    inclusive range `[first_chunk, last_chunk]` overlapping `[req_start,
    req_end]`, caching every decoded `time/i` array in chain state so no
    `time/i` chunk is ever fetched twice.
  - Once overlapping chunks are identified, download **only the matching
    `data/i.0` chunks** (and any uncached interior `time/i` chunks for
    multi-chunk windows), decoding and emitting `ParsedSeries` chunk by chunk so
    direct `execute_planned_acquisition(..., retain_bytes=False)` releases raw
    bytes per page and `driver` drops raw bytes cleanly when receipts are
    omitted.
  - If binary search proves the requested window lies entirely outside the
    series record (or contains zero timestamps inside `[req_start, req_end]`),
    download **zero** `data/i.0` chunks and settle as authoritative **`EMPTY`**.
  - **Monotonicity invariant:** Verify strictly ascending timestamps within every
    decoded `time/i` chunk and across visited chunk boundaries (`prev_max <
    next_min` for lower/higher chunk indices). Any violation stops the chain and
    fails explicitly (`source.unsupported_structure`) so binary search can never
    silently lose data.
  - **Engine `BatchPaginationSpec` safety invariants (mandatory for Step 4/5):**
    1. *Intermediate non-data steps (`.zattrs`, `time/.zarray`, `data/.zarray`,
       `time/i`):* `step_chain` must return an empty `ParsedSeries` entry in
       `step.interpretations` for the consumer pair so `request_planning.py`
       marks each non-data page interpreted (`page_interpreted=True`), releases
       raw bytes when `retain_bytes=False`, and prevents `driver/pair_execution.py`
       from falling back to `provider.parse()` on non-data pages (without
       marking the consumer as settled in `seen_pairs`).
    2. *No duplicate `UNRESOLVED` on non-transport terminal stops:* Under default
       `PaginationStopPolicy.SANITIZE_AND_UNRESOLVED`, whenever `step_chain`
       stops via `stop_reason` on a non-transport error (`page_acq.failed_requests`
       is empty — e.g., CloudFront HTML SPA fallback, corrupt Blosc1,
       non-monotonic timestamps, or invalid Zarr metadata), `finalize_chain`
       must return `ChainFinalization(suppress_default_unresolved=True, ...)` so
       the emitted `FAILED` (or `UNSUPPORTED`) outcome is not duplicated by a
       synthetic `UNRESOLVED` outcome, while transport failures still sanitize
       partial pages and record `FailedSourceRequest` normally.
- **Zero-dependency Blosc1-LZ4 decoder:** Decode Blosc1 chunks using pure Python
  stdlib (`struct`, `bytearray`/`memoryview`) + `pyarrow.Codec("lz4_raw")` +
  `pyarrow`/`polars` (no direct `numpy` import and no new runtime dependency):
  - Validate Blosc1 header (`version == 2`, LZ4 codec flag `0x20`, matching
    `typesize`, `cbytes == len(buf)`, `nbytes == expected_chunk_bytes`).
  - Handle `BLOSC_MEMCPYED` (`flags & 0x02`), full-block byte-shuffle splits
    (`blen == blocksize` with `flags & 0x01`), unsplit partial trailing blocks
    (`blen < blocksize`), zero-filled (`csize == 0`) and incompressible
    (`csize < 0` or `csize == sub_len`) sub-streams, and out-of-order `bstarts`.
  - Slice each decoded chunk to `valid_rows = min(C, N - i * C)` to discard Zarr
    fill-value padding before timestamp or value inspection.

### 4. Empty vs. error semantics, unit contradictions, `NaN`/`±Inf`, and annotations

- **`EMPTY`:** Valid `shape=[0]` store, or valid non-empty store with zero
  timestamps inside `[req_start, req_end]`.
- **`FAILED` (`source.unsupported_structure`):**
  - `HTTP 200` `text/html` CloudFront SPA fallback on any metadata, Parquet, or
    chunk URL (detected via `content_type` and/or payload inspection — never
    treated as empty, and never branching on `.status_code` in `fetch.py`).
  - Malformed JSON, unexpected Zarr v2 schema/compressor/shape mismatch,
    truncated or corrupt Blosc1 bytes, non-monotonic timestamps, `±Inf` in value
    or quality column, non-integer finite float or boolean in quality column, or
    blank/whitespace `unit_symbol`.
- **`UNSUPPORTED` (strict unit-contradiction guard):**
  - Every product's fixed Step 3 `SeriesMapping` hardcodes its `source_unit` and
    `Admission` factor (e.g., `W_L_*` multiplies `cm` by `0.01`). Never gate
    admission on `verify_or_classify_unit(...).status == "supported"` alone,
    because `admission()` returns `"supported"` for any known unit of the same
    physical dimension (which would silently accept `"m"` on `W_L_SK` and scale
    it by `0.01`).
  - Require exact `observed_unit == spec.source_unit` for supported retrieval:
    blank/whitespace `observed_unit` raises `UnsupportedSourceStructureError`
    (`FAILED`), and any non-blank `observed_unit != spec.source_unit` (whether
    same-dimension like `"m"` on `W_L_SK` or unrecognized) maps to
    `OutcomeStatus.UNSUPPORTED`. Update `series.py:verify_or_classify_unit` (or
    pair it with an explicit strict check, keeping Step 3 unit-classification
    tests passing or explicitly updated with clear rationale).
- **Published `NaN` in column `0` (`value`):** Never leak IEEE `NaN` into
  `result.data` (`RowsSchema`). If an unsampled chunk contains `NaN` in `data[:,
  0]` at a valid timestamp, keep that timestamp as an **unmeasured slot** via
  `ObservationAnnotationTable.from_slot_rows` (matching `ie_opw/parse.py`) so its
  `is_imo.quality` (`quality_key`, `quality_code`) annotation is preserved
  verbatim while `result.data` contains only finite measured values. When all
  in-window rows are finite measured values, `from_measured_rows` / standard
  measured-row alignment applies cleanly.
- **No quality filtering or ranking:** Preserve every observation and quality
  code verbatim (including `254` `errorValue`, `120` `Suspect`, and unmapped
  future integers).

### 5. Operational pacing and Step 3 review cleanups

- **Update `PublisherServicePolicy` in `declaration.py`:** Change
  `is_imo.wiskiweb` from the Step 1 placeholder (`1.0 s`, `max_in_flight=1`) to
  **`minimum_interval_seconds=0.25`, `max_in_flight=2`** and add `"lookup"` to
  `operations=("observations", "lookup", "catalogue_capture")`, matching sibling
  WISKI and lookup services (`be_wal`, `au_bom`, `no_nve`, `dk_vanda`, `uk_nrfa`)
  while keeping multi-chunk and multi-station downloads polite to IMO's
  CloudFront host. Update the pacing assertion in `tests/test_is_imo_catalogue.py`
  and regenerate `docs/request-policies.md`.
- **Fold in the 3 minor Step 3 review cleanup items:**
  1. Guard empty/whitespace `observed_unit` in `series.py:verify_or_classify_unit`
     so blank units raise `UnsupportedSourceStructureError` cleanly instead of
     triggering Pydantic `ValidationError`.
  2. Update the stale `"Step 2 offline catalogue"` docstring at line 1 of
     `tests/test_is_imo_catalogue.py`.
  3. Add unit tests covering `float("nan")`, `float("inf")`, and `bool` inputs to
     `annotations.py:build_quality_annotation_columns`.

## Private evidence deliverables (`RivRetrieve/verification-evidence`)

Capture and archive one small bounded Step 4 operational retrieval collection
(e.g. `is_imo-retrieval-2026-12-19-v1`) on `RivRetrieve/verification-evidence`
`main` proving live retrieval edge cases against IMO's CloudFront host:

1. **Multi-chunk live proof:** `.zattrs`, `time/.zarray`, `data/.zarray`, plus
   at least two non-zero chunk probes (e.g. an interior and tail chunk of a
   multi-chunk store such as `V414` `W/Cmd_L_LB_S1` [29 chunks] or `V543`
   `W.U/Cmd_U_FULL_STATION` [5 chunks]) demonstrating live binary-search chunk
   pruning and non-zero chunk decoding (`time/{i}`, `data/{i}.0`).
2. **CloudFront SPA fallback proof:** One live missing Zarr path response
   proving `HTTP 200` `text/html` behavior on a nonexistent path.
3. **Empty store proof:** Reuse or confirm an empty `shape=[0]` store
   (`V669` `Q.U` or `V633` `W.U`) where `.zarray` returns `shape=[0]` and
   `time/0` returns CloudFront `HTTP 200` `text/html`.
4. Register the collection in `inventory/collections.json` (preserving UTF-8
   with `ensure_ascii=False`), update `declarations/is_imo/catalogue.json` (only
   if needed — do **not** bump `native_revision` when `native.parquet` is
   unchanged), wire into `archive/test_bindings.py` / source tests as
   appropriate, and append a Step 4 section to `research/is-imo-source-access.md`.

## Externally observable evidence of success

- `is_imo` contains `config.py`, Zarr/Blosc1 decoder & parser module(s), and
  `fetch.py` (`IsImoRequestPlanner`), plus verified `station_codes.json` in
  `is_imo/catalogue/` (still zero `native.parquet`).
- Controlled `verify.py --catalogue-inputs` passes with `station_codes.json`
  verified in `croissant.json`, and both `tests/test_catalogue_descriptor.py`
  and `tests/test_catalogue_origin_certification.py` pass with `"is_imo"`
  enrolled cleanly.
- Comprehensive offline unit & planner tests pass (`pytest --logic-only`,
  `ruff check`, `ty check`, including `tests/test_provider_architecture_contracts.py`),
  covering:
  - Blosc1-LZ4 decoding (full-block split, trailing partial block, out-of-order
    `bstarts`, `BLOSC_MEMCPYED`, fill-value truncation, corrupt/truncated bytes,
    non-LZ4/wrong-version rejection);
  - Binary-search chunk pruning on 1-chunk and multi-chunk (including 29-chunk
    synthetic) stores: early window, late window, boundary-straddling window,
    out-of-range empty window, no duplicate `time/i` fetches, monotonic order
    violation failure, pagination cycle protection, intermediate non-data page
    interpretation (`retain_bytes=False`), no duplicate `UNRESOLVED` on
    non-transport `FAILED` stops, and mid-chain transport failure sanitization
    (`SANITIZE_AND_UNRESOLVED`);
  - `station_codes.json` direct addressing + deduplicated live filter-Parquet
    fallback for uncatalogued stations + `NO_MATCH` for absent, hidden
    (`external_web_visible != true`), wrong-product, and excluded (`V459`,
    `V416`) stations + strict unit-contradiction rejection (`UNSUPPORTED` on
    same-dimension mismatch like `"m"` on `W_L_SK`, `FAILED` on blank unit);
  - CloudFront `HTTP 200 text/html` SPA fallback rejection on metadata, Parquet,
    and chunk URLs (including catalogued station requesting unoffered product);
    `shape=[0]` empty settlement; `NaN` unmeasured-slot retention via
    `ObservationAnnotationTable.from_slot_rows`; `±Inf` failure; and `cm -> m`
    admission preservation;
  - Step 3 minor cleanup tests (`verify_or_classify_unit` blank unit,
    `annotations.py` `NaN`/`Inf`/`bool`).
- Live verification against IMO's CloudFront host confirms multi-chunk binary
  search, chunk decoding, `shape=[0]` empty handling, and `HTTP 200 text/html`
  rejection on real responses.
- `docs/request-policies.md` (and `docs/_generated/reference-tables.md` if
  changed) and `docs/providers/is_imo.md` are regenerated/updated cleanly.
- `#870` remains `- [ ] 🚧` on `port/is-imo` (never checked off before Step 8).

## Explicit scope boundaries and exclusions

- **Do not wire public `rr.fetch` registration yet:** `declaration.py` updates
  `PublisherServicePolicy` (`0.25 s`, `max_in_flight=2`, adding `"lookup"`), but
  keeps `observations=CatalogueOnly()` through Step 4. Wiring `LiveStages`,
  end-to-end `rr.fetch` integration, and parser throughput benchmarks belong to
  Step 5 (`#1392`).
- **No new runtime dependencies:** Do not add `blosc`, `blosc2`, `numcodecs`, or
  `zarr` to `pyproject.toml`, and avoid direct `numpy` imports under
  `src/rivretrieve/`; use `pyarrow.Codec("lz4_raw")` + `pyarrow`/`polars` +
  stdlib.
- **No shared-engine changes:** Implement everything through existing
  `SourceRequestPlanner`, `PlannedLookup`, and `BatchPaginationSpec` contracts.
- **No public leaks and no external outreach:** Never commit `native.parquet`,
  raw response bodies, private paths, or hidden (`external_web_visible != true`)
  rows into `RivRetrieve/RivRetrieve` or GitHub issues; do not contact IMO
  without explicit user authorization.
