# Spain (Catalonia): ACA Internal River Basins (`es_aca`) — retrieval behavior

Establish Step 4 of the `es_aca` provider port: capture bounded Step 4
Socrata retrieval, keyset-pagination, epoch-boundary, off-grid timestamp,
empty-response, and error witnesses in `RivRetrieve/verification-evidence`
(continuing `research/es-aca-source-access.md`), refine `series.py` for the
live-verified `EA101` clock-jitter and `descripcio_variable` watchpoints, and
implement `es_aca`'s runtime retrieval modules (`config.py`, `fetch.py`,
`parse.py`) plus focused source-independent tests (`tests/test_es_aca_retrieval.py`)
under `src/rivretrieve/_internal/providers/es_aca/` on `port/es-aca`.

Verified completion of the Step 4 work below completes
[#1554](https://github.com/RivRetrieve/RivRetrieve/issues/1554), Step 4 of
[Program #542](https://github.com/RivRetrieve/RivRetrieve/issues/542) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 4 of the provider-port guide](../../docs/maintenance/provider-ports.md#4-retrieval-behavior),
[Step 1 vision](2026-12-22-es-aca-source-scope-and-access.md)
([#1551](https://github.com/RivRetrieve/RivRetrieve/issues/1551)),
[Step 2 vision](2026-12-22-es-aca-station-catalogue-and-metadata.md)
([#1552](https://github.com/RivRetrieve/RivRetrieve/issues/1552)), and
[Step 3 vision](2026-12-22-es-aca-series-identity-and-physical-meaning.md)
([#1553](https://github.com/RivRetrieve/RivRetrieve/issues/1553)).

In `RivRetrieve/RivRetrieve`, target `port/es-aca` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
target `main` and follow its archive-intake conventions. Keep
`declaration.py` registered as **`CatalogueOnly()`** through Step 4; wiring
`LiveStages(stages_loader=...)`, adding `"observations"` to
`_ACA_SOCRATA_POLICY.operations`, live end-to-end integration tests,
verification against observations, and full user documentation remain deferred
to Steps 5–7 (`#1555`–`#1557`).

## Scope boundaries (inherited from Steps 1–3)

- **Admitted routes & products (`4` unified products across `91` `EA*` river
  gauging stations):**
  1. `daily_discharge` — `hprm-xuw7`, `Cabal riu` (`m³/s`), `2000-01-01` →
     present (`1,134,944` rows; `0` non-midnight `dia` timestamps).
  2. `daily_stage` — `hprm-xuw7`, `Nivell riu` (`m`), `2000-01-01` → present.
  3. `5min_discharge` — unified across `mmzz-keb8` (`1996-01-01` →
     `2009-12-31`, `80,389,809` rows) and `9evs-b5nk` (`2010-01-01` →
     `2019-12-31`, `69,176,746` rows), `Cabal riu` (`m³/s`), zero overlap and
     zero gap across `2009-12-31 | 2010-01-01`.
  4. `5min_stage` — unified across `mmzz-keb8` (`1996–2009`) and `9evs-b5nk`
     (`2010–2019`), `Nivell riu` (`m`).
- **Explicit exclusions (unchanged from `#1551`):**
  - Socrata `3yr3-vq6y` (unresolved `1000×` corruption; not admitted),
    deprecated `2bwe-vgpr`, ACA SDIM `.xlsx` portal (deferred), river water
    temperature, and `E<digits>` reservoir stations.

## Live-verified Socrata SODA 2.1 retrieval behavior

Polite live probes (`User-Agent: RivRetrieve`, serial `>= 1.15 s` honoring
`analisi.transparenciacatalunya.cat/robots.txt` `Crawl-delay: 1`) on
`2026-12-22` established:

- **Endpoint & headers:** Anonymous `GET
  https://analisi.transparenciacatalunya.cat/resource/<view_id>.json`
  (`ReplaySafety.SAFE`; returns `X-SODA2-*` and `Last-Modified` headers; no
  API token required).
- **Row caps & latency:**
  - Omitting `$limit` silently truncates at `1,000` rows; explicit
    `$limit=50000` (and `60000`) succeeds cleanly.
  - Deep `$offset=50000` on `9evs-b5nk` took `32.65 s`, whereas `60 days`
    single-station joint `Cabal riu` + `Nivell riu` (`34,560` rows, single
    page) returned in `0.75 s` (`9evs-b5nk`) and `0.92 s` (`mmzz-keb8`).
  - `hprm-xuw7` `10 stations × 10 years` joint Q+H (`50,000` rows) returned in
    `0.67 s`.
- **Explicit `$select` & `:id` keyset pagination:**
  - SODA 2.1 rejects `$select=:id,*` with `HTTP 400`, whereas explicit column
    lists (`:id,dia[,hora],codi_estacio,tipus_variable,codi_variable,descripcio_variable,nivell_qualitat,valor,unitat_mesura`)
    succeed across all three views, cut ~40% of redundant station-metadata
    bytes per row, and yield **100% exact page-to-page parity**
    (`page1 + page2 == full10`) under `$order=:id` and `:id > '<last_id>'`
    on `hprm-xuw7`, `mmzz-keb8`, and `9evs-b5nk`.
- **Empty vs. error responses:**
  - Valid station/date queries with no matching rows (e.g., `9evs-b5nk`
    `2025-01-01..05` or unknown station `EA999999`) return `HTTP 200 []`
    (`0.24–0.29 s`).
  - Malformed SoQL returns `HTTP 400` JSON; unknown view IDs return `HTTP 404`
    JSON.
- **Live clock-jitter finding (`EA101` on `mmzz-keb8`):**
  - `EA101` (`2008-05-15`) publishes `288` valid readings/day at clock-jittered
    minutes (`00:01, 00:07, 00:10, 00:16, 00:22, 00:25...`). Step 3's
    `series._parse_hora` `minute % 5 == 0` guard would falsely reject `EA101`.

## Settled Step 4 design

### 1. Configuration and window declarations (`config.py`)

- `ProviderConfig(zone=ZoneValue("unknown"), products=...)`:
  - `daily_discharge` / `daily_stage`: `Unit.M3_S` / `Unit.M`,
    `semantics = Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))`,
    typed `SourceCoordinates` referencing `hprm-xuw7` and `tipus_variable`.
  - `5min_discharge` / `5min_stage`: `Unit.M3_S` / `Unit.M`,
    `semantics = UnknownTemporalSupport()`, typed `SourceCoordinates`
    referencing the unified `mmzz-keb8` (`<= 2009-12-31`) + `9evs-b5nk`
    (`2010-01-01..2019-12-31`) epoch routes and `tipus_variable`.
- `ProductWindowDeclarations` (`WindowGranularity("capped-span")`,
  `rendering=WindowRenderingVocabulary.DATE`,
  `stop_convention=StopConvention.INCLUSIVE`, `fetch_padding=timedelta(0)` —
  matching `it_arpae`, `it_bolzano`, `br_ana`, `si_arso`, `ee_est`, and
  `de_pegelonline` because Socrata `dia` filters directly on native calendar
  dates with `time_zone="unknown"` and zero padding prevents `±2`-day bleed
  across `1996-01-01`, `2009-12-31 | 2010-01-01`, and `2019-12-31`):
  - Daily (`daily_discharge`, `daily_stage`): `size=3650` days (~10 years).
  - 5-minute (`5min_discharge`, `5min_stage`): `size=60` days.
- Never shift the shared planner's outer request bounds.

### 2. Request planning, batching, epoch routing, and pagination (`fetch.py`)

Implement `EsAcaRequestPlanner` (`SourceRequestPlanner`) with module-level /
frozen dataclass handlers (no per-request closures on `BatchPaginationSpec`,
honoring `SourceRequestIdentity` value-equality deduplication) and
`service_id="es_aca.socrata"` on every `PlannedObservationRequest` (aligning
with `_ACA_SOCRATA_POLICY` in `declaration.py`):

- **Daily batching & joint Q+H (`hprm-xuw7`):**
  - Group up to `10` stations per request via `BatchSelector` on identical
    rendered date windows, co-acquiring `daily_discharge` and `daily_stage`
    together when both are requested (`tipus_variable IN (...)`, filtering
    explicitly on the requested `tipus_variable` values so requests stay safe
    against any future upstream variables).
- **5-minute single-station joint Q+H & cross-view epoch routing
  (`mmzz-keb8` + `9evs-b5nk`):**
  - Plan `1` station per request, co-acquiring `5min_discharge` and
    `5min_stage` together on matching rendered windows.
  - Partition rendered 5-minute windows strictly inside their bounds into
    exact **disjoint** sub-`FetchWindow`s (constructed via `_make_fetch_window`
    / `merge_fetch_windows` matching `usgs_nwis/fetch.py` so failures on one
    view never wipe out valid rows from the other view):
    - `mmzz-keb8` receives `<= 2009-12-31` (`..2009-12-31T23:59:59.999999`),
    - `9evs-b5nk` receives `2010-01-01..2019-12-31`
      (`2010-01-01T00:00:00..2019-12-31T23:59:59.999999`).
  - Collapse any requested out-of-range tail (`> 2019-12-31` or `< 1996-01-01`)
    across a consumer's rendered windows into **one** single live probe over
    that exact disjoint tail `FetchWindow` (`9evs-b5nk` for `> 2019-12-31`,
    `mmzz-keb8` for `< 1996-01-01`, returning `HTTP 200 []` in `~0.29 s`,
    still carrying the same `BatchPaginationSpec` so any future upstream
    backfill cannot silently truncate at `50,000` rows) so every zero-row
    outcome carries a genuine HTTP receipt without issuing dozens of redundant
    60-day empty requests.
- **Explicit `$select` & `:id` keyset pagination (`BatchPaginationSpec`):**
  - Request explicit columns
    `:id,dia,codi_estacio,tipus_variable,codi_variable,descripcio_variable,nivell_qualitat,valor,unitat_mesura`
    (plus `hora` on 5-minute views), `$order=:id`, and `$limit=50000`.
  - Drive multi-page chains via `init_chain`, `step_chain`, and
    `finalize_chain` (or `finalize_unseen_consumer`) on `BatchPaginationSpec`
    with default `PaginationStopPolicy.SANITIZE_AND_UNRESOLVED` and `on_cycle`:
    - Retain the clean base `$where` in chain state so page 2, 3, … always
      construct `(<base_where>) AND :id > '<last_id>'` without nesting prior
      `:id` predicates, and validate that `:id` is a non-empty string
      containing no single quote `'` before interpolation.
    - Accumulate seen `(station_id, product_id)` consumers and concrete
      `known_series` across pages in chain state so a later page never
      overwrites a non-empty `descripcio_variable` from an earlier page.
    - During per-page stepping, omit zero-row consumers from
      `BatchPageStep.interpretations` (never emitting zero-row outcomes on an
      intermediate page); settle genuinely unseen consumers only after chain
      completion over the chunk's `payload.fetch_window` (not
      `need.fetch_window`).
    - On malformed HTTP 200 JSON, invalid row structure, missing/quoted `:id`
      on a full page, or unexpected rows outside the requested batch, return
      `BatchPageStep(interpretations={}, stop_reason=..., issues=(...))` with
      error code `source.unsupported_structure` (matching `fi_syke` and
      `it_arpae`, yielding a clean single `OutcomeStatus.UNRESOLVED` plus
      `source.unsupported_structure` issue without duplicate `FAILED` +
      `UNRESOLVED` outcomes).
  - Every `TransportRequest` sets `replay_safety=ReplaySafety.SAFE`. Respect
    `tests/test_provider_architecture_contracts.py` (no direct HTTP imports,
    no catching `TransportFailure`/`CredentialExchangeError`, and no branching
    on `.status_code` in `fetch.py`).

### 3. Shared multi-consumer parsing and `series.py` refinements (`parse.py`, `series.py`)

- **`series.py` live-verified refinements:**
  - Leave `PRODUCT_SPECS`, `physical_facts`, and
    `catalogue_source_descriptions` untouched (they are pinned in
    `origins.CATALOGUE_BUILD_DECLARATIONS`).
  - Relax `_parse_hora` from `minute % 5 == 0` to any valid `HH:MM`
    (`00:00..23:59`, retaining nominal `PhysicalFacts.frequency = KNOWN("PT5M")`)
    so `EA101`'s 288-step/day clock-jittered `mmzz-keb8` rows parse cleanly.
  - Within `parse_socrata_rows`, track `descripcio_variable` per
    `codi_variable`: backfill `None` if a later row in the same batch supplies
    a non-empty description, and raise `UnsupportedSourceStructureError` if two
    rows for the same `codi_variable` carry conflicting non-empty descriptions.
- **Single-pass `parse` and `parse_group` (`parse.py`):**
  - Conform to `PlannedAcquisitionProvider` (`parse`) and `SharedParseProvider`
    (`parse_group`) from `driver/protocols.py`: decode the JSON array once per
    payload (rejecting non-list JSON or malformed JSON with
    `UnsupportedSourceStructureError` → `OutcomeStatus.FAILED` +
    `source.unsupported_structure` on direct `parse`/`parse_group` calls, or
    via `BatchPageStep.stop_reason` inside pagination), partition rows by
    `(codi_estacio, tipus_variable)` across the planned consumers, and release
    raw decoded structures before returning.
  - Delegate per-consumer decoding to `series.parse_socrata_rows(...)` so 1:N
    `codi_variable` separation, shared 5-minute `_BDX` `series_id` continuity
    (`reuse_known_series`), verbatim source-order row preservation (exact and
    conflicting duplicates, finite outliers, negative local stages),
    `time_zone="unknown"`, and `es_aca.quality` (`nivell_qualitat`) observation
    annotations remain unified.
  - **Dynamic 1:N zero-row outcome contract** (matching `nl_rws/parse.py` and
    `usgs_nwis/fetch.py` and honoring `source_series.py`'s non-null
    `series_id` rule on `OutcomeStatus.EMPTY`):
    - Emit `OutcomeStatus.EMPTY` only for concrete `SourceSeries` already in
      `known_series` (for that `(station_id, product_id)`) that received zero
      rows over the completed request/chain.
    - When no concrete `SourceSeries` is known or observed for a requested
      `(station_id, product_id)` over the completed window, emit a `COMPLETE`
      `InventorySnapshot(members=(), ...)` and **`OutcomeStatus.NO_MATCH`**
      (`series_id=None`, with `reason`), or defer to explicit-selector
      assessment under `RestrictionKind.EXPLICIT`.
  - Unexpected `(codi_estacio, tipus_variable)` rows outside the requested
    batch fail closed (`UnsupportedSourceStructureError`) rather than silently
    dropping or misattributing data.
  - HTTP 4xx/5xx or transport errors surface through shared request execution
    as `FailedSourceRequest` → `OutcomeStatus.FAILED`.

## Bounded Step 4 private evidence (`RivRetrieve/verification-evidence`)

Capture politely (`User-Agent: RivRetrieve`, serial `>= 1.15 s`) into a small
Step 4 collection (e.g., `es_aca-retrieval-<date>-v1`, validated with
`archive validate` and independent `archive fetch` byte-parity check, paired
raw bodies and receipts omitting `Set-Cookie`):

1. Explicit `$select` + `:id` keyset 2-page parity witnesses (`all10`, `p1`,
   `p2`) across all three views (`hprm-xuw7`, `mmzz-keb8`, `9evs-b5nk`).
2. `EA101` `2008-05-15` off-grid `mmzz-keb8` `hora` witness (`288` rows with
   `:01/:07/:10` jitter).
3. Joint Q+H 60-day (`mmzz-keb8`, `9evs-b5nk`) and 10-station daily
   (`hprm-xuw7`) latency/row-count witnesses, plus view-wide `min(dia)` /
   `max(dia)` / `count(*)` boundary witnesses.
4. Empty-response (`HTTP 200 []` out-of-range and unknown station) and error
   (`HTTP 400` bad SoQL, `HTTP 404` unknown view) witnesses.

Register `es_aca-retrieval-<date>-v1` in `inventory/collections.json`, add a
concise registration check in `tests/test_es_aca_catalogue_evidence.py` (or a
dedicated Step 4 retrieval evidence test), and append Step 4 retrieval findings
to the single continuing private research record
`research/es-aca-source-access.md`.

## Verification gates and handoff

1. **Public (`RivRetrieve/RivRetrieve` on `port/es-aca`):**
   - Focused source-independent tests in `tests/test_es_aca_retrieval.py`
     covering `config()` and `window_declarations()`, daily 10-station + joint
     Q+H batching, 5-minute `2009-12-31 | 2010-01-01` epoch splitting and
     single-probe out-of-range tail collapse, explicit `$select` + `:id` keyset
     multi-page continuation, `SANITIZE_AND_UNRESOLVED` early-stop sanitization
     and `on_cycle` handling, `parse_group` single-pass partitioning (including
     dynamic 1:N `OutcomeStatus.NO_MATCH` vs. known-series `OutcomeStatus.EMPTY`
     settlement only after chain completion, parallel `codi_variable` 1:N
     separation, verbatim duplicate preservation, `EA101` clock-jitter `HH:MM`
     acceptance, `descripcio_variable` backfill/conflict handling, and
     `UnsupportedSourceStructureError` on malformed payloads/units/null `valor`
     or quoted `:id`).
   - Passing `pytest -q --logic-only` on `tests/test_es_aca_retrieval.py`,
     `tests/test_es_aca_series.py`, `tests/test_es_aca_catalogue.py`, and
     `tests/test_provider_architecture_contracts.py` (confirming `declaration.py`
     remains `CatalogueOnly()` and no direct HTTP imports exist), plus
     `ruff check`, `ruff format --check`, and
     `ty check src/rivretrieve/_internal/providers/es_aca`.
2. **Private (`RivRetrieve/verification-evidence` on `main`):**
   - `archive validate --catalogue inventory/collections.json`, independent
     `archive fetch` byte-parity for `es_aca-retrieval-<date>-v1`, and
     `pytest -q --ignore=tests/source`.
3. **Handoff:**
   - Merge the `RivRetrieve/verification-evidence` PR to `main` and the
     `RivRetrieve/RivRetrieve` PR to `port/es-aca` (**never `main`**) after
     independent review and passing checks.
   - Post a concise, safe public Step 4 handoff summary on
     [#1554](https://github.com/RivRetrieve/RivRetrieve/issues/1554), close
     `#1554`, and confirm `#542` remains open and `#870` remains `- [ ] 🚧`.

Step 4 is complete when the Step 4 retrieval collection and research update are
merged to `verification-evidence` `main`, `config.py`, `fetch.py`, `parse.py`,
the `series.py` refinements, and `tests/test_es_aca_retrieval.py` are merged to
`RivRetrieve` `port/es-aca`, all gates pass, and `#1554` is closed. Stop at the
Step 4 handoff; do not begin Steps 5–7.
