# il_iwa station metadata alignment

- **Parent vision:** [Station metadata alignment for paused provider-port branches](2026-12-22-station-metadata-align-paused-provider-port-branches.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432) (this vision covers `il_iwa` only; it does not complete `#1432` on its own)
- **Port records:** Port issue [#382](https://github.com/RivRetrieve/RivRetrieve/issues/382), public PR [#1412](https://github.com/RivRetrieve/RivRetrieve/pull/1412) (`port/il-iwa`), Step 8 [#1316](https://github.com/RivRetrieve/RivRetrieve/issues/1316), follow-up merge Effort [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541)

Follow all shared policies, branch rules, and verification requirements in the parent vision. This document captures `il_iwa`-specific starting facts and audit targets.

## Verified starting state

- **Public branch:** `origin/port/il-iwa` at `ffb2b661`, merge-base `3a8be0e9` (26 commits behind `origin/main` `8542c561`, 14 commits ahead; predates `it_piemonte`, `it_bolzano`, and all v4 redesign/audit commits).
- **Current metadata (v3):**
  - `origins.py` and `generate_catalogue.py` import removed `MetadataField`.
  - Declares 3 fields from `source_scope="hydro_station"`: `שם עברית` (`station_name`), `תחום התנקזות של נחל ראשי` (currently mapped to `water_body_name`, though it means drainage basin of the main stream), and `שטח היקוות (קמ''ר)` (`drainage_area`, km2; keeps agency values including `99999` at stations 30110 and 30131 and `0` at 23103). No elevation field exists in the source.
  - Packaged catalogue is format 3 with no `metadata_fields.json`.
- **Trial merge conflicts against `origin/main`:** 10 files (`README.md`, `docs/station-metadata.md`, `tests/_provenance.py`, `tests/test_catalogue_lazy_pushdown.py`, `tests/test_catalogue_origin_certification.py`, `tests/test_documentation.py`, `tests/test_frequency.py`, `tests/test_provider_service_policies.py`, `tests/test_reference_contracts.py`, `tests/test_station_metadata.py`), plus removed `MetadataField` import.
- **Archive state:** `verification-evidence` `origin/main` embeds a v3 `station_metadata_review` in `declarations/il_iwa/catalogue.json` and lists `il_iwa` in `IN_FLIGHT_PORTS`. No `declarations/il_iwa/station_metadata.json` exists.

## Native source fields to audit

All 11 `hydro_station` fields are already retained in `native.parquet` (archive revision `9a40c69`):

- **Core-mapped fields:**
  - `שם עברית` -> `station_name`
  - `שטח היקוות (קמ''ר)` -> `drainage_area_km2` (confirm against retained `package_show` / `datastore` evidence whether the shared-catchment flag `שטח משותף` affects core eligibility; preserve `99999` and `0` verbatim under the `#969` policy unless evidence shows the column is not total/gross drainage area).
- **Moved out of core to extra column:**
  - `תחום התנקזות של נחל ראשי` (drainage basin of the main stream): expose as a verbatim extra column with `core_column=None`; leave core `water_body_name` null because this field names a drainage basin rather than a watercourse.
- **Candidate verbatim extra columns:**
  - `שם אנגלית` (English station name, populated on 397/459 stations)
  - `תאריך הקמה` (establishment date, `dd/mm/yyyy` string; inspect retained values to choose lossless `Date` or verbatim `String`)
  - `שטח משותף` (shared-catchment flag, `"כן"` on 15 stations)
  - `מספר קבוצה` (group number; verify meaning in retained CKAN metadata and preserve raw integer/string type faithfully)
  - `סטטוס תחנה נוכחי` (current station status, `"פעילה"` / `"לא פעילה"`): time-varying condition field; apply the parent vision's snapshot-date rule in its `description` and in `STATION_METADATA_NOTICE`.
- **Likely withheld (record with reasons):** raw ITM X/Y projected coordinate columns and station identity columns already represented in `stations.parquet`.

## Port-specific risks and checks

- **Numeric placeholders (`99999`, `0`):** Preserve verbatim in v4 per the parent vision, document them in `STATION_METADATA_NOTICE` and archive `limitations`, and post verified evidence on [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969) (checking whether IWA/CKAN docs explicitly define `99999` or `0` as missing-area codes).
- **Hebrew field names and docs:** Verify verbatim Hebrew source field names survive cleanly through `metadata_fields.json`, `docs/scripts/metadata_fields.py --check`, and `docs/station-metadata.md`. Check `package_show` / `datastore` captures for official field descriptions and `reference_url`.
- **Archive cutover:** Replace the embedded `station_metadata_review` in `declarations/il_iwa/catalogue.json` with `declarations/il_iwa/station_metadata.json`, move `il_iwa` from `IN_FLIGHT_PORTS` to `BUILTIN_PROVIDERS` and `EXTRACTED_CATALOGUE_PROVIDERS`, and update any v3 archive source tests.
