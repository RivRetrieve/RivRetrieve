# Remove Shims, Delete Dead Code, Unify Catalogue Plugins, and Update Porting Docs

Associated issue: [RivRetrieve/RivRetrieve#1646](https://github.com/RivRetrieve/RivRetrieve/issues/1646) (Effort 10 / Phase 3 of Program [RivRetrieve/RivRetrieve#1636](https://github.com/RivRetrieve/RivRetrieve/issues/1636); depends on `#1637`–`#1645`, all completed through `#1664`). Implementing this vision completes `#1646` and concludes Program `#1636`.

## Outcome and why it matters

All 43 built-in providers now run natively on the `#1637` two-surface internal plugin architecture (`ProviderPlugin` in `plugin.py` + `CatalogueBuildPlugin` in `catalogue_build.py`, zero `declaration.py` files remaining). This final Effort removes every temporary `#1637` compatibility shim, legacy registration/declaration path, duplicated central provider list, legacy catalogue-publication dual path (`generate_catalogue.py:write_catalogue`), legacy byte-parity escape hatch, dead file, and provider-specific core rule across the repository, regenerates all 43 packaged catalogues through the single `CatalogueBuildPlugin` pipeline so zero tech debt survives into `0.4.0`, and updates the contributor porting guide and architecture docs before colleagues begin new provider ports.

## Externally observable evidence of success

- `src/rivretrieve/_internal/` contains zero `#1637` compatibility shims (`_legacy_shim.py`, `LEGACY_DECLARATION_MARKER`, `ProviderDeclaration`, `PublicArchiveAccess`, `DeclaredProvider`, `declaration_loader`, `try_load_catalogue_plugin`), zero duplicated central provider lists (`ORIGIN_GATE_ENROLLED_PROVIDERS`, `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`), zero `publication_identity.py` / `publication_service` / `store/compatibility.py` / `jp_mlit` / `usgs_publication_service` special cases, zero `catalogues/deferred.py`, zero unused `serialize_acquisition_provenance`, and zero `generate_catalogue.py:write_catalogue` functions across all 43 built-in providers.
- Every built-in provider's `catalogue_build.py` uses `CatalogueBuildPlugin` convention defaults (omitting repetitive `private_declarations`, standard declaration paths, and `build_code_reference` boilerplate), and every multi-source `supporting_inputs_resolver` reuses the shared selection-receipt prelude helper.
- All 43 packaged catalogues under `src/rivretrieve/_internal/providers/*/catalogue/` are genuinely rebuilt and certified through the `CatalogueBuildPlugin` pipeline via the private `RivRetrieve/verification-evidence` coordinator:
  - `provenance.json` on all 43 providers records the unified `CatalogueBuildPlugin` build entry point (zero `generate_catalogue.py:write_catalogue` references).
  - `fr_hubeau/catalogue/format.json` carries no `publication_service` key and matches `fr_hubeau/catalogue/croissant.json`.
  - `uk_nrfa` and `fr_hydroportail` `provider.json` use the standard serializer (allowing deletion of `provider_json_bytes`), and `ca_eccc` uses standard `products.parquet` serialization (allowing deletion of `products_parquet_statistics`).
  - Canonical station/product/series/metadata facts and source claims remain unchanged.
- Shared tests contain zero `try_load_catalogue_plugin` fallback switchboards, zero `br_ana` provider-ID branches in `tests/test_catalogue_origin_certification.py:_case_frames`, zero `EXPECTED_PRODUCTS_BY_PROVIDER` or hardcoded 43-provider lists in `tests/test_discovery.py`, zero `PROVIDER_COUNTRY` static/redundant projection in `docs/scripts/coverage_map.py`, and zero obsolete `za_dws`/`jp_mlit` refusal assertions.
- `tests/_synthetic/` provides a reusable retained-archive mock-staging helper for offline `CatalogueBuildPlugin` tests.
- `docs/maintenance/provider-ports.md`, `docs/architecture.md`, `docs/catalogue-provenance.md`, and `docs/maintenance/evidence.md` reflect the post-Program `#1636` plugin, single-path catalogue-build, optional-credential, synthetic-test, and cross-repo archive verification workflows from day one.
- All mandatory checks pass: `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run pytest --logic-only`, `uv run python docs/scripts/metadata_fields.py --check`, wheel/distribution checks, and cross-repo `RivRetrieve/verification-evidence` `verify.py` certification (including full all-provider catalogue rebuild verification).

## Settled decisions

### 1. Remove all `#1637` runtime, registration, and test compatibility shims

- Delete `src/rivretrieve/_internal/providers/_legacy_shim.py`.
- Remove `LEGACY_DECLARATION_MARKER` and the `"legacy"` kind branch from `src/rivretrieve/_internal/provider_discovery.py` and `src/rivretrieve/_internal/providers/plugin.py` (`load_provider_plugin` loads native `plugin.py` directly; `discover_providers` discovers `plugin.py` exclusively).
- Retire legacy `ProviderDeclaration`, `PublicArchiveAccess`, `DeclaredProvider`, `_default_declaration_loader`, and `declaration_loader`-based manifest registration paths (`load_manifest`, `register_manifest`, `register_lazy_manifest` — either deleting them in favor of `load_all_provider_plugins` / `register_plugin` or replacing with plugin-native batch helpers taking/returning `ProviderPlugin` only) across `src/rivretrieve/_internal/providers/registration.py`, `src/rivretrieve/_internal/registry.py`, `src/rivretrieve/_internal/discovery.py`, `src/rivretrieve/_internal/record_observations.py`, `docs/scripts/generate_station_catalogue.py`, `tests/_boundary_probes.py`, `tests/conftest.py`, and the remaining test files using `ProviderDeclaration` / `load_manifest` / `register_manifest`. Preserve shared runtime value objects (`LiveStages`, `BulkStore`, `CatalogueOnly`, `CredentialHeaderBinding`, `CredentialExchangeBinding`, `BulkDownloadRequest`, `BulkCompileRequest`, `DownloadedBulkArtifact`).
- Delete `try_load_catalogue_plugin` from `src/rivretrieve/_internal/catalogues/plugin.py` and remove all `try_load_catalogue_plugin(...) is None` fallback switchboards across `tests/test_catalogue_origin_certification.py`, `tests/conftest.py`, `tests/_provenance.py`, `tests/test_catalogue_descriptor.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_station_metadata_areas.py`, `tests/test_station_metadata_packaging.py`, and `tests/test_catalogue_fixture_isolation.py`; load plugins directly via `load_catalogue_plugin`.

### 2. Delete `publication_identity.py` and all `publication_service` legacy plumbing

- Delete `src/rivretrieve/_internal/publication_identity.py`.
- Remove `publication_service` and `usgs_publication_service` handling from:
  - `src/rivretrieve/_internal/store/manifest.schema.json`,
  - `src/rivretrieve/_internal/export_bundle.py`,
  - `src/rivretrieve/_internal/store/accumulation.py` and `src/rivretrieve/_internal/store/validation.py`,
  - `src/rivretrieve/_internal/catalogues/artifact.py` and `src/rivretrieve/_internal/catalogues/publication.py`.
- Retire `publication_service`-specific boundary assertions in `tests/test_french_artifact_boundaries.py`, `tests/test_usgs_artifact_boundaries.py`, and `tests/test_catalogue_lazy_pushdown.py` (archived pre-split French stores/bundles remain refused by format/bundle version checks before values).
- Pre-0.4 `fr_hubeau` caches and export bundles breaking cleanly is an accepted pre-1.0 breaking change under Program `#1636`.

### 3. Delete all redundant central provider lists, dead files, and stale rules

- Delete `ORIGIN_GATE_ENROLLED_PROVIDERS` (`src/rivretrieve/_internal/catalogue_origins.py`), `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS` (`src/rivretrieve/_internal/catalogues/artifact.py`), and `PROVIDER_COUNTRY` (`docs/scripts/coverage_map.py`, keeping `PROVIDER_COUNTRIES` / `provider_countries()` derived dynamically from `load_all_provider_plugins()`). Update callers and docstrings (including the docstring mention in `src/rivretrieve/_internal/providers/de_pegelonline/generate_catalogue.py` and tests) to use `discover_provider_ids()` / `BUILTIN_PROVIDER_IDS`.
- Retire the central ~500-line `EXPECTED_PRODUCTS_BY_PROVIDER` dictionary and the adjacent hardcoded 43-provider list (`test_providers_empty_registry_returns_default_providers`) in `tests/test_discovery.py`, replacing them with dynamic contract checks (verifying `rr.providers()` matches `BUILTIN_PROVIDER_IDS`, `rr.products()` equals the sorted union of discovered packaged `products.parquet` tables, per-provider `rr.products(provider=...)` matches each provider's packaged products, and synthetic providers cover discovery edge cases). Switch `tests/test_packaging_carries_catalogues.py` and `tests/test_station_catalogue_export.py` from `EXPECTED_PRODUCTS_BY_PROVIDER` to `BUILTIN_PROVIDER_IDS`. Keep independent source-certification oracles (`_expected_declarations()`, `EXPECTED_CRS_COUNTS`) in `tests/test_catalogue_origin_certification.py`.
- Delete remaining dead files and stale code/rules:
  - `src/rivretrieve/_internal/catalogues/deferred.py` (zero callers);
  - `docs/scripts/generate_station_map.py` (423 lines, replaced by Station Explorer);
  - `src/rivretrieve/_internal/store/compatibility.py` and its `jp_mlit` `allOf` rule in `src/rivretrieve/_internal/store/manifest.schema.json` (plus its single caller in `src/rivretrieve/_internal/store/validation.py`, the `jp_mlit` compatibility tests in `tests/test_observation_store_validation.py` and `tests/test_accumulated_store.py`, and the stale `clear_cache("jp_mlit")` prose in `docs/design/observation-store-layout.md`);
  - unused `serialize_acquisition_provenance` in `src/rivretrieve/_internal/acquisition_provenance.py` (and its dead-helper unit tests in `tests/test_catalogue_build_provenance.py`);
  - unused `station_metadata_supporting_inputs` in `src/rivretrieve/_internal/providers/ch_foen/origins.py`;
  - obsolete `za_dws` and `jp_mlit` refusal assertions in `tests/test_packaging_carries_catalogues.py`, `tests/test_discovery.py`, and `tests/test_coverage_map.py`, plus untracked local `__pycache__`-only directories `src/rivretrieve/_internal/providers/{jp_mlit,za_dws}` in the checkout (while preserving legitimate historical/archive/synthetic references to `jp_mlit`/`za_dws` in `tests/test_catalogue_origin_certification.py`, `tests/test_native_table_identity.py`, `tests/test_source_statement_verification.py`, and `tests/test_provider_plugin_contract.py`);
  - audit `_SCOPED_MULTI_PROVIDER_INTERNAL_IMPORT_FILES` in `tests/test_provider_architecture_contracts.py` and retire every entry that no longer imports built-in provider internals after shim removal.

### 4. Eliminate `CatalogueBuildPlugin` boilerplate, retire `write_catalogue`, and regenerate all 43 catalogues

- Add convention defaults to `CatalogueBuildPlugin` in `src/rivretrieve/_internal/catalogues/plugin.py` so standard providers do not repeat:
  - `private_declarations` default mapping `maintenance/catalogue/<provider_id>/station_metadata.json` → `declarations/<provider_id>/station_metadata.json` (merged with any provider-specific extra private declarations, without breaking synthetic plugins that omit `station_metadata.json` from `declaration_locations`);
  - `builder_declaration`, `origins_declaration`, `metadata_fields_declaration`, and `build_code_reference` defaulting cleanly to standard provider paths and the unified `CatalogueBuildPlugin` build entry point (while still permitting explicit overrides when a provider uses non-standard symbol names such as `build_modern_catalogue`).
- Delete `generate_catalogue.py:write_catalogue` across all 43 built-in providers (retaining `build_catalogue`, helper functions, and thin `main()` CLIs where needed), slim all 43 `catalogue_build.py` files using the new convention defaults and shared helpers, and migrate the ~20 test files referencing `write_catalogue` onto `publish_catalogue_plugin` (or `run_catalogue_cli`).
- Delete legacy byte-parity escape hatches that only existed to avoid catalogue regeneration (and update the corresponding `provider_json_bytes` test cases in `tests/test_catalogue_build_plugin.py`):
  - `BuiltCatalogue.provider_json_bytes` and `publish_catalogue_dir(..., provider_json_bytes=...)` (previously used only by `uk_nrfa` and `fr_hydroportail`);
  - `publish_catalogue_dir(..., products_parquet_statistics=...)` (previously used only by `ca_eccc/generate_catalogue.py:write_catalogue`).
- Remove `generate_catalogue.py:write_catalogue` fallback assumptions from `src/rivretrieve/_internal/catalogues/inputs.py` and `tests/_provenance.py`, requiring the unified `CatalogueBuildPlugin` build entry point for active providers. For immutable historical-archive oracle fixtures in `tests/test_catalogue_evidence.py` (such as `_USGS_PRE_ADOPTION_PLUGIN_STUB` for `tests/test_data/usgs_nwis_historical/catalogue`, and verifying `tests/test_data/french_combined_catalogue`), pass explicit historical `build_code_reference` / `builder_declaration` / `origins_declaration` values on the test-local stub rather than keeping a `write_catalogue` fallback in `tests/_provenance.py`.
- Regenerate and certify all 43 packaged catalogues (`src/rivretrieve/_internal/providers/*/catalogue/`) through the private `RivRetrieve/verification-evidence` coordinator against reviewed code so every committed `provenance.json`, `format.json`, `provider.json`, and `croissant.json` reflects the clean single-path plugin build with zero historical `write_catalogue` branch or `publication_service` residue.

### 5. Shared ergonomics and test-harness improvements from `#1641`–`#1645`

- **Unconditional `--native` digest enforcement in `cli.py`:** Fix `src/rivretrieve/_internal/catalogues/cli.py` so `run_catalogue_cli` always verifies `expected_sha256` and `expected_byte_size` from provenance when `--native <path>` is passed, even when `plugin.prepare_inputs` accepts `native_path` directly (currently lines 69–76 only check when `prepared.native_path != args.native`).
- **Shared selection-receipt prelude for multi-source `supporting_inputs_resolver`:** Add a thin helper in `src/rivretrieve/_internal/catalogues/plugin.py` (alongside `selection_capture_supporting_inputs_resolver`) that performs the ~20-line receipt lookup + `verify_retained_input_files` + `json.loads` prelude and delegates to a `(provenance, selection) -> Mapping` callback, removing duplication in `it_sir`, `se_smhi`, and similar multi-source providers.
- **Zero provider-ID switch in `test_catalogue_origin_certification.py`:** Replace the lone `if adapter.provider_id == ProviderId("br_ana"):` branch in `tests/test_catalogue_origin_certification.py:_case_frames` with an optional native-projection hook on `CatalogueBuildPlugin`.
- **`EvidenceScopes.recording_scopes`:** Keep `recording_scopes` optional with fallback to `certification_scopes` (only `br_ana` and `fr_hydroportail` distinguish directory vs file recording scopes) and document the distinction.
- **Shared retained-archive staging helper in `tests/_synthetic/`:** Add a reusable offline mock-archive builder in `tests/_synthetic/` supporting `RetainedInputReceipt`, optional `RetainedSupportReference`, `native.parquet` digest/size patching, slashed `recording_id` handling, and `--native-only` handoff staging, and adopt it to simplify bespoke fixture scaffolding where helpful (including in `tests/test_catalogue_build_plugin.py`).

### 6. Documentation updates before new colleague ports

- **Update `docs/maintenance/provider-ports.md`:**
  - Replace all `declaration.py` / `ProviderDeclaration` / central manifest enrollment instructions (`provider_manifest.py`, `catalogue_origins.py`, `catalogues/artifact.py`) with the self-registering `plugin.py` (`ProviderPlugin`, `countries`, `optional_credentials`, `CredentialHeaderBinding`, `service_policies`, lazy loaders).
  - Document `catalogue_build.py` (`CatalogueBuildPlugin` + `publish_catalogue_plugin` + `run_catalogue_cli`) as the **sole** publication path (no parallel `write_catalogue`), including convention defaults, thin CLI wrappers around `run_catalogue_cli` for provider-specific maintenance flags (e.g., `de_pegelonline`, `lv_lvgmc`, `no_nve`, `pl_imgw`), the `_native_only` vs `_prepare_inputs` vs `verify_inputs_for_publish` lifecycle split (including that `--native-only` runs before archive adoption from raw captures alone and writes `native.parquet`, and that origin-gate tests invoke `prepare_inputs` with only `adapter_scopes` staged), when to use `source_describer` vs pre-computed `BuiltCatalogue.source_descriptions`, and clearly marking special-case hooks (`adapter_scopes`, `recording_scopes`, `verify_build_inputs`, `governing_support_resolver`) as opt-in rather than standard defaults.
  - Document the synthetic test harness in `tests/_synthetic/` (including the new retained-archive staging helper) for new ports.
- **Update `docs/architecture.md`:** Describe marker-gated `ProviderPlugin` discovery, lazy runtime registration, the runtime-vs-maintainer import wall, optional credentials, and offline `CatalogueBuildPlugin` publication.
- **Update `docs/catalogue-provenance.md`:** Remove the stale `ORIGIN_GATE_ENROLLED_PROVIDERS` references (lines 73–74) and describe dynamic built-in provider discovery as the certification boundary.
- **Update `docs/maintenance/evidence.md`:** Document cross-repo `verify.py` checkout-cleanliness ergonomics (`UV_PROJECT_ENVIRONMENT` outside the repo + `PYTHONDONTWRITEBYTECODE=1` to avoid gitignored `.venv`/`__pycache__`/`.pytest_cache` dirty-checkout failures), note that historical archive collection provider slugs stay immutable when an active code provider slug renames, and update the stale `write_catalogue` reference in `## Publish a USGS catalogue` (line 204) to `publish_catalogue_plugin` / `CatalogueBuildPlugin`.

## Repository facts established during investigation

Inspected against `origin/main` (`836a2cd5`, post-`#1664`):

- **All 43 built-in providers are migrated:** 43 provider `plugin.py` files + 43 `catalogue_build.py` files; zero `declaration.py` files remain.
- **`PublicArchiveAccess` is completely unused:** Zero providers instantiate `PublicArchiveAccess`; `ProviderPlugin` hardcodes `public_archive_access=None`, and `_legacy_shim.py` is the only producer.
- **`publication_identity.py` has one remaining entry (`fr_hubeau`):** `#1664` already dropped USGS. However, `"publication_service": "hubeau"` is committed in `src/rivretrieve/_internal/providers/fr_hubeau/catalogue/format.json` and hashed by `fr_hubeau/catalogue/croissant.json`, which the 43-provider rebuild resolves cleanly.
- **`write_catalogue` scope:** Present in all 43 providers' `generate_catalogue.py` and referenced by all 43 committed `catalogue/provenance.json` files (`build_inputs.build`) and 20 test files (14 provider-specific + 6 shared/synthetic).
- **Legacy parity escape hatches:** `BuiltCatalogue.provider_json_bytes` is used only by `uk_nrfa` and `fr_hydroportail` (plus `tests/test_catalogue_build_plugin.py`); `products_parquet_statistics=False` is used only by `ca_eccc/generate_catalogue.py:write_catalogue`.
- **Enrollment-list references (`ORIGIN_GATE_ENROLLED_PROVIDERS` / `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`):** Referenced in `docs/catalogue-provenance.md`, `catalogue_origins.py`, `catalogues/artifact.py`, a docstring in `de_pegelonline/generate_catalogue.py`, and 8 test files.
- **Legacy registration (`ProviderDeclaration`, `DeclaredProvider`, `load_manifest`, `register_manifest`, `register_lazy_manifest`):** Impacts ~35 files across `src/`, `docs/scripts/generate_station_catalogue.py`, `tests/_boundary_probes.py`, `tests/conftest.py`, and provider/contract tests.
- **Historical provenance oracle:** `tests/_provenance.py`'s `field_catalog is None` branch is actively exercised by the immutable `usgs_nwis_historical` fixture in `tests/test_catalogue_evidence.py`.
- **Local leftovers:** `src/rivretrieve/_internal/providers/{jp_mlit,za_dws}` exist locally only as untracked `__pycache__`-only directories; `tests/test_packaging_carries_catalogues.py` still carries explicit `za_dws` and `jp_mlit` refusal checks.
- **Docs already partially updated by `#1664`:** `docs/maintenance/provider-ports.md` and `docs/maintenance/evidence.md` already updated `usgs_nwis` → `us_usgs`, leaving `declaration.py` / `ProviderDeclaration` / central manifest enrollment instructions in `provider-ports.md` and `ORIGIN_GATE_ENROLLED_PROVIDERS` in `catalogue-provenance.md` to update here.

## Scope boundaries and explicit exclusions

- **In scope:**
  - All `#1637` shim removals, legacy registration/declaration removals, dead file/rule deletions, central list retirements, `CatalogueBuildPlugin` convention defaults + all-43-provider slimming, `write_catalogue` retirement, `provider_json_bytes` & `products_parquet_statistics` removal, shared CLI/resolver/test-harness improvements, all-43-provider certified catalogue rebuild, and documentation updates listed above.
  - Any minimal alignment PR in `RivRetrieve/verification-evidence` required if archive tooling (`verify.py` or archive tests) imports any symbol retired here (e.g., `ORIGIN_GATE_ENROLLED_PROVIDERS`, `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`, `ProviderDeclaration`, `try_load_catalogue_plugin`, or `write_catalogue`).
- **Explicitly excluded:**
  - Cutting or tagging the `0.4.0` release.
  - Adding USGS water temperature `00010` (`#265`) or porting `af_usaid` (`#532`).
  - Modifying frozen historical `acceptance/` records or renaming immutable `collection_id`s in `RivRetrieve/verification-evidence`.
  - Weakening mandatory certification checks, substituting synthetic data for genuine archive rebuilds, or leaking controlled archive inputs/receipts/credentials into public commits, logs, caches, or wheels.
  - Deleting genuine historical-format regression test fixtures (e.g., v2/v3 provenance tests in `tests/test_catalogue_evidence.py`) or independent origin-certification oracles in `tests/test_catalogue_origin_certification.py`.

## Risks and cross-repo sequencing notes

- **Two-phase commit ordering for the 43-provider certified rebuild:** `RivRetrieve/verification-evidence`'s `verify.py` requires an explicitly reviewed `RivRetrieve` commit SHA (and clean checkouts) to produce certified `build_inputs` / `provenance.json`. The implementing agent should:
  1. Check `RivRetrieve/verification-evidence` for any imports of symbols being deleted (`ORIGIN_GATE_ENROLLED_PROVIDERS`, `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`, `ProviderDeclaration`, `try_load_catalogue_plugin`, `write_catalogue`) and land any required archive-tooling alignment PR on `verification-evidence` `main` first so `provenance.json` pins an immutable `verification-evidence` `main` SHA.
  2. Land the complete code cleanup + plugin convention defaults + single-path `CatalogueBuildPlugin` changes as an intermediate clean commit (Commit 1) on the `RivRetrieve` implementation branch, run the certified 43-provider rebuild via `verify.py` against Commit 1 (capturing regenerated `catalogue/` outputs cleanly outside the checkout), copy the approved regenerated catalogues into `src/rivretrieve/_internal/providers/*/catalogue/`, commit (Commit 2), and re-run full `verify.py` certification (note `test_catalogue_origin_certification.py` compares rebuilt vs committed catalogues ignoring build-identity commit SHAs, so Commit 2 verifies cleanly).
  - **Expected Commit-1 bootstrap mismatch on `fr_hubeau`:** Once `publication_identity.py` is deleted in Commit 1, `catalogues/artifact.py:_validate_format` immediately rejects the still-committed pre-rebuild `fr_hubeau/catalogue/format.json` (which still carries `"publication_service": "hubeau"`). In `test_catalogue_origin_certification.py`, `adapter.main(...)` writes the clean rebuilt `fr_hubeau` catalogue to the external output directory before the committed-vs-rebuilt comparison fails on the old committed file. Do **not** temporarily weaken `_validate_format` to work around Commit 1; copy the clean rebuilt outputs into Commit 2 and certify Commit 2 end-to-end.
- **Retained-archive cleanliness during `verify.py`:** Use `UV_PROJECT_ENVIRONMENT` outside the checkout and `PYTHONDONTWRITEBYTECODE=1` so gitignored `.venv`/`__pycache__` files do not trigger dirty-checkout failures.

## Implementation discretion

Left to the implementing agent within the settled decisions above:

- Exact names and signatures of the `CatalogueBuildPlugin` convention-default resolution helpers, the shared selection-receipt `supporting_inputs_resolver` helper, the optional native-projection hook replacing the `br_ana` branch in `test_catalogue_origin_certification.py`, and the `tests/_synthetic/` retained-archive staging helper.
- Exact `build_code_reference` default symbol (e.g., `(f"src/rivretrieve/_internal/providers/{provider_id}/catalogue_build.py", "CATALOGUE_PLUGIN")` vs. `("src/rivretrieve/_internal/catalogues/plugin.py", "publish_catalogue_plugin")`), provided `select_plugin_build_inputs`, `tests/_provenance.py`, and all 43 rebuilt `provenance.json` files agree consistently.
- Whether `load_manifest` / `register_manifest` / `register_lazy_manifest` are removed completely in favor of `load_all_provider_plugins` / `register_plugin` or replaced with plugin-native batch helpers taking/returning `ProviderPlugin` only.
- Exact decomposition of `docs/maintenance/provider-ports.md` sections and code examples, provided every documented pattern above is accurate and grounded in current code on `main`.
