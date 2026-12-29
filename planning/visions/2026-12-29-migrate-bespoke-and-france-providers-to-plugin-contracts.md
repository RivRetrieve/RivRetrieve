# Migrate Bespoke and France Providers to Plugin Contracts

Associated issue: [RivRetrieve/RivRetrieve#1644](https://github.com/RivRetrieve/RivRetrieve/issues/1644) (Effort 8 / Wave 5 of Program [RivRetrieve/RivRetrieve#1636](https://github.com/RivRetrieve/RivRetrieve/issues/1636)). Implementing this vision completes `#1644`; Program `#1636` continues in parallel across Waves 2–4 (`#1641`–`#1643`), followed by the USGS cutover (`#1645`) and final shim/documentation cleanup (`#1646`).

## Outcome and why it matters

Migrate the 5 bespoke governing-evidence and multi-source providers — **`ba_fhmzbih` (`BIH`)**, **`br_ana` (`BRA`)**, **`fr_hubeau` (`FRA`)**, **`fr_hydroportail` (`FRA`)**, and **`th_thaiwater` (`THA`)** — onto the `#1637` two-surface internal plugin architecture (`ProviderPlugin` in `plugin.py` + `CatalogueBuildPlugin` in `catalogue_build.py`), make each provider package self-contained (1-string rename via a single `PROVIDER_ID` constant and relative intra-package imports), remove all 5 from legacy switchboards, and complete the four `#1644` decoupling cleanups:

1. Move `ExchangeSpec.ana()` out of shared `src/rivretrieve/_internal/authentication.py` into `src/rivretrieve/_internal/providers/br_ana/plugin.py`.
2. Replace the hardcoded 3-provider `Literal["ba_fhmzbih", "fr_hubeau", "th_thaiwater"]` on `RetainedSupportReference.provider_id` in `src/rivretrieve/_internal/acquisition_provenance.py`.
3. Delete stale `src/rivretrieve/_internal/providers/fr_hubeau/rebuild_catalogue.py` (198 lines), its obsolete tests, and its stale documentation section in `docs/maintenance/evidence.md`.
4. Delete dead pre-split HydroPortail / `observations_tr` checks in `src/rivretrieve/_internal/providers/fr_hubeau/generate_catalogue.py` and decouple `fr_hydroportail` from importing `fr_hubeau`.

`#1637` (`#1648`) established the two-surface plugin contracts on 3 pilots (`lt_lhmt`, `dk_vanda`, `cl_dga`) and `#1640` (`#1655`) migrated Batch A. Unlike standard `selection.json` providers, these 5 bespoke providers exercise the four remaining non-USGS catalogue-build shapes in the codebase: reviewed governing-evidence support (`ba_fhmzbih`, `fr_hubeau`, `fr_hydroportail`, `th_thaiwater` — the only 4 providers using `select_catalogue_support`), custom `provider_json_bytes` serialization (`fr_hydroportail`), pre-publication adopted-metadata verification against `build_inputs` (`fr_hubeau`), and receipt-free builds that read files beyond `native.parquet` during `prepare_inputs` (`ba_fhmzbih`, `br_ana`, `fr_hydroportail`, `th_thaiwater`). Adding four small, strictly additive optional hooks to `src/rivretrieve/_internal/catalogues/plugin.py` lets all 5 providers exit the legacy test switchboards cleanly without breaking parallel Waves 2–4 (`#1641`–`#1643`).

## Scope and explicit exclusions

### In scope (5 providers + targeted cleanups)

- **Providers migrated to `plugin.py` + `catalogue_build.py`:**
  - `ba_fhmzbih` (`BIH`, `LiveStages`, `parse`, governing workbook ledger, `catalogue_claims`, `STATION_METADATA_NOTICE`)
  - `br_ana` (`BRA`, `LiveStages`, `parse` + `parse_group`, `required_credentials=("ANA_IDENTIFICADOR", "ANA_SENHA")`, `credential_exchange`, `catalogue_series.describe_catalogue`, `STATION_METADATA_NOTICE`, `STATION_METADATA_FIELDS`)
  - `fr_hubeau` (`FRA`, `LiveStages`, `parse`, partitioned 2-endpoint `FRANCE_ORIGIN_DECLARATIONS`, dynamic `station_metadata_fields_resolver`, custom `station_metadata.py:project_station_metadata`, `uses_input_receipt=True`, governing ledger support, pre-publication `verify_adopted_station_metadata`)
  - `fr_hydroportail` (`FRA`, `LiveStages`, `parse`, custom `station_metadata.py:project_station_metadata`, custom `SourceDescriptions` across `PRODUCTS × VARIANTS`, custom `provider_json_bytes`, governing ledger support)
  - `th_thaiwater` (`THA`, `LiveStages`, `parse` + `parse_group`, empty `STATION_METADATA_FIELDS=()`, governing CSV ledger support)
- **Strictly additive core hooks** in `src/rivretrieve/_internal/catalogues/plugin.py` (and wiring in `src/rivretrieve/_internal/catalogues/cli.py`, `tests/conftest.py`, and `tests/test_catalogue_origin_certification.py`) required to support these 5 providers cleanly without leaving provider-ID switchboards behind.
- **Moving `ExchangeSpec.ana()`** out of `src/rivretrieve/_internal/authentication.py` into `src/rivretrieve/_internal/providers/br_ana/plugin.py`, updating ANA tests to import it from `br_ana.plugin`, and updating core/generic tests to construct synthetic `ExchangeSpec(...)` fixtures.
- **Widening `RetainedSupportReference.provider_id`** in `src/rivretrieve/_internal/acquisition_provenance.py` from `Literal["ba_fhmzbih", "fr_hubeau", "th_thaiwater"]` to a pattern-constrained provider ID type.
- **Deleting `fr_hubeau/rebuild_catalogue.py`**, removing `"rebuild_catalogue.py"` from `MAINTAINER_ROLES` in `tests/test_provider_architecture_contracts.py`, removing obsolete rebuild tests (preserving `test_selected_metadata_body_must_exist` by moving it to `tests/test_fr_hubeau_station_metadata.py`), and removing/updating the stale `## Rebuild Hub’Eau from original responses` section in `docs/maintenance/evidence.md`.
- **Splitting the pre-split `governing_evidence.json.xz` decoder** between `fr_hubeau/generate_catalogue.py` and `fr_hydroportail/generate_catalogue.py` so `fr_hubeau` drops all `observations_tr` / `hydro.eaufrance.fr` / historical-window checks (and unused live-station constants) and `fr_hydroportail` has zero Python imports from `fr_hubeau`.
- **Minor dead-code cleanup in `ba_fhmzbih`**: remove unused `metadata_groups` re-export in `fetch.py`, and unused `EXPECTED_NATIVE_STATION_COUNT`, `WORKBOOK_URL_TEMPLATE`, `refresh_native_table_from_file`, and `CatalogueIssueCode.REFRESH_PAYLOAD_READ_FAILED` in `generate_catalogue.py`.
- **Removing all 5 providers from legacy switchboards** (`tests/test_catalogue_origin_certification.py`, `tests/conftest.py`, `tests/_provenance.py`, `tests/test_catalogue_descriptor.py`, `docs/scripts/coverage_map.py`) and updating all test files referencing `<pid>.declaration` (plus `th_thaiwater/generate_catalogue.py`).
- **Extending contract and mock-archive tests** in `tests/test_provider_plugin_contract.py` and `tests/test_catalogue_build_plugin.py`.

### Explicitly excluded

- Regenerating or mutating any committed `src/rivretrieve/_internal/providers/<pid>/catalogue/*` files.
- Migrating providers owned by Waves 2–4 (`#1641`–`#1643`), migrating/renaming `usgs_nwis` (`#1645`), or removing `_legacy_shim.py` / `publication_identity.py` / `PROVIDER_COUNTRY` / updating `docs/maintenance/provider-ports.md` (`#1646`).
- Modifying `tests/_evidence_selection.py`’s `FULL_VERIFICATION` set (archive coordinator test-collection config, not `src/`).
- Modifying `tests/typecheck/nominal_window_misuse.py`.

## Settled decisions and constraints

### 1. Strictly additive core hooks in `catalogues/plugin.py` and `cli.py`

All additions to `src/rivretrieve/_internal/catalogues/plugin.py` must be optional with backwards-compatible defaults so parallel Waves 2–4 (`#1641`–`#1643`) remain unaffected and rebase cleanly:

- **Governing support resolution (`governing_support_resolver` on `CatalogueBuildPlugin`, default `None`):**
  - Invoked in `select_plugin_build_inputs` to resolve `(family, locations, verifier_location)` (via a small typed dataclass or tuple) from `(provenance, evidence_root)`. When present and non-empty, `select_plugin_build_inputs` calls `select_catalogue_support(provenance, receipt, family=..., locations=..., verifier_location=...)` and attaches `support` to the returned `CatalogueBuildInputs`.
  - Allows deleting `_governing_support_locations` and the entire legacy governing-support block from `tests/conftest.py` (since `ba_fhmzbih`, `th_thaiwater`, `fr_hubeau`, and `fr_hydroportail` are the only 4 providers using it).
- **Pre-publication build-inputs verification (`verify_build_inputs` on `CatalogueBuildPlugin`, default `None`):**
  - Typed `Callable[[PreparedCatalogueInputs, CatalogueBuildInputs], None] | None = None`, invoked in `run_catalogue_cli` after `verify_inputs_for_publish` and before `build` / `publish_catalogue_plugin`.
  - Enables `fr_hubeau` to enforce `verify_adopted_station_metadata(metadata_sources, build_inputs.inputs)` before `build_catalogue_metadata` runs.
- **Custom `provider.json` bytes (`provider_json_bytes: bytes | None = None` on `BuiltCatalogue`):**
  - Forwarded in `publish_catalogue_plugin` to `publish_catalogue_dir(..., provider_json_bytes=built.provider_json_bytes)`.
  - Preserves exact committed `provider.json` byte/SHA-256 parity in `croissant.json` for `fr_hydroportail` (whose committed `provider.json` uses `json.dumps(provider_info, ensure_ascii=False) + "\n"` rather than `sort_keys=True, separators=(",", ":")`). *(Also reusable by `uk_nrfa` in `#1643`.)*
- **Adapter and recording scopes (`adapter_scopes: tuple[str, ...] = ()` and `recording_scopes: tuple[str, ...] = ()` on `EvidenceScopes`):**
  - In `tests/test_catalogue_origin_certification.py:_adapter_input_mark`, when `plugin is not None`, prefer `plugin.evidence_scopes.adapter_scopes` if non-empty; otherwise keep the existing fallback (`certification_scopes` when `uses_input_receipt` is `True`, else `(native_descriptor_scope,)`). This ensures `test_each_provider_build_enforces_the_origin_gate` supplies the ledgers/evidence read by `prepare_inputs` for receipt-free providers (`ba_fhmzbih`, `br_ana`, `fr_hydroportail`, `th_thaiwater`; *also reusable by `pl_imgw` in `#1643`*).
  - In `tests/test_catalogue_origin_certification.py:_plugin_rebuild_params`, when `not plugin.evidence_scopes.uses_input_receipt`, pass `scopes=plugin.evidence_scopes.recording_scopes` to `_catalogue_recording_paths(provider, scopes=...)` so directory scopes collapse identically to the legacy rebuild marks (`br_ana`: `"tests/test_data/br_ana_inventory"`, `"tests/recordings/br_ana"`; `fr_hydroportail`: `"maintenance/catalogue/fr_hydroportail/evidence"`).
- **Descriptor validation:** Extend `validate_catalogue_build_plugin` in `src/rivretrieve/_internal/catalogues/plugin.py` to validate `governing_support_resolver` and `verify_build_inputs` callability and `EvidenceScopes.adapter_scopes` / `recording_scopes` tuple types alongside existing checks.

### 2. Two-surface plugin attachment & 1-string self-containment

- Replace `declaration.py` with `plugin.py` in all 5 provider packages, exporting a single `PROVIDER_ID: Final[ProviderId] = ProviderId("<pid>")`, derived service IDs/policies, and `PLUGIN: Final[ProviderPlugin]` (with ISO-3 `countries` and lazy `LiveStages(stages_loader=...)`).
- Add offline `catalogue_build.py` exporting `CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin]`. Every plugin must declare all its private declarations explicitly in `private_declarations` (including `{f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json"}`), because `tests/_provenance.py` uses `dict(resolved_plugin.private_declarations)` verbatim.
- Replace all absolute intra-package self-imports (`from rivretrieve._internal.providers.<pid>...`) with relative imports, and consolidate repeated provider-ID literals onto `plugin.py:PROVIDER_ID` without altering committed provenance/fact/evidence strings.
- Respect the runtime-vs-maintainer AST import wall (`tests/test_provider_architecture_contracts.py`) and fresh-subprocess lazy discovery check (`tests/test_provider_plugin_contract.py`): `plugin.py` must never eagerly import sibling modules (`config`, `fetch`, `parse`, `series`, `annotations`, `origins`, `generate_catalogue`, `catalogue_build`, `capture`, `inventory`, `catalogue_series`, `station_metadata`).
- Retain `write_catalogue` and `build_catalogue` in each provider’s `generate_catalogue.py` for historical `CodeReference` parity against immutable committed `catalogue/provenance.json` files.
- Keep thin `generate_catalogue.py:main()` wrappers where providers own local refresh/capture modes (`ba_fhmzbih` `--native-payload`/`--native-out`, `br_ana` `--materialize-record`/`--native-out` + `--capture-record`/`--repository-root`, `fr_hubeau` `--hydro-fixture`/`--temp-fixture`/`--native-out`, `th_thaiwater` `--fixture`/`--live`/`--native-out`), preserving existing `argparse` argument validation asserted by provider CLI unit tests before delegating canonical offline publication (`--native` + `--out`) to `run_catalogue_cli(CATALOGUE_PLUGIN, ...)`. When a wrapper accepts provider-specific ledger/recording flags (e.g., `ba_fhmzbih` `--workbook-access-ledger`/`--series-recording`, `th_thaiwater` `--availability-evidence`), either forward them explicitly or verify they resolve to the canonical path under `--evidence-root` rather than silently ignoring out-of-tree overrides.

### 3. Moving `ExchangeSpec.ana()` out of `authentication.py` into `br_ana/plugin.py`

- Delete `ExchangeSpec.ana()` from `src/rivretrieve/_internal/authentication.py` (`L76-L85`).
- Define the ANA `ExchangeSpec` directly in `src/rivretrieve/_internal/providers/br_ana/plugin.py` (keeping it inside `plugin.py` so lazy discovery never imports another sibling module).
- Update ANA-specific tests (`tests/test_br_ana_annotations.py`, `tests/test_br_ana_public_daily.py`, `tests/test_br_ana_public_telemetry.py`) to import it from `br_ana.plugin`. For `tests/test_documentation_examples.py` (which is a shared test subject to `test_shared_tests_do_not_import_builtin_provider_internals` in `tests/test_provider_architecture_contracts.py` and already imports `_AuthenticatedReplay` from `tests.test_br_ana_public_daily`), obtain the ANA exchange URL via `tests.test_br_ana_public_daily` rather than importing `br_ana.plugin` directly.
- Update generic/core tests (`tests/test_internal_authentication.py`, `tests/test_provider_declaration.py`, `tests/test_provider_plugin_contract.py`, `tests/test_shared_execution_scheduler.py`) to construct synthetic `ExchangeSpec(...)` instances directly rather than depending on `br_ana`.

### 4. Replacing the hardcoded 3-provider `Literal` in `acquisition_provenance.py`

- In `src/rivretrieve/_internal/acquisition_provenance.py:108`, replace `provider_id: Literal["ba_fhmzbih", "fr_hubeau", "th_thaiwater"]` on `RetainedSupportReference` with a pattern-constrained provider ID type (`Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]`, matching `_PROVIDER_ID_RE` in `catalogues/plugin.py`).
- Verify `tests/test_catalogue_build_provenance.py` and `tests/test_catalogue_input_selection.py` pass and add coverage that invalid provider IDs (empty, uppercase, path-like) are still rejected while valid synthetic provider IDs are accepted.

### 5. Deleting `fr_hubeau/rebuild_catalogue.py` & decoupling `fr_hubeau` / `fr_hydroportail`

- **Delete `src/rivretrieve/_internal/providers/fr_hubeau/rebuild_catalogue.py`:**
  - Remove `"rebuild_catalogue.py"` from `MAINTAINER_ROLES` in `tests/test_provider_architecture_contracts.py:25`.
  - Relocate `test_selected_metadata_body_must_exist` (`tests/test_fr_hubeau_rebuild_catalogue.py:194-199`, which tests `read_station_metadata_sources` directly) into `tests/test_fr_hubeau_station_metadata.py`, then delete `tests/test_fr_hubeau_rebuild_catalogue.py`.
  - Remove the 6 `rebuild_catalogue`-specific tests in `tests/test_fr_hubeau_generate_catalogue.py` (`L1335-L1496`, `L1631-L1676`) while keeping `refresh_native_table` and `generate_catalogue` tests intact.
  - Remove/update the stale `## Rebuild Hub’Eau from original responses` section in `docs/maintenance/evidence.md` (`L165-L193`).
- **Split pre-split `governing_evidence.json.xz` decoding across `fr_hubeau` and `fr_hydroportail`:**
  - The immutable archive file `maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz` is a pre-split ledger containing all 33,139 pairs across both Hub’Eau (`obs_elab`/`chronique`) and HydroPortail (`observations_tr` + `hydro.eaufrance.fr` `historical_check`) with a global `summary`.
  - **`fr_hubeau/generate_catalogue.py`:** Remove all `observations_tr`, `hydro.eaufrance.fr`, and historical-window statuses/bases/URL checks (plus dead `"obs_tr"` in `HYDRO_PRODUCT_DEFS` at `L759` and unused constants `HYDRO_STATIONS_PARAMS`, `TEMP_STATIONS_PARAMS`, `MIN_LIVE_HYDRO_STATIONS`, `MIN_LIVE_TEMP_STATIONS` at `L508-L514`). Its local decoder decodes only Hub’Eau’s 4 `EXPECTED_PRODUCT_IDS` (`discharge_daily_mean`, `discharge_daily_max`, `stage_daily_max`, `water_temperature_reported`), skipping non-Hub’Eau `product_id`s from the pre-split JSON while still validating top-level schema, duplicate `(code_station, product_id)` detection, and global `summary` count accounting across parsed + skipped pairs against raw `summary` totals so the immutable archive file decodes cleanly; the decoded `AvailabilitySummary` should reflect Hub’Eau’s own status partition cleanly (rather than retaining HydroPortail statuses in `Status`).
  - **`fr_hydroportail/generate_catalogue.py`:** Own a self-contained local decoder for `PRODUCTS` (`discharge_instantaneous`, `stage_instantaneous`) and their `historical_check` (`hydro.eaufrance.fr/stationhydro/ajax/{code_station}/series`) acquisitions from `governing_evidence.json.xz` (skipping Hub’Eau’s 4 products), deleting both Python imports from `fr_hubeau.generate_catalogue` (`L38`, `L331`). Keep the archive consumer path `maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz` and verifier `("verification/fr_hubeau/verify_governing_evidence.py", "main")` unchanged in `origins.py` / `catalogue_build.py` to preserve committed provenance parity.
  - **Availability tests:** Update `tests/test_fr_hubeau_availability.py` (including `test_reviewed_ledger_retains_complete_status_partition`) to exercise Hub’Eau’s daily/temperature products and status partition against `fr_hubeau`’s decoder, move the `discharge_instantaneous` / `hydro.eaufrance.fr` `historical_check` and instantaneous status-partition assertions into `fr_hydroportail` tests, and update `tests/test_fr_hydroportail_catalogue_generation.py` to import from `fr_hydroportail.generate_catalogue` instead of `fr_hubeau.generate_catalogue`.

### 6. Provider-specific catalogue-build subtleties

- **`ba_fhmzbih` (`uses_input_receipt=False`, `catalogue_claims`):**
  - `_prepare_inputs` loads `native.parquet` and `maintenance/catalogue/ba_fhmzbih/inventory/baseline_workbook_access.json` — it must **not** eagerly read `tests/test_data/ba_fhmzbih_metadata_index.recording.json`, because `test_each_provider_build_enforces_the_origin_gate` supplies only `native.parquet` + `baseline_workbook_access.json`.
  - `_build` invokes `build_catalogue(...)` first (failing early on origin mutations before reading the series recording), then computes `catalogue_claims = source_series_claims(...)` from `series_recording_path`.
  - `verify_inputs_for_publish` checks `verify_provenance_recordings(prepared.provenance, evidence_root)`, raw `SERIES_RECORDING_SHA256`, and `read_recording(series_recording_path).request.url == METADATA_URL`.
  - `governing_support_resolver`: reads `baseline_workbook_access.json`, maps `f"workbook:{pair['station_no']}:{pair['product_id']}" -> (pair["response_file"],)` with `family="ba_fhmzbih"` and verifier `("verification/ba_fhmzbih/verify_evidence.py", "main")`.
  - `EvidenceScopes`: `adapter_scopes=("src/rivretrieve/_internal/providers/ba_fhmzbih/catalogue/native.parquet", "maintenance/catalogue/ba_fhmzbih/inventory/baseline_workbook_access.json")`, `full_verification=("ba_fhmzbih",)`.
- **`br_ana` (`uses_input_receipt=False`, `source_describer`, `recording_scopes`):**
  - `_prepare_inputs` reads `capture.json` (allowing `selection_path` override if passed via `--capture-record`), verifies `native.parquet` via `read_native_table` + `verify_native_identity`, loads `telemetry` and `daily` evidence under `tests/recordings/br_ana/` + `correspondence/`, builds full provenance via `with_observation_products(...)`, and sets `native_path` to the verified path so `cli.py` skips redundant re-reading.
  - `verify_inputs_for_publish` calls `verify_provenance_statement_recordings(prepared.provenance, evidence_root)` (statement recordings, not full `.xz` envelope recordings).
  - `source_describer` wraps `catalogue_series.describe_catalogue(artifact, config=source_config())` and `source_config_loader=source_config`.
  - `EvidenceScopes`: `adapter_scopes=("src/rivretrieve/_internal/providers/br_ana/catalogue/native.parquet", "tests/test_data/br_ana_inventory/capture.json", "tests/recordings/br_ana")`, `recording_scopes=("tests/test_data/br_ana_inventory", "tests/recordings/br_ana")`.
  - Keep `if adapter.provider_id == ProviderId("br_ana"): case_native = adapter.generator.project_stations(native)` in `tests/test_catalogue_origin_certification.py:_case_frames` (needed because `br_ana`’s native table contains both `Fluviometrica` and `Pluviometrica` rows).
- **`fr_hubeau` (`uses_input_receipt=True`, partitioned origins, dynamic metadata, `verify_build_inputs`):**
  - `origins=FRANCE_ORIGIN_DECLARATIONS` (2-endpoint dict).
  - `station_metadata_fields=STATION_METADATA_FIELDS` and `station_metadata_fields_resolver` computing `station_metadata_fields(recording_ids)` from `provenance.source_records` (replacing the legacy `if provider == "fr_hubeau":` branch in `tests/_provenance.py:345-353`).
  - `metadata_implementation=("src/rivretrieve/_internal/providers/fr_hubeau/station_metadata.py", "project_station_metadata")`.
  - `supporting_inputs_resolver` converts `origins.station_metadata_supporting_inputs(provenance)` (which returns `fact -> paths`) into `path -> facts` (filtering `fact in provenance.fact_universe` without duplicating static `CATALOGUE_SUPPORTING_INPUTS`).
  - `_prepare_inputs` loads `native.parquet`, `governing_evidence.json.xz`, and `native_capture.json`; when `input_receipt is not None`, it also calls `read_station_metadata_sources(...)` (storing `metadata_sources` in `PreparedCatalogueInputs.extra`), while allowing `input_receipt=None` so receipt-free origin-rejection tests (`test_france_provider_owned_converter_refuses_a_swapped_existing_native_column` at `test_catalogue_origin_certification.py:1399`, whose `@pytest.mark.derived` mark should also include `governing_evidence.json.xz` and `native_capture.json`) keep working. `run_catalogue_cli` (`uses_input_receipt=True`) and `verify_build_inputs` enforce non-null `metadata_sources` and `verify_adopted_station_metadata(metadata_sources, build_inputs.inputs)` before publication.
  - `governing_support_resolver`: extracts `availability_*` acquisitions from `provenance.source_records`, mapping `acquisition_id -> (acquisition.material.filename,)` with `family="fr_hubeau"` and verifier `("verification/fr_hubeau/verify_governing_evidence.py", "main")`.
  - `EvidenceScopes`: `uses_input_receipt=True`, `adapter_scopes=()` (intentionally falls back to `certification_scopes` because the migrated `adapter` fixture passes `catalogue_input_receipt`, causing `_prepare_inputs` to load `station_metadata/sources/fr_hubeau`), `full_verification=("fr_hubeau",)`, and `certification_scopes` explicitly enumerating all 10 scopes from `tests/test_catalogue_origin_certification.py:1858-1871` (because `uses_input_receipt=True` does not auto-merge `_catalogue_recording_paths(...)`).
- **`fr_hydroportail` (`uses_input_receipt=False`, `provider_json_bytes`, `adapter_scopes`, `recording_scopes`):**
  - `_prepare_inputs` loads `native.parquet` (adding `NATIVE_TABLE_REVISION = "eb2b4fcb3a38875329225b7dbe5f949216c01599"` in `fr_hydroportail/origins.py`), `maintenance/catalogue/fr_hydroportail/evidence/*.receipt.json`, and `maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz`, storing `native_bytes` and decoded evidence in `PreparedCatalogueInputs.extra`.
  - `_build` emits `BuiltCatalogue(..., source_descriptions=..., station_metadata=..., metadata_field_catalog=..., provider_json_bytes=(json.dumps(provider_info, ensure_ascii=False) + "\n").encode("utf-8"))`.
  - `metadata_implementation=("src/rivretrieve/_internal/providers/fr_hydroportail/station_metadata.py", "project_station_metadata")`.
  - `verify_inputs_for_publish` preserves both `read_inventory(evidence / "national-tests.body", evidence / "national-tests.receipt.json")` + `native.data.equals(captured.data)` parity (`fr_hydroportail/generate_catalogue.py:362-366`) and `verify_provenance_recordings(prepared.provenance, evidence_root)`.
  - `governing_support_resolver`: extracts `history_*` acquisitions from `provenance.source_records`, mapping `acquisition_id -> (acquisition.material.filename,)` with `family="fr_hubeau"` and verifier `("verification/fr_hubeau/verify_governing_evidence.py", "main")`.
  - `EvidenceScopes`: `adapter_scopes=("src/rivretrieve/_internal/providers/fr_hydroportail/catalogue/native.parquet", "maintenance/catalogue/fr_hydroportail/evidence", "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz")`, `recording_scopes=("maintenance/catalogue/fr_hydroportail/evidence",)`, `full_verification=("fr_hubeau",)`.
- **`th_thaiwater` (`uses_input_receipt=False`, empty `STATION_METADATA_FIELDS=()`, `parse_group`):**
  - Update `th_thaiwater/generate_catalogue.py:62` from `.declaration` to `.plugin` for `_THAIWATER_POLICY`, and keep `ThThaiWaterGraphRoute` re-exported from `th_thaiwater/fetch.py` (`tests/test_thaiwater_source_outcomes.py:27`).
  - `_prepare_inputs` loads `native.parquet` and `maintenance/catalogue/th_thaiwater/inventory/governing_station_product_evidence.csv`.
  - `verify_inputs_for_publish` calls `verify_provenance_recordings` (keep `tests/test_th_thaiwater_acquisition_provenance.py:253` working by passing an empty `tmp_path / "out"` directory to `main()` and targeting the monkeypatched `verify_provenance_recordings` cleanly).
  - `governing_support_resolver`: reads `governing_station_product_evidence.csv`, validates non-conflicting `(evidence_body, evidence_receipt)` per `request_id`, and returns `family="th_thaiwater"` with verifier `("verification/th_thaiwater/verify_governing_evidence.py", "main")`.
  - `EvidenceScopes`: `adapter_scopes=("src/rivretrieve/_internal/providers/th_thaiwater/catalogue/native.parquet", "maintenance/catalogue/th_thaiwater/inventory/governing_station_product_evidence.csv")`, `full_verification=("th_thaiwater",)`.

## Repository facts established during audit

### Provider-by-provider matrix

All 5 providers are `LiveStages`, ship zero `extra_packaged_files`, and use historical `src/rivretrieve/_internal/providers/<pid>/catalogue/native.parquet` paths (no `selection.json`).

| Provider | Country | Credentials | `parse_group` | Origins | `uses_input_receipt` | Custom `station_metadata.py` | Governing support (`build_inputs.support`) | Special hooks |
|---|---|---|---|---|---|---|---|---|
| `ba_fhmzbih` | `BIH` | None | No | Single (`stations`) | `False` | No (5 fields + notice) | Yes (`ba_fhmzbih`, 180 entries) | `catalogue_claims`, `adapter_scopes` |
| `br_ana` | `BRA` | `ANA_IDENTIFICADOR`, `ANA_SENHA` + `credential_exchange` | Yes | Single (`stations`) | `False` | No (34 fields + notice) | No | `source_describer`, `adapter_scopes`, `recording_scopes` |
| `fr_hubeau` | `FRA` | None | No | Partitioned (2 endpoints) | `True` | Yes (50 fields, dynamic resolver + notice) | Yes (`fr_hubeau`, 20,231 entries) | `supporting_inputs_resolver`, `verify_build_inputs` |
| `fr_hydroportail` | `FRA` | None | No | Single (`stations`) | `False` | Yes (4 fields + notice) | Yes (`fr_hubeau`, 2,129 entries) | `provider_json_bytes`, custom `source_descriptions`, `adapter_scopes`, `recording_scopes` |
| `th_thaiwater` | `THA` | None | Yes | Single (`stations`) | `False` | No (`()` empty) | Yes (`th_thaiwater`, 1,650 entries) | `adapter_scopes` |

### Legacy switchboards to update (5 files)
- `tests/test_catalogue_origin_certification.py`: remove all 5 providers from `_adapter`, `_build_declarations`, `_adapter_input_mark` (replacing legacy receipt-free scope branches with `adapter_scopes`), `test_native_composition_root_rebuilds_committed_artifacts_without_network` parametrize list + `br_ana`/`fr_hubeau` body special cases + CLI argv branches, and unused top-level imports (`decode_availability`, `GraphAvailabilityEvidence`, `THAI_AVAILABILITY_EVIDENCE_PATH`, `lzma`, `TypeAdapter`).
- `tests/conftest.py`: remove `"fr_hubeau"` from the `station_metadata_supporting_inputs` check (`L589`) and delete `_governing_support_locations` + the legacy `select_catalogue_support` block (`L649-L703`).
- `tests/_provenance.py`: remove the 4 governing-ledger entries (`L245-L248`) from legacy `private_declarations`, remove `if provider == "fr_hubeau":` (`L345-L353`), and remove `"fr_hubeau"` / `"fr_hydroportail"` from `custom_metadata_impls` (`L411-L415`).
- `tests/test_catalogue_descriptor.py`: remove the `if provider == "fr_hubeau"` fallback branch (`L91-L95`).
- `docs/scripts/coverage_map.py`: remove `"ba_fhmzbih"`, `"br_ana"`, `"fr_hubeau"`, `"fr_hydroportail"`, `"th_thaiwater"` from `_LEGACY_PROVIDER_COUNTRY`.

### Test files referencing `<pid>.declaration` (11 unique files to update to `plugin` / `PLUGIN`)
- `ba_fhmzbih` / `th_thaiwater`: `tests/test_ba_fhmzbih_module.py`, `tests/test_ba_fr_live.py`, `tests/test_catalogue_fixture_isolation.py`, `tests/test_provider_row_withholding.py`, `tests/test_shared_source_request_planning.py`, `tests/test_th_thaiwater_acquisition_provenance.py`, `tests/test_th_thaiwater_live.py`, `tests/test_th_thaiwater_request_planning.py`, `tests/test_thaiwater_source_outcomes.py`.
- `br_ana`: `tests/test_br_ana_request_planning.py`, `tests/test_shared_source_request_planning.py`.
- `fr_hubeau` / `fr_hydroportail`: `tests/test_ba_fr_live.py`, `tests/test_ba_fr_public.py`, `tests/test_provider_row_withholding.py`, `tests/test_shared_source_request_planning.py`.

### Test files referencing `ExchangeSpec.ana()` (8 files to update)
- ANA-specific (import from `br_ana.plugin`): `tests/test_br_ana_annotations.py`, `tests/test_br_ana_public_daily.py`, `tests/test_br_ana_public_telemetry.py` (plus `tests/test_documentation_examples.py` reading the exchange URL via `tests.test_br_ana_public_daily` to respect the shared-test import boundary).
- Core/generic (construct synthetic `ExchangeSpec(...)`): `tests/test_internal_authentication.py`, `tests/test_provider_declaration.py`, `tests/test_provider_plugin_contract.py`, `tests/test_shared_execution_scheduler.py`.

## Open to implementation

- Exact return type/name for `governing_support_resolver` (e.g., frozen `GoverningSupportSpec` dataclass vs. 3-tuple `(family, locations, verifier_location)`).
- Exact constant name for the moved ANA exchange spec in `providers/br_ana/plugin.py` (e.g., `ANA_EXCHANGE_SPEC` vs. `EXCHANGE_SPEC`).
- Exact internal helper factoring inside the split `fr_hubeau` and `fr_hydroportail` local ledger decoders and mock-archive fixtures in `tests/test_catalogue_build_plugin.py`.
- Whether `catalogue_build.py` modules rely on `None` defaults for standard `build_code_reference` / `builder_declaration` / `origins_declaration` / `metadata_fields_declaration` fields or state them explicitly.

## Externally observable evidence of success

1. **Native two-surface attachment for all 5 providers:** `discover_providers()` reports `ba_fhmzbih`, `br_ana`, `fr_hubeau`, `fr_hydroportail`, and `th_thaiwater` as `kind="plugin"`, `has_catalogue_plugin(pid)` is `True` for all 5, and no `declaration.py` remains in any of the 5 packages.
2. **All 4 `#1644` decoupling cleanups landed:**
   - `ExchangeSpec` in `src/rivretrieve/_internal/authentication.py` has no `.ana()` method; ANA’s exchange spec lives in `providers/br_ana/plugin.py` and core tests construct synthetic `ExchangeSpec(...)`.
   - `RetainedSupportReference.provider_id` in `src/rivretrieve/_internal/acquisition_provenance.py` has no hardcoded provider-ID `Literal`.
   - `src/rivretrieve/_internal/providers/fr_hubeau/rebuild_catalogue.py` is deleted, `docs/maintenance/evidence.md` no longer documents it, and `test_selected_metadata_body_must_exist` continues running in `tests/test_fr_hubeau_station_metadata.py`.
   - `fr_hubeau/generate_catalogue.py` contains no `observations_tr` or `hydro.eaufrance.fr` checks, and `fr_hydroportail` has zero Python imports from `fr_hubeau`.
3. **Self-containment & import wall:** Zero absolute intra-package self-imports (`rivretrieve._internal.providers.<pid>`) and a single local `PROVIDER_ID` constant in all 5 packages; fresh-subprocess discovery/metadata tests in `tests/test_provider_plugin_contract.py` confirm zero eager imports of sibling or maintainer modules (using subset assertions `expected <= set(migrated_ids)` so concurrent waves rebase cleanly); AST import-wall tests pass.
4. **Switchboard exit & committed-catalogue validation:** All 5 providers are absent from legacy fallback branches in `tests/test_catalogue_origin_certification.py`, `tests/conftest.py` (including full deletion of `_governing_support_locations`), `tests/_provenance.py`, `tests/test_catalogue_descriptor.py`, and `docs/scripts/coverage_map.py`. All 5 validate cleanly against their unchanged committed `catalogue/*` artifacts via `test_migrated_catalogue_plugins_validate_against_committed_catalogues`.
5. **Logic-only mock-archive coverage:** New tests in `tests/test_catalogue_build_plugin.py` exercise `select_plugin_build_inputs` with `governing_support_resolver` (`RetainedSupportReference` → `RetainedSupportUse`), `BuiltCatalogue.provider_json_bytes`, `CatalogueBuildPlugin.verify_build_inputs`, `EvidenceScopes.adapter_scopes` / `recording_scopes`, and mock-archive CLI round-trips across the distinct Wave 5 provider shapes (`ba_fhmzbih` `catalogue_claims`, `br_ana` `source_describer`, `fr_hubeau` partitioned origins + dynamic metadata + `verify_build_inputs`, `fr_hydroportail` `provider_json_bytes`, `th_thaiwater` empty metadata).
6. **Repository quality gates:** `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, `uv run pytest --logic-only`, and `uv run pytest --collect-only --evidence-plan ...` (confirming exact consumer-scope parity for all 5 providers on `test_native_composition_root_rebuilds_committed_artifacts_without_network` and `test_native_material_identity_matches_committed_provenance_and_bytes`, plus the documented `_prepare_inputs`-aligned origin-gate scopes for `br_ana`, `fr_hubeau`, and `test_france_provider_owned_converter_refuses_a_swapped_existing_native_column`) all pass, with `tests/typecheck/nominal_window_misuse.py` untouched.

## Material risks and limitations

- **Archive-backed certification unavailable locally:** `RivRetrieve/verification-evidence` is not checked out in this workspace, so genuine retained-evidence certification tests (running `tests/test_catalogue_origin_certification.py` and `test_fr_hubeau_availability.py`’s `@pytest.mark.derived` ledger test without `--logic-only`) are blocked locally and must be reported as blocked rather than weakened or substituted. Mock-archive CLI round-trip tests and `--collect-only --evidence-plan` consumer-scope parity checks reduce risk before archive execution.
- **Parallel wave coordination (`#1641`–`#1643`):** Adding optional defaulted fields (`governing_support_resolver`, `verify_build_inputs`, `provider_json_bytes`, `adapter_scopes`, `recording_scopes`) in `catalogues/plugin.py` is strictly backwards-compatible. If `#1643` also introduces `provider_json_bytes` (for `uk_nrfa`) or `adapter_scopes` (for `pl_imgw`), using these matching names ensures trivial rebase/merge; concurrent waves will also remove disjoint provider entries from the same legacy switchboard files and add to subset assertions in `tests/test_provider_plugin_contract.py`.
- **Immutable pre-split `governing_evidence.json.xz` schema:** Both `fr_hubeau` and `fr_hydroportail` local decoders must tolerate the other service’s rows when reading the real 33,139-pair archive file (including verifying `summary.pairs` / `summary.by_status` without rejecting skipped non-owned products). Add synthetic pre-split mixed-ledger fixtures in unit tests for both decoders to verify mixed-service rows decode accurately without needing the private archive.
