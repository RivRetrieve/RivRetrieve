# Iceland: Icelandic Meteorological Office (`is_imo`) — provider integration

Promote the Icelandic Meteorological Office (*Veðurstofa Íslands*, `is_imo`)
provider on `port/is-imo` from `CatalogueOnly()` to full lazy `LiveStages`
registration across all `11` admitted products so users can discover stations
and series (`rr.providers`, `rr.products`, `rr.find`, `rr.pick`, `rr.series`,
`rr.describe`, `rr.policy`, `rr.provenance`) and retrieve live observations end
to end through `rr.fetch(selection, ...)` with shared unit conversion
(`cm -> m`), clipping, observation annotations (`is_imo.quality`, inspected via
`result.to_polars(annotations=True)` and `rr.annotations(result, ...)`), and
local `cache="reuse"` storage.

Verified completion of the Step 5 work below completes
[#1392](https://github.com/RivRetrieve/RivRetrieve/issues/1392), Step 5 of
[Program #1299](https://github.com/RivRetrieve/RivRetrieve/issues/1299)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 5 of the provider-port guide](../../docs/maintenance/provider-ports.md#5-provider-integration),
and build directly on the completed visions and merged code from
[Step 1](2026-12-19-is-imo-source-scope-and-access.md) (`#1388`),
[Step 2](2026-12-19-is-imo-station-catalogue-and-metadata.md) (`#1389`),
[Step 3](2026-12-19-is-imo-series-identity-and-physical-meaning.md) (`#1390`),
and [Step 4](2026-12-19-is-imo-retrieval-behavior.md) (`#1391`).

In `RivRetrieve/RivRetrieve`, target `port/is-imo` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's `main` branch and review conventions.

## Verified repository state and readiness

All Step 1–4 building blocks are already merged on `port/is-imo` (`708a7d21`)
and in `RivRetrieve/verification-evidence` `main` (`12e51a0c`):

- `is_imo` is already enrolled in `BUILTIN_PROVIDER_IDS`
  (`src/rivretrieve/_internal/provider_manifest.py`) with a certified 17-file
  format-v3 catalogue (`src/rivretrieve/_internal/providers/is_imo/catalogue/`,
  including verified `station_codes.json`, zero `native.parquet`).
- `src/rivretrieve/_internal/providers/is_imo/` already ships `annotations.py`,
  `series.py`, `config.py`, `parse.py`, `fetch.py`, and `declaration.py`
  (`is_imo.wiskiweb` policy at `0.25 s`, `max_in_flight=2`,
  `operations=("observations", "lookup", "catalogue_capture")`, currently
  `observations=CatalogueOnly()`).
- **Throughput baseline already measured:** Decoding and parsing a real
  `250,000`-row `V414` `W/Cmd_L_LB_S1` chunk (`decode_time_chunk` +
  `decode_data_chunk` + `parse_zarr_chunk`) completes in `~111 ms`
  (`~2.25M rows/s`) with zero new runtime dependencies and no direct `numpy`
  import.
- **All 26 existing live providers use lazy `LiveStages(stages_loader=_load_stages)`:**
  Keeping `declaration.py` free of eager `config`/`fetch`/`parse` imports keeps
  discovery (`import rivretrieve`, `rr.providers()`, `rr.find()`,
  `rr.describe()`, `rr.policy()`) fast and satisfies
  `tests/test_provider_architecture_contracts.py` and
  `tests/test_catalogue_lazy_pushdown.py`.
- **Two repository contracts surfaced during Step 5 pre-flight checks:**
  1. **Shared driver `ParsedSeries.outcomes` contract (`driver/pair_execution.py`
     and `driver/reuse.py`):** The shared driver creates non-empty
     `SuccessfulReplacement` entries (needed for `cache="reuse"`, unmeasured
     slot persistence, and `COMPLETE` reconciled inventory) **exclusively** from
     per-payload `parsed.outcomes` inside `_admit_parsed_payloads` — never from
     `ChainFinalization.outcomes` (`SourceAcquisition.outcomes`, which only
     supplies `OutcomeStatus.EMPTY` replacements). In Step 4, `fetch.py` called
     `parse_zarr_chunk(..., emit_outcome=False)` and put `OutcomeStatus.SUCCESS`
     only on `ChainFinalization`, which Step 5 must align so `rr.fetch` caching
     and inventory reconciliation work cleanly without any shared-engine change.
  2. **Coverage-map & README capability parity (`tests/test_coverage_map.py`):**
     As soon as `is_imo` leaves `CatalogueOnly()`, `tests/test_coverage_map.py`
     enforces `"is_imo": "ISL"` in `docs/scripts/coverage_map.py` and the
     corresponding Iceland provider entry + provider/country counts in
     `README.md`.

## Settled Step 5 integration scope

### 1. Lazy `LiveStages` wiring and driver-aligned chunk outcomes (all 11 products)

- **Promote `declaration.py` to lazy `LiveStages`:** Replace
  `observations=CatalogueOnly()` with
  `observations=LiveStages(stages_loader=_load_stages)` (matching `ee_est`,
  `it_arpae`, and `fr_hubeau`). Keep `declaration.py` free of top-level imports
  from `config`, `fetch`, or `parse`.
- **Stage assembly (`_load_stages()`):** Lazily import and wire:
  - `observation_source = "live"`
  - `config = _config()`
  - `window_declarations = _window_declarations()`
  - `request_planner = IsImoRequestPlanner(station_codes=load_station_codes(_CATALOGUE_DIR))`
  - `parse = staticmethod(_parse)`
- **Single-payload `parse(payload, config)` contract in `parse.py`:**
  Add `parse(payload: Payload, config: ProviderConfig) -> ParsedSeries` matching
  `PlannedAcquisitionProvider` (`src/rivretrieve/_internal/driver/protocols.py`).
  Because IMO splits timestamps (`time/{i}`) and values/qualities (`data/{i}.0`)
  across separate Zarr chunks and every page in `IsImoRequestPlanner`'s
  `BatchPaginationSpec` chain already emits an `InterpretedPayload` (so the
  shared driver never falls back to single-payload `parse()`), `parse()` raises
  `FatalContractError` with a clear message if called directly on an unpaired
  single payload.
- **Align `fetch.py` `ParsedSeries.outcomes` with shared `driver.drive()`:**
  - In `_step_zarr_chain`'s `fetch_data` branch, emit the per-chunk
    `RetrievalOutcome` (`SUCCESS` when the chunk has measured rows, or `EMPTY`
    for an all-`NaN` unmeasured-slot chunk) on `ParsedSeries.outcomes`
    (covering `state_obj.window`, without duplicating the chain-level
    inventory) so `_admit_parsed_payloads` creates per-chunk
    `SuccessfulReplacement`s that `driver/contributions.py:_combine_replacements`
    merges via `concat_native_with_annotations` (preserving both
    `from_measured_rows` and `from_slot_rows` chunks, unmeasured slots in cache,
    and `COMPLETE` reconciled inventories).
  - In `_finalize_zarr_chain`, emit `OutcomeStatus.EMPTY` **only** when zero
    `fetch_data` chunks were parsed (`shape=[0]`, out-of-range, sub-second
    empty, or gap-skipped chunks), while continuing to emit the chain-level
    `COMPLETE` `InventorySnapshot` (and continuing to emit `FAILED` +
    `INCOMPLETE` inventory + `source.unsupported_structure` issue +
    `suppress_default_unresolved=True` on `terminal_failed_reason`).
  - Update the affected `acq.outcomes` assertions in
    `tests/test_is_imo_retrieval.py` to check outcomes across `acq.outcomes` and
    `acq.interpretations` (matching the driver's combined outcome ledger).
- **Enable all 11 admitted products together:** `Q_U_FULL_STATION` (`station`),
  `Q_U_FULL_SITE` (`site`), `W_U_FULL_STATION` (`compiled`), all 7 raw sensor
  stage products `W_L_SK`, `W_L_SK2`, `W_L_BR_S`, `W_L_LB_S`, `W_L_LB_S1`,
  `W_L_LB_S2`, `W_L_RD` (`sensor_*`, `cm -> m` via `Admission ×0.01`), and
  `TWATER_L` (`°C -> degC`).

### 2. End-to-end public API integration tests and live verification

- **Offline end-to-end `rr.fetch(selection, ...)` integration suite** (using
  deterministic in-memory/mocked transport via
  `monkeypatch.setattr(discovery, "HttpClient", ...)` and
  `RIVRETRIEVE_CACHE_DIR`, matching `tests/test_it_arpae.py`, zero network):
  - Full discovery-to-retrieval flow (`rr.find(provider="is_imo", ...)` /
    `rr.pick(...)` → `rr.fetch(selection, start=..., end=...)`) across every
    product family:
    - Discharge: `Q_U_FULL_STATION` (`variant="station"`, `m3/s`) and
      `Q_U_FULL_SITE` (`variant="site"`, `m3/s`),
    - Compiled stage: `W_U_FULL_STATION` (`variant="compiled"`, `m`),
    - Raw sensor stage: `W_L_LB_S1` / `W_L_SK` (`variant="sensor_*"`), proving
      shared `conversion.py` + `Admission` automatically converts raw `cm`
      values to canonical meters `m` (`×0.01`) in `result.to_polars()` while
      preserving `source_unit="cm"` on `PhysicalFacts`,
    - Water temperature: `TWATER_L` (`degC`).
  - Multi-chunk `rr.fetch` merging `from_measured_rows` and `from_slot_rows`
    (including an IEEE `NaN` value with unmapped `quality_key=255`), verifying:
    - `result.to_polars()` contains only finite converted values,
    - `result.to_polars(annotations=True)` exposes `quality_key` and
      `quality_code`,
    - `rr.annotations(result)` reports `unmeasured_count` and
      `rr.annotations(result, schema="is_imo.quality")` exposes the
      `measured=False` unmeasured slot row verbatim, and
    - `rr.series(result)` surfaces the expected `SourceSeries` identity,
      variant, and `COMPLETE` inventory status.
  - Local observation cache reuse (`cache="reuse"` with a temporary
    `RIVRETRIEVE_CACHE_DIR`), confirming a repeated fetch for the same window
    executes **zero** network calls and returns identical converted rows and
    annotations (including preserved `measured=False` unmeasured slots).
  - Error and absence contracts through `rr.fetch`:
    - Out-of-range window on an available catalogued station via `rr.find` →
      `EMPTY`,
    - Empty `shape=[0]` store (`V669` `Q_U_FULL_STATION`, which is marked
      `unavailable` in the catalogue and therefore filtered out by `rr.find`),
      uncatalogued station live filter-Parquet fallback, and excluded non-river
      stations (`V459`/`V416` → `NO_MATCH` with zero HTTP calls) — exercised via
      constructed `_Selection` / `from_bundle` selections,
    - CloudFront `HTTP 200 text/html` SPA fallback → `FAILED` with
      `source.unsupported_structure` issue and `INCOMPLETE` inventory.
  - Update `tests/test_is_imo_catalogue.py` from `CatalogueOnly` to `LiveStages`
    and verify lazy-loading contracts (`tests/test_catalogue_lazy_pushdown.py`
    and `tests/test_provider_architecture_contracts.py`).
- **Bounded live `rr.fetch(selection, ...)` smoke check:** Run a small live
  verification through public `rr.find(provider="is_imo", ...)` →
  `rr.fetch(...)` against IMO's CloudFront host covering:
  - one discharge series (`Q_U_FULL_STATION`),
  - one compiled stage series (`W_U_FULL_STATION`),
  - one `cm -> m` raw sensor stage series (`V414` `W_L_LB_S1` around
    `2026-12-01`, verifying `×0.01` meter conversion plus
    `rr.annotations(result, schema="is_imo.quality")` preservation of the live
    `NaN`/`quality_key=255` unmeasured slot),
  - one water-temperature series (`TWATER_L`), and
  - one live `EMPTY` window via `rr.find` → `rr.fetch` on an available series
    using a pre-record window (plus optionally verifying `V669` `Q_U_FULL_STATION`
    `shape=[0]` via a constructed `_Selection` / `from_bundle`).

### 3. Documentation, coverage map, benchmark stance, and private-archive parity

- **Generated reference tables, coverage map, README, & provider page:**
  - Run `scripts/generate_reference.py` to update
    `docs/_generated/reference-tables.md` (promoting `is_imo` from
    `catalogue-only` to `live`, keeping `tests/test_reference_contracts.py`
    green).
  - Add `"is_imo": "ISL"` to `docs/scripts/coverage_map.py` and add Iceland
    (`is_imo`, `67` stations) to `README.md` (updating the summary sentence to
    `"thirty different providers in twenty-nine countries"` so
    `tests/test_coverage_map.py` passes; regenerating
    `docs/assets/coverage-map.png` and full provider guide stay in Step 7
    `#1394`).
  - Update the status banner in `docs/providers/is_imo.md` to reflect Step 5
    live `rr.fetch` availability.
- **Throughput benchmark (`tests/benchmarks/live_parsing.py`):** Leave
  `tests/benchmarks/live_parsing.py` untouched (currently 12 workloads across
  11 of 30 built-in providers) and record the measured `250,000`-row throughput
  (`~111 ms` / `~2.25M rows/s`) in the Step 5 verification summary.
- **Private archive parity (`RivRetrieve/verification-evidence`):** Update
  `tests/source/test_is_imo_retrieval.py` (line ~55) from asserting
  `CatalogueOnly` to asserting `LiveStages` (matching `de_rlp`'s Step 5 update
  in `tests/source/test_de_rlp_retrieval.py`), and if needed update its replay
  assertion to check combined outcomes across `acq.outcomes` and
  `acq.interpretations` after the `fetch.py` outcome fix. Merge that small
  `RivRetrieve/verification-evidence` PR to `main` cleanly before running final
  controlled `verify.py`.

## Externally observable evidence of success

- `rr.providers()` reports `is_imo` with `credentials == []` and
  `access == "open"`; `rr.products("is_imo")` and
  `rr.series(rr.find(provider="is_imo"))` expose all `11` admitted products;
  `load_manifest` and `docs/_generated/reference-tables.md` (`Shipped software
  capabilities`) report `is_imo` as `live`.
- `rr.fetch(selection, ...)` works end to end across all product families
  (including `cm -> m` Admission scaling, `is_imo.quality` observation
  annotations via `to_polars(annotations=True)` and `rr.annotations(result, ...)`,
  `NaN` unmeasured-slot persistence, `COMPLETE` reconciled inventories, and
  zero-network `cache="reuse"`), verified by both offline mocked-transport
  integration tests and bounded live `rr.fetch` smoke checks.
- Offline test & lint suites pass cleanly (`ruff check`, `ty check`, and
  `pytest --logic-only` on `tests/test_is_imo_*`,
  `tests/test_provider_architecture_contracts.py`,
  `tests/test_provider_declaration.py`,
  `tests/test_catalogue_lazy_pushdown.py`,
  `tests/test_provider_service_policies.py`,
  `tests/test_catalogue_descriptor.py -k is_imo`,
  `tests/test_reference_contracts.py`,
  `tests/test_coverage_map.py`, and
  `tests/test_documentation.py`).
- Controlled `verify.py` passes against the updated
  `RivRetrieve/verification-evidence` `main` commit (`test_is_imo_catalogue.py`,
  `test_is_imo_retrieval.py`, `test_catalogue_origin_certification.py -k is_imo`,
  `test_catalogue_descriptor.py -k is_imo`, `test_station_metadata.py -k is_imo`).
- `#870` remains `- [ ] 🚧` on `port/is-imo` (never checked off before Step 8).

## Explicit scope boundaries and exclusions

- **Do not expand into Step 6–8 scope:** Full multi-scenario verification
  archive evidence & edge-case suite (`#1393`), full provider documentation,
  `docs/assets/coverage-map.png` regeneration, and cross-repo final polish
  (`#1394`), and manual final review (`#1395`) remain separate downstream
  Efforts.
- **Do not modify `tests/benchmarks/live_parsing.py`, `pyproject.toml`, or
  shared engine code:** Reuse existing shared conversion, clipping, assembly,
  and cache storage without adding dependencies or engine changes.
- **Never target `main` in `RivRetrieve/RivRetrieve`:** Target `port/is-imo`
  exclusively, and keep all private/hidden (`external_web_visible != true`)
  source data out of public files and issues.
