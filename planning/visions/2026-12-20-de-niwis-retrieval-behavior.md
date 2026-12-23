# Germany (Nationwide): BfG/LAWA NIWIS (`de_niwis`) — retrieval behavior

Establish, live-verify, and implement Step 4 of the `de_niwis` provider port:
request planning, window chunking under NIWIS's 15,000-row cap, boundary and
error semantics, empty-response and lagging-station coverage rules, and a
live-verified operating pacing baseline for Germany's BfG/LAWA NIWIS daily
discharge (`abfluss`) and daily stage (`wasserstand`) routes.

Verified completion of the Step 4 work below completes
[#1440](https://github.com/RivRetrieve/RivRetrieve/issues/1440), Step 4 of
[Program #1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 4 of the provider-port guide](../../docs/maintenance/provider-ports.md#4-retrieval-behavior),
[docs/maintenance/testing.md](../../docs/maintenance/testing.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed Steps 1–3 visions on `port/de-niwis`:
- [Step 1: source, scope and access](2026-12-20-de-niwis-source-scope-and-access.md) ([#1437](https://github.com/RivRetrieve/RivRetrieve/issues/1437))
- [Step 2: station catalogue and metadata](2026-12-20-de-niwis-station-catalogue-and-metadata.md) ([#1438](https://github.com/RivRetrieve/RivRetrieve/issues/1438))
- [Step 3: series identity and physical meaning](2026-12-20-de-niwis-series-identity-and-physical-meaning.md) ([#1439](https://github.com/RivRetrieve/RivRetrieve/issues/1439))

In `RivRetrieve/RivRetrieve`, target **`port/de-niwis`** as the base branch
for all PRs in Steps 1–7 (**never `main`**). In
`RivRetrieve/verification-evidence`, target **`main`** and follow that
repository's archive-intake and continuing research-record conventions.

## Why this step matters and Step 4 vs Step 5 boundary

Steps 1–3 established the 395-station surface-water catalogue, Format v4
station metadata, admitted `PhysicalFacts` (`abfluss` in `m³/s` → `m3/s`,
`wasserstand` in `cm` → `m` above `gauge_zero` with 16 verbatim German
`hoehensystem` datums, `P1D` daily `mean`, `SOURCE_SILENT` temporal fields),
and observation-level `flag` annotations for `-777.0` sentinel slots. Before
wiring `de_niwis` into the shared live retrieval engine in Step 5
([#1441](https://github.com/RivRetrieve/RivRetrieve/issues/1441)), we need a
defensible, live-verified acquisition contract that cannot silently truncate
multi-decade queries at NIWIS's 15,000-row ceiling, mis-classify lagging state
uploads as permanently empty in the local cache, or swallow unexpected HTTP
failures.

- **In scope for Step 4 (`#1440`):**
  - Live boundary-probe capture and archiving in
    `RivRetrieve/verification-evidence` (`de_niwis-retrieval-2026-12-20-v1`)
    and continuation of `research/de-niwis-source-access.md`.
  - Public retrieval-planning modules on `port/de-niwis`:
    - `src/rivretrieve/_internal/providers/de_niwis/config.py` (`DeNiwisRoute`,
      `MAX_WINDOW_DAYS`, `ROW_CAP`, `config()`, `window_declarations()`),
    - `src/rivretrieve/_internal/providers/de_niwis/fetch.py`
      (`DeNiwisRequestPlanner`, `BASE_URL`, `SERVICE_ID`),
    - `validate_station_id` in `src/rivretrieve/_internal/providers/de_niwis/series.py`
      (matching `it_bolzano/series.py`, imported by `fetch.py`),
    - Unit and planner-contract tests in `tests/test_de_niwis_fetch.py`.
- **Explicitly deferred to Step 5 (`#1441`):**
  - Implementing `parse.py` (response JSON decoding, descending-to-ascending
    ordering, duplicate-date and `messstelleNr` parity checks, `-777.0`
    sentinel masking, `ObservationAnnotationTable.from_slot_rows` attachment,
    truncation guard, and empty/tail `OutcomeStatus.UNRESOLVED` outcomes).
  - Switching `declaration.py` from `CatalogueOnly()` to
    `LiveStages(stages_loader=...)` and upgrading `_NIWIS_API_POLICY` in
    `declaration.py` from its Step 2 `catalogue_capture`-only placeholder to
    the Step 4-verified `observations` + `catalogue_capture`
    `PublisherServicePolicy` (`de_niwis.api`).
  - End-to-end `rr.fetch(...)` integration, cache-reuse tests, and user
    documentation (`#1442`–`#1443`).

## Verified baseline from Steps 1–3

Retained Step 1 (`de_niwis-access-2026-12-20-v1`) and Step 2
(`de_niwis-catalogue-2026-12-20-v1`, 844 observation captures / 708,930 rows
across all 395 gauges and 15 jurisdictions) already establish:

- **Observation endpoints & selectors:** Independent `GET` routes on
  `https://niwis-online.de/api/daten`:
  - `GET /api/daten/abfluss?messstelleNr=<station_id>&von=YYYY-MM-DD&bis=YYYY-MM-DD`
  - `GET /api/daten/wasserstand?messstelleNr=<station_id>&von=YYYY-MM-DD&bis=YYYY-MM-DD`
  - Anonymous access, UTF-8 JSON array sorted descending by `datum` (newest
    first), `Accept: application/json`.
- **Published 15,000-row cap (`/api/redaktion/215`):** *"Rückgabewerte sind
  sortiert nach Datum (absteigend, d.h. neuestes zuerst) und auf die jüngsten
  15.000 Messwerte begrenzt."* Today's `1991-01-01..2026-12-19` span is
  `13,137` calendar days; Step 2 retrieved `13,137` rows in a single `HTTP 200`
  chunked JSON response (~1.5 MB uncompressed, `Vary: Accept-Encoding`).
- **Response headers & throttling:** Retained receipts carry Apache standard
  headers (`Cache-Control: no-cache, no-store, max-age=0, must-revalidate`,
  `Vary: Accept-Encoding`) and zero `X-RateLimit-*` or `ETag` headers. Step 2
  completed `1,242` requests with `0` `429` or `5xx` responses.
- **Dense interior padding vs absent outer rows:** Across all 790
  `(station, product)` pairs in Step 2:
  - Within `[1991-01-01, station_last_date]`, NIWIS emits one row per calendar
    day, padding missing days with `-777.0` sentinel rows (`Fehlwert`,
    `BfGAdded`, `BfGUnplausibel`).
  - Before `1991-01-01`, after a station's latest transmitted date (including
    today `T`, future dates, and **52 lagging `(station, product)` pairs** in
    Step 2 whose latest dates stopped months earlier such as `2026-02-10`,
    `2026-05-20`, or `2026-06-16`), on unserved `(station, product)` pairs
    (e.g. `DESM_DEXX596030` `abfluss`), and on invalid `messstelleNr` values,
    NIWIS returns `HTTP 200 []` (`2 B`).
- **Station identifier syntax:** All `395/395` packaged surface-water
  `station_id` values begin with `DESM_` and contain only ASCII letters,
  digits, underscores, and dots (9 Mecklenburg-Vorpommern stations include a
  dot, e.g. `DESM_DEMV04803.5`).

## Settled Step 4 retrieval decisions

### 1. Request planning (`config.py` and `fetch.py`)

- **Independent per-`(station, product, window)` planning:** Each product lives
  at its own URL (`/abfluss` or `/wasserstand`); there is no multi-product
  shared response and no pagination cursor. Implement `DeNiwisRequestPlanner`
  following the current `SourceRequestPlanner` protocol (see
  `it_bolzano/fetch.py` and `de_pegelonline/fetch.py` for reference):
  - `plan_lookups(...)` returns `()` — **no extra `/stammdaten` HTTP lookup**
    per observation fetch.
  - Validate `need.station` locally via `validate_station_id(station_id: str) -> str`
    in `series.py`: reject non-strings, empty/blank strings, leading/trailing
    whitespace (`station_id != station_id.strip()`), or any value not matching
    `^DESM_[A-Za-z0-9._-]+$` (rejecting path separators, embedded whitespace,
    and query metacharacters) with `FatalContractError`.
  - `plan_observations(...)` emits one `PlannedObservationRequest` per
    `need × rendered_window`:
    - Guard explicitly that `need.product in config.products`,
      `isinstance(coordinates, DeNiwisRoute)`, and
      `window.bounds is not None and window.stop is not None`, raising
      `FatalContractError` otherwise (matching `it_bolzano/fetch.py` and
      `de_pegelonline/fetch.py` so `ty check` passes cleanly).
    - `TransportRequest(HttpMethod.GET, f"{BASE_URL}/{coordinates.route}", params={"messstelleNr": station_id, "von": window.start, "bis": window.stop}, headers={"Accept": "application/json"}, replay_safety=ReplaySafety.SAFE)`
    - `consumers=(need,)`, `source_coordinates=SourceCoordinates(coordinates)`,
      `fetch_window=window.bounds`,
      `failure_targets=failure_targets_for_consumers((need,))`,
      `service_id="de_niwis.api"`.
    - Leave `interpret_payload` cleanly extensible for Step 5 (for example,
      defaulting to `None` on `DeNiwisRequestPlanner(interpret_payload=None)`
      in Step 4 so Step 5 passes `parse` without breaking Step 4 tests or
      duplicating planning logic).
- **Provider configuration (`config.py`):**
  - Define `@dataclass(frozen=True, slots=True) class DeNiwisRoute` with
    `route: Literal["abfluss", "wasserstand"]` validated in `__post_init__`
    against `PRODUCT_SPECS` (raising `FatalContractError` on unsupported
    routes).
  - `ProviderConfig(zone=ZoneValue("unknown"), products=..., cache=None)` with
    canonical target units mapped explicitly in `config.py` by product/quantity
    (`abfluss` / `discharge` → `Unit.M3_S`, `wasserstand` / `stage` → `Unit.M`,
    since `de_niwis/series.py`'s `ProductSpec` exposes `source_unit` and
    `normalized_unit` rather than a `target_unit` field) and
    `Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))` matching other
    daily `time_zone="unknown"` providers (while `series.py` `PhysicalFacts`
    keeps `day_definition=SOURCE_SILENT` and `label_time=None`).

### 2. Window chunking under the 15,000-row cap

- Declare `ROW_CAP = 15_000` and **`MAX_WINDOW_DAYS = 14_000`** (~38.3 years)
  with:
  ```python
  WindowDeclaration(
      granularity=WindowGranularity("capped-span"),
      rendering=WindowRenderingVocabulary.DATE,
      stop_convention=StopConvention.INCLUSIVE,
      size=MAX_WINDOW_DAYS,
      fetch_padding=timedelta(0),
  )
  ```
- **Why `14,000` days with `fetch_padding=timedelta(0)`:**
  - Keeps every `1991–present` full-history request (`13,138` days in 2026) to
    **1 single HTTP request**, minimizing load on BfG/NIWIS.
  - Strictly guarantees every rendered chunk spans `<= 14,000` inclusive
    calendar days even for century-long requests (e.g. `1900-01-01..2050-01-01`
    splits cleanly into disjoint inclusive chunks with zero overlap and zero
    gaps).
  - Leaves clean headroom strictly below `ROW_CAP = 15_000` so Step 5's
    fail-closed truncation guard (`len(records) >= ROW_CAP` →
    `UnsupportedSourceStructureError`) can never false-positive on a legitimate
    full chunk.
  - `fetch_padding=timedelta(0)` avoids spurious ±2 day padding on a source that
    filters directly on ISO calendar dates with zero timezone drift.
  - Step 5's `PublisherServicePolicy` will pair `request_window_days=14_000`
    with `max_window_days_restriction=(14_999, ConstraintBasis.CORRECTNESS_BOUND, ...)`
    — the strict `< ROW_CAP` (`15_000`) correctness ceiling preventing caller
    `RequestPolicy` overrides from requesting `>= 15,000` days and triggering
    either silent server truncation or Step 5's fail-closed
    `len(records) >= ROW_CAP` guard. (Use
    `ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION` only if Probe 4
    unexpectedly proves NIWIS rejects wide `von..bis` query spans at a specific
    publisher-enforced day threshold.)

### 3. Empty responses, lagging stations, revisions, and HTTP error semantics

- **HTTP errors:** Declare **no** special `4xx`/`5xx` `SourceResponseMeaning`
  overrides (`response_meanings=None`). Unexpected `HTTP 400`, `HTTP 404`, or
  `5xx` responses surface normally as `TransportFailure` → `OutcomeStatus.FAILED`.
- **Empty `HTTP 200 []` and uncovered window edges (contract established here,
  implemented in Step 5 `parse.py`):**
  - Because NIWIS returns identical `HTTP 200 []` for pre-1991 dates, today
    `T`/future dates, unserved `(station, product)` pairs, invalid station IDs,
    and lagging state feeds (52 pairs in Step 2 lagged 6–10 months behind
    `T-1`), **never cache an empty `HTTP 200 []` or an uncovered prefix/tail as
    permanently empty**:
    - Any completely empty `HTTP 200 []` response maps to
      `OutcomeStatus.UNRESOLVED` (with `InventoryCompleteness.INCOMPLETE`),
      never `OutcomeStatus.SUCCESS` or `OutcomeStatus.EMPTY`.
    - For a non-empty response whose dates span `[min_date, max_date]`,
      `OutcomeStatus.SUCCESS` (`coverage="interval"`) covers only the observed
      overlap `[max(window.start, min_date), min(window.end, max_date)]` (since
      interior missing days are explicitly populated as `-777.0` sentinel
      slots); any uncovered prefix before `min_date` or uncovered tail after
      `max_date` is emitted as a disjoint `OutcomeStatus.UNRESOLVED` outcome so
      lagging state uploads or future backfills are re-fetched cleanly under
      `cache="reuse"`.
    - Revisions: NIWIS FAQ (`/227`) states that state/WSV authorities submit
      both raw (*Rohdaten*) and later validated daily means without a per-row
      revision timestamp or status; callers needing refreshed historical values
      use RivRetrieve's standard `cache="refresh"`. Document this caveat in
      Step 7 (`#1443`).

### 4. Operating pacing baseline

- Target **`OperatingRecommendation(minimum_interval_seconds=0.5, max_in_flight=2, request_window_days=14_000)`**
  for service ID `de_niwis.api` (`host_origins=("https://niwis-online.de",)`,
  `operations=("observations", "catalogue_capture")`).
- Keep `declaration.py` untouched at `CatalogueOnly()` with its existing
  Step 2 `_NIWIS_API_POLICY` placeholder during Step 4. Verify clean responses
  (zero `429`/`5xx`, no throttling headers) at `0.5 s` / `max_in_flight=2`
  during Step 4's live boundary probes; if any throttling or server strain
  appears, tighten the recommendation and document the observed evidence before
  Step 5 upgrades `_NIWIS_API_POLICY` and switches `declaration.py` to
  `LiveStages`.

## Live boundary probes to capture and archive in Step 4

Execute a small, bounded live probe batch against
`https://niwis-online.de/api/daten` (using RivRetrieve's shared transport,
`User-Agent: RivRetrieve`, and respecting the `0.5 s` / `max_in_flight=2`
baseline), archive all `.body` and `.receipt.json` pairs into a new
`RivRetrieve/verification-evidence` collection
**`de_niwis-retrieval-2026-12-20-v1`** via `archive intake` + `archive publish`,
and record exact findings in `research/de-niwis-source-access.md`:

1. **Single-day inclusivity (`von == bis`):** Both `/abfluss` and `/wasserstand`
   on an active gauge (e.g. `DESM_DERP2375010200` for `2026-12-10..2026-12-10`),
   confirming exact 1-row inclusive matching on both endpoints.
2. **`1991-01-01` floor straddling:** `1990-12-30..1991-01-02` on `/abfluss`
   for a station verified in Step 2 to carry `1991-01-01` data (e.g.
   `DESM_DETH252401`), plus at least one additional jurisdiction verified in
   Step 2 to carry 1991 records (e.g. `/abfluss` on `DESM_DEBY24012203` or
   `/wasserstand` on `DESM_DEXX586040`), verifying whether only `1991-01-02` and
   `1991-01-01` are returned uniformly across authorities.
3. **Near-realtime `T` and future `bis`:** Request spanning `T-2..T+5` (e.g.
   `2026-12-18..2026-12-25` on `2026-12-20`) across at least two jurisdictions,
   verifying whether today `T` and future dates are omitted cleanly without
   error (or whether `T` appears late in the day).
4. **`> 15,000`-day span probe:** Request `1980-01-01..T` (e.g.
   `1980-01-01..2026-12-20`, `17,156` calendar days) on `/abfluss` for a
   full-history gauge (e.g. `DESM_DETH252401` or `DESM_DEBE5827700`), verifying
   whether NIWIS returns `HTTP 200` with the full `1991-01-01..T-1` span
   (`13,137` rows on `2026-12-20`, confirming the 15,000 cap applies to
   returned rows rather than rejecting wide query spans) or returns an HTTP
   error.
5. **Parameter-error responses:**
   - Missing `bis` (`?messstelleNr=DESM_DETH252401&von=2026-12-01`) — expected
     `HTTP 400`.
   - Malformed date (`?messstelleNr=DESM_DETH252401&von=2026-99-99&bis=2026-12-10`)
     — record exact status and JSON error body.
   - Inverted range (`von > bis`: `?messstelleNr=DESM_DETH252401&von=2026-12-15&bis=2026-12-10`)
     — verify whether NIWIS returns `HTTP 200 []` or `HTTP 400`.
6. **Lagging vs unserved vs dotted-ID multi-jurisdiction check:**
   - One lagging station+route confirmed `available` in Step 2 (e.g. `/abfluss`
     on `DESM_DEBY24012203` or `/wasserstand` on `DESM_DEXX586040` — note
     `DESM_DEXX586040` `abfluss` is `unknown` in the catalogue) across a window
     straddling its Step 2 cutoff date, confirming partial coverage followed by
     absent tail rows (and checking whether a recent batch updated it).
   - One unserved `(station, product)` pair (`DESM_DEXX596030` `abfluss`),
     confirming `HTTP 200 []`.
   - One dotted Mecklenburg-Vorpommern station ID (`DESM_DEMV04803.5`),
     confirming URL-query encoding handles `.` cleanly.
7. **Pacing & response-header check:** Confirm `0` `429`/`5xx` errors and zero
   unexpected throttling headers across the probe batch at `0.5 s` /
   `max_in_flight=2`.

If any live probe contradicts an assumption above (for example, if NIWIS
rejects `> 15,000`-day query spans with `HTTP 400`, publishes pre-1991 data on
some jurisdiction, or throttles at `0.5 s` / `max_in_flight=2`), adapt the
contract truthfully and record the deviation before merging.

## Verification and acceptance criteria

1. **Private evidence PR (`RivRetrieve/verification-evidence` → `main`):**
   - Collection `de_niwis-retrieval-2026-12-20-v1` published and verified with
     `archive validate` and independent `archive fetch` byte-parity check.
   - `research/de-niwis-source-access.md` updated with a dated Step 4 section
     summarizing every probe outcome, exact acquisition IDs, and confirmed
     contract parameters.
   - Independent review approved before merge; PR merged to `main`.
2. **Public PR (`RivRetrieve/RivRetrieve` → `port/de-niwis`, never `main`):**
   - `src/rivretrieve/_internal/providers/de_niwis/config.py`, `fetch.py`, and
     `validate_station_id` implemented using TDD (`tests/test_de_niwis_fetch.py`).
   - `tests/test_de_niwis_fetch.py` verifies:
     - `config()` products, target units, `ZoneValue("unknown")`, `Daily`
       semantics, and `cache=None`;
     - `window_declarations()` `capped-span` `14,000`-day inclusive `DATE`
       rendering with `fetch_padding=timedelta(0)`, including single-day,
       1991–2026 single-chunk, and `> 14,000`-day multi-chunk disjoint
       partitioning;
     - `DeNiwisRequestPlanner.plan_lookups()` returning `()`, and
       `plan_observations()` generating exact URLs, query parameters
       (`messstelleNr`, `von`, `bis`), headers, `ReplaySafety.SAFE`,
       `service_id="de_niwis.api"`, `failure_targets`, and dotted MV station IDs;
     - `validate_station_id` (in `series.py`) accepting all 395 catalogued
       `DESM_*` IDs (including dotted `DESM_DEMV*`) and rejecting non-strings,
       leading/trailing whitespace, and malformed/path-injection inputs with
       `FatalContractError`;
     - `execute_planner_fetch` end-to-end planner execution with a stub
       transport and `interpret_payload=None`, verifying payloads, `4xx`/`5xx`
       `TransportFailure` propagation, and zero extra lookup calls;
     - `declaration.py` remaining untouched at `CatalogueOnly()` (with its
       Step 2 `_NIWIS_API_POLICY` placeholder) and lazy/clean discovery imports
       intact.
   - `uv run pytest tests/test_de_niwis_*.py tests/test_provider_architecture_contracts.py tests/test_provider_declaration.py tests/test_catalogue_lazy_pushdown.py --logic-only`,
     `uv run ruff check`, and `uv run ty check` all pass with zero regressions.
   - Independent review approved and CI green before merging into
     `port/de-niwis` (with `closingIssuesReferences: []`).
3. **Issue reconciliation & handoff:**
   - Comment on `#1440` with a public-safe summary of landed PRs, verified
     retrieval findings, and checks, then close `#1440` as `completed`.
   - Update `#870` `de_niwis` progress note (`Step 4 #1440 complete; next Step
     5 #1441`), keeping `- [ ] 🚧` unticked until Step 8 merges into `main`.
   - Clean up disposable Step 4 worktrees and temporary scratch caches.
