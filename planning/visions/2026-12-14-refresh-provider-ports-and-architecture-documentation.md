# Vision: Refresh `provider-ports.md` and `architecture.md` to Match Settled Engine Helpers

Associated discussion issue: [RivRetrieve/RivRetrieve#1249](https://github.com/RivRetrieve/RivRetrieve/issues/1249) (part of Program [RivRetrieve/RivRetrieve#1239](https://github.com/RivRetrieve/RivRetrieve/issues/1239)). Implementing this vision completes `#1249`.

## Outcome

Update `docs/maintenance/provider-ports.md` and `docs/architecture.md` so they accurately describe the shared engine contracts, runtime helpers, `BulkStore` helpers, offline catalogue/provenance helpers, and exemplar providers settled on `main` across `#1239` (`#1240`, `#1241`, `#1242`, `#1243`, `#1244`, `#1245`, `#1246`, `#1247`, `#1248`).

New provider ports and contributors reading these two documents should be guided directly to the real shared abstractions rather than retired wrappers, misstated exemplars, or obsolete pagination/parsing advice.

## Scope Boundaries

**In scope:**
- `docs/architecture.md`
- `docs/maintenance/provider-ports.md`

**Out of scope:**
- Any Python code, test, or catalogue changes.
- Changes to user-facing provider pages (`docs/providers/*.md`) or other documentation files.
- Introducing new abstractions or changing existing contracts.

## Audience & Writing Constraints

Follow `docs/AGENTS.md` throughout both files:
- Keep prose plain, concrete, and unambiguous; avoid em dashes and rhetorical contrastive negation (`not merely X, but Y`).
- Preserve exact API names, module paths, and verified relative links.
- Maintain the existing audience split between the two pages:
  - **`docs/architecture.md`** stays at the conceptual and stage-contract level (suitable for an educated reader in hydrology with basic Python knowledge, explaining project-specific concepts where they first matter without becoming an internal helper catalog).
  - **`docs/maintenance/provider-ports.md`** carries maintainer-level code targets, safety invariants, shared helper entry points, and verified exemplar providers across Steps 2–5.

## Settled Requirements & Verified Repository Facts

All facts below were verified on `main` at `7db38c88`.

### 1. Updates to `docs/architecture.md`

- **Shared engine and source responsibilities:**
  - Describe `SourceRequestPlanner` planning prerequisite lookups (`PlannedLookup`) and observation requests (`PlannedObservationRequest`) with shared selector batching (`BatchSelector`), cursor pagination (`BatchPaginationSpec` with `PaginationStopPolicy` defaults and cycle handling), and dynamic window subdivision (`WindowSubdivisionSpec`). Keep the prose conceptual rather than turning `docs/architecture.md` into an exhaustive list of internal helper identifiers.
  - Correct the payload-handoff description: `request_planning.py` narrows consumer payloads and binds `InterpretedPayload` entries automatically for `interpret_group`, `resolve_payload`, and `BatchPaginationSpec` (rather than planners manually calling `narrow_payload_for_pair` from `src/rivretrieve/_internal/engine.py`).
  - Note that windowed `COMPLETE` inventories emitted during acquisition are deferred until per-payload parsing finishes and downgraded to `INCOMPLETE` if an overlapping post-parse failure, unsupported, or unresolved outcome occurs.
- **Native storage and traceability:**
  - Describe bulk compilation streaming batches through `compile_store_batches` and `certify_store_batches` (`src/rivretrieve/_internal/store/`) with single-pass read-back verification against compile-pass row-group digests and atomic publication.
- **Time and incomplete results:**
  - Keep alignment with the settled `UnsupportedSourceStructureError` contract (`failed` with error issue `source.unsupported_structure` for malformed or structurally unexpected payloads; `unsupported` reserved for validly parsed series whose physical facts, unit, datum, or admission rules are not supported).

### 2. Updates to `docs/maintenance/provider-ports.md`

#### Step 2 — Station catalogue and metadata
- Document the shared catalogue publication and input helpers:
  - `publish_catalogue_dir` and `build_catalogue_metadata(..., extra_files=...)` in `src/rivretrieve/_internal/catalogues/publication.py`, plus `load_verified_catalogue_json` in `src/rivretrieve/_internal/catalogues/verified_json.py` for extra packaged JSON files verified against `croissant.json`.
  - `product_row` in `src/rivretrieve/_internal/catalogues/products.py` for projecting admitted `PhysicalFacts` or explicit fields into `products.parquet` rows.
  - Input/output guards in `src/rivretrieve/_internal/catalogues/inputs.py`: `guard_catalogue_output_dir`, `read_selection_document`, `read_original_recording`, `read_verified_input_bytes`, `selected_supporting_inputs_from_captures`, `verify_terminal_http_receipt`, `read_fixture_json`, and `read_live_json`.
- Document shared station-metadata handling:
  - Omit pass-through `station_metadata.py` wrappers when all `MetadataField` columns exist on `native_table` (`build_catalogue_metadata` builds station metadata automatically).
  - Use `merge_scoped_metadata` in `src/rivretrieve/_internal/catalogues/station_metadata.py` for multi-scope or multi-source metadata partitions.
- Document shared origins, provenance, and catalogue-series helpers:
  - `SelectedAcquisitionProvenanceSpec` and `build_selected_acquisition_provenance` in `src/rivretrieve/_internal/catalogues/selected_provenance.py` for selection-driven `origins.py` modules.
  - Shared parameterized `FieldConversion` subclasses in `src/rivretrieve/_internal/catalogue_origins.py`: `PyprojCrsConversion`, `NullableFloatConversion`, `ConstantCrsConversion`, and `MappedCrsConversion`.
  - Omit thin pass-through `catalogue_series.py` wrappers when `build_catalogue_metadata(..., source_config=..., source_mappings=...)` (`src/rivretrieve/_internal/catalogues/publication.py`) or `describe_mapped_products` / `build_source_descriptions` / `generic_source_descriptions` (`src/rivretrieve/_internal/catalogues/source_descriptions.py`) suffice.
- Replace the stale `lt_lhmt/generate_catalogue.py` exemplar with `dk_vanda/generate_catalogue.py` and `dk_vanda/origins.py`, which demonstrate the current selection-driven stack end to end.

#### Step 3 — Series identity and physical meaning
- Document `SeriesMapping` in `src/rivretrieve/_internal/provider_series.py`: value-memoized `physical_facts()` and `identity()`, opt-in `variant`, and the opt-in observation annotation channel (`MappedAnnotationColumns`, `MappedNativeSeries`). Note that dynamic 1:N providers remain explicit parsers using standalone composable helpers.
- Document `reuse_known_series` in `src/rivretrieve/_internal/source_series.py` so providers do not hand-roll `_fact_signature` or series-reuse helpers.
- Document `ObservationAnnotationTable.from_measured_rows` (1:1 measured rows, or sparse measured rows via `measurement_indices`) and `ObservationAnnotationTable.from_slot_rows` (single-series mixed measured and unmeasured slots) in `src/rivretrieve/_internal/source_annotations.py`.
- State the canonical `UnsupportedSourceStructureError` contract (`OutcomeStatus.FAILED` + `source.unsupported_structure` vs `OutcomeStatus.UNSUPPORTED` for validly parsed unsupported series).

#### Step 4 — Retrieval behavior
- Replace the stale advice to call `acquire_pages` and `narrow_payload_for_pair` directly with `src/rivretrieve/_internal/request_planning.py`:
  - Core types and helpers: `SourceRequestPlanner`, `PlannedLookup`, `PlannedObservationRequest`, `ObservationPlan`, `BatchSelector`, `merge_fetch_windows`, `failure_targets_for_consumers`, `BatchPaginationSpec`, and `WindowSubdivisionSpec` / `SubdivisionStep`.
  - Explain that `request_planning.py` drives `acquire_pages` (`src/rivretrieve/_internal/page_acquisition.py`) internally and narrows consumer payloads automatically for `interpret_group`, `resolve_payload`, and `BatchPaginationSpec`; `narrow_payload_for_pair` (`src/rivretrieve/_internal/engine.py`) remains public for parsers that explicitly need per-pair narrowing.
  - Note that `driver.py` defers windowed `COMPLETE` inventory finalization until after per-payload parsing completes.
- Document `BatchPaginationSpec` safety invariants accurately (noting that `PaginationStopPolicy` superseded the earlier `sanitize_on_stop` / `emit_unresolved_on_stop` booleans):
  - `PaginationStopPolicy.SANITIZE_AND_UNRESOLVED` is the default: on stop, it sanitizes partial page rows/annotations/inventories/success-or-empty outcomes and emits `UNRESOLVED` for non-failed consumers (suppressing duplicate `UNRESOLVED` when `failed_requests` already covers a consumer).
  - `PaginationStopPolicy.SANITIZE_ONLY` and `PaginationStopPolicy.PRESERVE_PARTIAL` require `finalize_chain` (enforced at construction) and can use `ChainFinalization` for selective sanitization.
  - Handle pagination cycles via `on_cycle`.
  - Return failed `ParsedSeries` (and rely on empty `InterpretedPayload` emission on stopped pages) rather than leaving stopped pages unparsed for `provider.parse()` fallback.
  - Avoid per-request closures on `BatchPaginationSpec` or `WindowSubdivisionSpec` when requests can deduplicate by `SourceRequestIdentity`: the planner enforces value equality and raises `FatalContractError` on mismatch; use module-level specs or frozen dataclass handlers.
- Update fetcher exemplars so every cited file matches what it actually does on `main`:
  - Paginated acquisition (`BatchPaginationSpec`): `fr_hubeau/fetch.py` (default `SANITIZE_AND_UNRESOLVED` + `BatchSelector`) and `usgs_nwis/fetch.py` (`SANITIZE_ONLY` + `ChainFinalization` + `ObservationPlan.finalize`).
  - Window subdivision (`WindowSubdivisionSpec`): `ch_foen/official_fetch.py` (frozen dataclass handler).
  - Prerequisite lookup decode: `at_ehyd/fetch.py` (`PlannedLookup(..., resolve_payload=...)` + `interpret_group=parse_group`) and `ar_ina/fetch.py` (`PlannedLookup(..., interpret_payload=parse)`).
  - Multi-consumer shared parsing: `pe_senamhi/fetch.py` and `lt_lhmt/fetch.py` (accurately stating that `lt_lhmt/fetch.py` wires `interpret_group=parse_group` for multi-consumer batches while leaving single-product payloads to `parse`).

#### Step 5 — Provider integration
- Remove the stale claim that 6 cited parsers perform per-page memoization; instead explain that `SeriesMapping` memoizes `physical_facts()` and `identity()` automatically and static `series.py` constructors use bounded `@lru_cache`.
- Document columnar Polars parsing as the standard live-parser pattern:
  - `build_native_frame` and `build_rows_frame` in `src/rivretrieve/_internal/provider_series.py`, empty-input short-circuits, parallel typed column lists instead of `list[dict]`, columnar annotation helpers (`from_measured_rows`, `from_slot_rows`, `MappedAnnotationColumns`), and the benchmark script `tests/benchmarks/live_parsing.py`.
- Document `parse_mapped_series` and `parse_mapped_group` (including opt-in `coverage="observations"`, e.g. `ba_fhmzbih`) alongside explicit `parse(...)` for dynamic 1:N providers (e.g. `de_pegelonline`, `usgs_nwis`, `ar_ina`) and explicit `SharedParseProvider` (`parse_group`) for shared multi-consumer payloads that do not use `parse_mapped_group` (e.g. `nl_rws` for dynamic 1:N, `at_ehyd` and `pe_senamhi` for multi-product shared decoding).
- Document the `BulkStore` integration path:
  - `BulkStore(config_loader=...)` lazy registration, `compile_store_batches` (`src/rivretrieve/_internal/store/compiler.py`), `certify_store_batches` (single-pass certification with `compilation_transaction` and `verify_publisher_artifact` / `verify_publisher_artifacts` in `src/rivretrieve/_internal/store/certification.py`, re-exported from `src/rivretrieve/_internal/store/`), and `src/rivretrieve/_internal/store/bulk_io.py` (`file_sha256`, `transfer_artifacts_parallel`, `SpillHandlePool`, `SpillClosingIterator`, `iter_station_sorted_lines`).
  - Cite `ca_eccc` (single-artifact) and `cl_dga` (multi-artifact) as exemplars.
- Note that legacy module-level `fetch(...)` wrappers and per-provider `issue_codes.py` modules are retired; planners expose `SourceRequestPlanner` directly and use canonical string issue codes.

## Externally Observable Evidence of Success

- Every symbol name, module path, relative Markdown link, and provider exemplar cited in `docs/architecture.md` and `docs/maintenance/provider-ports.md` exists on `main` and accurately reflects current behavior.
- None of the stale claims from `#1249` remain (no recommendation to call `acquire_pages` directly, no misattributed manual `narrow_payload_for_pair` fetchers, no false claim that `lt_lhmt/fetch.py` skips decoding on multi-consumer batches, no false claim that 6 parsers do per-page memoization, no obsolete `sanitize_on_stop` / `emit_unresolved_on_stop` names).
- Both files follow `docs/AGENTS.md` (including no em dashes and no rhetorical contrastive negation).
- Repository checks (such as doc/link checks or lint/test checks if applicable) pass cleanly with only the two documentation files modified.

## Open to Implementation

- Exact paragraph phrasing, section flow, and grouping of helper links so both pages remain readable and proportionate rather than dense lists of identifiers.
