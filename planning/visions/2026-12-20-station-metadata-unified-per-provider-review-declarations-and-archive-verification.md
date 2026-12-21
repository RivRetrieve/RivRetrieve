# Station Metadata Redesign: Unified Per-Provider Review Declarations and Archive Verification

- **Associated issue:** [RivRetrieve/RivRetrieve#1425](https://github.com/RivRetrieve/RivRetrieve/issues/1425)
- **Program:** [RivRetrieve/RivRetrieve#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423) (replaces legacy review contract from [#1385](https://github.com/RivRetrieve/RivRetrieve/issues/1385); builds on settled v4 metadata model from [#1424](https://github.com/RivRetrieve/RivRetrieve/issues/1424))
- **Verified baselines:**
  - `RivRetrieve` on `main` at `4bbf0c576ce41dde3a63223b9791d06d313a8e1d` (31 built-in providers in `BUILTIN_PROVIDER_IDS`, v4 `StationMetadataField` and `QuantityParseRule` merged under `#1424`)
  - `verification-evidence` on `main` at `4f54896`
- **Completion statement:** Implementing and verifying this vision completes `#1425` and unblocks `#1426` and `#1427`. Publishing this vision leaves `#1425` open.

## Problem and Desired Outcome

With `#1424` merged, RivRetrieve's v4 station metadata model (`StationMetadataField` + `QuantityParseRule` in `src/rivretrieve/_internal/catalogues/station_metadata.py`) supports both harmonized shared core columns and typed, verbatim native provider-specific columns (`core_column=None`).

In `verification-evidence` and `RivRetrieve`'s metadata contract tests, however, station metadata review declarations have drifted across incompatible locations, schemas, and hardcoded provider lists:

1. **Split, duplicated, and missing declarations.** Across the 31 built-in providers, 15 appear only in shared `declarations/station_metadata/review.json`, 9 appear only in embedded `station_metadata_review` blocks inside `declarations/<provider>/catalogue.json`, 3 (`ar_ina`, `cl_dga`, `si_arso`) are duplicated in both places, and 4 (`dk_vanda`, `fi_syke`, `nl_rws`, `pe_senamhi`) have no station metadata review anywhere.
2. **Schema drift across dialects.** Embedded `station_metadata_review` blocks have already diverged into multiple incompatible shapes (`field` vs. `source_field`, `scope` vs. `source_scope`, `datum: {"field": ...}` vs. `datum_field`, `withheld_fields` as structured objects vs. bare strings vs. absent-role placeholders, ad-hoc `extra_fields`, and omitted `publication_basis`/`limitations`).
3. **Hardcoded provider lists and stale entries.** `verification-evidence/tests/source/test_station_metadata_sources.py` checks only a hardcoded 11-provider tuple (including removed `jp_mlit`), `declarations/station_metadata/review.json` still carries removed `jp_mlit` and `za_dws`, and `RivRetrieve/tests/test_station_metadata.py` uses a 12-way nested `if/else` dispatch table to locate each provider's review declaration.
4. **No v4 extra-field governance.** Legacy `review.json` only knew the 4 v3 attribute roles and string `inline_unit`; it cannot validate v4 `dtype`, `core_column=None` extra columns, `parse_rule`, or `datum_dtype`.

**Desired outcome:** Establish one uniform, schema-validated per-provider station metadata review contract (`declarations/<provider>/station_metadata.json` in `verification-evidence`, staged uniformly at `maintenance/catalogue/<provider>/station_metadata.json`), populate v4 review declarations for all **31 built-in providers**, replace all hardcoded provider tuples and dispatch tables with dynamic checks against `BUILTIN_PROVIDER_IDS`, remove stale `jp_mlit` and `za_dws` active review entries, and document the contract for maintainers — while keeping `main` and `verify.py` green across the bounded `#1425` → `#1426` cutover window until `#1426` switches all 31 providers in `RivRetrieve` to v4 and deletes legacy `review.json`.

## Verified Repository Facts

### Built-in provider matrix (`RivRetrieve@4bbf0c57` & `verification-evidence@4f54896`)

- **31 built-in providers** in `src/rivretrieve/_internal/provider_manifest.py` (`BUILTIN_PROVIDER_IDS`):
  - **15 in `review.json` only:** `au_bom`, `ba_fhmzbih`, `br_ana`, `ca_eccc`, `ch_foen`, `cz_chmi`, `de_pegelonline`, `fr_hubeau`, `fr_hydroportail`, `lt_lhmt`, `no_nve`, `pl_imgw`, `th_thaiwater`, `uk_nrfa`, `usgs_nwis`.
  - **9 in `declarations/<provider>/catalogue.json` (`station_metadata_review`) only:** `at_ehyd`, `be_wal`, `bg_nimh`, `co_ideam`, `ee_est`, `ie_opw`, `it_arpae`, `it_bolzano`, `it_piemonte`.
  - **3 in both `review.json` and `catalogue.json`:** `ar_ina`, `cl_dga`, `si_arso`.
  - **4 in neither:** `dk_vanda`, `fi_syke`, `nl_rws`, `pe_senamhi`.
- **Why embedding in `catalogue.json` does not fit:**
  - 13 built-in providers (`ba_fhmzbih`, `br_ana`, `ca_eccc`, `cz_chmi`, `de_pegelonline`, `fr_hubeau`, `fr_hydroportail`, `lt_lhmt`, `nl_rws`, `no_nve`, `pl_imgw`, `th_thaiwater`, `usgs_nwis`) have no `declarations/<provider>/catalogue.json` at all; `au_bom` and `fi_syke` keep `catalogue.json` under `maintenance/catalogue/<p>/official/`; `ch_foen` uses `declarations/ch_foen/official_catalogue.json`; `uk_nrfa` has a bespoke 2 KB `declarations/uk_nrfa/catalogue.json` with a different schema (`metadata_fields`, `altitude_datum_rule`) used by `test_nrfa_catalogue.py`.
  - Existing `declarations/<provider>/catalogue.json` selection/capture manifests reach **1.3–3.2 MB** (`ie_epa` 3.18 MB, `si_arso` 1.53 MB, `pe_senamhi` 1.33 MB, `ie_opw` 1.32 MB, `de_bayern` 717 KB, `at_ehyd` 533 KB).
- **Removed providers still in active review files:** `jp_mlit` and `za_dws` appear in `declarations/station_metadata/review.json` and `tests/test_station_metadata_review.py`; `jp_mlit` is also in `tests/source/test_station_metadata_sources.py` (including `test_mlit_inline_units_have_retained_station_specification_witnesses`), `tests/source/conftest.py` (`_PROVIDER_SCOPED_TESTS`), and `tests/test_metadata_collection.py:56`.
- **Existing drift between `review.json` / `catalogue.json` and `origins.py` (hidden by the 11-provider tuple):**
  - `source_scope` mismatches: `review.json` writes `"scope": "native"` on `br_ana`, `ca_eccc`, `de_pegelonline`, `no_nve`, and `usgs_nwis` where `origins.py` uses `source_scope=None`; `bg_nimh`, `it_arpae`, and `it_piemonte` omit `source_scope` in `catalogue.json` where `origins.py` sets explicit scopes (`registar_xmc_nimh_2025`, `arpae_station_registry`, `arpa_piemonte_hydro_registry`).
  - `ch_foen` drift: `review.json` has 4 entries using `scope="station_reference_page"`, while `ch_foen/origins.py` has 6 entries using `scope="station_page"` plus two `station_api` entries (`name`, `riverName`).
  - `fr_hubeau` drift: `review.json` has 10 entries omitting scopes on `libelle_station` (`temperature/station`), `libelle_cours_eau` (`temperature/station`), `superficie_topo`, and `superficie_reelle`, versus 12 scoped entries in `fr_hubeau/origins.py`.
  - `si_arso` support-fact split: `review.json` and `declarations/si_arso/catalogue.json` place `source.station.spisek_registry` and `source.station.q_stats_rescue` under `required_support_facts`, whereas `si_arso/origins.py` binds them in `source_facts` (not `support_facts`).
  - `fr_hubeau` `altitude_site` datum vs. v4 `StationMetadataField`: `altitude_site` (`hydrometrie/referentiel/sites`) has unknown unit (`unit=None`, so `core_column=None` in v4) alongside `code_systeme_alti_site`, while `StationMetadataField.__post_init__` forbids `datum_field` unless `core_column == "elevation_m"`.
  - `ba_fhmzbih` and `ie_opw` inline units: v3 declarations set `unit=None, inline_unit="km²"`, whereas v4 `core_column="drainage_area_km2"` requires `source_unit="km²"` alongside `parse_rule` (`inline_suffix="km²"`).
  - `co_ideam` `Altitud` also has `unit=None` (alongside `br_ana` and `fr_hubeau` unknown-unit quantities).
- **7 unmerged in-flight ports on `verification-evidence@4f54896`:** `de_bayern`, `de_niwis`, `de_rlp`, `ie_epa`, `il_iwa`, `is_imo`, `uk_ea`. All 7 carry `station_metadata_review` in `declarations/<provider>/catalogue.json`, and 6 of them (all except `ie_epa`) also have entries in `declarations/station_metadata/review.json`. Notably, `tests/test_de_bayern_catalogue_evidence.py:74` and `tests/test_de_niwis_catalogue_evidence.py:62` currently read `declarations/station_metadata/review.json`.

### Key touchpoints across both repositories

- **`verification-evidence`:**
  - `declarations/station_metadata/review.json` (26 entries: 18 built-in, 6 unmerged in-flight, 2 removed)
  - `declarations/<provider>/catalogue.json` (12 built-in providers currently embed `station_metadata_review`)
  - `archive/test_bindings.py` (`DECLARATION_BINDINGS`)
  - `verify.py` (`PRIVATE_TESTS`, cohort triggers around `maintenance/catalogue/station_metadata/review.json`)
  - `tests/source/test_station_metadata_sources.py` (hardcoded 11-provider tuple + `pl_imgw`, `jp_mlit`, and `ba_fhmzbih` witness checks)
  - `tests/source/conftest.py` (`_PROVIDER_SCOPED_TESTS` for `jp_mlit`)
  - `tests/source/test_cl_dga_catalogue.py` (`:119-139`), `tests/source/test_co_ideam_catalogue.py` (`:186-205`), and `tests/source/test_swiss_metadata_baseline.py` (`:13-33`)
  - `tests/test_station_metadata_review.py`, `tests/test_metadata_collection.py`, `tests/test_verify.py`, and built-in `tests/test_<provider>_catalogue_evidence.py` (`be_wal`, `bg_nimh`, `cl_dga`, `co_ideam`, `ee_est`, `ie_opw`, `it_arpae`, `it_bolzano`, `si_arso`)
- **`RivRetrieve`:**
  - `src/rivretrieve/_internal/catalogues/station_metadata.py` (`StationMetadataField`, `QuantityParseRule`, and `#1424` v4 rules)
  - `src/rivretrieve/_internal/provider_manifest.py` (`BUILTIN_PROVIDER_IDS`)
  - `tests/test_station_metadata.py` (`test_metadata_declarations_cover_providers_without_unreviewed_names`, hardcoded 12-way `if/else` dispatch table)
  - `docs/maintenance/evidence.md` (and handoff notes feeding `#1427`'s full `docs/maintenance/provider-ports.md` refresh)

## Settled Design Decisions

### 1. Dedicated per-provider file and uniform staging path

- Every built-in provider has one dedicated, lightweight (~1–5 KB) review declaration in `verification-evidence`:
  - **Repository path:** `declarations/<provider>/station_metadata.json`
  - **Staged consumer path:** `maintenance/catalogue/<provider>/station_metadata.json`
- Register a uniform `DeclarationBinding` in `archive/test_bindings.py` for every built-in provider mapping `maintenance/catalogue/<provider>/station_metadata.json` ↔ `declarations/<provider>/station_metadata.json`, and update `verify.py` so requesting any `maintenance/catalogue/<provider>/station_metadata.json` selects the `station_metadata` private verification cohort.
- Extract and remove the embedded `station_metadata_review` block from the 12 built-in providers' `declarations/<provider>/catalogue.json` files so `declarations/<provider>/station_metadata.json` is the single source of truth for station metadata reviews across all 31 built-in providers.

### 2. Strict versioned v4 schema and governance policy

Define one strict, versioned JSON schema (`schema_version`) validated by synthetic tests in `verification-evidence` with **closed-object validation** (rejecting unknown keys so dialects cannot drift again). Retire legacy v3 keys (`role`, `field`, `scope`, `outcome`, `inline_unit`, `inline_unit_rule`, `inline_unit_support`). Field keys and cross-field invariants mirror v4 `StationMetadataField` and `QuantityParseRule` 1:1 (`src/rivretrieve/_internal/catalogues/station_metadata.py`):

- **Provider-level fields (closed set):**
  - `schema_version` (integer)
  - `provider_id` (matching the `<provider>` directory name)
  - `publication_basis` (required non-empty string documenting the disclosure/redistribution basis for packaged station metadata)
  - `limitations` (required non-empty list of strings documenting source boundaries, missing fields, caveats, or disclosure limits)
  - `fields` (list of approved field entries; may be empty for zero-field providers such as `fr_hydroportail` and `th_thaiwater`)
  - `withheld_fields` (list of intentionally withheld real upstream fields/endpoints; may be empty)
  - Optional retained-evidence metadata inherited from `review.json`: `new_support_documents`, `retained_support`, `source_coverage`
- **Approved field entry (`fields[]`, closed set):**
  - `source_field` (verbatim native name)
  - `dtype` (canonical v4 Polars scalar or single-level `List(<scalar>)` dtype string matching `StationMetadataField`)
  - `core_column` (`"station_name" | "water_body_name" | "drainage_area_km2" | "elevation_m" | null`)
  - `source_scope` (`str | null`, default `null`)
  - `source_unit` (`str | null`, default `null`)
  - `parse_rule` (`null` or closed object mirroring `QuantityParseRule`: `inline_suffix`, `decimal_separator`, `strip_whitespace`, `thousands_separator`)
  - `datum` (`str | null`, mutually exclusive with `datum_field`)
  - `datum_field` (`str | null`, mutually exclusive with `datum`)
  - `datum_dtype` (`str | null`, valid only with `datum_field`, restricted to `CORE_DATUM_DTYPES`)
  - `required_support_facts` (list of unit/meaning provenance fact names matched against `field.support_facts`, default `[]`)
  - `required_datum_support` (list of provenance fact names matched against `field.datum_support`, default `[]`, required non-empty whenever `datum` or `datum_field` is set)
  - `reason` (optional string for straightforward unitless native pass-through columns; **required** non-empty whenever a field asserts a `source_unit`, `datum`/`datum_field`, `parse_rule`, or operates under restricted disclosure)
  - Optional inherited per-field evidence links: `support`, `retained_source`
- **Cross-field invariants matching `StationMetadataField.__post_init__`:**
  - `core_column in ("station_name", "water_body_name")` requires `dtype in ("String", "List(String)")`.
  - `core_column in ("drainage_area_km2", "elevation_m")` requires a known convertible `source_unit` (`AREA_UNIT_TO_KM2` / `LENGTH_UNIT_TO_M`) and a numeric or `String` `dtype`.
  - `parse_rule` is valid only when `dtype == "String"` and `core_column in ("drainage_area_km2", "elevation_m")`.
  - `datum`, `datum_field`, `datum_dtype`, and `required_datum_support` are valid only when `core_column == "elevation_m"`.
- **Uniform strict parity on every declared field (both shared core and `core_column=null` extra columns):**
  - Every `StationMetadataField` in `origins.STATION_METADATA_FIELDS` must match an approved entry in `declarations/<provider>/station_metadata.json` with exact equality on `(source_field, source_scope, core_column, dtype, source_unit, parse_rule, datum, datum_field, datum_dtype)` (with no duplicate `(source_scope, source_field)` pairs), and must satisfy `set(required_support_facts) <= set(field.support_facts)` and `set(required_datum_support) <= set(field.datum_support)`.
- **`withheld_fields[]` semantics:**
  - Strictly records **real upstream fields or endpoints intentionally withheld** (`field`, `reason`, optional `source_scope`).
  - Validated as disjoint from approved `(source_scope, source_field)` entries in `fields`.
  - Never used to record absent core roles when the agency does not publish a concept (those belong in `limitations`).

### 3. Dynamic verification across all `BUILTIN_PROVIDER_IDS`

- **`verification-evidence/tests/source/test_station_metadata_sources.py`:**
  - Discover built-in providers dynamically from `BUILTIN_PROVIDER_IDS` in `--reviewed-code-checkout`'s `src/rivretrieve/_internal/provider_manifest.py` without opening retained evidence or importing runtime provider fetch modules during collection (preserving `tests/test_metadata_collection.py`'s source-free collection invariant).
  - Attach per-provider staging marks (e.g. via `pytest.param(..., marks=pytest.mark.governing(f"maintenance/catalogue/{provider}/station_metadata.json"))` in `pytest_generate_tests`) so `verify.py` stages each selected provider's declaration automatically during `private-test-selection`.
  - Verify exact parity between each provider's `origins.STATION_METADATA_FIELDS` and its `declarations/<provider>/station_metadata.json`.
  - Consolidate duplicated inline `station_metadata_review` parity assertions out of built-in per-provider source tests (`test_cl_dga_catalogue.py`, `test_co_ideam_catalogue.py`) into the shared verifier, and update `test_swiss_metadata_baseline.py`, `test_bosnia_inline_area_units_match_each_adopted_publisher_value`, `tests/test_metadata_collection.py` (updating its synthetic checkout fixture for `BUILTIN_PROVIDER_IDS` and removing the retired `jp_mlit` case), and built-in `tests/test_*_catalogue_evidence.py` unit tests to read `declarations/<provider>/station_metadata.json`.
- **`RivRetrieve/tests/test_station_metadata.py`:**
  - Retire the 12-way hardcoded `if/else` dispatch table in `test_metadata_declarations_cover_providers_without_unreviewed_names`, replacing it with a uniform per-provider convention (`maintenance/catalogue/<provider>/station_metadata.json`) plus a clearly isolated, temporary transition branch for not-yet-migrated v3 `MetadataField` providers until `#1426` flips all 31 providers and deletes the transition branch. Note that zero-field providers (`fr_hydroportail`, `th_thaiwater`) have `STATION_METADATA_FIELDS = ()`, so the transition guard must not treat vacuous `all(isinstance(f, StationMetadataField) for f in ())` as already migrated while their `CATALOGUE_BUILD_DECLARATIONS` still point at legacy `review.json`.

### 4. All 31 built-in declarations, v4 mapping rules, removed providers, and cutover boundary

- **All 31 built-in providers authored in `#1425`:**
  - Populate `declarations/<provider>/station_metadata.json` for every provider in `BUILTIN_PROVIDER_IDS` (31 files):
    - **Reconcile `source_scope` and `required_support_facts` against `origins.py`:** use `source_scope: null` for unscoped providers (retiring legacy `"scope": "native"` placeholders), exact `origins.py` scope names for scoped providers (`bg_nimh`, `it_arpae`, `it_piemonte`, `ch_foen`'s `station_page` + `station_api`, and all 12 scoped `fr_hubeau` fields), and place only unit/meaning `support_facts` in `required_support_facts` (moving `si_arso`'s `source.station.spisek_registry` / `source.station.q_stats_rescue` out of `required_support_facts`, as they live in `source_facts`).
    - **Apply `#1424`'s settled v4 `core_column` and `parse_rule` rules consistently so `#1425` and `#1426` agree verbatim:**
      - *Unknown-unit quantities:* `br_ana` (`Area_Drenagem`, `Altitude`), `co_ideam` (`Altitud`), and `fr_hubeau` (`superficie_topo`, `superficie_reelle`, `altitude`, `altitude_site`) take `core_column = null, source_unit = null`. For `fr_hubeau` `hydrometrie/referentiel/sites`, declare `code_systeme_alti_site` as a standalone `core_column = null` field in that scope (since v4 `StationMetadataField` restricts `datum_field` to `core_column = "elevation_m"`), preserving the exact site vertical-reference code and its limitation verbatim.
      - *Primary aliases and total-vs-component areas:* only the primary name (`de_pegelonline` `longname`, `water_longname`) and total/gross drainage area (`ca_eccc` `DRAINAGE_AREA_GROSS`, `usgs_nwis` `drain_area_va`, `no_nve` `drainageBasinArea`) target `core_column`; secondary aliases (`shortname`, `water_shortname`) and partial/contributing/transfer areas (`DRAINAGE_AREA_EFFECT`, `contrib_drain_area_va`, `drainageBasinAreaNorway`, `transferAreaIn`, `transferAreaOut`) take `core_column = null`.
      - *Multi-scope and co-equal distinct water-body fields:* distinct scopes (`at_ehyd`, `ch_foen`, `fr_hubeau`, `it_bolzano`, `si_arso`) and co-equal distinct water-body fields (`no_nve` `riverName`/`lakeName`/`reservoirName`, `fi_syke` `VesalNimi`/`PaaVesalNimi`, `fr_hubeau` `temperature/station` `libelle_cours_eau`/`libelle_masse_eau`) all target the shared `core_column` so `build_station_metadata_v4` populates core when unambiguous per station and leaves core `null` on conflict while retaining every native column verbatim in `extra`.
      - *Inline-unit and padded string quantities:* migrate v3 `(unit=None, inline_unit="km²")` on `ba_fhmzbih` (`metadata_CATCHMENT_SIZE`) and `ie_opw` (`CATCHMENT_SIZE`), plus string-encoded quantities (`ch_foen`, `pl_imgw`, `usgs_nwis` `alt_va`, etc.), to v4 `source_unit` + `parse_rule` (`QuantityParseRule`) matching `#1424`.
      - *`dtype`s:* preserve exact packaged v3 `source_dtype`s (and `datum_dtype` where `datum_field` is present, such as `Int64` for `fr_hubeau` `code_systeme_alti_site`).
    - **Backfill the 4 currently unreviewed built-in providers (`dk_vanda`, `fi_syke`, `nl_rws`, `pe_senamhi`)** strictly from their existing `origins.py`, packaged catalogues, and retained evidence — without inventing new permissions, units, datums, or unverified extra fields.
- **Removed providers (`jp_mlit`, `za_dws`):**
  - Remove `jp_mlit` and `za_dws` from `declarations/station_metadata/review.json`, `tests/test_station_metadata_review.py`, `tests/source/test_station_metadata_sources.py` (removing `test_mlit_inline_units_have_retained_station_specification_witnesses`), `tests/source/conftest.py` (`_PROVIDER_SCOPED_TESTS`), and `tests/test_metadata_collection.py`.
  - Leave historical archive collections, manifests, and `test_za_dws_source_conformance.py` archive records untouched per `verification-evidence/AGENTS.md`.
- **Bounded retention of legacy `review.json` until `#1426`:**
  - Because `#1426` migrates all 31 built-in providers in `RivRetrieve` from v3 `MetadataField` to v4 `StationMetadataField` and rebuilds packaged catalogues/provenance in a single pass, `#1425` keeps legacy `declarations/station_metadata/review.json` (and its `DeclarationBinding`) temporarily in place for the `#1425` → `#1426` handoff so `RivRetrieve@main` and `verify.py` stay green until `#1426` lands.
  - `#1425` ensures the v4 per-provider parity verifier handles the transition cleanly (validating all 31 `declarations/<provider>/station_metadata.json` files synthetically and enforcing strict v4 parity on any provider declaring `StationMetadataField`, while keeping v3 `MetadataField` providers green via bounded transition handling until `#1426` flips them and deletes `review.json`, legacy bindings, and the temporary transition code).
- **7 unmerged in-flight ports untouched until `#1432`:**
  - Leave `de_bayern`, `de_niwis`, `de_rlp`, `ie_epa`, `il_iwa`, `is_imo`, and `uk_ea` untouched on their existing `catalogue.json` (and, where present, `review.json` / `test_*_catalogue_evidence.py`) declarations during `#1425`. They will be ported onto the unified contract once the main campaign completes (`#1432`).
  - Note for `#1426`: when `#1426` retires `declarations/station_metadata/review.json`, decouple `tests/test_de_bayern_catalogue_evidence.py:74` and `tests/test_de_niwis_catalogue_evidence.py:62` from `review.json` (leaving their `catalogue.json` blocks intact for `#1432`).

### 5. Maintainer documentation contract

- Update `verification-evidence/README.md` (and any concise contract doc under `verification-evidence/docs/`) to document the unified `declarations/<provider>/station_metadata.json` schema, disclosure/withheld rules, `DECLARATION_BINDINGS` wiring, and dynamic parity verification flow.
- Add concise contract notes/updates in `RivRetrieve`'s `docs/maintenance/evidence.md` where needed to reflect the new per-provider declaration path and feed cleanly into `#1427`'s full `docs/maintenance/provider-ports.md` and narrative documentation refresh.

## Scope Boundaries

- **In scope (`#1425`):**
  - Unified v4 per-provider review declaration schema + strict validator + synthetic unit tests in `verification-evidence`.
  - All 31 built-in providers' `declarations/<provider>/station_metadata.json` files (migrated + 4 backfilled), extracting and removing embedded `station_metadata_review` from the 12 built-in `declarations/<provider>/catalogue.json` files.
  - Uniform `DECLARATION_BINDINGS`, `verify.py` cohort selection, dynamic `BUILTIN_PROVIDER_IDS` discovery in `tests/source/test_station_metadata_sources.py`, updated `tests/test_metadata_collection.py` / `tests/test_verify.py` / `tests/source/test_swiss_metadata_baseline.py` / built-in `tests/test_*_catalogue*.py`.
  - Removal of stale `jp_mlit` and `za_dws` entries from active review declarations and parity tests.
  - Replacing the hardcoded 12-way dispatch table in `RivRetrieve/tests/test_station_metadata.py` with the uniform per-provider convention (with bounded v3 transition guard until `#1426`).
  - Concise maintainer contract documentation in `verification-evidence` and handoff alignment in `docs/maintenance/evidence.md`.
- **Out of scope (owned by sibling Efforts):**
  - `#1426` — migrating the 31 built-in providers' `origins.py`, 7 custom `station_metadata.py` modules, packaged catalogues, and `provenance.json` to v4, deleting legacy `declarations/station_metadata/review.json`, removing `_metadata_v3_shim.py` and the temporary v3 transition branch in tests.
  - `#1427` — full user/maintainer documentation rewrite (`docs/station-metadata.md`, `docs/maintenance/provider-ports.md`, provider-column documentation policy).
  - `#1428`–`#1431` — auditing upstream APIs to expose additional provider-specific extra metadata columns across the 31 built-in providers.
  - `#1432` — porting the 7 unmerged in-flight provider branches (`de_bayern`, `de_niwis`, `de_rlp`, `ie_epa`, `il_iwa`, `is_imo`, `uk_ea`) once the campaign completes.

## Hard Constraints

- **Source fidelity:** preserve source facts, units, datums, unknowns, placeholders, and limitations verbatim. Never infer units, datums, translations, or disclosure permissions when migrating or backfilling the 31 declarations.
- **Evidence security and archive immutability:** keep controlled source bodies, private paths, and credentials out of `RivRetrieve`; never invent archive collection membership for Git-authored declarations; never delete historical archive collections, manifests, or acceptance records.
- **Zero breakage across the `#1425` → `#1426` window:** both repositories' test suites and `verify.py` must pass against `RivRetrieve@main` (pre-`#1426` v3 providers) and cleanly enforce strict v4 parity on `StationMetadataField` declarations as `#1426` lands.
- **Source-free collection:** `tests/source/test_station_metadata_sources.py` must never open retained evidence or import runtime fetch modules during `--collect-only`.
- **Negative typecheck fixture:** do not suppress or modify `tests/typecheck/nominal_window_misuse.py`.

## Open to Implementation

- Exact Pydantic model / validator module placement and helper organization inside `verification-evidence` (e.g. under `archive/` vs. `verification/`).
- Exact transition mechanics in `test_station_metadata_sources.py`, `verify.py`, and `RivRetrieve/tests/test_station_metadata.py` that keep pre-`#1426` v3 providers green while exercising strict v4 `StationMetadataField` parity end-to-end (including synthetic v4 parity tests) and remain trivial for `#1426` to delete.
- Organization of the two retained provider-specific witness checks currently co-located in `test_station_metadata_sources.py` (`pl_imgw` GRDC workbook check and `ba_fhmzbih` inline-unit witness check).
- Exact `verify.py` trigger matching for `maintenance/catalogue/<provider>/station_metadata.json` requirements.

## Externally Observable Evidence of Success

1. Every provider in `BUILTIN_PROVIDER_IDS` (all 31) has a schema-valid `declarations/<provider>/station_metadata.json` in `verification-evidence` with non-empty `publication_basis` and `limitations`, strict v4 field entries (`source_field`, `dtype`, `core_column`, `source_scope`, `source_unit`, `parse_rule`, `datum`/`datum_field`/`datum_dtype`, support facts), and real-field-only `withheld_fields` disjoint from `fields`.
2. None of the 12 built-in providers' `declarations/<provider>/catalogue.json` files retain a duplicate embedded `station_metadata_review` block; all 7 unmerged in-flight ports (`de_bayern`, `de_niwis`, `de_rlp`, `ie_epa`, `il_iwa`, `is_imo`, `uk_ea`) remain undisturbed on their existing `catalogue.json` blocks.
3. `jp_mlit` and `za_dws` are absent from active review declarations, `tests/test_station_metadata_review.py`, `tests/source/test_station_metadata_sources.py`, `tests/source/conftest.py`, and `tests/test_metadata_collection.py`, while historical archive collections remain intact.
4. `verification-evidence/tests/source/test_station_metadata_sources.py` dynamically parametrizes over all `BUILTIN_PROVIDER_IDS` read from `--reviewed-code-checkout` (verified by `tests/test_metadata_collection.py` with source-free collection) and enforces strict v4 field parity (both core and `core_column=None` extra columns, `parse_rule`, `datum_dtype`, and required support facts) — proven by synthetic v4 parity tests as well as against current `RivRetrieve@main`.
5. `DECLARATION_BINDINGS` and `verify.py` uniformly bind and trigger on `maintenance/catalogue/<provider>/station_metadata.json` for all 31 built-in providers while preserving legacy `review.json` binding until `#1426` retires it.
6. `RivRetrieve/tests/test_station_metadata.py` no longer contains the hardcoded 12-way `if/else` dispatch table; instead it checks the uniform per-provider convention (with a bounded v3 transition guard marked for removal in `#1426`).
7. Both repositories' verification suites pass cleanly:
   - In `verification-evidence`: `uv run --isolated --frozen python -B -m pytest -q` (and `verify.py` smoke/unit coverage including `tests/test_verify.py`, `tests/test_metadata_collection.py`, `tests/test_station_metadata_review.py`, and all `tests/test_*_catalogue_evidence.py`).
   - In `RivRetrieve`: `uv run pytest --logic-only`, `uv run ruff format --check`, `uv run ruff check`, and `uv run ty check src`.
8. Maintainer documentation in `verification-evidence` (and aligned notes in `RivRetrieve/docs/maintenance/evidence.md`) accurately describes the unified `declarations/<provider>/station_metadata.json` contract and verification workflow.
