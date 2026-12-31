# Germany (Berlin) Wasserportal Berlin (`de_berlin`) — Step 4: Retrieval behavior

- **Program:** `RivRetrieve/RivRetrieve#338` (tracked in `#870`)
- **Effort issue:** `RivRetrieve/RivRetrieve#1832` — *Germany (Berlin) port: 4. Retrieval behavior*. Implementing and verifying this vision completes `#1832` and authorizes closing `#1832` on verified delivery on `port/de-berlin`.
- **Target branch:** `port/de-berlin` (**never `main`**; zero shared-engine `src/` modifications).
- **Prior steps:** Step 1 (`#1834`, closed), Step 2 (`#1830`, closed), Step 3 (`#1828`, closed; `port/de-berlin` at `22a43e99`).
- **Guide:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#4-retrieval-behavior).

## Desired outcome

Establish and implement a lossless, clock-free, batch-isolated acquisition and request-planning contract for Wasserportal Berlin (`de_berlin`) in `config.py` and `fetch.py` (backed by retained Step 4 live retrieval witnesses in `RivRetrieve/verification-evidence`), ready for Step 5 (`parse.py` + `LiveStages` wiring) with **zero shared-engine edits**.

## Empirically verified upstream retrieval contract

Probed live against `https://wasserportal.berlin.de/station.php` on `2026-12-31`:

1. **Endpoint & stateless query parameters:**
   - Single anonymous HTTPS `GET` endpoint: `https://wasserportal.berlin.de/station.php` with `anzeige=d`, `station=<station_id>`, `thema=<ows|wws|odf|wdf|owt>`, `sreihe=<tw|mw|ew>`, `smode=<c|x>`, and optional start-only `sdatum=<dd.mm.yyyy>`.
   - End-date parameters (e.g., `edatum`) are ignored by the server (`station.php` is strictly start-only).
   - No per-fetch HTTP metadata lookup is needed: `Betreiber` (`Land Berlin` vs `WSV` / `Land Mecklenburg-Vorpommern`) and `elevation_m` (`Pegelnullpunkt (m +NHN)`) are read offline from the packaged `station_metadata.parquet` (`Land Berlin` → `ows`/`odf`/`owt`; `WSV` & `Land Mecklenburg-Vorpommern` → `wws`/`wdf`).

2. **Lossless `sdatum` window rules (clock-free, zero silent truncation):**
   - Declare unwindowed `WindowDeclaration(WindowGranularity("none"), WindowRenderingVocabulary.NONE, StopConvention.INCLUSIVE)` for all 15 products so the planner consumes engine-prepared `FetchWindow` bounds without shifting them.
   - **Daily (`tw`) & monthly (`mw`):**
     - Omitting `sdatum` or passing an early `sdatum` (e.g., `01.01.1900`) returns the full multi-decade record in one response (`1990-01-01` → `2026-12-31`, `13,514` daily XML points in `1.76 s` on WSV `582740`).
     - When `merged_window` is a bounded `FetchWindow` (with `WindowEndpoint` `start` and `end`): pass `sdatum = f"{start.day:02d}.{start.month:02d}.{start.year:04d}"` for `tw`, and first-of-month `sdatum = f"01.{start.month:02d}.{start.year:04d}"` for `mw` (preventing mid-month starts from skipping the first requested month). When `merged_window is None` (unbounded request), omit `sdatum`.
   - **15-minute (`ew`) rolling retention & silent 1,825-day cap avoidance:**
     - Live probing revealed a critical server-side cap: `station.php?sreihe=ew&sdatum=<d>` silently truncates responses at `d + 1,825 days` (`5 × 365 days` at `00:00`) — e.g., `sdatum=01.01.2020` returned `01.01.2022..30.12.2024` (silently dropping 2025–2026), and `sdatum=01.01.2022` truncated at `31.12.2026 00:00` (dropping intraday readings on `31.12.2026`).
     - In contrast, **omitting `sdatum`** returns the entire retained ~5-year rolling window from earliest retained reading through the latest intraday timestamp (`01.01.2022 05:45` → `31.12.2026 21:45`, `175,265` rows in `2.65 s`) with **no** 1,825-day upper cap.
     - Therefore, for `ew`: pass `sdatum = f"{start.day:02d}.{start.month:02d}.{start.year:04d}"` **only** when `merged_window` is a bounded `FetchWindow` AND `(end_date - start_date).days < 1800` (strictly below the 1,825-day cap). Otherwise (`merged_window is None` or span `>= 1800` days), **omit `sdatum`** so the request is 100% clock-free and never silently truncates data.

