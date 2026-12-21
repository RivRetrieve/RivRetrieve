# de_rlp station metadata alignment

- **Parent vision:** [Station metadata alignment for paused provider-port branches](2026-12-22-station-metadata-align-paused-provider-port-branches.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432) (this vision covers `de_rlp` only; it does not complete `#1432` on its own)
- **Port records:** Port issue [#1302](https://github.com/RivRetrieve/RivRetrieve/issues/1302), public PR [#1418](https://github.com/RivRetrieve/RivRetrieve/pull/1418) (`port/de-rlp`), Step 8 [#1359](https://github.com/RivRetrieve/RivRetrieve/issues/1359), archive PR `RivRetrieve/verification-evidence#253`, follow-up merge Effort [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541)

Follow all shared policies, branch rules, and verification requirements in the parent vision. This document captures `de_rlp`-specific starting facts and audit targets.

## Verified starting state

- **Public branch:** `origin/port/de-rlp` at `031589be`, merge-base `196f785b` (23 commits behind `origin/main` `8542c561`, 16 commits ahead; contains none of the v4 redesign or audit commits).
- **Current metadata (v3):**
  - `origins.py` and `generate_catalogue.py` import removed `MetadataField`.
  - Publishes `messstelle` (`station_name`), `gewaesser` (`water_body_name`), and derived `pnp_value_m` + `pnp_datum` (`elevation`), parsed from the source `pnp` string (e.g. `165,451(DHHN2016)`, with `(-)` mapped to null datum). No drainage area.
  - Packaged catalogue is format 3 with no `metadata_fields.json`.
  - Tests and docs (`tests/test_de_rlp_catalogue.py`, `tests/test_de_rlp_documentation.py`, `tests/test_station_metadata_packaging.py`, `docs/providers/de_rlp.md`) assert legacy v3 structure (`attribute_role`, `view="source"`, etc.).
- **Trial merge conflicts against `origin/main`:** 5 files (`docs/catalogue-provenance.md`, `docs/station-metadata.md`, `tests/_provenance.py`, `tests/test_station_metadata.py`, `tests/test_station_metadata_packaging.py`), plus removed `MetadataField` import.
- **Archive state:** `verification-evidence` `origin/main` embeds a v3 `station_metadata_review` in `declarations/de_rlp/catalogue.json` and lists `de_rlp` in `IN_FLIGHT_PORTS`. Open archive PR `RivRetrieve/verification-evidence#253` (`acceptance/1359-de-rlp-alignment` at `c18a9a8`) adds now-stale acceptance summaries for `031589be`.

## Native source fields to audit

The retained `/P/info/messstellen` JSON in release `de_rlp-catalogue-2026-12-18-v1` exposes only 7 station fields (`id`, `messstelleNr`, `messstelle`, `gewaesser`, `pnp`, `rechtswert`, `hochwert`), all already in `native.parquet`:

- **Core-mapped fields:** `messstelle` -> `station_name`, `gewaesser` -> `water_body_name`, and elevation + vertical datum from `pnp` (see engine check below).
- **Candidate extra column:** verbatim `pnp` string.
- **Likely withheld (record with reasons):** `id` and `messstelleNr` (station identity), `rechtswert` and `hochwert` (redundant projected coordinates), derived `has_*` product flags (series availability, already in `station_products`), and `Messstart` if present in retained CSV evidence as a constant sentinel.

## Port-specific risks and checks

- **Representing `pnp` (`165,451(DHHN2016)`) in v4 and series datum coupling:** `QuantityParseRule` parses fixed inline unit suffixes, not a variable `(datum)` parenthetical suffix (the same shared-engine constraint as `de_bayern`'s `Pegelnullpunktshöhe`). Check how `main`'s built-in providers handle combined value+datum strings in v4; per the parent vision, if v4 cannot express `pnp` faithfully under `main`'s rules without hiding custom logic or violating native-name rules, raise a dedicated shared-engine issue rather than inventing a provider workaround. Also note that `generate_catalogue.py` currently passes `pnp_datum` from `native_table` into `build_source_descriptions(pairs, pnp_datum_by_station=pnp_datum_by_station)` for series vertical datums; keep that coupling working cleanly if `native.parquet` changes.
- **Station `2698070000` (`88977 m`) outlier:** Under the parent vision's `#969` rule, preserve the agency-published number verbatim without inventing a range filter, document the outlier in `STATION_METADATA_NOTICE` and archive `limitations`, and note it on [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969) if investigation shows it is a placeholder rather than a source typo.
- **Field documentation:** RLP's REST docs page is reportedly a draft with placeholder text; leave `description=None` and `reference_url=None` where the agency provides no real documentation rather than linking placeholder text.
- **Archive cutover:** Replace the embedded `station_metadata_review` in `declarations/de_rlp/catalogue.json` with `declarations/de_rlp/station_metadata.json`, move `de_rlp` from `IN_FLIGHT_PORTS` to `BUILTIN_PROVIDERS` and `EXTRACTED_CATALOGUE_PROVIDERS`, and refresh acceptance summaries (superseding or updating `verification-evidence#253`) after the aligned rebuild passes controlled `verify.py`.
