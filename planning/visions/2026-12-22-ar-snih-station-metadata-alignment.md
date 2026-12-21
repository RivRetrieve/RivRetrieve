# ar_snih station metadata alignment

- **Parent vision:** [Station metadata alignment for paused provider-port branches](2026-12-22-station-metadata-align-paused-provider-port-branches.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432) (this vision covers `ar_snih` only; it does not complete `#1432` on its own)
- **Port records:** Port issue [#729](https://github.com/RivRetrieve/RivRetrieve/issues/729), public PR [#1371](https://github.com/RivRetrieve/RivRetrieve/pull/1371) (draft, `port/ar-snih`), Step 8 [#1351](https://github.com/RivRetrieve/RivRetrieve/issues/1351), archive PR `RivRetrieve/verification-evidence#232`, follow-up merge Effort [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541)

Follow all shared policies, branch rules, and verification requirements in the parent vision. This document captures `ar_snih`-specific starting facts and audit targets.

## Verified starting state

- **Public branch:** `origin/port/ar-snih` at `150b0167`, merge-base `a1b758d8` (19 commits behind `origin/main` `8542c561`, 6 commits ahead; contains none of the v4 redesign or audit wave commits).
- **Current metadata (v3):**
  - `origins.py` and `generate_catalogue.py` import removed `MetadataField` from `catalogues/station_metadata.py`.
  - Declares four renamed derived columns rather than verbatim native SNIH names: `station_name` (`Descripcion`), `river_name` (`Rio`), `area_km2` (`Area`), and `cota_m` (`Cota`).
  - Packaged catalogue is format 3 (`station_metadata.parquet` long-form, no `metadata_fields.json`).
  - `elevation_datum` is empty because `SistemaCota` codes are unlabelled; `CeroEscala` is withheld as gauge zero.
- **Trial merge conflicts against `origin/main`:** 3 files (`docs/catalogue-provenance.md`, `docs/station-metadata.md`, `tests/test_station_metadata.py`), plus broken removed `MetadataField` imports and v3 catalogue validation failures.
- **Archive state:** `origin/main` in `verification-evidence` has no `ar_snih` files yet. Open archive PR `RivRetrieve/verification-evidence#232` (`origin/port/ar-snih` at `0f67d2a`, 44 behind and 9 ahead) adds `declarations/ar_snih/catalogue.json` with an embedded v3 `station_metadata_review` and no `declarations/ar_snih/station_metadata.json`. Trial archive merge conflicts in `inventory/collections.json`.

## Native source fields to audit

Inspect the retained raw `LeerEstaciones`, `leerListaRedes`, and `LeerListaAsociaciones` payloads in archive release `ar_snih-access-2026-12-18-v1` (to verify whether `LeerEstaciones` contains keys not yet parsed by `STATION_SOURCE_SCHEMA`) and regenerate `native.parquet` under verbatim SNIH column names:

- **Core-mapped native columns (rename back to verbatim SNIH names):** `Descripcion` -> `station_name`, `Rio` -> `water_body_name`, `Area` -> `drainage_area_km2`, `Cota` -> `elevation_m`.
- **Candidate extra columns in `STATION_SOURCE_SCHEMA` and raw `LeerEstaciones`:** `Red` and network label from `leerListaRedes` (check native key name from `leerListaRedes`), `MesHidrologico`, `Transmision` (status/transmission code if documented; apply the snapshot-date notice rule to time-varying fields), `Baja` (deactivation date/sentinel present in raw `LeerEstaciones`; currently read only to derive boolean `is_active` and not yet stored in `STATION_SOURCE_SCHEMA` / `native.parquet`), and `CeroEscala` (unknown unit/datum; check whether gauge zero should stay withheld or be exposed with `core_column=None` under `br_ana` precedent).
- **Coded fields requiring lookup/documentation check:** `Provincia`, `Sistema`, `Cuenca`, `Tipo`, `SistemaCota`. Under the parent vision's rule, withhold unexplained numeric/letter codes with reasons unless official SNIH documentation or retained lookup endpoints establish their meanings/labels.
- **Likely withheld:** `associated_codigos` (describes station-product links already represented in `station_products`), raw `Latitud`/`Longitud` (already in `stations.parquet`), derived `is_active` (if non-native).

## Port-specific risks and checks

- **Existing non-positive and `"NA"` normalisation:** The current builder converts `Rio == "NA"` to null and `Area <= 0` / `Cota <= 0` to null (`origins.py`'s existing `STATION_METADATA_NOTICE` already cites `Area` `-999, 0` and `Cota` `-999, -99, 0`). Verify against retained SNIH documentation and payloads whether those values are documented placeholders or unverified filtering. Follow the parent vision's `#969` and string-placeholder rules, and post verified numeric-placeholder evidence on [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969).
- **Archive PR `#232`:** Rebase or merge `verification-evidence` `origin/main` into `port/ar-snih`, replace the embedded v3 `station_metadata_review` in `catalogue.json` with `declarations/ar_snih/station_metadata.json`, republish the native collection with verbatim column names, enroll `ar_snih` in `BUILTIN_PROVIDERS` and `EXTRACTED_CATALOGUE_PROVIDERS` in `tests/test_station_metadata_review.py`, and land the archive PR before pinning final public provenance.
- **PR `#1371` draft state:** Keep `#1371` unmerged; after alignment and fresh controlled verification pass on `port/ar-snih`, update [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) and [#1351](https://github.com/RivRetrieve/RivRetrieve/issues/1351).
