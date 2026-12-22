# de_rlp Step 8 final review and merge

- **Parent vision:** [Step 8 final review and merge of aligned provider ports](2026-12-22-step-8-final-review-and-merge-of-aligned-provider-ports.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (covers `de_rlp` only; does not complete `#1541` on its own)
- **Port records:** Parent [#1302](https://github.com/RivRetrieve/RivRetrieve/issues/1302), public PR [#1418](https://github.com/RivRetrieve/RivRetrieve/pull/1418) (`port/de-rlp`), Step 8 [#1359](https://github.com/RivRetrieve/RivRetrieve/issues/1359), `#1432` alignment vision [2026-12-22-de-rlp-station-metadata-alignment.md](2026-12-22-de-rlp-station-metadata-alignment.md)

Follow all shared audit, remediation, verification, merge, and housekeeping rules in the parent vision. This document captures `de_rlp`-specific starting facts and Step 1–7 audit focus points.

## Verified starting state

- **Public branch:** `origin/port/de-rlp` at `3d603ec8e4fef3fbeb69e2902033400b2dfaf550` (0 behind / 19 ahead of `origin/main` `454148cd`; PR `#1418` authored by `@thiagovmdon`, ready for review, mergeable, `uv.lock` CI passing).
- **Core-engine check:** Clean — touches only `src/rivretrieve/_internal/providers/de_rlp/` plus the 3 standard 1-line registry/allowlist files (`provider_manifest.py`, `catalogue_origins.py`, `catalogues/artifact.py`).
- **Discrepancy noticed pre-audit:** `provider.json` states `license: "CC BY 4.0"`, whereas tracker `#870` says `DL-DE BY 2.0`. Audit the retained licence recording in `verification-evidence` and reconcile any mismatch across `provider.json`, `docs/providers/de_rlp.md`, and `#870`. (`docs/scripts/coverage_map.py` maps `de_rlp` to `DEU`, which is already shaded on `main` via `de_pegelonline`, so `docs/assets/coverage-map.png` requires no visual change.)
- **Catalogue snapshot:** Format v4 (`provenance_sha256` `b45def9ea4e5...`), 5 metadata fields (`1` extra: `pnp`), `provider.json` has `license: "CC BY 4.0"`, `terms: null`, `citation: null`.
- **Archive state (`verification-evidence` `origin/main` `64500fd4`):**
  - Catalogue provenance pins `verification-evidence` at `b33ee791` (`verification-evidence#290`), with acceptance refreshed in `verification-evidence#253` (`67f2a136`).
  - Key files: `research/de-rlp-source-access.md`, `research/de-rlp-benchmark-comparison.md` (+ `research/assets/de-rlp-live-crosscheck.png`), `declarations/de_rlp/catalogue.json`, `declarations/de_rlp/station_metadata.json`, `verification/de_rlp/catalogue.py`, `tests/source/test_de_rlp_{catalogue,retrieval}.py`, `tests/test_de_rlp_catalogue_evidence.py`, and `acceptance/2026-12-22-de-rlp-v4-alignment/`.

## Port-specific Step 1–7 audit focus points

1. **Step 1 (Licence discrepancy & citation):** Check the retained publisher licence recording to verify whether the authoritative licence is `CC BY 4.0` or `DL-DE BY 2.0` (and whether a prescribed citation exists), confirming verbatim `verified_public_recording` parity and consistent wording across `provider.json`, `docs/providers/de_rlp.md`, and `#870`.
2. **Step 2 (Station metadata & CRS):** Audit `EPSG:25832` transformation for the 138 state gauges, `pnp_value_m`/`pnp_datum` filling core `elevation_m`/`elevation_datum` (`in_extra=False`) while verbatim `pnp` stays in `extra=True`, verbatim preservation of station `2698070000` (`88977(DHHN2016)`), confirmation that draft `/service/testseite-rest` is unlinked, and withheld fields in `declarations/de_rlp/station_metadata.json`.
3. **Step 3 (Series identity & physical meaning):** Verify daily mean (`PTM`) and 15-min (`P15`) discharge and stage mappings, native units, timezone/DST semantics, and whether any quality/status fields exist that should be annotated.
4. **Step 4 & 5 (Retrieval & integration):** Verify 2-year rolling window boundaries, 500k-row response cap handling, OpenAPI REST JSON/CSV request planning, empty vs error isolation, lazy `declaration.py`, columnar Polars parsing, and `service_policies`.
5. **Step 6 (Verification):** Inspect `research/de-rlp-benchmark-comparison.md` and `de-rlp-live-crosscheck.png` (confirming why a full CAMELS-DE overlap is or isn't possible given the 2-year rolling window, and checking `n > 0` numeric comparison rigor) plus `acceptance/2026-12-22-de-rlp-v4-alignment/`.
6. **Step 7 (Docs):** Audit `docs/providers/de_rlp.md` against `docs/AGENTS.md` and shared layout (including clear disclosure of the 2-year rolling API limit vs the Download-Assistent archive/water-temperature portal), and confirm `docs/scripts/coverage_map.py` registers `de_rlp` cleanly without `KeyError`.
