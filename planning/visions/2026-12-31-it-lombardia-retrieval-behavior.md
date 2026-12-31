# Italy (Lombardy) `it_lombardia` — Step 4: Retrieval behavior

- **Program:** [RivRetrieve/RivRetrieve#1305](https://github.com/RivRetrieve/RivRetrieve/issues/1305) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Effort issue:** [RivRetrieve/RivRetrieve#1696](https://github.com/RivRetrieve/RivRetrieve/issues/1696) (*Italy (Lombardy) port: 4. Retrieval behavior*)
- **Completion scope:** Verified completion of the Phase A (`RivRetrieve/verification-evidence`) and Phase B (`port/it-lombardia`) deliverables below completes Effort `#1696` (marking `#1696` closed only); publishing this vision alone does not. Program `#1305` remains open and `#870` remains `- [ ] 🚧` until Step 8 final review and merge to `main`.
- **Target branches:**
  - `RivRetrieve/RivRetrieve`: **`port/it-lombardia`** (never `main`; zero shared-engine edits). `port/it-lombardia` currently stands at `8d942131` (Step 2 PR `#1762`), with `src/rivretrieve/_internal/providers/it_lombardia/` containing `__init__.py` (docstring-only), `plugin.py` (`CatalogueOnly()`), `series.py`, `origins.py`, `catalogue_build.py`, `generate_catalogue.py`, and all 18 Format v4 `catalogue/*` artifacts including croissant-verified `catalogue/sensor_ids.json`.
  - `RivRetrieve/verification-evidence`: **`main`** (currently at `a5270d9d`, Step 2 PR `#335`).
- **Prior completed Efforts:**
  - Step 1 (`#1693`, closed): [planning/visions/2026-12-30-it-lombardia-source-scope-and-access.md](2026-12-30-it-lombardia-source-scope-and-access.md) (PR `#1703`), `RivRetrieve/verification-evidence#320` (`it_lombardia-access-2026-12-30-v1`, release `504303495`, `research/it-lombardia-source-access.md`).
  - Step 3 (`#1695`, closed): [planning/visions/2026-12-30-it-lombardia-series-identity-and-physical-meaning.md](2026-12-30-it-lombardia-series-identity-and-physical-meaning.md) (PR `#1739`), `RivRetrieve/verification-evidence#328` (`it_lombardia-series-2026-12-30-v1`, release `504515730`), and `RivRetrieve/RivRetrieve#1749` (`series.py`).
  - Step 2 (`#1694`, closed): [planning/visions/2026-12-30-it-lombardia-station-catalogue-and-metadata.md](2026-12-30-it-lombardia-station-catalogue-and-metadata.md) (PR `#1756`), `RivRetrieve/verification-evidence#335` (`it_lombardia-catalogue-2026-12-30-v1`, `it_lombardia-native-2026-12-30-v1`), and `RivRetrieve/RivRetrieve#1762` (Format v4 catalogue, `plugin.py`, `sensor_ids.json`).
- **Reference guides:** Follow [Step 4 of the provider-port guide](../../docs/maintenance/provider-ports.md#4-retrieval-behavior), [Use a dedicated port branch](../../docs/maintenance/provider-ports.md#use-a-dedicated-port-branch), [Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine), and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

---

## 1. Objective and Why It Matters

Design, retain empirical retrieval evidence for, and implement the Socrata SODA 2.1 observation retrieval layer (`config.py`, `fetch.py`, `parse.py`, and two-tier `PublisherServicePolicy`) for ARPA Lombardia (`it_lombardia`) on `port/it-lombardia`, verified with offline unit, planner, policy, and replay tests.

ARPA Lombardia publishes hydrometric observations across **seven Socrata tables** on `https://www.dati.lombardia.it` under `robots.txt` `Crawl-delay: 1`:
- Three decade-partitioned validated stage archives (`xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`).
- Three decade-partitioned validated discharge archives (`3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`).
- One rolling near-real-time table (`647i-nhxk`, ~7 months retention) serving both `stage_live` and `discharge_live`.

Without clean disjoint decade routing, row-budgeted multi-sensor batching, `:id` keyset pagination, fail-closed cycle/structure handling, and an explicit two-tier `PublisherServicePolicy` (`anonymous` vs `IT_LOMBARDIA_APP_TOKEN`), multi-station queries either violate `Crawl-delay: 1`, crawl serially at >80 s for a 1-month statewide pull, or risk silent truncation/drift across pages. Step 4 establishes this full retrieval behavior and leaves Step 5 (`#1697`) strictly to wire `LiveStages` in `plugin.py` and run end-to-end integration and live smoke verification.

---

## 2. Empirically Verified Socrata SODA 2.1 Behavior (`2026-12-31`; Retain in Phase A)

Live probes run serially (`>= 1.2 s` spacing) against `https://www.dati.lombardia.it/resource/*.json` on `2026-12-31` verified:

1. **Strictly disjoint decade boundaries (zero midnight overlap):**
   - `xubc-puka` (`stage_validated`, `<= 2010`): `1998-01-01T00:00:00` .. `2010-12-31T23:50:00.000` (no `2011-01-01T00:00:00.000` row).
   - `gsyu-uxt3` (`stage_validated`, `2011–2020`): starts at `2011-01-01T00:00:00.000`, ends at `2020-12-31T23:50:00.000` (and up to `23:55:00` on 5-min sensors; no `2021-01-01T00:00:00.000` row).
   - `3e8b-w7ay` (`stage_validated`, `>= 2021`): starts at `2021-01-01T00:00:00.000` (currently through `2025-01-01T00:00:00`, updated semi-annually).
   - `3iu8-z7xf` (`discharge_validated`, `<= 2010`): `1998-01-01T00:00:00` .. `2010-12-31T23:50:00`.
   - `rdbp-83r6` (`discharge_validated`, `2011–2020`): starts at `2011-01-01T00:00:00.000`, ends at `2020-12-31T23:50:00.000` (up to `23:55:00` on 5-min sensors).
   - `ujnt-2rtf` (`discharge_validated`, `>= 2021`): starts at `2021-01-01T00:00:00.000` (currently through `2026-01-01T00:00:00`, updated semi-annually).
   - Because `*_validated` and `*_live` are separate products, there is no archive-to-live table overlap within any product.
2. **`:id` keyset pagination & `$limit` behavior:**
   - Both validated archives (`3e8b-w7ay`) and live (`647i-nhxk`) support `$select=:id,...`, `$order=:id`, and `(...) AND :id > '{last_id}'` returning contiguous non-overlapping pages using Socrata's opaque monotonic row IDs (e.g., `row-gzp2-icfn.ua6f`) in `0.21–0.34 s` for small pages.
   - `$limit=60000` returned `52,560` rows in `1.11 s` (`4.3 MB`); `$limit=50000` + `$offset=50000` returned the remaining `2,560` rows in `0.75 s`. Because the server does not reject `$limit > 50,000`, `50,000` is declared as an `OperatingRecommendation.page_size` (not a hard `max_page_size_restriction`).
3. **Multi-sensor batching & disjoint sensor IDs:**
   - `idsensore in('8394','8158')` on `3e8b-w7ay` and `idsensore in('10805','8383')` on `647i-nhxk` both succeed cleanly (`0.29–0.31 s`).
   - All `80` active stage sensor IDs and `35` active discharge sensor IDs in `catalogue/sensor_ids.json` are strictly disjoint (`115` distinct `idsensore` strings), so `stage_live` and `discharge_live` rows in `647i-nhxk` partition unambiguously by `idsensore` alone.
4. **Live rolling retention:**
   - `647i-nhxk` rolling bounds shifted from `2026-05-31T00:10:00` on `2026-12-30` to `2026-06-01T00:10:00` .. `2026-12-31T06:00:00` on `2026-12-31` (~7 months rolling).
5. **Headers, empty responses, and HTTP errors:**
   - Responses emit `X-SODA2-Fields`, `X-SODA2-Types`, `X-SODA2-Data-Out-Of-Date`, `X-SODA2-Truth-Last-Modified`, and `X-SODA2-Secondary-Last-Modified`, with **no `X-RateLimit-*` headers**.
   - Empty windows return `HTTP 200` with `[]` (`3 B`).
   - Malformed SoQL returns `HTTP 400` with JSON `{"message": "Query coordinator error: ..."}` (non-retryable client/contract failure).
   - `https://www.dati.lombardia.it/robots.txt` (retained in Step 1) declares `Crawl-delay: 1` for `User-agent: *`; `https://dev.socrata.com/docs/app-tokens.html` (retained in Step 1) documents shared-IP throttling (`HTTP 429`) without `X-App-Token` vs a dedicated application pool with `X-App-Token`.

---

## 3. Settled Design Contracts

### 3.1 Configuration and Window Declarations (`config.py`)

- `config()` returns `ProviderConfig(zone=ZoneValue("+01:00"), products={...}, cache=None)` covering all four products (`stage_validated`, `stage_live`, `discharge_validated`, `discharge_live`) with `Unit.CM` (stage) / `Unit.M3_S` (discharge), `UnknownTemporalSupport()`, and immutable product-level route coordinates.
- `window_declarations()` declares inclusive calendar-date `capped-span` windows with `size=180` days and `fetch_padding=timedelta(0)` for all four products:
  - Matches `es_aca`, `it_arpae`, and `it_bolzano` conventions.
  - Queries use full inclusive fixed CET (`+01:00`) naive `floating_timestamp` day bounds: `data >= 'YYYY-MM-DDT00:00:00.000' AND data <= 'YYYY-MM-DDT23:59:59.999'`, leaving exact sub-day instant clipping to the shared engine.
  - `180` days keeps 10-min sensors within 1 page (`<= 25,920` rows) and 5-min sensors within 1–2 pages (`<= 51,840` rows) while still allowing callers to shrink `request_window_days` via `RequestPolicy`.

### 3.2 Multi-Table Routing, Row-Budgeted Batching, and `:id` Keyset Pagination (`fetch.py`)

Follow the proven Socrata architecture in `src/rivretrieve/_internal/providers/es_aca/fetch.py` combined with row-budgeted packing from `src/rivretrieve/_internal/providers/us_usgs/fetch.py`:

- **Sensor lookup:** Resolve `(station_id, quantity)` → `idsensore` strictly from the packaged croissant-verified `catalogue/sensor_ids.json` (loaded via `load_verified_catalogue_json`). Raise `FatalContractError` if a requested station or quantity is absent from the verified mapping or if an identifier is malformed.
- **Disjoint decade routing (`stage_validated`, `discharge_validated`):**
  - Clamp each rendered window's `bounds` into at most three disjoint calendar-decade intervals:
    - `< 2011-01-01` → `xubc-puka` (stage) / `3iu8-z7xf` (discharge). Collapse any pre-`1998-01-01` tail (across all rendered chunks for a station-product) into **one single server query** against `xubc-puka` / `3iu8-z7xf` so historic pre-1998 requests do not emit dozens of empty chunks while still letting the live server confirm emptiness.
    - `2011-01-01 .. 2020-12-31` → `gsyu-uxt3` (stage) / `rdbp-83r6` (discharge).
    - `>= 2021-01-01` → `3e8b-w7ay` (stage) / `ujnt-2rtf` (discharge), **open-ended** (no upper cutoff date) so semi-annual 2025/2026+ validated archive updates work automatically without code changes.
  - Because decade boundaries are strictly disjoint (`<= 2010-12-31T23:59:59.999` vs `>= 2011-01-01T00:00:00.000`, and `<= 2020-12-31T23:59:59.999` vs `>= 2021-01-01T00:00:00.000`), no cross-table row deduplication is needed.
- **Live routing (`stage_live`, `discharge_live`):**
  - Route directly to `647i-nhxk` using each rendered window's inclusive date bounds with **no hardcoded rolling cutoff date** (pre-retention windows return `HTTP 200 []` and settle cleanly as `EMPTY`).
  - Include `idoperatore = '1'` in the `647i-nhxk` `$where` clause (matching the published product coordinate `647i-nhxk?idoperatore=1`), while keeping `series.py`'s `parse_socrata_rows` fail-closed `idoperatore == "1"` check as defense in depth.
- **Row-budgeted multi-sensor batching:**
  - Group consumers targeting the same `(view_id, start_date, stop_date)` — including sharing batches across `stage_live` and `discharge_live` on `647i-nhxk` because their `idsensore` values are strictly disjoint.
  - Pack batches deterministically using `BatchSelector` with:
    - Worst-case 5-min row budget: `estimated_rows = inclusive_days * 288` per sensor, packing while `sum(estimated_rows) <= int(0.8 * page_limit)` (`40,000` rows at default `page_limit = 50,000`), naturally falling back to 1 sensor per request on spans `> 138` days.
    - `max_items = effective_policy.batch_size` (default `25`, respecting caller `RequestPolicy` overrides) and `max_url_length = 2000`.
  - Render single-sensor queries as `idsensore = '<id>'` and multi-sensor queries as `idsensore IN ('<id1>','<id2>',...)`.
- **`:id` keyset pagination (`BatchPaginationSpec`):**
  - Validated archive `$select`: `:id,idsensore,data,valore,stato`.
  - Live `647i-nhxk` `$select`: `:id,idsensore,data,valore,stato,idoperatore`.
  - Always set `$order=:id`, `$limit=<page_limit>` (default `50,000`, honoring active `effective_service_policy` `page_size`), `Accept: application/json`, and `ReplaySafety.SAFE`.
  - When a decoded page has `len(raw_rows) >= page_limit`, validate the final row's `:id` (non-empty string free of `'`, `\r`, `\n`; raise `UnsupportedSourceStructureError` otherwise) and request `({base_where}) AND :id > '{last_id}'` with `cursor_key=last_id`.
  - Configure `BatchPaginationSpec` with `stop_policy=PaginationStopPolicy.SANITIZE_AND_UNRESOLVED` and `on_cycle` emitting `source.acquisition_incomplete` if a `:id` cursor repeats without advancing.

### 3.3 Parsing, Partitioning, and Complete-Chain Settlement (`parse.py`)

- Decode Socrata JSON responses strictly (invalid UTF-8/JSON, non-array root, non-object row, missing/blank `idsensore`, or an `idsensore` outside the requested batch all raise `UnsupportedSourceStructureError`, which stops a paginated chain cleanly with `source.unsupported_structure` and `SANITIZE_AND_UNRESOLVED`).
- Partition decoded rows by `idsensore` back to each consumer's `(station_id, product_id)` and delegate row/slot classification and observation annotation construction to Step 3's `parse_socrata_rows(...)` in `series.py` (preserving all Step 3 unmeasured status codes, live `-9999`/`-999` sentinel rules, dry-bed `stato="7"`, and `+01:00` timestamps without duplicating semantic logic).
- Settle every consumer 1:1 on chain completion (and in standalone `parse` / `parse_group` entry points ready for Step 5 `LiveStages`):
  - Consumers with observed rows/slots emit `OutcomeStatus.SUCCESS` at the parser/chain layer (preserving `ObservationAnnotationTable` slots with `measured=False`; note that the shared driver normalizes zero-measured-row `SUCCESS` outcomes to `EMPTY` in `ObservationResult.outcomes` while keeping those unmeasured annotation slots) and `InventorySnapshot(completeness=COMPLETE)`.
  - Consumers unseen across all pages of a completed chain (including `HTTP 200 []` empty windows, pre-1998 queries, post-archive gaps, or pre-retention `647i-nhxk` windows) settle deterministically via `source_series(station_id, product_id)` (reusing `known_series`) with `OutcomeStatus.EMPTY` and `InventorySnapshot(completeness=COMPLETE)`.
  - Stopped or failed chains emit no partial rows (`SANITIZE_AND_UNRESOLVED`), preserving engine-level unresolved/failed-request reporting.

### 3.4 Two-Tier `PublisherServicePolicy` (`plugin.py`)

Declare `SOCRATA_SERVICE_ID = "it_lombardia.socrata"` and attach `_SOCRATA_POLICY` to `PLUGIN.service_policies` in `src/rivretrieve/_internal/providers/it_lombardia/plugin.py`, **while keeping `observations=CatalogueOnly()` until Step 5 (`#1697`)**:

- `host_origins=("https://www.dati.lombardia.it",)`, `operations=("observations", "catalogue_capture")`.
- `min_interval_restriction=(1.0, ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION, "www.dati.lombardia.it/robots.txt declares Crawl-delay: 1 for User-agent: *.", ("https://www.dati.lombardia.it/robots.txt",))`.
- `quotas`:
  1. `QuotaRule(rule_id="anonymous_ip_pool", dimension=QuotaDimension.IP, max_attempts=None, period_seconds=None, accounting=QuotaAccountingKind.UNKNOWN, basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION, auth_tier=AuthTier.ANONYMOUS, ...)` citing `https://dev.socrata.com/docs/app-tokens.html`.
  2. `QuotaRule(rule_id="keyed_app_pool", dimension=QuotaDimension.ACCOUNT, max_attempts=None, period_seconds=None, accounting=QuotaAccountingKind.UNKNOWN, basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION, auth_tier=AuthTier.KEYED, ...)` citing `https://dev.socrata.com/docs/app-tokens.html`.
- `rate_limit_feedback=RateLimitFeedbackSpec(retry_after_header="Retry-After", auth_tiers=(AuthTier.KEYED, AuthTier.ANONYMOUS), reset_timing_known=False, notes=...)` (no `X-RateLimit-*` headers emitted by Socrata).
- `recommendations` (keyed with `IT_LOMBARDIA_APP_TOKEN` → `X-App-Token`): `minimum_interval_seconds=1.0`, `max_in_flight=2`, `batch_size=25`, `page_size=50_000`.
- `anonymous_recommendations` (keyless): `minimum_interval_seconds=1.15`, `max_in_flight=1`, `batch_size=25`, `page_size=50_000`.
- Keep `plugin.py` lightweight and `__init__.py` docstring-only (zero eager imports of `config`/`fetch`/`parse`/`series` at plugin load time, preserving `tests/test_provider_declaration.py` and `tests/test_provider_plugin_contract.py`).

---

## 4. Deliverables & Staged Execution Plan

### Phase A — `RivRetrieve/verification-evidence` (`main`)

1. Capture and publish a private evidence collection `it_lombardia-retrieval-2026-12-31-v1` (via `archive capture` / `prepare` / `validate` / `publish` + `archive fetch` SHA-256 byte-parity verification, cleaning up local staging dirs afterwards) preserving live Socrata SODA 2.1 retrieval probes:
   - Decade boundary checks across all 6 archive tables (`xubc-puka` ↔ `gsyu-uxt3` ↔ `3e8b-w7ay` and `3iu8-z7xf` ↔ `rdbp-83r6` ↔ `ujnt-2rtf`).
   - `:id` keyset pagination page 1 + page 2 on both archive (`3e8b-w7ay`) and live (`647i-nhxk`).
   - Full-year `$limit=50000` / pagination overflow check and `X-SODA2-*` header verification.
   - Multi-sensor `idsensore IN (...)` batching on archive and live (including `idoperatore='1'` live filter).
   - Empty archive response (`[]`), live `647i-nhxk` rolling bounds, and malformed SoQL `HTTP 400` error response.
2. Append **Section 9 (Step 4: Retrieval behavior)** to `research/it-lombardia-source-access.md` documenting all retained acquisition IDs, exact query shapes, boundary proofs, pagination behavior, batching math, and policy parameters.
3. Run the `verification-evidence` test suite and merge the Phase A PR into `RivRetrieve/verification-evidence` `main`.

### Phase B — `RivRetrieve/RivRetrieve` (`port/it-lombardia`)

Using test-first increments:
1. Add `src/rivretrieve/_internal/providers/it_lombardia/config.py`, `fetch.py`, and `parse.py`.
2. Add `SOCRATA_SERVICE_ID` and `_SOCRATA_POLICY` to `src/rivretrieve/_internal/providers/it_lombardia/plugin.py` (keeping `observations=CatalogueOnly()`).
3. Add `tests/test_it_lombardia_retrieval.py` covering:
   - `config()` and `window_declarations()` (`+01:00`, `180`-day `capped-span`, `fetch_padding=0`).
   - Decade-table routing across all 3 stage and 3 discharge tables, exact `2010/2011` and `2020/2021` splits, pre-1998 tail collapse into one request, open-ended `>=2021` chunking, and live `647i-nhxk` routing with `idoperatore = '1'` and no hardcoded cutoff.
   - Row-budgeted multi-sensor batching (short spans pack up to row budget / `batch_size` / `max_url_length`; long spans `>138` days revert to single sensor; `stage_live` + `discharge_live` share batches on `647i-nhxk`; caller `RequestPolicy` `batch_size`/`page_size` overrides are respected).
   - `:id` keyset pagination across multiple pages, stopping cleanly when `len(rows) < page_limit`, and failing closed (`SANITIZE_AND_UNRESOLVED`) on repeated `:id` cursor, missing/unsafe `:id`, malformed JSON, unexpected `idsensore`, unexpected `idoperatore`, or undocumented live `stato`.
   - Complete-chain 1:1 settlement for observed rows, unmeasured-only slots (`measured=False` annotations preserved), and unseen/empty (`[]`) consumers (`OutcomeStatus.EMPTY`, `InventoryCompleteness.COMPLETE`).
   - Replay tests using mock `HttpClient` / `execute_planned_acquisition` exercising captured Socrata JSON payload shapes end-to-end through `ItLombardiaRequestPlanner` + `parse.py` + `series.py` + `convert_with_annotations`.
   - Two-tier `rr.policy("it_lombardia")` resolution (`AuthTier.ANONYMOUS` vs `AuthTier.KEYED`), `Crawl-delay: 1` hard floor rejection, and `FatalContractError` on unmapped `(station_id, quantity)`.
4. Register `("it_lombardia", "it_lombardia.socrata", ServicePolicyOverride(minimum_interval_seconds=0.5))` in `tests/test_provider_service_policies.py`.
5. Run targeted tests and full relevant contract/policy/catalogue/provider test suites on `port/it-lombardia` (`tests/test_it_lombardia_retrieval.py`, `tests/test_it_lombardia_series.py`, `tests/test_it_lombardia_catalogue.py`, `tests/test_provider_service_policies.py`, `tests/test_provider_plugin_contract.py`, `tests/test_provider_declaration.py`, `tests/test_package.py`) plus `ruff` / type checks.
6. Merge the Phase B PR into `port/it-lombardia` (never `main`), verify on `port/it-lombardia`, and close Effort `#1696` only.

---

## 5. Explicit Exclusions & Guardrails

- **No `LiveStages` wiring in Step 4:** `plugin.py` remains `CatalogueOnly()` until Step 5 (`#1697` integration & end-to-end live verification).
- **No shared-engine edits:** Every required primitive (`WindowDeclaration`, `BatchPaginationSpec`, `BatchSelector`, `PaginationStopPolicy.SANITIZE_AND_UNRESOLVED`, `PublisherServicePolicy`, `effective_service_policy`, `load_verified_catalogue_json`) already exists in RivRetrieve.
- **Branch and issue discipline:** Target `port/it-lombardia` only; never target `main`; never use `Closes`/`Fixes`/`Resolves` in PRs or commits; keep `#1305` open and `#870` at `- [ ] 🚧`; never leak private archive payloads/receipts into public issues or PRs.

---

## 6. Open to Implementation

- Exact internal dataclass/helper names in `config.py`, `fetch.py`, and `parse.py`.
- Exact probe selection inside `it_lombardia-retrieval-2026-12-31-v1` (provided all Section 2 behaviors are covered) and exact test function decomposition in `tests/test_it_lombardia_retrieval.py`.
