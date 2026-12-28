# Migrate Standard Providers (Batch A) to Plugin Contracts

Associated issue: [RivRetrieve/RivRetrieve#1640](https://github.com/RivRetrieve/RivRetrieve/issues/1640) (Effort 4 of Program [RivRetrieve/RivRetrieve#1636](https://github.com/RivRetrieve/RivRetrieve/issues/1636)). Implementing this vision completes `#1640`; Program `#1636` continues through Waves 2–5 (`#1641`–`#1644`), USGS cutover (`#1645`), and final shim/doc cleanup (`#1646`).

## Outcome and why it matters

Migrate the 10 remaining Batch A standard `read_catalogue_sources` providers onto the `#1637` two-surface internal plugin architecture (`ProviderPlugin` in `plugin.py` + `CatalogueBuildPlugin` in `catalogue_build.py`), make every migrated provider package self-contained (1-string rename via a single `PROVIDER_ID` constant and relative intra-package imports), remove all 10 from legacy certification, provenance, metadata, descriptor, and coverage-map switchboards, delete the dead `write_core_catalogue_files` helper in `de_pegelonline`, and fold back two small, strictly additive `CatalogueBuildPlugin` refinements surfaced by stress-testing the `#1637` contract across these 10 providers.

`#1637` (`#1648`) proved the new plugin and catalogue-build contracts on three pilots (`lt_lhmt`, `dk_vanda`, and `cl_dga`). Batch A is the first broad migration wave across 10 diverse providers—covering standard `selection.json` catalogues, capture-receipt supporting inputs, `parse_group` shared decoders, response-origin 1:N series (`es_aca`), a non-standard `catalogue.json` selection path (`au_bom`), a dual-mode refresh/publish CLI without `selection.json` (`de_pegelonline`), and a `BulkStore` provider (`es_cedex`). Landing this wave cleanly and addressing the two small contract gaps now unblocks and simplifies Waves 2–5 (`#1641`–`#1645`).

## Scope and explicit exclusions

### In scope (10 providers)

Note: `#1640` originally listed 11 providers including `cl_dga`; `#1637` (`#1648`) expanded its pilot set to include `cl_dga` (`BulkStore`), reducing Batch A to 10 providers (already reflected in Program `#1636`):

- **`LiveStages` (9 providers, all zero credentials):**
  - `ar_ina` (`ARG`)
  - `au_bom` (`AUS`, `parse_group`)
  - `be_wal` (`BEL`)
  - `bg_nimh` (`BGR`, `parse_group`)
  - `co_ideam` (`COL`)
  - `de_niwis` (`DEU`)
  - `de_pegelonline` (`DEU`)
  - `de_rlp` (`DEU`)
  - `es_aca` (`ESP`, `parse_group`, response-origin 1:N)
- **`BulkStore` (1 provider, zero credentials):**
  - `es_cedex` (`ESP`, `source_vintage=None` guard, `discovery.py` preserved)

Also in scope:
- Two strictly additive, backward-compatible core refinements in `src/rivretrieve/_internal/catalogues/` surfaced by this 10-provider stress test (detailed under Settled decisions below).
- Removing all 10 providers from legacy test/doc switchboards and updating test files that directly import `<pid>.declaration`.
- Removing dead `write_core_catalogue_files` in `de_pegelonline/generate_catalogue.py` and its sole unit test.
- Extending migrated-plugin contract/lazy-import/committed-catalogue verification and adding logic-only mock-archive CLI round-trip tests covering the distinct Batch A shapes.

### Explicitly excluded

- Regenerating or mutating any committed `src/rivretrieve/_internal/providers/<pid>/catalogue/*` files.
- Fixing the pre-existing `au_bom` `facts_id` mismatch (`catalogue_series.py:20` using `product_id` instead of `stable_id`, tracked by the strict xfail in `tests/test_catalogue_source_series.py:87-110`), which requires an archive-backed catalogue rebuild against `RivRetrieve/verification-evidence`.
- Migrating providers in Waves 2–5 (`#1641`–`#1644`) or renaming `usgs_nwis` to `us_usgs` (`#1645`).
- Removing the temporary `_legacy_shim.py` layer, central legacy rosters, dead core modules, or updating `docs/maintenance/provider-ports.md` (`#1646`).

## Settled decisions and constraints

1. **Two-surface plugin attachment & self-containment (1-string rename):**
   - For each of the 10 providers, replace `declaration.py` with `plugin.py` exporting a single `PROVIDER_ID: Final[ProviderId] = ProviderId("<pid>")`, derived service IDs/policies, and `PLUGIN: Final[ProviderPlugin]` (declaring ISO-3 `countries` and lazy `LiveStages(stages_loader=...)` or `BulkStore(config_loader=...)`).
   - Add offline `catalogue_build.py` exporting `CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin]`.
   - Replace all absolute intra-package self-imports (`from rivretrieve._internal.providers.<pid>...`) with relative imports, and consolidate repeated provider-ID string literals around `PROVIDER_ID` (following `dk_vanda`, `cl_dga`, and `lt_lhmt`).
   - Respect the runtime-vs-maintainer AST import wall in `tests/test_provider_architecture_contracts.py`: `plugin.py` and everything it transitively imports must never import `catalogue_build.py`, `catalogue_series.py`, `origins.py`, `generate_catalogue.py`, `rivretrieve._internal.catalogue_origins`, or `rivretrieve._internal.catalogues.{plugin,cli,publication,inputs,native,schemas,descriptor}`. Keep `PROVIDER_ID` and service policies in `plugin.py` and import them downward from maintainer modules.
   - Retain `write_catalogue` in `generate_catalogue.py` where committed `provenance.json` (`build_inputs.build`) or provider unit tests reference it, and delegate offline `main()` publication to `run_catalogue_cli(CATALOGUE_PLUGIN, argv)` (except `de_pegelonline`, which wraps `run_catalogue_cli` for its refresh-mode CLI flags as described below).

2. **Two strictly additive `#1637` core refinements (backward-compatible with parallel Waves 2–5):**
   - **Preserve `verify_metadata` on `CatalogueBuildPlugin` / `publish_catalogue_plugin`:** `ar_ina/generate_catalogue.py:522-547` passes `verify_metadata=_verify_source_descriptions` to `publish_catalogue_dir` (and `usgs_nwis` uses the exact same check). `CatalogueBuildPlugin` and `publish_catalogue_plugin` (`src/rivretrieve/_internal/catalogues/plugin.py`) currently omit `verify_metadata`, which would silently drop that Parquet round-trip check once `ar_ina`'s `main()` delegates to `run_catalogue_cli`. Add an optional `verify_metadata: Callable[[BuiltCatalogue, Mapping[str, bytes]], None] | None = None` hook (or equivalent) on `CatalogueBuildPlugin` and forward it through `publish_catalogue_plugin` to `publish_catalogue_dir` so `ar_ina`'s verification stays intact without weakening mandatory checks.
   - **Deduplicate selection-capture `supporting_inputs_resolver` boilerplate:** Six of the 10 Batch A providers (`ar_ina`, `co_ideam`, `de_niwis`, `de_rlp`, `es_aca`, `es_cedex`), plus pilot `cl_dga` and 6+ providers in Waves 2–4, repeat the exact same pattern: verify `selection_path` appears in `receipt.declaration_inputs`, read `selection["captures"]`, and call `selected_supporting_inputs_from_captures(provenance, selection["captures"], require_receipt=...)`. Add a small, strictly additive shared helper in `src/rivretrieve/_internal/catalogues/` (without breaking existing `supporting_inputs_resolver` signatures or parallel Waves 2–5) so Batch A and upcoming waves do not copy-paste identical closures. Keep existing `selected_supporting_inputs` exports in `generate_catalogue.py` intact where provider unit tests (e.g., `tests/test_ar_ina_catalogue.py:721`, `tests/test_de_niwis_catalogue.py:629`) test them directly.

3. **Committed-catalogue immutability & provider-specific invariants:**
   - **`au_bom` (`facts_id` xfail & `catalogue.json` identity declaration):**
     - Pass `source_descriptions=generated.source_descriptions` on `BuiltCatalogue` and keep `au_bom/catalogue_series.py` intact (referenced in committed `provenance.json` `declarations` and `tests/test_au_bom_catalogue.py:117`). Do **not** switch to `source_describer=describe_catalogue` with `source_descriptions=None`, because `build_catalogue_metadata` would then run `content_identified_descriptions(...)`, rewriting `facts_id=product_id` to `stable_id(...)` and breaking rebuild parity with committed `au_bom/catalogue/{physical_facts,source_series}.parquet` (see the pre-existing strict xfail in `tests/test_catalogue_source_series.py:87-110`).
     - Declare `selection_path="maintenance/catalogue/au_bom/official/catalogue.json"`, identity `private_declarations={"maintenance/catalogue/au_bom/official/catalogue.json": "maintenance/catalogue/au_bom/official/catalogue.json", "maintenance/catalogue/au_bom/station_metadata.json": "declarations/au_bom/station_metadata.json"}`, and `native_only=None`.
   - **`de_pegelonline` (dual-mode CLI, no `selection.json`, dead helper removal):**
     - No `selection.json`, no `--native-only`, no `selected_supporting_inputs`. `build_catalogue` takes `acquisition_provenance=` (no `checked_on=`); absorb that inside `catalogue_build.py:_build`.
     - Retain a thin `argparse` wrapper in `de_pegelonline/generate_catalogue.py:main()` for its refresh mode (`--native-out` + `--retrieved-at` + `--fixture`/`--live`, matching `lt_lhmt/generate_catalogue.py:main()`), delegating `--out` offline publication to `run_catalogue_cli(CATALOGUE_PLUGIN, ...)`.
     - Update `_read_live_json` (`de_pegelonline/generate_catalogue.py:474`) to import `_PEGELONLINE_REST_POLICY` from `.plugin` instead of `.declaration`.
     - Delete dead `write_core_catalogue_files` (`de_pegelonline/generate_catalogue.py:488-502`) and its sole test `test_write_core_catalogue_files_reproduces_the_live_catalogue_from_committed_native` (`tests/test_de_pegelonline_live_catalogue_figures.py:142-153`).
     - Note: `run_catalogue_cli` uses `allow_empty_existing=False` for `uses_input_receipt=True` (stricter than `de_pegelonline`'s previous `allow_empty_existing=True`, consistent with all other receipt-based providers and all existing tests).
   - **`es_aca` (response-origin 1:N, `parse_group`, `STATION_CATALOGUE_ORIGINS` declaration):**
     - Keep `parse_group` on `_Stages`, pass `catalogue_source_descriptions()` via `BuiltCatalogue.source_descriptions`, and preserve `("src/rivretrieve/_internal/providers/es_aca/origins.py", "STATION_CATALOGUE_ORIGINS")` in `declaration_locations` so `tests/test_catalogue_evidence.py:748-817` (`historical_source_provenance`) keeps passing.
     - Update the subprocess module-presence check in `tests/test_es_aca_integration.py:115` from `rivretrieve._internal.providers.es_aca.declaration` to `rivretrieve._internal.providers.es_aca.plugin`.
   - **`EvidenceScopes.native_descriptor_scope` parity:**
     - `ar_ina`, `au_bom`: `"maintenance/catalogue/<pid>/official"` (matching both `tests/test_catalogue_descriptor.py` and `tests/test_station_metadata_areas.py`).
     - `be_wal`, `bg_nimh`, `co_ideam`, `de_niwis`, `de_pegelonline`, `de_rlp`, `es_aca`, `es_cedex`: `"maintenance/catalogue/<pid>/official/native.parquet"` (matching `tests/test_catalogue_descriptor.py:462-474`, including `co_ideam`'s explicit scope assertion at L548, and narrowing `be_wal`, `bg_nimh`, and `es_aca` in `tests/test_station_metadata_areas.py` to the already archive-bound `native.parquet` consumer path).

4. **Legacy switchboard removal and test updates:**
   - Remove all 10 providers from legacy dispatch branches, fallback dicts, and parametrized legacy-adapter lists in:
     - `tests/test_catalogue_origin_certification.py` (`_adapter`, `test_selected_source_adapter_passes_explicit_source_selection`, `_build_declarations`, `_adapter_input_mark`, `adapter` fixture, and `test_native_composition_root_rebuilds_committed_artifacts_without_network`—both its `@pytest.mark.parametrize` list, to avoid duplicating `*_plugin_rebuild_params()`, and its legacy `else:` / CLI argv switchboard blocks)
     - `tests/conftest.py` (`selected_supporting_inputs` fallback set for `ar_ina`, `co_ideam`, `de_niwis`, `de_rlp`, `es_aca`, `es_cedex`)
     - `tests/_provenance.py` (`private_declarations` fallback dict)
     - `tests/test_catalogue_descriptor.py` (`_LEGACY_NATIVE_DESCRIPTOR_SCOPES`)
     - `tests/test_station_metadata_areas.py` (`_LEGACY_NATIVE_AREA_SCOPES`)
     - `docs/scripts/coverage_map.py` (`_LEGACY_PROVIDER_COUNTRY`)
   - Update all 16 test files that reference `<pid>.declaration` to use `PLUGIN` / `load_native_plugin` (noting `tests/test_de_pegelonline_declaration.py:18` passes a custom `declaration_loader` to `load_manifest`, which expects `ProviderDeclaration` rather than `ProviderPlugin`, so update it to call `load_manifest(("de_pegelonline",))` / `validate_provider_plugin(PLUGIN)`).
   - Update `tests/test_catalogue_build_plugin.py` and `tests/test_provider_plugin_contract.py` so committed-catalogue validation, fresh-subprocess lazy-discovery import checks (covering all non-`plugin`/`__init__` provider modules such as `catalogue_series` and `discovery`), and `test_coverage_map_derives_pilot_and_multi_country_plugins` auto-discover migrated native plugins rather than hardcoding only the 3 pilots, and add logic-only mock-archive CLI round-trip tests covering the distinct Batch A shapes (`ar_ina` `verify_metadata` + supporting inputs, `au_bom` `catalogue.json` + `native_only=None`, `de_pegelonline` no-selection dual-mode CLI, `es_cedex` `BulkStore`).

## Repository facts established during audit

### Provider-by-provider matrix

All 10 providers ship only the 17 standard Format v4 catalogue files (`extra_packaged_files=()`), use standard native-table station metadata (`metadata_implementation=None`), have no `catalogue_claims` or `transformation_implementations`, set `uses_input_receipt=True`, and use the standard `generate_catalogue.py:write_catalogue`, `generate_catalogue.py:build_catalogue`, `origins.py:build_acquisition_provenance`, and `origins.py:STATION_METADATA_FIELDS` code references.

| Provider | Kind & Country | `selection_path` | `native_only` | Capture `supporting_inputs` (`require_receipt`) | `build_catalogue` extra args | `native_descriptor_scope` |
|---|---|---|---|---|---|---|
| `ar_ina` | `LiveStages`, `ARG` | `.../official/selection.json` | Yes | Yes (`True`) | `associations`, `checked_on`, `provenance`; `verify_metadata` | `.../official` |
| `au_bom` | `LiveStages` + `parse_group`, `AUS` | `.../official/catalogue.json` (identity private decl) | `None` | No | `associations`, `checked_on`, `provenance` | `.../official` |
| `be_wal` | `LiveStages`, `BEL` | `.../official/selection.json` | Yes | No | `associations`, `checked_on`, `provenance` | `.../official/native.parquet` |
| `bg_nimh` | `LiveStages` + `parse_group`, `BGR` | `.../official/selection.json` | Yes | No | `checked_on`, `provenance` | `.../official/native.parquet` |
| `co_ideam` | `LiveStages`, `COL` | `.../official/selection.json` | Yes | Yes (`True`) | `associations`, `checked_on`, `provenance` | `.../official/native.parquet` |
| `de_niwis` | `LiveStages`, `DEU` | `.../official/selection.json` | Yes | Yes (`True`) | `checked_on`, `provenance` | `.../official/native.parquet` |
| `de_pegelonline` | `LiveStages`, `DEU` | `None` | `None` | No | `acquisition_provenance`; refresh-mode `main()` | `.../official/native.parquet` |
| `de_rlp` | `LiveStages`, `DEU` | `.../official/selection.json` | Yes | Yes (`False`) | `checked_on`, `provenance` | `.../official/native.parquet` |
| `es_aca` | `LiveStages` + `parse_group`, `ESP` | `.../official/selection.json` | Yes | Yes (`True`) | `checked_on`, `provenance` | `.../official/native.parquet` |
| `es_cedex` | `BulkStore`, `ESP` | `.../official/selection.json` | Yes | Yes (`False`) | `checked_on`, `provenance` | `.../official/native.parquet` |

*(In `selection_path` and `native_descriptor_scope`, `...` abbreviates `maintenance/catalogue/<pid>`.)*

### Certification scopes (`EvidenceScopes.certification_scopes`)
- `ar_ina`, `be_wal`, `bg_nimh`, `co_ideam`, `de_niwis`, `de_rlp`, `es_aca`, `es_cedex`: `(f"maintenance/catalogue/{pid}/official", f"maintenance/catalogue/{pid}/official/selection.json", f"maintenance/catalogue/{pid}/station_metadata.json")`.
- `au_bom`: `("maintenance/catalogue/au_bom/official", "maintenance/catalogue/au_bom/official/catalogue.json", "maintenance/catalogue/au_bom/station_metadata.json")`.
- `de_pegelonline`: `("maintenance/catalogue/de_pegelonline/official", "maintenance/catalogue/de_pegelonline/station_metadata.json")`.

### Test files referencing `<pid>.declaration` (16 files to update)
- `tests/test_ar_ina_boundary_probe.py:16`
- `tests/test_ar_ina_retrieval.py:43`
- `tests/test_provider_service_policies.py:40` (`ar_ina`)
- `tests/test_au_bom_discovery.py:11`
- `tests/test_au_bom_request_planning.py:19`
- `tests/test_au_bom_retrieval.py:36`
- `tests/test_bg_nimh_provider.py:34`
- `tests/test_co_ideam_discovery.py:8`
- `tests/test_co_ideam_recorded_public.py:19`
- `tests/test_co_ideam_retrieval.py:38`
- `tests/test_de_niwis_fetch.py:40`
- `tests/test_de_pegelonline_declaration.py:6`
- `tests/test_de_rlp_public.py:15`
- `tests/test_de_rlp_retrieval.py:556`
- `tests/test_es_aca_integration.py:115` (subprocess `sys.modules` assertion)
- `tests/test_es_cedex_catalogue.py:482`

## Open to implementation

- Exact naming and placement of the shared selection-capture `supporting_inputs` helper (in `catalogues/inputs.py` vs. `catalogues/plugin.py`, and whether `cl_dga/catalogue_build.py` also adopts it now).
- Whether the 10 new `catalogue_build.py` modules omit standard `build_code_reference` / `builder_declaration` / `origins_declaration` / `metadata_fields_declaration` tuples (relying on `None` defaults) or specify them explicitly.
- Whether to also remove small unused local constants noticed during audit (`au_bom/generate_catalogue.py:STATION_LIST_KINDS`, `bg_nimh/generate_catalogue.py:STAMPED_STATION_SCHEMA`) after verifying zero test callers.

## Externally observable evidence of success

1. **Native two-surface attachment for all 10 providers:** `discover_providers()` reports all 10 Batch A providers (plus the 3 `#1637` pilots = 13 total) as `kind="plugin"`, `has_catalogue_plugin(pid)` is `True` for all 10, no `declaration.py` remains in any of the 10 packages, and `de_pegelonline/generate_catalogue.py` no longer defines `write_core_catalogue_files`.
2. **Self-containment & import wall:** Zero absolute self-imports (`rivretrieve._internal.providers.<pid>`) and single local `PROVIDER_ID` constant across all 10 packages; fresh-subprocess discovery/metadata calls never import heavy execution or maintainer modules for any migrated plugin; AST import-wall tests pass.
3. **Switchboard exit:** None of the 10 providers remain in legacy fallback branches/dicts of `tests/test_catalogue_origin_certification.py`, `tests/conftest.py`, `tests/_provenance.py`, `tests/test_catalogue_descriptor.py`, `tests/test_station_metadata_areas.py`, or `docs/scripts/coverage_map.py`.
4. **Committed-catalogue validation & logic-only CLI round-trips:** All migrated plugins validate against their unchanged committed `catalogue/*` files (`build_catalogue_descriptor` + `historical_source_provenance`), and logic-only mock-archive CLI round-trip tests pass for `ar_ina` (exercising `verify_metadata` failure & success plus capture supporting inputs), `au_bom` (`catalogue.json` + `native_only=None` + preserved `source_descriptions`), `de_pegelonline` (no-selection offline publish + refresh-mode CLI), and `es_cedex` (`BulkStore` + `selection.json` + `require_receipt=False`).
5. **Repository quality gates:** `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run pytest --logic-only`, and `uv run pytest --collect-only --evidence-plan ...` (verifying expected consumer-scope alignment: exact parity on `test_native_composition_root_rebuilds_committed_artifacts_without_network` and `test_native_material_identity_matches_committed_provenance_and_bytes`, plus the documented narrowing of `be_wal`/`bg_nimh`/`es_aca` in `test_projection_preserves_every_native_scalar` and `certification_scopes` adoption in `_adapter_input_mark`) all pass, while keeping `tests/typecheck/nominal_window_misuse.py` untouched.

## Material risks and limitations

- **Archive-backed certification unavailable locally:** `RivRetrieve/verification-evidence` is not checked out in this workspace, so genuine retained-evidence certification tests (running `tests/test_catalogue_origin_certification.py` without `--logic-only`) are blocked locally and must be reported as blocked rather than weakened or substituted. Mock-archive CLI round-trip tests and `--collect-only --evidence-plan` consumer-scope parity checks reduce risk before archive execution.
- **Parallel wave compatibility:** Because `#1640` can run in parallel with Waves 2–5 (`#1641`–`#1644`), the two core refinements (`verify_metadata` and the selection-capture supporting-inputs helper) must remain strictly additive and backward-compatible so concurrent wave PRs experience zero breakage.
