# Chronological canonical observation ordering

Associated issue: https://github.com/RivRetrieve/RivRetrieve/issues/1411.
Implementing this vision completes that issue.

## Desired outcome

Within each `(station_id, product_id, series_id)`, canonical observation ordering (`result.data`) and aligned observation-annotation ordering (`rr.annotations(result, schema=...)`) must sort chronologically by wall-clock `time` before `facts_id`, rather than grouping a single series into blocks ordered alphabetically by an opaque `facts_id` hash.

A single hydrological series (`series_id`) can legitimately span multiple `facts_id` segments across time—for example:

- `il_iwa` station `2105` daily discharge changes Hebrew unit spelling across periods (`מטר קוב/שניה` for 1966–1980, `facts_id = 63414ada...`; `מ''ק/שניה` for 1980–2024, `facts_id = 1a60ebdf...`), both normalizing to `m3/s`.
- `at_ehyd` series can span unit and vertical-reference changes (`cm` vs `m ü.A.`) under one `series_id`.
- `usgs_nwis` continuous series can span unit or statistic changes across time under one `series_id`.

Today, sorting `facts_id` before `time` places `1a60ebdf...` (1980–2024) ahead of `63414ada...` (1966–1980) in `il_iwa` station `2105`, scrambling chronological order for `head()`, `tail()`, plotting, differencing, and rolling calculations. Sorting `time` before `facts_id` restores chronological ordering within every series while leaving single-`facts_id` series bit-for-bit unchanged.

## Repository facts established during discovery

