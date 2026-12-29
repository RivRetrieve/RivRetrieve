# Migrate Early Native-Table Providers to Plugin Contracts

Associated issue: [RivRetrieve/RivRetrieve#1643](https://github.com/RivRetrieve/RivRetrieve/issues/1643) (Effort 7 of Program [RivRetrieve/RivRetrieve#1636](https://github.com/RivRetrieve/RivRetrieve/issues/1636)). Implementing this vision completes `#1643`; Program `#1636` continues through concurrent waves (`#1641`, `#1642`, `#1644`), USGS cutover (`#1645`), and final shim/doc cleanup (`#1646`).

## Outcome and why it matters

Migrate the remaining 5 early-generation `native.parquet` providers (`ca_eccc`, `cz_chmi`, `no_nve`, `pl_imgw`, `uk_nrfa`) onto the `#1637` two-surface internal plugin architecture (`ProviderPlugin` in `plugin.py` + `CatalogueBuildPlugin` in `catalogue_build.py`, following the `lt_lhmt` pilot). Make every migrated provider package self-contained (1-string rename via a single `PROVIDER_ID` constant and relative intra-package imports), relocate `pl_imgw`-specific `src/rivretrieve/_internal/private_source_verification.py` out of shared `_internal/` into `providers/pl_imgw/`, delete the dead `DAILY_MEAN_URL` constant in `ca_eccc/generate_catalogue.py`, and remove all 5 providers from legacy certification, provenance, and coverage-map switchboards.

`#1637` (`#1648`) established the two-surface contracts and validated the early `native.parquet` shape on `lt_lhmt`, and `#1640` (`#1655`) migrated Batch A standard providers. Migrating these 5 early native-table providers completes the archive-rooted `native.parquet` family—covering both `BulkStore` (`ca_eccc`, `pl_imgw`) and `LiveStages` (`cz_chmi`, `no_nve`, `uk_nrfa`), required API-key header credentials (`no_nve`), custom workbook-backed station metadata (`pl_imgw`), native-bound source descriptions (`no_nve`), collapsed directory certification scopes (`pl_imgw`, `uk_nrfa`), and custom `provider.json` byte formatting (`uk_nrfa`, via a minimal 2-line additive `BuiltCatalogue.provider_json_bytes` field that also unblocks `fr_hydroportail` in `#1644`).

## Scope and explicit exclusions

### In scope (5 providers)

All 5 providers are archive-rooted `native.parquet` providers with `uses_input_receipt=False`, `selection_path=None`, `native_only=None`, and `extra_packaged_files=()`:

- `ca_eccc` (`CAN`, `BulkStore`, no credentials, `TRANSFORMATION_IMPLEMENTATIONS`, `source_describer=describe_catalogue`, dead `DAILY_MEAN_URL` removal)
- `cz_chmi` (`CZE`, `LiveStages` + `parse_group`, no credentials, `TRANSFORMATION_IMPLEMENTATIONS`, `SERIES_MAPPINGS`)
- `no_nve` (`NOR`, `LiveStages` + `parse_group`, `required_credentials=("NVE_API_KEY",)` + `X-API-Key` header binding, pre-computed `BuiltCatalogue.source_descriptions` from `catalogue_series.py`)
- `pl_imgw` (`POL`, `BulkStore`, no credentials, custom `station_metadata.py:build_station_metadata` backed by the retained GRDC workbook, `source_describer=describe_catalogue`, relocation of `private_source_verification.py`)
- `uk_nrfa` (`GBR`, `LiveStages`, no credentials, `source_describer=describe_catalogue`, `BuiltCatalogue.provider_json_bytes` for byte-identical `provider.json`)

Also in scope:
- Adding optional `provider_json_bytes: bytes | None = None` to `BuiltCatalogue` in `src/rivretrieve/_internal/catalogues/plugin.py` and forwarding it to `publish_catalogue_dir(...)` in `publish_catalogue_plugin(...)`.
- Moving `src/rivretrieve/_internal/private_source_verification.py` to `src/rivretrieve/_internal/providers/pl_imgw/private_source_verification.py` (using `PROVIDER_ID` from `.plugin`), updating its imports in `pl_imgw/{origins,generate_catalogue}.py` and `tests/test_pl_imgw_acquisition_provenance.py`, and adding `"private_source_verification.py"` to `MAINTAINER_ROLES` in `tests/test_provider_architecture_contracts.py`.
- Removing dead `DAILY_MEAN_URL` in `src/rivretrieve/_internal/providers/ca_eccc/generate_catalogue.py`.
- Updating the single local link `ca_eccc/declaration.py` → `ca_eccc/plugin.py` in `docs/maintenance/provider-ports.md:533` so `tests/test_documentation.py::test_documentation_local_links_and_python_syntax` stays green.
- Updating `_plugin_rebuild_params()` in `tests/test_catalogue_origin_certification.py` to pass `scopes=plugin.evidence_scopes.certification_scopes` into `_catalogue_recording_paths(...)` when `not uses_input_receipt`, preserving exact collapsed directory scopes for `pl_imgw` and `uk_nrfa`.
- Removing all 5 providers from legacy switchboards (`tests/test_catalogue_origin_certification.py`, `tests/_provenance.py`, `docs/scripts/coverage_map.py`) and updating all 19 test files that reference `<pid>.declaration`.
- Extending migrated-plugin subset assertions in `tests/test_provider_plugin_contract.py` (using `<=` subset checks so concurrent waves merge cleanly in any order) and adding logic-only mock-archive CLI round-trip tests in `tests/test_catalogue_build_plugin.py` covering all 5 provider shapes.

### Explicitly excluded

- Modifying `src/rivretrieve/_internal/catalogues/station_metadata.py` or any other shared core module outside the 2-line additive `BuiltCatalogue.provider_json_bytes` hook in `src/rivretrieve/_internal/catalogues/plugin.py` (avoiding merge conflicts with concurrent `#1642`).
- Regenerating or mutating any committed `src/rivretrieve/_internal/providers/<pid>/catalogue/*` files.
- Adding `products_parquet_statistics` to `BuiltCatalogue` (unnecessary: `.parquet` comparison in `tests/_catalogue.py` uses logical `assert_frame_equal` and `catalogue_content_without_build_identity` strips `.parquet` digests/sizes in `croissant.json`).
- Rewriting `docs/maintenance/provider-ports.md` beyond the single broken link `ca_eccc/declaration.py` → `ca_eccc/plugin.py` (broader porting-doc updates belong to `#1646`).
- Migrating providers in sibling waves (`#1641`, `#1642`, `#1644`), renaming `usgs_nwis` to `us_usgs` (`#1645`), or deleting `_legacy_shim.py` and central legacy rosters (`#1646`).

## Settled decisions and constraints

1. **Minimal additive `BuiltCatalogue.provider_json_bytes` hook (`uk_nrfa` parity):**
   - Committed `src/rivretrieve/_internal/providers/uk_nrfa/catalogue/provider.json` is serialized with Python's default JSON spacing (`json.dumps(provider_info, sort_keys=True) + "\n"`), whereas `publish_catalogue_dir` defaults to compact `separators=(",", ":")`.
   - Both `assert_catalogue_file_equivalent("provider.json", ...)` and `catalogue_content_without_build_identity("croissant.json", ...)` enforce exact raw-byte equality on `provider.json`.
   - Add `provider_json_bytes: bytes | None = None` to `BuiltCatalogue` in `src/rivretrieve/_internal/catalogues/plugin.py` and pass `provider_json_bytes=built.provider_json_bytes` into `publish_catalogue_dir(...)` in `publish_catalogue_plugin(...)` (which already supports `provider_json_bytes`). Have `uk_nrfa/catalogue_build.py:_build` populate `provider_json_bytes=(json.dumps(generated.provider_info, sort_keys=True) + "\n").encode("utf-8")`. This preserves committed-catalogue immutability and also serves `fr_hydroportail` in `#1644`.

2. **Two-surface plugin attachment & self-containment (1-string rename):**
   - For each of the 5 providers, replace `declaration.py` with `plugin.py` exporting a single `PROVIDER_ID: Final[ProviderId] = ProviderId("<pid>")`, derived service IDs/policies, ISO-3 `countries`, credentials (`no_nve` keeps `required_credentials=("NVE_API_KEY",)` and its `CredentialHeaderBinding`), and lazy `LiveStages(stages_loader=...)` or `BulkStore(config_loader=..., download=..., compile=...)`.
   - Add offline `catalogue_build.py` exporting `CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin]`. Every one of the 5 plugins must declare `private_declarations={f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json"}` (since `tests/_provenance.py` uses `dict(resolved_plugin.private_declarations)` verbatim).
   - Replace all absolute intra-package self-imports (`from rivretrieve._internal.providers.<pid>...`) with relative imports, and consolidate duplicated provider-ID literals—including pre-existing local `PROVIDER_ID` / `_PROVIDER_ID` definitions in `ca_eccc/{bulk,generate_catalogue}.py`, `cz_chmi/generate_catalogue.py`, `no_nve/{generate_catalogue,parse}.py`, `pl_imgw/{bulk,generate_catalogue}.py`, and `uk_nrfa/{fetch,parse}.py`—onto `plugin.py`'s `PROVIDER_ID`.
   - Respect the runtime-vs-maintainer AST import wall in `tests/test_provider_architecture_contracts.py`: `plugin.py` and everything it transitively imports must never import maintainer modules (`catalogue_build.py`, `origins.py`, `generate_catalogue.py`, `catalogue_series.py`, `station_metadata.py`, `private_source_verification.py`) or `FORBIDDEN_MAINTAINER_MODULES`. Keep `PROVIDER_ID` and service policies in `plugin.py` and import them downward from maintainer modules.
   - Retain `write_catalogue` in each `generate_catalogue.py` where committed `provenance.json` (`build_inputs.build`) or provider unit tests reference it. Retain provider-local refresh/capture/private-verification CLI modes (`--native-out`, `--fixture`, `--live`, `--capture-responses`, `--materialize-record`, `--verify-forwarded-grdc-email`, etc.), and delegate standard `--native` + `--out` + `--evidence-root` + `--build-inputs` publication in `ca_eccc`, `cz_chmi`, `no_nve`, and `uk_nrfa` to `run_catalogue_cli(CATALOGUE_PLUGIN, ...)` (following `lt_lhmt/generate_catalogue.py:main()`).

3. **Collapsed directory scopes in `_plugin_rebuild_params()` & `no_nve` rebuild mark normalization:**
   - In `tests/test_catalogue_origin_certification.py:_plugin_rebuild_params()`, change `*_catalogue_recording_paths(provider)` to `*_catalogue_recording_paths(provider, scopes=plugin.evidence_scopes.certification_scopes)` when `not plugin.evidence_scopes.uses_input_receipt`.
   - This preserves 100% exact consumer-scope parity across `lt_lhmt`, `ca_eccc`, `cz_chmi`, `no_nve`, `pl_imgw` (`tests/test_data/pl_imgw_annual` stays collapsed instead of expanding leaf files), and `uk_nrfa` (`maintenance/catalogue/uk_nrfa/inputs` and `maintenance/catalogue/uk_nrfa/series-identity` stay collapsed instead of expanding 15 leaf files).
   - `no_nve`'s rebuild test (`test_native_composition_root_rebuilds_committed_artifacts_without_network[no_nve]`) moves from a legacy `pytest.mark.derived(...)` entry onto `_plugin_rebuild_params()`'s standard `pytest.mark.governing(...)` mark while keeping the exact same 6 consumer scopes, aligning it with all 42 other providers without adding a single-provider purpose toggle to `EvidenceScopes`.

4. **Provider-specific invariants:**
   - **`ca_eccc`:** Delete unused `DAILY_MEAN_URL` from `ca_eccc/generate_catalogue.py`. Wire `source_config_loader=lambda: source_config`, `source_describer=describe_catalogue`, and `transformation_implementations=TRANSFORMATION_IMPLEMENTATIONS`. `publish_catalogue_plugin` uses default `products_parquet_statistics=True` (existing `write_catalogue` may stay unchanged). Update `docs/maintenance/provider-ports.md:533` (`ca_eccc/declaration.py` → `ca_eccc/plugin.py`).
   - **`cz_chmi`:** Standard `lt_lhmt` pattern with `source_config_loader=source_config`, `source_mappings_loader=lambda: SERIES_MAPPINGS`, `transformation_implementations=TRANSFORMATION_IMPLEMENTATIONS`, and `_verify_inputs_for_publish` calling `verify_provenance_recordings`.
   - **`no_nve`:** `no_nve/catalogue_series.py:describe_catalogue(artifact, *, native=...)` requires the native DataFrame. In `no_nve/catalogue_build.py:_build`, pre-compute `source_descriptions=content_identified_descriptions(describe_catalogue(generated.public_artifact, native=prepared.native_table.data))` and return it directly on `BuiltCatalogue(source_descriptions=...)`, leaving `CATALOGUE_PLUGIN.source_describer=None` (and `source_config_loader=source_config`). In `_verify_inputs_for_publish`, call `verify_provenance_statement_recordings(prepared.provenance, evidence_root)` (matching existing `no_nve/generate_catalogue.py:1030`). In `no_nve/generate_catalogue.py:main()`, enforce `--evidence-root` on `--native` when delegating to `run_catalogue_cli` while preserving the `--repository-root` alias exercised by `--materialize-record` tests. Note `no_nve/metadata.py` is a runtime live-lookup module (not a maintainer role) and must keep clean relative imports without crossing the import wall.
   - **`pl_imgw`:**
     - Move `src/rivretrieve/_internal/private_source_verification.py` → `src/rivretrieve/_internal/providers/pl_imgw/private_source_verification.py` (consolidating `"pl_imgw"` literals onto `PROVIDER_ID` from `.plugin`), update imports in `pl_imgw/origins.py`, `pl_imgw/generate_catalogue.py`, and `tests/test_pl_imgw_acquisition_provenance.py`, and add `"private_source_verification.py"` to `MAINTAINER_ROLES` in `tests/test_provider_architecture_contracts.py`.
     - In `pl_imgw/catalogue_build.py`:
       - `_prepare_inputs` reads `native_table` (enforcing `NATIVE_TABLE_SHA256` and `NATIVE_TABLE_BYTE_SIZE`) and, when `(evidence_root / WORKBOOK_CONSUMER_PATH).is_file()`, reads `elevations = read_workbook_elevations(evidence_root / WORKBOOK_CONSUMER_PATH)` into `PreparedCatalogueInputs.extra` (so origin-gate tests in `test_catalogue_origin_certification.py` that only stage `native.parquet` pass without requiring the workbook).
       - `_verify_inputs_for_publish` strictly requires both `tests/test_data/pl_imgw_terms_regulations.html` (verified via `verify_acquisition_provenance_statements(prepared.provenance, {"pl_imgw_terms_regulations": terms_bytes})`) and verified workbook elevations from `evidence_root / WORKBOOK_CONSUMER_PATH` (raising `FatalContractError` if absent or mismatched).
       - `_build` calls `build_catalogue(prepared.native_table, origins["stations"])`; when `elevations` is present, it computes `station_metadata, metadata_field_catalog = build_station_metadata(prepared.native_table, generated.stations, elevations)` and populates them on `BuiltCatalogue`. (`publish_catalogue_dir` already rejects `station_metadata=None` for `pl_imgw` because `Vertical reference system` is outside `native_table`, providing defense in depth.)
       - Declare `metadata_implementation=(f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py", "build_station_metadata")`, `source_config_loader=lambda: source_config`, and `source_describer=describe_catalogue`.
     - Remove `"pl_imgw"` from `custom_metadata_impls` in `tests/_provenance.py`.
     - In `pl_imgw/generate_catalogue.py:main()`, retain `--verify-forwarded-grdc-email` / `--private-verification-out` / `--private-statement-text`, `--fixture`/`--roster`/`--native-out`, and the explicit `--terms-recording` / `--grdc-workbook` / `--private-verification-record` canonical generation flags exercised by `tests/test_pl_imgw_acquisition_provenance.py` and `tests/test_pl_imgw_generate_catalogue.py`, while certification rebuild in `test_catalogue_origin_certification.py` runs `run_catalogue_cli(CATALOGUE_PLUGIN, ...)` with `--evidence-root`.
   - **`uk_nrfa`:** Wire `source_describer=describe_catalogue`, `_verify_inputs_for_publish` calling `verify_provenance_recordings`, and `BuiltCatalogue(..., provider_json_bytes=(json.dumps(generated.provider_info, sort_keys=True) + "\n").encode("utf-8"))`.

5. **Legacy switchboard removal & test updates:**
   - Remove the 5 providers from legacy dispatch branches/dicts in:
     - `tests/test_catalogue_origin_certification.py` (`_build_declarations`, `test_native_composition_root_rebuilds_committed_artifacts_without_network` parametrize list, and legacy CLI argv blocks including the `pl_imgw` `--terms-recording`/`--grdc-workbook` branch)
     - `tests/_provenance.py` (`custom_metadata_impls` entry for `"pl_imgw"`)
     - `docs/scripts/coverage_map.py` (`_LEGACY_PROVIDER_COUNTRY` entries for all 5)
     - *(None of the 5 have legacy entries in `tests/conftest.py`, `tests/test_catalogue_descriptor.py`, `tests/test_packaging_carries_catalogues.py`, or `tests/test_station_metadata_areas.py`.)*
   - Update all 19 test files that import `<pid>.declaration` (to use `plugin` / `PLUGIN` / `load_native_plugin`, keeping `tests/test_provider_service_policies.py` clean for concurrent `#1641`/`#1642` edits). Note that `tests/test_mapped_provider_fidelity.py` is in `_SCOPED_MULTI_PROVIDER_INTERNAL_IMPORT_FILES` (`tests/test_provider_architecture_contracts.py:347`) with line 145 as its only static `rivretrieve._internal.providers.<pid>` import: either import `PLUGIN` from `cz_chmi.plugin` or update `_SCOPED_MULTI_PROVIDER_INTERNAL_IMPORT_FILES` if switching to `load_native_plugin`.
   - In `tests/test_provider_plugin_contract.py`, extend the migrated-plugin subset assertion (`<= set(migrated_ids)`) to include all 5 providers (avoiding a brittle exact-count assertion that would conflict with `#1641`/`#1642`).
   - In `tests/test_catalogue_build_plugin.py`, add logic-only mock-archive CLI round-trip tests exercising all 5 migrated plugins (`ca_eccc`, `cz_chmi`, `no_nve`, `pl_imgw` with workbook metadata + terms verification + missing-workbook refusal, and `uk_nrfa` with byte-exact non-compact `provider.json` + `BuiltCatalogue.provider_json_bytes` contract coverage).

## Repository facts established during audit

### Provider-by-provider matrix

All 5 providers have `uses_input_receipt=False`, `selection_path=None`, `native_only=None`, `extra_packaged_files=()`, `native_descriptor_scope=f"src/rivretrieve/_internal/providers/{pid}/catalogue/native.parquet"`, and standard `generate_catalogue.py:write_catalogue`, `generate_catalogue.py:build_catalogue`, `origins.py:build_acquisition_provenance`, and `origins.py:STATION_METADATA_FIELDS` code references.

| Provider | Country | Kind | Credentials | `parse_group` | Series / Source Descriptions | `TRANSFORMATION_IMPLEMENTATIONS` | Custom `station_metadata` | `verify_inputs_for_publish` |
|---|---|---|---|---|---|---|---|---|
| `ca_eccc` | `CAN` | `BulkStore` | None | N/A | `source_config` + `source_describer=describe_catalogue` | Yes (`bulk.py:_unpivot_month`) | No | `verify_provenance_recordings` |
| `cz_chmi` | `CZE` | `LiveStages` | None | Yes | `source_config` + `SERIES_MAPPINGS` | Yes (`conversion.py:convert`) | No | `verify_provenance_recordings` |
| `no_nve` | `NOR` | `LiveStages` | `NVE_API_KEY` (`X-API-Key`) | Yes (`parse_batch_group`) | `BuiltCatalogue.source_descriptions` (from `catalogue_series.describe_catalogue`) + `source_config` | No | No | `verify_provenance_statement_recordings` |
| `pl_imgw` | `POL` | `BulkStore` | None | N/A | `source_config` + `source_describer=describe_catalogue` | No | Yes (`station_metadata.py:build_station_metadata`) | `verify_acquisition_provenance_statements` (`pl_imgw_terms_regulations`) + workbook check |
| `uk_nrfa` | `GBR` | `LiveStages` | None | No | `source_describer=describe_catalogue` | No | No | `verify_provenance_recordings` |

### Exact `EvidenceScopes.certification_scopes` (preserving current `--evidence-plan` consumer scopes)

- `ca_eccc`: `("maintenance/catalogue/ca_eccc/station_metadata.json", "src/rivretrieve/_internal/providers/ca_eccc/catalogue/native.parquet", "tests/test_data/ca_eccc_terms_citation.html", "tests/test_data/ca_eccc_terms_licence.html")` *(expands via `_catalogue_recording_paths` to the exact 10 existing scopes including the 6 `station_metadata/sources/ca_eccc/*` files)*
- `cz_chmi`: `("maintenance/catalogue/cz_chmi/station_metadata.json", "src/rivretrieve/_internal/providers/cz_chmi/catalogue/native.parquet", "tests/test_data/cz_chmi_terms_licence.html", "tests/test_data/cz_meta2.json")` *(exact 4 scopes)*
- `no_nve`: `("maintenance/catalogue/no_nve/station_metadata.json", "src/rivretrieve/_internal/providers/no_nve/catalogue/native.parquet")` *(expands via `_catalogue_recording_paths` to the exact 6 existing scopes)*
- `pl_imgw`: `("maintenance/catalogue/pl_imgw/station_metadata.json", "src/rivretrieve/_internal/providers/pl_imgw/catalogue/native.parquet", "tests/test_data/pl_imgw_annual", "tests/test_data/pl_imgw_terms_regulations.html", "maintenance/catalogue/station_metadata/sources/pl_imgw/grdc-workbook/Metadata_GRDC_30.10.2025.xlsx")` *(exact 5 scopes; `tests/test_data/pl_imgw_annual` stays collapsed)*
- `uk_nrfa`: `("src/rivretrieve/_internal/providers/uk_nrfa/catalogue/native.parquet", "maintenance/catalogue/uk_nrfa/inputs", "maintenance/catalogue/uk_nrfa/inputs/crs-clarification.eml", "maintenance/catalogue/uk_nrfa/series-identity", "maintenance/catalogue/uk_nrfa/station_metadata.json")` *(exact 5 scopes; `inputs` and `series-identity` stay collapsed)*

### Test files referencing `<pid>.declaration` (19 files to update)

- `tests/store/test_ca_eccc_download_safety.py:14`
- `tests/store/test_pl_imgw_multi_artifact.py:791`
- `tests/store/test_pl_imgw_publication_public.py:23`
- `tests/test_ca_eccc_boundary_probe.py:18`
- `tests/test_cz_chmi_boundary_probe.py:12`
- `tests/test_cz_chmi_observations.py:25`
- `tests/test_cz_chmi_request_planning.py:30`
- `tests/test_mapped_provider_fidelity.py:145` (`cz_chmi`)
- `tests/test_no_nve_request_planning.py:25`
- `tests/test_pl_imgw_acquisition_provenance.py:13,27,39` (also updates moved `private_source_verification` import)
- `tests/test_pl_imgw_annual.py:50`
- `tests/test_pl_imgw_boundary_probe.py:12,136`
- `tests/test_pl_imgw_retired_store.py:16`
- `tests/test_provider_service_policies.py:44` (`no_nve`)
- `tests/test_shared_source_request_planning.py:3371-3372` (`cz_chmi`, `no_nve`)
- `tests/test_uk_nrfa_boundary_probe.py:23`
- `tests/test_uk_nrfa_public.py:16` (`from ...uk_nrfa import declaration as nrfa_declaration`)
- `tests/test_uk_nrfa_retrieval.py:127`
- `tests/test_verified_absence_annotations.py:23` (`pl_imgw`)

## Open to implementation

- Exact helper factoring between `pl_imgw/catalogue_build.py` and `pl_imgw/generate_catalogue.py` for workbook/terms checks.
- Whether the 5 new `catalogue_build.py` modules omit standard `build_code_reference` / `builder_declaration` / `origins_declaration` / `metadata_fields_declaration` tuples (relying on `None` defaults) or specify them explicitly (matching `lt_lhmt`).
- Exact minimal mock-archive fixture helpers in `tests/test_catalogue_build_plugin.py` for the 5 logic-only CLI round-trip tests.

## Externally observable evidence of success

1. **Native two-surface attachment for all 5 providers:** `discover_providers()` reports `ca_eccc`, `cz_chmi`, `no_nve`, `pl_imgw`, and `uk_nrfa` as `kind="plugin"`, `has_catalogue_plugin(pid)` is `True` for all 5, and no `declaration.py` remains in any of the 5 packages.
2. **Requested cleanups landed:** `src/rivretrieve/_internal/private_source_verification.py` no longer exists (moved to `src/rivretrieve/_internal/providers/pl_imgw/private_source_verification.py` and guarded by `MAINTAINER_ROLES`), `DAILY_MEAN_URL` is removed from `ca_eccc/generate_catalogue.py`, and `docs/maintenance/provider-ports.md:533` links to `ca_eccc/plugin.py`.
3. **Self-containment & import wall:** Zero absolute self-imports (`rivretrieve._internal.providers.<pid>`) and a single local `PROVIDER_ID` constant across all 5 packages; fresh-subprocess discovery/metadata calls never import heavy execution or maintainer modules for any migrated plugin; AST import-wall tests pass.
4. **Switchboard exit & consumer-scope parity:** None of the 5 providers remain in legacy fallback branches/dicts of `tests/test_catalogue_origin_certification.py`, `tests/_provenance.py`, or `docs/scripts/coverage_map.py`. `uv run pytest --collect-only --evidence-plan ...` confirms 100% identical consumer scopes across all 5 providers (with `no_nve` rebuild purpose normalized to `["governing"]`).
5. **Committed-catalogue validation & logic-only CLI round-trips:** All migrated plugins validate cleanly against their unchanged committed `catalogue/*` files (`build_catalogue_descriptor` + `historical_source_provenance`), and logic-only mock-archive CLI round-trip tests pass for all 5 providers (including `pl_imgw` workbook metadata + terms verification + missing-workbook refusal, `no_nve` pre-computed `source_descriptions`, and `uk_nrfa` byte-exact `provider_json_bytes`).
6. **Repository quality gates:** `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run pytest --logic-only`, and `uv run pytest --collect-only --evidence-plan ...` all pass cleanly, keeping `tests/typecheck/nominal_window_misuse.py` untouched.

## Material risks and limitations

- **Archive-backed certification unavailable locally:** `RivRetrieve/verification-evidence` is not checked out in this workspace, so genuine retained-evidence certification tests (running `tests/test_catalogue_origin_certification.py` without `--logic-only`) are blocked locally and must be reported as blocked rather than weakened or substituted. Mock-archive CLI round-trip tests and `--collect-only --evidence-plan` consumer-scope parity checks minimize risk before archive execution.
- **`no_nve` rebuild purpose normalization (`derived` → `governing`):** Consumer scopes remain 100% identical, and `no_nve` already verifies its terms recording alongside the full recording set like the other 42 providers; if `RivRetrieve/verification-evidence` ever filters `no_nve`'s rebuild test specifically by `derived` purpose rather than `governing`, archive verification will surface that immediately.
- **Parallel wave coordination with `#1641` and `#1642`:** The only shared-core edit is the 2-line additive `BuiltCatalogue.provider_json_bytes` field in `src/rivretrieve/_internal/catalogues/plugin.py` (orthogonal to `#1642`'s `station_metadata.py` work). Shared test/doc switchboards (`test_catalogue_origin_certification.py`, `_provenance.py`, `coverage_map.py`, `test_provider_plugin_contract.py`, `test_provider_service_policies.py`) touch disjoint provider entries and will rebase cleanly regardless of merge order.
