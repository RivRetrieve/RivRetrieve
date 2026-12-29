# Migrate Scoped-Metadata Providers (Wave 3) to Plugin Contracts

Associated issue: [RivRetrieve/RivRetrieve#1642](https://github.com/RivRetrieve/RivRetrieve/issues/1642) (Effort 6 of Program [RivRetrieve/RivRetrieve#1636](https://github.com/RivRetrieve/RivRetrieve/issues/1636)). Implementing this vision completes `#1642`; Program `#1636` continues in parallel with Wave 2 (`#1641`) and forward through Waves 4–5 (`#1643`–`#1644`), USGS cutover (`#1645`), and final shim/doc cleanup (`#1646`).

## Outcome and why it matters

Migrate all 8 `read_catalogue_sources` providers that carry a custom `station_metadata.py` (`ar_snih`, `at_ehyd`, `ch_foen`, `de_bayern`, `it_bolzano`, `it_piemonte`, `pe_senamhi`, `si_arso`) onto the `#1637` two-surface internal plugin architecture (`ProviderPlugin` in `plugin.py` + `CatalogueBuildPlugin` in `catalogue_build.py`), including declarative extra-packaged-file handling (`station_codes.json`) on `ar_snih`, `de_bayern`, and `it_piemonte`. Consolidate the repeated canonical-identity and native-scoping boilerplate across the 6 thin `station_metadata.py` wrappers into a single shared catalogue helper without altering committed `provenance.json` symbol references. Make every migrated provider package self-contained (1-string rename via a single `PROVIDER_ID` constant and relative intra-package imports) and remove all 8 providers from the 7 legacy certification, provenance, descriptor, packaging, metadata, and coverage-map switchboards.

`#1637` (`#1648`) established the two-surface contracts on 3 pilots (`lt_lhmt`, `dk_vanda`, `cl_dga`), `#1640` (`#1655`) migrated the 10 Batch A standard providers, and `#1641` is migrating the 11 Batch B standard providers in parallel. Wave 3 exercises the remaining `read_catalogue_sources` contract shapes—specifically custom `metadata_implementation`, dynamic `native_acquisition_ids_resolver` (`ch_foen`, `pe_senamhi`), multi-source `supporting_inputs_resolver` with per-page receipts (`ch_foen`), and `station_codes.json` alongside custom scoped metadata (`ar_snih`, `de_bayern`, `it_piemonte`)—without modifying `catalogues/plugin.py`, `catalogues/cli.py`, or `providers/plugin.py`.

## Scope and explicit exclusions

### In scope (8 providers)

All 8 Wave 3 providers are `LiveStages` providers with zero required or optional credentials, `uses_input_receipt=True`, custom `station_metadata.py` (`metadata_implementation` required), no `catalogue_series.py`, no `verify_metadata`, no `source_describer`, no `catalogue_claims`, and no `transformation_implementations`:

- `ar_snih` (`ARG`, `station_codes.json`, thin scoped `station_metadata.py` with `include_source_scopes=False`)
- `at_ehyd` (`AUT`, `parse_group`, thin scoped `station_metadata.py`, `selection_capture_supporting_inputs_resolver(..., require_receipt=True)`)
- `ch_foen` (`CHE`, `official_*` runtime modules, rich HTML/manifest `station_metadata.py:project_official_station_metadata`, `native_only=None`, dynamic `native_acquisition_ids_resolver`, multi-source `supporting_inputs_resolver`, `official_catalogue.json` private declaration)
- `de_bayern` (`DEU`, `parse_group`, `station_codes.json`, thin scoped `station_metadata.py`)
- `it_bolzano` (`ITA`, thin scoped `station_metadata.py`)
- `it_piemonte` (`ITA`, `parse_group`, `station_codes.json`, thin scoped `station_metadata.py`)
- `pe_senamhi` (`PER`, `parse_group`, `enrich_station_metadata` + `project_station_metadata`, dynamic `native_acquisition_ids_resolver`, `selection_capture_supporting_inputs_resolver(..., require_receipt=True)`)
- `si_arso` (`SVN`, `parse_group`, thin scoped `station_metadata.py`, `selection_capture_supporting_inputs_resolver(..., require_receipt=False)`)

Also in scope:
- Adding a shared canonical-identity validation and native-scoping helper to `src/rivretrieve/_internal/catalogues/station_metadata.py` and refactoring the 6 thin `station_metadata.py` wrappers (`ar_snih`, `at_ehyd`, `de_bayern`, `it_bolzano`, `it_piemonte`, `si_arso`) to use it, with dedicated unit tests.
- Removing all 8 providers from all 7 legacy test/doc switchboards (including `custom_metadata_impls` in `tests/_provenance.py`) and updating all 15 test files that directly reference `<pid>.declaration`.
- Extending migrated-plugin membership/count assertions in `tests/test_provider_plugin_contract.py` using subset/lower-bound checks (`<=` / `>=`) so parallel merges with `#1641` stay conflict-minimal, and adding logic-only mock-archive CLI round-trip tests in `tests/test_catalogue_build_plugin.py` covering the distinct Wave 3 shapes.

### Explicitly excluded

- Modifying `src/rivretrieve/_internal/catalogues/plugin.py`, `src/rivretrieve/_internal/catalogues/cli.py`, or `src/rivretrieve/_internal/providers/plugin.py` (every required plugin hook already exists on `main`, avoiding merge conflicts with concurrent `#1641` and Waves 4–5).
- Regenerating or mutating any committed `src/rivretrieve/_internal/providers/<pid>/catalogue/*` files.
- Migrating providers in Batch B (`#1641`), Waves 4–5 (`#1643`–`#1644`), or renaming `usgs_nwis` to `us_usgs` (`#1645`).
- Removing `_legacy_shim.py`, central legacy rosters, dead core modules, or updating `docs/maintenance/provider-ports.md` (`#1646`).

## Settled decisions and constraints

1. **Shared canonical-identity & native-scoping helper without breaking committed `provenance.json`:**
   - Extract the repeated ~20-line canonical-identity guard + required native-column check + semi-join + missing-station completeness check shared by `ar_snih`, `at_ehyd`, `de_bayern`, `it_bolzano`, `it_piemonte`, and `si_arso` into a single helper in `src/rivretrieve/_internal/catalogues/station_metadata.py` (which `#1641` does not modify). The helper validates that `stations` has a `String` `station_id` column, matching non-null `provider_id` when present, non-empty unique canonical identities, verifies declared required columns on `native.data`, semi-joins `native.data` to `stations` on the provider's native key column (`station_id`, `hzbnr`, or `sifra`), and raises `FatalContractError` if any canonical station is absent from `native`.
   - **Keep each provider's `station_metadata.py` module and `project_station_metadata` entry point** (and keep `ch_foen/station_metadata.py`'s 555-line HTML/manifest verifier and `project_official_station_metadata`, plus `pe_senamhi/station_metadata.py`'s `enrich_station_metadata` and `project_station_metadata` intact). Every one of the 8 committed `provenance.json` files records `src/rivretrieve/_internal/providers/<pid>/station_metadata.py:<fn>` in both `build_inputs.declarations` and `transformations[*].executable`, so `CATALOGUE_PLUGIN.metadata_implementation` must declare that exact `(repository_path, symbol)` tuple.
   - **Bonus latent fix on `de_bayern`:** `de_bayern` was previously omitted from `custom_metadata_impls` in `tests/_provenance.py` and currently fails `historical_source_provenance` on `main`. Declaring `metadata_implementation=(f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py", "project_station_metadata")` on `de_bayern`'s `CATALOGUE_PLUGIN` resolves that gap cleanly.

2. **Two-surface plugin attachment & self-containment (1-string rename):**
   - For each of the 8 providers, replace `declaration.py` with `plugin.py` exporting a single `PROVIDER_ID: Final[ProviderId] = ProviderId("<pid>")`, derived service IDs/policies, and `PLUGIN: Final[ProviderPlugin]` (declaring ISO-3 `countries` and lazy `LiveStages(stages_loader=...)`).
   - Add offline `catalogue_build.py` exporting `CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin]`. Every plugin must declare explicit `private_declarations` including both its selection declaration and `{f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json"}`, because `tests/_provenance.py` uses `dict(resolved_plugin.private_declarations)` verbatim.
   - Replace all absolute intra-package self-imports (`from rivretrieve._internal.providers.<pid>...`) with relative imports, and consolidate duplicated provider-ID string literals and local `PROVIDER_ID` / `_PROVIDER_ID` constants (in `annotations.py`, `config.py`, `fetch.py`, `generate_catalogue.py`, `origins.py`, `parse.py`, `series.py`, `station_metadata.py`, and `ch_foen/official_*.py`) onto `plugin.py`'s `PROVIDER_ID`.
   - Respect the runtime-vs-maintainer AST import wall in `tests/test_provider_architecture_contracts.py`: `plugin.py` and everything it transitively imports must never import `catalogue_build.py`, `origins.py`, `generate_catalogue.py`, `station_metadata.py`, `rivretrieve._internal.catalogue_origins`, or `rivretrieve._internal.catalogues.{plugin,cli,publication,inputs,native,schemas,descriptor}`. Keep `PROVIDER_ID` and service policies in `plugin.py` and import them downward from maintainer modules. (`rivretrieve._internal.catalogues.verified_json` is permitted at runtime.)
   - Retain `write_catalogue` (and `selected_supporting_inputs` where present) in `generate_catalogue.py` where committed `provenance.json` or unit tests reference them, and delegate `main(argv)` to `run_catalogue_cli(CATALOGUE_PLUGIN, argv)`. (For `it_piemonte`, `run_catalogue_cli` uses `allow_empty_existing=False` for `uses_input_receipt=True`, matching all other receipt-based providers; no existing test passes a pre-existing empty directory to `it_piemonte`'s `main()`.)

3. **Populating `BuiltCatalogue.station_metadata` and `metadata_field_catalog`:**
   - `publish_catalogue_plugin` (`src/rivretrieve/_internal/catalogues/plugin.py`) passes `metadata_implementation=validated.metadata_implementation if built.station_metadata is not None else None` and falls back to `build_station_metadata_v4` when `built.station_metadata is None`.
   - Therefore, every Wave 3 `catalogue_build.py:_build` **must** populate both `station_metadata` and `metadata_field_catalog` on `BuiltCatalogue`:
     - `ar_snih`, `it_bolzano`, `it_piemonte`: their `build_catalogue(...)` does not project metadata (historically `write_catalogue` called `project_station_metadata`), so `catalogue_build.py:_build` calls `project_station_metadata(prepared.native_table, generated.stations)` and sets both fields on `BuiltCatalogue`.
     - `at_ehyd`, `de_bayern`, `pe_senamhi`, `si_arso`: `build_catalogue(...)` already projects and returns `station_metadata` and `metadata_field_catalog`; `_build` forwards them onto `BuiltCatalogue`. (For `de_bayern`, `prepare_inputs` can also pass `sources.station_metadata` and `sources.metadata_field_catalog` through `PreparedCatalogueInputs` into `build_catalogue` to avoid redundant projection.)
     - `ch_foen`: `read_catalogue_sources(...)` computes `sources.station_metadata` and `sources.metadata_field_catalog`; `prepare_inputs` passes them on `PreparedCatalogueInputs`, and `_build` forwards them to `build_catalogue(...)` and onto `BuiltCatalogue`.

4. **Declarative `station_codes.json` handling (`ar_snih`, `de_bayern`, `it_piemonte`):**
   - **Offline build surface:** Declare `extra_packaged_files=("station_codes.json",)` on `CATALOGUE_PLUGIN` and return `extra_files={"station_codes.json": ...}` from `catalogue_build.py:_build`. On `ar_snih`, `build_catalogue(...)` already populates `generated.station_routing_json` (via `build_station_routing_json(native_table)`), so both `write_catalogue` and `catalogue_build.py:_build` forward `generated.station_routing_json`. On `de_bayern` (wrapping `build_station_codes`) and `it_piemonte`, factor a shared byte-serialization helper in `generate_catalogue.py` called by both `write_catalogue` and `catalogue_build.py:_build` so both paths emit byte-identical output.
   - **Runtime surface:**
     - `ar_snih`: move `_load_station_routing` and `_CATALOGUE_DIR` from `declaration.py` into `plugin.py` (still called lazily inside `_load_stages`, using `PROVIDER_ID` in labels/errors).
     - `it_piemonte`: move `_load_station_codes`, its validation helpers, and `_CATALOGUE_DIR` from `declaration.py` into `plugin.py` (still called lazily inside `_load_stages`, using `PROVIDER_ID` in labels/errors).
     - `de_bayern`: keep `load_station_codes` in `de_bayern/config.py` (where it already resides and is imported lazily inside `_load_stages` and tested directly via `config.load_station_codes`), replacing `"de_bayern"` literals with `PROVIDER_ID` and relative imports.

5. **Provider-specific provenance & `EvidenceScopes` invariants:**
   - **`ch_foen`:**
     - `private_declarations`: `{_SELECTION_PATH: f"declarations/{PROVIDER_ID}/official_catalogue.json", f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json"}` (note `official_catalogue.json`, not `catalogue.json`).
     - `native_only=None` (no `read_native_sources`).
     - `native_acquisition_ids_resolver`: returns `tuple(binding.acquisition_id for binding in provenance.fact_bindings if "source.station.native_identity" in binding.facts and binding.transformation is None)` (matching `tests/conftest.py`).
     - `supporting_inputs=CATALOGUE_SUPPORTING_INPUTS` plus a custom `supporting_inputs_resolver` that:
       1. When `"source.station.foen_reference_altitude_and_catchment"` is in `provenance.fact_universe`, binds per-page `receipt.json` paths under `STATION_PAGE_ROOT` for `ch_foen.foen_station_reference` evidence recordings (matching `origins.station_metadata_supporting_inputs(provenance)` without duplicating static `CATALOGUE_SUPPORTING_INPUTS` entries).
       2. Verifies `_SELECTION_PATH` against `receipt.declaration_inputs` via `verify_retained_input_files` (matching `selection_capture_supporting_inputs_resolver`), loads `selection`, and merges `selected_supporting_inputs(provenance, selection)` (which covers `[*selection["captures"], selection["prior_live"], *selection["prior_support"]]`).
     - `certification_scopes`: `("maintenance/catalogue/ch_foen/official", "maintenance/catalogue/station_metadata/sources/ch_foen", "maintenance/catalogue/ch_foen/station_metadata.json")` (exact existing 3-tuple; no separate `selection.json` entry).
     - `native_descriptor_scope`: `"maintenance/catalogue/ch_foen/official/native.parquet"` (explicitly asserted by `test_retained_catalogue_tests_select_bound_consumer_scopes` in `tests/test_catalogue_descriptor.py`).
   - **`pe_senamhi`:**
     - `native_acquisition_ids_resolver`: returns `tuple(binding.acquisition_id for binding in provenance.fact_bindings if "source.station.registry" in binding.facts and binding.transformation is None)` (matching `tests/conftest.py`).
     - `supporting_inputs_resolver=selection_capture_supporting_inputs_resolver(_SELECTION_PATH, require_receipt=True)`.
     - `native_descriptor_scope`: `"maintenance/catalogue/pe_senamhi/official"`.
   - **`at_ehyd`:**
     - `supporting_inputs_resolver=selection_capture_supporting_inputs_resolver(_SELECTION_PATH, require_receipt=True)`.
     - `native_descriptor_scope`: `"maintenance/catalogue/at_ehyd/official"`.
   - **`si_arso`:**
     - `supporting_inputs_resolver=selection_capture_supporting_inputs_resolver(_SELECTION_PATH, require_receipt=False)`.
     - `native_descriptor_scope`: `"maintenance/catalogue/si_arso/official/native.parquet"`.
   - **`ar_snih`, `de_bayern`, `it_bolzano`, `it_piemonte`:**
     - `native_descriptor_scope`: `f"maintenance/catalogue/{PROVIDER_ID}/official/native.parquet"` (matching `tests/test_catalogue_descriptor.py`, and narrowing `de_bayern`, `it_bolzano`, and `it_piemonte` in `tests/test_station_metadata_areas.py` from `.../official` to the already archive-bound `native.parquet` consumer path, consistent with Batches A and B).

6. **Legacy switchboard removal & test updates:**
   - Remove all 8 providers from legacy dispatch branches, fallback dicts, and parametrized legacy-adapter lists in all 7 switchboards:
     - `tests/test_catalogue_origin_certification.py` (`_adapter` including `ch_foen` `station_metadata` extra, `test_selected_source_adapter_passes_explicit_source_selection`, `_build_declarations`, `_adapter_input_mark`, `adapter` fixture, and `test_native_composition_root_rebuilds_committed_artifacts_without_network`—including its `@pytest.mark.parametrize` list, legacy CLI argv blocks, and legacy `station_codes.json` sets around lines 2251 and 2282 for `ar_snih`, `de_bayern`, `it_piemonte`; keep non-switchboard origin/CRS/pyproj assertions intact)
     - `tests/conftest.py` (`station_metadata_supporting_inputs` for `ch_foen`, `native_acquisitions` for `ch_foen` and `pe_senamhi`, and `selected_supporting_inputs` fallback set for `at_ehyd`, `ch_foen`, `pe_senamhi`, `si_arso`)
     - `tests/_provenance.py` (`private_declarations` fallback dict for all 8 and `custom_metadata_impls` for `ar_snih`, `at_ehyd`, `ch_foen`, `it_bolzano`, `it_piemonte`, `pe_senamhi`, `si_arso`)
     - `tests/test_catalogue_descriptor.py` (`_extra_packaged_files` for `ar_snih`, `de_bayern`, `it_piemonte`, and `_LEGACY_NATIVE_DESCRIPTOR_SCOPES` for all 8)
     - `tests/test_packaging_carries_catalogues.py` (`_expected_extra_packaged_files` legacy `station_codes.json` set for `ar_snih`, `de_bayern`, `it_piemonte`)
     - `tests/test_station_metadata_areas.py` (`_LEGACY_NATIVE_AREA_SCOPES`)
     - `docs/scripts/coverage_map.py` (`_LEGACY_PROVIDER_COUNTRY`)
   - Update all 15 test files that reference `<pid>.declaration` to use `plugin` / `PLUGIN` / `load_native_plugin`.
   - In `tests/test_provider_plugin_contract.py`, assert that the 8 Wave 3 provider IDs are included in `discover_providers()` with `kind="plugin"` using subset/lower-bound checks (`<=` / `>=`) so parallel merges with `#1641` do not fight over a hardcoded total count.
   - In `tests/test_catalogue_build_plugin.py` (where `test_migrated_catalogue_plugins_validate_against_committed_catalogues` auto-discovers all migrated plugins), add logic-only mock-archive CLI round-trip tests covering the distinct Wave 3 shapes:
     - Thin scoped `station_metadata.py` + declarative `station_codes.json` (e.g., `ar_snih` or `de_bayern`),
     - Dynamic `native_acquisition_ids_resolver` + `selection_capture_supporting_inputs_resolver` (`pe_senamhi` or `at_ehyd`), and
     - `ch_foen` multi-source `station_metadata` + per-page/prior `supporting_inputs_resolver` + `official_catalogue.json` private declaration.
   - Add unit tests for the new shared canonical-identity & native-scoping helper in `src/rivretrieve/_internal/catalogues/station_metadata.py`.

## Repository facts established during audit

### Provider-by-provider matrix

All 8 providers are `LiveStages`, declare zero credentials, set `uses_input_receipt=True`, declare `station_metadata_notice=STATION_METADATA_NOTICE`, and use standard `generate_catalogue.py:write_catalogue`, `generate_catalogue.py:build_catalogue`, `origins.py:build_acquisition_provenance`, and `origins.py:STATION_METADATA_FIELDS` code references.

| Provider | Country | `parse_group` | `extra_packaged_files` | `native_only` | `native_acquisition_ids` | `supporting_inputs_resolver` | `build_catalogue` inputs | `metadata_implementation` (`station_metadata.py:<fn>`) | `native_descriptor_scope` |
|---|---|---|---|---|---|---|---|---|---|
| `ar_snih` | `ARG` | No | `("station_codes.json",)` | Yes | Static | None | `checked_on`, `provenance` | `project_station_metadata` | `.../official/native.parquet` |
| `at_ehyd` | `AUT` | Yes | `()` | Yes | Static | `selection_capture_supporting_inputs_resolver(..., require_receipt=True)` | `associations`, `checked_on`, `provenance` | `project_station_metadata` | `.../official` |
| `ch_foen` | `CHE` | No (`official_*`) | `()` | `None` | Dynamic (`source.station.native_identity`) | Static `CATALOGUE_SUPPORTING_INPUTS` + per-page receipts + `selected_supporting_inputs` | `associations`, `checked_on`, `provenance`, `station_metadata`, `metadata_field_catalog` | `project_official_station_metadata` | `.../official/native.parquet` |
| `de_bayern` | `DEU` | Yes | `("station_codes.json",)` | Yes | Static | None | `checked_on`, `provenance`, `station_metadata`, `metadata_field_catalog` | `project_station_metadata` | `.../official/native.parquet` |
| `it_bolzano` | `ITA` | No | `()` | Yes | Static | None | `checked_on`, `provenance` | `project_station_metadata` | `.../official/native.parquet` |
| `it_piemonte` | `ITA` | Yes | `("station_codes.json",)` | Yes | Static | None | `associations`, `checked_on`, `provenance` | `project_station_metadata` | `.../official/native.parquet` |
| `pe_senamhi` | `PER` | Yes | `()` | Yes | Dynamic (`source.station.registry`) | `selection_capture_supporting_inputs_resolver(..., require_receipt=True)` | `associations`, `checked_on`, `provenance` | `project_station_metadata` | `.../official` |
| `si_arso` | `SVN` | Yes | `()` | Yes | Static | `selection_capture_supporting_inputs_resolver(..., require_receipt=False)` | `associations`, `checked_on`, `provenance` | `project_station_metadata` | `.../official/native.parquet` |

*(In `native_descriptor_scope`, `...` abbreviates `maintenance/catalogue/<pid>`.)*

### Certification scopes (`EvidenceScopes.certification_scopes`)
- `ch_foen`: `("maintenance/catalogue/ch_foen/official", "maintenance/catalogue/station_metadata/sources/ch_foen", "maintenance/catalogue/ch_foen/station_metadata.json")`.
- `ar_snih`, `at_ehyd`, `de_bayern`, `it_bolzano`, `it_piemonte`, `pe_senamhi`, `si_arso`: `(f"maintenance/catalogue/{pid}/official", f"maintenance/catalogue/{pid}/official/selection.json", f"maintenance/catalogue/{pid}/station_metadata.json")`.

### Thin `station_metadata.py` modules to consolidate (6 of 8)
- `ar_snih` (native key `station_id`, required `("station_id",)`, `include_source_scopes=False`)
- `at_ehyd` (native key `hzbnr`, required `("hzbnr", "in_owf", "in_pegel_aktuell")`, `include_source_scopes=True`)
- `de_bayern` (native key `station_id`, required `("station_id", "stammdaten_source")`, `include_source_scopes=True`)
- `it_bolzano` (native key `station_id`, required `("station_id", "source_register")`, `include_source_scopes=True`)
- `it_piemonte` (native key `station_id`, required `("station_id", "source_registry", "flora_comune")`, `include_source_scopes=True`)
- `si_arso` (native key `sifra`, required `("sifra", "in_spisek", "in_q_stats")`, `include_source_scopes=True`)

(`pe_senamhi/station_metadata.py` already delegates directly to `merge_scoped_station_metadata` alongside `enrich_station_metadata`, and `ch_foen/station_metadata.py` implements HTML directory/page/live-unit parsers and retained-evidence receipt verification.)

### Test files referencing `<pid>.declaration` (15 files to update)
- `tests/test_ar_snih_provider.py:32,118` (including `_load_station_routing` and subprocess lazy-import check)
- `tests/test_at_ehyd_discovery.py:8`
- `tests/test_at_ehyd_retrieval.py:38`
- `tests/test_ch_foen_catalogue_access.py:8,14` (note: `ProviderPlugin` omits `public_archive_access`, so remove or adapt line 14's `declaration.public_archive_access is None` check)
- `tests/test_control_providers_request_planning.py:16,21` (`at_ehyd`, `pe_senamhi`)
- `tests/test_de_bayern_catalogue.py:21,626`
- `tests/test_de_bayern_public.py:15`
- `tests/test_de_bayern_retrieval.py:19,279-288,851`
- `tests/test_it_bolzano_provider.py:18,55`
- `tests/test_it_piemonte.py:131,134` (subprocess `sys.modules` lazy-import check)
- `tests/test_pe_senamhi_config.py:42`
- `tests/test_pe_senamhi_discovery.py:7`
- `tests/test_provider_service_policies.py:47,235-236` (`si_arso`)
- `tests/test_shared_product_decoding.py:931,1251,1619,1729` (`at_ehyd`, `pe_senamhi`)
- `tests/test_si_arso_retrieval.py:366,815`

## Open to implementation

- Exact name and signature ergonomics of the shared canonical-identity & native-scoping helper in `src/rivretrieve/_internal/catalogues/station_metadata.py` (e.g., `scope_native_station_metadata`).
- Exact helper names for the shared `station_codes.json` byte-serialization helpers in `de_bayern/generate_catalogue.py` and `it_piemonte/generate_catalogue.py`.
- Whether the 8 `catalogue_build.py` modules omit standard `build_code_reference` / `builder_declaration` / `origins_declaration` / `metadata_fields_declaration` tuples (relying on `None` defaults) or specify them explicitly.
- Exact minimal mock-archive fixture details for the Wave 3 logic-only CLI round-trip tests in `tests/test_catalogue_build_plugin.py`.

## Externally observable evidence of success

1. **Native two-surface attachment for all 8 providers:** `discover_providers()` reports all 8 Wave 3 providers as `kind="plugin"`, `has_catalogue_plugin(pid)` is `True` for all 8, and no `declaration.py` remains in any of the 8 packages.
2. **Consolidated canonical-identity & native-scoping helper:** The 6 thin `station_metadata.py` modules delegate canonical-identity validation and native-table scoping to the shared helper in `src/rivretrieve/_internal/catalogues/station_metadata.py` while keeping their `project_station_metadata` entry points and passing all provider metadata tests and new helper unit tests.
3. **Declarative `station_codes.json`:** `ar_snih`, `de_bayern`, and `it_piemonte` declare `extra_packaged_files=("station_codes.json",)` on `CATALOGUE_PLUGIN`, emit `extra_files={"station_codes.json": ...}` from `_build`, validate against their unchanged committed `catalogue/*` + `croissant.json` descriptors, and load `station_codes.json` lazily at runtime.
4. **Self-containment & import wall:** Zero absolute self-imports (`rivretrieve._internal.providers.<pid>`) and a single local `PROVIDER_ID` constant across all 8 packages; fresh-subprocess discovery/metadata calls never import heavy execution or maintainer modules for any migrated plugin; AST import-wall tests pass.
5. **Switchboard exit:** None of the 8 providers remain in legacy fallback branches/dicts of `tests/test_catalogue_origin_certification.py`, `tests/conftest.py`, `tests/_provenance.py` (including `custom_metadata_impls`), `tests/test_catalogue_descriptor.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_station_metadata_areas.py`, or `docs/scripts/coverage_map.py`.
6. **Committed-catalogue validation & logic-only CLI round-trips:** All migrated plugins—including all 8 Wave 3 providers (with `de_bayern` now passing `historical_source_provenance` cleanly)—validate against their unchanged committed `catalogue/*` files (`build_catalogue_descriptor` + `historical_source_provenance`), and logic-only mock-archive CLI round-trip tests pass covering thin scoped metadata + `station_codes.json`, dynamic `native_acquisition_ids_resolver` + capture supporting inputs, and `ch_foen`'s multi-source metadata/supporting-inputs resolver.
7. **Repository quality gates:** `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run pytest --logic-only`, and `uv run pytest --collect-only --evidence-plan <path> ...` (confirming exact consumer-scope parity on `test_native_composition_root_rebuilds_committed_artifacts_without_network` and `test_native_material_identity_matches_committed_provenance_and_bytes`, plus the documented narrowing of `de_bayern`/`it_bolzano`/`it_piemonte` in `test_projection_preserves_every_native_scalar` and `certification_scopes` adoption in `_adapter_input_mark`) all pass, while keeping `tests/typecheck/nominal_window_misuse.py` untouched.

## Material risks and limitations

- **Archive-backed certification unavailable locally:** `RivRetrieve/verification-evidence` is not checked out in this workspace, so genuine retained-evidence certification tests (running `tests/test_catalogue_origin_certification.py` without `--logic-only`) are blocked locally and must be reported as blocked rather than weakened or substituted. Committed-catalogue validation, logic-only mock-archive CLI round-trips, and `--collect-only --evidence-plan` consumer-scope parity checks reduce risk before archive execution.
- **Parallel wave coordination with `#1641` (Batch B):** Wave 3 makes zero edits to `catalogues/plugin.py`, `catalogues/cli.py`, or `providers/plugin.py`, and its sole shared helper addition in `catalogues/station_metadata.py` does not overlap with `#1641`. Both waves remove disjoint provider entries from the same 7 legacy switchboards and extend migrated-plugin assertions in `tests/test_provider_plugin_contract.py`; whichever PR merges second should rebase cleanly over the first.
