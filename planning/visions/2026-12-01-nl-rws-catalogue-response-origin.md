# Netherlands Rijkswaterstaat (`nl_rws`) — response-discovered catalogue series origin

Verified completion of this vision completes [#1178](https://github.com/RivRetrieve/RivRetrieve/issues/1178); publishing this vision alone does not.

## Outcome and why it matters

`nl_rws` currently declares `identity.origin = "catalogue"` (with `published_id = None`) for the 10 product-level placeholder entries in `src/rivretrieve/_internal/providers/nl_rws/catalogue_series.py` and in its packaged `src/rivretrieve/_internal/providers/nl_rws/catalogue/source_series.parquet`. At runtime, however, concrete `nl_rws` series are discovered from observation responses (`WaardeBepalingsMethode.Code`) in `src/rivretrieve/_internal/providers/nl_rws/series.py` with `identity.origin = "response"`, `published_id = variant`, and a different `series_id`.

Because the offline catalogue advertises `origin = "catalogue"`, callers inspecting `rr.find(provider="nl_rws", ...)` cannot recognize those entries as response-discovered placeholders (unlike `au_bom`), and fetching a selection filtered by a catalogue `series_id` via `rr.fetch(rr.pick(sel, series_id=[...]), ...)` always fails with `no_match` / 0 rows returned.

Change `nl_rws` offline catalogue descriptions and the packaged catalogue artifacts so all `nl_rws` catalogue entries declare `identity.origin = "response"` (with `identity.published_id = None`), accurately reflecting RivRetrieve's catalogue identity contract.

## Settled decisions

- **Keep product-level placeholders with `origin = "response"`:** Update `describe_catalogue()` in `src/rivretrieve/_internal/providers/nl_rws/catalogue_series.py` from `origin="catalogue"` to `origin="response"`, keeping `published_id=None` and the 10 product-level rows in `source_series.parquet` (matching `src/rivretrieve/_internal/providers/au_bom/catalogue_series.py`). Do not expand `source_series.parquet` into per-`WaardeBepalingsMethode` rows.
- **Rebuild the packaged `nl_rws` catalogue artifacts:** Update/rebuild `src/rivretrieve/_internal/providers/nl_rws/catalogue/` so `source_series.parquet` records `identity_origin = "response"` across all 10 product rows, and any dependent catalogue metadata, checksums, `provenance.json`, and `croissant.json` remain valid under RivRetrieve's catalogue publication and integrity contracts.
- **Keep the existing station and product scope unchanged:** Keep all 1,706 `Compartiment = "OW"` stations and all 10 admitted products (including `stage_msl_nvt`, North Sea offshore platforms, `*km uit de kust` transects, and Bonaire). Because Rijkswaterstaat's `OphalenCatalogus` does not publish a river-vs-tidal/marine classification field, filtering offshore or coastal stations would require heuristics; that broader observation is tracked separately in [#1179](https://github.com/RivRetrieve/RivRetrieve/issues/1179) and is explicitly out of scope here.

## Scope boundaries and constraints

- **Do not change runtime series resolution:** `resolve_response_series()` in `src/rivretrieve/_internal/providers/nl_rws/series.py` already constructs concrete `SourceSeries` with `origin = "response"`, `published_id = variant`, and `series_id = stable_id("nl_rws_series", station_id, product_id, variant)`. Leave runtime identity behavior unchanged.
- **No heuristic station filtering or product removals:** Do not alter `nl_rws` station admission, `ProductCatalog` membership, or `docs/providers/nl_rws.md` station counts.
- **Maintain catalogue provenance validity:** Rebuilt packaged catalogue files must pass all catalogue provenance, schema, croissant, and packaging tests without weakening existing contracts. Catalogue regeneration can reuse the existing retained `RivRetrieve/verification-evidence` inputs pinned in `src/rivretrieve/_internal/providers/nl_rws/catalogue/provenance.json` (no live re-scrape needed); note that `provenance.json` pins `describe_catalogue` under `build_inputs.declarations`, so provenance references must stay consistent.

## Relevant repository facts

- Baseline checked on `main` (`8c7b8714`):
  - `src/rivretrieve/_internal/providers/nl_rws/catalogue_series.py` sets `origin="catalogue"` on `SourceIdentity` inside `describe_catalogue()`.
  - `src/rivretrieve/_internal/providers/nl_rws/catalogue/source_series.parquet` has 10 rows (one per admitted product, `station_id = None`, `identity_published_id = None`, `variant = None`), all currently carrying `identity_origin = "catalogue"`.
  - `src/rivretrieve/_internal/providers/au_bom/catalogue_series.py` and `src/rivretrieve/_internal/providers/au_bom/catalogue/source_series.parquet` implement the matching response-discovered placeholder pattern (`identity_origin = "response"`, `identity_published_id = None`).
  - Existing `tests/test_nl_rws_series.py` asserts `identity.origin == "response"` for runtime `resolve_response_series()`, but does not yet assert `identity.origin == "response"` for `describe_catalogue()` or offline `rr.find(provider="nl_rws", ...)`.

## Evidence of completion

1. `describe_catalogue()` in `src/rivretrieve/_internal/providers/nl_rws/catalogue_series.py` emits `identity.origin == "response"` with `identity.published_id is None` for all 10 `nl_rws` products.
2. The packaged catalogue under `src/rivretrieve/_internal/providers/nl_rws/catalogue/` is updated/rebuilt so `source_series.parquet` has `identity_origin == "response"` (and `identity_published_id` null) for all 10 rows, and `rr.find(provider="nl_rws", ...)` exposes `identity.origin == "response"` and `identity.published_id is None` for all `nl_rws` catalogue series.
3. Focused unit/catalogue test coverage verifies both `describe_catalogue()` and `rr.find(provider="nl_rws", ...)` report `identity.origin == "response"` with `identity.published_id is None`.
4. Relevant test and check suites pass with no regressions, including `tests/test_nl_rws_*.py`, catalogue provenance/schema/packaging/integrity tests, `ruff`, and `ty`.
