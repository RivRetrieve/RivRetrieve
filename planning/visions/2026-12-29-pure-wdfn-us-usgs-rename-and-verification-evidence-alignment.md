# Pure-WDFN `us_usgs` Rename and `verification-evidence` Alignment

Associated issue: [RivRetrieve/RivRetrieve#1645](https://github.com/RivRetrieve/RivRetrieve/issues/1645) (Effort 9 / Phase 3 of Program [RivRetrieve/RivRetrieve#1636](https://github.com/RivRetrieve/RivRetrieve/issues/1636); depends on `#1637` [`#1648`], `#1638` [`#1650`], and `#1639` [`#1652`]; addresses `#1632` and `#1633`, with optional-key context from `#1631`). Implementing this vision completes `#1645` and addresses the remaining USGS naming and legacy-NWIS retirement work tracked in `#1631`, `#1632`, and `#1633`; Program `#1636` then finishes with final shim and porting-guide cleanup in `#1646`.

## Outcome and why it matters

Complete the 43rd and final provider migration onto the `#1637` two-surface internal plugin architecture (`ProviderPlugin` in `plugin.py` + `CatalogueBuildPlugin` in `catalogue_build.py`), retire all remaining legacy NWIS WaterServices (`waterservices.usgs.gov`, scheduled for permanent shutdown February 22, 2027) code and catalogue dependencies, align active `RivRetrieve/verification-evidence` files to `us_usgs`, genuinely rebuild and certify the packaged `us_usgs` catalogue from retained WDFN evidence, and rename `usgs_nwis` to `us_usgs` as a clean pre-1.0 breaking change (feeding into `0.4.0`).

After Waves 1–4 (`#1640`–`#1644`), `usgs_nwis` is the sole built-in provider remaining on `declaration.py` and in every legacy test switchboard, and the only provider not following the `<country>_<agency>` naming convention. Its live observation path already uses USGS's modern Water Data for the Nation OGC API (`api.waterdata.usgs.gov`), yet its offline catalogue package still carries ~660+ lines of dead NWIS RDB parsers, `--legacy-native` enrichment plumbing, 62,455 legacy `NWIS.ts_id` `series_claims.parquet` rows, and `waterservices.usgs.gov` provenance entries. Landing `#1645` proves `#1637` and `#1638`'s decoupling end-to-end (outside `providers/usgs_nwis/`, `src/` references `usgs_nwis` only in two `discovery.py` docstring examples, one `au_bom/series.py` comment, and one `publication_identity.py` entry) and leaves all 43 built-in providers natively on plugins ready for `#1646` to remove all compatibility shims.

## Settled decisions

### 1. Two-step PR cutover across `RivRetrieve/verification-evidence` and `RivRetrieve/RivRetrieve`

Unlike Waves 1–4 (where committed `catalogue/*` artifacts remained immutable), renaming `usgs_nwis` to `us_usgs`, regenerating every `series_id` hash (`stable_id("us_usgs", ...)`), emptying `series_claims.parquet`, and dropping `legacy_series_claims` / `waterservices.usgs.gov` provenance requires rebuilding `src/rivretrieve/_internal/providers/us_usgs/catalogue/*` from genuine retained inputs in `RivRetrieve/verification-evidence` with real revision-pinned `CodeReference` and `RetainedInputReference` commit SHAs. Execute this in two ordered steps:

1. **First: align and merge `RivRetrieve/verification-evidence` (`main`):**
   - Move active USGS declarations from `declarations/usgs_nwis/` to `declarations/us_usgs/`:
     - `station_metadata.json`: update `provider_id` to `"us_usgs"` and consumer paths to `maintenance/catalogue/us_usgs/...`.
     - `selected-acquisitions.json`: rebuild for pure-WDFN `us_usgs` (`provider_id` / `source_id` = `"us_usgs"`, `operator` = `"Water Data for the Nation"`, consumer paths under `maintenance/catalogue/us_usgs/...` and `maintenance/catalogue/station_metadata/sources/us_usgs/...`), dropping `legacy_series_claims`, `observation_request` (`waterservices.usgs.gov/nwis/dv|iv`), `instantaneous_values_definition` (`waterservices.usgs.gov/docs/...`), and the 102 `waterservices.usgs.gov/nwis/site/` RDB recordings while retaining `pubs.usgs.gov/of/2005/1251/pdf/gwcoding_Sect2-1.pdf`, OGC schema/migration docs, and verbatim USGS license/citation recordings.
     - `retention.json`: update `consumer_directory` entries from `maintenance/catalogue/usgs_nwis/retained-metadata*` to `maintenance/catalogue/us_usgs/retained-metadata*`.
     - `acquisition-roots.json`: move to `declarations/us_usgs/acquisition-roots.json` (retire legacy schema-1 `retained-series.json` if unused by active pure-WDFN tooling).
   - Update active consumer bindings in `archive/test_bindings.py` (`maintenance/catalogue/us_usgs`, `declarations/us_usgs/*`, `maintenance/catalogue/station_metadata/sources/us_usgs/...`, dropping `legacy-native.parquet` from active `maintenance/catalogue/us_usgs` bindings). **Preserve immutable archive release `collection_id`s** in `inventory/collections.json` (e.g., `usgs_nwis-catalogue-native-2026-12-21-v1`, `usgs_nwis-catalogue-sources-2026-11-03-v1`, `usgs_nwis-2026-10-31-v1`, `usgs_nwis-2026-09-29-v1`, `station-metadata-docs-wave1-2026-12-21-v1`) and **preserve historical regression bindings** (`tests/test_data/usgs_nwis_*`, `research/usgs-modern-coverage`).
   - Update `verify.py`'s active provider key from `"usgs_nwis"` to `"us_usgs"`, update `provenance_adapter.py` (in `verification/usgs_nwis/` or aligned `verification/us_usgs/`) for pure-WDFN `us_usgs` graph construction, and retire dead legacy-RDB archive checks/imports (`tests/check_usgs_legacy_native.py` and broken imports of deleted RivRetrieve RDB parsers in `verification/usgs_nwis/inventory_diagnostics.py`).
   - Leave all frozen historical `acceptance/` folders untouched.
   - Merge the `RivRetrieve/verification-evidence` PR to `main` first so `us_usgs/catalogue/provenance.json` pins an immutable, already-reviewed commit SHA on `verification-evidence` `main` (eliminating any risk of squash-merge SHA invalidation).
2. **Second: implement, genuinely rebuild, certify, and merge `RivRetrieve/RivRetrieve`:**
   - Migrate and rename `usgs_nwis` → `us_usgs`, delete legacy NWIS code, update tests/docs/Station Explorer, rebuild `src/rivretrieve/_internal/providers/us_usgs/catalogue/*` against the merged `verification-evidence` `main` commit SHA, run full `verify.py` certification across both reviewed commits (never substituting synthetic inputs for the packaged catalogue), and merge the `RivRetrieve` PR.

### 2. Clean pre-1.0 rename with zero runtime alias layer

- Rename provider ID and package: `usgs_nwis` → `us_usgs`.
- Rename service policy ID: `usgs_nwis.waterdata` → `us_usgs.waterdata`.
- Rename observation annotation schemas: `usgs_nwis.daily` → `us_usgs.daily` and `usgs_nwis.continuous` → `us_usgs.continuous`.
- Regenerate deterministic `series_id` hashes using `stable_id("us_usgs", station_id, NAMESPACE, identifier)` across `metadata.py`, `parse.py`, and the rebuilt `source_series.parquet`.
- Update `PROVIDER_NAME` in `provider.json` from `"U.S. Geological Survey National Water Information System (USGS NWIS)"` to `"U.S. Geological Survey Water Data for the Nation (USGS WDFN)"`, `SourceRecord.operator` to `"Water Data for the Nation"`, and `docs/scripts/generate_station_map.py`'s display label to `"USGS WDFN"`. Keep USGS's verbatim license and citation `exact_text` statements unchanged (USGS's own citation wording continues to reference the National Water Information System database).
- Do **not** add any `"usgs_nwis"` runtime alias layer or migration shim for saved caches, export bundles, or `series_id` hashes.

### 3. Pure-WDFN deletion boundary (what is retired vs. what stays)

- **Retire all legacy NWIS code, flags, claims, and provenance:**
  - In `generate_catalogue.py`: delete `METADATA_BASE_URL`, `SERIES_CATALOGUE_URL`, `EXPANDED_SITE_URL`, `_US_STATE_CODES`, `SERIES_HEADER`, `SERIES_FORMAT`, `EXPANDED_HEADER`, `EXPANDED_FORMAT`, `SHARED_STATION_FIELDS`, `SERIES_ONLY_FIELDS`, `NATIVE_SCHEMA`, `native_table_content_sha256`, `_iter_strict_rdb`, `parse_series_rdb`, `parse_expanded_rdb`, `_validated_source_row`, `_required_site_no`, `refresh_native_table`, `refresh_native_table_from_fixtures`, `_read_rdb_file`, `refresh_native_table_from_rdb_directory`, `_read_fixture_json`, `--legacy-native`, `legacy_table`, and legacy `ProductDefinition` fields (`returned_data_type_cd`, `returned_stat_cd`, `series_key`).
  - In `catalogue_series.py`: delete `catalogue_claims` (`NWIS.ts_id` projection); the rebuilt `series_claims.parquet` contains 0 rows.
  - In `origins.py`: delete `LEGACY_STATION_METADATA_FIELDS`, `_DATUM_TO_CRS`, `crs_from_datum`, `DATUM_TO_CRS_CONVERSION`, `_OPTIONAL_COORDINATE`, legacy `STATION_CATALOGUE_ORIGINS` (promote `MODERN_STATION_CATALOGUE_ORIGINS` to `STATION_CATALOGUE_ORIGINS`), `NATIVE_TABLE_REPOSITORY_PATH`, `HISTORICAL_NATIVE_TABLE_*`, `NATIVE_TABLE_*`, `NATIVE_TABLE_ACQUISITION_IDS`, `_build_provider_acquisition_provenance` legacy NWIS entries (`national_site_campaign_2026_08_02`, `observation_request` pointing to `waterservices.usgs.gov/nwis/dv|iv`, `instantaneous_values_definition` pointing to `waterservices.usgs.gov/docs/...`), `build_acquisition_provenance`, `selected_native_provenance`, `historical_modern_acquisition_provenance`, and `"legacy_series_claims"` from `SELECTED_SOURCE_ROLES` (retaining the 3 pure-WDFN roles: `modern_monitoring_locations`, `modern_series`, `retained_historical_metadata`).
- **Keep pure-WDFN retention, baseline identity, and permanent USGS documentation:**
  - **Keep `retention.py` and `baseline-monitoring-locations.json`:** Codebase and archive inspection confirmed neither is legacy NWIS glue. `retention.json` retains 26 discontinued pure-WDFN `time-series-metadata` series (captured from `api.waterdata.usgs.gov/ogcapi/v1/collections/time-series-metadata` in Sep/Oct 2026) plus 11 USGS-operated Canadian stations (`country_code != "US"`). `baseline-monitoring-locations.json` preserves collision-safe `station_id` assignments (e.g., `USGS-09527500`). Retaining both preserves the exact 29,625 stations and 64,406 WDFN series across the rename.
  - **Keep permanent USGS documentation provenance:** Retain `https://pubs.usgs.gov/of/2005/1251/pdf/gwcoding_Sect2-1.pdf` (`source.usgs.sitefile_altitude_definition`, `source.usgs.sitefile_altitude_datum_definition`, `source.usgs.sitefile_drainage_area_definitions` supporting `drainage_area` and `altitude` definitions alongside OGC docs), `https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json` (`source.usgs.ogc_monitoring_locations_schema`), `https://api.waterdata.usgs.gov/docs/ogcapi/migration/` (`source.usgs.ogc_migration_guide`), `https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits`, and `https://waterdata.usgs.gov/citation/`.

### 4. Drop `"usgs_nwis"` from `publication_identity.py` now

Remove `"usgs_nwis": ("usgs_publication_service", "usgs-waterdata-v1")` from `src/rivretrieve/_internal/publication_identity.py` and do **not** add `"us_usgs"`. Because `us_usgs` never existed under legacy NWIS WaterServices, its freshly rebuilt `us_usgs/catalogue/format.json` needs no `usgs_publication_service` guard field—preventing a second USGS catalogue rebuild when `#1646` deletes `publication_identity.py` and the optional `usgs_publication_service` schema property in `store/manifest.schema.json`. Remove the `usgs_publication_service` tests in `tests/test_usgs_artifact_boundaries.py` while keeping the `_load_monitoring_locations` corrupt-identity-map guard test.

### 5. Two-surface `#1637` plugin migration and complete switchboard exit

- Replace `declaration.py` with `plugin.py` exporting `PROVIDER_ID = ProviderId("us_usgs")` and `PLUGIN = ProviderPlugin(provider_id=PROVIDER_ID, countries=("USA",), catalogue=Path(__file__).with_name("catalogue"), observations=LiveStages(stages_loader=_load_stages), optional_credentials=("USGS_API_KEY",), credential_headers=..., service_policies=(_WATERDATA_POLICY,))`.
- Add `catalogue_build.py` exporting `CATALOGUE_PLUGIN = CatalogueBuildPlugin(...)` with:
  - `extra_packaged_files=("monitoring_locations.json",)`,
  - `station_metadata_fields_resolver=selected_station_metadata_fields`,
  - `metadata_implementation=("src/rivretrieve/_internal/providers/us_usgs/station_metadata.py", "project_modern_station_metadata")`,
  - `transformation_implementations` for the 3 pure-WDFN `SELECTED_SOURCE_ROLES`,
  - `verify_metadata` verifying `decode_source_descriptions_parquet`,
  - `private_declarations` mapping `maintenance/catalogue/us_usgs/{station_metadata.json,selected-acquisitions.json,retention.json}` to `declarations/us_usgs/...`,
  - `evidence_scopes` targeting `maintenance/catalogue/us_usgs` (`uses_input_receipt=True`).
- Replace all absolute intra-package imports (`from rivretrieve._internal.providers.usgs_nwis...`) with relative imports and consolidate repeated provider-ID literals around `PROVIDER_ID` (1-string rename).
- Remove the final USGS branches from every legacy switchboard (`tests/test_catalogue_origin_certification.py`, `tests/conftest.py`, `tests/_provenance.py`, `tests/test_catalogue_descriptor.py`, `docs/scripts/coverage_map.py`).

### 6. Tests, historical evidence, docs, and Station Explorer

- Migrate active USGS tests, benchmarks (`tests/benchmarks/catalogue_discovery.py`, `tests/benchmarks/live_parsing.py`), docstrings (`src/rivretrieve/_internal/discovery.py`), `.env.example`, docs (`docs/providers/usgs_nwis.md` → `docs/providers/us_usgs.md` with refreshed 29,625 station count, `docs/README.md`, `docs/usage.md`, `docs/request-policies.md`, `docs/examples/camels-us.md`, `docs/station-metadata.md`, `docs/_generated/reference-tables.md`, `docs/maintenance/evidence.md`, `docs/maintenance/provider-ports.md` path links, `docs/scripts/`), and Station Explorer (`web/station-explorer/src/domain/pythonRequest.test.ts`, `web/station-explorer/tests/docs.spec.ts`, regenerated Station Explorer catalogue) to `us_usgs`.
- Delete obsolete tests for removed legacy RDB parsers, `--legacy-native`, `NWIS.ts_id` catalogue claims (`tests/test_catalogue_source_series.py`), and `usgs_publication_service`. Delete the redundant 2.67 MB `tests/fixtures/usgs_registered_baseline.json` (and `registered_usgs_baseline()` in `tests/_provenance.py`), letting `tests/test_catalogue_evidence.py` validate `us_usgs/catalogue/` directly like other providers.
- Keep historical WaterServices test fixtures strictly as historical regression evidence (`tests/test_utc.py` DST recording `usgs_nwis_07374000_iv_00060_2023-03-12.recording.json`, historical `tests/test_data/usgs_nwis_historical/catalogue` oracle in `tests/test_catalogue_evidence.py`, and `tests/evidence/usgs_nwis_conformance.md`), without keeping dead legacy production code alive for them.

## Repository facts established during investigation

- **Core decoupling (`origin/main` after `#1644` / `d931c157`):** Outside `src/rivretrieve/_internal/providers/usgs_nwis/`, `src/` mentions `usgs_nwis` only in `discovery.py:283,1533` (docstrings), `providers/au_bom/series.py:296` (comment), and `publication_identity.py:15`.
- **Last remaining legacy-switchboard provider:** `usgs_nwis` is the sole provider left in `tests/test_catalogue_origin_certification.py:122,264` (`for provider in ("usgs_nwis",):`), `tests/conftest.py:589,598`, `tests/_provenance.py:226-228,324,367,375`, `tests/test_catalogue_descriptor.py:52,91,454`, and `docs/scripts/coverage_map.py:31`.
- **Packaged catalogue state before cutover:** 29,625 stations (`agency_code == "USGS"` only; includes 11 retained Canadian stations), 6 products, 64,406 WDFN `source_series.parquet` rows (`USGS.WaterData.time_series_id`), 62,455 legacy `NWIS.ts_id` `series_claims.parquet` rows, and `format.json` carrying `"usgs_publication_service": "usgs-waterdata-v1"`. Note `docs/providers/usgs_nwis.md:11` currently states stale `29,370` selectable stations while `docs/_generated/reference-tables.md:199` reports `29,625`.
- **Private `RivRetrieve/verification-evidence` state:** Active declarations live at `declarations/usgs_nwis/{acquisition-roots.json,retained-series.json,retention.json,selected-acquisitions.json,station_metadata.json}`; `archive/test_bindings.py` binds `maintenance/catalogue/usgs_nwis/*` to immutable collections (`usgs_nwis-catalogue-native-2026-12-21-v1`, `usgs_nwis-catalogue-sources-2026-11-03-v1`, `usgs_nwis-2026-10-31-v1`, `usgs_nwis-2026-09-29-v1`, `station-metadata-docs-wave1-2026-12-21-v1`); `verify.py:375` registers `"usgs_nwis"`; `tests/check_usgs_legacy_native.py` and `verification/usgs_nwis/inventory_diagnostics.py:258,806-811` directly import the legacy RDB parsers slated for deletion.

## Scope boundaries and explicit exclusions

- **In scope:**
  - `RivRetrieve/verification-evidence` PR aligning active declarations, consumer bindings, `verify.py`, and pure-WDFN `provenance_adapter.py` to `us_usgs`, and retiring dead legacy-RDB imports/checks.
  - `RivRetrieve/RivRetrieve` PR migrating `usgs_nwis` → `us_usgs` onto `ProviderPlugin` + `CatalogueBuildPlugin`, deleting legacy NWIS code/claims/provenance, removing `"usgs_nwis"` from `publication_identity.py`, rebuilding and certifying `us_usgs/catalogue/*` from genuine retained evidence, exiting all legacy switchboards, and updating all docs, scripts, Station Explorer, and tests.
- **Explicitly excluded:**
  - Deleting temporary `#1637` compatibility shims, `publication_identity.py` (`fr_hubeau` entry and `store/manifest.schema.json` cleanup), `store/compatibility.py`, `PROVIDER_COUNTRY`, or rewriting `docs/maintenance/provider-ports.md` for the plugin architecture (owned by `#1646`).
  - Adding USGS water temperature `00010` (`#265`), porting `af_usaid` (`#532`), or cutting the `0.4.0` release.
  - Modifying frozen `acceptance/` directories or renaming immutable collection IDs in `RivRetrieve/verification-evidence/inventory/collections.json`.
  - Adding any `"usgs_nwis"` runtime alias layer or backwards compatibility for saved caches, export bundles, or `series_id` hashes.

## Implementation discretion

Left to the implementing agent within the settled decisions above:
- Exact internal class/module renaming inside `src/rivretrieve/_internal/providers/us_usgs/` (e.g., `UsUsgsSourceCoordinates`, `UsUsgsBatchCoordinates`, `UsUsgsRequestPlanner`, `US_USGS_DAILY_SCHEMA`, `US_USGS_CONTINUOUS_SCHEMA`, `GeneratedUsUsgsCatalogue`) and test filename normalization (`test_usgs_nwis_*.py` → `test_us_usgs_*.py` or `test_usgs_*.py`).
- Whether `verification/usgs_nwis/` in `RivRetrieve/verification-evidence` is renamed to `verification/us_usgs/` or kept in place with only active pure-WDFN entry points updated and dead legacy-RDB imports retired, provided `verify.py` and `verification-evidence` tests pass cleanly.
- Exact organization of `generate_catalogue.py` vs. `catalogue_build.py` (including keeping a thin delegating `generate_catalogue.py:main()` CLI if archive tooling invokes it, while avoiding duplicate publication logic).

## Externally observable evidence of success

1. **`RivRetrieve/verification-evidence` PR merged first:** Active declarations live under `declarations/us_usgs/`, active pure-WDFN bindings in `archive/test_bindings.py` and `verify.py` resolve `"us_usgs"` cleanly without `legacy-native.parquet` or dead RDB imports, frozen `acceptance/` and immutable collection IDs are unchanged, and `verification-evidence`'s own test suite passes.
2. **All 43 built-in providers natively on plugins:** `discover_providers()` reports all 43 built-in providers (including `us_usgs`, with no `usgs_nwis`) as `kind="plugin"`, `has_catalogue_plugin("us_usgs")` is `True`, no `declaration.py` remains anywhere under `src/rivretrieve/_internal/providers/`, and zero USGS branches remain in legacy test switchboards or `docs/scripts/coverage_map.py`.
3. **Pure-WDFN code and genuinely certified `us_usgs` catalogue:**
   - Zero `waterservices.usgs.gov` URLs, RDB parsers, `--legacy-native` flags, or `NWIS.ts_id` projection code remain in `src/rivretrieve/_internal/providers/us_usgs/` or `src/rivretrieve/_internal/providers/us_usgs/catalogue/*`.
   - `us_usgs/catalogue/` preserves the 29,625 stations, 6 products, and 64,406 WDFN series (with regenerated `us_usgs` `series_id` hashes), has 0 rows in `series_claims.parquet`, has no `usgs_publication_service` key in `format.json`, and pins the merged `RivRetrieve/verification-evidence` `main` SHA in `provenance.json`.
   - `rr.providers()`, `rr.policy("us_usgs")`, `rr.find(provider="us_usgs", ...)`, `rr.metadata_fields("us_usgs")`, `rr.describe("us_usgs")`, and `rr.provenance("us_usgs")` work cleanly with zero eager imports of `fetch`/`parse`/`config`/`origins`/`catalogue_build` (verified by fresh-subprocess lazy-discovery and AST import-wall tests).
4. **Full verification gates green across both repositories:**
   - Genuine archive-backed certification via `RivRetrieve/verification-evidence`'s `verify.py` passes against the reviewed `verification-evidence` `main` SHA and `RivRetrieve` revision (including `tests/test_catalogue_origin_certification.py`, USGS recorded/derived/governing suites, and `tests/source/test_station_metadata_sources.py`).
   - Source-independent and generated-doc gates pass: `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src` (with `tests/typecheck/nominal_window_misuse.py` untouched), `uv run pytest --logic-only`, `uv run python docs/scripts/metadata_fields.py --check`, `uv run python scripts/generate_reference.py --check`, and Station Explorer `npm test` + `npm run build` (plus Playwright docs check if available).

## Material risks and limitations

- **Two-repository lockstep and `archive_revision` pinning:** `us_usgs/catalogue/provenance.json` pins exact `RivRetrieve/verification-evidence` commit SHAs. Executing Step 1 (`verification-evidence` PR merged to `main`) before Step 2's genuine catalogue rebuild prevents squash-merge SHA drift; if `verification-evidence` receives any follow-up change before Step 2 finishes, the `us_usgs` catalogue must be rebuilt against the final `verification-evidence` `main` SHA.
- **No local `verification-evidence` checkout in the default workspace:** Implementing agents must clone `RivRetrieve/verification-evidence` below `<repository>/.worktrees/` (per the checkout policy) with GitHub access to execute Step 1 and run genuine `verify.py` certification; if archive access is unavailable in a given environment, genuine certification and catalogue publication must be reported as blocked rather than approximated from synthetic inputs.
- **Pre-1.0 breaking rename impact:** Existing local `usgs_nwis` caches, export bundles, and `series_id` hashes will not resolve under `us_usgs` by design; `#1645` updates all public docs/examples to `us_usgs`, and `0.4.0` release notes will document the breaking rename.
