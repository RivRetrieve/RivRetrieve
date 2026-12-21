# Germany (Nationwide): BfG/LAWA NIWIS (`de_niwis`) — provider integration

Implement Step 5 of the `de_niwis` provider port: wire Germany's BfG/LAWA
NIWIS daily discharge (`abfluss`) and daily stage (`wasserstand`) routes
end-to-end into RivRetrieve's public `rr.fetch(...)` live retrieval API on
`port/de-niwis` (never `main`), delivering a columnar Polars parser
(`parse.py`), lazy `LiveStages` and upgraded `PublisherServicePolicy` in
`declaration.py`, refreshed generated reference/policy tables, comprehensive
offline unit/integration/cache tests, and a bounded read-only live smoke check.

Verified completion of the Step 5 work below completes
[#1441](https://github.com/RivRetrieve/RivRetrieve/issues/1441), Step 5 of
[Program #1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 5 of the provider-port guide](../../docs/maintenance/provider-ports.md#5-provider-integration),
[docs/maintenance/testing.md](../../docs/maintenance/testing.md), and the
completed Steps 1–4 visions on `port/de-niwis`:
- [Step 1: source, scope and access](2026-12-20-de-niwis-source-scope-and-access.md) ([#1437](https://github.com/RivRetrieve/RivRetrieve/issues/1437))
- [Step 2: station catalogue and metadata](2026-12-20-de-niwis-station-catalogue-and-metadata.md) ([#1438](https://github.com/RivRetrieve/RivRetrieve/issues/1438))
- [Step 3: series identity and physical meaning](2026-12-20-de-niwis-series-identity-and-physical-meaning.md) ([#1439](https://github.com/RivRetrieve/RivRetrieve/issues/1439))
- [Step 4: retrieval behavior](2026-12-20-de-niwis-retrieval-behavior.md) ([#1440](https://github.com/RivRetrieve/RivRetrieve/issues/1440))

In `RivRetrieve/RivRetrieve`, target **`port/de-niwis`** as the base branch
for all PRs in Steps 1–7 (**never `main`**). No changes to
`RivRetrieve/verification-evidence` are required for Step 5 unless the bounded
live smoke check uncovers an unexpected source discrepancy.

## Scope boundaries and explicit exclusions

- **In scope for Step 5 (`#1441`):**
  - `src/rivretrieve/_internal/providers/de_niwis/parse.py` (`parse`,
    `parse_records`, columnar Polars parsing, `-777.0`/`null` sentinel masking,
    `ObservationAnnotationTable.from_slot_rows` attachment, structural
    fail-closed checks, and cache-safe interval/unresolved outcomes).
  - `src/rivretrieve/_internal/providers/de_niwis/declaration.py`: switch from
    `CatalogueOnly()` to lazy `LiveStages(stages_loader=_load_stages)` and
    upgrade `_NIWIS_API_POLICY` to Step 4's verified live policy.
  - Refresh generated documentation tables (`docs/_generated/reference-tables.md`
    and `docs/request-policies.md`) via `scripts/generate_reference.py`, register
    `"de_niwis": "DEU"` in `docs/scripts/coverage_map.py`, update `README.md`
    (provider count to thirty-two and add the `de_niwis` row with `395`
    stations in the Providers and access table) so `tests/test_coverage_map.py`
    stays green, and update the top status banner in `docs/providers/de_niwis.md`
    from `Step 2 — Catalogue only` to `Step 5 — Live retrieval in progress`
    (leaving full user prose and final `docs/assets/coverage-map.png` refresh
    to Step 7 `#1443`).
  - Update the Step 2/4 `CatalogueOnly()` assertions in
    `tests/test_de_niwis_catalogue.py` and `tests/test_de_niwis_fetch.py`.
  - Add offline TDD test suites (`tests/test_de_niwis_parse.py` and
    `tests/test_de_niwis_integration.py`) covering parser edge cases, public
    `rr.fetch(...)` end-to-end retrieval with stub transports, `cm` → `m`
    conversion, `result.to_polars(annotations=...)` / `rr.annotations(result)`,
    `cache="reuse"` / `"refresh"`, multi-chunk assembly, and partial-failure
    isolation.
  - Execute one bounded, read-only live `rr.fetch(...)` smoke check against
    live NIWIS on 2 representative gauges (`abfluss` and `wasserstand`, not
    archived, recorded in PR verification notes) to verify real-wire end-to-end
    behavior before Step 6.
- **Explicitly deferred to Steps 6–8:**
  - Stratified live/retained-evidence verification across all 15 German
    jurisdictions and regional benchmark dataset comparison (`CAMELS-DE` /
    `E-STREAMS`) belong to Step 6 ([#1442](https://github.com/RivRetrieve/RivRetrieve/issues/1442)).
  - Full user-facing provider documentation in `docs/providers/de_niwis.md`
    belongs to Step 7 ([#1443](https://github.com/RivRetrieve/RivRetrieve/issues/1443)).
  - Final alignment with `main` and manual review/merge into `main` belong to
    Step 8 ([#1444](https://github.com/RivRetrieve/RivRetrieve/issues/1444)).
  - Keep packaged catalogue artifacts (`src/rivretrieve/_internal/providers/de_niwis/catalogue/`,
    including `provider.json` with `bulk_observations: "none"`) unchanged — no
    catalogue rebuild is required in Step 5.

## Settled implementation contract

### 1. Columnar parser (`src/rivretrieve/_internal/providers/de_niwis/parse.py`)

Follow the columnar Polars pattern established in `ie_opw/parse.py`,
`it_bolzano/parse.py`, and `de_pegelonline/parse.py` (no `list[dict]` frame
construction, no custom per-page caches, direct `ParsedSeries` construction):

- **Entry points:**
  - `parse(payload: Payload, config: ProviderConfig) -> ParsedSeries`: validates
    that `len(payload.station_products) == 1`, `validate_station_id(station)`
    succeeds, and `product in config.products` with
    `config.products[product].coordinates.value == payload.source_coordinates.value`
    (raising `FatalContractError` on contract mismatch), then delegates to
    `parse_records(payload, station, product)`.
  - `parse_records(payload: Payload, station: str, product: ProductId) -> ParsedSeries`:
    catches `UnsupportedSourceStructureError` and isolates it via
    `_failed_parsed(...)` with `series_id=None`, `series=()`, `inventories=()`,
    `OutcomeStatus.FAILED`, and `Issue(severity="error", code="source.unsupported_structure", details={"station_id": station, "product_id": str(product), "outcome_id": outcome_id}, provider_id=ProviderId("de_niwis"))`
    (matching `it_bolzano/parse.py` and `de_pegelonline/parse.py`, so
    `wasserstand` failure isolation never calls `source_series` without
    `vertical_datum`).
- **Fail-closed structural validation (all raise `UnsupportedSourceStructureError`):**
  1. Payload must decode as valid UTF-8 JSON and be a JSON array (`list`).
  2. **Silent-truncation guard:** If `len(records) >= ROW_CAP` (`15_000`,
     imported from `config.py`), raise `UnsupportedSourceStructureError` so a
     truncated response can never be accepted or cached as complete.
  3. Every element must be a JSON object (`dict`) whose `messstelleNr` equals
     `station` verbatim (preventing silent cross-station contamination).
  4. Every row must pass Step 3's `classify_observation_row(entry, product_id=str(product))`
     (validating ISO `YYYY-MM-DD` `datum`, exact `einheit` `"m³/s"` / `"cm"`,
     string-or-null `flag`, finite numeric-or-null `messwert`, masking
     `-777.0` / `null` to `measured=False, value=None` while preserving genuine
     negative stage such as `-15.0 cm`).
  5. **Duplicate-date rejection:** If any `datum` appears more than once in one
     response array, raise `UnsupportedSourceStructureError`.
- **Series & admission resolution:**
  - Look up matching `(station, str(product))` entries in `payload.known_series`;
    if more than one matches, raise `FatalContractError`.
  - If one matches, use it directly (preserving the station's catalogued
    `hoehensystem` `vertical_datum` on `wasserstand`).
  - If none matches:
    - For `abfluss`, construct `source_series(station, "abfluss", origin="response")`
      and pass through `reuse_known_series(..., payload.known_series)`.
    - For `wasserstand`, **never guess a vertical datum** (`hoehensystem` is
      not published in observation JSON): return `OutcomeStatus.UNRESOLVED`
      with empty rows and no series/inventory (matching `de_pegelonline/parse.py`).
  - Require `len(definition.facts) == 1` (`FatalContractError` otherwise); if
    `admission(fact).status != "supported"`, return `OutcomeStatus.UNSUPPORTED`
    with `InventoryCompleteness.COMPLETE` over `window`.
- **Ascending normalization & columnar assembly:**
  - NIWIS returns rows strictly descending by `datum`. Normalize slots to
    strictly ascending `datum` order (O(n) reverse when strictly descending;
    sort by `observation_date` if arbitrary order), keeping `all_times`,
    `all_measured`, `all_values`, and `all_flags` aligned.
  - Partition measured rows (`measured == True`) into parallel typed lists
    (`meas_times`, `meas_values`) and build `measurement_indices` (`0, 1, ...`
    for measured slots, `None` for unmeasured `-777.0` / `null` slots).
  - Build `rows_df` column-wise via `provider_series.build_rows_frame` (with
    `RowsSchema.polars_schema`, `time_zone="unknown"`, and
    `source_unit=fact.source_unit.value`, using an empty-frame short-circuit
    when `not meas_times`).
  - Build the observation annotation table via Step 3's
    `build_observation_annotations(...)` (`ObservationAnnotationTable.from_slot_rows`
    on `DE_NIWIS_OBSERVATION_SCHEMA`, `time_zone="unknown"`) whenever
    `len(records) > 0`, and attach it in
    `AnnotationBundle(observation_tables={DE_NIWIS_OBSERVATION_SCHEMA.schema_id: ann_table})`.
- **Coverage, all-sentinel, empty, and uncovered-edge outcomes:**
  - **Empty `HTTP 200 []` (`not records`):** Return `OutcomeStatus.UNRESOLVED`
    and `InventoryCompleteness.INCOMPLETE` over `window` (never cache empty
    `[]` as permanently empty — protects lagging state uploads, pre-1991
    backfills, today `T`, and unserved pairs).
  - **Non-empty response (`records` non-empty):**
    - Because `fact.clipping_axis is ClippingAxis.CALENDAR_DATE`, expand the
      observed slot range to full calendar days:
      `first_day = datetime.combine(all_times[0].date(), time.min)` and
      `last_day = datetime.combine(all_times[-1].date(), time.max)`.
    - Clamp to the requested fetch window:
      `covered_start = max(window.start, first_day)` and
      `covered_end = min(window.end, last_day)`.
    - If `covered_start > covered_end` (all returned observations lie outside
      `window`): return `OutcomeStatus.UNRESOLVED` and
      `InventoryCompleteness.INCOMPLETE` over `window` (preserving `rows_df`
      and `annotations` for inspection, matching `it_bolzano/parse.py`).
    - Otherwise, emit:
      - Settled interval outcome over `covered_window = SeriesWindow(start=covered_start, end=covered_end, axis=window.axis)`
        with `coverage="interval"` and status:
        - `OutcomeStatus.SUCCESS` when `not rows_df.is_empty()`, or
        - **`OutcomeStatus.EMPTY`** when `rows_df.is_empty()` (every slot in
          `[first_slot, last_slot]` was an explicitly published `-777.0` /
          `null` sentinel slot, matching `ie_opw/parse.py` and `bg_nimh/parse.py`,
          keeping all sentinel `flag` annotations attached and distinguishing
          explicitly published missing data from absent outer dates).
      - `InventorySnapshot` with `completeness=InventoryCompleteness.COMPLETE`,
        `origin="response"`, `window=covered_window`, and
        `access=f"api/daten/{product}"`.
      - Disjoint `OutcomeStatus.UNRESOLVED` outcome for any uncovered prefix
        (`window.start < covered_start`, ending at `covered_start - timedelta(microseconds=1)`)
        and/or any uncovered tail (`window.end > covered_end`, starting at
        `covered_end + timedelta(microseconds=1)`).

### 2. Lazy `LiveStages` and upgraded `PublisherServicePolicy` (`declaration.py`)

Update `src/rivretrieve/_internal/providers/de_niwis/declaration.py` while
keeping module-level imports strictly free of `config`, `fetch`, `parse`, or
transport modules (preserving lazy discovery):

- Replace `CatalogueOnly()` with `LiveStages(stages_loader=_load_stages)` where
  `_load_stages()` lazily imports `config`, `window_declarations`,
  `DeNiwisRequestPlanner`, and `parse`, returning a `_Stages` class with:
  - `observation_source = "live"`
  - `config = _config()`
  - `window_declarations = _window_declarations()`
  - `request_planner = DeNiwisRequestPlanner(interpret_payload=_parse)`
  - `parse = staticmethod(_parse)`
- Upgrade `_NIWIS_API_POLICY` (`service_id="de_niwis.api"`,
  `host_origins=("https://niwis-online.de",)`):
  - `operations=("observations", "catalogue_capture")`
  - `recommendations=OperatingRecommendation(minimum_interval_seconds=0.5, max_in_flight=2, request_window_days=14_000, reason=...)`
  - `max_window_days_restriction=(14_999, ConstraintBasis.CORRECTNESS_BOUND, "NIWIS /api/daten caps responses at 15,000 rows sorted descending; restricting request_window_days to <= 14,999 prevents hitting silent server truncation or the parser's fail-closed 15,000-row guard.", ("https://niwis-online.de/api/redaktion/215",))`
- Keep `required_credentials=()` and `catalogue=Path(__file__).with_name("catalogue")`.

### 3. Generated reference tables, coverage map metadata, and existing tests

- Run `uv run python scripts/generate_reference.py` to refresh
  `docs/_generated/reference-tables.md` and `docs/request-policies.md` so
  `de_niwis` reflects `live` observations and the upgraded `de_niwis.api`
  policy (`0.5 s`, `2`, `window 14,000 d (correctness max 14,999 d)`).
- Register `"de_niwis": "DEU"` in `docs/scripts/coverage_map.py` and update
  `README.md` (`thirty-two different providers` + `de_niwis` row with `395`
  stations) so `tests/test_coverage_map.py` stays green once `de_niwis` leaves
  `CatalogueOnly()`.
- Update the top status banner in `docs/providers/de_niwis.md` from
  `Step 2 — Catalogue only` to `Step 5 — Live retrieval in progress` so it
  matches `docs/_generated/reference-tables.md` (keeping full user prose for
  Step 7 `#1443`).
- Update the Step 2/4 `CatalogueOnly()` checks in
  `tests/test_de_niwis_catalogue.py` and `tests/test_de_niwis_fetch.py` to
  assert `LiveStages` and the upgraded `de_niwis.api` policy.

## Verification and acceptance criteria

1. **Offline TDD unit and integration suites (`--logic-only`):**
   - `tests/test_de_niwis_parse.py`:
     - Descending-to-ascending normalization, measured rows (`abfluss` in
       `m³/s`, `wasserstand` in `cm` including genuine negative stage `-15.0 cm`),
       mixed `-777.0`/`null` sentinels with `Fehlwert`/`BfGAdded`/`BfGUnplausibel`
       preserved in `ObservationAnnotationTable` with exact `measurement_indices`.
     - All-sentinel (`-777.0`) response returning `OutcomeStatus.EMPTY`
       (`coverage="interval"`) with empty `rows_df` and populated `flag`
       annotations.
     - Empty `HTTP 200 []` and out-of-window responses returning
       `OutcomeStatus.UNRESOLVED` + `InventoryCompleteness.INCOMPLETE`.
     - Partial-window responses (lagging tail and pre-1991 prefix) emitting
       settled `covered_window` + disjoint `OutcomeStatus.UNRESOLVED` prefix/tail.
     - Fail-closed `UnsupportedSourceStructureError` → `OutcomeStatus.FAILED` +
       `source.unsupported_structure` for invalid JSON, non-array JSON,
       `len(records) >= 15_000`, mismatched `messstelleNr`, duplicate `datum`,
       unexpected `einheit`, and malformed `datum`/`messwert`/`flag`.
     - `wasserstand` missing from `known_series` returning `OutcomeStatus.UNRESOLVED`
       (never guessing `hoehensystem`); `abfluss` falling back cleanly.
   - `tests/test_de_niwis_integration.py` (offline through public `rr.find` /
     `rr.pick` / `rr.fetch` / `rr.annotations` / `rr.policy`, monkeypatching
     `rivretrieve._internal.discovery.HttpClient` with a stub transport and
     isolating caches via `monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))`,
     matching `tests/test_nl_rws_integration.py`):
     - End-to-end `abfluss` (`m3/s`, `×1.0`) and `wasserstand` (`cm` → `m`,
       `×0.01`, preserving `source_unit="cm"`, `vertical_reference="gauge_zero"`,
       and station's exact `hoehensystem` `vertical_datum`).
     - `result.to_polars(annotations=...)` and `rr.annotations(result)`
       exposing verbatim `flag` strings on unmeasured `-777.0` slots without
       altering `result.data`.
     - `cache="reuse"` serving cached settled intervals without re-fetching,
       re-fetching `UNRESOLVED` empty/lagging tails, and `cache="refresh"`
       replacing cached observations.
     - Multi-chunk `> 14,000`-day retrieval assembling seamlessly across chunks.
     - Partial failure isolation: one failing station (`HTTP 500` or malformed
       JSON) records `OutcomeStatus.FAILED` + error issue while sibling
       stations/products succeed independently.
2. **Shared repo & contract validation:**
   - `uv run pytest tests/test_de_niwis_*.py tests/test_provider_architecture_contracts.py tests/test_provider_declaration.py tests/test_provider_service_policies.py tests/test_catalogue_lazy_pushdown.py tests/test_coverage_map.py tests/test_discovery.py tests/test_documentation.py tests/test_reference_contracts.py tests/test_request_policy.py --logic-only`
     (plus any affected packaging/metadata/cache tests) passes cleanly.
   - `uv run ruff check`, `uv run ty check`,
     `uv run python scripts/generate_reference.py --check`, and
     `uv run python docs/scripts/metadata_fields.py --check` all pass.
3. **Bounded read-only live smoke check:**
   - Execute one small read-only `rr.fetch` call against live NIWIS for 2
     representative gauges (covering both `abfluss` and `wasserstand`, e.g.,
     `DESM_DERP2375010200` and dotted `DESM_DEMV04803.5`, over a recent 5-day
     window) and confirm non-empty converted values (`m3/s` and `m`), intact
     `hoehensystem` `vertical_datum`, `time_zone="unknown"`, and zero errors.
     Report the smoke-check summary in the PR body and `#1441` completion
     comment (no archive collection needed in Step 5).
4. **Independent review, merge, and reconciliation:**
   - Open public PR targeting **`port/de-niwis`** (never `main`) with neutral
     `Refs #1441, #1375` (`closingIssuesReferences: []`).
   - Obtain independent review approval and green CI before squash-merging into
     `port/de-niwis`.
   - Fast-forward `port-de-niwis`, re-run post-merge checks, comment and close
     `#1441` (`completed`), update `#870` progress note (`Step 5 #1441 complete;
     next Step 6 #1442`, keeping `- [ ] 🚧` unticked), and clean up disposable
     worktrees.
