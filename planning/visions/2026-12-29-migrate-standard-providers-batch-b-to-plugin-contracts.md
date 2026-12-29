# Migrate Standard Providers (Batch B) to Plugin Contracts

Associated issue: [RivRetrieve/RivRetrieve#1641](https://github.com/RivRetrieve/RivRetrieve/issues/1641) (Effort 5 of Program [RivRetrieve/RivRetrieve#1636](https://github.com/RivRetrieve/RivRetrieve/issues/1636)). Implementing this vision completes `#1641`; Program `#1636` continues through Waves 3–5 (`#1642`–`#1644`), USGS cutover (`#1645`), and final shim/doc cleanup (`#1646`).

## Outcome and why it matters

Migrate all 11 remaining standard `read_catalogue_sources` providers without custom `station_metadata.py` onto the `#1637` two-surface internal plugin architecture (`ProviderPlugin` in `plugin.py` + `CatalogueBuildPlugin` in `catalogue_build.py`), including declarative extra-packaged-file handling (`station_codes.json`) for the three providers that ship it (`ee_est`, `is_imo`, `it_arpae`). Make every migrated provider package self-contained (1-string rename via a single `PROVIDER_ID` constant and relative intra-package imports), remove all 11 from legacy certification, packaging, provenance, metadata, descriptor, and coverage-map switchboards, and remove the dead helpers `parse_tijdstip_offset` and `is_missing_observation_value` in `nl_rws/series.py`.

`#1637` (`#1648`) proved the plugin and catalogue-build contracts on three pilots (`lt_lhmt`, `dk_vanda`, `cl_dga`), and `#1640` (`#1655`) migrated the 10 Batch A standard providers and added `selection_capture_supporting_inputs_resolver` to `src/rivretrieve/_internal/catalogues/plugin.py`. Batch B exercises the remaining standard-provider shapes—most notably declarative `extra_packaged_files=("station_codes.json",)` on real built-in providers (`ee_est`, `is_imo`, `it_arpae`), `source_describer=describe_catalogue` (`fi_syke`, `nl_rws`), multi-source `supporting_inputs_resolver` (`it_sir` census/witnesses and `se_smhi` witnesses), a `catalogue.json` identity declaration (`fi_syke`), and a dual-mode `--native-out` / `--out` CLI without `selection.json` (`lv_lvgmc`)—without requiring any shared-core changes.

## Scope and explicit exclusions

### In scope (11 providers)

All 11 Batch B providers are `LiveStages` providers with zero required or optional credentials, standard native-table station metadata (`metadata_implementation=None`), no `catalogue_series.py`, no `verify_metadata`, no `catalogue_claims` or `transformation_implementations`, and `uses_input_receipt=True`:

- `ee_est` (`EST`, `station_codes.json`)
- `fi_syke` (`FIN`, `catalogue.json`, `source_describer=describe_catalogue`)
- `ie_opw` (`IRL`, `parse_group`)
- `il_iwa` (`ISR`, `parse_group`)
- `is_imo` (`ISL`, `station_codes.json`)
- `it_arpae` (`ITA`, `parse_group`, `station_codes.json`)
- `it_sir` (`ITA`)
- `lv_lvgmc` (`LVA`, `parse_group`, dual-mode `--native-out` CLI, no `selection.json`)
- `nl_rws` (`NLD`, `parse_group`, `source_describer=describe_catalogue`, no `selection.json`)
- `se_smhi` (`SWE`)
- `uk_ea` (`GBR`)

Also in scope:
- Removing all 11 providers from all 7 legacy test/doc switchboards and updating all 20 test files that directly reference `<pid>.declaration`.
- Removing dead helpers `parse_tijdstip_offset` and `is_missing_observation_value` in `src/rivretrieve/_internal/providers/nl_rws/series.py` and migrating their unit assertions in `tests/test_nl_rws_series.py` to `parse_tijdstip` and `clean_observation_value`.
- Extending the migrated-plugin membership/count assertions in `tests/test_provider_plugin_contract.py` to cover Batch B (24 migrated plugins total) and adding logic-only mock-archive CLI round-trip tests in `tests/test_catalogue_build_plugin.py` covering the distinct Batch B shapes.

### Explicitly excluded

- Modifying shared core modules under `src/rivretrieve/_internal/catalogues/` or `src/rivretrieve/_internal/providers/` outside the 11 Batch B provider folders (all needed contract hooks already exist on `main`, avoiding merge conflicts with concurrent Waves 3–5).
- Regenerating or mutating any committed `src/rivretrieve/_internal/providers/<pid>/catalogue/*` files.
- Fixing or inverting the pre-existing path-keyed `CATALOGUE_SUPPORTING_INPUTS` dict in `src/rivretrieve/_internal/providers/nl_rws/origins.py` (which would change rebuilt `build_inputs` relative to committed `nl_rws/catalogue/provenance.json`).
- Migrating providers in Waves 3–5 (`#1642`–`#1644`) or renaming `usgs_nwis` to `us_usgs` (`#1645`).
- Removing `_legacy_shim.py`, central legacy rosters, dead core modules, or updating `docs/maintenance/provider-ports.md` (`#1646`).

## Settled decisions and constraints

1. **Zero shared-core edits:**
   - `CatalogueBuildPlugin` (`src/rivretrieve/_internal/catalogues/plugin.py`) already provides `extra_packaged_files`, `BuiltCatalogue.extra_files`, `source_describer`, `supporting_inputs_resolver`, and `selection_capture_supporting_inputs_resolver`, and `publish_catalogue_plugin` already enforces exact `set(built.extra_files) == set(validated.extra_packaged_files)` parity and forwards `extra_file_names` to `publish_catalogue_dir` / `croissant.json`.
   - Do not modify shared core modules in this effort. Use `selection_capture_supporting_inputs_resolver(_SELECTION_PATH, require_receipt=False)` for the three capture-only providers (`il_iwa`, `is_imo`, `uk_ea`), and wire a concise `_resolve_supporting_inputs` delegating to each provider's existing `selected_supporting_inputs` for the two multi-source providers (`it_sir`, which also binds `census_stations` + `observation_witnesses`, and `se_smhi`, which also binds `observation_witnesses`).

2. **Two-surface plugin attachment & self-containment (1-string rename):**
   - For each of the 11 providers, replace `declaration.py` with `plugin.py` exporting a single `PROVIDER_ID: Final[ProviderId] = ProviderId("<pid>")`, derived service IDs/policies, and `PLUGIN: Final[ProviderPlugin]` (declaring ISO-3 `countries` and lazy `LiveStages(stages_loader=...)`).
   - Add offline `catalogue_build.py` exporting `CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin]`. Every one of the 11 plugins (including `lv_lvgmc` and `nl_rws`, which have no `selection.json`) must declare `{f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json"}` in `private_declarations`, because `tests/_provenance.py` uses `dict(resolved_plugin.private_declarations)` verbatim without auto-injecting `station_metadata.json`.
   - Replace all absolute intra-package self-imports (`from rivretrieve._internal.providers.<pid>...`) with relative imports, and consolidate duplicated provider-ID string literals—including pre-existing local `PROVIDER_ID` constants in `fi_syke/generate_catalogue.py`, `il_iwa/{generate_catalogue,series}.py`, `is_imo/series.py`, `it_arpae/{origins,series}.py`, `it_sir/{generate_catalogue,origins,series}.py`, `lv_lvgmc/generate_catalogue.py`, `nl_rws/{generate_catalogue,series}.py`, `se_smhi/{generate_catalogue,series}.py`, and `uk_ea/generate_catalogue.py`—onto `plugin.py`'s `PROVIDER_ID` (following `dk_vanda`, `cl_dga`, and `lt_lhmt`).
   - Respect the runtime-vs-maintainer AST import wall in `tests/test_provider_architecture_contracts.py`: `plugin.py` and everything it transitively imports must never import `catalogue_build.py`, `origins.py`, `generate_catalogue.py`, `rivretrieve._internal.catalogue_origins`, or `rivretrieve._internal.catalogues.{plugin,cli,publication,inputs,native,schemas,descriptor}`. Keep `PROVIDER_ID` and service policies in `plugin.py` and import them downward from maintainer modules. (`rivretrieve._internal.catalogues.verified_json` is permitted at runtime.)
   - Retain `write_catalogue` (and `selected_supporting_inputs` where present) in `generate_catalogue.py` where committed `provenance.json` (`build_inputs.build`) or provider unit tests reference them, and delegate offline `main()` publication to `run_catalogue_cli(CATALOGUE_PLUGIN, argv)` (except `lv_lvgmc`, which keeps a thin wrapper for `--native-out` as described below).

3. **Declarative `station_codes.json` handling (`ee_est`, `is_imo`, `it_arpae`):**
   - **Offline build surface:** Declare `extra_packaged_files=("station_codes.json",)` on `CATALOGUE_PLUGIN` and return `extra_files={"station_codes.json": ...}` on `BuiltCatalogue` from `catalogue_build.py:_build`. Factor a shared `build_station_codes_bytes(...)` helper in each provider's `generate_catalogue.py` called by both `write_catalogue` and `catalogue_build.py:_build` so both paths emit byte-identical `station_codes.json` (preserving `is_imo`'s station-count and URL-safe ASCII `site_no` validation).
   - **Runtime surface:** Move the verified `station_codes.json` loaders from `declaration.py` into `plugin.py`—keeping `_load_station_codes` + lazy `__getattr__("_STATION_CODES")` in `ee_est/plugin.py`, `load_station_codes` in `is_imo/plugin.py`, and `_load_station_codes` + `_CATALOGUE_DIR` in `it_arpae/plugin.py`—using `PROVIDER_ID` in error messages/labels and relative imports, while keeping `plugin.py` import-time lazy (no eager loading of `station_codes.json`, `config`, `fetch`, `parse`, or `series` during discovery).

