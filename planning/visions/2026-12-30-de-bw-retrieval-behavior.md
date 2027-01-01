# Germany (Baden-Württemberg): LUBW UDO 4.0 (`de_bw`) — retrieval behavior

Establish and verify Step 4 of the `de_bw` provider port: deliver the
unwindowed per-station acquisition planner, runtime product configuration, and
columnar Polars observation parser (`config.py`, `fetch.py`, `parse.py`, plus
`validate_station_id` in `series.py`) with focused unit and offline
cache-behavior tests on `port/de-bw` (**zero shared-engine edits**, keeping
`plugin.py` on `observations=CatalogueOnly()` until Step 5), and retain a
bounded Step 4 boundary-probe evidence collection and extended research record
in `RivRetrieve/verification-evidence` (`main`).

Verified completion of the Step 4 work below completes
[#1688](https://github.com/RivRetrieve/RivRetrieve/issues/1688), Step 4 of
[Program #884](https://github.com/RivRetrieve/RivRetrieve/issues/884) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 4 of the provider-port guide](../../docs/maintenance/provider-ports.md#4-retrieval-behavior),
[Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed Steps 1–3 visions on `port/de-bw`:

- [Step 1: source, scope and access](2026-12-30-de-bw-source-scope-and-access.md)
  ([#1685](https://github.com/RivRetrieve/RivRetrieve/issues/1685), PR `#1701`)
- [Step 2: station catalogue and metadata](2026-12-30-de-bw-station-catalogue-and-metadata.md)
  ([#1686](https://github.com/RivRetrieve/RivRetrieve/issues/1686), PR `#1704`,
  code PR `#1707`, evidence PR `RivRetrieve/verification-evidence#317`)
- [Step 3: series identity and physical meaning](2026-12-30-de-bw-series-identity-and-physical-meaning.md)
  ([#1687](https://github.com/RivRetrieve/RivRetrieve/issues/1687), PR `#1726`,
  code PR `#1729` `f2bb4811`, evidence PR
  `RivRetrieve/verification-evidence#321` `6766924f`)

In `RivRetrieve/RivRetrieve`, target `port/de-bw` as the base branch for all
PRs in Steps 1–7 (**never `main`**), and keep all provider code strictly inside
`src/rivretrieve/_internal/providers/de_bw/` and `tests/` — **zero
shared-engine edits on `port/de-bw`**. In `RivRetrieve/verification-evidence`,
target `main` and follow `docs/intake.md`.

## Empirically verified UDO 4.0 retrieval mechanics (2026-12-30)

Read-only anonymous HTTPS probes against
`https://umweltdaten.lubw.baden-wuerttemberg.de/w/` (`User-Agent: RivRetrieve`,
`>= 1.25 s` spacing) and Steps 1–3 retained originals established:

1. **Unwindowed endpoints (`WindowGranularity("none")`):**
   - `WindowGranularity("all")` does not exist in `window_planning.py`;
     RivRetrieve's unwindowed granularity is `WindowGranularity("none")` with
     `WindowRenderingVocabulary.NONE` and `StopConvention.INCLUSIVE` (matching
     `de_rlp`, `co_ideam`, `at_ehyd`, `it_arpae`, and `uk_nrfa`).
   - `landespegel-bw-tagesmittelwert` silently ignores unknown filter
     parameters (`filter.jahr=2026` returned the full `38,046`-row / `1.56 MB`
     `1922–2026` history for station `105` in `0.94 s`, with zero row cap
     observed).
   - `landespegel-bw-tagesaktuelle-werte` returns the rolling 5-day 15-minute
     buffer (`~429–461` rows / `~25 KB` per station in `~0.5–0.7 s`).
2. **No multi-station query filter:**
   - Repeated `filter.messstellen-id=105&filter.messstellen-id=3329` on
     `landespegel-bw-tagesaktuelle-werte` returns only station `105` (`461`
     rows); UDO 4.0 honors only the first `filter.messstellen-id`.
3. **Wire-identical empty `HTTP 200` responses vs `HTTP 400` bad filter values:**
   - Unmeasured station-parameter pairs (`76167` daily `W`, `76167` 15-min
     `Q`), invalid `parameter-id=99`, and unknown station IDs (`999999` on both
     `tagesmittelwert` and `tagesaktuelle-werte`) all return byte-identical
     `HTTP 200` JSON with empty `"values": []` (`87 B` daily, `99 B` 15-min).
   - Non-numeric `filter.messstellen-id=abc` returns `HTTP 400`
     `application/problem+json` (`"key": "mandatory-filter-value-not-set"`).
4. **Mutating intraday daily mean and 15-minute ingestion lag:**
   - `landespegel-bw-tagesmittelwert` publishes a live-mutating partial daily
     mean for the current calendar day (witnessed on station `105`
     `30.12.2026 00:00`, which changed from `"7,30"` at `14:28Z` to `"7,27"` at
     `17:23Z`), and recent days are *ungeprüfte Rohdaten*.
   - `landespegel-bw-tagesaktuelle-werte` is a rolling 5-day buffer of
     *ungeprüfte Rohdaten* with an observed 2–4 h ingestion lag (`15:00` latest
     row when fetched at `17:23Z`).
5. **Pacing and retention terms:**
   - `umweltdaten.lubw.baden-wuerttemberg.de/robots.txt` returns `HTTP 404`;
     neither UDO 4.0, RIPS-Metadaten, nor `UIS-Nutzungsvereinbarung` specifies
     a numeric rate limit or local cache-retention cap.

## Settled Step 4 retrieval design

### 1. Product configuration, station validation, and windowing (`config.py`, `series.py`, `plugin.py`)

- Add `validate_station_id(station_id: str) -> str` to `de_bw/series.py`:
  enforce `isinstance(station_id, str)` and ASCII-only
  `re.compile(r"\A[1-9][0-9]*\Z").fullmatch(station_id)` (canonical positive
  ASCII integer string with no leading zeros, signs, whitespace, trailing
  newlines, or non-ASCII digits; rejects `""`, `"0"`, `"0105"`, `"-1"`,
  `"abc"`, `"١٠٥"`, booleans, and non-strings with `FatalContractError`).
- Define `SERVICE_ID: Final[str] = f"{PROVIDER_ID}.udo"` in
  `src/rivretrieve/_internal/providers/de_bw/plugin.py` (matching
  `de_rlp/plugin.py` and `de_bayern/plugin.py` so Step 5 `plugin.py` does not
  violate the lazy-import wall in `tests/test_catalogue_lazy_pushdown.py` by
  importing `config.py`), while leaving `PLUGIN` strictly unchanged on
  `observations=CatalogueOnly()` with no `service_policies` attached in Step 4.
- Add `src/rivretrieve/_internal/providers/de_bw/config.py` exporting:
  - Frozen `DeBwSeriesRoute(endpoint_slug, parameter_id)` validated against
    `SERIES_SPECS` (`landespegel-bw-tagesmittelwert` / `landespegel-bw-tagesaktuelle-werte`,
    `parameter_id` `1` / `2`).
  - `config() -> ProviderConfig` with `zone=ZoneValue("unknown")` (matching
    Step 3 `time_zone = SOURCE_SILENT`), `cache=None` (no UIS retention cap),
    and all `4` products (`daily_discharge`, `daily_stage`, `15min_discharge`,
    `15min_stage`) carrying `SourceCoordinates(DeBwSeriesRoute(...))`, native
    normalized `ProductConfig.unit` (`Unit.M3_S` for discharge, `Unit.CM` for
    stage; `cm -> m` conversion runs via `PhysicalFacts`/`admission()`), and
    `UnknownTemporalSupport()`.
  - `window_declarations() -> ProductWindowDeclarations` declaring
    `WindowDeclaration(WindowGranularity("none"), WindowRenderingVocabulary.NONE, StopConvention.INCLUSIVE)`
    for all `4` products.

### 2. Per-station request planner (`fetch.py`)

- Add `src/rivretrieve/_internal/providers/de_bw/fetch.py` exporting
  `BASE_URL = "https://umweltdaten.lubw.baden-wuerttemberg.de/w"` and
  `DeBwRequestPlanner` (`SourceRequestPlanner`):
  - `plan_lookups(...)` returns `()` (no prerequisite lookup calls).
  - `plan_observations(...)` plans one independent, clock-free anonymous
    `GET` per requested `(station, product)` for all `4` products (uniform
    per-station acquisition, avoiding unfiltered ~5.7 MB all-station downloads
    and out-of-catalogue Bodensee lake-gauge leakage):
    - URL: `f"{BASE_URL}/{route.endpoint_slug}"`
    - Query params:
      `{"filter.messstellen-id": station_id, "filter.parameter-id": str(route.parameter_id), "dataType": "json"}`
    - Headers: `{"Accept": "application/json"}`
    - `replay_safety=ReplaySafety.SAFE`, `service_id=SERVICE_ID` (imported from
      `.plugin`), `failure_targets=failure_targets_for_consumers((need,))`,
      `interpret_payload=parse`
    - **No `response_meanings` suppression:** HTTP `4xx`/`5xx` responses
      surface normally as `OutcomeStatus.FAILED`.
  - Enforce `need.rendered == ()`, valid `station_id` via
    `validate_station_id`, and valid `DeBwSeriesRoute` in `config.products`,
    raising `FatalContractError` on any violation. No pagination or window
    subdivision is required.

### 3. Columnar parser, error classification, and honest caching coverage (`parse.py`)

- Add `src/rivretrieve/_internal/providers/de_bw/parse.py` exporting
  `parse(payload: Payload, config: ProviderConfig) -> ParsedSeries`:
  - Validate that `payload.station_products` has exactly one `(station, product)`
    pair, `validate_station_id(station)` passes, and
    `payload.source_coordinates.value` matches the configured `DeBwSeriesRoute`
    for `product` (`FatalContractError` on mismatch).
  - Construct `window = SeriesWindow(start=datetime.fromisoformat(payload.fetch_window.start.isoformat()), end=datetime.fromisoformat(payload.fetch_window.end.isoformat()), axis=payload.acquisition_axis)`.
  - Resolve the matching entry in `payload.known_series` (`FatalContractError`
    if `> 1` match or if `len(definition.facts) != 1`; emit
    `OutcomeStatus.UNRESOLVED` if none; emit `OutcomeStatus.UNSUPPORTED` with
    `InventoryCompleteness.COMPLETE` if `admission(fact).status != "supported"`).
  - Reuse `de_bw.series.parse_payload_rows(payload.content, product_id=str(product), station_id=station)`
    for strict JSON, column, dimension, parameter, `messstellen_id`,
    `messwert` (German comma, `"- 0,..."`, no `.`, `-999` → `None`),
    `DD.MM.YYYY HH:MM` (`00:00` daily / quarter-hour 15-min), and duplicate
    timestamp validation. Catch `UnsupportedSourceStructureError` and map it to
    a bounded `OutcomeStatus.FAILED` with
    `Issue(severity="error", code="source.unsupported_structure", ...)`.
  - Build rows column-wise via `build_rows_frame(...)` with
    `time_zone="unknown"`, `source_unit=fact.source_unit.value` (exact
    `"m³/s"` / `"cm"`, **not** `config.products[product].unit`, so
    `validate_rows_against_definitions` passes), and `AnnotationBundle.empty()`,
    preserving `-999` slots as `None` on their timestamps and all other finite
    negative stage/discharge values verbatim. Compute `obs_start` / `obs_end`
    from `min(times)` / `max(times)` (do not assume payload rows are pre-sorted).
  - **Exact `observation_keys` contract:** Whenever emitting an outcome with
    `coverage="observations"`, construct `observation_keys` strictly as unique
    3-tuples `(fact.facts_id, ts, "unknown")` (naive `ts`) filtered to rows
    satisfying `outcome_window.start <= ts <= outcome_window.end` (so
    `RetrievalOutcome.check()` never raises on out-of-window keys). Never emit
    `OutcomeStatus.SUCCESS` with `coverage="observations"` and empty
    `observation_keys`.
  - **Empty `HTTP 200` `values: []`:** Emit `OutcomeStatus.UNRESOLVED` with
    `InventoryCompleteness.INCOMPLETE` (never `EMPTY` / `COMPLETE`) so
    unmeasured series and unknown IDs never claim verified absence or poison
    the cache.
  - **Non-overlapping observations:** When returned rows lie strictly outside
    `window`, emit `OutcomeStatus.UNRESOLVED` and
    `InventoryCompleteness.INCOMPLETE` for `window` (matching `de_rlp`).
  - **`daily_discharge` & `daily_stage` (`CALENDAR_DATE`, full-day bounds `00:00:00`..`23:59:59.999999`):**
    - Split observed `[obs_start, obs_end]` at a conservative timezone-honest
      2-day past-safe cutoff when `retrieved_at` is present:
      `stable_end = datetime.combine(retrieved_at.astimezone(UTC).date() - timedelta(days=2), time.max)`
      (if `retrieved_at` is `None`, treat `[obs_start, obs_end]` as historical
      `coverage="interval"`).
    - **Historical portion** (`hist_start = max(window.start, obs_start)`,
      `hist_end = min(window.end, obs_end, stable_end)` when `hist_start <= hist_end`):
      emit `coverage="interval"` with `OutcomeStatus.SUCCESS` if at least one
      row falls inside `[hist_start, hist_end]`, or `OutcomeStatus.EMPTY` if
      zero rows fall inside `[hist_start, hist_end]` (internal historical gap,
      matching `store/accumulation.py` invariants).
    - **Recent mutating tail** (`tail_start = max(window.start, obs_start, stable_end + 1us)`,
      `tail_end = min(window.end, obs_end)` when `tail_start <= tail_end`):
      filter tail rows strictly to `tail_start <= ts <= tail_end`. If non-empty,
      emit `OutcomeStatus.SUCCESS` with **`coverage="observations"`** and
      explicit `observation_keys` for those tail rows (returned immediately in
      `result.to_polars()`, re-fetched on subsequent calls, and superseded
      cleanly by newer snapshots or once the day passes the 2-day cutoff —
      strictly disjoint from the `coverage="interval"` window so
      `contributions.py` never mixes coverage kinds on one interval). If zero
      rows fall inside `[tail_start, tail_end]` (internal gap inside the tail),
      emit `OutcomeStatus.UNRESOLVED` for `[tail_start, tail_end]`.
    - **Outside observed bounds:** Emit disjoint `OutcomeStatus.UNRESOLVED` for
      requested portions strictly before `obs_start` or strictly after
      `obs_end`.
    - **Inventory snapshot:** Emit `InventoryCompleteness.COMPLETE` over the
      span covered by established `SUCCESS`/`EMPTY` outcomes (or
      `InventoryCompleteness.INCOMPLETE` over `window` if no positive outcome
      was established).
  - **`15min_discharge` & `15min_stage` (`SOURCE_TIMESTAMP`, rolling 5-day raw buffer):**
    - For the observed overlap `[ov_start, ov_end] = [max(window.start, obs_start), min(window.end, obs_end)]`:
      filter rows strictly to `ov_start <= ts <= ov_end`.
      - If at least one row falls inside `[ov_start, ov_end]`: emit
        `OutcomeStatus.SUCCESS` with **`coverage="observations"`** and explicit
        `observation_keys` (matching `it_arpae`'s `coverage="observations"` +
        `_merge_rolling_snapshot_rows` accumulation behavior so aged-out 15-min
        rows are preserved in the store while active queries always refresh),
        and `InventorySnapshot(..., completeness=InventoryCompleteness.COMPLETE, window=covered_window)`
        (using `de_rlp`-style `covered_window` scoping), plus disjoint
        `OutcomeStatus.UNRESOLVED` for requested portions strictly before
        `ov_start` or strictly after `ov_end`.
      - If zero rows fall inside `[ov_start, ov_end]` (internal telemetry gap):
        emit `OutcomeStatus.UNRESOLVED` and `InventoryCompleteness.INCOMPLETE`
        for `window`.

### 4. Pacing baseline carried into Step 5 (`plugin.py`)

- Target Step 5 `PublisherServicePolicy` for `de_bw.udo`:
  - `host_origins=("https://umweltdaten.lubw.baden-wuerttemberg.de",)`
  - `operations=("observations", "catalogue_capture")`
  - `OperatingRecommendation(minimum_interval_seconds=1.0, max_in_flight=1, timeout_seconds=60.0)`
- Keep `PLUGIN` in `plugin.py` on `observations=CatalogueOnly()` with no
  `service_policies` in Step 4 so `tests/test_documentation.py::test_generated_service_policies_table_is_current`
  and pre-Step-5 contracts stay clean until Step 5 wires `LiveStages(...)` and
  `service_policies` together.

## Step 4 scope boundary (what stays out of Step 4)

- Keep `observations=CatalogueOnly()` in `plugin.py` until Step 5 (`#1689`).
- Do **not** modify `src/rivretrieve/_internal/providers/de_bw/catalogue/*` or
  `declarations/de_bw/catalogue.json` (Step 4 changes no catalogue facts or
  `PhysicalFacts`).
- Do **not** add `service_policies` to `PLUGIN`, `docs/providers/de_bw.md`,
  `README.md`, or live network tests in Step 4; those belong to Steps 5–7
  (`#1689`–`#1691`).
- **Zero shared-engine edits on `port/de-bw`**, and do not weaken shared test
  contracts.

## Step 4 deliverables and evidence of success

1. **Private Step 4 boundary-probe evidence and research continuation
   (`RivRetrieve/verification-evidence`, PR targeting `main`, independently
   reviewed):**
   - Capture and publish a small, polite, serial (`>= 1.25 s` interval,
     anonymous, `User-Agent: RivRetrieve`) Step 4 retrieval-probe collection
     `de_bw-retrieval-2026-12-30-v1` (or dated equivalent) retaining the 5 live
     boundary probes:
     - `HTTP 400` bad `filter.messstellen-id=abc`,
     - `HTTP 200` `values: []` on `filter.parameter-id=99`,
     - `HTTP 200` `values: []` on `tagesaktuelle-werte` unknown station
       `999999`,
     - ignored unknown filter `filter.jahr=2026` on `105` `tagesmittelwert`,
     - repeated `filter.messstellen-id=105&filter.messstellen-id=3329` on
       `tagesaktuelle-werte` returning only `105`.
     Package via `archive intake`, publish via `archive publish`, register in
     `inventory/collections.json`, verify `archive validate` and independent
     `archive fetch` SHA-256 byte parity, and immediately delete temporary
     local staging directories.
   - Add a matching `TestBinding` for `de_bw-retrieval-2026-12-30-v1` in
     `archive/test_bindings.py` (under `maintenance/observations/de_bw/retrieval`,
     matching `de_rlp-retrieval-2026-12-19-v1`, `it_arpae-retrieval-2026-11-30-v1`,
     and `il_iwa-retrieval-2026-12-18-v1`), extend
     `research/de-bw-source-access.md` with Section 7 (Step 4 retrieval
     mechanics, boundary probes, split-coverage daily caching rule, rolling
     15-min snapshot rule, and `de_bw.udo` pacing baseline), and update
     `tests/test_de_bw_catalogue_evidence.py` to assert registration and
     binding of `de_bw-retrieval-2026-12-30-v1`.
   - Pass `archive validate` and `pytest -q` in `RivRetrieve/verification-evidence`.
2. **Public `de_bw` retrieval modules and tests (`RivRetrieve/RivRetrieve`, PR
   targeting `port/de-bw`, independently reviewed):**
   - Add `validate_station_id` to `src/rivretrieve/_internal/providers/de_bw/series.py`.
   - Implement `src/rivretrieve/_internal/providers/de_bw/config.py`,
     `src/rivretrieve/_internal/providers/de_bw/fetch.py`, and
     `src/rivretrieve/_internal/providers/de_bw/parse.py` strictly inside
     `src/rivretrieve/_internal/providers/de_bw/` (zero shared-engine edits,
     `TID251`-clean, `plugin.py` stays `CatalogueOnly()`).
   - Add focused offline tests in `tests/test_de_bw_retrieval.py` covering:
     - `config()`, `window_declarations()`, `validate_station_id`, and
       `DeBwRequestPlanner` (URLs, params, headers, `ReplaySafety.SAFE`,
       `service_id="de_bw.udo"`, empty `response_meanings`, rejection of
       rendered windows and invalid station IDs);
     - `parse()` across all `4` products: daily historical `coverage="interval"`
       vs trailing `<= 2`-day mutating tail `coverage="observations"` (with
       exact 3-tuple `observation_keys` filtered strictly to the tail window,
       covering historical-only, tail-only, split, and internal-gap `EMPTY` /
       `UNRESOLVED` cases), `15min_*` `coverage="observations"` (plus internal
       gap `UNRESOLVED`/`INCOMPLETE`), unsorted input rows, disjoint pre/post
       `UNRESOLVED` gaps, non-overlapping observations `UNRESOLVED`, empty
       `values: []` → `UNRESOLVED` + `INCOMPLETE`, `-999` → `None` preserving
       timestamp, verbatim negative stage/discharge,
       `UnsupportedSourceStructureError` → bounded `FAILED` +
       `source.unsupported_structure`, missing `known_series` → `UNRESOLVED`,
       and unsupported `admission()` → `UNSUPPORTED`;
     - offline accumulated-store / driver replay tests proving: (a) cached
       historical daily spans are reused without re-fetching, (b) mutating
       intraday today values are returned immediately and cleanly replaced on
       re-fetch (and promoted to `coverage="interval"` once past the 2-day
       cutoff), and (c) rolling 15-min snapshots preserve aged-out rows in the
       store while refreshing the active window.
   - Verify passing `tests/test_de_bw_retrieval.py`, `tests/test_de_bw_series.py`,
     `tests/test_de_bw_catalogue.py`, `tests/test_provider_architecture_contracts.py`,
     `tests/test_package.py`, `tests/test_catalogue_lazy_pushdown.py`,
     `tests/test_documentation.py::test_generated_reference_is_current`,
     `docs/scripts/metadata_fields.py --check`, `ruff check`, and
     `ruff format --check` (zero shared-engine edits: `git diff --name-only origin/port/de-bw -- src/` confined to `src/rivretrieve/_internal/providers/de_bw/`).
   - Verify `plugin.py` still passes lazy-import and `CatalogueOnly()` checks
     and controlled `verify.py --catalogue-inputs` stays green against the
     Step 3 packaged catalogue and updated `verification-evidence` `main`.
3. **Public handoff:** Only after both PRs are merged and verified on
   `RivRetrieve/verification-evidence` `main` and `RivRetrieve/RivRetrieve`
   `port/de-bw`:
   - post a concise, safe public Step 4 handoff summary on
     [#1688](https://github.com/RivRetrieve/RivRetrieve/issues/1688) (keeping
     private originals and receipts out of public issues and this repository),
     close `#1688`, and confirm `#884` remains open and `#870` stays `- [ ] 🚧`.

## Material unknowns carried forward (out of Step 4 scope)

- **Step 5 (`#1689`):** Wiring `observations=LiveStages(stages_loader=...)` and
  `service_policies=(_UDO_POLICY,)` onto `PLUGIN` in `plugin.py`, end-to-end
  `rr.fetch(...)` live verification across all `4` products and edge-case
  stations (`105`, `1137`, `3329`, `76167`, `76170`), and `TID251` + lazy-import
  verification.
- **Steps 6–7 (`#1690`–`#1691`):** Full verification suite, `docs/providers/de_bw.md`,
  `README.md`, and request-policy reference generation.

Step 4 is complete when `de_bw-retrieval-2026-12-30-v1` and Section 7 of
`research/de-bw-source-access.md` are merged on
`RivRetrieve/verification-evidence` `main`, `config.py`, `fetch.py`,
`parse.py`, `validate_station_id`, and `tests/test_de_bw_retrieval.py` are
merged and verified on `port/de-bw` (with `CatalogueOnly()` intact and zero
shared-engine edits), and the safe public handoff summary is posted and `#1688`
is closed. Stop at the Step 4 handoff; do not begin Steps 5–7.
