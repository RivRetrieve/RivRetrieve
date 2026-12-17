# BulkStore Engine Consolidation, Defect Fixes, and Single-Pass Certification

- **Associated discussion issue:** [RivRetrieve/RivRetrieve#1246](https://github.com/RivRetrieve/RivRetrieve/issues/1246) (Part of Program [#1239](https://github.com/RivRetrieve/RivRetrieve/issues/1239); audit evidence in [#1214](https://github.com/RivRetrieve/RivRetrieve/issues/1214)).
- **Completion relationship:** Implementing this vision completes [#1246](https://github.com/RivRetrieve/RivRetrieve/issues/1246).
- **Prerequisite:** [#1240](https://github.com/RivRetrieve/RivRetrieve/issues/1240) (safe batch-stream closing in `store/compiler.py` and `store/certification.py`), already merged on `main` at `503ed7a3`.

## Outcome

Bring all three `BulkStore` providers (`ca_eccc`, `cl_dga`, `pl_imgw`) and the shared streaming compilation/certification boundary (`src/rivretrieve/_internal/store/compiler.py`, `src/rivretrieve/_internal/store/certification.py`) onto clean, non-duplicative contracts:

1. Fix the remaining P1 `BulkStore` provider defects.
2. Consolidate duplicated artifact hashing, parallel transfer + rollback, engine schema definitions, `ValueState` usage, and external station sorting across the three providers.
3. Eliminate multi-pass archive amplification and per-row dict allocation in `ca_eccc` and `pl_imgw`.
4. Replace `certify_store_batches`'s second full source decode (`replay_decode`) and redundant artifact double-hashing with single-pass write-time / read-back verification while preserving all revision-12 store integrity, schema-closure, reconciliation, and atomic-publication invariants.

This removes redundant I/O and CPU amplification (historically ~26–37% of national build time from full-decode replay alone, plus 4× ZIP extraction in `ca_eccc` and 7×/4× ZIP/CSV/SHA-256 passes + `pickle` sorting in `pl_imgw`) while keeping the three `BulkStore` providers maintainable and faithful to their publisher formats.

## Settled Decisions & Requirements

### 1. Single-Pass Certified Compilation & Read-Back Verification
- **Eliminate full-decode replay:** `certify_store_batches` in `src/rivretrieve/_internal/store/certification.py` must no longer run a second full source decode (`replay_decode`) over the publisher artifacts.
- **Preserve read-back equality proof:** During/from the single compile pass, prove exact equality between the decoded physical batches (and observation/series annotation tables) and the Parquet row groups written to the staged store before publishing. Follow read-back verification with `inspect_integrity` and `verify_files` prior to atomic swap and publisher-artifact deletion.
- **Eliminate 2× artifact SHA-256:** Compute each publisher artifact's SHA-256 once within the compilation transaction scope for provider compilation calls instead of hashing once in `compile_*` and again in `_check_artifact`. Preserve `_check_artifact` checksum verification when an external caller supplies an expected `PublisherArtifact` digest.
- **Update design documentation and tests:** Update `docs/design/observation-store-layout.md` across all affected sections—Bounded certified compilation (~line 139), IMGW partition finalisation (~lines 307–313), and replay disk-space admission (~lines 543–547)—and update streaming certification and related tests (including `tests/store/test_streaming_certification.py` and any monkeypatches of `_verify_streamed_read_back` such as `tests/store/test_pl_imgw_publication_public.py:347-353`) to document and enforce the single-pass read-back verification contract.

### 2. Provider Defect Fixes (P1-9)
- **`ca_eccc` wave-probe (`src/rivretrieve/_internal/providers/ca_eccc/bulk.py:187-208`):** Inspect wave-probe futures in newest-to-oldest order rather than calling `future.result()` on every future upfront. As soon as a newer date returns HTTP 200–299, cancel remaining futures and proceed to `_accept_and_transfer` so a transient exception on an older date in the same wave cannot abort a valid newer release. Preserve sequential semantics: a non-404 status or exception on a newer date before any 200 still fails the search.
- **`cl_dga` withheld-fact checks (`src/rivretrieve/_internal/providers/cl_dga/catalogue_series.py:8-22`, `src/rivretrieve/_internal/providers/cl_dga/generate_catalogue.py:403-420`):** Route both catalogue description builders through `generic_source_descriptions` (or shared withheld-fact validation in `src/rivretrieve/_internal/catalogues/source_descriptions.py`) so explicit withheld-fact checks are never bypassed. Note that `describe_products` currently accepts only `products: pl.DataFrame` and will need `acquisition_provenance` (or withheld-fact input) wired from `build_catalogue` to enforce the check.
- **`cl_dga` parser strictness alignment (`src/rivretrieve/_internal/providers/cl_dga/generate_catalogue.py:138-156`):** Tighten `parse_historical_zip_metadata` to match `src/rivretrieve/_internal/providers/cl_dga/bulk.py:290-320, 413-422`: reject ZIP symlink members, UTF-8 BOM, CR/CRLF line endings, and unexpected leading/trailing whitespace on `CODIGO ESTACION` and `Unidad`. Do not relax `cl_dga/bulk.py` (its strictness is explicitly tested in `tests/test_cl_dga_bulk.py`).

### 3. Cross-BulkStore Consolidation (P2-6)
- **Shared SHA-256 helper:** Extract one shared `file_sha256` helper in `src/rivretrieve/_internal/store/` and remove the duplicate `_sha256` definitions across `ca_eccc/bulk.py`, `cl_dga/bulk.py`, `pl_imgw/bulk.py`, and inline hashing in `store/certification.py`.
- **Shared parallel transfer + rollback helper:** Extract the near-verbatim `ThreadPoolExecutor` transfer + atomic cleanup/rollback logic shared by `cl_dga/bulk.py:179-212` and `pl_imgw/bulk.py:325-358`.
- **Consistent `ValueState` enum:** Replace raw `"published_null"`, `"published_blank"`, and `"published_value"` string literals in `ca_eccc/bulk.py` and `pl_imgw/bulk.py` with `ValueState.*.value`.
- **Shared engine schema constants & dead-code cleanup:** Export shared engine input column names and Polars dtypes from `src/rivretrieve/_internal/store/compiler.py` instead of redeclaring the 9 engine input column names and Polars dtypes across providers (`_ENGINE_COLUMN_TYPES` in `cl_dga/bulk.py`, inline lists/casts in `ca_eccc/bulk.py` and `pl_imgw/bulk.py`). Delete unused `IMGW_SOURCE_SCHEMA` in `pl_imgw/bulk.py`, and remove or migrate test-only `CL_DGA_COMPILER_VERSION` in `cl_dga/bulk.py` (updating its two test references in `tests/test_cl_dga_boundary_probe.py` and `tests/test_cl_dga_documentation.py`).
- **Shared external station sorter:** Extract a shared bounded external SQLite station sorter (sorting raw UTF-8 lines by `(station_key, seq)`, skipped when input is already station-sorted, with guaranteed handle/file cleanup) and use it in both `cl_dga` and `pl_imgw`.

### 4. Multi-Pass Elimination & Columnar Batch Construction (P4-3, P4-1)
- **`ca_eccc`:** Extract the HYDAT SQLite ZIP at most once per compilation (reusing the extracted SQLite file across inventory census and batch emission, with guaranteed cleanup on normal completion or error). Replace per-row dict allocation and `pl.DataFrame(rows, infer_schema_length=None)` with columnar batch construction using an explicit Polars schema.
- **`pl_imgw`:** Eliminate the 7× (annual) / 4× (monthly) ZIP decompressions and CSV parses, 4× per-record `json.dumps` + SHA-256 hashing, unconditional `pickle` SQLite sorting, and k-way heap merge. Replace with:
  - A single pass over each archive that validates rows, computes each record's source-unit identity once, and spills raw records per calendar year while tracking station-sort order.
  - Conditional sorting per calendar year via the shared external station sorter (no `pickle`), emitting partitions in strictly increasing `(product, year)` order.
  - Updated `CompilationSpaceEstimate` accounting matching the single-pass spill and conditional sort footprint.
  - Columnar batch construction with an explicit Polars schema (eliminating row dicts and `infer_schema_length=None`).
- **`cl_dga`:** Eliminate redundant CSV parsing where clean during spill/sort/emit while keeping its existing columnar batch construction.

## Explicit Exclusions & Constraints

- **Do not change `pl_imgw` omitting `previous_source_vintage`:** This is intentional and explicitly tested in `tests/store/test_pl_imgw_publication_public.py:270-297`.
- **Keep `*SourceCoordinates` on `ProductConfig.coordinates`:** Required by `src/rivretrieve/_internal/engine.py`.
- **Preserve all store contracts:** Revision-12 manifest schema, source-schema fingerprinting, source-unit inventory/contribution reconciliation, partition and station ordering checks, annotation linking and read-back equality, atomic staging swap, pre-commit rollback, and `StorePostCommitCleanupError` semantics must remain intact.
- **Do not fabricate or alter historical national measurements:** `docs/maintenance/national-preparation.md` records historical measurements tied to specific commits and retained national inputs; do not invent updated timings without genuine retained-input runs.

## Evidence of Success

- All source-independent tests pass: `uv run --frozen pytest --logic-only` (including updated streaming certification tests proving exact Parquet read-back mismatch detection, stage-byte corruption detection, incomplete/duplicate/schema batch rejection, and rollback).
- Lint, formatting, and type checks pass: `uv run --frozen ruff check`, `uv run --frozen ruff format --check`, `uv run --frozen ty check src`.
- Provider-level and store-level unit tests verify:
  - `ca_eccc` wave-probe succeeds when a newer date returns HTTP 200 even if an older date in the same wave raises an exception.
  - `ca_eccc` extracts a zipped HYDAT SQLite archive once per compilation and builds batches without row-dict schema inference.
  - `cl_dga` catalogue description helpers enforce `generic_source_descriptions` withheld-fact checks, and `parse_historical_zip_metadata` rejects symlink ZIP members, BOM, CRLF, and padded station/unit spaces.
  - `pl_imgw` reads each ZIP archive once per compilation, performs no `pickle` serialization, skips SQLite sorting when already station-sorted, and produces bit-identical compiled store outputs.
  - `certify_store_batches` hashes each publisher artifact once during provider compilation and decodes the source stream once while still rejecting any Parquet write/read-back discrepancy before publication.
- `docs/design/observation-store-layout.md` accurately describes the single-pass read-back certification contract.

## Open to Implementation

- Exact module placement and internal APIs for the shared `BulkStore` helpers (`file_sha256`, parallel transfer + rollback, spill-handle pool, external station sorter).
- Exact read-back verification mechanism in single-pass certification (e.g., immediate per-row-group or per-partition Parquet read-back against the in-memory physical/annotation batch vs. canonical pre-write digest verified against post-write sealed Parquet read-back), the single-SHA-256 handoff mechanism between provider `compile_*` and `certify_store_batches`, and whether `replay_decode` and `CompilationPhase.REPLAY` (plus `phase` parameters on `decode_*_batches` and `tests/store/test_compilation_resources.py`) are retired or kept for compatibility.
- Whether `bulk.py` modules consume `*SourceCoordinates` from `config.py` directly or retain their local table/column constants.
