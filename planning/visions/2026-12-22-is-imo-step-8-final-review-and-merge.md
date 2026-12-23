# is_imo Step 8 final review and merge

- **Parent vision:** [Step 8 final review and merge of aligned provider ports](2026-12-22-step-8-final-review-and-merge-of-aligned-provider-ports.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (covers `is_imo` only; does not complete `#1541` on its own)
- **Port records:** Parent [#1299](https://github.com/RivRetrieve/RivRetrieve/issues/1299), public PR [#1497](https://github.com/RivRetrieve/RivRetrieve/pull/1497) (`port/is-imo`), Step 8 [#1395](https://github.com/RivRetrieve/RivRetrieve/issues/1395) (0 comments so far), `#1432` alignment vision [2026-12-22-is-imo-station-metadata-alignment.md](2026-12-22-is-imo-station-metadata-alignment.md)

Follow all shared audit, remediation, verification, merge, and housekeeping rules in the parent vision. This document captures `is_imo`-specific starting facts and Step 1–7 audit focus points.

## Verified starting state

- **Public branch:** `origin/port/is-imo` at `69da2c88153db3456e2642b647f6524910c95939` (0 behind / 23 ahead of `origin/main` `454148cd`; PR `#1497` authored by `@thiagovmdon`, ready for review, mergeable, `uv.lock` CI passing).
- **Core-engine check:** Clean — touches only `src/rivretrieve/_internal/providers/is_imo/` plus the 3 standard 1-line registry/allowlist files (`provider_manifest.py`, `catalogue_origins.py`, `catalogues/artifact.py`). Updates `docs/assets/coverage-map.png`.
- **Prior Step 8 review status:** `#1395` currently has **0 comments** — this audit is the first full Step 8 pass on `is_imo`.
- **Catalogue snapshot:** Format v4 (`provenance_sha256` `204087610eab...`), 9 metadata fields (`7` extras), `provider.json` has `license: "CC BY 4.0"`, `terms: null`, `citation: populated`.
- **Archive state (`verification-evidence` `origin/main` `64500fd4`):**
  - Catalogue provenance pins `verification-evidence` at `734ad44e` (`verification-evidence#292`, `is_imo-catalogue-native-2026-12-22-v1`).
  - Key files: `research/is-imo-source-access.md`, `research/is-imo-estreams-comparison.md` (+ `research/assets/is-imo-estreams-comparison.png`), `declarations/is_imo/catalogue.json`, `declarations/is_imo/station_metadata.json`, `verification/is_imo/catalogue.py`, `tests/source/test_is_imo_{catalogue,retrieval,verification}.py`, `tests/test_is_imo_catalogue_evidence.py`, and `acceptance/2026-12-22-is-imo-v4-alignment/`.

## Port-specific Step 1–7 audit focus points

1. **Step 1 (Licence, scope & non-river exclusions):** Verify `CC BY 4.0` and prescribed citation verbatim against retained Veðurstofa Íslands recordings, and verify the station admission filter (`external_web_visible == true` and exclusion of non-river stations `V459` & `V416` yielding 67 public river stations).
2. **Step 2 (Station metadata & `station_codes.json`):** Audit the 7 extras (`site_no`, `site_name`, `owner`, `station_type`, `active`, `station_created`, `station_elevation`), verbatim preservation of `river == '---'` (`V486`, `V574`, `V633`) and `station_elevation == 0.0` (8 gauges, unknown unit/datum kept as `core_column=None`), 2026-12-19 snapshot notice on `active`, withholding of corrupted `catchment_size`, personal/staff `manager`, and free-text `station_remark`, and `croissant.json`-verified `station_codes.json`.
3. **Step 3 (Series identity, units & annotations):** Verify all 11 products (198 station-product rows: 187 available, 11 unavailable), UTC `+00:00` timestamps, explicit stage (`m` vs `cm`) and discharge variants, and `is_imo.quality` annotation schema and official reference links.
4. **Step 4 & 5 (Static Zarr v2 / Blosc1-LZ4 retrieval & parsing):** Audit static KISTERS WISKI Web X Parquet + Zarr v2 chunk planning, Blosc1-LZ4 decoding via `pyarrow` (`lz4_raw`) — specifically checking bounds/error handling on malformed/truncated Zarr chunks (`UnsupportedSourceStructureError` / `OutcomeStatus.FAILED`), dependency hygiene (confirming `pyarrow` is an existing dependency, not undeclared), lazy `declaration.py`, columnar Polars parsing, and `service_policies`.
5. **Step 6 (Verification & hardcoded shared test enrollment):** Inspect `research/is-imo-estreams-comparison.md` and its figure (`n > 0` numeric pairs, discrepancies, historical reach back to 1932), review `tests/test_live_numeric_values.py` edit on `port/is-imo`, and verify `acceptance/2026-12-22-is-imo-v4-alignment/` against `69da2c88`. **Concrete remediation check:** `port/is-imo` did not enroll `is_imo` in hardcoded shared test registries (`tests/test_package.py` `provider_ids`/`expected_provider_terms`, and check `test_catalogue_evidence.py`, `test_catalogue_source_series.py`, `test_station_metadata_packaging.py`) — enroll `is_imo` cleanly wherever built-in providers are listed explicitly.
6. **Step 7 (User documentation & coverage map):** Audit `docs/providers/is_imo.md` against `docs/AGENTS.md` and shared layout (exact 6-column table, summary rows, `is_imo.quality` annotation docs, stage unit/variant explanations, caveats), and regenerate `docs/assets/coverage-map.png` after syncing with `main` so newly implemented `ISL` is shaded alongside previously merged countries.
