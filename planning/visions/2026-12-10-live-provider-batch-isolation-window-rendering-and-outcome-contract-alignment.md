# Live-provider batch isolation, window-rendering, and outcome contract alignment

Tighten per-station and per-pair failure isolation across batched live providers, prevent silent truncation at Hub'Eau's 20,000-row ceiling, remove redundant hot-path row validation, fix multi-consumer and window-rendering contract defects, and finish aligning live providers onto the core contracts and public helpers settled in [#1240](https://github.com/RivRetrieve/RivRetrieve/issues/1240).

This work is part of [Program #1239](https://github.com/RivRetrieve/RivRetrieve/issues/1239), grounded in [discussion #1244](https://github.com/RivRetrieve/RivRetrieve/issues/1244) and the triple-checked audit in [#1214](https://github.com/RivRetrieve/RivRetrieve/issues/1214) (re-verified on `main` at `1aa14b95`, after #1240 and [#1243](https://github.com/RivRetrieve/RivRetrieve/issues/1243) landed). Implementing the changes below completes #1244; publishing this vision alone leaves #1244 open.

## Settled domain and failure-isolation decisions

1. **`usgs_nwis` cross-page duplicate observations — isolate per station/series:**
   - When `(series_id, time)` repeats across pages in a multi-station cursor chain while cursor URLs are advancing normally, isolate the failure to the offending station/series (`OutcomeStatus.UNRESOLVED`) so independent sibling stations in the 50-station batch can continue paging and return results.
   - Any isolated page-2+ failure in a paginated chain (`usgs_nwis` or `fr_hubeau`) must sanitize or exclude earlier partial pages for the offending station/series so it never leaks partial rows or a `SUCCESS` outcome alongside its failure outcome, while preserving sibling stations' pages.
   - Keep exact cursor-URL cycles (`_on_cycle`) and unattributable errors as whole-batch stops.
2. **`fr_hubeau` 20,000-row hard cap — truncation guard plus daily batch-size budgeting:**
   - Never return truncated data as `SUCCESS`. Detect Hub'Eau's 20,000-row cap (HTTP 206 with `next is None`, `count > 20_000`, or accumulated rows `< count` at chain end) and stop/sanitize as `UNRESOLVED`.
   - Proactively cap daily batch sizes by window length (mirroring `_temperature_batch_limit`) so ordinary multi-station daily queries stay under the 20,000-row ceiling rather than failing.
3. **Unattributable vs. attributable malformed blocks in multi-station batches (`fr_hubeau`, `au_bom`, `no_nve`) — strict envelope integrity:**
   - Isolate **attributable** per-station/per-pair parse failures so sibling stations/pairs still succeed:
     - `fr_hubeau`: row with a known requested `code_station` that fails validation.
     - `au_bom`: block dict with a known `ts_id` belonging to a single pair that lacks `columns` or `data`.
     - `no_nve`: block dict with a known requested `(stationId, parameter)` whose `serieVersionNo` is malformed.
   - Fail the whole batch/chain on **unattributable** envelope corruption (non-object rows/blocks, missing station/`ts_id`, or unexpected unrequested stations/parameters not explicitly ignored, preserving `au_bom`'s existing ignoring of unrequested `ts_id` blocks and `no_nve`'s `ignored_batch_keys`), because a corrupted envelope cannot be trusted for sibling stations.

## Required changes and repository facts (`main` at `1aa14b95`)

### 1. Batch isolation, double-outcome, and truncation fixes (`P1-5`)

- **`usgs_nwis` (`src/rivretrieve/_internal/providers/usgs_nwis/fetch.py`):**
  - Isolate cross-page duplicate `(series_id, time)` failures to the offending station/series instead of returning a batch-wide `stop_reason` that sanitizes all sibling stations (`fetch.py:485-499`).
  - Respect `page_acq.failed_requests` in `_finalize_chain` (`fetch.py:539-592`) so transport failures do not emit duplicate `FAILED` + `UNRESOLVED` outcomes.
  - Stop emitting duplicate `UNSUPPORTED` + `UNRESOLVED` for per-series parse errors (`fetch.py:460-469, 548-555`).
  - Return a batch `stop_reason` on `unattributable_error` (`fetch.py:451-458`) so paging stops and partial pages are sanitized rather than leaving `SUCCESS` alongside `UNRESOLVED`.
- **`fr_hubeau` (`src/rivretrieve/_internal/providers/fr_hubeau/parse.py`, `fetch.py`):**
  - Isolate attributable per-station row errors instead of setting a shared `page_error` that fails all sibling stations (`parse.py:365-385, 426-433`); retain whole-batch stop/fail for unattributable rows.
  - Fix the single-station pagination path (`parse.py:300-321`) so an empty trailing page after rows on an earlier page does not emit both `EMPTY` and `SUCCESS`.
  - Add Hub'Eau 20,000-row truncation detection (note `payload.origin.status_code` is already populated from `TransportResponse.status_code` and Hub'Eau returns HTTP 206 on intermediate paginated pages too, so combine status/count/cursor checks accurately) and dynamic daily batch-size budgeting in `fetch.py`.
- **`au_bom` (`src/rivretrieve/_internal/providers/au_bom/parse.py:484-490`) & `no_nve` (`src/rivretrieve/_internal/providers/no_nve/parse.py:488-518`):**
  - Isolate attributable malformed blocks per pair while preserving whole-batch failure on unattributable envelope corruption (preserving `no_nve`'s `ignored_batch_keys` behavior landed in #1253).
- **`br_ana` (`src/rivretrieve/_internal/providers/br_ana/parse.py:351-399, 453, 542`):**
  - Do not leak `SourceStructureError`-failed series into `observed_ids` / `InventorySnapshot.members`. Keep failed `SourceSeries` definitions in `ParsedSeries.series` so their `UNSUPPORTED` outcomes still resolve cleanly.

### 2. Redundant hot-path validation (`P1-7`)

- Remove redundant `validate_series_rows()` calls in:
  - `src/rivretrieve/_internal/providers/ar_ina/parse.py:476`
  - `src/rivretrieve/_internal/providers/it_arpae/parse.py:356`
  - `src/rivretrieve/_internal/providers/si_arso/parse.py:1027`
  - `src/rivretrieve/_internal/providers/usgs_nwis/parse.py:396`
- **Preserve** the `ar_ina/parse.py:470-474` `stop_extension` row clip (`window.start <= naive_time <= window.end`) while `driver.py` does not deduplicate overlapping chunks. Verify no unit tests call `parse()` directly relying on `validate_series_rows()` raising inside `parse()`.

### 3. Window-rendering alignment and multi-consumer fixes (`P1-8`)

- **Window-rendering alignment:**
  - `nl_rws` (`src/rivretrieve/_internal/providers/nl_rws/fetch.py:54-59, 135-136`, `config.py`): preserve documented Waterwebservices DDAPI 2.0 fixed `+01:00` request/response semantics (`docs/providers/nl_rws.md`) without silently bypassing `window_planning` / declared rendering.
  - `de_pegelonline` (`src/rivretrieve/_internal/providers/de_pegelonline/fetch.py:90-99, 160-189`, `config.py`): preserve documented PEGELONLINE REST v2 DST-aware `Europe/Berlin` offsets (`fold=0` start, `fold=1` end, spring-forward gap advancement) without silently bypassing `window_planning` / declared rendering.
  - `it_arpae` (`src/rivretrieve/_internal/providers/it_arpae/fetch.py:342-344`, `config.py:109-114, 138-141`): align `rt_data`'s window declaration (`WindowGranularity("none")` vs. `/{start_date}/{end_date}` path formatting) so `fetch.py` consumes rendered windows cleanly and cache/padding behavior remains faithful for the ~15-day rolling feed.
- **Multi-consumer bugs:**
  - `ar_ina` (`src/rivretrieve/_internal/providers/ar_ina/fetch.py:180, 215, 232-236, 359-385`): set `window_in_identity=False` on windowless lookups so consumers with different windows deduplicate; stamp each consumer's own window (not a merged batch window, dropping the `_merge_fetch_windows` use) onto `pair_inventory.window` and `NO_MATCH`/`UNRESOLVED` outcomes; set `pair_inventory.origin` faithfully when `lookup_acq_id is None` (`"catalogue"` when established from `coords.published_series_id`, or derived from `pair_known`) instead of hardcoding `"response"`.
  - `si_arso` (`src/rivretrieve/_internal/providers/si_arso/fetch.py:142-149`): merge consumer windows via `merge_fetch_windows` for `SiArsoAmpCoordinates` (matching archive coalescing fixed in #1253) instead of clamping sibling consumers to consumer 1's window.
  - `pe_senamhi` (`src/rivretrieve/_internal/providers/pe_senamhi/parse.py:67-85, 217`): disambiguate `snapshot_id` across coalesced monthly products sharing one `acquisition_id`.
  - `cz_chmi` (`src/rivretrieve/_internal/providers/cz_chmi/parse.py:62-63`): allow narrowed single-pair payloads when `tuple(requested)` is a valid subset of `request_coordinates.ts_con_ids` rather than raising `FatalContractError`.

### 4. #1240 outcome-contract and shared-helper alignment

- **`UnsupportedSourceStructureError` canonical contract (`OutcomeStatus.FAILED` + `Issue(severity="error", code="source.unsupported_structure", ...)`):**
  - Update `ba_fhmzbih` (`src/rivretrieve/_internal/providers/ba_fhmzbih/parse.py:59-82`, `_metadata_failure`), which currently emits `OutcomeStatus.UNSUPPORTED` + `code="unsupported_source_structure"`.
  - Update `ch_foen` (`src/rivretrieve/_internal/providers/ch_foen/official_parse.py:289-304`, `_failed_parsed`), which currently emits `OutcomeStatus.FAILED` with no `Issue`.
- **Public planning helpers (`src/rivretrieve/_internal/request_planning.py`):**
  - Migrate the remaining 6 private `_merge_fetch_windows` imports (`at_ehyd`, `au_bom`, `ba_fhmzbih`, `ie_opw`, `no_nve`, `pe_senamhi`) to public `merge_fetch_windows` (`ar_ina` drops its `_merge_fetch_windows` use under Section 3).
  - Migrate the 9 local `_request_target` helpers (`at_ehyd`, `au_bom`, `co_ideam`, `dk_vanda`, `fi_syke`, `ie_opw`, `it_arpae`, `si_arso`, `uk_nrfa`) to public `failure_targets_for_consumers` (note `si_arso/fetch.py:164` currently normalizes via `validate_station_id(need.station)`—verify whether normalization is already guaranteed or must be preserved).

## Scope boundaries and exclusions

- **In scope:** The live-provider fixes, window-rendering alignment, #1240 outcome-contract and helper call-site migrations listed above, any minimal `request_planning.py` support needed for per-consumer/per-series partial-page sanitization in paginated chains, plus focused logic-only tests and directly affected docstrings.
- **Out of scope:** Legacy live-runtime scaffolding retirement ([#1245](https://github.com/RivRetrieve/RivRetrieve/issues/1245)), `BulkStore` consolidation ([#1246](https://github.com/RivRetrieve/RivRetrieve/issues/1246)), shared live-runtime helpers and memoization ([#1247](https://github.com/RivRetrieve/RivRetrieve/issues/1247)), offline catalogue tooling ([#1241](https://github.com/RivRetrieve/RivRetrieve/issues/1241), [#1242](https://github.com/RivRetrieve/RivRetrieve/issues/1242)), columnar parsing optimization ([#1248](https://github.com/RivRetrieve/RivRetrieve/issues/1248)), broad maintainer doc refreshes ([#1249](https://github.com/RivRetrieve/RivRetrieve/issues/1249)), and [#1236](https://github.com/RivRetrieve/RivRetrieve/issues/1236).

## Externally observable evidence of success

- Focused, test-first logic-only tests covering every defect and contract above, including negative and multi-consumer cases:
  - `usgs_nwis`: single-station cross-page duplicate isolates to that station/series while siblings succeed; cursor cycles and `unattributable_error` stop and sanitize the batch; no duplicate `FAILED`+`UNRESOLVED` or `UNSUPPORTED`+`UNRESOLVED`.
  - `fr_hubeau`: attributable bad row isolates per station while unattributable row fails the batch; single-station empty trailing page emits `SUCCESS` only; 20,000-row truncation stops and sanitizes as `UNRESOLVED`; daily batch sizes are dynamically budgeted by window length.
  - `au_bom` & `no_nve`: attributable malformed blocks isolate per pair while unattributable envelope corruption fails the batch.
  - `br_ana`: failed series excluded from `observed_ids` / `InventorySnapshot.members` while remaining resolvable in `ParsedSeries.series`.
  - Redundant `validate_series_rows()` removed in all 4 providers while `ar_ina`'s `stop_extension` clip remains tested and intact.
  - `nl_rws`, `de_pegelonline`, and `it_arpae` `rt_data` window rendering aligned cleanly with preserved upstream timezone/window semantics.
  - Multi-consumer tests for `ar_ina` (lookup dedup, per-consumer windows, `pair_inventory.origin`), `si_arso` AMP window merging, `pe_senamhi` distinct `snapshot_id`s, and `cz_chmi` narrowed single-pair payloads.
  - `ba_fhmzbih` metadata failures and `ch_foen` `UnsupportedSourceStructureError` emitting `OutcomeStatus.FAILED` + `source.unsupported_structure` `Issue`.
- Clean verification runs:
  - `uv run --frozen pytest --logic-only`
  - `uv run --frozen ruff check`
  - `uv run --frozen ruff format --check`
  - `uv run --frozen ty check src`

## Left to implementation

- Mechanism for sanitizing earlier partial pages of an isolated failing station/series in paginated chains (`usgs_nwis`, `fr_hubeau`) while preserving sibling pages (e.g., per-consumer/per-series sanitization in `request_planning.py` `ChainFinalization` vs. provider-side buffering).
- Whether `src/rivretrieve/_internal/window_planning.py` gains optional timezone/offset rendering support so `nl_rws` and `de_pegelonline` consume `window.start`/`window.stop` directly vs. declaring an explicit offset-rendering vocabulary/contract rather than silently overriding `ISO_INSTANT`.
- Exact daily row-budget formula/constants in `fr_hubeau/fetch.py` (following `_temperature_batch_limit`'s pattern).
- Exact `it_arpae` `rt_data` window-declaration configuration (e.g., `WindowGranularity("date")` + `DATE` + padding) so cache and rolling-feed behavior remain faithful.
- Whether to remove the temporary `_merge_fetch_windows` and `_failure_targets_for_consumers` private aliases in `request_planning.py` once all provider call sites migrate.
