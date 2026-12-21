# de_bayern station metadata alignment

- **Parent vision:** [Station metadata alignment for paused provider-port branches](2026-12-22-station-metadata-align-paused-provider-port-branches.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432) (this vision covers `de_bayern` only; it does not complete `#1432` on its own)
- **Port records:** Port issue [#876](https://github.com/RivRetrieve/RivRetrieve/issues/876), public PR [#1317](https://github.com/RivRetrieve/RivRetrieve/pull/1317) (`port/de-bayern`), Step 8 [#1226](https://github.com/RivRetrieve/RivRetrieve/issues/1226), follow-up merge Effort [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541)

Follow all shared policies, branch rules, and verification requirements in the parent vision. This document captures `de_bayern`-specific starting facts and audit targets.

## Verified starting state

- **Public branch:** `origin/port/de-bayern` at `7af671c9`, merge-base `3a8be0e9` (26 commits behind `origin/main` `8542c561`, 40 commits ahead; predates `it_piemonte`, `it_bolzano`, and all v4 redesign/audit commits).
- **Current metadata (v3):**
  - `origins.py` imports removed `MetadataField`; `station_metadata.py` imports removed `build_station_metadata`, `merge_scoped_metadata`, and `SOURCE_METADATA_SCHEMA`.
  - Uses English-renamed columns in `native.parquet` (`station_name`, `water_body`, `drainage_area_km2`, `gauge_zero_m`, `gauge_zero_unit`, `operator`, `municipality`, `district`, `river_km_raw`, `easting_utm32n`, `northing_utm32n`) rather than verbatim German Stammdaten / LfUMap field names.
  - Core columns fill `station_name` and `water_body_name` from LfUMap pointers `n` and `g`, `drainage_area_km2` from `Einzugsgebiet`, and `elevation_m` + `elevation_datum` from `Pegelnullpunktshöhe` (verbatim datum labels `m NHN (DHHN2016)`, `m NN (DHHN12)`, `m NN (Alt_System)`). The 25 water-temperature-only stations have no area or elevation.
  - Packaged catalogue is format 3 with no `metadata_fields.json`.
- **Trial merge conflicts against `origin/main`:** 12 files (`README.md`, `docs/station-metadata.md`, and 10 test files: `test_catalogue_descriptor`, `test_catalogue_lazy_pushdown`, `test_catalogue_origin_certification`, `test_discovery`, `test_documentation`, `test_frequency`, `test_provider_service_policies`, `test_reference_contracts`, `test_station_metadata`, `test_station_metadata_areas`), plus broken removed imports. The branch's edits to `engine.py` and `window_planning.py` merge cleanly; verify they remain compatible with current `main`.
- **Archive state:** `verification-evidence` `origin/main` has `declarations/de_bayern/catalogue.json` with an embedded v3 `station_metadata_review`, and lists `de_bayern` in `IN_FLIGHT_PORTS`. Existing archive code referencing v3 (`tests/test_de_bayern_catalogue_evidence.py`, `tests/source/test_de_bayern_catalogue.py`, and `verification/de_bayern/catalogue.py`) must be updated alongside the new `declarations/de_bayern/station_metadata.json`.

## Native source fields to audit

Inspect the retained 593 Stammdaten HTML pages, 156 `wt_download` captures, and LfUMap captures in `verification-evidence` to enumerate all published German Stammdaten labels (not only the subset currently parsed) and regenerate `native.parquet` using exact verbatim German/source column names:

- **Core-mapped verbatim fields:** map exact source field names (LfUMap pointer keys and verbatim German Stammdaten headers such as `Einzugsgebiet` and `Pegelnullpunktshöhe` / vertical datum). Check multi-scope naming (`source_scope` / `source_scopes`) between hydrometric Stammdaten and water-temperature-only stations.
- **Candidate verbatim extra columns:** `Betreiber`, `Gemeinde`, `Landkreis`, `Flusskilometer` (expose verbatim with `core_column=None` if unit is unstated or formatted), `Beobachtet seit` (observation start year), `Geländehöhe` (ground elevation where published, e.g. on WT-only stations, with `core_column=None` if datum/unit is imprecise rather than mapping to core), and any additional useful station/basin Stammdaten labels discovered in the retained HTML captures.
- **Likely withheld (record with reasons):** `Ostwert` / `Nordwert` (redundant projected UTM32N coordinates), LfUMap per-product availability flags (`dl`, `v`, derived `is_virtual_gauge`) if they describe series availability rather than static station metadata (if any operational flag is retained as an extra column, apply the snapshot-date notice rule).

## Port-specific risks and checks

- **Combined value+datum (`Pegelnullpunktshöhe`) and `station_metadata.py` migration:** On `port/de-bayern`, `generate_catalogue.py` (`parse_pegelnullpunkt`) parses `Pegelnullpunktshöhe` from a single HTML cell combining a German-formatted number with three variable unit+datum strings (`m NHN (DHHN2016)`, `m NN (DHHN12)`, `m NN (Alt_System)`) plus `"--"`. Like `de_rlp`'s `pnp` string, `QuantityParseRule` only handles fixed inline unit suffixes rather than variable inline datums; check `main` precedent or raise a dedicated shared-engine issue rather than hiding provider-side workarounds or inventing non-verbatim column names. Migrate custom `station_metadata.py` from removed v3 `merge_scoped_metadata` / `SOURCE_METADATA_SCHEMA` to `merge_scoped_station_metadata` (or omit the wrapper if `build_catalogue_metadata` suffices once schemas are unified, per `docs/maintenance/provider-ports.md`).
- **Stammdaten HTML label inventory:** The full set of labels in the 593 retained HTML files was not visible from git alone; audit the retained release assets offline before finalising the curated column list and `withheld_fields`.
- **Non-metadata catch-up:** Because the branch predates `it_piemonte` and `it_bolzano` (26 commits behind), double-check that resolving the 10 shared test conflicts preserves both `main`'s newer providers and `de_bayern`'s test coverage and engine changes.
- **Archive cutover:** Replace the embedded `station_metadata_review` in `declarations/de_bayern/catalogue.json` with `declarations/de_bayern/station_metadata.json`, move `de_bayern` from `IN_FLIGHT_PORTS` to `BUILTIN_PROVIDERS` and `EXTRACTED_CATALOGUE_PROVIDERS`, and update archive verifiers/source tests to v4.
