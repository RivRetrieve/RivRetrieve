# uk_ea Step 8 final review and merge

- **Parent vision:** [Step 8 final review and merge of aligned provider ports](2026-12-22-step-8-final-review-and-merge-of-aligned-provider-ports.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (covers `uk_ea` only; does not complete `#1541` on its own)
- **Port records:** Parent [#346](https://github.com/RivRetrieve/RivRetrieve/issues/346) (shared UK context [#582](https://github.com/RivRetrieve/RivRetrieve/issues/582) — keep `#582` open), branch `port/uk-ea` (**PR against `main` not yet open**), Step 8 [#598](https://github.com/RivRetrieve/RivRetrieve/issues/598) (review ownership transferred from `@thiagovmdon` to maintainer), Step 6 [#588](https://github.com/RivRetrieve/RivRetrieve/issues/588), Step 7 [#585](https://github.com/RivRetrieve/RivRetrieve/issues/585)

Follow all shared audit, remediation, verification, merge, and housekeeping rules in the parent vision. This document captures `uk_ea`-specific starting facts and Step 1–7 audit focus points.

## Verified starting state

- **Public branch:** `origin/port/uk-ea` at `ab9f165bb160b605dc83902e5ff62320b4349cb3` (**7 commits behind** / 53 ahead of `origin/main` `454148cd`, with a known merge conflict in `docs/station-metadata.md` from Wave 2–4 metadata audits; authored by `@simonmoulds`; all seven prerequisite Efforts closed; **no PR open against `main` yet**).
- **Core-engine check:** Clean — touches only `src/rivretrieve/_internal/providers/uk_ea/` plus the 3 standard 1-line registry/allowlist files (`provider_manifest.py`, `catalogue_origins.py`, `catalogues/artifact.py`).
- **Known cleanup items already flagged pre-audit:**
  - From `#585` closing summary: the module docstring in `src/rivretrieve/_internal/providers/uk_ea/series.py` still says `00:00` for all daily water temperature, whereas only daily mean is always at `00:00` and daily min/max are stamped at varying times (the provider page already states this correctly — fix the docstring).
  - `uk_ea` needs a fresh merge sync with `main` (and after `de_bayern` if `de_bayern` merges first), a `port/uk-ea` → `main` PR opened, and a post-sync controlled `verify.py` run + sanitized acceptance directory in `verification-evidence` (none exists under `acceptance/` yet for `uk_ea`). (`docs/scripts/coverage_map.py` maps `uk_ea` to `GBR`, which is already shaded on `main` via `uk_nrfa`, so `docs/assets/coverage-map.png` requires no visual change.)
- **Catalogue snapshot:** Format v4 (`provenance_sha256` `d1a0d018cb76...`), 14 metadata fields, `provider.json` has `license: "OGL 3"`, `terms: null`, `citation: populated`.
- **Archive state (`verification-evidence` `origin/main` `64500fd4`):**
  - Catalogue provenance pins `verification-evidence` at `de768f09` (`verification-evidence#276`); Step 6 verification evidence landed in `verification-evidence#278` (`55fed099`).
  - Key files: `research/uk-ea-source-access.md`, `research/uk-ea-camels-gb-comparison.md` (+ 3 PNG figures and `uk-ea-camels-gb-results.json` in `research/assets/`), `declarations/uk_ea/catalogue.json`, `declarations/uk_ea/station_metadata.json`, `verification/uk_ea/{catalogue,capture_readings,benchmark_comparison}.py`, `tests/source/test_uk_ea_catalogue.py`, `tests/test_uk_ea_benchmark_comparison.py`, and `tests/test_uk_ea_catalogue_evidence.py`.

## Port-specific Step 1–7 audit focus points

1. **Step 1 (OGL 3 terms & unsent EA questions):** Verify `OGL 3` licence and prescribed attribution verbatim against retained EA recordings, and verify that unsent EA questions remain transparently documented with `availability` left `unknown` rather than guessed.
2. **Step 2 (Station catalogue & v4 metadata):** Audit the 2,984 stations, co-located station identifier normalization, catchment-area comparison against native table, all 14 `StationMetadataField` entries and `declarations/uk_ea/station_metadata.json` parity, and snapshot-date notices on status/condition fields.
3. **Step 3 (Series identity, timing & annotations):** Verify all 11 products (daily and 15-min discharge, stage, and water temperature), fix the `uk_ea/series.py` daily water-temperature docstring mismatch noted in `#585`, verify `annotations.py` (`Missing` and EA quality qualifiers), and verify the 09:00 GMT water-day / irregular extra-reading handling.
4. **Step 4 & 5 (Retrieval & integration):** Verify Hydrology API pagination/row-limit handling, `no_match` vs empty vs `Missing` vs failed-request isolation, lazy `declaration.py`, columnar Polars parsing, and `service_policies`.
5. **Step 6 (Verification):** Inspect `research/uk-ea-camels-gb-comparison.md` and its 3 figures (10 randomly drawn gauges, 168,620 daily-flow days, 15-min → 09:00 GMT daily-mean and hourly cross-checks, historical reach back to Felsted 1970-05-01), verify replay tests for all 11 products, and run a fresh post-sync controlled `verify.py` (recording the sanitized acceptance summary in `verification-evidence`).
6. **Step 7 (User documentation & PR creation):** Audit `docs/providers/uk_ea.md` against `docs/AGENTS.md` and shared layout (exact 6-column table, summary rows, factual comparison with `uk_nrfa`, `#1483` workaround note while `#1483` remains open), regenerate `docs/station-metadata.md`, confirm `docs/scripts/coverage_map.py` registers `uk_ea` cleanly without `KeyError`, open the `port/uk-ea` → `main` PR, and note on `#598` that Step 8 review ownership was transferred from `@thiagovmdon`.
