# ar_snih Step 8 final review and merge

- **Parent vision:** [Step 8 final review and merge of aligned provider ports](2026-12-22-step-8-final-review-and-merge-of-aligned-provider-ports.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (covers `ar_snih` only; does not complete `#1541` on its own)
- **Port records:** Parent [#729](https://github.com/RivRetrieve/RivRetrieve/issues/729), public PR [#1371](https://github.com/RivRetrieve/RivRetrieve/pull/1371) (`port/ar-snih`, **currently Draft**), Step 8 [#1351](https://github.com/RivRetrieve/RivRetrieve/issues/1351), `#1432` alignment vision [2026-12-22-ar-snih-station-metadata-alignment.md](2026-12-22-ar-snih-station-metadata-alignment.md)

Follow all shared audit, remediation, verification, merge, and housekeeping rules in the parent vision. This document captures `ar_snih`-specific starting facts and Step 1–7 audit focus points.

## Verified starting state

- **Public branch:** `origin/port/ar-snih` at `c802e13f183ba5d0584378a397144deb40ff0f84` (0 behind / 9 ahead of `origin/main` `454148cd`; PR `#1371` authored by `@kratzert`, currently Draft, mergeable, `uv.lock` CI passing).
- **Core-engine check:** Clean — touches only `src/rivretrieve/_internal/providers/ar_snih/` plus the 3 standard 1-line registry/allowlist files (`provider_manifest.py`, `catalogue_origins.py`, `catalogues/artifact.py`). Also updates `docs/providers/ar_ina.md` (cross-link replacing `#729` note with `ar_snih.md`) and `docs/assets/coverage-map.png`.
- **Catalogue snapshot:** Format v4 (`provenance_sha256` `5502b56842d0...`), 22 metadata fields (`18` extras across 5 scopes), `provider.json` has `license: null`, `terms: null`, `citation: populated`.
- **Archive state (`verification-evidence` `origin/main` `64500fd4`):**
  - Catalogue provenance pins `verification-evidence` at `a188eba7` (`verification-evidence#232`, `ar_snih-catalogue-native-2026-12-22-v1`).
  - Key files: `research/ar-snih-source-access.md`, `research/ar-snih-grdc-caravan-comparison.md` (+ `research/assets/ar-snih-grdc-caravan-comparison.png`), `declarations/ar_snih/catalogue.json`, `declarations/ar_snih/station_metadata.json`, `verification/ar_snih/{catalogue,retrieval}.py`, `tests/source/test_ar_snih_{catalogue,retrieval}.py`, `tests/test_ar_snih_catalogue_evidence.py`, and acceptance records including `acceptance/2026-12-22-ar-snih-v4-alignment/` and `acceptance/2026-12-20-ar-snih-step8-review/`.

## Port-specific Step 1–7 audit focus points

1. **Step 1 (Terms & attribution):** Verify why `provider.json` leaves `license` and `terms` null while populating `citation`, and confirm verbatim `verified_public_recording` parity against retained SSRH/SNIH recordings.
2. **Step 2 (Station metadata & `station_codes.json`):** Audit the 18 exposed extras across 5 scopes (including 4 official lookup labels), `station_metadata.py` (confirm custom module is genuinely needed rather than a pass-through), `croissant.json`-verified `station_codes.json`, withheld `CeroEscala`/`SistemaCota`, and verbatim placeholder preservation (`Rio == 'NA'`, `Area` `-999`/`0`/`10200000`, `Cota` `-999`/`-99`/`0`, `Baja == 2200-12-31`) plus 2026-12-18 snapshot notice on `Tipo`/`Transmision`/`Baja`.
3. **Step 3 (Series identity & annotations):** Verify parameter-code filtering across the 179 SNIH codes, `/Date(ms)/` `UTC-03:00` timestamp handling, `annotations.py` schema and official `reference_url` links, and discharge/stage/water-temperature physical facts.
4. **Step 4 & 5 (Retrieval & integration):** Verify stateless JSON `POST` planning, 10-year chunking, failure isolation, lazy `declaration.py`, columnar Polars parsing, and `service_policies`.
5. **Step 6 (Verification):** Inspect `research/ar-snih-grdc-caravan-comparison.md` and its figure (`n > 0` numeric pairs, discrepancies, historical reach) and verify the `2026-12-22-ar-snih-v4-alignment` controlled `verify.py` acceptance summaries match `c802e13f`.
6. **Step 7 (Docs & PR state):** Check `docs/providers/ar_snih.md` (exact 6-column table, `Station metadata` and `Request policy` summary rows, documented overlap with `ar_ina`, caveats), verify the `docs/providers/ar_ina.md` cross-link edit is accurate, and mark PR `#1371` ready for review before merging.
