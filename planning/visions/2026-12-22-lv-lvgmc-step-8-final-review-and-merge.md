# lv_lvgmc Step 8 final review and merge

- **Parent vision:** [Step 8 final review and merge of aligned provider ports](2026-12-22-step-8-final-review-and-merge-of-aligned-provider-ports.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (covers `lv_lvgmc` only; does not complete `#1541` on its own)
- **Port records:** Parent [#1300](https://github.com/RivRetrieve/RivRetrieve/issues/1300), public PR [#1370](https://github.com/RivRetrieve/RivRetrieve/pull/1370) (`port/lv-lvgmc`), Step 8 [#1327](https://github.com/RivRetrieve/RivRetrieve/issues/1327), `#1432` alignment vision [2026-12-22-lv-lvgmc-station-metadata-alignment.md](2026-12-22-lv-lvgmc-station-metadata-alignment.md)

Follow all shared audit, remediation, verification, merge, and housekeeping rules in the parent vision. This document captures `lv_lvgmc`-specific starting facts and Step 1–7 audit focus points.

## Verified starting state

- **Public branch:** `origin/port/lv-lvgmc` at `dcfffe49264a8da768222efaa6f23ce69a5918a6` (0 behind / 11 ahead of `origin/main` `454148cd`; PR `#1370` authored by `@kratzert`, ready for review, mergeable, `uv.lock` CI passing).
- **Core-engine check:** Clean — touches only `src/rivretrieve/_internal/providers/lv_lvgmc/` plus the 3 standard 1-line registry/allowlist files (`provider_manifest.py`, `catalogue_origins.py`, `catalogues/artifact.py`). Updates `docs/assets/coverage-map.png`.
- **Catalogue snapshot:** Format v4 (`provenance_sha256` `28df5954317d...`), 2 metadata fields (`station_name` core + 1 extra: `BEGIN_DATE`), `provider.json` has `license: "CC0-1.0"`, `terms: null`, `citation: null`.
- **Archive state (`verification-evidence` `origin/main` `64500fd4`):**
  - Catalogue provenance pins `verification-evidence` at `5174e957` (`verification-evidence#231`).
  - Key files: `research/lv-lvgmc-source-access.md`, `declarations/lv_lvgmc/station_metadata.json`, and acceptance records `acceptance/2026-12-18-lv-lvgmc-verification/` and `acceptance/2026-12-22-lv-lvgmc-v4-alignment/`.
  - **Notable archive structure to check:** `lv_lvgmc` has no `declarations/lv_lvgmc/catalogue.json` or `tests/source/test_lv_lvgmc_*.py` files in `verification-evidence` (it is in `BUILTIN_PROVIDERS` and relies on shared `test_catalogue_origin_certification.py` + `test_station_metadata_sources.py` + `tests/test_lv_lvgmc_recorded.py`). Verify during Step 6 audit that `lv_lvgmc`'s archive bindings and controlled `verify.py` coverage satisfy `docs/maintenance/evidence.md` and `docs/maintenance/testing.md` completely without gaps.

## Port-specific Step 1–7 audit focus points

1. **Step 1 (Licence, scope & inland filter):** Verify `CC0-1.0` verbatim recording parity against `data.gov.lv` CKAN `package_show`, confirm no mandatory citation exists, confirm clean exclusion of the 10 coastal stations (retaining 74 inland `HD*` stations), and confirm discharge is genuinely unavailable on this open dataset.
2. **Step 2 (Station metadata):** Audit `BEGIN_DATE` (`extra=True`), core `station_name`, and withheld fields in `declarations/lv_lvgmc/station_metadata.json` — specifically verifying the evidence behind withholding corrupted `ELEVATION` (sign-flip corruption at 7 below-sea-level gauges + no datum) and constant `END_DATE` sentinel `3999.12.31 23:59:00`, and absence of licensed water-body or catchment-area fields.
3. **Step 3 (Series identity & physical meaning):** Verify rolling 1-year hourly average stage (`cm`, 74 stations) and water temperature (`°C`, 63 stations), timezone/timestamp semantics, missing-value encodings, and whether any quality/flag columns exist in `hidro_arhiva_dati` that require annotations.
4. **Step 4 & 5 (CKAN DataStore SQL retrieval & integration):** Verify `data.gov.lv` CKAN DataStore SQL query construction (safe parameter quoting/escaping, pagination/row limits, rolling 1-year window behavior, empty vs error isolation), lazy `declaration.py`, columnar Polars parsing, and `service_policies`.
5. **Step 6 (Verification):** Audit why no external CAMELS/E-STREAMS cross-check exists (rolling 1-year window and no discharge — confirm this is explicitly recorded in `research/lv-lvgmc-source-access.md`), verify `tests/test_lv_lvgmc_recorded.py` replays genuine retained responses for both stage and water temperature (checking identities, timestamps, and values together), and verify `acceptance/2026-12-22-lv-lvgmc-v4-alignment/` matches `dcfffe49`.
6. **Step 7 (User documentation & coverage map):** Audit `docs/providers/lv_lvgmc.md` against `docs/AGENTS.md` and shared layout (exact 6-column table, summary rows, rolling 1-year limitation, no-discharge caveat, withheld `ELEVATION` note), and regenerate `docs/assets/coverage-map.png` after syncing with `main` so newly implemented `LVA` is shaded alongside previously merged countries.
