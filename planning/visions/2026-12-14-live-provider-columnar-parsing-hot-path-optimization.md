# Live-provider columnar parsing hot-path optimization

Convert all 14 remaining row-dict live providers onto columnar Polars construction (`pl.Series` + `pl.repeat(..., eager=True)` / `pl.lit`) and eliminate confirmed per-row hot-path waste inside those same parse loops—bringing all 26 registered `LiveStages` providers onto one consistent, low-overhead pattern with identical observable behavior, backed by a reproducible before/after benchmark suite.

This work is part of [Program #1239](https://github.com/RivRetrieve/RivRetrieve/issues/1239), grounded in [discussion #1248](https://github.com/RivRetrieve/RivRetrieve/issues/1248) and the audit in [#1214](https://github.com/RivRetrieve/RivRetrieve/issues/1214) (re-verified on `main` at `e2330123`, after blocker [#1247](https://github.com/RivRetrieve/RivRetrieve/issues/1247) merged at `6bb1ba00`). Implementing the changes below completes #1248; publishing this vision alone leaves #1248 open.

## Why this matters

Currently, 14 of the 26 live providers allocate one or two Python `dict` objects per observation (repeating constant metadata such as `station_id`, `product_id`, `time_zone`, `series_id`, `facts_id`, and `source_unit` for every row) and pass `list[dict]` into `pl.DataFrame(...)`. Several of those same loops also perform redundant per-row work such as parsing each timestamp twice or scanning the same records 5–6 times.

In the #1214 reference benchmarks (50,000 rows), replacing per-row dicts with columnar lists + `pl.lit` / `pl.repeat` reduced frame construction time from `133.94 ms` to `29.32–30.15 ms` (**4.44×–4.57× faster**) and peak Python heap from `13.39 MiB` to `0.85 MiB` (**15.8× lower**), while eliminating the duplicate `datetime.fromisoformat(tijdstip)` call in `nl_rws` improved parse time from `226.11 ms` to `169.05 ms` (**1.34× faster**).

With #1247 already merged on `main`, `ObservationAnnotationTable.from_measured_rows` (`src/rivretrieve/_internal/source_annotations.py:449-495`) and `MappedAnnotationColumns` (`src/rivretrieve/_internal/provider_series.py:50-55`) already accept columnar mappings or Polars DataFrames directly, so converting the remaining 14 providers requires no shared-annotation API changes.

## Settled decisions and required changes

### 1. Convert all 14 row-dict live providers uniformly

Convert all 14 remaining row-dict live providers rather than a partial subset. The 5 non-high-volume providers (`at_ehyd`, `ba_fhmzbih`, `cz_chmi`, `fi_syke`, `fr_hydroportail`) are the simplest 5 in the set; converting all 14 eliminates every remaining row-dict anti-pattern ahead of the maintainer documentation refresh in [#1249](https://github.com/RivRetrieve/RivRetrieve/issues/1249) and leaves all 26 live providers uniformly columnar.

Follow the established columnar idiom in `src/rivretrieve/_internal/providers/de_pegelonline/parse.py:83-165` and `src/rivretrieve/_internal/source_annotations.py:488, 520, 533-536`:
- Short-circuit empty inputs (`n == 0`) with `pl.DataFrame(schema=RowsSchema.polars_schema)` or `pl.DataFrame(schema=NATIVE_SCHEMA)`.
- Accumulate varying columns into parallel typed Python lists (`times`, `values`, and any varying metadata/annotation columns) rather than per-row dicts.
- Build constant metadata columns with `pl.repeat(value, n, dtype=pl.String, eager=True)` (or `pl.lit(...).alias(...)` when extending an existing frame), avoiding Python `[const] * n` pointer lists and `list[dict]` frame construction.
- Pass annotation columns directly as a columnar mapping or `pl.DataFrame` to `ObservationAnnotationTable.from_measured_rows(...)` or `MappedAnnotationColumns(...)`.

### 2. Verified provider inventory, local hot-path fixes, and preserved semantics

All 14 providers below were verified on `main` (`e2330123`). While converting each parser to columnar construction, eliminate the confirmed per-row hot-path waste inside those same loops while preserving every source-specific contract bit-for-bit:

1. **`usgs_nwis`** (`src/rivretrieve/_internal/providers/usgs_nwis/parse.py:145-146, 201-398`):
   - **Current waste:** Dual `(series_id, identity_time)` dicts of 8-key row dicts + 2–3-key annotation dicts allocated before duplicate checking (`:298-318`), followed by a second dict-filtering pass in `_finalize_accum` (`:382-392`) and per-row `list(qualifier)` copying (`:287`).
   - **Preserve:** Per-series failure isolation (`:379-385`); duplicate/conflict detection keyed on `(sid, identity_time)` (tz-aware for continuous series to preserve DST folds) comparing all measurement and annotation fields; multi-series / multi-facts per page; `list[str] | None` qualifier dtype.

2. **`nl_rws`** (`src/rivretrieve/_internal/providers/nl_rws/parse.py:120-456`, `series.py:213, 241`):
   - **Current waste:** 4-pass pipeline (`parsed_items` -> `deduped_items` -> 8-key row dicts + 2-key annotation dicts); **double `datetime.fromisoformat(tijdstip)`** (`parse.py:191-192` via `parse_tijdstip_offset` at `series.py:213`, then again for UTC conversion); double `float(numeric_value)` (`series.py:241`, `parse.py:213`).
   - **Preserve:** Merging multiple `WaarnemingenLijst` entries per variant; dedup/conflict detection keyed on `utc_instant` (DST-fold safe) with per-variant `FAILED` isolation; per-offset `PhysicalFacts` resolved in first-seen offset order.

3. **`ch_foen`** (`src/rivretrieve/_internal/providers/ch_foen/official_parse.py:37-47, 81-262`):
   - **Current waste:** 5–6 passes over `records`, 8-key row dicts + 1-key annotation dicts (`:181-197, 256-262`), and per-row `UTC.utcoffset(timestamp)` (`:167`).
   - **Preserve:** Failing on mixed presence/absence of `releaseStatus`/`releaseState`; archive multi-`tsName` and multi-`unitSymbol` grouping with per-fact `admission()`; recent route `observation_keys` deduplicated in order.

4. **`fr_hubeau`** (`src/rivretrieve/_internal/providers/fr_hubeau/parse.py:111-208, 300-526`):
   - **Current waste:** Single and batch paths build `(ts, 5-key row_dict, 2-or-6-key ann_dict)` tuples, sort in Python, then scan `entries` up to 6 times in `_mapped_annotations` (`:173-181`); batch loop redundantly validates `isinstance`/`code_station` before `_extract_observation_entry`.
   - **Preserve:** Stable sort by `time` preserving duplicates and row/annotation alignment (e.g., Polars `.sort("time", maintain_order=True)` on a combined frame before splitting); batch per-station error isolation vs. whole-page failure on non-dict/unexpected `code_station`.

5. **`br_ana`** (`src/rivretrieve/_internal/providers/br_ana/parse.py:62-197, 265-562`):
   - **Current waste:** `_telemetry_rows` and `_daily_rows` build `(row_dict, ann_dict)` tuples, sort in Python, rebuild DataFrames and `pl.concat`; `_parse_pair_from_observations` allocates an O(N) identity dict `old_to_new={index: index for index in range(rows.height)}` (`:550`); `_daily_rows` rebuilds 31 f-string keys per monthly record (`:146-148`).
   - **Preserve:** Stable sort by `time` preserving duplicates and row/annotation alignment; 31-slot wide-to-long validation (`day > last_day`, `"" -> None`); optional `bruto` + `consistido` sibling emission on single-pair daily calls.

6. **`au_bom`** (`src/rivretrieve/_internal/providers/au_bom/parse.py:532-756`):
   - **Current waste:** 2-pass loop (`parsed_rows` -> 8-key `numeric_rows` + 2-key `ann_rows`) + per-block `pl.DataFrame` + `pl.concat`, plus per-row `f"{naive_time.hour:02d}:{naive_time.minute:02d}"` formatting (`:622`).
   - **Preserve:** Resolving `series_label_time` from the block's observed anchors before `describe_series`/`admission`; sparse per-block quality annotations via `measurement_indices`.

7. **`fr_hydroportail`** (`src/rivretrieve/_internal/providers/fr_hydroportail/parse.py:75-103`):
   - **Current waste:** `(ts, 5-key row_dict, 4-key ann_dict)` tuples + Python sort + 5 list comprehensions.
   - **Preserve:** Stable sort of observations and all 4 annotation columns (`s`, `q`, `m`, `c`) together by `time` preserving duplicates; empty-frame short-circuit.

8. **`at_ehyd`** (`src/rivretrieve/_internal/providers/at_ehyd/parse.py:667-728, 1094-1120, 1199-1248`):
   - **Current waste:** 3 separate 8-key row-dict sites (`_parse_owf_csv`, `_parse_pegel_bgis_rows`, and 2-pass `_parse_pegel_longterm_rows`).
   - **Preserve:** Duplicate timestamps allowed in OWF and BGIS (`dict.fromkeys` for `obs_keys`), strictly increasing timestamps and trailing-null trimming via `last_non_null_index` in longterm, and `Lücke` gap handling.

9. **`dk_vanda`** (`src/rivretrieve/_internal/providers/dk_vanda/parse.py:96-287, 410-423`):
   - **Current waste:** 5-key row dicts + 2-pass annotation list comprehensions for discharge/temperature; stage 8-key row dicts + `pl.concat`; **double `_validated_result_row` + regex/`datetime.strptime`** per stage row (`:282-285, 410-423`).
   - **Preserve:** Duplicate row retention; strict UTC `+00:00` validation; eager validation of both stage fields before emitting either series so malformed rows yield one payload-level `FAILED` outcome.

10. **`no_nve`** (`src/rivretrieve/_internal/providers/no_nve/parse.py:51-373, 540-547`):
    - **Current waste:** Per-block staged 8-key row dicts + 2-key annotation dicts; per-observation `datetime.strptime` (`:545`); inner-loop `definition.facts[0]` lookup (`:222`).
    - **Preserve:** Per-version failure isolation (commit staged columnar lists only when the version block succeeds); no deduplication or sorting; strict UTC `+00:00` parsing.

11. **`ar_ina`** (`src/rivretrieve/_internal/providers/ar_ina/parse.py:331-513`, `series.py:599`):
    - **Current waste:** Allocates 8-key `row_dict` before duplicate checking and window clipping (`:415-442`); builds `synthesized_null_times` list of `.isoformat()` strings when only `len(...)` is used (`:377, 407, 451, 458`); redundant `.replace("Z", "+00:00")` before `fromisoformat` (`series.py:599`).
    - **Preserve:** Conflict check on `naive_time` comparing `(end_utc, numeric_value)` before window clipping; omitting synthesized grid-padding nulls with count in info `Issue`; ascending sort and `[window.start, window.end]` clipping.

12. **`ba_fhmzbih`** (`src/rivretrieve/_internal/providers/ba_fhmzbih/parse.py:115-193`):
    - **Current waste:** 5-key row dicts into `NATIVE_SCHEMA` + `.sort("time")`.
    - **Preserve:** Exact error precedence (row-count check before `invalid_count` check), `.sort("time")`, and `"missing_data"` warning issue on empty frames.

13. **`cz_chmi`** (`src/rivretrieve/_internal/providers/cz_chmi/parse.py:109-161`):
    - **Current waste:** 5-key row dicts into `NATIVE_SCHEMA` per `tsConID`.
    - **Preserve:** Per-pair `UnsupportedSourceStructureError` isolation, source row order (no sort), `DQ` midnight check, and strict numeric validation.

14. **`fi_syke`** (`src/rivretrieve/_internal/providers/fi_syke/parse.py:87-221`):
    - **Current waste:** 8-key row dicts into `RowsSchema.polars_schema` (annotations are already collected column-wise in `flag_values` at `:139, 212-217`).
    - **Preserve:** Collecting `Lippu_id` only for `_ANNOTATION_PRODUCTS` aligned 1:1 with observations; `SUCCESS` vs. `EMPTY` status.

### 3. Reproducible before/after benchmark suite

Following the established pattern in `tests/benchmarks/catalogue_discovery.py` and [#1213](https://github.com/RivRetrieve/RivRetrieve/issues/1213):
- Add a standalone benchmark script `tests/benchmarks/live_parsing.py` (run manually via `uv run --frozen python tests/benchmarks/live_parsing.py` and optionally `--baseline-repo /path/to/main`; not executed as a flaky timing gate inside `pytest --logic-only`).
- Use deterministic synthetic payloads matching real provider response shapes (no network access, no controlled evidence), invoked through stable provider stage entrypoints (`parse` / `parse_group` / `interpret_page`) so `--baseline-repo` compares cleanly across revisions. Cover the high-volume/multi-pass parsers (`usgs_nwis`, `nl_rws`, `ch_foen`, `fr_hubeau`, `br_ana`, `au_bom`, `dk_vanda`, `no_nve`, `ar_ina`) plus representative mapped/smaller parsers (such as `fr_hydroportail` and `cz_chmi`).
- Measure median wall-clock latency (ms) on uninstrumented runs and peak Python heap (`tracemalloc` peak MiB) in a separate pass (so allocation hooks do not skew wall-clock latency) on identical inputs before and after the change.
- Verify exact output equivalence (`rows`, `AnnotationBundle`, `SourceSeries`, `RetrievalOutcome`, and `Issue` equality) separately from timing. Use the #1214 measurements as reference points rather than rigid pass/fail speedup thresholds, and report before/after numbers and any memory trade-offs in the PR / completion summary.

## Scope boundaries and exclusions

- **In scope:** Columnar conversion and listed local hot-path fixes for all 14 row-dict live providers; any small optional shared measurement-frame helper if it reduces boilerplate cleanly; `tests/benchmarks/live_parsing.py`; and targeted unit/regression tests covering edge cases in refactored loops (empty frames, duplicate/conflict handling, DST folds, sparse/aligned annotations, and error precedence).
- **Out of scope:** Modifying the 12 already-columnar live providers (`be_wal`, `bg_nimh`, `co_ideam`, `de_pegelonline`, `ee_est`, `ie_opw`, `it_arpae`, `lt_lhmt`, `pe_senamhi`, `si_arso`, `th_thaiwater`, `uk_nrfa`); `BulkStore` providers (completed in #1246); public API, schema, or stored-format changes; `docs/maintenance/provider-ports.md` and `docs/architecture.md` refreshes (tracked in [#1249](https://github.com/RivRetrieve/RivRetrieve/issues/1249)); and [#1236](https://github.com/RivRetrieve/RivRetrieve/issues/1236).

## Externally observable evidence of success

- Zero of the 14 target live providers construct `pl.DataFrame` from per-row `dict`s (`list[dict]`) or per-row annotation `dict`s; all 26 registered live providers use columnar construction.
- Confirmed per-row hot-path defects listed in Section 2 (including `nl_rws` double `fromisoformat`, `dk_vanda` double stage validation, `br_ana` O(N) identity dict, `ch_foen` multi-pass scans, and `au_bom` 2-pass + `pl.concat`) are eliminated while preserving identical outputs and error semantics.
- `tests/benchmarks/live_parsing.py` runs reproducibly against both `main` and the updated branch, confirms exact output equivalence separately from timing, and reports before/after wall-clock latency and peak Python heap across the benchmarked providers.
- `uv run --frozen ruff check`, `uv run --frozen ruff format --check`, `uv run --frozen ty check src`, and `uv run --frozen pytest --logic-only` all pass cleanly.

## Open to implementation

- Whether to add a tiny shared measurement-frame builder (e.g., `build_rows_frame` / `build_native_frame` in `provider_series.py` or `engine.py` accepting scalar-or-column metadata via `pl.repeat(..., eager=True)`) vs. small provider-local frame builders.
- Exact internal data structures for deduplication/conflict detection in `usgs_nwis` and `nl_rws` (e.g., index map into parallel columnar lists vs. compact value tuples) and sorting/alignment mechanics in `fr_hubeau`, `br_ana`, and `fr_hydroportail`.
- Exact synthetic payload sizes, repeat counts, and CLI options in `tests/benchmarks/live_parsing.py`.
