# Offline Catalogue Publication and Station Metadata Consolidation

- **Associated discussion issue:** [RivRetrieve/RivRetrieve#1241](https://github.com/RivRetrieve/RivRetrieve/issues/1241) (Part of Program [#1239](https://github.com/RivRetrieve/RivRetrieve/issues/1239); audit evidence in [#1214](https://github.com/RivRetrieve/RivRetrieve/issues/1214), P3-1 and P3-2).
- **Completion relationship:** Implementing this vision completes [#1241](https://github.com/RivRetrieve/RivRetrieve/issues/1241).

## Outcome

Consolidate duplicated offline catalogue publication, CLI, input-loading, and station-metadata boilerplate across all 29 registered providers into shared helpers under `src/rivretrieve/_internal/catalogues/`, eliminate the 8 pass-through `station_metadata.py` wrappers, and cleanly republish those 8 packaged catalogues via the private `verification-evidence` coordinator so committed provenance reflects the shared implementation without test shims.

This removes repetitive offline publication code across 29 `generate_catalogue.py` modules (22,220 LOC) and 15 `station_metadata.py` modules (1,648 LOC) while preserving every provider's source-specific catalogue semantics, CLI entry points, and provenance contracts.

## Settled Decisions & Requirements

### 1. Per-Provider Entry Points & Shared Publication/CLI Helpers (P3-1)
- **Preserve per-provider entry points:** Keep each provider's `generate_catalogue.py` (`build_catalogue` / `build_modern_catalogue`, `write_catalogue`, `main`) delegating to shared helpers rather than replacing them with a single monolithic CLI. Committed `catalogue/provenance.json`, `src/rivretrieve/_internal/catalogues/publication.py:316-326`, `src/rivretrieve/_internal/catalogues/inputs.py:168`, and `verification-evidence` pin per-provider paths and symbols.
- **Shared publication helper:** Extract `publish_catalogue_dir(...)` in `src/rivretrieve/_internal/catalogues/` to serialize the 4 core files (`provider.json`, `products.parquet`, `stations.parquet`, `station_products.parquet`), invoke `build_catalogue_metadata`, and write all resulting files—eliminating the 29× duplicated serialization/write/readback boilerplate.
- **Shared CLI and input helpers:** Extract a shared output-directory guard (`.git` / `is_relative_to` / `exists()`, duplicated in 17/29 providers) and shared retained-input/selection/digest helpers (`read_original`, `read_selection`, `selected_supporting_inputs`, `native_table_content_sha256`, and duplicated fixture/live JSON loaders) under `src/rivretrieve/_internal/catalogues/`.
- **Use `product_row()` consistently:** Route the 12 providers that manually construct `products.parquet` dictionaries (`au_bom`, `br_ana`, `ca_eccc`, `ch_foen`, `cl_dga`, `de_pegelonline`, `fi_syke`, `nl_rws`, `no_nve`, `pe_senamhi`, `pl_imgw`, `usgs_nwis`) through `src/rivretrieve/_internal/catalogues/products.py:product_row()`.
- **Eliminate redundant validation and duplicate table builds:** Remove the 15 redundant `validate_catalogue` calls directly preceding `packaged_catalogue_artifact_from_components` (`src/rivretrieve/_internal/catalogues/artifact.py:247-251` already validates all 4 tables) and eliminate the 8 double `catalogue_tables()` calls (`at_ehyd`, `ch_foen`, `cl_dga`, `co_ideam`, `dk_vanda`, `ee_est`, `ie_opw`, `pe_senamhi`).

### 2. `extra_files` in `build_catalogue_metadata` & Shared Verified JSON Loader (P3-1)
- **First-class `extra_files` support:** Add `extra_files: Mapping[str, bytes] | None = None` to `build_catalogue_metadata` in `src/rivretrieve/_internal/catalogues/publication.py` (rejecting filename collisions with core or metadata files via `FatalContractError`) so `build_catalogue_descriptor` includes extra packaged files in a single pass. Consistent with `files`, `build_catalogue_metadata` returns only generated metadata files while `publish_catalogue_dir(...)` writes core files, generated metadata, and `extra_files`. Remove the pop-and-rebuild of `croissant.json` in `ee_est`, `it_arpae`, and `usgs_nwis`.
- **Shared `croissant.json` digest-verified JSON loader:** Extract a shared helper under `src/rivretrieve/_internal/catalogues/` to verify an extra packaged JSON file's SHA-256 against `croissant.json` and decode it, replacing the 3 duplicated loaders in `ee_est/declaration.py`, `it_arpae/declaration.py`, and `usgs_nwis/declaration.py` while retaining each provider's schema/payload validation.

### 3. Eliminate Pass-Through `station_metadata.py` Modules & Republish Cleanly (P3-2)
- **Relax `publication.py` for native-table `source_facts`:** Update `src/rivretrieve/_internal/catalogues/publication.py:97-110` so `build_station_metadata` runs automatically when `station_metadata is None` and every declared `MetadataField.source_field` and `datum_field` is present on `native_table`, even when `MetadataField.source_facts` is populated (still binding `field.source_facts` in `_bind_catalogue_build_inputs`). Continue raising `FatalContractError` if any declared field is absent from `native_table` without an explicit `station_metadata` projection.
- **Delete the 8 pass-through files:** Remove `station_metadata.py` for `be_wal`, `bg_nimh`, `cl_dga`, `co_ideam`, `dk_vanda`, `ee_est`, `ie_opw`, and `it_arpae`, and remove their `station_metadata.py` entries from each provider's `origins.CATALOGUE_BUILD_DECLARATIONS`. Migrate the 5 public-repo test files that import `project_station_metadata` from the deleted wrappers (`tests/test_be_wal_catalogue.py`, `tests/test_cl_dga_catalogue.py`, `tests/test_co_ideam_catalogue.py`, `tests/test_ee_est_catalogue.py`, `tests/test_ie_opw_catalogue.py`) to call `build_station_metadata` directly, and remove `cl_dga` from the custom-module set in `tests/_provenance.py:355`.
- **Republish the 8 packaged catalogues via `verification-evidence`:** Regenerate those 8 packaged catalogues through the private `verification-evidence` coordinator per `docs/maintenance/evidence.md` so their committed `catalogue/provenance.json` artifacts directly reference `src/rivretrieve/_internal/catalogues/station_metadata.py:build_station_metadata` with no historical-declaration shims in `tests/_provenance.py`.
- **Cross-repository test update:** Update `verification-evidence/tests/source/test_co_ideam_catalogue.py` (`L47`, `L371`), which currently imports `rivretrieve._internal.providers.co_ideam.station_metadata.project_station_metadata`, to call `build_station_metadata` directly.
- **Shared partition-merge and receipt-verification helpers:** Extract `merge_scoped_metadata` in `src/rivretrieve/_internal/catalogues/station_metadata.py` to deduplicate `no_metadata` anti-join backfill and `source_metadata_frame` assembly across multi-partition providers (`at_ehyd`, `si_arso`, `ch_foen`, `fr_hubeau`, `usgs_nwis` where applicable), and extract `verify_terminal_http_receipt` in `src/rivretrieve/_internal/catalogues/inputs.py` for `ch_foen` and `fr_hubeau`.

### 4. `usgs_nwis` Legacy Boundary
- **Keep offline RDB parsers and `legacy-native.parquet` enrichment:** Retain `parse_series_rdb`, `parse_expanded_rdb`, `refresh_native_table`, `refresh_native_table_from_rdb_directory`, and `_US_STATE_CODES` in `src/rivretrieve/_internal/providers/usgs_nwis/generate_catalogue.py`, along with modern `legacy-native.parquet` enrichment (`--legacy-native`, `project_modern_station_metadata`, `legacy_metadata_conflicts`, `bind_legacy_metadata_conflicts`, `catalogue_claims`) and `origins.build_acquisition_provenance()`. `verification-evidence` (`verification/usgs_nwis/inventory_diagnostics.py:258,809-811` and `tests/check_usgs_legacy_native.py:59`) directly imports those RDB functions to certify `legacy-native.parquet`, and `tests/test_usgs_nwis_generate_catalogue.py:456-464` explicitly enforces that contract.
- **Remove superseded `project_station_metadata()`:** Delete `project_station_metadata()` from `src/rivretrieve/_internal/providers/usgs_nwis/station_metadata.py:14-45` (superseded by `project_modern_station_metadata()` and unused by `verification-evidence`) and update its unit test in `tests/test_station_metadata.py:777`. Leave the frozen historical-revision string constants in `tests/_provenance.py:171` (`_USGS_REGISTERED_BASELINE_DECLARATIONS`) and `tests/test_catalogue_evidence.py:50` (`_USGS_PRE_ADOPTION_BUILD_DECLARATIONS`) untouched.

## Explicit Exclusions & Constraints

- **Out of scope:** `origins.py` shared `FieldConversion` subclasses, `selection.json` provenance boilerplate, and `catalogue_series.py` cleanup belong to [#1242](https://github.com/RivRetrieve/RivRetrieve/issues/1242).
- **No runtime observation changes:** Do not alter live observation fetchers/parsers, `BulkStore` engines, or public runtime APIs.
- **Evidence & privacy boundaries:** Follow `docs/maintenance/evidence.md` for all `verification-evidence` coordinator runs; review exact code and archive revisions before execution, and keep controlled material and credentials out of public repositories, logs, caches, artifacts, and distribution packages.

## Evidence of Success

- Source-independent checks pass: `uv run --frozen pytest --logic-only`, `uv run --frozen ruff check`, `uv run --frozen ruff format --check`, and `uv run --frozen ty check src`.
- Unit tests verify:
  - `build_catalogue_metadata(..., extra_files=...)` includes extra files in `croissant.json` in a single pass and raises `FatalContractError` on filename collisions.
  - The shared `croissant.json` digest-verified JSON loader accepts valid files and rejects missing entries, digest mismatches, and malformed JSON.
  - `build_catalogue_metadata` runs `build_station_metadata` automatically when `station_metadata is None` and `MetadataField.source_facts` columns exist on `native_table`, while still rejecting missing columns with `FatalContractError`.
  - `publish_catalogue_dir`, the shared output-directory guard, `merge_scoped_metadata`, and `verify_terminal_http_receipt` enforce their failure contracts.
- The 8 pass-through `station_metadata.py` files are deleted, their 8 packaged catalogues are republished through `verification-evidence` with `catalogue/provenance.json` referencing `src/rivretrieve/_internal/catalogues/station_metadata.py:build_station_metadata`, `tests/_provenance.py` requires no historical-declaration shims for them, and the `verification-evidence` coordinator checks pass (including the updated `test_co_ideam_catalogue.py` and `usgs_nwis` RDB certification checks).

## Material Risks & Coordination Notes

- **Cross-repo sequencing:** Republishing the 8 packaged catalogues requires running the private `verification-evidence` coordinator against reviewed revisions of both repositories. Update `verification-evidence/tests/source/test_co_ideam_catalogue.py` first (or on the reviewed archive revision used by the coordinator) so `co_ideam` source verification succeeds after `co_ideam/station_metadata.py` is deleted.

## Open to Implementation

- Exact module placement, helper names, and parameter signatures within `src/rivretrieve/_internal/catalogues/`.
- Exact per-provider refactoring structure inside each `generate_catalogue.py` and multi-partition `station_metadata.py`.
