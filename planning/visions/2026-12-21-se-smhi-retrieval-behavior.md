# Sweden: SMHI Hydrological Observations (`se_smhi`) — retrieval behavior

Deliver evidence-backed, tested observation retrieval and parsing for Sweden's
*Sveriges meteorologiska och hydrologiska institut* (`SMHI`) Hydrological
Observations Open Data REST API (`se_smhi`) under
[Effort #1487](https://github.com/RivRetrieve/RivRetrieve/issues/1487) and
[Program #359](https://github.com/RivRetrieve/RivRetrieve/issues/359) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)) without
silently dropping rows, duplicating overlapping period timestamps, or
fabricating coverage past published archive bounds. Completing the retrieval
stages, tests, private evidence capture, and independent verification described
here completes `#1487`; publishing this vision alone does not.

Follow [Step 4 of the provider-port guide](../../docs/maintenance/provider-ports.md#4-retrieval-behavior)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md). In
`RivRetrieve/RivRetrieve`, target `port/se-smhi` as the base branch for all PRs
in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`, target
`main`. Keep `se_smhi/declaration.py` registered as `CatalogueOnly()` during
`#1487`; public `LiveStages` activation belongs to
[Step 5 (#1488)](https://github.com/RivRetrieve/RivRetrieve/issues/1488). Keep
`#870` unchecked (`- [ ] 🚧`) until Step 8 merges `port/se-smhi` into `main`.

## Scope and established context

Build on the completed [Step 1 access record (#1484)](2026-12-21-se-smhi-source-scope-and-access.md),
[Step 2 Format v4 station catalogue (#1485)](2026-12-21-se-smhi-station-catalogue-and-metadata.md),
and [Step 3 series identity and physical meaning (#1486)](2026-12-21-se-smhi-series-identity-and-physical-meaning.md)
at `port/se-smhi` revision `048f07b344f23ccf11abb595e6bc7563f611a268` and
`RivRetrieve/verification-evidence` `main` revision `d5cfa90`. Continue the
single private research record `research/se-smhi-source-access.md` in
`RivRetrieve/verification-evidence`.

Support anonymous HTTPS `GET` acquisition across all four in-scope river
products (reusing `se_smhi/series.py` under `namespace="se_smhi.hydroobs.v1"`,
`variant=None`, `statistic=source_silent`, `reuse_known_series`, and
`se_smhi/annotations.py` `SE_SMHI_QUALITY_SCHEMA` `se_smhi.quality`):

| `product_id` | Param | SMHI title | Unit | Frequency | Clipping axis | Periods available |
|---|---|---|---|---|---|---|
| `discharge_daily` | `1` | `Vattenföring (Dygn)` | `m³/s` → `m3/s` | `P1D` | `CALENDAR_DATE` (`+02:00`, `00:00`) | `corrected-archive`, `latest-day` (active) |
| `discharge_15min` | `2` | `Vattenföring (15 min)` | `m³/s` → `m3/s` | `PT15M` | `SOURCE_TIMESTAMP` (`+00:00`) | `corrected-archive`, `latest-day`, `latest-hour` (active) |
| `discharge_monthly` | `10` | `Vattenföring (Månad)` | `m³/s` → `m3/s` | `P1M` | `CALENDAR_MONTH` (`time_zone` unestablished) | `corrected-archive` only |
| `water_temperature` | `4` | `Vattendragstemperatur` | `°C` → `degC` | `P1D` | `CALENDAR_DATE` (`+02:00`, `00:00`) | `corrected-archive` only (historical 1946–2003) |

### Explicit exclusions
- Parameter `3` (*Vattenstånd*, 10 large lakes) and snow/ice parameters `5`–`9`
  remain excluded.
- Never request `period/corrected-archive/data.json` (rejected upstream with
  Varnish `HTTP 406 Not Acceptable`) or `station-set/all` or `latest-months`.
- Do not issue prerequisite `station/{id}.json` discovery lookups per request.
- Do not split SMHI periods into `SourceSeries.variant` values or add a
  synthetic `period` column to `SE_SMHI_QUALITY_SCHEMA`; `quality` (`G`/`Y`/`O`)
  carries SMHI's published observation QC flag, and `ObservationResult.provenance`
  records every fetched period URL.
- Do not activate `LiveStages` in `declaration.py`, tick `#870`, or start
  Steps 5–8.

## Acquisition planning and adaptive period pairing

SMHI HydroObs endpoints accept no server-side date-range query parameters
(`from`/`to` are ignored): every `corrected-archive/data.csv` returns the full
published station history, while `latest-day/data.csv` (~36 h) and
`latest-hour/data.csv` (~1–2 h) return recent rolling slices of the same
`SourceSeries` in the identical semicolon-delimited UTF-8 CSV format.

1. **Source-fixed window declaration & `TimeAxis.NATIVE`:**
   Declare `WindowDeclaration(WindowGranularity("none"), WindowRenderingVocabulary.NONE, StopConvention.INCLUSIVE, fetch_padding=timedelta(0))`
   for all four products in `config.py` (using `ProviderConfig.zone = ZoneValue("unknown")`,
   `Daily` semantics for `discharge_daily`/`water_temperature`, and
   `UnknownTemporalSupport()` for `discharge_15min`/`discharge_monthly`) and let
   the shared engine clip parsed observations to the caller's `RequestedWindow`.
   **Mandate `acquisition_axis=TimeAxis.NATIVE` across all four products**
   (never `TimeAxis.UTC`, even on `discharge_15min`), so `driver/pair_execution.py`
   always clamps stored `RetrievalOutcome.window` bounds to `[physical.start, physical.end]`
   and never persists an unclamped full-archive coverage interval for a
   narrower query (and satisfies `discharge_monthly`'s `time_zone="unknown"`).
2. **Pinned version, typed coordinates, unified CSV route, and gzip:**
   Target `https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/{param_id}/station/{station_id}/period/{period}/data.csv`
   (pinned to `1.0`, never mutable `latest`), carrying typed frozen `period`
   (`"corrected-archive"`, `"latest-day"`, `"latest-hour"`) on `SourceCoordinates`
   in `config.py` so `parse.py` and `finalize` distinguish periods without
   parsing URLs. Validate canonical positive ASCII integer `station_id`s before
   building URLs and send `Accept-Encoding: gzip` on all CSV requests.
3. **Adaptive direct CSV pairing (`SeSmhiRequestPlanner`):**
   - `discharge_monthly` (`10`) and `water_temperature` (`4`): plan `1` GET
     (`corrected-archive/data.csv`).
   - `discharge_daily` (`1`) and `discharge_15min` (`2`):
     Convert naive `need.fetch_window.end` explicitly to UTC (`+02:00` for
     `discharge_daily`, `+00:00` for `discharge_15min`) and compare against
     `now_utc - timedelta(days=3)`:
     - When `fetch_end_utc < now_utc - 3 days` (historical query): plan `1`
       GET (`corrected-archive/data.csv`).
     - When `fetch_end_utc >= now_utc - 3 days` (recent query): plan
       `corrected-archive/data.csv` paired with `latest-day/data.csv` (for `1`
       and `2`) and `latest-hour/data.csv` (for `2` only).
   - Inject a clock/reference timestamp parameter (defaulting to
     `datetime.now(UTC)`) so planner tests and recorded replay are deterministic.
4. **Deterministic overlap deduplication and reconciliation in `ObservationPlan(finalize=...)`:**
   Because `driver/pair_execution.py` retains duplicate rows across separate
   payloads for the same `(station, product)`, parse each period payload once
   (`interpret_payload=parse`) and reconcile all periods for each
   `(station, product)` inside `ObservationPlan(finalize=...)`:
   - Enforce deterministic timestamp precedence:
     **`corrected-archive` > `latest-day` > `latest-hour`**.
   - Strip from `latest-day`'s parsed rows and aligned `se_smhi.quality`
     annotations any timestamp already present in `corrected-archive`, and strip
     from `latest-hour` any timestamp already present in `corrected-archive` or
     `latest-day`.
   - Leave raw `Payload.content` bytes untouched for receipt fidelity.
   - Isolate transport and payload failures per `(station, product)` pair so
     sibling stations and products always survive.

## Observation CSV parsing, normalization, and validation

Implement columnar Polars parsing in `parse.py` (`build_native_frame` /
`build_rows_frame` and `ObservationAnnotationTable.from_measured_rows`, avoiding
`list[dict]` and handling multi-decade `discharge_15min` CSVs efficiently):

- **Preamble and schema verification:** Decode UTF-8 (`utf-8-sig`, strict).
  Verify the metadata header lines against the requested `(station, product)`:
  `StationsId` equals `station_id`, `Parameternamn` equals the product's SMHI
  title, `Enhet` equals `m³/s` or `°C`, and the first three semicolon-delimited
  columns of the observation table header match verbatim (while ignoring
  right-hand note/legend columns on header and data rows):
  - `discharge_daily`: `("Datum (svensk sommartid)", "Vattenföring (Dygn)", "Kvalitet")`
  - `discharge_15min`: `("Datum Tid (UTC)", "Vattenföring (15 min)", "Kvalitet")`
  - `discharge_monthly`: `("Månad", "Vattenföring (Månad)", "Kvalitet")`
  - `water_temperature`: `("Datum (svensk sommartid)", "Vattendragstemperatur", "Kvalitet")`
- **Side-column metadata and legend rows:** Ignore SMHI's right-hand note
  columns (`Tidsperiod (fr.o.m.)`, `Tidsperiod (t.o.m.)`, legend lines) and
  footer/legend lines whose first column is blank (`;...`). Never derive
  coverage bounds from `Tidsperiod` side notes (retained originals show they are
  UTC-date projections of `22:00:00Z` epochs and routinely trail actual last
  observations by 1 day on daily/monthly series or 45 min on `latest-hour`).
- **Timestamps and time zones (matching Step 3 `PhysicalFacts`):**
  - `discharge_daily` (`1`) and `water_temperature` (`4`): strict `YYYY-MM-DD`
    → `datetime(Y, M, D, 0, 0)`, `time_zone="+02:00"`.
  - `discharge_15min` (`2`): strict `YYYY-MM-DD HH:MM:SS` → naive UTC
    `datetime`, `time_zone="+00:00"`.
  - `discharge_monthly` (`10`): strict `YYYY-MM` → `datetime(Y, M, 1, 0, 0)`,
    `time_zone="unknown"` (`CALENDAR_MONTH`).
- **Values and quality codes:** Preserve legitimate `0.0` flows and valid
  negative river temperatures (`< 0.0 °C` if published on `water_temperature`);
  reject blank numeric cells, non-finite values (`NaN`/`inf`), duplicate
  timestamps within a single CSV file (if malformed), or unrecognized quality
  codes outside `{"G", "Y", "O"}` as `UnsupportedSourceStructureError`. Preserve
  `quality` verbatim in `SE_SMHI_QUALITY_SCHEMA` (`se_smhi.quality`) without
  filtering or ranking.

## Coverage, local-store caching, and failure classification

1. **Bounded archive `coverage="interval"` with requested lower bound (`covered_start = min(window.start, first_obs)`):**
   For every valid non-empty `corrected-archive` CSV with chronological parsed
   bounds `first_obs .. last_obs`:
   - Compute `covered_end`:
     - `CALENDAR_DATE` (`discharge_daily`, `water_temperature`):
       `datetime.combine(last_obs.date(), time.max)` (`23:59:59.999999`).
     - `CALENDAR_MONTH` (`discharge_monthly`): last calendar day of
       `last_obs`'s month at `23:59:59.999999`.
     - `SOURCE_TIMESTAMP` (`discharge_15min`): `last_obs`.
   - Compute `covered_start = min(window.start, first_obs_start)` (where
     `first_obs_start` is `first_obs` aligned to day/month start on calendar
     axes). Because `corrected-archive` always returns SMHI's complete published
     history back to station start, covering pre-`first_obs` dates inside the
     requested window ensures repeat `cache="reuse"` historical queries (such as
     multi-station `1980..2020` fetches) hit the local store offline with zero
     redundant HTTP calls, honoring SMHI's fair-use policy against repeated
     downloads.
   - After establishing `first_obs .. last_obs` from the full CSV, `parse()` may
     filter parsed rows and aligned `se_smhi.quality` annotations to
     `[window.start, window.end]` to bound memory on multi-decade
     `discharge_15min` batches and keep `OutcomeStatus.EMPTY` aligned with
     `parsed.rows.is_empty()`.
   - Three archive-vs-window cases:
     - **`covered_end >= window.start` and rows intersect `[window.start, window.end]`:**
       Emit `OutcomeStatus.SUCCESS` with `coverage="interval"` and
       `InventoryCompleteness.COMPLETE` over `[covered_start, covered_end]`.
     - **`first_obs_start > window.end` (entire non-empty archive starts after requested window):**
       Emit `OutcomeStatus.EMPTY` with `coverage="interval"` and
       `InventoryCompleteness.COMPLETE` over `[covered_start, covered_end]`
       (clamped by `pair_execution.py` to `[window.start, window.end]`).
     - **`covered_end < window.start` (entire archive ended before requested window, e.g., `2020..2026` on `p4/80057`):**
       Emit only `OutcomeStatus.UNRESOLVED` over `[window.start, window.end]`
       (never claiming post-record history is permanently `EMPTY` and avoiding
       unadmitted out-of-window outcomes).
   - For any requested tail strictly after `covered_end` (`window.end > covered_end`),
     emit disjoint `OutcomeStatus.UNRESOLVED` interval(s) — **reconciled in
     `finalize` to remain strictly disjoint from all surviving rolling
     `coverage="observations"` outcome windows** (see below), so queries
     extending past `last_obs` re-fetch new data and `cache="refresh"` replaces
     revised `O`→`G` values across the archive without `_exclude_failed_rows_with_annotations`
     or `_compose_contributions` stripping surviving rolling rows.
2. **Rolling tail `coverage="observations"`, inventory non-shadowing, and `finalize` reconciliation:**
   - Strictly newer deduplicated rows appended from `latest-day` / `latest-hour`
     (`> archive covered_end`) emit `OutcomeStatus.SUCCESS` with
     `coverage="observations"` (and explicit `observation_keys`), bounded to the
     surviving rolling rows' span (aligned to full calendar days
     `00:00:00..23:59:59.999999` on `CALENDAR_DATE` `discharge_daily` so any
     subsequent `UNRESOLVED` tail begins on the next calendar day `00:00:00` and
     does not trigger date-level exclusion in `driver/windows.py`).
   - **No `InventorySnapshot` shadowing:** When `corrected-archive` succeeds,
     rolling payloads (`latest-day` / `latest-hour`) emit **no**
     `InventorySnapshot` (or emit an `INCOMPLETE` snapshot strictly bounded to
     `> archive covered_end`, disjoint from `[covered_start, covered_end]`), so
     `reversed(manifest.inventories)` in `driver/reuse.py` never shadows
     `corrected-archive`'s `COMPLETE` snapshot during offline `cache="reuse"`
     historical queries.
   - **Multi-payload `finalize` edge cases (mandatory invariants):**
     - *Zero surviving rolling rows after deduplication (100% overlap or header-only `200` rolling CSV):*
       Emit an empty `ParsedSeries(rows=empty, series=(definition,), inventories=(), outcomes=(), issues=())`
       rather than `OutcomeStatus.EMPTY` with `coverage="observations"` (avoiding
       `FatalContractError` from mixing interval and observation-only evidence
       over the same window), while keeping `Payload` intact for provenance/receipts.
     - *Non-`404` rolling transport failure (`HTTP 500`/timeout) when `corrected-archive` succeeds:*
       Narrow the rolling `FailedSourceRequest.window` in `finalize` to the
       post-archive tail (`> covered_end`, aligned to next calendar day on
       `discharge_daily`; drop if `covered_end >= fetch_window.end`) so settled
       archive history survives with `InventoryCompleteness.COMPLETE` while the
       post-archive tail honestly reports `FAILED`.
     - *`corrected-archive` fails while `latest-day` / `latest-hour` succeeds:*
       Sanitize sibling rolling `InterpretedPayload`s to empty `ParsedSeries`
       (preserving `Payload`s for provenance) so the pair fails cleanly without
       phantom `SUCCESS` outcomes and `_retain_held_successes` retains cached rows.
     - *Header-only `0`-row `corrected-archive` (`HTTP 200`) paired with non-empty rolling CSV:*
       Trim/split `corrected-archive`'s `UNRESOLVED` window strictly around the
       surviving rolling `coverage="observations"` window(s) (calendar-day aligned
       on `discharge_daily`) so `_failure_affects` does not strip surviving
       rolling rows.
3. **Errors, `HTTP 404`, and header-only empty CSVs:**
   - **`HTTP 404` on `corrected-archive/data.csv`:** Record a standard
     `FailedSourceRequest` (`OutcomeStatus.FAILED`, `source.http_not_found`),
     invoking `retain_held_successes` so previously cached observations survive
     transient upstream errors rather than being wiped as `NO_MATCH`.
   - **`HTTP 404` (or `HTTP 200` header-only `0`-row CSV) on rolling
     `latest-day` / `latest-hour` when `corrected-archive` succeeds:** Treat as
     a non-fatal rolling-feed absence in `finalize` (suppressing pair failure
     and preserving `corrected-archive`'s settled interval while preserving the
     attempted `404` call in `acquisition.calls` / `call_station_products` so
     `ObservationResult.provenance` still records every fetched period URL). If
     `corrected-archive` fails, surface that failure honestly.
   - **`HTTP 200` header-only `0`-row `corrected-archive` CSV (e.g.,
     `p2/90038`):** Emit `OutcomeStatus.UNRESOLVED`
     (`InventoryCompleteness.INCOMPLETE`), never `OutcomeStatus.EMPTY`.
   - **Malformed / `0`-byte / non-UTF-8 / mismatched CSV:** Raise
     `UnsupportedSourceStructureError` → `OutcomeStatus.FAILED` with error issue
     `source.unsupported_structure`, isolated to the affected `(station, product)`.

## Service policy and transport defaults

SMHI publishes fair-use and caching guidance only, with no numeric request rate
limit. Do **not** add a synthetic `QuotaRule`. Tag `PlannedObservationRequest`
with `service_id="se_smhi.hydroobs"` (already declared in `declaration.py` for
`"catalogue_capture"`), reuse shared `Transport` (respecting `TID251` — no
direct HTTP client imports in provider modules), and define conservative
live-retrieval operating-recommendation constants in `config.py`:

- `minimum_interval_seconds=1.0`
- `max_in_flight=1`
- `timeout_seconds=120.0` (headroom for multi-decade `discharge_15min` gzipped
  archive CSVs)
- `Accept-Encoding: gzip`
- Standard shared retry on transient `408`/`429`/`5xx`

Keep `declaration.py` as `CatalogueOnly()` (and `docs/request-policies.md`
unchanged) during `#1487`; wire `"live_retrieval"`, updated
`OperatingRecommendation`, and `LiveStages` into `declaration.py` in Step 5
(`#1488`).

## Supplemental Step 4 evidence and verification

1. **Private evidence capture (`RivRetrieve/verification-evidence` → `main`):**
   Capture a bounded, polite supplemental collection
   (`se_smhi-retrieval-2026-12-21-v1`, anonymous, `User-Agent: RivRetrieve`,
   serial `>= 1.25 s`, `Accept-Encoding: gzip` where measuring transfer):
   - Live probes of `latest-day/data.csv` on an inactive `p1` station and
     `latest-day/data.csv` + `latest-hour/data.csv` on an inactive `p2` station
     to empirically verify SMHI's exact status code and body for absent rolling
     periods (gated check: if SMHI returns a status/body shape other than `404`
     or header-only `200`, adapt rolling-absence handling in `finalize` to match
     observed behavior rather than assuming `404`).
   - One long-running active `p2` (`discharge_15min`) station
     `corrected-archive/data.csv` with `gzip` to verify real wire/decompressed
     size, response time, and memory-bounded parsing headroom.
   - Freshly aligned overlapping `corrected-archive` + `latest-day` +
     `latest-hour` (`p2`) and `corrected-archive` + `latest-day` (`p1`) captures
     on active stations.
   - Register `se_smhi-retrieval-2026-12-21-v1` in `inventory/collections.json`
     and bind the Step 4 retrieval witnesses alongside reused Step 1–3 captures
     (including `p2/90038` header-only CSV and Tomcat `404`) under
     `maintenance/observations/se_smhi/retrieval` in `archive/test_bindings.py`.
   - Add independent private source certification
     `tests/source/test_se_smhi_retrieval.py` verifying receipt digests/URLs,
     CSV ground truth, overlap deduplication precedence, bounded interval +
     rolling coverage, and error/empty-CSV classification; update
     `research/se-smhi-source-access.md`.
2. **Public tests and controlled verification (`RivRetrieve/RivRetrieve` → `port/se-smhi`):**
   - `src/rivretrieve/_internal/providers/se_smhi/{config.py,fetch.py,parse.py}`
     (keeping `declaration.py` as `CatalogueOnly()`).
   - `tests/test_se_smhi_retrieval.py`: synthetic unit and assembled
     `driver.drive` + local-store tests covering all 4 products, historical vs
     recent adaptive period planning, `corrected-archive > latest-day > latest-hour`
     deduplication (including conflicting value/quality revision on an overlap
     timestamp), `covered_start = min(window.start, first_obs)` offline
     `cache="reuse"` (both overlapping-start and pre-record `EMPTY` cases),
     post-`covered_end` `UNRESOLVED` re-fetch and `cache="refresh"` revision
     replacement, rolling-tail `coverage="observations"`, rolling `404`
     tolerance when `corrected-archive` succeeds vs failure when archive fails,
     archive `404` held-row retention, header-only `0`-row CSV → `UNRESOLVED`,
     malformed/mismatched CSV isolation, and `se_smhi.quality` annotation parity.
   - `tests/test_se_smhi_retrieval_recorded.py`: recorded replay tests running
     `SeSmhiRequestPlanner` + `parse` + `driver.drive` against the genuine
     retained captures bound under `maintenance/observations/se_smhi/retrieval`.
   - Pass `ruff check`, `ruff format --check`, `ty check`, `pytest --logic-only`
     on affected suites, private `archive validate` + `pytest -q`, and
     controlled `verify.py --tests -- tests/test_se_smhi_retrieval_recorded.py`.
