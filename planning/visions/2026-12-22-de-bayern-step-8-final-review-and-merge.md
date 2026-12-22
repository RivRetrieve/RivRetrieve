# de_bayern Step 8 final review and merge

- **Parent vision:** [Step 8 final review and merge of aligned provider ports](2026-12-22-step-8-final-review-and-merge-of-aligned-provider-ports.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (covers `de_bayern` only; does not complete `#1541` on its own)
- **Port records:** Parent [#876](https://github.com/RivRetrieve/RivRetrieve/issues/876), public PR [#1317](https://github.com/RivRetrieve/RivRetrieve/pull/1317) (`port/de-bayern`), Step 8 [#1226](https://github.com/RivRetrieve/RivRetrieve/issues/1226), `#1432` alignment vision [2026-12-22-de-bayern-station-metadata-alignment.md](2026-12-22-de-bayern-station-metadata-alignment.md)

Follow all shared audit, remediation, verification, merge, and housekeeping rules in the parent vision. This document captures `de_bayern`-specific starting facts and Step 1–7 audit focus points.

## Verified starting state

- **Public branch:** `origin/port/de-bayern` at `84fff90253b2b504bb6a828391a992240e2e1958` (0 behind / 43 ahead of `origin/main` `454148cd`; PR `#1317` authored by `@thiagovmdon`, ready for review, mergeable, `uv.lock` CI passing).
- **Core-engine edit (one-time grandfather check):** Commit `6a62738f` (Step 4, `#1222`) added `WindowDeclaration.start_extension` to `src/rivretrieve/_internal/engine.py` (+20 lines) and `src/rivretrieve/_internal/window_planning.py` (+3/-1 lines), plus unit tests in `tests/test_internal_engine_contracts.py` and `tests/test_internal_window_planning.py`. No other core engine files are modified outside the 3 standard 1-line registry/allowlist files. (`docs/scripts/coverage_map.py` maps `de_bayern` to `DEU`, which is already shaded on `main` via `de_pegelonline`, so `docs/assets/coverage-map.png` requires no visual change.)
- **Catalogue snapshot:** Format v4 (`provenance_sha256` `c9aebe1ac693...`), 13 metadata fields (`9` extras across 4 scopes), `provider.json` has `license: "Namensnennung 4.0 International (CC BY 4.0)"`, `terms: null`, `citation: populated`.
- **Archive state (`verification-evidence` `origin/main` `64500fd4`):**
  - Catalogue provenance pins `verification-evidence` at `22a173f8` (`verification-evidence#293`, `de_bayern-catalogue-native-2026-12-22-v1`).
  - Key files: `research/de-bayern-source-access.md`, `research/de-bayern-camels-comparison.md`, `research/de-bayern-estreams-comparison.md` (+ figures in `research/assets/`), `declarations/de_bayern/catalogue.json`, `declarations/de_bayern/station_metadata.json`, `verification/de_bayern/{catalogue,retrieval}.py`, `tests/source/test_de_bayern_{catalogue,retrieval}.py`, `tests/test_de_bayern_catalogue_evidence.py`, and acceptance records through `acceptance/2026-12-22-de-bayern-v4-alignment/`.

## Port-specific Step 1–7 audit focus points

1. **Core-engine grandfather review (`WindowDeclaration.start_extension`):** Critically audit the `engine.py` and `window_planning.py` diff and tests:
   - Verify validation rules (positive whole-day `timedelta`, inclusive `DATE` `capped-span` only), interaction with `fetch_padding` and `RenderedWindow.bounds` (confirming unextended disjoint ownership partitions so deduplication/clipping remains sound), and zero behavioral regression for existing providers where `start_extension=None`.
   - If clean and sound, keep it and merge `de_bayern` first among the seven ports (after the `provider-ports.md` rule PR) so the other six ports align with it once. If unclean or unsound, hold `de_bayern` and escalate rather than merging.
2. **Step 1 (Licence, `dl="2"` scoping & `robots.txt`):** Confirm CC BY 4.0 scope strictly admits `dl="2"` stations, respects `robots.txt` (`Disallow` on `/downloadcenter/`), and maintains verbatim `verified_public_recording` parity for licence and citation.
3. **Step 2 (Station metadata & `station_codes.json`):** Audit the 4 scopes, `Einzugsgebiet` `QuantityParseRule` (preserving `0,00 km2` verbatim on 3 canal/bypass gauges), `gauge_zero_m` (`in_extra=False`, paired with `datum_column="gauge_zero_unit"` to populate core `elevation_m`/`elevation_datum`) alongside verbatim `Pegelnullpunktshöhe` in `extra=True`, `station_metadata.py` necessity, `croissant.json`-verified `station_codes.json`, and 19 withheld fields.
4. **Step 3 (Series identity, `v="S"` stage trap & DST):** Verify handling of `v="S"` stage `m ü. NHN` mislabeling, sub-daily MEZ/MESZ transition-day DST collisions, `--` unmeasured nulls, negative stage preservation, and `annotations.py`.
5. **Step 4 & 5 (Retrieval & WAF handling):** Verify 5-year daily vs 31-day start-extended sub-daily planning, shared single-GET daily `parse_group`, F5 BIG-IP WAF HTTP 200 `Request Rejected` detection and isolated `UNRESOLVED`/`FAILED` handling, lazy `declaration.py`, and columnar Polars parsing.
6. **Step 6 (Verification):** Inspect both `research/de-bayern-camels-comparison.md` and `research/de-bayern-estreams-comparison.md` (and plots), 32-day sub-daily chunk continuity evidence, historical reach, and `acceptance/2026-12-22-de-bayern-v4-alignment/`.
7. **Step 7 (Docs):** Audit `docs/providers/de_bayern.md` against `docs/AGENTS.md` and shared layout, and confirm `docs/scripts/coverage_map.py` registers `de_bayern` cleanly without `KeyError`.
