# Live-provider P1 crashes, silent truncation, and cache-corruption fixes

Fix all remaining reproduced whole-retrieval crashes, silent pagination truncation hazards, cache-snapshot corruption, and raw-byte double-embedding defects across the 11 affected live providers in [Program #1239](https://github.com/RivRetrieve/RivRetrieve/issues/1239). This work is grounded in [discussion #1243](https://github.com/RivRetrieve/RivRetrieve/issues/1243), the triple-checked provider audit in [#1214](https://github.com/RivRetrieve/RivRetrieve/issues/1214), and the settled core-engine contracts landed by [#1240](https://github.com/RivRetrieve/RivRetrieve/issues/1240) (PR #1251, `main` at `503ed7a3`). Implementing the changes below delivers #1243 as scoped; publishing this vision alone leaves #1243 open.

## Post-#1240 baseline

Two defects originally listed in #1243 were already mitigated at the shared-engine layer in #1240 (`503ed7a3`):

- `fi_syke` (`src/rivretrieve/_internal/providers/fi_syke/fetch.py:114-117`) was moved onto the default `PaginationStopPolicy.SANITIZE_AND_UNRESOLVED`, removing `sanitize_on_stop=False, emit_unresolved_on_stop=False`.
- `it_arpae` malformed Eve page 2+ responses (`step.stop_reason is not None` with `interpretations={}`) no longer fall back to `provider.parse()` (`request_planning.py:660`), eliminating the conflicting `UNRESOLVED` + `FAILED` outcomes and duplicate `source.unsupported_structure` issues.

The remaining provider-local defects below were verified present on `main` at `503ed7a3`.

## Required changes by provider

1. **`fi_syke` (P1-1)**
   - **Uncaught parse crash & malformed-page stop (`src/rivretrieve/_internal/providers/fi_syke/parse.py:190-224`, `fetch.py:96-117`):** Catch `UnsupportedSourceStructureError` in `parse()` and emit `OutcomeStatus.FAILED` with `Issue(severity="error", code="source.unsupported_structure", ...)` per #1240's canonical contract. During paginated fetch, stop pagination immediately on a malformed page (sanitizing prior partial pages) rather than continuing to follow `odata.nextLink` after corrupt content, and avoid emitting conflicting `FAILED` + `UNRESOLVED` outcomes under `PaginationStopPolicy.SANITIZE_AND_UNRESOLVED` (either stop with `interpretations={}`, `stop_reason`, and a `source.unsupported_structure` `Issue` so the default stop policy emits a single `UNRESOLVED` + issue as in `it_arpae`, or suppress default `UNRESOLVED` via `finalize_chain` if emitting `FAILED`).
   - **Pagination stop issues (`src/rivretrieve/_internal/providers/fi_syke/fetch.py:96-117`):** Emit an explicit error `Issue` when pagination stops on an invalid `odata.nextLink` or a cursor cycle (`on_cycle`) rather than stopping with no issue.
   - **Boolean coercion (`src/rivretrieve/_internal/providers/fi_syke/parse.py:113-119`, `generate_catalogue.py:90, 124, 147`):** Reject JSON `bool` values (`isinstance(value, bool)`) as numeric/integer inputs in both runtime parsing and catalogue generation (matching `Lippu_id` validation at `parse.py:137`).

2. **`it_arpae` (P1-2)**
   - **Malformed Eve page 2+ regression coverage:** Add or confirm focused regression coverage proving malformed Eve page 2+ stops cleanly without falling back to `parse.py:710-729` or emitting conflicting `UNRESOLVED` + `FAILED` / duplicate `source.unsupported_structure` issues.
   - **Stateless pagination spec (`src/rivretrieve/_internal/providers/it_arpae/fetch.py:241-339`):** Refactor `_plan_eve_request` off per-request `_init_chain` / `_step_chain` closures onto a stateless/value-equal `BatchPaginationSpec` so deduplicated requests satisfy #1240's strict `entry.pagination == head.pagination` invariant.

3. **`dk_vanda` (P1-4)**
   - **Stage inventory snapshot & series identity (`src/rivretrieve/_internal/providers/dk_vanda/parse.py:198-273`):** Emit a single `COMPLETE` `InventorySnapshot` for `stage` covering all matched stage members (`result` and `resultElevationCorrected`) instead of two separate `COMPLETE` snapshots with the same broad scope (which silently drop raw `result` observations on cache reuse). Set `variant=field` on runtime stage `SourceSeries` (matching `generate_catalogue.py:275`; `series_id` is unchanged).
   - **Catalogue generator & packaged catalogue (`src/rivretrieve/_internal/providers/dk_vanda/generate_catalogue.py:200-217`, `catalogue/products.parquet`):** Switch `generate_catalogue.py` to `product_row()` (`src/rivretrieve/_internal/catalogues/products.py:7-25`) so `products.parquet` advertises canonical target units (`m3/s`, `m`, `degC`) and `observed_property="water_temperature"` instead of raw source units (`l/s`, `cm`, `degC`) and `"temperature"`. Republish the packaged `dk_vanda/catalogue/products.parquet` via the official evidence-backed publication path (`maintenance/catalogue/dk_vanda/official/selection.json` from the private `verification-evidence` archive) and update directly impacted discovery/catalogue tests. Per `AGENTS.md`, if the private archive is unavailable at implementation time, report blocked rather than substituting derived data.

4. **`uk_nrfa` (P1-6)**
   - **Merged lookup window (`src/rivretrieve/_internal/providers/uk_nrfa/fetch.py:129-149`):** Replace `fetch_window=consumers[0].fetch_window` on the shared `/station-info` `PlannedLookup` with public `merge_fetch_windows([need.fetch_window for need in consumers])`.
   - **Eliminate `1+N` raw-byte embedding & honor `ReceiptMode.OMIT` (`src/rivretrieve/_internal/providers/uk_nrfa/fetch.py:129-229`, `config.py:40-54`, `parse.py:67-73, 152-153`):** Attach `resolve_payload` to the `/station-info` `PlannedLookup` (so `retain_bytes=False` wipes lookup bytes under `ReceiptMode.OMIT`) and pass compact parsed peak-rejection metadata rather than embedding raw `/station-info` `bytes` in `UkNrfaSourceCoordinates.peak_metadata_content` for each of the `N` peak product requests (avoiding `1+N` raw-byte retention and redundant JSON decoding).
   - **Remove private engine import (`src/rivretrieve/_internal/providers/uk_nrfa/fetch.py:20, 205`):** Stop importing private `rivretrieve._internal.engine._make_fetch_window` while preserving full-month window semantics for monthly products (`gmf`, `nmf`).

5. **`be_wal` (P1-3)**
   - **Uncaught `FatalContractError` (`src/rivretrieve/_internal/providers/be_wal/parse.py:327, 353-355`):** Catch `FatalContractError` from `validate_ts_id(...)` in `resolve_timeseries_list()` and re-raise as `UnsupportedSourceStructureError` (matching `_validate_block()` at `parse.py:166-169`).
   - **Premature `COMPLETE` inventory (`src/rivretrieve/_internal/providers/be_wal/fetch.py:159-219`):** Remove premature `COMPLETE` `kiwis-pair-inventory` emission in `_finalize_acquisition()`, leaving `COMPLETE` inventory emission to `parse.py` (`parse.py:653-669`).

6. **`bg_nimh` (P1-3)**
   - **Premature `COMPLETE` & duplicate snapshots (`src/rivretrieve/_internal/providers/bg_nimh/fetch.py:113-163`):** Remove premature `COMPLETE` `daily-csv-acquired-inventory` emission in `_finalize_acquisition()`. Repository fact: `bg_nimh`'s premature `COMPLETE` snapshot currently bypasses #1240's `driver.py:2172` downgrade check because `bg_nimh`'s failed parse outcome carries a non-empty `facts_ids` that is a subset of `snapshot.member_facts`; removing `_finalize_acquisition()` fixes both the surviving premature `COMPLETE` snapshot on parse failure and the 2× duplicate daily snapshots on valid days (`parse.py:233-244` remains the sole `COMPLETE` emitter).
   - **Uncaught `csv.Error` (`src/rivretrieve/_internal/providers/bg_nimh/parse.py:89-125`):** Catch `csv.Error` in `_decode_daily_csv_structure()` and re-raise as `UnsupportedSourceStructureError`.

7. **`si_arso` (P1-3)**
   - **Differing archive windows (`src/rivretrieve/_internal/providers/si_arso/fetch.py:128-139`):** Replace the `FatalContractError` on differing archive `fetch_window`s in `SiArsoRequestPlanner.plan_observations()` with public `merge_fetch_windows(...)`.
   - **Uncaught `csv.Error` & non-ASCII `isdigit()` (`src/rivretrieve/_internal/providers/si_arso/parse.py:101-119, 304-330, 421-469`):** Catch `csv.Error` as `UnsupportedSourceStructureError` in `_parse_archive_daily()` and `_parse_archive_monthly_extremes()`, and require `.isascii() and .isdigit()` in `_parse_dmy_date()`, `_parse_dmy_hm()`, and `_parse_archive_monthly_extremes()`.

8. **`no_nve` (P1-3)**
   - **`parse_group` wiring & single-pair fallback (`src/rivretrieve/_internal/providers/no_nve/declaration.py:19-27`, `parse.py:390-396`):** Wire `parse_group = staticmethod(parse_batch_group)` on `_Stages` **and** handle `NoNveBatchCoordinates` in `no_nve/parse.py:parse()`. Repository fact: `driver.py:3679, 3696` invokes `provider.parse_group(...)` only when `len(unparsed_pairs) >= 2` and falls back to `provider.parse(...)` when `len(unparsed_pairs) == 1`, so both paths must accept `NoNveBatchCoordinates`.
   - **Duplicate `outcome_id` crash (`src/rivretrieve/_internal/providers/no_nve/parse.py:74-97`):** Ensure multiple entries in `_decode_pair_series_blocks()` failing with the same `(series_id, reason)` and `definition=None` cannot produce duplicate `outcome_id`s (which currently trigger `FatalContractError` in `driver.py:578-579`).

9. **`au_bom` (P1-3)**
   - **Duplicate `ts_id` blocks (`src/rivretrieve/_internal/providers/au_bom/parse.py:543-709`):** Fail closed on duplicate `ts_id` blocks in `_parse_values_blocks()` by raising `UnsupportedSourceStructureError` (which `_parse_values()` and `parse_values_group()` already convert to `OutcomeStatus.FAILED` + `source.unsupported_structure` isolated to that pair, preventing Pydantic `ValidationError` on `InventorySnapshot`).

10. **`ch_foen` (P1-3)**
    - **Stateless `WindowSubdivisionSpec` & consumer preservation (`src/rivretrieve/_internal/providers/ch_foen/official_fetch.py:98-202`):** Replace the per-request `_on_response` closure with a value-equal/stateless handler so deduplicated requests satisfy #1240's strict `entry.subdivision == head.subdivision` check, and honor all passed `consumers` (removing `del consumers` at line 123).

11. **`ee_est` (P1-3)**
    - **Invalid `jaam_kood` tokens (`src/rivretrieve/_internal/providers/ee_est/series.py:287-303`):** Reject `"0"` and non-ASCII digits in `parse_jaam_kood()` (`not token.isascii() or not token.isdigit() or int(token) <= 0` → `FatalContractError`), matching `_extract_jaam_kood` (`fetch.py:93`) and `FHydroseireCoordinates.__post_init__` (`config.py:73-74`), so `_on_seirejaamad_response()` cleanly converts them to `OutcomeStatus.FAILED` + `source.unsupported_structure` and `generate_catalogue.py` rejects invalid tokens.

## Scope boundaries and exclusions

- **In scope:** The 11 live providers listed above, their directly impacted tests, and the evidence-backed regeneration of `dk_vanda/catalogue/products.parquet`.
- **Out of scope:**
  - Sibling live-provider batch-isolation, redundant `validate_series_rows()`, window-rendering, and outcome-contract alignment in [#1244](https://github.com/RivRetrieve/RivRetrieve/issues/1244) (`au_bom`/`no_nve` batch blast-radius at `parse.py:484-491` and `501-506`, `ch_foen` missing `Issue` on `FAILED` outcomes at `official_parse.py:289-304`, `si_arso` AMP route window clamping at `fetch.py:140-147`, `usgs_nwis`/`fr_hubeau`/`br_ana`/`ar_ina`/`nl_rws`/`de_pegelonline`/`pe_senamhi`/`cz_chmi`).
  - Independent scheduler/auth deadlock ([#1236](https://github.com/RivRetrieve/RivRetrieve/issues/1236)), offline publication runner ([#1241](https://github.com/RivRetrieve/RivRetrieve/issues/1241)), offline origins cleanup ([#1242](https://github.com/RivRetrieve/RivRetrieve/issues/1242)), legacy live-runtime retirement ([#1245](https://github.com/RivRetrieve/RivRetrieve/issues/1245)), `BulkStore` consolidation ([#1246](https://github.com/RivRetrieve/RivRetrieve/issues/1246)), shared live helpers ([#1247](https://github.com/RivRetrieve/RivRetrieve/issues/1247)), and columnar parsing optimization ([#1248](https://github.com/RivRetrieve/RivRetrieve/issues/1248)).

## Externally observable evidence of success

- Focused logic-only tests (developed test-first) covering every provider defect above, including:
  - `fi_syke`: standalone `parse()` on a malformed page returning `FAILED` + `source.unsupported_structure`; paginated fetch on a malformed page stopping immediately and sanitizing prior pages with a `source.unsupported_structure` `Issue` and no conflicting `FAILED` + `UNRESOLVED` outcomes; invalid `odata.nextLink` and cursor cycles emitting an error `Issue`; JSON `bool` rejected in `parse.py` and `generate_catalogue.py`.
  - `it_arpae`: malformed Eve page 2+ producing clean stopped-pagination outcomes without fallback conflicts; deduplicated Eve requests comparing equal on `BatchPaginationSpec`.
  - `dk_vanda`: single `COMPLETE` `InventorySnapshot` for stage preserving both `result` and `resultElevationCorrected` across cache reuse; `variant=field` on runtime stage `SourceSeries`; `generate_catalogue.py` producing canonical `product_row()` output and republished `products.parquet` passing catalogue/discovery checks.
  - `uk_nrfa`: merged lookup `fetch_window` across peak consumers; lookup bytes wiped under `ReceiptMode.OMIT` and no raw `/station-info` bytes embedded in observation coordinates; monthly `gmf`/`nmf` behavior preserved without importing `engine._make_fetch_window`.
  - `be_wal`: malformed `ts_id` in `getTimeseriesList` isolated to `FAILED` + `source.unsupported_structure`; no premature `COMPLETE` inventory from `fetch()`.
  - `bg_nimh`: no premature `COMPLETE` inventory from `fetch()` (parse failure leaves no surviving `COMPLETE` snapshot, valid day emits one `COMPLETE` snapshot); `csv.Error` (e.g., NUL byte) isolated to `FAILED` + `source.unsupported_structure`.
  - `si_arso`: co-requested archive routes with differing `fetch_window`s merge cleanly; `csv.Error` and non-ASCII digits (`"²"`, `"٢٠٢٤"`) isolated without uncaught exceptions.
  - `no_nve`: `parse_group` and single-pair `parse()` fallback both handle `NoNveBatchCoordinates`; multiple identically failing entries produce unique `outcome_id`s without `FatalContractError`.
  - `au_bom`: duplicate `ts_id` blocks fail closed as `FAILED` + `source.unsupported_structure` isolated to the pair.
  - `ch_foen`: deduplicated `WindowSubdivisionSpec` requests compare equal and preserve all merged consumers across overflow, error, and success paths.
  - `ee_est`: `"0"` and non-ASCII digits in `f_seirejaamad.kood` fail cleanly as `FAILED` + `source.unsupported_structure` instead of crashing `plan_observations()`.
- Clean verification runs:
  - `uv run pytest --logic-only`
  - `uv run ruff check`
  - `uv run ruff format --check`
  - `uv run ty check src`
  - Evidence-backed `dk_vanda` catalogue regeneration verification (when private `verification-evidence` archive is present).

## Left to implementation

- Exact stateless handler / coordinate shapes for `ch_foen`, `it_arpae`, and `uk_nrfa` (including whether `uk_nrfa` passes parsed peak-rejection periods via `interpret_payload` or compact structured coordinates, and how `gmf`/`nmf` month-boundary semantics are represented without `_make_fetch_window`).
- Whether `no_nve` resolves duplicate `outcome_id`s by including entry index or deduplicating identical `(series_id, reason)` unsupported outcomes.
- Exact `Issue` code and message wording for `fi_syke` invalid `odata.nextLink` and cursor cycles.