3. **Multi-product request coalescing (`interpret_group`):**
   - Coalesce `ConsumerNeed`s sharing `(station_id, thema, sreihe, smode)` into one `PlannedObservationRequest` with `fetch_window = None` if any consumer has `fetch_window is None`, otherwise `merge_fetch_windows(...)`:
     - Daily water temperature (`water_temperature_daily_min`, `_mean`, `_max`) → 1 CSV request (`thema=owt, sreihe=tw, smode=c`).
     - Monthly discharge (`discharge_monthly_min`, `_mean`, `_max`) → 1 CSV request (`thema=odf|wdf, sreihe=mw, smode=c`).
     - Monthly water temperature (`water_temperature_monthly_min`, `_mean`, `_max`) → 1 CSV request (`thema=owt, sreihe=mw, smode=c`).
   - Attach `interpret_group` when `len(consumers) > 1` and `interpret_payload` when `len(consumers) == 1` (wired to Step 5 parsers; injectable/optional in Step 4 `DeBerlinRequestPlanner` so Step 4 stays cleanly testable while `plugin.py` remains `CatalogueOnly()` until Step 5).
   - Provide explicit `failure_targets = failure_targets_for_consumers(consumers)` so HTTP/transport errors isolate cleanly to the failing `(station, product)` consumers without poisoning sibling stations in a batch.

4. **Response classification & failure isolation:**
   - **Valid header-only CSV (`1` header line, `0` data rows) or valid WaterML XML with `0` `<wml2:point>`** (e.g., future `sdatum`, post-end date, WSV `mw`, wrong `thema` with station header): `OutcomeStatus.EMPTY` with `InventorySnapshot(completeness=COMPLETE)` over the requested window.
   - **0-byte HTTP 200 CSV** (e.g., invalid station `9999999`), non-CSV/HTML error body, malformed XML, missing columns, unexpected unit header, or conflicting duplicate calendar rows: `UnsupportedSourceStructureError` (`OutcomeStatus.FAILED`, `source.unsupported_structure`).
   - **Daily-cadence (`86,400 s`) WSV `wdf` `ew` response:** `OutcomeStatus.UNSUPPORTED` (never mislabel daily rows as `PT15M`).
   - **HTTP `4xx`/`5xx` and transport errors:** No special `response_meanings` suppression — handled by shared `HttpClient` retry/backoff and surfaced as `OutcomeStatus.FAILED`.

5. **Service policy & shared-engine boundary:**
   - Retain existing `PublisherServicePolicy` in `plugin.py` (`service_id="de_berlin.wasserportal"`, `minimum_interval_seconds=1.0`, `max_in_flight=1`, `host_origins=("https://wasserportal.berlin.de",)`).
   - Verified zero shared-engine modifications required on `main` or `port/de-berlin`.

## Deliverables and acceptance criteria

1. **Private Step 4 evidence (`RivRetrieve/verification-evidence`):**
   - Retain manifest-bound collection `de_berlin-retrieval-2026-12-31-v1` (via `archive intake` + `archive publish` + independent `archive fetch` SHA-256 parity check) proving `tw`/`mw` full-history omitted vs `1900` `sdatum`, ignored `edatum`, `ew` 1,825-day cap (`sdatum=01.01.2020`, `01.01.2022`) vs lossless omitted `sdatum`, header-only empty CSV & empty XML responses (future `sdatum`, WSV `mw`), and 0-byte invalid station `9999999` CSV.
   - Register `de_berlin-retrieval-2026-12-31-v1` in `inventory/collections.json` and extend `research/de-berlin-source-access.md` with the Step 4 section.
2. **Provider configuration & request planner (`RivRetrieve/RivRetrieve` on `port/de-berlin`):**
   - Add `src/rivretrieve/_internal/providers/de_berlin/config.py` (`DeBerlinRoute`, `config()`, `window_declarations()`, offline packaged station routing & `Pegelnullpunkt` metadata loader).
   - Add `src/rivretrieve/_internal/providers/de_berlin/fetch.py` (`DeBerlinRequestPlanner`, `BASE_URL`, `EW_MAX_SDATUM_SPAN_DAYS = 1800`, `select_sdatum()`, `resolve_thema()`).
   - Keep `plugin.py` at `CatalogueOnly()` until Step 5 (`#1829`) adds `parse.py` and promotes to `LiveStages`.
   - Add focused unit tests in `tests/test_de_berlin_fetch.py` covering `tw`/`mw`/`ew` `sdatum` rules (including `< 1800` vs `>= 1800` vs unbounded `ew` cap avoidance and first-of-month `mw` start), `Land Berlin` vs `WSV`/`Land MV` `thema` routing, multi-product coalescing (`owt` `tw`/`mw`, `odf`/`wdf` `mw`), `failure_targets`, `SourceCoordinates`, `PublisherServicePolicy` service ID alignment, and rejection of unknown stations/products.
3. **Verification:**
   - `pytest -q --logic-only tests/test_de_berlin_fetch.py tests/test_de_berlin_series.py tests/test_de_berlin_catalogue.py tests/test_provider_service_policies.py`, `ruff check src tests`, `ruff format --check src tests`, and `ty check src/rivretrieve/_internal/providers/de_berlin` all pass.
   - Zero shared-engine `src/` changes on `port/de-berlin`.