4. **Committed-catalogue immutability & provider-specific invariants:**
   - **`fi_syke` (`catalogue.json` identity declaration & `source_describer`):**
     - Declare `selection_path="maintenance/catalogue/fi_syke/official/catalogue.json"`, `private_declarations={"maintenance/catalogue/fi_syke/official/catalogue.json": "maintenance/catalogue/fi_syke/official/catalogue.json", "maintenance/catalogue/fi_syke/station_metadata.json": "declarations/fi_syke/station_metadata.json"}`, `native_only=None`, `source_describer=describe_catalogue` (from `fi_syke/generate_catalogue.py`, leaving `BuiltCatalogue.source_descriptions=None`), and `native_descriptor_scope="maintenance/catalogue/fi_syke/official"`.
   - **`lv_lvgmc` (dual-mode CLI, no `selection.json`, `acquisition_provenance=`):**
     - No `selection.json` (`selection_path=None`, `native_only=None`). `build_catalogue` takes `acquisition_provenance=` (no `checked_on=`); absorb that inside `catalogue_build.py:_build`.
     - Retain a thin `argparse` wrapper in `lv_lvgmc/generate_catalogue.py:main()` for `--native-out` (`--stations-csv`, `--parameters-csv`, `--associations-json`, `--retrieved-at`, matching `lt_lhmt/generate_catalogue.py:main()` and `de_pegelonline/generate_catalogue.py:main()`), delegating `--out` offline publication to `run_catalogue_cli(CATALOGUE_PLUGIN, ...)`.
     - Note: `run_catalogue_cli` uses `allow_empty_existing=False` for `uses_input_receipt=True` (stricter than `lv_lvgmc`'s previous `allow_empty_existing=True`, consistent with all other receipt-based providers and all existing tests).
   - **`nl_rws` (no `selection.json`, `source_describer`, dead helpers, `CATALOGUE_SUPPORTING_INPUTS` parity):**
     - No `selection.json` (`selection_path=None`, `native_only=None`), `associations`, `source_describer=describe_catalogue` (from `nl_rws/generate_catalogue.py`, leaving `BuiltCatalogue.source_descriptions=None`).
     - Keep `CATALOGUE_SUPPORTING_INPUTS` behavior identical to current `tests/conftest.py` (do **not** invert its pre-existing path-keyed entry in `nl_rws/origins.py`), preserving exact `build_inputs.inputs` parity with committed `nl_rws/catalogue/provenance.json`.
     - Note: `run_catalogue_cli` uses `allow_empty_existing=False` for `uses_input_receipt=True` (same harmless tightening as `lv_lvgmc` and `de_pegelonline`), and raises `FatalContractError` when `--input-receipt` is omitted; update `tests/test_nl_rws_generate_catalogue.py:833-848` (`test_main_requires_input_receipt`) from `pytest.raises(SystemExit)` to `pytest.raises(FatalContractError)`.
     - Delete dead `parse_tijdstip_offset` and `is_missing_observation_value` from `src/rivretrieve/_internal/providers/nl_rws/series.py`, and migrate their assertions in `tests/test_nl_rws_series.py` (`test_offset_parsing_and_mixed_offset_fact_segments` and `test_missing_value_sentinel_classification`) to exercise `parse_tijdstip` and `clean_observation_value` directly so test coverage is preserved.
   - **`EvidenceScopes.native_descriptor_scope` parity:**
     - `fi_syke`: `"maintenance/catalogue/fi_syke/official"` (matching both `tests/test_catalogue_descriptor.py` and `tests/test_station_metadata_areas.py`).
     - All other 10 providers (`ee_est`, `ie_opw`, `il_iwa`, `is_imo`, `it_arpae`, `it_sir`, `lv_lvgmc`, `nl_rws`, `se_smhi`, `uk_ea`): `"maintenance/catalogue/<pid>/official/native.parquet"` (matching `tests/test_catalogue_descriptor.py`, and narrowing `ee_est`, `ie_opw`, `is_imo`, `it_arpae`, and `nl_rws` in `tests/test_station_metadata_areas.py` to the already archive-bound `native.parquet` consumer path, consistent with Batch A).

5. **Legacy switchboard removal and test updates:**
   - Remove all 11 providers from legacy dispatch branches, fallback dicts, and parametrized legacy-adapter lists in all 7 switchboards:
     - `tests/test_catalogue_origin_certification.py` (`_adapter`, `test_selected_source_adapter_passes_explicit_source_selection`, `_build_declarations`, `_adapter_input_mark`, `adapter` fixture, and `test_native_composition_root_rebuilds_committed_artifacts_without_network`—including its `@pytest.mark.parametrize` list, legacy CLI argv blocks, and legacy `station_codes.json` sets around lines 2251 and 2282 for `ee_est`, `is_imo`, `it_arpae`; keep non-switchboard origin assertions such as `SirMixedCoordinateConversion`/`SirMixedCrsConversion` intact)
     - `tests/conftest.py` (`selected_supporting_inputs` fallback set for `il_iwa`, `is_imo`, `it_sir`, `se_smhi`, `uk_ea`)
     - `tests/_provenance.py` (`private_declarations` fallback dict for the 9 selection/catalogue-JSON providers)
     - `tests/test_catalogue_descriptor.py` (`_extra_packaged_files` for `ee_est`, `is_imo`, `it_arpae`, and `_LEGACY_NATIVE_DESCRIPTOR_SCOPES` for all 11)
     - `tests/test_packaging_carries_catalogues.py` (`_expected_extra_packaged_files` legacy `station_codes.json` set for `ee_est`, `is_imo`, `it_arpae`)
     - `tests/test_station_metadata_areas.py` (`_LEGACY_NATIVE_AREA_SCOPES`)
     - `docs/scripts/coverage_map.py` (`_LEGACY_PROVIDER_COUNTRY`)
   - Update all 20 test files that reference `<pid>.declaration` to use `plugin` / `PLUGIN` / `load_native_plugin` (including subprocess `sys.modules` lazy-import assertions in `test_il_iwa_public.py`, `test_is_imo_integration.py`, `test_it_sir_provider.py`, `test_lv_lvgmc_provider.py`, and `test_se_smhi_discovery.py`).
   - In `tests/test_provider_plugin_contract.py`, extend the migrated-plugin membership/count assertions in `test_fresh_subprocess_discovery_and_metadata_never_import_heavy_pilot_or_maintainer_modules` and `test_coverage_map_derives_pilot_and_multi_country_plugins` to include the 11 Batch B providers (24 total migrated plugins: 3 pilots + 10 Batch A + 11 Batch B).
   - In `tests/test_catalogue_build_plugin.py` (where `test_migrated_catalogue_plugins_validate_against_committed_catalogues` already auto-discovers migrated plugins via `_migrated_plugin_ids()`), add logic-only mock-archive CLI round-trip tests covering the distinct Batch B shapes: declarative `station_codes.json` (`ee_est` or `is_imo`), `catalogue.json` + `source_describer` (`fi_syke`), multi-source `supporting_inputs_resolver` (`it_sir` or `se_smhi`), no-selection dual-mode CLI (`lv_lvgmc`), and no-selection + `source_describer` (`nl_rws`).

## Repository facts established during audit

### Provider-by-provider matrix

All 11 providers are `LiveStages`, declare zero credentials (`required_credentials=()`, `optional_credentials=()`), use standard native-table station metadata (`metadata_implementation=None`), set `uses_input_receipt=True`, and use standard `generate_catalogue.py:write_catalogue`, `generate_catalogue.py:build_catalogue`, `origins.py:build_acquisition_provenance`, and `origins.py:STATION_METADATA_FIELDS` code references.

| Provider | Country | `parse_group` | `extra_packaged_files` | `selection_path` | `native_only` | `supporting_inputs_resolver` | `build_catalogue` args / series | `native_descriptor_scope` |
|---|---|---|---|---|---|---|---|---|
| `ee_est` | `EST` | No | `("station_codes.json",)` | `.../official/selection.json` | Yes | No | `associations`, `checked_on`, `provenance` | `.../official/native.parquet` |
| `fi_syke` | `FIN` | No | `()` | `.../official/catalogue.json` (identity private decl) | `None` | No | `associations`, `checked_on`, `provenance`; `source_describer=describe_catalogue` | `.../official` |
| `ie_opw` | `IRL` | Yes | `()` | `.../official/selection.json` | Yes | No | `associations`, `checked_on`, `provenance` | `.../official/native.parquet` |
| `il_iwa` | `ISR` | Yes | `()` | `.../official/selection.json` | Yes | Yes (`selection_capture_supporting_inputs_resolver(..., require_receipt=False)`) | `checked_on`, `provenance` | `.../official/native.parquet` |
| `is_imo` | `ISL` | No | `("station_codes.json",)` | `.../official/selection.json` | Yes | Yes (`selection_capture_supporting_inputs_resolver(..., require_receipt=False)`) | `checked_on`, `provenance` | `.../official/native.parquet` |
| `it_arpae` | `ITA` | Yes | `("station_codes.json",)` | `.../official/selection.json` | Yes | No | `associations`, `checked_on`, `provenance` | `.../official/native.parquet` |
| `it_sir` | `ITA` | No | `()` | `.../official/selection.json` | Yes | Yes (captures + `census_stations` + `observation_witnesses`) | `checked_on`, `provenance` | `.../official/native.parquet` |
| `lv_lvgmc` | `LVA` | Yes | `()` | `None` | `None` | No | `acquisition_provenance`; dual-mode `main()` | `.../official/native.parquet` |
| `nl_rws` | `NLD` | Yes | `()` | `None` | `None` | No | `associations`, `checked_on`, `provenance`; `source_describer=describe_catalogue` | `.../official/native.parquet` |
| `se_smhi` | `SWE` | No | `()` | `.../official/selection.json` | Yes | Yes (captures + `observation_witnesses`) | `checked_on`, `provenance` | `.../official/native.parquet` |
| `uk_ea` | `GBR` | No | `()` | `.../official/selection.json` | Yes | Yes (`selection_capture_supporting_inputs_resolver(..., require_receipt=False)`) | `checked_on`, `provenance` | `.../official/native.parquet` |

*(In `selection_path` and `native_descriptor_scope`, `...` abbreviates `maintenance/catalogue/<pid>`.)*

### Certification scopes (`EvidenceScopes.certification_scopes`)
- `ee_est`, `ie_opw`, `il_iwa`, `is_imo`, `it_arpae`, `it_sir`, `se_smhi`, `uk_ea`: `(f"maintenance/catalogue/{pid}/official", f"maintenance/catalogue/{pid}/official/selection.json", f"maintenance/catalogue/{pid}/station_metadata.json")`.
- `fi_syke`: `("maintenance/catalogue/fi_syke/official", "maintenance/catalogue/fi_syke/official/catalogue.json", "maintenance/catalogue/fi_syke/station_metadata.json")`.
- `lv_lvgmc`, `nl_rws`: `(f"maintenance/catalogue/{pid}/official", f"maintenance/catalogue/{pid}/station_metadata.json")`.

### Test files referencing `<pid>.declaration` (20 files to update)
- `tests/test_ee_est_catalogue.py:310` (`_STATION_CODES`, `_load_station_codes`, `declaration`)
- `tests/test_ee_est_discovery.py:114` (`_STATION_CODES`, `_load_station_codes`, `declaration`)
- `tests/test_ee_est_retrieval_recorded.py:25`
- `tests/test_il_iwa_public.py:168` (subprocess import check)
- `tests/test_il_iwa_retrieval.py:66`
- `tests/test_is_imo_catalogue.py:615,638` (`declaration`, `load_station_codes`)
- `tests/test_is_imo_integration.py:74,109` (including subprocess import check)
- `tests/test_is_imo_retrieval.py:762` (`load_station_codes`)
- `tests/test_it_arpae.py:23,134,138,885,920,938-939,1464,1468` (`_load_station_codes`, `_CATALOGUE_DIR`, `declaration`)
- `tests/test_it_sir_provider.py:19,91,96` (including subprocess import check)
- `tests/test_live_numeric_values.py:900,930` (`it_arpae` `_load_station_codes`, `_CATALOGUE_DIR`)
- `tests/test_lv_lvgmc_provider.py:95,104` (subprocess import check)
- `tests/test_lv_lvgmc_recorded.py:15`
- `tests/test_nl_rws_retrieval.py:30`
- `tests/test_provider_service_policies.py:43` (`ee_est`)
- `tests/test_se_smhi_discovery.py:18,26` (including subprocess import check)
- `tests/test_se_smhi_public.py:18`
- `tests/test_se_smhi_recorded_public.py:19`
- `tests/test_se_smhi_verification_recorded.py:16`
- `tests/test_uk_ea_catalogue.py:547`

## Open to implementation

- Exact helper naming for the shared `station_codes.json` byte-serialization helpers in `ee_est`, `is_imo`, and `it_arpae` `generate_catalogue.py`.
- Whether the 11 new `catalogue_build.py` modules omit standard `build_code_reference` / `builder_declaration` / `origins_declaration` / `metadata_fields_declaration` tuples (relying on `None` defaults) or specify them explicitly (matching `dk_vanda`/`cl_dga`).
- Exact minimal mock-archive fixture details for the Batch B logic-only CLI round-trip tests in `tests/test_catalogue_build_plugin.py`.

## Externally observable evidence of success

1. **Native two-surface attachment for all 11 providers:** `discover_providers()` reports all 11 Batch B providers as `kind="plugin"` (24 migrated native plugins total: 3 pilots + 10 Batch A + 11 Batch B), `has_catalogue_plugin(pid)` is `True` for all 11, no `declaration.py` remains in any of the 11 packages, and `nl_rws/series.py` no longer defines `parse_tijdstip_offset` or `is_missing_observation_value`.
2. **Declarative `station_codes.json`:** `ee_est`, `is_imo`, and `it_arpae` declare `extra_packaged_files=("station_codes.json",)` on `CATALOGUE_PLUGIN`, emit `extra_files={"station_codes.json": ...}` from `_build`, validate against their unchanged committed `catalogue/*` + `croissant.json` descriptors, and load `station_codes.json` lazily at runtime via `plugin.py`.
3. **Self-containment & import wall:** Zero absolute self-imports (`rivretrieve._internal.providers.<pid>`) and a single local `PROVIDER_ID` constant across all 11 packages; fresh-subprocess discovery/metadata calls never import heavy execution or maintainer modules for any migrated plugin; AST import-wall tests pass.
4. **Switchboard exit:** None of the 11 providers remain in legacy fallback branches/dicts of `tests/test_catalogue_origin_certification.py`, `tests/conftest.py`, `tests/_provenance.py`, `tests/test_catalogue_descriptor.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_station_metadata_areas.py`, or `docs/scripts/coverage_map.py`.
5. **Committed-catalogue validation & logic-only CLI round-trips:** All 24 migrated plugins validate against their unchanged committed `catalogue/*` files (`build_catalogue_descriptor` + `historical_source_provenance`), and logic-only mock-archive CLI round-trip tests pass covering declarative `station_codes.json`, `catalogue.json` + `source_describer` (`fi_syke`), multi-source `supporting_inputs_resolver` (`it_sir` or `se_smhi`), no-selection dual-mode CLI (`lv_lvgmc`), and no-selection + `source_describer` (`nl_rws`).
6. **Repository quality gates:** `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run pytest --logic-only`, and `uv run pytest --collect-only --evidence-plan ...` (verifying exact consumer-scope parity on `test_native_composition_root_rebuilds_committed_artifacts_without_network` and `test_native_material_identity_matches_committed_provenance_and_bytes`, plus the documented narrowing of `ee_est`/`ie_opw`/`is_imo`/`it_arpae`/`nl_rws` in `test_projection_preserves_every_native_scalar` and `certification_scopes` adoption in `_adapter_input_mark`) all pass, while keeping `tests/typecheck/nominal_window_misuse.py` untouched.

## Material risks and limitations

- **Archive-backed certification unavailable locally:** `RivRetrieve/verification-evidence` is not checked out in this workspace, so genuine retained-evidence certification tests (running `tests/test_catalogue_origin_certification.py` without `--logic-only`) are blocked locally and must be reported as blocked rather than weakened or substituted. Mock-archive CLI round-trip tests and `--collect-only --evidence-plan` consumer-scope parity checks reduce risk before archive execution.
- **Parallel wave coordination with Waves 3–5 (`#1642`–`#1644`):** Batch B makes zero shared-core edits, so there are no core merge conflicts with concurrent waves. Concurrent waves will remove disjoint provider entries from the same 7 legacy switchboard files and update migrated-plugin assertions in `tests/test_provider_plugin_contract.py`; the later-merging PR should rebase cleanly over the first.
