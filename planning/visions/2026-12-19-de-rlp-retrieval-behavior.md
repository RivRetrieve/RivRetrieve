# Germany (Rhineland-Palatinate) LfU RLP Wasserportal (`de_rlp`) — Step 4: Retrieval Behavior

- **Effort issue:** [RivRetrieve/RivRetrieve#1355](https://github.com/RivRetrieve/RivRetrieve/issues/1355) — **implementing and verifying this vision completes `#1355`**.
- **Parent Program:** [RivRetrieve/RivRetrieve#1302](https://github.com/RivRetrieve/RivRetrieve/issues/1302) (do **not** close `#1302` or modify its assignee).
- **Target branches:** **`port/de-rlp`** (**never `main`**) for `RivRetrieve/RivRetrieve`, and **`main`** for `RivRetrieve/verification-evidence`.
- **Workflow reference:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#4-retrieval-behavior) (Step 4 of 8; Step 8 `#1359` remains the manual-review stop gate).

---

## 1. Desired Outcome and Why It Matters

Establish and verify the live-observation retrieval behavior for the Germany (Rhineland-Palatinate) LfU RLP Wasserportal (`de_rlp`) provider on `port/de-rlp` by delivering `config.py`, `fetch.py`, and `parse.py` together with deterministic unit tests and a bounded offline-replay evidence archive in `RivRetrieve/verification-evidence`.

Completing Step 4 turns the Step 3 `series.py` contract into a defensible request-planning, parsing, error-classification, and rolling-window coverage implementation that never overflows the publisher's 500,000-row cap, preserves the distinction between published `null` values, absent timestamps, empty/out-of-retention responses, and failures, and stays cleanly decoupled from Step 5 (`#1356`) live-stage wiring (`declaration.py` remains `CatalogueOnly()` until Step 5).

---

## 2. Established Baseline from Steps 1–3

Steps 1–3 are merged on `port/de-rlp` (`38d3fb37`) and `RivRetrieve/verification-evidence` (`main`, `34bf436f`):

- **Prior visions:**
  - Step 1 (`#1352`): [`2026-12-18-de-rlp-source-scope-and-access.md`](./2026-12-18-de-rlp-source-scope-and-access.md)
  - Step 2 (`#1353`): [`2026-12-18-de-rlp-station-catalogue-and-metadata.md`](./2026-12-18-de-rlp-station-catalogue-and-metadata.md)
  - Step 3 (`#1354`): [`2026-12-18-de-rlp-series-identity-and-physical-meaning.md`](./2026-12-18-de-rlp-series-identity-and-physical-meaning.md)
- **Published evidence collections (`RivRetrieve/verification-evidence`):**
  - `de_rlp-access-2026-12-18-v1`, `de_rlp-catalogue-2026-12-18-v1`, `de_rlp-catalogue-native-2026-12-18-v1`, and `de_rlp-series-meaning-2026-12-18-v1`.
- **Packaged code & catalogue (`src/rivretrieve/_internal/providers/de_rlp/`):**
  - `series.py`: pure, I/O-free definitions for `de_rlp.restdienste_v01` across the four admitted products (`PTM_Q` → `PTM/Q`, `PTM_W` → `PTM/W`, `P15_Q` → `P15/Q`, `P15_W` → `P15/W`), `validate_station_id` (10-digit string), `m³/s` → `m3/s` (`factor = 1.0`), `cm` → `m` (`factor = 0.01`), `PTM` `P1D`/`mean`/`CALENDAR_DATE`, `P15` `PT15M`/`SOURCE_SILENT`/`SOURCE_TIMESTAMP`, `stage` `vertical_reference = "gauge_zero"` with per-station `vertical_datum` (`128` `DHHN2016`, `4` `DHHN92`, `6` `SOURCE_SILENT`), `time_zone`/`day_definition`/`temporal_support`/`timestamp_anchor` = `SOURCE_SILENT`, `label_time = None`, and no observation `AnnotationSchema`.
  - `declaration.py`: `CatalogueOnly()` with `PublisherServicePolicy` `de_rlp.restdienste` (`minimum_interval_seconds = 1.0`, `max_in_flight = 1`; `port/de-rlp` uses `service_policies` rather than a `rate_limit` attribute on `ProviderDeclaration`).
  - Certified format-v3 `catalogue/`: `138` stations, `4` products, `552` `station_products` rows (`501` `available`, `51` `unknown`, `0` `unavailable`), all `552` series `admission = "supported"`.

---

## 3. Empirically Verified REST v01 Retrieval Mechanics

Bounded live probes against `https://restdienste.rlp-umwelt.de/webservices/lfu/v01/` (2026-12-18, `User-Agent: RivRetrieve`, `>= 1.25 s` spacing) and offline analysis of Steps 1–3 captures established the following source behavior:

1. **Trailing-only rolling windows (`end=` ignored):**
   - `GET /PTM/Q/2718040300?start=P7D&end=P2D` and `?start=P7D&end=2026-12-16` both returned the exact same trailing 6 daily rows (`2026-12-12`..`2026-12-17`). As `testseite-rest` states (*"Das Ende ist immer der Abrufzeitpunkt"*), `end=` is silently ignored.
   - `start=` rejects ISO calendar dates (`?start=2026-12-01` → `HTTP 400`), accepts trailing ISO-8601 durations (`start=P{N}D`), returns `HTTP 404` for `start=P0D`, and when omitted returns the full rolling buffer.
2. **Actual rolling retention spans (`PTM` vs `P15`):**
   - `PTM` (`PTM_Q`, `PTM_W`): **`~2 years` (`729` days)** — on `2026-12-18`, `2024-12-19 00:00:00`..`2026-12-17 00:00:00`, at most `729` rows/station (`~74 KB`, `~1.0 s`). `start=P2Y`, `start=P9999D`, and omitted `start=` return identical rows.
   - `P15` (`P15_Q`, `P15_W`): **`~91 days` (~3 months, not 2 years)** — on `2026-12-18`, `start=P365D` and omitted `start=` return `8,736`–`8,737` rows/station (`2026-09-18`..`2026-12-18`, `~0.9 MB`, `~0.75 s`). Single-station `P15` is `57×` below the 500,000-row cap and never overflows.
3. **500,000-row cap (`HTTP 400`) and selector behavior:**
   - All-station `P15` (`GET /P15/W?start=P60D`, `~743k` rows) fails with `HTTP 400` and JSON body `{"error":"Ergebnismenge zu gross (mehr als 500000 Zeilen). Bitte den Zeitraum ueber 'start' einschraenken.","code":-2}`. Because `end=` is ignored, all-station `P15` cannot be time-sliced past ~35–40 trailing days.
   - Comma multi-station path syntax (`GET /PTM/Q/2718040300,2718009400?start=P3D`) silently ignores stations after the first (returned only 2 rows).
   - All-station endpoints (`/{res}/{param}`) also include out-of-catalogue stations (e.g., `2373011600`).
4. **Identical `HTTP 404` no-data envelope:**
   - An active station with `start=P0D` (`PTM/Q/2718040300?start=P0D`), a valid catalogue station without recent `PTM/Q` telemetry (`PTM/Q/2372060000?start=P7D` — `2372060000` is `unknown` for `PTM_Q` while `available` for `P15_Q`/`P15_W`/`PTM_W`), and a non-existent station (`PTM/Q/0000000000`) all return the byte-identical 42-byte `HTTP 404` JSON envelope `{"error":"Keine Daten gefunden","code":-2}`.
5. **Payload fields, missing values, negatives, and revisions:**
   - Every JSON record has the 5-field shape `{"id": ..., "Station": ..., "Timestamp": "YYYY-MM-DD HH:MM:SS", "Parameter": "Q"|"W", "Value": number|null}`.
   - `P15` contains explicit JSON `"Value": null` slots alongside absent timestamps; `PTM` had `0` JSON nulls over 2 years.
   - Valid negative `W` values occur (stages below Pegelnullpunkt, including continuous `-189..-187 cm` on `2541057900` *Idar*); `0` negative `Q` values were observed across all `138` official gauges.
   - LfU RLP documents REST v01 values as *"ungeprüfte Rohdaten. Sie können sich nachträglich ändern."*

---

## 4. Settled Retrieval Design Decisions

### 4.1 Request Granularity and Window Strategy (`config.py`, `fetch.py`)
- **Always per-station requests:** Plan one independent `GET` per requested `(station, product)`:
  - URL: `https://restdienste.rlp-umwelt.de/webservices/lfu/v01/{resolution}/{parameter}/{station}` (`P15/Q`, `P15/W`, `PTM/Q`, `PTM/W`)
  - Headers: `{"Accept": "application/json"}`
  - Query parameters: **none** (omit both `start=` and `end=`)
  - Replay safety: `ReplaySafety.SAFE`
  - Service policy: `service_id = "de_rlp.restdienste"` (`1.0 s` minimum interval, `max_in_flight = 1`; standard shared retryable status codes `{408, 429, 500, 502, 503, 504}`).
- **Why per-station with omitted `start=`:** Single-station full rolling responses are small (`~74 KB` for `PTM`, `~0.9 MB` for `P15`) and never approach the 500,000-row cap, so neither pagination (`BatchPaginationSpec`) nor window subdivision (`WindowSubdivisionSpec`) is needed. Omitting `start=` keeps request URLs deterministic and clock-independent for caching, deduplication, and offline replay, avoids `P0D` `404`s, and prevents unrequested/out-of-catalogue stations from entering acquisition.
- **Engine window declaration (`config.py`):**
  - Declare `WindowDeclaration(WindowGranularity("none"), WindowRenderingVocabulary.NONE, StopConvention.INCLUSIVE)` for all four products (matching `at_ehyd`, `ba_fhmzbih`, `ie_opw`, `it_arpae`, and `uk_nrfa` on `port/de-rlp`).
  - Set `ProviderConfig.zone = ZoneValue("unknown")` (matching Step 3's `time_zone = SOURCE_SILENT`), native normalized `ProductConfig.unit` (`Unit.M3_S` for `PTM_Q`/`P15_Q`, `Unit.CM` for `PTM_W`/`P15_W`, matching `series.py`'s `normalized_unit` as in `bg_nimh`, `at_ehyd`, `ba_fhmzbih`, `dk_vanda`, `lt_lhmt`, and `si_arso`; canonical `cm → m` conversion is performed via `PhysicalFacts`/`admission()`), and `UnknownTemporalSupport()`.
  - Validate `need.station` with `series.validate_station_id` and validate that `need.rendered == ()` (raising `FatalContractError` on unexpected rendered windows or mismatched product coordinates).
- **HTTP 404 response meaning (no shared engine changes):**
  - Stay strictly within the existing `port/de-rlp` shared transport and request-planning contracts — do not modify shared engine or transport behavior in Step 4.
  - Attach `response_meanings = {404: SourceResponseMeaning.NO_OBSERVATIONS}` to each `PlannedObservationRequest` (following `bg_nimh/fetch.py` and `lt_lhmt/fetch.py`). Under the shared engine, non-2xx responses become `TransportFailure`; `NO_OBSERVATIONS` records `response_meaning = "no_observations"` in provenance, suppresses out-of-window failures, and keeps in-window `404`s as `FailedSourceRequest` rather than caching them as permanently `EMPTY`.

### 4.2 Response Parsing, Validation, and Rolling Coverage (`parse.py`)
- **Strict JSON and schema validation:**
  - Parse payload bytes as UTF-8 JSON and require a top-level JSON `list` of `dict` objects.
  - For each record, require exact structural conformance across the 5-field wire object:
    - `id`: present JSON integer (`int`, rejecting `bool`); validated structurally and not exposed as an annotation.
    - `Station`: JSON `str` matching the requested 10-digit `station` ID (verified in live captures, e.g., `"2372030500"`; reject non-strings or any cross-station mismatch).
    - `Parameter`: string matching the product's native parameter (`"Q"` or `"W"`).
    - `Timestamp`: string parseable as naive `YYYY-MM-DD HH:MM:SS` (no timezone offset).
    - `Value`: `None` (JSON `null`) or finite `int`/`float` (explicitly rejecting `bool`, `str`, `NaN`, `Inf`, or missing `"Value"` key).
  - Map any structural violation (`UnsupportedSourceStructureError`) to bounded `OutcomeStatus.FAILED` with an error `Issue` carrying code `source.unsupported_structure` (never silently dropping malformed records).
- **Rows representation:**
  - Populate `RowsSchema.polars_schema` with naive `time` (`pl.Datetime("us")`), `value` (`pl.Float64`, preserving explicit JSON `"Value": null` as `None`/null and preserving negative stage values verbatim with zero sentinel stripping), `time_zone` populated with `"unknown"` (`ZoneValue("unknown").value`, required because `RowsSchema`/`CanonicalRowsSchema` enforce `time_zone: pl.Utf8, nullable=False` and `conversion.validate_native_rows` parses `ZoneValue(tz_raw)`, matching `at_ehyd`, `ba_fhmzbih`, `si_arso`, `fi_syke`, `uk_nrfa`, and `pe_senamhi`), and `series_id`, `facts_id`, `source_unit` from the resolved `SourceSeries`.
  - Emit no observation annotations (`AnnotationBundle.empty()`), consistent with Step 3.
- **Series identity & admission resolution:**
  - Resolve `(station, product)` against `payload.known_series` (preserving per-station `vertical_datum` from Step 3's certified catalogue: `DHHN2016` / `DHHN92` / `SOURCE_SILENT`):
    - `0` matches → `OutcomeStatus.UNRESOLVED` (`series_id = None`).
    - `> 1` matches → `FatalContractError`.
    - `1` match with `admission(fact).status != "supported"` → `OutcomeStatus.UNSUPPORTED` with `InventoryCompleteness.COMPLETE` (matching `de_pegelonline/parse.py`).
- **Rolling-window coverage semantics (following `de_pegelonline/parse.py`):**
  - **Empty `HTTP 200 []`:** Emit `OutcomeStatus.UNRESOLVED` and `InventoryCompleteness.INCOMPLETE` across `fetch_window` (never `EMPTY` or `COMPLETE`).
  - **Returned observations completely outside `fetch_window`:** Emit `OutcomeStatus.UNRESOLVED` and `InventoryCompleteness.INCOMPLETE` across `fetch_window` while still returning parsed rows cleanly for the engine.
  - **Overlapping non-empty response:** Emit `OutcomeStatus.SUCCESS` (`coverage = "interval"`) and `InventoryCompleteness.COMPLETE` over the covered rolling bounds, plus disjoint `OutcomeStatus.UNRESOLVED` outcomes (`pre-gap` and/or `post-gap`) for any part of `fetch_window` preceding safe retention coverage or extending past safe latest coverage.
  - **`CALENDAR_DATE` full-day alignment for `PTM` (following `it_arpae/parse.py` and `at_ehyd/parse.py`):** Because `PTM_Q` and `PTM_W` have `clipping_axis = ClippingAxis.CALENDAR_DATE` with timestamps at `YYYY-MM-DD 00:00:00`, align `PTM` covered bounds and `pre-gap`/`post-gap` `UNRESOLVED` boundaries to full calendar days (`[D_start 00:00:00, D_end 23:59:59.999999]`, clamped to `fetch_window`) rather than stopping at `00:00:00` of the final published day (which would split that day into `SUCCESS` and `UNRESOLVED`). For `P15_Q`/`P15_W` (`ClippingAxis.SOURCE_TIMESTAMP`), use timestamp-level bounds directly.
  - **Timezone-honest safe rolling margins:** Because `de_rlp` has `time_zone = SOURCE_SILENT` (unlike `de_pegelonline`'s `KNOWN` `Europe/Berlin`), `parse.py` must **not** assert or convert to `Europe/Berlin` when computing covered bounds from `retrieved_at`. When `retrieved_at` is available, apply conservative per-resolution margins anchored to `retrieved_at` that safely absorb UTC-vs-local offset (`±2 h`) without asserting a timezone (for example, `~725 d` retention / `~2 d` past margin for `PTM`, and `~88 d` retention / `~4 h` past margin for `P15`), falling back to `[max(window.start, min_time), min(window.end, max_time)]` (day-end aligned for `PTM`) when `retrieved_at` is absent or outside safe margins.

---

## 5. Implementation Scope, Deliverables, and Exclusions

### 5.1 Public Implementation (`RivRetrieve/RivRetrieve` → `port/de-rlp`)
1. **`src/rivretrieve/_internal/providers/de_rlp/config.py`:** `DeRlpSeriesRoute` coordinates, `config()` (`ProviderConfig`), and `window_declarations()` (`ProductWindowDeclarations` using `WindowRenderingVocabulary.NONE`).
2. **`src/rivretrieve/_internal/providers/de_rlp/fetch.py`:** `DeRlpRequestPlanner` implementing `SourceRequestPlanner` (`plan_lookups`, `plan_observations`) with per-station clock-free `GET /{resolution}/{parameter}/{station}`, `service_id = "de_rlp.restdienste"`, `failure_targets`, `response_meanings = {404: SourceResponseMeaning.NO_OBSERVATIONS}`, and `interpret_payload = parse`.
3. **`src/rivretrieve/_internal/providers/de_rlp/parse.py`:** `parse(payload, config)` and `parse_records(payload, station, product)` implementing strict 5-field JSON validation, `RowsSchema` construction with `time_zone = "unknown"`, preserved `null` values and negative stages, `known_series` resolution, and rolling-window `SUCCESS`/`UNRESOLVED` coverage partitioning (with `CALENDAR_DATE` full-day alignment for `PTM`).
4. **Unit & replay tests (`tests/test_de_rlp_retrieval.py` or equivalent):** Cover request planning (per-station URLs, omitted `start=`/`end=`, `response_meanings`, invalid station/rendered-window rejection), parsing of valid `PTM`/`P15` payloads (including explicit `null` values, negative stage values, `time_zone = "unknown"`, and per-station `vertical_datum` reuse via `known_series`), malformed/mismatched payload failure (`source.unsupported_structure`), empty `[]` and outside-window `UNRESOLVED`, pre-retention and post-latest disjoint `UNRESOLVED` splits (including full-day `CALENDAR_DATE` alignment on `PTM`), `UNSUPPORTED` admission handling, and end-to-end planner execution via a stub/fake `Transport` (including `HTTP 404` tagged `NO_OBSERVATIONS` and `HTTP 400`/`500` failures).
5. **Keep `declaration.py` as `CatalogueOnly()`:** Do **not** wire `LiveStages` in Step 4.

### 5.2 Private Verification Evidence (`RivRetrieve/verification-evidence` → `main`)
1. **Publish bounded Step 4 archive collection `de_rlp-retrieval-<capture-date>-v1` (e.g., `de_rlp-retrieval-2026-12-19-v1`):**
   - Capture with polite serial pacing (`>= 1.25 s`, `User-Agent: RivRetrieve`) and full HTTP receipts covering:
     - Single-station full rolling-span `PTM/Q`, `PTM/W`, `P15/Q`, `P15/W` responses (including a station with negative `W` such as `2541057900` *Idar*, and a `P15` response witnessing explicit JSON `"Value": null` slots).
     - `end=`-ignored witness pair (`?start=P7D&end=P2D` vs `?start=P7D&end=<date>`).
     - `HTTP 404` `{"error":"Keine Daten gefunden","code":-2}` witnesses (active station `PTM/Q/2718040300?start=P0D`, valid catalogue station without recent `PTM/Q` telemetry `PTM/Q/2372060000?start=P7D` or a zero-product catalogue station such as `2392060000`, and unknown station `PTM/Q/0000000000`).
     - `HTTP 400` 500,000-row-cap witness (`GET /P15/W?start=P60D`).
     - Comma multi-station silently-dropped witness (`GET /PTM/Q/2718040300,2718009400?start=P3D`).
   - Register in `inventory/collections.json`, run `archive validate`, and verify byte-identical retrieval via independent `archive fetch`.
2. **Offline replay tests & research log:**
   - Add `tests/source/test_de_rlp_retrieval.py` (following `tests/source/test_il_iwa_retrieval.py`) replaying the retained Step 4 JSON/HTTP witnesses through `de_rlp`'s `DeRlpRequestPlanner` and `parse` (verifying row counts, null preservation, negative stage preservation, `time_zone = "unknown"`, rolling coverage outcomes including `PTM` `CALENDAR_DATE` alignment, and `404`/`400` status handling), and register the collection in `archive/test_bindings.py` as appropriate.
   - Append Step 4 empirical retrieval findings to `research/de-rlp-source-access.md`.

### 5.3 Explicit Exclusions & Hard Invariants
- **Deferred to later steps:**
  - Step 5 (`#1356`): `LiveStages` wiring in `declaration.py`, adding `"observations"` to `_RESTDIENSTE_POLICY.operations` if not already updated, public `rr.fetch()` end-to-end integration, and any generated reference-doc updates (`docs/request-policies.md`, `docs/_generated/reference-tables.md`).
  - Steps 6–8 (`#1357`–`#1359`): Live verification, final benchmarks/docs, and manual review into `main`.
- **Hard invariants:**
  - Every `RivRetrieve/RivRetrieve` PR targets **`port/de-rlp`**, never `main`.
  - No shared engine or transport behavior changes in Step 4.
  - Never commit raw private capture bodies, HTTP receipts, `native.parquet`, or local filesystem paths into the public `RivRetrieve` repo, public PRs, or public issues.
  - Never include GitHub auto-closing keywords targeting `#1355` or `#1302` in PR titles, bodies, commit messages, or merge payloads; close `#1355` manually only after post-merge verification on both target branches.
  - No external agency correspondence without explicit maintainer authorization.

---

## 6. Externally Observable Evidence of Success

1. **Private archive & offline replay (`RivRetrieve/verification-evidence`, merged to `main`):**
   - Bounded Step 4 collection `de_rlp-retrieval-<capture-date>-v1` published, registered in `inventory/collections.json`, passing `archive validate` and independent byte-identical `archive fetch`.
   - `tests/source/test_de_rlp_retrieval.py` passes offline against the archived witnesses and `research/de-rlp-source-access.md` documents the Step 4 findings.
2. **Public implementation (`RivRetrieve/RivRetrieve`, merged to `port/de-rlp`):**
   - `config.py`, `fetch.py`, `parse.py`, and unit tests merged cleanly into `port/de-rlp` with `declaration.py` still `CatalogueOnly()`.
   - Full `pytest --logic-only`, `ruff check`, `ruff format --check`, and `ty check` pass cleanly on `port/de-rlp`.
   - Private offline replay tests in `RivRetrieve/verification-evidence` pass against the final committed `port/de-rlp` SHA.
3. **Review, tracking, and handoff:**
   - Independent review approves both PRs before merge; CI is green and GitHub `closingIssuesReferences` is empty on both PRs.
   - Tracking issue `#870` updated (`Step 4 #1355 complete; ready for Step 5 #1356`, keeping `- [ ] 🚧`), concise public completion summary posted on `#1355`, `#1355` closed as `COMPLETED`, `#1302` left `OPEN`, disposable worktrees/branches cleaned up, and retained `port/de-rlp` checkout fast-forwarded cleanly for `/grill-me 1356`.

---

## 7. Remaining Uncertainties and Open Implementation Choices

- **Exact rolling-margin constants and internal helper structure:** The implementing agent may choose the exact conservative retention/past margin constants (within the empirically verified `~729 d` `PTM` / `~91 d` `P15` rolling windows and timezone-honest buffer) and internal helper decomposition across `config.py`, `fetch.py`, `parse.py`, and tests.
- **Retroactive raw-data revisions:** Because LfU RLP notes that REST v01 values are unverified raw data that may change retroactively, cache refresh / staleness policy beyond Step 4's rolling-window coverage semantics remains governed by RivRetrieve's shared cache/store rules and Step 5–6 verification.
