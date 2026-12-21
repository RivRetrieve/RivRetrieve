# lv_lvgmc station metadata alignment

- **Parent vision:** [Station metadata alignment for paused provider-port branches](2026-12-22-station-metadata-align-paused-provider-port-branches.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432) (this vision covers `lv_lvgmc` only; it does not complete `#1432` on its own)
- **Port records:** Port issue [#1300](https://github.com/RivRetrieve/RivRetrieve/issues/1300), public PR [#1370](https://github.com/RivRetrieve/RivRetrieve/pull/1370) (`port/lv-lvgmc`), Step 8 [#1327](https://github.com/RivRetrieve/RivRetrieve/issues/1327), archive PR `RivRetrieve/verification-evidence#231`, follow-up merge Effort [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541)

Follow all shared policies, branch rules, and verification requirements in the parent vision. This document captures `lv_lvgmc`-specific starting facts and audit targets.

## Verified starting state

- **Public branch:** `origin/port/lv-lvgmc` at `d2db11b4`, merge-base `4bbf0c57` (18 commits behind `origin/main` `8542c561`, 8 commits ahead; contains `#1424` only, missing `#1425`-`#1427` and audit Waves 1-4).
- **Current metadata (v3):**
  - `origins.py` imports removed `MetadataField` and declares only `NAME` -> `station_name`.
  - `water_body_name`, `drainage_area_km2`, `elevation_m`, and `elevation_datum` are empty.
  - `CATALOGUE_BUILD_DECLARATIONS` still references deleted `maintenance/catalogue/station_metadata/review.json`.
  - Packaged catalogue is format 3 with long-form `station_metadata.parquet` and no `metadata_fields.json`.
- **Trial merge conflicts against `origin/main`:** 3 files (`docs/catalogue-provenance.md`, `docs/station-metadata.md`, `tests/test_station_metadata_areas.py`), plus broken removed `MetadataField` import.
- **Archive state:** Neither `verification-evidence` `origin/main` nor open archive PR `RivRetrieve/verification-evidence#231` (`origin/port/lv-lvgmc` at `37683e0`, 39 behind and 5 ahead) has `declarations/lv_lvgmc/station_metadata.json`. PR `#231` instead edits `declarations/station_metadata/review.json` (which `origin/main` deleted) and adds `lv_lvgmc` to the old `PROVIDERS` set. Trial archive merge conflicts in 4 files (`archive/test_bindings.py`, `inventory/collections.json`, `tests/source/test_station_metadata_sources.py`, and deleted `declarations/station_metadata/review.json`).

## Native source fields to audit

`hidro_stacijas.csv` (retained alongside `native.parquet` in release `lv_lvgmc-catalogue-2026-12-18-v1`) has 11 columns plus `ABBREVIATIONS` from the association census, all already in `native.parquet`:

- **Core-mapped field:** `NAME` -> `station_name`.
- **Candidate extra columns:**
  - `BEGIN_DATE`: station-level start datetime formatted as `YYYY.MM.DD HH:MM:SS` with no stated time zone (strong extra candidate, analogous to `uk_ea`'s `dateOpened`; inspect retained values to choose naive `Datetime` or verbatim `String` without inventing a time zone).
  - `END_DATE`: active sentinel `3999.12.31 23:59:00` on all 84 rows. Check retained LVĢMC docs: expose verbatim (with snapshot-date/sentinel note in description and limitations, and note on [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969) if agency-documented) or withhold with reason if constant non-informative sentinel.
- **Withhold with reasons in `withheld_fields`:**
  - `ELEVATION`: **known-corrupted** (lost the minus sign at 7 below-sea-level stations, disagrees with LVĢMC's other tables at 2 more stations, and carries no stated unit or vertical datum). Keep withheld under the parent vision's known-corrupted rule, citing this evidence.
  - `LATITUDE`, `LONGITUDE` (DMS text) and `GAUSS1`, `GAUSS2` (projected): redundant coordinates already represented in `stations.parquet`.
  - `ABBREVIATIONS`: multi-valued list of parameter codes describing station-product links already represented in `station_products`.
  - Any remaining station-ID columns from the 11 CSV columns already represented in `stations.parquet` (verify all 11 headers against the retained CSV so none are missed).
- **Water body:** No licensed water-body column exists (`pris.lvgmc.lv`'s `water_object` is unlicensed and out of scope; do not touch it).

## Port-specific risks and checks

- **Archive PR `#231` rewrite:** Reconcile `origin/port/lv-lvgmc` with `verification-evidence` `origin/main`: remove the edit to deleted `declarations/station_metadata/review.json`, author `declarations/lv_lvgmc/station_metadata.json` from scratch under the v4 closed schema, enroll `lv_lvgmc` in `BUILTIN_PROVIDERS` (and `EXTRACTED_CATALOGUE_PROVIDERS` if `declarations/lv_lvgmc/catalogue.json` is added) in `tests/test_station_metadata_review.py`, resolve the binding/inventory/test conflicts, and land the archive PR before pinning public provenance.
- **Public build wiring:** Update `CATALOGUE_BUILD_DECLARATIONS` to point at `maintenance/catalogue/lv_lvgmc/station_metadata.json`, rebuild the v4 catalogue, update `docs/providers/lv_lvgmc.md`, `docs/station-metadata.md`, `docs/catalogue-provenance.md`, `README.md`, and `tests/test_station_metadata_areas.py`, and rerun controlled verification.