- **Observation ordering (`src/rivretrieve/_internal/discovery.py`):**
  - `_CANONICAL_OBSERVATION_SORT_COLUMNS` currently defines `("station_id", "product_id", "series_id", "facts_id", "time", "time_zone", "value")`.
  - `_is_canonical_observation_order` checks whether `data` already satisfies that key (powering `_finalize_provider_result`'s zero-copy, zero-revalidation fast path), and `_canonical_observation_order` sorts by it with `maintain_order=True`.
  - Git history shows `_canonical_observation_order` originally sorted by `("station_id", "product_id", "time", "time_zone", "value")`; `series_id` and `facts_id` were inserted together ahead of `time` when the source-series identity model was added.
- **Observation-annotation ordering (`src/rivretrieve/_internal/source_annotations.py`):**
  - `ObservationAnnotationTable.is_canonically_ordered` and `_sort_observation_annotation_rows` (used by `AnnotationBundle.canonicalize_for_sorted_rows` and `AnnotationBundle.merge_sorted`) mirror the observation prefix: `("station_id", "product_id", "series_id", "facts_id", "time", "time_zone", ~measured, measurement_index)` with `maintain_order=True`.
  - `src/rivretrieve/_internal/provider_series.py` and several provider parsers (`at_ehyd`, `ie_opw`, `si_arso`, `br_ana`) also invoke `AnnotationBundle.merge_sorted` or `canonicalize_for_sorted_rows`, so updating the shared sort key in `source_annotations.py` updates all annotation canonicalization consistently.
- **No downstream dependency on `facts_id`-before-`time`:**
  - Observation stores sort partitions only by `station_id` (`sort_native_by_station_with_annotations` and `src/rivretrieve/_internal/store/compiler.py`) and link stored observation annotations via `_occurrence_ordinal` keyed on `(series_id, facts_id, time, time_zone)`.
  - `pick`, `to_utc`, and `to_bundle`/`from_bundle` preserve existing row order without assuming `facts_id`-first ordering.
  - `rr.series(...)` is a series/fact-segment metadata table (no `time` column) and remains sorted by `(provider_id, station_id, product_id, series_id, facts_id)`.

## Settled decisions and requirements

1. **Canonical observation sort key (`src/rivretrieve/_internal/discovery.py`):**
   - Change `_CANONICAL_OBSERVATION_SORT_COLUMNS` to:
     `("station_id", "product_id", "series_id", "time", "time_zone", "facts_id", "value")`
   - Keep `maintain_order=True` in `_canonical_observation_order` so exact duplicates retain relative source order.
   - Placing `time_zone` immediately after `time` keeps the wall-clock timestamp and its zone label together (matching the pre-`facts_id` ordering) and breaks same-`(time, time_zone)` multi-fact ties deterministically by `facts_id`, then `value`.

2. **Canonical observation-annotation sort key (`src/rivretrieve/_internal/source_annotations.py`):**
   - Update both `ObservationAnnotationTable.is_canonically_ordered` and `_sort_observation_annotation_rows` in lockstep to:
     `("station_id", "product_id", "series_id", "time", "time_zone", "facts_id", ~measured, measurement_index)`
   - Keep `maintain_order=True`.
   - Measured annotation rows remain aligned 1:1 with `result.data` order (monotonically increasing `measurement_index`), and unmeasured source slots (`measured=False`) interleave chronologically within their `series_id`, sorting after measured rows at identical `(series_id, time, time_zone, facts_id)`.

3. **Preserve fast paths and source fidelity:**
   - Already-canonical observation frames and annotation tables in `_finalize_provider_result` must continue taking the zero-copy, zero-revalidation fast path.
   - Keep `_is_canonical_observation_order` strictly aligned with `_canonical_observation_order`, and keep `ObservationAnnotationTable.is_canonically_ordered` strictly aligned with `_sort_observation_annotation_rows` (for example via a shared sort-key prefix constant so the check and sort cannot drift).
   - Preserve full source fidelity: `facts_id` remains unchanged on every observation and annotation row and in `rr.series(...)`; never merge, drop, or hide fact segments.

## Constraints and exclusions

- **Do not change `to_utc` ordering:** `to_utc(result)` continues converting timestamps in place without re-sorting rows or annotations.
- **Do not change `pick`, `rr.series`, `to_bundle`/`from_bundle`, or store layout:** Partition sorting (`station_id`), `_occurrence_ordinal` encoding/decoding, bundle format, and series-table ordering remain unchanged.
- **No public API changes:** Do not add parameters or change public signatures; only touch docstrings or docs if existing prose contradicts the new ordering.

## Externally observable evidence of success

Implementation is complete when all source-independent checks pass (`uv run pytest --logic-only`, `uv run ruff check`, `uv run ruff format --check`, `uv run ty check src`) and automated tests verify:

1. **Multi-`facts_id` chronological observation ordering (`tests/test_fetch.py`):**
   - A single `series_id` spanning multiple `facts_id` segments where an earlier time segment has a lexicographically larger `facts_id` than a later segment sorts chronologically by `time` through both `_canonical_observation_order` and `_finalize_provider_result`.
   - Same-timestamp ties within a `series_id` break deterministically by `time_zone`, then `facts_id`, then `value`, with `maintain_order=True` preserving relative order for exact duplicates.
   - `_is_canonical_observation_order` returns `True` for chronologically ordered multi-`facts_id` data and `False` for `facts_id`-first out-of-order data.

2. **Aligned multi-`facts_id` observation-annotation ordering (`tests/test_source_annotations.py`):**
   - For a multi-`facts_id` series where an earlier time segment has a lexicographically larger `facts_id`, `_finalize_provider_result` and `AnnotationBundle.merge_sorted` produce chronological order in both `result.data` and `rr.annotations(result, schema=...)`, while `result.to_polars(annotations=...)` preserves exact 1:1 row-to-annotation linkage.
   - Unmeasured annotation slots (`measured=False`) across multiple `facts_id` segments interleave chronologically within their `series_id`, and at identical `(series_id, time, time_zone, facts_id)` measured rows sort before unmeasured rows.
   - The zero-copy / zero-revalidation fast path in `_finalize_provider_result` fires when a multi-`facts_id` result and its annotations are already in the new canonical order, and falls back to re-sorting when rows arrive in legacy `facts_id`-first order.

## Risks and edge cases to watch

- **Existing test expectations:** Check the full `--logic-only` suite for any multi-`facts_id` fixture whose expected row order implicitly assumed `facts_id`-before-`time`, and update only where the old expectation reflected the bug rather than an explicit `.sort(...)`.
- **Check/sort parity:** Both `_is_canonical_observation_order` / `_canonical_observation_order` and `ObservationAnnotationTable.is_canonically_ordered` / `_sort_observation_annotation_rows` must use the exact same key order so the fast path never accepts unsorted frames or unnecessarily re-sorts canonical frames.
